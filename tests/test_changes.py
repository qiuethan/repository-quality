"""Exercise the PR report through an installed launcher and real Git history."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ChangeReport(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.parent = Path(temp.name).resolve()
        self.repo = self.parent / "shop"
        self.repo.mkdir()
        self.git("init", "-q")
        self.git("config", "user.email", "fixture@example.org")
        self.git("config", "user.name", "Fixture")
        subprocess.run(
            [ROOT / "quality", "init", self.repo], capture_output=True, check=True
        )
        self.check = {
            "id": "unit",
            "kind": "command",
            "argv": ["{python}", "test_cart.py"],
            "applies_to": ["cart.py", "test_cart.py"],
        }
        self.policy([self.check])
        self.write("cart.py", "def total(price, count):\n    return price * count\n")
        self.write(
            "test_cart.py",
            "from cart import total\ndef test_total():\n    assert total(10, 3) == 30\ntest_total()\n",
        )
        self.write(".gitignore", "__pycache__/\n")
        self.commit()

    def git(self, *args):
        return subprocess.check_output(
            ["git", *args], cwd=self.parent, text=True
        ).strip()

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-qm", "fixture")

    def write(self, path, content):
        (self.repo / path).write_text(content)

    def policy(self, checks):
        self.write("quality.json", json.dumps({"version": 1, "checks": checks}))

    def report(self, expected, base="HEAD"):
        result = subprocess.run(
            [self.repo / "quality", "verify", "--json", "--base", base],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def test_unmapped_file_blocks_even_when_declared_test_passes(self):
        self.write("cart.py", "# edited\n" + (self.repo / "cart.py").read_text())
        self.git("add", "shop/cart.py")
        self.write("new module.py", "x = 1\n")
        (self.parent / "sibling.py").write_text("sibling = True\n")
        report = self.report(1)
        self.assertEqual(report["checks"][0]["status"], "passed")
        files = {f["path"]: f for f in report["changes"]["files"]}
        self.assertEqual(set(files), {"cart.py", "new module.py"})
        self.assertEqual(files["new module.py"]["checks"], [])
        self.assertEqual(files["cart.py"]["checks"], ["unit"])
        self.assertEqual(files["cart.py"]["line_coverage"], "unmeasured")
        self.assertEqual(report["changes"]["unmapped"], ["new module.py"])
        (self.repo / "new module.py").unlink()
        self.assertEqual(self.report(0)["changes"]["unmapped"], [])

    def test_extensionless_scripts_require_a_mapped_check(self):
        self.write("LICENSE", "project license")
        scripts = [
            ("calculate", "#!/bin/sh\ntest 2 -eq 2\n", "sh"),
            ("count", "#!/usr/bin/env node\nprocess.exit(0);\n", "node"),
        ]
        for name, body, _ in scripts:
            self.write(name, body)
        self.assertEqual(self.report(1)["changes"]["unmapped"], ["calculate", "count"])
        self.policy(
            [
                self.check,
                *[
                    {
                        "id": name,
                        "kind": "command",
                        "argv": [tool, name],
                        "applies_to": [name],
                    }
                    for name, _, tool in scripts
                ],
            ]
        )
        self.assertEqual(self.report(0)["changes"]["unmapped"], [])
        self.write("calculate", "#!/bin/sh\nexit 1\n")
        self.assertEqual(self.report(1)["checks"][1]["status"], "failed")

    def test_unfamiliar_source_needs_a_mapping_or_explicit_classification(self):
        self.write("cart.ex", "defmodule Cart do\nend\n")
        self.write("notes.md", "Checkout notes")
        self.assertEqual(self.report(1)["changes"]["unmapped"], ["cart.ex"])
        cfg = self.repo / "quality.json"
        policy = json.loads(cfg.read_text())
        policy["checks"][0]["applies_to"].append("cart.ex")
        cfg.write_text(json.dumps(policy))
        self.assertEqual(self.report(0)["changes"]["unmapped"], [])
        (self.repo / "assets").mkdir()
        self.write("assets/sample.fixture", "non-source test data")
        self.assertEqual(
            self.report(1)["changes"]["unmapped"], ["assets/sample.fixture"]
        )
        policy["non_source_paths"] = ["assets"]
        cfg.write_text(json.dumps(policy))
        changes = self.report(0)["changes"]
        self.assertEqual(changes["unmapped"], [])
        self.assertTrue(any("non_source_paths" in item for item in changes["review"]))

    def test_comment_review_uses_project_syntax_and_the_requested_base(self):
        programs = (
            ("note.py", "#", "print(1)", "print(2)", ["{python}"]),
            ("note.cjs", "//", "console.log(1)", "console.log(2)", ["node"]),
        )
        checks = [
            {"id": name, "kind": "command", "argv": [*tool, name], "applies_to": [name]}
            for name, _, _, _, tool in programs
        ]
        self.policy(
            [
                *checks,
                {
                    "id": "comments",
                    "kind": "comment-review",
                    "mode": "review",
                    "filenames": ["note.*"],
                    "prefixes": ["# ", "// "],
                },
            ]
        )
        for name, marker, first, _, _ in programs:
            self.write(name, f"{marker} Print one.\n{first}\n")
        self.commit()
        base = self.git("rev-parse", "HEAD")
        for name, marker, _, second, _ in programs:
            self.write(name, f"{marker} Print one.\n{second}\n")
        self.commit()
        self.assertEqual(self.report(0)["checks"][-1]["status"], "passed")
        result = self.report(0, base)["checks"][-1]
        self.assertEqual(result["status"], "warning")
        self.assertEqual(
            [(f["path"], f["line"]) for f in result["findings"]],
            [("note.cjs", 1), ("note.py", 1)],
        )
        for name, marker, _, second, _ in programs:
            self.write(name, f"{marker} Print two.\n{second}\n")
        self.assertEqual(self.report(0, base)["checks"][-1]["findings"], [])
        self.write("note.py", "# Print one.\n")
        self.assertEqual(self.report(0, base)["checks"][-1]["findings"][0]["line"], 1)
        missing = self.report(2, "absent-revision")["checks"][-1]
        self.assertEqual(missing["status"], "warning")
        self.assertIn("incomplete", missing["detail"])

    def test_check_writes_detects_an_edit_to_an_already_dirty_tracked_file(self):
        self.write("cart.py", "# user edit\n")
        for script, expected in (
            ("from pathlib import Path; Path('cart.py').read_text()", 0),
            (
                "from pathlib import Path; Path('cart.py').write_text('# check edit\\n')",
                1,
            ),
        ):
            self.policy([dict(self.check, argv=["{python}", "-c", script])])
            proc = subprocess.run(
                [self.repo / "quality", "verify", "--check-writes", "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, expected, proc.stdout + proc.stderr)
            result = json.loads(proc.stdout)
            self.assertEqual(
                result["tracked_writes"]["status"], "failed" if expected else "passed"
            )
            self.assertEqual(result["checks"][0]["status"], "passed")
        self.assertEqual((self.repo / "cart.py").read_text(), "# check edit\n")

    def test_baseline_review_finds_removed_tests_and_policy(self):
        self.write("test_cart.py", "assert True\n")
        other = dict(self.check, id="replacement")
        self.policy([other])
        findings = self.report(0)["changes"]["review"]
        self.assertTrue(any("test_total" in finding for finding in findings), findings)
        self.assertTrue(
            any("unit" in finding and "removed" in finding for finding in findings),
            findings,
        )
        (self.repo / "test_cart.py").unlink()
        self.assertTrue(
            any("test_cart.py" in f for f in self.report(1)["changes"]["review"])
        )

    def test_invalid_base_fails_closed(self):
        for base in ("unavailable-base", ""):
            with self.subTest(base=base):
                report = self.report(2, base)
                self.assertIn("base", report["detail"].lower())
                self.assertEqual([c["status"] for c in report["checks"]], ["passed"])
                self.assertEqual(report["changes"]["status"], "unavailable")

    def test_missing_git_still_runs_the_full_policy(self):
        proc = subprocess.run(
            [
                sys.executable,
                self.repo / "quality",
                "verify",
                "--base",
                "HEAD",
                "--json",
            ],
            env=dict(os.environ, PATH=str(self.parent / "no-tools")),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 2)
        result = json.loads(proc.stdout)
        self.assertEqual([c["status"] for c in result["checks"]], ["passed"])

    def test_changed_baseline_identities_are_named_for_owner_review(self):
        (self.repo / "storage").mkdir()
        self.write("storage/__init__.py", "")
        self.write("cart.py", "from storage import Handler\n")
        entry = {
            "file": "cart.py",
            "scope": "<module>",
            "dependency": "storage.Handler",
        }
        check = {
            "id": "layers",
            "kind": "imports",
            "language": "python",
            "source": "cart.py",
            "forbid": ["storage"],
            "baseline": [entry],
        }
        self.policy([check])
        self.commit()
        self.write("cart.py", "from storage import Adapter\n")
        self.assertEqual(self.report(1)["checks"][0]["stale_imports"], [entry])
        self.policy([dict(check, baseline=[dict(entry, dependency="storage.Adapter")])])
        review = self.report(0)["changes"]["review"]
        self.assertTrue(
            any("baseline added" in msg and "storage.Adapter" in msg for msg in review)
        )
        self.assertTrue(
            any(
                "baseline removed" in msg and "storage.Handler" in msg for msg in review
            )
        )

    def test_relaxed_minimum_and_removed_digest_are_named(self):
        weights = {
            "id": "weights",
            "kind": "artifact",
            "path": "weights.bin",
            "sha256": "0" * 64,
        }
        junit = {
            "id": "unit",
            "kind": "junit",
            "argv": ["{python}", "-V", "{junit}"],
            "minimum_tests": 5,
            "required_cases": [{"classname": "cart", "name": "total"}],
        }
        state = {
            "id": "count",
            "kind": "stdout",
            "argv": ["{python}", "-c", "print(0)"],
            "expected": "1\n",
        }
        self.policy([weights, junit, state])
        self.commit()
        del weights["sha256"]
        del junit["minimum_tests"]
        del junit["required_cases"]
        state["expected"] = "0\n"
        self.policy([weights, junit, state])
        findings = self.report(1)["changes"]["review"]
        self.assertIn("Required check count: expected stdout changed", findings)
        self.assertIn(
            "Required test case removed from unit: 'cart' / 'total'", findings
        )
        self.assertTrue(any("5 to 1" in f for f in findings), findings)
        self.assertTrue(any("digest removed" in f for f in findings), findings)

    def test_divergent_target_branch_does_not_show_target_only_edits(self):
        self.git("checkout", "-qb", "target")
        self.write("upstream.py", "upstream = True\n")
        self.commit()
        self.git("checkout", "-qb", "feature", "HEAD^")
        self.write("cart.py", "# refactor\n" + (self.repo / "cart.py").read_text())
        self.commit()
        files = self.report(0, "target")["changes"]["files"]
        self.assertEqual([f["path"] for f in files], ["cart.py"])

    def test_first_install_over_preexisting_invalid_base_policy_is_actionable(self):
        self.write("quality.json", "{}")
        self.commit()
        self.policy([self.check])
        findings = self.report(0)["changes"]["review"]
        self.assertTrue(any("previous policy" in f for f in findings))

    def test_new_skip_is_visible_in_review(self):
        current = (self.repo / "test_cart.py").read_text()
        self.write(
            "test_cart.py",
            "from unittest import skip\n"
            + current.replace(
                "def test_total", "@skip('pending')\ndef test_total"
            ).replace("\ntest_total()\n", "\n"),
        )
        self.assertIn(
            "Skip decorator added: test_cart.py::test_total",
            self.report(0)["changes"]["review"],
        )

    def test_step_summary_identifies_unmapped_file_and_escapes_filenames(self):
        self.write("bad<b>.py", "x = 2\n")
        summary = self.parent / "summary.md"
        result = subprocess.run(
            [
                self.repo / "quality",
                "verify",
                "--base",
                "HEAD",
                "--summary",
                summary,
                "--json",
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("UNMAPPED source", summary.read_text())
        self.assertIn("bad&lt;b&gt;.py", summary.read_text())
        receipt = json.loads(result.stdout)
        for value in (
            receipt["head"],
            receipt["provenance"]["policy_sha256"],
            receipt["provenance"]["runner_sha256"],
        ):
            self.assertIn(value, summary.read_text())

    def test_junit_assertion_reaches_the_revision_summary_across_producers(self):
        self.write("observed.txt", "0")
        self.write(
            "count.py",
            """from pathlib import Path
import sys
from xml.etree import ElementTree as ET
count = Path("observed.txt").read_text()
suite = ET.Element("testsuite")
case = ET.SubElement(suite, "testcase", classname="gallery", name="count")
if count != "1":
    ET.SubElement(case, "failure", message=f"expected <1>, observed {count}")
ET.ElementTree(suite).write(sys.argv[1])
sys.exit(count != "1")
""",
        )
        self.write(
            "count.sh",
            """set -eu
count=$(cat observed.txt)
{
    echo '<testsuite><testcase classname="gallery" name="count">'
    if [ "$count" != 1 ]; then
        echo "<failure>expected &lt;1&gt;, observed $count</failure>"
    fi
    echo '</testcase></testsuite>'
} > "$1"
""",
        )
        checks = [
            {
                "id": name,
                "kind": "junit",
                "argv": [tool, name, "{junit}"],
                "required_cases": [{"classname": "gallery", "name": "count"}],
            }
            for name, tool in [("count.py", "{python}"), ("count.sh", "sh")]
        ]
        self.policy(checks)
        self.commit()
        for base, code in [("HEAD", 1), ("unknown-test-base", 2)]:
            with self.subTest(base=base):
                summary = self.parent / (base + ".md")
                run = subprocess.run(
                    [
                        self.repo / "quality",
                        "verify",
                        "--base",
                        base,
                        "--summary",
                        summary,
                        "--json",
                    ],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(run.returncode, code, run.stdout + run.stderr)
                report = json.loads(run.stdout)
                self.assertEqual([c["exit_code"] for c in report["checks"]], [1, 0])
                for check in report["checks"]:
                    self.assertEqual(check["status"], "failed")
                    self.assertIn("gallery.count", check["detail"])
                    self.assertIn("expected <1>, observed 0", check["detail"])
                text = summary.read_text()
                self.assertIn(self.git("rev-parse", "HEAD"), text)
                self.assertEqual(text.count("expected &lt;1&gt;, observed 0"), 2)
        self.write("observed.txt", "1")
        self.assertEqual([c["tests"] for c in self.report(0)["checks"]], [1, 1])
        (self.repo / "observed.txt").unlink()
        for check in self.report(1)["checks"]:
            self.assertIn("missing or invalid JUnit report", check["detail"])

    def test_install_maps_known_sources_and_keeps_new_packages_visible(self):
        new = self.parent / "web"
        (new / "src").mkdir(parents=True)
        (new / "package.json").write_text(
            json.dumps({"scripts": {"build": "node --check src/index.js"}})
        )
        (new / "src/index.js").write_text("const price = 10;\n")
        subprocess.run([ROOT / "quality", "init", new], capture_output=True, check=True)
        installed = subprocess.run(
            [new / "quality", "verify", "--base", "HEAD", "--json"],
            check=False,
            text=True,
            capture_output=True,
        )
        self.assertEqual(installed.returncode, 0, installed.stdout + installed.stderr)
        self.assertTrue(
            any(
                "Verifier infrastructure" in f
                for f in json.loads(installed.stdout)["changes"]["review"]
            )
        )
        self.commit()
        (new / "src/index.js").write_text("const price = 20;\n")
        (new / "another").mkdir()
        (new / "another/index.js").write_text("const qty = 3;\n")
        result = subprocess.run(
            [new / "quality", "verify", "--base", "HEAD", "--json"],
            check=False,
            text=True,
            capture_output=True,
        )
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["changes"]["unmapped"], ["another/index.js"])
        self.assertEqual(report["checks"][0]["id"], "build")
        self.assertEqual(report["checks"][0]["status"], "passed")

    def test_coverage_compares_only_changed_lines_and_requires_fresh_evidence(self):
        # A coverage-producing test command can exit zero with a missing or partial report.
        xml = '<coverage><packages><package><classes><class filename="cart.py"><lines><line number="1" hits="0"/><line number="2" hits="0"/></lines></class></classes></package></packages></coverage>'
        writer = "from pathlib import Path; import sys; Path(sys.argv[1]).write_text(sys.argv[2])"
        cov = {
            "id": "line-hits",
            "kind": "coverage",
            "applies_to": ["cart.py"],
            "argv": ["{python}", "-c", writer, "{coverage}", xml],
        }
        self.policy([self.check, cov])
        self.commit()
        self.write("cart.py", "def total(price, count):\n    return count * price\n")
        item = self.report(1)["checks"][1]
        self.assertEqual(item["coverage"]["cart.py"]["missed"], [2])
        single = subprocess.run(
            [self.repo / "quality", "check", "line-hits", "--base", "HEAD", "--json"],
            cwd=self.repo,
            capture_output=True,
            text=True,
        )
        self.assertEqual(single.returncode, 1, single.stdout + single.stderr)
        self.assertEqual(
            json.loads(single.stdout)["checks"][0]["coverage"], item["coverage"]
        )
        cov["argv"][-1] = xml.replace('number="2" hits="0"', 'number="2" hits="1"')
        self.policy([self.check, cov])
        self.assertEqual(self.report(0)["checks"][1]["coverage"]["cart.py"]["hit"], [2])
        cov["argv"][-1] = xml.replace('filename="cart.py"', 'filename="other.py"')
        self.policy([self.check, cov])
        self.assertIn("cart.py", self.report(1)["checks"][1]["detail"])
        cov["argv"] = ["{python}", "-c", "pass", "{coverage}"]
        self.policy([self.check, cov])
        self.assertEqual(self.report(1)["checks"][1]["status"], "failed")


if __name__ == "__main__":
    unittest.main(verbosity=2)
