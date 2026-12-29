import contextlib
import copy
import io
import json
from pathlib import Path
import random
import unittest
import slot_selection
import rom_list_policy
from tests_fixtures import legacy_selection_v080 as old


class SelectionSessionTests(unittest.TestCase):
    def compare(self, name, args, seed=0):
        module = rom_list_policy if name == "load_session_safety" else slot_selection
        outputs = []
        saved = random.getstate()
        try:
            for target in (old, module):
                data = copy.deepcopy(args)
                before = copy.deepcopy(data)
                random.seed(seed)
                log = io.StringIO()
                with contextlib.redirect_stdout(log):
                    try:
                        value = ("ok", getattr(target, name)(*data))
                    except Exception as exc:
                        value = ("error", type(exc).__name__, str(exc))
                self.assertEqual(data, before)
                outputs.append((value, log.getvalue(), random.getstate()))
            self.assertEqual(*outputs)
            return outputs[1][0]
        finally:
            random.setstate(saved)

    def test_selection_generated_results_logs_and_random_state(self):
        rng = random.Random(81)
        for seed in range(1000):
            systems = [
                {
                    "id": str(i),
                    "name": str(i),
                    "enabled": rng.choice([True, True, False]),
                    "render_backend": rng.choice(["software", "glcore", "opengl", "unknown"]),
                    "max_concurrent": rng.choice([0, 1, 2, 4, "bad"]),
                    "resource_group": rng.choice(["", "heavy_cd", "other"]),
                    "resource_weight": rng.choice([0, 1, 2, "bad"]),
                }
                for i in range(4)
            ]
            catalogs = {
                s["id"]: [Path(f"{s['id']}/{j}.zip") for j in range(rng.randrange(4))]
                for s in systems
            }
            fav = [(s, r) for s in systems for r in catalogs[s["id"]]][: rng.randrange(6)]
            cfg = {"resource_groups": {"heavy_cd": {"max_weight": rng.choice([0, 1, 2, 4, "bad"])}}}
            self.compare("choose_slots", (systems, catalogs, cfg, rng.randrange(-1, 9), fav), seed)

    def test_favorite_reserved_before_resource_budget(self):
        a = {"id": "a", "name": "A", "resource_group": "heavy_cd", "resource_weight": 1}
        b = {"id": "b", "name": "B", "resource_group": "heavy_cd", "resource_weight": 1}
        pair = (a, Path("a.zip"))
        args = (
            [a, b],
            {"a": [pair[1]], "b": [Path("b.zip")]},
            {"resource_groups": {"heavy_cd": {"max_weight": 1}}},
            4,
            [pair],
        )
        self.assertEqual(self.compare("choose_slots", args)[1], [pair])

    def test_selection_invalid_inputs(self):
        for systems, catalogs in (
            ([], {}),
            ([None], {}),
            ([{"id": "x", "name": "X"}], {"x": [Path("a")]}),
        ):
            for count in (0, 1, None, "bad"):
                self.compare("choose_slots", (systems, catalogs, {}, count, None))

    def test_favorite_only_cycle_preserves_draw_order_and_identity(self):
        system = {"id": "favorite", "name": "Favorite", "max_concurrent": 1}
        rom = Path("favorite.zip")
        pair = (system, rom)
        saved = random.getstate()
        try:
            random.seed(123)
            expected = random.Random(123)
            expected.choice([pair])
            expected.shuffle([])
            log = io.StringIO()
            with contextlib.redirect_stdout(log):
                picks = slot_selection.choose_slots([system], {}, {}, 3, [pair])
            self.assertEqual(picks, [pair])
            self.assertIs(picks[0][0], system)
            self.assertIs(picks[0][1], rom)
            self.assertEqual(random.getstate(), expected.getstate())
            self.assertEqual(
                log.getvalue(),
                "[favorites] reserved slot 1: [favorite] favorite.zip\n"
                "[selector] only 1 slot(s) could be filled (requested 3)\n",
            )
        finally:
            random.setstate(saved)

    def test_retry_order_failed_filter_and_random_state(self):
        a = {"id": "a"}
        b = {"id": "b", "enabled": False}
        paths = [Path(f"{i}.zip") for i in range(8)]
        fav = [(a, r) for r in paths] + [(b, paths[1])]
        for seed in range(100):
            self.compare(
                "initial_retry_candidates",
                (a, paths[0], [a, b], {"a": paths, "b": paths}, {str(paths[2])}, fav),
                seed,
            )

    def test_retry_empty_invalid_and_backend_cases(self):
        a = {"id": "a"}
        rom = Path("a.zip")
        systems = [
            a,
            {"id": "b", "render_backend": "OPENGL"},
            {"id": "c", "render_backend": "unknown"},
        ]
        catalogs = {s["id"]: [rom] for s in systems}
        for favorites in (None, [], [(a, rom)], [({}, rom)], [(a, None)]):
            self.compare("initial_retry_candidates", (a, rom, systems, catalogs, set(), favorites))
        self.compare("initial_retry_candidates", (a, rom, [None], catalogs, set(), None))

    def test_selection_and_retry_keep_references(self):
        a = {"id": "a", "name": "A"}
        rom = Path("a.zip")
        with contextlib.redirect_stdout(io.StringIO()):
            picks = slot_selection.choose_slots([a], {"a": [rom]}, {}, 1)
        self.assertIs(picks[0][0], a)
        self.assertIs(picks[0][1], rom)
        candidates, enabled = slot_selection.initial_retry_candidates(
            a, rom, [a], {"a": [rom]}, set(), None
        )
        self.assertIs(candidates[0][0], a)
        self.assertIs(enabled[0], a)

    def test_session_shapes_names_and_normalization(self):
        values = [
            "",
            "  ",
            "{bad",
            "null",
            "[]",
            "{}",
            json.dumps({"A": [" GAME.ZIP ", "", None, 3, "ß"], "B": "not a list"}),
            json.dumps([" A ", "", None, 3, "ß"]),
        ]
        for quarantine in values:
            for disabled in values:
                self.compare("load_session_safety", ({"Q": quarantine, "D": disabled}, "Q", "D"))

    def test_session_environment_read_order_and_uncaught_errors(self):
        outcomes = []
        for target in (old, rom_list_policy):
            events = []

            class Env:
                def get(self, key, default):
                    events.append(key)
                    return "{}" if key == "Q" else None

            try:
                result = target.load_session_safety(Env(), "Q", "D")
            except Exception as exc:
                result = (type(exc).__name__, str(exc))
            outcomes.append((result, events))
        self.assertEqual(*outcomes)
        self.assertEqual(outcomes[1][1], ["Q", "D"])

    def test_session_preserves_name_whitespace_and_rom_casefold(self):
        result = self.compare(
            "load_session_safety", ({"Q": '{" A ":[" GAME.ZIP "]}', "D": '[" A "]'}, "Q", "D")
        )
        self.assertEqual(result[1], ({" A ": {" game.zip "}}, {" A "}))


class RetryCandidateStateTests(unittest.TestCase):
    def test_favorites_fall_back_once_and_observe_live_failures(self):
        system = {"id": "a"}
        initial = Path("initial.rom")
        favorite = Path("favorite.rom")
        normal = Path("normal.rom")
        failed = set()
        catalogs = {"a": [initial, favorite, normal]}
        queue = slot_selection.RetryCandidates(
            system, initial, [system], catalogs, failed, [(system, favorite)]
        )
        log = io.StringIO()
        with contextlib.redirect_stdout(log):
            self.assertEqual(queue.next_candidate(None, {}), (system, initial))
            failed.add(str(initial))
            self.assertEqual(queue.next_candidate(None, {}), (system, favorite))
            failed.add(str(favorite))
            self.assertEqual(queue.next_candidate(None, {}), (system, normal))
            failed.add(str(normal))
            self.assertIsNone(queue.next_candidate(None, {}))
            self.assertIsNone(queue.next_candidate(None, {}))
        self.assertEqual(
            log.getvalue(),
            "[favorites] favorite startup candidates exhausted; trying normal ROMs\n",
        )

    def test_empty_favorite_list_and_no_favorite_have_distinct_logging(self):
        system = {"id": "a"}
        rom = Path("initial.rom")
        for favorites in (None, []):
            with self.subTest(favorites=favorites):
                failed = {str(rom)}
                queue = slot_selection.RetryCandidates(
                    system, rom, [system], {"a": [rom]}, failed, favorites
                )
                log = io.StringIO()
                with contextlib.redirect_stdout(log):
                    self.assertEqual(queue.next_candidate(None, {}), (system, rom))
                    self.assertIsNone(queue.next_candidate(None, {}))
                    self.assertIsNone(queue.next_candidate(None, {}))
                self.assertEqual(
                    log.getvalue().count("favorite startup candidates exhausted"),
                    0 if favorites is None else 1,
                )


class CyclePickPlanningTests(unittest.TestCase):
    def test_favorite_catalog_and_normal_catalog_stay_distinct(self):
        from unittest.mock import patch

        system = {"id": "a", "name": "A"}
        systems = [system]
        favorite_rom = Path("favorite.rom")
        picks = [(system, Path("normal.rom"))]
        favorites = [(system, favorite_rom)]
        catalog = {"a": [picks[0][1]]}
        favorite_catalog = {"a": [favorite_rom]}
        failed = set()
        cfg = {}
        usage = {"heavy": 1}
        events = []

        def load(*args):
            self.assertEqual(args, (Path("favorites.json"), systems, favorite_catalog, failed))
            self.assertIs(args[2], favorite_catalog)
            events.append("favorites")
            return favorites

        def choose(given_systems, given_catalog, given_cfg, count, *, favorites):
            self.assertIs(given_systems, systems)
            self.assertIs(given_catalog, catalog)
            self.assertIs(given_cfg, cfg)
            self.assertEqual(count, 1)
            self.assertEqual(favorites, [(system, favorite_rom)])
            events.append("choose")
            return picks

        def resource_usage(given):
            self.assertIs(given, picks)
            events.append("usage")
            return usage

        log = io.StringIO()
        with (
            patch("favorites.load_cycle_favorites", side_effect=load),
            contextlib.redirect_stdout(log),
        ):
            result = slot_selection.plan_cycle_picks(
                Path("favorites.json"),
                systems,
                catalog,
                favorite_catalog,
                failed,
                cfg,
                1,
                choose,
                resource_usage,
            )
        self.assertEqual(events, ["favorites", "choose", "usage"])
        self.assertIs(result[0], favorites)
        self.assertIs(result[1], picks)
        self.assertIs(result[2], usage)
        self.assertIn("[selector] selected:\n  slot 1: [A] normal.rom\n", log.getvalue())

    def test_success_updates_live_reservation_and_pick(self):
        initial = {"id": "a", "resource_group": "heavy", "resource_weight": 1}
        replacement = {"id": "b", "resource_group": "heavy", "resource_weight": 2}
        rom = Path("success.rom")
        cases = (
            (None, ""),
            ([], "[favorites] normal fallback: [b] success.rom\n"),
            ([(replacement, rom)], "[favorites] READY: [b] success.rom\n"),
        )
        for favorites, expected_log in cases:
            with self.subTest(favorites=favorites):
                picks = [(initial, Path("failed.rom"))]
                usage = {"heavy": 1}
                log = io.StringIO()
                with contextlib.redirect_stdout(log):
                    slot_selection.record_retry_success(
                        initial, replacement, rom, favorites, usage, picks, 0
                    )
                self.assertEqual(usage, {"heavy": 2})
                self.assertEqual(picks, [(replacement, rom)])
                self.assertIs(picks[0][0], replacement)
                self.assertEqual(log.getvalue(), expected_log)
