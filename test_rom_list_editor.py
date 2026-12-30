import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from rom_list_editor import add_to_whitelist, read_state, blacklist_rows


class EditorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "white.json"

    def write(self, data):
        self.path.write_text(json.dumps(data), encoding="utf-8")

    def test_merge_case_duplicate_and_backup(self):
        self.write({"systems": {"Nintendo 64": ["a.zip"]}, "custom": 17})
        original = self.path.read_bytes()
        count, backup = add_to_whitelist(
            self.path,
            [("nintendo 64", "A.ZIP"), ("NINTENDO 64", "b.zip"), ("Nintendo 64", "b.zip")],
        )
        self.assertEqual(count, 1)
        data, _ = read_state(self.path, "white")
        self.assertEqual(data, {"systems": {"Nintendo 64": ["a.zip", "b.zip"]}, "custom": 17})
        self.assertEqual(backup.read_bytes(), original)

    def test_seed_is_preserved(self):
        seed = self.path.with_name("seed.json")
        seed.write_text('{"systems":{"S":["old.zip"]}}')
        add_to_whitelist(self.path, [("S", "new.zip")], seed)
        self.assertEqual(read_state(self.path, "white")[0]["systems"]["S"], ["old.zip", "new.zip"])

    def test_invalid_file_not_overwritten(self):
        self.write({"systems": {"S": {"wrong": True}}})
        original = self.path.read_bytes()
        with self.assertRaises(ValueError):
            add_to_whitelist(self.path, [("S", "new.zip")])
        self.assertEqual(self.path.read_bytes(), original)

    def test_replace_failure_keeps_original(self):
        self.write({"systems": {"S": ["old.zip"]}})
        original = self.path.read_bytes()
        with patch("rom_list_editor.os.replace", side_effect=OSError("denied")):
            with self.assertRaises(OSError):
                add_to_whitelist(self.path, [("S", "new.zip")])
        self.assertEqual(self.path.read_bytes(), original)
        self.assertFalse(list(self.path.parent.glob("*.tmp")))

    def test_listing_includes_history_and_registered_state(self):
        black = {
            "systems": {
                "S": {
                    "a.zip": {"blacklisted": True, "failure_sessions": 3},
                    "b.zip": {"blacklisted": False},
                }
            }
        }
        rows = blacklist_rows(black, {"systems": {"s": ["A.ZIP"]}})
        self.assertTrue(rows[0]["registered"])
        self.assertTrue(rows[0]["blocked"])
        self.assertFalse(rows[1]["blocked"])

    def test_visible_rows_preserve_history_order_identity_and_reason_search(self):
        from rom_list_editor import _matching_rows, _row_values
        from ui_text import tr

        black = {
            "systems": {
                "S": {
                    "a.zip": {"blacklisted": True, "failure_sessions": 3},
                    "b.zip": {"blacklisted": False, "last_failure_kind": "hang"},
                    "c.zip": {"blacklisted": True, "last_failure_kind": "hang"},
                }
            }
        }
        rows = blacklist_rows(black, {"systems": {"s": ["A.ZIP"]}})
        self.assertEqual(list(_matching_rows(rows, "", lambda: False)), [rows[0], rows[2]])
        result = list(_matching_rows(rows, "hang", lambda: True))
        self.assertEqual(result, rows[1:])
        self.assertIs(result[0], rows[1])
        self.assertEqual(_row_values(rows[0]), ("S", "a.zip", tr("登録済み（許可）"), 3, "", ""))
        self.assertEqual(_row_values(rows[1])[2], tr("失敗記録のみ"))
        self.assertEqual(_row_values(rows[2])[2], tr("ブラックリスト"))

    def test_read_view_uses_seed_only_when_user_whitelist_is_absent(self):
        from rom_list_editor import _load_blacklist_rows

        black = self.path.with_name("black.json")
        seed = self.path.with_name("seed.json")
        black.write_text('{"systems":{"S":{"a.zip":{"blacklisted":true}}}}', encoding="utf-8")
        seed.write_text('{"systems":{"s":["A.ZIP"]}}', encoding="utf-8")
        self.assertTrue(_load_blacklist_rows(black, self.path, seed)[0]["registered"])
        self.assertFalse(self.path.exists())
        self.write({"systems": {}})
        self.assertFalse(_load_blacklist_rows(black, self.path, seed)[0]["registered"])
        self.path.write_text("{bad", encoding="utf-8")
        with self.assertRaises(ValueError):
            _load_blacklist_rows(black, self.path, seed)
        self.assertEqual(self.path.read_text(encoding="utf-8"), "{bad")

    def test_reload_preserves_external_additions(self):
        self.write({"systems": {"S": ["external.zip"]}})
        add_to_whitelist(self.path, [("S", "new.zip")])
        self.assertIn("external.zip", read_state(self.path, "white")[0]["systems"]["S"])


if __name__ == "__main__":
    unittest.main()
