"""The video callback must not perform HW readback until after retro_run."""

from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from core_video import receive_video, read_pending_hw_frame
from libretro_abi import RETRO_HW_FRAME_BUFFER_VALID, RETRO_PIXEL_FORMAT_XRGB8888


class CoreVideoTests(unittest.TestCase):
    def test_hw_frame_latches_then_reads_in_order(self):
        calls = []
        context = SimpleNamespace(
            make_current=lambda: calls.append("current") or True,
            capture_bgra=lambda w, h: (calls.append(("capture", w, h)) or (b"frame", 4, 3)),
        )
        core = SimpleNamespace(
            hw_context=context,
            _pending_hw_frame=None,
            hw_readback=True,
            _frame_layout_logged=False,
        )
        receive_video(core, RETRO_HW_FRAME_BUFFER_VALID, 640, 480, 0)
        self.assertEqual(core._pending_hw_frame, (640, 480))
        self.assertFalse(calls)
        read_pending_hw_frame(core)
        self.assertEqual(calls, ["current", ("capture", 640, 480)])
        self.assertIsNone(core._pending_hw_frame)
        self.assertEqual((core.frame_bytes, core.frame_w, core.frame_h), (b"frame", 4, 3))
        self.assertEqual(core.frame_pitch, 16)
        self.assertEqual(core.pixel_format, RETRO_PIXEL_FORMAT_XRGB8888)
        self.assertTrue(core.frame_bottom_up)

    def test_readback_disabled_consumes_latch_without_native_work(self):
        context = SimpleNamespace(make_current=Mock(), capture_bgra=Mock())
        core = SimpleNamespace(
            hw_context=context,
            _pending_hw_frame=(10, 20),
            hw_readback=False,
            _frame_layout_logged=False,
            frame_bytes=b"old",
        )
        read_pending_hw_frame(core)
        self.assertIsNone(core._pending_hw_frame)
        self.assertTrue(core._frame_layout_logged)
        self.assertEqual(core.frame_bytes, b"old")
        context.make_current.assert_not_called()
        context.capture_bgra.assert_not_called()


if __name__ == "__main__":
    unittest.main()
