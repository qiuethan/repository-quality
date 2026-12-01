"""Build reader URLs and preserve the walkthrough when opening source."""

from html import escape
from urllib.parse import urlencode


def link(name, symbol=None, feature=None):
    args = {"feature": feature} if feature else {}
    args["file"] = name
    if symbol:
        args["symbol"] = symbol
    return "?" + escape(urlencode(args))


def feature_href(key):
    return "?" + escape(urlencode({"feature": key}))


def source_return_link(feature, label, anchor=""):
    if label:
        return f'<a class="back" href="{feature_href(feature)}{anchor}">Back to {escape(label)}</a>'
    return '<a class="back" href="?view=files">All source files</a>'


def section_markers(name, view, feature):
    if name or view == "files":
        current = "location" if name else "page"
        return {"FILES_CURRENT": f' aria-current="{current}"', "OVERVIEW_CURRENT": ""}
    current = "location" if feature else "page"
    return {"OVERVIEW_CURRENT": f' aria-current="{current}"', "FILES_CURRENT": ""}
