"""Process configuration loaded from the environment."""
from __future__ import annotations

import os
from dataclasses import dataclass


def _flag(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    database_url: str = "sqlite:///./tracegate.db"
    dev_auth: bool = True
    session_secret: str = "dev-secret-change-me"
    sandbox: str = "subprocess"
    sandbox_image: str = "tracegate-sandbox:0.1.0"
    model_provider: str = "scripted"
    model_name: str = "scripted"
    openai_base_url: str = ""
    openai_api_key: str = ""
    input_rate_per_million: float = 0.0
    output_rate_per_million: float = 0.0
    github_app_id: str = ""
    github_private_key: str = ""
    github_webhook_secret: str = ""
    github_client_id: str = ""
    github_client_secret: str = ""
    public_url: str = "http://127.0.0.1:8000"
    max_repo_files: int = 3000
    sandbox_timeout: int = 120

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            database_url=os.getenv("TRACEGATE_DATABASE_URL", "sqlite:///./tracegate.db"),
            dev_auth=_flag("TRACEGATE_DEV_AUTH", True),
            session_secret=os.getenv("TRACEGATE_SESSION_SECRET", "dev-secret-change-me"),
            sandbox=os.getenv("TRACEGATE_SANDBOX", "subprocess"),
            sandbox_image=os.getenv("TRACEGATE_SANDBOX_IMAGE", "tracegate-sandbox:0.1.0"),
            model_provider=os.getenv("TRACEGATE_MODEL_PROVIDER", "scripted"),
            model_name=os.getenv("TRACEGATE_MODEL_NAME", "scripted"),
            openai_base_url=os.getenv("TRACEGATE_OPENAI_BASE_URL", ""),
            openai_api_key=os.getenv("TRACEGATE_OPENAI_API_KEY", ""),
            input_rate_per_million=float(os.getenv("TRACEGATE_INPUT_RATE", "0") or 0),
            output_rate_per_million=float(os.getenv("TRACEGATE_OUTPUT_RATE", "0") or 0),
            github_app_id=os.getenv("TRACEGATE_GITHUB_APP_ID", ""),
            github_private_key=os.getenv("TRACEGATE_GITHUB_PRIVATE_KEY", ""),
            github_webhook_secret=os.getenv("TRACEGATE_GITHUB_WEBHOOK_SECRET", ""),
            github_client_id=os.getenv("TRACEGATE_GITHUB_CLIENT_ID", ""),
            github_client_secret=os.getenv("TRACEGATE_GITHUB_CLIENT_SECRET", ""),
            public_url=os.getenv("TRACEGATE_PUBLIC_URL", "http://127.0.0.1:8000"),
            max_repo_files=int(os.getenv("TRACEGATE_MAX_REPO_FILES", "3000")),
            sandbox_timeout=int(os.getenv("TRACEGATE_SANDBOX_TIMEOUT", "120")),
        )

    @property
    def github_configured(self) -> bool:
        return bool(
            self.github_app_id and self.github_private_key and self.github_webhook_secret
        )
