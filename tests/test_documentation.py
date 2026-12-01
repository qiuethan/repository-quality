"""Check the published Markdown and exercise the first-run example as a reader would."""

import json
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / ".quality"))
from checks import inside, unique_keys
from runner import argument_parser, validate

README = ROOT / "README.md"
GUIDES = (README, ROOT / "docs/installation.md", ROOT / "docs/verification.md")


def markdown_blocks(path):
    """Yield (line, language, text) for prose lines and the fenced examples we publish."""
    fence = None
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if fence is None:
            opening = re.fullmatch(r" {0,3}(`{3,}|~{3,})(.*)", line)
            if opening:
                fence, language = opening.groups()
                start, content = number, []
            else:
                yield number, None, line
        elif line.strip().startswith(fence) and not line.strip().strip(fence[0]):
            yield start, language.strip(), "\n".join(content)
            fence = None
        else:
            content.append(line)
    if fence is not None:
        raise ValueError(f"{path}:{start}: unclosed code fence")


@lru_cache(maxsize=None)
def heading_anchors(page):
    anchors = set()
    for _, language, text in markdown_blocks(page):
        heading = re.match(r"^#{1,6}\s+(.+)", text) if language is None else None
        if heading:
            anchors.update(re.findall(r'<a name="([\w-]+)"></a>', heading[1]))
            title = re.sub(r'<a name="[\w-]+"></a>', "", heading[1]).strip()
            slug = re.sub(r"[^\w -]", "", title.lower()).replace(" ", "-")
            anchor = slug
            index = 0
            while anchor in anchors:
                index += 1
                anchor = f"{slug}-{index}"
            anchors.add(anchor)
    return anchors


def first_run_section():
    section = []
    in_walkthrough = False
    for line, language, text in markdown_blocks(README):
        if language is None and text.startswith("## "):
            in_walkthrough = '<a name="try-this-checkout"></a>' in text
        elif in_walkthrough:
            section.append((language, text))
    return section


def local_links(pages):
    links = []
    for page in pages:
        for line, language, prose in markdown_blocks(page):
            if language is not None:
                continue
            prose = re.sub(r"`[^`]+`", "", prose)
            for match in re.finditer(r'\[[^\]]*\]\(([^)\s]+)(?: "[^"]*")?\)', prose):
                links.append((page, line, match[1]))

    return links


class DocumentationTests(unittest.TestCase):
    def test_local_links_and_heading_targets(self):
        pages = [README, *sorted((ROOT / "docs").rglob("*.md"))]
        for page, line, href in local_links(pages):
            url = urlsplit(href)
            if url.scheme or url.netloc:
                continue
            with self.subTest(page=str(page.relative_to(ROOT)), line=line, link=href):
                target = (
                    (page.parent / unquote(url.path)).resolve() if url.path else page
                )
                self.assertTrue(target.exists(), f"Missing local link target: {href}")
                if url.fragment and target.suffix == ".md":
                    self.assertIn(
                        unquote(url.fragment),
                        heading_anchors(target),
                        f"Missing heading: {href}",
                    )

    def test_examples_match_the_cli_and_policy_schema(self):
        parser = argument_parser()
        for page in GUIDES:
            for line, language, text in markdown_blocks(page):
                with self.subTest(page=str(page.relative_to(ROOT)), line=line):
                    if language == "json output":
                        json.loads(text, object_pairs_hook=unique_keys)
                    elif language == "json":
                        example = json.loads(text, object_pairs_hook=unique_keys)
                        if "kind" in example:
                            example = {
                                "version": 1,
                                "checks": [
                                    {
                                        "id": "fixture",
                                        "kind": "artifact",
                                        "path": "README.md",
                                    },
                                    example,
                                ],
                            }
                        validate(json.dumps(example), ROOT)
                    if language == "sh":
                        commands = text.splitlines()
                    elif language is None:
                        commands = re.findall(r"`(\./quality [^`]+)`", text)
                    else:
                        continue
                    for command in commands:
                        if command.startswith("./quality "):
                            parser.parse_args(shlex.split(command, comments=True)[1:])

    def test_readme_walkthrough_fails_then_recovers(self):
        section = first_run_section()
        examples = {language: text for language, text in section if language}
        for language in ("json", "sh", "text"):
            self.assertIn(
                language,
                examples,
                "Show the policy, command, and failure in the walkthrough",
            )
        argv = shlex.split(examples["sh"])
        self.assertEqual(argv[:2], ["./quality", "--project"])
        self.assertEqual(argv[3:], ["verify"])
        folder = argv[2]
        self.assertRegex(folder, r"^[\w-]+$")
        prose = "\n".join(text for language, text in section if language is None)
        policy = json.loads(examples["json"])
        self.assertEqual([check["kind"] for check in policy["checks"]], ["artifact"])
        artifact = policy["checks"][0]["path"]
        self.assertIn(
            f"`{folder}/quality.json`",
            prose,
            "Tell the reader where to save the policy",
        )
        self.assertIn(
            f"`{folder}/{artifact}`", prose, "Tell the reader which file to repair"
        )
        with tempfile.TemporaryDirectory() as scratch:
            subprocess.run(["git", "init", "-q", scratch], check=True)
            subprocess.run(
                [
                    "git",
                    "-c",
                    "user.name=Reader",
                    "-c",
                    "user.email=reader@example.com",
                    "-c",
                    "commit.gpgsign=false",
                    "commit",
                    "--allow-empty",
                    "-qm",
                    "Initial checkout",
                ],
                cwd=scratch,
                check=True,
            )
            project = Path(scratch).resolve() / folder
            project.mkdir()
            (project / "quality.json").write_text(examples["json"], encoding="utf-8")
            command = [sys.executable, str(ROOT / "quality"), *argv[1:]]
            failed = subprocess.run(
                command, cwd=scratch, capture_output=True, text=True, timeout=20
            )
            self.assertEqual(failed.returncode, 1, failed.stderr or failed.stdout)
            self.assertEqual(failed.stdout.rstrip(), examples["text"])

            inside(project, artifact).write_text(
                "Added release notes.\n", encoding="utf-8"
            )
            repaired = subprocess.run(
                command, cwd=scratch, capture_output=True, text=True, timeout=20
            )
            self.assertEqual(repaired.returncode, 0, repaired.stderr or repaired.stdout)
            final_line = repaired.stdout.splitlines()[-1]
            self.assertIn(f"`{final_line}`", prose)


if __name__ == "__main__":
    unittest.main()
