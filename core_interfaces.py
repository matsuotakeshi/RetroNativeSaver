"""Libretro environment interface registration; callback references stay on the core owner."""

import ctypes
from ctypes import POINTER, c_bool, c_char_p, c_uint, c_void_p

from libretro_abi import (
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
    RetroGameGeometry,
    RetroSystemAVInfo,
    RETRO_HW_CONTEXT_OPENGL,
    RETRO_HW_CONTEXT_OPENGL_CORE,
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
    RetroVariable,
    decode_cstr,
)


def register_perf_interface(self, data):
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


def register_hw_render(self, data):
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


def register_log_interface(self, data):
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


def set_variables(self, data):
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


def get_variable(self, data):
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


def _set_rotation(self, data):
    # Beetle WonderSwan rotates pixels and updates geometry itself
    # when frontend rotation is unavailable. Do not claim support.
    if self.system_info is not None and "WonderSwan" in decode_cstr(self.system_info.library_name):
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


def _get_preferred_hw_render(self, data):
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


def _set_pixel_format(self, data):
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


def _set_geometry(self, data):
    try:
        geo = ctypes.cast(data, POINTER(RetroGameGeometry))[0]
        if float(geo.aspect_ratio) > 0:
            self.display_aspect = float(geo.aspect_ratio)
    except Exception:
        pass
    return True


def _set_system_av_info(self, data):
    try:
        av = ctypes.cast(data, POINTER(RetroSystemAVInfo))[0]
        if float(av.geometry.aspect_ratio) > 0:
            self.display_aspect = float(av.geometry.aspect_ratio)
    except Exception:
        pass
    return True


def _handle_core_options(self, cmd, data):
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
    return False


def handle_environment(self, cmd, data, env_names):
    if self.env_trace_frames > 0 and 0 < self._run_frame_index <= self.env_trace_frames:
        print(
            f"[env-frame {self._run_frame_index}] "
            f"cmd={int(cmd)} {env_names.get(int(cmd), '?')} "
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
        return _set_rotation(self, data)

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
        return _get_preferred_hw_render(self, data)

    if cmd == RETRO_ENVIRONMENT_SET_HW_RENDER:
        return self._register_hw_render(data)

    if cmd == RETRO_ENVIRONMENT_SET_PIXEL_FORMAT:
        return _set_pixel_format(self, data)

    if cmd in (
        RETRO_ENVIRONMENT_SET_VARIABLES,
        RETRO_ENVIRONMENT_GET_VARIABLE,
        RETRO_ENVIRONMENT_GET_VARIABLE_UPDATE,
        RETRO_ENVIRONMENT_GET_CORE_OPTIONS_VERSION,
        RETRO_ENVIRONMENT_SET_CORE_OPTIONS,
        RETRO_ENVIRONMENT_SET_CORE_OPTIONS_INTL,
        RETRO_ENVIRONMENT_SET_CORE_OPTIONS_DISPLAY,
    ):
        return _handle_core_options(self, cmd, data)
    if cmd == RETRO_ENVIRONMENT_SET_GEOMETRY:
        return _set_geometry(self, data)

    if cmd == RETRO_ENVIRONMENT_SET_SYSTEM_AV_INFO:
        return _set_system_av_info(self, data)

    return False
