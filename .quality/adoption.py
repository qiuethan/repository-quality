"""Select an initial local policy from the same declarations that inspect reports."""

import re

from workflows import MANAGERS

JEST_REPORT_ARGV = ["npm", "run", "test", "--", "--json", "--outputFile={report}"]

TEST_REPORT_ARGS = {
    "vitest run": ["--reporter=junit", "--outputFile={junit}"],
    "node --test": ["--test-reporter=junit", "--test-reporter-destination={junit}"],
}


def native_argv(check):
    """Return the unfiltered native invocation when only evidence flags were added."""
    if check["kind"] == "command":
        return check["argv"]
    if (
        check["kind"] == "test-report"
        and check["format"] == "jest-json"
        and check["argv"] == JEST_REPORT_ARGV
    ):
        return ["npm", "run", "test"]
    return None


def recognized_script(name, chain):
    if not chain:
        return False
    preparatory = {
        "typecheck": {"next typegen"},
        "build": {"payload generate:importmap", "payload generate:types"},
    }
    if any(stage not in preparatory.get(name, ()) for stage in chain[:-1]):
        return False
    if name == "typecheck" or (name == "build" and chain[-1].split()[0] == "tsc"):
        # Only select invocations whose compiler operation is known. Listing files,
        # printing configuration and unchecked flags require a maintainer decision.
        return chain[-1] == "tsc --noEmit" or (name == "build" and chain[-1] == "tsc")
    # Require a recognizable verification operation, including its final stage.
    patterns = {
        "lint": r"(?:eslint\b(?!.*--(?:help|version|print-config)\b)|prettier\s+--check\b)",
        "build": r"(?:next\s+build|tsc|node\s+--check)\b",
    }
    return re.match(patterns[name], chain[-1]) and not re.search(
        r"(?:--(?:help|version|listTests|showConfig)|-v)(?:\s|$)", chain[-1]
    )


def scopes(root, cwd, name):
    directory = root / cwd
    extensions = {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".cts", ".mts"}
    directories = {"src", "test", "tests"}
    if name == "pytest":
        extensions = {".py", ".pyi"}
    return sorted(
        p.relative_to(root).as_posix()
        for p in directory.iterdir()
        if not p.is_symlink()
        and (
            (p.name in directories and p.is_dir())
            or (p.suffix in extensions and p.is_file())
        )
    )


def local_choice(check, aggregate):
    """Return a disposition and a reviewer-facing reason for each declaration."""
    words = check["command"].split()
    reasons = check.get("review_reasons", [])
    if reasons or check["kind"] in {"review", "source-changing"}:
        return "review", ", ".join(reasons) or check["kind"]
    if check.get("ci_context_required"):
        return (
            "existing-ci",
            "preserve the CI step's prerequisites or execution conditions",
        )
    if check["kind"] == "metrics":
        return "required", "project declares a function measurement producer"
    if aggregate:
        if check is aggregate:
            return "required", "root verification target"
        if check["source"] == "Makefile" and words == ["make", "install"]:
            return "bootstrap", "setup for the root verification target"
        return (
            "review",
            "root make check selected; review scope before adding another suite",
        )
    if words[:2] == ["cargo", "test"]:
        return (
            "existing-ci",
            "preserve the Cargo suite in CI; provide executed-case evidence to adopt it as a test gate",
        )
    if words[0] in MANAGERS:
        name = words[-1]
        if name == "build" and check["ci_steps"]:
            return (
                "existing-ci",
                "keep the build with its ordered CI setup and environment",
            )
        if name not in {"lint", "typecheck", "build", "test"}:
            return "review", "dedicated script; review scope and prerequisites"
        if name == "test":
            if (
                words[0] == "npm"
                and len(check.get("tool_chain", [])) == 1
                and (
                    check["tool_chain"][0] in TEST_REPORT_ARGS
                    or check.get("declared_jest")
                )
            ):
                return "required", "test command supports a fresh executed-case report"
            return (
                "review-required",
                "supply an executed-case report before adopting this test command",
            )
        if not recognized_script(name, check.get("tool_chain")):
            return (
                "review-required" if name == "typecheck" else "review",
                "could not identify a verification operation for this script",
            )
        return "required", "standard package check with a recognized tool command"
    if words[-1] == "pytest":
        if check["ci_steps"]:
            return "existing-ci", "keep the suite with its CI setup and services"
        return "required", "configured pytest suite"
    return "review", "review this entry point and its prerequisites"


def review_entry(check, name, reason):
    entry = {
        "id": name,
        "kind": "review-required",
        "reason": f"{check['source']} ({check['command']}): {reason}.",
    }
    if check["command"].split()[-1] == "test":
        entry.update(kind="test-evidence-review", mode="review", cwd=check["cwd"])
    return entry


def adoption(root, inventory):
    declarations = inventory["checks"]
    aggregate = next(
        (
            c
            for c in declarations
            if c["source"] == "Makefile"
            and c["command"] == "make check"
            and c["kind"] == "check"
            and not c.get("ci_context_required")
        ),
        None,
    )
    policy = {
        "version": 1,
        "bootstrap": [],
        "checks": [],
        "unmapped_source": "warn-until-scoped",
    }
    decisions = []
    used = set()
    npm_setup = set()

    def check_id(cwd, name):
        prefix = (
            "" if cwd == "." else re.sub(r"[^A-Za-z0-9]+", "-", cwd).strip("-") + "."
        )
        base = (prefix + name).lstrip(".")
        key = base
        index = 1
        while key in used:
            index += 1
            key = f"{base}-{index}"
        used.add(key)
        return key

    def entry(cwd, name, argv):
        spec = {"id": check_id(cwd, name), "kind": "command", "argv": argv}
        if cwd != ".":
            spec["cwd"] = cwd
        return spec

    for check in declarations:
        action, reason = local_choice(check, aggregate)
        decisions.append(
            {
                "source": check["source"],
                "cwd": check["cwd"],
                "command": check["command"],
                "decision": "review" if action == "review-required" else action,
                "reason": reason,
                "ci_steps": check["ci_steps"],
                "prerequisites": check["prerequisites"],
                "excludes": check.get("excludes", []),
            }
        )
        if action == "review-required":
            name = check["command"].split()[-1]
            policy["checks"].append(
                review_entry(check, check_id(check["cwd"], "review-" + name), reason)
            )
        if action not in {"required", "bootstrap"}:
            continue
        cwd = check["cwd"]
        argv = check["command"].split()
        if check["kind"] == "metrics":
            policy["checks"].append(
                {
                    "id": check_id(cwd, "function-maintainability"),
                    "kind": "metrics",
                    "argv": argv,
                    "limits": {"lines": 120, "parameters": 8},
                }
            )
            continue
        name = argv[-1]
        if "npm ci" in check["prerequisites"] and cwd not in npm_setup:
            policy["bootstrap"].append(entry(cwd, "node-dependencies", ["npm", "ci"]))
            npm_setup.add(cwd)
        spec = entry(cwd, name, argv)
        if name == "pytest":
            if argv == ["pytest"]:
                spec["argv"] = ["{python}", "-m", "pytest"]
            spec["kind"] = "junit"
            spec["argv"].append("--junitxml={junit}")
        elif argv == ["npm", "run", "test"] and check.get("declared_jest"):
            spec.update(
                kind="test-report",
                format="jest-json",
                argv=JEST_REPORT_ARGV.copy(),
                declaration={
                    "file": check["source"],
                    "keys": ["scripts", "test"],
                    "value": check["script_body"],
                },
            )
        elif argv == ["npm", "run", "test"]:
            spec["kind"] = "junit"
            script = check["tool_chain"][0]
            spec["argv"].extend(["--", *TEST_REPORT_ARGS[script]])
            if script == "node --test":
                spec["named_root_cases"] = True
        elif name in {"typecheck", "build"} and check.get("script_body"):
            spec["declaration"] = {
                "file": check["source"],
                "keys": ["scripts", name],
                "value": check["script_body"],
            }
        if action == "required" and argv[0] != "make":
            paths = scopes(root, cwd, name)
            if paths:
                spec["applies_to"] = paths
        policy["bootstrap" if action == "bootstrap" else "checks"].append(spec)
    return policy, decisions
