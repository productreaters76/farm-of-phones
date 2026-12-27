"""Make.com-style AI Scenario Generator powered by Grok 4.7 + Preset Blueprints (Track 06-12)."""

from __future__ import annotations

import json
import random
import re
import time
from typing import Any

from pydantic import BaseModel, ConfigDict

from phonefarm.ai.client import AiGatewayError, AiStructuredClient, HttpAiGatewayClient
from phonefarm.ai.modules import RuntimeModuleController
from phonefarm.config import CoreSettings
from phonefarm.domain.scenario import BlockFaultPolicy
from phonefarm.domain.service_blocks import (
    BlockCompileRequest,
    CompiledPipelineResult,
    PipelineBlock,
    ServiceRegistry,
    SessionPolicyKind,
    compile_block_pipeline,
)

_ALLOWED_BLOCK_KINDS: frozenset[str] = frozenset(
    {"service_action", "ai_branch", "condition_branch", "operator_pause"}
)


def _fresh_email() -> str:
    stamp = str(int(time.time() * 1000))[-6:]
    rnd = random.randint(100, 999)
    return f"phonefarm.make.{stamp}{rnd}@mailinator.com"


class ScenarioPresetSpec(BaseModel):
    """Pre-built Make.com-style scenario template ready for 1-click load or AI customization."""

    model_config = ConfigDict(extra="forbid")

    id: str
    title_ru: str
    icon: str
    description_ru: str
    sample_prompt_ru: str
    blocks: list[PipelineBlock]


class AiGenerateScenarioRequest(BaseModel):
    """Payload for `POST /api/blocks/generate-ai`."""

    model_config = ConfigDict(extra="forbid")

    prompt: str = ""
    preset_id: str | None = None
    save_to_catalog: bool = False


class AiGeneratedScenarioResult(BaseModel):
    """Internal result combining AI telemetry and compiled `Scenario DSL v1.4-v1.5` pipeline."""

    model_config = ConfigDict(extra="forbid")

    used_ai: bool
    ai_model: str
    summary_ru: str
    latency_ms: int | None = None
    compiled: CompiledPipelineResult


def build_default_presets() -> list[ScenarioPresetSpec]:
    """Return built-in Make.com-style scenario presets (credentials resolved via PostgreSQL)."""
    return [
        ScenarioPresetSpec(
            id="preset_adaptive_multi_service_login",
            title_ru="Адаптивный вход на сервисы (САР: Google -> Яндекс -> Proton -> Магазин)",
            icon="🌐",
            description_ru=(
                "Многосервисный конвейер с изоляцией сбоев, доменной памятью, базой "
                "PostgreSQL EntityVaultDB и самокоррекцией САР."
            ),
            sample_prompt_ru=(
                "Прогони адаптивный вход последовательно по сервисам google.com, ya.ru, "
                "account.proton.me и выполни полный вход на automationexercise.com."
            ),
            blocks=[
                PipelineBlock(
                    block_id="b1_google_probe",
                    kind="service_action",
                    service_id="adaptive_web_login",
                    action_id="adaptive_login",
                    fault_policy="isolate_and_continue",
                    ai_enabled=True,
                    params={
                        "login_url": "https://accounts.google.com/AddSession?hl=ru",
                        "auth_mode": "safe_adaptive_probe",
                        "login": "zia.probe@gmail.com",
                    },
                ),
                PipelineBlock(
                    block_id="b2_yandex_probe",
                    kind="service_action",
                    service_id="adaptive_web_login",
                    action_id="adaptive_login",
                    fault_policy="isolate_and_continue",
                    ai_enabled=True,
                    params={
                        "login_url": "https://passport.yandex.ru/auth",
                        "auth_mode": "safe_adaptive_probe",
                        "login": "zia.probe@yandex.ru",
                    },
                ),
                PipelineBlock(
                    block_id="b3_proton_probe",
                    kind="service_action",
                    service_id="adaptive_web_login",
                    action_id="adaptive_login",
                    fault_policy="isolate_and_continue",
                    ai_enabled=True,
                    params={
                        "login_url": "https://account.proton.me/login",
                        "auth_mode": "safe_adaptive_probe",
                        "login": "zia.probe@proton.me",
                    },
                ),
                PipelineBlock(
                    block_id="b4_shop_vault_login",
                    kind="service_action",
                    service_id="adaptive_web_login",
                    action_id="adaptive_login",
                    fault_policy="isolate_and_continue",
                    ai_enabled=True,
                    params={
                        "login_url": "https://automationexercise.com/login",
                        "auth_mode": "full_or_ask_operator",
                        "login": "",
                        "password": "",
                    },
                ),
            ],
        ),
        ScenarioPresetSpec(
            id="preset_multi_search_and_note",
            title_ru="Два разных поиска в Google + Заметка",
            icon="🔎",
            description_ru=(
                "Два независимых блока поиска со своими запросами подряд "
                "и запись результата в Fossify Notes."
            ),
            sample_prompt_ru=(
                "Сначала найди в Google курс биткоина сегодня, потом вторым блоком найди "
                "погоду в Санкт-Петербурге и сохрани заметку «Дайджест проверен»."
            ),
            blocks=[
                PipelineBlock(
                    block_id="b1_google_search",
                    kind="service_action",
                    service_id="google_search",
                    action_id="search",
                    ai_enabled=True,
                    params={"query": "Курс биткоина сегодня"},
                ),
                PipelineBlock(
                    block_id="b2_google_search",
                    kind="service_action",
                    service_id="google_search",
                    action_id="search",
                    ai_enabled=True,
                    params={"query": "Погода в Санкт-Петербурге"},
                ),
                PipelineBlock(
                    block_id="b3_fossify_note",
                    kind="service_action",
                    service_id="fossify_notes",
                    action_id="create_note",
                    params={"note_text": "Дайджест: курс BTC и погода в СПб проверены"},
                ),
            ],
        ),
        ScenarioPresetSpec(
            id="preset_smart_shop_relogin",
            title_ru="Умный вход в магазин + Проверка сессии",
            icon="🛒",
            description_ru=(
                "Автоматический выход при активной сессии, AI-развилка Grok "
                "и вход с подгрузкой пароля из PostgreSQL EntityVaultDB."
            ),
            sample_prompt_ru=(
                "Войди в аккаунт магазина automationexercise.com (если уже вошли — "
                "выйди и войди заново с AI-проверкой) и убедись, что профиль открыт."
            ),
            blocks=[
                PipelineBlock(
                    block_id="b1_shop_login",
                    kind="service_action",
                    service_id="automationexercise",
                    action_id="login",
                    session_policy="relogin",
                    ai_enabled=True,
                    params={
                        "email": "phonefarm.verified.20261220@mailinator.com",
                        "password": "",
                        "login_url": "https://automationexercise.com/login",
                    },
                ),
                PipelineBlock(
                    block_id="b2_shop_verify",
                    kind="service_action",
                    service_id="automationexercise",
                    action_id="verify_session",
                    params={"expected_text": "Logged in as"},
                ),
            ],
        ),
        ScenarioPresetSpec(
            id="preset_shop_registration",
            title_ru="Регистрация нового аккаунта на сайте",
            icon="📝",
            description_ru=(
                "Полная регистрация нового профиля на automationexercise.com "
                "со свежим уникальным Email и проверкой входа."
            ),
            sample_prompt_ru=(
                "Зарегистрируй нового пользователя Ivan Petrov из города Moscow "
                "на сайте automationexercise.com и проверь успешную авторизацию."
            ),
            blocks=[
                PipelineBlock(
                    block_id="b1_shop_register",
                    kind="service_action",
                    service_id="automationexercise",
                    action_id="register",
                    ai_enabled=True,
                    params={
                        "account_name": "Alexey Smirnov",
                        "email": _fresh_email(),
                        "password": "",
                        "first_name": "Alexey",
                        "last_name": "Smirnov",
                        "address": "Nevsky Prospect 28",
                        "state": "Leningrad Oblast",
                        "city": "Saint Petersburg",
                        "zipcode": "191186",
                        "mobile_number": "+79991234567",
                    },
                ),
                PipelineBlock(
                    block_id="b2_verify_new_acc",
                    kind="service_action",
                    service_id="automationexercise",
                    action_id="verify_session",
                    params={"expected_text": "Logged in as"},
                ),
            ],
        ),
        ScenarioPresetSpec(
            id="preset_notes_and_android_settings",
            title_ru="APK Заметка (UTF-8) + Настройки Android",
            icon="📦",
            description_ru=(
                "Автоустановка Fossify Notes, физический ввод русской заметки "
                "по Gboard и переход в системные Настройки."
            ),
            sample_prompt_ru=(
                "Создай заметку на русском языке в приложении Fossify Notes, "
                "а затем открой системные Настройки Android в разделе Battery."
            ),
            blocks=[
                PipelineBlock(
                    block_id="b1_apk_note",
                    kind="service_action",
                    service_id="fossify_notes",
                    action_id="create_note",
                    params={"note_text": "Заметка Make Studio: кириллица и Gboard OK!"},
                ),
                PipelineBlock(
                    block_id="b2_sys_settings",
                    kind="service_action",
                    service_id="android_settings",
                    action_id="navigate_section",
                    ai_enabled=True,
                    params={"section_title": "Battery", "expected_text": "Battery"},
                ),
            ],
        ),
        ScenarioPresetSpec(
            id="preset_form_operator_hitl",
            title_ru="Веб-форма с паузой оператора (HITL)",
            icon="🛡️",
            description_ru=(
                "Выбор интерактивной опции формы, подсказка САР по активной CAPTCHA "
                "для человека-оператора и надежный Submit с пост-проверкой координат."
            ),
            sample_prompt_ru=(
                "Открой тестовую форму Google с проверкой безопасности, выбери живую опцию "
                "и поставь паузу оператору для ручного подтверждения CAPTCHA."
            ),
            blocks=[
                PipelineBlock(
                    block_id="b1_form_hitl",
                    kind="service_action",
                    service_id="google_recaptcha_demo",
                    action_id="captcha_form_hitl",
                    params={
                        "favorite_color": "Green",
                        "form_url": "https://www.google.com/recaptcha/api2/demo",
                    },
                )
            ],
        ),
    ]


class AiScenarioGenerator:
    """Synthesizes Make.com-style `PipelineBlock[]` flows from natural language prompts via Grok."""

    def __init__(
        self,
        *,
        registry: ServiceRegistry,
        module_controller: RuntimeModuleController,
        client: AiStructuredClient | None = None,
    ) -> None:
        self._registry = registry
        self._modules = module_controller
        self._client = client

    @classmethod
    def from_settings(
        cls,
        *,
        settings: CoreSettings,
        registry: ServiceRegistry,
        module_controller: RuntimeModuleController,
        client: AiStructuredClient | None = None,
    ) -> AiScenarioGenerator:
        active_client: AiStructuredClient | None = client
        if active_client is None and module_controller.ai_configured:
            active_client = HttpAiGatewayClient.from_settings(settings)
        return cls(
            registry=registry,
            module_controller=module_controller,
            client=active_client,
        )

    def list_presets(self) -> list[ScenarioPresetSpec]:
        return build_default_presets()

    def _find_preset(self, preset_id: str | None) -> ScenarioPresetSpec | None:
        if not preset_id:
            return None
        for p in build_default_presets():
            if p.id == preset_id:
                return p
        return None

    def _build_service_catalog_schema(self) -> list[dict[str, Any]]:
        catalog_items: list[dict[str, Any]] = []
        for svc in self._registry.list_services():
            actions_list: list[dict[str, Any]] = []
            for act in svc.actions:
                actions_list.append(
                    {
                        "action_id": act.id,
                        "intent": act.intent,
                        "name": act.name,
                        "description": act.description,
                        "supports_ai_branch": act.supports_ai_branch,
                        "supports_session_policy": act.supports_session_policy,
                        "parameters": [
                            {
                                "key": p.key,
                                "label_ru": p.label_ru,
                                "default_value": p.default_value,
                            }
                            for p in act.parameters
                        ],
                    }
                )
            catalog_items.append(
                {
                    "service_id": svc.id,
                    "name": svc.name,
                    "category": svc.category,
                    "actions": actions_list,
                }
            )
        return catalog_items

    def _sanitize_blocks(self, raw_blocks: list[Any]) -> list[PipelineBlock]:
        sanitized: list[PipelineBlock] = []
        for raw in raw_blocks:
            if not isinstance(raw, dict):
                continue
            raw_kind = str(raw.get("kind", "service_action")).strip()
            if raw_kind not in _ALLOWED_BLOCK_KINDS:
                raw_kind = "service_action"
            idx = len(sanitized) + 1

            if raw_kind == "service_action":
                svc_id = str(raw.get("service_id", "")).strip()
                act_id = str(raw.get("action_id", "")).strip()
                svc = self._registry.get_service(svc_id)
                if svc is None:
                    continue
                act = svc.get_action(act_id) or (svc.actions[0] if svc.actions else None)
                if act is None:
                    continue

                raw_params = raw.get("params")
                in_params = raw_params if isinstance(raw_params, dict) else {}
                merged_params: dict[str, str] = {}
                for p_spec in act.parameters:
                    val = str(in_params.get(p_spec.key, "")).strip()
                    if not val:
                        val = (
                            _fresh_email()
                            if (act.id == "register" and p_spec.key == "email")
                            else p_spec.default_value
                        )
                    merged_params[p_spec.key] = val

                raw_pol = str(raw.get("session_policy", act.default_session_policy)).strip()
                pol: SessionPolicyKind = (
                    "skip_if_active" if raw_pol == "skip_if_active" else "relogin"
                )
                ai_flag = (
                    bool(raw.get("ai_enabled", act.supports_ai_branch))
                    if act.supports_ai_branch
                    else False
                )
                fault_pol: BlockFaultPolicy = (
                    "isolate_and_continue" if svc.id == "adaptive_web_login" else "stop_on_error"
                )
                sanitized.append(
                    PipelineBlock(
                        block_id=f"b{idx}_{svc.id}_{act.id}",
                        kind="service_action",
                        title=str(raw.get("title", "")).strip(),
                        service_id=svc.id,
                        action_id=act.id,
                        session_policy=pol,
                        fault_policy=fault_pol,
                        ai_enabled=ai_flag,
                        params=merged_params,
                    )
                )
            elif raw_kind == "ai_branch":
                goal = (
                    str(raw.get("goal", "")).strip()
                    or "Проверь экран смартфона: если шаг выполнен — выбери continue_next; "
                    "иначе finish_now."
                )
                sanitized.append(
                    PipelineBlock(
                        block_id=f"b{idx}_ai_decision",
                        kind="ai_branch",
                        title=str(raw.get("title", "")).strip()
                        or "🤖 AI-Развилка: Проверка экрана",
                        goal=goal,
                        branches={"continue_next": "__next__", "finish_now": "__complete__"},
                        branch_labels={
                            "continue_next": "🤖 AI: Продолжить",
                            "finish_now": "🤖 AI: Завершить",
                        },
                        fallback_target="__next__",
                    )
                )
            elif raw_kind == "condition_branch":
                p_cand = raw.get("params")
                raw_p: dict[str, Any] = p_cand if isinstance(p_cand, dict) else {}
                needle = str(raw_p.get("text_contains", "Logged in as")).strip() or "Logged in as"
                sanitized.append(
                    PipelineBlock(
                        block_id=f"b{idx}_condition",
                        kind="condition_branch",
                        title=str(raw.get("title", "")).strip() or f"🟠 Условие: «{needle}»",
                        params={"text_contains": needle},
                        if_found_target="__next__",
                        else_target="__complete__",
                    )
                )
            elif raw_kind == "operator_pause":
                p_cand = raw.get("params")
                raw_p = p_cand if isinstance(p_cand, dict) else {}
                msg = (
                    str(raw_p.get("message", "")).strip()
                    or "Выполните ручную проверку на экране смартфона и нажмите «Продолжить»."
                )
                sanitized.append(
                    PipelineBlock(
                        block_id=f"b{idx}_operator_pause",
                        kind="operator_pause",
                        title=str(raw.get("title", "")).strip()
                        or "👤 Пауза оператора (ручное действие)",
                        params={"message": msg},
                    )
                )

        return sanitized

    def _fallback_blocks_from_prompt(
        self,
        prompt: str,
        preset: ScenarioPresetSpec | None,
    ) -> tuple[str, str, list[PipelineBlock]]:
        if preset is not None:
            return (
                f"Сценарий: {preset.title_ru}",
                f"Собрано по пресету «{preset.title_ru}».",
                [b.model_copy(deep=True) for b in preset.blocks],
            )

        lower = prompt.lower()
        blocks: list[PipelineBlock] = []

        if "адаптив" in lower or ("ya.ru" in lower and "proton" in lower):
            ad_preset = self._find_preset("preset_adaptive_multi_service_login")
            if ad_preset:
                blocks.extend(b.model_copy(deep=True) for b in ad_preset.blocks)
        elif "регистр" in lower or "signup" in lower:
            reg_preset = self._find_preset("preset_shop_registration")
            if reg_preset:
                blocks.extend(b.model_copy(deep=True) for b in reg_preset.blocks)
        elif "вход" in lower or "логин" in lower or "авториз" in lower:
            auth_preset = self._find_preset("preset_smart_shop_relogin")
            if auth_preset:
                blocks.extend(b.model_copy(deep=True) for b in auth_preset.blocks)

        if "поиск" in lower or "найди" in lower or "google" in lower:
            quoted = re.findall(r"[«\"]([^»\"]+)[»\"]", prompt)
            queries = quoted if quoted else [prompt.strip()[:80] or "PhoneFarm автоматизация"]
            for q in queries[:3]:
                blocks.append(
                    PipelineBlock(
                        block_id=f"b{len(blocks) + 1}_google_search",
                        kind="service_action",
                        service_id="google_search",
                        action_id="search",
                        ai_enabled=True,
                        params={"query": q},
                    )
                )

        if "заметк" in lower or "notes" in lower:
            blocks.append(
                PipelineBlock(
                    block_id=f"b{len(blocks) + 1}_fossify_note",
                    kind="service_action",
                    service_id="fossify_notes",
                    action_id="create_note",
                    params={"note_text": prompt.strip()[:90] or "Заметка из Make Studio"},
                )
            )

        if "настройк" in lower or "battery" in lower or "батар" in lower:
            blocks.append(
                PipelineBlock(
                    block_id=f"b{len(blocks) + 1}_android_settings",
                    kind="service_action",
                    service_id="android_settings",
                    action_id="navigate_section",
                    ai_enabled=True,
                    params={"section_title": "Battery", "expected_text": "Battery"},
                )
            )

        if not blocks:
            default_preset = build_default_presets()[1]
            blocks = [b.model_copy(deep=True) for b in default_preset.blocks]

        return (
            "Сгенерированный сценарий (Резервный шаблон)",
            "Собрано локальным генератором шаблонов (AI-шлюз не вызывался).",
            blocks,
        )

    async def generate(self, req: AiGenerateScenarioRequest) -> AiGeneratedScenarioResult:
        preset = self._find_preset(req.preset_id)
        clean_prompt = req.prompt.strip()
        model_label = self._modules.snapshot().ai_model

        can_call_ai = (
            bool(clean_prompt)
            and self._client is not None
            and self._modules.ai_configured
            and not self._modules.circuit_open
            and (self._modules.ai_branching_enabled or self._modules.ai_healing_enabled)
        )

        if not can_call_ai:
            name, summary, fb_blocks = self._fallback_blocks_from_prompt(clean_prompt, preset)
            compiled = compile_block_pipeline(
                BlockCompileRequest(
                    id=f"make_flow_{int(time.time())}",
                    name=name,
                    description=summary,
                    blocks=fb_blocks,
                    save_to_catalog=req.save_to_catalog,
                ),
                registry=self._registry,
            )
            return AiGeneratedScenarioResult(
                used_ai=False,
                ai_model=model_label,
                summary_ru=summary,
                compiled=compiled,
            )

        system_prompt = (
            "You are PhoneFarm Make.com-Style Scenario Architect. Build a mobile automation "
            "pipeline strictly from `available_services` and control block kinds "
            "(`service_action`, `ai_branch`, `condition_branch`, `operator_pause`). "
            "If the user asks for multiple searches or actions, emit separate blocks with "
            "each block's own `params` dictionary. For any CAPTCHA or 2FA check, strictly "
            "use `operator_pause` or `google_recaptcha_demo`/`captcha_form_hitl` so a human "
            "completes it manually. Respond ONLY with a JSON object:\n"
            "{\n"
            '  "name": "<short Russian scenario title>",\n'
            '  "description": "<1-sentence Russian description>",\n'
            '  "summary_ru": "<friendly Russian summary of assembled modules & params>",\n'
            '  "blocks": [\n'
            "    {\n"
            '      "kind": "service_action",\n'
            '      "service_id": "<exact service_id>",\n'
            '      "action_id": "<exact action_id>",\n'
            '      "ai_enabled": true,\n'
            '      "session_policy": "relogin",\n'
            '      "params": {"<param_key>": "<value from user prompt>"}\n'
            "    }\n"
            "  ]\n"
            "}"
        )
        user_payload: dict[str, Any] = {
            "user_prompt": clean_prompt,
            "available_services": self._build_service_catalog_schema(),
        }
        if preset is not None:
            user_payload["base_preset"] = {
                "id": preset.id,
                "title_ru": preset.title_ru,
                "blocks": [b.model_dump() for b in preset.blocks],
            }

        t0 = time.monotonic()
        assert self._client is not None
        try:
            raw_resp = await self._client.complete_json(
                system_prompt=system_prompt,
                user_prompt=json.dumps(user_payload, ensure_ascii=False),
            )
            latency_ms = int((time.monotonic() - t0) * 1000)
        except AiGatewayError as exc:
            self._modules.record_ai_failure(
                exc.error_kind,
                str(exc),
                operation="ai_generator",
                rate_limits=getattr(self._client, "last_rate_limits", None),
            )
            name, summary, fb_blocks = self._fallback_blocks_from_prompt(clean_prompt, preset)
            compiled = compile_block_pipeline(
                BlockCompileRequest(
                    id=f"make_flow_{int(time.time())}",
                    name=name,
                    description=summary,
                    blocks=fb_blocks,
                    save_to_catalog=req.save_to_catalog,
                ),
                registry=self._registry,
            )
            return AiGeneratedScenarioResult(
                used_ai=False,
                ai_model=model_label,
                summary_ru=f"{summary} (фолбэк AI: {exc})",
                compiled=compiled,
            )

        raw_blocks = raw_resp.get("blocks")
        sanitized = self._sanitize_blocks(raw_blocks) if isinstance(raw_blocks, list) else []
        if not sanitized:
            name, summary, fb_blocks = self._fallback_blocks_from_prompt(clean_prompt, preset)
            compiled = compile_block_pipeline(
                BlockCompileRequest(
                    id=f"make_flow_{int(time.time())}",
                    name=name,
                    description=summary,
                    blocks=fb_blocks,
                    save_to_catalog=req.save_to_catalog,
                ),
                registry=self._registry,
            )
            return AiGeneratedScenarioResult(
                used_ai=False,
                ai_model=model_label,
                summary_ru="AI не выбрал известные модули — подставлен ближайший шаблон.",
                latency_ms=latency_ms,
                compiled=compiled,
            )

        self._modules.record_ai_success(
            latency_ms,
            operation="ai_generator",
            usage=getattr(self._client, "last_call_usage", None),
            rate_limits=getattr(self._client, "last_rate_limits", None),
        )
        scen_name = str(raw_resp.get("name", "")).strip() or "AI Сценарий (Make Studio)"
        scen_desc = str(raw_resp.get("description", "")).strip() or clean_prompt
        summary_ru = (
            str(raw_resp.get("summary_ru", "")).strip()
            or f"Собрано {len(sanitized)} модулей по вашему запросу через {model_label}."
        )
        compiled = compile_block_pipeline(
            BlockCompileRequest(
                id=f"ai_make_{int(time.time())}",
                name=scen_name,
                description=scen_desc,
                blocks=sanitized,
                save_to_catalog=req.save_to_catalog,
            ),
            registry=self._registry,
        )
        return AiGeneratedScenarioResult(
            used_ai=True,
            ai_model=model_label,
            summary_ru=summary_ru,
            latency_ms=latency_ms,
            compiled=compiled,
        )
