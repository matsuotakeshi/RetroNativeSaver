"""Worker launch preparation and completed-worker observation, without process ownership."""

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
