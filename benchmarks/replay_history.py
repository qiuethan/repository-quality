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
        "required_case": {
            "check_id": "client.test",
            "case": {
                "classname": "flag adapter selection by environment",
                "name": "evaluates the production provider with credentials {}",
            },
        },
        "original_name": "keeps every flag off in production with credentials",
        "test_evidence": {
            ("client", ("npm", "run", "test")): (
                "jest-json",
                ["--", "--json", "--outputFile={report}"],
            )
        },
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
    statuses, executed = {}, {}
    advisory_ok = True
    if installed:
        report = json.loads(observed)
        checks = report.get("checks", [])
        statuses = {c["id"]: c["status"] for c in checks}
        gating = [
            c
            for c in checks
            if c.get("role") != "advisory"
            and not (c.get("kind") == "anti-pattern" and c["status"] == "warning")
        ]
        advisory_ok = all(
            c["status"] in {"passed", "warning"}
            for c in checks
            if c.get("role") == "advisory"
        )
        outcomes = [c["status"] for c in gating]
        executed = {
            c["id"]: c.get("tests")
            for c in checks
            if c["status"] == "passed" and c.get("kind") in {"test-report", "junit"}
        }
        observed = "\n".join(
            c.get("detail", "") + "\n" + c.get("output", "")
            for c in gating
            if c["status"] != "passed"
        ) or report.get("detail", "")
    if failure:
        passed = proc.returncode != 0 and all(marker in observed for marker in failure)
        if installed:
            passed = (
                passed
                and outcomes.count("failed") == 1
                and set(outcomes) <= {"failed", "passed"}
            )
    else:
        passed = proc.returncode == 0 and success in observed
        if installed:
            passed = passed and bool(outcomes) and set(outcomes) == {"passed"}
    passed = (
        passed
        and advisory_ok
        and all(type(n) is int and n > 0 for n in executed.values())
    )
    print(
        json.dumps(
            {
                "state": state,
                "check": label,
                "argv": argv,
                "exit": proc.returncode,
                "seconds": seconds,
                "checks": statuses,
                "executed_cases": executed,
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
                {**env, "QUALITY_DIFF_BASE": case["parent"]}
                if "QUALITY_DIFF_BASE" in step.get("env", {})
                else env,
                state,
                "proposed CI step",
                failure=markers,
                success="Verification passed.",
            )
        )
    return outcomes


def measure_required_case(root, env, revision, selection):
    config = root / "quality.json"
    original = config.read_bytes()
    policy = json.loads(original)
    check = next(c for c in policy["checks"] if c["id"] == selection["check_id"])
    check["required_cases"] = [selection["case"]]
    try:
        config.write_text(json.dumps(policy))
        return measure(
            root,
            ["./quality", "check", check["id"], "--json"],
            env,
            revision,
            "required named case",
            failure=["missing required test case", selection["case"]["name"]]
            if revision == "parent"
            else [],
            installed=True,
        )
    finally:
        config.write_bytes(original)


def check_native_comparison(checks, case):
    checks = [
        c for c in checks if c.get("mode") != "review" and c["kind"] != "anti-pattern"
    ]
    expected = case["native"]
    if len(checks) != len(expected):
        raise ValueError(f"Expected {len(expected)} native checks, found {len(checks)}")
    for check, (cwd, argv) in zip(checks, expected):
        evidence = case.get("test_evidence", {}).get((cwd, tuple(argv)))
        if evidence:
            fmt, flags = evidence
            matches = (
                check["kind"] == "test-report"
                and check.get("format") == fmt
                and check.get("argv") == [*argv, *flags]
            )
        else:
            matches = check["kind"] == "command" and check.get("argv") == argv
        if not matches or check.get("cwd", ".") != cwd:
            raise ValueError(
                f"Generated check {check['id']} ({check['kind']}) differs from the pinned native comparison. "
                "Review the proposed policy before comparing results."
            )


def native_preview(plan):
    integration = plan["ci"]["integration"]
    if "alternative" in integration:
        return {"status": "proposed", "edit": integration["alternative"]}
    return integration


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
        check_native_comparison(plan["policy"]["checks"], case)
        preview = native_preview(plan)
        if name == "website" and (
            preview["status"] != "proposed" or preview["edit"]["job"] != "build"
        ):
            raise ValueError("website replay requires the proposed build job edit")
        if not measure(
            root, ["./quality", "bootstrap", "--json"], env, revision, "bootstrap"
        ):
            return False
        if "required_case" in case:
            outcomes.append(
                measure_required_case(root, env, revision, case["required_case"])
            )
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
