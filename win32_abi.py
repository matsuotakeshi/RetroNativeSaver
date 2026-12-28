"""Existing Win32 pointer types and structures; no DLL loading or callbacks."""

import ctypes
from ctypes import Structure, c_void_p, c_ulong, c_uint, c_int, c_wchar_p, c_long, c_ushort


# Pointer-sized Win32 integer types.  Using c_void_p for WPARAM/LPARAM or
# leaving ctypes to infer function signatures can truncate/overflow values on
# 64-bit Windows (notably mouse/system messages passed to DefWindowProcW).
LONG_PTR = ctypes.c_ssize_t
ULONG_PTR = ctypes.c_size_t
LRESULT = LONG_PTR
WPARAM = ULONG_PTR
LPARAM = LONG_PTR
HWND = c_void_p
HDC = c_void_p
HBITMAP = c_void_p
HGDIOBJ = c_void_p
HINSTANCE = c_void_p
HCURSOR = c_void_p
HBRUSH = c_void_p
HFONT = c_void_p
COLORREF = c_ulong
HGLRC = c_void_p


class WNDCLASSW(Structure):
    _fields_ = [
        ("style", c_uint),
        ("lpfnWndProc", c_void_p),
        ("cbClsExtra", c_int),
        ("cbWndExtra", c_int),
        ("hInstance", c_void_p),
        ("hIcon", c_void_p),
        ("hCursor", c_void_p),
        ("hbrBackground", c_void_p),
        ("lpszMenuName", c_wchar_p),
        ("lpszClassName", c_wchar_p),
    ]


class RECT(Structure):
    _fields_ = [("left", c_long), ("top", c_long), ("right", c_long), ("bottom", c_long)]


class POINT(Structure):
    _fields_ = [("x", c_long), ("y", c_long)]


class SIZE(Structure):
    _fields_ = [("cx", c_long), ("cy", c_long)]


class MSG(Structure):
    _fields_ = [
        ("hwnd", HWND),
        ("message", c_uint),
        ("wParam", WPARAM),
        ("lParam", LPARAM),
        ("time", c_ulong),
        ("pt", POINT),
    ]


class PIXELFORMATDESCRIPTOR(Structure):
    _fields_ = [
        ("nSize", c_ushort),
        ("nVersion", c_ushort),
        ("dwFlags", c_ulong),
        ("iPixelType", ctypes.c_ubyte),
        ("cColorBits", ctypes.c_ubyte),
        ("cRedBits", ctypes.c_ubyte),
        ("cRedShift", ctypes.c_ubyte),
        ("cGreenBits", ctypes.c_ubyte),
        ("cGreenShift", ctypes.c_ubyte),
        ("cBlueBits", ctypes.c_ubyte),
        ("cBlueShift", ctypes.c_ubyte),
        ("cAlphaBits", ctypes.c_ubyte),
        ("cAlphaShift", ctypes.c_ubyte),
        ("cAccumBits", ctypes.c_ubyte),
        ("cAccumRedBits", ctypes.c_ubyte),
        ("cAccumGreenBits", ctypes.c_ubyte),
        ("cAccumBlueBits", ctypes.c_ubyte),
        ("cAccumAlphaBits", ctypes.c_ubyte),
        ("cDepthBits", ctypes.c_ubyte),
        ("cStencilBits", ctypes.c_ubyte),
        ("cAuxBuffers", ctypes.c_ubyte),
        ("iLayerType", ctypes.c_ubyte),
        ("bReserved", ctypes.c_ubyte),
        ("dwLayerMask", c_ulong),
        ("dwVisibleMask", c_ulong),
        ("dwDamageMask", c_ulong),
    ]


class BITMAPINFOHEADER(Structure):
    _fields_ = [
        ("biSize", c_ulong),
        ("biWidth", c_long),
        ("biHeight", c_long),
        ("biPlanes", c_ushort),
        ("biBitCount", c_ushort),
        ("biCompression", c_ulong),
        ("biSizeImage", c_ulong),
        ("biXPelsPerMeter", c_long),
        ("biYPelsPerMeter", c_long),
        ("biClrUsed", c_ulong),
        ("biClrImportant", c_ulong),
    ]


class RGBQUAD(Structure):
    _fields_ = [
        ("rgbBlue", ctypes.c_ubyte),
        ("rgbGreen", ctypes.c_ubyte),
        ("rgbRed", ctypes.c_ubyte),
        ("rgbReserved", ctypes.c_ubyte),
    ]


class BITMAPINFO(Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", RGBQUAD * 1)]


class BITMAPINFO_MASKS(Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("masks", c_ulong * 3)]


class MONITORINFO(Structure):
    _fields_ = [
        ("cbSize", c_ulong),
        ("rcMonitor", RECT),
        ("rcWork", RECT),
        ("dwFlags", c_ulong),
    ]


class BLENDFUNCTION(Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_ubyte),
        ("BlendFlags", ctypes.c_ubyte),
        ("SourceConstantAlpha", ctypes.c_ubyte),
        ("AlphaFormat", ctypes.c_ubyte),
    ]


# Interactive-session display power notifications (Windows 8+).
class PowerBroadcastSetting(Structure):
    _fields_ = [
        ("guid", ctypes.c_ubyte * 16),
        ("length", ctypes.c_uint32),
        ("state", ctypes.c_uint32),
    ]


# GDI drawing constants.
DIB_RGB_COLORS = 0
SRCCOPY = 0x00CC0020
HALFTONE = 4
COLORONCOLOR = 3
BI_RGB = 0
BI_BITFIELDS = 3
BLACK_BRUSH = 4
TRANSPARENT = 1
FW_NORMAL = 400
DEFAULT_CHARSET = 1
OUT_DEFAULT_PRECIS = 0
CLIP_DEFAULT_PRECIS = 0
DEFAULT_QUALITY = 0
DEFAULT_PITCH = 0
FF_DONTCARE = 0
AC_SRC_OVER = 0x00
AC_SRC_ALPHA = 0x01


# Window message, geometry and desktop-redraw constants.
WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_KEYDOWN = 0x0100
WM_SYSKEYDOWN = 0x0104
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_RBUTTONDOWN = 0x0204
WM_MBUTTONDOWN = 0x0207
WM_MOUSEWHEEL = 0x020A
WM_PAINT = 0x000F
WM_ERASEBKGND = 0x0014
WM_DISPLAYCHANGE = 0x007E
WM_POWERBROADCAST = 0x0218
PBT_POWERSETTINGCHANGE = 0x8013
PBT_APMRESUMEAUTOMATIC = 0x0012
PBT_APMRESUMESUSPEND = 0x0007

WS_OVERLAPPEDWINDOW = 0x00CF0000
WS_POPUP = 0x80000000
WS_CHILD = 0x40000000
WS_VISIBLE = 0x10000000
SW_SHOW = 5
SW_HIDE = 0
CW_USEDEFAULT = 0x80000000
PM_REMOVE = 0x0001
IDC_ARROW = 32512
CS_HREDRAW = 0x0002
CS_VREDRAW = 0x0001
WS_EX_TOPMOST = 0x00000008
SM_CXSCREEN = 0
SM_CYSCREEN = 1
SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79


# Desktop-redraw flags used when the persistent black backdrop disappears.
RDW_INVALIDATE = 0x0001
RDW_INTERNALPAINT = 0x0002
RDW_ERASE = 0x0004
RDW_ALLCHILDREN = 0x0080
RDW_UPDATENOW = 0x0100
