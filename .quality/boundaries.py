"""Static import boundaries, scoped to a source tree owned by the project."""

import ast
import json
import tempfile
import tokenize
from collections import Counter
from pathlib import Path, PurePosixPath
from typing import NamedTuple

from checks import execute, inside


class ImportEntry(NamedTuple):
    file: str
    scope: str
    dependency: str


def validate_baseline(check, root, source):
    entries = check["baseline"]
    if not isinstance(entries, list):
        raise TypeError(f"{check['id']}: baseline requires a list on an import check")
    python = check["language"] == "python"
    extensions = (
        {".py"}
        if python
        else {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts"}
    )
    for item in entries:
        if (
            not isinstance(item, dict)
            or set(item) != set(ImportEntry._fields)
            or not all(isinstance(v, str) for v in item.values())
        ):
            raise ValueError(
                f"{check['id']}: baseline entries require file, scope and dependency"
            )
        entry = ImportEntry(**item)
        path = PurePosixPath(entry.file)
        if (
            path.suffix.lower() not in extensions
            or entry.file != path.as_posix()
            or ".." in path.parts
            or not inside(root, entry.file).is_relative_to(source)
        ):
            raise ValueError(
                f"{check['id']}: invalid baseline source file {entry.file!r}"
            )
        if not entry.scope or not entry.dependency:
            raise ValueError(
                f"{check['id']}: baseline scope and dependency must be nonempty"
            )
        if (
            python
            and entry.scope != "<module>"
            and not all(s.isidentifier() for s in entry.scope.split("."))
        ):
            raise ValueError(f"{check['id']}: invalid baseline scope {entry.scope!r}")
        if python and not all(
            s.isidentifier() for s in entry.dependency.removesuffix(".*").split(".")
        ):
            raise ValueError(
                f"{check['id']}: invalid baseline dependency {entry.dependency!r}"
            )


def imported_modules(node, package):
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    if not isinstance(node, ast.ImportFrom):
        return []
    prefix = []
    if node.level:
        if node.level > len(package):
            raise ValueError(f"relative import outside package at line {node.lineno}")
        prefix = package[: len(package) - node.level + 1]
    base = ".".join([*prefix, *([node.module] if node.module else [])])
    return [".".join(filter(None, (base, alias.name))) for alias in node.names]


def scoped_imports(tree):
    pending = [(tree, ())]
    while pending:
        node, scope = pending.pop()
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            yield node, ".".join(scope) or "<module>"
            continue
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            scope = (*scope, node.name)
        pending.extend(
            (child, scope)
            for child in reversed(list(ast.iter_child_nodes(node)))
            if not isinstance(child, ast.expr)
        )


def python_boundary(root, source, denied):
    files = sorted(source.rglob("*.py")) if source.is_dir() else [source]
    if not files or any(p.suffix != ".py" for p in files):
        raise ValueError(f"no Python coverage for {source.relative_to(root)}")
    modules = set()
    for path in denied:
        parts = path.relative_to(root).parts
        if path.is_file():
            if path.suffix != ".py":
                raise ValueError(f"expected Python module: {path}")
            parts = path.with_suffix("").relative_to(root).parts
            if parts[-1] == "__init__":
                parts = parts[:-1]
        if not parts:
            raise ValueError("forbidden path must name a module or package")
        modules.add(".".join(parts))
    findings = []
    for file in files:
        if not file.resolve().is_relative_to(root):
            raise ValueError(f"source outside import root: {file}")
        relative = file.relative_to(root)
        with tokenize.open(file) as f:
            tree = ast.parse(f.read(), filename=str(relative))
        for node, scope in scoped_imports(tree):
            for dependency in imported_modules(node, list(relative.parent.parts)):
                if not any(
                    dependency == mod or dependency.startswith(mod + ".")
                    for mod in modules
                ):
                    continue
                entry = ImportEntry(relative.as_posix(), scope, dependency)
                findings.append({"entry": entry._asdict(), "line": node.lineno})
    return {
        "files": [f.relative_to(root).as_posix() for f in files],
        "findings": findings,
    }


def apply_baseline(scan, baseline, language):
    remaining = Counter(ImportEntry(**entry) for entry in baseline)
    accepted = 0
    new = []
    messages = []
    for finding in scan["findings"]:
        entry = ImportEntry(**finding["entry"])
        if remaining[entry]:
            remaining[entry] -= 1
            accepted += 1
        else:
            new.append(finding)
            messages.append(
                f"{entry.file}:{finding['line']} ({entry.scope}): forbidden import of {entry.dependency}"
            )
    stale = sorted(remaining.elements())
    messages.extend(
        f"Remove stale baseline entry: {e.file} ({e.scope}) imports {e.dependency}"
        for e in stale
    )
    files = scan["files"]
    return {
        "status": "failed" if new or stale else "passed",
        "files_scanned": len(files),
        "files": files,
        "accepted_imports": accepted,
        "new_imports": new,
        "stale_imports": [e._asdict() for e in stale],
        "detail": (
            f"{len(files)} {language} files scanned, {len(new)} new forbidden imports, "
            f"{accepted} accepted, {len(stale)} stale baseline entries"
        ),
        "output": "\n".join(messages[:20]),
    }


def imports(check, project):
    root = inside(project, check.get("root", "."))
    source = inside(root, check["source"])
    denied = [inside(root, name) for name in check["forbid"]]
    for path in [source, *denied]:
        if not path.exists():
            raise ValueError(f"missing boundary path: {path.relative_to(project)}")
    if check["language"] == "python":
        result = python_boundary(root, source, denied)
    else:
        script = Path(__file__).with_name("ts-imports.cjs")
        with tempfile.TemporaryDirectory(prefix="quality-imports-") as tmp:
            report = Path(tmp) / "imports.json"
            args = [
                "node",
                str(script),
                str(report),
                str(source),
                *(str(p) for p in denied),
            ]
            result = execute(args, root, 300)
            if result["status"] == "passed":
                result = json.loads(report.read_text())
    if result.get("status") not in {"failed", "error"}:
        if not result.get("files") or not isinstance(result.get("findings"), list):
            raise ValueError("import scanner returned incomplete evidence")
        label = "Python" if check["language"] == "python" else "JS/TS"
        result = apply_baseline(result, check.get("baseline", []), label)
    result["language"] = check["language"]
    result["source"] = check["source"]
    result["root"] = check.get("root", ".")
    return result
