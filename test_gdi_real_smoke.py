"""Real offscreen Win32 GDI smoke test; never presents to the desktop."""

import ctypes
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch


def exercise_surface():
    # Run in an isolated interpreter, leaving test-runner streams and globals untouched.
    import product_runtime

    with patch.object(
        product_runtime, "initialize_logging", return_value=(Path.cwd() / "logs", None, None)
    ):
        import native_saver as native

    import gdi_surface
    import win32_runtime

    if native.gdi32 is not win32_runtime.gdi32 or native.user32 is not win32_runtime.user32:
        raise AssertionError("Native runtime must reuse the already bound Win32 DLL handles")
    if native.GDIDrawingSurface is not gdi_surface.GDIDrawingSurface:
        raise AssertionError("Native drawing class must be the shared implementation")
    surface = native.GDIDrawingSurface()
    surface.hwnd = native.user32.GetDesktopWindow()
    if not surface.hwnd:
        raise AssertionError("No desktop window for the compatible memory DC")
    surface._init_backbuffer_state()
    surface._init_overlay_state()
    surface.stretch_blt_mode = native.COLORONCOLOR
    surface.client_size = lambda: (2, 2)

    get_pixel = native.gdi32.GetPixel
    get_pixel.argtypes = [native.HDC, ctypes.c_int, ctypes.c_int]
    get_pixel.restype = ctypes.c_uint32

    def check_pixels(expected):
        actual = [get_pixel(surface.mem_dc, x, y) for y in range(2) for x in range(2)]
        if actual != expected:
            raise AssertionError(f"Expected offscreen COLORREFs {expected!r}; got {actual!r}")

    try:
        surface.begin_composite()
        check_pixels([0] * 4)
        # Little-endian XRGB8888: red, green, blue, white, top row first.
        frame = bytes.fromhex("0000ff00 00ff0000 ff000000 ffffff00")
        surface.draw_frame_to_rect(
            frame, 2, 2, 8, native.RETRO_PIXEL_FORMAT_XRGB8888, 1.0, 0, 0, 2, 2
        )
        expected = [0x0000FF, 0x00FF00, 0xFF0000, 0xFFFFFF]
        check_pixels(expected)
        # Exercise the 16-bit bitfield masks with the same colors.
        for pixel_format, hex_data in (
            (native.RETRO_PIXEL_FORMAT_RGB565, "00f8 e007 1f00 ffff"),
            (native.RETRO_PIXEL_FORMAT_0RGB1555, "007c e003 1f00 ff7f"),
        ):
            surface.begin_composite()
            surface.draw_frame_to_rect(
                bytes.fromhex(hex_data), 2, 2, 4, pixel_format, 1.0, 0, 0, 2, 2
            )
            check_pixels(expected)
        # The captured frame can also be bottom-up.
        surface.begin_composite()
        surface.draw_frame_to_rect(
            frame[8:] + frame[:8],
            2,
            2,
            8,
            native.RETRO_PIXEL_FORMAT_XRGB8888,
            1.0,
            0,
            0,
            2,
            2,
            bottom_up=True,
        )
        check_pixels(expected)
        # Reallocate the real backing bitmap/DC and verify a new clear.
        surface.client_size = lambda: (4, 4)
        surface.begin_composite()
        if (surface.mem_w, surface.mem_h) != (4, 4):
            raise AssertionError("Backbuffer resize did not update dimensions")
        check_pixels([0] * 4)
    finally:
        if not surface._dispose_backbuffer():
            raise AssertionError("Could not release offscreen backing bitmap/DC")
    if any((surface.mem_dc, surface.mem_bitmap, surface.mem_old_bitmap)):
        raise AssertionError("Offscreen resource references remained after disposal")
    if getattr(surface, "_pending_window_dcs", []):
        raise AssertionError("A borrowed desktop DC could not be released")


class RealGdiSmokeTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows GDI integration")
    def test_real_offscreen_composite_resize_and_dispose(self):
        result = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), "--gdi-smoke-child"],
            cwd=Path(__file__).resolve().parent,
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    if "--gdi-smoke-child" in sys.argv:
        exercise_surface()
    else:
        unittest.main()
