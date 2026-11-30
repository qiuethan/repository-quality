"""Exercise discovery, preview and repeat installation through the public launcher."""

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

TOOL = Path(__file__).resolve().parents[1] / "quality"


class AdoptionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name).resolve()

    def put(self, path, text):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)

    def plan(self, *args):
        proc = subprocess.run(
            [TOOL, "init", self.repo, "--json", *args],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return json.loads(proc.stdout)

    def snapshot(self):
        return {
            p.relative_to(self.repo).as_posix(): (
                hashlib.sha256(p.read_bytes()).hexdigest(),
                p.stat().st_mode & 0o777,
            )
            for p in self.repo.rglob("*")
            if p.is_file()
        }

    def test_optional_host_rules_from_two_probe_tools(self):
        names = (
            "verification",
            "independent_review",
            "code_owner_review",
            "fresh_approval",
        )
        with tempfile.TemporaryDirectory() as directory:
            probe = Path(directory) / "probe"
            for program in (
                "#!/bin/sh\ncat rules.json\n",
                '#!/usr/bin/env python3\nfrom pathlib import Path\nprint(Path("rules.json").read_text())\n',
            ):
                probe.write_text(program)
                probe.chmod(0o755)
                self.assertEqual(
                    self.plan("--dry-run")["ci"]["integration"]["hosted_enforcement"],
                    "unverified",
                )
                for value, expected in (
                    (True, "confirmed"),
                    (False, "incomplete"),
                    (None, "unverified"),
                ):
                    rules = dict.fromkeys(names, True)
                    rules["independent_review"] = value
                    self.put(
                        "rules.json",
                        json.dumps({"target": "project/main", "rules": rules}),
                    )
                    result = self.plan("--dry-run", "--enforcement-probe", probe)["ci"][
                        "integration"
                    ]
                    self.assertEqual(result["hosted_enforcement"], expected)
                    self.assertEqual(result["enforcement_evidence"]["rules"], rules)
                self.put("rules.json", '{"target":"project/main","rules":{}}')
                self.assertEqual(
                    self.plan("--dry-run", "--enforcement-probe", probe)["ci"][
                        "integration"
                    ]["hosted_enforcement"],
                    "unverified",
                )
                (self.repo / "rules.json").unlink()
                self.assertEqual(
                    self.plan("--dry-run", "--enforcement-probe", probe)["ci"][
                        "integration"
                    ]["hosted_enforcement"],
                    "unverified",
                )

    def test_github_probe_checks_trusted_app_and_bypasses(self):
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        subprocess.run(
            [
                "git",
                "-C",
                self.repo,
                "remote",
                "add",
                "origin",
                "git@github.com:team/example.git",
            ],
            check=True,
        )
        base = "repos/team/example"
        remote = {
            base: {"default_branch": "release/v1"},
            base + "/branches/release%2Fv1": {"protected": True},
            base + "/rules/branches/release%2Fv1": [
                [
                    {
                        "type": "required_status_checks",
                        "ruleset_id": 1,
                        "parameters": {
                            "required_status_checks": [
                                {
                                    "context": "Repository verification",
                                    "integration_id": 15368,
                                }
                            ]
                        },
                    },
                    {
                        "type": "pull_request",
                        "ruleset_id": 1,
                        "parameters": {
                            "required_approving_review_count": 1,
                            "require_code_owner_review": True,
                            "dismiss_stale_reviews_on_push": True,
                        },
                    },
                ]
            ],
            base + "/rulesets/1": {"enforcement": "active", "bypass_actors": []},
        }
        with tempfile.TemporaryDirectory() as directory:
            gh = Path(directory) / "gh"
            gh.write_text(
                "#!/usr/bin/env python3\nimport json, sys\nfrom pathlib import Path\n"
                'assert sys.argv[1:4] == ["api", "--hostname", "github.com"]\n'
                'data = json.loads(Path("remote.json").read_text())\n'
                'if sys.argv[-1].endswith("/protection"):\n'
                '    sys.exit("gh: Branch not protected (HTTP 404)")\n'
                "print(json.dumps(data[sys.argv[-1]]))\n"
            )
            gh.chmod(0o755)
            with patch.dict(
                os.environ, PATH=directory + os.pathsep + os.environ["PATH"]
            ):

                def read():
                    self.put("remote.json", json.dumps(remote))
                    return self.plan("--dry-run")["ci"]["integration"][
                        "enforcement_evidence"
                    ]

                result = read()
                self.assertEqual(result["status"], "confirmed")
                self.assertEqual(
                    result["target"],
                    "https://github.com/team/example/tree/release%2Fv1",
                )
                remote[base + "/rules/branches/release%2Fv1"][0][0]["parameters"][
                    "required_status_checks"
                ][0]["integration_id"] = 42
                self.assertIs(read()["rules"]["verification"], False)
                remote[base + "/rulesets/1"]["bypass_actors"] = [{"actor_id": 7}]
                self.assertEqual(read()["status"], "unverified")
                del remote[base + "/rulesets/1"]["bypass_actors"]
                hidden = read()
                self.assertEqual(hidden["status"], "unverified")
                self.assertIn(
                    "GitHub withheld the bypass list for ruleset 1", hidden["detail"]
                )
                del remote[base + "/rulesets/1"]
                self.assertEqual(read()["status"], "unverified")

    def test_cargo_adoption_follows_the_declared_pr_command_and_directory(self):
        self.put("engine/Cargo.toml", '[package]\nname = "engine"\nversion = "0.1.0"\n')
        self.put("engine/Cargo.lock", "version = 4\n")
        self.put("engine/src/lib.rs", "pub fn answer() -> i32 { 42 }\n")
        self.put("other/Cargo.toml", '[package]\nname = "other"\nversion = "0.1.0"\n')
        workflow = """on: pull_request
jobs:
  unit:
    runs-on: ubuntu-latest
    defaults: {run: {working-directory: engine}}
    steps:
      - uses: actions/checkout@v4
      - run: cargo test --locked --offline
"""
        self.put(".github/workflows/rust.yml", workflow)
        plan = self.plan("--dry-run")
        checks = plan["policy"]["checks"]
        self.assertEqual(
            [c["id"] for c in checks],
            [
                "lint-git-conflict-markers",
                "complexity-growth",
                "comments",
                "project-evidence",
                "merge-protection",
            ],
        )
        cargo = next(
            d
            for d in plan["discovery"]
            if d["command"] == "cargo test --locked --offline"
        )
        self.assertEqual((cargo["cwd"], cargo["decision"]), ("engine", "existing-ci"))
        self.assertIn("executed-case", cargo["reason"])
        for review in (
            workflow.replace("--offline", "--no-run"),
            workflow.replace("--offline", "-- --list"),
            workflow.replace("on: pull_request", "on: push"),
            workflow.replace(
                "    runs-on:", "    env: {CUSTOM_TEST_DB: service}\n    runs-on:"
            ),
            workflow + "        continue-on-error: true\n",
        ):
            with self.subTest(review=review):
                self.put(".github/workflows/rust.yml", review)
                self.assertEqual(self.plan("--dry-run")["policy"]["checks"], checks)

    def test_ci_preview_reuses_the_ordered_steps_and_propagates_the_gate_exit(self):
        self.put("expected", "42\n")
        self.put("actual", "wrong\n")
        self.put("Makefile", "check:\n\t@cmp actual expected\n")
        self.put("client/package.json", '{"scripts":{"test":"jest"}}')
        self.put(
            "quality.json",
            json.dumps(
                {
                    "version": 1,
                    "checks": [
                        {
                            "id": "unit",
                            "kind": "command",
                            "cwd": "client",
                            "argv": ["npm", "run", "test"],
                        },
                        {"id": "result", "kind": "command", "argv": ["make", "check"]},
                    ],
                }
            ),
        )
        binary = self.repo / "client/node_modules/.bin/jest"
        self.put("client/node_modules/.bin/jest", "#!/bin/sh\nexit 0\n")
        binary.chmod(0o755)
        source = ".github/workflows/pr.yml"
        self.put(
            source,
            """on: [pull_request, merge_group]
jobs:
  build:
    name: Project verification
    runs-on: ubuntu-latest
    defaults: {run: {working-directory: client}}
    steps:
      - uses: actions/checkout@v4
      - run: npm test
      - run: make check
        working-directory: .
      - run: npm run build
        env: {PROJECT_TOKEN: private-value}
""",
        )
        before = self.snapshot()
        report = self.plan("--dry-run")
        self.assertEqual(self.snapshot(), before)
        preview = report["ci"].get("integration", {})
        self.assertEqual(preview.get("status"), "proposed")
        self.assertEqual(
            preview["candidates"][0].get("job_name"), "Project verification"
        )
        edit = preview["edit"]
        self.assertEqual(
            (edit["workflow"], edit["job"], edit["replace_steps"]),
            (source, "build", [2, 3]),
        )
        self.assertEqual(edit["workflow_sha256"], before[source][0])
        self.assertNotIn("private-value", json.dumps(report))
        self.assertEqual(self.plan()["ci"]["integration"], preview)
        self.assertEqual(before[source], self.snapshot()[source])
        step = edit["step"]
        for actual, expected_exit in (("wrong", 1), ("42", 0)):
            self.put("actual", actual + "\n")
            run = subprocess.run(
                [step["shell"], "-eo", "pipefail", "-c", step["run"]],
                cwd=self.repo / step["working-directory"],
                check=False,
                capture_output=True,
                text=True,
            )
            self.assertEqual(run.returncode, expected_exit, run.stdout + run.stderr)
            self.assertIn("Running result", run.stdout)

    def test_ci_preview_requires_direct_unconditional_equivalence(self):
        self.put(
            "quality.json",
            '{"version":1,"checks":[{"id":"unit","kind":"command","argv":["npm","run","test"]}]}',
        )
        source = ".github/workflows/pr.yml"
        for body, status in [
            ("- run: ./quality verify", "declared"),
            ("- run: ./quality verify | tail -10", "review"),
            ("- run: npm test || true", "review"),
            ("- run: npm test\n  continue-on-error: true", "review"),
            ("- run: npm test\n  if: github.event_name == 'push'", "review"),
            ("- run: npm test\n  id: referenced-output", "review"),
            ("- run: npm test\n  env: {CUSTOM: value}", "review"),
            ("- run: npm test\n  working-directory: service", "review"),
            ("- run: npm run test --if-present", "review"),
        ]:
            with self.subTest(body=body):
                steps = "\n".join("      " + line for line in body.splitlines())
                self.put(
                    source,
                    "on: pull_request\njobs:\n  tests:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/checkout@v4\n"
                    + steps,
                )
                plan = self.plan("--dry-run")["ci"].get("integration", {})
                self.assertEqual(plan.get("status"), status)
                self.assertNotIn("edit", plan)
                if "|| true" in body:
                    self.assertTrue(
                        any(
                            "exit status" in reason
                            for job in plan["candidates"]
                            for reason in job["reasons"]
                        )
                    )

    def test_ci_preview_does_not_choose_between_jobs_or_drop_disjoint_steps(self):
        self.put(
            "quality.json",
            '{"version":1,"checks":[{"id":"lint","kind":"command","argv":["npm","run","lint"]},{"id":"unit","kind":"command","argv":["npm","test"]}]}',
        )
        source = ".github/workflows/test.yml"
        normal = "    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/checkout@v4\n      - run: npm run lint\n      - run: npm test\n"
        for spec in [
            "on: pull_request\njobs:\n  first:\n" + normal + "  second:\n" + normal,
            "on: pull_request\njobs:\n  first:\n"
            + normal.replace("- run: npm test", "- run: npm ci\n      - run: npm test"),
            "on: pull_request\njobs:\n  first:\n    continue-on-error: true\n" + normal,
            "on: {pull_request: {paths: ['app/**']}}\njobs:\n  first:\n" + normal,
            "on: pull_request\njobs:\n  first:\n"
            + normal.replace(
                "- uses: actions/checkout@v4",
                "- uses: actions/checkout@v4\n        with: {ref: main}",
            ),
        ]:
            with self.subTest(spec=spec):
                self.put(source, spec)
                plan = self.plan("--dry-run")["ci"]["integration"]
                self.assertEqual(plan["status"], "review")
                self.assertNotIn("edit", plan)

    def test_preview_matches_installed_bytes_and_leaves_guarded_build_in_ci(self):
        self.put(
            "client/package.json",
            json.dumps(
                {
                    "scripts": {
                        "build": "next build",
                        "test": "jest",
                        "lint": "eslint .",
                        "lint:fix": "eslint --fix .",
                        "test:cms": "node --test cms.test.mjs",
                    }
                }
            ),
        )
        self.put("client/package-lock.json", "{}")
        self.put("client/.nvmrc", "24")
        self.put("AGENTS.md", "Project guidance\n")
        self.put("readme.md", "Website documentation\n")
        self.put(
            ".github/workflows/ci.yml",
            """
on: [pull_request, merge_group]
jobs:
  check:
    defaults: {run: {working-directory: client}}
    steps:
      - run: npm test
      - run: |
          node verify-db.mjs
          npm run build
        env: {DATABASE: private-value}
""",
        )
        before = self.snapshot()
        preview = self.plan("--dry-run")
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.plan(), preview)
        self.assertEqual(preview["ci"]["action"], "create")
        self.assertEqual(
            {tuple(c["argv"]) for c in preview["policy"]["checks"] if "argv" in c},
            {("npm", "run", "lint")},
        )
        self.assertEqual(preview["policy"]["bootstrap"][0]["cwd"], "client")
        self.assertEqual(
            preview["ci"]["workflows"][0]["jobs"][0]["steps"][1]["commands"],
            ["node verify-db.mjs", "npm run build"],
        )
        self.assertNotIn("private-value", json.dumps(preview))
        by_cmd = {d["command"]: d for d in preview["discovery"]}
        self.assertEqual(by_cmd["npm run build"]["decision"], "existing-ci")
        self.assertEqual(by_cmd["npm run test"]["decision"], "review")
        self.assertEqual(by_cmd["npm run test"]["ci_steps"][0]["step"], 1)
        self.assertIn(
            "Node 24 (client/.nvmrc)", by_cmd["npm run lint"]["prerequisites"]
        )
        after = self.snapshot()
        self.assertTrue(
            (self.repo / "readme.md").read_text().startswith("Website documentation\n")
        )
        self.assertIn("./quality verify", (self.repo / "readme.md").read_text())
        changed = {k for k in after if after[k] != before.get(k)}
        self.assertEqual(changed, {f["path"] for f in preview["files"]})
        for f in preview["files"]:
            self.assertEqual(after[f["path"]][0], f["sha256"])
            if "mode" in f:
                self.assertEqual(after[f["path"]][1], int(f["mode"], 8))
        self.assertEqual(self.plan()["files"], [])
        self.assertEqual(self.snapshot(), after)

    def test_masked_failures_fixes_wrappers_and_hooks_stay_out(self):
        self.put("Makefile", "check: audit\naudit:\n\t-npm run lint\n")
        self.put(
            "package.json",
            json.dumps(
                {
                    "scripts": {
                        "test": "jest || true",
                        "lint": "eslint . --fix",
                        "build": "npm run hidden",
                        "hidden": "tsc; exit 0",
                        "typecheck": "tsc --noEmit",
                        "pretypecheck": "node mutation.js",
                    }
                }
            ),
        )
        report = self.plan("--dry-run")
        self.assertFalse(
            any(c["kind"] == "command" for c in report["policy"]["checks"])
        )
        self.assertTrue(all(d["decision"] == "review" for d in report["discovery"]))
        for recipe in (
            "false || true",
            "npm test",
            "@$(MAKE) unit\nunit:\n\tfalse || true",
        ):
            with self.subTest(recipe=recipe):
                self.put("Makefile", "check: audit\naudit:\n\t" + recipe + "\n")
                self.assertFalse(
                    any(
                        c["kind"] == "command"
                        for c in self.plan("--dry-run")["policy"]["checks"]
                    )
                )

    def test_fast_aggregate_does_not_install_component_tests_twice(self):
        self.put(
            "Makefile",
            "check: test\ninstall:\n\tnpm ci\ntest:\n\tpytest --ignore=tests/test_db.py\n",
        )
        self.put("pytest.ini", "[pytest]")
        self.put("bot/package.json", '{"scripts":{"test":"jest"}}')
        report = self.plan("--dry-run")
        self.assertEqual(
            [c["argv"] for c in report["policy"]["checks"] if "argv" in c],
            [["make", "check"]],
        )
        self.assertEqual(
            [c["argv"] for c in report["policy"]["bootstrap"]], [["make", "install"]]
        )
        self.assertEqual(report["gaps"][0]["suite"], "tests/test_db.py")

    def test_preserves_project_policy_and_workflow_at_managed_name(self):
        self.put("package.json", '{"scripts":{"test":"jest"}}')
        self.put(".github/workflows/quality.yml", "on: push\njobs: {}\n")
        policy = {
            "version": 1,
            "checks": [
                {"id": "owner", "kind": "command", "argv": ["node", "--version"]}
            ],
        }
        self.put("quality.json", json.dumps(policy))
        report = self.plan()
        self.assertEqual(report["policy"], policy)
        self.assertEqual(report["discovery"][0]["decision"], "review")
        self.assertEqual(report["ci"]["action"], "preserve")
        self.assertEqual(
            (self.repo / ".github/workflows/quality.yml").read_text(),
            "on: push\njobs: {}\n",
        )

    def test_discovered_jest_suite_preserves_ci_scope_and_requires_fresh_evidence(self):
        manifest = {"scripts": {"test": "jest"}, "devDependencies": {"jest": "30.5.2"}}
        self.put("app/package.json", json.dumps(manifest))
        self.put(
            ".github/workflows/test.yml",
            "on: pull_request\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/checkout@v4\n      - run: npm test\n        working-directory: app\n",
        )
        self.put("app/node_modules/.bin/jest", "#!/bin/sh\nexit 0\n")
        (self.repo / "app/node_modules/.bin/jest").chmod(0o755)
        plan = self.plan()
        rule = plan["policy"]["checks"][0]
        self.assertEqual(
            (rule["kind"], rule.get("format")), ("test-report", "jest-json")
        )
        self.assertEqual(plan["ci"]["integration"]["status"], "managed")
        self.assertIn("alternative", plan["ci"]["integration"])

        def run():
            p = subprocess.run(
                [self.repo / "quality", "verify", "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
            return json.loads(p.stdout)["checks"][0]["detail"].lower()

        self.assertIn("report", run())
        manifest["scripts"]["test"] = "jest --listTests"
        self.put("app/package.json", json.dumps(manifest))
        self.assertIn("declaration", run())

    def test_inferred_node_gate_requires_executed_tests(self):
        self.put("package.json", '{"scripts":{"test":"node --test"}}')
        self.plan()
        for source, expected in [
            (None, 1),
            ("// file with no registered test", 1),
            ("require('node:test').skip('total', () => {});", 1),
            ("require('node:test')('total', () => {});", 0),
            ("require('node:test')('total', () => {throw Error('bad total')});", 1),
        ]:
            if source:
                self.put("total.test.cjs", source)
            p = subprocess.run(
                [self.repo / "quality", "verify", "--json"],
                check=False,
                capture_output=True,
                text=True,
            )
            self.assertEqual(p.returncode, expected, p.stdout + p.stderr)
            if not expected:
                self.assertEqual(json.loads(p.stdout)["checks"][0]["tests"], 1)

    def test_typecheck_requires_real_compilation_and_detects_declaration_drift(self):
        def manifest(cmd):
            return json.dumps({"scripts": {"typecheck": cmd}})

        self.put("package.json", manifest("tsc --noEmit --listFilesOnly"))
        plan = self.plan("--dry-run")
        self.assertEqual(plan["discovery"][0]["decision"], "review")
        (self.repo / "quality.json").write_text(json.dumps(plan["policy"]))
        self.plan()
        p = subprocess.run(
            [self.repo / "quality", "verify", "--json"],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(p.returncode, 1, p.stdout)
        self.assertEqual(json.loads(p.stdout)["checks"][0]["kind"], "review-required")
        (self.repo / "quality.json").unlink()
        self.put("package.json", manifest("tsc --noEmit"))
        self.put(
            "tsconfig.json", '{"compilerOptions":{"strict":true},"include":["src"]}'
        )
        self.put("src/total.ts", "export const total: number = 3;")
        (self.repo / "node_modules").symlink_to(
            TOOL.parent / "tests/typescript/node_modules", target_is_directory=True
        )
        self.plan()

        def verify(code):
            p = subprocess.run(
                [self.repo / "quality", "verify", "--json"],
                check=False,
                capture_output=True,
                text=True,
            )
            self.assertEqual(p.returncode, code, p.stdout + p.stderr)
            return json.loads(p.stdout)["checks"][0]

        verify(0)
        self.put("src/total.ts", "export const total: number = 'oops';")
        self.assertIn("TS2322", verify(1)["output"])
        self.put("package.json", manifest("tsc --noEmit --listFilesOnly"))
        self.assertIn("declaration", verify(1)["detail"].lower())

    def test_installed_nested_check_rejects_broken_source(self):
        self.put(
            "lib/package.json", '{"scripts":{"build":"node --check src/example.js"}}'
        )
        self.put("lib/src/example.js", "const ok = 1;\n")
        self.put("py/requirements-dev.txt", "pytest>=7\n")
        self.put("py/tests/test_example.py", "def test_example(): pass\n")
        discovered = self.plan("--dry-run")
        self.assertIn("py.pytest", [c["id"] for c in discovered["policy"]["checks"]])
        # Exercise the independently installable Node check without a Python dependency.
        (self.repo / "py/requirements-dev.txt").unlink()
        self.plan()
        for source, expected in (("const ok = 1;", 0), ("const broken = ;", 1)):
            self.put("lib/src/example.js", source)
            proc = subprocess.run(
                [self.repo / "quality", "verify", "--json"],
                check=False,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, expected, proc.stdout + proc.stderr)
            self.assertEqual(json.loads(proc.stdout)["checks"][0]["id"], "lib.build")

    def test_thin_install_uses_the_pinned_runtime_and_project_policy(self):
        self.put(
            "quality.json",
            json.dumps(
                {
                    "version": 1,
                    "checks": [
                        {"id": "result", "kind": "artifact", "path": "result.txt"}
                    ],
                }
            ),
        )
        before = self.snapshot()
        preview = self.plan("--thin", "--dry-run")
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(
            {f["path"] for f in preview["files"]},
            {"quality", ".quality-version", "AGENTS.md"},
        )
        self.assertEqual(preview["ci"]["integration"]["status"], "review")
        applied = self.plan("--thin")
        self.assertEqual(preview["files"], applied["files"])
        self.assertEqual(self.plan()["files"], [])
        self.assertFalse((self.repo / ".quality").exists())
        pin = (self.repo / ".quality-version").read_text().strip()
        self.assertEqual(applied["runtime"], {"mode": "thin", "sha256": pin})

        with tempfile.TemporaryDirectory() as data_home:

            def invoke(tool, *args, expected):
                proc = subprocess.run(
                    [tool, *args],
                    cwd=data_home,
                    env={**os.environ, "XDG_DATA_HOME": data_home},
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(proc.returncode, expected, proc.stdout + proc.stderr)
                return proc.stdout

            launcher = self.repo / "quality"
            missing = json.loads(invoke(launcher, "verify", "--json", expected=2))
            self.assertIn(f"install-runtime --pin {pin}", missing["detail"])
            invoke(TOOL, "install-runtime", "--pin", "0" * 64, expected=2)
            self.assertEqual(list(Path(data_home).iterdir()), [])
            command = ("install-runtime", "--pin", pin)
            runtime = Path(invoke(TOOL, *command, expected=0).strip())
            self.assertEqual(runtime.name, pin)
            self.assertEqual(invoke(TOOL, *command, expected=0).strip(), str(runtime))
            failed = json.loads(invoke(launcher, "verify", "--json", expected=1))
            self.assertEqual(failed["checks"][0]["id"], "result")
            self.put("result.txt", "ok")
            passed = json.loads(invoke(launcher, "verify", "--json", expected=0))
            self.assertEqual(passed["provenance"]["runner_sha256"], pin)
            self.assertEqual(
                json.loads(invoke(launcher, "init", "--json", expected=0))["files"], []
            )
            # Two projects can advance independently. Roll back by restoring the old pin.
            release = Path(data_home) / "next-release"
            shutil.copytree(runtime, release)
            with (release / ".quality/ts-imports.cjs").open("a") as file:
                file.write("\n// next release\n")
            next_runtime = Path(
                invoke(release / "quality", "install-runtime", expected=0).strip()
            )
            self.assertNotEqual(next_runtime.name, pin)
            self.put(".quality-version", next_runtime.name + "\n")
            upgraded = json.loads(invoke(launcher, "verify", "--json", expected=0))
            self.assertEqual(upgraded["provenance"]["runner_sha256"], next_runtime.name)
            self.put(".quality-version", pin + "\n")
            restored = json.loads(invoke(launcher, "verify", "--json", expected=0))
            self.assertEqual(restored["provenance"]["runner_sha256"], pin)
            self.put(".quality-version", "../unknown")
            self.assertIn(
                ".quality-version", invoke(launcher, "verify", "--json", expected=2)
            )
            self.put(".quality-version", pin + "\n")
            with (runtime / ".quality/ts-imports.cjs").open("a") as file:
                file.write("\n")
            mismatch = json.loads(invoke(launcher, "verify", "--json", expected=2))
            self.assertIn("runner digest mismatch", mismatch["detail"])
            self.assertEqual(mismatch["checks"], [])
            invoke(TOOL, *command, expected=2)


if __name__ == "__main__":
    unittest.main()
