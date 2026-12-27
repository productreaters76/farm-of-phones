"""Host-agnostic environment config for PhoneFarm Core, PostgreSQL, and AI Gateway."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse, urlunparse

from pydantic import BaseModel, ConfigDict, Field

AiProtocolName = Literal["responses", "chat_completions"]


def load_dotenv_into_environ(dotenv_path: Path) -> None:
    """Load `.env` key=value lines into `os.environ` without overwriting existing env vars."""
    if not dotenv_path.is_file():
        return
    for raw_line in dotenv_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        clean_key = key.strip()
        clean_val = val.strip().strip('"').strip("'")
        if clean_key and clean_key not in os.environ:
            os.environ[clean_key] = clean_val


def _parse_bool_env(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    cleaned = raw.strip().lower()
    if cleaned in ("1", "true", "yes", "on"):
        return True
    if cleaned in ("0", "false", "no", "off"):
        return False
    return default


def _parse_nonneg_int_env(name: str, default: int = 0) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return max(0, int(raw))
    except ValueError:
        return default


class CoreSettings(BaseModel):
    """Portable runtime configuration loaded from environment variables or `.env`."""

    model_config = ConfigDict(extra="forbid")

    bind_host: str = Field(default="127.0.0.1", min_length=1)
    port: int = Field(default=8765, gt=0, le=65535)
    public_ws_url: str = ""
    agent_token: str = ""
    dashboard_password: str = ""
    node_label: str = "local-dev"

    # Primary relational database (PostgreSQL 17 DSN: postgresql://user:pass@127.0.0.1:5439/phonefarm)
    database_url: str = ""

    # AI Supervisor & Gateway configuration (OpenAI Responses / Chat Completions compatible)
    ai_base_url: str = "https://apiai.cods.live/v1"
    ai_api_key: str = ""
    ai_model: str = "grok-4.7"
    ai_protocol: AiProtocolName = "responses"
    ai_effort: str = ""
    ai_timeout_sec: float = Field(default=35.0, gt=0.5, le=120.0)
    ai_allow_keyless: bool = False
    ai_daily_call_budget: int = Field(default=0, ge=0)
    ai_daily_token_budget: int = Field(default=0, ge=0)

    # Pluggable runtime feature modules (can be toggled via .env or hot-switched in Dashboard)
    module_graph_fsm: bool = True
    module_ai_branching: bool = True
    module_ai_healing: bool = True
    module_ai_vision: bool = False
    ai_auto_fallback_sequential: bool = True

    def masked_ai_key(self) -> str:
        key = self.ai_api_key.strip()
        if not key:
            return ""
        if len(key) <= 10:
            return "***"
        return f"{key[:6]}...{key[-6:]}"

    def masked_database_url(self) -> str:
        raw = self.database_url.strip()
        if not raw:
            return ""
        try:
            parsed = urlparse(raw)
            if parsed.password:
                netloc = f"{parsed.username or ''}:***@{parsed.hostname or ''}"
                if parsed.port:
                    netloc = f"{netloc}:{parsed.port}"
                return urlunparse(parsed._replace(netloc=netloc))
        except Exception:
            return "postgresql://***"
        return raw

    @classmethod
    def from_env(cls) -> CoreSettings:
        raw_port = os.environ.get("PHONEFARM_PORT", "8765").strip()
        raw_proto = os.environ.get("PHONEFARM_AI_PROTOCOL", "responses").strip().lower()
        protocol: AiProtocolName = (
            "chat_completions" if raw_proto == "chat_completions" else "responses"
        )
        raw_timeout = os.environ.get("PHONEFARM_AI_TIMEOUT_SEC", "35.0").strip()
        try:
            timeout_val = float(raw_timeout) if raw_timeout else 35.0
        except ValueError:
            timeout_val = 35.0

        return cls(
            bind_host=os.environ.get("PHONEFARM_BIND_HOST", "127.0.0.1").strip() or "127.0.0.1",
            port=int(raw_port) if raw_port else 8765,
            public_ws_url=os.environ.get("PHONEFARM_PUBLIC_WS_URL", "").strip(),
            agent_token=os.environ.get("PHONEFARM_AGENT_TOKEN", "").strip(),
            dashboard_password=os.environ.get("PHONEFARM_DASHBOARD_PASSWORD", "").strip(),
            node_label=os.environ.get("PHONEFARM_NODE_LABEL", "local-dev").strip() or "local-dev",
            database_url=os.environ.get("PHONEFARM_DATABASE_URL", "").strip(),
            ai_base_url=(
                os.environ.get("PHONEFARM_AI_BASE_URL", "https://apiai.cods.live/v1").strip()
                or "https://apiai.cods.live/v1"
            ),
            ai_api_key=os.environ.get("PHONEFARM_AI_API_KEY", "").strip(),
            ai_model=os.environ.get("PHONEFARM_AI_MODEL", "grok-4.7").strip() or "grok-4.7",
            ai_protocol=protocol,
            ai_effort=os.environ.get("PHONEFARM_AI_EFFORT", "").strip(),
            ai_timeout_sec=timeout_val,
            ai_allow_keyless=_parse_bool_env("PHONEFARM_AI_ALLOW_KEYLESS", False),
            ai_daily_call_budget=_parse_nonneg_int_env("PHONEFARM_AI_DAILY_CALL_BUDGET", 0),
            ai_daily_token_budget=_parse_nonneg_int_env("PHONEFARM_AI_DAILY_TOKEN_BUDGET", 0),
            module_graph_fsm=_parse_bool_env("PHONEFARM_MODULE_GRAPH_FSM", True),
            module_ai_branching=_parse_bool_env("PHONEFARM_MODULE_AI_BRANCHING", True),
            module_ai_healing=_parse_bool_env("PHONEFARM_MODULE_AI_HEALING", True),
            module_ai_vision=_parse_bool_env("PHONEFARM_MODULE_AI_VISION", False),
            ai_auto_fallback_sequential=_parse_bool_env(
                "PHONEFARM_AI_AUTO_FALLBACK_SEQUENTIAL", True
            ),
        )
