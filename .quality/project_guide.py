"""Assemble a short project guide from the checkout's own descriptions, examples and policy."""

import ast
import hashlib
import json
import re
from pathlib import Path

from checks import inside
from source_docs import JS_EXTENSIONS, javascript_entries, read_document

TEST_DIRS = {"test", "tests", "__tests__", "spec", "specs"}
VERIFICATION_FUNCTIONS = ("run_check", "checks_passed", "validate")


def title(name):
    short = name.rsplit(".", 1)[-1]
    words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", short).strip("_").replace("_", " ")
    return words[:1].upper() + words[1:] or name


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


def intro_summary(paragraph):
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", " ".join(paragraph))
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z])", text)
    return sentences[0] if len(sentences[0]) >= 80 else " ".join(sentences[:2])


def introduction(markdown):
    """Read the project heading and opening prose, skipping badges and fenced examples."""
    heading = ""
    paragraph = []
    for kind, line in walkthrough_lines(markdown):
        line = line.strip()
        if kind != "text" or not line:
            if paragraph:
                break
            continue
        if line.startswith("# "):
            heading = heading or line[2:].strip()
            continue
        if line.startswith("#"):
            break
        if not line.startswith(("!", "[!", "<", "|", "---")):
            paragraph.append(line)
    return heading, intro_summary(paragraph)


def imported_symbols(tree):
    imports = {}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module:
            for alias in node.names:
                imports[alias.asname or alias.name] = (
                    "." * node.level + node.module,
                    alias.name,
                )
    return imports


def assertion_operands(stmt):
    if (
        isinstance(stmt, ast.Assert)
        and isinstance(stmt.test, ast.Compare)
        and len(stmt.test.ops) == 1
        and isinstance(stmt.test.ops[0], ast.Eq)
    ):
        return stmt.test.left, stmt.test.comparators[0]
    elif (
        isinstance(stmt, ast.Expr)
        and isinstance(stmt.value, ast.Call)
        and isinstance(stmt.value.func, ast.Attribute)
        and stmt.value.func.attr == "assertEqual"
        and len(stmt.value.args) == 2
    ):
        return stmt.value.args
    else:
        return None


def literal_example(stmt, test_name, imports, local_names):
    operands = assertion_operands(stmt)
    if not operands:
        return None
    call, expected = operands
    if (
        not isinstance(call, ast.Call)
        or not isinstance(call.func, ast.Name)
        or call.func.id in local_names
        or call.func.id not in imports
    ):
        return None
    try:
        for arg in [*call.args, *(kw.value for kw in call.keywords), expected]:
            ast.literal_eval(arg)
    except (ValueError, TypeError, SyntaxError):
        return None
    module, symbol = imports[call.func.id]
    return {
        "module": module,
        "symbol": symbol,
        "call": ast.unparse(call),
        "expected": ast.unparse(expected),
        "line": stmt.lineno,
        "test": test_name,
    }


def test_local_names(test):
    local_names = {n.arg for n in ast.walk(test.args) if isinstance(n, ast.arg)}
    local_names.update(
        n.id
        for n in ast.walk(test)
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
    )
    return local_names


def python_examples(data):
    tree = ast.parse(data)
    imports = imported_symbols(tree)
    examples = []
    for test in ast.walk(tree):
        if not isinstance(
            test, (ast.FunctionDef, ast.AsyncFunctionDef)
        ) or not test.name.startswith("test_"):
            continue
        local_names = test_local_names(test)
        for statement in test.body:
            example = literal_example(statement, test.name, imports, local_names)
            if example:
                examples.append(example)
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


def walkthrough_lines(markdown):
    fence = None
    for line in markdown.splitlines():
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
        if fence and marker and marker[1].startswith(fence) and not marker[2].strip():
            fence = None
            yield "text-start", ""
        elif not fence and marker:
            fence = marker[1]
            yield "code-start", ""
        else:
            yield ("code" if fence else "text"), line


def task_heading(line):
    heading = re.fullmatch(r'##\s+(?:<a name="([\w-]+)"></a>\s*)?(.+)', line)
    if heading:
        anchor, title = heading.groups()
        slug = anchor or re.sub(r"[^\w]+", "-", title.lower()).strip("-")
        return {"key": "task-" + slug, "title": title, "blocks": [("text", [])]}
    return None


def readme_sections(markdown):
    section = None
    for kind, line in walkthrough_lines(markdown):
        if kind == "text" and line.startswith("#"):
            if section:
                yield section
            section = task_heading(line)
        elif section:
            if kind.endswith("-start"):
                section["blocks"].append((kind.split("-")[0], []))
            else:
                section["blocks"][-1][1].append(line)
    if section:
        yield section


def prose_blocks(content):
    for paragraph in re.split(r"\n\s*\n", content):
        text = paragraph.strip()
        summary = re.fullmatch(r"<details>\s*<summary>([^<>]+)</summary>", text)
        if summary:
            yield "summary", summary[1]
        elif text == "</details>":
            yield "end", ""
        elif not text.startswith(("|", "<", "!")):
            yield "text", text


def walkthrough_blocks(section):
    for kind, lines in section["blocks"]:
        content = "\n".join(lines).strip()
        if not content:
            continue
        if kind == "code":
            yield kind, content
        else:
            yield from prose_blocks(content)


def split_exercise(blocks):
    markers = [
        (i, kind) for i, (kind, _) in enumerate(blocks) if kind in {"summary", "end"}
    ]
    if len(markers) == 2:
        start, end = markers
        if start[1] == "summary" and end == (len(blocks) - 1, "end"):
            i = start[0]
            return blocks[:i], {"title": blocks[i][1], "blocks": blocks[i + 1 : -1]}
    return [(kind, text) for kind, text in blocks if kind in {"text", "code"}], None


def walkthrough_sources(blocks, inputs, files):
    prose, sources = [], []
    for kind, text in blocks:
        reference = re.fullmatch(r'\[([^\]]+)\]\(([^\s)]+) "([\w.$]+)"\)', text)
        if kind != "text" or not reference:
            prose.append((kind, text))
            continue
        label, file, symbol = reference.groups()
        file = Path(file).as_posix()
        if file in files and symbol in file_declarations(inputs, file):
            sources.append((label, file, symbol))
    return prose, sources


def example_file_rule(blocks, inputs, sources):
    """Recognize the same single-file policy that the verifier would accept."""
    from runner import validate

    if (".quality/checks.py", "artifact") not in {
        (file, symbol) for _, file, symbol in sources
    }:
        return None
    for kind, text in blocks:
        if kind != "code" or not text.lstrip().startswith("{"):
            continue
        try:
            checks = validate(text, inputs.root)["checks"]
        except (ValueError, TypeError, OSError):
            continue
        if len(checks) == 1 and checks[0]["kind"] == "artifact":
            return checks[0]
    return None


def documented_tasks(markdown, inputs, files):
    tasks = {}
    for section in readme_sections(markdown):
        blocks = list(walkthrough_blocks(section))
        if not any(kind == "code" for kind, _ in blocks):
            continue
        body, exercise = split_exercise(blocks)
        body, sources = walkthrough_sources(body, inputs, files)
        if exercise and not any(kind == "text" for kind, _ in body):
            body.extend(exercise["blocks"])
            exercise = None
        intro = next((text for kind, text in body if kind == "text"), "")
        if intro:
            tasks[section["key"]] = {
                "title": section["title"],
                "intro": intro,
                "blocks": body,
                "exercise": exercise,
                "sources": sources,
                "file_rule": example_file_rule(blocks, inputs, sources),
            }
    return tasks


def file_declarations(inputs, file):
    if file not in inputs.declarations:
        data = inputs.read(file)
        entries = []
        if data:
            try:
                entries, _, _ = read_document(inputs.root, file, None, None, data)
            except (SyntaxError, ValueError, OSError, RecursionError):
                pass
        inputs.declarations[file] = {e["name"]: e for e in entries}
    return inputs.declarations[file]


def public_functions(inputs, file):
    return {
        name: entry
        for name, entry in file_declarations(inputs, file).items()
        if entry["kind"] == "Function" and "." not in name
    }


def resolved_calls(inputs, files, file, item):
    targets = {}
    for module, symbol in item.get("calls", []):
        target = resolve_module(files, file, module) if module else file
        if target:
            entry = file_declarations(inputs, target).get(symbol)
            if entry and entry["kind"] == "Function":
                targets[target, symbol] = None
    return list(targets)


def task_entry_points(inputs, task):
    handler = task.get("implementation")
    if handler:
        yield handler["file"], handler["symbol"]
        return
    for _, file, symbol in task["sources"]:
        if (
            not is_test(file)
            and file_declarations(inputs, file)[symbol]["kind"] == "Function"
        ):
            yield file, symbol


def implementation_graph(inputs, files, examples, tasks, verification):
    pending = [(f["file"], f["item"]["name"]) for f in examples.values()]
    for task in tasks.values():
        pending.extend(task_entry_points(inputs, task))
    pending.extend(
        (".quality/runner.py", s) for s in VERIFICATION_FUNCTIONS if s in verification
    )
    calls = {}
    while pending:
        key = pending.pop()
        if key in calls:
            continue
        file, symbol = key
        entry = file_declarations(inputs, file)[symbol]
        calls[key] = resolved_calls(inputs, files, file, entry)
        pending.extend(calls[key])
    return calls


def attach_walkthrough_steps(inputs, examples, calls):
    for feature in examples.values():
        key = (feature["file"], feature["item"]["name"])
        feature["steps"] = [
            (file, file_declarations(inputs, file)[symbol])
            for file, symbol in calls[key]
            if (file, symbol) != key
        ][:4]


def project_policy(inputs, root):
    policy = None
    policy_error = ""
    digest = ""
    if (
        inputs.read("quality") is not None
        and (raw := inputs.read("quality.json")) is not None
    ):
        from runner import validate

        try:
            policy = validate(raw.decode(), root)
            digest = hashlib.sha256(raw).hexdigest()
        except (TypeError, ValueError, OSError) as error:
            policy_error = str(error)
    return policy, policy_error, digest


def include_public_functions(inputs, application, examples):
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


def application_features(inputs, files):
    application = [f for f in files if not f.startswith(".quality/")]
    tests = [f for f in application if is_test(f)]
    examples = worked_examples(inputs, set(application), tests)
    include_public_functions(inputs, application, examples)
    return examples


def attach_task_handlers(inputs, tasks, files):
    handlers = {
        "init": ("setup", "install"),
        "inspect": ("inspection", "inspect_repo"),
        "docs": ("doc_reader", "serve"),
        "replay": ("replay", "replay_case"),
    }
    for task in tasks.values():
        blocks = task["blocks"]
        if task["exercise"]:
            blocks = blocks + task["exercise"]["blocks"]
        commands = "\n".join(text for kind, text in blocks if kind == "code")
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


def project_identity(root, inputs):
    readme = next(
        (p.name for p in root.iterdir() if p.name.lower() == "readme.md"), "README.md"
    )
    markdown = (inputs.read(readme) or b"").decode("utf-8-sig", "replace")
    heading, about = introduction(markdown)
    package = inputs.metadata("package.json")
    name = heading or package.get("name") or root.name
    about = about or package.get("description") or ""
    return name, about, markdown


def build_guide(root, files):
    inputs = Inputs(root, files)
    name, about, markdown = project_identity(root, inputs)
    policy, policy_error, policy_digest = project_policy(inputs, root)
    # The verifier's own guide should survive edits to its introductory prose.
    verifier_checkout = (
        ".quality/runner.py" in files and "scripts/build_release.py" in files
    )
    toolkit = (verifier_checkout or "quality verify" in str(about)) and (
        policy is not None or bool(policy_error)
    )
    examples = {} if toolkit else application_features(inputs, files)
    tasks = documented_tasks(markdown, inputs, set(files))
    if toolkit:
        attach_task_handlers(inputs, tasks, files)
    runner = ".quality/runner.py"
    sources = file_declarations(inputs, runner) if policy and runner in files else {}
    calls = implementation_graph(inputs, set(files), examples, tasks, sources)
    attach_walkthrough_steps(inputs, examples, calls)
    return {
        "implementation_calls": calls,
        "verification_sources": sources.keys(),
        "name": str(name),
        "about": str(about),
        "examples": examples,
        "tasks": tasks,
        "policy": policy,
        "policy_error": policy_error,
        "policy_digest": policy_digest,
        "toolkit": toolkit,
    }, inputs.stamps
