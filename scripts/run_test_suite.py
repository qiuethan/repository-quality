"""Run one of this repository's unittest suites and emit its success receipt."""

import importlib.util
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path


def main(filename):
    path = Path(filename)
    if not path.is_file():
        sys.exit(f"Missing test suite: {path}")
    with redirect_stdout(sys.stderr):
        sys.path.insert(0, str(path.parent.resolve()))
        spec = importlib.util.spec_from_file_location(path.stem, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        suite = unittest.defaultTestLoader.loadTestsFromModule(module)
        result = unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful():
        return 1
    if result.expectedFailures:
        sys.exit(f"Suite contains expected failures: {len(result.expectedFailures)}")
    if not result.testsRun or result.skipped:
        sys.exit(
            f"Expected executed tests with no skips, ran {result.testsRun}, skipped {len(result.skipped)}"
        )
    print("Test suite executed and passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
