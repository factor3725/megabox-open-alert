"""메가박스 예매 오픈을 주기적으로 확인하고, 열리면 메일로 알립니다.

사용법:
    python main.py                      감시 loop를 실행합니다. (GitHub Actions에서 쓰는 방식)
    python main.py --once               1번만 확인하고 결과를 출력합니다. 메일은 보내지 않습니다.
    python main.py --once --date 2026-12-20   날짜만 바꿔서 1번 확인합니다.
    python main.py --test-mail          테스트 메일을 1통 보냅니다.
"""

import argparse
import os
import random
import sys
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import config
import mailer
import megabox

KST = ZoneInfo("Asia/Seoul")
WEEKDAYS = "월화수목금토일"

# 감시 loop가 끝난 이유입니다. workflow가 이 값을 보고 다음 동작을 정합니다.
RESULT_OPENED = "opened"      # 예매가 열려서 알림을 보냈습니다. 감시를 끝냅니다.
RESULT_EXPIRED = "expired"    # 목표 날짜가 지났습니다. 감시를 끝냅니다.
RESULT_CONTINUE = "continue"  # 아직 열리지 않았습니다. 다음 실행이 이어받습니다.

# 메일 발송만 실패했을 때는 다음 주기까지 기다리지 않고 이 시간(초) 뒤에 다시 시도합니다.
MAIL_FAILURE_RETRY_SECONDS = 30


def log(message):
    print(f"[{datetime.now(KST):%Y-%m-%d %H:%M:%S}] {message}", flush=True)


def next_wait_seconds():
    """다음 확인까지 기다릴 시간입니다. 주기에 랜덤 오차를 더합니다."""
    jitter = random.uniform(-config.JITTER_SECONDS, config.JITTER_SECONDS)
    return max(1.0, config.CHECK_INTERVAL_MINUTES * 60 + jitter)


def parse_target_date(text):
    return datetime.strptime(text, "%Y-%m-%d").date()


def date_label(target):
    return f"{target.month}월 {target.day}일({WEEKDAYS[target.weekday()]})"


def condition_label():
    parts = [part for part in (config.SCREEN_KEYWORD, config.MOVIE_KEYWORD) if part]
    return ", ".join(parts) if parts else "모든 상영"


def check(branch_no, target):
    """목표 날짜에 조건에 맞는 상영이 열렸는지 1번 확인합니다."""
    play_date = target.strftime("%Y%m%d")
    showings = megabox.fetch_schedule(branch_no, play_date)
    matched = megabox.find_open_showings(
        showings, play_date, config.SCREEN_KEYWORD, config.MOVIE_KEYWORD
    )
    return showings, matched


def build_open_mail(branch_no, target, matched):
    subject = f"[메가박스] {date_label(target)} {config.THEATER_NAME} 예매가 열렸습니다 ({condition_label()})"
    lines = [
        f"{config.THEATER_NAME}의 {date_label(target)} 예매가 열렸습니다.",
        "",
        f"조건: {condition_label()}",
        f"확인한 시각: {datetime.now(KST):%Y-%m-%d %H:%M:%S}",
        "",
        f"열린 상영 {len(matched)}건:",
    ]
    lines += [f"- {megabox.describe(showing)}" for showing in matched]
    lines += [
        "",
        "극장 상영시간표:",
        f"{config.BASE_URL}/theater?brchNo={branch_no}",
        "",
        "빠른 예매:",
        f"{config.BASE_URL}/booking",
    ]
    return subject, "\n".join(lines) + "\n"


def run_url():
    server = os.environ.get("GITHUB_SERVER_URL")
    repository = os.environ.get("GITHUB_REPOSITORY")
    run_id = os.environ.get("GITHUB_RUN_ID")
    if server and repository and run_id:
        return f"{server}/{repository}/actions/runs/{run_id}"
    return ""


def build_error_mail(target, failures, error):
    subject = f"[메가박스 알림 오류] 확인이 {failures}번 연속 실패했습니다"
    lines = [
        f"{config.THEATER_NAME} {date_label(target)} 예매 오픈 확인이 {failures}번 연속으로 실패했습니다.",
        "감시는 계속 시도하고 있지만, 그동안 예매가 열려도 알림이 가지 않을 수 있습니다.",
        "",
        f"마지막 오류: {error}",
    ]
    if run_url():
        lines += ["", "실행 로그:", run_url()]
    return subject, "\n".join(lines) + "\n"


def write_result(result):
    """workflow의 다음 step이 읽을 수 있도록 결과를 남깁니다."""
    output_path = os.environ.get("GITHUB_OUTPUT")
    if output_path:
        with open(output_path, "a", encoding="utf-8") as output:
            output.write(f"result={result}\n")
    log(f"결과: {result}")


def watch(target):
    """예매가 열리거나, 목표 날짜가 지나거나, 실행 시간이 끝날 때까지 반복해서 확인합니다."""
    deadline = time.monotonic() + config.RUN_DURATION_MINUTES * 60
    branch_no = None
    failures = 0
    error_mail_sent = False

    log(
        f"감시를 시작합니다. 극장: {config.AREA_NAME} / {config.THEATER_NAME}, "
        f"날짜: {date_label(target)}, 조건: {condition_label()}, "
        f"주기: {config.CHECK_INTERVAL_MINUTES}분 ±{config.JITTER_SECONDS}초"
    )

    while True:
        if datetime.now(KST).date() > target:
            log("목표 날짜가 지났습니다. 감시를 끝냅니다.")
            return RESULT_EXPIRED

        wait = next_wait_seconds()
        try:
            if branch_no is None:
                branch_no = megabox.resolve_branch_no(config.AREA_NAME, config.THEATER_NAME)
                log(f"극장 코드를 찾았습니다: {branch_no}")
            showings, matched = check(branch_no, target)
        except megabox.MegaboxError as error:
            failures += 1
            log(f"확인에 실패했습니다 ({failures}번 연속): {error}")
            if failures >= config.MAX_CONSECUTIVE_FAILURES and not error_mail_sent:
                try:
                    mailer.send_email(*build_error_mail(target, failures, error))
                    error_mail_sent = True
                    log("오류 알림 메일을 보냈습니다.")
                except mailer.MailError as mail_error:
                    log(f"오류 알림 메일도 보내지 못했습니다: {mail_error}")
        else:
            failures = 0
            error_mail_sent = False
            if matched:
                log(f"예매가 열렸습니다. 조건에 맞는 상영 {len(matched)}건:")
                for showing in matched:
                    log(f"  {megabox.describe(showing)}")
                try:
                    mailer.send_email(*build_open_mail(branch_no, target, matched))
                    log("알림 메일을 보냈습니다.")
                    return RESULT_OPENED
                except mailer.MailError as mail_error:
                    wait = MAIL_FAILURE_RETRY_SECONDS
                    log(f"알림 메일을 보내지 못했습니다. 곧 다시 시도합니다: {mail_error}")
            else:
                log(
                    f"아직 열리지 않았습니다. (그날 전체 상영 {len(showings)}건, 조건에 맞는 상영 0건) "
                    f"다음 확인까지 {wait:.0f}초"
                )

        if time.monotonic() + wait >= deadline:
            log("이번 실행 시간이 끝났습니다. 다음 실행이 이어받습니다.")
            return RESULT_CONTINUE
        time.sleep(wait)


def mail_is_ready():
    """감시를 시작하기 전에 메일을 보낼 수 있는 상태인지 확인합니다.

    설정이 비었거나 로그인이 거부되면 감시해도 알림을 보낼 수 없으므로 False를 돌려줍니다.
    서버에 잠깐 연결이 안 되는 정도는 넘어가고 감시를 시작합니다.
    """
    if not (config.NAVER_USER and config.NAVER_APP_PASSWORD and config.MAIL_TO):
        log("오류: 메일 설정(NAVER_USER, NAVER_APP_PASSWORD, MAIL_TO)이 비어 있어서 감시를 시작하지 않습니다.")
        return False
    try:
        mailer.verify_login()
        log("메일 로그인을 확인했습니다.")
    except mailer.MailAuthError as error:
        log(f"오류: {error}")
        log("알림을 보낼 수 없는 상태라서 감시를 시작하지 않습니다. NAVER_USER와 NAVER_APP_PASSWORD를 확인해 주세요.")
        return False
    except mailer.MailError as error:
        log(f"메일 로그인 확인을 건너뜁니다: {error}")
    return True


def run_once(target):
    branch_no = megabox.resolve_branch_no(config.AREA_NAME, config.THEATER_NAME)
    log(f"극장 코드: {branch_no} ({config.AREA_NAME} / {config.THEATER_NAME})")
    showings, matched = check(branch_no, target)
    log(f"{date_label(target)} 전체 상영 {len(showings)}건, 조건({condition_label()})에 맞는 상영 {len(matched)}건")
    for showing in matched:
        log(f"  {megabox.describe(showing)}")
    log("예매가 열려 있습니다." if matched else "아직 열리지 않았습니다.")


def send_test_mail(target):
    subject = "[메가박스 알림] 테스트 메일입니다"
    body = (
        "메일 설정이 정상입니다.\n\n"
        f"감시 대상: {config.THEATER_NAME} {date_label(target)}\n"
        f"조건: {condition_label()}\n"
        f"확인 주기: {config.CHECK_INTERVAL_MINUTES}분 ±{config.JITTER_SECONDS}초\n"
    )
    mailer.send_email(subject, body)
    log("테스트 메일을 보냈습니다.")


def main():
    parser = argparse.ArgumentParser(description="메가박스 예매 오픈 알림")
    parser.add_argument("--once", action="store_true", help="1번만 확인하고 결과를 출력합니다")
    parser.add_argument("--test-mail", action="store_true", help="테스트 메일을 1통 보냅니다")
    parser.add_argument("--date", default=config.TARGET_DATE, help="확인할 날짜 (YYYY-MM-DD)")
    args = parser.parse_args()

    target = parse_target_date(args.date)

    try:
        if args.test_mail:
            send_test_mail(target)
        elif args.once:
            run_once(target)
        else:
            if not mail_is_ready():
                return 1
            write_result(watch(target))
    except (megabox.MegaboxError, mailer.MailError) as error:
        log(f"오류: {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
