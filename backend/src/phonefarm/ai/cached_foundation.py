"""Canonical 100% Immutable Cached Foundation Prompt Loader & Scoped Task Envelope Builder
(`CachedPromptFoundation`, `Track 22` + `Track 25`).

Loads `./artifacts/30_UNIVERSAL_CACHED_LLM_FOUNDATION_PROMPT.md` once into memory so every LLM
request across PhoneFarm shares the exact same byte-for-byte `system_prompt` prefix and
`prompt_cache_key`, maximizing upstream model KV-cache hits (`cached_tokens`) even when hundreds
or thousands of services are stored in PostgreSQL.
"""

from __future__ import annotations

import functools
import hashlib
import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

CachedTaskRole = Literal[
    "explore_interface",
    "compile_linear_blocks",
    "scenario_architect",
    "precheck_rebuilder",
    "supervisor_advisor",
    "operator_diagnosis",
    "verify_outcome",
    "scenario_coach",
    "fsm_branch",
]

FOUNDATION_ARTIFACT_FILENAME = "30_UNIVERSAL_CACHED_LLM_FOUNDATION_PROMPT.md"


class CachedFoundationArtifact(BaseModel):
    """Immutable metadata and raw text of the universal cached foundation prompt."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    version: str = "4.0"
    artifact_path: Path
    sha256: str
    prompt_cache_key: str
    system_prompt: str
    estimated_tokens: int


def _estimate_token_count(text: str) -> int:
    # Conservative token heuristic (~3.8 UTF-8 chars per token for mixed EN/RU Markdown)
    if not text:
        return 0
    return max(1, int(len(text) / 3.8))


def derive_prompt_cache_key(system_prompt: str) -> str:
    """Derive a deterministic `prompt_cache_key` from the exact `system_prompt` bytes."""
    digest = hashlib.sha256(system_prompt.encode("utf-8")).hexdigest()
    foundation = load_universal_cached_foundation()
    if digest == foundation.sha256:
        return foundation.prompt_cache_key
    return f"pf_prefix_{digest[:16]}"


@functools.lru_cache(maxsize=1)
def load_universal_cached_foundation(
    artifact_path: Path | None = None,
) -> CachedFoundationArtifact:
    """Load and pin the canonical 100% immutable universal foundation prompt artifact."""
    resolved_path = (
        artifact_path.resolve()
        if artifact_path is not None
        else (Path(__file__).resolve().parents[4] / "artifacts" / FOUNDATION_ARTIFACT_FILENAME)
    )
    raw_text = resolved_path.read_text(encoding="utf-8").strip()
    digest = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
    return CachedFoundationArtifact(
        version="4.0",
        artifact_path=resolved_path,
        sha256=digest,
        prompt_cache_key=f"pf_foundation_v4_{digest[:16]}",
        system_prompt=raw_text,
        estimated_tokens=_estimate_token_count(raw_text),
    )


def build_cached_task_envelope(
    *,
    task_role: CachedTaskRole,
    response_schema_hint: str,
    task_payload: dict[str, Any],
    service_context: dict[str, Any] | None = None,
) -> tuple[str, str]:
    """Build `(immutable_system_prompt, scoped_user_prompt_json)` optimized for prefix caching.

    Ordering inside `user_prompt` is strictly deterministic:
    1. `scoped_service_context` (ONLY the target `service_key`, enabling secondary cache hits
       across consecutive calls on the same service without O(N) multi-service bloat);
    2. `task_role` & `response_schema_hint`;
    3. `live_task_payload` (dynamic screen elements, user goal, and delta at the very end).
    """
    foundation = load_universal_cached_foundation()
    envelope: dict[str, Any] = {
        "scoped_service_context": service_context or {},
        "task_role": task_role,
        "response_schema_hint": response_schema_hint,
        "live_task_payload": task_payload,
    }
    user_prompt = json.dumps(envelope, ensure_ascii=False, sort_keys=False)
    return foundation.system_prompt, user_prompt
