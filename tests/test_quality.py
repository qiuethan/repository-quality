import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def invoke(launcher, *args, cwd=None):
    return subprocess.run(
        [sys.executable, str(launcher), *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


class QualityCLI(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name).resolve()
        self.launcher = self.repo / "quality"
        result = invoke(ROOT / "quality", "init", str(self.repo))
        self.assertEqual(result.returncode, 0, result.stderr)

    def policy(self, checks, **extra):
        (self.repo / "quality.json").write_text(
            json.dumps({"version": 1, "checks": checks, **extra})
        )

    def run_report(self, expected, phase="verify"):
        result = invoke(self.launcher, phase, "--json", cwd=ROOT)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def test_strict_policy(self):
        c = {"id": "x", "kind": "command", "argv": ["{python}", "-V"]}
        for invalid in (
            [],
            [c, c],
            [dict(c, skip=True)],
            [dict(c, cwd="../")],
            [dict(c, timeout=True)],
            [dict(c, kind="unknown")],
        ):
            with self.subTest(invalid=invalid):
                self.policy(invalid)
                self.assertEqual(self.run_report(2)["status"], "error")
        (self.repo / "quality.json").write_text('{"version":1,"checks":[],"checks":[]}')
        self.assertIn("duplicate JSON key", self.run_report(2)["detail"])

    def test_report_identifies_the_policy_runner_and_command_used(self):
        argv = ["{python}", "-V"]
        self.policy([{"id": "runtime", "kind": "command", "argv": argv}])
        report = self.run_report(0)
        provenance = report.get("provenance", {})
        policy = self.repo / "quality.json"
        self.assertEqual(
            provenance.get("policy_sha256"),
            hashlib.sha256(policy.read_bytes()).hexdigest(),
        )
        self.assertEqual(provenance["policy_version"], 1)
        self.assertRegex(provenance["runner_sha256"], "^[a-f0-9]{64}$")
        self.assertEqual(
            (report["checks"][0]["argv"], report["checks"][0]["cwd"]), (argv, ".")
        )
        policy.write_bytes(policy.read_bytes() + b"\n")
        changed_policy = self.run_report(0)["provenance"]
        self.assertNotEqual(
            changed_policy["policy_sha256"], provenance["policy_sha256"]
        )
        self.assertEqual(changed_policy["runner_sha256"], provenance["runner_sha256"])
        with (self.repo / ".quality/checks.py").open("a") as file:
            file.write("\n# local customization\n")
        self.assertIn("digest mismatch", self.run_report(2)["detail"])
        (self.repo / ".quality-version").unlink()
        self.assertNotEqual(
            self.run_report(0)["provenance"]["runner_sha256"],
            provenance["runner_sha256"],
        )

    def test_process_failures_all_reported_and_arg_boundaries_preserved(self):
        (self.repo / "nested").mkdir()
        self.policy(
            [
                {"id": "missing", "kind": "command", "argv": ["./no-such-command"]},
                {
                    "id": "bad",
                    "kind": "command",
                    "argv": ["{python}", "-c", "raise SystemExit(8)"],
                },
                {
                    "id": "args",
                    "kind": "command",
                    "cwd": "nested",
                    "argv": [
                        "{python}",
                        "-c",
                        "import pathlib,sys; assert pathlib.Path.cwd().name=='nested' and sys.argv[1]=='a b'",
                        "a b",
                    ],
                },
                {
                    "id": "slow",
                    "kind": "command",
                    "timeout": 1,
                    "argv": ["{python}", "-c", "import time; time.sleep(30)"],
                },
            ]
        )
        results = self.run_report(1)["checks"]
        self.assertEqual(
            [c["status"] for c in results], ["error", "failed", "passed", "error"]
        )
        self.assertEqual(results[1]["exit_code"], 8)
        self.assertIn("timed out", results[3]["detail"])

    def test_bootstrap_separate_and_stops_on_failure(self):
        self.policy(
            [{"id": "out", "kind": "artifact", "path": "dep"}],
            bootstrap=[
                {
                    "id": "install",
                    "kind": "command",
                    "argv": [
                        "{python}",
                        "-c",
                        "from pathlib import Path; Path('dep').write_text('installed')",
                    ],
                }
            ],
        )
        self.run_report(1)
        self.run_report(0, "bootstrap")
        self.run_report(0)
        self.policy(
            [{"id": "out", "kind": "artifact", "path": "dep"}],
            bootstrap=[
                {
                    "id": "bad",
                    "kind": "command",
                    "argv": ["{python}", "-c", "raise SystemExit(7)"],
                },
                {"id": "next", "kind": "command", "argv": ["{python}", "-V"]},
            ],
        )
        blocked = self.run_report(1, "bootstrap")
        self.assertEqual([c["id"] for c in blocked["checks"]], ["bad"])
        self.assertEqual(blocked.get("not_run"), [{"id": "next", "blocked_by": "bad"}])

    def test_failed_make_check_resolves_unique_pytest_location(self):
        node = "tests/test_refresh.py::test_release"
        (self.repo / "Makefile").write_text(
            f"check:\n\t@echo 'FAILED {node}[0] - AssertionError'\n\t@false\n"
        )
        self.policy([{"id": "suite", "kind": "command", "argv": ["make", "check"]}])
        for name in ("api", "worker"):
            project = self.repo / name
            (project / "tests").mkdir(parents=True)
            (project / "pytest.ini").touch()
            (project / "uv.lock").touch()
            (project / "tests/test_refresh.py").touch()
            check = self.run_report(1)["checks"][0]
            if name == "api":
                self.assertEqual(
                    check.get("reruns"),
                    [{"cwd": "api", "argv": ["uv", "run", "pytest", "-q", node]}],
                )
            else:
                self.assertFalse(check.get("reruns"))

    def test_jest_failure_suggests_only_an_existing_project_test(self):
        (self.repo / "package.json").write_text('{"scripts":{"test":"jest"}}')
        binary = self.repo / "node_modules/.bin/jest"
        binary.parent.mkdir(parents=True)
        binary.write_text(
            "#!/bin/sh\necho 'FAIL  ../outside.test.ts'\necho 'FAIL  flags.test.ts'\nexit 1\n"
        )
        binary.chmod(0o755)
        (self.repo / "flags.test.ts").touch()
        self.policy([{"id": "js", "kind": "command", "argv": ["npm", "run", "test"]}])
        expected = [
            "npm",
            "run",
            "test",
            "--",
            "--runInBand",
            "--runTestsByPath",
            "flags.test.ts",
        ]
        self.assertEqual(
            self.run_report(1)["checks"][0].get("reruns"),
            [{"cwd": ".", "argv": expected}],
        )

    def test_coverage_requires_executed_lines_within_its_declared_scope(self):
        for directory in ("src", "src-other"):
            source = self.repo / directory
            source.mkdir()
            (source / "cart").write_text("return total\n")
        report_file = self.repo / "readings.xml"
        for producer in (
            ["sh", "-c", 'cat readings.xml > "$1"', "_", "{coverage}"],
            [
                "{python}",
                "-c",
                "import shutil,sys; shutil.copyfile('readings.xml', sys.argv[1])",
                "{coverage}",
            ],
        ):
            self.policy(
                [
                    {
                        "id": "cart",
                        "kind": "coverage",
                        "argv": producer,
                        "applies_to": ["src"],
                    }
                ]
            )
            for path, hits, expected in (
                ("src/cart", 0, 1),
                ("src-other/cart", 1, 1),
                ("src/deleted", 1, 1),
                ("src/cart", 1, 0),
            ):
                with self.subTest(producer=producer[0], path=path, hits=hits):
                    report_file.write_text(
                        f'<coverage><packages><package><classes><class filename="{path}">'
                        f'<lines><line number="1" hits="{hits}"/></lines></class></classes></package></packages></coverage>'
                    )
                    result = self.run_report(expected)["checks"][0]
                    self.assertEqual(
                        result["status"], "failed" if expected else "passed"
                    )
                    self.assertEqual(
                        result.get("executed_lines_in_scope"), 0 if expected else 1
                    )
                    if expected:
                        self.assertIn("no executed lines", result["detail"].lower())
            report_file.unlink()
            self.assertEqual(self.run_report(1)["checks"][0]["status"], "failed")

    @staticmethod
    def one_passing_jest_case():
        case = {
            "ancestorTitles": ["cart"],
            "title": "total",
            "status": "passed",
            "failureMessages": [],
            "failing": False,
        }
        suite = {"assertionResults": [case], "status": "passed"}
        return {
            "success": True,
            "wasInterrupted": False,
            "testResults": [suite],
            "numTotalTestSuites": 1,
            "numPassedTestSuites": 1,
            "numFailedTestSuites": 0,
            "numPendingTestSuites": 0,
            "numRuntimeErrorTestSuites": 0,
            "numTotalTests": 1,
            "numPassedTests": 1,
            "numFailedTests": 0,
            "numPendingTests": 0,
            "numTodoTests": 0,
        }

    def test_project_test_reports_share_named_case_and_execution_requirements(self):
        for fmt, producer, evidence in (
            (
                "jest-json",
                ["sh", "-c", 'cat evidence > "$1"', "_", "{report}"],
                json.dumps(self.one_passing_jest_case()),
            ),
            (
                "junit",
                [
                    "{python}",
                    "-c",
                    "import shutil,sys; shutil.copyfile('evidence',sys.argv[1])",
                    "{report}",
                ],
                '<testsuite><testcase classname="cart" name="total"/></testsuite>',
            ),
        ):
            with self.subTest(format=fmt):
                rule = {
                    "id": "cart",
                    "kind": "test-report",
                    "format": fmt,
                    "argv": producer,
                    "required_cases": [{"classname": "cart", "name": "total"}],
                }
                self.policy([rule])
                path = self.repo / "evidence"
                path.write_text(evidence)
                self.assertEqual(self.run_report(0)["checks"][0]["tests"], 1)
                self.policy([dict(rule, minimum_tests=2)])
                self.assertIn(
                    "expected at least 2", self.run_report(1)["checks"][0]["detail"]
                )
                self.policy(
                    [
                        dict(
                            rule,
                            required_cases=[{"classname": "cart", "name": "other"}],
                        )
                    ]
                )
                self.assertIn(
                    "missing required test case",
                    self.run_report(1)["checks"][0]["detail"],
                )
                self.policy([rule])
                path.unlink()
                self.assertEqual(self.run_report(1)["checks"][0]["status"], "failed")

    def test_jest_report_rejects_skipped_assertions_and_inconsistent_results(self):
        self.policy(
            [
                {
                    "id": "cart",
                    "kind": "test-report",
                    "format": "jest-json",
                    "argv": ["sh", "-c", 'cat evidence > "$1"', "_", "{report}"],
                }
            ]
        )
        good = self.one_passing_jest_case()
        suite = good["testResults"][0]
        assertion = suite["assertionResults"][0]
        reports = [
            dict(good, **change)
            for change in (
                {"wasInterrupted": True},
                {"numTotalTests": 2},
                {"numPassedTests": True},
                {"success": False},
                {"testResults": []},
                {"testResults": [dict(suite, assertionResults=[])]},
            )
        ]
        for change in (
            {"status": "failed"},
            {"status": "pending"},
            {"status": "todo"},
            {"failing": True},
            {"title": ""},
        ):
            cases = [dict(assertion, **change)]
            reports.append(
                dict(good, testResults=[dict(suite, assertionResults=cases)])
            )
        for report in [*reports, {}]:
            with self.subTest(report=report):
                (self.repo / "evidence").write_text(json.dumps(report))
                self.assertEqual(self.run_report(1)["checks"][0]["status"], "failed")

    def test_fresh_junit_evidence(self):
        values = [
            (None, 1),
            ("invalid", 1),
            ("<testsuite/>", 1),
            ("<testsuite><testcase><skipped/></testcase></testsuite>", 1),
            ("<testsuite><testcase><failure/></testcase></testsuite>", 1),
            ('<testsuite tests="2"><testcase/></testsuite>', 1),
            (
                '<testsuites><testsuite tests="1"><testcase name="ok"/></testsuite></testsuites>',
                0,
            ),
        ]
        checks = []
        for i, (xml, _) in enumerate(values):
            script = (
                "pass"
                if xml is None
                else "import sys,pathlib; pathlib.Path(sys.argv[1]).write_text(sys.argv[2])"
            )
            checks.append(
                {
                    "id": f"result{i}",
                    "kind": "junit",
                    "argv": ["{python}", "-c", script, "{junit}", xml or "-"],
                }
            )
        self.policy(checks)
        results = self.run_report(1)["checks"]
        self.assertEqual(
            [c["status"] == "passed" for c in results], [n == 0 for _, n in values]
        )
        self.assertEqual(results[-1]["tests"], 1)

    def test_nonzero_junit_exit_stays_failed_and_diagnostics_are_bounded(self):
        case = '<testcase name="case{}"><error message="{}"/></testcase>'
        cases = "".join(case.format(i, "x" * 600) for i in range(6))
        reports = [
            "<testsuite>" + cases + "<system-out>private log</system-out></testsuite>",
            '<testsuite><testcase name="ok"/></testsuite>',
        ]
        writer = "import pathlib,sys; pathlib.Path(sys.argv[1]).write_text(sys.argv[2]); sys.exit(7)"
        self.policy(
            [
                {
                    "id": f"suite{i}",
                    "kind": "junit",
                    "argv": ["{python}", "-c", writer, "{junit}", xml],
                }
                for i, xml in enumerate(reports)
            ]
        )
        failed, green_xml = self.run_report(1)["checks"]
        self.assertIn("exit 7", failed["detail"])
        self.assertIn("case4 (error)", failed["detail"])
        self.assertNotIn("case5", failed["detail"])
        self.assertNotIn("x" * 512, failed["detail"])
        self.assertNotIn("private log", failed["detail"])
        self.assertEqual(green_xml["status"], "failed")
        self.assertEqual(green_xml["detail"], "exit 7")

    def test_artifact_digest(self):
        path = self.repo / "model.bin"
        self.policy(
            [
                {
                    "id": "weights",
                    "kind": "artifact",
                    "path": path.name,
                    "sha256": hashlib.sha256(b"known").hexdigest(),
                }
            ]
        )
        for content in (None, b"", b"other", b"known"):
            if content is not None:
                path.write_bytes(content)
            self.run_report(0 if content == b"known" else 1)

    def test_python_import_coverage(self):
        pkg = self.repo / "src" / "app"
        (pkg / "core").mkdir(parents=True)
        (pkg / "ui").mkdir()
        (pkg / "ui" / "__init__.py").touch()
        check = {
            "id": "layers",
            "kind": "imports",
            "language": "python",
            "root": "src",
            "source": "app/core",
            "forbid": ["app/ui"],
        }
        self.policy([check])
        self.run_report(1)  # Empty scope cannot pass.
        file = pkg / "core" / "entry.py"
        for source, status in [
            ("import json", 0),
            ("from .. import ui", 1),
            ("from app.ui import render", 1),
            ("import app.ui", 1),
            ("from . import bad syntax", 1),
        ]:
            file.write_text(source)
            self.run_report(status)
        self.policy([dict(check, language="go")])
        self.run_report(2)

    def test_python_import_baseline_matches_each_occurrence_and_retires_repairs(self):
        root = self.repo / "service"
        routers = root / "routers"
        routers.mkdir(parents=True)
        (root / "storage").mkdir()
        first = routers / "teams.py"
        second = routers / "people.py"
        reference = "from storage.errors import UnknownParentTeamError\n"
        first.write_text(reference)
        check = {
            "id": "layers",
            "kind": "imports",
            "language": "python",
            "root": "service",
            "source": "routers",
            "forbid": ["storage"],
        }
        self.policy([check])
        entry = self.run_report(1)["checks"][0]["new_imports"][0]["entry"]
        self.assertEqual(
            entry,
            {
                "file": "routers/teams.py",
                "scope": "<module>",
                "dependency": "storage.errors.UnknownParentTeamError",
            },
        )
        check["baseline"] = [entry]
        self.policy([check])
        first.write_text("\n\n" + reference)
        self.assertEqual(self.run_report(0)["checks"][0]["accepted_imports"], 1)
        first.write_text(
            "from storage.errors import UnknownParentTeamError as PriorError\n"
        )
        self.assertEqual(self.run_report(0)["checks"][0]["accepted_imports"], 1)
        second.write_text(reference)
        first.write_text("")
        result = self.run_report(1)["checks"][0]
        self.assertEqual(
            result["new_imports"][0]["entry"], dict(entry, file="routers/people.py")
        )
        self.assertEqual(result["stale_imports"], [entry])
        second.unlink()
        first.write_text(
            "from storage.errors import UnknownParentTeamError, OtherError\n"
        )
        result = self.run_report(1)["checks"][0]
        self.assertEqual(
            [n["entry"]["dependency"] for n in result["new_imports"]],
            ["storage.errors.OtherError"],
        )
        first.write_text("async def handler():\n    " + reference)
        self.assertEqual(
            self.run_report(1)["checks"][0]["new_imports"][0]["entry"]["scope"],
            "handler",
        )
        first.write_text(reference * 2)
        self.assertEqual(len(self.run_report(1)["checks"][0]["new_imports"]), 1)
        self.policy([dict(check, baseline=[entry, entry])])
        self.assertEqual(self.run_report(0)["checks"][0]["accepted_imports"], 2)
        self.policy([check])
        first.write_text("")
        result = self.run_report(1)["checks"][0]
        self.assertEqual(result["stale_imports"], [entry])
        self.assertEqual(result["new_imports"], [])
        check["baseline"] = []
        self.policy([check])
        self.run_report(0)
        first.write_text(reference)
        self.assertEqual(
            self.run_report(1)["checks"][0]["new_imports"][0]["entry"], entry
        )

    def test_import_baseline_requires_literal_python_identities(self):
        check = {
            "id": "layers",
            "kind": "imports",
            "language": "python",
            "source": "routers",
            "forbid": ["storage"],
        }
        entry = {
            "file": "routers/teams.py",
            "scope": "<module>",
            "dependency": "storage.errors.Error",
        }
        for bad in (
            None,
            {},
            [dict(entry, file="../teams.py")],
            [dict(entry, scope="*")],
            [dict(entry, dependency="storage.**")],
            [dict(entry, line=11)],
        ):
            with self.subTest(bad=bad):
                self.policy([dict(check, baseline=bad)])
                self.run_report(2)
        self.policy([dict(check, language="typescript", baseline=[entry])])
        self.run_report(2)

    def test_installer_preview_preservation_and_conflict(self):
        target = self.repo / "child"
        target.mkdir()
        guide = target / "AGENTS.md"
        guide.write_text("Owner instructions.\n")
        pkg = target / "package.json"
        pkg.write_text('{"scripts":{"test":"vitest run","lint":"eslint --fix ."}}')
        for args in (("--dry-run",), (), ()):
            result = invoke(self.launcher, "init", str(target), *args)
            self.assertEqual(result.returncode, 0, result.stderr)
            if args:
                self.assertEqual(set(target.iterdir()), {guide, pkg})
        self.assertTrue(guide.read_text().startswith("Owner instructions.\n"))
        self.assertEqual(guide.read_text().count("./quality verify"), 1)
        discovered = json.loads((target / "quality.json").read_text())["checks"]
        self.assertEqual(
            [(c["id"], c["kind"]) for c in discovered if c["kind"] == "junit"],
            [("test", "junit")],
        )
        (target / "quality").write_text("locally edited")
        result = invoke(self.launcher, "init", str(target))
        self.assertEqual(result.returncode, 2)
        self.assertEqual((target / "quality").read_text(), "locally edited")

    def test_workflow_covers_merge_queue_and_runs_verifier(self):
        workflow = (self.repo / ".github/workflows/quality.yml").read_text()
        for required in (
            "pull_request:",
            "merge_group:",
            "contents: read",
            "./quality bootstrap",
            "./quality verify",
        ):
            self.assertIn(required, workflow)
        self.assertEqual(workflow, (ROOT / ".github/workflows/quality.yml").read_text())


if __name__ == "__main__":
    unittest.main(verbosity=2)
