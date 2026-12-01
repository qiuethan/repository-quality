"""Install the checked-in runner without replacing project-owned files."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path

from adoption import adoption
from checks import inside, unique_keys
from defaults import add_defaults, project_definitions, review_evidence
from inspection import Sources, inspect_repo
from integration import integration_preview, probe_enforcement, render_integration
from lizard_adapter import WHEELS
from pattern_catalog import RULES, preview, render_preview
from rule_packs import load_packs
from thin import content_digest, runtime_store, validate_tag

# v0.1.0 uses the same launcher protocol; its module description differs.
V010_LAUNCHER_SHA256 = (
    "57e60ffb3c62cb0994355d0f014ae45978490a033ca3bf0c908b7563109b74d2"
)

FILES = (
    "quality",
    ".quality/runner.py",
    ".quality/defaults.py",
    ".quality/replay.py",
    ".quality/checks.py",
    ".quality/jest_report.py",
    ".quality/metrics.py",
    ".quality/complexity.py",
    ".quality/lizard_adapter.py",
    ".quality/comment_review.py",
    ".quality/feedback.py",
    ".quality/patterns.py",
    ".quality/pattern_catalog.py",
    ".quality/rule_packs.py",
    ".quality/rules.json",
    ".quality/lint-rules.cjs",
    ".quality/changes.py",
    ".quality/boundaries.py",
    ".quality/ts-imports.cjs",
    ".quality/setup.py",
    ".quality/thin.py",
    ".quality/adoption.py",
    ".quality/inspection.py",
    ".quality/source_docs.py",
    ".quality/doc_reader.py",
    ".quality/project_guide.py",
    ".quality/reader.html",
    ".quality/reader_map.py",
    ".quality/reader_map.js",
    ".quality/reader_navigation.py",
    ".quality/ts-docs.cjs",
    ".quality/integration.py",
    ".quality/github_enforcement.py",
    ".quality/workflows.py",
    ".quality/vendor/pyyaml.zip",
    ".quality/vendor/PyYAML-LICENSE",
    *(f".quality/vendor/{name}" for name in WHEELS),
)


def runner_digest(root):
    return content_digest({name: (root / name).read_bytes() for name in FILES})


def install_runtime(origin, pin):
    store = runtime_store()
    destination = store / pin
    if not destination.exists():
        store.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=store) as tmp:
            staged = Path(tmp) / "runtime"
            staged.mkdir(mode=0o700)
            for name in FILES:
                create_file(
                    staged / name, (origin / name).read_bytes(), name == "quality"
                )
            if runner_digest(staged) != pin:
                raise ValueError(
                    "runner changed during installation; retry from a stable checkout"
                )
            try:
                staged.rename(destination)
            except OSError:
                if not destination.is_dir():
                    raise
    if runner_digest(destination) != pin:
        raise ValueError(f"stored runner differs from its pin: {destination}")
    return destination


CHECK_GUIDANCE = "List independent checks with `./quality checks` and run one with `./quality check ID`. Give each responsibility its own ID in `quality.json`."
GUIDE = (
    "# Repository verification\n\nRun `./quality verify` before submitting a change. "
    + CHECK_GUIDANCE
    + "\n"
)
WORKFLOW = """name: Repository quality
on:
  pull_request:
  merge_group:
  workflow_dispatch:
permissions:
  contents: read
jobs:
  verify:
    name: Repository verification
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          fetch-depth: 0
      - uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0 # v7.1.0
        with:
          python-version: '3.12'
      - run: ./quality bootstrap
      - if: github.event_name != 'workflow_dispatch'
        env:
          GH_TOKEN: ${{ github.token }}
          QUALITY_BASE: ${{ github.event.pull_request.base.sha || github.event.merge_group.base_sha }}
        run: ./quality verify --base "$QUALITY_BASE" --summary "$GITHUB_STEP_SUMMARY"
      - if: github.event_name == 'workflow_dispatch'
        env:
          GH_TOKEN: ${{ github.token }}
        run: ./quality verify
"""


def create_file(path, data, executable=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.chmod(tmp, 0o755 if executable else 0o644)
            # Publish only a complete file. A simultaneous init may have won.
            try:
                os.link(tmp, path)
            except FileExistsError:
                if path.is_symlink() or path.read_bytes() != data:
                    raise ValueError(f"file changed during setup: {path}")
        finally:
            tmp.unlink(missing_ok=True)


WORKFLOW_PATH = ".github/workflows/quality.yml"
GUIDE_APPEND = (
    "\n\nRun `./quality verify` before submitting a change. " + CHECK_GUIDANCE + "\n"
).encode()


def managed_path(target, name):
    path = inside(target, name)
    if path != target / name:
        raise ValueError(f"managed path uses a symlink: {name}")
    for parent in path.parents:
        if parent == target:
            break
        if parent.exists() and not parent.is_dir():
            raise ValueError(f"expected a directory at {parent}")
    return path


def update_policy(path, original, selected):
    with ExitStack() as resources:
        if os.name == "posix":
            import fcntl

            current = resources.enter_context(path.open("rb"))
            fcntl.flock(current, fcntl.LOCK_EX)
        else:  # Windows cannot replace an open destination. Delete the lock on close.
            flags = os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_TEMPORARY
            lock = os.open(path.with_name(".quality-policy.lock"), flags)
            resources.callback(os.close, lock)
        # Another init might have replaced the original inode while we waited.
        data = path.read_bytes()
        if data == selected:
            return
        if data != original or path.is_symlink():
            raise ValueError("quality.json changed during setup; preview again")
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as staged:
            temp = Path(staged.name)
            resources.callback(temp.unlink, missing_ok=True)
            staged.write(selected)
            os.chmod(temp, stat.S_IMODE(path.stat().st_mode))
        os.replace(temp, path)


def managed_workflow(target, inventory):
    # Reuse unambiguous tool versions from the project's PR workflows.
    sources = Sources(target)
    choices = {}
    for workflow in inventory["workflows"]:
        if (
            workflow["source"] == WORKFLOW_PATH
            or "pull_request" not in workflow["events"]
        ):
            continue
        for job in workflow["jobs"]:
            for step in job["steps"]:
                if "tool_setup" in step:
                    ref, settings = step["action"], step["tool_setup"]
                    family = ref.split("@")[0]
                    choices.setdefault(family, set()).add(
                        (ref, tuple(sorted(settings.items())))
                    )
    steps, notes = [], []
    for family, variants in sorted(choices.items()):
        if len(variants) != 1:
            notes.append(
                f"Multiple {family} declarations. Supply the intended version for the verifier job."
            )
            continue
        ref, settings = next(iter(variants))
        if any(
            key.endswith("-file") and not sources.path(Path(value))
            for key, value in settings
        ):
            notes.append(
                f"Check the version file for {family} before running the verifier job."
            )
            continue
        steps.append(f"      - uses: {ref}")
        if settings:
            steps.append("        with:")
            steps.extend(
                f"          {key}: {json.dumps(value)}" for key, value in settings
            )
    marker = "      - run: ./quality bootstrap"
    return WORKFLOW.replace(marker, "\n".join([*steps, marker])), notes


def workflow_plan(target, inventory, workflow, alongside=False):
    path = managed_path(target, WORKFLOW_PATH)
    if path.exists():
        if path.read_bytes() in {workflow.encode(), WORKFLOW.encode()}:
            return "installed", "Repository verification workflow already installed"
        return (
            "preserve",
            f"Preserve project-owned {WORKFLOW_PATH}; review verifier integration",
        )
    workflows = inventory["workflows"]
    pr_jobs = [
        job
        for w in workflows
        if {"pull_request", "merge_group"} & set(w["events"])
        for job in w["jobs"]
    ]
    if pr_jobs and (
        not alongside
        or any(
            job["name"] == "Repository verification"
            or any(step.get("verifier") for step in job["steps"])
            for job in pr_jobs
        )
    ):
        return (
            "preserve",
            "Preserve the project's PR workflow and review its verifier integration.",
        )
    known = {target / w["source"] for w in workflows}
    if any(
        p not in known for p in path.parent.glob("*") if p.suffix in {".yml", ".yaml"}
    ):
        return (
            "preserve",
            "An existing workflow requires review before adding a verifier job",
        )
    return "create", f"Create {WORKFLOW_PATH} to run the checked-in policy"


def render_plan(report, dry_run):
    lines = []
    for file in report["files"]:
        if file["action"] == "append":
            verb = "Would append to" if dry_run else "Updated"
        elif file["action"] == "update":
            verb = "Would update" if dry_run else "Updated"
        else:
            verb = "Would create" if dry_run else "Created"
        lines.append(f"{verb} {file['path']}")
    if not lines:
        lines.append("Already installed. No files changed.")
    runtime = report["runtime"]
    if "release" in runtime:
        lines.append(
            f"First use fetches {runtime['release']} for runtime SHA-256 {runtime['sha256']}."
        )
    lines.append(report["ci"]["reason"])
    lines.extend(render_integration(report["ci"]["integration"]))
    lines.append(f"Policy source: {report['policy_source']}. Execution unverified.")
    for group in ("bootstrap", "checks"):
        for c in report["policy"].get(group, []):
            command = " ".join(c.get("argv", [])) or c["kind"]
            lines.append(f"  {group} [{c.get('cwd', '.')}] {c['id']} — {command}")
    lines.append(
        "Required checks: "
        + (
            ", ".join(
                c["id"] for c in report["policy"]["checks"] if c.get("mode") != "review"
            )
            or "none detected. Add a check to quality.json before verifying."
        )
    )
    jobs = {
        (w["source"], j["id"]): j for w in report["ci"]["workflows"] for j in w["jobs"]
    }
    for item in report["discovery"]:
        locations = sorted({s["source"] + "#" + s["job"] for s in item["ci_steps"]})
        details = [item["reason"], *locations, *item["prerequisites"]]
        lines.append(
            f"  {item['decision']} [{item['cwd']}] {item['command']} ({', '.join(details)})"
        )
        if item["decision"] == "existing-ci":
            for ref in item["ci_steps"]:
                job = jobs[ref["source"], ref["job"]]
                step = job["steps"][ref["step"] - 1]
                lines.append(
                    f"    CI step {ref['step']}: " + " → ".join(step["commands"])
                )
                if step.get("env_keys"):
                    lines.append(
                        "    Step environment keys: " + ", ".join(step["env_keys"])
                    )
    for gap in report["gaps"]:
        lines.append(f"  Review {gap['suite']} — {gap['reason']}")
        for candidate in gap.get("possible_ci_suites", []):
            lines.append(
                f"    {candidate['source']}#{candidate['job']} ({candidate['test_file']})"
            )
    lines.extend(render_preview(report["anti_patterns"]))
    lines.extend(report["review"])
    lines.append(
        "Review quality.json, then run ./quality bootstrap and ./quality verify."
    )
    return "\n".join(lines)


@dataclass
class InstallPlan:
    target: Path
    report: dict
    config_bytes: bytes
    updated: bytes | None
    create: dict
    appends: dict


def runtime_files(origin, pin, target, thin, release):
    launcher = (origin / ".quality/thin.py").read_bytes()
    existing = managed_path(target, "quality")
    installed = existing.read_bytes() if existing.is_file() else None
    if (
        installed is not None
        and hashlib.sha256(installed).hexdigest() == V010_LAUNCHER_SHA256
    ):
        launcher = installed
    thin = thin or release is not None or installed == launcher
    contents = (
        {"quality": launcher, ".quality-version": (pin + "\n").encode()}
        if thin
        else {name: (origin / name).read_bytes() for name in FILES}
    )
    if thin and release is None:
        release_file = managed_path(target, ".quality-release")
        if release_file.is_file():
            release = release_file.read_text(encoding="ascii").strip()
    if target != origin or thin or (target / ".quality-version").exists():
        contents[".quality-version"] = (pin + "\n").encode()
    if release is not None:
        contents[".quality-release"] = (validate_tag(release) + "\n").encode()
    return contents, thin, release


def selected_additions(target, manifest, candidates, options, validate, definitions):
    by_id = {row["id"]: row for row in candidates if row["id"]}
    selected = list(options.enable_check)
    for intent in dict.fromkeys(options.enable_intent):
        matches = [r for r in candidates if r.get("intent") == intent]
        if not matches:
            raise ValueError(
                f"no applicable analyzer for intent {intent!r}; inspect the preview or supply a rule pack"
            )
        # Native rules cover descendants. Each custom analyzer has its own working directory.
        for row in matches:
            if row["id"] and (
                row["provider"] == "checkstyle"
                or not any(
                    other["rule"] == row["rule"]
                    and Path(other["cwd"]) in Path(row["cwd"]).parents
                    for other in matches
                )
            ):
                selected.append(row["id"])
    additions = []
    for name in dict.fromkeys(selected):
        if name not in by_id:
            raise ValueError(
                f"unknown candidate {name!r}; use an id from init --dry-run"
            )
        row = by_id[name]
        if row["edit"]:
            additions.append(row["edit"]["value"])
    by_check_id = {c["id"]: c for c in [*manifest["checks"], *additions]}
    for path in options.add_check:
        definitions.append(
            json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)
        )
    for check in definitions:
        validate(
            json.dumps({"version": 1, "checks": [check]}), target, allow_empty=True
        )
        name = check["id"]
        if name in by_check_id:
            if by_check_id[name] != check:
                raise ValueError(f"check {name!r} already has a different definition")
        else:
            additions.append(check)
            by_check_id[name] = check
    return additions


def ci_plan(target, inventory, manifest, thin, probe, workflow):
    if thin:
        ci_action = "preserve"
        reason = "Provision the pinned runtime in CI before integrating the verifier."
        integration = dict(
            status="review",
            hosted_enforcement="unverified",
            candidates=[],
            reason=reason,
        )
    else:
        alongside = any(c["kind"] == "evidence-review" for c in manifest["checks"])
        ci_action, reason = workflow_plan(target, inventory, workflow, alongside)
        integration = integration_preview(inventory, manifest, ci_action)
        if alongside and ci_action == "create" and inventory["workflows"]:
            alternative = integration_preview(inventory, manifest, "preserve")
            if alternative.get("edit"):
                integration["alternative"] = alternative["edit"]
                integration["reason"] += (
                    " The alternative edit can consolidate this job with native CI."
                )

    if probe is not None:
        evidence = probe_enforcement(target, probe)
        integration["enforcement_evidence"] = evidence
        integration["hosted_enforcement"] = evidence["status"]
    return ci_action, reason, integration


def file_edits(target, contents, updated):
    guide = managed_path(target, "AGENTS.md")
    guides = []
    if guide.exists():
        guides.append(guide)
    else:
        contents["AGENTS.md"] = GUIDE.encode()
    readmes = sorted(
        p
        for p in target.iterdir()
        if p.name.lower() == "readme.md" and p.is_file() and not p.is_symlink()
    )
    if readmes:
        guides.append(next((p for p in readmes if p.name == "README.md"), readmes[0]))
    appends = {}
    for path in guides:
        original = path.read_bytes()
        if b"./quality verify" not in original:
            appends[path.name] = original
    create = {}
    for name, data in contents.items():
        path = managed_path(target, name)
        if path.exists():
            if not path.is_file() or path.read_bytes() != data:
                raise ValueError(f"conflict at {name}. Existing file preserved.")
            if name == "quality" and not os.access(path, os.X_OK):
                raise ValueError("existing quality launcher needs execute permission")
        else:
            create[name] = data
    files = [
        {
            "path": name,
            "action": "create",
            "sha256": hashlib.sha256(data).hexdigest(),
            "mode": "0755" if name == "quality" else "0644",
        }
        for name, data in create.items()
    ]
    for name, original in appends.items():
        files.append(
            {
                "path": name,
                "action": "append",
                "text": GUIDE_APPEND.decode(),
                "sha256": hashlib.sha256(original + GUIDE_APPEND).hexdigest(),
            }
        )
    if updated is not None:
        files.append(
            {
                "path": "quality.json",
                "action": "update",
                "sha256": hashlib.sha256(updated).hexdigest(),
            }
        )
    return create, appends, files


def plan_install(origin, pin, target, options, validate):
    target = target.resolve()
    inventory = inspect_repo(target)
    proposed, decisions = adoption(target, inventory)
    contents, thin, release = runtime_files(
        origin, pin, target, options.thin, options.release
    )
    config = managed_path(target, "quality.json")
    if options.config:
        policy_source = "explicit"
        contents["quality.json"] = options.config.read_bytes()
    elif config.exists():
        policy_source = "existing"
    else:
        policy_source = "discovered"
        contents["quality.json"] = (json.dumps(proposed, indent=2) + "\n").encode()
    original = config.read_bytes() if config.exists() else None
    raw = contents.get("quality.json", original)
    if original is not None and raw != original:
        raise ValueError("conflict at quality.json. Existing file preserved.")
    manifest = validate(raw.decode(), target, allow_empty=True)
    notes = list(inventory["review"])
    pack_rules = load_packs(target, options.rule_pack, RULES)
    candidates = preview(target, inventory["manifests"], manifest, notes, pack_rules)
    defaults = policy_source == "discovered" or options.refresh_defaults
    managed = any(c["kind"] == "evidence-review" for c in manifest["checks"])
    definitions = project_definitions(target) if defaults or managed else []
    additions = selected_additions(
        target, manifest, candidates, options, validate, definitions
    )
    if defaults:
        add_defaults(manifest, candidates, additions)
    updated = None
    if additions:
        manifest["checks"].extend(additions)
        data = (json.dumps(manifest, indent=2) + "\n").encode()
        validate(data.decode(), target, allow_empty=True)
        notes = list(inventory["review"])
        candidates = preview(
            target, inventory["manifests"], manifest, notes, pack_rules
        )
        if original is None:
            contents["quality.json"] = data
        else:
            contents.pop("quality.json", None)
            updated = data
    if policy_source != "discovered":
        for item in decisions:
            if item["decision"] in {"required", "bootstrap"}:
                item["decision"] = "candidate"
                item["reason"] += "; effective policy is " + policy_source
    workflow, runtime_notes = managed_workflow(target, inventory)
    ci_action, reason, integration = ci_plan(
        target, inventory, manifest, thin, options.enforcement_probe, workflow
    )
    if ci_action == "create":
        contents[WORKFLOW_PATH] = workflow.encode()
        notes.extend(runtime_notes)
    create, appends, files = file_edits(target, contents, updated)
    report = {
        "version": 1,
        "phase": "init",
        "head": inventory["head"],
        "execution": "unverified",
        "runtime": {"mode": "thin" if thin else "vendored", "sha256": pin},
        "files": files,
        "policy_source": policy_source,
        "policy": manifest,
        "discovery": decisions,
        "ci": {
            "action": ci_action,
            "reason": reason,
            "workflows": inventory["workflows"],
            "integration": integration,
            "hosted_settings_changes": [],
        },
        "gaps": inventory["gaps"],
        "review": notes,
        "anti_patterns": candidates,
    }
    if any(c["kind"] == "evidence-review" for c in manifest["checks"]):
        report["evidence_setup"] = review_evidence(manifest["checks"])
        report["review"].extend(report["evidence_setup"]["missing"].values())
    if not any(c["kind"] == "metrics" for c in manifest["checks"]):
        report["review"].append(
            "No function metrics check configured. For initial discovery, provide checks/measure-functions. For an existing policy, install a metrics check with --add-check."
        )
    if release is not None:
        report["runtime"]["release"] = release
    if ci_action == "preserve" and any(
        c["kind"] in {"anti-pattern", "comment-review", "complexity-review"}
        for c in manifest["checks"]
    ):
        report["review"].append(
            "For changed-line rules in existing PR jobs, fetch the target history and set QUALITY_DIFF_BASE "
            "to the target revision. Use ./quality verify --base REV to also enforce changed-source mappings."
        )
    for check in manifest["checks"]:
        if check["kind"] in {
            "command",
            "junit",
            "test-report",
            "stdout",
        } and not check.get("applies_to"):
            report["review"].append(
                f"Review source paths for {check['id']} before enabling PR verification (--base)."
            )
    return InstallPlan(target, report, raw, updated, create, appends)


def apply_plan(plan):
    if plan.updated is not None:
        update_policy(
            managed_path(plan.target, "quality.json"), plan.config_bytes, plan.updated
        )
    for name, data in plan.create.items():
        create_file(plan.target / name, data, executable=name == "quality")
    for name, original in plan.appends.items():
        with managed_path(plan.target, name).open("r+b") as f:
            if os.name == "posix":
                import fcntl

                fcntl.flock(f, fcntl.LOCK_EX)
            current = f.read()
            if current == original:
                f.write(GUIDE_APPEND)
            elif current != original + GUIDE_APPEND:
                raise ValueError(f"{name} changed during setup; preview again")


def install(origin, pin, target, options, validate):
    """Set up repository checks in an existing checkout.

    The installer inspects the project's test commands and CI configuration, then builds a plan. A dry run shows the proposed policy and file changes so a maintainer can review them.

    Applying the plan adds the launcher and policy. Contributors can then run the same checks locally that the project requires for a change.
    """
    plan = plan_install(origin, pin, target, options, validate)
    if not options.dry_run:
        apply_plan(plan)
    print(
        json.dumps(plan.report, indent=2)
        if options.json
        else render_plan(plan.report, options.dry_run)
    )
