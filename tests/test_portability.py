"""Install one policy into two projects that use different permission checkers."""

import json
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# The two consumers represent permissions differently. They share only the check contract.
JSON_CHECKER = """#!/usr/bin/env python3
import json, sys
from pathlib import Path
from xml.etree import ElementTree as ET
roles = json.loads(Path("roles.json").read_text())
suite = ET.Element("testsuite")
case = ET.SubElement(suite, "testcase", classname="permissions", name="ordinary-member-denied")
if "write-review" in roles["member"]:
    ET.SubElement(case, "failure", message="member can edit review")
ET.ElementTree(suite).write(sys.argv[1])
"""

TEXT_CHECKER = r"""#!/bin/sh
awk '
BEGIN { print "<testsuite><testcase classname=\"permissions\" name=\"ordinary-member-denied\">" }
$1 == "member" { found_member = 1; if ($2 == "write-review") print "<failure/>" }
END { if (!found_member) print "<error/>"; print "</testcase></testsuite>" }
' roles.txt > "$1"
"""


class InstalledPolicy(unittest.TestCase):
    def installation_example(self):
        guide = (ROOT / "docs/installation.md").read_text(encoding="utf-8")
        section = guide.partition("### Install a project-owned check\n")[2].split(
            "\n### ", 1
        )[0]
        blocks = re.findall(
            r"^```(sh|json)\n(.*?)^```$", section, re.MULTILINE | re.DOTALL
        )
        self.assertCountEqual(
            [kind for kind, _ in blocks],
            ["sh", "json"],
            "Expected the install commands and check JSON in the installation example",
        )
        example = dict(blocks)
        commands = [
            shlex.split(line) for line in example["sh"].splitlines() if line.strip()
        ]
        return example["json"], commands

    def run_documented_init(self, directory, argv):
        self.assertEqual(argv[:2], ["./quality", "init"])
        self.assertFalse(
            any(Path(arg).is_absolute() or ".." in Path(arg).parts for arg in argv),
            "Use example paths inside the disposable checkout",
        )
        result = subprocess.run(
            argv, cwd=directory, capture_output=True, text=True, timeout=30, check=False
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def cli(self, repo, *args, code=0):
        tool = ROOT / "quality" if args[0] == "init" else repo / "quality"
        result = subprocess.run(
            [sys.executable, tool, *args, "--json"],
            cwd=repo,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def test_installed_metric_limits_reject_growth_and_missing_evidence(self):
        for name, producer in [
            ("sh", ["sh", "-c", 'cat counts.json > "$1"', "_", "{metrics}"]),
            (
                "python",
                [
                    "{python}",
                    "-c",
                    "import shutil,sys;shutil.copyfile('counts.json',sys.argv[1])",
                    "{metrics}",
                ],
            ),
        ]:
            with self.subTest(tool=name), tempfile.TemporaryDirectory() as tmp:
                repo = Path(tmp)
                rule = {
                    "id": "maintainability",
                    "kind": "metrics",
                    "argv": producer,
                    "limits": {"lines": 100, "parameters": 8},
                    "baseline": {"legacy": {"lines": 120}},
                }
                (repo / "rule.json").write_text(json.dumps(rule))
                self.cli(
                    repo, "init", str(repo), "--add-check", str(repo / "rule.json")
                )
                for counts, code, detail in [
                    ({"legacy": {"lines": 120, "parameters": 3}}, 0, "legacy"),
                    ({"legacy": {"lines": 121, "parameters": 3}}, 1, "121"),
                    (
                        {
                            "legacy": {"lines": 120, "parameters": 3},
                            "new": {"lines": 1, "parameters": 9},
                        },
                        1,
                        "new",
                    ),
                    ({"legacy": {"lines": 120}}, 1, "parameters"),
                    (
                        {"legacy": {"lines": 119, "parameters": 3}},
                        1,
                        "lower the lines allowance",
                    ),
                    ({"other": {"lines": 3, "parameters": 0}}, 1, "absent"),
                    ({}, 1, "empty"),
                ]:
                    (repo / "counts.json").write_text(json.dumps(counts))
                    item = self.cli(repo, "verify", code=code)["checks"][0]
                    self.assertIn(detail, item["detail"])
                (repo / "counts.json").unlink()
                self.assertEqual(self.cli(repo, "verify", code=1)["status"], "failed")

    def test_installer_discovers_the_project_metrics_producer(self):
        for program in [
            '#!/bin/sh\ncat readings > "$1"\n',
            '#!/usr/bin/env python3\nimport shutil,sys\nshutil.copyfile("readings",sys.argv[1])\n',
        ]:
            with (
                self.subTest(tool=program.splitlines()[0]),
                tempfile.TemporaryDirectory() as tmp,
            ):
                repo = Path(tmp)
                adapter = repo / "checks/measure-functions"
                adapter.parent.mkdir()
                adapter.write_text(program)
                adapter.chmod(0o755)
                plan = self.cli(repo, "init", str(repo), "--dry-run")
                self.assertEqual(
                    [
                        c["id"]
                        for c in plan["policy"]["checks"]
                        if c["kind"] == "metrics"
                    ],
                    ["function-maintainability"],
                )
                self.cli(repo, "init", str(repo))
                for value, expected in [(121, 1), (120, 0)]:
                    (repo / "readings").write_text(
                        json.dumps({"cart::price": {"lines": value, "parameters": 2}})
                    )
                    self.assertEqual(
                        self.cli(repo, "verify", code=expected)["checks"][0][
                            "measured"
                        ],
                        1,
                    )
                (repo / "readings").unlink()
                self.assertEqual(self.cli(repo, "verify", code=1)["status"], "failed")
                self.assertEqual(self.cli(repo, "init", str(repo))["files"], [])

    def test_success_without_a_fresh_metrics_report_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            rule = {
                "id": "size",
                "kind": "metrics",
                "limits": {"lines": 120},
                "argv": ["{python}", "-c", "pass", "{metrics}"],
            }
            (repo / "rule.json").write_text(json.dumps(rule))
            self.cli(repo, "init", str(repo), "--add-check", str(repo / "rule.json"))
            item = self.cli(repo, "verify", code=1)["checks"][0]
            self.assertIn("missing fresh metrics report", item["detail"])

    def project_check(self, repo, expected):
        result = subprocess.run(
            [sys.executable, ROOT / "quality", "--project", repo, "verify", "--json"],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return json.loads(result.stdout)["checks"][0]

    def test_self_policy_catches_javascript_function_growth(self):
        own_policy = json.loads((ROOT / "quality.json").read_text())
        check = next(
            c
            for c in own_policy["checks"]
            if c["id"] == "adapter-function-maintainability"
        )
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "tests/typescript").mkdir(parents=True)
            (repo / "tests/typescript/node_modules").symlink_to(
                ROOT / "tests/typescript/node_modules", target_is_directory=True
            )
            (repo / ".quality").mkdir()
            src = repo / ".quality/adapter.cjs"
            (repo / "quality.json").write_text(
                json.dumps({"version": 1, "checks": [check]})
            )
            src.write_text(
                "function price(a,b,c,d,e,f,g,h,i) {\n" + "  ;\n" * 120 + "}\n"
            )
            output = self.project_check(repo, 1)["output"]
            self.assertIn("max-params", output)
            self.assertIn("max-lines-per-function", output)
            src.write_text("function price(items) { return items.length; }\n")
            self.assertEqual(self.project_check(repo, 0)["status"], "passed")

    def test_self_policy_catches_oversized_functions_in_project_sources(self):
        own_policy = json.loads((ROOT / "quality.json").read_text())
        check = next(
            c for c in own_policy["checks"] if c["id"] == "function-maintainability"
        )
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "scripts").mkdir()
            shutil.copyfile(
                ROOT / "scripts/measure_functions.py",
                repo / "scripts/measure_functions.py",
            )
            policy = {"version": 1, "checks": [dict(check, baseline={})]}
            (repo / "quality.json").write_text(json.dumps(policy))

            for filename in (
                "scripts/example.py",
                "tests/test_example.py",
                "benchmarks/replay.py",
            ):
                src = repo / filename
                src.parent.mkdir(exist_ok=True)
                src.write_text("def price(a,b,c,d,e,f,g,h,i):\n" + "    pass\n" * 120)
                issues = self.project_check(repo, 1)["violations"]
                self.assertTrue(
                    any("price" in issue and "lines 121" in issue for issue in issues)
                )
                self.assertTrue(
                    any(
                        "price" in issue and "parameters 9" in issue for issue in issues
                    )
                )
                src.write_text("def price(items):\n    return sum(items)\n")
                self.assertEqual(self.project_check(repo, 0)["violations"], [])

    def test_guide_installs_the_same_policy_across_project_tools(self):
        fragment_text, (preview, apply) = self.installation_example()
        check = json.loads(fragment_text)
        for program, filename, restricted, overbroad in (
            (
                JSON_CHECKER,
                "roles.json",
                '{"member":["read"]}',
                '{"member":["read","write-review"]}',
            ),
            (
                TEXT_CHECKER,
                "roles.txt",
                "member read\n",
                "member read\nmember write-review\n",
            ),
        ):
            with self.subTest(filename=filename), tempfile.TemporaryDirectory() as tmp:
                directory = Path(tmp)
                (directory / "quality").symlink_to(ROOT / "quality")
                repo = directory / "project"
                repo.mkdir()
                native = {
                    "id": "native",
                    "kind": "command",
                    "argv": ["{python}", "--version"],
                }
                config = repo / "quality.json"
                config.write_text(json.dumps({"version": 1, "checks": [native]}))
                fragment = directory / "access-check.json"
                fragment.write_text(fragment_text)
                original = config.read_bytes()
                self.run_documented_init(directory, preview)
                plan = json.loads(
                    self.run_documented_init(directory, [*preview, "--json"])
                )
                self.assertEqual(plan["policy"]["checks"], [native, check])
                self.assertEqual(config.read_bytes(), original)
                self.assertEqual(list(repo.iterdir()), [config])
                self.run_documented_init(directory, apply)
                saved = config.read_bytes()
                self.assertEqual(json.loads(saved), plan["policy"])
                repeated = json.loads(
                    self.run_documented_init(directory, [*apply, "--json"])
                )
                self.assertEqual(repeated["files"], [])
                self.assertEqual(config.read_bytes(), saved)
                script = repo / "checks/permissions"
                script.parent.mkdir()
                script.write_text(program)
                script.chmod(0o755)
                rules = repo / filename
                rules.write_text(restricted)
                self.assertEqual(self.cli(repo, "verify")["checks"][1]["tests"], 1)
                rules.write_text(overbroad)
                self.assertIn(
                    "ordinary-member-denied",
                    self.cli(repo, "verify", code=1)["checks"][1]["detail"],
                )
                rules.unlink()
                self.assertEqual(
                    self.cli(repo, "verify", code=1)["checks"][1]["status"], "failed"
                )
                fragment.write_text(
                    json.dumps(dict(check, argv=["another-tool", "{junit}"]))
                )
                self.assertIn(
                    "different definition",
                    self.cli(repo, "init", repo, "--add-check", fragment, code=2)[
                        "detail"
                    ],
                )
                self.assertEqual(config.read_bytes(), saved)

    def test_installed_journey_uses_isolated_state_and_always_attempts_cleanup(self):
        fixture = """#!/bin/sh
set -eu
printf '%s\\n' "$QUALITY_FIXTURE_DIR" >> "$1.log"
case "$1" in
  prepare) mkdir "$QUALITY_FIXTURE_DIR/store"; test ! -f fail-prepare ;;
  ready) test -d "$QUALITY_FIXTURE_DIR/store" && test ! -f fail-ready ;;
  cleanup) test ! -f fail-cleanup ;;
esac
"""
        app = """#!/bin/sh
set -eu
case "$1" in
  save) echo "$2" > "$QUALITY_FIXTURE_DIR/store/note" ;;
  open) if test -f broken; then echo stale; else cat "$QUALITY_FIXTURE_DIR/store/note"; fi ;;
esac
"""
        shell = """#!/bin/sh
set -eu
./note save example
error=''
if test "$(./note open)" != example; then error='<failure/>'; fi
if test ! -f no-evidence; then
  printf '<testsuite><testcase classname="notes" name="saved note survives reopening">%s</testcase></testsuite>' "$error" > "$1"
fi
"""
        python = """#!/usr/bin/env python3
from pathlib import Path
from xml.etree import ElementTree as ET
import subprocess, sys
subprocess.run(["./note", "save", "example"], check=True)
saved = subprocess.check_output(["./note", "open"], text=True).strip()
suite = ET.Element("testsuite")
case = ET.SubElement(suite, "testcase", classname="notes", name="saved note survives reopening")
if saved != "example":
    ET.SubElement(case, "failure")
if not Path("no-evidence").exists():
    ET.ElementTree(suite).write(sys.argv[1])
"""
        for producer in (shell, python):
            with (
                self.subTest(producer=producer.splitlines()[0]),
                tempfile.TemporaryDirectory() as tmp,
            ):
                repo = Path(tmp)
                (repo / "checks").mkdir()
                for name, script in (
                    ("note", app),
                    ("checks/fixture", fixture),
                    ("checks/journey", producer),
                ):
                    path = repo / name
                    path.write_text(script)
                    path.chmod(0o755)
                self.cli(
                    repo,
                    "init",
                    repo,
                    "--add-check",
                    ROOT / "examples/e2e-journey.json",
                )
                previous = set()
                cases = (
                    ((), 0, "test case(s) passed"),
                    (("broken",), 1, "saved note survives reopening"),
                    (("no-evidence",), 1, "missing or invalid JUnit report"),
                    (("fail-prepare",), 1, "Fixture prepare"),
                    (("fail-ready",), 1, "Fixture ready"),
                    (("fail-cleanup",), 1, "fixture cleanup"),
                    (("broken", "fail-cleanup"), 1, "saved note survives reopening"),
                )
                for flags, code, detail in cases:
                    with self.subTest(flags=flags):
                        for flag in flags:
                            (repo / flag).touch()
                        result = self.cli(repo, "verify", code=code)["checks"][0]
                        self.assertIn(detail, result["detail"])
                        stages = result["fixture"]
                        self.assertEqual("ready" in stages, "fail-prepare" not in flags)
                        self.assertEqual(
                            stages["cleanup"]["status"],
                            "failed" if "fail-cleanup" in flags else "passed",
                        )
                        prepared = (repo / "prepare.log").read_text().splitlines()[-1]
                        cleaned = (repo / "cleanup.log").read_text().splitlines()[-1]
                        self.assertEqual(prepared, cleaned)
                        self.assertNotIn(cleaned, previous)
                        self.assertFalse(Path(cleaned).exists())
                        previous.add(cleaned)
                        for flag in flags:
                            (repo / flag).unlink()

    def test_website_pilot_reports_browser_and_readiness_errors_and_closes_port(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            pilot = repo / "quality-pilot"
            shutil.copytree(ROOT / "benchmarks/website-gallery", pilot)
            (pilot / "playwright.py").write_text(
                'raise ImportError("pilot browser unavailable")\n'
            )
            client = repo / "client"
            server = client / "node_modules/next/dist/bin/next"
            server.parent.mkdir(parents=True)
            server.write_text("""
const http = require("node:http");
const fs = require("node:fs");
const server = http.createServer((req, res) => {
    res.statusCode = req.url === "/projects" ? Number(fs.readFileSync("status")) : 404;
    res.end();
});
server.listen(0, "127.0.0.1", () => {
    const port = server.address().port;
    fs.writeFileSync("port", String(port));
    console.log("Local: http://127.0.0.1:" + port);
});
""")
            self.cli(repo, "init", repo, "--add-check", pilot / "check.json")
            for status in (200, 503):
                with self.subTest(status=status):
                    (client / "status").write_text(str(status))
                    check = self.cli(repo, "verify", code=1)["checks"][0]
                    self.assertEqual(check["fixture"]["prepare"]["status"], "passed")
                    self.assertEqual(check["fixture"]["cleanup"]["status"], "passed")
                    ready = check["fixture"]["ready"]
                    if status == 200:
                        self.assertEqual(ready["status"], "passed")
                        self.assertIn("pilot browser unavailable", check["output"])
                        self.assertIn("search filters and restores", check["detail"])
                    else:
                        self.assertEqual(ready["status"], "failed")
                        self.assertIn("503", ready["output"])
                        self.assertIn("Fixture ready", check["detail"])
                    port = int((client / "port").read_text())
                    with socket.socket() as probe:
                        probe.settimeout(2)
                        self.assertNotEqual(probe.connect_ex(("127.0.0.1", port)), 0)

    def test_installed_stdout_check_requires_a_fresh_exact_observation(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            observe = repo / "observe"
            fragment = repo / "check.json"
            check = {
                "id": "saved-count",
                "kind": "stdout",
                "argv": ["./observe"],
                "expected": "1\n",
            }
            fragment.write_text(json.dumps(check))
            self.cli(repo, "init", ".", "--add-check", fragment, "--dry-run")
            self.cli(repo, "init", ".", "--add-check", fragment)
            for cmd in (
                "#!/bin/sh\ncat value\nprintf '1\\n' >&2\nexit \"$(cat exit-code)\"\n",
                "#!/usr/bin/env python3\nfrom pathlib import Path\nimport sys\nsys.stdout.buffer.write(Path('value').read_bytes())\nprint(1, file=sys.stderr)\nsys.exit(int(Path('exit-code').read_text()))\n",
            ):
                observe.write_text(cmd)
                observe.chmod(0o755)
                for data, code, status, detail in (
                    (b"1\n", 0, 0, "matched"),
                    (b"0\n", 0, 1, "observed '0\\n'"),
                    (b"", 0, 1, "missing stdout"),
                    (b"1", 0, 1, "observed '1'"),
                    (b"x" * 20000 + b"1\n", 0, 1, "20002 bytes"),
                    (b"1\n", 7, 1, "exit 7"),
                ):
                    with self.subTest(
                        producer=cmd.splitlines()[0], data=len(data), code=code
                    ):
                        (repo / "value").write_bytes(data)
                        (repo / "exit-code").write_text(str(code))
                        result = self.cli(repo, "verify", code=status)["checks"][0]
                        self.assertIn(detail, result["detail"])
                        self.assertLess(len(result["detail"]), 1500)
                        self.assertEqual(result["output"], "1")
            fragment.write_text(json.dumps(dict(check, id="empty", expected="")))
            self.assertIn(
                "nonempty",
                self.cli(repo, "init", ".", "--add-check", fragment, code=2)["detail"],
            )

            check["expected"] = "a" * 1024 + "x"
            (repo / "quality.json").write_text(
                json.dumps({"version": 1, "checks": [check]})
            )
            (repo / "exit-code").write_text("0")
            (repo / "value").write_bytes(b"a" * 1024 + b"y")
            self.assertIn(
                "first difference at byte 1025",
                self.cli(repo, "verify", code=1)["checks"][0]["detail"],
            )

    def test_misty_adapter_observes_a_new_process_through_the_installed_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            pilot = repo / "quality-pilot"
            shutil.copytree(ROOT / "benchmarks/misty-collector", pilot)
            (repo / "fixtures").mkdir()
            (repo / "fixtures/recording-v1.json").write_text(
                json.dumps(
                    {
                        "example_transport": {
                            "message": json.dumps({"event_id": "sample"})
                        }
                    }
                )
            )
            self.cli(repo, "init", ".", "--add-check", pilot / "check.json")
            self.assertEqual(
                self.cli(repo, "init", ".", "--add-check", pilot / "check.json")[
                    "files"
                ],
                [],
            )
            # Stand in for the two documented CLI operations. The pilot runs the real collector separately.
            (repo / "collect.py").write_text("""import json, os, sys
from pathlib import Path
db = Path(sys.argv[sys.argv.index("--db") + 1])
if sys.argv[1] == "import":
    lines = Path(sys.argv[sys.argv.index("--input") + 1]).read_text().splitlines()
    assert len(lines) == 2 and lines[0] == lines[1]
    if not Path("drop-write").exists():
        db.write_text(str(os.getpid()))
elif sys.argv[1] == "summary":
    if db.exists():
        assert db.read_text() != str(os.getpid())
        print(json.dumps(dict(service="meeting", operation="meeting.finalize", result="success",
                              traffic="synthetic", count=1)))
else:
    raise ValueError(sys.argv[1])
""")
            self.assertEqual(self.cli(repo, "verify")["status"], "passed")
            (repo / "drop-write").touch()
            self.assertIn(
                "observed '0\\n'",
                self.cli(repo, "verify", code=1)["checks"][0]["detail"],
            )

    def test_required_case_identity_and_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            fragment = repo / "check.json"
            fragment_text, _ = self.installation_example()
            fragment.write_text(fragment_text)
            # Exit zero even when the report is unusable.
            script = repo / "checks/permissions"
            script.parent.mkdir()
            script.write_text('#!/bin/sh\ncat fixture.xml > "$1"\n')
            script.chmod(0o755)
            self.cli(repo, "init", repo, "--add-check", fragment)
            for case, expected in (
                (
                    '<testcase classname="elsewhere" name="ordinary-member-denied"/>',
                    "missing required",
                ),
                (
                    '<testcase classname="permissions" name="unrelated"/>',
                    "missing required",
                ),
                (
                    '<testcase classname="permissions" name="ordinary-member-denied"><skipped/></testcase>',
                    "skipped",
                ),
                (
                    '<testcase classname="permissions" name="ordinary-member-denied" status="notrun"/>',
                    "skipped",
                ),
            ):
                with self.subTest(case=case):
                    (repo / "fixture.xml").write_text(
                        "<testsuite>" + case + "</testsuite>"
                    )
                    self.assertIn(
                        expected,
                        self.cli(repo, "verify", code=1)["checks"][0]["detail"],
                    )

            named = '<testcase classname="permissions" name="ordinary-member-denied"/>'
            unrelated = '<testsuite tests="1"><testcase name="other"/></testsuite>'
            for misplaced in (
                named,
                f"<system-out><testsuite>{named}</testsuite></system-out>",
            ):
                with self.subTest(misplaced=misplaced):
                    (repo / "fixture.xml").write_text(
                        f"<testsuites>{unrelated}{misplaced}</testsuites>"
                    )
                    self.assertIn(
                        "outside the suite hierarchy",
                        self.cli(repo, "verify", code=1)["checks"][0]["detail"],
                    )
            (repo / "fixture.xml").write_text(
                f'<testsuites tests="2">{unrelated}<testsuite tests="1">'
                f"<testsuite>{named}</testsuite></testsuite></testsuites>"
            )
            self.assertEqual(self.cli(repo, "verify")["checks"][0]["tests"], 2)


if __name__ == "__main__":
    unittest.main()
