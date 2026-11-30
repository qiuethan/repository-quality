"""Run the published walkthrough in a browser against a fresh local reader."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path


def main(report):
    root = Path(__file__).resolve().parents[1]
    tests = root / "tests/typescript"
    with (
        tempfile.TemporaryDirectory() as output,
        subprocess.Popen(
            [sys.executable, root / "quality", "docs", "--no-open"],
            cwd=root,
            stdout=subprocess.PIPE,
            text=True,
        ) as reader,
    ):
        try:
            address = reader.stdout.readline().strip()
            if not address.startswith("http://127.0.0.1:"):
                raise RuntimeError("The reader did not publish its local address")
            return subprocess.run(
                [
                    "node",
                    tests / "node_modules/playwright/cli.js",
                    "test",
                    "reader-navigation.spec.cjs",
                    "--config",
                    tests,
                    "--workers=1",
                    "--output",
                    output,
                    "--reporter=junit",
                ],
                cwd=root,
                env={
                    **os.environ,
                    "READER_URL": address,
                    "PLAYWRIGHT_JUNIT_OUTPUT_FILE": report,
                },
                timeout=100,
            ).returncode
        finally:
            reader.terminate()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
