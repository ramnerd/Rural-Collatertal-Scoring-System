"""Static AST verification: strictly zero `random` module or synthetic RNG anywhere in the codebase."""

from __future__ import annotations

import ast
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCAN_DIRS = [PROJECT_ROOT / "area_engine", PROJECT_ROOT / "api"]


def test_no_random_module_anywhere():
    violations: list[str] = []

    for scan_dir in SCAN_DIRS:
        for py_file in scan_dir.rglob("*.py"):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name in ("random", "secrets"):
                            violations.append(f"{py_file}:{node.lineno} imports {alias.name}")
                elif isinstance(node, ast.ImportFrom):
                    if node.module in ("random", "numpy.random", "secrets"):
                        violations.append(f"{py_file}:{node.lineno} imports from {node.module}")
                elif isinstance(node, ast.Attribute):
                    if isinstance(node.value, ast.Name) and node.value.id in ("np", "numpy", "random", "torch"):
                        if node.attr in ("random", "rand", "randn", "randint", "uniform", "choice", "shuffle"):
                            violations.append(f"{py_file}:{node.lineno} calls {node.value.id}.{node.attr}")

    assert not violations, "Prohibited random/RNG usage detected:\n" + "\n".join(violations)
