from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tracegate.engine.llm import ScriptedModel
from tracegate.engine.pipeline import GateEngine
from tracegate.engine.sandbox import SubprocessSandbox


def git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {proc.stderr}")
    return proc.stdout.strip()


def rev(repo: Path, ref: str = "HEAD") -> str:
    return git(repo, "rev-parse", ref)


def init_repo(root: Path) -> Path:
    repo = root / "repo"
    repo.mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "test@example.com")
    git(repo, "config", "user.name", "TraceGate Test")
    git(repo, "config", "core.autocrlf", "false")
    return repo


def commit(repo: Path, files: dict[str, str], message: str) -> str:
    for relative, content in files.items():
        target = repo / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)
    return rev(repo)


@pytest.fixture
def engine() -> GateEngine:
    return GateEngine(SubprocessSandbox(), ScriptedModel(), timeout=120)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return init_repo(tmp_path)
