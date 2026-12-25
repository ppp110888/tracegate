"""Findings, secret scanning and the layered gate decision."""
from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field

SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("aws_access_key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("private_key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----")),
    (
        "hardcoded_credential",
        re.compile(r"(?i)(?:api[_-]?key|secret|password|token)\s*[:=]\s*['\"][^'\"]{8,}['\"]"),
    ),
    ("openai_key", re.compile(r"sk-[A-Za-z0-9]{20,}")),
    ("github_token", re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}")),
]


@dataclass
class FindingDraft:
    level: str
    verdict: str
    kind: str
    title: str
    detail: str = ""
    requirement_key: str | None = None
    file: str | None = None
    line_start: int | None = None
    line_end: int | None = None
    symbol: str | None = None
    evidence: dict = field(default_factory=dict)


def scan_secrets(added_lines: list[tuple[str, int, str]]) -> list[FindingDraft]:
    findings: list[FindingDraft] = []
    for path, line_number, text in added_lines:
        for name, pattern in SECRET_PATTERNS:
            if pattern.search(text):
                findings.append(
                    FindingDraft(
                        level="L0",
                        verdict="block",
                        kind="secret_added",
                        title=f"新增代码中疑似包含凭据（{name}）",
                        detail=f"{path}:{line_number} 命中规则 {name}",
                        file=path,
                        line_start=line_number,
                        line_end=line_number,
                        evidence={"rule": name, "line": text.strip()[:200]},
                    )
                )
                break
    return findings


def check_syntax(head_root, changes) -> list[FindingDraft]:
    findings: list[FindingDraft] = []
    for change in changes:
        if change.status == "D" or not change.path.endswith(".py"):
            continue
        target = head_root / change.path
        try:
            source = target.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        try:
            ast.parse(source)
        except SyntaxError as exc:
            findings.append(
                FindingDraft(
                    level="L0",
                    verdict="block",
                    kind="syntax_error",
                    title=f"文件语法错误：{change.path}",
                    detail=f"{exc.msg}（第 {exc.lineno} 行）",
                    file=change.path,
                    line_start=exc.lineno,
                    line_end=exc.lineno,
                    evidence={"message": exc.msg, "lineno": exc.lineno},
                )
            )
    return findings


def decide(findings: list[FindingDraft]) -> str:
    return "blocked" if any(finding.verdict == "block" for finding in findings) else "passed"


def summarize(decision: str, findings: list[FindingDraft], matrix: list[dict], extra: dict) -> dict:
    counts = {"block": 0, "warn": 0, "info": 0}
    for finding in findings:
        counts[finding.verdict] = counts.get(finding.verdict, 0) + 1
    statuses: dict[str, int] = {}
    for row in matrix:
        statuses[row["status"]] = statuses.get(row["status"], 0) + 1
    return {
        "decision": decision,
        "findings": counts,
        "matrix": statuses,
        **extra,
    }
