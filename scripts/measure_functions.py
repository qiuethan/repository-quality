"""Measure the verifier's Python functions for its repository-owned policy."""

import ast
import json
import sys
from pathlib import Path


class Functions(ast.NodeVisitor):
    def __init__(self, filename, report):
        self.filename = filename
        self.report = report
        self.scope = []

    def visit_scope(self, node):
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()

    visit_ClassDef = visit_scope

    def visit_FunctionDef(self, node):
        name = ".".join([*self.scope, node.name])
        subject = f"{self.filename}::{name}"
        if subject in self.report:
            raise ValueError(f"ambiguous function name: {subject}")
        args = node.args
        self.report[subject] = {
            "lines": node.end_lineno - node.lineno + 1,
            "parameters": len(args.posonlyargs)
            + len(args.args)
            + len(args.kwonlyargs)
            + bool(args.vararg)
            + bool(args.kwarg),
        }
        self.visit_scope(node)

    visit_AsyncFunctionDef = visit_FunctionDef


if __name__ == "__main__":
    report = {}
    patterns = (
        ".quality/**/*.py",
        "scripts/**/*.py",
        "tests/test_*.py",
        "benchmarks/**/*.py",
    )
    for pattern in patterns:
        for file in sorted(Path(".").glob(pattern)):
            Functions(file.as_posix(), report).visit(
                ast.parse(file.read_bytes(), filename=str(file))
            )
    Path(sys.argv[1]).write_text(json.dumps(report), encoding="utf-8")
