"""Measure navigation code while the reader's page-level assertions exercise it."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests/typescript/node_modules/.coverage-fixture"))
from coverage import Coverage


def main(report):
    source = ROOT / ".quality/reader_navigation.py"
    coverage = Coverage(data_file=None, include=[str(source)], config_file=False)
    with coverage.collect():
        suite = unittest.defaultTestLoader.loadTestsFromNames(
            [
                "test_source_docs.SourceDocs.test_library_and_source_are_read_only_and_escaped",
                "test_source_docs.SourceDocs.test_project_and_feature_guides_connect_test_to_behavior_across_files",
                "test_source_docs.SourceDocs.test_readme_workflow_and_real_policy",
            ]
        )
        result = unittest.TextTestRunner().run(suite)
    coverage.xml_report(morfs=[str(source)], outfile=report)
    return (
        0
        if result.wasSuccessful() and result.testsRun == 3 and not result.skipped
        else 1
    )


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
