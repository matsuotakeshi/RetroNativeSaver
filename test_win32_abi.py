import ctypes
import os
import unittest

import win32_abi as abi


class Win32AbiTests(unittest.TestCase):
    def test_pointer_sized_values_preserve_signed_message_parameters(self):
        pointer_size = ctypes.sizeof(ctypes.c_void_p)
        for kind in (abi.HWND, abi.HDC, abi.WPARAM, abi.LPARAM, abi.LRESULT):
            self.assertEqual(ctypes.sizeof(kind), pointer_size)
        self.assertEqual(abi.LPARAM(-1).value, -1)
        self.assertEqual(abi.WPARAM(-1).value, (1 << (8 * pointer_size)) - 1)

    @unittest.skipUnless(os.name == "nt", "Win32 struct sizes")
    def test_native_structure_sizes(self):
        for structure, size in (
            (abi.RECT, 16),
            (abi.POINT, 8),
            (abi.SIZE, 8),
            (abi.PIXELFORMATDESCRIPTOR, 40),
            (abi.BITMAPINFOHEADER, 40),
            (abi.RGBQUAD, 4),
            (abi.BITMAPINFO, 44),
            (abi.BITMAPINFO_MASKS, 52),
            (abi.MONITORINFO, 40),
            (abi.BLENDFUNCTION, 4),
            (abi.PowerBroadcastSetting, 24),
        ):
            with self.subTest(structure=structure.__name__):
                self.assertEqual(ctypes.sizeof(structure), size)
