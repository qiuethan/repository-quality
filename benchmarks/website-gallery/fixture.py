"""Run the pinned website's dev server in a disposable checkout on macOS or Linux."""

import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
from urllib.request import urlopen


def prepare(state):
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(state),
        "NEXT_TELEMETRY_DISABLED": "1",
        "NEXT_PUBLIC_SUPABASE_URL": "http://127.0.0.1:1",
        "NEXT_PUBLIC_SUPABASE_ANON_KEY": "gallery-pilot",
        "PAYLOAD_SECRET": "disposable-gallery-pilot",
        "PAYLOAD_DATABASE_URI": "postgresql://unused:unused@127.0.0.1:1/unused",
    }
    with (state / "server.log").open("w") as log:
        proc = subprocess.Popen(
            [
                "node",
                "node_modules/next/dist/bin/next",
                "dev",
                "--hostname",
                "127.0.0.1",
                "--port",
                "0",
            ],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        (state / "pid").write_text(str(proc.pid))


def ready(state):
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        log = (state / "server.log").read_text(errors="replace")
        match = re.search(r"Local:\s+(http://127\.0\.0\.1:[1-9]\d*)", log)
        if match:
            url = match[1] + "/projects"
            with urlopen(url, timeout=80) as response:
                if response.status != 200 or response.url != url:
                    raise RuntimeError(
                        f"Unexpected readiness response: {response.status} {response.url}"
                    )
            (state / "url").write_text(url)
            return
        time.sleep(0.2)
    raise RuntimeError("Next did not announce a loopback listener: " + log[-1200:])


def cleanup(state):
    pidfile = state / "pid"
    if pidfile.exists():
        pid = int(pidfile.read_text())
        try:
            os.killpg(pid, signal.SIGTERM)
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                os.killpg(pid, 0)
                time.sleep(0.1)
            os.killpg(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


if __name__ == "__main__":
    {"prepare": prepare, "ready": ready, "cleanup": cleanup}[sys.argv[1]](
        Path(os.environ["QUALITY_FIXTURE_DIR"])
    )
