import contextlib
import copy
import io
from pathlib import Path
import unittest
from unittest.mock import patch
import rom_catalog
import startup_timing
from title_metadata import _title_key


class CatalogPipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).parent
        cls.legacy = (root / "tests_fixtures/legacy_catalog_pipeline_v074.py").read_text(
            encoding="utf-8"
        )
        source = (root / "runtime_catalogs.py").read_text(encoding="utf-8")
        main = source.index("def prepare_runtime_catalogs(")
        marker = "    from rom_catalog import build_catalogs\n"
        start = source.find(marker, main)
        if start < 0:
            start = source.index("    catalogs = {}", main)
        end = source.index("    favorite_catalogs = catalogs", start)
        cls.current = (
            "def build_catalogs(systems, title_maps, worker_mode, session_quarantine, write_runtime_trace):\n"
            + source[start:end]
            + "    return catalogs\n"
        )

    def compare(self, systems, roms, titles=None, worker=True, quarantine=None, fail=None):
        def run(code):
            data = copy.deepcopy((systems, titles or {}, quarantine or {}))
            original = copy.deepcopy(data)
            events = []
            log = io.StringIO()

            def trace(phase, **kwargs):
                events.append(("trace", phase, kwargs))
                if fail == "trace":
                    raise OSError("trace failed")

            def scan(system, progress=None):
                events.append(("scan", copy.deepcopy(system)))
                if fail == system["id"]:
                    raise OSError("scan failed")
                if progress:
                    progress(128)
                return list(roms.get(system["id"], []))

            def key(path):
                events.append(("title_key", path))
                return _title_key(path)

            ns = dict(
                scan_roms=scan,
                _title_key=key,
                startup=startup_timing,
                APP_DIR=Path("test-app"),
                app_dir=Path("test-app"),
            )
            exec(compile(code, "<pipeline>", "exec"), ns)
            # Compare the existing live-scan path; fixed-file hits/failures have
            # dedicated integration tests in test_fixed_rom_catalog.
            with (
                contextlib.redirect_stdout(log),
                patch("fixed_rom_catalog.read_catalog", return_value={}),
                patch.object(rom_catalog, "scan_roms", side_effect=scan),
                patch.object(rom_catalog, "_title_key", side_effect=key, create=True),
            ):
                try:
                    result = ("ok", ns["build_catalogs"](data[0], data[1], worker, data[2], trace))
                except Exception as exc:
                    result = ("error", type(exc).__name__, str(exc))
            self.assertEqual(data, original)
            return result, events, log.getvalue()

        old = run(self.legacy)
        new = run(self.current)
        self.assertEqual(new, old)
        return new

    def test_skip_rules_and_backend_values(self):
        for enabled in (True, False, None, "false"):
            for backend in (
                "software",
                "opengl",
                "glcore",
                "GLCORE",
                " glcore ",
                None,
                "unsupported",
            ):
                system = dict(id="a", name="A", enabled=enabled, render_backend=backend)
                self.compare([system], {"a": [Path("x.zip")]})

    def test_quarantine_before_title_filter_and_worker_scope(self):
        systems = [dict(id="a", name="A", require_title_db_match=True)]
        roms = {"a": [Path("bad.zip"), Path("KEEP.ZIP"), Path("other.zip")]}
        for worker in (True, False):
            for quarantine in ({}, {"A": {"bad.zip"}}, {"a": {"bad.zip"}}, {"A": {"BAD.ZIP"}}):
                for titles in (
                    {},
                    {"a": {}},
                    {"a": {"keep": "Good"}},
                    {"a": {"bad": "Bad", "keep": "Good"}},
                ):
                    self.compare(systems, roms, titles, worker, quarantine)
        result = self.compare(systems, roms, {"a": {"keep": "Good"}}, True, {"A": {"bad.zip"}})
        self.assertEqual(result[0], ("ok", {"a": [Path("KEEP.ZIP")]}))
        self.assertNotIn(("title_key", Path("bad.zip")), result[1])

    def test_system_order_duplicate_ids_and_empty_catalogs(self):
        systems = [
            dict(id="b", name="B"),
            dict(id="a", name="A"),
            dict(id="empty"),
            dict(id="b", name="Again", require_title_db_match=True),
        ]
        result = self.compare(
            systems,
            {"a": [Path("a.zip")], "b": [Path("b.zip"), Path("b2.zip")]},
            {"b": {"b2": "B2"}},
        )
        self.assertEqual(list(result[0][1]), ["b", "a"])
        self.assertEqual(result[0][1]["b"], [Path("b2.zip")])
        self.assertEqual(
            [e[1]["id"] for e in result[1] if e[0] == "scan"], ["b", "a", "empty", "b"]
        )
        self.assertEqual(
            [e[2]["call_count"] for e in result[1] if e[0] == "trace" and "call_count" in e[2]],
            [128] * 4,
        )

    def test_failures_and_invalid_values_keep_order(self):
        systems = [dict(id="a", name="A"), dict(id="b", name="B")]
        for fail in ("a", "b", "trace"):
            result = self.compare(systems, {"a": [Path("a.zip")]}, fail=fail)
            self.assertEqual(result[0][0], "error")
        for system in (
            {},
            {"enabled": False},
            {"id": "a", "name": None, "require_title_db_match": True},
        ):
            for titles in ({}, {"a": None}, {"a": []}):
                self.compare([system], {"a": [Path("game.zip")]}, titles)


class RuntimeCatalogPreparationTests(unittest.TestCase):
    def test_catalog_order_and_favorite_view(self):
        from runtime_catalogs import prepare_runtime_catalogs

        for worker, independent in ((False, False), (True, True), (True, False)):
            with self.subTest(worker=worker, independent=independent):
                systems = [{"id": "a"}]
                cfg = {"independent_slots_enabled": independent}
                quarantine = {"A": {"failed.rom"}}
                titles = {"a": {"game": "Game"}}
                catalog = {"a": [Path("game.rom")]}
                filtered = {"a": []}
                api = object()
                events = []

                def trace(phase):
                    events.append(("trace", phase))

                def load_titles(given):
                    self.assertIs(given, systems)
                    events.append(("titles",))
                    return titles

                def measure(label, func, *args, **kwargs):
                    events.append(("measure", label))
                    return func(*args, **kwargs)

                def build(given, given_titles, is_worker, blocked, trace_fn, *, catalog_path):
                    self.assertIs(given, systems)
                    self.assertIs(given_titles, titles)
                    self.assertEqual(is_worker, worker)
                    self.assertIs(blocked, quarantine)
                    self.assertIs(trace_fn, trace)
                    self.assertEqual(catalog_path, Path("app/state/rom_catalog.json"))
                    events.append(("catalog",))
                    return catalog

                def resolve_api():
                    events.append(("api",))
                    return api

                def load_state(
                    given_api, given_systems, given_catalog, given_cfg, *, whitelist_seed
                ):
                    self.assertIs(given_api, api)
                    self.assertIs(given_systems, systems)
                    self.assertIs(given_catalog, catalog)
                    self.assertIs(given_cfg, cfg)
                    self.assertTrue(whitelist_seed)
                    events.append(("persistent",))
                    return None, {}, {}, filtered

                with (
                    patch.object(startup_timing, "measure", side_effect=measure),
                    patch.object(rom_catalog, "build_catalogs", side_effect=build),
                    patch("runtime_catalogs.load_state", side_effect=load_state),
                ):
                    result = prepare_runtime_catalogs(
                        Path("app"),
                        systems,
                        cfg,
                        worker,
                        quarantine,
                        load_titles,
                        trace,
                        resolve_api,
                    )
                expected = [
                    ("trace", "TITLE_CATALOG"),
                    ("measure", "title_catalog"),
                    ("titles",),
                    ("measure", "rom_catalog_all"),
                    ("catalog",),
                ]
                if worker and not independent:
                    expected.extend([("api",), ("measure", "cycle_safety"), ("persistent",)])
                self.assertEqual(events, expected)
                self.assertIs(result[0], titles)
                self.assertIs(result[1], filtered if worker and not independent else catalog)
                self.assertIs(result[2], catalog)

    def test_title_failure_does_not_start_catalog_or_resolve_api(self):
        from runtime_catalogs import prepare_runtime_catalogs

        def fail_titles(systems):
            raise OSError("title load failed")

        def resolve_api():
            self.fail("API must not be resolved after failed title loading")

        with (
            patch.object(rom_catalog, "build_catalogs") as build,
            patch("runtime_catalogs.load_state") as load_state,
        ):
            with self.assertRaisesRegex(OSError, "title load failed"):
                prepare_runtime_catalogs(
                    Path("app"), [], {}, True, {}, fail_titles, lambda phase: None, resolve_api
                )
            build.assert_not_called()
            load_state.assert_not_called()


class PersistentCatalogPolicyTests(unittest.TestCase):
    def test_blacklist_whitelist_flags_seed_and_catalog_identity(self):
        from types import SimpleNamespace

        from fixed_rom_catalog import Catalogs
        from rom_list_policy import (
            _apply_persistent_whitelist,
            _persistent_blacklisted_roms,
            _persistent_whitelisted_roms,
            _rom_in_name_map,
        )
        from runtime_catalogs import load_state

        safe, blocked, ordinary = (Path(name) for name in ("safe.zip", "blocked.zip", "ok.zip"))
        catalogs = Catalogs({"a": [safe, blocked, ordinary]}, {"safe.zip": "canonical"})
        state = {
            "systems": {
                "A": {"safe.zip": {"blacklisted": True}, "blocked.zip": {"blacklisted": True}}
            }
        }
        white_state = {"systems": {"a": ["SAFE.ZIP"]}}
        for black in (True, False):
            for white in (True, False):
                for seed in (True, False):
                    with self.subTest(black=black, white=white, seed=seed):
                        calls = []

                        def resolve(value, default):
                            calls.append(("resolve", value, default))
                            return Path(default)

                        def load_black(path):
                            calls.append(("black", path))
                            return state

                        def load_white(*paths):
                            calls.append(("white", *paths))
                            return white_state

                        api = SimpleNamespace(
                            resolve_app_relative_path=resolve,
                            _load_persistent_rom_state=load_black,
                            _load_persistent_rom_whitelist=load_white,
                            _persistent_whitelisted_roms=_persistent_whitelisted_roms,
                            _persistent_blacklisted_roms=_persistent_blacklisted_roms,
                            _apply_persistent_whitelist=_apply_persistent_whitelist,
                            _rom_in_name_map=_rom_in_name_map,
                        )
                        cfg = {
                            "persistent_rom_blacklist_enabled": black,
                            "persistent_rom_whitelist_enabled": white,
                        }
                        path, loaded, whitelisted, filtered = load_state(
                            api, [{"id": "a", "name": "A"}], catalogs, cfg, whitelist_seed=seed
                        )
                        self.assertEqual(path, Path("state/persistent_rom_blacklist.json"))
                        self.assertIs(loaded, state)
                        self.assertEqual(whitelisted, {"a": {"SAFE.ZIP"}})
                        expected = [safe, ordinary] if white else [ordinary]
                        self.assertEqual(filtered["a"], expected if black else catalogs["a"])
                        self.assertEqual(catalogs["a"], [safe, blocked, ordinary])
                        self.assertIs(filtered.canonical_paths, catalogs.canonical_paths)
                        self.assertEqual(filtered is catalogs, not black)
                        self.assertEqual(
                            [call[0] for call in calls],
                            ["resolve", "black", "resolve"]
                            + (["resolve"] if seed else [])
                            + ["white"],
                        )
                        self.assertEqual(len(calls[-1]), 3 if seed else 2)


if __name__ == "__main__":
    unittest.main()
