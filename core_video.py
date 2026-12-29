"""Libretro video callbacks and deferred readback; core retains frame and HW ownership."""

import ctypes

from libretro_abi import RETRO_HW_FRAME_BUFFER_VALID, RETRO_PIXEL_FORMAT_XRGB8888


def receive_video(self, data, width, height, pitch):
    w, h = int(width), int(height)

    data_value = int(data or 0)
    if self.hw_context is not None and data_value == RETRO_HW_FRAME_BUFFER_VALID:
        # IMPORTANT:
        # Do not touch shared OpenGL state from inside the libretro
        # video callback. Hardware cores such as Dolphin can still be
        # finishing GL work here. Just latch the requested frame size;
        # readback happens after retro_run() has completely returned.
        self._pending_hw_frame = (w, h)
        return

    if not data:
        return

    p = int(pitch)
    self.frame_bottom_up = False

    # v0.4: keep the libretro framebuffer in its native pixel format.
    # For common SNES software formats (0RGB1555/RGB565/XRGB8888),
    # GDI can consume it directly via StretchDIBits + BI_BITFIELDS.
    frame = ctypes.string_at(data, p * h)
    rotation = getattr(self, "_software_rotation", 0)
    if rotation:
        from frame_format import rotate_frame

        frame, w, h, p = rotate_frame(
            frame,
            w,
            h,
            p,
            4 if self.pixel_format == RETRO_PIXEL_FORMAT_XRGB8888 else 2,
            rotation,
        )
    self.frame_bytes = frame
    self.frame_w = w
    self.frame_h = h
    self.frame_pitch = p

    if not self._frame_layout_logged:
        bpp = 4 if self.pixel_format == RETRO_PIXEL_FORMAT_XRGB8888 else 2
        row_bytes = w * bpp
        dib_stride = (row_bytes + 3) & ~3
        print(
            f"[frame] {w}x{h} pixel_format={self.pixel_format} "
            f"libretro_pitch={p} row_bytes={row_bytes} "
            f"gdi_stride={dib_stride}"
        )
        self._frame_layout_logged = True


def read_pending_hw_frame(self):
    # Diagnostic mode can deliberately avoid *all* frontend GL work after
    # retro_run(). If Dolphin survives frame 2+ only in this mode, the
    # readback/state handoff is conclusively implicated.
    if self.hw_context and self._pending_hw_frame and self.hw_readback:
        w, h = self._pending_hw_frame
        self._pending_hw_frame = None

        from wgl_safety import checked

        checked("activate core HW context", self.hw_context.make_current())
        frame, cw, ch = self.hw_context.capture_bgra(w, h)
        self.frame_bytes = frame
        self.frame_w = cw
        self.frame_h = ch
        self.frame_pitch = cw * 4
        self.pixel_format = RETRO_PIXEL_FORMAT_XRGB8888
        self.frame_bottom_up = True

        if not self._frame_layout_logged:
            print(f"[frame-hw] {cw}x{ch} OpenGL BGRA pitch={self.frame_pitch} deferred")
            self._frame_layout_logged = True

    elif self.hw_context and self._pending_hw_frame:
        if not self._frame_layout_logged:
            w, h = self._pending_hw_frame
            print(
                f"[frame-hw] {w}x{h} readback DISABLED (diagnostic)",
                flush=True,
            )
            self._frame_layout_logged = True
        self._pending_hw_frame = None
