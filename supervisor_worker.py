"""Worker launch preparation and completed-worker observation, without process ownership."""

from enum import Enum, auto
from pathlib import Path


def prepare_worker_launch(
    raw_args,
    workspace,
    presentation_state,
    safety,
    config_snapshot,
    launch_channel,
    runtime_trace_tag,
    *,
    entry_file,
    sys,
    os,
    write_presentation_state,
    RUNTIME_TRACE_ENV,
    SESSION_QUARANTINE_ENV,
    SESSION_DISABLED_SYSTEMS_ENV,
):
    """Prepare one generation's command and copied environment in the original order."""
    if getattr(sys, "frozen", False):
        cmd = [sys.executable, "--worker", *raw_args]
    else:
        cmd = [
            sys.executable,
            "-u",
            str(Path(entry_file).resolve()),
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


def drain_initial_power(backdrop, *, clock, point) -> None:
    """Pump the initial power notification without starting or owning a worker."""
    if backdrop is not None:
        point("initial_power_wait_begin")
        deadline = clock.monotonic() + 0.5
        while (
            clock.monotonic() < deadline
            and not backdrop.should_close
            and not backdrop.power_idle
        ):
            backdrop.pump()
            clock.sleep(0.01)
        point("initial_power_wait_end")


class WorkerMonitorResult(Enum):
    EXITED = auto()
    POWER_IDLE = auto()
    CLOSED = auto()
    WATCHDOG_FAILED = auto()


def watch_worker(
    proc,
    backdrop,
    watchdog,
    runtime_trace_mm,
    *,
    log_runtime_trace_snapshot,
    clock,
) -> WorkerMonitorResult:
    """Observe one worker; only the supervisor may transfer or close owned handles."""
    while proc.poll() is None:
        if backdrop is not None:
            backdrop.pump()
            if backdrop.power_idle:
                return WorkerMonitorResult.POWER_IDLE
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
                return WorkerMonitorResult.CLOSED

        now_watchdog = clock.monotonic()
        if watchdog.check(proc, now_watchdog, runtime_trace_mm) == 1:
            return WorkerMonitorResult.WATCHDOG_FAILED

        clock.sleep(0.025)
    return WorkerMonitorResult.EXITED


def observe_worker_exit(
    proc,
    watchdog,
    runtime_trace_mm,
    supervisor_cfg,
    safety,
    backdrop,
    *,
    log_runtime_trace_snapshot,
    NATIVE_CRASH_CODES,
    controls_enabled,
):
    """Capture status, record failures and restore the black backdrop after worker exit."""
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

    return code, unsigned_code, snapshot, native_crash_codes


def worker_exit_code(
    code: int,
    unsigned_code: int,
    snapshot,
    watchdog,
    native_crash_codes,
    restart_budget,
    *,
    restart_exit_code: int,
) -> int | None:
    """Return None to recycle the worker, or the supervisor's terminal exit code."""
    if code == restart_exit_code or unsigned_code in native_crash_codes:
        if not restart_budget.allow(code, snapshot, watchdog.watchdog_triggered):
            print(
                "[supervisor] repeated abnormal worker exits; closing session",
                flush=True,
            )
            return 1

    if code == restart_exit_code:
        print("[supervisor] worker recycle -> next cycle", flush=True)
        return None

    # Native libretro cores can terminate the worker with a Windows
    # structured-exception status instead of returning a Python exception.
    if unsigned_code in native_crash_codes:
        print(
            f"[supervisor] native worker crash 0x{unsigned_code:08X}; restarting worker",
            flush=True,
        )
        return None

    print(f"[supervisor] worker exit code={code}", flush=True)
    return code
