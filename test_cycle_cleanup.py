"""Cycle cleanup preserves worker recycle and reverse-release guarantees."""

from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from cycle_cleanup import close_cycle


class RecycleRequested(Exception):
    pass


class CycleCleanupTests(unittest.TestCase):
    def test_isolated_core_skips_close_and_other_core_releases(self):
        cores = [SimpleNamespace(close=Mock()), SimpleNamespace(close=Mock())]
        cores[1]._skip_inprocess_close = True
        win = SimpleNamespace(should_close=False, begin_composite=Mock(), present=Mock())
        traces = []

        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / "cycle"
            folder.mkdir()
            close_cycle(
                cores,
                [("A", "a")],
                win,
                4,
                folder,
                True,
                write_runtime_trace=lambda phase, **kw: traces.append((phase, kw["slot"])),
                hard_exit_process=Mock(side_effect=AssertionError("unexpected recycle")),
                WORKER_RESTART_EXIT_CODE=75,
            )
            self.assertFalse(folder.exists())
        cores[1].close.assert_not_called()
        cores[0].close.assert_called_once_with()
        win.begin_composite.assert_called_once_with()
        win.present.assert_called_once_with()
        self.assertEqual(
            traces,
            [("CLOSE_ENTER", 2), ("CLOSE_SKIPPED", 2), ("CLOSE_ENTER", 1), ("CLOSE_RETURN", 1)],
        )

    def test_incomplete_close_requests_recycle_before_other_slots_or_cleanup(self):
        cores = [SimpleNamespace(close=Mock()), SimpleNamespace(close=Mock())]
        cores[1]._cleanup_requires_recycle = True
        win = SimpleNamespace(should_close=True, begin_composite=Mock(), present=Mock())
        exit_process = Mock(side_effect=RecycleRequested)
        traces = []
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / "cycle"
            folder.mkdir()
            with (
                patch("core_lifecycle.ensure_no_retained_resources") as ensure,
                self.assertRaises(RecycleRequested),
            ):
                close_cycle(
                    cores,
                    [],
                    win,
                    1,
                    folder,
                    True,
                    write_runtime_trace=lambda phase, **kw: traces.append((phase, kw["slot"])),
                    hard_exit_process=exit_process,
                    WORKER_RESTART_EXIT_CODE=75,
                )
            self.assertTrue(folder.exists())
            ensure.assert_not_called()
        exit_process.assert_called_once_with(75)
        cores[1].close.assert_called_once_with()
        cores[0].close.assert_not_called()
        win.present.assert_not_called()
        self.assertEqual(traces, [("CLOSE_EXIT_ENTER", 2), ("CLOSE_INCOMPLETE", 2)])

    def test_native_fault_after_close_exception_recycles_before_other_slots(self):
        cores = [
            SimpleNamespace(close=Mock()),
            SimpleNamespace(
                close=Mock(side_effect=OSError("fault")), _native_fault_during_close=True
            ),
        ]
        win = SimpleNamespace(should_close=False, begin_composite=Mock(), present=Mock())
        exit_process = Mock(side_effect=RecycleRequested)
        traces = []
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / "cycle"
            folder.mkdir()
            with (
                patch("core_lifecycle.ensure_no_retained_resources") as ensure,
                self.assertRaises(RecycleRequested),
            ):
                close_cycle(
                    cores,
                    [("A", "a"), ("B", "b")],
                    win,
                    7,
                    folder,
                    True,
                    write_runtime_trace=lambda phase, **kw: traces.append((phase, kw)),
                    hard_exit_process=exit_process,
                    WORKER_RESTART_EXIT_CODE=75,
                )
            self.assertTrue(folder.exists())
            ensure.assert_not_called()
        exit_process.assert_called_once_with(75)
        cores[0].close.assert_not_called()
        win.present.assert_not_called()
        self.assertEqual(
            traces,
            [
                (phase, dict(cycle=7, slot=2, system="B", rom="b"))
                for phase in ("CLOSE_ENTER", "CLOSE_EXCEPTION", "CLOSE_NATIVE_FAULT")
            ],
        )

    def test_close_exception_without_recycle_finishes_remaining_slots(self):
        cores = [
            SimpleNamespace(close=Mock()),
            SimpleNamespace(close=Mock(side_effect=OSError("close failed"))),
        ]
        win = SimpleNamespace(should_close=False, begin_composite=Mock(), present=Mock())
        traces = []
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / "cycle"
            folder.mkdir()
            close_cycle(
                cores,
                [("A", "a"), ("B", "b")],
                win,
                5,
                folder,
                True,
                write_runtime_trace=lambda phase, **kw: traces.append((phase, kw["slot"])),
                hard_exit_process=Mock(side_effect=AssertionError("unexpected recycle")),
                WORKER_RESTART_EXIT_CODE=75,
            )
            self.assertFalse(folder.exists())
        cores[0].close.assert_called_once_with()
        win.present.assert_called_once_with()
        self.assertEqual(
            traces,
            [
                ("CLOSE_ENTER", 2),
                ("CLOSE_EXCEPTION", 2),
                ("CLOSE_RETURN", 2),
                ("CLOSE_ENTER", 1),
                ("CLOSE_RETURN", 1),
            ],
        )


if __name__ == "__main__":
    unittest.main()
