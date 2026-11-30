"""Exercise release packaging and first-use verification with a fresh runtime store."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "scripts/build_release.py"


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.repo = self.root / "project"
        self.repo.mkdir()
        self.asset = self.root / "dist/repository-quality.zip"
        subprocess.run(
            [sys.executable, BUILD, self.asset.parent], capture_output=True, check=True
        )
        policy = {
            "version": 1,
            "checks": [{"kind": "artifact", "id": "result", "path": "result.txt"}],
        }
        (self.repo / "quality.json").write_text(json.dumps(policy))
        (self.repo / "result.txt").write_text("ok")
        self.init = [
            ROOT / "quality",
            "init",
            self.repo,
            "--release",
            "v0.1.0",
            "--json",
        ]
        gh = self.root / "gh"
        gh.write_text(
            "#!/usr/bin/env python3\n"
            "import os, pathlib, shutil, sys\n"
            "args = sys.argv[1:]\n"
            "assert args[:-1] == ['release','download','v0.1.0','--repo','github.com/qiuethan/repository-quality','--pattern','repository-quality.zip','--output']\n"
            "pathlib.Path(os.environ['FETCH_LOG']).open('a').write('download\\n')\n"
            "shutil.copyfile(os.environ['ASSET'], args[-1])\n"
        )
        gh.chmod(0o755)
        self.env = {
            **os.environ,
            "PATH": str(self.root) + os.pathsep + os.environ["PATH"],
            "XDG_DATA_HOME": str(self.root / "data"),
            "ASSET": str(self.asset),
            "FETCH_LOG": str(self.root / "fetches"),
        }

    def invoke(self, args, expected=0):
        proc = subprocess.run(
            args, env=self.env, cwd=self.root, capture_output=True, text=True
        )
        self.assertEqual(proc.returncode, expected, proc.stdout + proc.stderr)
        return json.loads(proc.stdout)

    def test_release_preview_package_cache_and_failure(self):
        preview = self.invoke([*self.init, "--dry-run"])
        self.assertFalse((self.repo / "quality").exists())
        self.assertEqual(preview["runtime"]["release"], "v0.1.0")
        self.assertEqual(preview["files"], self.invoke(self.init)["files"])
        self.assertEqual(self.invoke(self.init)["files"], [])
        self.assertFalse((self.repo / ".quality").exists())
        self.assertFalse((self.root / "fetches").exists())
        second = self.root / "rebuilt"
        subprocess.run([sys.executable, BUILD, second], capture_output=True, check=True)
        self.assertEqual(
            self.asset.read_bytes(), (second / self.asset.name).read_bytes()
        )
        verify = [self.repo / "quality", "verify", "--json"]
        report = self.invoke(verify)
        pin = (self.repo / ".quality-version").read_text().strip()
        self.assertEqual(report["provenance"]["runner_sha256"], pin)
        self.asset.unlink()
        (self.repo / "result.txt").unlink()
        self.assertEqual(self.invoke(verify, 1)["checks"][0]["status"], "failed")
        self.assertEqual((self.root / "fetches").read_text().splitlines(), ["download"])

    def test_invalid_download_does_not_install_or_run_checks(self):
        self.invoke(self.init)
        verify = [self.repo / "quality", "verify", "--json"]
        with ZipFile(self.asset, "a") as bundle:
            bundle.writestr("extra.txt", "unexpected")
        self.assertIn("invalid runtime archive entry", self.invoke(verify, 2)["detail"])
        self.asset.unlink()
        with ZipFile(self.asset, "w") as bundle:
            bundle.writestr("quality", "raise SystemExit('unexpected execution')")
        error = self.invoke(verify, 2)
        self.assertIn("does not match", error["detail"])
        self.assertEqual(error["checks"], [])
        self.asset.unlink()
        self.invoke(verify, 2)
        self.assertFalse((self.root / "data/repository-quality/runners").exists())

    def test_first_use_of_thin_release_measures_complexity(self):
        (self.repo / "quality.json").unlink()
        (self.repo / "Makefile").write_text("check:\n\tgit --version\n")
        source = self.repo / "cart.ts"
        source.write_text("function price(x: number) {return x;}\n")
        for args in (
            ["init", "-q"],
            ["add", "."],
            [
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=fixture@example.org",
                "commit",
                "-qm",
                "baseline",
            ],
        ):
            subprocess.run(["git", *args], cwd=self.repo, check=True)
        self.invoke(self.init)
        branches = "".join(f"if (x === {i}) return {i};\n" for i in range(11))
        source.write_text("function price(x: number) {\n" + branches + "return x;}\n")
        report = self.invoke([self.repo / "quality", "verify", "--json"])
        self.assertEqual(report["status"], "passed")
        review = next(c for c in report["checks"] if c["id"] == "complexity-growth")
        self.assertEqual(review["status"], "warning")
        self.assertEqual(
            [(f["name"], f["before"], f["after"]) for f in review["findings"]],
            [("price", 1, 12)],
        )

    def test_current_installer_preserves_and_runs_released_launcher(self):
        # Use the launcher bytes from the published v0.1.0 archive with an updated runtime pin.
        released = (ROOT / "tests/fixtures/v0.1.0/quality").read_bytes()
        self.assertEqual(
            hashlib.sha256(released).hexdigest(),
            "57e60ffb3c62cb0994355d0f014ae45978490a033ca3bf0c908b7563109b74d2",
        )
        self.invoke([ROOT / "quality", "init", self.repo, "--thin", "--json"])
        launcher = self.repo / "quality"
        launcher.write_bytes(released)
        pin = (self.repo / ".quality-version").read_text().strip()
        subprocess.run(
            [ROOT / "quality", "install-runtime", "--pin", pin],
            env=self.env,
            cwd=self.root,
            capture_output=True,
            check=True,
        )

        init = [ROOT / "quality", "init", self.repo, "--json"]
        for options in (["--dry-run"], []):
            with self.subTest(options=options):
                plan = self.invoke([*init, *options])
                self.assertEqual(plan["runtime"]["mode"], "thin")
                self.assertEqual(plan["files"], [])
                self.assertEqual(launcher.read_bytes(), released)
        verify = [launcher, "verify", "--json"]
        result = self.invoke(verify)
        self.assertEqual(result["provenance"]["runner_sha256"], pin)
        self.assertEqual(result["checks"][0]["id"], "result")
        (self.repo / "result.txt").unlink()
        self.assertEqual(self.invoke(verify, 1)["checks"][0]["status"], "failed")

    def test_invalid_tag_is_rejected_before_writes(self):
        cmd = self.init.copy()
        cmd[cmd.index("v0.1.0")] = "../v0.1.0"
        self.assertIn("release tag", self.invoke(cmd, 2)["detail"])
        self.assertFalse((self.repo / "quality").exists())


if __name__ == "__main__":
    unittest.main()
