"""Python symbol index built with the standard library AST (deterministic)."""
from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path

EXCLUDED = {".git", ".venv", ".env", "__pycache__", "node_modules", "vendor", "dist", "build", ".pytest_cache", ".ruff_cache"}
MAX_BYTES = 256 * 1024
MAX_FILES = 3000


@dataclass(frozen=True)
class Symbol:
    path: str
    name: str
    qualname: str
    kind: str
    lineno: int
    end_lineno: int
    source: str


def python_files(root: Path, limit: int = MAX_FILES) -> list[str]:
    found: list[str] = []
    for path in sorted(root.rglob("*.py")):
        parts = set(path.relative_to(root).parts)
        if parts & EXCLUDED:
            continue
        try:
            if path.stat().st_size > MAX_BYTES:
                continue
        except OSError:
            continue
        found.append(path.relative_to(root).as_posix())
        if len(found) >= limit:
            break
    return found


def _collect(tree: ast.AST, source: str, path: str, prefix: str = "") -> list[Symbol]:
    symbols: list[Symbol] = []
    for node in getattr(tree, "body", []):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if isinstance(node, ast.ClassDef):
                kind = "class"
            else:
                kind = "method" if prefix else "function"
            qualname = f"{prefix}.{node.name}" if prefix else node.name
            end = getattr(node, "end_lineno", node.lineno) or node.lineno
            segment = ast.get_source_segment(source, node) or ""
            symbols.append(
                Symbol(
                    path=path,
                    name=node.name,
                    qualname=qualname,
                    kind=kind,
                    lineno=node.lineno,
                    end_lineno=end,
                    source=segment[:4000],
                )
            )
            if isinstance(node, ast.ClassDef):
                symbols.extend(_collect(node, source, path, qualname))
    return symbols


def index_file(root: Path, path: str) -> list[Symbol]:
    try:
        source = (root / path).read_text(encoding="utf-8", errors="replace")
        tree = ast.parse(source)
    except (OSError, SyntaxError, ValueError):
        return []
    return _collect(tree, source, path)


def build_index(root: Path, files: list[str] | None = None) -> list[Symbol]:
    symbols: list[Symbol] = []
    for path in files if files is not None else python_files(root):
        symbols.extend(index_file(root, path))
    return symbols


def is_test_path(path: str) -> bool:
    name = Path(path).name
    return name.startswith("test_") or name.endswith("_test.py")


def tests_referencing(root: Path, name: str) -> list[str]:
    """Test files that mention the identifier (import or usage)."""
    hits: list[str] = []
    for path in python_files(root):
        if not is_test_path(path):
            continue
        try:
            source = (root / path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if name in source:
            hits.append(path)
    return hits
