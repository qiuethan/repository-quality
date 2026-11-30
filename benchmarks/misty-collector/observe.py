"""Read the synthetic meeting count from a new Misty collector process."""

import json
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path


def observe():
    fixture = json.loads(Path("fixtures/recording-v1.json").read_text())
    row = fixture["example_transport"]
    event = json.loads(row["message"])
    stamp = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    event["ts"] = stamp
    row.update(timestamp=stamp, message=json.dumps(event))
    with tempfile.TemporaryDirectory() as directory:
        db = Path(directory) / "events.sqlite"
        rows = Path(directory) / "input.jsonl"
        rows.write_text((json.dumps(row) + "\n") * 2)
        cli = [sys.executable, "collect.py"]
        target = ["--db", str(db), "--environment", "local"]
        subprocess.run(
            [
                *cli,
                "import",
                *target,
                "--service",
                "meeting",
                "--traffic",
                "synthetic",
                "--input",
                str(rows),
            ],
            check=True,
            stdout=sys.stderr,
        )
        summary = subprocess.check_output([*cli, "summary", *target], text=True)
        return sum(
            item["count"]
            for item in map(json.loads, summary.splitlines())
            if item["service"] == "meeting"
            and item["operation"] == "meeting.finalize"
            and item["result"] == "success"
            and item["traffic"] == "synthetic"
        )


if __name__ == "__main__":
    print(observe())
