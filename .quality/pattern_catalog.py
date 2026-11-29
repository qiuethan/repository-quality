"""Preview opt-in native lint rules and live assertions without running project code."""

import json
import re
import shlex
from pathlib import Path
from typing import NamedTuple

from checks import unique_keys
from inspection import Sources

JEST = "jest/no-focused-tests"
DISABLE = "eslint-comments/disable-enable-pair"
PROMISE = "@typescript-eslint/no-floating-promises"
CONFLICT = "git/conflict-markers"


class NativeRule(NamedTuple):
    intent: str
    files: str
    mode: str
    accepted: str
    rejected: str
    requires: str


PYTHON = {"PGH004", "S110"}
RULES = {
    CONFLICT: NativeRule(
        "merge-conflicts",
        "Git text files, including extensionless files",
        "block",
        "Keep the resolved text",
        "<<<<<<< HEAD",
        "Git and a comparison revision",
    ),
    JEST: NativeRule(
        "focused-tests",
        "conventional JavaScript and TypeScript test files",
        "block",
        'test("saves", saveTest)',
        'test.only("saves", saveTest)',
        "ESLint 9+ and eslint-plugin-jest; TypeScript tests also need @typescript-eslint/parser.",
    ),
    DISABLE: NativeRule(
        "broad-suppression",
        "JavaScript and TypeScript files",
        "review",
        "/* eslint-disable-next-line no-console */",
        "/* eslint-disable */",
        "ESLint 9+ and @eslint-community/eslint-plugin-eslint-comments; TypeScript files also need @typescript-eslint/parser.",
    ),
    "PGH004": NativeRule(
        "broad-suppression",
        "*.py, *.pyi",
        "review",
        "from .api import *  # noqa: F403",
        "from .api import *  # noqa",
        "Ruff on PATH or in a .venv in this package or a project ancestor.",
    ),
    "S110": NativeRule(
        "hidden-failure",
        "*.py, *.pyi",
        "review",
        "except Exception:\n    raise",
        "except Exception:\n    pass",
        "Ruff on PATH or in a .venv in this package or a project ancestor.",
    ),
    PROMISE: NativeRule(
        "unhandled-async",
        "TypeScript files",
        "review",
        "await save()",
        "save()  // save returns Promise<void>",
        "ESLint 9+, TypeScript, typescript-eslint (or its parser and plugin), and a tsconfig that includes the file.",
    ),
}


def native_evidence(files, scope, rule):
    """A local declaration is a hint. Presets, overrides and CI can change its effect."""
    unknown = {"status": "unverified", "detail": "Native enforcement is unverified."}
    if rule == CONFLICT:
        return {
            "status": "unverified",
            "detail": "Git can check text in any language. Enforcement unverified.",
        }
    if rule in PYTHON:
        try:
            import tomllib
        except ImportError:  # Optional hint on Python 3.9/3.10.
            return unknown
        for name in (".ruff.toml", "ruff.toml", "pyproject.toml"):
            source = scope / name
            if not files.path(source):
                continue
            settings = tomllib.loads(files.read(source))
            if name == "pyproject.toml":
                settings = settings.get("tool", {}).get("ruff", {})
            lint = settings.get("lint", settings)
            for key in ("select", "extend-select"):
                selectors = lint.get(key, [])
                if isinstance(selectors, list) and any(
                    isinstance(s, str) and s and (s == "ALL" or rule.startswith(s))
                    for s in selectors
                ):
                    return {
                        "status": "declared",
                        "detail": f"{source} selects {rule}; effective settings and CI unverified.",
                    }
            break
    else:
        for name in (".eslintrc.json", "package.json"):
            source = scope / name
            if files.path(source):
                config = json.loads(files.read(source))
                if name == "package.json":
                    config = config.get("eslintConfig", {})
                for key in (rule, "@eslint-community/" + rule):
                    value = config.get("rules", {}).get(key)
                    if isinstance(value, list):
                        value = value[0] if value else None
                    if value in (1, 2, "warn", "error"):
                        return {
                            "status": "declared",
                            "detail": f"{source} declares {key} ({value}); effective settings and CI unverified.",
                        }
        for name in (
            "eslint.config.js",
            "eslint.config.cjs",
            "eslint.config.mjs",
            "eslint.config.ts",
            "eslint.config.cts",
            "eslint.config.mts",
            ".eslintrc.js",
            ".eslintrc.cjs",
        ):
            if files.path(scope / name):
                return {
                    "status": "unverified",
                    "detail": f"{scope / name} is executable configuration; inspect the effective native rules.",
                }
    return unknown


def candidate_rules(files, path):
    if not files.path(path):
        return []
    if path.name in {
        "pyproject.toml",
        "requirements.txt",
        "requirements-dev.txt",
        "pytest.ini",
    }:
        return PYTHON
    if path.name != "package.json":
        return []
    data = json.loads(files.read(path))
    deps = {
        k
        for group in ("dependencies", "devDependencies", "peerDependencies")
        for k in data.get(group, {})
    }
    scripts = [v for v in data.get("scripts", {}).values() if isinstance(v, str)]
    rules = []
    if (
        "jest" in deps
        or "jest" in data
        or any(re.search(r"(?:^|\s)jest(?:$|\s)", v) for v in scripts)
    ):
        rules.append(JEST)
    if "eslint" in deps or any(
        re.search(r"(?:^|\s)eslint(?:$|\s)", v) for v in scripts
    ):
        rules.append(DISABLE)
    if files.path(path.parent / "tsconfig.json"):
        rules.append(PROMISE)
    return rules


def unique_id(used, name):
    stem = re.sub(r"[^a-zA-Z0-9_.-]+", "-", name).strip("-")
    result = stem
    index = 2
    while result in used:
        result = f"{stem}-{index}"
        index += 1
    used.add(result)
    return result


def regression_candidate(files, source, checks, used):
    from replay import validate_case

    case = json.loads(files.read(source), object_pairs_hook=unique_keys)
    fixtures = validate_case(case)
    cwd = case.get("cwd", ".")
    existing = next(
        (c for c in checks if c["kind"] == "regression" and Path(c["case"]) == source),
        None,
    )
    missing = [str(p) for p in fixtures if not files.path(p)]
    check = (
        None
        if existing or missing
        else {
            "id": unique_id(used, "regression-" + source.stem),
            "kind": "regression",
            "case": str(source),
        }
    )
    return {
        "id": (existing or check or {}).get("id"),
        "rule": str(source),
        "cwd": cwd,
        "live": {
            "argv": case["argv"],
            "success_contains": case["success_contains"],
        },
        "policy_state": "block" if existing else "not-configured",
        "native_evidence": {
            "status": "unverified",
            "detail": "Live assertion from a project-owned historical regression case.",
        },
        "prerequisites": [shlex.join(cmd) for cmd in case.get("setup", [])]
        + [f"Restore live test fixture {p}" for p in missing],
        "accepted": " + ".join(case["success_contains"]).strip(),
        "rejected": " + ".join(case["failure_contains"]).strip(),
        "replay": ["./quality", "replay", str(source)],
        "edit": {"op": "add", "path": "/checks/-", "value": check} if check else None,
    }


def protected_write_candidate(files, path, checks, used):
    if path.name != "package.json" or not files.path(path.parent / "tsconfig.json"):
        return None
    data = json.loads(files.read(path))
    deps = {
        key
        for group in ("dependencies", "devDependencies", "peerDependencies")
        for key in data.get(group, {})
    }
    if not deps.intersection(
        {"@supabase/supabase-js", "@supabase/postgrest-js", "@supabase/ssr"}
    ):
        return None
    cwd = str(path.parent)
    existing = next(
        (
            c
            for c in checks
            if c["kind"] == "protected-writes"
            and Path(c.get("cwd", ".")) == path.parent
        ),
        None,
    )
    check = existing or {
        "id": unique_id(
            used, "protected-writes" if cwd == "." else f"{cwd}-protected-writes"
        ),
        "kind": "protected-writes",
        "cwd": cwd,
        "fields": ["admin", "is_admin", "isAdmin"],
    }
    return {
        "id": check["id"],
        "intent": "protected-fields",
        "provider": "typescript-program",
        "rule": "supabase/protected-writes",
        "cwd": cwd,
        "file_scope": "all JS/TS sources selected by tsconfig",
        "policy_state": "block" if existing else "not-configured",
        "native_evidence": {
            "status": "unverified",
            "detail": "Supabase dependency detected. Database enforcement requires separate catalog evidence.",
        },
        "prerequisites": ["Project TypeScript compiler and Supabase SDK installed"],
        "accepted": "Construct a row from explicitly permitted fields.",
        "rejected": "Passing an opaque input object or a protected field to a row write.",
        "edit": None
        if existing
        else {"op": "add", "path": "/checks/-", "value": check},
    }


def preview(root, manifests, policy, notes, pack_rules):
    files = Sources(root)
    checks = policy["checks"]
    used = {c["id"] for c in [*checks, *policy.get("bootstrap", [])]}
    configured = {
        (Path(c.get("cwd", ".")), c["rule"]): c
        for c in checks
        if c["kind"] == "anti-pattern"
    }
    rows = []
    candidates = set(configured) | set(pack_rules) | {(Path("."), CONFLICT)}
    for name in manifests:
        try:
            path = Path(name)
            protected = protected_write_candidate(files, path, checks, used)
            if protected:
                rows.append(protected)
            candidates.update(
                (path.parent, rule) for rule in candidate_rules(files, path)
            )
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            notes.append(f"Could not preview anti-pattern rules for {name}: {exc}")
    for scope, rule in sorted(candidates):
        spec = configured.get((scope, rule)) or pack_rules.get((scope, rule))
        adapter = spec.get("checkstyle") if spec else None
        existing = next(
            (
                configured[parent, rule]
                for parent in ((scope,) if adapter else (scope, *scope.parents))
                if (parent, rule) in configured
            ),
            None,
        )
        inherited = existing is not None and Path(existing.get("cwd", ".")) != scope
        if adapter:
            mode = spec["mode"]
            intent = adapter["intent"]
            scope_text = ", ".join(adapter["filenames"])
            accepted, rejected, needs = (
                adapter[k] for k in ("accepted", "rejected", "requires")
            )
            evidence = {
                "status": "unverified",
                "detail": "Checkstyle analyzer declared. Execution unverified.",
            }
            proposed = pack_rules.get((scope, rule))
            if proposed and existing and proposed["checkstyle"] != adapter:
                evidence["detail"] += (
                    " Installed analyzer differs from the pack; the installed policy takes precedence."
                )
        else:
            intent, scope_text, mode, accepted, rejected, needs = RULES[rule]
            try:
                evidence = native_evidence(files, scope, rule)
            except (OSError, ValueError, TypeError, AttributeError) as exc:
                evidence = {
                    "status": "unverified",
                    "detail": f"Could not read native configuration: {exc}",
                }
        label = f"{scope}-{rule}" if scope != Path(".") else rule
        check = None
        if not existing:
            check = {
                "id": unique_id(used, f"lint-{label}"),
                "kind": "anti-pattern",
                "rule": rule,
                "cwd": str(scope),
                "mode": mode,
            }
            if adapter:
                check["checkstyle"] = adapter
        rows.append(
            {
                "id": None if inherited else (existing or check)["id"],
                "covered_by": existing["id"] if inherited else None,
                "intent": intent,
                "provider": "checkstyle" if adapter else "builtin",
                "file_scope": scope_text,
                **({"argv": adapter["argv"]} if adapter else {}),
                "rule": rule,
                "cwd": str(scope),
                "policy_state": existing["mode"] if existing else "not-configured",
                "native_evidence": evidence,
                "prerequisites": [needs],
                "accepted": accepted,
                "rejected": rejected,
                "edit": {"op": "add", "path": "/checks/-", "value": check}
                if check
                else None,
            }
        )
    directory = root / "regressions"
    if directory.is_dir() and directory.resolve() == directory:
        for path in sorted(directory.glob("*.json")):
            source = path.relative_to(root)
            try:
                rows.append(regression_candidate(files, source, checks, used))
            except (OSError, ValueError, TypeError) as exc:
                notes.append(f"Could not preview regression case {source}: {exc}")
    return rows


def render_preview(rows):
    lines = ["Anti-pattern checks (opt in through quality.json):"] if rows else []
    for row in rows:
        lines.extend(
            [
                f"  [{row['cwd']}] {row['rule']} — {row['policy_state']}. {row['native_evidence']['detail']}",
                f"    Accept: {row['accepted']} | Flag: {row['rejected']}",
            ]
        )
        if "intent" in row:
            lines.append(
                f"    --enable-intent {row['intent']} covers {row['file_scope']} in {row['cwd']}"
            )
        if "argv" in row:
            lines.append("    Analyzer: " + shlex.join(row["argv"]))
        for item in row["prerequisites"]:
            lines.append(f"    Requires: {item}")
        if row.get("covered_by"):
            lines.append("    Covered by parent policy check " + row["covered_by"])
        if row["edit"]:
            lines.append("    Select with --enable-check " + row["id"])
            lines.append(
                "    Append to quality.json checks: " + json.dumps(row["edit"]["value"])
            )
        if "replay" in row:
            lines.append("    Live check: " + shlex.join(row["live"]["argv"]))
            lines.append("    Historical proof: " + shlex.join(row["replay"]))
    return lines
