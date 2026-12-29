import ctypes
import unittest
from unittest.mock import Mock

import win32_abi as abi
from win32_bindings import bind_process, bind_window, bind_display, bind_drawing


class Win32BindingTests(unittest.TestCase):
    def test_process_and_window_handles_are_not_truncated(self):
        kernel, user, gdi = Mock(), Mock(), Mock()
        bind_process(kernel)
        bind_window(kernel, user, gdi)

        self.assertIs(kernel.CreateJobObjectW.restype, ctypes.c_void_p)
        self.assertEqual(
            kernel.AssignProcessToJobObject.argtypes, [ctypes.c_void_p, ctypes.c_void_p]
        )
        self.assertIs(kernel.GetModuleHandleW.restype, abi.HINSTANCE)
        self.assertIs(user.CreateWindowExW.restype, abi.HWND)
        self.assertIs(user.GetDC.restype, abi.HDC)
        self.assertEqual(user.GetForegroundWindow.argtypes, [])
        self.assertIs(user.GetForegroundWindow.restype, abi.HWND)
        self.assertEqual(
            user.DefWindowProcW.argtypes, [abi.HWND, ctypes.c_uint, abi.WPARAM, abi.LPARAM]
        )
        self.assertIs(user.DefWindowProcW.restype, abi.LRESULT)

    def test_display_callback_and_drawing_signatures_use_shared_abi(self):
        user, gdi, gl, blend = Mock(), Mock(), Mock(), Mock()
        monitor = ctypes.c_void_p
        callback = ctypes.CFUNCTYPE(
            ctypes.c_bool, monitor, abi.HDC, ctypes.POINTER(abi.RECT), abi.LPARAM
        )
        bind_display(user, callback, monitor)
        bind_drawing(gdi, gl, blend)

        self.assertEqual(
            user.EnumDisplayMonitors.argtypes,
            [abi.HDC, ctypes.POINTER(abi.RECT), callback, abi.LPARAM],
        )
        self.assertEqual(user.GetMonitorInfoW.argtypes, [monitor, ctypes.POINTER(abi.MONITORINFO)])
        self.assertIs(gdi.CreateCompatibleBitmap.restype, abi.HBITMAP)
        self.assertIs(gdi.SelectObject.restype, abi.HGDIOBJ)
        self.assertEqual(
            gdi.ChoosePixelFormat.argtypes, [abi.HDC, ctypes.POINTER(abi.PIXELFORMATDESCRIPTOR)]
        )
        self.assertIs(gl.wglCreateContext.restype, abi.HGLRC)
        self.assertIs(gl.wglGetProcAddress.restype, ctypes.c_void_p)
        self.assertIs(blend.AlphaBlend.argtypes[-1], abi.BLENDFUNCTION)
