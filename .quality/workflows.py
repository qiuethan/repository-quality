"""Read GitHub Actions declarations as data; retain only literal command references."""

import re
import shlex
import sys
from importlib import import_module
from pathlib import Path, PurePosixPath

# The installed launcher carries the same offline YAML parser as this checkout.
sys.path.insert(0, str(Path(__file__).resolve().parent / "vendor" / "pyyaml.zip"))
yaml = import_module("yaml")

DIFF_BASE_ENV = {
    "QUALITY_DIFF_BASE": "${{ github.event.pull_request.base.sha || github.event.merge_group.base_sha }}"
}

MANAGERS = {"npm", "pnpm", "yarn", "bun"}
NATIVE = {
    "pytest",
    "ruff",
    "mypy",
    "alembic",
    "tsc",
    "eslint",
    "vitest",
    "jest",
    "go",
    "cargo",
}
TOKEN = re.compile(r"[\w./:@+-]+\Z")


def package_script(words):
    if not words or words[0] not in MANAGERS:
        return None
    args = [w for w in words[1:] if w != "--if-present"]
    if args[:1] == ["run"]:
        args = args[1:]
    elif words[0] == "npm" and args[:1] != ["test"]:
        return None
    return args[0] if len(args) == 1 and args[0] not in {"ci", "install"} else None


def literal_commands(body):
    """Treat a compound or dynamic script as opaque, including its inner lines."""
    commands = []
    for line in body.splitlines():
        tokens = line.strip().split()
        if not tokens or tokens[0].startswith("#"):
            continue
        if not all(TOKEN.fullmatch(w) for w in tokens):
            return []
        first = tokens[0]
        if first not in MANAGERS | NATIVE | {"make", "node", "uv", "python", "python3"}:
            return []
        if first == "node" and not any(
            w.endswith((".js", ".cjs", ".mjs", ".ts")) for w in tokens
        ):
            return []
        if first in {"python", "python3"} and tokens[1:3] not in (
            ["-m", "pytest"],
            ["-m", "unittest"],
        ):
            return []
        commands.append(tokens)
    return commands


def mapping(value):
    return value if isinstance(value, dict) else {}


def names(value):
    items = [value] if isinstance(value, str) else list(value or [])
    if not all(isinstance(item, str) for item in items):
        raise ValueError("expected a list of names in workflow definition")
    return items


class WorkflowLoader(yaml.BaseLoader):
    """Keep scalar values as text and reject ambiguous duplicate fields."""

    def construct_mapping(self, node, deep=False):
        result = super().construct_mapping(node, deep=deep)
        if len(result) != len(node.value) or "<<" in result:
            raise ValueError("duplicate or merged workflow keys require review")
        return result


def parse_step(step, index, job_name, path, defaults):
    if not isinstance(step, dict) or not all(
        isinstance(step.get(k, ""), str) for k in ("name", "uses", "shell", "run")
    ):
        raise TypeError(f"invalid step {index} of job {job_name} in {path}")
    cwd = PurePosixPath(
        step.get("working-directory", defaults.get("working-directory", "."))
    ).as_posix()
    entry = {"index": index, "name": step.get("name", ""), "cwd": cwd}
    if "if" in step:
        entry["conditional"] = True
    if step.get("continue-on-error", "false") != "false":
        entry["allows_failure"] = True
    if step.get("env"):
        entry["env_keys"] = sorted(mapping(step["env"]))
    if "uses" in step:
        entry["action"] = step["uses"]
        settings = mapping(step.get("with"))
        if step["uses"].startswith("actions/checkout@"):
            entry["default_checkout"] = (
                "if" not in step
                and not entry.get("allows_failure")
                and set(settings) <= {"fetch-depth", "persist-credentials"}
            )
        if (
            re.fullmatch(
                r"(?:actions/setup-node|astral-sh/setup-uv)@[a-zA-Z0-9._-]+",
                step["uses"],
            )
            and set(step) <= {"name", "uses", "with"}
            and set(settings)
            <= {
                "version",
                "node-version",
                "node-version-file",
                "cache",
                "cache-dependency-path",
                "enable-cache",
            }
            and all(
                isinstance(v, str) and re.fullmatch(r"[a-zA-Z0-9._/-]+", v)
                for k, v in settings.items()
                if k in {"node-version", "node-version-file", "version"}
            )
        ):
            entry["tool_setup"] = {
                k: v
                for k, v in settings.items()
                if k in {"node-version", "node-version-file", "version"}
            }
        entry["runtime"] = {
            k: settings[k]
            for k in (
                "node-version-file",
                "node-version",
                "python-version-file",
                "python-version",
            )
            if isinstance(settings.get(k), str)
        }
    elif isinstance(step.get("run"), str):
        shell = step.get("shell", defaults.get("shell"))
        plain_fields = {
            "name",
            "run",
            "working-directory",
            "shell",
        }
        entry["plain_run"] = shell in {None, "bash", "sh"} and set(step) <= plain_fields
        direct_verifier = entry["plain_run"] or (
            shell in {None, "bash", "sh"}
            and step.get("env") == DIFF_BASE_ENV
            and set(step) <= plain_fields | {"env"}
        )
        if re.search(r"\./quality[ \t]+verify\b", step["run"]):
            entry["verifier"] = (
                "direct"
                if step["run"].strip()
                in {"./quality verify", "./quality verify --json"}
                and cwd == "."
                and direct_verifier
                else "review"
            )
        commands = (
            literal_commands(step["run"]) if shell in {None, "bash", "sh"} else []
        )
        entry["commands"] = [shlex.join(cmd) for cmd in commands]
        if not commands:
            entry["review"] = "Shell step requires source review"
            # A literal entry point before a shell operator is only a review lead.
            wrapped = re.fullmatch(
                r"\s*((?:(?:npm|pnpm|yarn|bun)\s+(?:run\s+)?|make\s+)[\w:-]+)\s*(?:\|\|?|\&\&|;).+",
                step["run"].strip(),
            )
            if wrapped:
                entry["wrapped_command"] = wrapped[1].split()
    return entry


def parse_workflow(path, raw):
    try:
        doc = yaml.load(raw, Loader=WorkflowLoader)
    except (yaml.YAMLError, RecursionError, ValueError) as exc:
        raise ValueError(f"unable to parse YAML in {path}") from exc
    if not isinstance(doc, dict) or not isinstance(doc.get("jobs"), dict):
        raise TypeError(f"no job mapping in {path}")
    triggers = doc.get("on", [])
    events = names(triggers)
    jobs = []
    for name, spec in doc["jobs"].items():
        if not isinstance(spec, dict) or not all(
            isinstance(spec.get(k, ""), str) for k in ("uses", "name")
        ):
            raise TypeError(f"invalid job {name} in {path}")
        steps = []
        defaults = mapping(mapping(doc.get("defaults")).get("run")).copy()
        defaults.update(mapping(mapping(spec.get("defaults")).get("run")))
        services = {
            key: value
            if isinstance(value, str)
            else mapping(value).get("image", "unspecified")
            for key, value in mapping(spec.get("services")).items()
        }
        env = set(mapping(doc.get("env"))) | set(mapping(spec.get("env")))
        declared_steps = spec.get("steps", [])
        if not isinstance(declared_steps, list):
            raise TypeError(f"invalid steps in {path}, job {name}")
        for index, step in enumerate(declared_steps, 1):
            steps.append(parse_step(step, index, name, path, defaults))
        jobs.append(
            {
                "id": name,
                "name": spec.get("name", name),
                "needs": names(spec.get("needs")),
                "services": services,
                "env_keys": sorted(env),
                "steps": steps,
                "conditional": "if" in spec,
                "allows_failure": spec.get("continue-on-error", "false") != "false",
                "reusable_workflow": spec.get("uses"),
                "standard_runner": bool(
                    re.fullmatch(
                        r"ubuntu-(?:latest|\d+\.\d+)", str(spec.get("runs-on", ""))
                    )
                )
                and "container" not in spec,
                "strategy": "strategy" in spec,
            }
        )
    filters = {
        event: sorted(mapping(config))
        for event, config in mapping(triggers).items()
        if event in {"pull_request", "merge_group"} and config
    }
    return {"source": path, "events": events, "event_filters": filters, "jobs": jobs}
