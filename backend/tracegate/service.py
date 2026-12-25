"""Run orchestration shared by the API, the worker and the CLI."""
from __future__ import annotations

import hashlib
import re
import subprocess
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import Settings
from .db import (
    AuditLog,
    Finding,
    GateRun,
    ModelUsage,
    ProbeRow,
    PullRequest,
    Repo,
    RequirementDoc,
    RequirementItemRow,
    utcnow,
)
from .engine.llm import make_model
from .engine.pipeline import GateEngine
from .engine.requirements import RequirementItem, split_requirements
from .engine.sandbox import make_sandbox
from .github import post_gate_comment

CLAIM = re.compile(r"(?:交付条目|closes?|refs?|requirements?)\s*[:：]?\s*([^\n]+)", re.I)
KEY = re.compile(r"\bR\d+(?:-\d+)?\b")


def claimed_keys_from_body(body: str | None) -> list[str]:
    keys: list[str] = []
    for match in CLAIM.finditer(body or ""):
        for key in KEY.findall(match.group(1)):
            if key not in keys:
                keys.append(key)
    return keys


def audit(session: Session, org_id: int | None, user_id: int | None, action: str,
          target: str = "", detail: dict | None = None) -> None:
    session.add(AuditLog(org_id=org_id, user_id=user_id, action=action, target=target, detail=detail or {}))


def git_commit_exists(repo_path: Path, sha: str) -> bool:
    if not sha or len(sha) > 64 or sha.startswith("-"):
        return False
    proc = subprocess.run(
        ["git", "-C", str(repo_path), "cat-file", "-e", f"{sha}^{{commit}}"],
        stdin=subprocess.DEVNULL, capture_output=True, check=False, timeout=30,
    )
    return proc.returncode == 0


def recent_commits(repo_path: Path, limit: int = 20) -> list[dict]:
    limit = max(1, min(int(limit), 100))
    proc = subprocess.run(
        ["git", "-C", str(repo_path), "log", f"-n{limit}", "--format=%H%x1f%s%x1f%cI"],
        stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
        errors="replace", check=False, timeout=30,
    )
    if proc.returncode != 0:
        return []
    commits: list[dict] = []
    for line in proc.stdout.splitlines():
        parts = line.split("\x1f")
        if len(parts) != 3:
            continue
        sha, subject, date = parts
        commits.append({"sha": sha, "short": sha[:7], "subject": subject, "date": date})
    return commits


def resolve_repo_path(path: str) -> Path:
    candidate = Path(path).expanduser().resolve(strict=True)
    proc = subprocess.run(
        ["git", "-C", str(candidate), "rev-parse", "--show-toplevel"],
        stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
        errors="replace", check=False, timeout=30,
    )
    if proc.returncode != 0:
        raise ValueError("该路径不是 Git 仓库。")
    return Path(proc.stdout.strip()).resolve()


def persist_document(session: Session, repo_id: int, title: str, content: str) -> RequirementDoc:
    items = split_requirements(content)
    if not items:
        raise ValueError("需求文档中没有可识别的条目，请按文档格式编写（## R1 标题 + - 验收标准: ...）。")
    doc = RequirementDoc(
        repo_id=repo_id,
        title=title.strip()[:200] or "未命名需求",
        source=content,
        sha=hashlib.sha256(content.encode("utf-8")).hexdigest(),
    )
    session.add(doc)
    session.flush()
    for seq, item in enumerate(items, start=1):
        session.add(
            RequirementItemRow(
                doc_id=doc.id,
                item_key=item.key,
                seq=seq,
                title=item.title,
                acceptance=list(item.acceptance),
                text=item.text,
            )
        )
    session.commit()
    return doc


def load_items(session: Session, doc_id: int) -> list[RequirementItem]:
    rows = session.scalars(
        select(RequirementItemRow)
        .where(RequirementItemRow.doc_id == doc_id)
        .order_by(RequirementItemRow.seq)
    ).all()
    return [
        RequirementItem(
            key=row.item_key,
            title=row.title,
            acceptance=tuple(row.acceptance or []),
            text=row.text or "",
        )
        for row in rows
    ]


def latest_document_id(session: Session, repo_id: int) -> int | None:
    doc = session.scalars(
        select(RequirementDoc).where(RequirementDoc.repo_id == repo_id).order_by(RequirementDoc.id.desc()).limit(1)
    ).first()
    return doc.id if doc else None


def execute_run(session: Session, run: GateRun, settings: Settings) -> GateRun:
    repo = session.get(Repo, run.repo_id)
    if repo is None:
        run.status = "failed"
        run.error = "仓库不存在"
        run.finished_at = utcnow()
        run.locked_by = None
        session.commit()
        return run
    pr = session.get(PullRequest, run.pr_id) if run.pr_id else None
    if run.requirement_doc_id is None:
        run.requirement_doc_id = latest_document_id(session, repo.id)
    items = load_items(session, run.requirement_doc_id) if run.requirement_doc_id else []
    claimed = run.claimed_keys if run.claimed_keys is not None else (
        claimed_keys_from_body(pr.body) if pr else None
    )

    model = make_model(settings)
    sandbox = make_sandbox(settings)
    engine = GateEngine(sandbox, model, timeout=settings.sandbox_timeout)
    try:
        result = engine.run(Path(repo.clone_path), run.base_sha, run.head_sha, items, claimed)
    except Exception as exc:  # noqa: BLE001 - run failures are recorded on the row
        run.status = "failed"
        run.error = f"{type(exc).__name__}: {exc}"
        run.finished_at = utcnow()
        run.locked_by = None
        session.commit()
        return run

    run.status = "completed"
    run.decision = result.decision
    run.model = result.model or (settings.model_name or "scripted")
    run.tokens = result.usage.input_tokens + result.usage.output_tokens
    run.cost_usd = result.usage.cost_usd
    run.summary = result.summary
    run.matrix = result.matrix
    run.finished_at = utcnow()
    run.locked_by = None

    finding_rows: list[Finding] = []
    for draft in result.findings:
        row = Finding(
            run_id=run.id,
            level=draft.level,
            verdict=draft.verdict,
            kind=draft.kind,
            title=draft.title,
            detail=draft.detail,
            requirement_key=draft.requirement_key,
            file=draft.file,
            line_start=draft.line_start,
            line_end=draft.line_end,
            symbol=draft.symbol,
            evidence=draft.evidence,
        )
        session.add(row)
        finding_rows.append(row)
    session.flush()
    by_probe = {}
    for row in finding_rows:
        probe_name = (row.evidence or {}).get("probe")
        if probe_name:
            by_probe[probe_name] = row.id
    for outcome in result.probes:
        session.add(
            ProbeRow(
                run_id=run.id,
                finding_id=by_probe.get(outcome.spec.filename),
                filename=outcome.spec.filename,
                content=outcome.spec.content,
                base_exit=outcome.base_exit,
                head_exit=outcome.head_exit,
                verdict=outcome.verdict,
            )
        )
    session.add(
        ModelUsage(
            run_id=run.id,
            provider=result.usage.provider,
            model=result.usage.model,
            input_tokens=result.usage.input_tokens,
            output_tokens=result.usage.output_tokens,
            cost_usd=result.usage.cost_usd,
        )
    )
    session.commit()

    if pr is not None and pr.number:
        finding_dicts = [
            {
                "level": row.level, "verdict": row.verdict, "kind": row.kind,
                "title": row.title, "file": row.file, "line_start": row.line_start,
            }
            for row in finding_rows
        ]
        post_gate_comment(
            settings, repo.full_name, pr.number, pr.installation_id,
            result.decision, result.matrix, finding_dicts, run.summary,
        )
    return run
