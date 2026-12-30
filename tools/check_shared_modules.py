"""Check two local checkout trees for unintended shared Python module drift."""

import argparse
from collections.abc import Mapping, Set
from hashlib import sha256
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

# SaverCorner hotkey investigation: preserve only the exact reviewed versions.
# A change on either side must be reviewed again, not silently excluded.
REVIEWED_DIFFERENCES = {
    # Saver reserved-key diagnostics.
    "diagnostic_io.py": (
        "1bdfb51b9bd4b628d3e0eea4017a1f59074c8516d1754cb93a70975b5c2f65af",
        "0c930f5e75ef44d012866e04b7d662c80bce8b64d1e018d96df5872005aaf8a4",
    ),
    # Saver scheduler and live-layout diagnostics.
    "independent_slots.py": (
        "bbfd309b843bf32466099cb1e6f84366fc5616d7a57cc9c1d8d56486f62522cb",
        "e7096236603439164fc79421350af568cbe1e606f4da4fa69811ccb293faffec",
    ),
    # Saver worker and backdrop foreground activation.
    "native_saver.py": (
        "f2a1fa90ccce72265758a0e24778bdae4a2a137a3f9199c423d8d1baa4f8feb3",
        "f0bd1e4a0e6b26980496f056295812fdc5bec4edf7ae0038f0a87ad12b1ba6bf",
    ),
    # Saver key routing diagnostics and focus request.
    "saver_controls.py": (
        "d08a37b47444b115021b33cae387f268a955eec9ba3a22f10837c03eabe3e9c5",
        "48bfabfb809193bfe250deaa0142ddfdc896742cd28a6f51777075a4f0c15be6",
    ),
    # Saver row-key and layout diagnostics.
    "tile_layout.py": (
        "de24a1fc65322b3fe2be5aa5b83d8a23bf0165b477ed8ce73256e465c26a0d45",
        "9793ad0bb839fca0c97fd3103533353eb30409d0747afeae0700dc4d43edc670",
    ),
    # Saver GetForegroundWindow ABI declaration.
    "win32_bindings.py": (
        "64941f6eaec68c81d3b27a67cabc8f650af51ae2f4184c41b25f7e0377929b12",
        "2ac3041b8e9077b9f0e53c3f27125807053fe718ce53512067b5887d8562208a",
    ),
}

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
    reviewed: Mapping[str, tuple[str, str]] = REVIEWED_DIFFERENCES,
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
        if a.is_file() and b.is_file():
            left, right = a.read_bytes(), b.read_bytes()
            if left == right:
                continue
            hashes = (sha256(left).hexdigest(), sha256(right).hexdigest())
            if reviewed.get(path) != hashes:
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
    identical = sum(
        (args.saver / path).read_bytes() == (args.wallpaper / path).read_bytes() for path in SHARED
    )
    print(
        f"Shared module check passed: {identical} byte-identical modules, "
        f"{len(SHARED) - identical} reviewed differences."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
