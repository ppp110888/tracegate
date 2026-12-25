from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path

import pytest
from conftest import commit, git, init_repo
from fastapi.testclient import TestClient

from tracegate.api import create_app
from tracegate.config import Settings
from tracegate.db import AuditLog, GateRun, PullRequest
from tracegate.worker import process_one

REQUIREMENT_DOC = """# 导出台账需求

## R1 导出时手机号脱敏
- 验收标准: mask_phone("13812345678") == "138****5678"

## R2 导出行为保持不变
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

BROKEN_HEAD = {
    "shop/export.py": (
        "def mask_phone(value):\n    return value\n\n\n"
        "def export_rows(rows):\n    return list(rows)\n"
    ),
    "tests/test_export.py": BASE_FILES["tests/test_export.py"],
}

GOOD_HEAD = {
    "shop/export.py": (
        "def mask_phone(value):\n"
        "    return value[:3] + '****' + value[-4:]\n\n\n"
        "def export_rows(rows):\n"
        "    return list(rows)\n"
    ),
    "tests/test_export.py": BASE_FILES["tests/test_export.py"],
}

WEBHOOK_SECRET = "webhook-test-secret"


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        database_url=f"sqlite:///{tmp_path / 'tg.db'}",
        dev_auth=True,
        session_secret="test-session-secret",
        sandbox="subprocess",
        model_provider="scripted",
        public_url="http://testserver",
        github_webhook_secret=WEBHOOK_SECRET,
        sandbox_timeout=120,
    )


@pytest.fixture
def app(settings: Settings):
    return create_app(settings)


@pytest.fixture
def client(app) -> TestClient:
    return TestClient(app)


@pytest.fixture
def sample_repo(tmp_path: Path) -> dict:
    repo = init_repo(tmp_path)
    base = commit(repo, BASE_FILES, "base")
    broken = commit(repo, BROKEN_HEAD, "head: broken mask")
    # Create the good head on a branch so the worktree stays on main at "broken".
    git(repo, "checkout", "-q", "-b", "good", base)
    good = commit(repo, GOOD_HEAD, "head: good mask")
    git(repo, "checkout", "-q", "main")
    return {"path": repo, "base": base, "broken": broken, "good": good}


def login(client: TestClient, name: str = "alice") -> dict:
    response = client.post("/api/auth/dev", json={"login": name})
    assert response.status_code == 200, response.text
    return response.json()


def register_repo(client: TestClient, repo_path: Path, full_name: str = "demo/shop") -> int:
    response = client.post(
        "/api/repos",
        json={"full_name": full_name, "clone_path": str(repo_path), "default_branch": "main"},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def upload_doc(client: TestClient, repo_id: int) -> dict:
    response = client.post(
        f"/api/repos/{repo_id}/requirements",
        json={"title": "台账导出", "content": REQUIREMENT_DOC},
    )
    assert response.status_code == 201, response.text
    return response.json()


def sign(body: bytes, secret: str = WEBHOOK_SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def webhook_payload(full_name: str, number: int, base: str, head: str, body: str = "") -> dict:
    return {
        "action": "opened",
        "installation": {"id": 42},
        "repository": {"full_name": full_name},
        "pull_request": {
            "number": number,
            "title": "导出脱敏",
            "body": body,
            "user": {"login": "bob"},
            "base": {"sha": base},
            "head": {"sha": head},
        },
    }


def test_health_and_auth_flow(client: TestClient):
    assert client.get("/api/health").json()["status"] == "ok"
    assert client.get("/api/repos").status_code == 401
    me = login(client)
    assert me["user"]["login"] == "alice"
    assert me["role"] == "owner"
    profile = client.get("/api/auth/me").json()
    assert profile["user"]["login"] == "alice"
    assert client.post("/api/auth/logout").json() == {"ok": True}
    assert client.get("/api/repos").status_code == 401


def test_dev_auth_disabled(tmp_path: Path):
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'off.db'}",
        dev_auth=False,
        session_secret="s",
        public_url="http://testserver",
    )
    client = TestClient(create_app(settings))
    response = client.post("/api/auth/dev", json={"login": "alice"})
    assert response.status_code == 403


def test_bad_login_rejected(client: TestClient):
    assert client.post("/api/auth/dev", json={"login": "a b"}).status_code == 400
    assert client.post("/api/auth/dev", json={"login": "x"}).status_code == 400


def test_gate_run_blocks_broken_implementation(client: TestClient, sample_repo: dict):
    login(client)
    repo_id = register_repo(client, sample_repo["path"])
    doc = upload_doc(client, repo_id)
    assert [item["key"] for item in doc["items"]] == ["R1", "R2"]

    response = client.post(
        f"/api/repos/{repo_id}/gate-runs",
        json={
            "base_sha": sample_repo["base"],
            "head_sha": sample_repo["broken"],
            "requirement_doc_id": doc["id"],
            "claimed_keys": ["R1", "R2"],
            "title": "导出脱敏",
            "body": "交付条目: R1, R2",
            "author": "bob",
        },
    )
    assert response.status_code == 202, response.text
    run_id = response.json()["id"]
    queued = client.get(f"/api/gate-runs/{run_id}").json()
    assert queued["status"] == "queued"

    executed = client.post(f"/api/gate-runs/{run_id}/run")
    assert executed.status_code == 200, executed.text
    detail = executed.json()
    assert detail["status"] == "completed"
    assert detail["decision"] == "blocked"
    kinds = {(f["kind"], f["requirement_key"]) for f in detail["findings"]}
    assert ("requirement_unmet", "R1") in kinds
    assert any(f["level"] == "L1" and f["verdict"] == "block" for f in detail["findings"])
    assert len(detail["probes"]) >= 1
    r1 = next(row for row in detail["matrix"] if row["key"] == "R1")
    assert r1["status"] == "unverified"
    assert r1["probe_verdict"] == "unmet"

    # Running an already completed run is a conflict.
    assert client.post(f"/api/gate-runs/{run_id}/run").status_code == 409


def test_gate_run_passes_good_implementation(client: TestClient, sample_repo: dict):
    login(client)
    repo_id = register_repo(client, sample_repo["path"])
    upload_doc(client, repo_id)
    response = client.post(
        f"/api/repos/{repo_id}/gate-runs",
        json={
            "base_sha": sample_repo["base"],
            "head_sha": sample_repo["good"],
            "title": "导出脱敏",
            "body": "Closes R1\nRefs R2",
        },
    )
    assert response.status_code == 202, response.text
    run_id = response.json()["id"]
    detail = client.post(f"/api/gate-runs/{run_id}/run").json()
    assert detail["decision"] == "passed", detail
    statuses = {row["key"]: row["status"] for row in detail["matrix"]}
    assert statuses == {"R1": "verified", "R2": "implemented"}
    assert not [f for f in detail["findings"] if f["verdict"] == "block"]

    listing = client.get(f"/api/gate-runs?repo_id={repo_id}").json()
    assert listing["runs"][0]["id"] == run_id


def test_list_repo_commits(client: TestClient, sample_repo: dict):
    login(client)
    repo_id = register_repo(client, sample_repo["path"])
    response = client.get(f"/api/repos/{repo_id}/commits")
    assert response.status_code == 200
    shas = [commit["sha"] for commit in response.json()["commits"]]
    assert sample_repo["base"] in shas
    assert sample_repo["broken"] in shas


def test_gate_run_rejects_unknown_commit(client: TestClient, sample_repo: dict):
    login(client)
    repo_id = register_repo(client, sample_repo["path"])
    upload_doc(client, repo_id)
    response = client.post(
        f"/api/repos/{repo_id}/gate-runs",
        json={"base_sha": sample_repo["base"], "head_sha": "0" * 40},
    )
    assert response.status_code == 400


def test_requirement_doc_requires_items(client: TestClient, sample_repo: dict):
    login(client)
    repo_id = register_repo(client, sample_repo["path"])
    response = client.post(
        f"/api/repos/{repo_id}/requirements",
        json={"title": "空文档", "content": "没有任何条目"},
    )
    assert response.status_code == 400


def test_webhook_enqueues_and_worker_executes(client: TestClient, app, settings: Settings, sample_repo: dict):
    login(client)
    repo_id = register_repo(client, sample_repo["path"])
    upload_doc(client, repo_id)

    body = json.dumps(
        webhook_payload("demo/shop", 7, sample_repo["base"], sample_repo["good"], "交付条目: R1, R2")
    ).encode("utf-8")
    response = client.post(
        "/api/webhooks/github",
        content=body,
        headers={
            "X-GitHub-Event": "pull_request",
            "X-Hub-Signature-256": sign(body),
            "Content-Type": "application/json",
        },
    )
    assert response.status_code == 202, response.text
    run_id = response.json()["queued"]

    assert process_one(app.state.session_factory, settings, "worker-test") is True
    assert process_one(app.state.session_factory, settings, "worker-test") is False

    detail = client.get(f"/api/gate-runs/{run_id}").json()
    assert detail["status"] == "completed"
    assert detail["decision"] == "passed"
    assert detail["pr"]["number"] == 7
    assert detail["pr"]["author"] == "bob"

    with app.state.session_factory() as session:
        pr = session.query(PullRequest).filter_by(number=7).one()
        assert pr.installation_id == 42
        actions = [row.action for row in session.query(AuditLog).all()]
        assert "webhook.pull_request" in actions
        run_row = session.get(GateRun, run_id)
        assert run_row.locked_by is None
        assert run_row.finished_at is not None


def test_webhook_rejects_invalid_signature(client: TestClient):
    body = json.dumps({"action": "opened"}).encode("utf-8")
    response = client.post(
        "/api/webhooks/github",
        content=body,
        headers={
            "X-GitHub-Event": "pull_request",
            "X-Hub-Signature-256": sign(body, secret="wrong-secret"),
            "Content-Type": "application/json",
        },
    )
    assert response.status_code == 401


def test_webhook_ignores_unknown_repo_and_other_events(client: TestClient):
    body = json.dumps(webhook_payload("ghost/repo", 1, "a" * 40, "b" * 40)).encode("utf-8")
    headers = {
        "X-GitHub-Event": "pull_request",
        "X-Hub-Signature-256": sign(body),
        "Content-Type": "application/json",
    }
    ignored = client.post("/api/webhooks/github", content=body, headers=headers)
    assert ignored.status_code == 202
    assert ignored.json()["ignored"] is True
    other = client.post(
        "/api/webhooks/github",
        content=body,
        headers={**headers, "X-GitHub-Event": "issues"},
    )
    assert other.json() == {"ignored": True}


def test_cross_tenant_isolation(client: TestClient, sample_repo: dict):
    login(client, "alice")
    repo_id = register_repo(client, sample_repo["path"])
    upload_doc(client, repo_id)
    run = client.post(
        f"/api/repos/{repo_id}/gate-runs",
        json={
            "base_sha": sample_repo["base"],
            "head_sha": sample_repo["good"],
            "claimed_keys": ["R1", "R2"],
        },
    ).json()
    assert client.post("/api/auth/logout").status_code == 200
    login(client, "mallory")
    assert client.get("/api/repos").json()["repos"] == []
    assert client.get(f"/api/repos/{repo_id}").status_code == 404
    assert client.get(f"/api/gate-runs/{run['id']}").status_code == 404
    assert client.post(f"/api/gate-runs/{run['id']}/run").status_code == 404
    assert client.post("/api/repos", json={
        "full_name": "x/y", "clone_path": str(sample_repo["path"]),
    }).status_code == 201
    assert client.get(f"/api/repos/{repo_id}/requirements").status_code == 404


def test_path_validation_rejects_non_git(client: TestClient, tmp_path: Path):
    login(client)
    plain = tmp_path / "plain"
    plain.mkdir()
    response = client.post("/api/repos", json={"full_name": "a/b", "clone_path": str(plain)})
    assert response.status_code == 400


def test_gate_run_rejects_foreign_document(client: TestClient, sample_repo: dict):
    login(client, "alice")
    repo_a = register_repo(client, sample_repo["path"], "demo/a")
    doc = upload_doc(client, repo_a)
    repo_b = register_repo(client, sample_repo["path"], "demo/b")
    response = client.post(
        f"/api/repos/{repo_b}/gate-runs",
        json={
            "base_sha": sample_repo["base"],
            "head_sha": sample_repo["good"],
            "requirement_doc_id": doc["id"],
        },
    )
    assert response.status_code == 400
