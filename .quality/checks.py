"""Execution and evidence for required checks."""

import glob
import hashlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path, PurePosixPath

from jest_report import passed_cases as jest_cases


def unique_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate JSON key: {key}")
        obj[key] = value
    return obj


def inside(root, name):
    if not isinstance(name, str) or not name or Path(name).is_absolute():
        raise ValueError(f"expected a relative path, got {name!r}")
    path = (root / name).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"path outside repository: {name}")
    return path


def stop(process):
    if os.name == "posix":
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    else:
        process.kill()
    process.wait()


def execute(argv, cwd, timeout, *, env=None, markers=(), stdout_file=None):
    with tempfile.TemporaryFile() as log:
        with subprocess.Popen(
            argv,
            cwd=cwd,
            stdout=log if stdout_file is None else stdout_file,
            stderr=subprocess.STDOUT if stdout_file is None else log,
            stdin=subprocess.DEVNULL,
            start_new_session=os.name == "posix",
            env=env,
        ) as proc:
            try:
                code = proc.wait(timeout)
            except subprocess.TimeoutExpired:
                stop(proc)
                status, detail = "error", f"timed out after {timeout}s"
            except KeyboardInterrupt:
                stop(proc)
                raise
            else:
                status = "passed" if code == 0 else "failed"
                detail = f"exit {code}"
        size = log.seek(0, os.SEEK_END)
        log.seek(max(0, size - 16384))
        output = log.read().decode("utf-8", "replace").rstrip()
        if size > 16384:
            output = "[showing final 16 KiB]\n" + output
        result = {
            "status": status,
            "detail": detail,
            "exit_code": proc.returncode,
            "output": output,
        }
        if markers:
            # Search the complete log; preserve witnesses even outside the displayed tail.
            pending = {m.encode("utf-8") for m in markers}
            overlap = max(map(len, pending)) - 1
            carry = b""
            log.seek(0)
            while pending and (block := log.read(65536)):
                data = carry + block
                pending = {m for m in pending if m not in data}
                carry = data[-overlap:] if overlap else b""
            result["matched"] = [m for m in markers if m.encode("utf-8") not in pending]
        return result


def junit_problem(case):
    issue = next(
        (child for child in case if child.tag in {"error", "failure", "skipped"}), None
    )
    status = case.get("status", "").lower()
    if issue is None and status not in {"notrun", "disabled", "skipped"}:
        return None
    name = case.get("name") or "(unnamed)"
    if case.get("classname"):
        name = f"{case.get('classname')}.{name}"
    label = f"{name[:240]} ({issue.tag if issue is not None else status})"
    if issue is not None:
        message = " ".join((issue.get("message") or issue.text or "").split())
        if message:
            return (
                label + ": " + (message[:511] + "…" if len(message) > 512 else message)
            )
    return label


def named_root_case(case, cwd):
    name = case.get("name", "").strip()
    if not name:
        return False
    # Some reporters count loading a file as a successful case. Older reports
    # omit the file attribute and use its path as the case name.
    source = case.get("file")
    if source:
        parts = Path(name).parts
        return bool(parts) and Path(source).parts[-len(parts) :] != parts
    candidate = Path(name)
    try:
        return (
            not (cwd / candidate).resolve().is_relative_to(cwd)
            or not (cwd / candidate).is_file()
        )
    except (OSError, ValueError):
        return True


def junit_cases(path, check, cwd):
    if not path.is_file():
        raise ValueError("missing or invalid JUnit report: no report file")
    try:
        tree = ET.parse(path).getroot()
    except (OSError, ET.ParseError) as e:
        raise ValueError(f"missing or invalid JUnit report: {e}") from e
    if tree.tag not in {"testsuite", "testsuites"}:
        raise ValueError("invalid JUnit root element")
    cases = list(tree.iter("testcase"))
    suites = [tree]
    suite_case_count = 0
    while suites:
        suite = suites.pop()
        direct = suite.findall("testcase")
        if suite.tag == "testsuite":
            suite_case_count += len(direct)
        elif suite is tree and check.get("named_root_cases"):
            if not all(named_root_case(case, cwd) for case in direct):
                raise ValueError(
                    "JUnit reported a file or unnamed case. Register a named behavioral test."
                )
            suite_case_count += len(direct)
        suites.extend(suite.findall("testsuite"))
        suites.extend(suite.findall("testsuites"))
    if suite_case_count != len(cases):
        raise ValueError("JUnit testcase outside the suite hierarchy")
    problems = []
    for case in cases:
        problem = junit_problem(case)
        if problem:
            problems.append(problem)
            if len(problems) == 5:
                break
    totals = ("errors", "failures", "skipped", "disabled")
    reported_problem = any(
        int(s.get(key, "0")) != 0
        for s in tree.iter()
        if s.tag in {"testsuite", "testsuites"}
        for key in totals
    )
    if problems or reported_problem:
        raise ValueError(
            "JUnit reports failed or skipped tests"
            + (": " + "; ".join(problems) if problems else "")
        )
    for suite in tree.iter():
        if (
            suite.tag in {"testsuite", "testsuites"}
            and "tests" in suite.attrib
            and int(suite.attrib["tests"]) != sum(1 for _ in suite.iter("testcase"))
        ):
            raise ValueError("JUnit case count disagrees with the reported total")
    return [(case.get("classname", ""), case.get("name")) for case in cases]


def test_count(path, check, cwd):
    if check.get("format") == "jest-json":
        if not path.is_file():
            raise ValueError("missing Jest JSON report")
        cases = jest_cases(json.loads(path.read_bytes(), object_pairs_hook=unique_keys))
        label = "Jest"
    else:
        cases = junit_cases(path, check, cwd)
        label = "JUnit"
    minimum = check.get("minimum_tests", 1)
    if len(cases) < minimum:
        raise ValueError(
            f"{label} recorded {len(cases)} tests, expected at least {minimum}"
        )
    executed = set(cases)
    for case in check.get("required_cases", ()):
        if (case["classname"], case["name"]) not in executed:
            raise ValueError(
                f"missing required test case {case['classname']!r} / {case['name']!r}"
            )
    return len(cases)


def applies(check, path):
    file = PurePosixPath(path)
    return any(file.is_relative_to(scope) for scope in check.get("applies_to", ()))


def coverage_report(report, source_root, root, changes, check):
    tree = ET.parse(report).getroot()
    classes = tree.findall(".//class")
    if tree.tag != "coverage" or not classes:
        raise ValueError("expected a Cobertura coverage report with source files")
    files = {}
    for cls in classes:
        path = inside(source_root, cls.get("filename")).relative_to(root).as_posix()
        entries = files.setdefault(path, {})
        for line in cls.findall("./lines/line"):
            number = int(line.get("number", "0"))
            hits = int(line.get("hits", "-1"))
            if number <= 0 or hits < 0:
                raise ValueError(f"invalid coverage counts for {path}")
            entries[number] = max(entries.get(number, 0), hits)
    evidence, issues = {}, []
    executed_lines = sum(
        1
        for path, readings in files.items()
        if applies(check, path) and (root / path).is_file()
        for hits in readings.values()
        if hits > 0
    )
    if not executed_lines:
        issues.append("Coverage report contains no executed lines within applies_to")
    for path, ranges in changes.items():
        if path not in files:
            issues.append(f"{path} absent from coverage report")
            continue
        measured = {
            n: hits
            for n, hits in files[path].items()
            if ranges is None or any(n in group for group in ranges)
        }
        hit = sorted(n for n, hits in measured.items() if hits)
        missed = sorted(measured.keys() - set(hit))
        evidence[path] = {"hit": hit, "missed": missed}
        if missed:
            issues.append(f"{path} unexecuted lines: {missed}")
    return {
        "status": "failed" if issues else "passed",
        "coverage": evidence,
        "executed_lines_in_scope": executed_lines,
        "detail": "; ".join(issues) or f"{executed_lines} executed lines in scope",
    }


def command(check, root, changed=None, *, env=None):
    if "declaration" in check:
        guard = check["declaration"]
        data = json.loads(
            inside(root, guard["file"]).read_text(encoding="utf-8"),
            object_pairs_hook=unique_keys,
        )
        for key in guard["keys"]:
            data = data.get(key) if isinstance(data, dict) else None
        if data != guard["value"]:
            return {
                "status": "failed",
                "detail": f"Changed declaration in {guard['file']} at {guard['keys']}; review the command before updating the policy",
            }
    cwd = inside(root, check.get("cwd", "."))
    with tempfile.TemporaryDirectory(prefix="repo-quality-") as tmp:
        report = Path(tmp) / (
            "report.json" if check.get("format") == "jest-json" else "report.xml"
        )
        argv = []
        for arg in check["argv"]:
            if arg == "{python}":
                argv.append(sys.executable)
            elif check["kind"] == "test-report":
                argv.append(arg.replace("{report}", str(report)))
            else:
                argv.append(
                    arg.replace("{junit}", str(report)).replace(
                        "{coverage}", str(report)
                    )
                )
        result = execute(argv, cwd, check.get("timeout", 300), env=env)
        if result["status"] == "passed" and check["kind"] in {"junit", "test-report"}:
            try:
                result["tests"] = test_count(report, check, cwd)
                result["detail"] = f"{result['tests']} test case(s) passed"
            except ValueError as e:
                result.update(status="failed", detail=str(e))
        elif result["status"] == "failed" and check["kind"] in {"junit", "test-report"}:
            try:
                test_count(report, check, cwd)
            except ValueError as e:
                result["detail"] += f"; {e}"
        if result["status"] == "passed" and check["kind"] == "coverage":
            try:
                source = inside(root, check.get("source_root", "."))
                result.update(
                    coverage_report(report, source, root, changed or {}, check)
                )
            except (OSError, ET.ParseError, ValueError) as exc:
                result.update(status="failed", detail=f"Coverage report: {exc}")
        return result


def suite_files(cwd, pattern, include_ignored):
    if not glob.has_magic(pattern) and (cwd / pattern).is_dir():
        return []
    if not os.environ.get("GIT_DIR") and not any(
        (folder / ".git").exists() for folder in (cwd, *cwd.parents)
    ):
        return sorted(cwd.glob(pattern))
    args = [
        "git",
        "-c",
        "core.fsmonitor=false",
        "ls-files",
        "--cached",
        "--others",
        "-z",
    ]
    if not include_ignored:
        args.append("--exclude-standard")
    result = subprocess.run(
        [*args, "--", f":(glob){pattern}"], cwd=cwd, capture_output=True, timeout=60
    )
    if result.returncode:
        raise ValueError(
            f"Could not list suite files: {os.fsdecode(result.stderr).strip()}"
        )
    return sorted(
        {cwd / os.fsdecode(name) for name in result.stdout.split(b"\0") if name}
    )


def suite_registration(check, root, policy_checks):
    cwd = inside(root, check.get("cwd", "."))
    template = check["suite_argv"]
    slot = template.index("{suite}")
    commands = defaultdict(list)
    for candidate in policy_checks:
        argv = candidate.get("argv", [])
        if (
            len(argv) == len(template)
            and argv[:slot] == template[:slot]
            and argv[slot + 1 :] == template[slot + 1 :]
            and inside(root, candidate.get("cwd", ".")) == cwd
        ):
            path = cwd / argv[slot]
            if path.is_file():
                commands[path.resolve()].append(candidate["id"])
    registrations = {}
    issues = []
    for path in suite_files(cwd, check["files"], check.get("include_ignored", False)):
        resolved = inside(root, str(path.relative_to(root)))
        if path.is_file():
            suite = path.relative_to(cwd).as_posix()
            ids = commands.get(resolved, [])
            registrations[suite] = ids
            if len(ids) != 1:
                issues.append(
                    f"{suite}: "
                    + (
                        "registered by " + ", ".join(ids)
                        if ids
                        else "missing independent check"
                    )
                )
    if not registrations:
        issues.append(f"no suites matched {check['files']!r}")
    return {
        "status": "failed" if issues else "passed",
        "detail": "; ".join(issues)
        or f"{len(registrations)} suites each have one independent check",
        "registrations": registrations,
    }


def stdout_check(check, root):
    cwd = inside(root, check.get("cwd", "."))
    argv = [sys.executable if arg == "{python}" else arg for arg in check["argv"]]
    expected = check["expected"].encode("utf-8")

    def preview(data):
        text = data[:256].decode("utf-8", errors="backslashreplace")
        return repr(text) + ("…" if len(data) > 256 else "")

    with tempfile.TemporaryFile() as stdout:
        result = execute(argv, cwd, check.get("timeout", 300), stdout_file=stdout)
        if result["status"] != "passed":
            return result
        size = stdout.seek(0, os.SEEK_END)
        stdout.seek(0)
        actual = stdout.read(len(expected) + 1)
        if actual == expected and size == len(expected):
            result["detail"] = f"stdout matched {preview(expected)} ({size} bytes)"
            return result
        stdout.seek(0)
        observation = (
            f"observed {preview(stdout.read(257))} ({size} bytes)"
            if size
            else "missing stdout"
        )
        detail = f"expected {preview(expected)} ({len(expected)} bytes), {observation}"
        if size and min(len(expected), size) >= 256:
            offset = next(
                (i for i, (a, b) in enumerate(zip(actual, expected)) if a != b),
                min(size, len(expected)),
            )
            detail += f"; first difference at byte {offset + 1}"
        result.update(status="failed", detail=detail)
        return result


def junit(check, root):
    if "fixture" not in check:
        return command(check, root)
    cwd = inside(root, check.get("cwd", "."))
    with tempfile.TemporaryDirectory(prefix="quality-fixture-") as directory:
        env = {**os.environ, "QUALITY_FIXTURE_DIR": directory}
        stages = {}

        def hook(name):
            argv = [
                sys.executable if arg == "{python}" else arg
                for arg in check["fixture"][name]
            ]
            try:
                return execute(argv, cwd, check.get("timeout", 300), env=env)
            except (OSError, ValueError) as exc:
                return {"status": "error", "detail": str(exc)}

        try:
            for name in ("prepare", "ready"):
                stages[name] = hook(name)
                if stages[name]["status"] != "passed":
                    result = {
                        **stages[name],
                        "detail": f"Fixture {name}: {stages[name]['detail']}",
                    }
                    break
            else:
                try:
                    result = command(check, root, env=env)
                except (OSError, ValueError) as exc:
                    result = {"status": "error", "detail": str(exc)}
        finally:
            stages["cleanup"] = hook("cleanup")
        cleanup = stages["cleanup"]
        if cleanup["status"] != "passed":
            if result["status"] == "passed":
                result = {
                    **cleanup,
                    "tests": result["tests"],
                    "detail": f"fixture cleanup: {cleanup['detail']}",
                }
            else:
                result["detail"] += f"; fixture cleanup: {cleanup['detail']}"
        result["fixture"] = stages
        return result


def artifact(check, root):
    path = inside(root, check["path"])
    if not path.is_file() or path.stat().st_size == 0:
        return {
            "status": "failed",
            "detail": f"missing or empty artifact: {check['path']}",
        }
    if "sha256" in check:
        digest = hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest() != check["sha256"]:
            return {"status": "failed", "detail": f"SHA-256 mismatch: {check['path']}"}
    return {"status": "passed", "detail": check["path"], "bytes": path.stat().st_size}
