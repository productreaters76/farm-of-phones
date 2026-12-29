"""Persistent LLM Token & Call Telemetry Store on PostgreSQL 17 + Zero-Token Gateway Quota Probe
(`Track 07.D` + `Track 12` + `Track 22` Prompt Cache Hit Rate).
"""

from __future__ import annotations

import datetime as dt
import json
import threading
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field

from phonefarm.config import CoreSettings
from phonefarm.db.sql_adapter import DatabaseBackendKind, PostgresSqlAdapter

AiOperationKind = Literal[
    "ai_branch",
    "ai_healing",
    "ai_verification",
    "ai_coach",
    "ai_generator",
    "ai_chat",
    "other",
]

_MAX_RECENT_CALLS = 25


def _utc_today_str() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%d")


def _safe_nonneg_int(val: Any) -> int:
    if isinstance(val, bool):
        return 0
    if isinstance(val, int):
        return max(0, val)
    if isinstance(val, float):
        return max(0, int(val))
    if isinstance(val, str):
        cleaned = val.strip()
        if cleaned.isdigit():
            return int(cleaned)
    return 0


class AiTokenUsage(BaseModel):
    """Normalized per-request token counts across `/v1/responses` and `/v1/chat/completions`."""

    model_config = ConfigDict(extra="forbid")

    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    cached_tokens: int = 0
    reasoning_tokens: int = 0


class GatewayRateLimitHeaders(BaseModel):
    """Parsed HTTP `x-ratelimit-*` headers when returned by an AI gateway or upstream."""

    model_config = ConfigDict(extra="forbid")

    limit_requests: int | None = None
    remaining_requests: int | None = None
    limit_tokens: int | None = None
    remaining_tokens: int | None = None
    reset_hint: str = ""


class LlmBucketStats(BaseModel):
    """Aggregated call & token statistics for a single model or AI operation kind."""

    model_config = ConfigDict(extra="forbid")

    calls: int = 0
    success_calls: int = 0
    failed_calls: int = 0
    quota_exhausted_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    cached_tokens: int = 0
    reasoning_tokens: int = 0
    last_latency_ms: int | None = None


class LlmCallRecord(BaseModel):
    """Single recent LLM call entry stored in the ring buffer (`recent_calls`)."""

    model_config = ConfigDict(extra="forbid")

    timestamp_ms: int
    operation: AiOperationKind
    model: str
    status: str
    latency_ms: int | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    cached_tokens: int = 0
    reasoning_tokens: int = 0
    error_detail: str = ""


class GatewayQuotaProbeResult(BaseModel):
    """Result of probing AI gateway health, models, and remote quota endpoints (`0` LLM tokens)."""

    model_config = ConfigDict(extra="forbid")

    checked_at_ms: int
    reachable: bool
    key_valid: bool
    quota_exhausted: bool = False
    supports_remote_quota: bool = False
    available_models: list[str] = Field(default_factory=list)
    remote_quota: dict[str, Any] | None = None
    rate_limits: GatewayRateLimitHeaders | None = None
    latency_ms: int = 0
    message_ru: str = ""


class LlmUsageSummary(BaseModel):
    """Compact summary embedded in `ExecutionModulesSnapshot` (`/api/ai/status`)."""

    model_config = ConfigDict(extra="forbid")

    total_calls: int = 0
    success_calls: int = 0
    failed_calls: int = 0
    quota_exhausted_calls: int = 0

    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    cached_tokens: int = 0
    reasoning_tokens: int = 0
    cache_hit_rate_pct: float | None = None

    today_date_utc: str = ""
    today_calls: int = 0
    today_input_tokens: int = 0
    today_output_tokens: int = 0
    today_total_tokens: int = 0
    today_quota_exhausted_calls: int = 0

    daily_call_budget: int = 0
    daily_token_budget: int = 0
    daily_call_utilization_pct: float | None = None
    daily_token_utilization_pct: float | None = None

    avg_latency_ms: int | None = None
    by_operation: dict[str, LlmBucketStats] = Field(default_factory=dict)
    by_model: dict[str, LlmBucketStats] = Field(default_factory=dict)
    rate_limits: GatewayRateLimitHeaders | None = None
    last_quota_probe: GatewayQuotaProbeResult | None = None


class LlmUsageTelemetrySnapshot(LlmUsageSummary):
    """Full telemetry snapshot returned by `GET /api/ai/usage` (includes `recent_calls`)."""

    recent_calls: list[LlmCallRecord] = Field(default_factory=list)


def extract_gateway_usage(payload: dict[str, Any]) -> AiTokenUsage:
    """Extract normalized token usage from `/v1/responses` or `/v1/chat/completions` JSON."""
    raw_usage = payload.get("usage")
    if not isinstance(raw_usage, dict):
        return AiTokenUsage()

    in_tok = _safe_nonneg_int(
        raw_usage.get("input_tokens")
        if raw_usage.get("input_tokens") is not None
        else raw_usage.get("prompt_tokens")
    )
    out_tok = _safe_nonneg_int(
        raw_usage.get("output_tokens")
        if raw_usage.get("output_tokens") is not None
        else raw_usage.get("completion_tokens")
    )
    tot_tok = _safe_nonneg_int(raw_usage.get("total_tokens"))
    if tot_tok == 0 and (in_tok > 0 or out_tok > 0):
        tot_tok = in_tok + out_tok

    in_details = (
        raw_usage.get("input_tokens_details")
        if isinstance(raw_usage.get("input_tokens_details"), dict)
        else raw_usage.get("prompt_tokens_details")
    )
    cached_tok = (
        _safe_nonneg_int(in_details.get("cached_tokens")) if isinstance(in_details, dict) else 0
    )

    out_details = (
        raw_usage.get("output_tokens_details")
        if isinstance(raw_usage.get("output_tokens_details"), dict)
        else raw_usage.get("completion_tokens_details")
    )
    reasoning_tok = (
        _safe_nonneg_int(out_details.get("reasoning_tokens"))
        if isinstance(out_details, dict)
        else 0
    )

    return AiTokenUsage(
        input_tokens=in_tok,
        output_tokens=out_tok,
        total_tokens=tot_tok,
        cached_tokens=cached_tok,
        reasoning_tokens=reasoning_tok,
    )


def extract_rate_limit_headers(headers: Mapping[str, str]) -> GatewayRateLimitHeaders | None:
    """Parse standard `x-ratelimit-*` / `retry-after` headers if any are present."""
    low = {k.lower(): v.strip() for k, v in headers.items() if v and v.strip()}

    def _opt_int(*keys: str) -> int | None:
        for key in keys:
            raw = low.get(key)
            if raw and raw.isdigit():
                return int(raw)
        return None

    lim_req = _opt_int("x-ratelimit-limit-requests", "x-ratelimit-limit")
    rem_req = _opt_int("x-ratelimit-remaining-requests", "x-ratelimit-remaining")
    lim_tok = _opt_int("x-ratelimit-limit-tokens")
    rem_tok = _opt_int("x-ratelimit-remaining-tokens")
    reset_hint = (
        low.get("x-ratelimit-reset-requests")
        or low.get("x-ratelimit-reset")
        or low.get("retry-after")
        or ""
    )

    if (
        lim_req is None
        and rem_req is None
        and lim_tok is None
        and rem_tok is None
        and not reset_hint
    ):
        return None

    return GatewayRateLimitHeaders(
        limit_requests=lim_req,
        remaining_requests=rem_req,
        limit_tokens=lim_tok,
        remaining_tokens=rem_tok,
        reset_hint=reset_hint,
    )


class LlmTelemetryStore:
    """Thread-safe persistent store for LLM calls, tokens, daily budgets, and quota probes."""

    def __init__(
        self,
        *,
        storage_path: Path | None = None,
        dsn: str | None = None,
        schema: str = "public",
        daily_call_budget: int = 0,
        daily_token_budget: int = 0,
    ) -> None:
        self._lock = threading.Lock()
        self._storage_path = storage_path
        self._daily_call_budget = max(0, daily_call_budget)
        self._daily_token_budget = max(0, daily_token_budget)
        self._pg: PostgresSqlAdapter | None = None
        cleaned_dsn = (dsn or "").strip()
        if cleaned_dsn:
            self._pg = PostgresSqlAdapter(cleaned_dsn, schema=schema)
            self._pg.execute(
                """
                CREATE TABLE IF NOT EXISTS llm_telemetry_state (
                    state_key TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL,
                    updated_at_ms BIGINT NOT NULL
                )
                """
            )

        self._total_calls = 0
        self._success_calls = 0
        self._failed_calls = 0
        self._quota_exhausted_calls = 0

        self._input_tokens = 0
        self._output_tokens = 0
        self._total_tokens = 0
        self._cached_tokens = 0
        self._reasoning_tokens = 0

        self._latency_sum_ms = 0
        self._latency_samples = 0

        self._today_date_utc = _utc_today_str()
        self._today_calls = 0
        self._today_input_tokens = 0
        self._today_output_tokens = 0
        self._today_total_tokens = 0
        self._today_quota_exhausted_calls = 0

        self._by_operation: dict[str, LlmBucketStats] = {}
        self._by_model: dict[str, LlmBucketStats] = {}
        self._recent_calls: list[LlmCallRecord] = []
        self._rate_limits: GatewayRateLimitHeaders | None = None
        self._last_quota_probe: GatewayQuotaProbeResult | None = None

        if self._pg is not None:
            self._load_from_pg()
        elif self._storage_path is not None and self._storage_path.is_file():
            self._load_from_disk()

    @property
    def backend_kind(self) -> DatabaseBackendKind | Literal["json_file", "memory"]:
        if self._pg is not None:
            return "postgresql"
        if self._storage_path is not None:
            return "json_file"
        return "memory"

    def close(self) -> None:
        with self._lock:
            if self._pg is not None:
                self._pg.close()

    def _rollover_today_unlocked(self) -> None:
        now_day = _utc_today_str()
        if self._today_date_utc != now_day:
            self._today_date_utc = now_day
            self._today_calls = 0
            self._today_input_tokens = 0
            self._today_output_tokens = 0
            self._today_total_tokens = 0
            self._today_quota_exhausted_calls = 0

    def _apply_payload_dict_unlocked(self, raw: dict[str, Any]) -> None:
        self._total_calls = _safe_nonneg_int(raw.get("total_calls"))
        self._success_calls = _safe_nonneg_int(raw.get("success_calls"))
        self._failed_calls = _safe_nonneg_int(raw.get("failed_calls"))
        self._quota_exhausted_calls = _safe_nonneg_int(raw.get("quota_exhausted_calls"))

        self._input_tokens = _safe_nonneg_int(raw.get("input_tokens"))
        self._output_tokens = _safe_nonneg_int(raw.get("output_tokens"))
        self._total_tokens = _safe_nonneg_int(raw.get("total_tokens"))
        self._cached_tokens = _safe_nonneg_int(raw.get("cached_tokens"))
        self._reasoning_tokens = _safe_nonneg_int(raw.get("reasoning_tokens"))

        self._latency_sum_ms = _safe_nonneg_int(raw.get("latency_sum_ms"))
        self._latency_samples = _safe_nonneg_int(raw.get("latency_samples"))

        saved_day = str(raw.get("today_date_utc") or "")
        if saved_day == _utc_today_str():
            self._today_date_utc = saved_day
            self._today_calls = _safe_nonneg_int(raw.get("today_calls"))
            self._today_input_tokens = _safe_nonneg_int(raw.get("today_input_tokens"))
            self._today_output_tokens = _safe_nonneg_int(raw.get("today_output_tokens"))
            self._today_total_tokens = _safe_nonneg_int(raw.get("today_total_tokens"))
            self._today_quota_exhausted_calls = _safe_nonneg_int(
                raw.get("today_quota_exhausted_calls")
            )

        raw_ops = raw.get("by_operation")
        if isinstance(raw_ops, dict):
            for k, v in raw_ops.items():
                if isinstance(v, dict):
                    self._by_operation[str(k)] = LlmBucketStats.model_validate(v)

        raw_models = raw.get("by_model")
        if isinstance(raw_models, dict):
            for k, v in raw_models.items():
                if isinstance(v, dict):
                    self._by_model[str(k)] = LlmBucketStats.model_validate(v)

        raw_recent = raw.get("recent_calls")
        if isinstance(raw_recent, list):
            loaded_recent: list[LlmCallRecord] = []
            for item in raw_recent[:_MAX_RECENT_CALLS]:
                if isinstance(item, dict):
                    loaded_recent.append(LlmCallRecord.model_validate(item))
            self._recent_calls = loaded_recent

        raw_rl = raw.get("rate_limits")
        if isinstance(raw_rl, dict):
            self._rate_limits = GatewayRateLimitHeaders.model_validate(raw_rl)

        raw_probe = raw.get("last_quota_probe")
        if isinstance(raw_probe, dict):
            self._last_quota_probe = GatewayQuotaProbeResult.model_validate(raw_probe)

    def _load_from_pg(self) -> None:
        if self._pg is None:
            return
        row = self._pg.fetchone(
            "SELECT payload_json FROM llm_telemetry_state WHERE state_key = %s",
            ("global",),
        )
        if row is None:
            return
        try:
            raw = json.loads(str(row["payload_json"]))
        except Exception:
            return
        if isinstance(raw, dict):
            self._apply_payload_dict_unlocked(raw)

    def _load_from_disk(self) -> None:
        if self._storage_path is None or not self._storage_path.is_file():
            return
        try:
            raw = json.loads(self._storage_path.read_text(encoding="utf-8"))
        except Exception:
            return
        if isinstance(raw, dict):
            self._apply_payload_dict_unlocked(raw)

    def _serialize_payload_unlocked(self) -> dict[str, Any]:
        return {
            "total_calls": self._total_calls,
            "success_calls": self._success_calls,
            "failed_calls": self._failed_calls,
            "quota_exhausted_calls": self._quota_exhausted_calls,
            "input_tokens": self._input_tokens,
            "output_tokens": self._output_tokens,
            "total_tokens": self._total_tokens,
            "cached_tokens": self._cached_tokens,
            "reasoning_tokens": self._reasoning_tokens,
            "latency_sum_ms": self._latency_sum_ms,
            "latency_samples": self._latency_samples,
            "today_date_utc": self._today_date_utc,
            "today_calls": self._today_calls,
            "today_input_tokens": self._today_input_tokens,
            "today_output_tokens": self._today_output_tokens,
            "today_total_tokens": self._today_total_tokens,
            "today_quota_exhausted_calls": self._today_quota_exhausted_calls,
            "by_operation": {k: v.model_dump() for k, v in self._by_operation.items()},
            "by_model": {k: v.model_dump() for k, v in self._by_model.items()},
            "recent_calls": [r.model_dump() for r in self._recent_calls],
            "rate_limits": (
                self._rate_limits.model_dump() if self._rate_limits is not None else None
            ),
            "last_quota_probe": (
                self._last_quota_probe.model_dump() if self._last_quota_probe is not None else None
            ),
        }

    def import_legacy_payload(self, raw: dict[str, Any]) -> None:
        """Import legacy JSON telemetry payload into PostgreSQL if current state is empty."""
        with self._lock:
            if self._total_calls == 0:
                self._apply_payload_dict_unlocked(raw)
                self._persist_unlocked()

    def _persist_unlocked(self) -> None:
        payload = self._serialize_payload_unlocked()
        if self._pg is not None:
            try:
                now_ms = int(time.time() * 1000)
                self._pg.execute(
                    """
                    INSERT INTO llm_telemetry_state (state_key, payload_json, updated_at_ms)
                    VALUES (%s, %s, %s)
                    ON CONFLICT(state_key) DO UPDATE SET
                        payload_json = EXCLUDED.payload_json,
                        updated_at_ms = EXCLUDED.updated_at_ms
                    """,
                    ("global", json.dumps(payload, ensure_ascii=False), now_ms),
                )
            except Exception:
                pass
        if self._storage_path is not None:
            try:
                self._storage_path.parent.mkdir(parents=True, exist_ok=True)
                tmp_file = self._storage_path.with_suffix(".tmp")
                tmp_file.write_text(
                    json.dumps(payload, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                tmp_file.replace(self._storage_path)
            except Exception:
                pass

    @property
    def total_calls(self) -> int:
        with self._lock:
            return self._total_calls

    def record_call(
        self,
        *,
        operation: AiOperationKind = "other",
        model: str = "grok-4.7",
        status: str = "ok",
        latency_ms: int = 0,
        usage: AiTokenUsage | None = None,
        rate_limits: GatewayRateLimitHeaders | None = None,
        error_detail: str = "",
    ) -> None:
        """Unified helper routing to `record_success` or `record_failure`."""
        if status == "ok":
            self.record_success(
                latency_ms=latency_ms,
                operation=operation,
                model=model,
                usage=usage,
                rate_limits=rate_limits,
            )
        else:
            self.record_failure(
                kind=status,
                detail=error_detail,
                operation=operation,
                model=model,
                rate_limits=rate_limits,
            )

    def record_success(
        self,
        *,
        latency_ms: int,
        operation: AiOperationKind = "other",
        model: str = "grok-4.7",
        usage: AiTokenUsage | None = None,
        rate_limits: GatewayRateLimitHeaders | None = None,
    ) -> None:
        tok = usage or AiTokenUsage()
        tot = tok.total_tokens or (tok.input_tokens + tok.output_tokens)
        clean_model = model.strip() or "grok-4.7"

        with self._lock:
            self._rollover_today_unlocked()
            self._total_calls += 1
            self._success_calls += 1
            self._today_calls += 1

            self._input_tokens += tok.input_tokens
            self._output_tokens += tok.output_tokens
            self._total_tokens += tot
            self._cached_tokens += tok.cached_tokens
            self._reasoning_tokens += tok.reasoning_tokens

            self._today_input_tokens += tok.input_tokens
            self._today_output_tokens += tok.output_tokens
            self._today_total_tokens += tot

            if latency_ms >= 0:
                self._latency_sum_ms += latency_ms
                self._latency_samples += 1

            for bucket_map, key in (
                (self._by_operation, operation),
                (self._by_model, clean_model),
            ):
                b = bucket_map.get(key) or LlmBucketStats()
                b.calls += 1
                b.success_calls += 1
                b.input_tokens += tok.input_tokens
                b.output_tokens += tok.output_tokens
                b.total_tokens += tot
                b.cached_tokens += tok.cached_tokens
                b.reasoning_tokens += tok.reasoning_tokens
                b.last_latency_ms = latency_ms
                bucket_map[key] = b

            if rate_limits is not None:
                self._rate_limits = rate_limits

            rec = LlmCallRecord(
                timestamp_ms=int(time.time() * 1000),
                operation=operation,
                model=clean_model,
                status="ok",
                latency_ms=latency_ms,
                input_tokens=tok.input_tokens,
                output_tokens=tok.output_tokens,
                total_tokens=tot,
                cached_tokens=tok.cached_tokens,
                reasoning_tokens=tok.reasoning_tokens,
            )
            self._recent_calls = [rec, *self._recent_calls[: _MAX_RECENT_CALLS - 1]]
            self._persist_unlocked()

    def record_failure(
        self,
        *,
        kind: str,
        detail: str,
        operation: AiOperationKind = "other",
        model: str = "grok-4.7",
        rate_limits: GatewayRateLimitHeaders | None = None,
    ) -> None:
        clean_model = model.strip() or "grok-4.7"
        is_quota = kind == "quota_exhausted"

        with self._lock:
            self._rollover_today_unlocked()
            self._total_calls += 1
            self._failed_calls += 1
            self._today_calls += 1
            if is_quota:
                self._quota_exhausted_calls += 1
                self._today_quota_exhausted_calls += 1

            for bucket_map, key in (
                (self._by_operation, operation),
                (self._by_model, clean_model),
            ):
                b = bucket_map.get(key) or LlmBucketStats()
                b.calls += 1
                b.failed_calls += 1
                if is_quota:
                    b.quota_exhausted_calls += 1
                bucket_map[key] = b

            if rate_limits is not None:
                self._rate_limits = rate_limits

            rec = LlmCallRecord(
                timestamp_ms=int(time.time() * 1000),
                operation=operation,
                model=clean_model,
                status=kind,
                error_detail=detail[:200],
            )
            self._recent_calls = [rec, *self._recent_calls[: _MAX_RECENT_CALLS - 1]]
            self._persist_unlocked()

    def record_quota_probe(self, probe: GatewayQuotaProbeResult) -> None:
        with self._lock:
            self._last_quota_probe = probe
            if probe.rate_limits is not None:
                self._rate_limits = probe.rate_limits
            self._persist_unlocked()

    def reset(self) -> LlmUsageTelemetrySnapshot:
        with self._lock:
            self._total_calls = 0
            self._success_calls = 0
            self._failed_calls = 0
            self._quota_exhausted_calls = 0
            self._input_tokens = 0
            self._output_tokens = 0
            self._total_tokens = 0
            self._cached_tokens = 0
            self._reasoning_tokens = 0
            self._latency_sum_ms = 0
            self._latency_samples = 0
            self._today_date_utc = _utc_today_str()
            self._today_calls = 0
            self._today_input_tokens = 0
            self._today_output_tokens = 0
            self._today_total_tokens = 0
            self._today_quota_exhausted_calls = 0
            self._by_operation.clear()
            self._by_model.clear()
            self._recent_calls.clear()
            self._persist_unlocked()
        return self.snapshot()

    def _build_summary_kwargs_unlocked(self) -> dict[str, Any]:
        self._rollover_today_unlocked()
        avg_lat = (
            int(round(self._latency_sum_ms / self._latency_samples))
            if self._latency_samples > 0
            else None
        )
        call_pct = (
            round((self._today_calls / self._daily_call_budget) * 100.0, 1)
            if self._daily_call_budget > 0
            else None
        )
        tok_pct = (
            round((self._today_total_tokens / self._daily_token_budget) * 100.0, 1)
            if self._daily_token_budget > 0
            else None
        )
        cache_hit_pct = (
            round(min(100.0, (self._cached_tokens / self._input_tokens) * 100.0), 2)
            if self._input_tokens > 0
            else None
        )
        return {
            "total_calls": self._total_calls,
            "success_calls": self._success_calls,
            "failed_calls": self._failed_calls,
            "quota_exhausted_calls": self._quota_exhausted_calls,
            "input_tokens": self._input_tokens,
            "output_tokens": self._output_tokens,
            "total_tokens": self._total_tokens,
            "cached_tokens": self._cached_tokens,
            "reasoning_tokens": self._reasoning_tokens,
            "cache_hit_rate_pct": cache_hit_pct,
            "today_date_utc": self._today_date_utc,
            "today_calls": self._today_calls,
            "today_input_tokens": self._today_input_tokens,
            "today_output_tokens": self._today_output_tokens,
            "today_total_tokens": self._today_total_tokens,
            "today_quota_exhausted_calls": self._today_quota_exhausted_calls,
            "daily_call_budget": self._daily_call_budget,
            "daily_token_budget": self._daily_token_budget,
            "daily_call_utilization_pct": call_pct,
            "daily_token_utilization_pct": tok_pct,
            "avg_latency_ms": avg_lat,
            "by_operation": {k: v.model_copy(deep=True) for k, v in self._by_operation.items()},
            "by_model": {k: v.model_copy(deep=True) for k, v in self._by_model.items()},
            "rate_limits": (
                self._rate_limits.model_copy(deep=True) if self._rate_limits is not None else None
            ),
            "last_quota_probe": (
                self._last_quota_probe.model_copy(deep=True)
                if self._last_quota_probe is not None
                else None
            ),
        }

    def summary(self) -> LlmUsageSummary:
        with self._lock:
            return LlmUsageSummary(**self._build_summary_kwargs_unlocked())

    def snapshot(self) -> LlmUsageTelemetrySnapshot:
        with self._lock:
            kwargs = self._build_summary_kwargs_unlocked()
            kwargs["recent_calls"] = [r.model_copy(deep=True) for r in self._recent_calls]
            return LlmUsageTelemetrySnapshot(**kwargs)


async def probe_gateway_quota(
    settings: CoreSettings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> GatewayQuotaProbeResult:
    """Check AI gateway reachability, key validity, models, and remote quota (0 LLM tokens)."""
    now_ms = int(time.time() * 1000)
    base_url = settings.ai_base_url.rstrip("/")
    api_key = settings.ai_api_key.strip()

    if not api_key and not settings.ai_allow_keyless:
        return GatewayQuotaProbeResult(
            checked_at_ms=now_ms,
            reachable=False,
            key_valid=False,
            message_ru="Ключ PHONEFARM_AI_API_KEY не задан — платформа работает в режиме без AI.",
        )

    headers: dict[str, str] = {}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    t0 = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=10.0, transport=transport) as client:
            models_resp = await client.get(f"{base_url}/models", headers=headers)
            latency_ms = int((time.monotonic() - t0) * 1000)
            rl_headers = extract_rate_limit_headers(models_resp.headers)

            if models_resp.status_code in (401, 403):
                return GatewayQuotaProbeResult(
                    checked_at_ms=now_ms,
                    reachable=True,
                    key_valid=False,
                    rate_limits=rl_headers,
                    latency_ms=latency_ms,
                    message_ru=f"Ключ AI отклонён шлюзом (HTTP {models_resp.status_code}).",
                )

            if models_resp.status_code in (402, 429):
                return GatewayQuotaProbeResult(
                    checked_at_ms=now_ms,
                    reachable=True,
                    key_valid=True,
                    quota_exhausted=True,
                    rate_limits=rl_headers,
                    latency_ms=latency_ms,
                    message_ru=(
                        f"Лимит запросов AI-шлюза исчерпан (HTTP {models_resp.status_code})."
                    ),
                )

            available_models: list[str] = []
            if models_resp.status_code == 200:
                try:
                    m_json = models_resp.json()
                    if isinstance(m_json, dict) and isinstance(m_json.get("data"), list):
                        for item in m_json["data"]:
                            if isinstance(item, dict) and item.get("id"):
                                available_models.append(str(item["id"]))
                except ValueError:
                    pass

            remote_quota: dict[str, Any] | None = None
            for path_suffix in ("/codex/usage", "/usage"):
                q_resp = await client.get(f"{base_url}{path_suffix}", headers=headers)
                if rl_headers is None:
                    rl_headers = extract_rate_limit_headers(q_resp.headers)
                if q_resp.status_code == 200:
                    try:
                        parsed_q = q_resp.json()
                        if isinstance(parsed_q, dict):
                            remote_quota = parsed_q
                            break
                    except ValueError:
                        continue
                elif q_resp.status_code in (402, 429):
                    return GatewayQuotaProbeResult(
                        checked_at_ms=now_ms,
                        reachable=True,
                        key_valid=True,
                        quota_exhausted=True,
                        available_models=available_models,
                        rate_limits=rl_headers,
                        latency_ms=latency_ms,
                        message_ru=f"Шлюз сообщил об исчерпании квоты (HTTP {q_resp.status_code}).",
                    )

            if remote_quota is not None:
                rem = remote_quota.get("remaining_requests") or remote_quota.get("remaining")
                lim = remote_quota.get("limit_requests") or remote_quota.get("limit")
                quota_note = (
                    f"остаток запросов: {rem} из {lim}"
                    if rem is not None and lim is not None
                    else "получены данные квоты коннектора"
                )
                return GatewayQuotaProbeResult(
                    checked_at_ms=now_ms,
                    reachable=True,
                    key_valid=True,
                    supports_remote_quota=True,
                    available_models=available_models,
                    remote_quota=remote_quota,
                    rate_limits=rl_headers,
                    latency_ms=latency_ms,
                    message_ru=(
                        f"Шлюз доступен ({latency_ms} мс, моделей: {len(available_models)}), "
                        f"{quota_note}."
                    ),
                )

            if rl_headers is not None and (
                rl_headers.remaining_requests is not None or rl_headers.remaining_tokens is not None
            ):
                rem_txt = (
                    str(rl_headers.remaining_requests)
                    if rl_headers.remaining_requests is not None
                    else "—"
                )
                return GatewayQuotaProbeResult(
                    checked_at_ms=now_ms,
                    reachable=True,
                    key_valid=True,
                    supports_remote_quota=True,
                    available_models=available_models,
                    rate_limits=rl_headers,
                    latency_ms=latency_ms,
                    message_ru=(
                        f"Шлюз доступен ({latency_ms} мс), получены заголовки x-ratelimit "
                        f"(остаток запросов: {rem_txt})."
                    ),
                )

            models_info = (
                f"доступно моделей: {len(available_models)} ({', '.join(available_models[:4])})"
                if available_models
                else f"HTTP {models_resp.status_code}"
            )
            return GatewayQuotaProbeResult(
                checked_at_ms=now_ms,
                reachable=True,
                key_valid=(models_resp.status_code < 400),
                supports_remote_quota=False,
                available_models=available_models,
                rate_limits=rl_headers,
                latency_ms=latency_ms,
                message_ru=(
                    f"Ключ активен ({models_info}, {latency_ms} мс). Назначенный коннектор не "
                    "раскрывает внешний остаток квоты до наступления HTTP 429 — ведётся точный "
                    "локальный учёт токенов/вызовов и авто-защита Circuit Breaker."
                ),
            )
    except httpx.RequestError as exc:
        latency_ms = int((time.monotonic() - t0) * 1000)
        return GatewayQuotaProbeResult(
            checked_at_ms=now_ms,
            reachable=False,
            key_valid=False,
            latency_ms=latency_ms,
            message_ru=f"AI-шлюз недоступен по сети: {exc}",
        )
