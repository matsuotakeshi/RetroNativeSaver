"""Normal cycle integration: exercise the real loop with fake cores/window."""

from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock, patch

import favorites
import normal_cycles
import slot_selection
import worker_workspace


class NormalCycleTests(unittest.TestCase):
    def exercise(self, fail_second=False):
        events = []
        systems = [dict(id="one", name="One"), dict(id="two", name="Two")]
        picks = [(system, Path(system["id"] + ".rom")) for system in systems]
        window = SimpleNamespace(
            should_close=False,
            begin_composite=Mock(),
            present=Mock(),
            draw_frame_to_rect=Mock(),
            draw_overlay=Mock(),
            close=Mock(side_effect=lambda: events.append(("window_close",))),
        )
        pumps = 0

        def pump():
            nonlocal pumps
            pumps += 1
            if pumps == 4:
                window.should_close = True

        window.pump = pump
        cores = []
        for slot in range(2):
            core = SimpleNamespace(
                frame_bytes=b"frame",
                frame_w=1,
                frame_h=1,
                frame_pitch=4,
                pixel_format=1,
                display_aspect=1.0,
                frame_bottom_up=False,
                run_frame=Mock(side_effect=lambda i=slot: events.append(("run", i))),
                close=Mock(side_effect=lambda i=slot: events.append(("close", i))),
            )
            cores.append(core)
        av = SimpleNamespace(timing=SimpleNamespace(fps=60.0))

        def start(slot, system, rom, *_args, **_kwargs):
            events.append(("start", slot))
            if fail_second and slot == 1:
                raise RuntimeError("startup failed")
            return cores[slot], av, system, rom

        def trace(phase, **kwargs):
            events.append(("trace", phase, kwargs.get("slot")))

        with tempfile.TemporaryDirectory() as root:
            with (
                patch.object(worker_workspace, "worker_temp_parent", return_value=root),
                patch.object(slot_selection, "plan_cycle_picks", return_value=([], picks, {})),
                patch.object(favorites, "cycle_favorite_retries", return_value=[]),
            ):
                args = (
                    {"cycle_enabled": False, "fade_enabled": False},
                    SimpleNamespace(cycle_seconds=None),
                    False,
                    False,
                    window,
                    [(0, 0, 1, 1), (1, 0, 1, 1)],
                    2,
                    None,
                    Path(root) / "favorites.json",
                    systems,
                    {},
                    {},
                    {},
                )
                kwargs = dict(
                    write_runtime_trace=trace,
                    choose_slots=Mock(),
                    _resource_group_usage_from_picks=Mock(),
                    start_slot_with_retry=start,
                    hard_exit_process=Mock(side_effect=AssertionError("unexpected hard exit")),
                    is_native_access_violation=Mock(return_value=False),
                    WORKER_RESTART_EXIT_CODE=75,
                )
                if fail_second:
                    with self.assertRaisesRegex(RuntimeError, "startup failed"):
                        normal_cycles.run_cycles(*args, **kwargs)
                else:
                    self.assertEqual(normal_cycles.run_cycles(*args, **kwargs), 0)
            self.assertEqual(list(Path(root).iterdir()), [])
        window.close.assert_called_once_with()
        return events, window

    def test_frame_then_reverse_cleanup(self):
        events, window = self.exercise()
        self.assertEqual(
            events,
            [
                ("trace", "CYCLE_START", None),
                ("start", 0),
                ("start", 1),
                ("trace", "RUN_ENTER", 1),
                ("run", 0),
                ("trace", "RUN_RETURN", 1),
                ("trace", "RUN_ENTER", 2),
                ("run", 1),
                ("trace", "RUN_RETURN", 2),
                ("trace", "CLOSE_EXIT_ENTER", 2),
                ("close", 1),
                ("trace", "CLOSE_RETURN", 2),
                ("trace", "CLOSE_EXIT_ENTER", 1),
                ("close", 0),
                ("trace", "CLOSE_RETURN", 1),
                ("window_close",),
            ],
        )
        self.assertEqual(window.draw_frame_to_rect.call_count, 2)
        self.assertEqual(window.present.call_count, 2)

    def test_failed_second_start_closes_first_core_and_window(self):
        events, window = self.exercise(fail_second=True)
        self.assertEqual(
            events,
            [
                ("trace", "CYCLE_START", None),
                ("start", 0),
                ("start", 1),
                ("trace", "CLOSE_ENTER", 1),
                ("close", 0),
                ("trace", "CLOSE_RETURN", 1),
                ("window_close",),
            ],
        )
        window.draw_frame_to_rect.assert_not_called()


if __name__ == "__main__":
    unittest.main()
