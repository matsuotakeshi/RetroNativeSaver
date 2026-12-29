"""Verify ordinary frame execution and compositing order with fake cores."""

from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import cycle_render


class CycleRenderTests(unittest.TestCase):
    def test_trace_counter_and_native_failure(self):
        events = []
        error = OSError("native")
        cores = [
            SimpleNamespace(run_frame=lambda: events.append("run0")),
            SimpleNamespace(run_frame=Mock(side_effect=error)),
        ]

        def trace(phase, **fields):
            events.append((phase, fields["slot"], fields["call_count"], fields["system"]))

        exit_process = Mock()
        with self.assertRaises(OSError) as raised:
            cycle_render.run_core_frames(
                cores,
                [("A", "a")],
                1,
                2,
                8,
                True,
                write_runtime_trace=trace,
                is_native_access_violation=lambda exc: exc is error,
                hard_exit_process=exit_process,
                WORKER_RESTART_EXIT_CODE=75,
            )
        self.assertIs(raised.exception, error)
        exit_process.assert_called_once_with(75)
        self.assertEqual(
            events,
            [
                ("RUN_ENTER", 1, 9, "A"),
                "run0",
                ("RUN_RETURN", 1, 9, "A"),
                ("RUN_ENTER", 2, 10, "?"),
                ("RUN_EXCEPTION", 2, 10, "?"),
            ],
        )

    def test_composite_layers_then_fade_and_present(self):
        calls = []
        win = SimpleNamespace(
            begin_composite=lambda: calls.append("begin"),
            draw_frame_to_rect=lambda *a, **k: calls.append(("frame", a, k)),
            draw_overlay=lambda *a, **k: calls.append(("overlay", a, k)),
            draw_fade_black=lambda alpha: calls.append(("fade", alpha)),
            present=lambda: calls.append("present"),
        )
        core = SimpleNamespace(
            frame_bytes=b"frame",
            frame_w=1,
            frame_h=1,
            frame_pitch=4,
            pixel_format=1,
            display_aspect=1.0,
            frame_bottom_up=True,
        )
        overlay = {}
        with (
            patch.object(cycle_render.time, "monotonic", return_value=12.0),
            patch.object(
                cycle_render.startup,
                "arm_presentation",
                side_effect=lambda *args: calls.append(("arm", args[1], args[2])),
            ),
        ):
            result = cycle_render.present_cycle(
                win,
                [core, SimpleNamespace(frame_bytes=None)],
                [(0, 0, 7, 8), (7, 0, 7, 8)],
                [("A", "a")],
                overlay,
                1,
                10.0,
                True,
                2.0,
                True,
                20.0,
                cycle_fade_alpha=lambda *args: 32,
            )
        self.assertEqual(result, (12.0, 2.0))
        self.assertEqual(
            calls,
            [
                "begin",
                ("frame", (b"frame", 1, 1, 4, 1, 1.0, 0, 0, 7, 8), {"bottom_up": True}),
                ("overlay", ("A", "a", 0, 0, 7, 8), {"overlay_cfg": overlay}),
                ("fade", 32),
                ("arm", [1], 32),
                "present",
            ],
        )


if __name__ == "__main__":
    unittest.main()
