"""Exercise check selection and full verification through the installed launcher."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class InstalledChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name).resolve()
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        subprocess.run(
            [ROOT / "quality", "init", self.repo], capture_output=True, check=True
        )
        self.checks = [
            {
                "id": "style",
                "kind": "command",
                "argv": ["sh", "-c", "echo style >> calls; exit 1"],
            },
            {
                "id": "unit",
                "kind": "command",
                "argv": [
                    "{python}",
                    "-c",
                    "from pathlib import Path; Path('calls').open('a').write('unit\\n')",
                ],
            },
            {"id": "receipt", "kind": "artifact", "path": "receipt.txt"},
        ]
        self.policy = self.repo / "quality.json"
        self.policy.write_text(json.dumps({"version": 1, "checks": self.checks}))
        self.git("config", "user.email", "fixture@example.org")
        self.git("config", "user.name", "Fixture")
        self.git("add", ".")
        self.git("commit", "-qm", "fixture")

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo, text=True).strip()

    def cli(self, *args, code=0):
        run = subprocess.run(
            [sys.executable, self.repo / "quality", *args, "--json"],
            cwd=self.repo,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(run.returncode, code, run.stdout + run.stderr)
        return json.loads(run.stdout)

    def test_inventory_can_list_an_empty_policy_while_verify_requires_checks(self):
        self.policy.write_text(json.dumps({"version": 1, "checks": []}))
        self.assertEqual(self.cli("checks")["checks"], [])
        self.assertIn("required check", self.cli("verify", code=2)["detail"])

    def test_named_checks_and_aggregate_share_results(self):
        ids = [c["id"] for c in self.checks]
        calls = self.repo / "calls"
        self.assertEqual([c["id"] for c in self.cli("checks")["checks"]], ids)
        self.assertIn("unknown", self.cli("check", "unknown", code=2)["detail"].lower())
        self.assertFalse(calls.exists())
        result = self.cli("check", "unit", "--base", "HEAD")
        self.assertEqual(result["phase"], "check")
        self.assertEqual([c["id"] for c in result["checks"]], ["unit"])
        self.assertEqual(calls.read_text().splitlines(), ["unit"])
        self.assertEqual(self.cli("check", "style", code=1)["checks"][0]["id"], "style")
        self.assertIn(
            "missing", self.cli("check", "receipt", code=1)["checks"][0]["detail"]
        )
        calls.unlink()
        summary = self.repo.parent / (self.repo.name + "-summary.md")
        self.addCleanup(summary.unlink, missing_ok=True)
        report = self.cli("verify", "--base", "HEAD", "--summary", summary, code=1)
        self.assertEqual([c["id"] for c in report["checks"]], ids)
        self.assertEqual(
            [c["status"] for c in report["checks"]], ["failed", "passed", "failed"]
        )
        self.assertEqual(calls.read_text().splitlines(), ["style", "unit"])
        for name, status in zip(ids, ("failed", "passed", "failed")):
            self.assertIn(f"| `{name}` | {status} |", summary.read_text())
        (self.repo / "receipt.txt").touch()
        self.assertEqual(self.cli("verify", code=1)["checks"][-1]["status"], "failed")
        (self.repo / "receipt.txt").write_text("ready")
        self.checks[0]["argv"] = ["sh", "-c", "exit 0"]
        self.policy.write_text(json.dumps({"version": 1, "checks": self.checks}))
        self.assertEqual(self.cli("verify")["status"], "passed")

    def test_focused_run_excludes_unrelated_pr_findings_and_preserves_base_errors(self):
        (self.repo / "unowned.py").write_text("x = 1\n")
        check = self.cli("check", "unit", "--base", "HEAD")
        self.assertEqual(check["comparison_base"], self.git("rev-parse", "HEAD"))
        self.assertNotIn("changes", check)
        missing = self.cli("check", "unit", "--base", "missing-base", code=2)
        self.assertEqual(missing["checks"][0]["status"], "passed")
        self.assertEqual(missing["changes"]["status"], "unavailable")
        report = self.cli("verify", "--base", "HEAD", code=1)
        self.assertIn("unowned.py", report["changes"]["unmapped"])

    def test_one_check_cannot_delegate_to_the_same_projects_gate(self):
        self.checks[0]["argv"] = ["sh", "-c", "./quality check unit"]
        self.policy.write_text(json.dumps({"version": 1, "checks": self.checks}))
        report = self.cli("verify", code=1)
        self.assertIn("must run independently", report["checks"][0]["output"])
        self.assertEqual((self.repo / "calls").read_text().splitlines(), ["unit"])

    def test_registration_requires_exactly_one_check_per_matching_suite(self):
        for tool, suffix in [("sh", "sh"), ("{python}", "py")]:
            with self.subTest(tool=tool):
                folder = self.repo / suffix
                folder.mkdir()
                suite = f"test_one.{suffix}"
                (folder / suite).write_text("exit 0" if tool == "sh" else "pass")
                rule = {
                    "id": "registration",
                    "kind": "suite-registration",
                    "cwd": suffix,
                    "files": f"test_*.{suffix}",
                    "suite_argv": [tool, "{suite}"],
                }
                fragment = self.repo / "rule.json"
                fragment.write_text(json.dumps(rule))
                self.policy.write_text(
                    json.dumps({"version": 1, "checks": self.checks})
                )
                self.cli("init", ".", "--add-check", str(fragment))
                self.assertIn(
                    "missing independent check",
                    self.cli("check", "registration", code=1)["checks"][0]["detail"],
                )
                single = {
                    "id": "case",
                    "kind": "command",
                    "cwd": suffix,
                    "argv": [tool, suite],
                }
                for additions, code in [
                    ([single], 0),
                    ([single, dict(single, id="again")], 1),
                ]:
                    self.policy.write_text(
                        json.dumps({"version": 1, "checks": [rule, *additions]})
                    )
                    report = self.cli("verify", code=code)
                    self.assertEqual(
                        report["checks"][0]["registrations"][suite],
                        [c["id"] for c in additions],
                    )
                (folder / suite).unlink()
                self.assertIn(
                    "no suites matched",
                    self.cli("check", "registration", code=1)["checks"][0]["detail"],
                )

    def test_repository_suite_requires_executed_tests(self):
        checks = json.loads((ROOT / "quality.json").read_text())["checks"]
        selected = [
            c
            for c in checks
            if c["id"] in {"independent-test-suites", "check-dispatch-tests"}
        ]
        self.policy.write_text(json.dumps({"version": 1, "checks": selected}))
        runner = self.repo / "scripts/run_test_suite.py"
        runner.parent.mkdir()
        shutil.copyfile(ROOT / "scripts/run_test_suite.py", runner)
        commands = [("check", "check-dispatch-tests"), ("verify", "--base", "HEAD")]
        suite = self.repo / "tests/test_check_dispatch.py"
        suite.parent.mkdir()
        body = "import unittest\nclass Example(unittest.TestCase):\n    def test_total(self):\n        self.assertEqual(20 + 5, {})\n"
        for source, code, diagnostic in [
            (body.format(30), 1, "25 != 30"),
            ("import unittest\n", 1, "ran 0"),
            (
                body.format(25).replace(
                    "    def test", "    @unittest.skip('fixture')\n    def test"
                ),
                1,
                "skipped 1",
            ),
            (
                body.format(30).replace(
                    "    def test", "    @unittest.expectedFailure\n    def test"
                ),
                1,
                "expected failures: 1",
            ),
            (body.format(25), 0, "Ran 1 test"),
        ]:
            with self.subTest(source=source):
                suite.write_text(source)
                for args in commands:
                    result = self.cli(*args, code=code)["checks"][-1]
                    self.assertEqual(result["status"], "failed" if code else "passed")
                    self.assertIn(diagnostic, result["output"])
        runner.write_text("pass\n")
        for args in commands:
            self.assertIn(
                "missing stdout", self.cli(*args, code=1)["checks"][-1]["detail"]
            )

    def test_suite_registration_normalizes_only_the_suite_path(self):
        suite = self.repo / "unit.sh"
        suite.write_text("exit 0\n")
        rule = {
            "id": "registration",
            "kind": "suite-registration",
            "files": "*.sh",
            "suite_argv": ["sh", "{suite}"],
        }
        direct = {"id": "direct", "kind": "command", "argv": ["sh", "unit.sh"]}
        alias = dict(direct, id="alias", argv=["sh", "./unit.sh"])
        other = dict(direct, id="other-flags", argv=["sh", "-e", "unit.sh"])
        for entries, ids, code in [
            ([alias, other], ["alias"], 0),
            ([direct, alias, other], ["direct", "alias"], 1),
        ]:
            with self.subTest(ids=ids):
                self.policy.write_text(
                    json.dumps({"version": 1, "checks": [rule, *entries]})
                )
                result = self.cli("verify", code=code)["checks"][0]
                self.assertEqual(result["registrations"]["unit.sh"], ids)

    def test_suite_registration_honors_git_ignores_and_explicit_opt_in(self):
        folder = self.repo / "pkg"
        folder.mkdir()
        (folder / ".gitignore").write_text("vendor/\n")
        (folder / "vendor").mkdir()
        for name in (
            "local.case.sh",
            "vendor/tracked.case.sh",
            "vendor/generated.case.sh",
        ):
            (folder / name).write_text("exit 0\n")
        self.git("add", "-f", "pkg/vendor/tracked.case.sh")
        rules = [
            {
                "id": "suite-list",
                "kind": "suite-registration",
                "cwd": "pkg",
                "files": "**/*.case.sh",
                "suite_argv": ["sh", "{suite}"],
            }
        ]
        for i, file in enumerate(("local.case.sh", "vendor/tracked.case.sh")):
            rules.append(
                {
                    "id": f"suite-{i}",
                    "kind": "command",
                    "cwd": "pkg",
                    "argv": ["sh", file],
                }
            )
        self.policy.write_text(json.dumps({"version": 1, "checks": rules}))
        registered = self.cli("verify")["checks"][0]["registrations"]
        self.assertEqual(set(registered), {"local.case.sh", "vendor/tracked.case.sh"})
        rules[0]["include_ignored"] = True
        self.policy.write_text(json.dumps({"version": 1, "checks": rules}))
        registered = self.cli("verify", code=1)["checks"][0]["registrations"]
        self.assertEqual(registered["vendor/generated.case.sh"], [])

    def test_aggregate_rejects_missing_duplicate_and_unexpected_results(self):
        sys.path.insert(0, str(self.repo / ".quality"))
        try:
            from runner import checks_passed
        finally:
            sys.path.pop(0)
        required = {"id": "unit"}
        advisory = {"id": "comments", "mode": "review"}
        passed = {"id": "unit", "status": "passed"}
        warning = {"id": "comments", "status": "warning"}
        self.assertTrue(checks_passed([required, advisory], [passed, warning]))
        for invalid in (
            [],
            [passed],
            [passed, passed],
            [passed, warning, passed],
            [dict(passed, status="warning"), warning],
            [passed, dict(warning, status="error")],
        ):
            self.assertFalse(checks_passed([required, advisory], invalid))


if __name__ == "__main__":
    unittest.main()
