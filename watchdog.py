"""감시(watch) 실행이 살아 있는지 지켜보다가, 없으면 다시 시작합니다.

GitHub의 schedule이 실행되지 않는 경우가 있어서, 감시가 비정상 종료했을 때 되살리는 일을
schedule에 맡기지 않고 이 프로그램이 맡습니다. GitHub Actions의 watchdog workflow가 실행합니다.

감시는 국내 서버(self-hosted runner)에서 돌고, 이 프로그램은 GitHub의 runner에서 돕니다.
서버가 꺼지면 감시 실행이 서버를 기다리며 멈춰 있게 되는데, 그 상태가 이어지면 메일로 알립니다.

사용법:
    python watchdog.py          지켜보는 loop를 실행합니다.
    python watchdog.py --once   1번만 확인하고 결과를 출력합니다. 아무것도 시작하지 않습니다.
"""

import argparse
import os
import sys
import time
from datetime import datetime, timedelta, timezone

import config
import ghapi
import mailer
from ghapi import GithubError, github_request  # noqa: F401  (테스트에서 이 이름으로 바꿔 끼웁니다)

# 한국은 서머타임이 없어서 고정된 +9시간으로 둡니다. (zoneinfo가 없는 Python 3.8에서도 돕니다)
KST = timezone(timedelta(hours=9), "KST")

RESULT_CONTINUE = "continue"  # 실행 시간이 끝났습니다. 다음 실행이 이어받습니다.
RESULT_STOPPED = "stopped"    # 감시 workflow가 꺼져 있습니다. 지켜볼 것이 없으므로 같이 끝냅니다.


def log(message):
    print(f"[{datetime.now(KST):%Y-%m-%d %H:%M:%S}] {message}", flush=True)


def watch_workflow_state(repository):
    """감시 workflow가 켜져 있으면 "active"입니다."""
    return ghapi.workflow_state(repository, config.WATCH_WORKFLOW_FILE)


def active_watch_runs(repository):
    """끝나지 않은 감시 실행들입니다. 대기 중인 실행도 포함합니다."""
    return ghapi.active_runs(repository, config.WATCH_WORKFLOW_FILE)


def active_watch_run_count(repository):
    return len(active_watch_runs(repository))


def watch_job_is_running(repository, runs):
    """끝나지 않은 감시 실행 중에 감시 job이 실제로 돌고 있는 것이 있는지 봅니다.

    실행은 있는데 감시 job이 돌고 있지 않다면, job이 서버(runner)를 기다리는 중입니다.
    """
    for run in runs:
        for job in ghapi.run_jobs(repository, run["id"]):
            if job.get("name") == config.WATCH_JOB_NAME and job.get("status") == "in_progress":
                return True
    return False


def start_watch(repository, ref):
    ghapi.dispatch(repository, config.WATCH_WORKFLOW_FILE, ref)


def build_runner_mail(waiting_minutes):
    subject = "[메가박스 알림 오류] 감시 서버가 응답하지 않습니다"
    lines = [
        f"감시 실행이 약 {waiting_minutes}분째 서버를 기다리고 있습니다.",
        "감시를 돌리는 국내 서버(GitHub Actions runner)가 꺼졌거나 GitHub와 연결이 끊긴 것 같습니다.",
        "이 상태에서는 예매가 열려도 알림이 가지 않습니다.",
        "",
        "확인할 것:",
        "- 서버가 켜져 있는지 (AWS Lightsail 콘솔)",
        "- 저장소의 Settings, Actions, Runners에서 runner가 Idle이나 Active로 보이는지",
    ]
    repository = os.environ.get("GITHUB_REPOSITORY")
    if repository:
        lines += ["", f"https://github.com/{repository}/actions"]
    return subject, "\n".join(lines) + "\n"


def write_result(result):
    output_path = os.environ.get("GITHUB_OUTPUT")
    if output_path:
        with open(output_path, "a", encoding="utf-8") as output:
            output.write(f"result={result}\n")
    log(f"결과: {result}")


def guard_watch(repository, ref):
    """감시 실행이 없는 상태가 이어지면 다시 시작하고, 서버를 기다리기만 하면 메일로 알립니다."""
    deadline = time.monotonic() + config.RUN_DURATION_MINUTES * 60
    poll_seconds = config.WATCHDOG_POLL_MINUTES * 60
    cooldown_seconds = config.WATCHDOG_RESTART_COOLDOWN_MINUTES * 60
    misses = 0
    last_restart = None
    waiting_polls = 0
    runner_mail_sent = False

    log(
        f"감시 실행을 지켜보기 시작합니다. 확인 주기: {config.WATCHDOG_POLL_MINUTES}분, "
        f"{config.WATCHDOG_MISSES_BEFORE_RESTART}번 연속으로 없으면 다시 시작합니다."
    )

    while True:
        try:
            state = watch_workflow_state(repository)
            if state != "active":
                log(f"감시 workflow가 꺼져 있습니다 ({state}). 지켜보기를 끝냅니다.")
                return RESULT_STOPPED

            runs = active_watch_runs(repository)
            if runs:
                misses = 0
                if watch_job_is_running(repository, runs):
                    waiting_polls = 0
                    runner_mail_sent = False
                    log(f"감시 실행 {len(runs)}개가 진행 중입니다.")
                else:
                    waiting_polls += 1
                    log(f"감시 실행이 서버를 기다리고 있습니다 ({waiting_polls}번 연속).")
                    if waiting_polls >= config.WATCHDOG_WAITING_POLLS_BEFORE_MAIL and not runner_mail_sent:
                        minutes = waiting_polls * config.WATCHDOG_POLL_MINUTES
                        try:
                            mailer.send_email(*build_runner_mail(minutes))
                            runner_mail_sent = True
                            log("서버가 응답하지 않는다는 메일을 보냈습니다.")
                        except mailer.MailError as error:
                            log(f"서버가 응답하지 않는다는 메일을 보내지 못했습니다: {error}")
            else:
                waiting_polls = 0
                misses += 1
                log(f"진행 중인 감시 실행이 없습니다 ({misses}번 연속).")
                cooled_down = last_restart is None or time.monotonic() - last_restart >= cooldown_seconds
                if misses >= config.WATCHDOG_MISSES_BEFORE_RESTART and not cooled_down:
                    log("조금 전에 다시 시작했으므로 기다립니다.")
                elif misses >= config.WATCHDOG_MISSES_BEFORE_RESTART:
                    start_watch(repository, ref)
                    last_restart = time.monotonic()
                    misses = 0
                    log("감시를 다시 시작했습니다.")
        except Exception as error:  # 어떤 오류가 나도 지켜보기를 멈추지 않습니다.
            log(f"확인에 실패했습니다: {type(error).__name__}: {error}")

        if time.monotonic() + poll_seconds >= deadline:
            log("이번 실행 시간이 끝났습니다. 다음 실행이 이어받습니다.")
            return RESULT_CONTINUE
        time.sleep(poll_seconds)


def main():
    parser = argparse.ArgumentParser(description="감시 실행을 지켜보는 프로그램")
    parser.add_argument("--once", action="store_true", help="1번만 확인하고 결과를 출력합니다")
    args = parser.parse_args()

    repository = os.environ.get("GITHUB_REPOSITORY") or os.environ.get("GH_REPO")
    if not repository:
        log("오류: GITHUB_REPOSITORY가 없습니다.")
        return 1
    ref = os.environ.get("GITHUB_REF_NAME") or "main"

    if args.once:
        try:
            log(f"감시 workflow 상태: {watch_workflow_state(repository)}")
            runs = active_watch_runs(repository)
            log(f"진행 중인 감시 실행: {len(runs)}개")
            if runs:
                running = watch_job_is_running(repository, runs)
                log("감시 job이 돌고 있습니다." if running else "감시 job이 서버를 기다리고 있습니다.")
        except GithubError as error:
            log(f"오류: {error}")
            return 1
        return 0

    write_result(guard_watch(repository, ref))
    return 0


if __name__ == "__main__":
    sys.exit(main())
