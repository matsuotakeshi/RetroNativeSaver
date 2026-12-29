"""Preparation before core construction must preserve failure and timing boundaries."""

from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from startup_preparation import prepare_attempt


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


if __name__ == "__main__":
    unittest.main()
