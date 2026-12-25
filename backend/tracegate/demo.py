"""Self-contained demo: a small repository with a requirement and a defective PR."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from .config import Settings
from .engine.llm import make_model
from .engine.pipeline import GateEngine
from .engine.requirements import split_requirements
from .engine.sandbox import make_sandbox

DEMO_REQUIREMENT = """# 导出台账功能需求

## R1 导出接口必须对手机号脱敏
- 验收标准: mask_phone("13812345678") == "138****5678"

## R2 导出接口保持原有行为
- 验收标准: export_rows([1]) == [1]
"""

BASE_FILES = {
    "shop/__init__.py": "",
    "shop/export.py": "def export_rows(rows):\n    return list(rows)\n",
    "tests/test_export.py": (
        "from shop.export import export_rows\n\n\n"
        "def test_export_rows():\n    assert export_rows([1]) == [1]\n"
    ),
}

HEAD_FILES = {
    "shop/export.py": (
        "def mask_phone(value):\n"
        "    return value\n\n\n"
        "def export_rows(rows):\n"
        "    return list(rows)\n"
    ),
    "tests/test_export.py": (
        "from shop.export import export_rows\n\n\n"
        "def test_export_rows():\n    assert export_rows([1]) == [1]\n"
    ),
}


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip())
    return proc.stdout.strip()


def _write(repo: Path, files: dict[str, str]) -> None:
    for relative, content in files.items():
        target = repo / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")


def _commit(repo: Path, message: str) -> str:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


def main(options) -> int:
    workdir: Path = options.workdir.resolve()
    if workdir.exists():
        shutil.rmtree(workdir)
    workdir.mkdir(parents=True)
    _git(workdir, "init", "-q", "-b", "main")
    _git(workdir, "config", "user.email", "demo@tracegate.local")
    _git(workdir, "config", "user.name", "TraceGate Demo")
    _git(workdir, "config", "core.autocrlf", "false")

    _write(workdir, BASE_FILES)
    base = _commit(workdir, "base: export rows")
    _write(workdir, HEAD_FILES)
    head = _commit(workdir, "feat: add mask_phone (forgets to mask)")
    (workdir / "requirements.md").write_text(DEMO_REQUIREMENT, encoding="utf-8")

    settings = Settings.from_env()
    engine = GateEngine(make_sandbox(settings), make_model(settings), timeout=settings.sandbox_timeout)
    result = engine.run(workdir, base, head, split_requirements(DEMO_REQUIREMENT), claimed_keys=["R1", "R2"])

    from .cli import print_result

    print(f"demo repo: {workdir}")
    print(f"base={base} head={head}\n")
    print_result(result)
    print("\n复现命令:")
    print(f'  tracegate gate --repo "{workdir}" --base {base} --head {head} --requirements "{workdir / "requirements.md"}" --keys R1,R2')
    return 0 if result.decision == "passed" else 1
