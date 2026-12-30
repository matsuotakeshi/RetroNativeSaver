"""Start one slot with the established retry, reservation and cleanup policy."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class _StartupAttempt:
    """Own the constructed core until startup succeeds or existing cleanup runs."""

    system: dict
    rom: Path
    sid: str
    slot_index: int
    cycle_number: int
    attempt: int
    core: Any = None

    def trace(self, runtime_trace, phase: str) -> None:
        runtime_trace(
            phase,
            cycle=self.cycle_number,
            slot=self.slot_index + 1,
            system=self.system.get("name", self.sid),
            rom=self.rom.name,
        )

    def load(
        self,
        startup,
        cfg,
        source_core,
        slot_core,
        slot_dir,
        *,
        single_core_process,
        core_factory,
        file_copy,
        rom_prepare,
        resolve_path,
        runtime_trace,
        app_dir,
    ):
        """Prepare, construct and load, retaining a core even if a later step fails."""
        self.trace(runtime_trace, "START_ENTER")
        startup.point(
            "core_preparation",
            slot=self.slot_index + 1,
            system=self.sid,
            rom=str(self.rom),
            cycle=self.cycle_number,
            attempt=self.attempt,
        )
        from startup_preparation import prepare_attempt

        slot_core, actual_rom, system_dir, save_dir, assets_dir, core_options = prepare_attempt(
            self.system,
            cfg,
            source_core,
            slot_core,
            self.rom,
            slot_dir,
            self.slot_index,
            self.sid,
            single_core_process=single_core_process,
            file_copy=file_copy,
            rom_prepare=rom_prepare,
            resolve_path=resolve_path,
            measure=startup.measure,
        )

        from startup_preparation import create_configured_core

        self.core = startup.measure(
            "core_construct",
            create_configured_core,
            core_factory,
            slot_core,
            system_dir,
            save_dir,
            assets_dir,
            core_options,
            self.system,
        )
        self.core._startup_identity = dict(
            slot=self.slot_index + 1, system=self.sid, rom=str(self.rom), cycle=self.cycle_number
        )
        startup.measure("core_initialize", self.core.initialize)
        av = startup.measure("core_load", self.core.load_game, actual_rom)
        from startup_preparation import apply_loaded_core_settings

        apply_loaded_core_settings(self.core, self.system, self.sid, rom=self.rom, app_dir=app_dir)
        self.trace(runtime_trace, "START_RETURN")
        return av

    def fail(
        self,
        exc,
        rom_key,
        failed_roms,
        *,
        worker_mode,
        runtime_trace,
        access_violation,
        recycle_worker,
    ) -> None:
        """Preserve failure classification, logging, blacklist and cleanup order."""
        phase = "START_NATIVE_FAULT" if access_violation(exc) else "START_FAILED"
        self.trace(runtime_trace, phase)
        print(
            f"[slot {self.slot_index + 1}] START FAILED [{self.system['name']}] {self.rom.name}: {exc}"
        )
        failed_roms.add(rom_key)

        from core_lifecycle import cleanup_failed_startup

        cleanup_failed_startup(
            self.core,
            self.system,
            self.sid,
            self.rom,
            worker_mode=worker_mode,
            cycle_number=self.cycle_number,
            slot_index=self.slot_index,
            write_runtime_trace=runtime_trace,
            recycle_worker=recycle_worker,
        )


def _eligible_candidate(
    retry_selection, cycle_group_usage, cfg, other_picks, favorite_inputs, failed_roms
):
    """Apply existing reservations and favorite overrides before preparing any files."""
    selected = retry_selection.next_candidate(cycle_group_usage, cfg, other_picks)
    if selected is None:
        return None
    system, rom = selected

    if other_picks is not None:
        from resource_policy import independent_fits

        # Include reservations for slots not yet started, as well as the
        # actual successful replacements of preceding slots.
        if not independent_fits(system, other_picks, cfg):
            return None

    if favorite_inputs is not None:
        from favorite_input import system_for_favorite_rom

        system = system_for_favorite_rom(system, rom, favorite_inputs)
    sid = system["id"]
    rom_key = str(rom)

    if rom_key in failed_roms:
        return None
    return system, rom, sid, rom_key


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

        selected = _eligible_candidate(
            retry_selection, cycle_group_usage, cfg, other_picks, favorite_inputs, failed_roms
        )
        if selected is None:
            continue
        system, rom, sid, rom_key = selected

        from startup_preparation import prepare_core_paths

        prepared_paths = prepare_core_paths(
            system, app_dir, temp_root, slot_index, attempt, failed_roms, rom_key
        )
        if prepared_paths is None:
            continue
        source_core, slot_core, slot_dir = prepared_paths

        startup_attempt = _StartupAttempt(system, rom, sid, slot_index, cycle_number, attempt)
        try:
            av = startup_attempt.load(
                startup,
                cfg,
                source_core,
                slot_core,
                slot_dir,
                single_core_process=single_core_process,
                core_factory=core_factory,
                file_copy=file_copy,
                rom_prepare=rom_prepare,
                resolve_path=resolve_path,
                runtime_trace=runtime_trace,
                app_dir=app_dir,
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
            return startup_attempt.core, av, system, rom
        except Exception as exc:
            startup_attempt.fail(
                exc,
                rom_key,
                failed_roms,
                worker_mode=worker_mode,
                runtime_trace=runtime_trace,
                access_violation=access_violation,
                recycle_worker=recycle_worker,
            )

    raise RuntimeError(
        f"slot {slot_index + 1}: failed to start a game after {max_attempts} attempts"
    )
