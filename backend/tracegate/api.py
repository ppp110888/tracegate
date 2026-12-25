"""FastAPI application: auth, repos, requirement docs, gate runs and GitHub webhooks."""
from __future__ import annotations

import json
import re
import secrets
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from . import __version__
from .auth import sign_token, verify_token
from .config import Settings
from .db import (
    Finding,
    GateRun,
    Membership,
    Org,
    ProbeRow,
    PullRequest,
    Repo,
    RequirementDoc,
    RequirementItemRow,
    User,
    init_db,
    make_engine,
    make_sessionmaker,
    utcnow,
)
from .github import installation_id_from_payload, verify_signature
from .service import (
    audit,
    claimed_keys_from_body,
    execute_run,
    git_commit_exists,
    latest_document_id,
    persist_document,
    recent_commits,
    resolve_repo_path,
)

COOKIE = "tg_session"
OAUTH_COOKIE = "tg_oauth_state"
LOGIN_PATTERN = r"^[A-Za-z0-9_.\-]{2,40}$"
MAX_DOCUMENT_BYTES = 200_000
COOKIE_MAX_AGE = 7 * 24 * 3600


@dataclass
class Context:
    user: User
    org_id: int
    role: str


class DevLoginPayload(BaseModel):
    login: str


class RepoPayload(BaseModel):
    full_name: str
    clone_path: str
    default_branch: str = "main"


class RequirementPayload(BaseModel):
    title: str = ""
    content: str


class GateRunPayload(BaseModel):
    base_sha: str
    head_sha: str
    requirement_doc_id: int | None = None
    claimed_keys: list[str] | None = None
    pr_number: int | None = None
    title: str = ""
    body: str = ""
    author: str = ""


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    engine = make_engine(settings.database_url)
    init_db(engine)
    session_factory = make_sessionmaker(engine)

    app = FastAPI(
        title="TraceGate", version=__version__,
        docs_url="/api/docs", openapi_url="/api/openapi.json",
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = session_factory

    def get_session():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    def current_user(request: Request, session: Session = Depends(get_session)) -> Context:
        payload = verify_token(settings.session_secret, request.cookies.get(COOKIE, ""))
        if not payload:
            raise HTTPException(status_code=401, detail="未登录")
        user = session.get(User, int(payload.get("uid", 0)))
        membership = (
            session.scalar(
                select(Membership).where(
                    Membership.org_id == int(payload.get("org", 0)),
                    Membership.user_id == user.id if user else -1,
                )
            )
            if user
            else None
        )
        if user is None or membership is None:
            raise HTTPException(status_code=401, detail="会话无效")
        return Context(user=user, org_id=membership.org_id, role=membership.role)

    def set_session(response: Response, user: User, org_id: int) -> None:
        token = sign_token(settings.session_secret, {"uid": user.id, "org": org_id})
        response.set_cookie(
            COOKIE, token, httponly=True, samesite="lax",
            secure=settings.public_url.startswith("https"),
            max_age=COOKIE_MAX_AGE, path="/",
        )

    def ensure_org(session: Session, user: User) -> tuple[Org, Membership]:
        membership = session.scalar(
            select(Membership).where(Membership.user_id == user.id).order_by(Membership.id)
        )
        if membership is not None:
            org = session.get(Org, membership.org_id)
            return org, membership
        org = Org(name=f"org-{user.login}")
        session.add(org)
        session.flush()
        membership = Membership(org_id=org.id, user_id=user.id, role="owner")
        session.add(membership)
        session.commit()
        return org, membership

    def get_repo(session: Session, ctx: Context, repo_id: int) -> Repo:
        repo = session.get(Repo, repo_id)
        if repo is None or repo.org_id != ctx.org_id:
            raise HTTPException(status_code=404, detail="仓库不存在")
        return repo

    def document_detail(session: Session, doc: RequirementDoc) -> dict:
        rows = session.scalars(
            select(RequirementItemRow).where(RequirementItemRow.doc_id == doc.id).order_by(RequirementItemRow.seq)
        ).all()
        return {
            "id": doc.id,
            "repo_id": doc.repo_id,
            "title": doc.title,
            "sha": doc.sha,
            "created_at": doc.created_at.isoformat() if doc.created_at else None,
            "items": [
                {"key": row.item_key, "title": row.title, "acceptance": row.acceptance or [], "text": row.text}
                for row in rows
            ],
        }

    def finding_dict(row: Finding) -> dict:
        return {
            "id": row.id, "level": row.level, "verdict": row.verdict, "kind": row.kind,
            "title": row.title, "detail": row.detail, "requirement_key": row.requirement_key,
            "file": row.file, "line_start": row.line_start, "line_end": row.line_end,
            "symbol": row.symbol, "evidence": row.evidence or {},
        }

    def probe_dict(row: ProbeRow) -> dict:
        return {
            "id": row.id, "finding_id": row.finding_id, "filename": row.filename,
            "content": row.content, "base_exit": row.base_exit, "head_exit": row.head_exit,
            "verdict": row.verdict,
        }

    def serialize_run(session: Session, run: GateRun, detail: bool = False) -> dict:
        pr = session.get(PullRequest, run.pr_id) if run.pr_id else None
        payload = {
            "id": run.id, "repo_id": run.repo_id, "pr_id": run.pr_id,
            "status": run.status, "decision": run.decision, "error": run.error,
            "summary": run.summary or {}, "model": run.model, "tokens": run.tokens,
            "cost_usd": run.cost_usd, "base_sha": run.base_sha, "head_sha": run.head_sha,
            "requirement_doc_id": run.requirement_doc_id,
            "created_at": run.created_at.isoformat() if run.created_at else None,
            "started_at": run.started_at.isoformat() if run.started_at else None,
            "finished_at": run.finished_at.isoformat() if run.finished_at else None,
            "pr": {
                "number": pr.number, "title": pr.title, "author": pr.author, "body": pr.body,
            } if pr else None,
        }
        if detail:
            findings = session.scalars(
                select(Finding).where(Finding.run_id == run.id).order_by(Finding.id)
            ).all()
            probes = session.scalars(
                select(ProbeRow).where(ProbeRow.run_id == run.id).order_by(ProbeRow.id)
            ).all()
            payload["matrix"] = run.matrix or []
            payload["findings"] = [finding_dict(row) for row in findings]
            payload["probes"] = [probe_dict(row) for row in probes]
        return payload

    # --- auth -----------------------------------------------------------------

    @app.post("/api/auth/dev")
    def dev_login(payload: DevLoginPayload, response: Response, session: Session = Depends(get_session)):
        if not settings.dev_auth:
            raise HTTPException(status_code=403, detail="本地登录未启用")
        login = payload.login.strip()
        if not re.fullmatch(LOGIN_PATTERN, login):
            raise HTTPException(status_code=400, detail="用户名需为 2-40 位字母、数字、下划线或连字符")
        user = session.scalar(select(User).where(User.login == login))
        if user is None:
            user = User(login=login, name=login)
            session.add(user)
            session.commit()
        org, membership = ensure_org(session, user)
        set_session(response, user, org.id)
        audit(session, org.id, user.id, "auth.dev_login", user.login)
        session.commit()
        return {
            "user": {"id": user.id, "login": user.login},
            "org": {"id": org.id, "name": org.name},
            "role": membership.role,
        }

    @app.get("/api/auth/github")
    def github_login():
        if not (settings.github_client_id and settings.github_client_secret):
            raise HTTPException(status_code=503, detail="未配置 GitHub OAuth")
        state = secrets.token_urlsafe(16)
        callback = f"{settings.public_url.rstrip('/')}/api/auth/github/callback"
        url = (
            "https://github.com/login/oauth/authorize"
            f"?client_id={quote(settings.github_client_id)}"
            f"&redirect_uri={quote(callback, safe='')}&scope=read:user&state={state}"
        )
        response = RedirectResponse(url)
        response.set_cookie(OAUTH_COOKIE, state, httponly=True, samesite="lax", max_age=600, path="/")
        return response

    @app.get("/api/auth/github/callback")
    def github_callback(request: Request, code: str, state: str, session: Session = Depends(get_session)):
        import httpx

        expected_state = request.cookies.get(OAUTH_COOKIE, "")
        if not expected_state or not secrets.compare_digest(expected_state, state):
            raise HTTPException(status_code=400, detail="OAuth state 校验失败")
        if not (settings.github_client_id and settings.github_client_secret):
            raise HTTPException(status_code=503, detail="未配置 GitHub OAuth")
        token_response = httpx.post(
            "https://github.com/login/oauth/access_token",
            headers={"Accept": "application/json"},
            data={
                "client_id": settings.github_client_id,
                "client_secret": settings.github_client_secret,
                "code": code,
            },
            timeout=15,
        )
        token_response.raise_for_status()
        access_token = token_response.json().get("access_token")
        if not access_token:
            raise HTTPException(status_code=400, detail="GitHub 授权失败")
        user_response = httpx.get(
            "https://api.github.com/user",
            headers={"Authorization": f"Bearer {access_token}", "Accept": "application/vnd.github+json"},
            timeout=15,
        )
        user_response.raise_for_status()
        profile = user_response.json()
        login = str(profile.get("login") or "")
        if not re.fullmatch(LOGIN_PATTERN, login):
            raise HTTPException(status_code=400, detail="无法识别的 GitHub 账号")
        user = session.scalar(select(User).where(User.login == login))
        if user is None:
            user = User(login=login, name=str(profile.get("name") or login), github_id=profile.get("id"))
            session.add(user)
            session.commit()
        org, _membership = ensure_org(session, user)
        response = RedirectResponse("/")
        set_session(response, user, org.id)
        audit(session, org.id, user.id, "auth.github_login", user.login)
        session.commit()
        return response

    @app.get("/api/auth/me")
    def auth_me(ctx: Context = Depends(current_user), session: Session = Depends(get_session)):
        org = session.get(Org, ctx.org_id)
        return {
            "user": {"id": ctx.user.id, "login": ctx.user.login, "name": ctx.user.name},
            "org": {"id": org.id, "name": org.name},
            "role": ctx.role,
        }

    @app.post("/api/auth/logout")
    def logout(response: Response):
        response.delete_cookie(COOKIE, path="/")
        return {"ok": True}

    # --- repos and requirement documents ----------------------------------------

    @app.get("/api/repos")
    def list_repos(ctx: Context = Depends(current_user), session: Session = Depends(get_session)):
        repos = session.scalars(
            select(Repo).where(Repo.org_id == ctx.org_id).order_by(Repo.id)
        ).all()
        result = []
        for repo in repos:
            runs = session.scalars(
                select(GateRun).where(GateRun.repo_id == repo.id).order_by(GateRun.id.desc()).limit(5)
            ).all()
            docs = session.scalar(
                select(func.count()).select_from(RequirementDoc).where(RequirementDoc.repo_id == repo.id)
            )
            result.append({
                "id": repo.id, "full_name": repo.full_name, "clone_path": repo.clone_path,
                "default_branch": repo.default_branch, "document_count": docs or 0,
                "latest_runs": [
                    {
                        "id": run.id, "status": run.status, "decision": run.decision,
                        "created_at": run.created_at.isoformat() if run.created_at else None,
                    }
                    for run in runs
                ],
            })
        return {"repos": result}

    @app.post("/api/repos", status_code=201)
    def create_repo(payload: RepoPayload, ctx: Context = Depends(current_user),
                    session: Session = Depends(get_session)):
        try:
            path = resolve_repo_path(payload.clone_path)
        except (OSError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        name = payload.full_name.strip() or path.name
        if not name or len(name) > 200:
            raise HTTPException(status_code=400, detail="仓库名无效")
        repo = Repo(
            org_id=ctx.org_id,
            full_name=name,
            clone_path=str(path),
            default_branch=(payload.default_branch or "main")[:120],
        )
        session.add(repo)
        session.flush()
        audit(session, ctx.org_id, ctx.user.id, "repo.create", name)
        session.commit()
        return {"id": repo.id, "full_name": repo.full_name, "clone_path": repo.clone_path}

    @app.get("/api/repos/{repo_id}")
    def get_repo_detail(repo_id: int, ctx: Context = Depends(current_user),
                        session: Session = Depends(get_session)):
        repo = get_repo(session, ctx, repo_id)
        docs = session.scalars(
            select(RequirementDoc).where(RequirementDoc.repo_id == repo.id).order_by(RequirementDoc.id.desc())
        ).all()
        return {
            "id": repo.id, "full_name": repo.full_name, "clone_path": repo.clone_path,
            "default_branch": repo.default_branch,
            "documents": [document_detail(session, doc) for doc in docs],
        }

    @app.get("/api/repos/{repo_id}/commits")
    def list_repo_commits(repo_id: int, limit: int = 20, ctx: Context = Depends(current_user),
                          session: Session = Depends(get_session)):
        repo = get_repo(session, ctx, repo_id)
        return {"commits": recent_commits(Path(repo.clone_path), limit=limit)}

    @app.post("/api/repos/{repo_id}/requirements", status_code=201)
    def upload_requirements(repo_id: int, payload: RequirementPayload,
                            ctx: Context = Depends(current_user),
                            session: Session = Depends(get_session)):
        repo = get_repo(session, ctx, repo_id)
        if len(payload.content.encode("utf-8")) > MAX_DOCUMENT_BYTES:
            raise HTTPException(status_code=400, detail="需求文档过大（上限 200 KB）")
        try:
            doc = persist_document(session, repo.id, payload.title, payload.content)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        audit(session, ctx.org_id, ctx.user.id, "requirements.upload", f"repo:{repo.id} doc:{doc.id}")
        session.commit()
        return document_detail(session, doc)

    @app.get("/api/repos/{repo_id}/requirements")
    def list_requirements(repo_id: int, ctx: Context = Depends(current_user),
                          session: Session = Depends(get_session)):
        repo = get_repo(session, ctx, repo_id)
        docs = session.scalars(
            select(RequirementDoc).where(RequirementDoc.repo_id == repo.id).order_by(RequirementDoc.id.desc())
        ).all()
        return {"documents": [document_detail(session, doc) for doc in docs]}

    # --- gate runs --------------------------------------------------------------

    @app.post("/api/repos/{repo_id}/gate-runs", status_code=202)
    def create_gate_run(repo_id: int, payload: GateRunPayload,
                        ctx: Context = Depends(current_user),
                        session: Session = Depends(get_session)):
        repo = get_repo(session, ctx, repo_id)
        repo_path = Path(repo.clone_path)
        if not git_commit_exists(repo_path, payload.base_sha) or not git_commit_exists(repo_path, payload.head_sha):
            raise HTTPException(status_code=400, detail="提交不存在，请检查 base/head SHA。")
        doc_id = payload.requirement_doc_id
        if doc_id is not None:
            doc = session.get(RequirementDoc, doc_id)
            if doc is None or doc.repo_id != repo.id:
                raise HTTPException(status_code=400, detail="需求文档不属于该仓库。")
        else:
            doc_id = latest_document_id(session, repo.id)
        pr = None
        if payload.title or payload.body or payload.pr_number is not None:
            pr = PullRequest(
                repo_id=repo.id, number=payload.pr_number,
                title=payload.title[:300], body=payload.body[:20000],
                author=payload.author[:80], base_sha=payload.base_sha, head_sha=payload.head_sha,
            )
            session.add(pr)
            session.flush()
        claimed = payload.claimed_keys
        if claimed is None and pr is not None:
            parsed = claimed_keys_from_body(pr.body)
            claimed = parsed or None
        run = GateRun(
            repo_id=repo.id, pr_id=pr.id if pr else None, requirement_doc_id=doc_id,
            base_sha=payload.base_sha, head_sha=payload.head_sha,
            claimed_keys=claimed, status="queued",
        )
        session.add(run)
        session.flush()
        audit(session, ctx.org_id, ctx.user.id, "gate.enqueue", f"run:{run.id}")
        session.commit()
        return {"id": run.id, "status": run.status, "requirement_doc_id": run.requirement_doc_id}

    @app.get("/api/gate-runs")
    def list_gate_runs(repo_id: int | None = None, ctx: Context = Depends(current_user),
                       session: Session = Depends(get_session)):
        statement = (
            select(GateRun).join(Repo, GateRun.repo_id == Repo.id)
            .where(Repo.org_id == ctx.org_id)
        )
        if repo_id is not None:
            statement = statement.where(GateRun.repo_id == repo_id)
        rows = session.scalars(statement.order_by(GateRun.id.desc()).limit(50)).all()
        return {"runs": [serialize_run(session, run) for run in rows]}

    @app.get("/api/gate-runs/{run_id}")
    def get_gate_run(run_id: int, ctx: Context = Depends(current_user),
                     session: Session = Depends(get_session)):
        run = session.get(GateRun, run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="任务不存在")
        repo = session.get(Repo, run.repo_id)
        if repo is None or repo.org_id != ctx.org_id:
            raise HTTPException(status_code=404, detail="任务不存在")
        return serialize_run(session, run, detail=True)

    @app.post("/api/gate-runs/{run_id}/run")
    def execute_gate_run(run_id: int, ctx: Context = Depends(current_user),
                         session: Session = Depends(get_session)):
        run = session.get(GateRun, run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="任务不存在")
        repo = session.get(Repo, run.repo_id)
        if repo is None or repo.org_id != ctx.org_id:
            raise HTTPException(status_code=404, detail="任务不存在")
        if run.status != "queued":
            raise HTTPException(status_code=409, detail="任务已开始或已完成")
        run.status = "running"
        run.started_at = utcnow()
        session.commit()
        run = execute_run(session, run, settings)
        audit(session, ctx.org_id, ctx.user.id, "gate.execute", f"run:{run.id}")
        session.commit()
        return serialize_run(session, run, detail=True)

    # --- webhooks, health, config -------------------------------------------------

    @app.post("/api/webhooks/github", status_code=202)
    async def github_webhook(
        request: Request,
        session: Session = Depends(get_session),
        x_hub_signature_256: str = Header(default=""),
        x_github_event: str = Header(default=""),
    ):
        body = await request.body()
        if not verify_signature(settings.github_webhook_secret, body, x_hub_signature_256):
            raise HTTPException(status_code=401, detail="invalid signature")
        if x_github_event != "pull_request":
            return {"ignored": True}
        try:
            payload = json.loads(body)
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail="invalid payload") from exc
        if payload.get("action") not in {"opened", "synchronize", "reopened"}:
            return {"ignored": True}
        full_name = (payload.get("repository") or {}).get("full_name", "")
        repo = session.scalar(select(Repo).where(Repo.full_name == full_name).order_by(Repo.id))
        if repo is None:
            audit(session, None, None, "webhook.repo_unknown", full_name)
            session.commit()
            return {"ignored": True, "reason": "repository not registered"}
        pr_payload = payload.get("pull_request") or {}
        number = pr_payload.get("number")
        base_sha = ((pr_payload.get("base") or {}).get("sha")) or ""
        head_sha = ((pr_payload.get("head") or {}).get("sha")) or ""
        if not (isinstance(number, int) and base_sha and head_sha):
            raise HTTPException(status_code=400, detail="unsupported payload")
        pr = PullRequest(
            repo_id=repo.id, number=number,
            installation_id=installation_id_from_payload(payload),
            title=(pr_payload.get("title") or "")[:300],
            body=(pr_payload.get("body") or "")[:20000],
            author=((pr_payload.get("user") or {}).get("login") or "")[:80],
            base_sha=base_sha, head_sha=head_sha,
        )
        session.add(pr)
        session.flush()
        run = GateRun(
            repo_id=repo.id, pr_id=pr.id,
            requirement_doc_id=latest_document_id(session, repo.id),
            base_sha=base_sha, head_sha=head_sha, status="queued",
        )
        session.add(run)
        audit(session, repo.org_id, None, "webhook.pull_request", f"{full_name}#{number}")
        session.commit()
        return {"queued": run.id}

    @app.get("/api/health")
    def health(session: Session = Depends(get_session)):
        try:
            session.execute(text("SELECT 1"))
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=503, detail="database unavailable") from exc
        return {
            "status": "ok", "db": "ok", "sandbox": settings.sandbox,
            "model_provider": settings.model_provider,
        }

    @app.get("/api/config")
    def config(ctx: Context = Depends(current_user)):
        return {
            "version": __version__,
            "model_provider": settings.model_provider,
            "model_name": settings.model_name or "scripted",
            "sandbox": settings.sandbox,
            "github_configured": settings.github_configured,
            "dev_auth": settings.dev_auth,
        }

    return app
