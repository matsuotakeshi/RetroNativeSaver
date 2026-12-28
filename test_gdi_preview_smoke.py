"""Exercise a real preview child HWND without showing its hidden parent."""

import ctypes
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch


def exercise_preview():
    import product_runtime

    with patch.object(
        product_runtime, "initialize_logging", return_value=(Path.cwd() / "logs", None, None)
    ):
        import native_saver as native

    from gdi_window import GDIWindow

    if native.GDIWindow is not GDIWindow:
        raise AssertionError("Native window class must be the shared implementation")
    api = native.user32
    is_visible = api.IsWindowVisible
    is_visible.argtypes = [native.HWND]
    is_visible.restype = ctypes.c_bool
    parent = api.CreateWindowExW(
        0,
        "STATIC",
        "Hidden preview test",
        native.WS_POPUP,
        0,
        0,
        64,
        48,
        None,
        None,
        native.kernel32.GetModuleHandleW(None),
        None,
    )
    if not parent:
        raise ctypes.WinError()
    window = None
    try:
        if is_visible(parent):
            raise AssertionError("Test parent must remain hidden")
        window = native.GDIWindow(parent_hwnd=parent, preview_mode=True, hide_cursor=False)
        window._class_name = "RetroNativeHiddenPreviewTest"
        if not window.create() or not api.IsWindow(window.hwnd):
            raise AssertionError("Preview child was not created")
        child = window.hwnd
        if is_visible(child) or window.client_size() != (64, 48):
            raise AssertionError("Preview child must be hidden with the parent client size")
        if window.cursor_hidden or window.power_notification:
            raise AssertionError("Preview must not hide cursor or register power notifications")
        window.begin_composite()
        window.present()
        if not api.PostMessageW(child, native.WM_CLOSE, 0, 0):
            raise ctypes.WinError()
        window.pump()
        if not window.should_close or api.IsWindow(child):
            raise AssertionError("WM_CLOSE must end the preview and destroy its HWND")
        window.close()
        if any((window.hwnd, window.mem_dc, window.mem_bitmap, window.mem_old_bitmap)):
            raise AssertionError("Preview cleanup left window/backbuffer state")
        window.close()
        if not api.IsWindow(parent) or is_visible(parent):
            raise AssertionError("Preview does not own or expose its parent")
    finally:
        if window is not None:
            window.close()
        if not api.DestroyWindow(parent):
            raise ctypes.WinError()


class RealPreviewSmokeTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows preview HWND integration")
    def test_hidden_preview_child_lifecycle(self):
        result = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), "--preview-smoke-child"],
            cwd=Path(__file__).resolve().parent,
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    if "--preview-smoke-child" in sys.argv:
        exercise_preview()
    else:
        unittest.main()
