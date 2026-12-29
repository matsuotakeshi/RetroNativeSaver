"""Focused independent tile observation and failure policy tests."""

from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from scheduler_observation import record_slot_failure


class SchedulerObservationTests(unittest.TestCase):
    def test_whitelist_suppresses_only_durable_failure(self):
        record = {"index": 1, "pick": ({"id": "pc98", "name": "PC98"}, Path("game.zip"))}
        api = SimpleNamespace(
            _rom_in_name_map=Mock(return_value=True), _record_persistent_rom_failure=Mock()
        )
        banned, suspended, failures = set(), set(), {}
        args = dict(
            api=api,
            cfg={"session_system_crash_limit": 1},
            banned=banned,
            failures=failures,
            suspended=suspended,
            persistent_failure=lambda snapshot, code: True,
            white={"PC98": ["game.zip"]},
            state={},
            state_path="state",
            session="session",
        )
        record_slot_failure(record, {"phase": "RUN_ENTER"}, "native", 0xC0000005, **args)
        self.assertEqual(banned, {("pc98", "game.zip")})
        self.assertEqual(suspended, {"PC98"})
        self.assertEqual(failures, {"PC98": 1})
        api._record_persistent_rom_failure.assert_not_called()
        api._rom_in_name_map.return_value = False
        record_slot_failure(record, {"phase": "RUN_ENTER"}, "native", 0xC0000005, **args)
        api._record_persistent_rom_failure.assert_called_once_with(
            {}, "state", "session", 2, "PC98", "game.zip", "RUN_ENTER", "native"
        )
        self.assertEqual(failures, {"PC98": 2})


if __name__ == "__main__":
    unittest.main()
