"""Independent tile failure policy and process observation; no scheduler ownership."""


def record_slot_failure(
    record,
    snapshot,
    reason,
    exit_code,
    *,
    api,
    cfg,
    banned,
    failures,
    suspended,
    persistent_failure,
    white,
    state,
    state_path,
    session,
):
    """Record transient and durable failures in the scheduler's existing state."""
    system, rom = record["pick"]
    name = system.get("name", system["id"])
    print(
        f"[independent] slot={record['index'] + 1} {reason}; quarantined [{name}] {rom.name}",
        flush=True,
    )
    # Always exclude this failing ROM from the experimental run to avoid a restart storm.
    banned.add((system["id"], str(rom)))
    failures[name] = failures.get(name, 0) + 1
    if failures[name] >= max(1, int(cfg.get("session_system_crash_limit", 3))):
        suspended.add(name)
    durable = persistent_failure(snapshot, exit_code)
    print(
        f"[failure-policy] persistent={durable} phase={(snapshot or {}).get('phase')} reason={reason}",
        flush=True,
    )
    if (
        durable
        and cfg.get("persistent_rom_blacklist_enabled", True)
        and not (
            cfg.get("persistent_rom_whitelist_enabled", True)
            and api._rom_in_name_map(white, name, rom.name)
        )
    ):
        api._record_persistent_rom_failure(
            state,
            state_path,
            session,
            max(1, int(cfg.get("persistent_rom_blacklist_threshold_sessions", 2))),
            name,
            rom.name,
            (snapshot or {}).get("phase", "SLOT_START"),
            reason,
        )


def monitor_slots(
    now,
    *,
    api,
    slots,
    next_try,
    win,
    cfg,
    _read_slot_progress,
    tile_exit_status,
    tile_hung,
    COMPLETE,
    dispose,
    fail,
):
    """Observe existing slots in order and leave release ownership with the scheduler."""
    starting = False
    for index, record in enumerate(slots):
        if record is None:
            continue
        snapshot, phase = _read_slot_progress(api, record, now)
        code = record["proc"].poll()
        if code is not None:
            exit_status = tile_exit_status(code, phase, COMPLETE)
            if exit_status == "user_exit":
                win._note_exit(
                    win.hwnd,
                    "tile-user-exit",
                    f"slot={index + 1} pid={record['proc'].pid} phase={phase}",
                )
                win.should_close = True
                break
            if exit_status == "failure":
                fail(record, snapshot, f"exit={code}", code)
            else:
                print(
                    f"[independent] slot={index + 1} completed; replacing only this tile",
                    flush=True,
                )
            dispose(index)
            next_try[index] = now
            continue
        hung = tile_hung(record, cfg, now)
        if hung:
            record["proc"].kill()
            record["proc"].wait(timeout=5)
            fail(record, snapshot, "hang")
            dispose(index)
            next_try[index] = now + 1
        elif not record["ready"]:
            starting = True
    return starting
