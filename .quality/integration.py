"""Preview a direct verifier step in an existing GitHub Actions job."""

import json
import shlex
import subprocess
import sys
from pathlib import Path

from adoption import native_argv
from checks import unique_keys
from workflows import DIFF_BASE_ENV

ENFORCEMENT_RULES = (
    "verification",
    "independent_review",
    "code_owner_review",
    "fresh_approval",
)


def probe_enforcement(target, probe):
    argv = (
        [sys.executable, str(Path(__file__).with_name("github_enforcement.py"))]
        if probe == "github"
        else [str(Path(probe).resolve())]
    )
    try:
        run = subprocess.run(
            argv, cwd=target, capture_output=True, text=True, timeout=45
        )
        if run.returncode:
            return {
                "status": "unverified",
                "detail": f"Enforcement probe exited {run.returncode}.",
            }
        evidence = json.loads(run.stdout, object_pairs_hook=unique_keys)
        if not isinstance(evidence, dict):
            raise ValueError("expected a JSON object")
        rules = evidence.get("rules")
        if (
            not isinstance(evidence.get("target"), str)
            or not evidence["target"].strip()
        ):
            raise ValueError("missing host target")
        if not isinstance(rules, dict) or set(rules) != set(ENFORCEMENT_RULES):
            raise ValueError("missing or unexpected merge rule")
        if any(
            value is not None and type(value) is not bool for value in rules.values()
        ):
            raise ValueError("merge rule values must be true, false, or null")
        if not isinstance(evidence.get("detail", ""), str):
            raise ValueError("expected text detail")
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        return {"status": "unverified", "detail": str(exc)}
    status = "confirmed" if all(rules.values()) else "unverified"
    if False in rules.values():
        status = "incomplete"
    return {
        "status": status,
        "target": evidence["target"],
        "rules": rules,
        "detail": evidence.get("detail", ""),
    }


def review_hosting(check, root):
    probe = root / check["probe"] if "probe" in check else "github"
    evidence = probe_enforcement(root, probe)
    pending = [
        name for name, value in evidence.get("rules", {}).items() if value is not True
    ]
    detail = f"Hosted merge protection {evidence['status']}. {evidence['detail']}"
    if pending:
        detail += " Confirm " + ", ".join(pending) + "."
    return {
        "status": "passed" if evidence["status"] == "confirmed" else "warning",
        "detail": detail,
        "evidence": evidence,
    }


def command_key(cwd, argv):
    if argv == ["npm", "test"]:
        argv = ["npm", "run", "test"]
    return cwd, shlex.join(argv)


def job_candidate(workflow, job, checks):
    required = [
        command_key(c.get("cwd", "."), argv) if (argv := native_argv(c)) else None
        for c in checks
    ]
    matches = []
    launchers = []
    for step in job["steps"]:
        if step.get("verifier"):
            launchers.append(step)
        for command in step.get("commands", []):
            key = command_key(step["cwd"], shlex.split(command))
            if key in required:
                matches.append((step, key))
        if "wrapped_command" in step:
            key = command_key(step["cwd"], step["wrapped_command"])
            if key in required:
                matches.append((step, key))
    if not matches and not launchers:
        return None

    steps = launchers or [step for step, _ in matches]
    indices = [s["index"] for s in steps]
    reasons = []
    if job["conditional"] or job["needs"]:
        reasons.append("This job can be skipped by a condition or prerequisite job.")
    if job["allows_failure"]:
        reasons.append("The job allows failure. Review its continue-on-error setting.")
    if job["strategy"] or not job["standard_runner"]:
        reasons.append(
            "Confirm the runner environment and any job strategy before replacing steps."
        )
    if "${{" in job["name"]:
        reasons.append("The job display name requires evaluation for this revision.")
    if {"paths", "paths-ignore", "types"} & set(
        workflow["event_filters"].get("pull_request", [])
    ):
        reasons.append("The workflow limits which pull requests trigger this job.")
    if "pull_request_target" in workflow["events"]:
        reasons.append("This workflow also runs in the pull_request_target context.")
    checkouts = [s for s in job["steps"][: indices[0] - 1] if "default_checkout" in s]
    if len(checkouts) != 1 or not checkouts[0]["default_checkout"]:
        reasons.append(
            "Confirm the job checks out the event revision at the workspace root."
        )
    if launchers:
        if len(launchers) != 1 or launchers[0]["verifier"] != "direct":
            reasons.append(
                "The launcher is wrapped, conditional, or outside the repository root. Check its exit status."
            )
    else:
        if [key for _, key in matches] != required or indices != list(
            range(indices[0], indices[-1] + 1)
        ):
            reasons.append(
                "The job does not run the entire policy in one consecutive block in policy order."
            )
        if any(not s["plain_run"] or len(s["commands"]) != 1 for s in steps):
            reasons.append(
                "Replacing these steps would discard step-specific behavior."
            )
        if any("wrapped_command" in s for s in steps):
            reasons.append(
                "A required command appears in a shell pipeline or list. Check which exit status reaches the job."
            )
    return {
        "workflow": workflow["source"],
        "job": job["id"],
        "job_name": job["name"],
        "steps": indices,
        "matched_checks": [
            c["id"]
            for c, key in zip(checks, required)
            if any(key == k for _, k in matches)
        ],
        "events": workflow["events"],
        "event_filters": workflow["event_filters"],
        "status": "review" if reasons else ("declared" if launchers else "candidate"),
        "references_verifier": bool(launchers),
        "reasons": reasons,
    }


def integration_preview(inventory, policy, workflow_action):
    result = {"status": "review", "hosted_enforcement": "unverified", "candidates": []}
    required = [
        c
        for c in policy["checks"]
        if c.get("mode") != "review" and c["kind"] != "anti-pattern"
    ]
    if not required:
        result["reason"] = "Choose the required policy checks first."
        return result
    if workflow_action in {"create", "installed"}:
        result.update(
            status="managed",
            reason="The installer supplies the Repository verification job.",
        )
        return result
    workflows = [w for w in inventory["workflows"] if "pull_request" in w["events"]]
    for workflow in workflows:
        for job in workflow["jobs"]:
            candidate = job_candidate(workflow, job, required)
            if candidate:
                result["candidates"].append(candidate)
    launchers = [c for c in result["candidates"] if c["references_verifier"]]
    eligible = [c for c in result["candidates"] if c["status"] == "candidate"]
    if launchers:
        if len(launchers) == 1 and launchers[0]["status"] == "declared":
            result.update(
                status="declared",
                reason="An existing PR job directly invokes the verifier.",
            )
        else:
            result["reason"] = (
                "Review the existing verifier invocation before adding another."
            )
    elif len(eligible) == 1:
        c = eligible[0]
        result.update(
            status="proposed",
            reason="Replace the matching native steps in place and keep the job's other checks.",
        )
        result["edit"] = {
            "workflow": c["workflow"],
            "workflow_sha256": inventory["sources_sha256"][c["workflow"]],
            "job": c["job"],
            "replace_steps": c["steps"],
            "step": {
                "name": "Verify repository",
                "working-directory": ".",
                "shell": "bash",
                "run": "./quality verify",
            },
        }
        if len(required) < len(policy["checks"]):
            result["edit"]["step"]["env"] = DIFF_BASE_ENV.copy()
            result["reason"] += (
                " Fetch the target history (checkout fetch-depth: 0) so advisory checks can compare revisions."
            )
    elif eligible:
        result["reason"] = "Multiple PR jobs match. Choose the intended status check."
    else:
        result["reason"] = (
            "No single PR job has a replaceable block covering the effective policy."
        )
        pr_sources = {w["source"] for w in workflows}
        result["related_jobs"] = sorted(
            {
                ref["source"] + "#" + ref["job"]
                for check in inventory["checks"]
                for ref in check["ci_steps"]
                if ref["source"] in pr_sources
            }
        )
    return result


def render_integration(plan):
    lines = [f"CI integration preview ({plan['status']}): {plan['reason']}"]
    for c in plan["candidates"]:
        scope = ", ".join(
            event
            + (
                f" (filtered by {', '.join(c['event_filters'][event])})"
                if c["event_filters"].get(event)
                else ""
            )
            for event in c["events"]
            if event in {"pull_request", "merge_group"}
        )
        display = f" ({c['job_name']})" if c["job_name"] != c["job"] else ""
        lines.append(
            f"  {c['workflow']}#{c['job']}{display} [{scope}] — "
            + (", ".join(c["matched_checks"]) or "verifier invocation")
        )
        lines.extend(f"    {reason}" for reason in c["reasons"])
    if plan.get("related_jobs"):
        lines.append(
            "  Jobs referenced by native check declarations: "
            + ", ".join(plan["related_jobs"])
        )
    if "edit" in plan:
        edit = plan["edit"]
        lines.append(
            f"  In {edit['workflow']}#{edit['job']}, replace steps {', '.join(map(str, edit['replace_steps']))} with:"
        )
        step = edit["step"]
        lines.append(f"    - name: {step['name']}")
        lines.extend(
            f"      {k}: {step[k]}" for k in ("working-directory", "shell", "run")
        )
        if "env" in step:
            lines.append("      env:")
            lines.extend(f"        {k}: {v}" for k, v in step["env"].items())
        lines.append(
            "  Replay this step on a known regression and its fix before enabling it."
        )
    if "enforcement_evidence" in plan:
        evidence = plan["enforcement_evidence"]
        lines.append(
            f"  Hosted merge rules {evidence['status']} {evidence.get('target', '')}".rstrip()
        )
        for rule, value in evidence.get("rules", {}).items():
            label = {True: "required", False: "missing", None: "unverified"}[value]
            lines.append(f"    {rule}: {label}")
        if evidence["detail"]:
            lines.append("    " + evidence["detail"])
    else:
        lines.append(
            "  Hosted enforcement unverified. Confirm a failing PR run and its required status in the branch rules."
        )
    return lines
