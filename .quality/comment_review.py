"""Find unchanged line comments immediately above edited text in a Git diff."""

import re
from pathlib import Path

from changes import git
from checks import inside
from rule_packs import matches_filename

HUNK = re.compile(rb"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def adjacent_comments(patch, prefixes):
    # One context line supplies the comment and its current line number, even for a deletion.
    number = None
    comment = None
    removed, added = [], []
    for row in patch.split(b"\n"):
        marker, text = row[:1], row[1:].strip()
        if marker == b"\\":  # Git's end-of-file newline annotation.
            continue
        if number is not None and marker in (b"-", b"+"):
            if marker == b"+":
                added.append(text)
                number += 1
            else:
                removed.append(text)
            continue
        if comment and removed != added:
            first = [lines[0] for lines in (removed, added) if lines]
            if first and all(
                value and not value.startswith(prefixes) for value in first
            ):
                yield comment
        removed.clear()
        added.clear()
        comment = None
        if marker == b" " and number is not None:
            if text.startswith(prefixes):
                comment = number
            number += 1
        else:
            hunk = HUNK.match(row)
            number = int(hunk[1]) if hunk else None


def review_comments(root, check, changes, renames, comparison_error):
    findings = []
    selected = 0
    cwd = inside(root, check.get("cwd", "."))
    scope = cwd.relative_to(root)
    prefixes = tuple(prefix.encode() for prefix in check["prefixes"])
    try:
        if comparison_error:
            raise ValueError(comparison_error)
        if not cwd.is_dir():
            raise ValueError(f"Missing comment review directory: {scope}")
        for file in changes["files"]:
            name = file["path"]
            old = renames.get(name)
            if file["status"] != "M" and not old:
                continue
            path = Path(name)
            if not path.is_relative_to(scope) or not matches_filename(path.name, check):
                continue
            source = root / path
            if not source.is_file() or source.resolve() != source:
                continue
            selected += 1
            patch = git(
                root,
                "diff",
                "--no-color",
                "--no-ext-diff",
                "--no-textconv",
                "--find-renames" if old else "--no-renames",
                "--unified=1",
                changes["base"],
                "--",
                *([old] if old else []),
                name,
            )
            for line in adjacent_comments(patch, prefixes):
                findings.append(
                    {
                        "path": name,
                        "line": line,
                        "rule": "comment-review",
                        "message": "The code immediately below this unchanged comment was edited.",
                        "accepted": "Keep the comment if it still explains the behavior. Otherwise update or remove it.",
                    }
                )
    except (OSError, ValueError) as exc:
        status, detail = "warning", f"Comment review incomplete: {exc}"
    else:
        status = "warning" if findings else "passed"
        detail = f"{len(findings)} comment(s) to review in {selected} changed file(s)."
    return {
        "mode": "review",
        "status": status,
        "detail": detail,
        "findings": findings,
        "files_selected": selected,
        "base": changes["base"] if changes else None,
    }
