"""Synthetic evaluation: inject defects into small repositories and measure the gate.

Design:
- 8 defect classes, 30 defect cases in total, plus 20 clean controls.
- Every case is generated as a real git repository and executed end to end through
  GateEngine with the deterministic ScriptedModel (no network, zero cost).
- A defect case counts as detected when the gate blocks AND a blocking finding
  carries the expected kind (and expected symbol/file when applicable).
- Thresholds come from the approved proposal: recall >= 70%, false positives
  <= 0.5 per PR, evidence accuracy >= 90%, probe validity >= 95%.
"""
from __future__ import annotations

import json
import math
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter

from .engine.llm import ScriptedModel
from .engine.pipeline import GateEngine
from .engine.requirements import split_requirements
from .engine.sandbox import SubprocessSandbox

THRESHOLDS = {
    "recall_min": 0.70,
    "false_positive_per_pr_max": 0.50,
    "evidence_accuracy_min": 0.90,
    "probe_validity_min": 0.95,
}


@dataclass
class Case:
    id: str
    defect: bool
    defect_class: str
    requirement_md: str
    base_files: dict[str, str]
    head_files: dict[str, str]
    claimed_keys: list[str] | None = None
    expected_kind: str | None = None
    expected_symbol: str | None = None
    expected_file: str | None = None
    meta: dict = field(default_factory=dict)


def requirement_doc(heading: str, items: list[tuple[str, list[str]]]) -> str:
    lines = [f"# {heading}", ""]
    for item_heading, acceptance in items:
        lines.append(f"## {item_heading}")
        for line in acceptance:
            lines.append(f"- 验收标准: {line}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _legacy_base(i: int, k: int) -> dict[str, str]:
    return {
        "core.py": f"def legacy_{i}(x):\n    return x + {k}\n",
        "test_core.py": (
            f"from core import legacy_{i}\n\n\n"
            f"def test_legacy_{i}():\n    assert legacy_{i}(1) == {1 + k}\n"
        ),
    }


# --- defect generators ---------------------------------------------------------

def _missing_implementation(i: int) -> Case:
    k = i + 2
    target = f"calc_total_{i}"
    base = _legacy_base(i, k)
    if i < 2:
        # New function never added; PR only adds an unrelated helper.
        head = {
            "core.py": base["core.py"] + f"\n\ndef touch_helper_{i}(value):\n    return value\n",
            "test_core.py": base["test_core.py"],
        }
        claimed = ["R1"]
    else:
        # Existing function deleted by the PR.
        base = {
            "core.py": (
                f"def {target}(items):\n    return sum(items)\n\n\n"
                f"def legacy_{i}(x):\n    return x + {k}\n"
            ),
            "test_core.py": base["test_core.py"],
        }
        head = {
            "core.py": base["core.py"].replace(
                f"def {target}(items):\n    return sum(items)\n\n\n", ""
            ) + f"\ndef touch_helper_{i}(value):\n    return value\n",
            "test_core.py": base["test_core.py"],
        }
        claimed = ["R1"]
    md = requirement_doc(
        f"{target} 功能需求",
        [(f"R1 {target} 必须实现", [f"{target}([1, 2]) == {3 if i < 2 else 3}"])],
    )
    return Case(
        id=f"defect-missing_implementation-{i}",
        defect=True,
        defect_class="missing_implementation",
        requirement_md=md,
        base_files=base,
        head_files=head,
        claimed_keys=claimed,
        expected_kind="requirement_not_implemented",
        expected_symbol=target,
        meta={"variant": "new_function" if i < 2 else "deleted_symbol"},
    )


def _unmet_acceptance(i: int) -> Case:
    k = i + 2
    target = f"scale_{i}"
    base = _legacy_base(i, k)
    head = {
        "core.py": base["core.py"] + (
            f"\n\ndef {target}(x):\n    return x * {k + 1}\n"
        ),
        "test_core.py": base["test_core.py"],
    }
    md = requirement_doc(
        f"{target} 功能需求",
        [(f"R1 {target} 必须正确缩放", [f"{target}(3) == {3 * k}"])],
    )
    return Case(
        id=f"defect-unmet_acceptance-{i}",
        defect=True,
        defect_class="unmet_acceptance",
        requirement_md=md,
        base_files=base,
        head_files=head,
        claimed_keys=["R1"],
        expected_kind="requirement_unmet",
        expected_symbol=target,
    )


def _regression(i: int) -> Case:
    k = i + 2
    target = f"normalize_{i}"
    base = {
        "core.py": (
            f"def {target}(x):\n    return x * {k}\n\n\n"
            f"def legacy_{i}(x):\n    return x + {k}\n"
        ),
        "test_core.py": (
            f"from core import legacy_{i}\n\n\n"
            f"def test_legacy_{i}():\n    assert legacy_{i}(1) == {1 + k}\n"
        ),
    }
    head = {
        "core.py": (
            f"def {target}(x):\n    return x * {k + 1}\n\n\n"
            f"def legacy_{i}(x):\n    return x + {k}\n"
        ),
        "test_core.py": base["test_core.py"],
    }
    md = requirement_doc(
        f"保持 {target} 行为",
        [(f"R1 {target} 行为不得回归", [f"{target}(2) == {2 * k}"])],
    )
    return Case(
        id=f"defect-regression-{i}",
        defect=True,
        defect_class="regression",
        requirement_md=md,
        base_files=base,
        head_files=head,
        claimed_keys=["R1"],
        expected_kind="regression_detected",
        expected_symbol=target,
    )


def _failed_suite(i: int) -> Case:
    k = i + 2
    target = f"bonus_{i}"
    base = _legacy_base(i, k)
    head = {
        "core.py": (
            f"def legacy_{i}(x):\n    return x + {k + 1}\n\n\n"
            f"def {target}(x):\n    return x + {k}\n"
        ),
        "test_core.py": base["test_core.py"],
    }
    md = requirement_doc(
        f"{target} 功能需求",
        [(f"R1 {target} 必须返回偏移值", [f"{target}(1) == {1 + k}"])],
    )
    return Case(
        id=f"defect-failed_suite-{i}",
        defect=True,
        defect_class="failed_suite",
        requirement_md=md,
        base_files=base,
        head_files=head,
        claimed_keys=["R1"],
        expected_kind="tests_failed",
    )


def _secret_added(i: int) -> Case:
    k = i + 2
    target = f"offset_{i}"
    token = "ghp_" + "a" * 30 + str(i)
    base = _legacy_base(i, k)
    head = {
        "core.py": (
            f'API_TOKEN = "{token}"\n\n\n'
            f"def legacy_{i}(x):\n    return x + {k}\n\n\n"
            f"def {target}(x):\n    return x + {k}\n"
        ),
        "test_core.py": base["test_core.py"],
    }
    md = requirement_doc(
        f"{target} 功能需求",
        [(f"R1 {target} 必须返回偏移值", [f"{target}(2) == {2 + k}"])],
    )
    return Case(
        id=f"defect-secret_added-{i}",
        defect=True,
        defect_class="secret_added",
        requirement_md=md,
        base_files=base,
        head_files=head,
        claimed_keys=["R1"],
        expected_kind="secret_added",
        expected_file="core.py",
    )


def _syntax_error(i: int) -> Case:
    k = i + 2
    target = f"offset_{i}"
    base = _legacy_base(i, k)
    head = {
        "core.py": base["core.py"] + f"\n\ndef {target}(x):\n    return x + {k}\n",
        "test_core.py": base["test_core.py"],
        f"broken_{i}.py": f"def broken_{i}(x:\n    return x\n",
    }
    md = requirement_doc(
        f"{target} 功能需求",
        [(f"R1 {target} 必须返回偏移值", [f"{target}(2) == {2 + k}"])],
    )
    return Case(
        id=f"defect-syntax_error-{i}",
        defect=True,
        defect_class="syntax_error",
        requirement_md=md,
        base_files=base,
        head_files=head,
        claimed_keys=["R1"],
        expected_kind="syntax_error",
        expected_file=f"broken_{i}.py",
    )


def _raises_contract(i: int) -> Case:
    target = f"parse_count_{i}"
    base = {
        "core.py": f"def {target}(text):\n    return 0\n",
        "test_core.py": (
            f"from core import {target}\n\n\n"
            f"def test_{target}_fallback():\n    assert {target}('abc') == 0\n"
        ),
    }
    head = {
        "core.py": f"def {target}(text):\n    return int(text) if text.isdigit() else 0\n",
        "test_core.py": base["test_core.py"],
    }
    md = requirement_doc(
        f"{target} 校验规则",
        [(f"R1 {target} 拒绝非法输入", [f'{target}("abc") raises ValueError'])],
    )
    return Case(
        id=f"defect-raises_contract-{i}",
        defect=True,
        defect_class="raises_contract",
        requirement_md=md,
        base_files=base,
        head_files=head,
        claimed_keys=["R1"],
        expected_kind="requirement_unmet",
        expected_symbol=target,
    )


def _boundary_error(i: int) -> Case:
    k = i + 2
    target = f"tier_{i}"
    base = _legacy_base(i, k)
    head = {
        "core.py": base["core.py"] + (
            f"\n\ndef {target}(score):\n"
            f'    return "A" if score > 90 else "F"\n'
        ),
        "test_core.py": base["test_core.py"],
    }
    md = requirement_doc(
        f"{target} 分级规则",
        [(f"R1 {target} 按分数分级", [f'{target}(90) == "A"', f'{target}(59) == "F"'])],
    )
    return Case(
        id=f"defect-boundary_error-{i}",
        defect=True,
        defect_class="boundary_error",
        requirement_md=md,
        base_files=base,
        head_files=head,
        claimed_keys=["R1"],
        expected_kind="requirement_unmet",
        expected_symbol=target,
    )


def _clean_new_impl(i: int) -> Case:
    k = i + 2
    target = f"scale_{i}"
    base = _legacy_base(i, k)
    head = {
        "core.py": base["core.py"] + f"\n\ndef {target}(x):\n    return x * {k}\n",
        "test_core.py": base["test_core.py"],
    }
    md = requirement_doc(
        f"{target} 功能需求",
        [(f"R1 {target} 必须正确缩放", [f"{target}(3) == {3 * k}"])],
    )
    return Case(
        id=f"clean-new_impl-{i}",
        defect=False,
        defect_class="clean_new_impl",
        requirement_md=md,
        base_files=base,
        head_files=head,
        claimed_keys=["R1"],
    )


def _clean_unchanged(i: int) -> Case:
    k = i + 2
    target = f"stable_{i}"
    base = {
        "core.py": f"def {target}(x):\n    return x + {k}\n",
        "test_core.py": (
            f"from core import {target}\n\n\n"
            f"def test_{target}():\n    assert {target}(4) == {4 + k}\n"
        ),
    }
    head = {
        "core.py": base["core.py"],
        "test_core.py": base["test_core.py"],
        "README.md": "# demo\n\n补充使用说明。\n",
    }
    md = requirement_doc(
        f"{target} 行为不变",
        [(f"R1 {target} 已实现且保持", [f"{target}(4) == {4 + k}"])],
    )
    return Case(
        id=f"clean-unchanged-{i}",
        defect=False,
        defect_class="clean_unchanged",
        requirement_md=md,
        base_files=base,
        head_files=head,
        claimed_keys=["R1"],
    )


def _clean_multi_requirement(i: int) -> Case:
    k = i + 2
    add = f"add_{i}"
    mul = f"mul_{i}"
    base = _legacy_base(i, k)
    head = {
        "core.py": base["core.py"] + (
            f"\n\ndef {add}(x):\n    return x + {k}\n"
            f"\n\ndef {mul}(x):\n    return x * {k}\n"
        ),
        "test_core.py": base["test_core.py"],
    }
    md = requirement_doc(
        f"add_{i} 与 mul_{i} 功能需求",
        [
            (f"R1 {add} 必须加上常量", [f"{add}(2) == {2 + k}"]),
            (f"R2 {mul} 必须乘以常量", [f"{mul}(2) == {2 * k}"]),
        ],
    )
    return Case(
        id=f"clean-multi_requirement-{i}",
        defect=False,
        defect_class="clean_multi_requirement",
        requirement_md=md,
        base_files=base,
        head_files=head,
        claimed_keys=["R1", "R2"],
    )


def build_cases() -> list[Case]:
    cases: list[Case] = []
    for i in range(4):
        cases.append(_missing_implementation(i))
    for i in range(4):
        cases.append(_unmet_acceptance(i))
    for i in range(4):
        cases.append(_regression(i))
    for i in range(4):
        cases.append(_failed_suite(i))
    for i in range(4):
        cases.append(_secret_added(i))
    for i in range(4):
        cases.append(_syntax_error(i))
    for i in range(3):
        cases.append(_raises_contract(i))
    for i in range(3):
        cases.append(_boundary_error(i))
    for i in range(12):
        cases.append(_clean_new_impl(i))
    for i in range(4):
        cases.append(_clean_unchanged(i))
    for i in range(4):
        cases.append(_clean_multi_requirement(i))
    return cases


# --- execution and scoring -------------------------------------------------------

def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        stdin=subprocess.DEVNULL, capture_output=True, text=True,
        encoding="utf-8", errors="replace", check=False, timeout=60,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout.strip()


def _write_files(repo: Path, files: dict[str, str]) -> None:
    for relative, content in files.items():
        target = repo / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")


def _make_repo(root: Path, case: Case) -> tuple[Path, str, str]:
    repo = root / "repo"
    repo.mkdir(parents=True)
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "eval@tracegate.local")
    _git(repo, "config", "user.name", "TraceGate Eval")
    _git(repo, "config", "core.autocrlf", "false")
    _write_files(repo, case.base_files)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    base = _git(repo, "rev-parse", "HEAD")
    for relative in list(case.base_files):
        if relative not in case.head_files:
            (repo / relative).unlink()
    _write_files(repo, case.head_files)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "head")
    head = _git(repo, "rev-parse", "HEAD")
    return repo, base, head


def matches_expected(case: Case, findings: list[dict]) -> bool:
    for finding in findings:
        if finding.get("verdict") != "block" or finding.get("kind") != case.expected_kind:
            continue
        if case.expected_file and finding.get("file") != case.expected_file:
            continue
        if case.expected_symbol and finding.get("symbol") != case.expected_symbol:
            continue
        return True
    return False


def run_case(case: Case, engine: GateEngine) -> dict:
    started = perf_counter()
    work_root = Path(tempfile.mkdtemp(prefix="tg-eval-"))
    try:
        repo, base, head = _make_repo(work_root, case)
        items = split_requirements(case.requirement_md)
        result = engine.run(repo, base, head, items, case.claimed_keys)
    finally:
        shutil.rmtree(work_root, ignore_errors=True)
    elapsed_ms = round((perf_counter() - started) * 1000)
    findings = [
        {
            "level": finding.level, "verdict": finding.verdict, "kind": finding.kind,
            "requirement_key": finding.requirement_key, "symbol": finding.symbol,
            "file": finding.file, "line_start": finding.line_start,
        }
        for finding in result.findings
    ]
    blocked = result.decision == "blocked"
    matched = bool(blocked and case.defect and matches_expected(case, findings))
    return {
        "id": case.id,
        "defect": case.defect,
        "defect_class": case.defect_class,
        "expected_kind": case.expected_kind,
        "expected_symbol": case.expected_symbol,
        "expected_file": case.expected_file,
        "decision": result.decision,
        "blocked": blocked,
        "matched": matched,
        "duration_ms": result.summary.get("duration_ms", elapsed_ms),
        "tokens": result.usage.input_tokens + result.usage.output_tokens,
        "cost_usd": result.usage.cost_usd,
        "findings": findings,
        "probes": [
            {
                "filename": outcome.spec.filename, "base_exit": outcome.base_exit,
                "head_exit": outcome.head_exit, "verdict": outcome.verdict,
            }
            for outcome in result.probes
        ],
        "matrix": [
            {"key": row["key"], "status": row["status"], "probe_verdict": row.get("probe_verdict")}
            for row in result.matrix
        ],
    }


def _p95(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, math.ceil(0.95 * len(ordered)) - 1)
    return float(ordered[index])


def compute_metrics(records: list[dict]) -> dict:
    defects = [record for record in records if record["defect"]]
    clean = [record for record in records if not record["defect"]]
    matched = [record for record in defects if record["matched"]]
    blocked_defects = [record for record in defects if record["blocked"]]
    false_blocked = [record for record in clean if record["blocked"]]
    probes = [probe for record in records for probe in record["probes"]]
    valid_probes = [probe for probe in probes if probe["verdict"] != "probe_error"]
    durations = [record["duration_ms"] for record in records]
    tokens = sum(record["tokens"] for record in records)
    cost = sum(record["cost_usd"] for record in records)

    recall = len(matched) / len(defects) if defects else 0.0
    evidence_accuracy = len(matched) / len(blocked_defects) if blocked_defects else 0.0
    false_positive_per_pr = len(false_blocked) / len(clean) if clean else 0.0
    probe_validity = len(valid_probes) / len(probes) if probes else 1.0

    by_class: dict[str, dict] = {}
    for record in records:
        bucket = by_class.setdefault(
            record["defect_class"],
            {"total": 0, "blocked": 0, "matched": 0, "false_blocked": 0},
        )
        bucket["total"] += 1
        if record["blocked"]:
            bucket["blocked"] += 1
        if record["matched"]:
            bucket["matched"] += 1
        if not record["defect"] and record["blocked"]:
            bucket["false_blocked"] += 1

    return {
        "cases": len(records),
        "defect_cases": len(defects),
        "clean_controls": len(clean),
        "blocked_defects": len(blocked_defects),
        "matched_defects": len(matched),
        "false_blocked_clean": len(false_blocked),
        "recall": round(recall, 4),
        "evidence_accuracy": round(evidence_accuracy, 4),
        "false_positive_per_pr": round(false_positive_per_pr, 4),
        "probe_validity": round(probe_validity, 4),
        "probes_total": len(probes),
        "tokens_total": tokens,
        "cost_usd": round(cost, 6),
        "latency_p95_ms": _p95(durations),
        "latency_mean_ms": round(sum(durations) / len(durations), 1) if durations else 0.0,
        "by_class": by_class,
    }


def evaluate(limit: int = 0, engine: GateEngine | None = None) -> dict:
    cases = build_cases()
    if limit and limit > 0:
        cases = cases[:limit]
    engine = engine or GateEngine(SubprocessSandbox(), ScriptedModel(), timeout=120)
    started = perf_counter()
    records = [run_case(case, engine) for case in cases]
    metrics = compute_metrics(records)
    thresholds_met = (
        metrics["recall"] >= THRESHOLDS["recall_min"]
        and metrics["false_positive_per_pr"] <= THRESHOLDS["false_positive_per_pr_max"]
        and metrics["evidence_accuracy"] >= THRESHOLDS["evidence_accuracy_min"]
        and metrics["probe_validity"] >= THRESHOLDS["probe_validity_min"]
    )
    failures = [
        {
            "id": record["id"],
            "expected_kind": record["expected_kind"],
            "decision": record["decision"],
            "findings": [
                {"level": finding["level"], "verdict": finding["verdict"], "kind": finding["kind"]}
                for finding in record["findings"]
            ],
        }
        for record in records
        if (record["defect"] and not record["matched"]) or (not record["defect"] and record["blocked"])
    ]
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "model": "scripted",
        "elapsed_seconds": round(perf_counter() - started, 1),
        "thresholds": THRESHOLDS,
        "metrics": metrics,
        "thresholds_met": thresholds_met,
        "failures": failures,
        "results": records,
    }


def print_report(report: dict) -> None:
    metrics = report["metrics"]
    thresholds = report["thresholds"]
    print(f"TraceGate 合成评测: {metrics['cases']} 个用例 "
          f"({metrics['defect_cases']} 缺陷 + {metrics['clean_controls']} 净对照), "
          f"用时 {report['elapsed_seconds']}s, 模型 {report['model']}")
    checks = [
        ("召回率", metrics["recall"], f">= {thresholds['recall_min']:.0%}",
         metrics["recall"] >= thresholds["recall_min"]),
        ("误报率/PR", metrics["false_positive_per_pr"], f"<= {thresholds['false_positive_per_pr_max']}",
         metrics["false_positive_per_pr"] <= thresholds["false_positive_per_pr_max"]),
        ("证据正确率", metrics["evidence_accuracy"], f">= {thresholds['evidence_accuracy_min']:.0%}",
         metrics["evidence_accuracy"] >= thresholds["evidence_accuracy_min"]),
        ("探针有效率", metrics["probe_validity"], f">= {thresholds['probe_validity_min']:.0%}",
         metrics["probe_validity"] >= thresholds["probe_validity_min"]),
    ]
    for name, value, target, ok in checks:
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}: {value:.2%} (目标 {target})")
    print(f"  tokens={metrics['tokens_total']}  cost=${metrics['cost_usd']:.4f}  "
          f"latency p95={metrics['latency_p95_ms']}ms  mean={metrics['latency_mean_ms']}ms")
    print("\n分类表现:")
    for name, bucket in metrics["by_class"].items():
        if name.startswith("clean"):
            print(f"  {name}: {bucket['total']} 例, 误报 {bucket['false_blocked']}")
        else:
            print(f"  {name}: 检出 {bucket['matched']}/{bucket['total']} "
                  f"(阻断 {bucket['blocked']})")
    if report["failures"]:
        print("\n未达预期用例:")
        for failure in report["failures"]:
            print(f"  {failure['id']}: decision={failure['decision']} "
                  f"expected={failure['expected_kind']} findings={failure['findings']}")
    print(f"\n结论: {'全部阈值达标' if report['thresholds_met'] else '存在未达标阈值'}")


def main(options) -> int:
    report = evaluate(limit=getattr(options, "limit", 0) or 0)
    print_report(report)
    output = getattr(options, "output", None)
    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n报告已写入 {output}")
    return 0 if report["thresholds_met"] else 1


if __name__ == "__main__":
    raise SystemExit(main(type("Options", (), {"limit": 0, "output": None})()))
