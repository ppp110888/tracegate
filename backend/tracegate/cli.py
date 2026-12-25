"""TraceGate command line interface."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .config import Settings
from .engine.llm import make_model
from .engine.pipeline import GateEngine, GateResult
from .engine.requirements import split_requirements
from .engine.sandbox import make_sandbox

STATUS_ICON = {
    "verified": "[OK]",
    "implemented": "[OK]",
    "unverified": "[WARN]",
    "missing": "[FAIL]",
    "unmapped": "[WARN]",
}


def result_to_dict(result: GateResult) -> dict:
    return {
        "decision": result.decision,
        "model": result.model,
        "usage": {
            "provider": result.usage.provider,
            "model": result.usage.model,
            "input_tokens": result.usage.input_tokens,
            "output_tokens": result.usage.output_tokens,
            "cost_usd": result.usage.cost_usd,
        },
        "summary": result.summary,
        "matrix": result.matrix,
        "findings": [
            {
                "level": finding.level,
                "verdict": finding.verdict,
                "kind": finding.kind,
                "title": finding.title,
                "detail": finding.detail,
                "requirement_key": finding.requirement_key,
                "file": finding.file,
                "line_start": finding.line_start,
                "line_end": finding.line_end,
                "symbol": finding.symbol,
                "evidence": finding.evidence,
            }
            for finding in result.findings
        ],
        "probes": [
            {
                "filename": outcome.spec.filename,
                "base_exit": outcome.base_exit,
                "head_exit": outcome.head_exit,
                "verdict": outcome.verdict,
                "content": outcome.spec.content,
                "base_output": outcome.base_tail,
                "head_output": outcome.head_tail,
            }
            for outcome in result.probes
        ],
    }


def print_result(result: GateResult) -> None:
    verb = "BLOCKED" if result.decision == "blocked" else "PASSED"
    print(f"闸门结果: {verb}  (model={result.model}, "
          f"耗时 {result.summary.get('duration_ms', 0)} ms, 成本 ${result.usage.cost_usd:.4f})")
    if result.matrix:
        print("\n需求矩阵:")
        for row in result.matrix:
            icon = STATUS_ICON.get(row["status"], row["status"])
            candidate = row.get("candidate")
            where = ""
            if candidate:
                where = f"  {candidate['path']}:{candidate['lineno']} {candidate['symbol']}"
            print(f"  {icon:7} {row['key']:4} {row['title']}{where}  [{row['status']}]")
    if result.findings:
        print("\n发现:")
        for finding in result.findings:
            location = f" ({finding.file}:{finding.line_start})" if finding.file else ""
            print(f"  {finding.level} {finding.verdict:5} {finding.kind}: {finding.title}{location}")
    if result.probes:
        print("\n探针差分:")
        for outcome in result.probes:
            print(f"  {outcome.spec.filename}: base={outcome.base_exit} head={outcome.head_exit} -> {outcome.verdict}")


def command_gate(options) -> int:
    repo = Path(options.repo).resolve(strict=True)
    content = Path(options.requirements).read_text(encoding="utf-8")
    items = split_requirements(content)
    if not items:
        print("需求文档没有可识别的条目（需要 ## R1 标题 + - 验收标准: ...）", file=sys.stderr)
        return 2
    claimed = [key.strip() for key in options.keys.split(",") if key.strip()] if options.keys else None
    settings = Settings.from_env()
    engine = GateEngine(make_sandbox(settings), make_model(settings), timeout=settings.sandbox_timeout)
    result = engine.run(repo, options.base, options.head, items, claimed)
    if options.json:
        print(json.dumps(result_to_dict(result), ensure_ascii=False, indent=2, default=str))
    else:
        print_result(result)
    return 0 if result.decision == "passed" else 1


def command_serve(options) -> int:
    import uvicorn

    from .api import create_app

    uvicorn.run(create_app(), host=options.host, port=options.port)
    return 0


def command_worker(options) -> int:
    from .worker import main as worker_main

    argv = ["--once"] if options.once else []
    sys.argv = ["tracegate worker", *argv]
    worker_main()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tracegate", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    gate = commands.add_parser("gate", help="Run the gate on a local repository.")
    gate.add_argument("--repo", required=True)
    gate.add_argument("--base", required=True)
    gate.add_argument("--head", required=True)
    gate.add_argument("--requirements", required=True, help="Requirement markdown file.")
    gate.add_argument("--keys", help="Comma separated requirement keys, e.g. R1,R2.")
    gate.add_argument("--json", action="store_true", dest="as_json")

    serve = commands.add_parser("serve", help="Start the HTTP API.")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)

    worker = commands.add_parser("worker", help="Run the queue worker.")
    worker.add_argument("--once", action="store_true")

    evaluation = commands.add_parser("eval", help="Run the synthetic evaluation.")
    evaluation.add_argument("--limit", type=int, default=0)
    evaluation.add_argument("--output", type=Path)

    demo = commands.add_parser("demo", help="Run a self-contained demo repository.")
    demo.add_argument("--workdir", type=Path, default=Path(".tracegate-demo"))
    return parser


def main(argv: list[str] | None = None) -> int:
    options = build_parser().parse_args(argv)
    if options.command == "gate":
        return command_gate(options)
    if options.command == "serve":
        return command_serve(options)
    if options.command == "worker":
        return command_worker(options)
    if options.command == "eval":
        from .evaluate import main as evaluate_main

        return evaluate_main(options)
    if options.command == "demo":
        from .demo import main as demo_main

        return demo_main(options)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
