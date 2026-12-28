"""Favorite configuration and catalog matching; no emulator or Win32 imports."""

from ui_text import tr as _tr
import json
import os
from pathlib import Path
import tempfile
from resource_policy import _resource_group_usage_from_picks, _resource_group_can_add


def validate_favorites(data):
    if not isinstance(data, dict) or not isinstance(data.get("enabled", True), bool):
        raise ValueError(_tr("お気に入り設定の形式が正しくありません。"))
    items = data.get("items", [])
    if not isinstance(items, list):
        raise ValueError(_tr("items は一覧で指定してください。"))
    clean = []
    seen = set()
    for item in items:
        if not isinstance(item, dict) or not all(
            isinstance(item.get(k), str) and item[k].strip() for k in ("system", "rom")
        ):
            raise ValueError(_tr("各項目には機種IDとROMファイルが必要です。"))
        entry = {k: item[k].strip() for k in ("system", "rom")}
        if "startup_input" in item:
            from favorite_input import validate_input

            entry["startup_input"] = validate_input(item["startup_input"])
        key = (entry["system"].casefold(), entry["rom"].replace("\\", "/").casefold())
        if key not in seen:
            seen.add(key)
            clean.append(entry)
    return {"enabled": data.get("enabled", True), "items": clean}


def load_favorites(path):
    path = Path(path)
    if not path.exists():
        return {"enabled": True, "items": []}
    return validate_favorites(json.loads(path.read_text(encoding="utf-8-sig")))


_ANY_REVISION = object()


def load_favorites_snapshot(path):
    path = Path(path)
    raw = path.read_bytes() if path.exists() else None
    return validate_favorites(json.loads(raw.decode("utf-8-sig")) if raw is not None else {}), raw


def save_favorites(path, data, expected=_ANY_REVISION):
    from file_transaction import file_locks

    with file_locks(path):
        path = Path(path)
        data = validate_favorites(data)
        original = path.read_bytes() if path.exists() else None
        if expected is not _ANY_REVISION and original != expected:
            raise RuntimeError(
                _tr("設定ファイルが別の操作で変更されています。画面を閉じて開き直してください。")
            )
        path.parent.mkdir(parents=True, exist_ok=True)
        # Replace only after a complete write; leave the existing file on failure.
        temp_name = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=path.parent,
                prefix=path.name + ".",
                suffix=".tmp",
                delete=False,
            ) as f:
                temp_name = f.name
                json.dump(data, f, ensure_ascii=False, indent=2)
                f.write("\n")
                f.flush()
                os.fsync(f.fileno())
            payload = Path(temp_name).read_bytes()
            if (path.read_bytes() if path.exists() else None) != original:
                raise RuntimeError(
                    _tr("保存中に設定ファイルが変更されました。画面を開き直してください。")
                )
            from file_transaction import replace_checked

            replace_checked(temp_name, path, original)
            return payload
        finally:
            if temp_name and Path(temp_name).exists():
                Path(temp_name).unlink()


def favorite_candidates(systems, catalogs, data, log=print):
    """Match only the supplied catalog, including its session/content safety filters."""
    if not data.get("enabled", True):
        return []
    by_id = {str(s["id"]).casefold(): s for s in systems}
    result, seen = [], set()
    canonical_catalogs = {}
    lexical_catalogs = {}
    from catalog_paths import CatalogPaths

    canonical = CatalogPaths().canonical

    for item in data.get("items", []):
        system = by_id.get(item["system"].casefold())
        if system is None:
            log(f"[favorites] unavailable system: {item['system']}")
            continue
        wanted = item["rom"].replace("\\", "/").casefold()
        # A bare basename must identify exactly one ROM in this system.
        sid = system["id"]
        if sid not in lexical_catalogs:
            names, paths = {}, {}
            for p in catalogs.get(sid, []):
                names.setdefault(p.name.casefold(), []).append(p)
                paths.setdefault(str(p).replace("\\", "/").casefold(), []).append(p)
            lexical_catalogs[sid] = names, paths
        names, paths = lexical_catalogs[sid]
        matches = (names if "/" not in wanted else paths).get(wanted, [])
        if not matches and "/" in wanted:
            sid = system["id"]
            if sid not in canonical_catalogs:
                index = {}
                saved_paths = getattr(catalogs, "canonical_paths", {})
                for rom in catalogs.get(sid, []):
                    key = saved_paths.get(str(rom))
                    if key is None:
                        key = canonical(rom)
                    index.setdefault(key, []).append(rom)
                canonical_catalogs[sid] = index
            matches = canonical_catalogs[sid].get(canonical(item["rom"]), [])
        if len(matches) != 1:
            log(
                f"[favorites] unavailable or ambiguous (missing/filtered): [{system['id']}] {item['rom']}"
            )
            continue
        rom = matches[0]
        key = (system["id"], str(rom).casefold())
        if key not in seen:
            seen.add(key)
            if "startup_input" in item:
                from favorite_input import validate_input

                system = dict(system, _favorite_startup_input=validate_input(item["startup_input"]))
            result.append((system, rom))
    return result


def show_favorites_editor(app_dir, systems_dir, favorites_path):
    from favorites_editor import show_favorites_editor as show

    return show(app_dir, systems_dir, favorites_path)


def load_cycle_favorites(favorites_path, systems, catalogs, failed_roms):
    try:
        favorite_settings = load_favorites(favorites_path)
        eligible_systems = [
            x
            for x in systems
            if x.get("enabled", True)
            and str(x.get("render_backend", "software")).lower() in ("software", "opengl", "glcore")
        ]
        favorites = [
            pair
            for pair in favorite_candidates(eligible_systems, catalogs, favorite_settings)
            if str(pair[1]) not in failed_roms
        ]
        if favorite_settings.get("enabled", True) and favorite_settings["items"] and not favorites:
            print("[favorites] no available favorites; using normal selection", flush=True)
    except (OSError, ValueError) as exc:
        favorites = []
        print(f"[favorites] configuration error; using normal selection: {exc}", flush=True)
    return favorites


def refresh_scheduler_favorites(favorites_path, favorite_stamp, favorites, systems, catalogs):
    """Reload only when the file stamp changes; keep unchanged match identity."""
    import startup_timing as startup

    try:
        stat = Path(favorites_path).stat()
        stamp = (stat.st_mtime_ns, stat.st_size)
    except FileNotFoundError:
        stamp = None
    if stamp != favorite_stamp:
        favorite_stamp = stamp
        try:
            favorites = startup.measure(
                "favorites_match",
                favorite_candidates,
                systems,
                catalogs,
                load_favorites(favorites_path),
            )
            startup.point("favorites_matched", count=len(favorites))
        except (ValueError, OSError) as exc:
            favorites = []
            print(f"[favorites] configuration error: {exc}", flush=True)

    return favorite_stamp, favorites


def cycle_favorite_retries(i, system, rom, favorites, picks, slot_count, cfg):
    favorite_retries = None
    if i == 0 and any(x["id"] == system["id"] and r == rom for x, r in favorites):
        other_picks = picks[1:]
        other_usage = _resource_group_usage_from_picks(other_picks)
        favorite_retries = [
            (x, r)
            for x, r in favorites
            if sum(1 for other, _ in other_picks if other["id"] == x["id"])
            < int(x.get("max_concurrent", slot_count))
            and _resource_group_can_add(x, other_usage, cfg)
            and (
                (x["id"] == system["id"] and r == rom)
                or not any(
                    other["id"] == x["id"] and other_rom == r for other, other_rom in other_picks
                )
            )
        ]
    return favorite_retries


def record_favorite_startup(initial_system, system, rom, favorite_retries, cycle_group_usage):
    from resource_policy import replace_cycle_usage

    replace_cycle_usage(initial_system, system, cycle_group_usage)
    favorite_keys = {(x["id"], str(r)) for x, r in favorite_retries}
    status = "READY" if (system["id"], str(rom)) in favorite_keys else "normal fallback"
    print(f"[favorites] {status}: [{system['id']}] {rom.name}", flush=True)
