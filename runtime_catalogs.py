"""Persistent exclusion for ordinary picks, after session safety filtering.

Callers retain the input catalog for favorite matching. That catalog still
excludes current-session failures, disabled systems and invalid boot content.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from fixed_rom_catalog import Catalogs


def _load_whitelisted_roms(api, cfg, whitelist_seed):
    """Read whitelist state with the caller's existing seed policy."""
    white_path = api.resolve_app_relative_path(
        cfg.get("persistent_rom_whitelist_file"), "state/persistent_rom_whitelist.json"
    )
    if whitelist_seed:
        seed = api.resolve_app_relative_path(
            cfg.get("persistent_rom_whitelist_seed_file"), "persistent_rom_whitelist.default.json"
        )
        white_state = api._load_persistent_rom_whitelist(white_path, seed)
    else:
        white_state = api._load_persistent_rom_whitelist(white_path)
    return api._persistent_whitelisted_roms(white_state)


def _filter_persistent_blacklist(api, systems, catalogs, cfg, state, white):
    """Apply cross-session exclusions only, preserving canonical path metadata."""
    if cfg.get("persistent_rom_blacklist_enabled", True):
        effective, _ = api._apply_persistent_whitelist(
            api._persistent_blacklisted_roms(state),
            white if cfg.get("persistent_rom_whitelist_enabled", True) else {},
        )
        from fixed_rom_catalog import filtered_catalogs

        catalogs = filtered_catalogs(
            catalogs,
            {
                s["id"]: [
                    r
                    for r in catalogs.get(s["id"], [])
                    if not api._rom_in_name_map(effective, s.get("name", s["id"]), r.name)
                ]
                for s in systems
            },
        )
    return catalogs


def load_state(api, systems, catalogs, cfg, whitelist_seed=False):
    state_path = api.resolve_app_relative_path(
        cfg.get("persistent_rom_blacklist_file"), "state/persistent_rom_blacklist.json"
    )
    state = api._load_persistent_rom_state(state_path)
    white = _load_whitelisted_roms(api, cfg, whitelist_seed)
    catalogs = _filter_persistent_blacklist(api, systems, catalogs, cfg, state, white)
    return state_path, state, white, catalogs


def prepare_runtime_catalogs(
    app_dir: Path,
    systems: list[dict],
    cfg: dict,
    worker_mode: bool,
    session_quarantine: dict,
    build_title_maps: Callable[[list[dict]], dict[str, dict[str, str]]],
    write_runtime_trace: Callable[..., None],
    resolve_api: Callable[[], Any],
) -> tuple[dict[str, dict[str, str]], Catalogs, Catalogs]:
    """Prepare titles and ROM catalogs, preserving the separate favorite view."""
    import startup_timing as startup

    write_runtime_trace("TITLE_CATALOG")
    print("[prepare] loading title catalogs", flush=True)
    title_maps = startup.measure("title_catalog", build_title_maps, systems)

    from rom_catalog import build_catalogs

    catalogs = startup.measure(
        "rom_catalog_all",
        build_catalogs,
        systems,
        title_maps,
        worker_mode,
        session_quarantine,
        write_runtime_trace,
        catalog_path=app_dir / "state/rom_catalog.json",
    )
    favorite_catalogs = catalogs
    if worker_mode and not cfg.get("independent_slots_enabled", False):
        # Persistent exclusions affect ordinary selection, while the input
        # catalog still protects favorites from this session's failed ROMs.
        _, _, _, catalogs = startup.measure(
            "cycle_safety",
            load_state,
            resolve_api(),
            systems,
            catalogs,
            cfg,
            whitelist_seed=True,
        )

    return title_maps, catalogs, favorite_catalogs
