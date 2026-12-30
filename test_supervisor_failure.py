import ast
import contextlib
import copy
import io
from pathlib import Path
import unittest
from unittest.mock import patch
import supervisor_safety
from supervisor_safety import SupervisorSafety
import runtime_policy
from rom_list_policy import _rom_in_name_map

ROOT = Path(__file__).parent
OLD = (ROOT / "tests_fixtures/legacy_supervisor_v091.py").read_text(encoding="utf-8")
NEW = (ROOT / "native_saver.py").read_text(encoding="utf-8")


def supervisor(text):
    return next(n for n in ast.parse(text).body if getattr(n, "name", "") == "supervisor_main")


def legacy_classifier():
    node = next(n for n in ast.parse(OLD).body if getattr(n, "name", "") == "classify")
    ns = {"_is_session_runtime_crash": runtime_policy._is_session_runtime_crash}
    exec(compile(ast.Module(body=[node], type_ignores=[]), "<legacy classification>", "exec"), ns)
    return ns["classify"]


def record_node(old):
    return next(
        n for n in ast.parse(OLD).body if getattr(n, "name", "") == "record_runtime_failure"
    )


class SupervisorFailureTests(unittest.TestCase):
    def test_classification_matrix(self):
        old = legacy_classifier()
        phases = (
            "",
            "RUN_ENTER",
            "RUN_EXCEPTION",
            "START_ENTER",
            "START_FAILED",
            "START_NATIVE_FAULT",
            "SLOT_RUNNING",
            "WAIT_FRAME",
            "SLOT_COMPLETE",
            "RUN_ENTER ",
        )
        for phase in phases:
            for code in (0, 75, 76, 1, 0xC0000005, 0xC000001D, 0xC0000409, 0xC0000374):
                for watchdog in (False, True):
                    snap = {"phase": phase}
                    self.assertEqual(
                        old(snap, code, watchdog, runtime_policy.NATIVE_CRASH_CODES),
                        runtime_policy.worker_runtime_failure(
                            snap, code, watchdog, runtime_policy.NATIVE_CRASH_CODES
                        ),
                    )
        for snap in (None, {}, {"phase": None}):
            for watchdog in (False, True):
                self.assertEqual(
                    old(snap, 0, watchdog, set()),
                    runtime_policy.worker_runtime_failure(snap, 0, watchdog, set()),
                )

    def compare(self, sequence, options=None, reply=(1, False, False), fail=False):
        results = []
        for old in (True, False):
            ns = dict(
                session_crash_counts={},
                session_quarantine={},
                session_disabled_systems=set(),
                session_system_crash_limit=3,
                session_rom_quarantine_enabled=True,
                persistent_rom_whitelist_enabled=True,
                persistent_whitelisted={},
                persistent_rom_blacklist_enabled=True,
                persistent_rom_state={},
                persistent_rom_blacklist_path="state.json",
                persistent_session_id="session",
                persistent_rom_blacklist_threshold_sessions=2,
                _rom_in_name_map=_rom_in_name_map,
            )
            ns.update(copy.deepcopy(options or {}))
            calls = []

            def save(state, *args):
                calls.append(copy.deepcopy(args))
                if fail:
                    raise OSError("write failure")
                state["last"] = args
                return reply

            ns["_record_persistent_rom_failure"] = save
            if old:
                exec(
                    compile(
                        ast.Module(body=[record_node(True)], type_ignores=[]),
                        "<record failure>",
                        "exec",
                    ),
                    ns,
                )
                record = ns["record_runtime_failure"]
            else:
                safety = SupervisorSafety.__new__(SupervisorSafety)
                safety.__dict__.update(ns)
                record = safety.record_runtime_failure
            log = io.StringIO()
            errors = []
            with (
                contextlib.redirect_stdout(log),
                patch.object(supervisor_safety, "_record_persistent_rom_failure", save),
            ):
                for snapshot, watchdog in sequence:
                    try:
                        record(snapshot, watchdog)
                        errors.append(None)
                    except Exception as exc:
                        errors.append((type(exc).__name__, str(exc)))
            states = {
                name: ns[name]
                for name in (
                    "session_crash_counts",
                    "session_quarantine",
                    "session_disabled_systems",
                    "persistent_rom_state",
                )
            }
            results.append((states, calls, errors, log.getvalue()))
        self.assertEqual(*results)
        return results[1]

    def test_repeated_failure_quarantine_and_suspend(self):
        snap = {"system": " A ", "rom": " game.zip ", "phase": " RUN_ENTER "}
        r = self.compare([(snap, False)] * 4)
        self.assertEqual(r[0]["session_crash_counts"], {"A": 4})
        self.assertEqual(r[0]["session_quarantine"], {"A": {"game.zip"}})
        self.assertEqual(r[0]["session_disabled_systems"], {"A"})
        self.assertEqual(r[3].count("SYSTEM SUSPENDED"), 1)
        self.assertEqual(r[3].count("ROM quarantined"), 1)

    def test_whitelist_protects_evidence_but_not_session(self):
        r = self.compare(
            [({"system": "A", "rom": "game.zip", "phase": "RUN_ENTER"}, False)],
            {"persistent_whitelisted": {"a": {"GAME.ZIP"}}},
        )
        self.assertEqual(r[1], [])
        self.assertEqual(r[0]["session_quarantine"], {"A": {"game.zip"}})
        self.assertIn("WHITELIST protects", r[3])

    def test_config_flags_missing_names_and_hang(self):
        for quarantine in (False, True):
            for black in (False, True):
                for white in (False, True):
                    for snap in (
                        {},
                        {"system": "A"},
                        {"system": "", "rom": "x"},
                        {"system": "A", "rom": "x", "phase": "START_ENTER"},
                    ):
                        self.compare(
                            [(snap, True)],
                            dict(
                                session_rom_quarantine_enabled=quarantine,
                                persistent_rom_blacklist_enabled=black,
                                persistent_rom_whitelist_enabled=white,
                                persistent_whitelisted={"A": {"x"}},
                            ),
                        )

    def test_evidence_result_logs(self):
        for reply in ((1, False, False), (2, True, False), (2, False, True), (2, True, True)):
            self.compare([({"system": "A", "rom": "x", "phase": "RUN_ENTER"}, False)], reply=reply)

    def test_mixed_systems_and_whitelist_keep_separate_session_state(self):
        sequence = [
            ({"system": "A", "rom": "safe.zip", "phase": "START_ENTER"}, True),
            ({"system": "B", "rom": "bad.zip", "phase": "RUN_ENTER"}, False),
            ({"system": "A", "rom": "other.zip", "phase": "RUN_ENTER"}, False),
        ]
        result = self.compare(
            sequence,
            {
                "session_system_crash_limit": 2,
                "persistent_whitelisted": {"A": {"safe.zip"}},
            },
        )
        state, calls, errors, log = result
        self.assertEqual(state["session_crash_counts"], {"A": 2, "B": 1})
        self.assertEqual(
            state["session_quarantine"], {"A": {"safe.zip", "other.zip"}, "B": {"bad.zip"}}
        )
        self.assertEqual(state["session_disabled_systems"], {"A"})
        self.assertEqual([call[3:5] for call in calls], [("B", "bad.zip"), ("A", "other.zip")])
        self.assertEqual(errors, [None, None, None])
        self.assertLess(log.index("WHITELIST protects"), log.index("SYSTEM SUSPENDED"))

    def test_record_failure_keeps_partial_state(self):
        r = self.compare(
            [({"system": "A", "rom": "x", "phase": "RUN_ENTER"}, False)],
            {"session_system_crash_limit": 1},
            fail=True,
        )
        self.assertEqual(r[2], [("OSError", "write failure")])
        self.assertEqual(r[0]["session_crash_counts"], {"A": 1})
        self.assertEqual(r[0]["session_quarantine"], {"A": {"x"}})
        self.assertEqual(r[0]["session_disabled_systems"], set())


class SupervisorSafetyLoadTests(unittest.TestCase):
    def test_load_respects_flags_and_returns_fresh_session_state(self):
        for black in (False, True):
            for white in (False, True):
                with self.subTest(black=black, white=white):
                    safety = SupervisorSafety(
                        {
                            "persistent_rom_blacklist_enabled": black,
                            "persistent_rom_whitelist_enabled": white,
                        },
                        lambda value, default: value or default,
                    )
                    black_state = {
                        "systems": {
                            "A": {
                                "safe.zip": {"blacklisted": True},
                                "bad.zip": {"blacklisted": True},
                            }
                        }
                    }
                    white_state = {"systems": {"a": ["SAFE.ZIP"]}}
                    log = io.StringIO()
                    with (
                        contextlib.redirect_stdout(log),
                        patch.object(
                            supervisor_safety,
                            "_load_persistent_rom_state",
                            return_value=black_state,
                        ) as load_black,
                        patch.object(
                            supervisor_safety,
                            "_load_persistent_rom_whitelist",
                            return_value=white_state,
                        ) as load_white,
                    ):
                        first = safety.load()
                        first[2]["A"] = {"safe.zip"}
                        first[3]["A"] = 1
                        first[4].add("A")
                        second = safety.load()
                    self.assertEqual(load_black.call_count, 2 if black else 0)
                    self.assertEqual(load_white.call_count, 2 if white else 0)
                    self.assertEqual(
                        second[0], black_state if black else {"version": 1, "systems": {}}
                    )
                    self.assertEqual(second[1], {"a": {"SAFE.ZIP"}} if white else {})
                    self.assertEqual(second[2:], ({}, {}, set()))
                    self.assertIs(second[0], safety.persistent_rom_state)
                    self.assertIs(second[1], safety.persistent_whitelisted)
                    self.assertIs(second[2], safety.session_quarantine)
                    self.assertIs(second[3], safety.session_crash_counts)
                    self.assertIs(second[4], safety.session_disabled_systems)
                    rescued = int(black and white)
                    self.assertIn(
                        f"rescued={rescued}, effective_blacklist={2 * int(black) - rescued}",
                        log.getvalue(),
                    )


class SupervisorSessionEnvironmentTests(unittest.TestCase):
    def test_worker_environment_preserves_order_unicode_and_state(self):
        safety = SupervisorSafety.__new__(SupervisorSafety)
        safety.session_quarantine = {"ゲーム機": {"Z.zip", "あ.zip", "A.zip"}, "Empty": set()}
        safety.session_disabled_systems = {"Z", "A"}
        original = copy.deepcopy((safety.session_quarantine, safety.session_disabled_systems))
        env = {"OTHER": "unchanged", "QUARANTINE": "stale", "DISABLED": "stale"}
        log = io.StringIO()
        with contextlib.redirect_stdout(log):
            safety.apply_session_environment(env, "QUARANTINE", "DISABLED")
        self.assertEqual(
            env,
            {
                "OTHER": "unchanged",
                "QUARANTINE": '{"ゲーム機": ["A.zip", "Z.zip", "あ.zip"]}',
                "DISABLED": '["A", "Z"]',
            },
        )
        self.assertEqual(
            log.getvalue(),
            "[session-safety] passing state to worker: quarantined_roms=3 suspended_systems=2\n",
        )
        self.assertEqual((safety.session_quarantine, safety.session_disabled_systems), original)

    def test_empty_session_overwrites_stale_worker_values_without_logging(self):
        safety = SupervisorSafety.__new__(SupervisorSafety)
        safety.session_quarantine = {"Empty": set()}
        safety.session_disabled_systems = set()
        env = {"QUARANTINE": "stale", "DISABLED": "stale"}
        log = io.StringIO()
        with contextlib.redirect_stdout(log):
            safety.apply_session_environment(env, "QUARANTINE", "DISABLED")
        self.assertEqual(env, {"QUARANTINE": "{}", "DISABLED": "[]"})
        self.assertEqual(log.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
