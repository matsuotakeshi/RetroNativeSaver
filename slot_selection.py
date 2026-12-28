"""Normal and independent-cycle selection policies; no OS or core operations."""

from collections.abc import Callable
import random
from pathlib import Path

from resource_policy import (
    _resource_group_can_add,
    _resource_group_add_usage,
    _resource_group_limit,
    independent_usage,
    independent_can_add,
    independent_fits,
)


def choose_slots(systems, catalogs, cfg, count=4, favorites=None):
    """
    Fill slots from enabled systems while respecting both:
      - per-system max_concurrent
      - optional weighted resource-group budgets

    Prefer spreading different systems first, then allow repeats.
    """
    available = [
        s
        for s in systems
        if bool(s.get("enabled", True))
        and s.get("id") in catalogs
        and catalogs[s["id"]]
        and str(s.get("render_backend", "software")).lower() in ("software", "opengl", "glcore")
    ]
    picks = []
    counts = {}
    group_usage = {}

    def can_pick(system):
        sid = system["id"]
        cap = int(system.get("max_concurrent", count))
        if counts.get(sid, 0) >= cap:
            return False
        return _resource_group_can_add(
            system,
            group_usage,
            cfg,
        )

    def add_pick(system, rom):
        sid = system["id"]
        picks.append((system, rom))
        counts[sid] = counts.get(sid, 0) + 1
        _resource_group_add_usage(system, group_usage)

    # Reserve a favorite before random picks consume concurrency/resource budgets.
    available_ids = {
        s["id"]
        for s in systems
        if s.get("enabled", True)
        and str(s.get("render_backend", "software")).lower() in ("software", "opengl", "glcore")
    }
    favorite_pool = [
        pair for pair in (favorites or []) if pair[0]["id"] in available_ids and can_pick(pair[0])
    ]
    if not available and not favorite_pool:
        raise RuntimeError("No enabled supported systems with ROMs are available.")
    if favorite_pool and count > 0:
        system, rom = random.choice(favorite_pool)
        add_pick(system, rom)
        print(f"[favorites] reserved slot 1: [{system['id']}] {rom.name}", flush=True)
    elif favorites and count > 0:
        print(
            "[favorites] no favorite fits concurrency/resource limits; using normal selection",
            flush=True,
        )

    # First pass: spread across systems.
    shuffled = available[:]
    random.shuffle(shuffled)
    for system in shuffled:
        if len(picks) >= count:
            break
        if counts.get(system["id"], 0) or not can_pick(system):
            continue
        sid = system["id"]
        rom = random.choice(catalogs[sid])
        add_pick(system, rom)

    # Second pass: fill remaining slots, respecting all caps/budgets.
    guard = 0
    while len(picks) < count and guard < 1000:
        guard += 1

        eligible = [system for system in available if can_pick(system)]
        if not eligible:
            break

        system = random.choice(eligible)
        sid = system["id"]

        already = {str(r) for s, r in picks if s["id"] == sid}
        candidates = [r for r in catalogs[sid] if str(r) not in already]
        rom = random.choice(candidates or catalogs[sid])
        add_pick(system, rom)

    if group_usage:
        usage_text = ", ".join(
            f"{group}={used}/{_resource_group_limit(cfg, group)}"
            for group, used in sorted(group_usage.items())
        )
        print(
            f"[resource-group] selected usage: {usage_text}",
            flush=True,
        )

    if len(picks) < count:
        print(f"[selector] only {len(picks)} slot(s) could be filled (requested {count})")

    return picks


def initial_retry_candidates(
    initial_system, initial_rom, systems, catalogs, failed_roms, favorite_retries
):
    candidates = [(initial_system, initial_rom)]
    if favorite_retries:
        alternatives = [
            pair
            for pair in favorite_retries
            if (pair[0]["id"], str(pair[1])) != (initial_system["id"], str(initial_rom))
            and str(pair[1]) not in failed_roms
        ]
        random.shuffle(alternatives)
        candidates.extend(alternatives)

    enabled_supported = [
        s
        for s in systems
        if bool(s.get("enabled", True))
        and str(s.get("render_backend", "software")).lower() in ("software", "opengl", "glcore")
        and s.get("id") in catalogs
        and catalogs[s["id"]]
    ]
    return candidates, enabled_supported


def normal_retry_candidate(
    preferred_system,
    enabled_supported,
    catalogs,
    failed_roms,
    cycle_group_usage,
    cfg,
    other_picks=None,
):
    if not enabled_supported:
        raise RuntimeError("No supported systems available for retry.")

    # Prefer replacing a failed title with another title from the same
    # system. This preserves the selector's max_concurrent balance.
    system = preferred_system
    sid = system["id"]
    pool = [r for r in catalogs.get(sid, []) if str(r) not in failed_roms]

    # Only fall back to another system if the preferred system has no
    # usable candidates left.
    if not pool:
        fallback_systems = [
            s
            for s in enabled_supported
            if any(str(r) not in failed_roms for r in catalogs.get(s["id"], []))
            and _resource_group_can_add(
                s,
                cycle_group_usage or {},
                cfg,
                replacing_system=preferred_system,
            )
            and (
                other_picks is None
                or sum(other["id"] == s["id"] for other, _ in other_picks)
                < int(s.get("max_concurrent", len(other_picks) + 1))
            )
        ]
        if not fallback_systems:
            return None
        system = random.choice(fallback_systems)
        sid = system["id"]
        pool = [r for r in catalogs[sid] if str(r) not in failed_roms]

    rom = random.choice(pool)
    return system, rom


class RetryCandidates:
    """Keep the ordered startup candidates and one-time favorite fallback state."""

    def __init__(
        self,
        initial_system: dict,
        initial_rom: Path,
        systems: list[dict],
        catalogs: dict[str, list[Path]],
        failed_roms: set[str],
        favorite_retries: list[tuple[dict, Path]] | None,
    ) -> None:
        self._candidates, self._enabled_supported = initial_retry_candidates(
            initial_system, initial_rom, systems, catalogs, failed_roms, favorite_retries
        )
        self._preferred_system = initial_system
        self._catalogs = catalogs
        self._failed_roms = failed_roms
        self._favorite_fallback_pending = favorite_retries is not None

    def next_candidate(
        self,
        cycle_group_usage: dict | None,
        cfg: dict,
        other_picks: list[tuple[dict, Path]] | None = None,
    ) -> tuple[dict, Path] | None:
        if self._candidates:
            return self._candidates.pop(0)
        if self._favorite_fallback_pending:
            print(
                "[favorites] favorite startup candidates exhausted; trying normal ROMs",
                flush=True,
            )
            self._favorite_fallback_pending = False
        return normal_retry_candidate(
            self._preferred_system,
            self._enabled_supported,
            self._catalogs,
            self._failed_roms,
            cycle_group_usage,
            cfg,
            other_picks,
        )


def plan_cycle_picks(
    favorites_path: Path,
    systems: list[dict],
    catalogs: dict[str, list[Path]],
    favorite_catalogs: dict[str, list[Path]],
    failed_roms: set[str],
    cfg: dict,
    slot_count: int,
    choose: Callable[..., list[tuple[dict, Path]]],
    resource_usage: Callable[[list[tuple[dict, Path]]], dict],
) -> tuple[list[tuple[dict, Path]], list[tuple[dict, Path]], dict]:
    """Select a fresh cycle, keeping the favorite catalog and actual usage distinct."""
    import startup_timing as startup

    from favorites import load_cycle_favorites

    favorites = startup.measure(
        "favorites_match",
        load_cycle_favorites,
        favorites_path,
        systems,
        favorite_catalogs,
        failed_roms,
    )
    picks = choose(systems, catalogs, cfg, slot_count, favorites=favorites)

    print("[selector] selected:")
    for i, (system, rom) in enumerate(picks, 1):
        print(f"  slot {i}: [{system['name']}] {rom.name}")

    cycle_group_usage = resource_usage(picks)

    return favorites, picks, cycle_group_usage


def record_retry_success(
    initial_system: dict,
    system: dict,
    rom: Path,
    favorite_retries: list[tuple[dict, Path]] | None,
    cycle_group_usage: dict | None,
    cycle_picks: list[tuple[dict, Path]] | None,
    slot_index: int,
) -> None:
    """Commit the actual successful startup to existing cycle reservations."""
    if favorite_retries is not None and cycle_group_usage is not None:
        from favorites import record_favorite_startup

        record_favorite_startup(initial_system, system, rom, favorite_retries, cycle_group_usage)
    elif cycle_group_usage is not None:
        from resource_policy import replace_cycle_usage

        replace_cycle_usage(initial_system, system, cycle_group_usage)
    if cycle_picks is not None:
        cycle_picks[slot_index] = (system, rom)


def select_slot(
    index,
    systems,
    catalogs,
    cfg,
    occupied,
    favorites,
    banned,
    suspended,
    rng=random,
    normal_occupied=None,
    favorite_catalogs=None,
    favorite_skip=None,
):
    """Reservations include loading slots. The replacing slot is already stopped."""
    counts, usage = independent_usage(occupied)

    def allowed(system):
        if not system.get("enabled", True) or system.get("name", system["id"]) in suspended:
            return False
        if str(system.get("render_backend", "software")).lower() not in (
            "software",
            "opengl",
            "glcore",
        ):
            return False
        return independent_can_add(system, counts, usage, cfg)

    def fits(system, picks):
        return independent_fits(system, picks, cfg)

    if favorite_catalogs is None:
        favorite_catalogs = catalogs
    viable_favorites = [
        (s, r)
        for s, r in favorites
        if s.get("enabled", True)
        and s.get("name", s["id"]) not in suspended
        and str(s.get("render_backend", "software")).lower() in ("software", "opengl", "glcore")
        and r in favorite_catalogs.get(s["id"], [])
        and (s["id"], str(r)) not in banned
        and fits(s, [])
    ]
    pools = {}
    eligible = []
    for system in systems:
        if allowed(system) and (
            index == 0
            or normal_occupied is None
            or all(
                fits(favorite, list(normal_occupied) + [(system, None)])
                for favorite, _ in viable_favorites
            )
        ):
            pool = [
                r for r in catalogs.get(system["id"], []) if (system["id"], str(r)) not in banned
            ]
            if pool:
                eligible.append(system)
                pools[system["id"]] = pool
    if index == 0:
        candidates = [(s, r) for s, r in viable_favorites if allowed(s)]
        if candidates:
            # Manual favorite replacement prefers another eligible title;
            # this preference never bypasses resource limits or quarantine.
            alternatives = [(s, r) for s, r in candidates if (s["id"], str(r)) != favorite_skip]
            return rng.choice(alternatives or candidates)
        if viable_favorites:
            # Changed favorites may need existing ordinary tiles to drain first.
            return None
    if not eligible:
        return None
    # Spread systems when capacity permits; don't duplicate a running ROM unless unavoidable.
    system = rng.choice([s for s in eligible if not counts.get(s["id"])] or eligible)
    used = {(s["id"], str(r)) for s, r in occupied}
    pool = pools[system["id"]]
    unique = [r for r in pool if (system["id"], str(r)) not in used]
    return system, rng.choice(unique or pool)
