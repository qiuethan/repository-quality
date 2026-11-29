"""Exercise installed source and column-grant policies through the public CLI."""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
POSTGRES_IMAGE = os.environ.get("QUALITY_TEST_POSTGRES_IMAGE")
if not POSTGRES_IMAGE and os.environ.get("GITHUB_ACTIONS") == "true":
    POSTGRES_IMAGE = "postgres:17-alpine"


class ProtectedWriteTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name).resolve()
        self.env = dict(
            os.environ, NODE_PATH=str(ROOT / "tests/typescript/node_modules")
        )
        self.env.pop("QUALITY_PG_SERVICE", None)

    def put(self, name, value):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value)
        return path

    def cli(self, *args, code=0):
        tool = ROOT / "quality" if args[0] == "init" else self.repo / "quality"
        result = subprocess.run(
            [sys.executable, tool, *args, "--json"],
            cwd=self.repo,
            env=self.env,
            capture_output=True,
            check=False,
            text=True,
            timeout=40,
        )
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def test_typescript_policy_applies_to_existing_sdk_calls(self):
        self.put("app/package.json", '{"dependencies":{"@supabase/postgrest-js":"*"}}')
        self.put(
            "app/tsconfig.json",
            '{"include":["src"],"compilerOptions":{"moduleResolution":"node"}}',
        )
        self.put(
            "app/node_modules/@supabase/postgrest-js/index.d.ts",
            "export declare const rows: {insert(value: unknown): void; "
            "upsert(value: unknown): void; update(value: unknown): void};",
        )
        header = """import {rows} from '@supabase/postgrest-js';
declare const form: {label: string}, field: string;
declare const widget: {update(value: unknown): void};
"""
        entry = self.put(
            "app/src/entry.ts",
            header
            + """
rows.update({label: form.label});
widget.update(form);
rows.insert([{label: 'one'}, {...form}]);
rows['upsert']({['reviewed']: false});
rows.update(form as {label: string});
rows.update({[field]: 'two'});
""",
        )
        args = ("init", self.repo, "--enable-intent", "protected-fields")
        plan = self.cli(*args, "--dry-run")
        self.assertFalse((self.repo / "quality.json").exists())
        self.assertEqual(plan["policy"], self.cli(*args)["policy"])
        policy_path = self.repo / "quality.json"
        policy = json.loads(policy_path.read_text())
        check = next(c for c in policy["checks"] if c["kind"] == "protected-writes")
        self.assertEqual(check["cwd"], "app")
        check["fields"] = ["reviewed"]
        policy_path.write_text(json.dumps(policy))
        self.put(".gitignore", "node_modules/\n")
        for args in (
            ("init", "-q"),
            ("add", "."),
            (
                "-c",
                "user.name=test",
                "-c",
                "user.email=test@example.test",
                "commit",
                "-qm",
                "legacy app",
            ),
        ):
            subprocess.run(
                ["git", *args], cwd=self.repo, check=True, capture_output=True
            )
        report = self.cli("verify", "--base", "HEAD", code=1)
        result = next(c for c in report["checks"] if c["kind"] == "protected-writes")
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["writes"], 5)
        self.assertEqual(result["database_permissions"], "unverified")
        self.assertEqual(
            [(f["operation"], f["reason"], f["line"]) for f in result["findings"]],
            [
                ("insert", "unbounded-input", 7),
                ("upsert", "protected-field", 8),
                ("update", "unbounded-input", 9),
                ("update", "unbounded-input", 10),
            ],
        )
        self.assertTrue(
            all(f["path"] == "app/src/entry.ts" for f in result["findings"])
        )
        entry.write_text(
            header + "rows.update({label: form.label});\nwidget.update(form);"
        )
        self.assertEqual(self.cli("verify")["checks"][-1]["writes"], 1)
        entry.write_text(header + "widget.update(form);")
        self.assertEqual(self.cli("verify", code=1)["checks"][-1]["status"], "error")

    def test_grant_policy_requires_complete_catalog_evidence(self):
        args = (
            "init",
            self.repo,
            "--deny-column-write",
            "accounts",
            "profiles",
            "reviewed",
            "reader",
        )
        plan = self.cli(*args, "--dry-run")
        self.assertFalse((self.repo / "quality.json").exists())
        self.assertEqual(plan["policy"], self.cli(*args)["policy"])
        self.assertFalse(self.cli(*args)["files"])
        check = self.cli("verify", code=1)["checks"][0]
        self.assertEqual((check["status"], check["evidence"]), ("error", "unverified"))
        stub = self.put("bin/psql", "#!/bin/sh\ncat >/dev/null\ncat catalog.json\n")
        stub.chmod(0o755)
        self.env.update(
            QUALITY_PG_SERVICE="fixture",
            PATH=str(stub.parent) + os.pathsep + self.env["PATH"],
        )
        clean = {
            "role": "reader",
            "column": "reviewed",
            "insert": False,
            "update": False,
        }
        for rows, status in (
            ([clean], "passed"),
            ([dict(clean, insert=True)], "failed"),
            ([dict(clean, update=True)], "failed"),
            ([], "error"),
            ([dict(clean, update=None)], "error"),
            ([dict(clean, role="elsewhere")], "error"),
        ):
            with self.subTest(rows=rows):
                self.put("catalog.json", json.dumps(rows))
                check = self.cli("verify", code=int(status != "passed"))["checks"][0]
                self.assertEqual(check["status"], status)
                self.assertEqual(
                    check["evidence"], "unverified" if status == "error" else "catalog"
                )
                if status == "failed":
                    self.assertEqual(
                        check["grants"][0]["privilege"],
                        "INSERT" if rows[0]["insert"] else "UPDATE",
                    )

    @unittest.skipUnless(
        POSTGRES_IMAGE,
        "set QUALITY_TEST_POSTGRES_IMAGE for the disposable database test",
    )
    def test_effective_grants_in_disposable_postgres(self):
        # This database has no published ports or network. Only catalog metadata is checked.
        container = subprocess.check_output(
            [
                "docker",
                "run",
                "--detach",
                "--rm",
                "--network",
                "none",
                "-e",
                "POSTGRES_HOST_AUTH_METHOD=trust",
                POSTGRES_IMAGE,
            ],
            text=True,
            timeout=90,
        ).strip()
        self.addCleanup(
            subprocess.run,
            ["docker", "rm", "-f", container],
            check=True,
            capture_output=True,
        )
        docker = ["docker", "exec", "-i", container]
        for _ in range(60):
            ready = subprocess.run(
                [
                    *docker,
                    "sh",
                    "-c",
                    'test "$(cat /proc/1/comm)" = postgres && pg_isready -U postgres',
                ],
                capture_output=True,
                check=False,
                timeout=5,
            )
            if ready.returncode == 0:
                break
            time.sleep(0.5)
        else:
            self.fail("disposable PostgreSQL instance did not become ready")

        def sql(statement):
            subprocess.run(
                [*docker, "psql", "-X", "-U", "postgres", "-v", "ON_ERROR_STOP=1"],
                input=statement,
                text=True,
                capture_output=True,
                check=True,
                timeout=10,
            )

        sql(
            "CREATE ROLE auditor LOGIN; CREATE ROLE ordinary; CREATE ROLE editors; "
            "GRANT editors TO ordinary; CREATE TABLE records (label text, reviewed boolean); "
            "GRANT UPDATE(label) ON records TO ordinary;"
        )
        subprocess.run(
            [*docker, "sh", "-c", "cat > /tmp/quality-pg-service.conf"],
            input="[fixture]\nhost=/var/run/postgresql\ndbname=postgres\nuser=auditor\n",
            text=True,
            check=True,
        )
        wrapper = self.put(
            "bin/psql",
            "#!/bin/sh\nexec docker exec -i -e PGSERVICE "
            f'-e PGSERVICEFILE=/tmp/quality-pg-service.conf {container} psql "$@"\n',
        )
        wrapper.chmod(0o755)
        self.env.update(
            QUALITY_PG_SERVICE="fixture",
            PATH=str(wrapper.parent) + os.pathsep + self.env["PATH"],
        )
        self.cli(
            "init",
            self.repo,
            "--deny-column-write",
            "public",
            "records",
            "reviewed",
            "ordinary",
        )
        self.assertEqual(self.cli("verify")["checks"][0]["grants"], [])
        for grant, revoke, expected in (
            (
                "GRANT UPDATE ON records TO editors",
                "REVOKE UPDATE ON records FROM editors",
                "UPDATE",
            ),
            (
                "GRANT INSERT(reviewed) ON records TO PUBLIC",
                "REVOKE INSERT(reviewed) ON records FROM PUBLIC",
                "INSERT",
            ),
        ):
            sql(grant)
            check = self.cli("verify", code=1)["checks"][0]
            self.assertEqual(
                check["grants"],
                [{"role": "ordinary", "column": "reviewed", "privilege": expected}],
            )
            sql(revoke)
            self.assertEqual(self.cli("verify")["checks"][0]["status"], "passed")
        sql("ALTER TABLE records RENAME COLUMN reviewed TO approved")
        check = self.cli("verify", code=1)["checks"][0]
        self.assertEqual((check["status"], check["evidence"]), ("error", "unverified"))


if __name__ == "__main__":
    unittest.main()
