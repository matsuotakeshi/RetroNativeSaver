"""Regression tests for the shared line-ending policy."""

from pathlib import Path
import subprocess
import tempfile
import unittest

from tools.check_line_endings import check, expected_eol, valid_worktree_bytes


class LineEndingTests(unittest.TestCase):
    def test_managed_and_protected_paths(self):
        for path in (
            "native_saver.py",
            "tools/tool.py",
            "systems.example/nes.json",
            ".editorconfig",
        ):
            with self.subTest(path=path):
                self.assertEqual(expected_eol(path), "lf")
        self.assertEqual(expected_eol("build.bat"), "crlf")
        self.assertEqual(expected_eol("tools/run.cmd"), "crlf")
        for path in (
            "tests_fixtures/old.py",
            "third_party/a.md",
            "cores/core.txt",
            "LICENSE",
            "a.zip",
        ):
            with self.subTest(path=path):
                self.assertIsNone(expected_eol(path))

    def test_raw_newline_validation(self):
        self.assertTrue(valid_worktree_bytes(b"a\nb\n", "lf"))
        self.assertTrue(valid_worktree_bytes(b"a\r\nb\r\n", "crlf"))
        self.assertFalse(valid_worktree_bytes(b"a\nb\r\n", "lf"))
        self.assertFalse(valid_worktree_bytes(b"a\nb\r\n", "crlf"))
        self.assertFalse(valid_worktree_bytes(b"a\rb", "lf"))
        self.assertFalse(valid_worktree_bytes(b"a\rb", "crlf"))
        self.assertFalse(valid_worktree_bytes(b"a\x00b", "lf"))
        for eol in ("lf", "crlf"):
            self.assertTrue(valid_worktree_bytes(b"no final newline", eol))
            self.assertTrue(valid_worktree_bytes(b"", eol))

    def git(self, root, *args, data=None):
        return subprocess.run(
            ["git", *args], cwd=root, input=data, capture_output=True, check=True
        ).stdout

    def fixture(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.git(root, "init", "-q")
        self.git(root, "config", "core.autocrlf", "true")
        self.git(root, "config", "core.safecrlf", "false")
        attributes = Path(__file__).with_name(".gitattributes").read_bytes()
        (root / ".gitattributes").write_bytes(attributes)
        (root / "example.py").write_bytes(b"x = 1\r\n")
        (root / "build.bat").write_bytes(b"@echo off\n")
        (root / "tests_fixtures").mkdir()
        (root / "tests_fixtures/old.py").write_bytes(b"x = 1\r\ny = 2\n")
        self.git(root, "add", ".")
        for path in ("example.py", "build.bat", "tests_fixtures/old.py"):
            (root / path).unlink()
        self.git(root, "checkout-index", "--force", "--all")
        return root

    def test_git_normalizes_index_and_preserves_protected_bytes(self):
        root = self.fixture()
        self.assertEqual(self.git(root, "show", ":example.py"), b"x = 1\n")
        self.assertEqual(self.git(root, "show", ":build.bat"), b"@echo off\n")
        self.assertEqual((root / "example.py").read_bytes(), b"x = 1\n")
        self.assertEqual((root / "build.bat").read_bytes(), b"@echo off\r\n")
        original = b"x = 1\r\ny = 2\n"
        self.assertEqual(self.git(root, "show", ":tests_fixtures/old.py"), original)
        self.assertEqual((root / "tests_fixtures/old.py").read_bytes(), original)
        self.assertEqual(check(root), (3, []))

    def test_detects_mixed_worktree_newlines(self):
        root = self.fixture()
        (root / "build.bat").write_bytes(b"@echo off\r\necho test\n")
        checked, errors = check(root)
        self.assertEqual(checked, 3)
        self.assertTrue(any("build.bat: working tree" in error for error in errors))

    def test_detects_non_normalized_index_even_with_clean_worktree(self):
        root = self.fixture()
        blob = self.git(root, "hash-object", "-w", "--stdin", data=b"x = 1\r\n").strip()
        self.git(root, "update-index", "--cacheinfo", f"100644,{blob.decode()},example.py")
        self.assertTrue(any("example.py: Git index" in error for error in check(root)[1]))


if __name__ == "__main__":
    unittest.main()
