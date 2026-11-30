"""Run a regression recipe through the installed launcher in a nested legacy project."""

import hashlib
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1] / "quality"


class InstalledReplay(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.temp = Path(tmp.name).resolve()
        self.project = self.temp / "repo" / "app"
        self.project.mkdir(parents=True)
        self.git("init", "-q", "..")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@localhost")
        self.code = self.project / "total.cjs"
        self.test = self.project / "test.cjs"
        self.code.write_text("module.exports = 5;\n")
        self.test.write_text("console.log('old test passed');\n")
        self.bad = self.commit()
        self.code.write_text("module.exports = 6;\n")
        self.test.write_text(
            "require('node:fs').accessSync('ready');\n"
            "const n = require('./total.cjs');\n"
            "console.log('computed total = ' + n);\n"
            "process.exit(n === 6 ? 0 : 1);\n"
        )
        self.good = self.commit()
        self.tool = self.temp / "tools" / "quality"
        self.tool.parent.mkdir()
        subprocess.run(
            [TOOL, "init", self.tool.parent], capture_output=True, check=True
        )
        self.case = {
            "version": 1,
            "bad": self.bad,
            "good": self.good,
            "fixtures": ["test.cjs"],
            "setup": [["node", "-e", "require('node:fs').writeFileSync('ready','')"]],
            "argv": ["node", "test.cjs"],
            "failure_contains": ["computed total = 5"],
            "success_contains": ["computed total = 6"],
        }

    def git(self, *args):
        return subprocess.check_output(
            [
                "git",
                "-c",
                "core.hooksPath=/dev/null",
                "-c",
                "commit.gpgSign=false",
                *args,
            ],
            cwd=self.project,
            text=True,
        ).strip()

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-qm", "fixture")
        return self.git("rev-parse", "HEAD")

    def replay(self, expected):
        path = self.temp / "case.json"
        path.write_text(json.dumps(self.case))
        proc = subprocess.run(
            [self.tool, "replay", path, "--repo", self.project, "--json"],
            cwd=self.temp,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        self.assertEqual(proc.returncode, expected, proc.stdout + proc.stderr)
        self.assertTrue(proc.stdout.strip(), proc.stderr)
        return json.loads(proc.stdout)

    def test_same_corrected_test_on_two_commits_preserves_dirty_checkout(self):
        digest = hashlib.sha256(self.test.read_bytes()).hexdigest()
        self.test.write_text("uncommitted work\n")
        before = self.git("status", "--porcelain")
        report = self.replay(0)
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["fixtures"], {"test.cjs": digest})
        for name, ref, code in (("bad", self.bad, 1), ("good", self.good, 0)):
            result = report["runs"][name]
            self.assertEqual(result["commit"], ref)
            self.assertEqual(result["test"]["exit_code"], code)
        self.assertEqual(self.git("status", "--porcelain"), before)
        self.assertEqual(self.test.read_text(), "uncommitted work\n")
        self.assertFalse((self.project / "ready").exists())

    def test_default_policy_runs_live_and_historical_cases(self):
        directory = self.project / "regressions"
        directory.mkdir()
        recipe = directory / "total.json"
        recipe.write_text(json.dumps(self.case))
        (self.project / "ready").touch()
        original = self.test.read_bytes()
        self.test.unlink()
        subprocess.run([TOOL, "init", self.project], capture_output=True, check=True)

        def verify(code):
            proc = subprocess.run(
                [self.project / "quality", "verify", "--json"],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(proc.returncode, code, proc.stdout + proc.stderr)
            return {c["kind"]: c for c in json.loads(proc.stdout)["checks"]}

        self.assertEqual(verify(0)["regression"]["status"], "warning")
        self.test.write_bytes(original)
        reports = verify(0)
        self.assertEqual(reports["regression"]["status"], "passed")
        self.assertEqual(
            reports["historical-replay"]["runs"]["bad"]["test"]["exit_code"], 1
        )
        recipe.write_text(json.dumps(dict(self.case, bad="missing-revision")))
        self.assertEqual(verify(0)["historical-replay"]["status"], "warning")
        recipe.write_text(
            json.dumps(dict(self.case, failure_contains=["wrong witness"]))
        )
        self.assertEqual(verify(1)["historical-replay"]["status"], "failed")

    def test_requires_expected_exit_and_positive_evidence_on_both_commits(self):
        for change, side in [
            ({"failure_contains": ["different assertion"]}, "bad"),
            ({"failure_exit": 7}, "bad"),
            ({"success_contains": ["a test that never ran"]}, "good"),
            (
                {
                    "setup": [
                        [
                            "node",
                            "-e",
                            "console.log('computed total = 5'); process.exit(1)",
                        ]
                    ]
                },
                "bad",
            ),
        ]:
            with self.subTest(change=change):
                original = self.case
                self.case = dict(original, **change)
                result = self.replay(1)
                self.assertEqual(result["runs"][side]["status"], "failed")
                self.case = original

    def test_rejects_same_commit_and_paths_outside_checkout(self):
        for change in (
            {"bad": self.good},
            {"fixtures": ["../file"]},
            {"cwd": ".git"},
            {"fixtures": ["missing"]},
        ):
            with self.subTest(change=change):
                original = self.case
                self.case = dict(original, **change)
                self.assertEqual(self.replay(2)["status"], "error")
                self.case = original

    def test_fixture_overlay_never_modifies_a_setup_created_hardlink_target(self):
        external = self.temp / "shared-test.cjs"
        original = "console.log('old test passed');\n"
        external.write_text(original)
        self.case["setup"].append(
            [
                "node",
                "-e",
                "const fs = require('node:fs'); if (require('./total.cjs') === 5) { fs.unlinkSync('test.cjs'); fs.linkSync(process.argv[1], 'test.cjs'); }",
                str(external),
            ]
        )
        self.replay(0)
        self.assertEqual(external.read_text(), original)

    def test_assertion_is_found_across_log_chunks_outside_the_displayed_tail(self):
        self.case["argv"] = [
            "node",
            "-e",
            """const n = require('./total.cjs');
const fs = require('node:fs');
fs.writeSync(1, 'x'.repeat(65530) + 'computed total = ' + n + 'y'.repeat(20000));
process.exit(n === 6 ? 0 : 1);""",
        ]
        report = self.replay(0)
        for run in report["runs"].values():
            self.assertNotIn("computed total", run["test"]["output"])
            self.assertEqual(run["test"]["matched"], run["expected_output"])


if __name__ == "__main__":
    unittest.main()
