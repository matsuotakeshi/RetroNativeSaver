"""Regression contracts for the RN-01b shared runtime audit."""

import shutil
import unittest
from unittest.mock import Mock, patch

from worker_workspace import WorkerWorkspace


def locked_file_error() -> OSError:
    error = OSError("sharing violation")
    error.winerror = 32
    return error


class WorkspaceFixture(unittest.TestCase):
    def setUp(self):
        self.workspace = WorkerWorkspace()
        self.addCleanup(shutil.rmtree, self.workspace.path, ignore_errors=True)
        self.marker = self.workspace.path / "worker.tmp"
        self.marker.touch()


class SharedWorkspaceTests(WorkspaceFixture):
    def test_live_worker_without_job_retains_workspace(self):
        process = Mock()
        process.poll.return_value = None
        with self.assertRaises(RuntimeError):
            self.workspace.cleanup(Mock(), None, process)
        self.assertTrue(self.marker.is_file())

    def test_default_cleanup_propagates_sharing_violation(self):
        error = locked_file_error()
        with patch("worker_workspace.shutil.rmtree", side_effect=error) as remove:
            with self.assertRaises(OSError) as caught:
                self.workspace.cleanup(Mock(), None)
        self.assertIs(caught.exception, error)
        remove.assert_called_once_with(self.workspace.path)
        self.assertTrue(self.marker.is_file())

    def test_default_cleanup_does_not_start_retry_clock(self):
        with patch("worker_workspace.time.monotonic") as clock:
            self.workspace.cleanup(Mock(), None)
        clock.assert_not_called()
        self.assertFalse(self.workspace.path.exists())

    def test_opt_in_does_not_bypass_live_worker_protection(self):
        process = Mock()
        process.poll.return_value = None
        with self.assertRaises(RuntimeError):
            self.workspace.cleanup(Mock(), None, process, keep_locked_files=True)
        self.assertTrue(self.marker.is_file())


class OptInWorkspaceTests(WorkspaceFixture):
    def test_opt_in_cleanup_retries_transient_sharing_violation(self):
        remove_real = shutil.rmtree
        attempts = []

        def remove(path):
            attempts.append(path)
            if len(attempts) == 1:
                raise locked_file_error()
            remove_real(path)

        with (
            patch("worker_workspace.shutil.rmtree", side_effect=remove),
            patch("worker_workspace.time.monotonic", side_effect=[0.0, 0.1]),
            patch("worker_workspace.time.sleep") as sleep,
        ):
            self.workspace.cleanup(Mock(), None, keep_locked_files=True)
        self.assertEqual(attempts, [self.workspace.path, self.workspace.path])
        sleep.assert_called_once_with(0.1)
        self.assertFalse(self.workspace.path.exists())

    def test_opt_in_cleanup_retains_files_after_deadline(self):
        with (
            patch("worker_workspace.shutil.rmtree", side_effect=locked_file_error()) as remove,
            patch("worker_workspace.time.monotonic", side_effect=[0.0, 0.1, 2.0]),
            patch("worker_workspace.time.sleep") as sleep,
        ):
            self.workspace.cleanup(Mock(), None, keep_locked_files=True)
        self.assertEqual(remove.call_count, 2)
        sleep.assert_called_once_with(0.1)
        self.assertTrue(self.marker.is_file())

    def test_opt_in_cleanup_does_not_swallow_unrelated_errors(self):
        error = OSError("unexpected error")
        with patch("worker_workspace.shutil.rmtree", side_effect=error) as remove:
            with self.assertRaises(OSError) as caught:
                self.workspace.cleanup(Mock(), None, keep_locked_files=True)
        self.assertIs(caught.exception, error)
        remove.assert_called_once_with(self.workspace.path)
        self.assertTrue(self.marker.is_file())


if __name__ == "__main__":
    unittest.main()
