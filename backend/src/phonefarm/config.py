"""Host-agnostic environment configuration for PhoneFarm Core and remote Edge stands."""

from __future__ import annotations

import os

from pydantic import BaseModel, ConfigDict, Field


class CoreSettings(BaseModel):
    """Portable runtime configuration loaded from environment variables or `.env`."""

    model_config = ConfigDict(extra="forbid")

    bind_host: str = Field(default="127.0.0.1", min_length=1)
    port: int = Field(default=8765, gt=0, le=65535)
    public_ws_url: str = ""
    agent_token: str = ""
    node_label: str = "local-dev"

    @classmethod
    def from_env(cls) -> CoreSettings:
        raw_port = os.environ.get("PHONEFARM_PORT", "8765").strip()
        return cls(
            bind_host=os.environ.get("PHONEFARM_BIND_HOST", "127.0.0.1").strip() or "127.0.0.1",
            port=int(raw_port) if raw_port else 8765,
            public_ws_url=os.environ.get("PHONEFARM_PUBLIC_WS_URL", "").strip(),
            agent_token=os.environ.get("PHONEFARM_AGENT_TOKEN", "").strip(),
            node_label=os.environ.get("PHONEFARM_NODE_LABEL", "local-dev").strip() or "local-dev",
        )
