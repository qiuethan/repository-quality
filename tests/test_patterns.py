"""Adopt a previewed rule and exercise its installed behavior in a legacy Git repo."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEPS = ROOT / "tests/typescript/node_modules"


class PatternTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name).resolve()
        self.env = dict(os.environ)
        self.env["PATH"] = (
            str(DEPS / ".ruff-fixture/bin") + os.pathsep + self.env["PATH"]
        )
        self.put(
            "quality.json",
            json.dumps(
                {
                    "version": 1,
                    "checks": [
                        {
                            "id": "unit",
                            "kind": "command",
                            "argv": ["{python}", "-c", "pass"],
                            "applies_to": ["src"],
                        }
                    ],
                }
            ),
        )
        self.put("pyproject.toml", '[tool.ruff.lint]\nselect = ["PGH004"]\n')
        self.put(
            "package.json",
            '{"devDependencies":{"jest":"*","typescript":"*","eslint":"*"}}',
        )
        self.put(
            "eslint.config.cjs",
            "require('fs').writeFileSync('executed', 'yes'); throw Error();",
        )
        self.put(
            "tsconfig.json", '{"include":["src"],"compilerOptions":{"strict":true}}'
        )
        self.git("init", "-q")
        self.put(".gitignore", "node_modules\n")
        self.git("add", ".")
        self.git(
            "-c",
            "user.name=test",
            "-c",
            "user.email=test@example.test",
            "commit",
            "-qm",
            "base",
        )

    def put(self, name, value):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value)

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.repo, check=True, capture_output=True)

    def cli(self, *args, code=0, installed=False):
        tool = (self.repo if installed else ROOT) / "quality"
        result = subprocess.run(
            [sys.executable, tool, *args, "--json"],
            check=False,
            cwd=self.repo,
            env=self.env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def adopt(self, *rules):
        plan = self.cli("init", self.repo, "--dry-run")
        policy = plan["policy"]
        for row in plan["anti_patterns"]:
            if row["rule"] in rules:
                self.assertEqual(row["edit"]["path"], "/checks/-")
                policy["checks"].append(row["edit"]["value"])
        self.put("quality.json", json.dumps(policy))
        self.cli("init", self.repo)

    def verify(self, *args, code=0):
        return self.cli("verify", *args, installed=True, code=code)

    def test_pr_summary_distinguishes_a_repo_wide_check_from_an_out_of_scope_suite(
        self,
    ):
        policy = json.loads((self.repo / "quality.json").read_text())
        policy["checks"][0]["applies_to"] = ["scripts"]
        policy["checks"].extend(
            [
                {
                    "id": "markers",
                    "kind": "anti-pattern",
                    "rule": "git/conflict-markers",
                    "mode": "block",
                },
                {
                    "id": "client-jest",
                    "kind": "anti-pattern",
                    "cwd": "client",
                    "rule": "jest/no-focused-tests",
                    "mode": "block",
                },
            ]
        )
        self.put("client/package.json", "{}")
        self.put("quality.json", json.dumps(policy))
        self.cli("init", self.repo)
        self.git("add", ".")
        self.git(
            "-c",
            "user.name=test",
            "-c",
            "user.email=test@example.test",
            "commit",
            "-qm",
            "installed",
        )
        self.put(
            "scripts/guard.test.mjs",
            "import test from 'node:test';\ntest('guard', () => {});\n",
        )
        summary = self.repo / ".git/summary.md"
        result = self.verify("--base", "HEAD", "--summary", summary)
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["checks"][-1]["files_selected"], 0)
        rendered = summary.read_text()
        self.assertIn("markers: 1 changed file selected", rendered)
        self.assertIn("client-jest: 0 changed files selected", rendered)

    def test_preview_shows_edits_and_preserves_dynamic_configuration(self):
        plan = self.cli("init", self.repo, "--dry-run")
        rows = {r["rule"]: r for r in plan["anti_patterns"]}
        self.assertEqual(
            set(rows),
            {
                "git/conflict-markers",
                "complexity-growth",
                "jest/no-focused-tests",
                "eslint-comments/disable-enable-pair",
                "@typescript-eslint/no-floating-promises",
                "PGH004",
                "S110",
            },
        )
        native = "declared" if sys.version_info >= (3, 11) else "unverified"
        self.assertEqual(rows["PGH004"]["native_evidence"]["status"], native)
        self.assertEqual(
            rows["jest/no-focused-tests"]["native_evidence"]["status"], "unverified"
        )
        for row in rows.values():
            self.assertTrue(row["accepted"] and row["rejected"])
            self.assertEqual(row["policy_state"], "not-configured")
        self.assertFalse((self.repo / "executed").exists())
        self.assertFalse((self.repo / "quality").exists())
        self.adopt("PGH004")
        again = self.cli("init", self.repo, "--dry-run", installed=True)
        match = next(r for r in again["anti_patterns"] if r["rule"] == "PGH004")
        self.assertEqual((match["policy_state"], match["edit"]), ("review", None))

    def test_manifestless_git_check_handles_unknown_and_extensionless_files(self):
        for name in (
            "pyproject.toml",
            "package.json",
            "eslint.config.cjs",
            "tsconfig.json",
        ):
            (self.repo / name).unlink()
        self.put("src/legacy.dsl", "<<<<<<< old\nexisting\n")
        self.git("add", "-A")
        self.git(
            "-c",
            "user.name=test",
            "-c",
            "user.email=test@example.test",
            "commit",
            "-qm",
            "legacy",
        )
        plan = self.cli("init", self.repo, "--dry-run")
        self.assertEqual(
            [r["intent"] for r in plan["anti_patterns"]], ["merge-conflicts"]
        )
        self.cli("init", self.repo, "--enable-intent", "merge-conflicts")
        self.put("src/legacy.dsl", "<<<<<<< old\nupdated\n")
        self.put("src/BUILD", "<<<<<<< feature\n")
        (self.repo / "src/blob").write_bytes(b"\0<<<<<<< binary\n")
        report = self.verify(code=1)["checks"][-1]
        self.assertEqual(
            [(f["path"], f["line"]) for f in report["findings"]], [("src/BUILD", 1)]
        )
        self.put("src/BUILD", "resolved\n")
        self.assertEqual(self.verify()["status"], "passed")
        unavailable = self.cli(
            "init", self.repo, "--enable-intent", "focused-tests", code=2
        )
        self.assertIn("no applicable analyzer", unavailable["detail"])

    def test_same_intent_selects_applicable_native_analyzers_once(self):
        self.put("deploy.sh", "#!/bin/sh\n")
        self.put("services/pyproject.toml", "[project]\nname='service'\n")
        plan = self.cli("init", self.repo, "--enable-intent", "hidden-failure")
        selected = [
            (c["cwd"], c["rule"])
            for c in plan["policy"]["checks"]
            if c["kind"] == "anti-pattern"
        ]
        self.assertCountEqual(selected, [(".", "S110"), (".", "shellcheck/SC2155")])
        self.assertEqual(
            self.cli("init", self.repo, "--enable-intent", "hidden-failure")["files"],
            [],
        )

    def test_shared_pack_survives_install_and_reports_only_changed_diagnostics(self):
        self.put("src/old.xyz", "only\nallow\n")
        self.git("add", "src/old.xyz")
        self.git(
            "-c",
            "user.name=test",
            "-c",
            "user.email=test@example.test",
            "commit",
            "-qm",
            "debt",
        )
        adapter = {
            "intent": "focused-tests",
            "filenames": ["*.xyz", "Suitefile"],
            "argv": ["{python}", "../scanner.py", "{files}"],
            "requires": "project scanner",
            "accepted": "run all",
            "rejected": "only",
        }
        pack_data = {
            "version": 1,
            "rules": [
                {
                    "rule": "suite/only",
                    "cwd": "src",
                    "mode": "block",
                    "checkstyle": adapter,
                }
            ],
        }
        self.put(
            "scanner.py",
            """import sys
from pathlib import Path
import xml.etree.ElementTree as ET
Path('../ran-scanner').touch()
doc = ET.Element('checkstyle')
for arg in sys.argv[1:]:
    node = ET.SubElement(doc, 'file', name=arg)
    for n, line in enumerate(Path(arg).read_text().splitlines(), 1):
        if line == 'only':
            ET.SubElement(node, 'error', line=str(n), message='suite filtered', source='suite.only')
print(ET.tostring(doc, encoding='unicode'))
""",
        )
        with tempfile.TemporaryDirectory() as directory:
            pack = Path(directory) / "team.json"
            pack.write_text(json.dumps(pack_data))
            plan = self.cli("init", self.repo, "--dry-run", "--rule-pack", pack)
            row = next(r for r in plan["anti_patterns"] if r["rule"] == "suite/only")
            self.assertEqual(row["intent"], "focused-tests")
            self.cli(
                "init", self.repo, "--rule-pack", pack, "--enable-check", row["id"]
            )
            self.assertFalse((self.repo / "ran-scanner").exists())
        again = self.cli("init", self.repo, "--dry-run", installed=True)
        self.assertEqual(
            next(r for r in again["anti_patterns"] if r["rule"] == "suite/only")[
                "policy_state"
            ],
            "block",
        )
        self.put("src/old.xyz", "only\nupdate\n")
        self.put("src/-space name.xyz", "allow\nonly\n")
        report = self.verify("--base", "HEAD", code=1)["checks"][-1]
        self.assertEqual(
            [(f["path"], f["line"], f["source"]) for f in report["findings"]],
            [("src/-space name.xyz", 2, "suite.only")],
        )
        self.put("src/-space name.xyz", "allow\n")
        self.assertEqual(self.verify()["status"], "passed")
        scanner = (self.repo / "scanner.py").read_text()
        self.put("scanner.py", "print('<wrong/>')\n")
        self.assertEqual(self.verify(code=1)["checks"][-1]["status"], "error")
        self.put("scanner.py", "print('<checkstyle/>'); raise SystemExit(1)\n")
        self.assertIn(
            "without reporting diagnostics", self.verify(code=1)["checks"][-1]["detail"]
        )
        self.put(
            "scanner.py",
            """print('<checkstyle><file name="../other.xyz"/></checkstyle>')\n""",
        )
        self.assertIn(
            "outside its selection", self.verify(code=1)["checks"][-1]["detail"]
        )
        self.put("scanner.py", "print('<checkstyle/>')\n")
        self.assertIn(
            "omitted selected file", self.verify(code=1)["checks"][-1]["detail"]
        )
        self.put("scanner.py", scanner)
        policy = json.loads((self.repo / "quality.json").read_text())
        policy["checks"][0]["applies_to"] = ["scanner.py"]
        self.put("quality.json", json.dumps(policy))
        self.assertIn(
            "src/-space name.xyz",
            self.verify("--base", "HEAD", code=1)["changes"]["unmapped"],
        )

    def test_repository_pack_discovers_hidden_sources_and_respects_gitignore(self):
        self.put(".gitignore", "node_modules\n*.seed\n")
        self.put("ignored.seed", "")
        self.put(
            "quality-rules.json",
            json.dumps(
                {
                    "version": 1,
                    "rules": [
                        {
                            "rule": "team/no-skip",
                            "mode": "block",
                            "checkstyle": {
                                "intent": "focused-tests",
                                "filenames": ["*.seed"],
                                "argv": ["project-lint", "{files}"],
                                "requires": "project-lint",
                                "accepted": "all",
                                "rejected": "only",
                            },
                        }
                    ],
                }
            ),
        )
        self.assertFalse(
            any(
                r["rule"] == "team/no-skip"
                for r in self.cli("init", self.repo, "--dry-run")["anti_patterns"]
            )
        )
        self.put(".config/suite.seed", "all\n")
        self.git("add", "-f", ".config/suite.seed")
        selected = self.cli("init", self.repo, "--enable-intent", "focused-tests")[
            "policy"
        ]["checks"]
        self.assertCountEqual(
            [c["rule"] for c in selected if c["kind"] == "anti-pattern"],
            ["team/no-skip", "jest/no-focused-tests"],
        )

    def test_invalid_repository_pack_cannot_install_or_execute(self):
        self.put("quality-rules.json", '{"version":1,"rules":[{"rule":"foo"}]}')
        failure = self.cli("init", self.repo, code=2)
        self.assertIn("quality-rules.json", failure["detail"])
        self.assertFalse((self.repo / "quality").exists())

    def test_legacy_and_narrow_suppressions_pass_but_new_python_findings_warn(self):
        self.put("src/service.py", "legacy = 0  # noqa\n\n")
        self.git("add", ".")
        self.git(
            "-c",
            "user.name=test",
            "-c",
            "user.email=test@example.test",
            "commit",
            "-qm",
            "debt",
        )
        self.adopt("PGH004", "S110")
        self.put(
            "src/service.py",
            "legacy = 0  # noqa\n\nfrom os import getcwd  # noqa: F401\n"
            "new = 1  # noqa\ntry:\n    getcwd()\nexcept Exception:\n    pass\n",
        )
        report = self.verify("--base", "HEAD")
        findings = [
            (f["rule"], f["path"], f["line"])
            for c in report["checks"]
            for f in c.get("findings", [])
        ]
        self.assertCountEqual(
            findings, [("PGH004", "src/service.py", 4), ("S110", "src/service.py", 7)]
        )
        self.assertEqual(report["status"], "passed")

    def test_jest_focus_blocks_and_typed_and_directive_findings_only_warn(self):
        self.adopt(
            "jest/no-focused-tests",
            "eslint-comments/disable-enable-pair",
            "@typescript-eslint/no-floating-promises",
        )
        (self.repo / "node_modules").symlink_to(DEPS, target_is_directory=True)
        self.put(
            "src/app.test.js",
            'test("safe .only", () => {});\ndescribe.only("subset", () => {});\n',
        )
        self.put(
            "src/service.ts",
            "/* eslint-disable */\nasync function save() {}\nsave();\n",
        )
        summary = self.repo / "summary.txt"
        report = self.verify("--base", "HEAD", "--summary", summary, code=1)
        items = {
            f["rule"]: (c["status"], f["line"])
            for c in report["checks"]
            for f in c.get("findings", [])
        }
        self.assertEqual(
            items,
            {
                "jest/no-focused-tests": ("failed", 2),
                "@typescript-eslint/no-floating-promises": ("warning", 3),
                "eslint-comments/disable-enable-pair": ("warning", 1),
            },
        )
        self.assertIn("src/app.test.js:2", summary.read_text())
        self.put("src/app.test.js", 'test("only", () => {});\n')
        self.put(
            "src/service.ts",
            '/* eslint-disable no-console */\nconsole.log("hi");\n/* eslint-enable no-console */\n'
            "async function save() {}\nasync function update() { await save(); }\n",
        )
        report = self.verify()
        self.assertFalse(any(c.get("findings") for c in report["checks"]))
        self.assertTrue(all(c["status"] == "passed" for c in report["checks"]))

    def test_missing_analyzer_and_invalid_base_never_report_a_clean_focus_check(self):
        self.adopt("jest/no-focused-tests")
        self.put("src/a.test.js", 'test.only("oops", () => {});\n')
        self.assertEqual(self.verify(code=1)["checks"][-1]["status"], "error")
        self.assertEqual(
            self.verify("--base", "missing-base", code=2)["checks"][-1]["status"],
            "error",
        )

    def test_lint_success_cannot_supply_missing_behavioral_coverage(self):
        self.adopt("jest/no-focused-tests")
        (self.repo / "node_modules").symlink_to(DEPS, target_is_directory=True)
        self.put("elsewhere/save.test.js", 'test("save", () => {});\n')
        report = self.verify("--base", "HEAD", code=1)
        self.assertEqual(report["checks"][-1]["status"], "passed")
        self.assertIn("elsewhere/save.test.js", report["changes"]["unmapped"])

    def test_package_inherits_a_selected_root_rule_without_a_duplicate_edit(self):
        self.put("services/pyproject.toml", "[project]\nname='service'\n")
        self.cli("init", self.repo, "--enable-check", "lint-PGH004")
        rows = self.cli("init", self.repo, "--dry-run")["anti_patterns"]
        inherited = next(
            row for row in rows if row["rule"] == "PGH004" and row["cwd"] == "services"
        )
        self.assertEqual(inherited["policy_state"], "review")
        self.assertIsNone(inherited["edit"])
        self.assertEqual(inherited["covered_by"], "lint-PGH004")

    def test_renamed_legacy_test_is_quiet_but_move_into_test_scope_blocks(self):
        self.put("src/before.test.js", 'test.only("existing", () => {});\n')
        self.put("src/example.js", 'describe.only("new suite", () => {});\n')
        self.git("add", ".")
        self.git(
            "-c",
            "user.name=test",
            "-c",
            "user.email=test@example.test",
            "commit",
            "-qm",
            "legacy",
        )
        self.adopt("jest/no-focused-tests")
        (self.repo / "node_modules").symlink_to(DEPS, target_is_directory=True)
        self.git("mv", "src/before.test.js", "src/after.test.js")
        self.git("mv", "src/example.js", "src/example.test.js")
        report = self.verify(code=1)
        self.assertEqual(
            [f["path"] for f in report["checks"][-1]["findings"]],
            ["src/example.test.js"],
        )
        self.git(
            "-c",
            "user.name=test",
            "-c",
            "user.email=test@example.test",
            "commit",
            "-qm",
            "rename",
        )
        self.assertEqual(self.verify()["checks"][-1]["files_selected"], 0)
        self.assertEqual(
            self.verify("--base", "HEAD^", code=1)["checks"][-1]["findings"][0]["line"],
            1,
        )

    def test_project_case_proposes_the_live_assertion_separately_from_historical_replay(
        self,
    ):
        case = json.loads((ROOT / "examples/regressions/misty.json").read_text())
        self.put("regressions/refresh.json", json.dumps(case))
        self.put(case["fixtures"][0], "\n")
        row = next(
            r
            for r in self.cli("init", self.repo, "--dry-run")["anti_patterns"]
            if r["rule"] == "regressions/refresh.json"
        )
        self.assertEqual(row["live"]["argv"], case["argv"])
        self.assertEqual(row["cwd"], case["cwd"])
        self.assertEqual(row["edit"]["value"]["case"], "regressions/refresh.json")
        self.assertEqual(
            row["replay"], ["./quality", "replay", "regressions/refresh.json"]
        )
        self.assertIn("POST", row["rejected"])

    def test_enable_check_preserves_policy_and_runs_the_live_regression_on_future_edits(
        self,
    ):
        self.put("src/value", "lost")
        self.git("add", ".")
        self.git(
            "-c",
            "user.name=test",
            "-c",
            "user.email=test@example.test",
            "commit",
            "-qm",
            "broken",
        )
        self.git("tag", "broken")
        self.put("src/value", "saved")
        self.put(
            "tests/check.py",
            "from pathlib import Path\nassert Path('src/value').read_text() == 'saved', 'lost write'\nprint('saved')\n",
        )
        self.git("add", ".")
        self.git(
            "-c",
            "user.name=test",
            "-c",
            "user.email=test@example.test",
            "commit",
            "-qm",
            "fixed",
        )
        self.git("tag", "fixed")
        case = {
            "version": 1,
            "good": "fixed",
            "bad": "broken",
            "fixtures": ["tests/check.py"],
            "argv": ["{python}", "tests/check.py"],
            "success_contains": ["saved"],
            "failure_contains": ["lost write"],
        }
        self.put("regressions/save.json", json.dumps(case))
        before = (self.repo / "quality.json").read_bytes()
        self.cli("init", self.repo)
        selected = ["--enable-check", "regression-save"]
        plan = self.cli("init", self.repo, "--dry-run", *selected)
        self.assertEqual((self.repo / "quality.json").read_bytes(), before)
        self.assertEqual(
            [c["id"] for c in plan["policy"]["checks"]], ["unit", "regression-save"]
        )
        actual = self.cli("init", self.repo, *selected)
        self.assertEqual(actual["files"], plan["files"])
        self.assertEqual(self.cli("init", self.repo, *selected)["files"], [])
        self.assertEqual(
            self.cli("replay", "regressions/save.json", installed=True)["status"],
            "passed",
        )
        self.verify()
        self.put("src/value", "missing")
        failure = self.verify(code=1)["checks"][-1]
        self.assertEqual(failure["id"], "regression-save")
        self.assertIn("lost write", failure["output"])
        self.put("tests/check.py", "print('0 tests ran')\n")
        skipped = self.verify(code=1)["checks"][-1]
        self.assertEqual(skipped["exit_code"], 0)
        self.assertIn("saved", skipped["detail"])


if __name__ == "__main__":
    unittest.main()
