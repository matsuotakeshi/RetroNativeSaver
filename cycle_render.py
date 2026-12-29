"""Ordinary cycle frame execution and compositing; no core or window ownership."""

import time

import startup_timing as startup


def run_core_frames(
    cores,
    slot_runtime_contexts,
    cycle_number,
    render_loop_count,
    run_frame_call_count,
    worker_mode,
    *,
    write_runtime_trace,
    is_native_access_violation,
    hard_exit_process,
    WORKER_RESTART_EXIT_CODE,
):
    """Run existing cores in slot order, tracing each native call."""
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
    return run_frame_call_count


def present_cycle(
    win,
    cores,
    slot_rects,
    slot_overlays,
    overlay_cfg,
    cycle_number,
    cycle_started,
    fade_enabled,
    fade_duration,
    cycle_enabled,
    cycle_seconds,
    *,
    cycle_fade_alpha,
):
    """Composite the current frames and return the existing heartbeat time sample."""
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

    if cycle_number == 1 and len(getattr(win, "_startup_unfaded_slots", ())) < len(cores):
        startup.arm_presentation(
            win, [i + 1 for i, c in enumerate(cores) if c.frame_bytes], fade_alpha
        )
    win.present()
    return now_mono, elapsed


def cycle_heartbeat(
    now,
    next_heartbeat,
    interval,
    cycle_number,
    elapsed,
    render_loop_count,
    run_frame_call_count,
    active_slots,
    slot_runtime_contexts,
):
    """Report a heartbeat only when due; schedule from the actual sample."""
    if now >= next_heartbeat:
        if slot_runtime_contexts:
            hb_system, hb_rom = slot_runtime_contexts[-1]
        else:
            hb_system, hb_rom = ("?", "?")
        print(
            f"[heartbeat] cycle={cycle_number} "
            f"elapsed={elapsed:.1f}s "
            f"render_loops={render_loop_count} "
            f"run_frame_calls={run_frame_call_count} "
            f"active_slots={active_slots} "
            f"last_slot={active_slots} "
            f"[{hb_system}] {hb_rom}",
            flush=True,
        )
        return now + interval
    return next_heartbeat


def pace_cycle(next_t, step):
    """Advance the ordinary cycle deadline, retaining its 250 ms catch-up limit."""
    next_t += step
    delay = next_t - time.perf_counter()
    if delay > 0:
        time.sleep(delay)
    elif delay < -0.25:
        next_t = time.perf_counter()
    return next_t
