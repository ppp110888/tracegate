"""Execution backends: a Docker sandbox for production and a trusted-repo subprocess runner for dev."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from ..config import Settings


@dataclass
class RunResult:
    exit_code: int
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False


class SandboxError(RuntimeError):
    pass


class Sandbox(Protocol):
    mode: str

    def pytest(self, worktree: Path, targets: list[str] | None = None, timeout: int = 120) -> RunResult: ...
    def run_probe(self, worktree: Path, files: dict[str, str], timeout: int = 90) -> RunResult: ...
    def coverage(self, worktree: Path, timeout: int = 180) -> dict[str, list[int]] | None: ...


def _clean_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if key.lower() not in {"http_proxy", "https_proxy", "all_proxy"}
    }
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONUTF8"] = "1"
    if extra:
        env.update(extra)
    return env


def _text(value: bytes | str | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return value


class SubprocessSandbox:
    """Runs project tests directly on the host. Only for trusted local repositories and dev/tests."""

    mode = "subprocess"

    def __init__(self, python: str | None = None):
        self.python = python or sys.executable

    def _run(self, argv: list[str], cwd: Path, timeout: int, env_extra: dict[str, str] | None = None) -> RunResult:
        try:
            proc = subprocess.run(
                argv,
                cwd=str(cwd),
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                env=_clean_env(env_extra),
                check=False,
            )
            return RunResult(proc.returncode, proc.stdout, proc.stderr)
        except subprocess.TimeoutExpired as exc:
            return RunResult(124, _text(exc.stdout), _text(exc.stderr), timed_out=True)

    def pytest(self, worktree: Path, targets: list[str] | None = None, timeout: int = 120) -> RunResult:
        argv = [self.python, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--no-header"]
        if targets:
            argv.extend(["--", *targets])
        return self._run(argv, worktree, timeout)

    def run_probe(self, worktree: Path, files: dict[str, str], timeout: int = 90) -> RunResult:
        with tempfile.TemporaryDirectory(prefix="tg-probe-") as tmp:
            probe_dir = Path(tmp)
            for name, content in files.items():
                (probe_dir / Path(name).name).write_text(content, encoding="utf-8")
            argv = [
                self.python, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--no-header",
                "--rootdir", str(worktree), str(probe_dir),
            ]
            return self._run(argv, worktree, timeout, {"PYTHONPATH": str(worktree)})

    def coverage(self, worktree: Path, timeout: int = 180) -> dict[str, list[int]] | None:
        with tempfile.TemporaryDirectory(prefix="tg-cov-") as tmp:
            cov_file = Path(tmp) / ".coverage"
            json_file = Path(tmp) / "coverage.json"
            env = {"COVERAGE_FILE": str(cov_file)}
            self._run(
                [self.python, "-m", "coverage", "run", "--source=.", "-m", "pytest", "-q",
                 "-p", "no:cacheprovider", "--no-header"],
                worktree, timeout, env,
            )
            if not cov_file.exists():
                return None
            result = self._run(
                [self.python, "-m", "coverage", "json", "-o", str(json_file)], worktree, 60, env
            )
            if result.exit_code != 0 or not json_file.exists():
                return None
            return _parse_coverage(json_file.read_text(encoding="utf-8"))


def _parse_coverage(raw: str) -> dict[str, list[int]] | None:
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    files: dict[str, list[int]] = {}
    for path, entry in (data.get("files") or {}).items():
        clean = path.replace("\\", "/")
        for prefix in ("/workspace/", "./"):
            if clean.startswith(prefix):
                clean = clean[len(prefix):]
        files[clean] = sorted(int(line) for line in entry.get("executed_lines", []))
    return files


class DockerSandbox:
    """Runs project tests in a network-less, read-only, non-root container."""

    mode = "docker"

    def __init__(self, image: str, workdir: str = "/workspace"):
        self.image = image
        self.workdir = workdir
        if not image or image.startswith("-") or any(char.isspace() for char in image):
            raise SandboxError("Invalid sandbox image reference.")

    def _docker(
        self,
        worktree: Path,
        argv: list[str],
        timeout: int,
        mounts: list[str] | None = None,
        env: list[str] | None = None,
    ) -> RunResult:
        name = f"tracegate-{uuid.uuid4().hex[:12]}"
        source = Path(worktree).resolve().as_posix()
        if any(char in source for char in ',\r\n"'):
            raise SandboxError("The worktree path contains an unsupported Docker mount character.")
        command = [
            "docker", "run", "--rm", "--name", name, "--pull", "never",
            "--network", "none", "--read-only", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges", "--pids-limit", "128",
            "--memory", "512m", "--cpus", "1", "--log-driver", "none",
            "--user", "65534:65534", "--tmpfs", "/tmp:rw,nosuid,nodev,size=64m,mode=1777",
            "--mount", f"type=bind,source={source},target={self.workdir},readonly",
            "--workdir", self.workdir,
            "-e", "PYTHONDONTWRITEBYTECODE=1", "-e", "PYTEST_DISABLE_PLUGIN_AUTOLOAD=1",
        ]
        for mount in mounts or []:
            command.extend(["--mount", mount])
        for item in env or []:
            command.extend(["-e", item])
        command.extend(["--entrypoint", argv[0], self.image, *argv[1:]])
        try:
            proc = subprocess.run(
                command, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=timeout, check=False,
            )
            return RunResult(proc.returncode, proc.stdout, proc.stderr)
        except FileNotFoundError as exc:
            raise SandboxError("Docker is required for sandbox execution.") from exc
        except subprocess.TimeoutExpired as exc:
            subprocess.run(["docker", "rm", "-f", name], stdin=subprocess.DEVNULL,
                           capture_output=True, check=False, timeout=10)  # noqa: S603,S607
            return RunResult(124, _text(exc.stdout), _text(exc.stderr), timed_out=True)

    def pytest(self, worktree: Path, targets: list[str] | None = None, timeout: int = 120) -> RunResult:
        argv = ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "--no-header"]
        if targets:
            argv.extend(["--", *targets])
        return self._docker(worktree, argv, timeout)

    def run_probe(self, worktree: Path, files: dict[str, str], timeout: int = 90) -> RunResult:
        with tempfile.TemporaryDirectory(prefix="tg-probe-") as tmp:
            probe_dir = Path(tmp)
            for name, content in files.items():
                (probe_dir / Path(name).name).write_text(content, encoding="utf-8")
            mount = f"type=bind,source={Path(probe_dir).resolve().as_posix()},target=/probe,readonly"
            argv = ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "--no-header", "/probe"]
            return self._docker(worktree, argv, timeout, mounts=[mount], env=["PYTHONPATH=/workspace"])

    def coverage(self, worktree: Path, timeout: int = 180) -> dict[str, list[int]] | None:
        with tempfile.TemporaryDirectory(prefix="tg-cov-") as tmp:
            out_dir = Path(tmp)
            mount = f"type=bind,source={Path(out_dir).resolve().as_posix()},target=/out,rw"
            env = ["COVERAGE_FILE=/out/.coverage"]
            self._docker(
                worktree,
                ["python", "-m", "coverage", "run", "--source=/workspace", "-m", "pytest", "-q",
                 "-p", "no:cacheprovider", "--no-header"],
                timeout, mounts=[mount], env=env,
            )
            json_path = out_dir / "coverage.json"
            result = self._docker(
                worktree, ["python", "-m", "coverage", "json", "-o", "/out/coverage.json"],
                60, mounts=[mount], env=env,
            )
            if result.exit_code != 0 or not json_path.exists():
                return None
            return _parse_coverage(json_path.read_text(encoding="utf-8"))


def make_sandbox(settings: Settings) -> Sandbox:
    if settings.sandbox == "docker":
        return DockerSandbox(settings.sandbox_image)
    return SubprocessSandbox()
