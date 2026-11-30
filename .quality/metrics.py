"""Evaluate measurements from a repository-owned analyzer against reviewed limits."""

import json
import sys
import tempfile
from pathlib import Path

from checks import execute, inside, unique_keys


def counts(value):
    return (
        isinstance(value, dict)
        and bool(value)
        and all(
            isinstance(key, str) and key.strip() and type(n) is int and n >= 0
            for key, n in value.items()
        )
    )


def validate_metrics(check):
    limits = check.get("limits")
    if not counts(limits) or check["argv"].count("{metrics}") != 1:
        raise ValueError(
            f"{check['id']}: require measurement limits and one {{metrics}} argument"
        )
    baseline = check.get("baseline", {})
    if not isinstance(baseline, dict):
        raise TypeError("metrics baseline must contain named subjects")
    for subject, exceptions in baseline.items():
        if (
            not subject.strip()
            or not counts(exceptions)
            or any(
                key not in limits or n <= limits[key] for key, n in exceptions.items()
            )
        ):
            raise ValueError(f"invalid metric allowance for {subject!r}")


def metrics(check, root):
    with tempfile.TemporaryDirectory(prefix="quality-metrics-") as temp:
        path = Path(temp) / "metrics.json"
        replacements = {"{metrics}": str(path), "{python}": sys.executable}
        args = [replacements.get(arg, arg) for arg in check["argv"]]
        result = execute(
            args, inside(root, check.get("cwd", ".")), check.get("timeout", 300)
        )
        if result["status"] != "passed":
            return result
        if not path.is_file():
            raise ValueError("missing fresh metrics report")
        subjects = json.loads(
            path.read_text(encoding="utf-8"), object_pairs_hook=unique_keys
        )
    if not isinstance(subjects, dict) or not subjects:
        raise ValueError("invalid or empty metrics report")
    limits = check["limits"]
    baseline = check.get("baseline", {})
    issues, debt = [], []
    for name, readings in sorted(subjects.items()):
        if not name.strip() or not counts(readings) or readings.keys() != limits.keys():
            raise ValueError(
                f"{name!r}: expected numeric measurements for {', '.join(limits)}"
            )
        for key, value in readings.items():
            ceiling = baseline.get(name, {}).get(key, limits[key])
            if value > ceiling:
                issues.append(f"{name}: {key} {value} exceeds {ceiling}")
            elif key in baseline.get(name, {}):
                if value < ceiling:
                    issues.append(
                        f"{name}: lower the {key} allowance from {ceiling} to {value}, or remove it if within limit"
                    )
                else:
                    debt.append(f"{name}: {key} {value} (target {limits[key]})")
    for name in sorted(baseline.keys() - subjects.keys()):
        issues.append(
            f"{name}: baseline subject absent; review the report or remove the allowance"
        )
    detail = "; ".join(issues) if issues else f"{len(subjects)} subjects measured"
    if debt:
        detail += ". Existing allowances: " + "; ".join(debt)
    return dict(
        result,
        status="failed" if issues else "passed",
        detail=detail,
        measured=len(subjects),
        violations=issues,
        allowances=debt,
    )
