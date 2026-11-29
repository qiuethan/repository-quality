"""A replay must attribute a failure to the selected regression."""

import io
import json
import os
import runpy
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
measure = runpy.run_path(str(ROOT / "benchmarks/replay_history.py"))["measure"]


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


if __name__ == "__main__":
    unittest.main()
