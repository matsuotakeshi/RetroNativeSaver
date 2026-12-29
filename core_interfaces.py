"""Libretro environment interface registration; callback references stay on the core owner."""

import ctypes
from ctypes import POINTER, c_void_p

from libretro_abi import (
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
