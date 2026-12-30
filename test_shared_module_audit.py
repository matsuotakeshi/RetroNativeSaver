"""Local checkout audit distinguishes shared bytes and product-specific files."""

from hashlib import sha256
from pathlib import Path
import tempfile
import unittest

from tools.check_shared_modules import (
    compare,
    runtime_modules,
    SHARED,
    PRODUCT_SPECIFIC,
    REVIEWED_DIFFERENCES,
    SAVER_ONLY,
    WALLPAPER_ONLY,
)


class SharedModuleAuditTests(unittest.TestCase):
    def test_manifest_groups_do_not_overlap(self):
        groups = (SHARED, PRODUCT_SPECIFIC, SAVER_ONLY, WALLPAPER_ONLY)
        self.assertEqual(len(set.union(set(), *groups)), sum(map(len, groups)))

    def test_current_checkout_inventory_matches_manifest(self):
        root = Path(__file__).resolve().parent
        expected = SHARED | PRODUCT_SPECIFIC | SAVER_ONLY
        actual = runtime_modules(root)
        self.assertEqual(actual, expected)

    def test_reviewed_differences_are_shared_and_exact(self):
        self.assertTrue(REVIEWED_DIFFERENCES.keys() <= SHARED)
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / "a", Path(tmp) / "b"
            left, right = b"left\n", b"right\n"
            for root, data in ((a, left), (b, right)):
                root.mkdir()
                (root / "shared.py").write_bytes(data)

            def run():
                return compare(
                    a,
                    b,
                    shared={"shared.py"},
                    product_specific=set(),
                    saver_only=set(),
                    wallpaper_only=set(),
                    reviewed={"shared.py": (sha256(left).hexdigest(), sha256(right).hexdigest())},
                )

            self.assertEqual(run(), [])
            (a / "shared.py").write_bytes(b"new difference\n")
            self.assertEqual(run(), ["Shared module differs: shared.py"])
            (b / "shared.py").write_bytes(b"new difference\n")
            self.assertEqual(run(), [])

    def test_local_audit_reports_only_unexpected_differences(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / "a", Path(tmp) / "b"
            for root, product in ((a, "saver"), (b, "wallpaper")):
                root.mkdir()
                (root / "shared.py").write_bytes(b"same\n")
                (root / "product.py").write_text(product, encoding="utf-8")
                (root / "test_noise.py").touch()

            def run():
                return compare(
                    a,
                    b,
                    shared={"shared.py"},
                    product_specific={"product.py"},
                    saver_only=set(),
                    wallpaper_only=set(),
                )

            self.assertEqual(run(), [])
            (b / "shared.py").write_bytes(b"same\r\n")
            self.assertEqual(run(), ["Shared module differs: shared.py"])
            (b / "shared.py").unlink()
            (a / "new.py").touch()
            self.assertEqual(run(), ["Saver: unclassified new.py", "Wallpaper: missing shared.py"])
