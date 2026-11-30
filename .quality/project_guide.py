"""Assemble a short project guide from the checkout's own descriptions, examples and policy."""

import ast
import hashlib
import json
import re
from pathlib import Path

from checks import inside
from source_docs import JS_EXTENSIONS, javascript_entries, read_document

TEST_DIRS = {"test", "tests", "__tests__", "spec", "specs"}


def is_test(name):
    path = Path(name)
    return (
        bool(set(path.parts[:-1]) & TEST_DIRS)
        or path.stem.startswith("test_")
        or path.stem.endswith(("_test", ".test", ".spec"))
    )


class Inputs:
    """Remember the files and directories that could change this reading path."""

    def __init__(self, root, files):
        self.root = root
        self.stamps = {}
        self.declarations = {}
        folders = {p for file in files for p in Path(file).parents}
        for folder in folders | {Path("."), Path("src"), *(Path(p) for p in TEST_DIRS)}:
            self.watch(str(folder))

    def watch(self, name):
        if name not in self.stamps:
            self.stamps[name] = stamp(self.root, name)

    def read(self, name):
        self.watch(name)
        try:
            path = inside(self.root, name)
            if path != self.root / name or not path.is_file():
                return None
            with path.open("rb") as stream:
                data = stream.read(2_000_001)
            return data if len(data) <= 2_000_000 else None
        except (ValueError, OSError, RuntimeError):
            return None

    def metadata(self, name):
        try:
            value = json.loads(self.read(name) or b"{}")
        except (UnicodeError, ValueError):
            return {}
        return value if isinstance(value, dict) else {}


def stamp(root, name):
    try:
        stat = inside(root, name).stat()
        return (stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
    except (ValueError, OSError, RuntimeError):
        return None


def revision(stamps):
    return hashlib.sha256(json.dumps(stamps, sort_keys=True).encode()).hexdigest()


def introduction(markdown):
    """Read the project heading and opening prose, skipping badges and fenced examples."""
    heading = ""
    paragraph = []
    fenced = False
    for raw in markdown.splitlines():
        line = raw.strip()
        if line.startswith(("```", "~~~")):
            if paragraph:
                break
            fenced = not fenced
            continue
        if fenced:
            continue
        if line.startswith("# "):
            if not heading:
                heading = line[2:].strip()
            continue
        if line.startswith("#") or (paragraph and not line):
            break
        if line and not line.startswith(("!", "[!", "<", "|", "---")):
            paragraph.append(line)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", " ".join(paragraph))
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z])", text)
    return heading, sentences[0] if len(sentences[0]) >= 80 else " ".join(sentences[:2])


def python_examples(data):
    tree = ast.parse(data)
    imports = {}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module:
            for alias in node.names:
                imports[alias.asname or alias.name] = (
                    "." * node.level + node.module,
                    alias.name,
                )
    examples = []
    for test in ast.walk(tree):
        if not isinstance(
            test, (ast.FunctionDef, ast.AsyncFunctionDef)
        ) or not test.name.startswith("test_"):
            continue
        local_names = {n.arg for n in ast.walk(test.args) if isinstance(n, ast.arg)}
        local_names.update(
            n.id
            for n in ast.walk(test)
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
        )
        for stmt in test.body:
            if (
                isinstance(stmt, ast.Assert)
                and isinstance(stmt.test, ast.Compare)
                and len(stmt.test.ops) == 1
                and isinstance(stmt.test.ops[0], ast.Eq)
            ):
                call, expected = stmt.test.left, stmt.test.comparators[0]
            elif (
                isinstance(stmt, ast.Expr)
                and isinstance(stmt.value, ast.Call)
                and isinstance(stmt.value.func, ast.Attribute)
                and stmt.value.func.attr == "assertEqual"
                and len(stmt.value.args) == 2
            ):
                call, expected = stmt.value.args
            else:
                continue
            if (
                not isinstance(call, ast.Call)
                or not isinstance(call.func, ast.Name)
                or call.func.id in local_names
                or call.func.id not in imports
            ):
                continue
            try:
                for arg in [*call.args, *(kw.value for kw in call.keywords), expected]:
                    ast.literal_eval(arg)
            except (ValueError, TypeError, SyntaxError):
                continue
            module, symbol = imports[call.func.id]
            examples.append(
                {
                    "module": module,
                    "symbol": symbol,
                    "call": ast.unparse(call),
                    "expected": ast.unparse(expected),
                    "line": stmt.lineno,
                    "test": test.name,
                }
            )
    return examples


def resolve_module(files, test, module):
    parent = Path(test).parent
    if Path(test).suffix == ".py":
        levels = len(module) - len(module.lstrip("."))
        path = Path(*module.lstrip(".").split("."))
        if levels:
            for _ in range(levels - 1):
                parent = parent.parent
            bases = [parent / path]
        else:
            bases = [path, Path("src") / path, parent / path]
        candidates = {
            str(candidate)
            for base in bases
            for candidate in (base.with_suffix(".py"), base / "__init__.py")
        }
    else:
        if not module.startswith("."):
            return None
        import posixpath

        base = posixpath.normpath(str(parent / module))
        candidates = (
            {base}
            | {base + ext for ext in JS_EXTENSIONS}
            | {base + "/index" + ext for ext in JS_EXTENSIONS}
        )
    matches = candidates & files
    return matches.pop() if len(matches) == 1 else None


def worked_examples(inputs, files, tests):
    features = {}
    for test in tests[:10]:
        data = inputs.read(test)
        if not data:
            continue
        try:
            cases = (
                python_examples(data)
                if test.endswith(".py")
                else javascript_entries(inputs.root / test, data, "--test-examples")
            )
        except (SyntaxError, ValueError, OSError, RecursionError):
            continue
        for case in cases:
            source = resolve_module(files, test, case["module"])
            if not source:
                continue
            key = source + "#" + case["symbol"]
            if key not in features:
                item = public_functions(inputs, source).get(case["symbol"])
                if not item:
                    continue
                features[key] = {"file": source, "item": item, "rows": []}
            rows = features[key]["rows"]
            if len(rows) < 4:
                rows.append({**case, "file": test})
    return features


def documented_tasks(markdown):
    """Use existing task headings that have an actual shell or code example."""
    sections = []
    section = None
    fence = None
    for line in markdown.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            marker = line.lstrip()[:3]
            if fence is None:
                fence = marker
                if section is not None:
                    section["blocks"].append(("code", []))
            elif fence == marker:
                fence = None
                if section is not None:
                    section["blocks"].append(("text", []))
            continue
        if not fence and line.startswith("#"):
            section = None
            match = re.fullmatch(r"##\s+(.+)", line)
            if match:
                section = {"title": match[1], "blocks": [("text", [])]}
                sections.append(section)
        elif section is not None:
            section["blocks"][-1][1].append(line)
    tasks = {}
    for section in sections:
        blocks = []
        for kind, lines in section["blocks"]:
            content = "\n".join(lines).strip()
            if not content:
                continue
            if kind == "code":
                blocks.append((kind, content))
            else:
                blocks.extend(
                    (kind, paragraph.strip())
                    for paragraph in re.split(r"\n\s*\n", content)
                    if not paragraph.lstrip().startswith(("|", "<", "!"))
                )
        if not any(kind == "code" for kind, _ in blocks):
            continue
        intro = next((text for kind, text in blocks if kind == "text"), "")
        if not intro:
            continue
        name = section["title"]
        key = "task-" + re.sub(r"[^\w]+", "-", name.lower()).strip("-")
        tasks[key] = {"title": name, "intro": intro, "blocks": blocks}
    return tasks


def public_functions(inputs, file):
    if file not in inputs.declarations:
        data = inputs.read(file)
        entries = []
        if data:
            try:
                entries, _, _ = read_document(inputs.root, file, None, None, data)
            except (SyntaxError, ValueError, OSError, RecursionError):
                pass
        inputs.declarations[file] = {
            e["name"]: e
            for e in entries
            if e["kind"] == "Function" and "." not in e["name"]
        }
    return inputs.declarations[file]


def implementation_steps(inputs, files, feature):
    steps = []
    seen = set()
    for module, symbol in feature["item"].get("calls", []):
        target = (
            resolve_module(files, feature["file"], module)
            if module
            else feature["file"]
        )
        if (
            not target
            or (target, symbol) in seen
            or (target == feature["file"] and symbol == feature["item"]["name"])
        ):
            continue
        entry = public_functions(inputs, target).get(symbol)
        if entry:
            steps.append((target, entry))
            seen.add((target, symbol))
        if len(steps) == 4:
            break
    return steps


def build_guide(root, files):
    inputs = Inputs(root, files)
    readme = next(
        (p.name for p in root.iterdir() if p.name.lower() == "readme.md"), "README.md"
    )
    markdown = (inputs.read(readme) or b"").decode("utf-8-sig", "replace")
    heading, about = introduction(markdown)
    package = inputs.metadata("package.json")
    name = heading or package.get("name") or root.name
    about = about or package.get("description") or ""
    policy = None
    policy_error = ""
    if (
        inputs.read("quality") is not None
        and (raw := inputs.read("quality.json")) is not None
    ):
        from runner import validate

        try:
            policy = validate(raw.decode(), root)
        except (TypeError, ValueError, OSError) as error:
            policy_error = str(error)
    # In an adopted repository, begin with the application's own behavior.
    toolkit = "quality verify" in str(about) and (
        policy is not None or bool(policy_error)
    )
    application = [f for f in files if not f.startswith(".quality/")]
    tests = [f for f in application if is_test(f)]
    examples = {} if toolkit else worked_examples(inputs, set(application), tests)
    if not toolkit:
        candidates = sorted(
            (f for f in application if not is_test(f)),
            key=lambda f: (
                Path(f).stem not in {"main", "app", "index", "__main__"},
                len(Path(f).parts),
                f,
            ),
        )
        for file in candidates[:5]:
            for symbol, item in public_functions(inputs, file).items():
                if not symbol.startswith("_"):
                    examples.setdefault(
                        file + "#" + symbol, {"file": file, "item": item, "rows": []}
                    )
            if len(examples) >= 12:
                break
        for feature in examples.values():
            feature["steps"] = implementation_steps(inputs, set(application), feature)
    tasks = documented_tasks(markdown)
    if toolkit:
        # The verifier owns these operations. Attach the running checkout's handler
        # documentation only when that handler is present in this project.
        handlers = {
            "init": ("setup", "install"),
            "inspect": ("inspection", "inspect_repo"),
            "docs": ("doc_reader", "serve"),
            "replay": ("replay", "replay_case"),
        }
        for task in tasks.values():
            commands = "\n".join(
                text for kind, text in task["blocks"] if kind == "code"
            )
            command = re.search(r"(?:^|\s)\./quality (\w+)", commands)
            if not command or command[1] not in handlers:
                continue
            module, symbol = handlers[command[1]]
            file = f".quality/{module}.py"
            if file in files:
                item = public_functions(inputs, file).get(symbol)
                if item:
                    task["implementation"] = {
                        "file": file,
                        "symbol": symbol,
                        "doc": item["doc"],
                    }
    return {
        "name": str(name),
        "about": str(about),
        "examples": examples,
        "tasks": tasks,
        "policy": policy,
        "policy_error": policy_error,
        "toolkit": toolkit,
    }, inputs.stamps
