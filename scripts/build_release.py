"""Build the private runtime asset from the same file list used by local installs."""

import argparse
import hashlib
import sys
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / ".quality"))
from setup import FILES
from thin import ASSET, content_digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_directory", type=Path)
    directory = parser.parse_args().output_directory
    files = {name: (ROOT / name).read_bytes() for name in FILES}
    directory.mkdir(parents=True, exist_ok=True)
    asset = directory / ASSET
    with ZipFile(asset, "x", compression=ZIP_STORED) as bundle:
        for name in sorted(files):
            entry = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = (0o100755 if name == "quality" else 0o100644) << 16
            bundle.writestr(entry, files[name])
    print(f"Runtime pin: {content_digest(files)}")
    print(f"Asset SHA-256: {hashlib.sha256(asset.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    main()
