"""Gate pipeline: check out base/head worktrees, run deterministic checks,
build the traceability matrix and verify probes differentially."""
from __future__ import annotations

import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from time import perf_counter

from .changes import git_diff, read_lines
from .gate import FindingDraft, check_syntax, decide, scan_secrets, summarize
from .llm import Candidate, Model, Usage, acceptance_call_names
from .matrix import build_candidates, coverage_hits, intersect_spans
from .probes import PROBE_ERROR, REGRESSION, UNMET, VERIFIES, ProbeOutcome, verify_probe
from .requirements import RequirementItem
from .sandbox import Sandbox
from .symbols import Symbol, build_index, is_test_path, tests_referencing


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or f"git {' '.join(args)} failed")
    return proc.stdout


@dataclass
class GateResult:
    decision: str
    matrix: list[dict] = field(default_factory=list)
    findings: list[FindingDraft] = field(default_factory=list)
    probes: list[ProbeOutcome] = field(default_factory=list)
    summary: dict = field(default_factory=dict)
    model: str = ""
    usage: Usage = field(default_factory=Usage)


class GateEngine:
    def __init__(self, sandbox: Sandbox, model: Model, timeout: int = 120, run_suite: bool = True):
        self.sandbox = sandbox
        self.model = model
        self.timeout = timeout
        self.run_suite = run_suite

    def run(
        self,
        repo_path: Path,
        base_sha: str,
        head_sha: str,
        items: list[RequirementItem],
        claimed_keys: list[str] | None = None,
    ) -> GateResult:
        started = perf_counter()
        repo_path = Path(repo_path).resolve()
        findings: list[FindingDraft] = []
        matrix: list[dict] = []
        probes: list[ProbeOutcome] = []

        with tempfile.TemporaryDirectory(prefix="tg-run-") as tmp:
            base_wt = Path(tmp) / "base"
            head_wt = Path(tmp) / "head"
            _git(repo_path, "worktree", "add", "--detach", "--force", str(base_wt), base_sha)
            _git(repo_path, "worktree", "add", "--detach", "--force", str(head_wt), head_sha)
            try:
                changes = git_diff(repo_path, base_sha, head_sha)
                head_index = build_index(head_wt)
                added_lines = [
                    (change.path, number, text)
                    for change in changes
                    if change.status != "D"
                    for number, text in read_lines(head_wt, change.path, change.added)
                ]

                findings.extend(check_syntax(head_wt, changes))
                findings.extend(scan_secrets(added_lines))

                suite_exit = 0
                if self.run_suite:
                    suite = self.sandbox.pytest(head_wt, timeout=self.timeout)
                    suite_exit = suite.exit_code
                    if suite.exit_code not in (0, 5):
                        combined = ((suite.stdout or "") + "\n" + (suite.stderr or "")).strip()
                        findings.append(
                            FindingDraft(
                                level="L0",
                                verdict="block",
                                kind="tests_failed",
                                title="改动后项目测试套件未通过",
                                detail=combined[-1200:],
                                evidence={"exit_code": suite.exit_code},
                            )
                        )

                coverage = self.sandbox.coverage(head_wt, timeout=self.timeout + 60) or {}
                changed_symbols = _changed_symbols(changes, head_index)
                claimed = [key for key in (claimed_keys or []) if key]
                known_keys = {item.key for item in items}
                for unknown in [key for key in claimed if key not in known_keys]:
                    findings.append(
                        FindingDraft(
                            level="L2",
                            verdict="warn",
                            kind="unknown_requirement_key",
                            title=f"PR 声明了需求文档中不存在的条目 {unknown}",
                            detail="请检查 PR 描述中的需求条目编号。",
                            requirement_key=unknown,
                        )
                    )
                targets = [item for item in items if not claimed or item.key in claimed]

                for item in targets:
                    row = self._evaluate_item(
                        item, changed_symbols, head_index, coverage, base_wt, head_wt, findings, probes
                    )
                    matrix.append(row)

                decision = decide(findings)
                extra = {
                    "files_changed": len(changes),
                    "changed_symbols": len(changed_symbols),
                    "suite_exit": suite_exit,
                    "coverage_available": bool(coverage),
                    "requirements_checked": len(targets),
                    "duration_ms": round((perf_counter() - started) * 1000),
                }
                return GateResult(
                    decision=decision,
                    matrix=matrix,
                    findings=findings,
                    probes=probes,
                    summary=summarize(decision, findings, matrix, extra),
                    model=getattr(self.model, "name", ""),
                    usage=self.model.usage,
                )
            finally:
                for path in (base_wt, head_wt):
                    subprocess.run(
                        ["git", "-C", str(repo_path), "worktree", "remove", "--force", str(path)],
                        stdin=subprocess.DEVNULL, capture_output=True, timeout=60, check=False,
                    )
                subprocess.run(
                    ["git", "-C", str(repo_path), "worktree", "prune"],
                    stdin=subprocess.DEVNULL, capture_output=True, timeout=60, check=False,
                )

    def _evaluate_item(
        self,
        item: RequirementItem,
        changed_symbols: list[Symbol],
        head_index: list[Symbol],
        coverage: dict[str, list[int]],
        base_wt: Path,
        head_wt: Path,
        findings: list[FindingDraft],
        probes: list[ProbeOutcome],
    ) -> dict:
        candidates = build_candidates(item, changed_symbols, head_index)
        alignment = self.model.align(item, candidates)
        candidate: Candidate | None = alignment.candidate
        base_row = {
            "key": item.key,
            "title": item.title,
            "acceptance": list(item.acceptance),
        }
        if candidate is None:
            missing = _missing_acceptance_symbols(item, head_index)
            if missing:
                findings.append(
                    FindingDraft(
                        level="L1",
                        verdict="block",
                        kind="requirement_not_implemented",
                        title=f"需求 {item.key} 未实现：{item.title}",
                        detail="验收标准引用的符号在改动后仓库中不存在：" + "、".join(missing),
                        requirement_key=item.key,
                        symbol=missing[0],
                        evidence={"missing_symbols": missing, "acceptance": list(item.acceptance)},
                    )
                )
                return {
                    **base_row,
                    "status": "missing",
                    "reason": alignment.reason or "缺少实现证据",
                    "candidate": None,
                    "covered": False,
                    "probe_verdict": None,
                }
            findings.append(
                FindingDraft(
                    level="L2",
                    verdict="warn",
                    kind="requirement_unmapped",
                    title=f"需求 {item.key} 无法自动定位到改动符号",
                    detail="模型未能在候选符号中确认实现位置，需要人工确认。",
                    requirement_key=item.key,
                    evidence={"reason": alignment.reason},
                )
            )
            return {
                **base_row,
                "status": "unmapped",
                "reason": alignment.reason or "未找到对应改动符号",
                "candidate": None,
                "covered": False,
                "probe_verdict": None,
            }

        covered = _covered(candidate, coverage, head_wt)
        probe_spec = self.model.write_probe(item, candidate)
        outcome: ProbeOutcome | None = None
        status = "implemented"
        reason = alignment.reason
        if probe_spec is not None:
            outcome = verify_probe(self.sandbox, base_wt, head_wt, probe_spec, timeout=self.timeout)
            probes.append(outcome)
            if outcome.verdict == REGRESSION:
                status = "unverified"
                findings.append(
                    FindingDraft(
                        level="L1",
                        verdict="block",
                        kind="regression_detected",
                        title=f"需求 {item.key} 被本次改动破坏：{item.title}",
                        detail="探针在改动前通过、改动后失败。",
                        requirement_key=item.key,
                        file=candidate.path,
                        line_start=candidate.lineno,
                        line_end=candidate.end_lineno,
                        symbol=candidate.symbol,
                        evidence=_probe_evidence(outcome),
                    )
                )
            elif outcome.verdict == UNMET:
                status = "unverified"
                findings.append(
                    FindingDraft(
                        level="L1",
                        verdict="block",
                        kind="requirement_unmet",
                        title=f"需求 {item.key} 未满足：{item.title}",
                        detail="探针在改动前后均失败，改动未满足验收标准。",
                        requirement_key=item.key,
                        file=candidate.path,
                        line_start=candidate.lineno,
                        line_end=candidate.end_lineno,
                        symbol=candidate.symbol,
                        evidence=_probe_evidence(outcome),
                    )
                )
            elif outcome.verdict == VERIFIES:
                status = "verified"
                reason = f"{reason}；探针差分验证通过"
            elif outcome.verdict == PROBE_ERROR:
                findings.append(
                    FindingDraft(
                        level="L2",
                        verdict="warn",
                        kind="probe_error",
                        title=f"需求 {item.key} 的探针无法执行",
                        detail="探针在改动后运行异常（非断言失败），已丢弃不作为证据。",
                        requirement_key=item.key,
                        file=candidate.path,
                        line_start=candidate.lineno,
                        line_end=candidate.end_lineno,
                        symbol=candidate.symbol,
                        evidence=_probe_evidence(outcome),
                    )
                )

        decisive_failure = outcome is not None and outcome.verdict in (REGRESSION, UNMET)
        if status != "verified" and not decisive_failure:
            if covered:
                status = "implemented"
            else:
                status = "unverified"
                findings.append(
                    FindingDraft(
                        level="L2",
                        verdict="warn",
                        kind="untested_change",
                        title=f"需求 {item.key} 的实现没有测试覆盖：{item.title}",
                        detail="改动符号未被执行任何测试，建议补充单元测试。",
                        requirement_key=item.key,
                        file=candidate.path,
                        line_start=candidate.lineno,
                        line_end=candidate.end_lineno,
                        symbol=candidate.symbol,
                        evidence={"coverage_available": bool(coverage)},
                    )
                )

        return {
            **base_row,
            "status": status,
            "reason": reason,
            "candidate": {
                "path": candidate.path,
                "symbol": candidate.symbol,
                "kind": candidate.kind,
                "lineno": candidate.lineno,
                "end_lineno": candidate.end_lineno,
            },
            "covered": covered,
            "probe_verdict": outcome.verdict if outcome else None,
        }


def _changed_symbols(changes, head_index: list[Symbol]) -> list[Symbol]:
    by_path: dict[str, list[tuple[int, int]]] = {}
    for change in changes:
        if change.status == "D" or not change.path.endswith(".py") or is_test_path(change.path):
            continue
        if change.spans:
            by_path.setdefault(change.path, []).extend(change.spans)
    hits: list[Symbol] = []
    for symbol in head_index:
        spans = by_path.get(symbol.path)
        if spans and intersect_spans(symbol, spans):
            hits.append(symbol)
    return hits


def _missing_acceptance_symbols(item: RequirementItem, head_index: list[Symbol]) -> list[str]:
    index_names = {symbol.name for symbol in head_index}
    return [name for name in acceptance_call_names(item.acceptance) if name not in index_names]


def _covered(candidate: Candidate, coverage: dict[str, list[int]], head_wt: Path) -> bool:
    if coverage:
        return bool(coverage_hits(candidate, coverage))
    return bool(tests_referencing(head_wt, candidate.symbol.split(".")[-1]))


def _probe_evidence(outcome: ProbeOutcome) -> dict:
    return {
        "probe": outcome.spec.filename,
        "probe_source": outcome.spec.content,
        "expectation": outcome.spec.expectation,
        "base_exit": outcome.base_exit,
        "head_exit": outcome.head_exit,
        "verdict": outcome.verdict,
        "base_output": outcome.base_tail,
        "head_output": outcome.head_tail,
    }
