"""Run explicit native lint rules on the lines added or edited in a Git change."""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree

from changes import INFRASTRUCTURE, changed_ranges, git, test_file
from inspection import SKIP_DIRS
from pattern_catalog import CONFLICT, JEST, PROMISE, PYTHON, RULES
from rule_packs import adapter_applies

TS = {".ts", ".tsx", ".cts", ".mts"}
JS = TS | {".js", ".jsx", ".cjs", ".mjs"}


def relevant(name, scope, check):
    path = Path(name)
    rule = check["rule"]
    if not path.is_relative_to(scope):
        return False
    if rule == CONFLICT:
        return True
    if "checkstyle" in check:
        return name not in INFRASTRUCTURE and adapter_applies(path, check)
    if name in INFRASTRUCTURE or any(
        d in SKIP_DIRS or d == ".venv" for d in path.parts
    ):
        return False
    if rule in PYTHON:
        return path.suffix in {".py", ".pyi"}
    if rule == PROMISE:
        return path.suffix in TS
    return path.suffix in JS and (
        rule != JEST
        or test_file(name)
        or "test" in path.parts
        or path.stem in {"test", "spec"}
    )


def ruff_program(root, cwd):
    for parent in (cwd, *cwd.parents):
        if not parent.is_relative_to(root):
            break
        executable = (
            parent / ".venv" / ("Scripts/ruff.exe" if os.name == "nt" else "bin/ruff")
        )
        if executable.is_file():
            return str(executable)
    return shutil.which("ruff") or "ruff"


def git_conflicts(cwd, paths):
    findings = []
    for path in paths:
        # Comparing with an empty file includes untracked files. Git handles binary
        # files and the repository's conflict-marker-size attribute.
        proc = subprocess.run(
            [
                "git",
                "-c",
                "color.ui=false",
                "diff",
                "--no-index",
                "--check",
                "--no-ext-diff",
                "--no-textconv",
                "--",
                os.devnull,
                path,
            ],
            cwd=cwd,
            capture_output=True,
            env=dict(os.environ, LC_ALL="C"),
            timeout=120,
            check=False,
        )
        if (
            proc.returncode not in (0, 1, 2, 3)
            or (proc.returncode > 1 and not proc.stdout)
            or re.search(rb"^(?:error|fatal):", proc.stderr, re.MULTILINE)
        ):
            raise ValueError(
                proc.stderr.decode(errors="replace").strip() or "Git diff check failed"
            )
        for line in proc.stdout.splitlines():
            match = re.fullmatch(
                rb"(?!\+).+:([1-9][0-9]*): leftover conflict marker", line
            )
            if match:
                number = int(match[1])
                findings.append(
                    {
                        "path": path,
                        "line": number,
                        "end_line": number,
                        "message": "Resolve the merge conflict and remove its marker.",
                    }
                )
    return {"findings": findings, "errors": []}


def run_checkstyle(cwd, adapter, paths):
    argv = list(adapter["argv"])
    if argv[0] == "{python}":
        argv[0] = sys.executable
    index = argv.index("{files}")
    # Keep each path in its own argument, including names starting with a dash.
    argv[index : index + 1] = [
        "./" + Path(p).relative_to(cwd).as_posix() for p in paths
    ]
    proc = subprocess.run(argv, cwd=cwd, capture_output=True, timeout=120, check=False)
    if proc.returncode not in (0, 1):
        raise ValueError(
            proc.stderr.decode(errors="replace").strip()
            or f"{argv[0]} exited {proc.returncode}"
        )
    try:
        report = ElementTree.fromstring(proc.stdout)
    except ElementTree.ParseError as exc:
        detail = proc.stderr.decode(errors="replace").strip()
        raise ValueError(
            f"{argv[0]} did not produce a Checkstyle report: {detail or exc}"
        ) from exc
    if report.tag != "checkstyle":
        raise ValueError("expected a Checkstyle XML report")
    selected = set(paths)
    reported = set()
    findings = []
    for file in report:
        if file.tag != "file" or not file.get("name"):
            raise ValueError("expected a named file in Checkstyle output")
        path = str((cwd / file.get("name")).resolve())
        if path not in selected:
            raise ValueError(f"analyzer reported a file outside its selection: {path}")
        reported.add(path)
        for entry in file:
            number = int(entry.get("line", "0"))
            if (
                entry.tag != "error"
                or number < 1
                or not entry.get("message", "").strip()
            ):
                raise ValueError(
                    f"{path}: analyzer returned a diagnostic without a valid line and message"
                )
            findings.append(
                {
                    "path": path,
                    "line": number,
                    "end_line": number,
                    "message": entry.get("message"),
                    "source": entry.get("source"),
                }
            )
    if proc.returncode and not findings:
        raise ValueError(
            f"{argv[0]} exited {proc.returncode} without reporting diagnostics"
        )
    errors = [
        f"analyzer omitted selected file: {path}"
        for path in sorted(selected - reported)
    ]
    return {"findings": findings, "errors": errors}


def run_native(root, cwd, rule, paths):
    if rule in PYTHON:
        argv = [
            ruff_program(root, cwd),
            "check",
            "--isolated",
            "--no-cache",
            "--no-fix",
            "--output-format",
            "json",
            "--select",
            rule,
        ]
        if rule == "PGH004":
            argv.append("--ignore-noqa")
        argv.extend(["--", *paths])
        payload = None
    else:
        argv = ["node", str(Path(__file__).with_name("lint-rules.cjs"))]
        payload = json.dumps({"rule": rule, "files": paths})
    proc = subprocess.run(
        argv,
        cwd=cwd,
        input=payload,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if proc.returncode not in ((0, 1) if rule in PYTHON else (0,)):
        raise ValueError(proc.stderr.strip() or f"{argv[0]} exited {proc.returncode}")
    records = json.loads(proc.stdout)
    if rule not in PYTHON:
        return records
    findings, errors = [], []
    for m in records:
        if m["code"] != rule:
            errors.append(f"{m['filename']}: {m['message']}")
        else:
            findings.append(
                {
                    "path": m["filename"],
                    "line": m["location"]["row"],
                    "end_line": m["end_location"]["row"],
                    "message": m["message"],
                }
            )
    return {"findings": findings, "errors": errors}


def evaluate(root, check, changes, ranges, renames, comparison_error):
    rule = check["rule"]
    adapter = check.get("checkstyle")
    accepted = adapter["accepted"] if adapter else RULES[rule].accepted
    cwd = root / check.get("cwd", ".")
    scope = cwd.relative_to(root)
    findings, errors, paths = [], [], []
    lines = {}
    try:
        if comparison_error:
            raise ValueError(comparison_error)
        for file in changes["files"]:
            name = file["path"]
            if file["status"] == "D" or not relevant(name, scope, check):
                continue
            path = root / name
            if rule == CONFLICT and (path.is_symlink() or path.is_dir()):
                continue
            if path.resolve() != path or not path.is_file():
                errors.append(f"{name}: expected a regular source file")
                continue
            old = renames.get(name)
            if old and not relevant(old, scope, check):
                old = None
            key = (name, old)
            if key not in ranges:
                ranges[key] = changed_ranges(root, changes["base"], file, old)
            lines[name] = ranges[key]
            if lines[name] is None or any(lines[name]):
                paths.append(str(path))
        if paths:
            if adapter:
                native = run_checkstyle(cwd, adapter, paths)
            elif rule == CONFLICT:
                native = git_conflicts(cwd, paths)
            else:
                native = run_native(root, cwd, rule, paths)
            errors.extend(native["errors"])
            for item in native["findings"]:
                name = Path(item["path"]).relative_to(root).as_posix()
                if lines[name] is None or any(
                    span.start <= item["end_line"] and item["line"] < span.stop
                    for span in lines[name]
                    if span
                ):
                    findings.append(
                        {**item, "path": name, "rule": rule, "accepted": accepted}
                    )
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        errors.append(str(exc))
    status = "error" if errors else "failed" if findings else "passed"
    if errors and check.get("on_incomplete") == "warn":
        status = "failed" if findings else "warning"
    if status != "passed" and check["mode"] == "review":
        status = "warning"
    return {
        "status": status,
        "rule": rule,
        "intent": adapter["intent"] if adapter else RULES[rule].intent,
        "mode": check["mode"],
        "base": changes["base"] if changes else None,
        "files_selected": len(paths),
        "detail": f"{rule}: {len(findings)} changed-line finding(s) across {len(paths)} selected file(s)"
        + (". Analysis incomplete: " + " | ".join(errors) if errors else ""),
        "findings": findings,
        "errors": errors,
    }


def renamed_paths(root, base):
    parts = git(
        root,
        "diff",
        "--relative",
        "--find-renames",
        "--diff-filter=R",
        "--name-status",
        "-z",
        base,
        "--",
        ".",
    ).split(b"\0")
    return {
        os.fsdecode(new): os.fsdecode(old) for old, new in zip(parts[1::3], parts[2::3])
    }
