"""Exercise the CLI against a real compiler in an isolated consuming project."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TypeScriptBoundary(unittest.TestCase):
    def setUp(self):
        compiler = ROOT / "tests/typescript/node_modules/typescript"
        self.assertTrue(
            compiler.is_dir(), "Run ./quality bootstrap to install the test compiler"
        )
        self.env = dict(os.environ, NODE_PATH=str(compiler.parent))
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name)
        subprocess.run(
            [sys.executable, ROOT / "quality", "init", self.repo],
            check=True,
            capture_output=True,
        )
        (self.repo / "tsconfig.json").write_text(
            json.dumps(
                {
                    "compilerOptions": {
                        "baseUrl": ".",
                        "moduleResolution": "node",
                        "allowJs": True,
                        "paths": {"@ui/*": ["src/ui/*"]},
                    },
                    "include": ["src"],
                }
            )
        )
        self.check = {
            "id": "ui-boundary",
            "kind": "imports",
            "language": "typescript",
            "source": "src/core",
            "forbid": ["src/ui"],
        }
        self.write_policy()
        self.core = self.repo / "src/core"
        self.core.mkdir(parents=True)
        ui = self.repo / "src/ui"
        ui.mkdir()
        (ui / "widget.ts").write_text("export const x = 1, y = 2;")

    def write_policy(self):
        (self.repo / "quality.json").write_text(
            json.dumps({"version": 1, "checks": [self.check]})
        )

    def verify(self, expected):
        result = subprocess.run(
            [sys.executable, self.repo / "quality", "verify", "--json"],
            text=True,
            capture_output=True,
            env=self.env,
            timeout=15,
            check=False,
        )
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return json.loads(result.stdout)["checks"][0]

    def test_relative_alias_reexport_and_dynamic_import(self):
        for code, expected in [
            ("export const y = 5;", 0),
            ("import {x} from '../ui/widget';", 1),
            ("export {x} from '@ui/widget';", 1),
            ("const load = () => import('@ui/widget');", 1),
            ("type X = typeof import('../ui/widget');", 1),
            ("import {x} from './missing';", 1),
            ("import {x} from '@ui/missing';", 1),
        ]:
            with self.subTest(code=code):
                (self.core / "entry.ts").write_text(code)
                check = self.verify(expected)
                if "missing" not in code:
                    self.assertEqual(check["files_scanned"], 1)
                    self.assertEqual(check["files"], ["src/core/entry.ts"])

    def test_legacy_baseline_for_ts_and_js(self):
        entry = self.core / "entry.ts"
        js = self.core / "loader.js"
        entry.write_text("import {x} from '@ui/widget';")
        js.write_text("const load = () => require('@ui/widget');")
        self.check["baseline"] = [
            {
                "file": "src/core/entry.ts",
                "scope": "<module>",
                "dependency": "src/ui/widget.ts#value:x",
            },
            {
                "file": "src/core/loader.js",
                "scope": "load",
                "dependency": "src/ui/widget.ts#require",
            },
        ]
        self.write_policy()
        self.assertEqual(self.verify(0)["accepted_imports"], 2)
        entry.write_text("\n\nimport {x as renamed} from '../ui/widget';")
        self.assertEqual(self.verify(0)["accepted_imports"], 2)
        entry.write_text("import {y} from '@ui/widget';")
        js.write_text("const other = () => require('@ui/widget');")
        swapped = self.verify(1)
        self.assertEqual(len(swapped["stale_imports"]), 2)
        self.assertEqual(
            {v["entry"]["scope"] for v in swapped["new_imports"]}, {"<module>", "other"}
        )
        entry.write_text("")
        js.write_text("")
        self.assertEqual(len(self.verify(1)["stale_imports"]), 2)
        self.check["baseline"] = []
        self.write_policy()
        self.verify(0)
        entry.write_text("import {x} from '@ui/widget';")
        self.assertEqual(
            self.verify(1)["new_imports"][0]["entry"]["dependency"],
            "src/ui/widget.ts#value:x",
        )

    def test_matching_uses_all_occurrences_and_scan_errors_still_fail(self):
        entry = self.core / "entry.ts"
        entry.write_text("import '@ui/widget';\n" * 22)
        report = self.verify(1)
        self.assertEqual(len(report["new_imports"]), 22)
        self.check["baseline"] = [
            finding["entry"] for finding in report["new_imports"][:-1]
        ]
        self.write_policy()
        self.assertEqual(self.verify(1)["accepted_imports"], 21)
        entry.write_text("import './missing';")
        self.assertEqual(self.verify(1)["status"], "error")

    def test_resolved_assets_follow_the_same_boundary(self):
        entry = self.core / "entry.ts"
        (self.core / "local.css").write_text("")
        (self.repo / "src/ui/icon.svg").write_text("<svg/>")
        entry.write_text("import './local.css'; import icon from '@ui/icon.svg';")
        result = self.verify(1)
        self.assertEqual(
            [v["entry"]["dependency"] for v in result["new_imports"]],
            ["src/ui/icon.svg#value:default"],
        )
        (self.repo / "src/ui/icon.svg").unlink()
        self.assertEqual(self.verify(1)["status"], "error")


if __name__ == "__main__":
    unittest.main(verbosity=2)
