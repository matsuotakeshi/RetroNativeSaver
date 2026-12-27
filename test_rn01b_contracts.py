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


if __name__ == "__main__":
    unittest.main()
