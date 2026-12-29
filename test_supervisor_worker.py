"""Focused worker launch and exit observation integration tests."""

from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from supervisor_worker import (
    drain_initial_power,
    observe_worker_exit,
    prepare_worker_launch,
    watch_worker,
    WorkerMonitorResult,
    worker_exit_code,
)


class SupervisorWorkerTests(unittest.TestCase):
    def test_launch_generation_preserves_environment_and_order(self):
        events = []
        original = {"KEEP": "value", "TRACE": "inherited"}
        workspace = SimpleNamespace(
            path=Path("generation"),
            apply=lambda env: events.append("workspace") or env.update(WORKSPACE="yes"),
        )
        config = SimpleNamespace(
            apply=lambda env: events.append(("config", env["RNS_SLOT_SESSION_ID"]))
        )
        channel = SimpleNamespace(apply=lambda env: events.append("channel"))

        def apply_safety(env, quarantine, disabled):
            events.append(("safety", quarantine, disabled, env["TRACE"]))

        safety = SimpleNamespace(
            persistent_session_id="session", apply_session_environment=apply_safety
        )
        cmd, env = prepare_worker_launch(
            ["/s"],
            workspace,
            ({"rom"}, {"system"}, {}),
            safety,
            config,
            channel,
            "new-trace",
            entry_file="native_saver.py",
            sys=SimpleNamespace(executable="python.exe", frozen=False),
            os=SimpleNamespace(environ=original, getpid=lambda: 17),
            write_presentation_state=lambda path, *state, **kw: events.append(
                ("presentation", path, state, kw)
            ),
            RUNTIME_TRACE_ENV="TRACE",
            SESSION_QUARANTINE_ENV="QUARANTINE",
            SESSION_DISABLED_SYSTEMS_ENV="DISABLED",
        )
        self.assertEqual(
            cmd, ["python.exe", "-u", str(Path("native_saver.py").resolve()), "--worker", "/s"]
        )
        self.assertEqual(original, {"KEEP": "value", "TRACE": "inherited"})
        self.assertEqual(env["WORKSPACE"], "yes")
        self.assertEqual(
            events,
            [
                "workspace",
                ("presentation", workspace.path, ({"rom"}, {"system"}, {}), {"pid": 0}),
                ("config", "session"),
                "channel",
                ("safety", "QUARANTINE", "DISABLED", "new-trace"),
            ],
        )

    def test_initial_power_wait_stops_on_notification_or_deadline(self):
        for reason in ("power_idle", "should_close", "deadline", "absent"):
            with self.subTest(reason=reason):
                backdrop = Mock(power_idle=False, should_close=False)
                clock, point = Mock(), Mock()
                clock.monotonic.side_effect = [0.0, 0.1, 0.6 if reason == "deadline" else 0.2]
                if reason in ("power_idle", "should_close"):
                    backdrop.pump.side_effect = lambda: setattr(backdrop, reason, True)
                drain_initial_power(
                    None if reason == "absent" else backdrop, clock=clock, point=point
                )
                if reason == "absent":
                    backdrop.pump.assert_not_called()
                    point.assert_not_called()
                    clock.monotonic.assert_not_called()
                else:
                    backdrop.pump.assert_called_once_with()
                    clock.sleep.assert_called_once_with(0.01)
                    self.assertEqual(
                        [call.args for call in point.call_args_list],
                        [("initial_power_wait_begin",), ("initial_power_wait_end",)],
                    )

    def test_monitor_power_precedes_close_and_watchdog(self):
        proc = Mock(pid=12)
        proc.poll.return_value = None
        backdrop = Mock(power_idle=True, should_close=True)
        watchdog, log, clock = Mock(), Mock(), Mock()
        result = watch_worker(
            proc, backdrop, watchdog, "trace", log_runtime_trace_snapshot=log, clock=clock
        )
        self.assertIs(result, WorkerMonitorResult.POWER_IDLE)
        backdrop.pump.assert_called_once_with()
        watchdog.check.assert_not_called()
        log.assert_not_called()
        clock.sleep.assert_not_called()
        proc.kill.assert_not_called()

    def test_monitor_manual_close_captures_trace_before_return(self):
        proc = Mock(pid=12)
        proc.poll.return_value = None
        backdrop = Mock(power_idle=False, should_close=True, exit_reason="input")
        watchdog, log, clock = Mock(), Mock(), Mock()
        result = watch_worker(
            proc, backdrop, watchdog, "trace", log_runtime_trace_snapshot=log, clock=clock
        )
        self.assertIs(result, WorkerMonitorResult.CLOSED)
        log.assert_called_once_with("trace", 12, "supervisor-input")
        watchdog.check.assert_not_called()
        proc.kill.assert_not_called()

    def test_monitor_watchdog_and_natural_exit(self):
        for failed in (False, True):
            with self.subTest(failed=failed):
                proc = Mock(pid=12)
                proc.poll.side_effect = [None, 0]
                watchdog, log, clock = Mock(), Mock(), Mock()
                clock.monotonic.return_value = 23
                watchdog.check.return_value = int(failed)
                result = watch_worker(
                    proc, None, watchdog, "trace", log_runtime_trace_snapshot=log, clock=clock
                )
                self.assertIs(
                    result,
                    WorkerMonitorResult.WATCHDOG_FAILED if failed else WorkerMonitorResult.EXITED,
                )
                watchdog.check.assert_called_once_with(proc, 23, "trace")
                if failed:
                    clock.sleep.assert_not_called()
                else:
                    clock.sleep.assert_called_once_with(0.025)
                log.assert_not_called()
                proc.kill.assert_not_called()

    def test_exit_code_preserves_restart_budget_and_terminal_status(self):
        from runtime_policy import RestartBudget

        budget = RestartBudget()
        watchdog = SimpleNamespace(watchdog_triggered=False)
        crash = -1073741819

        def decision(code, phase=None):
            return worker_exit_code(
                code,
                code & 0xFFFFFFFF,
                {"phase": phase},
                watchdog,
                {0xC0000005},
                budget,
                restart_exit_code=75,
            )

        self.assertIsNone(decision(crash))
        self.assertEqual(budget.failures, 1)
        self.assertIsNone(decision(75, "CYCLE_SWITCH"))
        self.assertEqual(budget.failures, 0)
        watchdog.watchdog_triggered = True
        self.assertIsNone(decision(75, "CYCLE_SWITCH"))
        self.assertIsNone(decision(crash))
        self.assertEqual(decision(crash), 1)
        self.assertEqual(budget.failures, 3)
        self.assertEqual(decision(76), 76)
        self.assertEqual(decision(0), 0)
        self.assertEqual(budget.failures, 3)

    def test_exit_observation_falls_back_and_records_before_repaint(self):
        events = []
        snapshot = {"phase": "RUN_ENTER", "system": "A", "rom": "game"}
        safety = SimpleNamespace(
            record_runtime_failure=lambda value, triggered: events.append(
                ("failure", value, triggered)
            )
        )
        backdrop = SimpleNamespace(
            should_close=False,
            begin_composite=lambda: events.append("begin"),
            present=lambda: events.append("present"),
            pump=lambda: events.append("pump"),
        )
        crash_codes = {0xC0000005}
        log_trace = Mock(return_value=None)
        result = observe_worker_exit(
            SimpleNamespace(returncode=-1073741819, pid=11),
            SimpleNamespace(watchdog_triggered=True, watchdog_snapshot=snapshot),
            "mapping",
            {},
            safety,
            backdrop,
            log_runtime_trace_snapshot=log_trace,
            NATIVE_CRASH_CODES=crash_codes,
            controls_enabled=lambda cfg: False,
        )
        self.assertEqual(result, (-1073741819, 0xC0000005, snapshot, crash_codes))
        self.assertIs(result[2], snapshot)
        log_trace.assert_called_once_with("mapping", 11, "exit=0xC0000005")
        self.assertEqual(events, [("failure", snapshot, True), "begin", "present", "pump"])


if __name__ == "__main__":
    unittest.main()
