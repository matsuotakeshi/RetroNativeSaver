"""Normal/preview cycle execution, including the cycle's resource lifetime."""

import shutil
import tempfile
import time
from pathlib import Path

import startup_timing as startup


def run_cycles(
    cfg,
    args,
    preview_mode,
    worker_mode,
    win,
    slot_rects,
    slot_count,
    layout_control,
    favorites_path,
    systems,
    catalogs,
    favorite_catalogs,
    title_maps,
    *,
    write_runtime_trace,
    choose_slots,
    _resource_group_usage_from_picks,
    start_slot_with_retry,
    hard_exit_process,
    is_native_access_violation,
    WORKER_RESTART_EXIT_CODE,
):
    """Run the ordinary cycle loop; own the window and worker temporary directory."""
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
