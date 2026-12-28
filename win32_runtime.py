"""Load and bind the shared Win32 DLL handles once, in native startup order."""

import ctypes
from ctypes import POINTER, c_bool, c_long, c_uint, c_void_p
import uuid

from win32_abi import HDC, HWND, LPARAM, LRESULT, RECT, WPARAM
from win32_bindings import bind_process, bind_window, bind_display, bind_drawing


user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
kernel32 = ctypes.windll.kernel32
msimg32 = ctypes.windll.msimg32
opengl32 = ctypes.windll.opengl32
try:
    dwmapi = ctypes.windll.dwmapi
    dwmapi.DwmFlush.argtypes = []
    dwmapi.DwmFlush.restype = c_long
except Exception:
    dwmapi = None
bind_process(kernel32)

HMONITOR = c_void_p
MONITORENUMPROC = ctypes.WINFUNCTYPE(c_bool, HMONITOR, HDC, POINTER(RECT), LPARAM)

WNDPROC = ctypes.WINFUNCTYPE(LRESULT, HWND, c_uint, WPARAM, LPARAM)

bind_window(kernel32, user32, gdi32)

SESSION_DISPLAY_GUID = uuid.UUID("2b84c20e-ad23-4ddf-93db-05ffbd7efca5").bytes_le
bind_display(user32, MONITORENUMPROC, HMONITOR)

bind_drawing(gdi32, opengl32, msimg32)
