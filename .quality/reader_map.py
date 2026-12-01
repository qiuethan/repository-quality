"""Build the reader's navigable graph from the current guide and its source references."""

import json
from html import escape
from pathlib import Path
from urllib.parse import urlencode

from project_guide import VERIFICATION_FUNCTIONS, is_test, title

SCRIPT = Path(__file__).with_name("reader_map.js").read_text(encoding="utf-8")


def map_href(topic):
    return "?#" + (escape(urlencode({"map": topic})) if topic else "walkthroughs")


def source_node(file, symbol="", *, line=None, label=None):
    query = {"file": file}
    if symbol:
        query["symbol"] = symbol
    anchor = f"L{line}" if line else "source"
    href = "?" + urlencode(query) + "#" + anchor
    return href, {
        "label": label or symbol,
        "kind": "Test" if is_test(file) else "Code",
        "detail": file,
        "url": href,
    }


def task_connections(task):
    handler = task.get("implementation")
    if handler:
        yield "implemented by", source_node(handler["file"], handler["symbol"])
    for _, file, symbol in task["sources"]:
        relation = "tested by" if is_test(file) else "explained by"
        yield relation, source_node(file, symbol)


def function_connections(feature, topics):
    item = feature["item"]
    yield "defined in", source_node(feature["file"], item["name"])
    for file, entry in feature["steps"]:
        other = file + "#" + entry["name"]
        yield (
            "calls",
            (other, None) if other in topics else source_node(file, entry["name"]),
        )
    for row in feature["rows"]:
        yield "tested by", source_node(row["file"], line=row["line"], label=row["test"])


def connections(guide, key, topics):
    if key in guide["tasks"]:
        yield from task_connections(guide["tasks"][key])
    elif key in guide["examples"]:
        yield from function_connections(guide["examples"][key], topics)
    elif key == "verification":
        for symbol in VERIFICATION_FUNCTIONS:
            if symbol in guide["verification_sources"]:
                yield "uses", source_node(".quality/runner.py", symbol)


def graph_data(guide, topics, ordered):
    nodes = {"": {"label": guide["name"], "kind": "Project"}}
    edges = {}
    for key in ordered:
        nodes[key] = {
            "label": topics[key],
            "kind": "Feature",
            "url": "?" + urlencode({"feature": key}),
        }
        edges["", key, "includes"] = None
        for relation, (target, node) in connections(guide, key, topics):
            if node:
                nodes[target] = node
            edges[key, target, relation] = None
    sources = {}
    for key in guide["implementation_calls"]:
        url, node = source_node(*key)
        node["title"] = title(key[1])
        nodes[url] = node
        sources[key] = url
    return {
        "calls": {
            sources[key]: [sources[child] for child in children]
            for key, children in guide["implementation_calls"].items()
        },
        "nodes": nodes,
        "topics": ordered,
        "edges": [
            {"from": start, "to": end, "relation": relation}
            for start, end, relation in edges
        ],
    }


def map_html(guide, topics, ordered, fallback):
    data = escape(json.dumps(graph_data(guide, topics, ordered), ensure_ascii=False))
    return (
        f'<nav id="walkthroughs" aria-label="Feature map" data-graph="{data}">'
        '<div class="atlas" hidden><div class="atlas-tools"><h2>Feature map</h2>'
        '<div class="atlas-location"><button type="button" class="atlas-back" aria-label="Whole project" title="Back to whole project" hidden>←</button>'
        '<select aria-label="Find a feature"><option value="">Whole project</option></select></div>'
        '<a class="atlas-read" hidden>Read walkthrough</a></div>'
        '<div class="atlas-viewport" tabindex="0" role="group" aria-label="Map canvas. Use arrow keys to pan, plus and minus to zoom.">'
        '<div class="atlas-plane"><svg class="atlas-edges" aria-hidden="true"></svg>'
        '<div class="atlas-nodes"></div></div></div>'
        '<div class="atlas-bar"><span class="atlas-legend"></span><div class="atlas-controls">'
        '<div class="atlas-zoom"><button type="button" aria-label="Zoom out" title="Zoom out">−</button>'
        '<output aria-label="Map zoom level" aria-live="off"></output>'
        '<button type="button" aria-label="Zoom in" title="Zoom in">+</button></div>'
        '<button type="button" aria-label="Fit map" title="Fit all branches">Fit</button>'
        '<button type="button" class="atlas-expand" aria-label="Expand map">Expand</button></div></div></div>'
        f'<details class="atlas-index" open><summary>Browse all features</summary>{fallback}</details></nav>'
        f"<script>{SCRIPT}</script>"
    )
