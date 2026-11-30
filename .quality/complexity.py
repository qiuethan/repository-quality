"""Compare a project's function measurements on both sides of a Git change."""

import json
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

from changes import git
from checks import execute, inside, unique_keys
from rule_packs import matches_filename


def validate_complexity(check):
    threshold = check.get("threshold")
    if type(threshold) is not int or threshold < 1:
        raise ValueError("threshold must be a positive integer")
    for placeholder in ("{inputs}", "{report}"):
        if check["argv"].count(placeholder) != 1:
            raise ValueError(f"complexity-review argv requires one {placeholder}")
    paths = check.get("exclude", [])
    if not isinstance(paths, list):
        raise ValueError("exclude requires a list of relative paths")
    for value in [check.get("cwd", "."), *paths]:
        if (
            not isinstance(value, str)
            or not value
            or Path(value).is_absolute()
            or ".." in Path(value).parts
        ):
            raise ValueError("complexity review scopes require direct relative paths")


def source_pairs(root, check, changes, renames):
    scope = Path(check.get("cwd", "."))
    excluded = [scope / p for p in check.get("exclude", [])]

    def selected(path):
        return (
            path.is_relative_to(scope)
            and not any(path.is_relative_to(e) for e in excluded)
            and matches_filename(path.name, check)
        )

    pairs = []
    for file in changes["files"]:
        name = file["path"]
        target = root / name
        if file["status"] == "D" or not selected(Path(name)):
            continue
        if target.resolve() != target or not target.is_file():
            continue
        old = renames.get(name, name if file["status"] in ("M", "T") else None)
        if old and not selected(Path(old)):
            old = None
        pairs.append((name, old))
    return pairs


def snapshots(root, temp, base, pairs):
    before, after = {}, {}
    for index, (name, old) in enumerate(pairs):
        if old:
            entry = git(root, "ls-tree", "-z", base, "--", old)
            if entry.startswith((b"100644 blob ", b"100755 blob ")):
                source = temp / f"base-{index}" / Path(old).name
                source.parent.mkdir()
                source.write_bytes(git(root, "show", f"{base}:./{old}"))
                before[name] = str(source)
        source = temp / f"work-{index}" / Path(name).name
        source.parent.mkdir()
        source.write_bytes((root / name).read_bytes())
        after[name] = str(source)
    return before, after


def read_measurements(cwd, check, inputs, temp):
    if not inputs:
        return {}
    manifest = temp / "inputs.json"
    report = temp / "report.json"
    manifest.write_text(json.dumps(inputs), encoding="utf-8")
    report.unlink(missing_ok=True)
    placeholders = {
        "{inputs}": str(manifest),
        "{report}": str(report),
        "{python}": sys.executable,
        "{lizard}": str(Path(__file__).with_name("lizard_adapter.py")),
    }
    result = execute(
        [placeholders.get(a, a) for a in check["argv"]], cwd, check.get("timeout", 120)
    )
    if result["status"] != "passed":
        raise ValueError(f"analyzer {result['detail']}: {result['output'][-1200:]}")
    if not report.is_file():
        raise ValueError("analyzer did not write a fresh complexity report")
    data = json.loads(report.read_bytes(), object_pairs_hook=unique_keys)
    if not isinstance(data, dict) or set(data) != set(inputs):
        raise ValueError("complexity report must include every selected file")
    return {path: group_functions(path, rows) for path, rows in data.items()}


def group_functions(path, rows):
    if not isinstance(rows, list):
        raise ValueError(f"{path}: expected a list of functions")
    functions = defaultdict(list)
    for row in rows:
        if (
            not isinstance(row, dict)
            or not isinstance(row.get("name"), str)
            or not row["name"].strip()
            or any(
                type(row.get(k)) is not int or row[k] < 1
                for k in ("line", "complexity")
            )
        ):
            raise ValueError(f"{path}: invalid function measurement")
        functions[row["name"]].append(row)
    return functions


def compare_functions(before, after, threshold):
    findings, ambiguous = [], []
    for path, functions in after.items():
        for name, rows in functions.items():
            old = before.get(path, {}).get(name, [])
            current = sorted(r["complexity"] for r in rows)
            prior_scores = sorted(r["complexity"] for r in old)
            if current[-1] <= threshold or current == prior_scores:
                continue
            if len(rows) > 1 or len(old) > 1:
                ambiguous.append(f"{path}::{name}")
                continue
            score = current[0]
            if prior_scores and score <= prior_scores[0]:
                continue
            prior = prior_scores[0] if prior_scores else None
            findings.append(
                {
                    "rule": "complexity-growth",
                    "path": path,
                    "line": rows[0]["line"],
                    "name": name,
                    "before": prior,
                    "after": score,
                    "threshold": threshold,
                    "message": f"{name}: complexity {prior if prior is not None else 'new'} → {score} (threshold {threshold}).",
                    "accepted": "Keep a necessary decision or simplify the affected function.",
                }
            )
    return findings, ambiguous


def review_complexity(root, check, comparison):
    result = {"mode": "review", "status": "warning", "findings": []}
    try:
        if comparison.error:
            raise ValueError(comparison.error)
        changes = comparison.changes
        result["base"] = changes["base"]
        pairs = source_pairs(root, check, changes, comparison.renames)
        result["files_selected"] = len(pairs)
        cwd = inside(root, check.get("cwd", "."))
        with tempfile.TemporaryDirectory(prefix="quality-complexity-") as directory:
            temp = Path(directory)
            prior, current = snapshots(root, temp, changes["base"], pairs)
            before = read_measurements(cwd, check, prior, temp)
            after = read_measurements(cwd, check, current, temp)
        findings, ambiguous = compare_functions(before, after, check["threshold"])
        result.update(
            findings=findings,
            ambiguous=ambiguous,
            status="warning" if findings or ambiguous else "passed",
            detail=f"{len(findings)} complexity increase(s) above {check['threshold']} across {len(pairs)} changed file(s).",
        )
        if ambiguous:
            result["detail"] += (
                " Could not match repeated function names: " + ", ".join(ambiguous[:8])
            )
    except (OSError, ValueError, RuntimeError) as exc:
        result["detail"] = f"Complexity review incomplete: {exc}"
    return result
