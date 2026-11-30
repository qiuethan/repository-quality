"""Select applicable checks and describe project evidence that still needs an owner."""

import json
from pathlib import Path

from checks import unique_keys
from inspection import Sources
from pattern_catalog import unique_id

# Each entry describes the input needed to make a project-specific check meaningful.
EVIDENCE = {
    "behavior": "Identify an assertion of project behavior in a check or test report.",
    "named-tests": "Identify required test cases in a JUnit or test-report check.",
    "end-to-end": "Supply a user journey, its fixture or equivalent setup, and expected outcome.",
    "coverage": "Supply a coverage producer and its source scope.",
    "source-mapping": "Map a project check to the files it verifies using applies_to.",
    "architecture": "Name a dependency boundary and the imports it forbids.",
    "function-metrics": "Provide checks/measure-functions or a metrics producer and limits.",
    "suite-registration": "Identify suite files and their individual runner.",
    "expected-output": "Specify an observable output and its expected value.",
    "artifact-integrity": "Identify an artifact and its approved digest.",
    "regression": "Supply a regression recipe and its current test fixtures.",
    "historical-replay": "Supply the faulty and fixed revisions and their expected observations.",
    "complexity": "Supply a function complexity producer for the project's source files.",
}


CUSTOM_EVIDENCE = {"architecture", "behavior", "end-to-end"}


def evidence_for(check):
    kind = check["kind"]
    features = set(check.get("evidence_for", []))
    simple = {
        "coverage": "coverage",
        "imports": "architecture",
        "metrics": "function-metrics",
        "suite-registration": "suite-registration",
        "stdout": "expected-output",
        "regression": "regression",
        "historical-replay": "historical-replay",
        "complexity-review": "complexity",
    }
    if kind in simple:
        features.add(simple[kind])
    if kind in {"junit", "test-report", "regression", "stdout"}:
        features.add("behavior")
    if check.get("applies_to") or kind == "imports":
        features.add("source-mapping")
    if check.get("required_cases"):
        features.add("named-tests")
    if kind == "junit" and check.get("fixture") and check.get("required_cases"):
        features.add("end-to-end")
    if kind == "artifact" and check.get("sha256"):
        features.add("artifact-integrity")
    return features


def review_evidence(checks):
    supplied = {key for check in checks for key in evidence_for(check)}
    missing = {key: reason for key, reason in EVIDENCE.items() if key not in supplied}
    return {
        "status": "warning" if missing else "passed",
        "missing": missing,
        "detail": ("Missing project evidence. " + " ".join(missing.values()))
        if missing
        else "All project evidence categories have a configured producer.",
    }


def project_definitions(root):
    directory = root / "quality-checks"
    if directory.is_symlink():
        raise ValueError("quality-checks must be a project-owned directory")
    sources = Sources(root)
    return [
        json.loads(sources.read(path.relative_to(root)), object_pairs_hook=unique_keys)
        for path in sorted(directory.glob("*.json"))
    ]


def add_defaults(manifest, candidates, additions):
    checks = [*manifest["checks"], *additions]
    used = {c["id"] for c in [*checks, *manifest.get("bootstrap", [])]}

    def add(check):
        spec = dict(check, id=unique_id(used, check["id"]))
        additions.append(spec)
        checks.append(spec)

    for row in candidates:
        if not row["edit"]:
            continue
        check = row["edit"]["value"]
        if check["kind"] == "anti-pattern":
            scope = Path(check["cwd"])
            if any(
                c["kind"] == "anti-pattern"
                and c["rule"] == check["rule"]
                and (
                    Path(c.get("cwd", ".")) == scope
                    or (
                        "checkstyle" not in check
                        and Path(c.get("cwd", ".")) in scope.parents
                    )
                )
                for c in checks
            ):
                continue
            if check["mode"] == "block":
                check = dict(check, on_incomplete="warn")
        elif check["kind"] == "regression":
            check = dict(check, on_incomplete="warn")
            if any(
                c["kind"] == "regression" and c["case"] == check["case"] for c in checks
            ):
                continue
        elif any(c["kind"] == check["kind"] for c in checks):
            continue
        add(check)
    recipes = {c["case"] for c in checks if c["kind"] == "regression"}
    recipes.update(row["rule"] for row in candidates if "replay" in row)
    for case in sorted(recipes):
        if not any(c["kind"] == "regression" and c["case"] == case for c in checks):
            add(
                {
                    "id": "regression-" + Path(case).stem,
                    "kind": "regression",
                    "case": case,
                    "on_incomplete": "warn",
                }
            )
        if not any(
            c["kind"] == "historical-replay" and c["case"] == case for c in checks
        ):
            add(
                {
                    "id": "replay-" + Path(case).stem,
                    "kind": "historical-replay",
                    "case": case,
                    "on_incomplete": "warn",
                }
            )
    for spec in (
        {
            "id": "comments",
            "kind": "comment-review",
            "mode": "review",
            "filenames": ["*"],
            "prefixes": ["# ", "// ", "-- ", "; ", "% "],
        },
        {"id": "project-evidence", "kind": "evidence-review", "mode": "review"},
        {"id": "merge-protection", "kind": "hosting-review", "mode": "review"},
    ):
        if not any(c["kind"] == spec["kind"] for c in checks):
            add(spec)
