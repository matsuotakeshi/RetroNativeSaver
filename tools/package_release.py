"""Create versioned release ZIPs from a tested Windows package and tracked source."""

import argparse
import hashlib
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile


SAVER_FILES = frozenset({"RetroNativeSaver.exe", "RetroNativeSaver.scr", "_internal"})
WALLPAPER_FILES = frozenset(
    {
        "RetroNativeWallpaper.exe",
        "RetroNativeWallpaperSettings.exe",
        "_internal",
        "README.md",
        "README.ja.md",
        "LICENSE",
        "COPYRIGHT",
        "THIRD_PARTY_NOTICES.md",
    }
)


def _zip_package(root: Path, target: Path, source: Path | None = None) -> None:
    with ZipFile(target, "w", compression=ZIP_DEFLATED) as archive:
        for path in sorted(root.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(root).as_posix())
        if source is not None:
            archive.write(source, "source.zip")
    with ZipFile(target) as archive:
        if archive.testzip() is not None:
            raise ValueError(f"Corrupt ZIP: {target}")


def package_release(
    repo: Path, product: str, version: str, commit: str, output: Path
) -> list[Path]:
    """Use only the expected distribution root and the named Git commit."""
    if not re.fullmatch(r"v[0-9]+\.[0-9]+(?:\.[0-9]+)?", version):
        raise ValueError("Expected a stable release version")
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Expected a full Git commit SHA")
    if product == "RetroNativeSaver":
        package = repo / "dist" / "RetroNativeSaver-update"
        expected = SAVER_FILES
    elif product == "RetroNativeWallpaper":
        package = repo / "dist" / product
        expected = WALLPAPER_FILES
    else:
        raise ValueError(f"Unknown product: {product}")
    if {path.name for path in package.iterdir()} != expected:
        raise ValueError(f"Unexpected distribution entries: {package}")
    if not (package / "_internal").is_dir():
        raise ValueError("Missing _internal runtime")
    for name in expected - {"_internal"}:
        if not (package / name).is_file():
            raise ValueError(f"Missing package file: {name}")
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)

    with TemporaryDirectory() as folder:
        source = Path(folder) / "source.zip"
        subprocess.run(
            ["git", "archive", "--format=zip", f"--output={source}", commit],
            cwd=repo,
            check=True,
        )
        with ZipFile(source) as archive:
            if archive.testzip() is not None:
                raise ValueError("Corrupt source archive")
            version_file = archive.read("app_version.py").decode("utf-8")
            if f'APP_VERSION = "{version}"' not in version_file:
                raise ValueError("Source version mismatch")
        if product == "RetroNativeSaver":
            source_target = output / f"{product}-{version}-source.zip"
            source_target.write_bytes(source.read_bytes())
            binary = output / f"{product}-{version}-update-windows-x64.zip"
            _zip_package(package, binary)
            assets = [source_target, binary]
        else:
            binary = output / f"{product}-{version}-win64.zip"
            _zip_package(package, binary, source)
            assets = [binary]
    checksums = output / "SHA256SUMS.txt"
    checksums.write_text(
        "".join(
            f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n" for path in assets
        ),
        encoding="ascii",
        newline="\n",
    )
    return [*assets, checksums]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("product", choices=("RetroNativeSaver", "RetroNativeWallpaper"))
    parser.add_argument("version")
    parser.add_argument("commit")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    for path in package_release(Path.cwd(), args.product, args.version, args.commit, args.output):
        print(f"{path.name}: {path.stat().st_size} bytes")


if __name__ == "__main__":
    main()
