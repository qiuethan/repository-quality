"""Static inventories through the installed CLI, using differently named pilot layouts."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Inspect(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.tool = self.base / "tools" / "quality"
        self.tool.parent.mkdir()
        subprocess.run(
            [ROOT / "quality", "init", self.tool.parent],
            capture_output=True,
            check=True,
        )
        self.target = self.base / "project"
        self.target.mkdir()

    def put(self, name, content):
        path = self.target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)

    def inspect(self):
        p = subprocess.run(
            [sys.executable, "-I", "-S", self.tool, "inspect", self.target, "--json"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(p.returncode, 0, p.stderr + p.stdout)
        result = json.loads(p.stdout)
        self.assertEqual(result["execution"], "unverified")
        return result

    def test_nested_package_and_dedicated_test(self):
        self.put("package.json", '{"packageManager":"pnpm@9"}')
        self.put(
            "frontend/package.json",
            json.dumps(
                {
                    "scripts": {
                        "test": "jest",
                        "test:editor": "node --test acceptance/editor.test.ts",
                        "build": "next build",
                        "format": "prettier --write src",
                        "lint": "eslint .",
                    }
                }
            ),
        )
        self.put(
            "frontend/jest.config.js",
            "throw Error('do not run');\nmodule.exports={testMatch:['<rootDir>/unit/**/*.ts']}",
        )
        self.put(
            "frontend/acceptance/editor.test.ts",
            """test("editor's persisted setting", () => load(".next/file"));""",
        )
        self.put(
            ".github/workflows/nested.yml",
            """
on: [pull_request, merge_group]
defaults: {run: {working-directory: frontend}}
jobs:
  validate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/setup-node@v4
        with: {node-version-file: frontend/.nvmrc}
      - run: pnpm test
      - run: |
          node ../scripts/guard.mjs ci
          pnpm run build
        env: {TOKEN: NEVER_COPY_THIS_VALUE}
      - run: pnpm run lint
        working-directory: elsewhere
      - run: touch must-not-exist
""",
        )
        before = sorted(self.target.rglob("*"))
        r = self.inspect()
        self.assertEqual(before, sorted(self.target.rglob("*")))
        self.assertFalse(r["review"])
        checks = {c["command"]: c for c in r["checks"]}
        self.assertEqual(checks["pnpm run lint"]["ci_steps"], [])
        self.assertEqual(checks["pnpm run test"]["ci_steps"][0]["step"], 2)
        self.assertEqual(checks["pnpm run format"]["kind"], "source-changing")
        runtime = checks["pnpm run test:editor"]
        self.assertEqual(runtime["ci_steps"], [])
        self.assertEqual(
            runtime["test_files"]["acceptance/editor.test.ts"]["titles"],
            ["editor's persisted setting"],
        )
        (gap,) = r["gaps"]
        self.assertIn("pnpm run build", gap["prerequisites"])
        job = r["workflows"][0]["jobs"][0]
        self.assertEqual(
            job["steps"][0]["runtime"]["node-version-file"], "frontend/.nvmrc"
        )
        self.assertEqual(
            job["steps"][2]["commands"],
            ["node ../scripts/guard.mjs ci", "pnpm run build"],
        )
        self.assertEqual(job["steps"][2]["env_keys"], ["TOKEN"])
        self.assertNotIn("NEVER_COPY_THIS_VALUE", json.dumps(r))

    def test_fast_make_and_separate_database_job(self):
        self.put(
            "Makefile",
            """IGN := tests/test_storage.py
install:
\t@echo dependencies
check: lint test ## Fast local check
lint:
\t@echo ok
\t@echo "documentation only: pytest --ignore=tests/old.py"
\t# pytest --ignore=tests/commented.py
test:
\tpytest --ignore=$(IGN)
""",
        )
        self.put("service/tests/test_storage.py", "def test_persistence(): pass\n")
        self.put(
            ".github/workflows/service.yml",
            """
on: pull_request
jobs:
  storage:
    services: {db: {image: postgres:16}}
    env: {RUN_INTEGRATION: '1'}
    defaults: {run: {working-directory: service}}
    steps:
      - run: uv sync
      - run: uv run alembic upgrade head
      - run: uv run pytest
""",
        )
        r = self.inspect()
        check = next(c for c in r["checks"] if c["command"] == "make check")
        self.assertEqual(check["depends_on"], ["lint", "test"])
        self.assertEqual(check["excludes"], ["tests/test_storage.py"])
        self.assertIn("make install", check["prerequisites"][0])
        (alternative,) = r["gaps"][0]["possible_ci_suites"]
        self.assertEqual(alternative["test_cases"], ["test_persistence"])
        self.assertEqual(alternative["job"], "storage")
        self.assertEqual(alternative["env_keys"], ["RUN_INTEGRATION"])

    def test_unavailable_sources_and_conditional_commands(self):
        self.put("package.json", '{"scripts":{"test":"jest"}}')
        self.put("node_modules/other/package.json", '{"scripts":{"test":"jest"}}')
        self.put(".github/workflows/bad.yml", "jobs: [")
        self.put(
            ".github/workflows/check.yml",
            """
on: workflow_dispatch
jobs:
  check:
    steps:
      - run: |
          if false; then
            npm test
          fi
      - if: github.event_name == 'push'
        continue-on-error: true
        run: npm test
""",
        )
        out = self.base / "outside.json"
        out.write_text('{"scripts":{"test:private":"secret"}}')
        link = self.target / "linked"
        link.mkdir()
        (link / "package.json").symlink_to(out)
        r = self.inspect()
        self.assertNotIn("private", json.dumps(r))
        self.assertNotIn("node_modules", json.dumps(r))
        self.assertTrue(any("bad.yml" in e for e in r["review"]))
        self.assertTrue(any("linked/package.json" in e for e in r["review"]))
        self.assertEqual([s["step"] for s in r["checks"][0]["ci_steps"]], [2])
        steps = r["workflows"][0]["jobs"][0]["steps"]
        self.assertTrue(steps[1]["allows_failure"] and steps[1]["conditional"])
        self.assertIn("review", steps[0])

    def test_python_suite_uses_local_config_and_workspace_tool(self):
        self.put("uv.lock", "version = 1")
        self.put("api/pyproject.toml", "[tool.pytest.ini_options]\n")
        self.put("other/pytest.ini", "[pytest]\n")
        r = self.inspect()
        self.assertEqual(
            [(c["cwd"], c["command"]) for c in r["checks"]],
            [("api", "uv run pytest"), ("other", "uv run pytest")],
        )
        self.put("api/pytest.ini", "[pytest]\n")
        api = [c for c in self.inspect()["checks"] if c["cwd"] == "api"]
        self.assertEqual([c["source"] for c in api], ["api/pytest.ini"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
