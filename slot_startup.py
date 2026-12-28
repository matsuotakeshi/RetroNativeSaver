"""Start one slot with the established retry, reservation and cleanup policy."""


def start_slot_with_retry(
    slot_index,
    initial_system,
    initial_rom,
    systems,
    catalogs,
    cfg,
    temp_root,
    failed_roms,
    max_attempts=5,
    worker_mode=False,
    cycle_number=0,
    cycle_group_usage=None,
    favorite_retries=None,
    favorite_inputs=None,
    cycle_picks=None,
    *,
    single_core_process=False,
    app_dir,
    core_factory,
    file_copy,
    runtime_trace,
    rom_prepare,
    resolve_path,
    access_violation,
    recycle_worker,
):
    """
    Start one slot. If a selected ROM/core fails to load, mark that ROM as failed
    for this run and retry with another candidate. The whole saver continues.
    """
    import startup_timing as startup
    from slot_selection import RetryCandidates, record_retry_success

    retry_selection = RetryCandidates(
        initial_system, initial_rom, systems, catalogs, failed_roms, favorite_retries
    )
    other_picks = (
        None if cycle_picks is None else cycle_picks[:slot_index] + cycle_picks[slot_index + 1 :]
    )

    attempt = 0
    while attempt < max_attempts:
        attempt += 1

        selected = retry_selection.next_candidate(cycle_group_usage, cfg, other_picks)
        if selected is None:
            continue
        system, rom = selected

        if other_picks is not None:
            from resource_policy import independent_fits

            # Include reservations for slots not yet started, as well as the
            # actual successful replacements of preceding slots.
            if not independent_fits(system, other_picks, cfg):
                continue

        if favorite_inputs is not None:
            from favorite_input import system_for_favorite_rom

            system = system_for_favorite_rom(system, rom, favorite_inputs)
        sid = system["id"]
        rom_key = str(rom)

        if rom_key in failed_roms:
            continue

        from startup_preparation import prepare_core_paths

        prepared_paths = prepare_core_paths(
            system, app_dir, temp_root, slot_index, attempt, failed_roms, rom_key
        )
        if prepared_paths is None:
            continue
        source_core, slot_core, slot_dir = prepared_paths

        core = None
        try:
            runtime_trace(
                "START_ENTER",
                cycle=cycle_number,
                slot=slot_index + 1,
                system=system.get("name", sid),
                rom=rom.name,
            )

            startup.point(
                "core_preparation",
                slot=slot_index + 1,
                system=sid,
                rom=str(rom),
                cycle=cycle_number,
                attempt=attempt,
            )
            # Each independent tile owns a fresh process, so the core's writable
            # state stays isolated even when the DLL image is shared.
            if single_core_process:
                slot_core = source_core
            else:
                startup.measure("core_copy", file_copy.copy2, source_core, slot_core)
            actual_rom = startup.measure("rom_prepare", rom_prepare, system, rom, slot_dir)

            from startup_preparation import prepare_environment

            system_dir, save_dir, assets_dir, core_options = startup.measure(
                "environment_prepare",
                prepare_environment,
                system,
                cfg,
                slot_dir,
                slot_index,
                sid,
                resolve_path,
            )

            from startup_preparation import create_configured_core

            core = startup.measure(
                "core_construct",
                create_configured_core,
                core_factory,
                slot_core,
                system_dir,
                save_dir,
                assets_dir,
                core_options,
                system,
            )
            core._startup_identity = dict(
                slot=slot_index + 1, system=sid, rom=str(rom), cycle=cycle_number
            )
            startup.measure("core_initialize", core.initialize)
            av = startup.measure("core_load", core.load_game, actual_rom)
            from startup_preparation import apply_loaded_core_settings

            apply_loaded_core_settings(core, system, sid, rom=rom, app_dir=app_dir)

            runtime_trace(
                "START_RETURN",
                cycle=cycle_number,
                slot=slot_index + 1,
                system=system.get("name", sid),
                rom=rom.name,
            )

            print(f"[slot {slot_index + 1}] READY [{system['name']}] {rom.name}")
            record_retry_success(
                initial_system,
                system,
                rom,
                favorite_retries,
                cycle_group_usage,
                cycle_picks,
                slot_index,
            )

            return core, av, system, rom

        except Exception as exc:
            startup_phase = "START_NATIVE_FAULT" if access_violation(exc) else "START_FAILED"
            runtime_trace(
                startup_phase,
                cycle=cycle_number,
                slot=slot_index + 1,
                system=system.get("name", sid),
                rom=rom.name,
            )

            print(f"[slot {slot_index + 1}] START FAILED [{system['name']}] {rom.name}: {exc}")
            failed_roms.add(rom_key)

            from core_lifecycle import cleanup_failed_startup

            cleanup_failed_startup(
                core,
                system,
                sid,
                rom,
                worker_mode=worker_mode,
                cycle_number=cycle_number,
                slot_index=slot_index,
                write_runtime_trace=runtime_trace,
                recycle_worker=recycle_worker,
            )

    raise RuntimeError(
        f"slot {slot_index + 1}: failed to start a game after {max_attempts} attempts"
    )
