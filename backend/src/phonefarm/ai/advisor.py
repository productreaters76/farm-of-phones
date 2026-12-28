"""Modular Tier-2 AI Supervisor (`Closed-Loop Feedback Controller`) for bounded `ai_branch`,
Hot Runtime JSON Step Overrides (`patch_step_and_retry`), On-The-Fly Atomic JSON Preset
Rebuilding (`rebuild_presets_for_missing_target`), Domain Guard Back-Navigation
(`navigate_back_and_retry`), Self-Learning Experience Memory (`LlmExperienceStore`),
Modular `LLM Skills` (`LlmSkillsRegistry`), Block Outcome Verification, CAPTCHA Safety
Interlock Hints, and Scenario Coaching.
"""

from __future__ import annotations

import json
import time
from typing import Any, cast

from pydantic import BaseModel, ConfigDict, Field

from phonefarm.ai.client import AiGatewayError, AiStructuredClient, HttpAiGatewayClient
from phonefarm.ai.experience import LlmExperienceStore
from phonefarm.ai.modules import RuntimeModuleController
from phonefarm.ai.skills import LlmSkillsRegistry
from phonefarm.config import CoreSettings
from phonefarm.domain.action_presets import AtomicActionPreset, compile_presets_to_steps
from phonefarm.domain.scenario import (
    COMPLETE_STEP_ID,
    ElementSelector,
    HumanTypeStep,
    PauseForOperatorStep,
    PressKeyStep,
    ScenarioDefinition,
)
from phonefarm.engine.incidents import (
    AiBranchOutcome,
    BlockSemanticCheckOutcome,
    IncidentAdvice,
    IncidentAdviceAction,
    ScenarioIncident,
    SwipeDirectionName,
    detect_human_security_gate,
    extract_url_bar_from_visible_summary,
    inspect_domain_hijack,
)

_ALLOWED_SWIPE_DIRS: tuple[SwipeDirectionName, ...] = ("up", "down", "left", "right")
_ALLOWED_CONDITION_TYPES: frozenset[str] = frozenset(
    {
        "text_contains",
        "text_not_contains",
        "resource_id_exists",
        "package_is",
        "ocr_text_contains",
        "ai_context_check",
    }
)


def _extract_step_suffix_from_id(step_id: str) -> str:
    if "__" in step_id:
        return step_id.split("__", 1)[1]
    return step_id


def _normalize_condition_patch(raw_patch: dict[str, Any]) -> dict[str, str] | None:
    cleaned = {str(k): str(v).strip() for k, v in raw_patch.items() if v is not None}
    if not cleaned:
        return None
    ctype = cleaned.get("condition_type", "").lower()
    if ctype and ctype not in _ALLOWED_CONDITION_TYPES:
        if "absent" in ctype or "not" in ctype:
            cleaned["condition_type"] = "text_not_contains"
        elif "id" in ctype:
            cleaned["condition_type"] = "resource_id_exists"
        elif "pkg" in ctype or "package" in ctype:
            cleaned["condition_type"] = "package_is"
        elif "ocr" in ctype:
            cleaned["condition_type"] = "ocr_text_contains"
        elif "ai" in ctype:
            cleaned["condition_type"] = "ai_context_check"
        else:
            cleaned["condition_type"] = "text_contains"
    return cleaned


def _sanitize_patched_selector(raw_sel: Any) -> dict[str, Any] | None:
    """Validate an AI-suggested `ElementSelector` dict and reject CAPTCHA/security targets."""
    if not isinstance(raw_sel, dict) or not raw_sel:
        return None
    try:
        validated = ElementSelector.model_validate(raw_sel)
    except Exception:
        return None
    dumped = validated.model_dump(exclude_none=True)
    flat_low = json.dumps(dumped, ensure_ascii=False).lower()
    for forbidden in (
        "recaptcha-anchor",
        "rc-imageselect",
        "g-recaptcha",
        "hcaptcha",
        "cf-turnstile",
        "altcha",
        "not a robot",
        "я не робот",
    ):
        if forbidden in flat_low:
            return None
    return dumped


class LlmPresetRebuildOutcome(BaseModel):
    """Structured outcome when LLM dynamically rebuilds atomic JSON presets for a missing target."""

    model_config = ConfigDict(extra="forbid")

    used_ai: bool
    reason_ru: str = ""
    injected_presets: list[AtomicActionPreset] = Field(default_factory=list)
    latency_ms: int | None = None


class ScenarioCoachAdvice(BaseModel):
    """Actionable scenario optimization recommendations returned by `POST /api/ai/coach`."""

    model_config = ConfigDict(extra="forbid")

    used_ai: bool
    ai_model: str
    summary_ru: str
    tips: list[str] = Field(default_factory=list)
    suggested_condition_patch: dict[str, str] | None = None
    latency_ms: int | None = None


def build_heuristic_coach_tips(
    scenario: ScenarioDefinition,
    last_run_summary: dict[str, Any] | None = None,
) -> tuple[str, list[str]]:
    """Deterministic local scenario analyzer when AI is disabled or offline."""
    tips: list[str] = []
    steps = scenario.steps
    has_pause = any(isinstance(s, PauseForOperatorStep) for s in steps)

    for idx, step in enumerate(steps):
        if isinstance(step, HumanTypeStep):
            sel = step.selector
            has_res_id = bool(sel.resource_id) or any(
                bool(c.resource_id) for c in (sel.any_of or [])
            )
            if not has_res_id:
                tips.append(
                    f"Шаг #{idx + 1} «{step.title or step.id}»: добавьте точный resource_id поля "
                    "ввода (через Инспектор шагов), чтобы не зависеть от языка страницы."
                )
            next_step = steps[idx + 1] if idx + 1 < len(steps) else None
            if not isinstance(next_step, (PressKeyStep, HumanTypeStep)):
                tips.append(
                    f"После шага ввода #{idx + 1} «{step.title or step.id}» рекомендуется скрывать "
                    "клавиатуру Gboard (press_key: back), чтобы она не перекрывала нижние кнопки."
                )

    if last_run_summary:
        err = str(last_run_summary.get("error_message") or "").strip()
        status = str(last_run_summary.get("status") or "")
        if status == "failed" and err:
            tips.insert(
                0,
                f"Разбор последнего сбоя: {err} — проверьте видимость элемента прокруткой "
                "scroll_to_element или примените горячий JSON-патч САР.",
            )
        elif status == "paused_operator":
            tips.insert(
                0,
                "Последний запуск ожидает действия оператора (HITL): завершите ручную проверку "
                "на экране смартфона и нажмите «▶ Продолжить».",
            )

    if has_pause:
        tips.append(
            "В сценарии настроен контур передачи управления человеку (HITL) для защитных экранов "
            "и проверок — перед паузой убедитесь, что клавиатура скрыта."
        )

    if not tips:
        tips.append(
            "Селекторы и переходы графа выглядят стабильно: используются явные идентификаторы "
            "и ветвления активной сессии."
        )

    summary = (
        f"Локальный аудит сценария «{scenario.name}» ({len(steps)} шагов): "
        f"подготовлено рекомендаций — {len(tips[:4])}."
    )
    return summary, tips[:4]


class AiSupervisorAdvisor:
    """Tier-2 Closed-Loop AI Supervisor for `ai_branch`, JSON overrides, and Pre-Check Rebuilds."""

    def __init__(
        self,
        *,
        client: AiStructuredClient | None,
        module_controller: RuntimeModuleController,
        experience_store: LlmExperienceStore | None = None,
        skills_registry: LlmSkillsRegistry | None = None,
    ) -> None:
        self._client = client
        self._modules = module_controller
        self._experience_store = experience_store
        self._skills = skills_registry or LlmSkillsRegistry.load_default()

    @property
    def experience_store(self) -> LlmExperienceStore | None:
        return self._experience_store

    @property
    def skills_registry(self) -> LlmSkillsRegistry:
        return self._skills

    def _record_client_success(self, latency_ms: int, operation: Any) -> None:
        self._modules.record_ai_success(
            latency_ms,
            operation=operation,
            usage=getattr(self._client, "last_call_usage", None),
            rate_limits=getattr(self._client, "last_rate_limits", None),
        )

    def _record_client_failure(self, kind: Any, detail: str, operation: Any) -> None:
        self._modules.record_ai_failure(
            kind,
            detail,
            operation=operation,
            rate_limits=getattr(self._client, "last_rate_limits", None),
        )

    @classmethod
    def from_settings(
        cls,
        settings: CoreSettings,
        module_controller: RuntimeModuleController,
        *,
        client: AiStructuredClient | None = None,
        experience_store: LlmExperienceStore | None = None,
        skills_registry: LlmSkillsRegistry | None = None,
    ) -> AiSupervisorAdvisor:
        resolved_client: AiStructuredClient | None = client or (
            HttpAiGatewayClient.from_settings(settings) if module_controller.ai_configured else None
        )
        return cls(
            client=resolved_client,
            module_controller=module_controller,
            experience_store=experience_store,
            skills_registry=skills_registry,
        )

    async def rebuild_presets_for_missing_target(
        self,
        *,
        step_id: str,
        step_title: str,
        service_domain: str,
        current_url_bar: str,
        goal_intent: str,
        visible_elements: list[str],
        known_domain_presets: list[dict[str, Any]] | None = None,
        pfvf_frame: bytes | None = None,
    ) -> LlmPresetRebuildOutcome:
        """Ask Tier-2 LLM to assemble causal prerequisite atomic JSON presets from live snapshot."""
        if (
            self._client is None
            or not self._modules.ai_configured
            or self._modules.circuit_open
            or not self._modules.effective_ai_healing
        ):
            return LlmPresetRebuildOutcome(used_ai=False)

        if detect_human_security_gate(screen_activity="", visible_elements=visible_elements):
            return LlmPresetRebuildOutcome(
                used_ai=False,
                reason_ru="На экране активна проверка безопасности (CAPTCHA / 2FA).",
            )

        skills_section = self._skills.render_prompt_section("precheck_rebuilder")
        system_prompt = (
            "You are PhoneFarm Autonomous Screen Pre-Check & Causal Action Tree Controller.\n"
            f"{skills_section}\n\n"
            "Before executing `step_id`, the target form or button is NOT visible on the current "
            "mobile snapshot. Inspect `visible_elements` and `current_url_bar`. "
            "Allowed preset `kind` values: `open_navigation_drawer`, `find_and_tap`, "
            "`scroll_and_scan`, `wait_page_ready`, `operator_gate`. "
            "Respond ONLY with JSON:\n"
            "{\n"
            '  "decision": "inject_presets" | "none",\n'
            '  "reason_ru": "<short Russian explanation>",\n'
            '  "injected_presets": [\n'
            "    {\n"
            '      "preset_id": "<unique_id>",\n'
            '      "kind": "open_navigation_drawer" | "find_and_tap" | "scroll_and_scan",\n'
            '      "intent": "<intent>",\n'
            '      "title_ru": "<Russian title>",\n'
            '      "service_domain": "<domain>",\n'
            '      "requires_capability": null | "<parent_capability>",\n'
            '      "unlocks_capabilities": ["<unlocked_capability>"],\n'
            '      "params": {"target_text": "<optional text>", "timeout_ms": 4000}\n'
            "    }\n"
            "  ]\n"
            "}"
        )
        payload: dict[str, Any] = {
            "step_id": step_id,
            "step_title": step_title,
            "service_domain": service_domain,
            "current_url_bar": current_url_bar,
            "goal_intent": goal_intent,
            "visible_elements": visible_elements[:45],
            "known_domain_presets": (known_domain_presets or [])[:6],
        }
        if self._experience_store is not None and service_domain:
            payload["experience_memory"] = self._experience_store.build_prompt_memory(
                service_domain,
                _extract_step_suffix_from_id(step_id),
            )
        frame_for_ai = pfvf_frame if self._modules.ai_vision_enabled else None

        t0 = time.monotonic()
        try:
            raw = await self._client.complete_json(
                system_prompt=system_prompt,
                user_prompt=json.dumps(payload, ensure_ascii=False),
                pfvf_frame=frame_for_ai,
            )
        except AiGatewayError as exc:
            self._record_client_failure(exc.error_kind, str(exc), "ai_healing")
            return LlmPresetRebuildOutcome(used_ai=False)
        except Exception as exc:
            self._record_client_failure("unavailable", str(exc), "ai_healing")
            return LlmPresetRebuildOutcome(used_ai=False)

        latency_ms = int((time.monotonic() - t0) * 1000)
        raw_list = raw.get("injected_presets")
        if not isinstance(raw_list, list) or not raw_list:
            self._record_client_success(latency_ms, "ai_healing")
            return LlmPresetRebuildOutcome(
                used_ai=True,
                reason_ru=str(raw.get("reason_ru") or ""),
                injected_presets=[],
                latency_ms=latency_ms,
            )

        validated: list[AtomicActionPreset] = []
        for item in raw_list[:4]:
            if not isinstance(item, dict):
                continue
            try:
                preset = AtomicActionPreset.model_validate(item)
                compile_presets_to_steps([preset])
                validated.append(preset)
            except Exception:
                continue

        if not validated:
            self._record_client_failure(
                "invalid_response",
                "LLM предложил некорректные или запрещённые пресеты",
                "ai_healing",
            )
            return LlmPresetRebuildOutcome(used_ai=False, latency_ms=latency_ms)

        self._record_client_success(latency_ms, "ai_healing")
        return LlmPresetRebuildOutcome(
            used_ai=True,
            reason_ru=str(raw.get("reason_ru") or "LLM пересобрал маршрут по слепку экрана"),
            injected_presets=validated,
            latency_ms=latency_ms,
        )

    async def coach_scenario(
        self,
        *,
        scenario: ScenarioDefinition,
        last_run_summary: dict[str, Any] | None = None,
        visible_elements: list[str] | None = None,
        screen_package: str = "",
        pfvf_frame: bytes | None = None,
    ) -> ScenarioCoachAdvice:
        """Analyze scenario graph, recent run logs, and current screen to give practical tips."""
        ai_model = self._modules.snapshot().ai_model or "grok-4.7"
        can_use_ai = (
            self._client is not None
            and self._modules.ai_configured
            and not self._modules.circuit_open
            and (self._modules.ai_branching_enabled or self._modules.ai_healing_enabled)
        )
        if not can_use_ai or self._client is None:
            summary, tips = build_heuristic_coach_tips(scenario, last_run_summary)
            return ScenarioCoachAdvice(
                used_ai=False,
                ai_model=ai_model,
                summary_ru=summary,
                tips=tips,
            )

        steps_summary = [
            {
                "index": i + 1,
                "id": st.id,
                "title": st.title,
                "action": st.action,
                "block_id": st.block_id,
            }
            for i, st in enumerate(scenario.steps[:24])
        ]
        system_prompt = (
            "You are PhoneFarm Scenario Coach. Give 2 to 4 concise, practical Russian tips to "
            "make this mobile automation scenario faster and more reliable (e.g., better "
            "resource_id selectors, hiding Gboard keyboard, active session branching, condition "
            "blocks). Strict rule: NEVER advise bypassing or auto-solving CAPTCHA, anti-bot "
            "challenges, or 2FA — always recommend pause_for_operator (human-in-the-loop) for "
            "security gates. Allowed `condition_type` values are strictly: "
            "text_contains, text_not_contains, resource_id_exists, package_is, "
            "ocr_text_contains, ai_context_check. Respond ONLY with JSON:\n"
            "{\n"
            '  "summary_ru": "<1 short Russian sentence>",\n'
            '  "tips": ["<tip 1 in Russian>", "<tip 2 in Russian>"],\n'
            '  "suggested_condition_patch": null | {"condition_type": "<allowed_type>", '
            '"condition_value": "<val>"}\n'
            "}"
        )
        user_payload = {
            "scenario_id": scenario.id,
            "scenario_name": scenario.name,
            "steps_summary": steps_summary,
            "blocks_count": len(scenario.blocks or []),
            "last_run": last_run_summary,
            "screen_package": screen_package,
            "visible_elements": (visible_elements or [])[:20],
        }
        frame_for_ai = (
            pfvf_frame
            if (
                self._modules.ai_vision_enabled
                and not detect_human_security_gate(
                    screen_activity="",
                    visible_elements=visible_elements or [],
                )
            )
            else None
        )

        t0 = time.monotonic()
        try:
            raw = await self._client.complete_json(
                system_prompt=system_prompt,
                user_prompt=json.dumps(user_payload, ensure_ascii=False),
                pfvf_frame=frame_for_ai,
            )
        except AiGatewayError as exc:
            self._record_client_failure(exc.error_kind, str(exc), "ai_coach")
            summary, tips = build_heuristic_coach_tips(scenario, last_run_summary)
            return ScenarioCoachAdvice(
                used_ai=False,
                ai_model=ai_model,
                summary_ru=summary,
                tips=tips,
            )
        except Exception as exc:
            self._record_client_failure("unavailable", str(exc), "ai_coach")
            summary, tips = build_heuristic_coach_tips(scenario, last_run_summary)
            return ScenarioCoachAdvice(
                used_ai=False,
                ai_model=ai_model,
                summary_ru=summary,
                tips=tips,
            )

        latency_ms = int((time.monotonic() - t0) * 1000)
        self._record_client_success(latency_ms, "ai_coach")

        raw_tips = raw.get("tips")
        cleaned_tips = (
            [str(t).strip() for t in raw_tips if str(t).strip()]
            if isinstance(raw_tips, list)
            else []
        )
        if not cleaned_tips:
            _, cleaned_tips = build_heuristic_coach_tips(scenario, last_run_summary)

        summary_ru = (
            str(raw.get("summary_ru") or "").strip()
            or f"AI-рекомендации для сценария «{scenario.name}» готовы."
        )
        raw_patch = raw.get("suggested_condition_patch")
        patch = (
            _normalize_condition_patch(raw_patch)
            if isinstance(raw_patch, dict) and raw_patch
            else None
        )

        return ScenarioCoachAdvice(
            used_ai=True,
            ai_model=ai_model,
            summary_ru=summary_ru,
            tips=cleaned_tips[:5],
            suggested_condition_patch=patch,
            latency_ms=latency_ms,
        )

    async def verify_block_outcome(
        self,
        *,
        block_id: str,
        block_title: str,
        goal_ru: str,
        visible_elements: list[str],
        screen_package: str = "",
        pfvf_frame: bytes | None = None,
    ) -> BlockSemanticCheckOutcome:
        """Flexible AI semantic check of block completion (`BlockVerificationSpec`)."""
        if (
            self._client is None
            or not self._modules.ai_configured
            or self._modules.circuit_open
            or not (self._modules.ai_branching_enabled or self._modules.ai_healing_enabled)
        ):
            return BlockSemanticCheckOutcome(
                used_ai=False,
                verified=True,
                summary_ru="Детерминированная проверка блока пройдена (AI-проверка отключена).",
            )

        if detect_human_security_gate(
            screen_activity="",
            visible_elements=visible_elements,
        ):
            return BlockSemanticCheckOutcome(
                used_ai=False,
                verified=False,
                summary_ru="На экране активна проверка безопасности (CAPTCHA/2FA).",
            )

        system_prompt = (
            "You are PhoneFarm Closed-Loop Quality Auditor. Verify if the mobile screen matches "
            "the block goal. If `id=url_bar` shows an unrelated foreign or advertising website "
            "(e.g., `gclid=`, `doubleclick`, or a domain different from the target service in "
            "`goal_ru`), `verified` MUST be `false`. Respond ONLY with JSON: "
            '{"verified": true | false, "summary_ru": "<1 short Russian sentence>"}'
        )
        payload = {
            "block_id": block_id,
            "block_title": block_title,
            "goal_ru": goal_ru,
            "screen_package": screen_package,
            "visible_elements": visible_elements[:55],
        }
        frame_for_ai = pfvf_frame if self._modules.ai_vision_enabled else None

        t0 = time.monotonic()
        try:
            raw = await self._client.complete_json(
                system_prompt=system_prompt,
                user_prompt=json.dumps(payload, ensure_ascii=False),
                pfvf_frame=frame_for_ai,
            )
        except AiGatewayError as exc:
            self._record_client_failure(exc.error_kind, str(exc), "ai_verification")
            return BlockSemanticCheckOutcome(
                used_ai=False,
                verified=True,
                summary_ru="Детерминированная проверка блока пройдена (резерв без AI).",
            )
        except Exception as exc:
            self._record_client_failure("unavailable", str(exc), "ai_verification")
            return BlockSemanticCheckOutcome(
                used_ai=False,
                verified=True,
                summary_ru="Детерминированная проверка блока пройдена (резерв без AI).",
            )

        latency_ms = int((time.monotonic() - t0) * 1000)
        self._record_client_success(latency_ms, "ai_verification")
        verified_val = bool(raw.get("verified", True))
        summary = str(raw.get("summary_ru") or "").strip() or (
            "AI подтвердил выполнение цели блока."
            if verified_val
            else "Цель блока не подтверждена."
        )
        return BlockSemanticCheckOutcome(
            used_ai=True,
            verified=verified_val,
            summary_ru=summary,
            latency_ms=latency_ms,
        )

    async def choose_branch(
        self,
        *,
        step_id: str,
        goal: str,
        branches: dict[str, str],
        visible_elements: list[str],
        screen_package: str = "",
        screen_activity: str = "",
        pfvf_frame: bytes | None = None,
    ) -> AiBranchOutcome:
        if detect_human_security_gate(
            screen_activity=screen_activity,
            visible_elements=visible_elements,
        ):
            return AiBranchOutcome(
                used_ai=False,
                reason="Обнаружен активный экран проверки безопасности/2FA — передача человеку",
            )

        if self._client is None or not self._modules.effective_ai_branching:
            return AiBranchOutcome(
                used_ai=False,
                reason=self._modules.degraded_reason or "Модуль AI-ветвлений отключен",
            )

        allowed_keys = list(branches.keys())
        system_prompt = (
            "You are PhoneFarm FSM Router. Inspect the mobile screen state and select strictly "
            "ONE branch key from `allowed_branches`. Never invent keys. Respond ONLY with a JSON "
            'object: {"branch": "<key>", "reason": "<brief Russian explanation>"}.'
        )
        user_payload: dict[str, Any] = {
            "step_id": step_id,
            "goal": goal,
            "allowed_branches": allowed_keys,
            "screen_package": screen_package,
            "screen_activity": screen_activity,
            "visible_elements": visible_elements,
        }
        if self._experience_store is not None:
            url_hint = extract_url_bar_from_visible_summary(visible_elements)
            user_payload["experience_memory"] = self._experience_store.build_prompt_memory(
                url_hint,
                _extract_step_suffix_from_id(step_id),
            )
        frame_for_ai = pfvf_frame if self._modules.ai_vision_enabled else None

        t0 = time.monotonic()
        try:
            raw = await self._client.complete_json(
                system_prompt=system_prompt,
                user_prompt=json.dumps(user_payload, ensure_ascii=False),
                pfvf_frame=frame_for_ai,
            )
        except AiGatewayError as exc:
            self._record_client_failure(exc.error_kind, str(exc), "ai_branch")
            return AiBranchOutcome(
                used_ai=False,
                reason=f"Авто-фолбэк без AI ({exc})",
            )
        except Exception as exc:
            self._record_client_failure("unavailable", str(exc), "ai_branch")
            return AiBranchOutcome(
                used_ai=False,
                reason=f"Авто-фолбэк без AI ({exc})",
            )

        latency_ms = int((time.monotonic() - t0) * 1000)
        chosen_key = str(raw.get("branch", "")).strip()
        if chosen_key not in branches:
            self._record_client_failure(
                "invalid_response",
                f"Недопустимая ветка «{chosen_key}» (разрешены: {allowed_keys})",
                "ai_branch",
            )
            return AiBranchOutcome(
                used_ai=False,
                reason=f"AI вернул неизвестную ветку «{chosen_key}» — включен фолбэк",
                latency_ms=latency_ms,
            )

        self._record_client_success(latency_ms, "ai_branch")
        reason = str(raw.get("reason", "")).strip() or f"Выбрана ветка «{chosen_key}»"
        return AiBranchOutcome(
            used_ai=True,
            branch_key=chosen_key,
            target_step_id=branches[chosen_key],
            reason=reason,
            latency_ms=latency_ms,
        )

    async def advise(self, incident: ScenarioIncident) -> IncidentAdvice:
        return await self.advise_with_context(incident)

    async def advise_with_context(
        self,
        incident: ScenarioIncident,
        *,
        allowed_step_ids: list[str] | None = None,
        pfvf_frame: bytes | None = None,
    ) -> IncidentAdvice:
        if incident.requires_human_security_gate:
            hint = incident.security_gate_hint_ru.strip() or (
                "Обнаружена активная проверка безопасности (CAPTCHA / 2FA) — "
                "выполните её вручную в окне смартфона и нажмите «▶ Продолжить»."
            )
            return IncidentAdvice(
                action="escalate_human",
                reason=hint,
                security_hint_ru=hint,
            )

        if self._client is None or not self._modules.effective_ai_healing:
            return IncidentAdvice(
                action="escalate_human",
                reason=self._modules.degraded_reason
                or "Модуль AI-саморемонта отключен — передано оператору.",
            )

        current_url = incident.current_url_bar or extract_url_bar_from_visible_summary(
            incident.visible_elements_sample
        )
        hijack = (
            inspect_domain_hijack(current_url, incident.service_domain)
            if incident.service_domain
            else None
        )
        domain_hijack_detected = bool(incident.domain_hijack_reason) or (hijack is not None)
        hijack_warning = incident.domain_hijack_reason or (
            hijack.reason_ru if hijack is not None else ""
        )
        step_suffix = _extract_step_suffix_from_id(incident.step_id)
        domain_for_mem = incident.service_domain or current_url

        valid_jumps = set(allowed_step_ids or []) | {COMPLETE_STEP_ID}
        skills_section = self._skills.render_prompt_section("supervisor_advisor")
        system_prompt = (
            "You are PhoneFarm Closed-Loop Feedback Controller (Tier-2 AI Supervisor).\n"
            f"{skills_section}\n\n"
            "Analyze why the mobile UI step failed against visible_elements. "
            "NEVER attempt to click, solve, or bypass CAPTCHA, anti-bot widgets, or 2FA — "
            "return `escalate_human` immediately if an unsolved security gate is present. "
            "DOMAIN GUARD RULE: Check `id=url_bar` / `current_url_bar` against target "
            "`service_domain` (`target_service_domain`). If `url_bar` left `service_domain` to "
            "a foreign or advertising website (e.g., `gclid=`, `doubleclick`, or an unrelated "
            "landing page), NEVER click buttons, language selectors, or banners on the foreign "
            "landing page and NEVER patch selectors to match the foreign site — always choose "
            "`navigate_back_and_retry` (or `jump_to_step` to the block's `open_login` step) to "
            "return back to `service_domain`. "
            "CAUSAL BURGER MENU RULE: If `Sign in` or `Create account` is missing on the landing "
            "page and a burger menu button (`☰`, `Open navigation`, `menu-toggle`) is visible, "
            'choose `tap_element_and_retry` with `target_text: "☰"` (or `Open navigation`) to '
            "reveal the hidden navigation drawer first! "
            "If still on the target `service_domain` and the target input/button has a different "
            "selector (`resource_id`, `text`, `text_contains`, `content_desc`), prefer "
            "`patch_step_and_retry` with `patched_selector` so the step JSON is hot-patched "
            "cleanly. Respond ONLY with a JSON object:\n"
            "{\n"
            '  "action": "navigate_back_and_retry" | "patch_step_and_retry" | '
            '"tap_element_and_retry" | "swipe_and_retry" | "jump_to_step" | "retry_step" | '
            '"skip_step" | "escalate_human",\n'
            '  "patched_selector": null | {"resource_id": "...", "text_contains": "..."},\n'
            '  "target_text": "<optional visible button/banner text to dismiss or burger ☰>",\n'
            '  "target_resource_id": "<optional Android/DOM id to tap>",\n'
            '  "swipe_direction": "up" | "down" | "left" | "right",\n'
            '  "goto_step_id": "<optional step_id from allowed_step_ids>",\n'
            '  "reason": "<brief Russian explanation>"\n'
            "}"
        )
        user_payload: dict[str, Any] = {
            "failed_step_id": incident.step_id,
            "failed_step_action": incident.step_action,
            "error_message": incident.error_message,
            "screen_package": incident.screen_package,
            "screen_activity": incident.screen_activity,
            "target_service_domain": incident.service_domain,
            "current_url_bar": current_url,
            "domain_hijack_detected": domain_hijack_detected,
            "domain_hijack_warning": hijack_warning,
            "visible_elements": incident.visible_elements_sample,
            "allowed_step_ids": sorted(valid_jumps),
        }
        if self._experience_store is not None:
            user_payload["experience_memory"] = self._experience_store.build_prompt_memory(
                domain_for_mem,
                step_suffix,
            )
        frame_for_ai = pfvf_frame if self._modules.ai_vision_enabled else None

        t0 = time.monotonic()
        try:
            raw = await self._client.complete_json(
                system_prompt=system_prompt,
                user_prompt=json.dumps(user_payload, ensure_ascii=False),
                pfvf_frame=frame_for_ai,
            )
        except AiGatewayError as exc:
            self._record_client_failure(exc.error_kind, str(exc), "ai_healing")
            return IncidentAdvice(
                action="escalate_human",
                reason=f"AI-супервизор недоступен ({exc}) — решение передано оператору.",
            )
        except Exception as exc:
            self._record_client_failure("unavailable", str(exc), "ai_healing")
            return IncidentAdvice(
                action="escalate_human",
                reason=f"Сбой AI-супервизора ({exc}) — решение передано оператору.",
            )

        latency_ms = int((time.monotonic() - t0) * 1000)
        action_raw = str(raw.get("action", "")).strip()
        reason = str(raw.get("reason", "")).strip() or "Решение AI-супервизора (Уровень 2)"

        if action_raw == "patch_step_and_retry":
            cleaned_sel = _sanitize_patched_selector(raw.get("patched_selector"))
            if cleaned_sel is None:
                return IncidentAdvice(
                    action="escalate_human",
                    reason=(
                        "AI предложил некорректный или защищённый селектор — передано оператору."
                    ),
                    latency_ms=latency_ms,
                )
            exp = self._experience_store
            if exp is not None and exp.is_selector_known_failed(
                domain_for_mem,
                step_suffix,
                cleaned_sel,
            ):
                self._record_client_failure(
                    "invalid_response",
                    f"Повтор ранее провального селектора на {domain_for_mem}/{step_suffix}",
                    "ai_healing",
                )
                return IncidentAdvice(
                    action="escalate_human",
                    reason=(
                        "AI предложил селектор из черного списка неудач самообучения — "
                        "повтор заблокирован, передано оператору."
                    ),
                    latency_ms=latency_ms,
                )
            self._record_client_success(latency_ms, "ai_healing")
            return IncidentAdvice(
                action="patch_step_and_retry",
                patched_selector=cleaned_sel,
                reason=reason,
                latency_ms=latency_ms,
            )

        if action_raw == "tap_element_and_retry":
            t_text = str(raw.get("target_text") or "").strip() or None
            t_id = str(raw.get("target_resource_id") or "").strip() or None
            if not t_text and not t_id:
                return IncidentAdvice(
                    action="escalate_human",
                    reason="AI не указал селектор для закрытия окна — передано оператору.",
                    latency_ms=latency_ms,
                )
            self._record_client_success(latency_ms, "ai_healing")
            return IncidentAdvice(
                action="tap_element_and_retry",
                target_text=t_text,
                target_resource_id=t_id,
                reason=reason,
                latency_ms=latency_ms,
            )

        if action_raw == "swipe_and_retry":
            raw_dir = str(raw.get("swipe_direction") or "up").strip().lower()
            swipe_dir: SwipeDirectionName = raw_dir if raw_dir in _ALLOWED_SWIPE_DIRS else "up"
            self._record_client_success(latency_ms, "ai_healing")
            return IncidentAdvice(
                action="swipe_and_retry",
                swipe_direction=swipe_dir,
                reason=reason,
                latency_ms=latency_ms,
            )

        if action_raw == "jump_to_step":
            goto_id = str(raw.get("goto_step_id") or "").strip()
            if goto_id not in valid_jumps:
                return IncidentAdvice(
                    action="escalate_human",
                    reason=f"AI предложил недопустимый переход «{goto_id}» — передано оператору.",
                    latency_ms=latency_ms,
                )
            self._record_client_success(latency_ms, "ai_healing")
            return IncidentAdvice(
                action="jump_to_step",
                goto_step_id=goto_id,
                reason=reason,
                latency_ms=latency_ms,
            )

        if action_raw in (
            "navigate_back_and_retry",
            "retry_step",
            "skip_step",
            "fail_run",
            "escalate_human",
        ):
            self._record_client_success(latency_ms, "ai_healing")
            return IncidentAdvice(
                action=cast(IncidentAdviceAction, action_raw),
                reason=reason,
                latency_ms=latency_ms,
            )

        self._record_client_failure(
            "invalid_response", f"Неизвестное действие «{action_raw}»", "ai_healing"
        )
        return IncidentAdvice(
            action="escalate_human",
            reason=f"AI вернул неизвестное действие «{action_raw}» — передано оператору.",
            latency_ms=latency_ms,
        )
