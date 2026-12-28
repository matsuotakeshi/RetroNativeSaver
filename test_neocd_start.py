"""ROM identity, timing and transactional GUI coverage for NeoCD extra Start."""

from copy import deepcopy
import contextlib
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from favorite_input import FavoritePress
from neocd_start import GameStart, configured_delay, validate_games
from startup_input import StartTwice
from startup_preparation import apply_loaded_core_settings
from system_settings import SystemDraft, update_system


class GameStartTests(unittest.TestCase):
    def state(self, controller):
        return controller.state(0, 1, 0, 3)

    def test_boot_presses_then_one_extra_and_release(self):
        c = GameStart(15)
        observed = []
        for now in (10, 14.99, 15, 15.11, 16, 16.11, 24.99, 25, 25.11, 1000):
            c.advance(now)
            observed.append(self.state(c))
        self.assertEqual(observed, [0, 0, 1, 0, 1, 0, 0, 1, 0, 0])
        self.assertEqual((c.count, c.total), (3, 3))

    def test_early_extra_waits_for_boot_release_even_after_a_stall(self):
        c = GameStart(0)
        observed = []
        for now in (0, 50, 50.11, 50.99, 51, 51.11, 51.12, 51.23):
            c.advance(now)
            observed.append(self.state(c))
        self.assertEqual(observed, [0, 1, 0, 0, 1, 0, 1, 0])
        self.assertEqual(c.count, 3)

    def test_boot_disabled_and_controller_isolation(self):
        c = GameStart(10, boot_start=False)
        c.advance(100)
        self.assertFalse(c.advance(109.99))
        self.assertTrue(c.advance(110))
        self.assertEqual(c.state(0, 1, 0, 256), 1 << 3)
        for args in ((1, 1, 0, 3), (0, 3, 0, 3), (0, 1, 1, 3), (0, 1, 0, 8)):
            self.assertEqual(c.state(*args), 0)
        c.advance(111)
        self.assertEqual(self.state(c), 0)
        self.assertEqual((c.count, c.total), (1, 1))

    def test_each_core_has_an_independent_clock(self):
        first, second = GameStart(10, False), GameStart(10, False)
        first.advance(100)
        second.advance(105)
        first.advance(110)
        second.advance(110)
        self.assertEqual((self.state(first), self.state(second)), (1, 0))


class StartListTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.rom = self.root / "roms/sub/Game.chd"
        self.rom.parent.mkdir(parents=True)
        self.rom.write_bytes(b"test identity only")
        self.entries = [{"rom": "sub/Game.chd", "delay_seconds": 15, "future": {"keep": True}}]
        self.system = {
            "id": "neocd",
            "rom_dir": "roms",
            "startup_start_games": deepcopy(self.entries),
        }

    def test_relative_full_case_and_separator_matching(self):
        self.assertEqual(configured_delay(self.system, self.rom, self.root), 15)
        self.system["startup_start_games"][0]["rom"] = "SUB\\GAME.CHD"
        self.assertEqual(configured_delay(self.system, self.rom, self.root), 15)
        self.system["startup_start_games"][0]["rom"] = str(self.rom)
        self.assertEqual(configured_delay(self.system, self.rom, self.root), 15)
        self.assertIsNone(
            configured_delay(self.system, self.root / "roms/other/Game.chd", self.root)
        )
        self.assertIsNone(configured_delay(self.system, self.root / "temp/Game.chd", self.root))

    def test_validation_and_unknown_entry_keys(self):
        result = validate_games(self.entries)
        result[0]["future"]["keep"] = False
        self.assertTrue(self.entries[0]["future"]["keep"])
        for bad in (
            None,
            {},
            [None],
            [{}],
            [{"rom": "", "delay_seconds": 2}],
            [{"rom": "a\n.chd", "delay_seconds": 2}],
            *[
                [{"rom": "a", "delay_seconds": v}]
                for v in (-1, True, "15", float("nan"), float("inf"), 10**1000)
            ],
            [
                {"rom": "sub/a.chd", "delay_seconds": 1},
                {"rom": "SUB\\.\\A.CHD", "delay_seconds": 2},
            ],
        ):
            with self.subTest(bad=repr(bad)[:100]), self.assertRaises(ValueError):
                validate_games(bad)

    def test_unregistered_and_non_neocd_games_keep_existing_input(self):
        for sid in ("neocd", "megacd", "pcenginecd"):
            c = SimpleNamespace(_startup_input=None)
            apply_loaded_core_settings(
                c, self.system, sid, rom=self.root / "else.chd", app_dir=self.root
            )
            self.assertIsInstance(c._startup_input, StartTwice)
        c = SimpleNamespace(_startup_input=None)
        apply_loaded_core_settings(c, self.system, "gb", rom=self.rom, app_dir=self.root)
        self.assertIsNone(c._startup_input)

    def test_registered_game_and_favorites_precedence(self):
        original = deepcopy(self.system)
        c = SimpleNamespace(_startup_input=None)
        apply_loaded_core_settings(c, self.system, "neocd", rom=self.rom, app_dir=self.root)
        self.assertIsInstance(c._startup_input, GameStart)
        self.assertEqual(self.system, original)
        self.system["_favorite_startup_input"] = [
            {"delay_seconds": 20, "device": "joypad", "key": "A"}
        ]
        apply_loaded_core_settings(c, self.system, "neocd", rom=self.rom, app_dir=self.root)
        self.assertIsInstance(c._startup_input, FavoritePress)
        self.assertEqual(c._startup_input.steps, self.system["_favorite_startup_input"])

    def test_malformed_optional_settings_do_not_fail_rom_startup(self):
        self.system["startup_start_games"] = [{"rom": "bad", "delay_seconds": -1}]
        c = SimpleNamespace(_startup_input=None)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            apply_loaded_core_settings(c, self.system, "neocd", rom=self.rom, app_dir=self.root)
        self.assertIsInstance(c._startup_input, StartTwice)
        self.assertIn("ignoring invalid startup_start_games", out.getvalue())

    def test_draft_save_backup_remove_and_compatibility(self):
        path = self.root / "neocd.json"
        path.write_text(json.dumps(dict(self.system, unknown=[1, 2])), encoding="utf-8")
        original = path.read_bytes()
        draft = SystemDraft(path, {})
        self.assertEqual(draft.changes(), {})
        draft.start_games[0]["delay_seconds"] = 30
        backup = draft.document.save(draft.changes())
        draft.accept_saved()
        self.assertEqual(backup.read_bytes(), original)
        self.assertEqual(json.loads(path.read_bytes())["unknown"], [1, 2])
        self.assertEqual(draft.changes(), {})
        draft.start_games = []
        draft.document.save(draft.changes())
        self.assertEqual(json.loads(path.read_bytes())["startup_start_games"], [])
        self.assertEqual(self.system["startup_start_games"], self.entries)
        with self.assertRaises(KeyError):
            update_system({"id": "gb"}, {("startup_start_games",): []})

    def test_external_change_kept_instead_of_overwritten(self):
        path = self.root / "neocd.json"
        path.write_text(json.dumps(self.system), encoding="utf-8")
        draft = SystemDraft(path, {})
        draft.start_games = []
        external = json.dumps(dict(self.system, unknown="external")).encode()
        path.write_bytes(external)
        with self.assertRaises(ValueError):
            draft.document.save(draft.changes())
        self.assertEqual(path.read_bytes(), external)


class StartListGuiTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        import ui_text
        from settings_dialog import SettingsDialog
        from settings_store import SettingsDocument

        self.addCleanup(ui_text.set_language, ui_text._language)
        ui_text.set_language("ja")
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root_dir = Path(self.temp.name)
        (self.root_dir / "systems").mkdir()
        (self.root_dir / "roms").mkdir()
        self.rom = self.root_dir / "roms/Game.chd"
        self.rom.write_bytes(b"fixture")
        self.path = self.root_dir / "systems/neocd.json"
        self.path.write_text(
            json.dumps(
                {
                    "id": "neocd",
                    "name": "Neo Geo CD",
                    "rom_dir": "roms",
                    "core": "neocd.dll",
                    "unknown": 1,
                }
            ),
            encoding="utf-8",
        )
        config = self.root_dir / "config.json"
        config.write_text("{}", encoding="utf-8")
        self.original = self.path.read_bytes()
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.form = SettingsDialog(self.root, self.root_dir, SettingsDocument(config))
        self.editor = self.form.system_editor

    def open_and_drive(self, action):
        with patch.object(self.editor.frame, "wait_window", side_effect=action):
            self.editor.edit_start_games()

    def add_game(self, dialog):
        with patch(
            "tkinter.filedialog.askopenfilenames", return_value=(str(self.rom), str(self.rom))
        ):
            dialog.add()
        self.assertEqual(len(dialog.items), 1)

    def test_gui_add_deduplicate_edit_and_parent_apply(self):
        def drive(dialog):
            self.add_game(dialog)
            dialog.delay.set("22.5")
            dialog.change_delay()
            self.assertEqual(dialog.items[0]["delay_seconds"], 22.5)
            dialog.confirm()

        self.open_and_drive(drive)
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertEqual(
            self.editor.current.start_games, [{"rom": "Game.chd", "delay_seconds": 22.5}]
        )
        self.assertTrue(self.form.apply())
        saved = json.loads(self.path.read_bytes())
        self.assertEqual(saved["unknown"], 1)
        self.assertEqual(saved["startup_start_games"], self.editor.current.start_games)
        self.assertFalse(self.form.catalog_needs_update)
        self.assertEqual(self.editor.current.changes(), {})

    def test_cancel_does_not_change_draft_or_disk(self):
        def drive(dialog):
            self.add_game(dialog)
            dialog.destroy()

        self.open_and_drive(drive)
        self.assertEqual(self.editor.current.changes(), {})
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_remove_and_invalid_delay(self):
        def drive(dialog):
            self.add_game(dialog)
            dialog.delay.set("nan")
            with patch("tkinter.messagebox.showerror") as error:
                dialog.change_delay()
                error.assert_called_once()
            self.assertEqual(dialog.items[0]["delay_seconds"], 15)
            dialog.remove()
            self.assertEqual(dialog.items, [])
            dialog.confirm()

        self.open_and_drive(drive)
        self.assertEqual(self.editor.current.changes(), {})


if __name__ == "__main__":
    unittest.main()
