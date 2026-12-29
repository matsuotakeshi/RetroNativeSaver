"""Libretro DLL, callbacks, and frame ownership."""

from __future__ import annotations

import ctypes
import time
from ctypes import POINTER, byref, c_bool, c_char_p, c_uint, c_void_p
from pathlib import Path

from libretro_abi import (
    RETRO_API_VERSION,
    RETRO_ENVIRONMENT_GET_CAN_DUPE,
    RETRO_ENVIRONMENT_SET_ROTATION,
    RETRO_ENVIRONMENT_GET_RUMBLE_INTERFACE,
    RETRO_ENVIRONMENT_SET_CONTROLLER_INFO,
    RETRO_ENVIRONMENT_GET_FASTFORWARDING,
    RETRO_ENVIRONMENT_GET_INPUT_BITMASKS,
    RETRO_ENVIRONMENT_GET_SYSTEM_DIRECTORY,
    RETRO_ENVIRONMENT_SET_PIXEL_FORMAT,
    RETRO_ENVIRONMENT_GET_VARIABLE,
    RETRO_ENVIRONMENT_SET_VARIABLES,
    RETRO_ENVIRONMENT_GET_VARIABLE_UPDATE,
    RETRO_ENVIRONMENT_GET_CORE_ASSETS_DIRECTORY,
    RETRO_ENVIRONMENT_GET_SAVE_DIRECTORY,
    RETRO_ENVIRONMENT_SET_SYSTEM_AV_INFO,
    RETRO_ENVIRONMENT_SET_GEOMETRY,
    RETRO_ENVIRONMENT_GET_CORE_OPTIONS_VERSION,
    RETRO_ENVIRONMENT_SET_HW_RENDER,
    RETRO_ENVIRONMENT_GET_PREFERRED_HW_RENDER,
    RETRO_HW_CONTEXT_NONE,
    RETRO_HW_CONTEXT_OPENGL,
    RETRO_HW_CONTEXT_OPENGL_CORE,
    RETRO_HW_FRAME_BUFFER_VALID,
    RETRO_ENVIRONMENT_SET_CORE_OPTIONS,
    RETRO_ENVIRONMENT_SET_CORE_OPTIONS_INTL,
    RETRO_ENVIRONMENT_SET_CORE_OPTIONS_DISPLAY,
    RETRO_ENVIRONMENT_GET_LOG_INTERFACE,
    RETRO_ENVIRONMENT_GET_PERF_INTERFACE,
    RETRO_ENVIRONMENT_SET_KEYBOARD_CALLBACK,
    RETRO_ENVIRONMENT_SET_DISK_CONTROL_INTERFACE,
    RETRO_ENVIRONMENT_GET_DISK_CONTROL_INTERFACE_VERSION,
    RETRO_ENVIRONMENT_SET_DISK_CONTROL_EXT_INTERFACE,
    RETRO_ENVIRONMENT_SET_SAVE_STATE_IN_BACKGROUND,
    RETRO_ENVIRONMENT_SET_HW_SHARED_CONTEXT,
    RETRO_PIXEL_FORMAT_0RGB1555,
    RETRO_PIXEL_FORMAT_XRGB8888,
    RETRO_PIXEL_FORMAT_RGB565,
    RetroGameInfo,
    RetroSystemInfo,
    RetroGameGeometry,
    RetroSystemAVInfo,
    RetroVariable,
    EnvironmentCallback,
    VideoRefreshCallback,
    AudioSampleCallback,
    AudioSampleBatchCallback,
    InputPollCallback,
    InputStateCallback,
    RetroHWContextResetCallback,
    RetroLogPrintfCallback,
    RetroPerfGetTimeUsecCallback,
    RetroPerfGetCpuFeaturesCallback,
    RetroPerfGetCounterCallback,
    RetroLogCallback,
    RetroPerfRegisterCallback,
    RetroPerfStartCallback,
    RetroPerfStopCallback,
    RetroPerfLogCallback,
    RetroPerfCallback,
    RetroHWGetCurrentFramebufferCallback,
    RetroHWGetProcAddressCallback,
    RetroHWRenderCallback,
    decode_cstr,
)
from wgl_context import WGLHardwareContext
from win32_runtime import kernel32


ENV_NAMES = {
    17: "GET_VARIABLE_UPDATE",
    11: "SET_INPUT_DESCRIPTORS",
    24: "GET_SENSOR_INTERFACE",
    36: "SET_MEMORY_MAPS",
    45: "GET_VFS_INTERFACE",
    1: "SET_ROTATION",
    35: "SET_CONTROLLER_INFO",
    65580: "SET_HW_SHARED_CONTEXT",
    65585: "GET_FASTFORWARDING",
    65587: "GET_INPUT_BITMASKS",
    9: "GET_SYSTEM_DIRECTORY",
    12: "SET_KEYBOARD_CALLBACK",
    13: "SET_DISK_CONTROL_INTERFACE",
    14: "SET_HW_RENDER",
    15: "GET_VARIABLE",
    23: "GET_RUMBLE_INTERFACE",
    27: "GET_LOG_INTERFACE",
    28: "GET_PERF_INTERFACE",
    30: "GET_CORE_ASSETS_DIRECTORY",
    31: "GET_SAVE_DIRECTORY",
    52: "GET_CORE_OPTIONS_VERSION",
    53: "SET_CORE_OPTIONS",
    54: "SET_CORE_OPTIONS_INTL",
    55: "SET_CORE_OPTIONS_DISPLAY",
    56: "GET_PREFERRED_HW_RENDER",
    57: "GET_DISK_CONTROL_INTERFACE_VERSION",
    58: "SET_DISK_CONTROL_EXT_INTERFACE",
    69: "SET_SAVE_STATE_IN_BACKGROUND",
    67: "SET_CORE_OPTIONS_V2",
    68: "SET_CORE_OPTIONS_V2_INTL",
}


class LibretroCore:
    def __init__(
        self,
        core_path: Path,
        system_dir: Path,
        save_dir: Path,
        assets_dir: Path | None = None,
        core_options=None,
        render_backend="software",
        hw_context_width=640,
        hw_context_height=480,
        hw_readback=True,
        env_trace_frames=0,
        provide_log_interface=True,
        provide_perf_interface=True,
        frame_rebind_context=True,
        trace_core_vars=False,
        destroy_hw_before_unload=False,
    ):
        self.core_path = core_path.resolve()
        self.system_dir = system_dir.resolve()
        self.save_dir = save_dir.resolve()
        self.save_dir.mkdir(parents=True, exist_ok=True)
        self.assets_dir = assets_dir.resolve() if assets_dir is not None else self.system_dir
        self._system_dir_bytes = str(self.system_dir).encode("utf-8")
        self._save_dir_bytes = str(self.save_dir).encode("utf-8")
        self._assets_dir_bytes = str(self.assets_dir).encode("utf-8")
        self._system_dir_cstr = c_char_p(self._system_dir_bytes)
        self._save_dir_cstr = c_char_p(self._save_dir_bytes)
        self._assets_dir_cstr = c_char_p(self._assets_dir_bytes)
        self.pixel_format = RETRO_PIXEL_FORMAT_0RGB1555
        self.frame_bytes = None
        self.frame_w = self.frame_h = self.frame_pitch = 0
        self.frame_bottom_up = False
        self._software_rotation = 0
        self._pending_hw_frame = None
        self.display_aspect = 0.0
        self.render_backend = str(render_backend or "software").lower()
        self.hw_context_width = max(1, int(hw_context_width))
        self.hw_context_height = max(1, int(hw_context_height))
        self.hw_readback = bool(hw_readback)
        self.env_trace_frames = max(0, int(env_trace_frames))
        self.provide_log_interface = bool(provide_log_interface)
        self.provide_perf_interface = bool(provide_perf_interface)
        self.frame_rebind_context = bool(frame_rebind_context)
        self.trace_core_vars = bool(trace_core_vars)
        self.destroy_hw_before_unload = bool(destroy_hw_before_unload)
        self._native_fault_during_close = False
        self._cleanup_requires_recycle = False
        self._callback_error = None
        self._run_frame_index = 0
        self._startup_input = None
        self._keyboard_event = None
        self.hw_context = None
        self._pending_hw_request = None
        self._hw_shared_requested = False
        self.hw_context_reset_addr = 0
        self.hw_context_destroy_addr = 0
        self.hw_context_reset_done = False
        self._hw_get_fb_cb = None
        self._hw_get_proc_cb = None
        self._log_cb = None
        self._perf_get_time_usec_cb = None
        self._perf_get_cpu_features_cb = None
        self._perf_get_counter_cb = None
        self._perf_register_cb = None
        self._perf_start_cb = None
        self._perf_stop_cb = None
        self._perf_log_cb = None
        self._frame_layout_logged = False
        self.variables = {}
        self.core_option_overrides = {
            str(k): str(v).encode("utf-8") for k, v in (core_options or {}).items()
        }
        self.system_info = None
        self._game_data_buffer = None
        self.debug_hw = False
        self._in_load_game = False
        self._initialized = False
        self._game_loaded = False
        self._cleanup_uncertain = False
        self.dll = ctypes.CDLL(str(self.core_path))
        try:
            self._bind_api()
            self._install_callbacks()
            from core_callbacks import raise_pending

            raise_pending(self)
        except Exception:
            self.close()
            raise

    def _bind_api(self):
        from libretro_abi import bind_api

        bind_api(self.dll)

    def _register_perf_interface(self, data):
        from core_callbacks import protect

        if not self.provide_perf_interface or not data:
            return False

        import time as _time

        @RetroPerfGetTimeUsecCallback
        @protect(self, "get_time_usec", 0)
        def get_time_usec():
            return int(_time.perf_counter_ns() // 1000)

        @RetroPerfGetCpuFeaturesCallback
        @protect(self, "get_cpu_features", 0)
        def get_cpu_features():
            # Diagnostic frontend: report no optional SIMD feature bits.
            return 0

        @RetroPerfGetCounterCallback
        @protect(self, "get_perf_counter", 0)
        def get_perf_counter():
            return int(_time.perf_counter_ns())

        @RetroPerfRegisterCallback
        @protect(self, "perf_register", None)
        def perf_register(counter):
            if counter:
                counter[0].registered = True

        @RetroPerfStartCallback
        @protect(self, "perf_start", None)
        def perf_start(counter):
            if counter:
                counter[0].start = int(_time.perf_counter_ns())

        @RetroPerfStopCallback
        @protect(self, "perf_stop", None)
        def perf_stop(counter):
            if counter:
                now = int(_time.perf_counter_ns())
                start = int(counter[0].start)
                if start:
                    counter[0].total += max(0, now - start)
                    counter[0].call_cnt += 1

        @RetroPerfLogCallback
        @protect(self, "perf_log", None)
        def perf_log():
            return None

        self._perf_get_time_usec_cb = get_time_usec
        self._perf_get_cpu_features_cb = get_cpu_features
        self._perf_get_counter_cb = get_perf_counter
        self._perf_register_cb = perf_register
        self._perf_start_cb = perf_start
        self._perf_stop_cb = perf_stop
        self._perf_log_cb = perf_log

        cb = ctypes.cast(data, POINTER(RetroPerfCallback))
        cb[0].get_time_usec = ctypes.cast(self._perf_get_time_usec_cb, c_void_p).value
        cb[0].get_cpu_features = ctypes.cast(self._perf_get_cpu_features_cb, c_void_p).value
        cb[0].get_perf_counter = ctypes.cast(self._perf_get_counter_cb, c_void_p).value
        cb[0].perf_register = ctypes.cast(self._perf_register_cb, c_void_p).value
        cb[0].perf_start = ctypes.cast(self._perf_start_cb, c_void_p).value
        cb[0].perf_stop = ctypes.cast(self._perf_stop_cb, c_void_p).value
        cb[0].perf_log = ctypes.cast(self._perf_log_cb, c_void_p).value
        return True

    def _register_hw_render(self, data):
        from core_callbacks import protect

        if self.render_backend not in ("opengl", "glcore") or not data:
            return False

        hw = ctypes.cast(data, POINTER(RetroHWRenderCallback))[0]
        requested = int(hw.context_type)
        if requested not in (
            RETRO_HW_CONTEXT_OPENGL,
            RETRO_HW_CONTEXT_OPENGL_CORE,
        ):
            print(f"[hw] unsupported context request={requested}")
            return False

        # IMPORTANT: SET_HW_RENDER is called by the core during
        # retro_load_game(). A libretro frontend should accept/register
        # the request here, then create the actual graphics context
        # after retro_load_game() has returned and before context_reset().
        self.hw_context_reset_addr = int(hw.context_reset or 0)
        self.hw_context_destroy_addr = int(hw.context_destroy or 0)
        self._pending_hw_request = {
            "context_type": requested,
            "version_major": int(hw.version_major),
            "version_minor": int(hw.version_minor),
            "debug_context": bool(hw.debug_context),
        }

        @RetroHWGetCurrentFramebufferCallback
        @protect(self, "get_current_framebuffer", 0)
        def get_current_framebuffer():
            if not self.hw_context:
                return 0
            return self.hw_context.framebuffer_id()

        @RetroHWGetProcAddressCallback
        @protect(self, "get_proc_address", 0)
        def get_proc_address(sym):
            if not self.hw_context:
                return 0
            return self.hw_context.proc_address(sym)

        self._hw_get_fb_cb = get_current_framebuffer
        self._hw_get_proc_cb = get_proc_address

        hw.get_current_framebuffer = ctypes.cast(self._hw_get_fb_cb, c_void_p).value
        hw.get_proc_address = ctypes.cast(self._hw_get_proc_cb, c_void_p).value

        self.frame_bottom_up = True
        print(
            f"[hw] SET_HW_RENDER accepted/deferred context={requested} "
            f"version={int(hw.version_major)}.{int(hw.version_minor)}"
        )
        return True

    def _receive_video(self, data, width, height, pitch):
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

    def _prepare_game_info(self, rom: Path):
        if self.system_info is not None and "WonderSwan" in decode_cstr(
            self.system_info.library_name
        ):
            if "wswan_rotate_display" not in self.core_option_overrides:
                from wonderswan_rotation import orientation_from_rom

                orientation = orientation_from_rom(rom)
                self.core_option_overrides["wswan_rotate_display"] = orientation.encode("ascii")
                print(
                    f"[video-rotation] WonderSwan ROM orientation={orientation}; core software rotation",
                    flush=True,
                )
        self._rom_path_bytes = str(rom.resolve()).encode("utf-8")

        need_fullpath = True
        if self.system_info is not None:
            need_fullpath = bool(self.system_info.need_fullpath)

        if need_fullpath:
            gi = RetroGameInfo(c_char_p(self._rom_path_bytes), None, 0, None)
        else:
            data = rom.read_bytes()
            self._game_data_buffer = ctypes.create_string_buffer(data)
            gi = RetroGameInfo(
                c_char_p(self._rom_path_bytes),
                ctypes.cast(self._game_data_buffer, c_void_p),
                len(data),
                None,
            )

        return gi

    def _read_pending_hw_frame(self):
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

    def _register_log_interface(self, data):
        # retro_log_printf_t is a C variadic printf-style callback.
        # ctypes cannot safely implement a true variadic callback.
        # Diagnostic builds can reject the interface entirely, which
        # is explicitly allowed by libretro.
        from core_callbacks import protect

        if not self.provide_log_interface or not data:
            return False

        @RetroLogPrintfCallback
        @protect(self, "retro_log", None)
        def retro_log(level, msg):
            # Release frontend: keep Flycast's log interface valid,
            # but do not spam the screen saver console.
            return None

        self._log_cb = retro_log
        cb = ctypes.cast(data, POINTER(RetroLogCallback))
        cb[0].log = ctypes.cast(self._log_cb, c_void_p).value
        return True

    def _set_variables(self, data):
        ptr = ctypes.cast(data, POINTER(RetroVariable))
        i = 0
        if self.trace_core_vars:
            print("[corevar] SET_VARIABLES begin", flush=True)
        while ptr[i].key:
            key = decode_cstr(ptr[i].key)
            raw = decode_cstr(ptr[i].value)

            from core_options import register_variable

            register_variable(
                key, raw, self.variables, self.core_option_overrides, self.trace_core_vars
            )

            i += 1

        if self.trace_core_vars:
            for k, v in sorted(self.core_option_overrides.items()):
                vv = v.decode("utf-8", errors="replace")
                present = k in self.variables
                print(
                    f"[corevar] override-summary key={k} value={vv!r} registered={present}",
                    flush=True,
                )
            print("[corevar] SET_VARIABLES end", flush=True)
        return True

    def _get_variable(self, data):
        if not data:
            return True

        var_ptr = ctypes.cast(data, POINTER(RetroVariable))
        key = decode_cstr(var_ptr[0].key)

        from core_options import lookup_variable

        val = lookup_variable(key, self.variables, self.core_option_overrides, self.trace_core_vars)

        if val is not None:
            var_ptr[0].value = val
        else:
            var_ptr[0].value = None

        return True

    def _handle_environment(self, cmd, data):
        if self.env_trace_frames > 0 and 0 < self._run_frame_index <= self.env_trace_frames:
            print(
                f"[env-frame {self._run_frame_index}] "
                f"cmd={int(cmd)} {ENV_NAMES.get(int(cmd), '?')} "
                f"data=0x{int(data or 0):X}",
                flush=True,
            )
        if cmd == RETRO_ENVIRONMENT_GET_CAN_DUPE:
            ctypes.cast(data, POINTER(c_bool))[0] = True
            return True
        if cmd == RETRO_ENVIRONMENT_GET_SYSTEM_DIRECTORY:
            ctypes.cast(data, POINTER(c_char_p))[0] = self._system_dir_cstr
            return True
        if cmd == RETRO_ENVIRONMENT_GET_SAVE_DIRECTORY:
            ctypes.cast(data, POINTER(c_char_p))[0] = self._save_dir_cstr
            return True
        if cmd == RETRO_ENVIRONMENT_GET_CORE_ASSETS_DIRECTORY:
            ctypes.cast(data, POINTER(c_char_p))[0] = self._assets_dir_cstr
            return True

        if cmd == RETRO_ENVIRONMENT_SET_ROTATION:
            # Beetle WonderSwan rotates pixels and updates geometry itself
            # when frontend rotation is unavailable. Do not claim support.
            if self.system_info is not None and "WonderSwan" in decode_cstr(
                self.system_info.library_name
            ):
                return False
            if (
                self.system_info is not None
                and decode_cstr(self.system_info.library_name) == "FinalBurn Neo"
            ):
                if not data:
                    return False
                rotation = ctypes.cast(data, POINTER(ctypes.c_uint))[0]
                if rotation > 3:
                    return False
                if rotation != getattr(self, "_software_rotation", 0):
                    print(
                        f"[video-rotation] FBNeo software rotation={rotation * 90} degrees counter-clockwise",
                        flush=True,
                    )
                self._software_rotation = rotation
                # FBNeo already reports its intended display aspect ratio.
                # Only its software pixels/dimensions/pitch need rotation.
                return True
            # Dreamcast content used here is horizontal; accept the request.
            return True

        if cmd == RETRO_ENVIRONMENT_SET_CONTROLLER_INFO:
            # No gameplay input UI is exposed by the screen saver.
            return True

        if cmd == RETRO_ENVIRONMENT_GET_RUMBLE_INTERFACE:
            # Rumble is irrelevant for a non-interactive screen saver.
            return False

        if cmd == RETRO_ENVIRONMENT_GET_FASTFORWARDING:
            if data:
                ctypes.cast(data, POINTER(c_bool))[0] = False
                return True
            return False

        if cmd == RETRO_ENVIRONMENT_GET_INPUT_BITMASKS:
            # We do not expose libretro joypad bitmask input.
            return False

        if cmd == RETRO_ENVIRONMENT_GET_LOG_INTERFACE:
            return self._register_log_interface(data)

        if cmd == RETRO_ENVIRONMENT_GET_PERF_INTERFACE:
            return self._register_perf_interface(data)

        if cmd == RETRO_ENVIRONMENT_SET_KEYBOARD_CALLBACK:
            from favorite_input import register_keyboard_callback

            return register_keyboard_callback(self, data)

        if cmd == RETRO_ENVIRONMENT_GET_DISK_CONTROL_INTERFACE_VERSION:
            if data:
                ctypes.cast(data, POINTER(c_uint))[0] = 1
                return True
            return False

        if cmd in (
            RETRO_ENVIRONMENT_SET_DISK_CONTROL_INTERFACE,
            RETRO_ENVIRONMENT_SET_DISK_CONTROL_EXT_INTERFACE,
        ):
            # Single-disc playback does not need frontend-driven disc swaps.
            # Accept registration so Flycast can continue its normal init path.
            return True

        if cmd == RETRO_ENVIRONMENT_SET_SAVE_STATE_IN_BACKGROUND:
            return True

        if cmd == RETRO_ENVIRONMENT_SET_HW_SHARED_CONTEXT:
            # This request is normally made during retro_load_game(),
            # before the frontend creates the actual HW context.
            # Record it now and honor it after retro_load_game returns.
            self._hw_shared_requested = True
            print("[hw] shared HW context requested (deferred)", flush=True)
            return True

        if cmd == RETRO_ENVIRONMENT_GET_PREFERRED_HW_RENDER:
            if self.render_backend == "glcore":
                ctypes.cast(data, POINTER(c_uint))[0] = RETRO_HW_CONTEXT_OPENGL_CORE
                print("[hw] preferred libretro HW context=OpenGL Core", flush=True)
                return True
            if self.render_backend == "opengl":
                ctypes.cast(data, POINTER(c_uint))[0] = RETRO_HW_CONTEXT_OPENGL
                print("[hw] preferred libretro HW context=OpenGL", flush=True)
                return True
            ctypes.cast(data, POINTER(c_uint))[0] = RETRO_HW_CONTEXT_NONE
            return False

        if cmd == RETRO_ENVIRONMENT_SET_HW_RENDER:
            return self._register_hw_render(data)

        if cmd == RETRO_ENVIRONMENT_SET_PIXEL_FORMAT:
            fmt = int(ctypes.cast(data, POINTER(c_uint))[0])
            if fmt in (
                RETRO_PIXEL_FORMAT_0RGB1555,
                RETRO_PIXEL_FORMAT_XRGB8888,
                RETRO_PIXEL_FORMAT_RGB565,
            ):
                self.pixel_format = fmt
                print(f"[libretro] pixel format={fmt}")
                return True
            return False
        if cmd == RETRO_ENVIRONMENT_SET_VARIABLES:
            return self._set_variables(data)
        if cmd == RETRO_ENVIRONMENT_GET_VARIABLE:
            return self._get_variable(data)
        if cmd == RETRO_ENVIRONMENT_GET_VARIABLE_UPDATE:
            ctypes.cast(data, POINTER(c_bool))[0] = False
            return True
        if cmd == RETRO_ENVIRONMENT_GET_CORE_OPTIONS_VERSION:
            ctypes.cast(data, POINTER(c_uint))[0] = 0
            return True
        if cmd in (
            RETRO_ENVIRONMENT_SET_CORE_OPTIONS,
            RETRO_ENVIRONMENT_SET_CORE_OPTIONS_INTL,
        ):
            return False
        if cmd == RETRO_ENVIRONMENT_SET_CORE_OPTIONS_DISPLAY:
            # UI-only hint. Native Saver has no options UI, so accept as no-op.
            return True
        if cmd == RETRO_ENVIRONMENT_SET_GEOMETRY:
            try:
                geo = ctypes.cast(data, POINTER(RetroGameGeometry))[0]
                if float(geo.aspect_ratio) > 0:
                    self.display_aspect = float(geo.aspect_ratio)
            except Exception:
                pass
            return True

        if cmd == RETRO_ENVIRONMENT_SET_SYSTEM_AV_INFO:
            try:
                av = ctypes.cast(data, POINTER(RetroSystemAVInfo))[0]
                if float(av.geometry.aspect_ratio) > 0:
                    self.display_aspect = float(av.geometry.aspect_ratio)
            except Exception:
                pass
            return True

        return False

    def _install_callbacks(self):
        from core_callbacks import protect

        @EnvironmentCallback
        @protect(self, "env", False)
        def env(cmd, data):
            return self._handle_environment(cmd, data)

        @VideoRefreshCallback
        @protect(self, "video", None)
        def video(data, width, height, pitch):
            return self._receive_video(data, width, height, pitch)

        @AudioSampleCallback
        def audio_sample(left, right):
            return

        @AudioSampleBatchCallback
        def audio_batch(data, frames):
            return frames

        @InputPollCallback
        def input_poll():
            return

        @InputStateCallback
        @protect(self, "input_state", 0)
        def input_state(port, device, index, ident):
            if self._startup_input is not None:
                return self._startup_input.state(port, device, index, ident)
            return 0

        self._env = env
        self._video = video
        self._audio = audio_sample
        self._audio_batch = audio_batch
        self._poll = input_poll
        self._state = input_state
        self.dll.retro_set_environment(env)
        self.dll.retro_set_video_refresh(video)
        self.dll.retro_set_audio_sample(audio_sample)
        self.dll.retro_set_audio_sample_batch(audio_batch)
        self.dll.retro_set_input_poll(input_poll)
        self.dll.retro_set_input_state(input_state)

    def initialize(self):
        import startup_timing as startup
        from core_callbacks import raise_pending

        raise_pending(self)
        v = int(self.dll.retro_api_version())
        if v != RETRO_API_VERSION:
            raise RuntimeError(f"Unsupported libretro API version: {v}")
        try:
            startup.measure("retro_init", self.dll.retro_init)
            raise_pending(self)
        except Exception as exc:
            from core_lifecycle import retain_uncertain

            retain_uncertain(self, str(exc))
            raise
        self._initialized = True
        info = RetroSystemInfo()
        self.dll.retro_get_system_info(byref(info))
        raise_pending(self)
        self.system_info = info
        print(
            f"[core] {decode_cstr(info.library_name)} {decode_cstr(info.library_version)} "
            f"extensions={decode_cstr(info.valid_extensions)} "
            f"need_fullpath={bool(info.need_fullpath)} block_extract={bool(info.block_extract)}"
        )

    def _create_deferred_hw_context(self):
        if self.hw_context is not None:
            return
        if not self._pending_hw_request:
            return

        req = self._pending_hw_request
        self.hw_context = WGLHardwareContext(
            self.hw_context_width,
            self.hw_context_height,
            context_type=int(req["context_type"]),
            version_major=int(req["version_major"]),
            version_minor=int(req["version_minor"]),
            debug_context=bool(req["debug_context"]),
        )
        from startup_timing import measure

        measure("wgl_create", self.hw_context.create)

        if self._hw_shared_requested:
            try:
                self.hw_context.enable_shared_context()
            except Exception:
                if self.hw_context.close():
                    self.hw_context = None
                raise

        print("[hw] deferred HW context creation completed", flush=True)

    def load_game(self, rom: Path):
        import startup_timing as startup
        from core_callbacks import raise_pending

        raise_pending(self)
        gi = startup.measure("game_info_prepare", self._prepare_game_info, rom)

        # No graphics context is made current here. SET_HW_RENDER during
        # retro_load_game() only registers the core's request.
        self._in_load_game = True
        try:
            loaded = bool(startup.measure("retro_load_game", self.dll.retro_load_game, byref(gi)))
            raise_pending(self)
        except Exception as exc:
            from core_lifecycle import retain_uncertain

            retain_uncertain(self, str(exc))
            raise
        finally:
            self._in_load_game = False

        if not loaded:
            raise RuntimeError(f"retro_load_game() failed: {rom}")

        self._game_loaded = True

        # Query geometry before frontend HW context creation, matching the
        # RetroArch lifecycle seen in the normal Dolphin/glcore log.
        av = RetroSystemAVInfo()
        self.dll.retro_get_system_av_info(byref(av))
        raise_pending(self)

        # Only now create WGL/FBO resources requested by SET_HW_RENDER.
        self._create_deferred_hw_context()

        if self.hw_context and not self.hw_context_reset_done and self.hw_context_reset_addr:
            from wgl_safety import checked

            checked("activate core HW context", self.hw_context.make_current())
            reset_cb = RetroHWContextResetCallback(self.hw_context_reset_addr)
            try:
                startup.measure("context_reset", reset_cb)
                raise_pending(self)
            except Exception as exc:
                from core_lifecycle import retain_uncertain

                retain_uncertain(self, str(exc))
                raise
            self.hw_context_reset_done = True
            print("[hw] libretro context_reset completed", flush=True)
        aspect = float(av.geometry.aspect_ratio)
        if aspect <= 0 and av.geometry.base_height:
            aspect = float(av.geometry.base_width) / float(av.geometry.base_height)
        self.display_aspect = aspect

        print(
            f"[video] base={av.geometry.base_width}x{av.geometry.base_height} "
            f"max={av.geometry.max_width}x{av.geometry.max_height} "
            f"aspect={self.display_aspect:.3f} fps={av.timing.fps:.3f}"
        )
        return av

    def run_frame(self):
        from startup_timing import point
        from core_callbacks import raise_pending
        from product_runtime import startup_input_now

        raise_pending(self)
        self._run_frame_index += 1
        if self._startup_input is not None and self._startup_input.advance(
            startup_input_now(self, time.monotonic)
        ):
            if getattr(self._startup_input, "favorite", False):
                from favorite_input import input_summary

                print(
                    f"[favorite-input] {self._startup_input_label} {input_summary(self._startup_input.config)} pressed",
                    flush=True,
                )
            else:
                print(
                    f"[startup-input] {self._startup_input_label} START {self._startup_input.count}/{getattr(self._startup_input, 'total', 2)}",
                    flush=True,
                )

        if self.hw_context and self.frame_rebind_context:
            from wgl_safety import checked

            checked("activate core HW context", self.hw_context.make_current())

        if getattr(self._startup_input, "favorite", False):
            self._startup_input.dispatch_keyboard(getattr(self, "_keyboard_event", None))
            raise_pending(self)
        self._pending_hw_frame = None

        if self.env_trace_frames > 0 and self._run_frame_index <= self.env_trace_frames:
            print(
                f"[run] frame={self._run_frame_index} retro_run ENTER "
                f"readback={self.hw_readback} "
                f"rebind={self.frame_rebind_context} "
                f"logif={self.provide_log_interface} "
                f"perfif={self.provide_perf_interface}",
                flush=True,
            )

        if self._run_frame_index == 1:
            point("first_retro_run_begin")
        self.dll.retro_run()
        if self._run_frame_index == 1:
            point("first_retro_run_return")
        raise_pending(self)

        if self.env_trace_frames > 0 and self._run_frame_index <= self.env_trace_frames:
            print(
                f"[run] frame={self._run_frame_index} retro_run RETURN "
                f"pending_hw={self._pending_hw_frame}",
                flush=True,
            )

        self._read_pending_hw_frame()
        if self.frame_bytes and not getattr(self, "_startup_frame_recorded", False):
            self._startup_frame_recorded = True
            point(
                "first_frame_ready",
                width=self.frame_w,
                height=self.frame_h,
                **getattr(self, "_startup_identity", {}),
            )

    def close(self):
        from core_lifecycle import close_core

        close_core(self, kernel32, RetroHWContextResetCallback)
