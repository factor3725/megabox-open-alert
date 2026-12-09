import json
import os
import sys
import unittest
from datetime import date
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config
import mailer
import main
import megabox

LIST_HTML = """
<div class="theater-place">
  <ul>
    <li><button type="button" class="sel-city">서울
        </button>
      <div class="theater-list"><ul>
        <li data-brch-no="1372"><a href="/theater?brchNo=1372" title="강남 상세보기">강남</a></li>
      </ul></div>
    </li>
    <li><button type="button" class="sel-city">대전/충청/세종
        </button>
      <div class="theater-list"><ul>
        <li><a href="/theater?brchNo=0028" title="대전신세계아트앤사이언스 상세보기">대전신세계아트앤사이언스</a></li>
        <li><a href="/theater?brchNo=0009" title="대전유성 상세보기">대전유성</a></li>
      </ul></div>
    </li>
  </ul>
</div>
"""


def showing(play_date, movie, screen, start="15:45"):
    return {
        "playDe": play_date,
        "movieNm": movie,
        "theabExpoNm": screen,
        "playStartTime": start,
        "playKindNm": "2D Dolby&#40;자막&#41;",
        "restSeatCnt": 67,
        "totSeatCnt": 313,
    }


SHOWINGS = [
    showing("20261222", "어벤져스: 둠스데이", "DOLBY CINEMA [Laser]", "18:50"),
    showing("20261222", "듄: 파트 3", "DOLBY CINEMA [Laser]", "15:45"),
    showing("20261222", "듄: 파트 3", "컴포트 4관 [Laser]_Screen4", "10:00"),
    showing("20261222", "듄: 파트2", "DOLBY CINEMA [Laser]", "09:00"),
    showing("20261221", "듄: 파트 3", "DOLBY CINEMA [Laser]", "12:00"),
]


class ParseBranchNoTest(unittest.TestCase):
    def test_finds_theater_in_area(self):
        self.assertEqual(
            megabox.parse_branch_no(LIST_HTML, "대전/충청/세종", "대전신세계아트앤사이언스"), "0028"
        )

    def test_unknown_theater_lists_candidates(self):
        with self.assertRaises(megabox.MegaboxError) as raised:
            megabox.parse_branch_no(LIST_HTML, "대전/충청/세종", "없는극장")
        self.assertIn("대전유성", str(raised.exception))

    def test_theater_in_other_area_is_not_matched(self):
        with self.assertRaises(megabox.MegaboxError):
            megabox.parse_branch_no(LIST_HTML, "서울", "대전신세계아트앤사이언스")

    def test_unknown_area(self):
        with self.assertRaises(megabox.MegaboxError) as raised:
            megabox.parse_branch_no(LIST_HTML, "화성", "강남")
        self.assertIn("서울", str(raised.exception))

    def test_changed_page_structure(self):
        with self.assertRaises(megabox.MegaboxError):
            megabox.parse_branch_no("<html>점검 중입니다</html>", "서울", "강남")


class ParseScheduleTest(unittest.TestCase):
    def test_unopened_date_is_empty_list(self):
        body = json.dumps({"statCd": 0, "megaMap": {"movieFormList": [], "playDe": "20261222"}})
        self.assertEqual(megabox.parse_schedule(body), [])

    def test_returns_showings(self):
        body = json.dumps({"statCd": 0, "megaMap": {"movieFormList": SHOWINGS}})
        self.assertEqual(len(megabox.parse_schedule(body)), 5)

    def test_not_json(self):
        with self.assertRaises(megabox.MegaboxError):
            megabox.parse_schedule("<html>Access Denied</html>")

    def test_bad_status(self):
        with self.assertRaises(megabox.MegaboxError):
            megabox.parse_schedule(json.dumps({"statCd": -1, "megaMap": {"movieFormList": []}}))

    def test_missing_list(self):
        with self.assertRaises(megabox.MegaboxError):
            megabox.parse_schedule(json.dumps({"statCd": 0, "megaMap": {}}))
        with self.assertRaises(megabox.MegaboxError):
            megabox.parse_schedule(json.dumps({"statCd": 0, "megaMap": None}))


class RequestErrorTest(unittest.TestCase):
    """접속 오류가 어떤 종류든 MegaboxError로 바뀌는지 봅니다."""

    def fetch_with(self, error):
        response = mock.MagicMock()
        response.__enter__.return_value.read.side_effect = error
        with mock.patch("urllib.request.urlopen", return_value=response):
            megabox.fetch_schedule("0028", "20261222")

    def test_incomplete_read(self):
        import http.client
        with self.assertRaises(megabox.MegaboxError):
            self.fetch_with(http.client.IncompleteRead(b"half"))

    def test_bad_status_line(self):
        import http.client
        with self.assertRaises(megabox.MegaboxError):
            self.fetch_with(http.client.BadStatusLine("x"))

    def test_timeout(self):
        with self.assertRaises(megabox.MegaboxError):
            self.fetch_with(TimeoutError("timed out"))


class FindOpenShowingsTest(unittest.TestCase):
    def test_screen_and_movie(self):
        matched = megabox.find_open_showings(SHOWINGS, "20261222", "DOLBY CINEMA", "듄: 파트 3")
        self.assertEqual([item["playStartTime"] for item in matched], ["15:45"])

    def test_ignores_spacing_and_case(self):
        matched = megabox.find_open_showings(SHOWINGS, "20261222", "dolby  cinema", "듄:파트3")
        self.assertEqual(len(matched), 1)

    def test_ignores_punctuation_variants_in_title(self):
        for title in ["듄 파트 3", "듄：파트 3", "듄:파트3", "듄 - 파트 3", "[돌비] 듄: 파트 3 무대인사", "듄&#58; 파트 3"]:
            items = [showing("20261222", title, "DOLBY CINEMA [Laser]")]
            matched = megabox.find_open_showings(items, "20261222", "DOLBY CINEMA", "듄: 파트 3")
            self.assertEqual(len(matched), 1, title)

    def test_non_string_fields_do_not_crash(self):
        items = [showing("20261222", 12345, None)]
        self.assertEqual(megabox.find_open_showings(items, "20261222", "DOLBY CINEMA", "듄"), [])

    def test_other_part_is_not_matched(self):
        matched = megabox.find_open_showings(SHOWINGS, "20261222", "DOLBY CINEMA", "듄: 파트 2")
        self.assertEqual([item["playStartTime"] for item in matched], ["09:00"])

    def test_empty_keywords_match_everything_on_that_date(self):
        matched = megabox.find_open_showings(SHOWINGS, "20261222", "", "")
        self.assertEqual(len(matched), 4)
        self.assertEqual(matched[0]["playStartTime"], "09:00")

    def test_other_dates_are_ignored(self):
        self.assertEqual(megabox.find_open_showings(SHOWINGS, "20261223", "", ""), [])

    def test_nothing_open(self):
        self.assertEqual(megabox.find_open_showings([], "20261222", "DOLBY CINEMA", "듄"), [])

    def test_describe_unescapes_entities(self):
        self.assertIn("2D Dolby(자막)", megabox.describe(SHOWINGS[1]))


class WaitTest(unittest.TestCase):
    def test_wait_stays_inside_jitter_range(self):
        base = config.CHECK_INTERVAL_MINUTES * 60
        waits = [main.next_wait_seconds() for _ in range(2000)]
        self.assertGreaterEqual(min(waits), base - config.JITTER_SECONDS)
        self.assertLessEqual(max(waits), base + config.JITTER_SECONDS)
        self.assertGreater(len({round(wait) for wait in waits}), 10)


class WatchTest(unittest.TestCase):
    """감시 loop를 네트워크와 대기 없이 돌려 봅니다."""

    def setUp(self):
        self.target = date(2026, 12, 22)
        patches = [
            mock.patch.object(main.time, "sleep"),
            mock.patch.object(megabox, "resolve_branch_no", return_value="0028"),
            mock.patch.object(main, "log"),
            mock.patch.object(main, "count_api_check_showings", return_value=30),
            mock.patch.object(mailer, "verify_login"),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.now = mock.patch.object(main, "datetime", wraps=main.datetime).start()
        self.now.now.return_value = main.datetime(2026, 12, 10, 12, 0, tzinfo=main.KST)
        self.addCleanup(mock.patch.stopall)

    def test_sends_one_mail_when_opened(self):
        schedule = [[], [], [SHOWINGS[1]]]
        with mock.patch.object(megabox, "fetch_schedule", side_effect=schedule), \
                mock.patch.object(mailer, "send_email") as send:
            self.assertEqual(main.watch(self.target), main.RESULT_OPENED)
        self.assertEqual(send.call_count, 1)
        subject, body = send.call_args.args
        self.assertIn("12월 22일(화)", subject)
        self.assertIn("15:45", body)

    def test_unrelated_showings_do_not_alert(self):
        with mock.patch.object(megabox, "fetch_schedule", return_value=[SHOWINGS[0], SHOWINGS[2]]), \
                mock.patch.object(mailer, "send_email") as send, \
                mock.patch.object(config, "RUN_DURATION_MINUTES", 0):
            self.assertEqual(main.watch(self.target), main.RESULT_CONTINUE)
        send.assert_not_called()

    def test_expired_after_target_date_sends_notice(self):
        self.now.now.return_value = main.datetime(2026, 12, 23, 0, 5, tzinfo=main.KST)
        with mock.patch.object(megabox, "fetch_schedule") as fetch, \
                mock.patch.object(mailer, "send_email") as send:
            self.assertEqual(main.watch(self.target), main.RESULT_EXPIRED)
        fetch.assert_not_called()
        self.assertEqual(send.call_count, 1)
        self.assertIn("감시를 끝냅니다", send.call_args.args[0])

    def test_expired_even_when_notice_mail_fails(self):
        self.now.now.return_value = main.datetime(2026, 12, 23, 0, 5, tzinfo=main.KST)
        with mock.patch.object(mailer, "send_email", side_effect=mailer.MailError("실패")):
            self.assertEqual(main.watch(self.target), main.RESULT_EXPIRED)

    def test_unexpected_exception_does_not_kill_the_loop(self):
        import http.client
        schedule = [http.client.IncompleteRead(b"x"), KeyError("boom"), [SHOWINGS[1]]]
        with mock.patch.object(megabox, "fetch_schedule", side_effect=schedule), \
                mock.patch.object(mailer, "send_email") as send:
            self.assertEqual(main.watch(self.target), main.RESULT_OPENED)
        self.assertEqual(send.call_count, 1)

    def test_mail_login_rejected_while_open_ends_as_broken(self):
        with mock.patch.object(megabox, "fetch_schedule", return_value=[SHOWINGS[1]]), \
                mock.patch.object(mailer, "send_email", side_effect=mailer.MailAuthError("535")):
            self.assertEqual(main.watch(self.target), main.RESULT_MAIL_BROKEN)

    def test_periodic_login_rejection_ends_as_broken(self):
        with mock.patch.object(config, "MAIL_CHECK_INTERVAL_MINUTES", 0), \
                mock.patch.object(mailer, "verify_login", side_effect=mailer.MailAuthError("535")) as verify, \
                mock.patch.object(megabox, "fetch_schedule", return_value=[]), \
                mock.patch.object(mailer, "send_email") as send:
            self.assertEqual(main.watch(self.target), main.RESULT_MAIL_BROKEN)
        self.assertEqual(verify.call_count, config.MAIL_REJECTION_LIMIT)
        send.assert_not_called()

    def test_periodic_login_network_error_keeps_watching(self):
        with mock.patch.object(config, "MAIL_CHECK_INTERVAL_MINUTES", 0), \
                mock.patch.object(mailer, "verify_login", side_effect=mailer.MailError("timeout")), \
                mock.patch.object(megabox, "fetch_schedule", side_effect=[[], [SHOWINGS[1]]]), \
                mock.patch.object(mailer, "send_email"):
            self.assertEqual(main.watch(self.target), main.RESULT_OPENED)

    def test_empty_api_check_sends_one_warning_and_keeps_watching(self):
        rounds = config.API_CHECK_FAILURE_LIMIT + 3
        schedule = [[]] * rounds + [[SHOWINGS[1]]]
        with mock.patch.object(main, "count_api_check_showings", return_value=0) as api_check, \
                mock.patch.object(megabox, "fetch_schedule", side_effect=schedule), \
                mock.patch.object(mailer, "send_email") as send:
            self.assertEqual(main.watch(self.target), main.RESULT_OPENED)
        subjects = [call.args[0] for call in send.call_args_list]
        self.assertEqual(len(subjects), 2)
        self.assertIn("빈 목록", subjects[0])
        self.assertIn("열렸습니다", subjects[1])
        self.assertEqual(api_check.call_count, rounds + 1)

    def test_api_check_runs_once_per_interval_when_healthy(self):
        with mock.patch.object(megabox, "fetch_schedule", side_effect=[[], [], [], [SHOWINGS[1]]]), \
                mock.patch.object(mailer, "send_email"):
            self.assertEqual(main.watch(self.target), main.RESULT_OPENED)
        self.assertEqual(main.count_api_check_showings.call_count, 1)

    def test_error_mail_once_after_consecutive_failures_then_recovers(self):
        failures = [megabox.MegaboxError("막힘")] * (config.MAX_CONSECUTIVE_FAILURES + 3)
        with mock.patch.object(megabox, "fetch_schedule", side_effect=failures + [[SHOWINGS[1]]]), \
                mock.patch.object(mailer, "send_email") as send:
            self.assertEqual(main.watch(self.target), main.RESULT_OPENED)
        subjects = [call.args[0] for call in send.call_args_list]
        self.assertEqual(len(subjects), 2)
        self.assertIn("오류", subjects[0])
        self.assertIn("열렸습니다", subjects[1])

    def test_retries_when_alert_mail_fails(self):
        with mock.patch.object(megabox, "fetch_schedule", return_value=[SHOWINGS[1]]), \
                mock.patch.object(mailer, "send_email", side_effect=[mailer.MailError("실패"), None]) as send:
            self.assertEqual(main.watch(self.target), main.RESULT_OPENED)
        self.assertEqual(send.call_count, 2)
        main.time.sleep.assert_called_with(main.MAIL_FAILURE_RETRY_SECONDS)


class MailIsReadyTest(unittest.TestCase):
    def setUp(self):
        patches = [
            mock.patch.object(main, "log"),
            mock.patch.object(config, "NAVER_USER", "someone"),
            mock.patch.object(config, "NAVER_APP_PASSWORD", "secret"),
            mock.patch.object(config, "MAIL_TO", "someone@example.com"),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def test_ready_when_login_works(self):
        with mock.patch.object(mailer, "verify_login"):
            self.assertTrue(main.mail_is_ready())

    def test_not_ready_when_login_is_rejected(self):
        with mock.patch.object(mailer, "verify_login", side_effect=mailer.MailAuthError("535")):
            self.assertFalse(main.mail_is_ready())

    def test_ready_when_server_is_temporarily_unreachable(self):
        with mock.patch.object(mailer, "verify_login", side_effect=mailer.MailError("timeout")):
            self.assertTrue(main.mail_is_ready())

    def test_not_ready_when_settings_are_empty(self):
        with mock.patch.object(config, "MAIL_TO", ""), \
                mock.patch.object(mailer, "verify_login") as verify:
            self.assertFalse(main.mail_is_ready())
        verify.assert_not_called()

    def test_verify_login_maps_rejected_password(self):
        error = mailer.smtplib.SMTPAuthenticationError(535, b"not accepted")
        with mock.patch.object(mailer.smtplib, "SMTP_SSL") as smtp_ssl:
            smtp_ssl.return_value.login.side_effect = error
            with self.assertRaises(mailer.MailAuthError):
                mailer.verify_login()


class SendEmailTest(unittest.TestCase):
    def setUp(self):
        patches = [
            mock.patch.object(config, "NAVER_USER", "someone"),
            mock.patch.object(config, "NAVER_APP_PASSWORD", "secret"),
            mock.patch.object(config, "MAIL_TO", "someone@example.com"),
            mock.patch.object(mailer.time, "sleep"),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.smtp_ssl = mock.patch.object(mailer.smtplib, "SMTP_SSL").start()
        self.addCleanup(mock.patch.stopall)
        self.smtp = self.smtp_ssl.return_value
        self.smtp.send_message.return_value = {}

    def test_sends_with_required_headers(self):
        mailer.send_email("제목", "본문")
        message = self.smtp.send_message.call_args.args[0]
        self.assertEqual(message["From"], "someone@naver.com")
        self.assertEqual(message["To"], "someone@example.com")
        self.assertTrue(message["Date"])
        self.assertTrue(message["Message-ID"])

    def test_error_while_closing_does_not_resend(self):
        self.smtp.quit.side_effect = mailer.smtplib.SMTPServerDisconnected("closed")
        mailer.send_email("제목", "본문")
        self.assertEqual(self.smtp.send_message.call_count, 1)

    def test_retries_connection_errors_then_fails(self):
        self.smtp.send_message.side_effect = OSError("reset")
        with self.assertRaises(mailer.MailError):
            mailer.send_email("제목", "본문")
        self.assertEqual(self.smtp.send_message.call_count, config.MAIL_RETRY_COUNT)

    def test_rejected_login_is_not_retried(self):
        self.smtp.login.side_effect = mailer.smtplib.SMTPAuthenticationError(535, b"no")
        with self.assertRaises(mailer.MailAuthError):
            mailer.send_email("제목", "본문")
        self.assertEqual(self.smtp.login.call_count, 1)
        self.smtp.send_message.assert_not_called()

    def test_refused_recipient_is_an_error(self):
        self.smtp.send_message.return_value = {"someone@example.com": (550, b"no")}
        with self.assertRaises(mailer.MailError):
            mailer.send_email("제목", "본문")


class ReportMailTest(unittest.TestCase):
    def test_report_lists_every_showing_with_verdict(self):
        day = date(2026, 12, 22)
        showings = SHOWINGS[:4]
        matched = megabox.find_open_showings(showings, "20261222", "DOLBY CINEMA", "듄: 파트 3")
        closed_day = date(2026, 12, 23)
        subject, body = main.build_report_mail("0028", day, [(day, showings, matched), (closed_day, [], [])])
        self.assertIn("현재 상태 보고", subject)
        self.assertIn("예매 열림", body)
        self.assertIn("아직 열리지 않음", body)
        self.assertEqual(body.count("[조건 일치]"), 1)
        self.assertEqual(body.count("[해당 없음]"), 3)
        self.assertIn("[조건 일치] 15:45 듄: 파트 3 / DOLBY CINEMA [Laser]", body)


if __name__ == "__main__":
    unittest.main()
