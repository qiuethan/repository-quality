"""Observe the website's project search through a fresh headless browser."""

import os
from pathlib import Path
import sys
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET


def search(url):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(service_workers="block")
        page.route(
            "**/*",
            lambda route: (
                route.continue_()
                if urlsplit(route.request.url).netloc == urlsplit(url).netloc
                else route.abort()
            ),
        )
        page.goto(url, wait_until="load")
        gallery = page.locator("section").filter(
            has=page.get_by_role("heading", name="See All Projects", exact=True)
        )
        matching = gallery.get_by_role("heading", name="QuDiffuse", exact=True)
        unrelated = gallery.get_by_role("heading", name="Deep Emotion", exact=True)
        search_box = gallery.get_by_placeholder("Search projects...")
        expect(matching).to_be_visible()
        expect(unrelated).to_be_visible()
        cards = gallery.get_by_role("button").get_by_role("heading")
        original = cards.all_text_contents()
        search_box.fill("qudiffuse")
        expect(
            cards,
            "Searching for qudiffuse should leave exactly QuDiffuse in the gallery",
        ).to_have_text(["QuDiffuse"])
        search_box.fill("")
        expect(cards).to_have_text(original)
        print(
            f"Gallery cards: {len(original)} before, 1 (QuDiffuse) after search, {len(original)} after clearing."
        )


if __name__ == "__main__":
    suite = ET.Element("testsuite", tests="1")
    case = ET.SubElement(
        suite,
        "testcase",
        classname="website.projects",
        name="search filters and restores the gallery",
    )
    try:
        search((Path(os.environ["QUALITY_FIXTURE_DIR"]) / "url").read_text())
    except AssertionError as exc:
        ET.SubElement(case, "failure", message=str(exc))
        print(str(exc), file=sys.stderr)
    except Exception as exc:
        ET.SubElement(case, "error", message=str(exc))
        print(str(exc), file=sys.stderr)
    ET.ElementTree(suite).write(sys.argv[1], encoding="utf-8")
