"""Install one policy into two projects that use different permission checkers."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PERMISSION_CHECK = {
    "id": "protected-field-permissions",
    "kind": "junit",
    "argv": ["./checks/permissions", "{junit}"],
    "required_cases": [{"classname": "permissions", "name": "ordinary-member-denied"}],
}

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

    def test_same_policy_across_project_tools(self):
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
                repo = Path(tmp)
                script = repo / "checks/permissions"
                script.parent.mkdir()
                script.write_text(program)
                script.chmod(0o755)
                native = {
                    "id": "native",
                    "kind": "command",
                    "argv": ["{python}", "--version"],
                }
                config = repo / "quality.json"
                config.write_text(json.dumps({"version": 1, "checks": [native]}))
                fragment = repo / "access-check.json"
                fragment.write_text(json.dumps(PERMISSION_CHECK))
                args = ("init", repo, "--add-check", fragment)
                original = config.read_bytes()
                preview = self.cli(repo, *args, "--dry-run")
                self.assertEqual(config.read_bytes(), original)
                self.assertFalse((repo / "quality").exists())
                applied = self.cli(repo, *args)
                self.assertEqual(preview["policy"], applied["policy"])
                self.assertEqual(
                    applied["policy"]["checks"], [native, PERMISSION_CHECK]
                )
                self.assertFalse(self.cli(repo, *args)["files"])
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
                saved = config.read_bytes()
                fragment.write_text(
                    json.dumps(dict(PERMISSION_CHECK, argv=["another-tool", "{junit}"]))
                )
                self.assertIn(
                    "different definition", self.cli(repo, *args, code=2)["detail"]
                )
                self.assertEqual(config.read_bytes(), saved)

    def test_required_case_identity_and_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            fragment = repo / "check.json"
            # Exit zero even when the report is unusable.
            copy = "import pathlib,sys; pathlib.Path(sys.argv[1]).write_bytes(pathlib.Path('fixture.xml').read_bytes())"
            fragment.write_text(
                json.dumps(
                    dict(PERMISSION_CHECK, argv=["{python}", "-c", copy, "{junit}"])
                )
            )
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


if __name__ == "__main__":
    unittest.main()
