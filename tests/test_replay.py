"""A replay must attribute a failure to the selected regression."""

import io
import json
import os
import runpy
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
driver = runpy.run_path(str(ROOT / "benchmarks/replay_history.py"))
measure = driver["measure"]


class ReplayEvidence(unittest.TestCase):
    def result(self, output, code, **kwargs):
        # Emit the supplied result through the same subprocess path as the real suites.
        argv = [
            sys.executable,
            "-c",
            "import sys; print(sys.argv[1]); sys.exit(int(sys.argv[2]))",
            output,
            str(code),
        ]
        stdout = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(io.StringIO()):
            passed = measure(ROOT, argv, os.environ, "fixture", "test", **kwargs)
        self.assertEqual(
            json.loads(stdout.getvalue())["expected_result_observed"], passed
        )
        return passed

    def test_replay_with_a_local_history_and_a_changed_policy(self):
        with tempfile.TemporaryDirectory() as tmp:
            parent_dir = Path(tmp)
            source = parent_dir / "upstream"
            source.mkdir()

            def git(*args):
                return subprocess.check_output(
                    ["git", *args], cwd=source, text=True
                ).strip()

            git("init", "-q")
            git("config", "user.email", "fixture@example.org")
            git("config", "user.name", "Fixture")
            (source / "Makefile").write_text("check:\n\tpython3 assertion.py\n")
            (source / "cart.py").write_text("total = 1\n")
            (source / "assertion.py").write_text(
                "from cart import total\nassert total == 1\nprint('observed cart')\n"
            )
            git("add", ".")
            git("commit", "-qm", "baseline")
            parent = git("rev-parse", "HEAD")
            (source / "cart.py").write_text("total = 2\n")
            (source / "assertion.py").write_text(
                "from cart import total\nassert total == 2, 'wrong total'\nprint('observed cart')\n"
            )
            git("commit", "-qam", "fix cart")
            case = {
                "parent": parent,
                "fix": git("rev-parse", "HEAD"),
                "cwd": ".",
                "test": "assertion.py",
                "focus": [sys.executable, "assertion.py"],
                "native": [(".", ["make", "check"])],
                "failure": ["wrong total"],
                "original_pass": "observed cart",
                "fixed_pass": "observed cart",
                "control": ("cart.py", "#"),
            }
            with (
                patch.dict(driver["CASES"], {"local": case}),
                redirect_stdout(io.StringIO()) as stdout,
            ):
                self.assertTrue(
                    driver["replay"]("local", parent_dir / "run", str(source))
                )
                records = [json.loads(line) for line in stdout.getvalue().splitlines()]
                self.assertEqual(
                    {
                        r["state"]
                        for r in records
                        if r.get("check") == "installed policy"
                    },
                    {"original parent", "faulty", "fixed", "benign"},
                )
                (source / "Makefile").unlink()
                (source / "package.json").write_text('{"scripts":{"test":"jest"}}')
                git("add", "-A")
                git("commit", "-qm", "defer test gate for review")
                parent = git("rev-parse", "HEAD")
                git("commit", "-q", "--allow-empty", "-m", "keep deferred policy")
                case.update(parent=parent, fix=git("rev-parse", "HEAD"))
                with self.assertRaisesRegex(
                    ValueError, "Expected 1 native checks, found 0"
                ):
                    driver["replay"]("local", parent_dir / "drift", str(source))

    def test_website_comparison_requires_the_entire_reported_suite(self):
        checks = [
            {
                "id": "client." + cmd,
                "kind": "command",
                "cwd": "client",
                "argv": ["npm", "run", cmd],
            }
            for cmd in ("lint", "typecheck", "test")
        ]
        case = driver["CASES"]["website"]
        compare = driver["check_native_comparison"]
        with self.assertRaises(ValueError):
            compare(checks, case)
        checks[-1].update(
            kind="test-report",
            format="jest-json",
            argv=["npm", "run", "test", "--", "--json", "--outputFile={report}"],
        )
        compare(checks, case)
        checks[-1]["argv"].append("--onlyChanged")
        with self.assertRaises(ValueError):
            compare(checks, case)

    def test_passing_installed_report_needs_an_executed_case_count(self):
        for kind in ("test-report", "junit"):
            check = {"id": "suite", "kind": kind, "status": "passed"}
            for count in (None, 0, True, 1):
                with self.subTest(kind=kind, count=count):
                    if count is not None:
                        check["tests"] = count
                    self.assertEqual(
                        self.result(json.dumps({"checks": [check]}), 0, installed=True),
                        type(count) is int and count > 0,
                    )

    def test_specific_assertion_and_exit_are_both_required(self):
        markers = ["provider regression", "Received: false"]
        self.assertTrue(
            self.result("provider regression: Received: false", 1, failure=markers)
        )
        self.assertFalse(
            self.result("provider regression: missing runtime", 1, failure=markers)
        )
        self.assertFalse(
            self.result("provider regression: Received: false", 0, failure=markers)
        )
        self.assertFalse(self.result("no tests selected", 0, success="4 passed"))

    def test_an_additional_installed_error_is_reported(self):
        checks = [{"id": "unit", "status": "failed", "output": "wrong result"}]
        self.assertTrue(
            self.result(
                json.dumps({"checks": checks}),
                1,
                failure=["wrong result"],
                installed=True,
            )
        )
        checks.append({"id": "lint", "status": "error", "output": "tool missing"})
        self.assertFalse(
            self.result(
                json.dumps({"checks": checks}),
                1,
                failure=["wrong result"],
                installed=True,
            )
        )

    def test_advisory_does_not_supply_regression_evidence(self):
        warning = {
            "id": "complexity",
            "role": "advisory",
            "status": "warning",
            "detail": "expected witness",
        }
        gate = {"id": "suite", "role": "required", "status": "passed"}
        checks = [gate, warning]
        self.assertTrue(self.result(json.dumps({"checks": checks}), 0, installed=True))
        gate.update(status="failed", output="unrelated failure")
        self.assertFalse(
            self.result(
                json.dumps({"checks": checks}),
                1,
                failure=["expected witness"],
                installed=True,
            )
        )
        gate["output"] = "expected witness"
        self.assertTrue(
            self.result(
                json.dumps({"checks": checks}),
                1,
                failure=["expected witness"],
                installed=True,
            )
        )


if __name__ == "__main__":
    unittest.main()
