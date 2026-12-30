"""Ordinary cycle cleanup; the caller retains the enclosing finally and ownership."""

import shutil


def _close_slot(
    core,
    win,
    cycle_number,
    slot_number,
    close_system,
    close_rom,
    worker_mode,
    *,
    write_runtime_trace,
    hard_exit_process,
    WORKER_RESTART_EXIT_CODE,
) -> None:
    """Release one core, honoring the existing unsafe-cleanup recycle conditions."""

    def trace(phase):
        write_runtime_trace(
            phase,
            cycle=cycle_number,
            slot=slot_number,
            system=close_system,
            rom=close_rom,
        )

    trace("CLOSE_EXIT_ENTER" if win.should_close else "CLOSE_ENTER")

    if worker_mode and bool(getattr(core, "_skip_inprocess_close", False)):
        print(
            "[shutdown] skipping in-process close for "
            f"process-isolated core slot={slot_number} "
            f"[{close_system}] {close_rom}",
            flush=True,
        )
        trace("CLOSE_SKIPPED")
        return

    try:
        core.close()
    except Exception as exc:
        print(
            f"[shutdown] core close warning "
            f"slot={slot_number} [{close_system}] "
            f"{close_rom}: {exc}",
            flush=True,
        )
        trace("CLOSE_EXCEPTION")

    if worker_mode and getattr(core, "_cleanup_requires_recycle", False):
        print(
            f"[worker] incomplete core cleanup; recycling worker slot={slot_number}",
            flush=True,
        )
        trace("CLOSE_INCOMPLETE")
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
        trace("CLOSE_NATIVE_FAULT")
        hard_exit_process(WORKER_RESTART_EXIT_CODE)

    trace("CLOSE_RETURN")


def close_cycle(
    cores,
    slot_runtime_contexts,
    win,
    cycle_number,
    cycle_dir,
    worker_mode,
    *,
    write_runtime_trace,
    hard_exit_process,
    WORKER_RESTART_EXIT_CODE,
):
    """Release cores in reverse order and clean up a completed or failed cycle."""
    for reverse_index in range(len(cores) - 1, -1, -1):
        core = cores[reverse_index]
        slot_number = reverse_index + 1
        if reverse_index < len(slot_runtime_contexts):
            close_system, close_rom = slot_runtime_contexts[reverse_index]
        else:
            close_system, close_rom = ("?", "?")

        _close_slot(
            core,
            win,
            cycle_number,
            slot_number,
            close_system,
            close_rom,
            worker_mode,
            write_runtime_trace=write_runtime_trace,
            hard_exit_process=hard_exit_process,
            WORKER_RESTART_EXIT_CODE=WORKER_RESTART_EXIT_CODE,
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
