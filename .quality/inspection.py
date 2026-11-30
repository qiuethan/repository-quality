"""Static discovery for the inspect command. Everything inspected is repository data."""

import ast
import hashlib
import json
import os
import re
import shlex
import subprocess
from pathlib import Path

from workflows import MANAGERS, package_script, parse_workflow

SKIP_DIRS = {
    "node_modules",
    "vendor",
    "venv",
    "__pycache__",
    "dist",
    "build",
    "target",
    "coverage",
}
NAME = re.compile(
    r"(?:check|lint|typecheck|test|build|eval|verify|format|fix|install)(?:$|[-:])"
)
IGNORE = re.compile(r"--ignore(?:=|\s+)([\w./$()_-]+)")
MASKED = re.compile(
    r"\|\|\s*(?:true\b|echo\b|printf\b|:(?:\s|;|$)|exit\s+0\b)|(?:^|;)\s*(?:true|exit\s+0|set\s+\+e)\s*(?:;|$)"
)
WRITES = re.compile(r"(?:^|\s)--(?:fix|write)(?:[=\s]|$)")
PYTEST_RECIPE = re.compile(
    r"(?:^|&&|;|\()\s*[@+-]?(?:uv\s+run\s+|python3?\s+-m\s+)?pytest\b"
)
TITLES = re.compile(
    r"""^\s*(?:test|it)\(\s*(?:"([^"\n]+)"|'([^'\n]+)')""", re.MULTILINE
)


class Sources:
    def __init__(self, root):
        self.root = root
        self.hashes = {}
        self.notes = []

    def path(self, name):
        path = self.root / name
        # Avoid following any symlink in a repository-controlled source path.
        try:
            resolved = path.resolve()
        except (OSError, RuntimeError):
            return None
        if resolved != path or not path.is_relative_to(self.root):
            return None
        return path if path.is_file() else None

    def read(self, name):
        path = self.path(name)
        if path is None:
            raise ValueError(f"unavailable regular file: {name}")
        with path.open("rb") as file:
            data = file.read(2_000_001)
        if len(data) > 2_000_000:
            raise ValueError(f"source exceeds 2 MB: {name}")
        self.hashes[str(name)] = hashlib.sha256(data).hexdigest()
        return data.decode("utf-8-sig")


def project_folders(root):
    for folder, dirs, files in os.walk(root):
        directory = Path(folder)
        if directory != root and ".git" in dirs + files:
            dirs.clear()
            continue
        dirs[:] = sorted(
            d for d in dirs if not d.startswith(".") and d not in SKIP_DIRS
        )
        yield directory, files


def manifests(root):
    for directory, files in project_folders(root):
        for name in (
            "Makefile",
            "Cargo.toml",
            "package.json",
            "pytest.ini",
            "pyproject.toml",
            "requirements.txt",
            "requirements-dev.txt",
        ):
            if name in files:
                yield (directory / name).relative_to(root)


def make_checks(source, text):
    variables = dict(re.findall(r"^(\w+)\s*:?=\s*([\w./-]+)\s*$", text, re.MULTILINE))
    targets = {}
    current = None
    for line in text.splitlines():
        if line.startswith("\t") and current:
            recipe = line.partition("#")[0].strip()
            if MASKED.search(recipe.lstrip("@+")) or recipe.lstrip("@+").startswith(
                "-"
            ):
                targets[current]["risks"].add("target can suppress a failure")
            if WRITES.search(recipe) or re.search(
                r"\bruff format\b(?![^;&|]*--check)", recipe
            ):
                targets[current]["risks"].add("target can modify source")
            if recipe:
                targets[current]["recipe"] = True
            calls = re.findall(
                r"\$\(MAKE\)\s+(?:--no-print-directory\s+)?([\w.-]+)", recipe
            )
            targets[current]["calls"].extend(calls)
            for call in re.finditer(
                r"(?:^|&&|;)\s*[@+]?(npm)\s+(?:run\s+(?:--if-present\s+)?([\w:.-]+)|(test)\b)",
                recipe,
            ):
                directory = re.search(r"\bcd\s+([^\s;&]+)\s*&&", recipe[: call.end()])
                cwd = directory[1] if directory else "."
                cwd = re.sub(r"\$\((\w+)\)", lambda m: variables.get(m[1], m[0]), cwd)
                targets[current]["packages"].add(
                    ((source.parent / cwd).as_posix(), f"npm run {call[2] or call[3]}")
                )
            invocation = PYTEST_RECIPE.search(recipe)
            if not invocation:
                continue
            for arg in IGNORE.findall(recipe[invocation.end() :]):
                arg = re.sub(r"\$\((\w+)\)", lambda m: variables.get(m[1], m[0]), arg)
                targets[current]["excludes"].add(arg)
        elif line and not line.startswith(("#", "\t")):
            match = re.match(r"^([\w.-]+):(?!=)([^#]*)(?:##?\s*(.*))?$", line)
            current = match[1] if match else None
            if current:
                targets[current] = {
                    "targets": match[2].split(),
                    "excludes": set(),
                    "description": match[3] or "",
                    "risks": set(),
                    "recipe": False,
                    "calls": [],
                    "packages": set(),
                }
    checks = []
    for name, spec in targets.items():
        if not NAME.match(name):
            continue
        pending = [name]
        visited, excludes, risks, packages = set(), set(), set(), set()
        has_recipe = False
        while pending:
            key = pending.pop()
            if key in visited:
                continue
            if key not in targets:
                risks.add("target has an unresolved prerequisite")
                continue
            visited.add(key)
            excludes.update(targets[key]["excludes"])
            risks.update(targets[key]["risks"])
            packages.update(targets[key]["packages"])
            if key in {"fix", "format"}:
                risks.add("target can modify source")
            has_recipe |= targets[key]["recipe"]
            pending.extend(targets[key]["targets"] + targets[key]["calls"])
        if not has_recipe:
            risks.add("target has no identified recipe")
        if re.search(
            r"^(?:-?include\s|\.IGNORE\s*:|\.ONESHELL\s*:)", text, re.MULTILINE
        ):
            risks.add("global Make directives require review")
        kind = (
            "setup"
            if name == "install"
            else "source-changing"
            if name in {"format", "fix"}
            else "review"
            if risks
            else "check"
        )
        checks.append(
            {
                "source": source.as_posix(),
                "cwd": source.parent.as_posix(),
                "command": f"make {name}",
                "kind": kind,
                "description": spec["description"],
                "depends_on": spec["targets"],
                "review_reasons": sorted(risks),
                "package_calls": [
                    {"cwd": cwd, "command": cmd} for cwd, cmd in sorted(packages)
                ],
                "prerequisites": ["make install (declared setup target)"]
                if kind == "check" and "install" in targets
                else [],
                "excludes": sorted(excludes),
            }
        )
    return checks


def package_manager(pkg, source, files):
    for directory in source.parents:
        manifest = directory / "package.json"
        declaration = pkg if manifest == source else {}
        if manifest != source and files.path(manifest):
            declaration = json.loads(files.read(manifest))
        if not isinstance(declaration, dict):
            raise TypeError(f"invalid package manifest: {manifest}")
        explicit = str(declaration.get("packageManager", "")).split("@")[0]
        if explicit:
            return explicit if explicit in MANAGERS else None
        locks = {
            manager
            for lock, manager in (
                ("pnpm-lock.yaml", "pnpm"),
                ("yarn.lock", "yarn"),
                ("bun.lock", "bun"),
                ("bun.lockb", "bun"),
                ("package-lock.json", "npm"),
            )
            if files.path(directory / lock)
        }
        if locks:
            return next(iter(locks)) if len(locks) == 1 else None
    return "npm"


def test_file_details(source, body, scripts, files):
    """Inspect explicit Node test files and literal Jest root prefixes only."""
    try:
        words = shlex.split(body)
    except ValueError:
        return {}
    if words[:2] != ["node", "--test"]:
        return {}
    tests = {}
    for arg in words[2:]:
        if not re.fullmatch(r"[\w./-]+\.(?:js|mjs|cjs|ts|tsx)", arg):
            continue
        name = source.parent / arg
        if not files.path(name):
            continue
        code = files.read(name)
        info = {"titles": [a or b for a, b in TITLES.findall(code)][:8]}
        if ".next/" in code and "build" in scripts:
            info["requires_build"] = True
        tests[arg] = info
    if not tests:
        return {}
    details = {"test_files": tests}
    if scripts.get("test") == "jest":
        for ext in ("js", "cjs", "ts", "mjs"):
            config = source.parent / ("jest.config." + ext)
            if not files.path(config):
                continue
            match = re.search(r"\btestMatch\s*:\s*(\[[^\]]*\])", files.read(config))
            if not match:
                break
            try:
                patterns = ast.literal_eval(match[1])
            except (SyntaxError, ValueError):
                break
            if (
                isinstance(patterns, list)
                and patterns
                and all(
                    isinstance(p, str) and re.match(r"^<rootDir>/[\w.-]+/", p)
                    for p in patterns
                )
            ):
                prefixes = [p.split("/")[1] + "/" for p in patterns]
                for arg, info in tests.items():
                    if not any(Path(arg).as_posix().startswith(p) for p in prefixes):
                        info["outside_default_test_match"] = config.as_posix()
            break
    return details


def node_checks(source, raw, files):
    pkg = json.loads(raw)
    if not isinstance(pkg, dict) or not isinstance(pkg.get("scripts", {}), dict):
        raise TypeError(f"invalid package manifest: {source}")
    manager = package_manager(pkg, source, files)
    if manager is None:
        files.notes.append(f"{source}: review ambiguous or unsupported package manager")
        return []
    scripts = pkg.get("scripts", {})
    cwd = source.parent.as_posix()
    result = []
    for name, body in scripts.items():
        if (
            not NAME.match(name)
            or not re.fullmatch(r"[\w:.-]+", name)
            or not isinstance(body, str)
        ):
            continue
        command = f"{manager} run {name}"
        prereqs = []
        if manager == "npm" and files.path(source.parent / "package-lock.json"):
            prereqs.append("npm ci")
        runtime = source.parent / ".nvmrc"
        if files.path(runtime):
            prereqs.append(f"Node {files.read(runtime).strip()} ({runtime})")
        kind = "setup" if name == "install" else "check"
        reasons = []
        if WRITES.search(body):
            kind = "source-changing"
        if "||" in body or MASKED.search(body):
            reasons.append("fallback or shell exit can mask a failed check")
        if "--watch" in body or "--passWithNoTests" in body:
            reasons.append("watch mode or empty-test success requires review")
        hooks = [hook for hook in ("pre" + name, "post" + name) if hook in scripts]
        reasons.extend(f"review package lifecycle script {h}" for h in hooks)
        if reasons:
            kind = "review"
        details = test_file_details(source, body, scripts, files)
        if any(t.get("requires_build") for t in details.get("test_files", {}).values()):
            prereqs.append(f"{manager} run build")
        # Preserve common tool chains without reproducing arbitrary shell bodies.
        stages = body.split("&&")
        simple = all(
            re.fullmatch(
                r"""\s*(?:next|payload|eslint|tsc|jest|vitest|prettier|node)\b[\w:./* "'-]*""",
                stage,
            )
            and not re.search(
                r"--(?:token|password|secret|key)\b", stage, re.IGNORECASE
            )
            for stage in stages
        )
        if simple and name in {"typecheck", "build"}:
            details["script_body"] = body
        if (
            name == "test"
            and body.strip() == "jest"
            and any(
                isinstance(group, dict)
                and isinstance(group.get("jest"), str)
                and group["jest"].strip()
                for group in (pkg.get("devDependencies"), pkg.get("dependencies"))
            )
        ):
            details["declared_jest"] = True
            details["script_body"] = body
        result.append(
            {
                "source": source.as_posix(),
                "cwd": cwd,
                "command": command,
                "description": f"Run the package-defined {name} script",
                "tool_chain": [s.strip() for s in stages] if simple else [],
                "kind": kind,
                "review_reasons": reasons,
                "prerequisites": prereqs,
                **details,
            }
        )
    return result


def cargo_checks(manifests_by_cwd, workflows, files):
    commands = {cwd: set() for cwd in manifests_by_cwd}
    for workflow in workflows:
        if "pull_request" not in workflow["events"]:
            continue
        for job in workflow["jobs"]:
            for step in job["steps"]:
                if step["cwd"] in commands:
                    commands[step["cwd"]].update(
                        c
                        for c in step.get("commands", [])
                        if c == "cargo test" or c.startswith("cargo test ")
                    )
    checks = []
    for cwd, source in manifests_by_cwd.items():
        if not commands[cwd]:
            files.notes.append(
                f"{source}: review Cargo verification; no literal PR test command found in this directory."
            )
        for cmd in sorted(commands[cwd]):
            flags = set(shlex.split(cmd)[2:])
            reasons = []
            if flags - {
                "--locked",
                "--offline",
                "--frozen",
                "--workspace",
                "--all-targets",
                "--all-features",
            }:
                reasons.append("review Cargo test selection, modes and arguments")
            if len(commands[cwd]) > 1:
                reasons.append("review multiple Cargo suite variants")
            prerequisites = ["Cargo toolchain"]
            lock = next(
                (
                    p / "Cargo.lock"
                    for p in source.parents
                    if files.path(p / "Cargo.lock")
                ),
                None,
            )
            if lock:
                prerequisites.append(str(lock))
            elif flags & {"--locked", "--frozen"}:
                reasons.append("locked Cargo command has no visible Cargo.lock")
            checks.append(
                {
                    "source": source.as_posix(),
                    "cwd": cwd,
                    "command": cmd,
                    "kind": "check",
                    "description": "Run the Cargo test suite declared in PR CI",
                    "prerequisites": prerequisites,
                    "review_reasons": reasons,
                }
            )
    return checks


def ci_connections(checks, workflows):
    by_key = {(c["cwd"], c["command"]): c for c in checks}
    for check in checks:
        check["ci_steps"] = []
    for workflow in workflows:
        for job in workflow["jobs"]:
            for step in job["steps"]:
                for command in step.get("commands", []):
                    words = shlex.split(command)
                    script = package_script(words)
                    canonical = f"{words[0]} run {script}" if script else command
                    check = by_key.get((step["cwd"], canonical))
                    if check is not None:
                        if (
                            step.get("env_keys")
                            or len(step["commands"]) != 1
                            or step.get("conditional")
                            or step.get("allows_failure")
                            or job["services"]
                            or job["conditional"]
                            or job["allows_failure"]
                            or job["needs"]
                            or (
                                words[:2] == ["cargo", "test"]
                                and (
                                    job["env_keys"]
                                    or job["strategy"]
                                    or not job["standard_runner"]
                                )
                            )
                        ):
                            check["ci_context_required"] = True
                        check["ci_steps"].append(
                            {
                                "source": workflow["source"],
                                "job": job["id"],
                                "step": step["index"],
                            }
                        )


def coverage_gaps(checks, workflows, files):
    """Cross-reference literal exclusions and dedicated suites with independent CI jobs."""
    excluded = sorted({(c["cwd"], p) for c in checks for p in c.get("excludes", [])})
    gaps = []
    for directory, pattern in excluded:
        alternatives = []
        for workflow in workflows:
            for job in workflow["jobs"]:
                for step in job["steps"]:
                    if not any(
                        c
                        in {
                            "pytest",
                            "uv run pytest",
                            "python -m pytest",
                            "python3 -m pytest",
                        }
                        or c in {"pytest -q", "uv run pytest -q"}
                        for c in step.get("commands", [])
                    ):
                        continue
                    test = Path(step["cwd"]) / pattern
                    if not test.is_relative_to(directory) or not files.path(test):
                        continue
                    try:
                        tree = ast.parse(files.read(test))
                        titles = [
                            node.name
                            for node in ast.walk(tree)
                            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                            and node.name.startswith("test_")
                        ]
                    except (ValueError, SyntaxError, OSError):
                        titles = []
                    alternatives.append(
                        {
                            "source": workflow["source"],
                            "job": job["id"],
                            "step": step["index"],
                            "test_file": test.as_posix(),
                            "test_cases": titles,
                            "services": list(job["services"]),
                            "env_keys": job["env_keys"],
                        }
                    )
        gaps.append(
            {
                "reason": "Suite explicitly excluded from Make targets",
                "suite": pattern,
                "excluded_by": [
                    {"cwd": c["cwd"], "command": c["command"]}
                    for c in checks
                    if c["cwd"] == directory and pattern in c.get("excludes", [])
                ],
                "possible_ci_suites": alternatives,
                "execution": "unverified",
            }
        )
    for check in checks:
        for path, info in check.get("test_files", {}).items():
            if "outside_default_test_match" in info:
                gaps.append(
                    {
                        "reason": "Dedicated test file outside the default Jest match",
                        "suite": path,
                        "source": info["outside_default_test_match"],
                        "cwd": check["cwd"],
                        "command": check["command"],
                        "prerequisites": check["prerequisites"],
                        "ci_steps": check["ci_steps"],
                        "execution": "unverified",
                    }
                )
    return gaps


def function_metrics_declarations(files):
    path = "checks/measure-functions"
    if files.path(path) is None:
        return []
    return [
        {
            "source": path,
            "cwd": ".",
            "command": "./" + path + " {metrics}",
            "description": "Measure function length and parameter count",
            "kind": "metrics",
            "prerequisites": [],
        }
    ]


def inspect_repo(root):
    """Find the checks already declared in a checkout.

    Inspection reads project manifests, Make targets and GitHub Actions workflows. It associates each command with its working directory and any setup the project declares.

    The resulting inventory shows which checks are available and which declarations need a maintainer's review. Running a check is a separate action.
    """
    root = root.resolve()
    if not root.is_dir():
        raise ValueError(f"directory does not exist: {root}")
    files = Sources(root)
    checks = function_metrics_declarations(files)
    packages, workflows = [], []
    pytest_dirs = set()
    cargo_manifests = {}
    for source in manifests(root):
        packages.append(source.as_posix())
        try:
            raw = files.read(source)
            if source.name == "Makefile":
                checks.extend(make_checks(source, raw))
            elif source.name == "Cargo.toml":
                cargo_manifests[source.parent.as_posix()] = source
            elif source.name == "package.json":
                checks.extend(node_checks(source, raw, files))
            elif source.parent not in pytest_dirs and (
                source.name == "pytest.ini"
                or (
                    source.name == "pyproject.toml"
                    and re.search(
                        r"^\s*\[tool\.pytest(?:\.ini_options)?\]\s*(?:#.*)?$",
                        raw,
                        re.MULTILINE,
                    )
                )
                or (
                    (root / source.parent / "tests").is_dir()
                    and re.search(
                        r"""(?:^|[\s"'])pytest(?=[\s"'\[;<>=!~#]|$)""",
                        raw,
                        re.MULTILINE,
                    )
                )
            ):
                pytest_dirs.add(source.parent)
                uv = any(files.path(parent / "uv.lock") for parent in source.parents)
                checks.append(
                    {
                        "source": source.as_posix(),
                        "cwd": source.parent.as_posix(),
                        "command": "uv run pytest" if uv else "pytest",
                        "kind": "check",
                        "description": "Run the configured pytest suite",
                        "prerequisites": [],
                    }
                )
        except (ValueError, TypeError, OSError) as exc:
            files.notes.append(f"{source}: {exc}")
    action_dir = root / ".github/workflows"
    if action_dir.resolve() != action_dir:
        files.notes.append("Skipped linked .github/workflows directory")
    for path in (
        sorted(action_dir.glob("*")) if action_dir.resolve() == action_dir else ()
    ):
        if path.suffix not in {".yaml", ".yml"}:
            continue
        source = path.relative_to(root).as_posix()
        try:
            workflows.append(parse_workflow(source, files.read(source)))
        except (OSError, TypeError, ValueError) as exc:
            files.notes.append(str(exc))
    checks.extend(cargo_checks(cargo_manifests, workflows, files))
    ci_connections(checks, workflows)
    by_command = {(c["cwd"], c["command"]): c for c in checks}
    for check in checks:
        for call in check.get("package_calls", []):
            nested = by_command.get((call["cwd"], call["command"]))
            if not nested or nested["kind"] != "check" or not nested.get("tool_chain"):
                check["review_reasons"].append(
                    f"review {call['command']} in {call['cwd']}"
                )
                if check["kind"] == "check":
                    check["kind"] = "review"
    # rev-parse reads Git metadata without refreshing the index or running worktree filters.
    head = None
    try:
        proc = subprocess.run(
            [
                "git",
                "--no-optional-locks",
                "-C",
                str(root),
                "rev-parse",
                "--verify",
                "HEAD",
            ],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0:
            head = proc.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        pass
    if not checks and not any(w["jobs"] for w in workflows):
        files.notes.append("No supported check declarations found")
    gaps = coverage_gaps(checks, workflows, files)
    return {
        "version": 1,
        "phase": "inspect",
        "head": head,
        "execution": "unverified",
        "gaps": gaps,
        "manifests": packages,
        "checks": checks,
        "workflows": workflows,
        "sources_sha256": files.hashes,
        "review": files.notes,
    }


def render_inspection(report):
    lines = [
        f"Repository inspection at {report['head'] or 'unversioned checkout'}",
        "Source declarations only. Execution unverified.",
    ]
    for gap in report["gaps"]:
        lines.append(f"Evidence to review: {gap['suite']} — {gap['reason']}")
        for alternative in gap.get("possible_ci_suites", []):
            lines.append(
                f"  Candidate suite for {alternative['source']}#{alternative['job']}: {alternative['test_file']}"
            )
            if alternative["test_cases"]:
                lines.append(
                    "    Example tests: " + ", ".join(alternative["test_cases"][:3])
                )
        if gap.get("command"):
            lines.append(f"  [{gap['cwd']}] {gap['command']}")
    for check in report["checks"]:
        locations = sorted({s["source"] + "#" + s["job"] for s in check["ci_steps"]})
        ci = ", ".join(locations) if locations else "no direct CI invocation identified"
        lines.append(
            f"[{check['kind']}] {check['command']} in {check['cwd']} ({check['source']}, {ci})"
        )
        if check.get("description"):
            lines.append("  " + check["description"])
        for key in ("tool_chain", "prerequisites", "depends_on", "excludes"):
            if check.get(key):
                lines.append("  " + key + ": " + ", ".join(check[key]))
        for path, data in check.get("test_files", {}).items():
            lines.append("  " + path + " " + " / ".join(data["titles"]))
            if "outside_default_test_match" in data:
                lines.append(
                    "  Outside default Jest scope in "
                    + data["outside_default_test_match"]
                )
    for workflow in report["workflows"]:
        lines.append(f"{workflow['source']} ({', '.join(workflow['events'])})")
        for job in workflow["jobs"]:
            steps = [
                s
                for s in job["steps"]
                if s.get("commands") or s.get("runtime") or s.get("review")
            ]
            if not steps and not job["reusable_workflow"]:
                continue
            flags = [k for k in ("conditional", "allows_failure") if job[k]]
            lines.append(
                "  " + job["id"] + (" (" + ", ".join(flags) + ")" if flags else "")
            )
            if job["services"]:
                lines.append("    services: " + ", ".join(job["services"].keys()))
            if job["env_keys"]:
                lines.append("    environment keys: " + ", ".join(job["env_keys"]))
            if job["reusable_workflow"]:
                lines.append(
                    "    review referenced workflow " + job["reusable_workflow"]
                )
            for step in steps:
                if step.get("runtime"):
                    lines.append(
                        "    "
                        + ", ".join(f"{k}={v}" for k, v in step["runtime"].items())
                    )
                if step.get("env_keys"):
                    lines.append(
                        f"    step {step['index']} environment keys: "
                        + ", ".join(step["env_keys"])
                    )
                if step.get("review"):
                    lines.append(f"    {step['index']}. {step['review']}")
                for cmd in step.get("commands", []):
                    flags = [
                        k for k in ("conditional", "allows_failure") if step.get(k)
                    ]
                    suffix = " (" + ", ".join(flags) + ")" if flags else ""
                    lines.append(f"    {step['index']}. [{step['cwd']}] {cmd}{suffix}")
    lines.extend("Review: " + note for note in report["review"])
    return "\n".join(lines)
