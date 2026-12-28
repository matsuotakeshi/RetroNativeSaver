"""GDI drawing and backing-resource ownership, independent of window and core lifetime."""

from __future__ import annotations

import ctypes
from ctypes import byref

from libretro_abi import RETRO_PIXEL_FORMAT_RGB565, RETRO_PIXEL_FORMAT_XRGB8888
from win32_abi import (
    AC_SRC_OVER,
    BITMAPINFO,
    BITMAPINFOHEADER,
    BITMAPINFO_MASKS,
    BI_BITFIELDS,
    BI_RGB,
    BLACK_BRUSH,
    BLENDFUNCTION,
    CLIP_DEFAULT_PRECIS,
    DEFAULT_CHARSET,
    DEFAULT_PITCH,
    DEFAULT_QUALITY,
    DIB_RGB_COLORS,
    FF_DONTCARE,
    FW_NORMAL,
    HALFTONE,
    HFONT,
    OUT_DEFAULT_PRECIS,
    RECT,
    SIZE,
    SRCCOPY,
    TRANSPARENT,
)
from win32_runtime import gdi32, msimg32, user32


class GDIDrawingSurface:
    """Drawing methods for GDIWindow; all handles stay on the same instance.

    The window supplies hwnd and client_size(), initializes the two drawing
    state groups, and controls cleanup ordering. This class owns no separate
    window, callback, timer, or lifetime.
    """

    def _init_backbuffer_state(self):
        self.mem_dc = None
        self.mem_bitmap = None
        self.mem_old_bitmap = None
        self.mem_w = 0
        self.mem_h = 0

    def _init_overlay_state(self):
        self.overlay_system_font = None
        self.overlay_game_font = None
        self.overlay_bg_dc = None
        self.overlay_bg_bitmap = None
        self.overlay_bg_old_bitmap = None

    def _dispose_backbuffer(self):
        from gdi_safety import dispose_bitmap

        return dispose_bitmap(self, gdi32, "mem_dc", "mem_bitmap", "mem_old_bitmap")

    def _create_backbuffer(self, width, height):
        from gdi_safety import checked, selected, release_dc, GDIError, require_released_window_dcs

        require_released_window_dcs(self, user32)
        if self.mem_dc or self.mem_bitmap:
            raise GDIError("Cannot overwrite an unresolved backbuffer")
        hdc = checked("GetDC", user32.GetDC, self.hwnd)
        try:
            self.mem_dc = checked("CreateCompatibleDC", gdi32.CreateCompatibleDC, hdc)
            self.mem_bitmap = checked(
                "CreateCompatibleBitmap", gdi32.CreateCompatibleBitmap, hdc, width, height
            )
            self.mem_old_bitmap = selected(gdi32.SelectObject, self.mem_dc, self.mem_bitmap)
            self.mem_w, self.mem_h = width, height
        except Exception:
            self._dispose_backbuffer()
            raise
        finally:
            release_dc(user32, self.hwnd, hdc, self)

    def _dispose_overlay_fonts(self):
        from gdi_safety import dispose_fonts

        dispose_fonts(self, gdi32)

    def _ensure_backbuffer(self, width: int, height: int):
        if width == self.mem_w and height == self.mem_h and self.mem_dc and self.mem_bitmap:
            return

        # Dispose old backing bitmap/DC first.
        from gdi_safety import GDIError

        if not self._dispose_overlay_bg_resources():
            raise GDIError("Overlay resources could not be released before resize")
        if not self._dispose_backbuffer():
            raise GDIError("Backbuffer could not be released before resize")
        self._create_backbuffer(width, height)

    def begin_composite(self):
        from gdi_safety import checked

        if not self.hwnd:
            return
        dst_w, dst_h = self.client_size()
        self._ensure_backbuffer(dst_w, dst_h)
        rect = RECT(0, 0, dst_w, dst_h)
        brush = checked("GetStockObject", gdi32.GetStockObject, BLACK_BRUSH)
        checked("FillRect", user32.FillRect, self.mem_dc, byref(rect), brush)

    def _fit_inside(
        self, src_w: int, src_h: int, display_aspect: float, x: int, y: int, w: int, h: int
    ):
        from screen_layout import fit_inside

        return fit_inside(src_w, src_h, display_aspect, x, y, w, h)

    def _pack_dib_rows(
        self, frame_bytes: bytes, src_w: int, src_h: int, src_pitch: int, bytes_per_pixel: int
    ):
        from frame_format import pack_dib_rows

        return pack_dib_rows(frame_bytes, src_w, src_h, src_pitch, bytes_per_pixel)

    def _make_bitmap_info(self, src_w, src_h, dib_stride, pixel_format, bottom_up):
        is_xrgb = pixel_format == RETRO_PIXEL_FORMAT_XRGB8888
        bmi = BITMAPINFO() if is_xrgb else BITMAPINFO_MASKS()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = src_w
        bmi.bmiHeader.biHeight = src_h if bottom_up else -src_h
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32 if is_xrgb else 16
        bmi.bmiHeader.biCompression = BI_RGB if is_xrgb else BI_BITFIELDS
        bmi.bmiHeader.biSizeImage = dib_stride * src_h
        if not is_xrgb:
            if pixel_format == RETRO_PIXEL_FORMAT_RGB565:
                bmi.masks[0] = 0xF800
                bmi.masks[1] = 0x07E0
                bmi.masks[2] = 0x001F
            else:  # 0RGB1555, including the existing unknown-format fallback.
                bmi.masks[0] = 0x7C00
                bmi.masks[1] = 0x03E0
                bmi.masks[2] = 0x001F
        return bmi

    def draw_frame_to_rect(
        self,
        frame_bytes: bytes,
        src_w: int,
        src_h: int,
        src_pitch: int,
        pixel_format: int,
        display_aspect: float,
        x: int,
        y: int,
        w: int,
        h: int,
        bottom_up: bool = False,
    ):
        from gdi_safety import checked

        if not self.hwnd or not frame_bytes:
            return

        dx, dy, dw, dh = self._fit_inside(src_w, src_h, display_aspect, x, y, w, h)
        checked(
            "SetStretchBltMode",
            gdi32.SetStretchBltMode,
            self.mem_dc,
            getattr(self, "stretch_blt_mode", HALFTONE),
        )

        bytes_per_pixel = 4 if pixel_format == RETRO_PIXEL_FORMAT_XRGB8888 else 2
        dib_bytes, dib_stride = self._pack_dib_rows(
            frame_bytes, src_w, src_h, src_pitch, bytes_per_pixel
        )
        buf = ctypes.create_string_buffer(dib_bytes)

        bmi = self._make_bitmap_info(src_w, src_h, dib_stride, pixel_format, bottom_up)
        bmi_ptr = byref(bmi)

        checked(
            "StretchDIBits",
            gdi32.StretchDIBits,
            self.mem_dc,
            dx,
            dy,
            dw,
            dh,
            0,
            0,
            src_w,
            src_h,
            buf,
            bmi_ptr,
            DIB_RGB_COLORS,
            SRCCOPY,
        )

    def _dispose_overlay_bg_resources(self):
        self._overlay_bg_ready = False
        from gdi_safety import dispose_bitmap

        return dispose_bitmap(
            self, gdi32, "overlay_bg_dc", "overlay_bg_bitmap", "overlay_bg_old_bitmap"
        )

    def _ensure_overlay_bg_resources(self):
        from gdi_safety import checked, selected

        if (
            self.overlay_bg_dc
            and self.overlay_bg_bitmap
            and self.overlay_bg_old_bitmap
            and getattr(self, "_overlay_bg_ready", True)
        ):
            return
        if not self.mem_dc:
            return
        if not self._dispose_overlay_bg_resources():
            return
        try:
            self.overlay_bg_dc = checked(
                "CreateCompatibleDC", gdi32.CreateCompatibleDC, self.mem_dc
            )
            self.overlay_bg_bitmap = checked(
                "CreateCompatibleBitmap", gdi32.CreateCompatibleBitmap, self.mem_dc, 1, 1
            )
            self.overlay_bg_old_bitmap = selected(
                gdi32.SelectObject, self.overlay_bg_dc, self.overlay_bg_bitmap
            )
            black = RECT(0, 0, 1, 1)
            brush = checked("GetStockObject", gdi32.GetStockObject, BLACK_BRUSH)
            checked("FillRect", user32.FillRect, self.overlay_bg_dc, byref(black), brush)
            self._overlay_bg_ready = True
        except Exception as exc:
            print(f"[gdi] overlay background unavailable: {exc}", flush=True)
            self._dispose_overlay_bg_resources()

    def _draw_overlay_background(self, x: int, y: int, w: int, h: int, alpha: int):
        if w <= 0 or h <= 0:
            return

        alpha = max(0, min(255, int(alpha)))
        if alpha <= 0:
            return

        box = RECT(x, y, x + w, y + h)

        if alpha >= 255:
            self._fill_overlay_black(box)
            return

        self._ensure_overlay_bg_resources()
        if not (
            self.overlay_bg_dc
            and self.overlay_bg_bitmap
            and self.overlay_bg_old_bitmap
            and getattr(self, "_overlay_bg_ready", True)
        ):
            self._fill_overlay_black(box)
            return

        self._blend_overlay_background(x, y, w, h, alpha, box)

    def _fill_overlay_black(self, box):
        from gdi_safety import checked

        brush = checked("GetStockObject", gdi32.GetStockObject, BLACK_BRUSH)
        checked("FillRect", user32.FillRect, self.mem_dc, byref(box), brush)

    def _blend_overlay_background(self, x, y, w, h, alpha, box):
        blend = BLENDFUNCTION(AC_SRC_OVER, 0, alpha, 0)
        ok = msimg32.AlphaBlend(
            self.mem_dc,
            x,
            y,
            w,
            h,
            self.overlay_bg_dc,
            0,
            0,
            1,
            1,
            blend,
        )
        if not ok:
            self._fill_overlay_black(box)

    @staticmethod
    def _colorref_from_hex(value: str, default="#B8B8B8"):
        from frame_format import colorref_from_hex

        return colorref_from_hex(value, default)

    def _create_overlay_font(self, pixel_size, minimum):
        from gdi_safety import checked

        return checked(
            "CreateFontW",
            gdi32.CreateFontW,
            -max(minimum, int(pixel_size)),
            0,
            0,
            0,
            FW_NORMAL,
            False,
            False,
            False,
            DEFAULT_CHARSET,
            OUT_DEFAULT_PRECIS,
            CLIP_DEFAULT_PRECIS,
            DEFAULT_QUALITY,
            DEFAULT_PITCH | FF_DONTCARE,
            "Segoe UI",
        )

    def _ensure_overlay_fonts(self, system_px: int, game_px: int):
        if not self.overlay_system_font:
            self.overlay_system_font = self._create_overlay_font(system_px, 8)
        if not self.overlay_game_font:
            self.overlay_game_font = self._create_overlay_font(game_px, 9)

    def _draw_overlay_line(
        self,
        text_value: str,
        font: HFONT,
        color: int,
        x: int,
        y: int,
        padding: int,
        background_alpha: int,
        *,
        top_padding=None,
        bottom_padding=None,
    ):
        from gdi_safety import selected

        if not text_value or not font:
            return 0

        old_font = selected(gdi32.SelectObject, self.mem_dc, font)
        try:
            size = SIZE()
            if not gdi32.GetTextExtentPoint32W(
                self.mem_dc, text_value, len(text_value), byref(size)
            ):
                return 0

            top_padding = padding if top_padding is None else top_padding
            bottom_padding = padding if bottom_padding is None else bottom_padding
            box_w = int(size.cx) + padding * 2
            box_h = int(size.cy) + top_padding + bottom_padding
            self._draw_overlay_background(
                x,
                y,
                box_w,
                box_h,
                background_alpha,
            )

            self._paint_overlay_text(text_value, color, x, y, padding, top_padding=top_padding)
            return box_h
        finally:
            selected(gdi32.SelectObject, self.mem_dc, old_font)

    def _paint_overlay_text(self, text_value, color, x, y, padding, *, top_padding=None):
        from gdi_safety import checked

        checked("SetBkMode", gdi32.SetBkMode, self.mem_dc, TRANSPARENT)
        checked(
            "SetTextColor", gdi32.SetTextColor, self.mem_dc, color, invalid=(None, -1, 0xFFFFFFFF)
        )
        checked(
            "TextOutW",
            gdi32.TextOutW,
            self.mem_dc,
            x + padding,
            y + (padding if top_padding is None else top_padding),
            text_value,
            len(text_value),
        )

    def draw_fade_black(self, alpha: int):
        """Blend black over the complete client area for cycle fades."""
        if not self.hwnd or not self.mem_dc:
            return
        dst_w, dst_h = self.client_size()
        self._draw_overlay_background(
            0,
            0,
            dst_w,
            dst_h,
            max(0, min(255, int(alpha))),
        )

    def draw_overlay(
        self, system_name: str, game_name: str, x: int, y: int, w: int, h: int, overlay_cfg: dict
    ):
        if not overlay_cfg.get("enabled", True):
            return

        from title_metadata import display_system_name

        system_name = display_system_name(system_name)

        if overlay_cfg.get("scroll_enabled", True):
            from overlay_scroll import draw

            draw(self, gdi32, SIZE, system_name, game_name, x, y, w, h, overlay_cfg)
            return

        margin = max(0, int(overlay_cfg.get("margin", 6)))
        padding = max(0, int(overlay_cfg.get("padding", 4)))
        system_px = int(overlay_cfg.get("system_font_size", 12))
        game_px = int(overlay_cfg.get("game_font_size", 16))
        line_gap = max(0, int(overlay_cfg.get("line_gap", 0)))
        background_alpha = max(0, min(255, int(overlay_cfg.get("background_alpha", 112))))

        self._ensure_overlay_fonts(system_px, game_px)

        system_color = self._colorref_from_hex(overlay_cfg.get("system_color", "#909090"))
        game_color = self._colorref_from_hex(overlay_cfg.get("game_color", "#B8B8B8"))

        ox = x + margin
        oy = y + margin

        used = self._draw_overlay_line(
            system_name,
            self.overlay_system_font,
            system_color,
            ox,
            oy,
            padding,
            background_alpha,
            # Keep padding around the pair, not between its two lines.
            bottom_padding=0 if game_name else padding,
        )
        oy += used + line_gap

        self._draw_overlay_line(
            game_name,
            self.overlay_game_font,
            game_color,
            ox,
            oy,
            padding,
            background_alpha,
            top_padding=0 if used else padding,
        )

    def present(self):
        from startup_timing import presented

        pending = getattr(self, "_startup_pending_present", ())
        self._startup_pending_present = []
        from gdi_safety import checked, release_dc, require_released_window_dcs

        if not self.hwnd or not self.mem_dc:
            return
        require_released_window_dcs(self, user32)
        dst_w, dst_h = self.client_size()
        hdc = checked("GetDC", user32.GetDC, self.hwnd)
        try:
            checked("BitBlt", gdi32.BitBlt, hdc, 0, 0, dst_w, dst_h, self.mem_dc, 0, 0, SRCCOPY)
            presented(self, pending)
        finally:
            release_dc(user32, self.hwnd, hdc, self)
