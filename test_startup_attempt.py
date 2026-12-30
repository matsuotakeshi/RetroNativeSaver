"""Preparation before core construction must preserve failure and timing boundaries."""

from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from startup_preparation import prepare_attempt
from slot_startup import start_slot_with_retry


class StartupAttemptTests(unittest.TestCase):
    def run_attempt(self, single=False, failure=None):
        events = []
        source, copy, rom, slot = map(Path, ("core.dll", "copy.dll", "game.rom", "slot"))
        prepared = Path("slot/content.rom")
        environment = (Path("system"), Path("save"), Path("assets"), {"option": "value"})
        file_copy = SimpleNamespace(copy2=Mock())
        rom_prepare = Mock(return_value=prepared)
        resolve_path = Mock()

        def measure(name, fn, *args):
            events.append(name)
            if name == failure:
                raise OSError("injected failure")
            return fn(*args)

        def run():
            return prepare_attempt(
                {"id": "test"},
                {},
                source,
                copy,
                rom,
                slot,
                2,
                "test",
                single_core_process=single,
                file_copy=file_copy,
                rom_prepare=rom_prepare,
                resolve_path=resolve_path,
                measure=measure,
            )

        with patch("startup_preparation.prepare_environment", return_value=environment) as env:
            if failure is None:
                self.assertEqual(run(), (source if single else copy, prepared, *environment))
                if single:
                    file_copy.copy2.assert_not_called()
                else:
                    file_copy.copy2.assert_called_once_with(source, copy)
                rom_prepare.assert_called_once_with({"id": "test"}, rom, slot)
                env.assert_called_once_with({"id": "test"}, {}, slot, 2, "test", resolve_path)
            else:
                with self.assertRaisesRegex(OSError, "injected failure"):
                    run()
                if failure != "environment_prepare":
                    env.assert_not_called()
                if failure == "core_copy":
                    rom_prepare.assert_not_called()
        return events

    def test_prepare_order_with_and_without_copy(self):
        self.assertEqual(self.run_attempt(), ["core_copy", "rom_prepare", "environment_prepare"])
        self.assertEqual(self.run_attempt(single=True), ["rom_prepare", "environment_prepare"])

    def test_each_prepare_failure_stops_later_operations(self):
        phases = ["core_copy", "rom_prepare", "environment_prepare"]
        for i, phase in enumerate(phases):
            with self.subTest(phase=phase):
                self.assertEqual(self.run_attempt(failure=phase), phases[: i + 1])


class SlotStartupLifetimeTests(unittest.TestCase):
    def exercise(self, failure):
        system = {"id": "test", "name": "Test"}
        bad, good = Path("bad.rom"), Path("good.rom")
        events = []
        failed = set()
        first = SimpleNamespace(
            initialize=Mock(),
            load_game=Mock(return_value="av1"),
            close=Mock(side_effect=lambda: events.append("close1")),
        )
        second = SimpleNamespace(
            initialize=Mock(),
            load_game=Mock(return_value="av2"),
            close=Mock(side_effect=lambda: events.append("close2")),
        )
        if failure == "native":
            first.load_game.side_effect = OSError("native")
        paths = (Path("source.dll"), Path("slot.dll"), Path("slot"))
        prepared = (Path("slot.dll"), Path("actual.rom"), None, None, None, {})
        record = Mock(side_effect=[RuntimeError("record"), None] if failure == "record" else None)
        prepare_paths = Mock(return_value=paths)
        if failure == "path":
            prepare_paths.side_effect = PermissionError("path")
        trace = Mock(side_effect=lambda phase, **kw: events.append(phase))
        with (
            patch("startup_preparation.prepare_core_paths", prepare_paths),
            patch("startup_preparation.prepare_attempt", return_value=prepared),
            patch("startup_preparation.create_configured_core", side_effect=[first, second]),
            patch("startup_preparation.apply_loaded_core_settings"),
            patch("slot_selection.record_retry_success", record),
            patch("startup_timing.point"),
            patch("startup_timing.measure", side_effect=lambda _name, fn, *args: fn(*args)),
            patch("core_lifecycle.ensure_no_retained_resources"),
        ):
            args = (0, system, bad, [system], {"test": [bad, good]}, {}, Path("tmp"), failed)
            kwargs = dict(
                max_attempts=2,
                worker_mode=True,
                favorite_retries=[(system, bad), (system, good)],
                app_dir=Path("."),
                core_factory=Mock(),
                file_copy=Mock(),
                runtime_trace=trace,
                rom_prepare=Mock(),
                resolve_path=Mock(),
                access_violation=lambda exc: isinstance(exc, OSError),
                recycle_worker=Mock(side_effect=AssertionError("unexpected recycle")),
            )
            if failure == "path":
                with self.assertRaisesRegex(PermissionError, "path"):
                    start_slot_with_retry(*args, **kwargs)
                self.assertEqual(events, [])
                self.assertEqual(failed, set())
                record.assert_not_called()
                first.close.assert_not_called()
                return
            result = start_slot_with_retry(*args, **kwargs)
        self.assertIs(result[0], second)
        self.assertEqual(result[1:], ("av2", system, good))
        self.assertEqual(failed, {str(bad)})
        first.close.assert_called_once()
        second.close.assert_not_called()
        failure_trace = (
            ["START_RETURN", "START_FAILED"] if failure == "record" else ["START_NATIVE_FAULT"]
        )
        self.assertEqual(
            events,
            [
                "START_ENTER",
                *failure_trace,
                "START_CLOSE_ENTER",
                "close1",
                "START_ENTER",
                "START_RETURN",
            ],
        )

    def test_record_failure_releases_constructed_core_before_retry(self):
        self.exercise("record")

    def test_native_load_failure_keeps_core_for_cleanup_and_retry(self):
        self.exercise("native")

    def test_path_exception_remains_outside_retry_exception_boundary(self):
        self.exercise("path")


if __name__ == "__main__":
    unittest.main()
