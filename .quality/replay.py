"""Replay a project-owned assertion on two committed versions of a project."""

import hashlib
import json
import os
import shlex
import sys
import tempfile
import time
from pathlib import Path, PureWindowsPath

from changes import git
from checks import execute, unique_keys


def relative_path(value):
    if not isinstance(value, str) or not value or "\x00" in value or "\\" in value:
        raise ValueError("expected a project-relative path")
    path = Path(value)
    if (
        path.is_absolute()
        or PureWindowsPath(value).drive
        or any(p.lower() == ".git" or p == ".." for p in path.parts)
    ):
        raise ValueError(f"expected a path inside the project: {value!r}")
    return path


def strings(value):
    return (
        isinstance(value, list)
        and bool(value)
        and all(isinstance(s, str) and s.strip() and "\x00" not in s for s in value)
    )


def validate_case(case):
    required = {
        "version",
        "bad",
        "good",
        "fixtures",
        "argv",
        "failure_contains",
        "success_contains",
    }
    optional = {"cwd", "setup", "timeout", "failure_exit"}
    if (
        not isinstance(case, dict)
        or required - case.keys()
        or case.keys() - required - optional
    ):
        raise ValueError(
            f"replay case requires {', '.join(sorted(required))}; optional fields: {', '.join(sorted(optional))}"
        )
    if type(case["version"]) is not int or case["version"] != 1:
        raise ValueError("unsupported replay case version")
    for key in ("bad", "good"):
        if (
            not isinstance(case[key], str)
            or not case[key].strip()
            or "\x00" in case[key]
        ):
            raise ValueError(f"{key} requires a Git revision")
    for key in ("argv", "fixtures", "failure_contains", "success_contains"):
        if not strings(case[key]):
            raise ValueError(f"{key} requires a nonempty list of strings")
    fixtures = [relative_path(p) for p in case["fixtures"]]
    if Path(".") in fixtures or len(set(fixtures)) != len(fixtures):
        raise ValueError("fixtures must name distinct files")
    relative_path(case.get("cwd", "."))
    setup = case.get("setup", [])
    if not isinstance(setup, list) or not all(strings(argv) for argv in setup):
        raise ValueError("setup requires a list of argument lists")
    for key, default, limit in (("timeout", 300, 2**31 - 1), ("failure_exit", 1, 255)):
        number = case.get(key, default)
        if type(number) is not int or not 1 <= number <= limit:
            raise ValueError(f"{key} must be an integer between 1 and {limit}")
    return fixtures


def location(root, relative):
    path = root / relative
    try:
        resolved = path.resolve()
    except RuntimeError as exc:
        raise ValueError(f"unresolvable replay path: {relative}") from exc
    if resolved != path:
        raise ValueError(f"linked path in replay checkout: {relative}")
    return path


def run_command(argv, cwd, timeout, env, markers=()):
    start = time.monotonic()
    try:
        result = execute(
            [sys.executable if a == "{python}" else a for a in argv],
            cwd,
            timeout,
            env=env,
            markers=markers,
        )
    except OSError as exc:
        result = {"status": "error", "detail": str(exc)}
    return dict(result, argv=argv, duration_ms=round(1000 * (time.monotonic() - start)))


def run_live(check, root):
    raw = location(root, relative_path(check["case"])).read_bytes()
    case = json.loads(raw, object_pairs_hook=unique_keys)
    for path in validate_case(case):
        if not location(root, path).is_file():
            detail = f"missing live regression fixture: {path}"
            if check.get("on_incomplete") == "warn":
                return {"status": "warning", "detail": detail}
            raise ValueError(detail)
    cwd = case.get("cwd", ".")
    markers = case["success_contains"]
    result = run_command(
        case["argv"],
        location(root, relative_path(cwd)),
        case.get("timeout", 300),
        None,
        markers,
    )
    missing = [m for m in markers if m not in result.get("matched", [])]
    if result["status"] == "passed" and missing:
        result.update(
            status="failed", detail=f"Missing expected test output: {missing}"
        )
    result.update(
        cwd=cwd, case=check["case"], case_sha256=hashlib.sha256(raw).hexdigest()
    )
    return result


def run_revision(directory, source, prefix, commit, fixtures, case, env, side):
    checkout = directory / "checkout"
    temporary = directory / "tmp"
    temporary.mkdir(parents=True)
    env = dict(env, TMPDIR=str(temporary), TMP=str(temporary), TEMP=str(temporary))
    # Each clone owns its refs, index, working files and process temp directory.
    git(
        directory,
        "-c",
        f"core.hooksPath={os.devnull}",
        "clone",
        "-q",
        "--no-checkout",
        "--shared",
        "--",
        str(source),
        str(checkout),
        env=env,
    )
    git(
        checkout,
        "-c",
        f"core.hooksPath={os.devnull}",
        "checkout",
        "-q",
        "--detach",
        commit,
        env=env,
    )
    git(checkout, "remote", "remove", "origin", env=env)
    project = location(checkout, prefix)
    cwd = location(project, relative_path(case.get("cwd", ".")))
    result = {"commit": commit, "status": "failed", "setup": []}
    timeout = case.get("timeout", 300)
    for argv in case.get("setup", []):
        step = run_command(argv, cwd, timeout, env)
        result["setup"].append(step)
        if step["status"] != "passed":
            result["detail"] = "setup failed before the test ran"
            return result
    if git(
        checkout, "diff", "--no-ext-diff", "--name-only", "-z", commit, "--", env=env
    ):
        result["detail"] = "setup changed tracked source before the regression test"
        return result
    if (
        git(checkout, "rev-parse", "--verify", "HEAD", env=env).decode().strip()
        != commit
    ):
        result["detail"] = (
            "setup changed the checked-out revision before the regression test"
        )
        return result
    for path, (mode, content) in fixtures.items():
        target = location(project, path)
        target.parent.mkdir(parents=True, exist_ok=True)
        # Setup can hard-link files from a shared dependency or fixture cache.
        target.unlink(missing_ok=True)
        target.write_bytes(content)
        target.chmod(mode)
    markers = case["failure_contains"] if side == "bad" else case["success_contains"]
    expected = case.get("failure_exit", 1) if side == "bad" else 0
    test = run_command(
        case["argv"],
        location(project, cwd.relative_to(project)),
        timeout,
        env,
        markers,
    )
    result.update(test=test, expected_exit=expected, expected_output=markers)
    if (
        test["status"] != "error"
        and test.get("exit_code") == expected
        and test.get("matched") == markers
    ):
        result["status"] = "passed"
        result["detail"] = "expected exit and output observed"
    else:
        result["detail"] = "test did not produce the expected exit and output"
    return result


class MissingHistory(ValueError):
    """The local checkout lacks a revision required by the declared recipe."""


def replay_case(root, case):
    """Check that a regression test distinguishes a faulty revision from its fix.

    Replay prepares a temporary checkout for each revision. It takes the specified test fixtures from the fixed revision and runs the recipe against both versions.

    The report compares each exit status and its output with the expected failure and success markers. A matching pair shows that the test detects this particular regression.
    """
    paths = validate_case(case)
    try:
        local_git_vars = (
            git(root, "rev-parse", "--local-env-vars").decode().splitlines()
        )
        env = {k: v for k, v in os.environ.items() if k not in local_git_vars}
        source = Path(
            os.fsdecode(git(root, "rev-parse", "--show-toplevel", env=env)).rstrip("\n")
        )
        prefix = root.relative_to(source.resolve())
        commits = {
            side: git(
                root,
                "rev-parse",
                "--verify",
                "--end-of-options",
                case[side] + "^{commit}",
                env=env,
            )
            .decode()
            .strip()
            for side in ("bad", "good")
        }
    except (ValueError, OSError) as exc:
        raise MissingHistory(
            f"Fetch the faulty and fixed revisions for replay: {exc}"
        ) from exc
    if commits["bad"] == commits["good"]:
        raise ValueError("bad and good must resolve to different commits")
    fixtures = {}
    for path in paths:
        entry = git(root, "ls-tree", "-z", commits["good"], "--", str(path), env=env)
        metadata = entry.partition(b"\t")[0].split()
        if (
            len(metadata) != 3
            or metadata[0] not in {b"100644", b"100755"}
            or metadata[1] != b"blob"
        ):
            raise ValueError(
                f"expected a tracked regular file in the good revision: {path}"
            )
        fixtures[path] = (
            int(metadata[0], 8) & 0o777,
            git(root, "cat-file", "blob", metadata[2].decode(), env=env),
        )
    with tempfile.TemporaryDirectory(prefix="quality-replay-") as tmp:
        runs = {
            side: run_revision(
                Path(tmp).resolve() / side,
                source,
                prefix,
                commit,
                fixtures,
                case,
                env,
                side,
            )
            for side, commit in commits.items()
        }
    return {
        "version": 1,
        "phase": "replay",
        "cwd": case.get("cwd", "."),
        "fixtures": {
            p.as_posix(): hashlib.sha256(data).hexdigest()
            for p, (_, data) in fixtures.items()
        },
        "runs": runs,
        "status": "passed"
        if all(r["status"] == "passed" for r in runs.values())
        else "failed",
    }


def run_historical(check, root):
    raw = location(root, relative_path(check["case"])).read_bytes()
    case = json.loads(raw, object_pairs_hook=unique_keys)
    try:
        report = replay_case(root, case)
    except MissingHistory as exc:
        if check.get("on_incomplete") == "warn":
            return {"status": "warning", "detail": str(exc)}
        raise
    return {
        "status": report["status"],
        "detail": render_replay(report),
        "case": check["case"],
        "case_sha256": hashlib.sha256(raw).hexdigest(),
        "runs": report["runs"],
    }


def render_replay(report):
    lines = []
    for side, run in report["runs"].items():
        lines.append(f"{side} {run['commit'][:12]} — {run['detail']}")
        test = run.get("test")
        if test:
            lines.append(
                f"  [{report['cwd']}] {shlex.join(test['argv'])}: {test['detail']}"
            )
            lines.extend(
                f"  observed: {marker!r}" for marker in test.get("matched", [])
            )
        if run["status"] == "failed":
            step = test or next(
                (s for s in run["setup"] if s["status"] != "passed"), {}
            )
            lines.append(step.get("output") or step.get("detail") or "")
    lines.append(f"Regression replay {report['status']}.")
    return "\n".join(lines)
