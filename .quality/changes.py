"""Describe worktree changes against a Git merge base, relative to the policy directory."""

import ast
import hashlib
import json
import os
import re
import subprocess
import tempfile
from collections import Counter
from pathlib import PurePosixPath

from checks import applies
from rule_packs import adapter_applies
from setup import FILES

INFRASTRUCTURE = {
    *FILES,
    "quality.json",
    ".quality-version",
    ".quality-release",
    ".github/workflows/quality.yml",
}

CODE_EXTENSIONS = {
    ".py",
    ".pyi",
    ".js",
    ".jsx",
    ".cjs",
    ".mjs",
    ".ts",
    ".tsx",
    ".cts",
    ".mts",
    ".c",
    ".h",
    ".cc",
    ".cpp",
    ".hpp",
    ".cu",
    ".go",
    ".rs",
    ".java",
    ".kt",
    ".swift",
    ".rb",
    ".cs",
    ".sh",
    ".bash",
    ".sql",
    ".vue",
    ".svelte",
    ".ipynb",
}
HUNK = re.compile(rb"^@@ -[0-9]+(?:,[0-9]+)? \+(\d+)(?:,(\d+))? @@", re.MULTILINE)


class ComparisonBaseError(ValueError):
    """A revision or its merge base is unavailable for PR verification."""


def git(root, *args, env=None, stdout=subprocess.PIPE):
    try:
        proc = subprocess.run(
            ["git", "--literal-pathspecs", "-C", str(root), *args],
            stdout=stdout,
            stderr=subprocess.PIPE,
            env=env,
            timeout=60,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError("Git command timed out") from exc
    if proc.returncode:
        raise ValueError(
            proc.stderr.decode(errors="replace").strip() or "Git command failed"
        )
    return proc.stdout


def tracked_state(root):
    head = git(root, "rev-parse", "--verify", "HEAD").decode().strip()
    state = {"HEAD": head}
    for label, options in (("index", ["--cached"]), ("working tree", [])):
        with tempfile.TemporaryFile() as patch:
            git(
                root,
                "--no-optional-locks",
                "diff",
                "--binary",
                "--full-index",
                "--no-ext-diff",
                "--no-textconv",
                "--no-renames",
                "--ignore-submodules=none",
                "--relative",
                *options,
                "--",
                ".",
                stdout=patch,
            )
            patch.seek(0)
            digest = hashlib.sha256()
            for block in iter(lambda: patch.read(65536), b""):
                digest.update(block)
        state[label] = digest.hexdigest()
    return state


def changed_ranges(root, base, file, previous_path=None):
    if file["status"] == "A" and previous_path is None:
        return None  # Every executable line reported for a new file is new.
    patch = git(
        root,
        "diff",
        "--no-ext-diff",
        "--no-textconv",
        "--find-renames" if previous_path else "--no-renames",
        "-U0",
        base,
        "--",
        *([previous_path] if previous_path else []),
        file["path"],
    )
    return [
        range(int(start), int(start) + int(count or 1))
        for start, count in HUNK.findall(patch)
    ]


def test_file(path):
    p = PurePosixPath(path)
    return p.suffix in CODE_EXTENSIONS and (
        p.name.startswith("test_")
        or p.stem.endswith("_test")
        or any(x in p.parts for x in ("tests", "__tests__"))
        or any(x in p.name for x in (".test.", ".spec."))
    )


def python_tests(content):
    try:
        tree = ast.parse(content)
    except (SyntaxError, ValueError):
        return None
    tests = {}

    def collect(body, prefix):
        for node in body:
            if isinstance(node, ast.ClassDef):
                collect(node.body, prefix + node.name + ".")
            if isinstance(
                node, (ast.FunctionDef, ast.AsyncFunctionDef)
            ) and node.name.startswith("test"):
                decorators = [
                    ast.unparse(d).split("(")[0].split(".")[-1]
                    for d in node.decorator_list
                ]
                tests[prefix + node.name] = any(
                    d in {"skip", "skipif", "skipIf", "skipUnless"} for d in decorators
                )

    collect(tree.body, "")
    return tests


def review_changes(root, base, files, policy):
    review = []
    cases = {
        c["case"]
        for c in policy["checks"]
        if c["kind"] in {"regression", "historical-replay"}
    }
    for file in files:
        path, status = file["path"], file["status"]
        if path in INFRASTRUCTURE:
            review.append(f"Verifier infrastructure changed: {path}")
        if path in cases:
            review.append(
                f"Regression case changed: {path}. Review its command, fixtures and expected output."
            )
        if path == "quality.json" and status == "M":
            raw = git(root, "show", f"{base}:./quality.json")
            try:
                old_policy = json.loads(raw)
                previous = {c["id"]: c for c in old_policy["checks"]}
            except (ValueError, TypeError, KeyError):
                review.append(
                    "Could not compare required checks in the previous policy"
                )
                continue
            if old_policy.get("unmapped_source", "block") != policy.get(
                "unmapped_source", "block"
            ):
                review.append(
                    "Unmapped source policy changed. Review when an unverified source change can pass."
                )
            if old_policy.get("non_source_paths", []) != policy.get(
                "non_source_paths", []
            ):
                review.append(
                    "Source mapping exclusions changed. Review non_source_paths in quality.json."
                )
            current = {c["id"]: c for c in policy["checks"]}
            for name, old in previous.items():
                if name not in current:
                    review.append(f"Required check removed: {name}")
                elif old != current[name]:
                    new = current[name]
                    detail = "definition changed"
                    if old.get("kind") != new["kind"]:
                        detail = f"kind changed from {old.get('kind')} to {new['kind']}"
                    elif (
                        new["kind"] == "anti-pattern" and old.get("mode") != new["mode"]
                    ):
                        detail = f"{new['rule']} changed from {old.get('mode')} to {new['mode']}"
                    elif old.get("sha256") and "sha256" not in new:
                        detail = "pinned digest removed"
                    elif (
                        new["kind"] == "stdout"
                        and old.get("expected") != new["expected"]
                    ):
                        detail = "expected stdout changed"
                    elif new["kind"] in {"junit", "test-report"}:
                        prior = old.get("required_cases", [])
                        if isinstance(prior, list):
                            for case in prior:
                                if isinstance(case, dict) and case not in new.get(
                                    "required_cases", []
                                ):
                                    review.append(
                                        f"Required test case removed from {name}: "
                                        f"{case.get('classname')!r} / {case.get('name')!r}"
                                    )
                        before, after = (
                            old.get("minimum_tests", 1),
                            new.get("minimum_tests", 1),
                        )
                        if isinstance(before, int) and after < before:
                            detail = (
                                f"minimum test count lowered from {before} to {after}"
                            )
                    elif new["kind"] == "imports" and old.get(
                        "baseline", []
                    ) != new.get("baseline", []):
                        prior = old.get("baseline", [])
                        if isinstance(prior, list):
                            before = Counter(
                                json.dumps(e, sort_keys=True) for e in prior
                            )
                            after = Counter(
                                json.dumps(e, sort_keys=True)
                                for e in new.get("baseline", [])
                            )
                            for label, delta in (
                                ("added", after - before),
                                ("removed", before - after),
                            ):
                                for entry, count in sorted(delta.items()):
                                    review.append(
                                        f"Import baseline {label} for {name} ({count}): {entry}"
                                    )
                    review.append(f"Required check {name}: {detail}")
        if not test_file(path):
            continue
        if status == "D":
            review.append(f"Test file removed: {path}")
        elif path.endswith(".py") and not (root / path).is_symlink():
            previous = (
                {}
                if status == "A"
                else python_tests(git(root, "show", f"{base}:./{path}"))
            )
            current = python_tests((root / path).read_bytes())
            if current is None or previous is None:
                review.append(f"Could not compare test declarations: {path}")
                continue
            for name in sorted(previous.keys() - current.keys()):
                review.append(f"Test removed or renamed: {path}::{name}")
            for name, skipped in current.items():
                if skipped and not previous.get(name):
                    review.append(f"Skip decorator added: {path}::{name}")
    return review


def extensionless_script(path):
    if path.suffix or path.is_symlink() or not path.is_file() or path.resolve() != path:
        return False
    with path.open("rb") as stream:
        return stream.read(2) == b"#!"


def compare(root, requested, policy, *, pr_report=True):
    try:
        oid = git(
            root, "rev-parse", "--verify", "--end-of-options", requested + "^{commit}"
        ).strip()
        base = git(root, "merge-base", oid.decode(), "HEAD").decode().strip()
    except (OSError, ValueError) as exc:
        raise ComparisonBaseError(
            f"Could not resolve comparison base {requested!r}: {exc}"
        ) from exc
    raw = git(
        root,
        "diff",
        "--no-ext-diff",
        "--name-status",
        "--relative",
        "--no-renames",
        "-z",
        base,
        "--",
        ".",
    ).split(b"\0")[:-1]
    paths = {
        os.fsdecode(path): status.decode() for status, path in zip(raw[::2], raw[1::2])
    }
    for path in git(
        root, "ls-files", "--others", "--exclude-standard", "-z", "--", "."
    ).split(b"\0"):
        if path:
            paths.setdefault(os.fsdecode(path), "A")
    files = [{"path": p, "status": s, "checks": []} for p, s in sorted(paths.items())]
    if pr_report:
        for file in files:
            if file["status"] != "D" and extensionless_script(root / file["path"]):
                file["extensionless_script"] = True
    coverage = [c for c in policy["checks"] if pr_report and c["kind"] == "coverage"]
    ranges = {
        f["path"]: changed_ranges(root, base, f)
        for f in files
        if f["status"] != "D" and any(applies(c, f["path"]) for c in coverage)
    }
    return {
        "base": base,
        "files": files,
        "review": review_changes(root, base, files, policy) if pr_report else [],
    }, ranges


# Common non-code formats are reviewable without a source mapping. Unfamiliar
# extensions require an explicit decision, regardless of language.
REVIEW_EXTENSIONS = frozenset(
    [
        ".md",
        ".rst",
        ".txt",
        ".json",
        ".yml",
        ".yaml",
        ".toml",
        ".lock",
        ".csv",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".svg",
        ".ico",
        ".pdf",
        ".zip",
    ]
)


def associate(changes, checks, results, non_source_paths=()):
    scanned = {
        c["id"]: {
            str(PurePosixPath(c.get("root", ".")) / p) for p in r.get("files", [])
        }
        for c, r in zip(checks, results)
        if c["kind"] == "imports"
    }
    gaps = []
    adapters = [c for c in checks if c["kind"] == "anti-pattern" and "checkstyle" in c]
    for file in changes["files"]:
        path = file["path"]
        file_path = PurePosixPath(path)
        suffix = file_path.suffix.lower()
        is_source = (
            (bool(suffix) or file.get("extensionless_script", False))
            and suffix not in REVIEW_EXTENSIONS
            and not any(file_path.is_relative_to(p) for p in non_source_paths)
        )
        is_source = is_source or any(adapter_applies(file_path, c) for c in adapters)
        measured = []
        coverage_missing = False
        for check, result in zip(checks, results):
            name = check["id"]
            if (
                applies(check, path)
                or path in scanned.get(name, ())
                or (
                    check["kind"] == "artifact"
                    and PurePosixPath(check["path"]) == PurePosixPath(path)
                )
            ):
                file["checks"].append(name)
                if check["kind"] == "coverage":
                    data = result.get("coverage", {}).get(path)
                    if data is None:
                        coverage_missing = True
                    else:
                        measured.append(data)
        if is_source and file["status"] != "D":
            if not file["checks"] and path not in INFRASTRUCTURE:
                gaps.append(path)
            if coverage_missing:
                file["line_coverage"] = "missing evidence"
            elif any(d["missed"] for d in measured):
                file["line_coverage"] = "missed lines"
            elif any(d["hit"] for d in measured):
                file["line_coverage"] = "executed"
            elif measured:
                file["line_coverage"] = "no executable changes reported"
            else:
                file["line_coverage"] = "unmeasured"
    changes["unmapped"] = gaps


def finding_line(finding):
    return f"{finding['path']}:{finding['line']} {finding['rule']} — {finding['message']} Example: {finding['accepted']}"


def check_diagnostics(results):
    return [
        f"  {result['id']} {result['status']}: {result['detail']!r}"
        for result in results
        if result["status"] not in {"passed", "warning"}
    ]


def render(changes, results):
    statuses = {r["id"]: r["status"] for r in results}
    lines = [f"Changes since {changes['base'][:12]}"]
    lines.extend(check_diagnostics(results))
    for result in results:
        if result["kind"] in {"anti-pattern", "comment-review", "complexity-review"}:
            count = result.get("files_selected")
            scope = (
                "file selection unavailable"
                if count is None
                else (f"{count} changed {'file' if count == 1 else 'files'} selected")
            )
            lines.append(f"  {result['id']}: {scope}")
    for file in changes["files"]:
        path = file["path"]
        checks = ", ".join(f"{name} ({statuses[name]})" for name in file["checks"])
        coverage = (
            f"; line coverage {file['line_coverage']}"
            if "line_coverage" in file
            else ""
        )
        lines.append(
            f"  {file['status']} {path!r} — {checks or 'no mapped check'}{coverage}"
        )
    for result in results:
        if result["status"] == "warning":
            lines.append(f"  {result['id']} {result['status']}: {result['detail']!r}")
        if result["status"] == "passed":
            lines.extend(
                f"  {result['id']} allowance: {item}"
                for item in result.get("allowances", [])
            )
        lines.extend("  " + finding_line(f) for f in result.get("findings", []))
        for path, evidence in result.get("coverage", {}).items():
            lines.append(
                f"  {path!r} hit lines {evidence['hit']}, missed lines {evidence['missed']}"
            )
    lines.extend(f"  UNMAPPED source: {p!r}" for p in changes["unmapped"])
    lines.extend(f"  Review: {finding!r}" for finding in changes["review"])
    return "\n".join(lines)
