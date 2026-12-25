"""GitHub App authentication, webhook signature checks and PR comments."""
from __future__ import annotations

import hashlib
import hmac
import time

from .config import Settings

API_ROOT = "https://api.github.com"


def verify_signature(secret: str, body: bytes, header: str) -> bool:
    if not secret or not header or not header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header)


def app_jwt(app_id: str, private_key: str, ttl: int = 540) -> str:
    import jwt

    now = int(time.time())
    return jwt.encode(
        {"iat": now - 60, "exp": now + ttl, "iss": str(app_id)}, private_key, algorithm="RS256"
    )


def installation_id_from_payload(payload: dict) -> int | None:
    installation = payload.get("installation") or {}
    value = installation.get("id")
    return value if isinstance(value, int) else None


class GitHubClient:
    def __init__(self, app_id: str, private_key: str, timeout: float = 15.0):
        self.app_id = app_id
        self.private_key = private_key.replace("\\n", "\n")
        self.timeout = timeout

    def _headers(self, token: str) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    def installation_token(self, installation_id: int) -> str:
        import httpx

        response = httpx.post(
            f"{API_ROOT}/app/installations/{installation_id}/access_tokens",
            headers=self._headers(app_jwt(self.app_id, self.private_key)),
            timeout=self.timeout,
        )
        response.raise_for_status()
        return response.json()["token"]

    def comment(self, full_name: str, issue_number: int, installation_id: int, body: str) -> None:
        import httpx

        token = self.installation_token(installation_id)
        response = httpx.post(
            f"{API_ROOT}/repos/{full_name}/issues/{issue_number}/comments",
            headers=self._headers(token),
            json={"body": body},
            timeout=self.timeout,
        )
        response.raise_for_status()


def build_comment(decision: str, matrix: list[dict], findings: list[dict], summary: dict) -> str:
    icon = "blocked" if decision == "blocked" else "passed"
    lines = [f"## TraceGate 闸门：{icon}", ""]
    lines.append(
        f"检查 {summary.get('requirements_checked', len(matrix))} 条需求，"
        f"阻断 {summary.get('findings', {}).get('block', 0)} 项，"
        f"警告 {summary.get('findings', {}).get('warn', 0)} 项。"
    )
    lines.append("")
    if matrix:
        lines.append("| 条目 | 需求 | 状态 | 证据 |")
        lines.append("| --- | --- | --- | --- |")
        for row in matrix:
            candidate = row.get("candidate") or {}
            evidence = ""
            if candidate:
                evidence = f"`{candidate.get('path')}:{candidate.get('lineno')}` `{candidate.get('symbol')}`"
            if row.get("probe_verdict"):
                evidence += f" / probe: {row['probe_verdict']}"
            lines.append(
                f"| {row.get('key')} | {row.get('title')} | {row.get('status')} | {evidence or '-'} |"
            )
        lines.append("")
    blocking = [finding for finding in findings if finding.get("verdict") == "block"]
    if blocking:
        lines.append("### 阻断项")
        for finding in blocking:
            location = ""
            if finding.get("file"):
                location = f" (`{finding['file']}:{finding.get('line_start')}`)"
            lines.append(f"- **{finding.get('level')} {finding.get('kind')}** {finding.get('title')}{location}")
        lines.append("")
    return "\n".join(lines)


def post_gate_comment(
    settings: Settings,
    full_name: str,
    issue_number: int | None,
    installation_id: int | None,
    decision: str,
    matrix: list[dict],
    findings: list[dict],
    summary: dict,
) -> bool:
    if not (settings.github_configured and issue_number and installation_id):
        return False
    try:
        client = GitHubClient(settings.github_app_id, settings.github_private_key)
        client.comment(full_name, issue_number, installation_id, build_comment(decision, matrix, findings, summary))
        return True
    except Exception:  # noqa: BLE001 - comment delivery must never fail the gate
        return False
