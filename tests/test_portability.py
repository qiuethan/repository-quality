"""Install one policy into two projects that use different permission checkers."""

import json
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# The two consumers represent permissions differently. They share only the check contract.
JSON_CHECKER = """#!/usr/bin/env python3
import json, sys
from pathlib import Path
from xml.etree import ElementTree as ET
roles = json.loads(Path("roles.json").read_text())
suite = ET.Element("testsuite")
case = ET.SubElement(suite, "testcase", classname="permissions", name="ordinary-member-denied")
if "write-review" in roles["member"]:
    ET.SubElement(case, "failure", message="member can edit review")
ET.ElementTree(suite).write(sys.argv[1])
"""

TEXT_CHECKER = r"""#!/bin/sh
awk '
BEGIN { print "<testsuite><testcase classname=\"permissions\" name=\"ordinary-member-denied\">" }
$1 == "member" { found_member = 1; if ($2 == "write-review") print "<failure/>" }
END { if (!found_member) print "<error/>"; print "</testcase></testsuite>" }
' roles.txt > "$1"
"""


class InstalledPolicy(unittest.TestCase):
    def readme_example(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        section = readme.partition("### Install a project-owned check\n")[2].split(
            "\n### ", 1
        )[0]
        blocks = re.findall(
            r"^```(sh|json)\n(.*?)^```$", section, re.MULTILINE | re.DOTALL
        )
        self.assertCountEqual(
            [kind for kind, _ in blocks],
            ["sh", "json"],
            "Expected the install commands and check JSON in the README example",
        )
        example = dict(blocks)
        commands = [
            shlex.split(line) for line in example["sh"].splitlines() if line.strip()
        ]
        return example["json"], commands

    def run_documented_init(self, directory, argv):
        self.assertEqual(argv[:2], ["./quality", "init"])
        self.assertFalse(
            any(Path(arg).is_absolute() or ".." in Path(arg).parts for arg in argv),
            "Use example paths inside the disposable checkout",
        )
        result = subprocess.run(
            argv, cwd=directory, capture_output=True, text=True, timeout=30, check=False
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def cli(self, repo, *args, code=0):
        tool = ROOT / "quality" if args[0] == "init" else repo / "quality"
        result = subprocess.run(
            [sys.executable, tool, *args, "--json"],
            cwd=repo,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def test_readme_installs_the_same_policy_across_project_tools(self):
        fragment_text, (preview, apply) = self.readme_example()
        check = json.loads(fragment_text)
        for program, filename, restricted, overbroad in (
            (
                JSON_CHECKER,
                "roles.json",
                '{"member":["read"]}',
                '{"member":["read","write-review"]}',
            ),
            (
                TEXT_CHECKER,
                "roles.txt",
                "member read\n",
                "member read\nmember write-review\n",
            ),
        ):
            with self.subTest(filename=filename), tempfile.TemporaryDirectory() as tmp:
                directory = Path(tmp)
                (directory / "quality").symlink_to(ROOT / "quality")
                repo = directory / "project"
                repo.mkdir()
                native = {
                    "id": "native",
                    "kind": "command",
                    "argv": ["{python}", "--version"],
                }
                config = repo / "quality.json"
                config.write_text(json.dumps({"version": 1, "checks": [native]}))
                fragment = directory / "access-check.json"
                fragment.write_text(fragment_text)
                original = config.read_bytes()
                self.run_documented_init(directory, preview)
                plan = json.loads(
                    self.run_documented_init(directory, [*preview, "--json"])
                )
                self.assertEqual(plan["policy"]["checks"], [native, check])
                self.assertEqual(config.read_bytes(), original)
                self.assertEqual(list(repo.iterdir()), [config])
                self.run_documented_init(directory, apply)
                saved = config.read_bytes()
                self.assertEqual(json.loads(saved), plan["policy"])
                repeated = json.loads(
                    self.run_documented_init(directory, [*apply, "--json"])
                )
                self.assertEqual(repeated["files"], [])
                self.assertEqual(config.read_bytes(), saved)
                script = repo / "checks/permissions"
                script.parent.mkdir()
                script.write_text(program)
                script.chmod(0o755)
                rules = repo / filename
                rules.write_text(restricted)
                self.assertEqual(self.cli(repo, "verify")["checks"][1]["tests"], 1)
                rules.write_text(overbroad)
                self.assertIn(
                    "ordinary-member-denied",
                    self.cli(repo, "verify", code=1)["checks"][1]["detail"],
                )
                rules.unlink()
                self.assertEqual(
                    self.cli(repo, "verify", code=1)["checks"][1]["status"], "failed"
                )
                fragment.write_text(
                    json.dumps(dict(check, argv=["another-tool", "{junit}"]))
                )
                self.assertIn(
                    "different definition",
                    self.cli(repo, "init", repo, "--add-check", fragment, code=2)[
                        "detail"
                    ],
                )
                self.assertEqual(config.read_bytes(), saved)

    def test_installed_journey_uses_isolated_state_and_always_attempts_cleanup(self):
        fixture = """#!/bin/sh
set -eu
printf '%s\\n' "$QUALITY_FIXTURE_DIR" >> "$1.log"
case "$1" in
  prepare) mkdir "$QUALITY_FIXTURE_DIR/store"; test ! -f fail-prepare ;;
  ready) test -d "$QUALITY_FIXTURE_DIR/store" && test ! -f fail-ready ;;
  cleanup) test ! -f fail-cleanup ;;
esac
"""
        app = """#!/bin/sh
set -eu
case "$1" in
  save) echo "$2" > "$QUALITY_FIXTURE_DIR/store/note" ;;
  open) if test -f broken; then echo stale; else cat "$QUALITY_FIXTURE_DIR/store/note"; fi ;;
esac
"""
        shell = """#!/bin/sh
set -eu
./note save example
error=''
if test "$(./note open)" != example; then error='<failure/>'; fi
if test ! -f no-evidence; then
  printf '<testsuite><testcase classname="notes" name="saved note survives reopening">%s</testcase></testsuite>' "$error" > "$1"
fi
"""
        python = """#!/usr/bin/env python3
from pathlib import Path
from xml.etree import ElementTree as ET
import subprocess, sys
subprocess.run(["./note", "save", "example"], check=True)
saved = subprocess.check_output(["./note", "open"], text=True).strip()
suite = ET.Element("testsuite")
case = ET.SubElement(suite, "testcase", classname="notes", name="saved note survives reopening")
if saved != "example":
    ET.SubElement(case, "failure")
if not Path("no-evidence").exists():
    ET.ElementTree(suite).write(sys.argv[1])
"""
        for producer in (shell, python):
            with (
                self.subTest(producer=producer.splitlines()[0]),
                tempfile.TemporaryDirectory() as tmp,
            ):
                repo = Path(tmp)
                (repo / "checks").mkdir()
                for name, script in (
                    ("note", app),
                    ("checks/fixture", fixture),
                    ("checks/journey", producer),
                ):
                    path = repo / name
                    path.write_text(script)
                    path.chmod(0o755)
                self.cli(
                    repo,
                    "init",
                    repo,
                    "--add-check",
                    ROOT / "examples/e2e-journey.json",
                )
                previous = set()
                cases = (
                    ((), 0, "test case(s) passed"),
                    (("broken",), 1, "saved note survives reopening"),
                    (("no-evidence",), 1, "missing or invalid JUnit report"),
                    (("fail-prepare",), 1, "Fixture prepare"),
                    (("fail-ready",), 1, "Fixture ready"),
                    (("fail-cleanup",), 1, "fixture cleanup"),
                    (("broken", "fail-cleanup"), 1, "saved note survives reopening"),
                )
                for flags, code, detail in cases:
                    with self.subTest(flags=flags):
                        for flag in flags:
                            (repo / flag).touch()
                        result = self.cli(repo, "verify", code=code)["checks"][0]
                        self.assertIn(detail, result["detail"])
                        stages = result["fixture"]
                        self.assertEqual("ready" in stages, "fail-prepare" not in flags)
                        self.assertEqual(
                            stages["cleanup"]["status"],
                            "failed" if "fail-cleanup" in flags else "passed",
                        )
                        prepared = (repo / "prepare.log").read_text().splitlines()[-1]
                        cleaned = (repo / "cleanup.log").read_text().splitlines()[-1]
                        self.assertEqual(prepared, cleaned)
                        self.assertNotIn(cleaned, previous)
                        self.assertFalse(Path(cleaned).exists())
                        previous.add(cleaned)
                        for flag in flags:
                            (repo / flag).unlink()

    def test_website_pilot_reports_browser_and_readiness_errors_and_closes_port(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            pilot = repo / "quality-pilot"
            shutil.copytree(ROOT / "benchmarks/website-gallery", pilot)
            (pilot / "playwright.py").write_text(
                'raise ImportError("pilot browser unavailable")\n'
            )
            client = repo / "client"
            server = client / "node_modules/next/dist/bin/next"
            server.parent.mkdir(parents=True)
            server.write_text("""
const http = require("node:http");
const fs = require("node:fs");
const server = http.createServer((req, res) => {
    res.statusCode = req.url === "/projects" ? Number(fs.readFileSync("status")) : 404;
    res.end();
});
server.listen(0, "127.0.0.1", () => {
    const port = server.address().port;
    fs.writeFileSync("port", String(port));
    console.log("Local: http://127.0.0.1:" + port);
});
""")
            self.cli(repo, "init", repo, "--add-check", pilot / "check.json")
            for status in (200, 503):
                with self.subTest(status=status):
                    (client / "status").write_text(str(status))
                    check = self.cli(repo, "verify", code=1)["checks"][0]
                    self.assertEqual(check["fixture"]["prepare"]["status"], "passed")
                    self.assertEqual(check["fixture"]["cleanup"]["status"], "passed")
                    ready = check["fixture"]["ready"]
                    if status == 200:
                        self.assertEqual(ready["status"], "passed")
                        self.assertIn("pilot browser unavailable", check["output"])
                        self.assertIn("search filters and restores", check["detail"])
                    else:
                        self.assertEqual(ready["status"], "failed")
                        self.assertIn("503", ready["output"])
                        self.assertIn("Fixture ready", check["detail"])
                    port = int((client / "port").read_text())
                    with socket.socket() as probe:
                        probe.settimeout(2)
                        self.assertNotEqual(probe.connect_ex(("127.0.0.1", port)), 0)

    def test_required_case_identity_and_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            fragment = repo / "check.json"
            fragment_text, _ = self.readme_example()
            fragment.write_text(fragment_text)
            # Exit zero even when the report is unusable.
            script = repo / "checks/permissions"
            script.parent.mkdir()
            script.write_text('#!/bin/sh\ncat fixture.xml > "$1"\n')
            script.chmod(0o755)
            self.cli(repo, "init", repo, "--add-check", fragment)
            for case, expected in (
                (
                    '<testcase classname="elsewhere" name="ordinary-member-denied"/>',
                    "missing required",
                ),
                (
                    '<testcase classname="permissions" name="unrelated"/>',
                    "missing required",
                ),
                (
                    '<testcase classname="permissions" name="ordinary-member-denied"><skipped/></testcase>',
                    "skipped",
                ),
                (
                    '<testcase classname="permissions" name="ordinary-member-denied" status="notrun"/>',
                    "skipped",
                ),
            ):
                with self.subTest(case=case):
                    (repo / "fixture.xml").write_text(
                        "<testsuite>" + case + "</testsuite>"
                    )
                    self.assertIn(
                        expected,
                        self.cli(repo, "verify", code=1)["checks"][0]["detail"],
                    )

            named = '<testcase classname="permissions" name="ordinary-member-denied"/>'
            unrelated = '<testsuite tests="1"><testcase name="other"/></testsuite>'
            for misplaced in (
                named,
                f"<system-out><testsuite>{named}</testsuite></system-out>",
            ):
                with self.subTest(misplaced=misplaced):
                    (repo / "fixture.xml").write_text(
                        f"<testsuites>{unrelated}{misplaced}</testsuites>"
                    )
                    self.assertIn(
                        "outside the suite hierarchy",
                        self.cli(repo, "verify", code=1)["checks"][0]["detail"],
                    )
            (repo / "fixture.xml").write_text(
                f'<testsuites tests="2">{unrelated}<testsuite tests="1">'
                f"<testsuite>{named}</testsuite></testsuite></testsuites>"
            )
            self.assertEqual(self.cli(repo, "verify")["checks"][0]["tests"], 2)


if __name__ == "__main__":
    unittest.main()
