import contextlib
import io
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from product_runtime import initialize_logging, startup_input_now


class ProductRuntimeTests(unittest.TestCase):
    def test_standalone_logging_and_timing_order(self):
        app_dir, argv, version = Path("app"), ["--worker"], "test"
        result = (app_dir / "logs", Path("log.txt"), object())
        events = []
        with (
            patch.dict(os.environ, {"RNS_EMBEDDED_RUNTIME": ""}),
            patch("log_output.install", side_effect=lambda *a: events.append("install") or result),
            patch("startup_timing.start", side_effect=lambda *a: events.append(("start", a))),
            patch("startup_timing.point", side_effect=lambda *a: events.append(("point", a))),
            contextlib.redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(initialize_logging(app_dir, argv, version), result)
        self.assertEqual(
            events,
            ["install", ("start", (result[0], version, argv)), ("point", ("logging_ready",))],
        )
        self.assertIn("Retro Native Saver process start", output.getvalue())
        self.assertIn("version=test", output.getvalue())

    def test_embedded_environment_preserves_product_behavior(self):
        app_dir = Path("app")
        result = (app_dir / "other", None, None)
        with (
            patch.dict(os.environ, {"RNS_EMBEDDED_RUNTIME": "wallpaper"}),
            patch("log_output.start_runtime_logging", return_value=result) as start,
        ):
            self.assertEqual(initialize_logging(app_dir, [], "test"), result)
        start.assert_called_once_with(app_dir, [], "test")

    def test_startup_clock_uses_only_the_product_clock(self):
        monotonic = Mock(return_value=12.0)
        override = Mock(return_value=5.0)
        self.assertEqual(startup_input_now(SimpleNamespace(), monotonic), 12.0)
        core = SimpleNamespace(_startup_input_clock=override)
        self.assertEqual(startup_input_now(core, monotonic), 12.0)
        override.assert_not_called()
        self.assertEqual(monotonic.call_count, 2)
