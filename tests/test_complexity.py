"""Exercise advisory complexity comparisons through an installed launcher."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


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

    def cli(self, *args, code=0, **env):
        binary = ROOT / "quality" if args[0] == "init" else self.repo / "quality"
        result = subprocess.run(
            [sys.executable, binary, *args, "--json"],
            cwd=self.repo,
            text=True,
            capture_output=True,
            env={**os.environ, "PYTHONNOUSERSITE": "1", "PYTHONPATH": "", **env},
        )
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def install(self):
        return self.cli("init", ".")

    def check(self):
        return self.cli("check", "complexity-growth")["checks"][0]

    def test_install_and_native_growth(self):
        plan = self.install()
        checks = plan["policy"]["checks"]
        self.assertEqual(
            [
                (c["kind"], c["mode"])
                for c in checks
                if c["kind"] == "complexity-review"
            ],
            [("complexity-review", "review")],
        )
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

    def test_default_respects_owner_removal_explicit_config_and_applicability(self):
        source = self.repo / "unit.py"
        source.rename(self.repo / "manual.txt")
        self.assertNotIn(
            "complexity-review",
            [c["kind"] for c in self.cli("init", ".", "--dry-run")["policy"]["checks"]],
        )
        (self.repo / "manual.txt").rename(source)
        cfg = {
            "version": 1,
            "checks": [{"id": "source", "kind": "artifact", "path": "unit.py"}],
        }
        explicit = self.repo / "chosen.json"
        raw = json.dumps(cfg, indent=3)
        explicit.write_text(raw)
        self.assertEqual(
            self.cli("init", ".", "--config", str(explicit))["policy"], cfg
        )
        policy = self.repo / "quality.json"
        self.assertEqual(policy.read_text(), raw)
        self.assertEqual(self.install()["files"], [])
        selected = self.cli("init", ".", "--enable-intent", "complexity-growth")
        self.assertEqual(len(selected["policy"]["checks"]), 2)
        policy.write_text(raw)
        self.assertEqual(self.install()["files"], [])
        self.assertEqual(policy.read_text(), raw)

    def test_existing_ci_can_run_default_warning_on_a_committed_change(self):
        self.repo.joinpath("Makefile").write_text("check:\n\tgit --version\n")
        workflow = self.repo / ".github/workflows/test.yml"
        workflow.parent.mkdir(parents=True)
        original = (
            "on: pull_request\njobs:\n  check:\n    runs-on: ubuntu-latest\n    steps:\n"
            "      - uses: actions/checkout@v4\n        with: {fetch-depth: 0}\n"
            "      - run: make check\n"
        )
        workflow.write_text(original)
        preview = self.cli("init", ".", "--dry-run")
        plan = self.install()
        self.assertEqual(preview, plan)
        self.assertEqual(workflow.read_text(), original)
        integration = plan["ci"]["integration"]
        self.assertEqual(integration["status"], "managed")
        self.assertTrue((self.repo / ".github/workflows/quality.yml").is_file())
        step = integration["alternative"]["step"]
        self.assertEqual(step["run"], "./quality verify")
        self.assertIn("QUALITY_DIFF_BASE", step["env"])
        base = self.git("rev-parse", "HEAD")
        self.repo.joinpath("unit.py").write_text(
            "def select(x):\n"
            + "".join(f"    if x == {i}: return {i}\n" for i in range(11))
        )
        self.git("add", ".")
        self.git("commit", "-qm", "new branches")
        report = self.cli("verify", QUALITY_DIFF_BASE=base)
        self.assertEqual(report["status"], "passed")
        reviewed = next(c for c in report["checks"] if c["kind"] == "complexity-review")
        self.assertEqual(
            [(f["before"], f["after"]) for f in reviewed["findings"]], [(1, 12)]
        )
        self.assertNotIn("changes", report)
        self.assertEqual(self.check()["findings"], [])
        explicit = self.cli(
            "check", "complexity-growth", "--base", "HEAD", QUALITY_DIFF_BASE=base
        )
        self.assertEqual(explicit["checks"][0]["findings"], [])
        (self.repo / ".github/workflows/quality.yml").unlink()
        workflow.write_text(
            original.replace(
                "run: make check",
                "run: ./quality verify\n        env:\n          QUALITY_DIFF_BASE: "
                + step["env"]["QUALITY_DIFF_BASE"],
            )
        )
        self.assertEqual(
            self.cli("init", ".", "--dry-run")["ci"]["integration"]["status"],
            "declared",
        )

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
        plan = self.cli(
            "init", ".", "--add-check", str(rule), "--add-check", str(required)
        )
        self.assertEqual(
            [
                c["id"]
                for c in plan["policy"]["checks"]
                if c["kind"] in {"artifact", "complexity-review"}
            ],
            ["flow", "source"],
        )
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
        rule = next(c for c in config["checks"] if c["kind"] == "complexity-review")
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
        self.assertEqual(
            {
                c["id"]: c["status"]
                for c in report["checks"]
                if c["id"] in {"broken", "complexity-growth"}
            },
            {"complexity-growth": "warning", "broken": "failed"},
        )
        for change in (
            {"threshold": True},
            {"mode": "block"},
            {"argv": ["echo", "{inputs}"]},
            {"exclude": "src"},
        ):
            with self.subTest(change=change):
                index = next(
                    i for i, c in enumerate(config["checks"]) if c["id"] == rule["id"]
                )
                config["checks"][index] = dict(rule, **change)
                path.write_text(json.dumps(config))
                self.assertEqual(self.cli("verify", code=2)["status"], "error")
