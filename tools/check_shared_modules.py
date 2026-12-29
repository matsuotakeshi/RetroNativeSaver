"""Check two local checkout trees for unintended shared Python module drift."""

import argparse
from collections.abc import Set
from pathlib import Path


SHARED = frozenset(
    {
        "catalog_paths.py",
        "computer_disks.py",
        "config_snapshot.py",
        "core_callbacks.py",
        "core_interfaces.py",
        "core_lifecycle.py",
        "core_options.py",
        "core_video.py",
        "cycle_cleanup.py",
        "cycle_render.py",
        "desktop_launch.py",
        "diagnostic_io.py",
        "display_lifecycle.py",
        "favorite_input.py",
        "favorite_input_editor.py",
        "file_transaction.py",
        "fixed_rom_catalog.py",
        "fm7_disks.py",
        "frame_format.py",
        "gdi_safety.py",
        "gdi_surface.py",
        "gdi_window.py",
        "independent_slots.py",
        "initialize_config.py",
        "launch_options.py",
        "libretro_abi.py",
        "libretro_core.py",
        "log_output.py",
        "memory_cards.py",
        "native_saver.py",
        "neocd_start.py",
        "neocd_start_editor.py",
        "normal_cycles.py",
        "overlay_scroll.py",
        "pc88_disks.py",
        "presentation_restart.py",
        "process_cleanup.py",
        "resource_policy.py",
        "retroarch_launch.py",
        "rom_catalog.py",
        "rom_list_editor.py",
        "rom_list_policy.py",
        "rom_state_store.py",
        "runtime_catalogs.py",
        "runtime_policy.py",
        "saver_actions.py",
        "saver_controls.py",
        "scheduler_observation.py",
        "screen_layout.py",
        "settings_field.py",
        "single_system_mode.py",
        "slot_selection.py",
        "slot_startup.py",
        "startup_input.py",
        "startup_preparation.py",
        "startup_timing.py",
        "supervisor_guard.py",
        "supervisor_safety.py",
        "supervisor_watchdog.py",
        "supervisor_worker.py",
        "system_config.py",
        "system_settings.py",
        "tile_layout.py",
        "title_metadata.py",
        "ui_text.py",
        "wgl_bindings.py",
        "wgl_context.py",
        "wgl_framebuffer.py",
        "wgl_readback.py",
        "wgl_safety.py",
        "win32_abi.py",
        "win32_bindings.py",
        "win32_runtime.py",
        "wonderswan_rotation.py",
        "worker_job.py",
        "worker_workspace.py",
    }
)

PRODUCT_SPECIFIC = frozenset(
    {
        "app_version.py",
        "favorite_titles.py",
        "favorites.py",
        "favorites_editor.py",
        "product_field_policy.py",
        "product_runtime.py",
        "product_settings.py",
        "product_ui_text.py",
        "settings_dialog.py",
        "settings_store.py",
        "system_settings_editor.py",
        "tile_worker.py",
    }
)

SAVER_ONLY = frozenset()

WALLPAPER_ONLY = frozenset(
    {
        "native_wallpaper.py",
        "wallpaper_config.py",
        "wallpaper_layout.py",
        "wallpaper_lists.py",
        "wallpaper_pause.py",
        "wallpaper_selection.py",
        "wallpaper_settings.py",
        "wallpaper_startup.py",
        "wallpaper_tray.py",
        "wallpaper_visibility.py",
    }
)


def runtime_modules(root: Path) -> set[str]:
    return {
        path.name
        for path in root.glob("*.py")
        if path.is_file() and not path.name.startswith("test_")
    }


def compare(
    saver: Path,
    wallpaper: Path,
    *,
    shared: Set[str] = SHARED,
    product_specific: Set[str] = PRODUCT_SPECIFIC,
    saver_only: Set[str] = SAVER_ONLY,
    wallpaper_only: Set[str] = WALLPAPER_ONLY,
) -> list[str]:
    """Return deterministic diagnostics; product-specific bytes need not match."""
    issues = []
    expected_common = shared | product_specific
    for name, root, expected in (
        ("Saver", saver, expected_common | saver_only),
        ("Wallpaper", wallpaper, expected_common | wallpaper_only),
    ):
        if not root.is_dir():
            issues.append(f"{name}: checkout directory not found: {root}")
            continue
        actual = runtime_modules(root)
        issues.extend(f"{name}: missing {path}" for path in sorted(expected - actual))
        issues.extend(f"{name}: unclassified {path}" for path in sorted(actual - expected))
    for path in sorted(shared):
        a, b = saver / path, wallpaper / path
        if a.is_file() and b.is_file() and a.read_bytes() != b.read_bytes():
            issues.append(f"Shared module differs: {path}")
    return issues


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("saver", type=Path, help="RetroNativeSaver checkout root")
    parser.add_argument("wallpaper", type=Path, help="RetroNativeWallpaper checkout root")
    args = parser.parse_args(argv)
    issues = compare(args.saver, args.wallpaper)
    for issue in issues:
        print(issue)
    if issues:
        print(f"Shared module check failed: {len(issues)} issue(s).")
        return 1
    print(f"Shared module check passed: {len(SHARED)} byte-identical modules.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
