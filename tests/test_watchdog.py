import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config
import ghapi
import mailer
import watchdog

REPO = "someone/megabox-open-alert"
RUN = [{"id": 1, "status": "in_progress"}]
NO_RUN = []


class FakeClock:
    """sleep을 부르면 그만큼 시간이 흐른 것으로 치는 가짜 시계입니다."""

    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class GuardWatchTest(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        patches = [
            mock.patch.object(watchdog.time, "monotonic", self.clock.monotonic),
            mock.patch.object(watchdog.time, "sleep", self.clock.sleep),
            mock.patch.object(watchdog, "log"),
            mock.patch.object(watchdog, "watch_workflow_state", return_value="active"),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.start = mock.patch.object(watchdog, "start_watch").start()
        self.job_running = mock.patch.object(watchdog, "watch_job_is_running", return_value=True).start()
        self.send = mock.patch.object(mailer, "send_email").start()
        self.addCleanup(mock.patch.stopall)
        self.polls = config.RUN_DURATION_MINUTES // config.WATCHDOG_POLL_MINUTES

    def run_with_runs(self, runs):
        with mock.patch.object(watchdog, "active_watch_runs", side_effect=runs):
            return watchdog.guard_watch(REPO, "main")

    def test_does_nothing_while_watch_is_running(self):
        self.assertEqual(self.run_with_runs([RUN] * self.polls), watchdog.RESULT_CONTINUE)
        self.start.assert_not_called()
        self.send.assert_not_called()

    def test_single_miss_is_ignored(self):
        runs = [RUN, NO_RUN, RUN] + [RUN] * self.polls
        self.assertEqual(self.run_with_runs(runs), watchdog.RESULT_CONTINUE)
        self.start.assert_not_called()

    def test_restarts_after_consecutive_misses(self):
        runs = [RUN, NO_RUN, NO_RUN] + [RUN] * self.polls
        self.assertEqual(self.run_with_runs(runs), watchdog.RESULT_CONTINUE)
        self.start.assert_called_once_with(REPO, "main")

    def test_cooldown_limits_restarts_when_watch_keeps_dying(self):
        self.assertEqual(self.run_with_runs([NO_RUN] * self.polls), watchdog.RESULT_CONTINUE)
        minutes = self.polls * config.WATCHDOG_POLL_MINUTES
        most = minutes // config.WATCHDOG_RESTART_COOLDOWN_MINUTES + 1
        self.assertGreaterEqual(self.start.call_count, 2)
        self.assertLessEqual(self.start.call_count, most)

    def test_stops_when_watch_workflow_is_disabled(self):
        with mock.patch.object(watchdog, "watch_workflow_state", return_value="disabled_manually"), \
                mock.patch.object(watchdog, "active_watch_runs") as runs:
            self.assertEqual(watchdog.guard_watch(REPO, "main"), watchdog.RESULT_STOPPED)
        runs.assert_not_called()
        self.start.assert_not_called()

    def test_api_errors_do_not_stop_the_loop(self):
        runs = [watchdog.GithubError("503"), KeyError("workflow_runs"), NO_RUN, NO_RUN] + [RUN] * self.polls
        self.assertEqual(self.run_with_runs(runs), watchdog.RESULT_CONTINUE)
        self.start.assert_called_once()

    def test_failed_restart_is_tried_again_at_next_poll(self):
        self.start.side_effect = [watchdog.GithubError("500"), None]
        runs = [NO_RUN, NO_RUN, NO_RUN] + [RUN] * self.polls
        self.assertEqual(self.run_with_runs(runs), watchdog.RESULT_CONTINUE)
        self.assertEqual(self.start.call_count, 2)

    def test_brief_wait_for_server_is_ignored(self):
        self.job_running.side_effect = [False] + [True] * self.polls
        self.assertEqual(self.run_with_runs([RUN] * self.polls), watchdog.RESULT_CONTINUE)
        self.send.assert_not_called()

    def test_mails_once_when_watch_keeps_waiting_for_server(self):
        self.job_running.return_value = False
        self.assertEqual(self.run_with_runs([RUN] * self.polls), watchdog.RESULT_CONTINUE)
        self.assertEqual(self.send.call_count, 1)
        self.assertIn("서버가 응답하지 않습니다", self.send.call_args.args[0])
        self.start.assert_not_called()

    def test_mails_again_after_server_recovers_and_fails_again(self):
        limit = config.WATCHDOG_WAITING_POLLS_BEFORE_MAIL
        self.job_running.side_effect = [False] * limit + [True] + [False] * limit + [True] * self.polls
        self.assertEqual(self.run_with_runs([RUN] * self.polls), watchdog.RESULT_CONTINUE)
        self.assertEqual(self.send.call_count, 2)

    def test_mail_failure_is_retried_at_next_poll(self):
        self.job_running.return_value = False
        self.send.side_effect = [mailer.MailError("실패"), None] + [None] * self.polls
        self.assertEqual(self.run_with_runs([RUN] * self.polls), watchdog.RESULT_CONTINUE)
        self.assertEqual(self.send.call_count, 2)


class WatchJobTest(unittest.TestCase):
    def jobs(self, *statuses):
        return [{"name": "guard", "status": "completed"}] + [{"name": "watch", "status": s} for s in statuses]

    def test_running_job_is_found(self):
        with mock.patch.object(ghapi, "run_jobs", return_value=self.jobs("in_progress")):
            self.assertTrue(watchdog.watch_job_is_running(REPO, RUN))

    def test_queued_job_is_waiting_for_server(self):
        with mock.patch.object(ghapi, "run_jobs", return_value=self.jobs("queued")):
            self.assertFalse(watchdog.watch_job_is_running(REPO, RUN))

    def test_run_without_watch_job_yet(self):
        with mock.patch.object(ghapi, "run_jobs", return_value=self.jobs()):
            self.assertFalse(watchdog.watch_job_is_running(REPO, RUN))


class GhapiTest(unittest.TestCase):
    def test_active_runs_keeps_runs_that_are_not_completed(self):
        payload = {"workflow_runs": [
            {"id": 3, "status": "in_progress"}, {"id": 2, "status": "queued"}, {"id": 1, "status": "completed"},
        ]}
        with mock.patch.object(ghapi, "github_request", return_value=payload) as request:
            runs = ghapi.active_runs(REPO, "watch.yml")
        self.assertEqual([run["id"] for run in runs], [3, 2])
        self.assertIn("/actions/workflows/watch.yml/runs", request.call_args.args[1])

    def test_dispatch_sends_ref_and_inputs(self):
        with mock.patch.object(ghapi, "github_request") as request:
            ghapi.dispatch(REPO, "watch.yml", "main", {"handoff_from": "42"})
        method, path, body = request.call_args.args
        self.assertEqual(method, "POST")
        self.assertTrue(path.endswith("/actions/workflows/watch.yml/dispatches"))
        self.assertEqual(body, {"ref": "main", "inputs": {"handoff_from": "42"}})

    def test_dispatch_retries_then_succeeds(self):
        with mock.patch.object(ghapi, "dispatch", side_effect=[ghapi.GithubError("502"), None]) as dispatch, \
                mock.patch.object(ghapi.time, "sleep"):
            ghapi.dispatch_with_retry(REPO, "watch.yml", "main")
        self.assertEqual(dispatch.call_count, 2)

    def test_dispatch_gives_up_after_all_attempts(self):
        with mock.patch.object(ghapi, "dispatch", side_effect=ghapi.GithubError("502")) as dispatch, \
                mock.patch.object(ghapi.time, "sleep"):
            with self.assertRaises(ghapi.GithubError):
                ghapi.dispatch_with_retry(REPO, "watch.yml", "main")
        self.assertEqual(dispatch.call_count, ghapi.DISPATCH_ATTEMPTS)

    def test_ensure_running_starts_only_when_nothing_is_active(self):
        with mock.patch.object(ghapi, "set_enabled"), \
                mock.patch.object(ghapi, "dispatch_with_retry") as dispatch:
            with mock.patch.object(ghapi, "active_runs", return_value=[{"id": 1}]):
                self.assertFalse(ghapi.ensure_running(REPO, "watchdog.yml", "main"))
            dispatch.assert_not_called()
            with mock.patch.object(ghapi, "active_runs", return_value=[]):
                self.assertTrue(ghapi.ensure_running(REPO, "watchdog.yml", "main"))
            dispatch.assert_called_once_with(REPO, "watchdog.yml", "main")

    def test_command_line_dispatch_parses_inputs(self):
        with mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": REPO, "GITHUB_REF_NAME": "main"}), \
                mock.patch.object(ghapi, "dispatch_with_retry") as dispatch:
            self.assertEqual(ghapi.main(["dispatch", "watch.yml", "handoff_from=42"]), 0)
        dispatch.assert_called_once_with(REPO, "watch.yml", "main", {"handoff_from": "42"})

    def test_command_line_reports_failure(self):
        with mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": REPO}), \
                mock.patch.object(ghapi, "set_enabled", side_effect=ghapi.GithubError("403")):
            self.assertEqual(ghapi.main(["disable", "watch.yml"]), 1)


if __name__ == "__main__":
    unittest.main()
