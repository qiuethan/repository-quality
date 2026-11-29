"""Data-only declarations for repository and shared Checkstyle-compatible analyzers."""

import fnmatch
import json
import os
import re
from pathlib import Path

from checks import inside, unique_keys
from inspection import Sources, project_folders

ADAPTER_FIELDS = {"intent", "filenames", "argv", "accepted", "rejected", "requires"}


def validate_adapter(rule, adapter):
    if not isinstance(rule, str) or not re.fullmatch(r"[A-Za-z0-9][\w./-]*", rule):
        raise ValueError("expected a nonempty native rule identifier")
    if not isinstance(adapter, dict) or adapter.keys() != ADAPTER_FIELDS:
        raise ValueError(
            f"{rule}: checkstyle requires {', '.join(sorted(ADAPTER_FIELDS))}"
        )
    if not isinstance(adapter["intent"], str) or not re.fullmatch(
        r"[a-z][a-z0-9-]*", adapter["intent"]
    ):
        raise ValueError(f"{rule}: use a lowercase intent identifier")
    for key in ("accepted", "rejected", "requires"):
        if not isinstance(adapter[key], str) or not adapter[key].strip():
            raise ValueError(f"{rule}: expected text for {key}")
    for key in ("filenames", "argv"):
        values = adapter[key]
        if (
            not isinstance(values, list)
            or not values
            or not all(isinstance(v, str) and v and "\x00" not in v for v in values)
        ):
            raise ValueError(f"{rule}: expected a nonempty {key} list")
    if any("/" in value or "\\" in value for value in adapter["filenames"]):
        raise ValueError(
            f"{rule}: filenames are basename patterns; use cwd for directories"
        )
    if adapter["argv"][0] == "{files}" or adapter["argv"].count("{files}") != 1:
        raise ValueError(
            f"{rule}: argv must contain a single {{files}} argument after the executable"
        )


def matches_filename(name, adapter):
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in adapter["filenames"])


def adapter_applies(path, check):
    return path.is_relative_to(check.get("cwd", ".")) and matches_filename(
        path.name, check["checkstyle"]
    )


def source_paths(root):
    from changes import git

    try:
        names = git(
            root,
            "--no-optional-locks",
            "-c",
            "core.fsmonitor=false",
            "ls-files",
            "--cached",
            "--others",
            "--exclude-standard",
            "-z",
            "--",
            ".",
        )
    except (OSError, ValueError):
        for directory, files in project_folders(root):
            for file in files:
                yield (directory / file).relative_to(root)
        return
    for name in names.split(b"\0"):
        if name:
            yield Path(os.fsdecode(name))


def load_packs(root, external, reserved):
    local = root / "quality-rules.json"
    packs = [(Path(__file__).with_name("rules.json"), "bundled pack")]
    if local.exists() or local.is_symlink():
        if not Sources(root).path("quality-rules.json"):
            raise ValueError("quality-rules.json must be a regular repository file")
        packs.append((local, "quality-rules.json"))
    packs.extend((p, str(p)) for p in external if p.resolve() != local)
    rules = {}
    for path, label in packs:
        try:
            data = json.loads(
                path.read_text(encoding="utf-8"), object_pairs_hook=unique_keys
            )
            if (
                not isinstance(data, dict)
                or data.keys() != {"version", "rules"}
                or type(data["version"]) is not int
                or data["version"] != 1
                or not isinstance(data["rules"], list)
            ):
                raise ValueError("expected version 1 and a rules list")
            for entry in data["rules"]:
                if not isinstance(entry, dict) or entry.keys() - {"cwd"} != {
                    "rule",
                    "mode",
                    "checkstyle",
                }:
                    raise ValueError(
                        "each rule requires rule, mode and checkstyle, with optional cwd"
                    )
                name = entry["rule"]
                validate_adapter(name, entry["checkstyle"])
                scope = entry.get("cwd", ".")
                if inside(root, scope) != root / scope or ".." in Path(scope).parts:
                    raise ValueError("expected a direct package directory")
                key = Path(scope), name
                if (
                    entry["mode"] not in ("review", "block")
                    or name in reserved
                    or key in rules
                ):
                    raise ValueError(
                        f"duplicate or reserved rule, or invalid mode: {name}"
                    )
                rules[key] = dict(entry, cwd=str(key[0]))
        except (ValueError, OSError) as exc:
            raise ValueError(f"{label}: {exc}") from exc
    # Discovery inspects filenames only. Verification runs the selected command.
    found = {}
    files = Sources(root)
    remaining = dict(rules)
    for path in source_paths(root):
        matching = [
            key for key, entry in remaining.items() if adapter_applies(path, entry)
        ]
        if matching and files.path(path):
            for key in matching:
                found[key] = remaining.pop(key)
        if not remaining:
            break
    return found
