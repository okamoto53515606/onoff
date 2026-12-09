"""Build onoff.exe and the portable zip.

Usage: uv run python build.py
"""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

import PyInstaller.__main__

from onoff import __version__


def build() -> None:
    dist_dir = Path("dist")
    build_dir = Path("build")

    if dist_dir.exists():
        shutil.rmtree(dist_dir)
    if build_dir.exists():
        shutil.rmtree(build_dir)

    PyInstaller.__main__.run(
        [
            "src/onoff/__main__.py",
            "--name=onoff",
            "--paths=src",
            "--noconsole",
            "--icon=resources/onoff.ico",
            "--add-data=resources;resources",
            "--noconfirm",
            "--clean",
        ]
    )

    out = dist_dir / "onoff"

    shutil.copy2("LICENSE", out / "LICENSE")
    (out / "onoff_data").mkdir(exist_ok=True)
    (out / "logs").mkdir(exist_ok=True)

    zip_name = f"onoff-{__version__}.zip"
    zip_path = dist_dir / zip_name
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for file in out.rglob("*"):
            if file.is_dir():
                continue
            zf.write(file, f"onoff/{file.relative_to(out)}")

    size_mb = zip_path.stat().st_size / (1024 * 1024)
    print()
    print("=" * 50)
    print(f"Build complete (v{__version__})")
    print(f"Output : {out}")
    print(f"Zip    : {zip_path} ({size_mb:.1f} MB)")
    print()
    print("Publish:")
    print(f'  gh release create v{__version__} "{zip_path}" --title "v{__version__}"')
    print("=" * 50)


if __name__ == "__main__":
    build()
