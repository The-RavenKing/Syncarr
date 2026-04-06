#!/usr/bin/env python3
from __future__ import annotations

from datetime import datetime, UTC
from pathlib import Path
import os
import shutil
import subprocess
import tarfile
import zipfile


BASE_DIR = Path(__file__).resolve().parent.parent
RELEASE_DIR = BASE_DIR / "release"
EXCLUDE_NAMES = {
    ".git",
    ".github",
    "__pycache__",
    ".pytest_cache",
    "venv",
    "build",
    "dist",
    "release",
    "logs",
}
EXCLUDE_SUFFIXES = {".pyc", ".pyo", ".log"}
INCLUDE_PATHS = [
    ".gitignore",
    "README.md",
    "gui_config.json.example",
    "requirements_gui.txt",
    "requirements_dev.txt",
    "web_app.py",
    "scheduler.py",
    "run_background.sh",
    "setup.ps1",
    "install_service.ps1",
    "service_manager.ps1",
    "uninstall_service.ps1",
    "update_syncarr.ps1",
    "Syncarr-Linux.spec",
    "routers",
    "static",
    "syncarr_source",
    "tools",
    "utils",
]


def git_revision() -> str:
    result = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"],
        cwd=BASE_DIR,
        capture_output=True,
        text=True,
        check=False,
    )
    return result.stdout.strip() if result.returncode == 0 else "unknown"


def release_version() -> str:
    return datetime.now(UTC).strftime("%Y%m%d")


def should_include(path: Path) -> bool:
    parts = set(path.parts)
    if parts & EXCLUDE_NAMES:
        return False
    if path.name in EXCLUDE_NAMES:
        return False
    if path.suffix in EXCLUDE_SUFFIXES:
        return False
    return True


def collect_files() -> list[Path]:
    files: list[Path] = []
    for relative in INCLUDE_PATHS:
        source = BASE_DIR / relative
        if source.is_dir():
            for file_path in source.rglob("*"):
                if file_path.is_file() and should_include(file_path.relative_to(BASE_DIR)):
                    files.append(file_path)
        elif source.is_file() and should_include(source.relative_to(BASE_DIR)):
            files.append(source)
    return sorted(set(files))


def stage_release(release_name: str) -> Path:
    staging_dir = RELEASE_DIR / release_name
    if staging_dir.exists():
        shutil.rmtree(staging_dir)
    staging_dir.mkdir(parents=True)

    for source in collect_files():
        relative = source.relative_to(BASE_DIR)
        destination = staging_dir / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)

    metadata = {
        "name": release_name,
        "built_at_utc": datetime.now(UTC).isoformat(),
        "git_revision": git_revision(),
    }
    (staging_dir / "release.json").write_text(
        __import__("json").dumps(metadata, indent=2),
        encoding="utf-8",
    )
    return staging_dir


def build_tarball(staging_dir: Path, archive_path: Path) -> None:
    with tarfile.open(archive_path, "w:gz") as archive:
        archive.add(staging_dir, arcname=staging_dir.name)


def build_zip(staging_dir: Path, archive_path: Path) -> None:
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for file_path in staging_dir.rglob("*"):
            if file_path.is_file():
                archive.write(file_path, file_path.relative_to(staging_dir.parent))


def main() -> int:
    RELEASE_DIR.mkdir(exist_ok=True)
    version = release_version()
    revision = git_revision()

    linux_name = f"Syncarr-linux-{version}-{revision}"
    windows_name = f"Syncarr-windows-{version}-{revision}"

    linux_stage = stage_release(linux_name)
    windows_stage = stage_release(windows_name)

    linux_archive = RELEASE_DIR / f"{linux_name}.tar.gz"
    windows_archive = RELEASE_DIR / f"{windows_name}.zip"

    build_tarball(linux_stage, linux_archive)
    build_zip(windows_stage, windows_archive)

    print(linux_archive)
    print(windows_archive)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
