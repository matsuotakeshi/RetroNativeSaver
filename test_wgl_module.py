"""Verify the extracted WGL module shares the runtime's bound Win32 ABI."""

import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from libretro_abi import decode_cstr


def exercise_import():
    import product_runtime

    with patch.object(
        product_runtime, "initialize_logging", return_value=(Path.cwd() / "logs", None, None)
    ):
        import native_saver as native

    import wgl_context
    import win32_abi
    import win32_runtime

    assert native.WGLHardwareContext is wgl_context.WGLHardwareContext
    assert native.decode_cstr is decode_cstr is wgl_context.decode_cstr
    for name in ("user32", "gdi32", "kernel32", "opengl32"):
        assert getattr(wgl_context, name) is getattr(native, name) is getattr(win32_runtime, name)
    for name in ("HDC", "HGLRC", "PIXELFORMATDESCRIPTOR", "WS_POPUP"):
        assert getattr(wgl_context, name) is getattr(native, name) is getattr(win32_abi, name)
    constants = {name for name in vars(wgl_context) if name.startswith(("PFD_", "WGL_", "GL_"))}
    assert len(constants) == 33
    for name in constants:
        assert getattr(native, name) == getattr(wgl_context, name)

    # No actual GPU/context creation is required for this import and ownership check.
    owner = native.WGLHardwareContext()
    assert (owner.width, owner.height, owner.context_type) == (
        640,
        480,
        native.RETRO_HW_CONTEXT_OPENGL,
    )
    assert owner.hglrc is None
    assert owner.hwnd is None and owner.hdc is None
    assert not owner.shared_context_enabled and not owner._ready
    assert owner.fbo == owner.frontend_read_fbo == 0


class WglModuleTests(unittest.TestCase):
    def test_shared_string_decoder(self):
        self.assertEqual(decode_cstr(None), "")
        self.assertEqual(decode_cstr(b""), "")
        self.assertEqual(decode_cstr(b"GL"), "GL")
        self.assertEqual(decode_cstr(b"\xff"), "\ufffd")

    @unittest.skipUnless(os.name == "nt", "Windows DLL binding integration")
    def test_runtime_identity(self):
        result = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), "--wgl-module-child"],
            cwd=Path(__file__).resolve().parent,
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    if "--wgl-module-child" in sys.argv:
        exercise_import()
    else:
        unittest.main()
