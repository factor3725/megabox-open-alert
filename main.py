"""메가박스 예매 오픈을 주기적으로 확인하고, 열리면 메일로 알립니다.

사용법:
    python main.py                      감시 loop를 실행합니다. (GitHub Actions에서 쓰는 방식)
    python main.py --once               1번만 확인하고 결과를 출력합니다. 메일은 보내지 않습니다.
    python main.py --once --date 2026-12-20   날짜만 바꿔서 1번 확인합니다.
    python main.py --test-mail          프로그램이 지금 보고 있는 상태를 메일로 보냅니다.
    python main.py --test-mail --report-dates 2026-12-20,2026-12-22
                                        적은 날짜들의 상태도 함께 보냅니다.
"""

import argparse
import os
import random
import sys
import time
from datetime import datetime, timedelta, timezone

import config
import mailer
import megabox

# 한국은 서머타임이 없어서 고정된 +9시간으로 둡니다. (zoneinfo가 없는 Python 3.8에서도 돕니다)
KST = timezone(timedelta(hours=9), "KST")
WEEKDAYS = "월화수목금토일"

# 감시 loop가 끝난 이유입니다. workflow가 이 값을 보고 다음 동작을 정합니다.
RESULT_OPENED = "opened"            # 예매가 열려서 알림을 보냈습니다. 감시를 끝냅니다.
RESULT_EXPIRED = "expired"          # 목표 날짜가 지났습니다. 감시를 끝냅니다.
RESULT_CONTINUE = "continue"        # 아직 열리지 않았습니다. 다음 실행이 이어받습니다.
RESULT_MAIL_BROKEN = "mail_broken"  # 메일 로그인이 거부됩니다. 실행을 실패로 끝내서 눈에 띄게 합니다.

# 메일 발송만 실패했을 때는 다음 주기까지 기다리지 않고 이 시간(초) 뒤에 다시 시도합니다.
MAIL_FAILURE_RETRY_SECONDS = 30

# 상태 보고 메일에서 날짜 여러 개를 조회할 때 요청 사이에 두는 간격(초)입니다.
REPORT_REQUEST_GAP_SECONDS = 2


def log(message):
    print(f"[{datetime.now(KST):%Y-%m-%d %H:%M:%S}] {message}", flush=True)


def next_wait_seconds():
    """다음 확인까지 기다릴 시간입니다. 주기에 랜덤 오차를 더합니다."""
    jitter = random.uniform(-config.JITTER_SECONDS, config.JITTER_SECONDS)
    return max(1.0, config.CHECK_INTERVAL_MINUTES * 60 + jitter)


def parse_target_date(text):
    return datetime.strptime(text.strip(), "%Y-%m-%d").date()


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


def count_api_check_showings(branch_no):
    """API가 정상인지 보려고 내일 날짜의 상영 수를 셉니다. 정상이면 1건 이상입니다."""
    tomorrow = (datetime.now(KST) + timedelta(days=1)).strftime("%Y%m%d")
    return len(megabox.fetch_schedule(branch_no, tomorrow))


def run_url():
    server = os.environ.get("GITHUB_SERVER_URL")
    repository = os.environ.get("GITHUB_REPOSITORY")
    run_id = os.environ.get("GITHUB_RUN_ID")
    if server and repository and run_id:
        return f"{server}/{repository}/actions/runs/{run_id}"
    return ""


def with_run_link(lines):
    if run_url():
        lines += ["", "실행 로그:", run_url()]
    return "\n".join(lines) + "\n"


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


def build_error_mail(target, failures, error):
    subject = f"[메가박스 알림 오류] 확인이 {failures}번 연속 실패했습니다"
    return subject, with_run_link([
        f"{config.THEATER_NAME} {date_label(target)} 예매 오픈 확인이 {failures}번 연속으로 실패했습니다.",
        "감시는 계속 시도하고 있지만, 그동안 예매가 열려도 알림이 가지 않을 수 있습니다.",
        "",
        f"마지막 오류: {type(error).__name__}: {error}",
    ])


def build_api_check_mail(target, failures):
    subject = "[메가박스 알림 오류] 상영시간표 API가 빈 목록만 돌려줍니다"
    return subject, with_run_link([
        "API 점검용으로 내일 날짜를 조회했는데 상영이 1건도 없습니다. "
        f"({failures}번 연속)",
        "메가박스가 API를 바꿨거나 이 프로그램의 요청을 걸러내고 있을 수 있습니다.",
        f"이 상태에서는 {date_label(target)} 예매가 열려도 알아채지 못합니다. 사이트를 직접 확인해 주세요.",
        "",
        "극장 상영시간표:",
        f"{config.BASE_URL}/theater",
    ])


def build_expired_mail(target):
    subject = f"[메가박스 알림] {date_label(target)}이 지나서 감시를 끝냅니다"
    return subject, with_run_link([
        f"{config.THEATER_NAME} {date_label(target)}이 지나서 감시를 끝냅니다.",
        f"감시하는 동안 조건({condition_label()})에 맞는 상영은 열리지 않았습니다.",
    ])


def write_result(result):
    """workflow의 다음 step이 읽을 수 있도록 결과를 남깁니다."""
    output_path = os.environ.get("GITHUB_OUTPUT")
    if output_path:
        with open(output_path, "a", encoding="utf-8") as output:
            output.write(f"result={result}\n")
    log(f"결과: {result}")


def send_quietly(subject, body, description):
    """보내지 못해도 감시를 멈추지 않는 부가 메일을 보냅니다. 보냈으면 True입니다."""
    try:
        mailer.send_email(subject, body)
        log(f"{description} 메일을 보냈습니다.")
        return True
    except mailer.MailError as error:
        log(f"{description} 메일을 보내지 못했습니다: {error}")
        return False


def watch(target):
    """예매가 열리거나, 목표 날짜가 지나거나, 실행 시간이 끝날 때까지 반복해서 확인합니다."""
    started = time.monotonic()
    deadline = started + config.RUN_DURATION_MINUTES * 60
    next_api_check = started  # 시작하자마자 1번 점검합니다.
    next_mail_check = started + config.MAIL_CHECK_INTERVAL_MINUTES * 60

    branch_no = None
    failures = 0
    error_mail_sent = False
    api_check_failures = 0
    api_check_mail_sent = False
    mail_rejections = 0

    log(
        f"감시를 시작합니다. 극장: {config.AREA_NAME} / {config.THEATER_NAME}, "
        f"날짜: {date_label(target)}, 조건: {condition_label()}, "
        f"주기: {config.CHECK_INTERVAL_MINUTES}분 ±{config.JITTER_SECONDS}초"
    )

    while True:
        if datetime.now(KST).date() > target:
            log("목표 날짜가 지났습니다. 감시를 끝냅니다.")
            send_quietly(*build_expired_mail(target), "종료 안내")
            return RESULT_EXPIRED

        wait = next_wait_seconds()

        # 예매가 열린 뒤에야 메일이 안 된다는 것을 알게 되지 않도록 로그인을 주기적으로 확인합니다.
        if time.monotonic() >= next_mail_check:
            try:
                mailer.verify_login()
                mail_rejections = 0
                next_mail_check = time.monotonic() + config.MAIL_CHECK_INTERVAL_MINUTES * 60
                log("메일 로그인을 다시 확인했습니다.")
            except mailer.MailAuthError as error:
                mail_rejections += 1
                log(f"메일 로그인이 거부됐습니다 ({mail_rejections}번 연속): {error}")
                if mail_rejections >= config.MAIL_REJECTION_LIMIT:
                    log("알림을 보낼 수 없는 상태입니다. 실행을 실패로 끝냅니다.")
                    return RESULT_MAIL_BROKEN
            except mailer.MailError as error:
                next_mail_check = time.monotonic() + config.MAIL_CHECK_INTERVAL_MINUTES * 60
                log(f"메일 로그인 확인을 건너뜁니다: {error}")

        try:
            if branch_no is None:
                branch_no = megabox.resolve_branch_no(config.AREA_NAME, config.THEATER_NAME)
                log(f"극장 코드를 찾았습니다: {branch_no}")

            # "빈 목록"이 정말 "아직 열리지 않음"인지 보려고, 반드시 상영이 있는 내일 날짜를 조회합니다.
            if time.monotonic() >= next_api_check:
                api_check_count = count_api_check_showings(branch_no)
                if api_check_count > 0:
                    api_check_failures = 0
                    api_check_mail_sent = False
                    next_api_check = time.monotonic() + config.API_CHECK_INTERVAL_MINUTES * 60
                    log(f"API 점검: 내일 상영 {api_check_count}건을 정상으로 받았습니다.")
                else:
                    api_check_failures += 1
                    log(f"API 점검: 내일 상영이 0건입니다 ({api_check_failures}번 연속). 다음 확인 때 다시 점검합니다.")

            showings, matched = check(branch_no, target)
        except Exception as error:  # 어떤 오류가 나도 감시가 죽지 않게 "확인 실패"로 처리합니다.
            failures += 1
            log(f"확인에 실패했습니다 ({failures}번 연속): {type(error).__name__}: {error}")
            if failures >= config.MAX_CONSECUTIVE_FAILURES and not error_mail_sent:
                error_mail_sent = send_quietly(*build_error_mail(target, failures, error), "오류 알림")
        else:
            failures = 0
            error_mail_sent = False

            if api_check_failures >= config.API_CHECK_FAILURE_LIMIT and not api_check_mail_sent:
                api_check_mail_sent = send_quietly(
                    *build_api_check_mail(target, api_check_failures), "API 이상 알림"
                )

            if matched:
                log(f"예매가 열렸습니다. 조건에 맞는 상영 {len(matched)}건:")
                for showing in matched:
                    log(f"  {megabox.describe(showing)}")
                try:
                    mailer.send_email(*build_open_mail(branch_no, target, matched))
                    log("알림 메일을 보냈습니다.")
                    return RESULT_OPENED
                except mailer.MailAuthError as error:
                    log(f"예매가 열렸는데 메일 로그인이 거부됐습니다. 실행을 실패로 끝냅니다: {error}")
                    return RESULT_MAIL_BROKEN
                except mailer.MailError as error:
                    wait = MAIL_FAILURE_RETRY_SECONDS
                    log(f"알림 메일을 보내지 못했습니다. 곧 다시 시도합니다: {error}")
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


def build_report_mail(branch_no, target, reports):
    """프로그램이 지금 메가박스에서 받은 내용을 그대로 적은 메일입니다. 사이트 화면과 비교해 볼 수 있습니다."""
    subject = f"[메가박스 알림] 현재 상태 보고 ({config.THEATER_NAME})"
    lines = [
        "프로그램이 방금 메가박스에서 받은 내용입니다. 사이트 화면과 비교해 보세요.",
        "",
        f"극장: {config.AREA_NAME} / {config.THEATER_NAME} (극장 코드 {branch_no})",
        f"감시 날짜: {date_label(target)}",
        f"감시 조건: {condition_label()}",
        f"확인 주기: {config.CHECK_INTERVAL_MINUTES}분 ±{config.JITTER_SECONDS}초",
        f"조회한 시각: {datetime.now(KST):%Y-%m-%d %H:%M:%S}",
        f"사이트: {config.BASE_URL}/theater?brchNo={branch_no}",
    ]
    for day, showings, matched in reports:
        verdict = "예매 열림 (알림을 보내는 상태)" if matched else "아직 열리지 않음"
        lines += [
            "",
            f"[{day.year}년 {date_label(day)}]",
            f"프로그램의 판정: {verdict}",
            f"극장 전체 상영 {len(showings)}건, 조건에 맞는 상영 {len(matched)}건",
        ]
        if not showings:
            lines.append("  (이 날짜에 올라온 상영이 없습니다)")
        matched_ids = {id(showing) for showing in matched}
        for showing in megabox.sort_showings(showings):
            mark = "[조건 일치]" if id(showing) in matched_ids else "[해당 없음]"
            lines.append(f"  {mark} {megabox.describe(showing)}")
    return subject, "\n".join(lines) + "\n"


def send_report_mail(target, extra_dates):
    """감시 날짜와 추가로 적은 날짜들의 현재 상태를 조회해서 메일로 보냅니다."""
    branch_no = megabox.resolve_branch_no(config.AREA_NAME, config.THEATER_NAME)
    reports = []
    for index, day in enumerate(sorted(set(extra_dates) | {target})):
        if index:
            time.sleep(REPORT_REQUEST_GAP_SECONDS)
        showings, matched = check(branch_no, day)
        reports.append((day, showings, matched))

    subject, body = build_report_mail(branch_no, target, reports)
    print(body, flush=True)
    mailer.send_email(subject, body)
    log("상태 보고 메일을 보냈습니다.")


def main():
    parser = argparse.ArgumentParser(description="메가박스 예매 오픈 알림")
    parser.add_argument("--once", action="store_true", help="1번만 확인하고 결과를 출력합니다")
    parser.add_argument("--test-mail", action="store_true", help="현재 상태를 메일로 보냅니다")
    parser.add_argument("--date", default=config.TARGET_DATE, help="확인할 날짜 (YYYY-MM-DD)")
    parser.add_argument(
        "--report-dates", default="", help="상태 보고 메일에 함께 넣을 날짜들 (YYYY-MM-DD, 쉼표로 구분)"
    )
    args = parser.parse_args()

    target = parse_target_date(args.date)
    extra_dates = [parse_target_date(text) for text in args.report_dates.split(",") if text.strip()]

    try:
        if args.test_mail:
            send_report_mail(target, extra_dates)
        elif args.once:
            run_once(target)
        else:
            if not mail_is_ready():
                return 1
            result = watch(target)
            write_result(result)
            if result == RESULT_MAIL_BROKEN:
                return 1
    except (megabox.MegaboxError, mailer.MailError) as error:
        log(f"오류: {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
