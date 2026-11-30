"""Turn recognized native failure summaries into optional local reruns."""

import json
import re
import sys
from pathlib import Path

from adoption import native_argv
from inspection import Sources, inspect_repo

JEST = re.compile(
    r"^FAIL[ \t]+([\w./-]+\.[cm]?[jt]sx?)[ \t]*(?:\([^\n]*\))?$", re.MULTILINE
)
PYTEST = re.compile(
    r"^FAILED ([\w./-]+\.py)::(\w+(?:::\w+)*)(?:\[[^\n]*\])?(?:\s+- |$)", re.MULTILINE
)


def local_file(files, cwd, name):
    path = Path(name)
    return (
        not path.is_absolute()
        and ".." not in path.parts
        and not name.startswith("-")
        and files.path(cwd / path)
    )


def reruns(root, check, output):
    cwd = Path(check.get("cwd", "."))
    files = Sources(root)
    argv = native_argv(check) or check["argv"]
    suggestions = []
    if argv in (["npm", "run", "test"], ["npm", "test"]):
        failed_files = dict.fromkeys(JEST.findall(output))
        if failed_files:
            package = json.loads(files.read(cwd / "package.json"))
            scripts = package.get("scripts") if isinstance(package, dict) else None
            if isinstance(scripts, dict) and scripts.get("test") == "jest":
                for name in failed_files:
                    if local_file(files, cwd, name):
                        suggestions.append(
                            {
                                "cwd": str(cwd),
                                "argv": [
                                    *argv,
                                    "--",
                                    "--runInBand",
                                    "--runTestsByPath",
                                    name,
                                ],
                            }
                        )
                        if len(suggestions) == 3:
                            break
        return suggestions

    failed_tests = dict.fromkeys(PYTEST.findall(output))
    direct = argv[0] == "pytest" or argv[:3] in (
        ["{python}", "-m", "pytest"],
        ["python3", "-m", "pytest"],
        ["python", "-m", "pytest"],
        ["uv", "run", "pytest"],
    )
    if not failed_tests or not (direct or argv[0] == "make"):
        return []
    if direct:
        prefix = argv[:1] if argv[0] == "pytest" else argv[:3]
        if any(arg not in {"-q", "--junitxml={junit}"} for arg in argv[len(prefix) :]):
            return []
        projects = [
            (cwd, [sys.executable if arg == "{python}" else arg for arg in prefix])
        ]
    else:
        projects = [
            (Path(c["cwd"]), c["command"].split())
            for c in inspect_repo(root)["checks"]
            if c["command"] in {"pytest", "uv run pytest"}
            and Path(c["cwd"]).is_relative_to(cwd)
        ]
    for name, test in failed_tests:
        matches = [(p, cmd) for p, cmd in projects if local_file(files, p, name)]
        if len(matches) == 1:
            p, cmd = matches[0]
            suggestions.append({"cwd": str(p), "argv": [*cmd, "-q", f"{name}::{test}"]})
            if len(suggestions) == 3:
                break
    return suggestions
