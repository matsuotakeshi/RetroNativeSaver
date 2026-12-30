"""Normal/preview cycle execution, including the cycle's resource lifetime."""

from dataclasses import dataclass, field
import tempfile
import time
from pathlib import Path

from cycle_render import cycle_heartbeat, pace_cycle, run_core_frames, present_cycle


@dataclass
class _CycleResources:
    """Track partially started cores and their metadata until the enclosing finally."""

    cores: list = field(default_factory=list)
    av_infos: list = field(default_factory=list)
    slot_overlays: list = field(default_factory=list)
    slot_runtime_contexts: list = field(default_factory=list)
    requires_process_recycle: bool = False


def _start_cycle_slots(
    resources: _CycleResources,
    win,
    picks,
    favorites,
    systems,
    catalogs,
    cfg,
    title_maps,
    slot_count,
    cycle_dir,
    failed_roms,
    retry_attempts,
    worker_mode,
    cycle_number,
    cycle_group_usage,
    *,
    start_slot_with_retry,
    hard_exit_process,
) -> None:
    """Load the planned cores in order, retaining each successful partial start."""
    for i, (system, rom) in enumerate(picks):
        win.pump()
        if win.should_close:
            if worker_mode and resources.requires_process_recycle:
                print(
                    "[worker] user exit; terminating process without core unload",
                    flush=True,
                )
                hard_exit_process(0)
            break

        from favorites import cycle_favorite_retries

        favorite_retries = cycle_favorite_retries(i, system, rom, favorites, picks, slot_count, cfg)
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
        resources.cores.append(core)
        resources.av_infos.append(av)

        if bool(actual_system.get("process_recycle_required", False)):
            resources.requires_process_recycle = True
            setattr(core, "_skip_inprocess_close", True)

        from title_metadata import append_slot_metadata

        append_slot_metadata(
            actual_system,
            actual_rom,
            title_maps,
            resources.slot_overlays,
            resources.slot_runtime_contexts,
        )


def _cycle_switch_due(
    cycle_enabled, elapsed, cycle_seconds, cycle_number, loop_count, call_count, write_runtime_trace
):
    """Record a timed switch, leaving resource recycling to the render loop."""
    if not (cycle_enabled and elapsed >= cycle_seconds):
        return False
    print(f"[cycle] switching after {elapsed:.1f}s")
    write_runtime_trace(
        "CYCLE_SWITCH",
        cycle=cycle_number,
        loop_count=loop_count,
        call_count=call_count,
    )
    return True


def _render_cycle(
    resources: _CycleResources,
    win,
    slot_rects,
    slot_count,
    layout_control,
    cycle_number,
    worker_mode,
    cycle_enabled,
    cycle_seconds,
    overlay_cfg,
    fade_enabled,
    fade_duration,
    runtime_heartbeat_seconds,
    *,
    write_runtime_trace,
    hard_exit_process,
    is_native_access_violation,
    WORKER_RESTART_EXIT_CODE,
):
    """Run frames until exit, layout replacement, or the scheduled cycle switch."""
    layout_changed = False
    # In the unlikely event fewer cores were created than display
    # slots, the remaining slots simply stay black.
    from runtime_policy import cycle_frame_timing, cycle_fade_alpha

    _, step = cycle_frame_timing(resources.av_infos)
    next_t = time.perf_counter()
    cycle_started = time.monotonic()
    next_heartbeat = cycle_started + runtime_heartbeat_seconds
    render_loop_count = 0
    run_frame_call_count = 0

    while not win.should_close:
        win.pump()
        if win.should_close:
            if worker_mode and resources.requires_process_recycle:
                print(
                    "[worker] user exit; terminating process without core unload",
                    flush=True,
                )
                hard_exit_process(0)
            break

        replacement = layout_control.take(time.monotonic()) if layout_control is not None else None
        if replacement is not None:
            slot_rects, slot_count = replacement, len(replacement)
            layout_changed = True
            if worker_mode and resources.requires_process_recycle:
                hard_exit_process(WORKER_RESTART_EXIT_CODE)
            break  # Existing finally owns safe core release before refill.

        render_loop_count += 1

        run_frame_call_count = run_core_frames(
            resources.cores,
            resources.slot_runtime_contexts,
            cycle_number,
            render_loop_count,
            run_frame_call_count,
            worker_mode,
            write_runtime_trace=write_runtime_trace,
            is_native_access_violation=is_native_access_violation,
            hard_exit_process=hard_exit_process,
            WORKER_RESTART_EXIT_CODE=WORKER_RESTART_EXIT_CODE,
        )
        now_mono, elapsed = present_cycle(
            win,
            resources.cores,
            slot_rects,
            resources.slot_overlays,
            overlay_cfg,
            cycle_number,
            cycle_started,
            fade_enabled,
            fade_duration,
            cycle_enabled,
            cycle_seconds,
            cycle_fade_alpha=cycle_fade_alpha,
        )

        next_heartbeat = cycle_heartbeat(
            now_mono,
            next_heartbeat,
            runtime_heartbeat_seconds,
            cycle_number,
            elapsed,
            render_loop_count,
            run_frame_call_count,
            len(resources.cores),
            resources.slot_runtime_contexts,
        )

        if _cycle_switch_due(
            cycle_enabled,
            elapsed,
            cycle_seconds,
            cycle_number,
            render_loop_count,
            run_frame_call_count,
            write_runtime_trace,
        ):
            if worker_mode and resources.requires_process_recycle:
                print(
                    "[worker] process recycle requested; skipping buggy Dolphin unload",
                    flush=True,
                )
                hard_exit_process(WORKER_RESTART_EXIT_CODE)
            break

        next_t = pace_cycle(next_t, step)
    return slot_rects, slot_count, layout_changed


def _plan_cycle(
    cycle_number,
    favorites_path,
    systems,
    catalogs,
    favorite_catalogs,
    failed_roms,
    cfg,
    slot_count,
    choose_slots,
    resource_group_usage,
    write_runtime_trace,
):
    """Announce and select the next cycle before creating its resources."""
    print(f"[cycle] === CYCLE {cycle_number} ===")

    write_runtime_trace(
        "CYCLE_START",
        cycle=cycle_number,
    )

    from slot_selection import plan_cycle_picks

    return plan_cycle_picks(
        favorites_path,
        systems,
        catalogs,
        favorite_catalogs,
        failed_roms,
        cfg,
        slot_count,
        choose_slots,
        resource_group_usage,
    )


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
            favorites, picks, cycle_group_usage = _plan_cycle(
                cycle_number,
                favorites_path,
                systems,
                catalogs,
                favorite_catalogs,
                failed_roms,
                cfg,
                slot_count,
                choose_slots,
                _resource_group_usage_from_picks,
                write_runtime_trace,
            )

            # Clear the entire virtual desktop while the next cycle is loading.
            win.begin_composite()
            win.present()

            cycle_dir = temp_root / f"cycle_{cycle_number}"
            cycle_dir.mkdir(parents=True, exist_ok=True)

            resources = _CycleResources()

            try:
                _start_cycle_slots(
                    resources,
                    win,
                    picks,
                    favorites,
                    systems,
                    catalogs,
                    cfg,
                    title_maps,
                    slot_count,
                    cycle_dir,
                    failed_roms,
                    retry_attempts,
                    worker_mode,
                    cycle_number,
                    cycle_group_usage,
                    start_slot_with_retry=start_slot_with_retry,
                    hard_exit_process=hard_exit_process,
                )

                if win.should_close:
                    if worker_mode and resources.requires_process_recycle:
                        print(
                            "[worker] user exit; terminating process without core unload",
                            flush=True,
                        )
                        hard_exit_process(0)
                    break

                slot_rects, slot_count, layout_changed = _render_cycle(
                    resources,
                    win,
                    slot_rects,
                    slot_count,
                    layout_control,
                    cycle_number,
                    worker_mode,
                    cycle_enabled,
                    cycle_seconds,
                    overlay_cfg,
                    fade_enabled,
                    fade_duration,
                    runtime_heartbeat_seconds,
                    write_runtime_trace=write_runtime_trace,
                    hard_exit_process=hard_exit_process,
                    is_native_access_violation=is_native_access_violation,
                    WORKER_RESTART_EXIT_CODE=WORKER_RESTART_EXIT_CODE,
                )

            finally:
                from cycle_cleanup import close_cycle

                close_cycle(
                    resources.cores,
                    resources.slot_runtime_contexts,
                    win,
                    cycle_number,
                    cycle_dir,
                    worker_mode,
                    write_runtime_trace=write_runtime_trace,
                    hard_exit_process=hard_exit_process,
                    WORKER_RESTART_EXIT_CODE=WORKER_RESTART_EXIT_CODE,
                )

            if not cycle_enabled and not layout_changed:
                break

        return 0

    finally:
        if win:
            win.close()
        temp.cleanup()
