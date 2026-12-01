"""Serve documentation for the working tree in a local browser."""

import hashlib
import html
import json
import re
import secrets
import shlex
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

from reader_map import map_href, map_html
from reader_navigation import feature_href, link, section_markers, source_return_link
from checks import inside
from inspection import SKIP_DIRS
from project_guide import build_guide, stamp
from project_guide import revision as guide_revision
from rule_packs import source_paths
from source_docs import JS_EXTENSIONS, read_document

TEMPLATE = Path(__file__).with_name("reader.html")
SUPPORTED = JS_EXTENSIONS | {".py", ".pyi"}
escape = html.escape


def inline(text):
    # Code, comments and model output are all untrusted plain text.
    def token(match):
        content = match[1]
        return (
            content
            if re.fullmatch(r"-?\d+(?:\.\d+)?", content)
            else f"<code>{content}</code>"
        )

    return re.sub(r"`([^`\n]+)`", token, escape(text))


def paragraphs(text):
    blocks = []
    for part in re.split(r"\n\s*\n", text.strip()):
        lines = part.splitlines()
        if all(line.startswith(("- ", "* ")) for line in lines):
            blocks.append(
                "<ul>"
                + "".join("<li>" + inline(line[2:]) + "</li>" for line in lines)
                + "</ul>"
            )
        elif part.startswith("#"):
            blocks.append("<h3>" + inline(lines[0].lstrip("# ")) + "</h3>")
            if len(lines) > 1:
                blocks.append("<p>" + inline(" ".join(lines[1:])) + "</p>")
        else:
            blocks.append("<p>" + inline(" ".join(lines)) + "</p>")
    return "".join(blocks)


def title(name):
    short = name.rsplit(".", 1)[-1]
    words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", short).strip("_").replace("_", " ")
    return words[:1].upper() + words[1:] or name


def conditional_action(enclosing, action):
    contexts = [part for part in enclosing if part != "Try the following"]
    if contexts:
        intro = ", ".join([contexts[0], *(c[:1].lower() + c[1:] for c in contexts[1:])])
        action = intro + ", it " + action[:1].lower() + action[1:]
    return action


def behavior(item):
    """Keep outcomes and their enclosing conditions together. Leave setup in the source."""
    if item.get("outcomes") is not None:
        return item["outcomes"]
    facts = []
    enclosing = []
    alternatives = {}
    for line, depth, step in item["steps"]:
        enclosing = enclosing[:depth]
        if step.startswith("If "):
            alternatives[depth] = step[3:]
        if step == "Otherwise" and depth in alternatives:
            step = "When the condition “" + alternatives[depth] + "” is false"
        condition = step.startswith(
            ("If ", "When ", "For each ", "While ", "On ", "With ", "Finally")
        )
        if condition or step == "Try the following":
            enclosing.append(step)
            continue
        verbs = {
            "Return ": "Returns ",
            "Yield ": "Yields ",
            "Raise ": "Raises ",
            "Throw ": "Throws ",
            "Call ": "Calls ",
            "Store ": "Stores ",
            "Wait for ": "Waits for ",
        }
        for prefix, verb in verbs.items():
            if step.startswith(prefix):
                action = verb + step[len(prefix) :]
                action = conditional_action(enclosing, action)
                facts.append((line, prefix.strip(), action))
                break
    return facts


def simple_alternative(steps, outcomes):
    return (
        [depth for _, depth, _ in steps] == [0, 1, 0]
        and len(outcomes) == 2
        and outcomes[0][2].startswith("If ")
        and outcomes[1][2].startswith("Returns ")
    )


def synopsis(item, facts, members):
    if item.get("doc"):
        return item["doc"].partition("\n\n")[0].strip()
    if item.get("purpose"):
        return item["purpose"]
    if members and item.get("kind") == "Class":
        return (
            "Defines "
            + ", ".join(f"`{m['name'].rsplit('.', 1)[-1]}`" for m in members[:4])
            + (" and other members." if len(members) > 4 else ".")
        )
    return outcome_summary(item, facts)


def outcome_summary(item, facts):
    outcomes = [fact for fact in facts if fact[1] in {"Return", "Yield"}]
    if not outcomes:
        outcomes = facts
    if simple_alternative(item["steps"], outcomes):
        return outcomes[0][2] + " Otherwise, it returns " + outcomes[1][2][8:]
    if outcomes:
        return outcomes[0][2]
    for _, _, step in item["steps"]:
        if step.startswith("Represents "):
            return step
    return ""


def declarations(entries):
    return [item for item in entries if item["name"] != "<module>"]


def navigation(name, entries, selected, feature):
    items = [
        ("", "File overview"),
        *((e["name"], title(e["name"])) for e in declarations(entries)),
    ]
    seen = set()
    links = []
    for symbol, label in items:
        if symbol in seen:
            continue
        seen.add(symbol)
        if "." in symbol:
            label = symbol.rsplit(".", 1)[0] + " · " + label
        current = ' aria-current="page"' if symbol == (selected or "") else ""
        links.append(
            f'<a href="{link(name, symbol, feature)}"{current}>{escape(label)}</a>'
        )
    return (
        '<details class="file-map"><summary>Jump to a declaration</summary><nav aria-label="In this file">'
        + "".join(links)
        + "</nav></details>"
    )


def source_detail(lines, start, end, label, *, expanded=False):
    numbered = "".join(
        f'<span class="source-line" id="L{i}"><span aria-hidden="true">{i}</span><code>{escape(line)}</code></span>'
        for i, line in enumerate(lines[start - 1 : end], start)
    )
    opened = " open" if expanded else ""
    return f'<details id="source"{opened}><summary>View source <small>{escape(label)}</small></summary><pre>{numbered}</pre></details>'


def observations(facts, lead):
    parts = []
    notes = [
        fact
        for fact in facts
        if fact[2] not in lead
        and not (fact[1] == "Return" and "Otherwise, it returns " + fact[2][8:] in lead)
    ]
    if notes:
        parts.append('<section><h2>Behavior</h2><ul class="facts">')
        for index, (line, _, text) in enumerate(notes):
            if index == 4:
                parts.append(
                    f'</ul><details><summary>{len(notes) - 4} more observations</summary><ul class="facts">'
                )
            parts.append(
                f'<li>{inline(text)} <a class="citation" href="#L{line}" aria-label="Go to source line {line}">L{line}</a></li>'
            )
        parts.append("</ul>" + ("</details>" if len(notes) > 4 else "") + "</section>")
    return "".join(parts)


def declaration_details(item, facts, lead, narrative):
    parts = []
    params = [f"<code>{escape(p)}</code>" for p in item.get("inputs", [])]
    if params:
        parts.append(
            '<section><h2>Inputs</h2><p class="inputs">'
            + " ".join(params)
            + "</p></section>"
        )
    if not narrative:
        parts.append(observations(facts, lead))
        remaining_doc = item.get("doc", "").partition("\n\n")[2]
        if remaining_doc:
            parts.append("<section>" + paragraphs(remaining_doc) + "</section>")
    return "".join(parts)


def member_list(name, members, overview, feature):
    heading = "Functions and declarations" if overview else "Members"
    parts = [f'<section><h2>{heading}</h2><div class="contents">']
    for child in members:
        summary = synopsis(child, behavior(child), [])
        parts.append(
            f'<a href="{link(name, child["name"], feature)}"><strong>{escape(title(child["name"]))}</strong><code>{escape(child["name"])}</code></a>'
        )
        if summary:
            parts.append("<p>" + inline(summary) + "</p>")
    parts.append("</div></section>")
    return "".join(parts)


def source_language(name):
    suffix = Path(name).suffix
    if suffix in {".py", ".pyi"}:
        return "Python"
    if suffix in {".ts", ".mts", ".cts", ".tsx"}:
        return "TypeScript"
    if suffix in JS_EXTENSIONS:
        return "JavaScript"
    return suffix.lstrip(".").upper()


def introduction_html(narrative, model, lead, overview, count):
    if narrative:
        return f'<div class="narrative">{paragraphs(narrative)}</div><p class="attribution">Generated by {escape(model)}</p>'
    if lead:
        return '<p class="lead">' + inline(lead) + "</p>"
    if overview:
        return f'<p class="lead">{count} named declaration{"s" if count != 1 else ""} in this file.</p>'
    return ""


def article_context(entries, symbol):
    module = next((e for e in entries if e["name"] == "<module>"), None)
    selected = [e for e in entries if e["name"] == symbol] if symbol else []
    item = selected[-1] if selected else module
    return item, selected


def article_heading(name, symbol, item, overview):
    heading = Path(name).name if overview else title(symbol)
    kind = "File overview" if overview else item.get("kind", "Declaration")
    return f'<div class="breadcrumb">{escape(name)}</div><div class="metadata">{escape(source_language(name))} <span>·</span> {escape(kind)}</div><h1>{escape(heading)}</h1>'


def article_members(entries, visible, symbol, overview):
    return (
        visible
        if overview
        else [entry for entry in entries if entry["name"].rpartition(".")[0] == symbol]
    )


def declaration_summary(item, members):
    if item is None:
        return [], ""
    facts = behavior(item)
    return facts, synopsis(item, facts, members)


def article(name, entries, source, symbol, narrative, model, feature):
    lines = source.splitlines()
    item, selected = article_context(entries, symbol)
    overview = symbol in (None, "<module>")
    visible = declarations(entries)
    members = article_members(entries, visible, symbol, overview)
    facts, lead = declaration_summary(item, members)
    parts = [
        article_heading(name, symbol, item, overview),
        introduction_html(narrative, model, lead, overview, len(visible)),
    ]
    if visible:
        parts.append(navigation(name, entries, symbol, feature))
    if item and not overview:
        parts.append(declaration_details(item, facts, lead, narrative))
    if members and symbol != "<module>":
        parts.append(member_list(name, members, overview, feature))
    if overview and not narrative:
        parts.append(module_observations(facts))
    parts.append(article_source(lines, selected))
    return "".join(parts)


def module_observations(facts):
    if not facts:
        return ""
    return (
        '<section><h2>At module level</h2><ul class="facts">'
        + "".join(f"<li>{inline(text)}</li>" for _, _, text in facts)
        + "</ul></section>"
    )


def article_source(lines, selected, *, expanded=False):
    start = selected[0]["start"] if selected else 1
    end = (selected[-1]["end"] if selected else None) or len(lines)
    line_label = f"Line {start}" if start == end else f"Lines {start}–{end}"
    return source_detail(lines, start, end, line_label, expanded=expanded)


def checks_label(checks, required):
    count = len(required)
    checks_label = f"{count} required check" + ("s" if count != 1 else "")
    advisory = len(checks) - count
    if advisory:
        checks_label += f" and {advisory} advisory " + (
            "check" if advisory == 1 else "checks"
        )
    return checks_label


def first_check_action(first):
    action = f"The first check is `{first['id']}`."
    if first.get("argv"):
        argv = ["python" if arg == "{python}" else arg for arg in first["argv"]]
        action += f" It runs `{shlex.join(argv)}`"
        if first.get("cwd", ".") != ".":
            action += f" in `{first['cwd']}`"
        action += "."
    elif first["kind"] == "artifact":
        action += f" It checks that `{first['path']}` exists and contains data."
    return action


def decision_html(question, yes, no):
    return (
        '<div class="decision"><p class="condition">' + inline(question) + "</p>"
        '<ul class="branches">'
        + "".join(
            f"<li><strong>{label}</strong><p>{inline(result)}</p></li>"
            for label, result in (("Yes", yes), ("No", no))
        )
        + "</ul></div>"
    )


def file_rule_diagram(rule):
    yes = "Pass this check."
    if "sha256" in rule:
        yes = "Compare the file’s contents with the required SHA-256 digest."
    return decision_html(
        f"Does `{rule['path']}` exist as a file and contain data?",
        yes,
        "Fail this check and name the missing or empty file.",
    )


def step_source(sources, symbol, key):
    if symbol not in sources:
        return ""
    href = link(".quality/runner.py", symbol, key)
    return f' <a class="step-code" href="{href}#source">Show code<span class="sr-only"> for {escape(title(symbol))}</span></a>'


def recorded_checks(digest):
    return (
        '<details class="recording"><summary>See a recorded run</summary>'
        '<label for="report">Open a JSON report from this project’s verify command</label>'
        f'<input id="report" type="file" accept=".json,application/json" data-policy="{digest}">'
        '<p id="report-status" role="status"></p><ol id="run-checks"></ol></details>'
    )


def verification_steps(guide):
    checks = guide["policy"]["checks"]
    required = [c for c in checks if c.get("mode") != "review"]
    steps = (
        (
            "Read the project’s rules",
            f"This project has {checks_label(checks, required)} in `quality.json`.",
            "validate",
        ),
        ("Run the checks", first_check_action(checks[0]), "run_check"),
        (
            "Review the results",
            "Each check reports its outcome. A blocking failure makes verification fail.",
            "checks_passed",
        ),
    )
    return "".join(
        f"<li><strong>{label}</strong><p>{inline(detail)}</p>"
        + step_source(guide["verification_sources"], symbol, "verification")
        + "</li>"
        for label, detail, symbol in steps
    )


def verification_story(guide):
    checks = guide["policy"]["checks"]
    rules = "".join("<li>" + escape(c["id"]) + "</li>" for c in checks)
    return (
        '<ol class="journey flow">'
        + verification_steps(guide)
        + "</ol>"
        + (
            file_rule_diagram(checks[0])
            if len(checks) == 1 and checks[0]["kind"] == "artifact"
            else ""
        )
        + '<details><summary>Checks in this project</summary><ul id="configured-checks">'
        + rules
        + "</ul></details>"
        + recorded_checks(guide["policy_digest"])
        + embedded_examples(guide, "verification")
    )


def examples_table(rows):
    parts = []
    if rows:
        parts.append(
            "<section><h2>Follow an example</h2><p>The project’s tests specify these inputs and expected results.</p>"
            "<table><thead><tr><th>Example input</th><th>Expected result</th></tr></thead><tbody>"
        )
        for row in rows:
            parts.append(
                f"<tr><td><code>{escape(row['call'])}</code></td><td><code>{escape(row['expected'])}</code></td></tr>"
            )
        parts.append("</tbody></table></section>")
    return "".join(parts)


def implementation_steps_html(feature, key):
    parts = []
    parts.append('<section><h2>Inside this feature</h2><ol class="journey">')
    for target, entry in feature["steps"]:
        description = synopsis(entry, behavior(entry), [])
        parts.append(
            f'<li><strong><a href="{link(target, entry["name"], key)}#source">{escape(title(entry["name"]))}</a></strong>'
            f"<p>{inline(description)}</p></li>"
        )
    parts.append("</ol></section>")
    return "".join(parts)


def feature_outcomes(feature, facts, summary):
    parts = []
    if feature["steps"]:
        results = [
            text
            for _, kind, text in facts
            if kind in {"Return", "Yield"} and text not in summary
        ]
        if results:
            parts.append(
                "<section><h2>Result</h2><p>"
                + inline(" ".join(results[:2]))
                + "</p></section>"
            )
    else:
        facts = [text for _, _, text in facts if text not in summary]
        if facts:
            parts.append(
                "<section><h2>What happens</h2><ul>"
                + "".join("<li>" + inline(f) + "</li>" for f in facts[:3])
                + "</ul></section>"
            )
    return "".join(parts)


def function_decision(item):
    steps = item["steps"]
    if [depth for _, depth, _ in steps] == [0, 1, 0, 1] and steps[2][2] == "Otherwise":
        steps = [steps[0], steps[1], steps[3]]
    elif [depth for _, depth, _ in steps] != [0, 1, 0]:
        return ""
    condition, yes, no = (text for _, _, text in steps)
    if condition.startswith("If ") and all(t.startswith("Return ") for t in (yes, no)):
        return decision_html("Is it true that " + condition[3:] + "?", yes, no)
    return ""


def feature_story(feature, key):
    item = feature["item"]
    parts = []
    facts = behavior(item)
    diagram = function_decision(item)
    summary = (
        item.get("doc", "").partition("\n\n")[0]
        if diagram
        else synopsis(item, facts, [])
    )
    if summary:
        parts.append('<p class="lead">' + inline(summary) + "</p>")
    rows = feature["rows"]
    parts.append(diagram)
    if feature["steps"]:
        parts.append(implementation_steps_html(feature, key))
    if not diagram:
        parts.append(feature_outcomes(feature, facts, summary))
    if len(item.get("doc", "").split("\n\n", 1)) == 2:
        parts.append(paragraphs(item["doc"].split("\n\n", 1)[1]))
    parts.append(examples_table(rows))
    refs = [
        f'<a href="{link(feature["file"], item["name"], key)}#source">Show code</a>'
    ]
    if rows:
        refs.append(
            f'<a href="{link(rows[0]["file"], feature=key)}#L{rows[0]["line"]}">See the test assertion</a>'
        )
    return "".join(parts) + '<p class="references">' + " · ".join(refs) + "</p>"


def task_prose(text):
    # A walkthrough can stand on its own. Drop trailing Markdown bibliographies.
    text = re.sub(r"(?:^|(?<=[.!?])\s+)(?:\[[^\]]+\]\([^)]+\)(?:\s*·\s*)?)+$", "", text)
    return re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text).strip()


def task_blocks(blocks, *, lead=False):
    parts = []
    for kind, text in blocks:
        if kind == "code":
            parts.append(
                '<pre class="example-code"><code>' + escape(text) + "</code></pre>"
            )
        elif prose := task_prose(text):
            if lead and not parts:
                parts.append('<p class="lead">' + inline(prose) + "</p>")
            else:
                parts.append(paragraphs(prose))
    return "".join(parts)


def evidence_article(name, symbol, entries, source, feature):
    item, selected = article_context(entries, symbol)
    return (
        article_heading(name, symbol, item, False)
        + article_source(source.splitlines(), selected, expanded=True)
        + f'<a href="{link(name, feature=feature)}">Open file overview</a>'
    )


def task_evidence(sources, key):
    links = []
    for label, file, symbol in sources:
        href = link(file, symbol, key)
        links.append(f'<li><a href="{href}">{escape(label)}</a></li>')
    return (
        '<nav id="walkthrough-evidence" tabindex="-1" aria-label="Evidence for this example">'
        "<ul>" + "".join(links) + "</ul></nav>"
    )


def task_explanation(task):
    body = task["blocks"]
    if task["file_rule"]:
        return (
            task_blocks(body[:1], lead=True)
            + file_rule_diagram(task["file_rule"])
            + task_blocks(body[1:])
        )
    return task_blocks(body, lead=True)


def task_story(task, key):
    parts = [task_explanation(task)]
    if task["sources"]:
        parts.append(task_evidence(task["sources"], key))
    exercise = task["exercise"]
    if exercise:
        parts.append(
            '<details class="exercise"><summary>'
            + escape(exercise["title"])
            + "</summary>"
            + task_blocks(exercise["blocks"])
            + "</details>"
        )
    implementation = task.get("implementation")
    if implementation:
        parts.append("<section><h2>How it works</h2>")
        parts.append(paragraphs(implementation["doc"]))
        href = link(implementation["file"], implementation["symbol"], key)
        parts.append(
            f'<p class="references"><a href="{href}">Read the implementation</a></p></section>'
        )
    return '<div class="walkthrough">' + "".join(parts) + "</div>"


def example_parents(guide):
    """A documented file-rule example belongs to verification when the project has a policy."""
    return {
        key: "verification" if task["file_rule"] and guide["policy"] else None
        for key, task in guide["tasks"].items()
        if task["file_rule"] or (task["exercise"] and not task.get("implementation"))
    }


def embedded_examples(guide, parent):
    items = []
    for key, owner in example_parents(guide).items():
        if owner != parent:
            continue
        task = guide["tasks"][key]
        items.append(
            f'<details class="worked-example"><summary>{escape(task["title"])}</summary>'
            + task_explanation(task)
            + f'<p><a href="{feature_href(key)}">Open full example</a></p></details>'
        )
    if not items:
        return ""
    return "<section><h2>Worked examples</h2>" + "".join(items) + "</section>"


def guide_topics(guide):
    topics = {key: item["title"] for key, item in guide["tasks"].items()}
    for key, feature in guide["examples"].items():
        topics[key] = title(feature["item"]["name"])
    if guide["policy"]:
        topics["verification"] = "Check a change"
    return topics


def guide_article(guide, selected):
    topics = guide_topics(guide)
    if selected:
        return walkthrough_article(guide, topics, selected)
    tested = [k for k, item in guide["examples"].items() if item["rows"]]
    backed = [key for key, task in guide["tasks"].items() if "implementation" in task]
    first = (
        ["verification", *backed] if guide["toolkit"] and guide["policy"] else tested
    )
    ordered = dict.fromkeys([*first, *topics])
    examples = example_parents(guide)
    return overview_article(
        guide, topics, [key for key in ordered if key not in examples]
    )


def walkthrough_article(guide, topics, selected):
    if selected not in topics:
        return (
            "<h1>Feature unavailable</h1><p>This walkthrough is no longer available.</p>",
            404,
        )
    map_topic = example_parents(guide).get(selected, selected)
    parts = [
        f'<a class="back" href="{map_href(map_topic)}">Feature map</a>',
        f"<h1>{escape(topics[selected])}</h1>",
    ]
    if selected == "verification":
        parts.append(verification_story(guide))
    elif selected in guide["tasks"]:
        parts.append(task_story(guide["tasks"][selected], selected))
    else:
        parts.append(feature_story(guide["examples"][selected], selected))
    return "".join(parts), 200


def map_links(topics, keys):
    return (
        '<ul class="map-links">'
        + "".join(
            f'<li><a href="{feature_href(key)}">{escape(topics[key])}</a></li>'
            for key in keys
        )
        + "</ul>"
    )


def overview_article(guide, topics, ordered):
    parts = [f"<h1>{escape(guide['name'])}</h1>"]
    if guide["about"]:
        parts.append('<p class="lead">' + inline(guide["about"]) + "</p>")
    if ordered:
        parts.append(map_html(guide, topics, ordered, map_links(topics, ordered)))
    elif not topics:
        parts.append(
            '<p>No walkthroughs were found. <a href="?view=files">Browse source files</a></p>'
        )
    parts.append(embedded_examples(guide, None))
    if guide["policy_error"]:
        parts.append(
            "<section><h2>Verification setup</h2><p>"
            + escape(guide["policy_error"])
            + "</p></section>"
        )
    return "".join(parts), 200


class Reader:
    def __init__(self, root, filename=None, model=None):
        self.root = root
        self.model = model
        self.guide_lock = threading.Lock()
        self.guide = None
        self.guide_stamps = {}
        self.template = TEMPLATE.read_text(encoding="utf-8")
        if filename:
            path = inside(root, filename)
            if not path.is_file():
                raise ValueError(f"expected a source file: {filename}")
            self.initial = path.relative_to(root).as_posix()
        else:
            self.initial = None

        self.refresh_files()

    def refresh_files(self):
        root = self.root
        self.files = sorted(
            {
                p.as_posix()
                for p in source_paths(root)
                if p.suffix.lower() in SUPPORTED
                and not set(p.parts) & SKIP_DIRS
                and (root / p).is_file()
                and (root / p).resolve().is_relative_to(root)
            }
        )
        if self.initial and self.initial not in self.files:
            self.files.append(self.initial)

    def read(self, name):
        if name not in self.files:
            raise ValueError("This file is outside the source library.")
        path = inside(self.root, name)
        if not path.is_file():
            raise ValueError(f"Source file unavailable: {name}")
        return path.read_bytes()

    def project_guide(self):
        with self.guide_lock:
            if self.guide is None or any(
                stamp(self.root, name) != value
                for name, value in self.guide_stamps.items()
            ):
                self.refresh_files()
                self.guide, self.guide_stamps = build_guide(self.root, self.files)
            return self.guide, guide_revision(self.guide_stamps)

    def source_page(self, name, symbol, feature, view):
        status = 200
        heading = title(symbol) if symbol else Path(name).name
        revision = "unavailable"
        back_link, evidence = self.walkthrough_context(feature)
        if view in {"map", "map-overview"}:
            origin = map_href(feature if view == "map" else None)
            back_link = f'<a class="back" href="{origin}">Back to the feature map</a>'
        cited = any(file == name and target == symbol for _, file, target in evidence)
        try:
            data = self.read(name)
            revision = hashlib.sha256(data).hexdigest()
            entries, source, narrative = read_document(
                self.root, name, symbol, None if cited else self.model, data
            )
            if cited:
                body = evidence_article(name, symbol, entries, source, feature)
            else:
                body = article(
                    name, entries, source, symbol, narrative, self.model, feature
                )
        except (ValueError, OSError, RecursionError) as error:
            status = 422
            body = (
                f'<div class="breadcrumb">{escape(name)}</div><h1>Documentation unavailable</h1>'
                f'<p class="lead">{escape(str(error))}</p><a href="{link(name, feature=feature)}">Open file overview</a>'
            )

        return heading, back_link + body, revision, status

    def walkthrough_context(self, feature):
        if not feature:
            return source_return_link(None, None), []
        guide, _ = self.project_guide()
        task = guide["tasks"].get(feature)
        if task and task["sources"]:
            return source_return_link(
                feature, "the example", "#walkthrough-evidence"
            ), task["sources"]
        return source_return_link(feature, guide_topics(guide).get(feature)), []

    def files_page(self):
        self.refresh_files()
        heading = "Source files"
        links = "".join(
            f'<li><a href="{link(file)}">{escape(file)}</a></li>' for file in self.files
        )
        body = (
            f'<div class="metadata">{escape(self.root.name)}</div><h1>Source files</h1>'
            '<label for="filter">Find a source file</label><input type="search" id="filter" placeholder="File name or path" autocomplete="off">'
            f'<ul class="files">{links}</ul><p id="empty" {("hidden" if links else "")}>No matching source files.</p>'
        )
        return heading, body, "", 200

    def walkthrough_page(self, feature):
        guide, revision = self.project_guide()
        heading = guide["name"]
        body, status = guide_article(guide, feature)
        if feature:
            heading = guide_topics(guide).get(feature, "Feature unavailable")
        if status == 404:
            body += '<p><a href="?#walkthroughs">Feature map</a></p>'
        return heading, body, revision, status

    def page(self, name, symbol, view=None, feature=None):
        if name is not None:
            heading, body, revision, status = self.source_page(
                name, symbol, feature, view
            )
        elif view == "files":
            heading, body, revision, status = self.files_page()
        else:
            heading, body, revision, status = self.walkthrough_page(feature)
        values = {
            "TITLE": escape(heading),
            **section_markers(name, view, feature),
            "BODY": body,
            "REVISION": revision,
            "REVISION_URL": "revision?"
            + escape(urlencode({"file": name} if name else {"view": "guide"})),
        }
        return status, re.sub(r"@@(\w+)@@", lambda m: values[m[1]], self.template)

    def revision(self, name):
        if name is None:
            with self.guide_lock:
                return guide_revision(
                    {path: stamp(self.root, path) for path in self.guide_stamps}
                )
        try:
            return hashlib.sha256(self.read(name)).hexdigest()
        except (ValueError, OSError):
            return "unavailable"


def serve(root, filename, symbol, model, open_browser=True):
    """Open the checkout as a guide you can read in a browser.

    The project page combines the README, examples from tests and any configured verification policy. A feature page draws on the selected workflow or function and links back to its sources.

    The browser checks for saved edits while the page is open. When an input changes, the reader rebuilds the guide in memory and the same tab shows the new version.
    """
    if symbol and not filename:
        raise ValueError("--symbol requires a source file")
    reader = Reader(root, filename, model)
    prefix = "/" + secrets.token_urlsafe(18) + "/"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            url = urlsplit(self.path)
            if self.headers.get(
                "Host"
            ) != f"127.0.0.1:{self.server.server_port}" or url.path not in {
                prefix,
                prefix + "revision",
            }:
                self.send_error(404)
                return
            args = parse_qs(url.query)
            name = args.get("file", [None])[0]
            if url.path.endswith("/revision"):
                status, content, mime = (
                    200,
                    json.dumps(reader.revision(name)),
                    "application/json",
                )
            else:
                status, content = reader.page(
                    name,
                    args.get("symbol", [None])[0],
                    args.get("view", [None])[0],
                    args.get("feature", [None])[0],
                )
                mime = "text/html; charset=utf-8"
            data = content.encode()
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; img-src data:; frame-ancestors 'none'; base-uri 'none'",
            )
            self.end_headers()
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        url = f"http://127.0.0.1:{server.server_port}{prefix}"
        if reader.initial:
            query = {"file": reader.initial}
            if symbol:
                query["symbol"] = symbol
            url += "?" + urlencode(query)
        print(url, flush=True)
        if open_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0
