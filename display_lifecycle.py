"""Supervisor-owned backdrop and display recovery/standby operations."""

import time

from diagnostic_io import read_runtime_trace
from gdi_window import GDIWindow
from win32_abi import (
    RDW_ALLCHILDREN,
    RDW_ERASE,
    RDW_INTERNALPAINT,
    RDW_INVALIDATE,
    RDW_UPDATENOW,
    SW_HIDE,
)
from win32_runtime import dwmapi, kernel32, user32


def restore_windows_desktop(backdrop=None):
    """
    Best-effort desktop recovery after the full-screen black supervisor
    backdrop is removed.

    A production run showed a rare Windows 11 state where Retro Native Saver
    exited normally (no process remained) but the monitors stayed black. Hide
    the backdrop before destroying it, then force the desktop/shell surfaces
    through an invalidate/redraw/update cycle and flush DWM.
    """

    # Hide the topmost black window before destruction so the compositor has a
    # visible transition target even if DestroyWindow itself does not trigger
    # an immediate repaint.
    if backdrop is not None:
        try:
            hwnd = getattr(backdrop, "hwnd", None)
            if hwnd and user32.IsWindow(hwnd):
                user32.ShowWindow(hwnd, SW_HIDE)
                user32.UpdateWindow(hwnd)
        except Exception as exc:
            print(
                f"[desktop-restore] hide warning: {exc}",
                flush=True,
            )

        try:
            backdrop.close()
        except Exception as exc:
            print(
                f"[desktop-restore] backdrop close warning: {exc}",
                flush=True,
            )

    if backdrop is not None and (
        getattr(backdrop, "display_was_off", False) is True
        or getattr(backdrop, "display_was_dimmed", False) is True
    ):
        # The supervisor has already closed the worker Job Object. Leave the
        # sleeping output alone: do not redraw, steal focus or flush DWM.
        return

    redraw_flags = RDW_INVALIDATE | RDW_INTERNALPAINT | RDW_ERASE | RDW_ALLCHILDREN | RDW_UPDATENOW

    desktop = None
    shell = None

    try:
        desktop = user32.GetDesktopWindow()
        if desktop:
            user32.InvalidateRect(desktop, None, True)
            user32.RedrawWindow(
                desktop,
                None,
                None,
                redraw_flags,
            )
            user32.UpdateWindow(desktop)
    except Exception as exc:
        print(
            f"[desktop-restore] desktop redraw warning: {exc}",
            flush=True,
        )

    try:
        shell = user32.GetShellWindow()
        if shell:
            user32.InvalidateRect(shell, None, True)
            user32.RedrawWindow(
                shell,
                None,
                None,
                redraw_flags,
            )
            user32.UpdateWindow(shell)
    except Exception as exc:
        print(
            f"[desktop-restore] shell redraw warning: {exc}",
            flush=True,
        )

    # Let Explorer become the foreground target again. Windows may reject this
    # call depending on focus policy; that is harmless.
    try:
        if shell:
            user32.SetForegroundWindow(shell)
    except Exception as exc:
        print(
            f"[desktop-restore] foreground warning: {exc}",
            flush=True,
        )

    # Ensure all queued Desktop Window Manager composition work is committed
    # before the supervisor exits, without changing the display mode.
    try:
        if dwmapi is not None:
            dwmapi.DwmFlush()
    except Exception as exc:
        print(
            f"[desktop-restore] DWM flush warning: {exc}",
            flush=True,
        )

    # This saver never changes display modes. Reapplying registry settings
    # here can interfere with Windows display-power transitions.


def wait_for_scheduler_standby(backdrop, job, proc, trace):
    """Keep the existing scheduler window alive; fall back if it cannot stop tiles."""
    deadline = time.monotonic() + 5.0
    acknowledged = False
    print(
        "[power-standby] preserving scheduler parent; waiting for tile-stop acknowledgement",
        flush=True,
    )
    while not backdrop.should_close:
        backdrop.pump()
        if backdrop.should_close or proc.poll() is not None:
            return 0
        state = read_runtime_trace(trace) if trace is not None else None
        if state and state.get("phase") == "SLOT_POWER_IDLE" and not acknowledged:
            acknowledged = True
            print("[power-standby] scheduler acknowledged; parent window retained", flush=True)
        if not acknowledged and time.monotonic() >= deadline:
            print(
                "[power-standby] scheduler acknowledgement timeout; terminating worker group",
                flush=True,
            )
            if not kernel32.TerminateJobObject(job, 0):
                raise RuntimeError("Could not stop unresponsive scheduler group")
            return wait_for_display_resume(backdrop, None)
        time.sleep(0.05)
    return 0


def wait_for_display_resume(backdrop, job):
    """Release every emulator, keep the saver window/message loop alive until input/on."""
    if job:
        print("[power-standby] closing worker Job Object; no worker restart", flush=True)
        if not kernel32.CloseHandle(job):
            raise RuntimeError("Could not close worker Job Object for power standby")
    print("[power-standby] waiting with black backdrop; emulators stopped", flush=True)
    while not backdrop.should_close:
        backdrop.pump()
        if not backdrop.should_close:
            time.sleep(0.05)
    print(f"[power-standby] finished reason={backdrop.exit_reason}", flush=True)
    return 0


def create_supervisor_backdrop(cfg: dict):
    """
    Create a persistent black full-virtual-desktop window owned by the
    supervisor.

    Worker windows are created later with the same TOPMOST status and therefore
    sit above this backdrop. If a worker exits/recycles/crashes, the black
    supervisor window remains visible instead of exposing the desktop.
    """
    if not bool(cfg.get("supervisor_black_backdrop", True)):
        print("[supervisor] black backdrop disabled by config", flush=True)
        return None

    backdrop = GDIWindow(
        int(cfg.get("window_width", 1280)),
        int(cfg.get("window_height", 720)),
        fullscreen=True,
        mouse_exit_threshold=int(cfg.get("mouse_exit_threshold", 12)),
        parent_hwnd=None,
        preview_mode=False,
        hide_cursor=False,
    )
    # Separate window class/title for easier diagnosis in Win32 tools.
    backdrop._class_name = "RetroNativeSaverBackdrop"
    # Stop GPU work as soon as Windows turns the displays off. The supervisor
    # remains responsive even when a core is blocked in a graphics call.
    backdrop.hold_on_display_power = True
    from saver_controls import enabled as controls_enabled, ForwardKeys

    if controls_enabled(cfg):
        backdrop.saver_controls = ForwardKeys(user32)
    try:
        if backdrop.create() is False:
            return None
        backdrop.begin_composite()
        backdrop.present()
    except Exception:
        # The caller has not received the window yet, so cleanup belongs here.
        backdrop.close()
        raise
    print(
        "[supervisor] persistent black backdrop ready "
        f"rect=({backdrop.virtual_left},{backdrop.virtual_top},"
        f"{backdrop.virtual_width},{backdrop.virtual_height})",
        flush=True,
    )
    return backdrop
