from __future__ import annotations

import argparse
import errno
import hashlib
import html
import json
import os
import re
import shlex
import subprocess
import sys
import time
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
from pathlib import Path

from boundaries import imports, validate_baseline
from changes import (
    ComparisonBaseError,
    associate,
    check_diagnostics,
    compare,
    finding_line,
    render,
    tracked_state,
)
from checks import (
    applies,
    artifact,
    command,
    inside,
    junit,
    stdout_check,
    suite_registration,
    unique_keys,
)
from comment_review import review_comments
from complexity import review_complexity, validate_complexity
from defaults import CUSTOM_EVIDENCE, review_evidence
from integration import review_hosting
from feedback import reruns
from metrics import metrics, validate_metrics
from pattern_catalog import RULES
from patterns import evaluate, renamed_paths
from replay import relative_path, run_live, run_historical
from rule_packs import validate_adapter
from setup import install, install_runtime, runner_digest
from thin import runtime_store

FIELDS = {
    "complexity-review": {
        "cwd",
        "filenames",
        "exclude",
        "mode",
        "argv",
        "threshold",
        "timeout",
    },
    "comment-review": {"cwd", "filenames", "prefixes", "mode"},
    "command": {"argv", "cwd", "timeout", "applies_to", "declaration"},
    "stdout": {"argv", "expected", "cwd", "timeout", "applies_to"},
    "suite-registration": {
        "cwd",
        "files",
        "suite_argv",
        "include_ignored",
        "applies_to",
    },
    "test-report": {
        "format",
        "argv",
        "cwd",
        "timeout",
        "applies_to",
        "minimum_tests",
        "required_cases",
        "declaration",
    },
    "junit": {
        "argv",
        "fixture",
        "cwd",
        "timeout",
        "minimum_tests",
        "named_root_cases",
        "required_cases",
        "applies_to",
    },
    "metrics": {"argv", "cwd", "timeout", "limits", "baseline"},
    "coverage": {"argv", "cwd", "timeout", "applies_to", "source_root"},
    "artifact": {"path", "sha256"},
    "anti-pattern": {"cwd", "rule", "mode", "checkstyle", "on_incomplete"},
    "regression": {"case", "applies_to", "on_incomplete"},
    "historical-replay": {"case", "on_incomplete"},
    "evidence-review": {"mode"},
    "hosting-review": {"mode", "probe"},
    "review-required": {"reason"},
    "test-evidence-review": {"mode", "reason", "cwd"},
    "imports": {"language", "root", "source", "forbid", "baseline"},
}
RUN = {
    "command": command,
    "metrics": metrics,
    "stdout": stdout_check,
    "junit": junit,
    "test-report": command,
    "artifact": artifact,
    "imports": imports,
    "regression": run_live,
    "hosting-review": review_hosting,
    "historical-replay": run_historical,
}


def strings(value):
    return (
        isinstance(value, list)
        and bool(value)
        and all(isinstance(s, str) and s for s in value)
    )


def validate_command(c, root):
    name, kind = c["id"], c["kind"]
    if not strings(c.get("argv")):
        raise ValueError(f"{name}: argv requires a nonempty argument list")
    inside(root, c.get("cwd", "."))
    if kind == "metrics":
        validate_metrics(c)
    if "declaration" in c:
        guard = c["declaration"]
        if (
            not isinstance(guard, dict)
            or guard.keys() != {"file", "keys", "value"}
            or not strings(guard["keys"])
            or not isinstance(guard["value"], str)
        ):
            raise ValueError(f"{name}: invalid JSON declaration")
        inside(root, guard["file"])
    if kind == "stdout":
        if not isinstance(c.get("expected"), str) or not c["expected"]:
            raise ValueError(f"{name}: expected must be nonempty UTF-8 text")
        c["expected"].encode("utf-8")
    if "named_root_cases" in c and type(c["named_root_cases"]) is not bool:
        raise ValueError(f"{name}: named_root_cases must be boolean")
    if kind == "test-report" and (
        c.get("format") not in ("junit", "jest-json")
        or not any("{report}" in a for a in c["argv"])
    ):
        raise ValueError(
            f"{name}: choose a supported test report format (junit, jest-json) and write to {{report}}"
        )
    if kind == "junit" and not any("{junit}" in a for a in c["argv"]):
        raise ValueError(f"{name}: the JUnit command must write to {{junit}}")
    if "fixture" in c:
        fixture = c["fixture"]
        if (
            not isinstance(fixture, dict)
            or set(fixture) != {"prepare", "ready", "cleanup"}
            or not all(strings(argv) for argv in fixture.values())
        ):
            raise ValueError(
                f"{name}: fixture needs prepare, ready, and cleanup argument lists"
            )
        if "required_cases" not in c:
            raise ValueError(f"{name}: name the expected journey in required_cases")
    if "required_cases" in c:
        cases = c["required_cases"]
        if (
            not isinstance(cases, list)
            or not cases
            or any(
                not isinstance(case, dict)
                or case.keys() != {"classname", "name"}
                or not isinstance(case["classname"], str)
                or not isinstance(case["name"], str)
                or not case["name"].strip()
                for case in cases
            )
        ):
            raise ValueError(f"{name}: required_cases needs classname/name pairs")
        if len({(case["classname"], case["name"]) for case in cases}) != len(cases):
            raise ValueError(f"{name}: duplicate required case")
    if kind == "coverage":
        inside(root, c.get("source_root", "."))
        if not any("{coverage}" in a for a in c["argv"]):
            raise ValueError(f"{name}: coverage command must write to {{coverage}}")


def validate_review(c, root):
    name, kind = c["id"], c["kind"]
    inside(root, c.get("cwd", "."))
    if c.get("mode") != "review":
        raise ValueError(f"{name}: {kind} requires review mode")
    if not strings(c.get("filenames")) or any(
        "/" in f or "\\" in f for f in c["filenames"]
    ):
        raise ValueError(f"{name}: specify basename patterns in filenames")
    if kind == "complexity-review":
        validate_command(c, root)
        validate_complexity(c)
    elif not strings(c.get("prefixes")) or any(
        not p.strip() or "\n" in p or "\r" in p for p in c["prefixes"]
    ):
        raise ValueError(f"{name}: specify line comment prefixes")


def validate_check(c, root, seen):
    if not isinstance(c, dict):
        raise TypeError("each check must be an object")
    name, kind = c.get("id"), c.get("kind")
    if (
        not isinstance(name, str)
        or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", name)
        or name in seen
    ):
        raise ValueError(f"invalid or duplicate check id: {name!r}")
    seen.add(name)
    if not isinstance(kind, str) or kind not in FIELDS:
        raise ValueError(f"{name}: unsupported check kind {kind!r}")
    if "evidence_for" in c and (
        not strings(c["evidence_for"])
        or set(c["evidence_for"]) - CUSTOM_EVIDENCE
        or kind not in {"command", "stdout", "test-report", "junit", "regression"}
    ):
        raise ValueError(
            f"{name}: expected project evidence categories on an executable check"
        )
    unexpected = set(c) - {"id", "kind", "evidence_for"} - FIELDS[kind]
    if unexpected:
        raise ValueError(f"{name}: unknown fields: {', '.join(sorted(unexpected))}")
    if "on_incomplete" in c and c["on_incomplete"] != "warn":
        raise ValueError(f"{name}: on_incomplete must be warn")
    for k in ("timeout", "minimum_tests"):
        if k in c and (type(c[k]) is not int or not 1 <= c[k] <= 2**31 - 1):
            raise ValueError(f"{name}: {k} must be a positive integer")
    if "applies_to" in c or kind == "coverage":
        if not strings(c.get("applies_to")):
            raise ValueError(
                f"{name}: applies_to requires paths relative to the policy"
            )
        for scope in c["applies_to"]:
            inside(root, scope)
            if ".." in Path(scope).parts or any(ch in scope for ch in "*?[]"):
                raise ValueError(f"{name}: use literal file or directory scopes")
    if kind in {"command", "junit", "test-report", "coverage", "stdout", "metrics"}:
        validate_command(c, root)
    elif kind in {"comment-review", "complexity-review"}:
        validate_review(c, root)
    elif kind in {"evidence-review", "hosting-review"}:
        if "probe" in c:
            inside(root, c["probe"])
        if c.get("mode") != "review":
            raise ValueError(f"{name}: requires review mode")
    elif kind in {"review-required", "test-evidence-review"}:
        if kind == "test-evidence-review":
            inside(root, c.get("cwd", "."))
            if c.get("mode") != "review":
                raise ValueError(f"{name}: requires review mode")
        if not isinstance(c.get("reason"), str) or not c["reason"].strip():
            raise ValueError(f"{name}: specify the decision needed")
    elif kind == "suite-registration":
        inside(root, c.get("cwd", "."))
        if not isinstance(c.get("include_ignored", False), bool):
            raise ValueError(f"{name}: include_ignored must be a boolean")
        files = c.get("files")
        if (
            not isinstance(files, str)
            or not files
            or files == "."
            or Path(files).is_absolute()
            or ".." in Path(files).parts
        ):
            raise ValueError(f"{name}: files must be a project-relative suite pattern")
        if not strings(c.get("suite_argv")) or c["suite_argv"].count("{suite}") != 1:
            raise ValueError(f"{name}: suite_argv needs one {{suite}} argument")
    elif kind in {"regression", "historical-replay"}:
        relative_path(c.get("case"))
        inside(root, c["case"])
    elif kind == "anti-pattern":
        cwd = c.get("cwd", ".")
        if inside(root, cwd) != root / cwd or ".." in Path(cwd).parts:
            raise ValueError(f"{name}: expected a direct package directory")
        if c.get("mode") not in ("review", "block"):
            raise ValueError(f"{name}: specify review or block mode")
        if "checkstyle" in c:
            validate_adapter(c.get("rule"), c["checkstyle"])
            if c["rule"] in RULES:
                raise ValueError(f"{name}: reserved native rule identifier")
        elif c.get("rule") not in RULES:
            raise ValueError(f"{name}: custom rules need a checkstyle adapter")
    elif kind == "artifact":
        inside(root, c.get("path"))
        if "sha256" in c and (
            not isinstance(c["sha256"], str)
            or not re.fullmatch(r"[a-f0-9]{64}", c["sha256"])
        ):
            raise ValueError(f"{name}: invalid SHA-256")
    else:
        if c.get("language") not in ("python", "typescript"):
            raise ValueError(
                f"{name}: unsupported architecture language {c.get('language')!r}"
            )
        base = inside(root, c.get("root", "."))
        source = inside(base, c.get("source"))
        if "baseline" in c:
            validate_baseline(c, base, source)
        if not strings(c.get("forbid")):
            raise ValueError(f"{name}: specify nonempty forbidden paths")
        for path in c["forbid"]:
            inside(base, path)


def validate(raw, root, allow_empty=False):
    manifest = json.loads(raw, object_pairs_hook=unique_keys)
    if (
        not isinstance(manifest, dict)
        or not {"version", "checks"} <= manifest.keys()
        or manifest.keys()
        - {"version", "checks", "bootstrap", "non_source_paths", "unmapped_source"}
    ):
        raise ValueError(
            "quality.json requires version and checks, with optional bootstrap"
        )
    if type(manifest["version"]) is not int or manifest["version"] != 1:
        raise ValueError("unsupported policy version (expected 1)")
    if manifest.get("unmapped_source", "block") not in ("block", "warn-until-scoped"):
        raise ValueError("unmapped_source must be block or warn-until-scoped")
    exclusions = manifest.get("non_source_paths", [])
    if not isinstance(exclusions, list):
        raise TypeError("non_source_paths must be a list of repository-relative paths")
    for path in exclusions:
        inside(root, path)
        if (
            Path(path) == Path(".")
            or ".." in Path(path).parts
            or any(c in path for c in "*?[]")
        ):
            raise ValueError(
                "non_source_paths requires literal files or directories below the root"
            )
    checks = manifest["checks"]
    if not isinstance(checks, list) or (not checks and not allow_empty):
        raise ValueError("configure at least one required check in quality.json")
    bootstrap = manifest.get("bootstrap", [])
    if not isinstance(bootstrap, list) or any(
        not isinstance(c, dict) or c.get("kind") != "command" for c in bootstrap
    ):
        raise ValueError("bootstrap must be a list of command checks")
    seen = set()
    for c in [*bootstrap, *checks]:
        validate_check(c, root, seen)
    if not allow_empty and all(c.get("mode") == "review" for c in checks):
        raise ValueError(
            "configure at least one required check alongside advisory rules"
        )
    return manifest


def git_state(root):
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--verify", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode:
            return None, None
        status = subprocess.run(
            ["git", "-C", str(root), "status", "--porcelain"],
            capture_output=True,
            timeout=5,
            check=False,
        )
        return proc.stdout.strip(), bool(
            status.stdout
        ) if status.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None, None


def list_checks(root, json_output):
    policy = validate(
        (root / "quality.json").read_text(encoding="utf-8"), root, allow_empty=True
    )
    items = [
        {"id": c["id"], "kind": c["kind"], "role": check_role(c)}
        for c in policy["checks"]
    ]
    if json_output:
        print(json.dumps({"version": 1, "phase": "checks", "checks": items}))
    else:
        if not items:
            print("No verification checks configured in quality.json.")
        for item in items:
            print(f"{item['id']}  {item['role']}  {item['kind']}")


def check_role(check):
    return "advisory" if check.get("mode") == "review" else "required"


def checks_passed(checks, results):
    if [c["id"] for c in checks] != [r.get("id") for r in results]:
        return False
    return all(
        r.get("status") == "passed"
        or (
            r.get("status") == "warning"
            and (c.get("mode") == "review" or c.get("on_incomplete") == "warn")
        )
        for c, r in zip(checks, results)
    )


@contextmanager
def independent_run(root):
    # Descendants inherit this marker. Each checkout has its own key so a monorepo
    # can verify another project and verifier tests can install disposable projects.
    key = "_REPOSITORY_QUALITY_RUNNING_" + hashlib.sha256(os.fsencode(root)).hexdigest()
    if key in os.environ:
        raise ValueError(
            "a policy check must run independently; do not call quality check or verify again in the same project"
        )
    os.environ[key] = "1"
    try:
        yield
    finally:
        del os.environ[key]


@dataclass
class ChangeComparison:
    changes: dict | None = None
    coverage_ranges: dict = field(default_factory=dict)
    lint_ranges: dict = field(default_factory=dict)
    renames: dict = field(default_factory=dict)
    error: str | None = None


def read_comparison(root, base, policy, selected):
    comparison = ChangeComparison()
    needs_diff = any(
        c["kind"] in {"anti-pattern", "comment-review", "complexity-review"}
        for c in selected
    )
    if base is None and not needs_diff:
        return comparison
    revision = (
        base if base is not None else os.environ.get("QUALITY_DIFF_BASE") or "HEAD"
    )
    try:
        comparison.changes, comparison.coverage_ranges = compare(
            root, revision, policy, pr_report=base is not None
        )
        if needs_diff and any(f["status"] == "D" for f in comparison.changes["files"]):
            comparison.renames = renamed_paths(root, comparison.changes["base"])
    except ComparisonBaseError as exc:
        comparison.error = str(exc)
    return comparison


def run_check(root, check, phase, policy_checks, comparison):
    start = time.monotonic()
    try:
        if check["kind"] == "review-required":
            result = {"status": "failed", "detail": check["reason"]}
        elif check["kind"] == "test-evidence-review":
            supplied = any(
                c["kind"] in {"test-report", "junit"}
                and c.get("cwd", ".") == check.get("cwd", ".")
                for c in policy_checks
            )
            result = {
                "status": "passed" if supplied else "warning",
                "detail": "Test report producer configured."
                if supplied
                else check["reason"],
            }
        elif check["kind"] == "evidence-review":
            result = review_evidence(policy_checks)
        elif check["kind"] == "suite-registration":
            result = suite_registration(check, root, policy_checks)
        elif check["kind"] == "anti-pattern":
            result = evaluate(
                root,
                check,
                comparison.changes,
                comparison.lint_ranges,
                comparison.renames,
                comparison.error,
            )
        elif check["kind"] == "complexity-review":
            result = review_complexity(root, check, comparison)
        elif check["kind"] == "comment-review":
            result = review_comments(
                root, check, comparison.changes, comparison.renames, comparison.error
            )
        elif check["kind"] == "coverage":
            scoped = {
                p: lines
                for p, lines in comparison.coverage_ranges.items()
                if applies(check, p)
            }
            result = command(check, root, scoped)
        else:
            result = RUN[check["kind"]](check, root)
    except (OSError, ValueError, SyntaxError) as e:
        result = {"status": "error", "detail": str(e)}
    except Exception as e:
        # A broken evaluator is still one check outcome. Later checks must run.
        result = {"status": "error", "detail": f"{type(e).__name__}: {e}"}
    if (
        phase != "bootstrap"
        and check["kind"] in {"command", "junit", "test-report"}
        and result["status"] == "failed"
        and result.get("output")
    ):
        try:
            suggestions = reruns(root, check, result["output"])
        except (OSError, ValueError, RuntimeError):
            suggestions = []
        if suggestions:
            result["reruns"] = suggestions
    result.update(
        id=check["id"],
        kind=check["kind"],
        duration_ms=round((time.monotonic() - start) * 1000),
    )
    result["role"] = check_role(check)
    if "argv" in check:
        result.update(argv=check["argv"], cwd=check.get("cwd", "."))
    return result


def print_check_result(result, show_findings):
    print(f"  {result['status'].upper()}: {result['detail']}", flush=True)
    if show_findings:
        for finding in result.get("findings", []):
            print("  " + finding_line(finding), flush=True)
    if result.get("output") and result["status"] != "passed":
        print(result["output"], flush=True)
    for hint in result.get("reruns", []):
        cmd = shlex.join(hint["argv"])
        if hint["cwd"] != ".":
            cmd = f"(cd {shlex.quote('./' + hint['cwd'])} && {cmd})"
        print(f"  Focused rerun from repository root: {cmd}", flush=True)


def write_summary(summary_path, report, summary):
    provenance = report["provenance"]
    identity = (
        f"HEAD {report['head'] or 'unavailable'} (dirty: {report['dirty']})\n"
        f"Policy v{provenance['policy_version']} SHA-256 {provenance['policy_sha256']}\n"
        f"Runner SHA-256 {provenance['runner_sha256']}\n"
    )
    with summary_path.open("a", encoding="utf-8") as f:
        f.write("| Check | Result | Role |\n| --- | --- | --- |\n")
        remaining = 100000
        for item in report["checks"]:
            row = f"| `{item['id']}` | {item['status']} | {item['role']} |\n"
            if len(row) > remaining:
                f.write("| Additional results available with `verify --json` | | |\n")
                break
            f.write(row)
            remaining -= len(row)
        f.write("\n")
        # Keep user-controlled paths and check output out of Markdown syntax.
        f.write("<pre>" + html.escape((identity + summary)[:100000]) + "</pre>\n")


def print_result(report, selected_count, json_output):
    phase = report["phase"]
    if json_output:
        print(json.dumps(report, ensure_ascii=False))
    else:
        advisory = [c for c in report["checks"] if c["role"] == "advisory"]
        passed = sum(
            c["status"] == "passed" and c["role"] == "required"
            for c in report["checks"]
        )
        print(
            f"{passed}/{selected_count - len(advisory)} {'bootstrap steps' if phase == 'bootstrap' else 'required checks'} passed."
        )
        pending = [
            c["id"]
            for c in report["checks"]
            if c["role"] == "required" and c["status"] == "warning"
        ]
        if pending:
            print("Required checks with incomplete evidence: " + ", ".join(pending))
        if advisory:
            print(
                f"{sum(c['status'] == 'warning' for c in advisory)}/{len(advisory)} advisory checks need review."
            )
        if phase == "check":
            print(f"Single check {report['checks'][0]['id']}: {report['status']}.")
        elif "changes" in report:
            print(f"PR verification {report['status']}.")
        elif "tracked_writes" in report:
            print(f"Verification {report['status']}.")


def tracked_write_finding(root, before, report):
    write_finding = ""
    try:
        after = tracked_state(root)
        changed = [name for name in before if before[name] != after[name]]
        report["tracked_writes"] = {
            "status": "failed" if changed else "passed",
            "changed": changed,
        }
        if changed:
            write_finding = "Tracked state changed during verification: " + ", ".join(
                changed
            )
    except (OSError, ValueError) as exc:
        write_finding = f"Could not check tracked state after verification: {exc}"
        report["tracked_writes"] = {"status": "error", "detail": write_finding}
    return write_finding


def verify(
    root,
    runner_sha256,
    json_output,
    phase,
    base=None,
    summary_path=None,
    check_writes=False,
    check_id=None,
):
    if summary_path and base is None:
        raise ValueError("--summary requires --base")
    raw = (root / "quality.json").read_bytes()
    policy = validate(raw.decode("utf-8"), root)
    selected = policy.get("bootstrap", []) if phase == "bootstrap" else policy["checks"]
    if phase == "check":
        selected = [c for c in selected if c["id"] == check_id]
        if not selected:
            raise ValueError(
                f"unknown verification check {check_id!r}; run ./quality checks for the available IDs"
            )
    head, dirty = git_state(root)
    report = {
        "version": 1,
        "phase": phase,
        "head": head,
        "dirty": dirty,
        "provenance": {
            "policy_version": policy["version"],
            "policy_sha256": hashlib.sha256(raw).hexdigest(),
            "runner_sha256": runner_sha256,
        },
        "status": "passed",
        "checks": [],
    }
    if check_writes is None:
        check_writes = head is not None
        if not check_writes:
            report["tracked_writes"] = {
                "status": "warning",
                "detail": "Tracked-write evidence requires a Git commit.",
            }
            if not json_output:
                print(report["tracked_writes"]["detail"])
    before = tracked_state(root) if check_writes else None
    comparison = read_comparison(root, base, policy, selected)
    for check in selected:
        if not json_output:
            print(f"Running {check['id']} …", flush=True)
        result = run_check(root, check, phase, policy["checks"], comparison)
        report["checks"].append(result)
        if not json_output:
            print_check_result(result, show_findings=base is None or phase == "check")
        if phase == "bootstrap" and result["status"] != "passed":
            report["not_run"] = [
                {"id": c["id"], "blocked_by": check["id"]}
                for c in selected[len(report["checks"]) :]
            ]
            if not json_output and report["not_run"]:
                print(
                    "  Setup steps not run: "
                    + ", ".join(c["id"] for c in report["not_run"])
                )
            break
    if not checks_passed(selected, report["checks"]):
        report["status"] = "failed"
    write_finding = ""
    if check_writes:
        write_finding = tracked_write_finding(root, before, report)
        if write_finding:
            report["status"] = "failed"
            if not json_output:
                print(write_finding)
    if base is not None:
        changes = comparison.changes
        if comparison.error:
            report.update(
                status="error",
                detail=comparison.error,
                changes={"status": "unavailable", "requested_base": base},
            )
            scope = "the full policy" if phase == "verify" else f"check {check_id}"
            summary = f"{comparison.error}\nRan {scope}. Change and changed-line coverage evidence is unavailable."
            summary = "\n".join([summary, *check_diagnostics(report["checks"])])
        elif phase == "check":
            report["comparison_base"] = changes["base"]
            summary = f"Compared with {changes['base'][:12]}."
        else:
            associate(
                changes,
                selected,
                report["checks"],
                policy.get("non_source_paths", []),
            )
            report["changes"] = changes
            if changes["unmapped"]:
                if policy.get("unmapped_source") == "warn-until-scoped" and not any(
                    c.get("applies_to") or c["kind"] == "imports" for c in selected
                ):
                    changes["mapping_warning"] = (
                        "No project source scopes configured. Supply applies_to to enforce unmapped changes."
                    )
                    changes["review"].append(changes["mapping_warning"])
                else:
                    report["status"] = "failed"
            summary = render(changes, report["checks"])
        if write_finding:
            summary += "\n" + write_finding
        if not json_output:
            print(summary)
        if summary_path:
            write_summary(summary_path, report, summary)
    print_result(report, len(selected), json_output)
    if comparison.error and base is not None:
        return 2
    return 0 if report["status"] == "passed" else 1


def add_docs_parser(sub):
    docs = sub.add_parser("docs", help="open live source documentation in a browser")
    docs.add_argument("file", nargs="?", help="open this project file in the reader")
    docs.add_argument(
        "--no-open",
        action="store_true",
        help="serve the reader without launching a browser",
    )
    docs.add_argument("--symbol", help="focus on a function or class, e.g. Cart.total")
    docs.add_argument(
        "--model",
        help="generate a prose explanation with this model on the local Ollama server",
    )


def argument_parser():
    parser = argparse.ArgumentParser(
        description="Run the verification policy owned by this repository."
    )
    parser.add_argument(
        "--project", type=Path, help="directory containing the project policy"
    )
    parser.add_argument(
        "--pin", help="require this runner SHA-256 before running the policy"
    )
    sub = parser.add_subparsers(dest="action", required=True)
    runtime = sub.add_parser(
        "install-runtime", help="install this runner once for thin repositories"
    )
    runtime.add_argument(
        "--pin", dest="install_pin", help="require a specific runner SHA-256"
    )
    for name, help_text in (
        ("verify", "run the full verification policy"),
        ("checks", "list individually runnable policy checks"),
        ("check", "run one named verification check"),
        ("bootstrap", "prepare project dependencies"),
    ):
        action = sub.add_parser(name, help=help_text)
        action.add_argument("--json", action="store_true", help="emit a JSON report")
        if name == "check":
            action.add_argument(
                "check_id", metavar="ID", help="ID listed by ./quality checks"
            )
        if name in {"verify", "check"}:
            action.add_argument(
                "--check-writes",
                action=argparse.BooleanOptionalAction,
                default=None,
                help="fail if verification changes Git-tracked state",
            )
            action.add_argument(
                "--base", help="compare this checkout with the merge base of a revision"
            )
        if name == "verify":
            action.add_argument(
                "--summary",
                type=Path,
                help="append the change report to a Markdown file",
            )
    init = sub.add_parser("init", help="set up the verifier in another checkout")
    init.add_argument("directory", type=Path, nargs="?")
    init.add_argument(
        "--thin",
        action="store_true",
        help="install a launcher pinned to a shared runtime",
    )
    init.add_argument(
        "--release",
        metavar="TAG",
        help="install a thin launcher that fetches its pinned private release on first use",
    )
    init.add_argument("--config", type=Path, help="use an explicit quality.json")
    init.add_argument(
        "--add-check",
        action="append",
        type=Path,
        default=[],
        metavar="PATH",
        help="install one check from a JSON file alongside existing policy (repeatable)",
    )
    init.add_argument("--dry-run", action="store_true")
    init.add_argument(
        "--refresh-defaults",
        action="store_true",
        help="add applicable defaults to an existing owner policy",
    )
    init.add_argument(
        "--enforcement-probe",
        default="github",
        metavar="github|PATH",
        help="read live merge requirements using GitHub or a trusted probe executable",
    )
    init.add_argument(
        "--enable-intent",
        action="append",
        default=[],
        metavar="NAME",
        help="enable the applicable analyzers for a quality policy (repeatable)",
    )
    init.add_argument(
        "--rule-pack",
        type=Path,
        action="append",
        default=[],
        metavar="PATH",
        help="preview rules from a shared JSON pack (repeatable)",
    )
    init.add_argument(
        "--enable-check",
        action="append",
        default=[],
        metavar="ID",
        help="adopt a candidate shown by the preview (repeatable)",
    )
    init.add_argument("--json", action="store_true", help="emit the installation plan")
    inspect = sub.add_parser(
        "inspect", help="inspect native checks and CI declarations without running them"
    )
    inspect.add_argument("directory", type=Path, nargs="?")
    inspect.add_argument(
        "--json", action="store_true", help="emit the structured inventory"
    )
    add_docs_parser(sub)
    replay = sub.add_parser(
        "replay", help="prove a regression case on a faulty and a fixed Git revision"
    )
    replay.add_argument("case", type=Path, help="project-owned JSON regression recipe")
    replay.add_argument(
        "--repo",
        type=Path,
        help="project directory within a local Git checkout",
    )
    replay.add_argument("--json", action="store_true")
    return parser


def use_shared_runtime(distribution, pin):
    shared = runtime_store() / pin
    if not shared.exists():
        try:
            install_runtime(distribution, pin)
        except OSError as exc:
            if exc.errno not in {errno.EACCES, errno.EPERM, errno.EROFS}:
                raise  # A read-only cache can use the pinned vendored copy.
    if shared.is_dir() and distribution != shared:
        if runner_digest(shared) != pin:
            raise ValueError("shared verification runtime differs from its pin")
        os.execv(
            sys.executable,
            [
                sys.executable,
                "-I",
                str(shared / "quality"),
                "--project",
                str(distribution),
                "--pin",
                pin,
                *sys.argv[1:],
            ],
        )


def validate_runtime_pin(distribution, pin, args):
    project_pin = distribution / ".quality-version"
    installed_pin = (
        project_pin.read_text(encoding="ascii").strip()
        if project_pin.exists()
        else None
    )
    for expected in (installed_pin, args.pin, getattr(args, "install_pin", None)):
        if expected is not None and expected != pin:
            raise ValueError(
                f"runner digest mismatch: expected {expected}, found {pin}"
            )
    if installed_pin and not args.pin and not args.project:
        use_shared_runtime(distribution, pin)


def main(distribution):
    args = argument_parser().parse_args()
    try:
        root = args.project.resolve() if args.project else distribution
        pin = runner_digest(distribution)
        validate_runtime_pin(distribution, pin, args)
        if args.action == "checks":
            list_checks(root, args.json)
            return 0
        if args.action == "install-runtime":
            print(install_runtime(distribution, pin))
            return 0
        if args.action == "docs":
            from doc_reader import serve

            return serve(root, args.file, args.symbol, args.model, not args.no_open)
        if args.action == "replay":
            from replay import render_replay, replay_case

            raw = args.case.read_bytes()
            case = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_keys)
            report = replay_case((args.repo or root).resolve(), case)
            report.update(
                case_sha256=hashlib.sha256(raw).hexdigest(), runner_sha256=pin
            )
            print(
                json.dumps(report, ensure_ascii=False)
                if args.json
                else render_replay(report)
            )
            return 0 if report["status"] == "passed" else 1
        if args.action == "inspect":
            from inspection import inspect_repo, render_inspection

            report = inspect_repo(args.directory or args.project or Path.cwd())
            print(
                json.dumps(report, indent=2) if args.json else render_inspection(report)
            )
            return 0
        if args.action == "init":
            if args.pin and args.project and not (root / ".quality").is_dir():
                args.thin = True
            if (
                args.project
                and not args.release
                and (root / ".quality-release").is_file()
            ):
                args.release = (
                    (root / ".quality-release").read_text(encoding="ascii").strip()
                )
            install(
                distribution,
                pin,
                args.directory or args.project or Path.cwd(),
                args,
                validate,
            )
            return 0
        context = (
            independent_run(root)
            if args.action in {"check", "verify"}
            else nullcontext()
        )
        with context:
            return verify(
                root,
                pin,
                args.json,
                args.action,
                getattr(args, "base", None),
                getattr(args, "summary", None),
                getattr(args, "check_writes", False),
                getattr(args, "check_id", None),
            )
    except (OSError, ValueError, TypeError) as e:
        if getattr(args, "json", False):
            print(
                json.dumps(
                    {"version": 1, "status": "error", "checks": [], "detail": str(e)}
                )
            )
        else:
            print(f"quality: {e}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Verification interrupted.", file=sys.stderr)
        return 130
