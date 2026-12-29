"""Ordinary cycle cleanup; the caller retains the enclosing finally and ownership."""

import shutil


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
