from __future__ import annotations
from ui_text import tr as _tr

import faulthandler
import ctypes
import mmap
import os
import subprocess
import shutil
import sys
import tempfile
import time
from ctypes import (
    CFUNCTYPE as CFUNCTYPE,
    POINTER as POINTER,
    byref as byref,
    c_bool as c_bool,
    c_char_p as c_char_p,
    c_uint as c_uint,
    c_void_p as c_void_p,
    c_int as c_int,
)
from pathlib import Path

# Preserve legacy module-level project exports after the runtime split.
from favorites import (
    load_favorites as load_favorites,
    favorite_candidates as favorite_candidates,
    show_favorites_editor,
)
from runtime_policy import (
    PREPARATION_PHASES as PREPARATION_PHASES,
    watchdog_timeout as watchdog_timeout,
    progress_key as progress_key,
    NATIVE_CRASH_CODES,
    is_native_access_violation as is_native_access_violation,
)
from app_version import APP_VERSION
from product_runtime import initialize_logging

APP_DIR = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent
)


def resolve_app_relative_path(value, default_name):
    """
    Resolve config paths that belong to Retro Native Saver itself.

    Windows launches .scr files with a working directory that is not guaranteed
    to be the application's install directory (commonly System32 after reboot).
    Therefore writable relative paths such as "save" must be anchored to
    APP_DIR, not to os.getcwd().
    """
    raw = value
    if raw is None or str(raw).strip() == "":
        raw = default_name

    path = Path(raw)
    if not path.is_absolute():
        path = APP_DIR / path
    return path.resolve()


# Logging is opt-in; product-specific embedded startup stays in product_runtime.
_LOG_DIR, _LOG_PATH, _LOG_HANDLE = initialize_logging(APP_DIR, sys.argv[1:], APP_VERSION)

WORKER_RESTART_EXIT_CODE = 75

RUNTIME_TRACE_ENV = "RNS_RUNTIME_TRACE_TAG"
# Keep diagnostic initialization after the selected logging path.
from diagnostic_io import RUNTIME_TRACE_SIZE  # noqa: E402

_RUNTIME_TRACE_MAP = None

SESSION_QUARANTINE_ENV = "RNS_SESSION_QUARANTINE_JSON"
SESSION_DISABLED_SYSTEMS_ENV = "RNS_SESSION_DISABLED_SYSTEMS_JSON"


def _runtime_trace_clean(value) -> str:
    from diagnostic_io import _runtime_trace_clean as clean

    return clean(value)


def init_runtime_trace_from_env():
    """
    Open the supervisor-owned named memory mapping.

    This mapping is intentionally memory-backed rather than a per-frame disk
    log. The worker can update the current native call hundreds of times per
    second without creating disk-I/O pressure. After a raw native crash the
    supervisor still owns the mapping and can log the final record.
    """
    global _RUNTIME_TRACE_MAP

    tag = os.environ.get(RUNTIME_TRACE_ENV, "").strip()
    if not tag or os.name != "nt":
        return None

    try:
        _RUNTIME_TRACE_MAP = mmap.mmap(
            -1,
            RUNTIME_TRACE_SIZE,
            tagname=tag,
        )
        print(
            f"[runtime-trace] worker attached shared trace tag={tag}",
            flush=True,
        )
    except Exception as exc:
        _RUNTIME_TRACE_MAP = None
        print(
            f"[runtime-trace] worker could not attach shared trace: {exc}",
            flush=True,
        )
    return _RUNTIME_TRACE_MAP


def write_runtime_trace(
    phase,
    cycle=0,
    slot=0,
    system="",
    rom="",
    loop_count=0,
    call_count=0,
):
    from diagnostic_io import write_runtime_trace as write

    return write(_RUNTIME_TRACE_MAP, phase, cycle, slot, system, rom, loop_count, call_count)


def read_runtime_trace(mm):
    from diagnostic_io import read_runtime_trace as read

    return read(mm)


def log_runtime_trace_snapshot(mm, worker_pid, reason):
    from diagnostic_io import log_runtime_trace_snapshot as log

    return log(mm, worker_pid, reason)


def _load_session_safety_from_env():
    from rom_list_policy import load_session_safety

    return load_session_safety(os.environ, SESSION_QUARANTINE_ENV, SESSION_DISABLED_SYSTEMS_ENV)


def _empty_persistent_rom_state():
    from rom_state_store import _empty_persistent_rom_state as operation

    return operation()


def _load_persistent_rom_state(path):
    from rom_state_store import _load_persistent_rom_state as operation

    return operation(path)


def _save_persistent_rom_state(path, state):
    from rom_state_store import _save_persistent_rom_state as operation

    return operation(path, state)


def _persistent_entry_for_rom(state, system_name, rom_name, create=False):
    from rom_list_policy import _persistent_entry_for_rom as lookup

    return lookup(state, system_name, rom_name, create)


def _persistent_blacklisted_roms(state):
    from rom_list_policy import _persistent_blacklisted_roms as lookup

    return lookup(state)


def _empty_persistent_rom_whitelist():
    from rom_state_store import _empty_persistent_rom_whitelist as operation

    return operation()


def _load_persistent_rom_whitelist(path, seed_path=None):
    from rom_state_store import _load_persistent_rom_whitelist as operation

    return operation(path, seed_path)


def _persistent_whitelisted_roms(state):
    from rom_list_policy import _persistent_whitelisted_roms as lookup

    return lookup(state)


def _rom_in_name_map(name_map, system_name, rom_name):
    from rom_list_policy import _rom_in_name_map as lookup

    return lookup(name_map, system_name, rom_name)


def _apply_persistent_whitelist(blacklisted, whitelisted):
    from rom_list_policy import _apply_persistent_whitelist as lookup

    return lookup(blacklisted, whitelisted)


def _record_persistent_rom_failure(
    state,
    path,
    session_id,
    threshold_sessions,
    system_name,
    rom_name,
    phase,
    failure_kind,
):
    from rom_state_store import _record_persistent_rom_failure as record

    return record(
        state, path, session_id, threshold_sessions, system_name, rom_name, phase, failure_kind
    )


def _is_session_runtime_crash(snapshot, unsigned_code, native_crash_codes):
    from runtime_policy import _is_session_runtime_crash as classify

    return classify(snapshot, unsigned_code, native_crash_codes)


def hard_exit_process(exit_code: int):
    """
    Force-terminate the current Windows worker process without running
    Python finalizers, CRT exit handlers, or DLL_PROCESS_DETACH teardown.

    This is intentional for old Dolphin libretro builds whose unload/DLL
    teardown path aborts even though gameplay itself is stable.
    """
    code = int(exit_code) & 0xFFFFFFFF
    try:
        print(f"[process-exit] forced code={code}", flush=True)
    except Exception:
        pass
    try:
        # Best effort: make already-written diagnostic output visible.
        try:
            sys.stdout.flush()
        except Exception:
            pass
        try:
            sys.stderr.flush()
        except Exception:
            pass

        handle = kernel32.GetCurrentProcess()
        if handle:
            kernel32.TerminateProcess(handle, code)
    finally:
        # Should be unreachable when TerminateProcess succeeds. Keep os._exit
        # only as an emergency fallback.
        os._exit(code)


try:
    # Use the real file handle rather than the tee wrapper so fatal native
    # diagnostics have a valid OS file descriptor even in --windowed builds.
    if _LOG_HANDLE is not None:
        faulthandler.enable(file=_LOG_HANDLE, all_threads=True)
except (RuntimeError, OSError, ValueError):
    # Diagnostics must never prevent a windowed screen saver from starting.
    pass

# ---------------- libretro ABI ----------------
# Retain legacy module-level ABI type exports for runtime consumers.
# Import ABI definitions after logging and fault diagnostics are ready.
from libretro_abi import (  # noqa: E402
    RETRO_API_VERSION as RETRO_API_VERSION,
    RETRO_ENVIRONMENT_GET_CAN_DUPE as RETRO_ENVIRONMENT_GET_CAN_DUPE,
    RETRO_ENVIRONMENT_SET_ROTATION as RETRO_ENVIRONMENT_SET_ROTATION,
    RETRO_ENVIRONMENT_GET_RUMBLE_INTERFACE as RETRO_ENVIRONMENT_GET_RUMBLE_INTERFACE,
    RETRO_ENVIRONMENT_SET_CONTROLLER_INFO as RETRO_ENVIRONMENT_SET_CONTROLLER_INFO,
    RETRO_ENVIRONMENT_GET_FASTFORWARDING as RETRO_ENVIRONMENT_GET_FASTFORWARDING,
    RETRO_ENVIRONMENT_GET_INPUT_BITMASKS as RETRO_ENVIRONMENT_GET_INPUT_BITMASKS,
    RETRO_ENVIRONMENT_GET_SYSTEM_DIRECTORY as RETRO_ENVIRONMENT_GET_SYSTEM_DIRECTORY,
    RETRO_ENVIRONMENT_SET_PIXEL_FORMAT as RETRO_ENVIRONMENT_SET_PIXEL_FORMAT,
    RETRO_ENVIRONMENT_GET_VARIABLE as RETRO_ENVIRONMENT_GET_VARIABLE,
    RETRO_ENVIRONMENT_SET_VARIABLES as RETRO_ENVIRONMENT_SET_VARIABLES,
    RETRO_ENVIRONMENT_GET_VARIABLE_UPDATE as RETRO_ENVIRONMENT_GET_VARIABLE_UPDATE,
    RETRO_ENVIRONMENT_GET_CORE_ASSETS_DIRECTORY as RETRO_ENVIRONMENT_GET_CORE_ASSETS_DIRECTORY,
    RETRO_ENVIRONMENT_GET_SAVE_DIRECTORY as RETRO_ENVIRONMENT_GET_SAVE_DIRECTORY,
    RETRO_ENVIRONMENT_SET_SYSTEM_AV_INFO as RETRO_ENVIRONMENT_SET_SYSTEM_AV_INFO,
    RETRO_ENVIRONMENT_SET_GEOMETRY as RETRO_ENVIRONMENT_SET_GEOMETRY,
    RETRO_ENVIRONMENT_GET_CORE_OPTIONS_VERSION as RETRO_ENVIRONMENT_GET_CORE_OPTIONS_VERSION,
    RETRO_ENVIRONMENT_SET_HW_RENDER as RETRO_ENVIRONMENT_SET_HW_RENDER,
    RETRO_ENVIRONMENT_GET_PREFERRED_HW_RENDER as RETRO_ENVIRONMENT_GET_PREFERRED_HW_RENDER,
    RETRO_HW_CONTEXT_NONE as RETRO_HW_CONTEXT_NONE,
    RETRO_HW_CONTEXT_OPENGL as RETRO_HW_CONTEXT_OPENGL,
    RETRO_HW_CONTEXT_OPENGL_CORE as RETRO_HW_CONTEXT_OPENGL_CORE,
    RETRO_HW_FRAME_BUFFER_VALID as RETRO_HW_FRAME_BUFFER_VALID,
    RETRO_ENVIRONMENT_SET_CORE_OPTIONS as RETRO_ENVIRONMENT_SET_CORE_OPTIONS,
    RETRO_ENVIRONMENT_SET_CORE_OPTIONS_INTL as RETRO_ENVIRONMENT_SET_CORE_OPTIONS_INTL,
    RETRO_ENVIRONMENT_SET_CORE_OPTIONS_DISPLAY as RETRO_ENVIRONMENT_SET_CORE_OPTIONS_DISPLAY,
    RETRO_ENVIRONMENT_GET_LOG_INTERFACE as RETRO_ENVIRONMENT_GET_LOG_INTERFACE,
    RETRO_ENVIRONMENT_GET_PERF_INTERFACE as RETRO_ENVIRONMENT_GET_PERF_INTERFACE,
    RETRO_ENVIRONMENT_SET_KEYBOARD_CALLBACK as RETRO_ENVIRONMENT_SET_KEYBOARD_CALLBACK,
    RETRO_ENVIRONMENT_SET_DISK_CONTROL_INTERFACE as RETRO_ENVIRONMENT_SET_DISK_CONTROL_INTERFACE,
    RETRO_ENVIRONMENT_GET_DISK_CONTROL_INTERFACE_VERSION as RETRO_ENVIRONMENT_GET_DISK_CONTROL_INTERFACE_VERSION,
    RETRO_ENVIRONMENT_SET_DISK_CONTROL_EXT_INTERFACE as RETRO_ENVIRONMENT_SET_DISK_CONTROL_EXT_INTERFACE,
    RETRO_ENVIRONMENT_SET_SAVE_STATE_IN_BACKGROUND as RETRO_ENVIRONMENT_SET_SAVE_STATE_IN_BACKGROUND,
    RETRO_ENVIRONMENT_SET_HW_SHARED_CONTEXT as RETRO_ENVIRONMENT_SET_HW_SHARED_CONTEXT,
    RETRO_PIXEL_FORMAT_0RGB1555 as RETRO_PIXEL_FORMAT_0RGB1555,
    RETRO_PIXEL_FORMAT_XRGB8888 as RETRO_PIXEL_FORMAT_XRGB8888,
    RETRO_PIXEL_FORMAT_RGB565 as RETRO_PIXEL_FORMAT_RGB565,
    RetroGameInfo as RetroGameInfo,
    RetroSystemInfo as RetroSystemInfo,
    RetroGameGeometry as RetroGameGeometry,
    RetroSystemTiming as RetroSystemTiming,
    RetroSystemAVInfo as RetroSystemAVInfo,
    RetroVariable as RetroVariable,
    EnvironmentCallback as EnvironmentCallback,
    VideoRefreshCallback as VideoRefreshCallback,
    AudioSampleCallback as AudioSampleCallback,
    AudioSampleBatchCallback as AudioSampleBatchCallback,
    InputPollCallback as InputPollCallback,
    InputStateCallback as InputStateCallback,
    RetroHWContextResetCallback as RetroHWContextResetCallback,
    RetroLogPrintfCallback as RetroLogPrintfCallback,
    RetroPerfGetTimeUsecCallback as RetroPerfGetTimeUsecCallback,
    RetroPerfGetCpuFeaturesCallback as RetroPerfGetCpuFeaturesCallback,
    RetroPerfGetCounterCallback as RetroPerfGetCounterCallback,
    RetroLogCallback as RetroLogCallback,
    RetroPerfCounter as RetroPerfCounter,
    RetroPerfRegisterCallback as RetroPerfRegisterCallback,
    RetroPerfStartCallback as RetroPerfStartCallback,
    RetroPerfStopCallback as RetroPerfStopCallback,
    RetroPerfLogCallback as RetroPerfLogCallback,
    RetroPerfCallback as RetroPerfCallback,
    RetroKeyboardCallback as RetroKeyboardCallback,
    RetroDiskControlCallback as RetroDiskControlCallback,
    RetroDiskControlExtCallback as RetroDiskControlExtCallback,
    RetroHWGetCurrentFramebufferCallback as RetroHWGetCurrentFramebufferCallback,
    RetroHWGetProcAddressCallback as RetroHWGetProcAddressCallback,
    RetroHWRenderCallback as RetroHWRenderCallback,
    decode_cstr as decode_cstr,
)

# ---------------- Win32 GDI / WGL ----------------
from win32_runtime import (  # noqa: E402
    user32 as user32,
    gdi32 as gdi32,
    kernel32 as kernel32,
    msimg32 as msimg32,
    opengl32 as opengl32,
    dwmapi as dwmapi,
    HMONITOR as HMONITOR,
    MONITORENUMPROC as MONITORENUMPROC,
    WNDPROC as WNDPROC,
    SESSION_DISPLAY_GUID as SESSION_DISPLAY_GUID,
)

# Preserve the original Job ABI exports and runtime entry points.
from worker_job import (  # noqa: E402
    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE as JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    JobObjectExtendedLimitInformation as JobObjectExtendedLimitInformation,
    JOBOBJECT_BASIC_LIMIT_INFORMATION as JOBOBJECT_BASIC_LIMIT_INFORMATION,
    IO_COUNTERS as IO_COUNTERS,
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION as JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
    create_worker_job,
    assign_worker_to_job,
)


def _create_worker_job_object():
    return create_worker_job(kernel32)


def _assign_worker_to_job(job, proc):
    return assign_worker_to_job(kernel32, job, proc)


# Preserve the Win32 ABI names used by the existing runtime and callers.
from win32_abi import (  # noqa: E402
    LONG_PTR as LONG_PTR,
    ULONG_PTR as ULONG_PTR,
    LRESULT as LRESULT,
    WPARAM as WPARAM,
    LPARAM as LPARAM,
    HWND as HWND,
    HDC as HDC,
    HBITMAP as HBITMAP,
    HGDIOBJ as HGDIOBJ,
    HINSTANCE as HINSTANCE,
    HCURSOR as HCURSOR,
    HBRUSH as HBRUSH,
    HFONT as HFONT,
    COLORREF as COLORREF,
    HGLRC as HGLRC,
    WNDCLASSW as WNDCLASSW,
    RECT as RECT,
    POINT as POINT,
    SIZE as SIZE,
    MSG as MSG,
    PIXELFORMATDESCRIPTOR as PIXELFORMATDESCRIPTOR,
    BITMAPINFOHEADER as BITMAPINFOHEADER,
    RGBQUAD as RGBQUAD,
    BITMAPINFO as BITMAPINFO,
    BITMAPINFO_MASKS as BITMAPINFO_MASKS,
    MONITORINFO as MONITORINFO,
    BLENDFUNCTION as BLENDFUNCTION,
    PowerBroadcastSetting as PowerBroadcastSetting,
    DIB_RGB_COLORS as DIB_RGB_COLORS,
    SRCCOPY as SRCCOPY,
    HALFTONE as HALFTONE,
    COLORONCOLOR as COLORONCOLOR,
    BI_RGB as BI_RGB,
    BI_BITFIELDS as BI_BITFIELDS,
    BLACK_BRUSH as BLACK_BRUSH,
    TRANSPARENT as TRANSPARENT,
    FW_NORMAL as FW_NORMAL,
    DEFAULT_CHARSET as DEFAULT_CHARSET,
    OUT_DEFAULT_PRECIS as OUT_DEFAULT_PRECIS,
    CLIP_DEFAULT_PRECIS as CLIP_DEFAULT_PRECIS,
    DEFAULT_QUALITY as DEFAULT_QUALITY,
    DEFAULT_PITCH as DEFAULT_PITCH,
    FF_DONTCARE as FF_DONTCARE,
    AC_SRC_OVER as AC_SRC_OVER,
    AC_SRC_ALPHA as AC_SRC_ALPHA,
    WM_DESTROY as WM_DESTROY,
    WM_CLOSE as WM_CLOSE,
    WM_KEYDOWN as WM_KEYDOWN,
    WM_SYSKEYDOWN as WM_SYSKEYDOWN,
    WM_MOUSEMOVE as WM_MOUSEMOVE,
    WM_LBUTTONDOWN as WM_LBUTTONDOWN,
    WM_RBUTTONDOWN as WM_RBUTTONDOWN,
    WM_MBUTTONDOWN as WM_MBUTTONDOWN,
    WM_MOUSEWHEEL as WM_MOUSEWHEEL,
    WM_PAINT as WM_PAINT,
    WM_ERASEBKGND as WM_ERASEBKGND,
    WM_DISPLAYCHANGE as WM_DISPLAYCHANGE,
    WM_POWERBROADCAST as WM_POWERBROADCAST,
    PBT_POWERSETTINGCHANGE as PBT_POWERSETTINGCHANGE,
    PBT_APMRESUMEAUTOMATIC as PBT_APMRESUMEAUTOMATIC,
    PBT_APMRESUMESUSPEND as PBT_APMRESUMESUSPEND,
    WS_OVERLAPPEDWINDOW as WS_OVERLAPPEDWINDOW,
    WS_POPUP as WS_POPUP,
    WS_CHILD as WS_CHILD,
    WS_VISIBLE as WS_VISIBLE,
    SW_SHOW as SW_SHOW,
    SW_HIDE as SW_HIDE,
    CW_USEDEFAULT as CW_USEDEFAULT,
    PM_REMOVE as PM_REMOVE,
    IDC_ARROW as IDC_ARROW,
    CS_HREDRAW as CS_HREDRAW,
    CS_VREDRAW as CS_VREDRAW,
    WS_EX_TOPMOST as WS_EX_TOPMOST,
    SM_CXSCREEN as SM_CXSCREEN,
    SM_CYSCREEN as SM_CYSCREEN,
    SM_XVIRTUALSCREEN as SM_XVIRTUALSCREEN,
    SM_YVIRTUALSCREEN as SM_YVIRTUALSCREEN,
    SM_CXVIRTUALSCREEN as SM_CXVIRTUALSCREEN,
    SM_CYVIRTUALSCREEN as SM_CYVIRTUALSCREEN,
    RDW_INVALIDATE as RDW_INVALIDATE,
    RDW_INTERNALPAINT as RDW_INTERNALPAINT,
    RDW_ERASE as RDW_ERASE,
    RDW_ALLCHILDREN as RDW_ALLCHILDREN,
    RDW_UPDATENOW as RDW_UPDATENOW,
)

# Preserve legacy WGL constants for callers of native_saver.
from wgl_context import (  # noqa: E402
    PFD_TYPE_RGBA as PFD_TYPE_RGBA,
    PFD_MAIN_PLANE as PFD_MAIN_PLANE,
    PFD_DOUBLEBUFFER as PFD_DOUBLEBUFFER,
    PFD_DRAW_TO_WINDOW as PFD_DRAW_TO_WINDOW,
    PFD_SUPPORT_OPENGL as PFD_SUPPORT_OPENGL,
    WGL_CONTEXT_MAJOR_VERSION_ARB as WGL_CONTEXT_MAJOR_VERSION_ARB,
    WGL_CONTEXT_MINOR_VERSION_ARB as WGL_CONTEXT_MINOR_VERSION_ARB,
    WGL_CONTEXT_FLAGS_ARB as WGL_CONTEXT_FLAGS_ARB,
    WGL_CONTEXT_PROFILE_MASK_ARB as WGL_CONTEXT_PROFILE_MASK_ARB,
    WGL_CONTEXT_CORE_PROFILE_BIT_ARB as WGL_CONTEXT_CORE_PROFILE_BIT_ARB,
    WGL_CONTEXT_COMPATIBILITY_PROFILE_BIT_ARB as WGL_CONTEXT_COMPATIBILITY_PROFILE_BIT_ARB,
    GL_BACK as GL_BACK,
    GL_BGRA as GL_BGRA,
    GL_UNSIGNED_BYTE as GL_UNSIGNED_BYTE,
    GL_PACK_ALIGNMENT as GL_PACK_ALIGNMENT,
    GL_TEXTURE_2D as GL_TEXTURE_2D,
    GL_RGBA as GL_RGBA,
    GL_RGBA8 as GL_RGBA8,
    GL_TEXTURE_MIN_FILTER as GL_TEXTURE_MIN_FILTER,
    GL_TEXTURE_MAG_FILTER as GL_TEXTURE_MAG_FILTER,
    GL_LINEAR as GL_LINEAR,
    GL_FRAMEBUFFER as GL_FRAMEBUFFER,
    GL_READ_FRAMEBUFFER as GL_READ_FRAMEBUFFER,
    GL_COLOR_ATTACHMENT0 as GL_COLOR_ATTACHMENT0,
    GL_RENDERBUFFER as GL_RENDERBUFFER,
    GL_DEPTH24_STENCIL8 as GL_DEPTH24_STENCIL8,
    GL_DEPTH_STENCIL_ATTACHMENT as GL_DEPTH_STENCIL_ATTACHMENT,
    GL_FRAMEBUFFER_COMPLETE as GL_FRAMEBUFFER_COMPLETE,
    GL_READ_FRAMEBUFFER_BINDING as GL_READ_FRAMEBUFFER_BINDING,
    GL_READ_BUFFER as GL_READ_BUFFER,
    GL_VENDOR as GL_VENDOR,
    GL_RENDERER as GL_RENDERER,
    GL_VERSION as GL_VERSION,
)


from display_lifecycle import (  # noqa: E402
    restore_windows_desktop as restore_windows_desktop,
    wait_for_display_resume as wait_for_display_resume,
    wait_for_scheduler_standby as wait_for_scheduler_standby,
    create_supervisor_backdrop as create_supervisor_backdrop,
)


from libretro_core import ENV_NAMES as ENV_NAMES  # noqa: E402


def load_system_configs(systems_dir: Path):
    from system_config import load_system_configs as load

    return load(systems_dir)


def _title_key(value) -> str:
    from title_metadata import _title_key as lookup

    return lookup(value)


def _load_title_json(path: Path) -> dict[str, str]:
    from title_metadata import _load_title_json as load

    return load(path)


def _load_retroarch_playlist_titles(
    patterns, core_name_filters=None, path_roots=None
) -> dict[str, str]:
    from title_metadata import _load_retroarch_playlist_titles as load

    return load(patterns, core_name_filters, path_roots)


def build_title_maps(systems) -> dict[str, dict[str, str]]:
    from title_metadata import build_title_maps as build

    return build(systems, APP_DIR)


def resolve_display_title(system: dict, rom_path: Path, title_maps) -> str:
    from title_metadata import resolve_display_title as resolve

    return resolve(system, rom_path, title_maps)


def should_exclude_rom(system: dict, path: Path):
    from rom_catalog import should_exclude_rom as scan

    return scan(system, path)


def scan_roms(system: dict, progress=None):
    from rom_catalog import scan_roms as scan

    return scan(system, progress)


def prepare_rom(system: dict, rom_path: Path, temp_root: Path) -> Path:
    from startup_preparation import prepare_rom as prepare

    return prepare(system, rom_path, temp_root)


def _resource_group_limit(cfg, group_name):
    from resource_policy import _resource_group_limit as policy

    return policy(cfg, group_name)


def _resource_group_info(system):
    from resource_policy import _resource_group_info as policy

    return policy(system)


def _resource_group_can_add(system, group_usage, cfg, replacing_system=None):
    from resource_policy import _resource_group_can_add as policy

    return policy(system, group_usage, cfg, replacing_system)


def _resource_group_add_usage(system, group_usage):
    from resource_policy import _resource_group_add_usage as policy

    return policy(system, group_usage)


def _resource_group_usage_from_picks(picks):
    from resource_policy import _resource_group_usage_from_picks as policy

    return policy(picks)


def choose_slots(systems, catalogs, cfg, count=4, favorites=None):
    from slot_selection import choose_slots as choose

    return choose(systems, catalogs, cfg, count, favorites)


def get_monitor_rects():
    rects = []

    @MONITORENUMPROC
    def callback(hmonitor, hdc, rect_ptr, lparam):
        r = rect_ptr.contents
        rects.append((int(r.left), int(r.top), int(r.right), int(r.bottom)))
        return True

    if not user32.EnumDisplayMonitors(None, None, callback, 0):
        raise ctypes.WinError()

    # Keep a deterministic left-to-right order for logs/layout construction.
    rects.sort(key=lambda r: (r[0], r[1]))
    return rects


def auto_grid_for_monitor(width: int, height: int):
    from screen_layout import auto_grid_for_monitor as layout

    return layout(width, height)


def build_monitor_slots(
    monitor_rects, virtual_left, virtual_top, gap_pixels=0, max_slots_per_monitor=16
):
    from screen_layout import build_monitor_slots as layout

    return layout(monitor_rects, virtual_left, virtual_top, gap_pixels, max_slots_per_monitor)


def build_windowed_slots(width: int, height: int, count: int, gap_pixels=0):
    from screen_layout import build_windowed_slots as layout

    return layout(width, height, count, gap_pixels)


from wgl_context import WGLHardwareContext as WGLHardwareContext  # noqa: E402


from gdi_surface import GDIDrawingSurface as GDIDrawingSurface  # noqa: E402


from gdi_window import GDIWindow as GDIWindow  # noqa: E402


from libretro_core import LibretroCore as LibretroCore  # noqa: E402


def prepare_dolphin_user_config(save_dir: Path, core_values: dict):
    from startup_preparation import prepare_dolphin_user_config as prepare

    return prepare(save_dir, core_values)


def start_slot_with_retry(
    slot_index,
    initial_system,
    initial_rom,
    systems,
    catalogs,
    cfg,
    temp_root,
    failed_roms,
    max_attempts=5,
    worker_mode=False,
    cycle_number=0,
    cycle_group_usage=None,
    favorite_retries=None,
    favorite_inputs=None,
    cycle_picks=None,
    *,
    single_core_process=False,
):
    """Start a slot using native runtime dependencies and the shared retry policy."""
    from slot_startup import start_slot_with_retry as start

    return start(
        slot_index,
        initial_system,
        initial_rom,
        systems,
        catalogs,
        cfg,
        temp_root,
        failed_roms,
        max_attempts,
        worker_mode,
        cycle_number,
        cycle_group_usage,
        favorite_retries,
        favorite_inputs,
        cycle_picks,
        single_core_process=single_core_process,
        app_dir=APP_DIR,
        core_factory=LibretroCore,
        file_copy=shutil,
        runtime_trace=write_runtime_trace,
        rom_prepare=prepare_rom,
        resolve_path=resolve_app_relative_path,
        access_violation=is_native_access_violation,
        recycle_worker=lambda: hard_exit_process(WORKER_RESTART_EXIT_CODE),
    )


def parse_screensaver_args(argv):
    from launch_options import parse_screensaver_args as parse_args

    return parse_args(argv)


def show_config_dialog():
    from settings_dialog import parse_config_args, show_settings_dialog

    try:
        config_path, owner = parse_config_args(sys.argv[1:], APP_DIR)
        show_settings_dialog(APP_DIR, config_path, owner)
        return 0
    except Exception as exc:
        user32.MessageBoxW(
            None,
            _tr(
                "設定画面を開けませんでした。\n{v0}\n\n既存の設定ファイルは変更していません。",
                v0=exc,
            ),
            "Retro Native Saver",
            0x10,
        )
        return 1


def main():
    import startup_timing as startup
    from ui_text import configure as configure_ui_language

    configure_ui_language({})
    launch_mode, preview_parent, cli_args = parse_screensaver_args(sys.argv[1:])

    if "--rom-lists" in cli_args:
        from rom_list_editor import show_rom_list_editor
        from launch_options import parse_rom_list_args

        options = parse_rom_list_args(cli_args, APP_DIR)

        try:
            show_rom_list_editor(APP_DIR, options.config)
        except Exception as exc:
            user32.MessageBoxW(
                None,
                _tr("ROMリスト画面を開けませんでした。\n{v0}", v0=exc),
                "Retro Native Saver",
                0x10,
            )
            return 1
        return 0

    if launch_mode == "config":
        return show_config_dialog()

    # Windows Settings may destroy/recreate its preview host very quickly.
    # A stale /p HWND is normal during that transition; exit quietly instead
    # of raising WinError 1400 from GetClientRect().
    if launch_mode == "preview":
        if not preview_parent:
            return 0
        if not user32.IsWindow(HWND(preview_parent)):
            print(
                f"[preview] parent HWND is no longer valid: {preview_parent}",
                flush=True,
            )
            return 0

    from launch_options import parse_main_args

    args = parse_main_args(cli_args, APP_DIR)

    worker_mode = bool(args.worker)

    if worker_mode:
        init_runtime_trace_from_env()

    write_runtime_trace("CONFIG_LOAD")
    from launch_options import load_config
    from config_snapshot import load_worker_config

    try:
        with startup.span("worker_config_load"):
            cfg = (
                load_worker_config(args.config, os.environ)
                if worker_mode
                else load_config(args.config)
            )
    except (OSError, ValueError) as exc:
        print(f"[config] cannot start saver: {args.config}: {exc}", flush=True)
        return 2
    systems_dir = APP_DIR / cfg.get("systems_dir", "systems")
    from tile_layout import refresh_saved_rows

    if worker_mode:
        cfg = refresh_saved_rows(cfg, args.config)
    configure_ui_language(cfg)
    favorites_path = resolve_app_relative_path(cfg.get("favorites_file"), "favorites.json")
    if args.favorites:
        try:
            show_favorites_editor(APP_DIR, systems_dir, favorites_path)
        except Exception as exc:
            print(f"[favorites] editor could not open: {exc}", flush=True)
            user32.MessageBoxW(
                None,
                _tr(
                    "お気に入り設定画面を開けませんでした。\nPythonのTcl/Tkを含めてビルドし直してください。\nfavorites.json を直接編集することもできます。\n\n{v0}",
                    v0=exc,
                ),
                _tr("Retro Native Saver — お気に入り設定"),
                0x10,
            )
            return 1
        return 0
    from single_system_mode import (
        prepare_session,
        selected_systems,
        scheduler_inputs,
        scheduler_config,
    )

    cfg = prepare_session(cfg, APP_DIR, args, launch_mode, reuse=worker_mode)
    systems = startup.measure("system_config_load", load_system_configs, systems_dir)

    from system_config import prepare_active_systems

    systems, session_quarantine = prepare_active_systems(
        systems, args, launch_mode, worker_mode, _load_session_safety_from_env
    )

    from runtime_catalogs import prepare_runtime_catalogs

    title_maps, catalogs, favorite_catalogs = prepare_runtime_catalogs(
        APP_DIR,
        systems,
        cfg,
        worker_mode,
        session_quarantine,
        build_title_maps,
        write_runtime_trace,
        lambda: sys.modules[__name__],
    )

    from system_config import display_mode

    preview_mode, fullscreen = display_mode(launch_mode, cfg, args)
    single_system = selected_systems(cfg, systems, catalogs) if not preview_mode else None

    win = GDIWindow(
        int(cfg.get("window_width", 1280)),
        int(cfg.get("window_height", 720)),
        fullscreen=fullscreen,
        mouse_exit_threshold=int(cfg.get("mouse_exit_threshold", 12)),
        parent_hwnd=preview_parent if preview_mode else None,
        preview_mode=preview_mode,
    )
    win.hold_on_display_power = bool(
        fullscreen and not preview_mode and cfg.get("independent_slots_enabled", False)
    )
    from saver_controls import enabled as controls_enabled, ForwardKeys

    if controls_enabled(cfg) and not preview_mode:
        win.saver_controls = ForwardKeys(user32)  # consume reserved keys until scheduler is ready
    if startup.measure("worker_window_create", win.create) is False:
        return 0

    from tile_layout import initial_window_layout

    slot_rects, single_system, layout_control = initial_window_layout(
        cfg,
        args,
        win,
        fullscreen,
        preview_mode,
        single_system,
        get_monitor_rects,
        build_monitor_slots,
        build_windowed_slots,
    )

    slot_count = len(slot_rects)
    startup.point(
        "layout",
        slots=slot_count,
        independent=bool(cfg.get("independent_slots_enabled", False) and not preview_mode),
        rects=slot_rects,
    )
    if slot_count <= 0:
        raise RuntimeError("No display slots were created.")

    if cfg.get("independent_slots_enabled", False) and not preview_mode:
        from independent_slots import run_scheduler

        if args.cycle_seconds is not None:
            cfg = dict(cfg, cycle_seconds=args.cycle_seconds, _cycle_seconds_override=True)
        try:
            if single_system is not None:
                systems, catalogs = scheduler_inputs(single_system, catalogs, slot_count)
                cfg = scheduler_config(cfg)
                print(
                    f"[presentation] active=single-system group={','.join(s['id'] for s in single_system)} slots={slot_count}",
                    flush=True,
                )
            return run_scheduler(
                sys.modules[__name__],
                win,
                slot_rects,
                systems,
                catalogs,
                cfg,
                favorites_path,
                title_maps,
            )
        finally:
            win.close()

    from system_config import cycle_settings

    (
        cycle_enabled,
        cycle_seconds,
        retry_attempts,
        overlay_cfg,
        fade_enabled,
        fade_duration,
        runtime_heartbeat_seconds,
    ) = cycle_settings(cfg, args, preview_mode)

    from worker_workspace import worker_temp_parent

    temp = tempfile.TemporaryDirectory(
        prefix="retro_native_multi_",
        dir=worker_temp_parent(),
        ignore_cleanup_errors=True,
    )
    temp_root = Path(temp.name)

    failed_roms = set()
    cycle_number = 0

    try:
        while not win.should_close:
            cycle_number += 1
            layout_changed = False
            print(f"[cycle] === CYCLE {cycle_number} ===")

            write_runtime_trace(
                "CYCLE_START",
                cycle=cycle_number,
            )

            from slot_selection import plan_cycle_picks

            favorites, picks, cycle_group_usage = plan_cycle_picks(
                favorites_path,
                systems,
                catalogs,
                favorite_catalogs,
                failed_roms,
                cfg,
                slot_count,
                choose_slots,
                _resource_group_usage_from_picks,
            )

            # Clear the entire virtual desktop while the next cycle is loading.
            win.begin_composite()
            win.present()

            cycle_dir = temp_root / f"cycle_{cycle_number}"
            cycle_dir.mkdir(parents=True, exist_ok=True)

            cores = []
            av_infos = []
            slot_overlays = []
            slot_runtime_contexts = []
            cycle_requires_process_recycle = False

            try:
                for i, (system, rom) in enumerate(picks):
                    win.pump()
                    if win.should_close:
                        if worker_mode and cycle_requires_process_recycle:
                            print(
                                "[worker] user exit; terminating process without core unload",
                                flush=True,
                            )
                            hard_exit_process(0)
                        break

                    from favorites import cycle_favorite_retries

                    favorite_retries = cycle_favorite_retries(
                        i, system, rom, favorites, picks, slot_count, cfg
                    )
                    core, av, actual_system, actual_rom = start_slot_with_retry(
                        i,
                        system,
                        rom,
                        systems,
                        catalogs,
                        cfg,
                        cycle_dir,
                        failed_roms,
                        max_attempts=max(retry_attempts, len(favorite_retries or []) + 1),
                        worker_mode=worker_mode,
                        cycle_number=cycle_number,
                        cycle_group_usage=cycle_group_usage,
                        favorite_retries=favorite_retries,
                        favorite_inputs=favorites,
                        cycle_picks=picks,
                    )
                    cores.append(core)
                    av_infos.append(av)

                    if bool(actual_system.get("process_recycle_required", False)):
                        cycle_requires_process_recycle = True
                        setattr(core, "_skip_inprocess_close", True)

                    from title_metadata import append_slot_metadata

                    append_slot_metadata(
                        actual_system, actual_rom, title_maps, slot_overlays, slot_runtime_contexts
                    )

                if win.should_close:
                    if worker_mode and cycle_requires_process_recycle:
                        print(
                            "[worker] user exit; terminating process without core unload",
                            flush=True,
                        )
                        hard_exit_process(0)
                    break

                # In the unlikely event fewer cores were created than display
                # slots, the remaining slots simply stay black.
                from runtime_policy import cycle_frame_timing, cycle_fade_alpha

                fps, step = cycle_frame_timing(av_infos)
                next_t = time.perf_counter()
                cycle_started = time.monotonic()
                next_heartbeat = cycle_started + runtime_heartbeat_seconds
                render_loop_count = 0
                run_frame_call_count = 0

                while not win.should_close:
                    win.pump()
                    if win.should_close:
                        if worker_mode and cycle_requires_process_recycle:
                            print(
                                "[worker] user exit; terminating process without core unload",
                                flush=True,
                            )
                            hard_exit_process(0)
                        break

                    replacement = (
                        layout_control.take(time.monotonic())
                        if layout_control is not None
                        else None
                    )
                    if replacement is not None:
                        slot_rects, slot_count = replacement, len(replacement)
                        layout_changed = True
                        if worker_mode and cycle_requires_process_recycle:
                            hard_exit_process(WORKER_RESTART_EXIT_CODE)
                        break  # Existing finally owns safe core release before refill.

                    render_loop_count += 1

                    for slot_index, core in enumerate(cores):
                        if slot_index < len(slot_runtime_contexts):
                            runtime_system, runtime_rom = slot_runtime_contexts[slot_index]
                        else:
                            runtime_system, runtime_rom = ("?", "?")

                        run_frame_call_count += 1
                        write_runtime_trace(
                            "RUN_ENTER",
                            cycle=cycle_number,
                            slot=slot_index + 1,
                            system=runtime_system,
                            rom=runtime_rom,
                            loop_count=render_loop_count,
                            call_count=run_frame_call_count,
                        )

                        try:
                            core.run_frame()
                        except OSError as exc:
                            print(
                                f"[runtime] slot {slot_index + 1} "
                                f"[{runtime_system}] {runtime_rom} "
                                f"run_frame failed: {exc}",
                                flush=True,
                            )

                            write_runtime_trace(
                                "RUN_EXCEPTION",
                                cycle=cycle_number,
                                slot=slot_index + 1,
                                system=runtime_system,
                                rom=runtime_rom,
                                loop_count=render_loop_count,
                                call_count=run_frame_call_count,
                            )

                            if worker_mode and is_native_access_violation(exc):
                                print(
                                    "[worker] native access violation in "
                                    "run_frame; recycling worker without cleanup",
                                    flush=True,
                                )
                                hard_exit_process(WORKER_RESTART_EXIT_CODE)
                            raise

                        write_runtime_trace(
                            "RUN_RETURN",
                            cycle=cycle_number,
                            slot=slot_index + 1,
                            system=runtime_system,
                            rom=runtime_rom,
                            loop_count=render_loop_count,
                            call_count=run_frame_call_count,
                        )

                    win.begin_composite()
                    for core, rect in zip(cores, slot_rects):
                        if core.frame_bytes:
                            win.draw_frame_to_rect(
                                core.frame_bytes,
                                core.frame_w,
                                core.frame_h,
                                core.frame_pitch,
                                core.pixel_format,
                                core.display_aspect,
                                *rect,
                                bottom_up=core.frame_bottom_up,
                            )

                    if overlay_cfg.get("enabled", True):
                        for (system_name, game_name), rect in zip(slot_overlays, slot_rects):
                            win.draw_overlay(
                                system_name,
                                game_name,
                                *rect,
                                overlay_cfg=overlay_cfg,
                            )

                    # Nintendo-Saver-style fade through black.
                    #
                    # Start of cycle:
                    #     black -> current game image
                    #
                    # End of cycle:
                    #     current game image -> black
                    #
                    # This deliberately fades the final compositor output
                    # instead of individual cores. It therefore also works
                    # safely with process-isolated Dolphin/LRPS2/MAME workers.
                    now_mono = time.monotonic()
                    elapsed = now_mono - cycle_started
                    fade_alpha = cycle_fade_alpha(
                        elapsed, fade_enabled, fade_duration, cycle_enabled, cycle_seconds
                    )
                    if fade_alpha > 0:
                        win.draw_fade_black(fade_alpha)

                    if cycle_number == 1 and len(getattr(win, "_startup_unfaded_slots", ())) < len(
                        cores
                    ):
                        startup.arm_presentation(
                            win, [i + 1 for i, c in enumerate(cores) if c.frame_bytes], fade_alpha
                        )
                    win.present()

                    if now_mono >= next_heartbeat:
                        if slot_runtime_contexts:
                            hb_system, hb_rom = slot_runtime_contexts[-1]
                        else:
                            hb_system, hb_rom = ("?", "?")

                        print(
                            f"[heartbeat] cycle={cycle_number} "
                            f"elapsed={elapsed:.1f}s "
                            f"render_loops={render_loop_count} "
                            f"run_frame_calls={run_frame_call_count} "
                            f"active_slots={len(cores)} "
                            f"last_slot={len(cores)} "
                            f"[{hb_system}] {hb_rom}",
                            flush=True,
                        )
                        next_heartbeat = now_mono + runtime_heartbeat_seconds

                    if cycle_enabled and elapsed >= cycle_seconds:
                        print(f"[cycle] switching after {elapsed:.1f}s")
                        write_runtime_trace(
                            "CYCLE_SWITCH",
                            cycle=cycle_number,
                            loop_count=render_loop_count,
                            call_count=run_frame_call_count,
                        )
                        if worker_mode and cycle_requires_process_recycle:
                            print(
                                "[worker] process recycle requested; skipping buggy Dolphin unload",
                                flush=True,
                            )
                            hard_exit_process(WORKER_RESTART_EXIT_CODE)
                        break

                    next_t += step
                    delay = next_t - time.perf_counter()
                    if delay > 0:
                        time.sleep(delay)
                    elif delay < -0.25:
                        next_t = time.perf_counter()

            finally:
                for reverse_index in range(len(cores) - 1, -1, -1):
                    core = cores[reverse_index]
                    slot_number = reverse_index + 1
                    if reverse_index < len(slot_runtime_contexts):
                        close_system, close_rom = slot_runtime_contexts[reverse_index]
                    else:
                        close_system, close_rom = ("?", "?")

                    write_runtime_trace(
                        "CLOSE_EXIT_ENTER" if win.should_close else "CLOSE_ENTER",
                        cycle=cycle_number,
                        slot=slot_number,
                        system=close_system,
                        rom=close_rom,
                    )

                    if worker_mode and bool(getattr(core, "_skip_inprocess_close", False)):
                        print(
                            "[shutdown] skipping in-process close for "
                            f"process-isolated core slot={slot_number} "
                            f"[{close_system}] {close_rom}",
                            flush=True,
                        )
                        write_runtime_trace(
                            "CLOSE_SKIPPED",
                            cycle=cycle_number,
                            slot=slot_number,
                            system=close_system,
                            rom=close_rom,
                        )
                        continue

                    try:
                        core.close()
                    except Exception as exc:
                        print(
                            f"[shutdown] core close warning "
                            f"slot={slot_number} [{close_system}] "
                            f"{close_rom}: {exc}",
                            flush=True,
                        )
                        write_runtime_trace(
                            "CLOSE_EXCEPTION",
                            cycle=cycle_number,
                            slot=slot_number,
                            system=close_system,
                            rom=close_rom,
                        )

                    if worker_mode and getattr(core, "_cleanup_requires_recycle", False):
                        print(
                            f"[worker] incomplete core cleanup; recycling worker slot={slot_number}",
                            flush=True,
                        )
                        write_runtime_trace(
                            "CLOSE_INCOMPLETE",
                            cycle=cycle_number,
                            slot=slot_number,
                            system=close_system,
                            rom=close_rom,
                        )
                        hard_exit_process(WORKER_RESTART_EXIT_CODE)

                    if worker_mode and bool(
                        getattr(
                            core,
                            "_native_fault_during_close",
                            False,
                        )
                    ):
                        print(
                            "[worker] native fault during core shutdown; "
                            f"slot={slot_number} [{close_system}] "
                            f"{close_rom}; recycling poisoned worker",
                            flush=True,
                        )
                        write_runtime_trace(
                            "CLOSE_NATIVE_FAULT",
                            cycle=cycle_number,
                            slot=slot_number,
                            system=close_system,
                            rom=close_rom,
                        )
                        hard_exit_process(WORKER_RESTART_EXIT_CODE)

                    write_runtime_trace(
                        "CLOSE_RETURN",
                        cycle=cycle_number,
                        slot=slot_number,
                        system=close_system,
                        rom=close_rom,
                    )

                from core_lifecycle import ensure_no_retained_resources

                ensure_no_retained_resources()

                # Show black immediately between cycles.
                if win and not win.should_close:
                    try:
                        win.begin_composite()
                        win.present()
                    except Exception:
                        pass

                shutil.rmtree(cycle_dir, ignore_errors=True)

            if not cycle_enabled and not layout_changed:
                break

        return 0

    finally:
        if win:
            win.close()
        temp.cleanup()


def supervisor_main():
    """
    Keep the Windows screensaver host alive while emulation runs in a worker.

    Full-screen mode also owns a persistent black backdrop window. The worker
    draws above it; worker restarts therefore reveal black instead of the
    desktop.

    Workers are attached to a Windows Job Object with KILL_ON_JOB_CLOSE so an
    unexpected supervisor/.scr termination cannot leave a worker orphaned.
    """
    import startup_timing as startup

    raw_args = list(sys.argv[1:])

    if "--supervisor-guard" in raw_args:
        from supervisor_guard import watch

        index = raw_args.index("--supervisor-guard")
        watch(
            int(raw_args[index + 1]),
            int(raw_args[index + 2]),
            raw_args[index + 3],
            raw_args[index + 4],
        )
        return 0

    if "--slot-worker" in raw_args:
        from independent_slots import run_slot

        run_slot(sys.modules[__name__], raw_args[raw_args.index("--slot-worker") + 1])
        return 0

    if "--worker" in raw_args:
        print(
            f"[worker] entering main pid={os.getpid()} ppid={os.getppid()}",
            flush=True,
        )
        return main()

    launch_mode, _preview_parent, remaining = parse_screensaver_args(raw_args)

    # Configuration is trivial and does not load a libretro core.
    if "--update-rom-catalog" in remaining:
        from fixed_rom_catalog import run_update_command

        return run_update_command(APP_DIR, remaining)

    if launch_mode == "config" or "--favorites" in remaining or "--rom-lists" in remaining:
        return main()

    # Windows passes /p HWND for its tiny preview host. Do not add a second
    # process hop or supervisor backdrop in preview mode.
    if launch_mode == "preview":
        return main()

    # Resolve the same config path main() would use. This is intentionally
    # lightweight: supervisor only needs backdrop-related values.
    from launch_options import load_supervisor_config

    try:
        with startup.span("supervisor_config_load"):
            supervisor_cfg = load_supervisor_config(remaining, APP_DIR)
    except (OSError, ValueError):
        return 2

    from single_system_mode import prepare_session
    from launch_options import parse_main_args

    supervisor_cfg = prepare_session(
        supervisor_cfg, APP_DIR, parse_main_args(remaining, APP_DIR), launch_mode
    )

    backdrop = None
    guard = None
    job = None
    runtime_trace_mm = None
    runtime_trace_tag = None
    config_snapshot = None
    proc = None
    worker_assigned = False
    launch_channel = None
    launch_pick = None
    workspace = None
    from worker_workspace import WorkerWorkspace

    def finish_worker_files():
        nonlocal workspace
        if workspace is not None:
            workspace.cleanup(
                kernel32,
                job,
                proc,
                worker_assigned,
                backdrop.pump if backdrop is not None else None,
            )
            workspace = None

    from supervisor_safety import SupervisorSafety
    from supervisor_watchdog import WorkerWatchdog, terminate_hung_worker
    from runtime_policy import RestartBudget

    restart_budget = RestartBudget()
    from presentation_restart import (
        RESELECT,
        read_state as read_presentation_state,
        write_state as write_presentation_state,
    )

    presentation_state = None
    safety = SupervisorSafety(supervisor_cfg, resolve_app_relative_path)
    startup.measure("supervisor_safety", safety.load)

    def prepare_worker_launch():
        if getattr(sys, "frozen", False):
            cmd = [sys.executable, "--worker", *raw_args]
        else:
            cmd = [
                sys.executable,
                "-u",
                str(Path(__file__).resolve()),
                "--worker",
                *raw_args,
            ]

        print(
            f"[supervisor] starting worker parent_pid={os.getpid()} cmd={cmd}",
            flush=True,
        )
        child_env = os.environ.copy()
        workspace.apply(child_env)
        if presentation_state is not None:
            write_presentation_state(workspace.path, *presentation_state, pid=0)
        child_env["RNS_SLOT_SESSION_ID"] = safety.persistent_session_id
        config_snapshot.apply(child_env)
        if launch_channel is not None:
            launch_channel.apply(child_env)
        if runtime_trace_tag:
            child_env[RUNTIME_TRACE_ENV] = runtime_trace_tag

        safety.apply_session_environment(
            child_env, SESSION_QUARANTINE_ENV, SESSION_DISABLED_SYSTEMS_ENV
        )

        return cmd, child_env

    try:
        # Shared memory survives a worker crash because the supervisor owns
        # the mapping. The worker only updates its latest native-call position.
        if os.name == "nt":
            runtime_trace_tag = f"RetroNativeSaverRuntimeTrace_{os.getpid()}"
            try:
                runtime_trace_mm = mmap.mmap(
                    -1,
                    RUNTIME_TRACE_SIZE,
                    tagname=runtime_trace_tag,
                )
                runtime_trace_mm.seek(0)
                runtime_trace_mm.write(b"SUPERVISOR_READY\0")
                print(
                    f"[runtime-trace] supervisor shared trace ready tag={runtime_trace_tag}",
                    flush=True,
                )
            except Exception as exc:
                if runtime_trace_mm is not None:
                    from process_cleanup import close_trace

                    close_trace(runtime_trace_mm)
                runtime_trace_mm = None
                runtime_trace_tag = None
                print(
                    f"[runtime-trace] supervisor could not create shared trace: {exc}",
                    flush=True,
                )

        # Create black coverage before the first worker starts. This window
        # remains alive through normal cycle recycle and crash recovery.
        from config_snapshot import ConfigSnapshot

        config_snapshot = ConfigSnapshot(supervisor_cfg)
        from saver_controls import enabled as controls_enabled

        if controls_enabled(supervisor_cfg):
            from retroarch_launch import LaunchChannel

            launch_channel = LaunchChannel()
        with startup.span("backdrop_create"):
            backdrop = create_supervisor_backdrop(supervisor_cfg)
        from saver_controls import enabled as controls_enabled, ForwardKeys, window_for_process

        if backdrop is not None and controls_enabled(supervisor_cfg):
            backdrop.saver_controls = ForwardKeys(
                user32,
                lambda: window_for_process(
                    user32, proc.pid if proc is not None and proc.poll() is None else None
                ),
            )
        from tile_layout import resize_keys_enabled, RowKeyForward

        if (
            backdrop is not None
            and resize_keys_enabled(supervisor_cfg)
            and parse_main_args(remaining, APP_DIR).slots is None
        ):
            backdrop.tile_layout = RowKeyForward(
                user32,
                lambda: window_for_process(
                    user32, proc.pid if proc is not None and proc.poll() is None else None
                ),
            )

        if backdrop is not None and supervisor_cfg.get("supervisor_watchdog_enabled", True):
            try:
                from supervisor_guard import Guard

                guard = Guard(APP_DIR, _LOG_DIR)
                backdrop.supervisor_guard = guard
            except Exception as exc:
                print(f"[supervisor-guard] unavailable: {exc}", flush=True)

        # Drain the initial power-status notification before launching GPU work.
        if backdrop is not None:
            startup.point("initial_power_wait_begin")
            deadline = time.monotonic() + 0.5
            while (
                time.monotonic() < deadline
                and not backdrop.should_close
                and not backdrop.power_idle
            ):
                backdrop.pump()
                time.sleep(0.01)
            startup.point("initial_power_wait_end")

        job = _create_worker_job_object()
        if not job:
            raise RuntimeError("Cannot start saver without a kill-on-close Job Object")

        while True:
            finish_worker_files()
            if backdrop is not None:
                backdrop.pump()
                if backdrop.power_idle:
                    standby_job, job = job, None
                    return wait_for_display_resume(backdrop, standby_job)
                if backdrop.should_close:
                    return 0
            if controls_enabled(supervisor_cfg) and proc is not None:
                from saver_actions import refresh_safety

                refresh_safety(safety)
            proc = None
            worker_assigned = False
            workspace = WorkerWorkspace()
            cmd, child_env = prepare_worker_launch()

            # Reset the last-location record before every worker start.
            if runtime_trace_mm is not None:
                try:
                    runtime_trace_mm.seek(0)
                    runtime_trace_mm.write(b"WORKER_STARTING\0")
                except Exception:
                    pass

            worker_assigned = False
            proc = startup.measure("worker_spawn", subprocess.Popen, cmd, env=child_env)
            startup.point("worker_spawned", target_pid=proc.pid)
            print(
                f"[supervisor] worker started pid={proc.pid}",
                flush=True,
            )
            if not _assign_worker_to_job(job, proc):
                proc.kill()
                proc.wait(timeout=5)
                raise RuntimeError("Cannot safely contain scheduler in Job Object")
            worker_assigned = True

            # Do not block in proc.wait(). Keep the backdrop's Win32 message
            # queue alive so Windows never ghosts/replaces it during long runs.
            #
            # Also watch shared-memory RUN_ENTER / START_ENTER records. If the
            # exact same native call remains active past the configured timeout,
            # the core is hung rather than crashed. Terminate the worker from
            # the supervisor so normal crash containment can continue.
            watchdog = WorkerWatchdog(
                supervisor_cfg,
                safety.worker_watchdog_poll_seconds,
                read_runtime_trace,
                lambda child: terminate_hung_worker(child, kernel32, WORKER_RESTART_EXIT_CODE),
            )

            while proc.poll() is None:
                if backdrop is not None:
                    backdrop.pump()
                    if backdrop.power_idle:
                        if supervisor_cfg.get("independent_slots_enabled", False):
                            return wait_for_scheduler_standby(backdrop, job, proc, runtime_trace_mm)
                        finish_worker_files()
                        standby_job, job = job, None
                        return wait_for_display_resume(backdrop, standby_job)
                    if backdrop.should_close:
                        print(
                            f"[supervisor] backdrop exit reason={backdrop.exit_reason}; "
                            "closing screen saver",
                            flush=True,
                        )
                        # Capture the latest shared trace even for a manual exit.
                        # This is useful when the user closes a visually frozen
                        # saver before the watchdog timeout has elapsed.
                        log_runtime_trace_snapshot(
                            runtime_trace_mm,
                            proc.pid,
                            f"supervisor-{backdrop.exit_reason}",
                        )
                        # Closing the Job Object in finally kills the worker.
                        return 0

                now_watchdog = time.monotonic()
                if watchdog.check(proc, now_watchdog, runtime_trace_mm) == 1:
                    return 1

                time.sleep(0.025)

            if backdrop is not None:
                backdrop.pump()
                if backdrop.power_idle:
                    finish_worker_files()
                    standby_job, job = job, None
                    return wait_for_display_resume(backdrop, standby_job)
                if backdrop.should_close:
                    return 0
            code = int(proc.returncode)
            unsigned_code = code & 0xFFFFFFFF
            print(
                f"[supervisor] worker pid={proc.pid} exited code={code} hex=0x{unsigned_code:08X}",
                flush=True,
            )

            snapshot = log_runtime_trace_snapshot(
                runtime_trace_mm,
                proc.pid,
                f"exit=0x{unsigned_code:08X}",
            )
            if watchdog.watchdog_triggered and watchdog.watchdog_snapshot:
                # The supervisor captured this record before TerminateProcess.
                # Prefer it if the final mapping read is unavailable.
                if not snapshot:
                    snapshot = watchdog.watchdog_snapshot

            native_crash_codes = NATIVE_CRASH_CODES

            from runtime_policy import worker_runtime_failure

            runtime_failure = worker_runtime_failure(
                snapshot, unsigned_code, watchdog.watchdog_triggered, native_crash_codes
            )

            if runtime_failure:
                if controls_enabled(supervisor_cfg):
                    from saver_actions import record_failure_with_fresh_lists

                    record_failure_with_fresh_lists(safety, snapshot, watchdog.watchdog_triggered)
                else:
                    safety.record_runtime_failure(snapshot, watchdog.watchdog_triggered)

            # Repaint the persistent black layer immediately after a child
            # disappears. Normally it is already intact, but this also repairs
            # any invalidated/covered region before the replacement starts.
            if backdrop is not None and not backdrop.should_close:
                try:
                    backdrop.begin_composite()
                    backdrop.present()
                    backdrop.pump()
                except Exception as exc:
                    print(
                        f"[supervisor] backdrop repaint warning: {exc}",
                        flush=True,
                    )

            if (
                code == RESELECT
                and not watchdog.watchdog_triggered
                and controls_enabled(supervisor_cfg)
            ):
                # Read only the owned worker's completed request, then verify all
                # descendants have exited before replacing the frozen mode.
                presentation_state = read_presentation_state(workspace.path, proc.pid)
                finish_worker_files()
                next_cfg = prepare_session(
                    supervisor_cfg, APP_DIR, parse_main_args(remaining, APP_DIR), launch_mode
                )
                previous_snapshot = config_snapshot
                config_snapshot = ConfigSnapshot(next_cfg)
                from process_cleanup import close_trace

                close_trace(previous_snapshot)
                supervisor_cfg = next_cfg
                restart_budget = RestartBudget()
                print("[presentation] Up key -> redraw mode and group", flush=True)
                continue

            if code == WORKER_RESTART_EXIT_CODE or unsigned_code in native_crash_codes:
                if not restart_budget.allow(code, snapshot, watchdog.watchdog_triggered):
                    print(
                        "[supervisor] repeated abnormal worker exits; closing session", flush=True
                    )
                    return 1

            if code == WORKER_RESTART_EXIT_CODE:
                print("[supervisor] worker recycle -> next cycle", flush=True)
                continue

            # Native libretro cores can terminate the worker with a Windows
            # structured-exception status instead of returning a Python exception.
            if unsigned_code in native_crash_codes:
                print(
                    f"[supervisor] native worker crash 0x{unsigned_code:08X}; restarting worker",
                    flush=True,
                )
                continue

            print(f"[supervisor] worker exit code={code}", flush=True)
            if code == 0 and not watchdog.watchdog_triggered and launch_channel is not None:
                launch_pick = launch_channel.read(proc.pid)
            return code
    finally:
        from process_cleanup import cleanup_supervisor

        try:
            cleanup_supervisor(
                kernel32,
                job,
                backdrop,
                guard,
                runtime_trace_mm,
                config_snapshot,
                restore_windows_desktop,
                unassigned=proc if not worker_assigned else None,
                workspace_cleanup=finish_worker_files,
            )
        finally:
            if launch_channel is not None:
                launch_channel.close()
        # Reached only when all saver cleanup succeeded. RetroArch is never
        # placed in the worker Job or run on a screen-saver desktop.
        if launch_pick is not None:
            from retroarch_launch import launch

            try:
                launch(launch_pick, supervisor_cfg, APP_DIR)
            except Exception as exc:
                print(f"[retroarch] launch failed: {exc}", flush=True)
                from ui_text import configure as configure_ui_language, tr as _tr

                configure_ui_language(supervisor_cfg)
                user32.MessageBoxW(
                    None,
                    _tr("RetroArchを起動できませんでした。\n{v0}", v0=exc),
                    "Retro Native Saver",
                    0x10,
                )


if __name__ == "__main__":
    _exit_code = 1
    try:
        _exit_code = int(supervisor_main())
    except BaseException:
        print(
            "[process] unhandled Python exception",
            file=sys.stderr,
            flush=True,
        )

        # Preserve the traceback in the persistent log before forcing the
        # worker down. Normal Python shutdown is unsafe here because native
        # libretro cores may leave threads/DLL teardown paths alive and the
        # process can remain half-dead after its window has disappeared.
        import traceback as _traceback

        _traceback.print_exc(file=sys.stderr)
        if "--slot-worker" in sys.argv[1:]:
            hard_exit_process(76)
        try:
            sys.stderr.flush()
            sys.stdout.flush()
        except Exception:
            pass

        if "--worker" in sys.argv[1:]:
            print(
                "[worker] unhandled exception; stopping session to avoid native shutdown hang",
                file=sys.stderr,
                flush=True,
            )
            hard_exit_process(76)

        from core_lifecycle import has_retained_resources
        from process_cleanup import has_retained_resources as has_process_resources

        if has_retained_resources() or has_process_resources():
            hard_exit_process(76)
        raise
    finally:
        from core_lifecycle import has_retained_resources
        from process_cleanup import has_retained_resources as has_process_resources

        if has_retained_resources() or has_process_resources():
            hard_exit_process(76)
        print(
            f"=== Retro Native Saver process end pid={os.getpid()} exit_code={_exit_code} ===",
            flush=True,
        )
    raise SystemExit(_exit_code)
