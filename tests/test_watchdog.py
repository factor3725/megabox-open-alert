import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config
import watchdog

REPO = "someone/megabox-open-alert"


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
        self.addCleanup(mock.patch.stopall)
        self.polls = config.RUN_DURATION_MINUTES // config.WATCHDOG_POLL_MINUTES

    def run_with_counts(self, counts):
        with mock.patch.object(watchdog, "active_watch_run_count", side_effect=counts):
            return watchdog.guard_watch(REPO, "main")

    def test_does_nothing_while_watch_is_running(self):
        self.assertEqual(self.run_with_counts([1] * self.polls), watchdog.RESULT_CONTINUE)
        self.start.assert_not_called()

    def test_single_miss_is_ignored(self):
        counts = [1, 0, 1] + [1] * self.polls
        self.assertEqual(self.run_with_counts(counts), watchdog.RESULT_CONTINUE)
        self.start.assert_not_called()

    def test_restarts_after_consecutive_misses(self):
        counts = [1, 0, 0] + [1] * self.polls
        self.assertEqual(self.run_with_counts(counts), watchdog.RESULT_CONTINUE)
        self.start.assert_called_once_with(REPO, "main")

    def test_cooldown_limits_restarts_when_watch_keeps_dying(self):
        self.assertEqual(self.run_with_counts([0] * self.polls), watchdog.RESULT_CONTINUE)
        minutes = self.polls * config.WATCHDOG_POLL_MINUTES
        most = minutes // config.WATCHDOG_RESTART_COOLDOWN_MINUTES + 1
        self.assertGreaterEqual(self.start.call_count, 2)
        self.assertLessEqual(self.start.call_count, most)

    def test_stops_when_watch_workflow_is_disabled(self):
        with mock.patch.object(watchdog, "watch_workflow_state", return_value="disabled_manually"), \
                mock.patch.object(watchdog, "active_watch_run_count") as count:
            self.assertEqual(watchdog.guard_watch(REPO, "main"), watchdog.RESULT_STOPPED)
        count.assert_not_called()
        self.start.assert_not_called()

    def test_api_errors_do_not_stop_the_loop(self):
        counts = [watchdog.GithubError("503"), KeyError("workflow_runs"), 0, 0] + [1] * self.polls
        self.assertEqual(self.run_with_counts(counts), watchdog.RESULT_CONTINUE)
        self.start.assert_called_once()

    def test_failed_restart_is_tried_again_at_next_poll(self):
        self.start.side_effect = [watchdog.GithubError("500"), None]
        counts = [0, 0, 0] + [1] * self.polls
        self.assertEqual(self.run_with_counts(counts), watchdog.RESULT_CONTINUE)
        self.assertEqual(self.start.call_count, 2)


class ActiveRunCountTest(unittest.TestCase):
    def test_counts_runs_that_are_not_completed(self):
        payload = {"workflow_runs": [
            {"status": "in_progress"}, {"status": "queued"}, {"status": "completed"}, {"status": "completed"},
        ]}
        with mock.patch.object(watchdog, "github_request", return_value=payload) as request:
            self.assertEqual(watchdog.active_watch_run_count(REPO), 2)
        self.assertIn("/actions/workflows/watch.yml/runs", request.call_args.args[1])

    def test_start_watch_dispatches_on_ref(self):
        with mock.patch.object(watchdog, "github_request") as request:
            watchdog.start_watch(REPO, "main")
        method, path, body = request.call_args.args
        self.assertEqual(method, "POST")
        self.assertTrue(path.endswith("/actions/workflows/watch.yml/dispatches"))
        self.assertEqual(body, {"ref": "main"})


if __name__ == "__main__":
    unittest.main()
