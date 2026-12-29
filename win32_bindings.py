"""Existing Win32 API signatures, bound to the caller's DLL handles."""

import ctypes
from ctypes import POINTER, c_void_p, c_uint, c_bool, c_ulong, c_wchar_p, c_int, c_char_p, c_ushort

from win32_abi import (
    HINSTANCE,
    HWND,
    HDC,
    HCURSOR,
    HBRUSH,
    HBITMAP,
    HGDIOBJ,
    HFONT,
    HGLRC,
    WPARAM,
    LPARAM,
    LRESULT,
    COLORREF,
    POINT,
    RECT,
    SIZE,
    MSG,
    WNDCLASSW,
    MONITORINFO,
    PIXELFORMATDESCRIPTOR,
    BLENDFUNCTION,
)


def bind_process(kernel32):
    kernel32.GetCurrentProcess.argtypes = []
    kernel32.GetCurrentProcess.restype = c_void_p
    kernel32.TerminateProcess.argtypes = [c_void_p, c_uint]
    kernel32.TerminateProcess.restype = c_bool

    kernel32.GetLastError.argtypes = []
    kernel32.GetLastError.restype = c_ulong
    kernel32.TerminateJobObject.argtypes = [c_void_p, c_uint]
    kernel32.TerminateJobObject.restype = c_bool
    kernel32.CloseHandle.argtypes = [c_void_p]
    kernel32.CloseHandle.restype = c_bool
    kernel32.CreateJobObjectW.argtypes = [c_void_p, c_wchar_p]
    kernel32.CreateJobObjectW.restype = c_void_p
    kernel32.SetInformationJobObject.argtypes = [c_void_p, c_int, c_void_p, c_ulong]
    kernel32.SetInformationJobObject.restype = c_bool
    kernel32.AssignProcessToJobObject.argtypes = [c_void_p, c_void_p]
    kernel32.AssignProcessToJobObject.restype = c_bool


def bind_window(kernel32, user32, gdi32):
    # Explicit Win32 signatures are important on 64-bit Windows. Without these,
    # ctypes assumes c_int for return values/arguments it cannot infer, which may
    # truncate HWND/HDC/HBITMAP and overflow pointer-sized LPARAM values.
    kernel32.GetModuleHandleW.argtypes = [c_wchar_p]
    kernel32.GetModuleHandleW.restype = HINSTANCE
    kernel32.FreeLibrary.argtypes = [c_void_p]
    kernel32.FreeLibrary.restype = c_bool
    kernel32.GetProcAddress.argtypes = [c_void_p, c_char_p]
    kernel32.GetProcAddress.restype = c_void_p

    user32.GetCursorPos.argtypes = [POINTER(POINT)]
    user32.GetCursorPos.restype = c_int

    user32.DefWindowProcW.argtypes = [HWND, c_uint, WPARAM, LPARAM]
    user32.DefWindowProcW.restype = LRESULT
    user32.PostMessageW.argtypes = [HWND, c_uint, WPARAM, LPARAM]
    user32.PostMessageW.restype = c_bool
    user32.DestroyWindow.argtypes = [HWND]
    user32.DestroyWindow.restype = c_bool
    user32.PostQuitMessage.argtypes = [c_int]
    user32.PostQuitMessage.restype = None

    user32.LoadCursorW.argtypes = [HINSTANCE, c_void_p]
    user32.LoadCursorW.restype = HCURSOR
    user32.RegisterClassW.argtypes = [POINTER(WNDCLASSW)]
    user32.RegisterClassW.restype = c_ushort
    user32.CreateWindowExW.argtypes = [
        c_ulong,
        c_wchar_p,
        c_wchar_p,
        c_ulong,
        c_int,
        c_int,
        c_int,
        c_int,
        HWND,
        c_void_p,
        HINSTANCE,
        c_void_p,
    ]
    user32.CreateWindowExW.restype = HWND
    user32.ShowWindow.argtypes = [HWND, c_int]
    user32.ShowWindow.restype = c_bool
    user32.UpdateWindow.argtypes = [HWND]
    user32.UpdateWindow.restype = c_bool
    user32.GetClientRect.argtypes = [HWND, POINTER(RECT)]
    user32.GetClientRect.restype = c_bool
    user32.IsWindow.argtypes = [HWND]
    user32.IsWindow.restype = c_bool
    user32.GetDC.argtypes = [HWND]
    user32.GetDC.restype = HDC
    user32.ReleaseDC.argtypes = [HWND, HDC]
    user32.ReleaseDC.restype = c_int
    user32.FillRect.argtypes = [HDC, POINTER(RECT), HBRUSH]
    user32.FillRect.restype = c_int
    gdi32.SetDCBrushColor.argtypes = [HDC, ctypes.c_uint32]
    gdi32.SetDCBrushColor.restype = ctypes.c_uint32
    user32.GetSystemMetrics.argtypes = [c_int]
    user32.GetSystemMetrics.restype = c_int
    user32.PeekMessageW.argtypes = [POINTER(MSG), HWND, c_uint, c_uint, c_uint]
    user32.PeekMessageW.restype = c_bool
    user32.TranslateMessage.argtypes = [POINTER(MSG)]
    user32.TranslateMessage.restype = c_bool
    user32.DispatchMessageW.argtypes = [POINTER(MSG)]
    user32.DispatchMessageW.restype = LRESULT
    user32.ShowCursor.argtypes = [c_bool]
    user32.ShowCursor.restype = c_int
    user32.MessageBoxW.argtypes = [HWND, c_wchar_p, c_wchar_p, c_uint]
    user32.MessageBoxW.restype = c_int

    user32.GetDesktopWindow.argtypes = []
    user32.GetDesktopWindow.restype = HWND
    user32.GetShellWindow.argtypes = []
    user32.GetShellWindow.restype = HWND
    user32.InvalidateRect.argtypes = [HWND, POINTER(RECT), c_bool]
    user32.InvalidateRect.restype = c_bool
    user32.RedrawWindow.argtypes = [HWND, POINTER(RECT), c_void_p, c_uint]
    user32.RedrawWindow.restype = c_bool
    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = HWND
    user32.SetForegroundWindow.argtypes = [HWND]
    user32.SetForegroundWindow.restype = c_bool


def bind_display(user32, MONITORENUMPROC, HMONITOR):
    user32.RegisterPowerSettingNotification.argtypes = [HWND, c_void_p, c_ulong]
    user32.RegisterPowerSettingNotification.restype = c_void_p
    user32.UnregisterPowerSettingNotification.argtypes = [c_void_p]
    user32.UnregisterPowerSettingNotification.restype = c_bool

    user32.EnumDisplayMonitors.argtypes = [HDC, POINTER(RECT), MONITORENUMPROC, LPARAM]
    user32.EnumDisplayMonitors.restype = c_bool
    user32.GetMonitorInfoW.argtypes = [HMONITOR, POINTER(MONITORINFO)]
    user32.GetMonitorInfoW.restype = c_bool


def bind_drawing(gdi32, opengl32, msimg32):
    gdi32.CreateCompatibleDC.argtypes = [HDC]
    gdi32.CreateCompatibleDC.restype = HDC
    gdi32.CreateCompatibleBitmap.argtypes = [HDC, c_int, c_int]
    gdi32.CreateCompatibleBitmap.restype = HBITMAP
    gdi32.SelectObject.argtypes = [HDC, HGDIOBJ]
    gdi32.SelectObject.restype = HGDIOBJ
    gdi32.DeleteObject.argtypes = [HGDIOBJ]
    gdi32.DeleteObject.restype = c_bool
    gdi32.DeleteDC.argtypes = [HDC]
    gdi32.DeleteDC.restype = c_bool
    gdi32.GetStockObject.argtypes = [c_int]
    gdi32.GetStockObject.restype = HGDIOBJ
    gdi32.SetStretchBltMode.argtypes = [HDC, c_int]
    gdi32.SetStretchBltMode.restype = c_int
    gdi32.StretchDIBits.argtypes = [
        HDC,
        c_int,
        c_int,
        c_int,
        c_int,
        c_int,
        c_int,
        c_int,
        c_int,
        c_void_p,
        c_void_p,
        c_uint,
        c_ulong,
    ]
    gdi32.StretchDIBits.restype = c_int
    gdi32.BitBlt.argtypes = [
        HDC,
        c_int,
        c_int,
        c_int,
        c_int,
        HDC,
        c_int,
        c_int,
        c_ulong,
    ]
    gdi32.BitBlt.restype = c_bool
    gdi32.CreateFontW.argtypes = [
        c_int,
        c_int,
        c_int,
        c_int,
        c_int,
        c_ulong,
        c_ulong,
        c_ulong,
        c_ulong,
        c_ulong,
        c_ulong,
        c_ulong,
        c_ulong,
        c_wchar_p,
    ]
    gdi32.CreateFontW.restype = HFONT
    gdi32.SetTextColor.argtypes = [HDC, COLORREF]
    gdi32.SetTextColor.restype = COLORREF
    gdi32.SetBkMode.argtypes = [HDC, c_int]
    gdi32.SetBkMode.restype = c_int
    gdi32.GetTextExtentPoint32W.argtypes = [HDC, c_wchar_p, c_int, POINTER(SIZE)]
    gdi32.GetTextExtentPoint32W.restype = c_bool
    gdi32.TextOutW.argtypes = [HDC, c_int, c_int, c_wchar_p, c_int]
    gdi32.TextOutW.restype = c_bool
    gdi32.SaveDC.argtypes = [HDC]
    gdi32.SaveDC.restype = c_int
    gdi32.RestoreDC.argtypes = [HDC, c_int]
    gdi32.RestoreDC.restype = c_bool
    gdi32.IntersectClipRect.argtypes = [HDC, c_int, c_int, c_int, c_int]
    gdi32.IntersectClipRect.restype = c_int
    gdi32.ChoosePixelFormat.argtypes = [HDC, POINTER(PIXELFORMATDESCRIPTOR)]
    gdi32.ChoosePixelFormat.restype = c_int
    gdi32.SetPixelFormat.argtypes = [HDC, c_int, POINTER(PIXELFORMATDESCRIPTOR)]
    gdi32.SetPixelFormat.restype = c_bool
    gdi32.SwapBuffers.argtypes = [HDC]
    gdi32.SwapBuffers.restype = c_bool

    opengl32.glGetError.argtypes = []
    opengl32.glGetError.restype = c_uint

    opengl32.wglCreateContext.argtypes = [HDC]
    opengl32.wglCreateContext.restype = HGLRC
    opengl32.wglDeleteContext.argtypes = [HGLRC]
    opengl32.wglDeleteContext.restype = c_bool
    opengl32.wglMakeCurrent.argtypes = [HDC, HGLRC]
    opengl32.wglMakeCurrent.restype = c_bool
    opengl32.wglShareLists.argtypes = [HGLRC, HGLRC]
    opengl32.wglShareLists.restype = c_bool
    opengl32.wglGetProcAddress.argtypes = [c_char_p]
    opengl32.wglGetProcAddress.restype = c_void_p
    opengl32.glReadPixels.argtypes = [c_int, c_int, c_int, c_int, c_uint, c_uint, c_void_p]
    opengl32.glReadPixels.restype = None
    opengl32.glFinish.argtypes = []
    opengl32.glFinish.restype = None
    opengl32.glPixelStorei.argtypes = [c_uint, c_int]
    opengl32.glPixelStorei.restype = None
    opengl32.glReadBuffer.argtypes = [c_uint]
    opengl32.glReadBuffer.restype = None
    opengl32.glGetIntegerv.argtypes = [c_uint, POINTER(c_int)]
    opengl32.glGetIntegerv.restype = None
    opengl32.glGetString.argtypes = [c_uint]
    opengl32.glGetString.restype = c_char_p

    msimg32.AlphaBlend.argtypes = [
        HDC,
        c_int,
        c_int,
        c_int,
        c_int,
        HDC,
        c_int,
        c_int,
        c_int,
        c_int,
        BLENDFUNCTION,
    ]
    msimg32.AlphaBlend.restype = c_bool
