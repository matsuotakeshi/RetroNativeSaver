"""Verify release archives contain only approved package files and matching source."""

import hashlib
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from tools.package_release import package_release, SAVER_FILES, WALLPAPER_FILES


class PackageReleaseTests(unittest.TestCase):
    def test_release_layouts_and_checksums(self):
        version = "v0.2.0"
        with TemporaryDirectory() as folder:
            root = Path(folder)
            repo = root / "repo"
            repo.mkdir()
            (repo / "app_version.py").write_text(f'APP_VERSION = "{version}"\n', encoding="utf-8")
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            subprocess.run(["git", "add", "app_version.py"], cwd=repo, check=True)
            subprocess.run(
                [
                    "git",
                    "-c",
                    "user.name=Test",
                    "-c",
                    "user.email=test@example.invalid",
                    "commit",
                    "-qm",
                    "source",
                ],
                cwd=repo,
                check=True,
            )
            commit = subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=repo, text=True
            ).strip()
            (repo / "private-config.json").touch()
            for product, expected, package_name in (
                ("RetroNativeSaver", SAVER_FILES, "RetroNativeSaver-update"),
                ("RetroNativeWallpaper", WALLPAPER_FILES, "RetroNativeWallpaper"),
            ):
                with self.subTest(product=product):
                    package = repo / "dist" / package_name
                    package.mkdir(parents=True)
                    for name in expected - {"_internal"}:
                        (package / name).write_bytes(b"test")
                    (package / "_internal").mkdir()
                    (package / "_internal" / "runtime.dll").write_bytes(b"test")
                    output = root / product
                    assets = package_release(repo, product, version, commit, output)
                    hashes = assets[-1].read_text(encoding="ascii").splitlines()
                    self.assertEqual(
                        hashes,
                        [
                            f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}"
                            for path in assets[:-1]
                        ],
                    )
                    with ZipFile(assets[-2]) as binary:
                        self.assertEqual(
                            {name.split("/")[0] for name in binary.namelist()},
                            expected | ({"source.zip"} if product.endswith("Wallpaper") else set()),
                        )
                        if product.endswith("Wallpaper"):
                            from io import BytesIO

                            with ZipFile(BytesIO(binary.read("source.zip"))) as source:
                                self.assertEqual(source.namelist(), ["app_version.py"])
                        else:
                            with ZipFile(assets[0]) as source:
                                self.assertEqual(source.namelist(), ["app_version.py"])
                    (package / "config.json").touch()
                    with self.assertRaisesRegex(ValueError, "Unexpected distribution entries"):
                        package_release(repo, product, version, commit, root / "unexpected")
