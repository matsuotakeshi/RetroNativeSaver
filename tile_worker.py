"""Product-specific single-tile worker loop and native process lifetime."""

import json
from pathlib import Path
import tempfile
import time

from runtime_policy import FramePacer, fade_alpha
import startup_timing as startup


COMPLETE = 75
FAILED = 76


def run_slot(api, spec_path):
    """One native core, one child window, one cycle. Always terminate without DLL teardown."""
    spec = json.loads(Path(spec_path).read_text(encoding="utf-8"))
    api.init_runtime_trace_from_env()
    system, rom = spec["system"], Path(spec["rom"])
    index, cfg = spec["index"], spec["cfg"]
    api.write_runtime_trace("START_ENTER", slot=index + 1, system=system["name"], rom=rom.name)
    # Do not enter a native core until the owner successfully assigns our Job Object.
    gate = Path(spec["gate"])
    startup.point("tile_gate_wait_begin", slot=index + 1, system=system["id"], rom=str(rom))
    until = time.monotonic() + 10
    while not gate.exists():
        if time.monotonic() > until or not api.user32.IsWindow(spec["parent"]):
            api.hard_exit_process(FAILED)
        time.sleep(0.02)
    startup.point("tile_gate_wait_end", slot=index + 1)
    win = api.GDIWindow(
        fullscreen=False,
        parent_hwnd=spec["parent"],
        mouse_exit_threshold=int(cfg.get("mouse_exit_threshold", 12)),
        hide_cursor=spec["hide_cursor"],
        embedded_rect=spec["rect"],
    )
    if cfg.get("_single_system_rendering", False):
        win.stretch_blt_mode = api.COLORONCOLOR
    controls = None
    geometry = None
    if spec.get("layout_tag"):
        from tile_layout import Geometry, RowKeyForward

        geometry = Geometry(spec["layout_tag"])
        win.tile_layout = RowKeyForward(api.user32, lambda: spec["parent"])

    if spec.get("selection_tag"):
        from saver_controls import TileControls

        controls = TileControls(api, spec)
        win.saver_controls = controls
    if startup.measure("tile_window_create", win.create) is False:
        api.hard_exit_process(0)
    with tempfile.TemporaryDirectory(
        prefix="rns_tile_", dir=spec["content_dir"], ignore_cleanup_errors=True
    ) as folder:
        core, av, _, _ = api.start_slot_with_retry(
            index,
            system,
            rom,
            [system],
            {system["id"]: [rom]},
            cfg,
            Path(folder),
            set(),
            max_attempts=1,
            worker_mode=True,
            single_core_process=True,
        )
        duration = spec["duration"]
        fade = (
            max(0, float(cfg.get("fade_duration_ms", 800)) / 1000)
            if cfg.get("fade_enabled", True)
            else 0
        )
        pacer = FramePacer(av.timing.fps, cfg.get("independent_max_fps", 30), time.monotonic())
        print(
            f"[timing] slot={index + 1} core_fps={av.timing.fps:.3f} display_fps={1 / pacer.display_period:.3f}",
            flush=True,
        )
        start = None
        calls = 0
        while True:
            win.pump()
            if win.should_close or not api.user32.IsWindow(spec["parent"]):
                print(f"[independent] slot={index + 1} exit reason={win.exit_reason}", flush=True)
                api.write_runtime_trace("SLOT_USER_EXIT", slot=index + 1)
                api.hard_exit_process(0)
            if geometry is not None:
                from tile_layout import resize_tile

                resize_tile(api, win, geometry, index)
            calls += 1
            api.write_runtime_trace(
                "RUN_ENTER", slot=index + 1, system=system["name"], rom=rom.name, call_count=calls
            )
            core.run_frame()
            now = time.monotonic()
            if core.frame_bytes and start is None:
                start = now
                print(
                    f"[independent] slot={index + 1} first frame; duration={duration:.1f}s [{system['name']}] {rom.name}",
                    flush=True,
                )
            elapsed = now - start if start is not None else 0
            api.write_runtime_trace(
                "SLOT_RUNNING" if start is not None else "WAIT_FRAME",
                slot=index + 1,
                system=system["name"],
                rom=rom.name,
                call_count=calls,
            )
            if pacer.should_present(now):
                win.begin_composite()
                if core.frame_bytes:
                    width, height = win.client_size()
                    win.draw_frame_to_rect(
                        core.frame_bytes,
                        core.frame_w,
                        core.frame_h,
                        core.frame_pitch,
                        core.pixel_format,
                        core.display_aspect,
                        0,
                        0,
                        width,
                        height,
                        bottom_up=core.frame_bottom_up,
                    )
                    if cfg.get("overlay", {}).get("enabled", True):
                        win.draw_overlay(
                            system["name"],
                            spec["title"],
                            0,
                            0,
                            width,
                            height,
                            cfg.get("overlay", {}),
                        )
                alpha = fade_alpha(elapsed, duration, fade)
                if alpha:
                    win.draw_fade_black(alpha)
                if controls is not None:
                    controls.draw(api, win)
                if core.frame_bytes and index + 1 not in getattr(win, "_startup_unfaded_slots", ()):
                    startup.arm_presentation(win, [index + 1], alpha)
                win.present()
            if start is not None and cfg.get("cycle_enabled", True) and elapsed >= duration:
                # Commit a fully black final frame before discarding this window/process.
                win.begin_composite()
                win.present()
                api.write_runtime_trace(
                    "SLOT_COMPLETE", slot=index + 1, system=system["name"], rom=rom.name
                )
                api.hard_exit_process(COMPLETE)
            time.sleep(pacer.delay(time.monotonic()))
