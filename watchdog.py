"""감시(watch) 실행이 살아 있는지 지켜보다가, 없으면 다시 시작합니다.

GitHub의 schedule이 실행되지 않는 경우가 있어서, 감시가 비정상 종료했을 때 되살리는 일을
schedule에 맡기지 않고 이 프로그램이 맡습니다. GitHub Actions의 watchdog workflow가 실행합니다.

사용법:
    python watchdog.py          지켜보는 loop를 실행합니다.
    python watchdog.py --once   1번만 확인하고 결과를 출력합니다. 아무것도 시작하지 않습니다.
"""

import argparse
import json
import os
import sys
import time
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

import config

KST = ZoneInfo("Asia/Seoul")
API_URL = "https://api.github.com"

RESULT_CONTINUE = "continue"  # 실행 시간이 끝났습니다. 다음 실행이 이어받습니다.
RESULT_STOPPED = "stopped"    # 감시 workflow가 꺼져 있습니다. 지켜볼 것이 없으므로 같이 끝냅니다.


class GithubError(Exception):
    """GitHub API 요청이 실패했을 때 냅니다."""


def log(message):
    print(f"[{datetime.now(KST):%Y-%m-%d %H:%M:%S}] {message}", flush=True)


def github_request(method, path, body=None):
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not token:
        raise GithubError("GH_TOKEN이 없습니다.")
    request = urllib.request.Request(
        API_URL + path,
        data=json.dumps(body).encode("utf-8") if body is not None else None,
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "megabox-open-alert-watchdog",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=config.REQUEST_TIMEOUT_SECONDS) as response:
            text = response.read().decode("utf-8")
    except Exception as error:  # 접속 오류와 HTTP 오류를 모두 같은 오류로 다룹니다.
        raise GithubError(f"{method} {path} 요청에 실패했습니다: {type(error).__name__}: {error}") from error
    return json.loads(text) if text.strip() else None


def workflow_path(repository):
    return f"/repos/{repository}/actions/workflows/{config.WATCH_WORKFLOW_FILE}"


def watch_workflow_state(repository):
    """감시 workflow가 켜져 있으면 "active"입니다."""
    return github_request("GET", workflow_path(repository))["state"]


def active_watch_run_count(repository):
    """끝나지 않은 감시 실행의 수입니다. 대기 중인 실행도 셉니다."""
    runs = github_request("GET", workflow_path(repository) + "/runs?per_page=30")["workflow_runs"]
    return sum(1 for run in runs if run.get("status") != "completed")


def start_watch(repository, ref):
    github_request("POST", workflow_path(repository) + "/dispatches", {"ref": ref})


def write_result(result):
    output_path = os.environ.get("GITHUB_OUTPUT")
    if output_path:
        with open(output_path, "a", encoding="utf-8") as output:
            output.write(f"result={result}\n")
    log(f"결과: {result}")


def guard_watch(repository, ref):
    """감시 실행이 없는 상태가 이어지면 감시를 다시 시작합니다."""
    deadline = time.monotonic() + config.RUN_DURATION_MINUTES * 60
    poll_seconds = config.WATCHDOG_POLL_MINUTES * 60
    cooldown_seconds = config.WATCHDOG_RESTART_COOLDOWN_MINUTES * 60
    misses = 0
    last_restart = None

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

            active = active_watch_run_count(repository)
            if active > 0:
                misses = 0
                log(f"감시 실행 {active}개가 진행 중입니다.")
            else:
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
            log(f"진행 중인 감시 실행: {active_watch_run_count(repository)}개")
        except GithubError as error:
            log(f"오류: {error}")
            return 1
        return 0

    write_result(guard_watch(repository, ref))
    return 0


if __name__ == "__main__":
    sys.exit(main())
