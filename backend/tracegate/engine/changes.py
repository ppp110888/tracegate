"""Parse ``git diff -U0`` output into changed line sets per file."""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


@dataclass
class FileChange:
    path: str
    status: str = "M"
    added: list[int] = field(default_factory=list)
    removed: list[int] = field(default_factory=list)

    @property
    def added_set(self) -> set[int]:
        return set(self.added)

    @property
    def spans(self) -> list[tuple[int, int]]:
        return _to_spans(self.added)


def _to_spans(lines: list[int]) -> list[tuple[int, int]]:
    if not lines:
        return []
    ordered = sorted(set(lines))
    spans: list[tuple[int, int]] = []
    start = previous = ordered[0]
    for value in ordered[1:]:
        if value == previous + 1:
            previous = value
            continue
        spans.append((start, previous))
        start = previous = value
    spans.append((start, previous))
    return spans


def parse_unified_diff(text: str) -> list[FileChange]:
    changes: list[FileChange] = []
    current: FileChange | None = None
    pending_status = "M"
    for raw in text.splitlines():
        if raw.startswith("diff --git "):
            current = None
            pending_status = "M"
            continue
        if raw.startswith("new file mode"):
            pending_status = "A"
            continue
        if raw.startswith("deleted file mode"):
            pending_status = "D"
            continue
        if raw.startswith("--- "):
            source = raw[4:].strip()
            if source != "/dev/null":
                path = source[2:] if source.startswith("a/") else source
                current = FileChange(path=path, status=pending_status)
                changes.append(current)
            continue
        if raw.startswith("+++ "):
            target = raw[4:].strip()
            if target == "/dev/null":
                if current is not None:
                    current.status = "D"
                continue
            path = target[2:] if target.startswith("b/") else target
            if current is None or current.path != path:
                current = FileChange(path=path, status=pending_status)
                changes.append(current)
            else:
                current.status = pending_status
            continue
        hunk = HUNK.match(raw)
        if hunk and current is not None:
            old_start = int(hunk.group(1))
            old_len = int(hunk.group(2) or "1")
            new_start = int(hunk.group(3))
            new_len = int(hunk.group(4) or "1")
            if new_len > 0:
                current.added.extend(range(new_start, new_start + new_len))
            if old_len > 0:
                current.removed.extend(range(old_start, old_start + old_len))
    return [change for change in changes if change.path]


def git_diff(repo: Path, base_sha: str, head_sha: str) -> list[FileChange]:
    proc = subprocess.run(
        ["git", "-C", str(repo), "diff", "-U0", "--no-renames", "--no-color", "--no-ext-diff", base_sha, head_sha, "--"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=60,
    )
    if proc.returncode != 0:
        raise ValueError(proc.stderr.strip() or "git diff failed")
    return parse_unified_diff(proc.stdout)


def read_lines(root: Path, path: str, numbers: list[int]) -> list[tuple[int, str]]:
    target = root / path
    try:
        content = target.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    return [(number, content[number - 1]) for number in numbers if 0 < number <= len(content)]
