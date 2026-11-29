#!/usr/bin/env python3
"""Standalone consumer launcher. Its only dependencies are in the standard library."""

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath
from zipfile import ZIP_STORED, BadZipFile, ZipFile

REPOSITORY = "github.com/qiuethan/repository-quality"
ASSET = "repository-quality.zip"


def content_digest(files):
    entries = [
        (name, hashlib.sha256(files[name]).hexdigest()) for name in sorted(files)
    ]
    return hashlib.sha256(
        json.dumps(entries, separators=(",", ":")).encode()
    ).hexdigest()


def runtime_store():
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    if not data.is_absolute():
        data = Path.home() / ".local/share"
    return data / "repository-quality/runners"


def validate_tag(tag):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", tag):
        raise ValueError("expected a release tag such as v0.1.0 in .quality-release")
    return tag


def fetch_release(tag, pin):
    with tempfile.TemporaryDirectory(prefix="repository-quality-") as tmp:
        root = Path(tmp)
        archive = root / ASSET
        try:
            subprocess.run(
                [
                    "gh",
                    "release",
                    "download",
                    tag,
                    "--repo",
                    REPOSITORY,
                    "--pattern",
                    ASSET,
                    "--output",
                    str(archive),
                ],
                check=True,
                timeout=120,
                env={**os.environ, "GH_PROMPT_DISABLED": "1"},
            )
        except (FileNotFoundError, subprocess.CalledProcessError) as error:
            raise ValueError(
                f"could not download {ASSET} for {tag}; first use requires gh authenticated with read access to {REPOSITORY}"
            ) from error
        with ZipFile(archive) as bundle:
            files = {}
            for item in bundle.infolist():
                name = item.filename
                path = PurePosixPath(name)
                if (
                    name in files
                    or path.as_posix() != name
                    or ".." in path.parts
                    or "\\" in name
                    or ":" in name
                    or item.is_dir()
                    or item.compress_type != ZIP_STORED
                    or (name != "quality" and path.parts[:1] != (".quality",))
                ):
                    raise ValueError(f"invalid runtime archive entry: {name!r}")
                files[name] = bundle.read(item)
        if content_digest(files) != pin:
            raise ValueError(
                f"release {tag} does not match the runtime SHA-256 in .quality-version"
            )
        for name, data in files.items():
            destination = root / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(data)
        # Delegate publication and concurrent installation to the verified runner.
        subprocess.run(
            [
                sys.executable,
                "-I",
                str(root / "quality"),
                "install-runtime",
                "--pin",
                pin,
            ],
            check=True,
            stdout=subprocess.DEVNULL,
        )


def main():
    project = Path(__file__).resolve().parent
    try:
        pin = (project / ".quality-version").read_text(encoding="ascii").strip()
        if not re.fullmatch("[0-9a-f]{64}", pin):
            raise ValueError("expected a runner SHA-256 in .quality-version")
        runner = runtime_store() / pin / "quality"
        if not runner.is_file():
            release = project / ".quality-release"
            if not release.is_file():
                raise ValueError(
                    f"Missing verification runtime. From its matching release run ./quality install-runtime --pin {pin}"
                )
            tag = validate_tag(release.read_text(encoding="ascii").strip())
            fetch_release(tag, pin)
        os.execv(
            sys.executable,
            [
                sys.executable,
                "-I",
                str(runner),
                "--project",
                str(project),
                "--pin",
                pin,
                *sys.argv[1:],
            ],
        )
    except (OSError, ValueError, BadZipFile, subprocess.SubprocessError) as error:
        if "--json" in sys.argv[1:]:
            print(
                json.dumps(
                    dict(version=1, status="error", checks=[], detail=str(error))
                )
            )
        else:
            print(f"quality: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
