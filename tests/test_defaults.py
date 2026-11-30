"""Exercise a plain installation, its warnings, and the evidence that replaces them."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1] / "quality"


class DefaultPolicy(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.env = dict(os.environ, XDG_DATA_HOME=str(self.root / "cache"))
        self.put("router.flow", "-- Primary route\nallow local\n")
        self.git("init", "-q")
        self.git("add", ".")
        self.git(
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.org",
            "commit",
            "-qm",
            "base",
        )

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.repo, check=True, capture_output=True)

    def put(self, name, text):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def run_cli(self, *args, code=0):
        proc = subprocess.run(
            [TOOL if args[0] == "init" else self.repo / "quality", *args, "--json"],
            cwd=self.repo,
            env=self.env,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(proc.returncode, code, proc.stdout + proc.stderr)
        return json.loads(proc.stdout)

    def test_bare_init_warns_for_missing_evidence_and_blocks_a_confirmed_finding(self):
        preview = self.run_cli("init", ".", "--dry-run")
        self.assertFalse((self.repo / "quality").exists())
        self.assertFalse((self.root / "cache").exists())
        self.assertEqual(self.run_cli("init", "."), preview)
        clean = self.run_cli("verify")
        reports = {c["id"]: c for c in clean["checks"]}
        self.assertEqual(clean["tracked_writes"]["status"], "passed")
        self.assertIn("architecture", reports["project-evidence"]["missing"])
        self.assertIn("end-to-end", reports["project-evidence"]["missing"])
        self.assertEqual(reports["merge-protection"]["status"], "warning")
        pin = (self.repo / ".quality-version").read_text().strip()
        self.assertTrue(
            (self.root / "cache/repository-quality/runners" / pin / "quality").is_file()
        )
        self.assertEqual(clean["provenance"]["runner_sha256"], pin)
        self.put("router.flow", "-- Primary route\nallow next\n")
        unscoped = self.run_cli("verify", "--base", "HEAD")
        self.assertIn("router.flow", unscoped["changes"]["unmapped"])
        self.assertIn("applies_to", unscoped["changes"]["mapping_warning"])
        self.put("router.flow", "-- Primary route\n<<<<<<< feature\n")
        changed = self.run_cli("verify", code=1)
        reports = {c["id"]: c for c in changed["checks"]}
        self.assertEqual(reports["comments"]["status"], "warning")
        self.assertEqual(reports["lint-git-conflict-markers"]["status"], "failed")
        self.assertEqual(
            reports["lint-git-conflict-markers"]["findings"][0]["path"], "router.flow"
        )

    def test_commands_in_two_languages_supply_a_missing_project_contract(self):
        self.run_cli("init", ".")
        for name, argv in {
            "shell": ["sh", "-c", "cat router.flow"],
            "javascript": [
                "node",
                "-e",
                "process.stdout.write(require('node:fs').readFileSync('router.flow'))",
            ],
        }.items():
            self.put(
                "quality-checks/" + name + ".json",
                json.dumps(
                    {
                        "id": name,
                        "kind": "stdout",
                        "argv": argv,
                        "expected": "-- Primary route\nallow local\n",
                        "evidence_for": ["architecture"],
                        "applies_to": ["router.flow"],
                    }
                ),
            )
        self.run_cli("init", ".")
        self.assertEqual(self.run_cli("init", ".")["files"], [])
        reports = {c["id"]: c for c in self.run_cli("verify")["checks"]}
        self.assertNotIn("architecture", reports["project-evidence"]["missing"])
        self.assertIn("end-to-end", reports["project-evidence"]["missing"])
        self.assertEqual(
            [reports[n]["status"] for n in ("shell", "javascript")],
            ["passed", "passed"],
        )
        self.put("router.flow", "allow external\n")
        reports = {c["id"]: c for c in self.run_cli("verify", code=1)["checks"]}
        self.assertEqual(
            [reports[n]["status"] for n in ("shell", "javascript")],
            ["failed", "failed"],
        )

    def test_managed_ci_reuses_declared_runtime_without_project_credentials(self):
        self.put("client/.nvmrc", "24.19.0\n")
        original = (
            "on: pull_request\njobs:\n  native:\n    runs-on: ubuntu-latest\n"
            "    environment: staging\n    steps:\n      - uses: actions/setup-node@v7\n"
            "        with: {node-version-file: client/.nvmrc, cache: npm}\n"
            "      - uses: project/publish@v1\n        env: {TOKEN: secret}\n"
        )
        self.put(".github/workflows/native.yml", original)
        plan = self.run_cli("init", ".")
        self.assertEqual(plan["ci"]["action"], "create")
        managed = (self.repo / ".github/workflows/quality.yml").read_text()
        self.assertIn("actions/setup-node@v7", managed)
        self.assertIn('node-version-file: "client/.nvmrc"', managed)
        self.assertNotIn("secret", managed)
        self.assertNotIn("project/publish", managed)
        self.assertEqual(
            (self.repo / ".github/workflows/native.yml").read_text(), original
        )
        self.assertEqual(self.run_cli("init", ".")["files"], [])

    def test_existing_policy_can_adopt_defaults_and_keep_owner_changes(self):
        explicit = {
            "version": 1,
            "checks": [{"kind": "artifact", "id": "flow", "path": "router.flow"}],
        }
        self.put("quality.json", json.dumps(explicit))
        self.assertEqual(self.run_cli("init", ".")["policy"], explicit)
        selected = self.run_cli("init", ".", "--refresh-defaults")["policy"]
        self.assertIn("project-evidence", [c["id"] for c in selected["checks"]])
        selected["checks"] = [
            c for c in selected["checks"] if c["kind"] != "comment-review"
        ]
        self.put("quality.json", json.dumps(selected))
        self.assertEqual(self.run_cli("init", ".")["policy"], selected)

    def test_tracked_writes_fail_plain_verify(self):
        self.put(
            "quality-checks/write.json",
            json.dumps(
                {
                    "id": "writer",
                    "kind": "command",
                    "argv": ["sh", "-c", "echo changed > router.flow"],
                }
            ),
        )
        self.run_cli("init", ".")
        report = self.run_cli("verify", code=1)
        self.assertEqual(
            report["tracked_writes"], {"status": "failed", "changed": ["working tree"]}
        )
        self.assertEqual(
            next(c for c in report["checks"] if c["id"] == "writer")["status"], "passed"
        )
