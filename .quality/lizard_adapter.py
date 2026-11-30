"""Bundled Lizard producer for the project-owned complexity report protocol."""

import io
import json
import sys
from contextlib import redirect_stderr
from pathlib import Path

WHEELS = (
    "lizard-1.26.1-py2.py3-none-any.whl",
    "pathspec-1.1.1-py3-none-any.whl",
    "pygments-2.21.0-py3-none-any.whl",
)

DEFAULT_FILENAMES = [
    "*.py",
    "*.js",
    "*.cjs",
    "*.mjs",
    "*.jsx",
    "*.ts",
    "*.tsx",
    "*.go",
    "*.rs",
    "*.java",
    "*.c",
    "*.cpp",
    "*.cs",
    "*.rb",
]


def main(manifest, report):
    vendor = Path(__file__).with_name("vendor")
    sys.path[:0] = [str(vendor / filename) for filename in WHEELS]
    import lizard

    measurements = {}
    for name, source in json.loads(Path(manifest).read_text()).items():
        text = Path(source).read_text(encoding="utf-8-sig")
        if lizard.get_reader_for(source) is None:
            raise ValueError(f"{name}: unsupported by Lizard")
        errors = io.StringIO()
        with redirect_stderr(errors):
            result = lizard.analyze_file.analyze_source_code(source, text)
        if errors.getvalue():
            raise ValueError(f"{name}: {errors.getvalue().strip()}")
        measurements[name] = [
            {
                "name": function.name,
                "line": function.start_line,
                "complexity": function.cyclomatic_complexity,
            }
            for function in result.function_list
        ]
    Path(report).write_text(json.dumps(measurements), encoding="utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:])
