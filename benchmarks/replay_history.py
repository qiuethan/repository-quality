"""Replay pinned upstream regression tests in temporary checkouts. Run explicitly."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1] / "quality"
CASES = {
    "misty": {
        "url": "https://github.com/UTMIST/Misty.git",
        "parent": "c6e03edfa03987d7952e5447d13ce62845e7cb1a",
        "fix": "6aeb59d58ed7d1f86c7af78e39beab755bf48b48",
        "cwd": "services/documentation-system",
        "test": "tests/test_source_refresh.py",
        "focus": [
            "uv",
            "run",
            "pytest",
            "-q",
            "tests/test_source_refresh.py::test_monitor_outage_never_replays_refresh_or_reports_success",
        ],
        "native": [(".", ["make", "check"])],
        "failure": [
            "test_monitor_outage_never_replays_refresh_or_reports_success",
            "'POST' == 'DELETE'",
        ],
        "original_pass": "4 passed",
        "fixed_pass": "4 passed",
        "control": ("services/documentation-system/src/source_refresh.py", "#"),
    },
    "website": {
        "url": "https://github.com/UTMIST/UTMIST.git",
        "parent": "5afcf7a9495b6861656ea7aaec2547d2e65a44de",
        "fix": "a9751fcafdc9481f171e199c2ac1362dddb01cfe",
        "cwd": "client",
        "test": "tests/unit/flags/flags-env-selection.test.ts",
        "focus": [
            "npm",
            "test",
            "--",
            "--runInBand",
            "--runTestsByPath",
            "tests/unit/flags/flags-env-selection.test.ts",
            "--testNamePattern",
            "evaluates the production provider",
        ],
        "original_name": "keeps every flag off in production with credentials",
        "native": [
            ("client", ["npm", "run", command])
            for command in ("lint", "typecheck", "test")
        ],
        "failure": ["evaluates the production provider", "Received: false"],
        "original_pass": "3 passed",
        "fixed_pass": "4 passed",
        "control": ("client/src/shared/lib/flags/server.ts", "//"),
    },
}


def measure(
    directory, argv, env, state, label, *, failure=(), success="", installed=False
):
    start = time.monotonic()
    proc = subprocess.run(
        argv,
        cwd=directory,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        check=False,
    )
    observed = proc.stdout
    seconds = round(time.monotonic() - start, 2)
    statuses = {}
    if installed:
        report = json.loads(observed)
        statuses = {c["id"]: c["status"] for c in report.get("checks", [])}
        observed = "\n".join(
            c.get("output", "")
            for c in report.get("checks", [])
            if c["status"] != "passed"
        ) or report.get("detail", "")
    if failure:
        passed = proc.returncode != 0 and all(marker in observed for marker in failure)
        if installed:
            passed = (
                passed
                and list(statuses.values()).count("failed") == 1
                and set(statuses.values()) <= {"failed", "passed"}
            )
    else:
        passed = proc.returncode == 0 and success in observed
        if installed:
            passed = passed and bool(statuses) and set(statuses.values()) == {"passed"}
    print(
        json.dumps(
            {
                "state": state,
                "check": label,
                "argv": argv,
                "exit": proc.returncode,
                "seconds": seconds,
                "checks": statuses,
                "witnesses": [m for m in failure if m in observed],
                "expected_result_observed": passed,
            }
        ),
        flush=True,
    )
    if not passed:
        print(
            f"{state} / {label}: unexpected result\n{observed[-3000:]}", file=sys.stderr
        )
    return passed


def measure_state(case, root, env, state, preview):
    outcomes = []
    if state == "benign":
        path, prefix = case["control"]
        with (root / path).open("ab") as f:
            f.write(
                f"\n{prefix} Historical replay control: a comment-only edit.\n".encode()
            )
    markers = case["failure"] if state == "faulty" else []
    outcomes.append(
        measure(
            root / case["cwd"],
            case["focus"],
            env,
            state,
            "focused native",
            failure=markers,
            success=case["fixed_pass"],
        )
    )
    for index, (cwd, argv) in enumerate(case["native"]):
        outcomes.append(
            measure(
                root / cwd,
                argv,
                env,
                state,
                "native suite",
                failure=markers if index == len(case["native"]) - 1 else [],
            )
        )
    outcomes.append(
        measure(
            root,
            ["./quality", "verify", "--json"],
            env,
            state,
            "installed policy",
            failure=markers,
            installed=True,
        )
    )
    if "edit" in preview:
        step = preview["edit"]["step"]
        outcomes.append(
            measure(
                root / step["working-directory"],
                [
                    step["shell"],
                    "--noprofile",
                    "--norc",
                    "-eo",
                    "pipefail",
                    "-c",
                    step["run"],
                ],
                env,
                state,
                "proposed CI step",
                failure=markers,
                success=f"{len(case['native'])}/{len(case['native'])} required checks passed.",
            )
        )
    return outcomes


def check_native_comparison(checks, expected):
    commands = []
    for check in checks:
        if check["kind"] != "command":
            raise ValueError(
                f"Generated check {check['id']} ({check['kind']}) differs from the pinned native comparison. "
                "Review the proposed policy before comparing results."
            )
        commands.append((check.get("cwd", "."), check["argv"]))
    if commands != expected:
        raise ValueError(
            f"Generated commands {commands} differ from pinned commands {expected}"
        )


def replay(name, scratch, source=None):
    case = CASES[name]
    env = {
        k: os.environ[k]
        for k in ("PATH", "HOME", "TMPDIR", "USER", "LOGNAME", "LANG", "SYSTEMROOT")
        if k in os.environ
    }
    env.update(
        CI="true",
        HUSKY="0",
        UV_PYTHON="3.12",
        NEXT_TELEMETRY_DISABLED="1",
        NO_COLOR="1",
        GIT_LFS_SKIP_SMUDGE="1",
    )
    node = subprocess.check_output(["node", "-v"], env=env, text=True).strip()
    if name == "website" and node != "v24.19.0":
        raise ValueError(
            "Select Node 24.19.0 on PATH to reproduce the recorded environment"
        )
    objects = scratch / "objects"

    def git(*args):
        return subprocess.check_output(
            ["git", "-c", "core.hooksPath=/dev/null", *args], env=env
        )

    git("init", "-q", "--bare", str(objects))
    git(
        "-C",
        str(objects),
        "fetch",
        "-q",
        "--no-tags",
        # Misty's release preflight requires complete ancestry even for a local replay.
        *(["--depth=2"] if name == "website" else []),
        source or case["url"],
        case["fix"],
    )
    if (
        git("-C", str(objects), "rev-parse", case["fix"] + "^").decode().strip()
        != case["parent"]
    ):
        raise ValueError("fix and pinned parent are not a revision pair")
    test_path = Path(case["cwd"]) / case["test"]
    fixture = git("-C", str(objects), "show", case["fix"] + ":" + test_path.as_posix())
    print(
        json.dumps(
            {
                "pilot": name,
                "parent": case["parent"],
                "fix": case["fix"],
                "node": node,
                "fixture": test_path.as_posix(),
                "fixture_sha256": hashlib.sha256(fixture).hexdigest(),
            }
        ),
        flush=True,
    )
    outcomes = []
    for revision in ("parent", "fix"):
        root = scratch / revision
        git(
            "-C",
            str(objects),
            "worktree",
            "add",
            "-q",
            "--detach",
            str(root),
            case[revision],
        )
        plan = json.loads(
            subprocess.check_output(
                [sys.executable, TOOL, "init", root, "--json"], env=env
            )
        )
        check_native_comparison(plan["policy"]["checks"], case["native"])
        preview = plan["ci"]["integration"]
        if name == "website" and (
            preview["status"] != "proposed" or preview["edit"]["job"] != "build"
        ):
            raise ValueError("website replay requires the proposed build job edit")
        if not measure(
            root, ["./quality", "bootstrap", "--json"], env, revision, "bootstrap"
        ):
            return False
        if revision == "parent":
            original = case["focus"].copy()
            if "original_name" in case:
                original[-1] = case["original_name"]
            outcomes.append(
                measure(
                    root / case["cwd"],
                    original,
                    env,
                    "original parent",
                    "original focused test",
                    success=case["original_pass"],
                )
            )
            outcomes.append(
                measure(
                    root,
                    ["./quality", "verify", "--json"],
                    env,
                    "original parent",
                    "installed policy",
                    installed=True,
                )
            )
            (root / test_path).write_bytes(fixture)
        for state in ["faulty"] if revision == "parent" else ["fixed", "benign"]:
            outcomes.extend(measure_state(case, root, env, state, preview))
    return all(outcomes)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pilot", choices=CASES)
    parser.add_argument(
        "--source", help="use a local Git object store containing the pinned history"
    )
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="quality-history-") as directory:
        try:
            success = replay(args.pilot, Path(directory).resolve(), args.source)
        except ValueError as exc:
            sys.exit(str(exc))
    sys.exit(0 if success else 1)
