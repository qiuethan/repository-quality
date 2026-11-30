"""Exercise advisory complexity comparisons through an installed launcher."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "tests/typescript/node_modules/.complexity-fixture"


class ComplexityReview(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.repo = Path(temporary.name)
        self.git("init", "-q")
        self.git("config", "user.email", "fixture@example.org")
        self.git("config", "user.name", "Fixture")
        self.repo.joinpath("unit.py").write_text("def select(x):\n    return x\n")
        self.git("add", ".")
        self.git("commit", "-qm", "base")

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo, text=True).strip()

    def cli(self, *args, code=0):
        binary = ROOT / "quality" if args[0] == "init" else self.repo / "quality"
        result = subprocess.run(
            [sys.executable, binary, *args, "--json"],
            cwd=self.repo,
            text=True,
            capture_output=True,
            env=dict(os.environ, PYTHONPATH=str(LIB)),
        )
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def install(self):
        return self.cli("init", ".", "--enable-intent", "complexity-growth")

    def check(self):
        return self.cli("check", "complexity-growth")["checks"][0]

    def test_install_and_native_growth(self):
        plan = self.install()
        self.assertEqual(plan["policy"]["checks"][0]["mode"], "review")
        config = self.repo / "quality.json"
        policy = json.loads(config.read_text())
        review = next(c for c in policy["checks"] if c["id"] == "complexity-growth")
        review["threshold"] = 1
        policy["checks"].append(
            {
                "id": "unit",
                "kind": "command",
                "argv": ["{python}", "-V"],
                "applies_to": ["unit.py"],
            }
        )
        config.write_text(json.dumps(policy))
        self.assertEqual(self.install()["files"], [])
        unit = self.repo / "unit.py"
        original = unit.read_text()
        unit.write_text(original + "# comment\n")
        self.assertEqual(self.check()["status"], "passed")
        unit.write_text("def select(x):\n    if x:\n        return x\n    return 0\n")
        report = self.cli(
            "verify", "--base", "HEAD", "--summary", str(self.repo / "summary.md")
        )
        finding = next(c for c in report["checks"] if c["id"] == "complexity-growth")
        self.assertEqual(
            (report["status"], finding["status"], finding["role"]),
            ("passed", "warning", "advisory"),
        )
        self.assertEqual(
            [
                (f["name"], f["before"], f["after"], f["line"])
                for f in finding["findings"]
            ],
            [("select", 1, 2, 1)],
        )
        self.assertIn("select", (self.repo / "summary.md").read_text())
        self.git("add", "unit.py")
        self.git("commit", "-qm", "previously complicated")
        unit.write_text("# heading\n" + unit.read_text())
        self.assertEqual(self.check()["status"], "passed")
        self.git("mv", "unit.py", "renamed.py")
        self.assertEqual(self.check()["findings"], [])
        (self.repo / "renamed.py").write_text(original)
        self.assertEqual(self.check()["findings"], [])

    def test_custom_analyzer_and_incomplete_evidence_stay_advisory(self):
        # This project uses a Node producer and an application-specific file type.
        rules = self.repo / "routing.flow"
        rules.write_text("route\n")
        self.git("add", "routing.flow")
        self.git("commit", "-qm", "original flow")
        script = self.repo / "analyze.cjs"
        script.write_text("""
const fs = require('node:fs');
const [manifest, report] = process.argv.slice(2);
const rows = {};
for (const [name, source] of Object.entries(JSON.parse(fs.readFileSync(manifest)))) {
  const decisions = fs.readFileSync(source, 'utf8').match(/^when /gm) || [];
  rows[name] = [{name: 'route', line: 1, complexity: 1 + decisions.length}];
}
fs.writeFileSync(report, JSON.stringify(rows));
""")
        check = {
            "id": "flow",
            "kind": "complexity-review",
            "mode": "review",
            "filenames": ["*.flow"],
            "threshold": 2,
            "argv": ["node", "analyze.cjs", "{inputs}", "{report}"],
        }
        rule = self.repo / "rule.json"
        rule.write_text(json.dumps(check))
        required = self.repo / "required.json"
        required.write_text(
            json.dumps({"id": "source", "kind": "artifact", "path": "routing.flow"})
        )
        self.cli("init", ".", "--add-check", str(rule), "--add-check", str(required))
        rules.write_text("route\nwhen local\n")
        self.assertEqual(self.cli("verify")["checks"][0]["status"], "passed")
        rules.write_text("route\nwhen local\nwhen remote\n")
        review = self.cli("verify")["checks"][0]
        self.assertEqual(
            [(r["name"], r["before"], r["after"]) for r in review["findings"]],
            [("route", 1, 3)],
        )
        (self.repo / "new.flow").write_text(
            "route\nwhen local\nwhen remote\nwhen fallback\n"
        )
        review = self.cli("verify")["checks"][0]
        self.assertIn(
            ("new.flow", None, 4),
            [(r["path"], r["before"], r["after"]) for r in review["findings"]],
        )
        # A successful base run must never supply evidence for the working tree.
        producer = script.read_text()
        script.write_text(
            producer.replace(
                "fs.writeFileSync(report, JSON.stringify(rows));",
                "if (!('new.flow' in rows)) fs.writeFileSync(report, JSON.stringify(rows));",
            )
        )
        missing = self.cli("verify")["checks"][0]
        self.assertEqual(missing["status"], "warning")
        self.assertIn("fresh", missing["detail"])
        for broken, message in [
            ("", "fresh"),
            (
                "require('fs').writeFileSync(process.argv[3],'{}')",
                "every selected file",
            ),
            ("process.exit(1)", "exit 1"),
        ]:
            with self.subTest(message=message):
                script.write_text(broken)
                result = self.cli("verify")
                self.assertEqual(result["status"], "passed")
                self.assertEqual(result["checks"][0]["status"], "warning")
                self.assertIn(message, result["checks"][0]["detail"])

    def test_an_advisory_finding_keeps_required_failures_and_configuration_errors(self):
        self.install()
        path = self.repo / "quality.json"
        config = json.loads(path.read_text())
        rule = config["checks"][0]
        rule["threshold"] = 1
        (self.repo / "unit.py").write_text("def select(x):\n    return x or 0\n")
        config["checks"].append(
            {
                "id": "broken",
                "kind": "command",
                "argv": ["{python}", "-c", "raise SystemExit(1)"],
            }
        )
        path.write_text(json.dumps(config))
        report = self.cli("verify", code=1)
        self.assertEqual([c["status"] for c in report["checks"]], ["warning", "failed"])
        for change in (
            {"threshold": True},
            {"mode": "block"},
            {"argv": ["echo", "{inputs}"]},
            {"exclude": "src"},
        ):
            with self.subTest(change=change):
                config["checks"][0] = dict(rule, **change)
                path.write_text(json.dumps(config))
                self.assertEqual(self.cli("verify", code=2)["status"], "error")
