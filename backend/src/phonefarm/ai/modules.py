"""Runtime toggleable execution modules, LLM Telemetry & AI Circuit Breaker controller."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from phonefarm.ai.telemetry import (
    AiOperationKind,
    AiTokenUsage,
    GatewayQuotaProbeResult,
    GatewayRateLimitHeaders,
    LlmTelemetryStore,
    LlmUsageSummary,
    LlmUsageTelemetrySnapshot,
)
from phonefarm.config import AiProtocolName, CoreSettings

ModulePresetName = Literal["hybrid_full", "graph_no_ai", "sequential_only"]
AiFailureKind = Literal["quota_exhausted", "auth_error", "unavailable", "invalid_response"]


class ExecutionModulesSnapshot(BaseModel):
    """Serializable runtime status of toggleable FSM & AI modules (safe for Dashboard API)."""

    model_config = ConfigDict(extra="forbid")

    ai_configured: bool
    ai_base_url: str
    ai_model: str
    ai_protocol: AiProtocolName
    ai_effort: str
    masked_api_key: str

    graph_fsm_enabled: bool
    ai_branching_enabled: bool
    ai_healing_enabled: bool
    ai_vision_enabled: bool
    auto_sequential_fallback: bool

    effective_ai_branching: bool
    effective_ai_healing: bool
    circuit_open: bool
    degraded_reason: str | None = None
    consecutive_failures: int = 0
    auto_fallback_count: int = 0
    total_ai_calls: int = 0
    last_latency_ms: int | None = None
    effective_mode_label_ru: str
    llm_usage: LlmUsageSummary = Field(default_factory=LlmUsageSummary)


class RuntimeModuleController:
    """Manages hot-swappable FSM/AI modules, LLM telemetry, and sequential quota fallback."""

    def __init__(
        self,
        *,
        ai_configured: bool,
        ai_base_url: str = "https://apiai.cods.live/v1",
        ai_model: str = "grok-4.7",
        ai_protocol: AiProtocolName = "responses",
        ai_effort: str = "",
        masked_api_key: str = "",
        graph_fsm_enabled: bool = True,
        ai_branching_enabled: bool = True,
        ai_healing_enabled: bool = True,
        ai_vision_enabled: bool = False,
        auto_sequential_fallback: bool = True,
        telemetry_store: LlmTelemetryStore | None = None,
    ) -> None:
        self._ai_configured = ai_configured
        self._ai_base_url = ai_base_url
        self._ai_model = ai_model
        self._ai_protocol: AiProtocolName = ai_protocol
        self._ai_effort = ai_effort
        self._masked_api_key = masked_api_key
        self._telemetry = telemetry_store or LlmTelemetryStore()

        self.graph_fsm_enabled = graph_fsm_enabled
        self.ai_branching_enabled = ai_branching_enabled
        self.ai_healing_enabled = ai_healing_enabled
        self.ai_vision_enabled = ai_vision_enabled
        self.auto_sequential_fallback = auto_sequential_fallback

        self.circuit_open: bool = False
        self.degraded_reason: str | None = None
        self.consecutive_failures: int = 0
        self.auto_fallback_count: int = 0
        self.total_ai_calls: int = self._telemetry.total_calls
        self.last_latency_ms: int | None = None

    @classmethod
    def from_settings(
        cls,
        settings: CoreSettings,
        *,
        telemetry_store: LlmTelemetryStore | None = None,
    ) -> RuntimeModuleController:
        configured = bool(settings.ai_api_key.strip()) or settings.ai_allow_keyless
        active_telemetry = telemetry_store or LlmTelemetryStore(
            daily_call_budget=settings.ai_daily_call_budget,
            daily_token_budget=settings.ai_daily_token_budget,
        )
        return cls(
            ai_configured=configured,
            ai_base_url=settings.ai_base_url,
            ai_model=settings.ai_model,
            ai_protocol=settings.ai_protocol,
            ai_effort=settings.ai_effort,
            masked_api_key=settings.masked_ai_key(),
            graph_fsm_enabled=settings.module_graph_fsm,
            ai_branching_enabled=settings.module_ai_branching,
            ai_healing_enabled=settings.module_ai_healing,
            ai_vision_enabled=settings.module_ai_vision,
            auto_sequential_fallback=settings.ai_auto_fallback_sequential,
            telemetry_store=active_telemetry,
        )

    @property
    def telemetry(self) -> LlmTelemetryStore:
        return self._telemetry

    @property
    def ai_configured(self) -> bool:
        return self._ai_configured

    @property
    def effective_ai_branching(self) -> bool:
        return self._ai_configured and self.ai_branching_enabled and not self.circuit_open

    @property
    def effective_ai_healing(self) -> bool:
        return self._ai_configured and self.ai_healing_enabled and not self.circuit_open

    def compute_mode_label_ru(self) -> str:
        if (
            not self.graph_fsm_enabled
            and not self.effective_ai_branching
            and not self.effective_ai_healing
        ):
            return "Простой последовательный сценарий"
        if self.circuit_open:
            return "Авто-фолбэк без AI (лимит или недоступность шлюза)"
        if self.graph_fsm_enabled and (self.effective_ai_branching or self.effective_ai_healing):
            return "Гибридный (Графовый FSM + AI-супервизор)"
        if self.graph_fsm_enabled:
            return "Детерминированный граф (FSM без AI)"
        return "Последовательный сценарий + AI-саморемонт"

    def apply_preset(self, preset: ModulePresetName) -> ExecutionModulesSnapshot:
        if preset == "hybrid_full":
            self.graph_fsm_enabled = True
            self.ai_branching_enabled = True
            self.ai_healing_enabled = True
            self.reset_circuit()
        elif preset == "graph_no_ai":
            self.graph_fsm_enabled = True
            self.ai_branching_enabled = False
            self.ai_healing_enabled = False
        elif preset == "sequential_only":
            self.graph_fsm_enabled = False
            self.ai_branching_enabled = False
            self.ai_healing_enabled = False
        return self.snapshot()

    def update_modules(
        self,
        *,
        graph_fsm_enabled: bool | None = None,
        ai_branching_enabled: bool | None = None,
        ai_healing_enabled: bool | None = None,
        ai_vision_enabled: bool | None = None,
        auto_sequential_fallback: bool | None = None,
        reset_circuit: bool = False,
    ) -> ExecutionModulesSnapshot:
        if graph_fsm_enabled is not None:
            self.graph_fsm_enabled = graph_fsm_enabled
        if ai_branching_enabled is not None:
            self.ai_branching_enabled = ai_branching_enabled
            if ai_branching_enabled:
                reset_circuit = True
        if ai_healing_enabled is not None:
            self.ai_healing_enabled = ai_healing_enabled
            if ai_healing_enabled:
                reset_circuit = True
        if ai_vision_enabled is not None:
            self.ai_vision_enabled = ai_vision_enabled
        if auto_sequential_fallback is not None:
            self.auto_sequential_fallback = auto_sequential_fallback
        if reset_circuit:
            self.reset_circuit()
        return self.snapshot()

    def reset_circuit(self) -> None:
        self.circuit_open = False
        self.degraded_reason = None
        self.consecutive_failures = 0

    def record_ai_success(
        self,
        latency_ms: int,
        *,
        operation: AiOperationKind = "other",
        model: str | None = None,
        usage: AiTokenUsage | None = None,
        rate_limits: GatewayRateLimitHeaders | None = None,
        input_tokens: int = 0,
        output_tokens: int = 0,
        total_tokens: int = 0,
        cached_tokens: int = 0,
        reasoning_tokens: int = 0,
    ) -> None:
        resolved_usage = usage or AiTokenUsage(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens or (input_tokens + output_tokens),
            cached_tokens=cached_tokens,
            reasoning_tokens=reasoning_tokens,
        )
        self._telemetry.record_success(
            latency_ms=latency_ms,
            operation=operation,
            model=model or self._ai_model,
            usage=resolved_usage,
            rate_limits=rate_limits,
        )
        self.total_ai_calls = self._telemetry.total_calls
        self.last_latency_ms = latency_ms
        self.consecutive_failures = 0
        self.circuit_open = False
        self.degraded_reason = None

    def record_ai_failure(
        self,
        kind: AiFailureKind,
        detail: str,
        *,
        operation: AiOperationKind = "other",
        model: str | None = None,
        rate_limits: GatewayRateLimitHeaders | None = None,
    ) -> None:
        self._telemetry.record_failure(
            kind=kind,
            detail=detail,
            operation=operation,
            model=model or self._ai_model,
            rate_limits=rate_limits,
        )
        self.total_ai_calls = self._telemetry.total_calls
        self.consecutive_failures += 1
        self.auto_fallback_count += 1

        if not self.auto_sequential_fallback:
            self.degraded_reason = detail
            return

        if kind in ("quota_exhausted", "auth_error"):
            self.circuit_open = True
            self.degraded_reason = (
                f"Лимит/доступ AI исчерпан ({detail}) — включен последовательный фолбэк"
            )
        elif kind == "unavailable" and self.consecutive_failures >= 2:
            self.circuit_open = True
            self.degraded_reason = (
                f"AI-шлюз недоступен ({detail}) — включен последовательный фолбэк"
            )
        else:
            self.degraded_reason = detail

    def record_quota_probe(self, probe: GatewayQuotaProbeResult) -> None:
        self._telemetry.record_quota_probe(probe)
        if probe.quota_exhausted and self.auto_sequential_fallback:
            self.circuit_open = True
            self.degraded_reason = probe.message_ru
        elif probe.key_valid and not probe.quota_exhausted and self.circuit_open:
            # Do not auto-clear unless key is healthy; keep explicit reset button available too
            pass

    def reset_usage_stats(self) -> LlmUsageTelemetrySnapshot:
        snap = self._telemetry.reset()
        self.total_ai_calls = 0
        self.last_latency_ms = None
        return snap

    def snapshot(self) -> ExecutionModulesSnapshot:
        usage_summary = self._telemetry.summary()
        return ExecutionModulesSnapshot(
            ai_configured=self._ai_configured,
            ai_base_url=self._ai_base_url,
            ai_model=self._ai_model,
            ai_protocol=self._ai_protocol,
            ai_effort=self._ai_effort,
            masked_api_key=self._masked_api_key,
            graph_fsm_enabled=self.graph_fsm_enabled,
            ai_branching_enabled=self.ai_branching_enabled,
            ai_healing_enabled=self.ai_healing_enabled,
            ai_vision_enabled=self.ai_vision_enabled,
            auto_sequential_fallback=self.auto_sequential_fallback,
            effective_ai_branching=self.effective_ai_branching,
            effective_ai_healing=self.effective_ai_healing,
            circuit_open=self.circuit_open,
            degraded_reason=self.degraded_reason,
            consecutive_failures=self.consecutive_failures,
            auto_fallback_count=self.auto_fallback_count,
            total_ai_calls=self.total_ai_calls,
            last_latency_ms=self.last_latency_ms,
            effective_mode_label_ru=self.compute_mode_label_ru(),
            llm_usage=usage_summary,
        )
