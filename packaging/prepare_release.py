"""Build and collect the files for a manual Windows release."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from build import APP_NAME
from nanqi import __version__

SOURCE_FILES = (
    ".gitignore", "README.md", "RELEASE_NOTES.md", "V2_RELEASE_NOTES.md",
    "build.py", "main.py", "requirements-dev.txt", "requirements-lock.txt", "requirements.txt",
    "一键发版.bat", "一键运行.bat", "打包.bat", "调试运行.bat",
)
SOURCE_TYPES = {
    "assets": {".css", ".html", ".ico", ".js", ".json", ".md", ".png", ".sqlite3"},
    "docs": {".md"},
    "nanqi": {".py"},
    "packaging": {".py"},
    "tests": {".cjs", ".json", ".py"},
}


def write_source_archive(target: Path) -> None:
    with ZipFile(target, "w", compression=ZIP_DEFLATED) as archive:
        for filename in SOURCE_FILES:
            archive.write(ROOT / filename, f"{ROOT.name}/{filename}")
        for directory, suffixes in SOURCE_TYPES.items():
            source = ROOT / directory
            for path in sorted(source.rglob("*")):
                if (
                    path.suffix in suffixes
                    and path.is_file()
                    and path.resolve().is_relative_to(source)
                    and ".work-cdp" not in path.relative_to(source).parts
                ):
                    archive.write(path, Path(ROOT.name) / path.relative_to(ROOT))


def write_checksums(target: Path, files: tuple[Path, ...]) -> None:
    lines = []
    for path in files:
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        lines.append(f"{digest}  {path.name}\n")
    target.write_text("".join(lines), encoding="ascii", newline="\n")


def prepare_release(releases: Path, expected_version: str) -> Path:
    if __version__ != expected_version:
        raise ValueError(f"源码版本为 {__version__}，本次发版需要 {expected_version}。")

    releases.mkdir(parents=True, exist_ok=True)
    tag = f"v{expected_version}"
    stem = f"{APP_NAME}-{tag}"
    with TemporaryDirectory(prefix=".nanqi-release-", dir=releases, ignore_cleanup_errors=True) as temp:
        stage = Path(temp)
        build_output = stage / "build-output"
        subprocess.run(
            [sys.executable, str(ROOT / "build.py")],
            cwd=ROOT,
            env={**os.environ, "NANQI_DIST_DIR": str(build_output)},
            check=True,
        )
        artifacts = stage / "artifacts"
        artifacts.mkdir()
        folder_zip = Path(shutil.make_archive(
            str(artifacts / f"{stem}-windows-x64"), "zip",
            root_dir=build_output, base_dir=APP_NAME,
        ))
        single_file = artifacts / f"{APP_NAME}.exe"
        (build_output / single_file.name).replace(single_file)
        source_zip = artifacts / f"{stem}-source.zip"
        write_source_archive(source_zip)
        write_checksums(artifacts / "SHA256SUMS.txt", (folder_zip, single_file, source_zip))

        output = releases / tag
        run_number = 2
        while output.exists():
            output = releases / f"{tag}-{run_number}"
            run_number += 1
        artifacts.rename(output)

    return output


if __name__ == "__main__":
    try:
        release = prepare_release(ROOT / "dist" / "releases", sys.argv[1])
    except (OSError, subprocess.CalledProcessError, ValueError) as error:
        raise SystemExit(f"生成发布文件失败。{error}") from None
    print(f"\n发布文件已生成。目录为 {release}")
    for file in sorted(release.iterdir()):
        print(f"  {file.name}")
