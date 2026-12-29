"""Authoritative System Knowledge Base (`PhoneFarmKnowledgeBase v3.0`, Track 15 + Track 21)
for LLM Scenario Prompt Construction, Modular `LLM Skills`, PostgreSQL `ActionPresetVault` &
Causal `ServiceActionTree` Context Injection (Zero-Secret Leakage), and Intent Compilation.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from phonefarm.ai.cached_foundation import (
    build_cached_task_envelope,
    load_universal_cached_foundation,
)
from phonefarm.ai.experience import LlmExperienceStore
from phonefarm.ai.skills import LlmSkillSpec, LlmSkillsRegistry
from phonefarm.domain.action_presets import ActionPresetVault
from phonefarm.domain.entity_vault import EntityVaultDB, normalize_service_domain
from phonefarm.domain.service_blocks import PipelineBlock, ServiceRegistry

if TYPE_CHECKING:
    from phonefarm.domain.procedural_memory import ServiceProceduralMemory
    from phonefarm.domain.service_docs import ServiceDocVault
    from phonefarm.engine.service_map import ServiceMapStore

ScenarioArchitectMode = Literal["create", "refine", "recreate"]

_URL_OR_DOMAIN_RE = re.compile(
    r"(?:https?://[^\s«»\"',;]+|(?:[a-zA-Z0-9-]+\.)+(?:ru|com|org|net|io|me|dev|app|live|su|рф)(?:/[^\s«»\"',;]*)?)",
    re.IGNORECASE,
)
_QUOTED_TEXT_RE = re.compile(r"[«\"]([^»\"]{2,220})[»\"]")
_COUNT_BEFORE_NOUN_RE = re.compile(
    r"(\d{1,4})\s*(?:рилс|видео|клип|шортс|ролик|пост|страниц|раздел|reels?|shorts?|pages?)",
    re.IGNORECASE,
)
_GENERIC_NUMBER_RE = re.compile(r"\b(\d{1,4})\b")


def _scrub_secret_params(raw_params: dict[str, Any]) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for k, v in raw_params.items():
        low_k = str(k).lower()
        if any(s in low_k for s in ("pass", "secret", "token", "pwd")):
            cleaned[k] = ""
        elif isinstance(v, dict):
            cleaned[k] = _scrub_secret_params(v)
        else:
            cleaned[k] = v
    return cleaned


class KnowledgeParameterDto(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    label_ru: str
    default_value: str
    secret: bool = False


class KnowledgeActionDto(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action_id: str
    intent: str
    name: str
    description: str
    supports_ai_branch: bool
    supports_session_policy: bool
    parameters: list[KnowledgeParameterDto] = Field(default_factory=list)


class ServiceModuleKnowledgeDto(BaseModel):
    model_config = ConfigDict(extra="forbid")

    service_id: str
    name: str
    icon: str
    category: str
    description: str
    actions: list[KnowledgeActionDto] = Field(default_factory=list)


class GoldenRecipeSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recipe_id: str
    title_ru: str
    user_prompt_example_ru: str
    explanation_ru: str
    blocks: list[PipelineBlock]


class SystemKnowledgeSnapshot(BaseModel):
    """Complete inspectable snapshot of PhoneFarm's v3.0 LLM Scenario Knowledge Base."""

    model_config = ConfigDict(extra="forbid")

    knowledge_version: str = "4.0"
    cached_foundation_sha256: str = ""
    cached_foundation_cache_key: str = ""
    platform_mission_ru: str
    safety_invariants: list[str]
    composition_rules: list[str]
    control_block_kinds: list[str]
    supported_surfaces: list[str]
    llm_skills: list[LlmSkillSpec] = Field(default_factory=list)
    saved_account_domains: list[str] = Field(default_factory=list)
    learned_experience_domains: list[str] = Field(default_factory=list)
    saved_action_presets: list[dict[str, Any]] = Field(default_factory=list)
    mapped_service_trees: list[dict[str, Any]] = Field(default_factory=list)
    documented_services: list[dict[str, Any]] = Field(default_factory=list)
    procedural_memories_count: int = 0
    available_apks: list[str] = Field(default_factory=list)
    service_modules: list[ServiceModuleKnowledgeDto] = Field(default_factory=list)
    golden_recipes: list[GoldenRecipeSpec] = Field(default_factory=list)


def _build_golden_recipes() -> list[GoldenRecipeSpec]:
    return [
        GoldenRecipeSpec(
            recipe_id="tiktok_stream_100_reels_like_each",
            title_ru="TikTok: Просмотр 100 рилсов с лайком каждого",
            user_prompt_example_ru=(
                "Мне нужно зайти в сервис TikTok и посмотреть 100 рилсов и пролайкать каждый из них"
            ),
            explanation_ru=(
                "Единый конфигурируемый объект universal_interaction.watch_stream_loop "
                "с циклом LoopGateStep (repeat_count='100') и like_each='on'."
            ),
            blocks=[
                PipelineBlock(
                    block_id="b1_tiktok_stream",
                    kind="service_action",
                    service_id="universal_interaction",
                    action_id="watch_stream_loop",
                    session_policy="skip_if_active",
                    fault_policy="isolate_and_continue",
                    ai_enabled=True,
                    params={
                        "platform_or_url": "tiktok",
                        "repeat_count": "100",
                        "like_each": "on",
                        "watch_pause_ms": "1500",
                    },
                )
            ],
        ),
        GoldenRecipeSpec(
            recipe_id="universal_register_read_article_and_comment",
            title_ru="Регистрация на любом сайте + Чтение последней статьи + Комментарий",
            user_prompt_example_ru=(
                "Я хочу зарегистрироваться на сайте example.com, прочитать последнюю статью "
                "и оставить комментарий"
            ),
            explanation_ru=(
                "Блок 1 выполняет универсальную регистрацию без привязки к CMS (с обходом "
                "мобильного бургер-меню ☰, Дерева Действий и записью в PostgreSQL EntityVaultDB); "
                "Блоки 2 и 3 используют platform_or_url='current'."
            ),
            blocks=[
                PipelineBlock(
                    block_id="b1_site_register",
                    kind="service_action",
                    service_id="universal_web_auth",
                    action_id="universal_register",
                    session_policy="skip_if_active",
                    fault_policy="isolate_and_continue",
                    ai_enabled=True,
                    params={
                        "site_url": "https://example.com",
                        "email": "auto",
                        "username": "alexey_assist_2026",
                        "display_name": "Алексей Смирнов",
                        "password": "",
                    },
                ),
                PipelineBlock(
                    block_id="b2_read_latest",
                    kind="service_action",
                    service_id="universal_interaction",
                    action_id="read_latest_article",
                    fault_policy="isolate_and_continue",
                    ai_enabled=True,
                    params={
                        "platform_or_url": "current",
                        "read_swipes": "3",
                    },
                ),
                PipelineBlock(
                    block_id="b3_post_comment",
                    kind="service_action",
                    service_id="universal_interaction",
                    action_id="post_comment",
                    fault_policy="isolate_and_continue",
                    ai_enabled=True,
                    params={
                        "platform_or_url": "current",
                        "comment_text": "Спасибо за интересную и полезную статью!",
                    },
                ),
            ],
        ),
        GoldenRecipeSpec(
            recipe_id="site_auth_fill_profile_and_explore_pages",
            title_ru="Вход на сайт + Заполнение профиля + Обход страниц сайта",
            user_prompt_example_ru=(
                "Я хочу зайти на сайт example.com, заполнить свой профиль, а затем пройтись "
                "по страницам и посмотреть что есть на сайте"
            ),
            explanation_ru=(
                "Блок 1 выполняет умный вход/регистрацию через PostgreSQL; Блок 2 заполняет "
                "профиль по Gboard; Блок 3 обходит разделы сайта в цикле LoopGateStep."
            ),
            blocks=[
                PipelineBlock(
                    block_id="b1_site_auth",
                    kind="service_action",
                    service_id="universal_web_auth",
                    action_id="universal_auth_auto",
                    session_policy="skip_if_active",
                    fault_policy="isolate_and_continue",
                    ai_enabled=True,
                    params={
                        "site_url": "https://example.com",
                        "email": "auto",
                        "username": "alexey_assist_2026",
                        "display_name": "Алексей Смирнов",
                        "password": "",
                    },
                ),
                PipelineBlock(
                    block_id="b2_fill_profile",
                    kind="service_action",
                    service_id="universal_interaction",
                    action_id="fill_profile",
                    fault_policy="isolate_and_continue",
                    ai_enabled=True,
                    params={
                        "platform_or_url": "current",
                        "display_name": "Алексей Смирнов",
                        "bio": "Интересуюсь технологиями и доступной средой",
                        "city": "Санкт-Петербург",
                    },
                ),
                PipelineBlock(
                    block_id="b3_explore_pages",
                    kind="service_action",
                    service_id="universal_interaction",
                    action_id="explore_site_pages",
                    fault_policy="isolate_and_continue",
                    ai_enabled=True,
                    params={
                        "platform_or_url": "current",
                        "pages_count": "4",
                    },
                ),
            ],
        ),
        GoldenRecipeSpec(
            recipe_id="configurable_toggle_like_switch",
            title_ru="Переключатель однотипного действия (Лайк ВКЛ / ВЫКЛ)",
            user_prompt_example_ru="Открой публикацию на сайте example.com и выключи лайк",
            explanation_ru=(
                "Используется единый объект universal_interaction.toggle_like с состоянием "
                "toggle_state='off' (или 'on')."
            ),
            blocks=[
                PipelineBlock(
                    block_id="b1_toggle_like",
                    kind="service_action",
                    service_id="universal_interaction",
                    action_id="toggle_like",
                    fault_policy="isolate_and_continue",
                    ai_enabled=True,
                    params={
                        "platform_or_url": "https://example.com",
                        "toggle_state": "off",
                    },
                )
            ],
        ),
    ]


_SAFETY_INVARIANTS: list[str] = [
    (
        "NEVER generate automated CAPTCHA/Turnstile/SMS-OTP bypass steps. Rely on built-in "
        "module HITL gates or `operator_pause` so a human completes security verification once."
    ),
    (
        'NEVER embed plaintext passwords into block params. Always emit `"password": ""` and '
        '`"email": "auto"` (unless user explicitly dictated an email) so runtime binds '
        "credentials securely from PostgreSQL `EntityVaultDB`."
    ),
    (
        "Emit ONLY valid `kind` values (`service_action`, `ai_branch`, `condition_branch`, "
        "`operator_pause`) and exact `(service_id, action_id)` pairs from `service_modules`."
    ),
    (
        "All text input on Android is typed physically key-by-key on Gboard (`/dev/uinput`) "
        "with closed-loop post-check `verify_text_applied=True`."
    ),
]

_COMPOSITION_RULES: list[str] = [
    (
        "Universal Auth & Burger Menu Rule: For ANY website registration or login (including "
        "mobile sites like `nordelvpn.com` where `Sign in` / `Create account` are locked behind "
        "closed burger menu `☰`), prefer `universal_web_auth` (`universal_register`, "
        "`universal_login`, or `universal_auth_auto`) with `ai_enabled: true`."
    ),
    (
        "Causal Action Tree & 2-Phase Map Rule: Runtime automatically executes `recon_first_run` "
        "on a new domain (recording screen snapshots and building `ServiceActionTree` in "
        "PostgreSQL) and `fast_mapped_run` on all subsequent runs (`postgres_context."
        "mapped_service_domains`)."
    ),
    (
        "Configurable Action Object Rule: For likes (ON/OFF), subscriptions (ON/OFF), watching "
        "N reels/clips (`1..500`), reading latest articles, reactions, comments, filling profile, "
        "or exploring site pages, use `universal_interaction`."
    ),
    (
        "Active Tab Inheritance Rule (`current`): The FIRST block in a website chain opens the "
        "URL (`site_url: 'https://...'`), and ALL subsequent blocks on that same site MUST set "
        "`platform_or_url: 'current'` so Chrome stays in the active authenticated tab."
    ),
    (
        "Compact Loop Rule (`LoopGateStep`): Never emit 100 duplicate blocks for 100 reels/pages. "
        "Emit ONE `universal_interaction.watch_stream_loop` (`repeat_count: '100'`, "
        "`like_each: 'on'|'off'`) or `explore_site_pages` (`pages_count: 'N'`)."
    ),
    (
        "PostgreSQL Context Rule: Check `postgres_context.saved_account_domains`, "
        "`saved_preset_domains`, and `mapped_service_domains`. When a site is already in "
        "`saved_account_domains`, use `universal_web_auth.universal_auth_auto` with "
        "`session_policy: 'skip_if_active'`."
    ),
    (
        "Dialogue Mode Rule (`create` / `refine` / `recreate`): In `refine` mode, preserve "
        "`current_blocks` and apply ONLY the requested modifications (changing counts, toggling "
        "`on`/`off`, switching domain, or inserting/removing requested blocks)."
    ),
]


class PhoneFarmKnowledgeBase:
    """Central v3.0 knowledge engine feeding `LLM Skills` & PostgreSQL maps/presets into LLM."""

    def __init__(
        self,
        *,
        registry: ServiceRegistry,
        entity_vault: EntityVaultDB | None = None,
        experience_store: LlmExperienceStore | None = None,
        preset_vault: ActionPresetVault | None = None,
        service_map_store: ServiceMapStore | None = None,
        service_doc_vault: ServiceDocVault | None = None,
        procedural_memory: ServiceProceduralMemory | None = None,
        skills_registry: LlmSkillsRegistry | None = None,
        apps_dir: Path | None = None,
    ) -> None:
        self._registry = registry
        self._entity_vault = entity_vault
        self._experience_store = experience_store
        self._preset_vault = preset_vault
        self._service_map_store = service_map_store
        self._service_doc_vault = service_doc_vault
        self._procedural_memory = procedural_memory
        self._skills = skills_registry or LlmSkillsRegistry.load_default()
        self._apps_dir = apps_dir

    @property
    def skills_registry(self) -> LlmSkillsRegistry:
        return self._skills

    def _list_saved_account_domains(self, device_id: str = "*") -> list[str]:
        if self._entity_vault is None:
            return []
        dtos = self._entity_vault.list_credentials(device_id=device_id)
        return sorted({d.service_domain for d in dtos if d.service_domain})

    def _list_learned_domains(self) -> list[str]:
        if self._experience_store is None:
            return []
        summary = self._experience_store.summary(recent_limit=5)
        return sorted(
            dom for dom, st in summary.by_domain.items() if st.successes > 0 or st.failures > 0
        )

    def _list_saved_action_presets(self) -> list[dict[str, Any]]:
        if self._preset_vault is None:
            return []
        items = self._preset_vault.list_presets(verified_only=True)[:20]
        return [
            {
                "preset_key": it.preset_key,
                "scope": it.scope,
                "service_domain": it.service_domain,
                "kind": it.kind,
                "intent": it.intent,
                "title_ru": it.title_ru,
                "requires_capability": it.preset.requires_capability,
                "unlocks_capabilities": it.preset.unlocks_capabilities,
                "params": _scrub_secret_params(it.preset.params),
                "success_count": it.success_count,
            }
            for it in items
        ]

    def _list_mapped_service_trees(self) -> list[dict[str, Any]]:
        if self._service_map_store is None:
            return []
        summaries = self._service_map_store.list_domain_summaries()[:15]
        return [s.model_dump(mode="json") for s in summaries]

    def _list_apks(self) -> list[str]:
        if self._apps_dir is None or not self._apps_dir.is_dir():
            return []
        return sorted(p.name for p in self._apps_dir.glob("*.apk") if p.is_file())

    def snapshot(self, *, device_id: str = "*") -> SystemKnowledgeSnapshot:
        modules: list[ServiceModuleKnowledgeDto] = []
        for svc in self._registry.list_services():
            actions_dto: list[KnowledgeActionDto] = []
            for act in svc.actions:
                actions_dto.append(
                    KnowledgeActionDto(
                        action_id=act.id,
                        intent=act.intent,
                        name=act.name,
                        description=act.description,
                        supports_ai_branch=act.supports_ai_branch,
                        supports_session_policy=act.supports_session_policy,
                        parameters=[
                            KnowledgeParameterDto(
                                key=p.key,
                                label_ru=p.label_ru,
                                default_value="" if p.secret else p.default_value,
                                secret=p.secret,
                            )
                            for p in act.parameters
                        ],
                    )
                )
            modules.append(
                ServiceModuleKnowledgeDto(
                    service_id=svc.id,
                    name=svc.name,
                    icon=svc.icon,
                    category=svc.category,
                    description=svc.description,
                    actions=actions_dto,
                )
            )

        foundation = load_universal_cached_foundation()
        doc_summaries = (
            [d.model_dump(mode="json") for d in self._service_doc_vault.list_service_docs()[:25]]
            if self._service_doc_vault is not None
            else []
        )
        proc_cnt = (
            len(self._procedural_memory.list_procedures(status="active"))
            if self._procedural_memory is not None
            else 0
        )
        return SystemKnowledgeSnapshot(
            knowledge_version="4.0",
            cached_foundation_sha256=foundation.sha256,
            cached_foundation_cache_key=foundation.prompt_cache_key,
            platform_mission_ru=(
                "Универсальная платформа и Hands-Free AI-помощник доступности v4.0 с 100% "
                "кешируемым базовым артефактом промпта, живой документацией сервисов, "
                "постоянной процедурной памятью и готовыми линейными сценариями из обычных блоков."
            ),
            safety_invariants=list(_SAFETY_INVARIANTS),
            composition_rules=list(_COMPOSITION_RULES),
            control_block_kinds=[
                "service_action",
                "ai_branch",
                "condition_branch",
                "operator_pause",
            ],
            supported_surfaces=[
                "tiktok",
                "youtube_shorts",
                "vk_clips",
                "https://<any-domain>",
                "current",
            ],
            llm_skills=self._skills.list_skills(),
            saved_account_domains=self._list_saved_account_domains(device_id=device_id),
            learned_experience_domains=self._list_learned_domains(),
            saved_action_presets=self._list_saved_action_presets(),
            mapped_service_trees=self._list_mapped_service_trees(),
            documented_services=doc_summaries,
            procedural_memories_count=proc_cnt,
            available_apks=self._list_apks(),
            service_modules=modules,
            golden_recipes=_build_golden_recipes(),
        )

    def build_scenario_architect_prompts(
        self,
        *,
        user_prompt: str,
        mode: ScenarioArchitectMode = "create",
        current_blocks: list[PipelineBlock] | None = None,
        chat_history: list[dict[str, str]] | None = None,
        device_id: str = "*",
        base_preset_payload: dict[str, Any] | None = None,
    ) -> tuple[str, str]:
        """Build `(100%_cached_system_prompt, scoped_user_prompt_json)` for Scenario Architect."""
        url_match = _URL_OR_DOMAIN_RE.search(user_prompt)
        target_domain = ""
        if url_match is not None:
            target_domain = normalize_service_domain(url_match.group(0).rstrip(".,;)"))
            if target_domain == "generic":
                target_domain = ""

        scoped_service_ctx: dict[str, Any] = {}
        if target_domain:
            scoped_service_ctx["target_service_key"] = target_domain
            if self._service_doc_vault is not None:
                scoped_service_ctx["service_doc"] = (
                    self._service_doc_vault.build_scoped_prompt_context(target_domain)
                )
            if self._procedural_memory is not None:
                scoped_service_ctx["procedural_memory"] = (
                    self._procedural_memory.build_scoped_prompt_context(target_domain)
                )
            if self._entity_vault is not None:
                has_cred = self._entity_vault.get_credentials(device_id, target_domain) is not None
                scoped_service_ctx["has_saved_account"] = has_cred

        modules: list[ServiceModuleKnowledgeDto] = []
        for svc in self._registry.list_services():
            modules.append(
                ServiceModuleKnowledgeDto(
                    service_id=svc.id,
                    name=svc.name,
                    icon=svc.icon,
                    category=svc.category,
                    description=svc.description,
                    actions=[
                        KnowledgeActionDto(
                            action_id=act.id,
                            intent=act.intent,
                            name=act.name,
                            description=act.description,
                            supports_ai_branch=act.supports_ai_branch,
                            supports_session_policy=act.supports_session_policy,
                            parameters=[
                                KnowledgeParameterDto(
                                    key=p.key,
                                    label_ru=p.label_ru,
                                    default_value="" if p.secret else p.default_value,
                                    secret=p.secret,
                                )
                                for p in act.parameters
                            ],
                        )
                        for act in svc.actions
                    ],
                )
            )

        sanitized_current: list[dict[str, Any]] = []
        for blk in current_blocks or []:
            safe_params = {
                k: ("" if "pass" in k.lower() else v) for k, v in (blk.params or {}).items()
            }
            sanitized_current.append(
                {
                    "block_id": blk.block_id,
                    "kind": blk.kind,
                    "service_id": blk.service_id,
                    "action_id": blk.action_id,
                    "session_policy": blk.session_policy,
                    "ai_enabled": blk.ai_enabled,
                    "params": safe_params,
                }
            )

        all_acc_doms = self._list_saved_account_domains(device_id=device_id)
        scoped_acc_doms = (
            [d for d in all_acc_doms if d == target_domain] if target_domain else all_acc_doms[:20]
        )
        user_payload: dict[str, Any] = {
            "mode": mode,
            "user_prompt": user_prompt.strip(),
            "postgres_context": {
                "device_id": device_id,
                "target_domain": target_domain,
                "saved_account_domains": scoped_acc_doms,
                "available_apks": self._list_apks(),
            },
            "available_services": [m.model_dump() for m in modules],
        }
        if sanitized_current and mode == "refine":
            user_payload["current_blocks"] = sanitized_current
        if chat_history:
            user_payload["recent_dialogue"] = chat_history[-6:]
        if base_preset_payload is not None:
            user_payload["base_preset"] = base_preset_payload

        schema_hint = (
            '{"name": "<Russian scenario title>", "description": "<1-sentence description>", '
            '"summary_ru": "<Russian chat reply>", "changes_ru": ["..."], '
            '"blocks": [{"kind": "atomic_step"|"service_action"|"operator_pause", '
            '"service_id": "...", "action_id": "...", "atomic_action": "...", '
            '"session_policy": "skip_if_active", "ai_enabled": true, "params": {...}}]}'
        )
        return build_cached_task_envelope(
            task_role="scenario_architect",
            response_schema_hint=schema_hint,
            service_context=scoped_service_ctx,
            task_payload=user_payload,
        )

    def synthesize_blocks_from_knowledge(
        self,
        *,
        user_prompt: str,
        mode: ScenarioArchitectMode = "create",
        current_blocks: list[PipelineBlock] | None = None,
    ) -> tuple[str, str, list[PipelineBlock], list[str]]:
        """Deterministic semantic intent compiler grounded in the Knowledge Base rules."""
        prompt = user_prompt.strip()
        low = prompt.lower()

        # 1. Refine mode: apply targeted conversational mutations to `current_blocks`
        if mode == "refine" and current_blocks:
            cloned = [b.model_copy(deep=True) for b in current_blocks]
            changes: list[str] = []

            cnt_match = _COUNT_BEFORE_NOUN_RE.search(prompt) or _GENERIC_NUMBER_RE.search(prompt)
            wants_off = any(
                w in low
                for w in ("выключи", "убери лайк", "без лайк", "не лайка", "отключи", "= off")
            )
            wants_on = not wants_off and any(
                w in low for w in ("включи лайк", "пролайка", "ставь лайк", "= on")
            )
            url_match = _URL_OR_DOMAIN_RE.search(prompt)
            quoted = _QUOTED_TEXT_RE.findall(prompt)

            for blk in cloned:
                p_map = dict(blk.params)
                if cnt_match and blk.action_id in ("watch_stream_loop", "execute_action_object"):
                    new_cnt = cnt_match.group(1)
                    p_map["repeat_count"] = new_cnt
                    changes.append(f"Изменено количество повторов потока на {new_cnt}")
                if cnt_match and blk.action_id == "explore_site_pages":
                    new_pg = cnt_match.group(1)
                    p_map["pages_count"] = new_pg
                    changes.append(f"Изменено количество страниц обхода на {new_pg}")
                if wants_off:
                    if "like_each" in p_map:
                        p_map["like_each"] = "off"
                        changes.append("Переключатель лайков в потоке переведен в ВЫКЛ (off)")
                    if "toggle_state" in p_map:
                        p_map["toggle_state"] = "off"
                        changes.append("Переключатель состояния переведен в ВЫКЛ (off)")
                elif wants_on:
                    if "like_each" in p_map:
                        p_map["like_each"] = "on"
                        changes.append("Переключатель лайков в потоке переведен в ВКЛ (on)")
                    if "toggle_state" in p_map:
                        p_map["toggle_state"] = "on"
                        changes.append("Переключатель состояния переведен в ВКЛ (on)")
                if url_match:
                    raw_u = url_match.group(0).rstrip(".,;)")
                    full_u = (
                        raw_u if raw_u.startswith(("http://", "https://")) else f"https://{raw_u}"
                    )
                    if "site_url" in p_map:
                        p_map["site_url"] = full_u
                        changes.append(f"Целевой сайт обновлен на {full_u}")
                    elif p_map.get("platform_or_url", "current") != "current":
                        p_map["platform_or_url"] = full_u
                        changes.append(f"Площадка обновлена на {full_u}")
                blk.params = p_map

            if ("коммент" in low or "comment" in low) and not any(
                b.action_id == "post_comment" for b in cloned
            ):
                c_txt = quoted[0] if quoted else "Отличный материал, спасибо!"
                cloned.append(
                    PipelineBlock(
                        block_id=f"b{len(cloned) + 1}_post_comment",
                        kind="service_action",
                        service_id="universal_interaction",
                        action_id="post_comment",
                        fault_policy="isolate_and_continue",
                        ai_enabled=True,
                        params={"platform_or_url": "current", "comment_text": c_txt},
                    )
                )
                changes.append(f"Добавлен блок отправки комментария («{c_txt}»)")

            if changes:
                joined_chg = "; ".join(changes)
                summary = f"Обновил текущий сценарий по вашему уточнению: {joined_chg}."
                return ("Обновленный сценарий (Чат-архитектор)", summary, cloned, changes)

        # 2. Create / Recreate mode from scratch
        blocks: list[PipelineBlock] = []
        changes_create: list[str] = []
        quoted = _QUOTED_TEXT_RE.findall(prompt)
        url_match = _URL_OR_DOMAIN_RE.search(prompt)
        target_site_url = ""
        target_domain = ""
        if url_match:
            raw_u = url_match.group(0).rstrip(".,;)")
            target_site_url = (
                raw_u if raw_u.startswith(("http://", "https://")) else f"https://{raw_u}"
            )
            target_domain = normalize_service_domain(target_site_url)

        is_tiktok = any(w in low for w in ("tiktok", "тикток", "тик-ток"))
        is_shorts = any(w in low for w in ("shorts", "шортс"))
        is_reels_stream = is_tiktok or is_shorts or any(w in low for w in ("рилс", "reels", "клип"))

        # Case A: Stream / Reels Loop (e.g., TikTok 100 reels + Like each)
        if is_reels_stream:
            surface_val = (
                "tiktok"
                if is_tiktok
                else ("youtube_shorts" if is_shorts else (target_site_url or "tiktok"))
            )
            cnt_m = _COUNT_BEFORE_NOUN_RE.search(prompt) or _GENERIC_NUMBER_RE.search(prompt)
            count_str = cnt_m.group(1) if cnt_m else "20"
            wants_no_like = any(w in low for w in ("без лайк", "не лайка", "выключи лайк"))
            wants_like = not wants_no_like and any(
                w in low for w in ("лайк", "like", "нравится", "сердеч")
            )
            like_state = "on" if wants_like else "off"
            blocks.append(
                PipelineBlock(
                    block_id=f"b{len(blocks) + 1}_stream_loop",
                    kind="service_action",
                    service_id="universal_interaction",
                    action_id="watch_stream_loop",
                    session_policy="skip_if_active",
                    fault_policy="isolate_and_continue",
                    ai_enabled=True,
                    params={
                        "platform_or_url": surface_val,
                        "repeat_count": count_str,
                        "like_each": like_state,
                        "watch_pause_ms": "1500",
                    },
                )
            )
            changes_create.append(
                f"Поток {surface_val}: {count_str} видео (лайк каждого: {like_state.upper()})"
            )

        # Case B: Website Registration / Login / Auto-Auth
        reg_words = ("зарегистр", "регистрац", "создать аккаунт", "signup")
        wants_register = any(w in low for w in reg_words)
        wants_enter_site = bool(target_site_url) and any(
            w in low
            for w in ("зайти на сайт", "зайди на сайт", "войти", "вход", "авториз", "открой сайт")
        )
        has_opened_site = False

        if wants_register:
            site_val = target_site_url or "https://example.com"
            blocks.append(
                PipelineBlock(
                    block_id=f"b{len(blocks) + 1}_universal_register",
                    kind="service_action",
                    service_id="universal_web_auth",
                    action_id="universal_register",
                    session_policy="skip_if_active",
                    fault_policy="isolate_and_continue",
                    ai_enabled=True,
                    params={
                        "site_url": site_val,
                        "email": "auto",
                        "username": "alexey_assist_2026",
                        "display_name": "Алексей Смирнов",
                        "password": "",
                    },
                )
            )
            has_opened_site = True
            changes_create.append(
                f"Универсальная регистрация на {target_domain or site_val} (PostgreSQL)"
            )
        elif wants_enter_site and not is_reels_stream:
            site_val = target_site_url or "https://example.com"
            blocks.append(
                PipelineBlock(
                    block_id=f"b{len(blocks) + 1}_universal_auth",
                    kind="service_action",
                    service_id="universal_web_auth",
                    action_id="universal_auth_auto",
                    session_policy="skip_if_active",
                    fault_policy="isolate_and_continue",
                    ai_enabled=True,
                    params={
                        "site_url": site_val,
                        "email": "auto",
                        "username": "alexey_assist_2026",
                        "display_name": "Алексей Смирнов",
                        "password": "",
                    },
                )
            )
            has_opened_site = True
            changes_create.append(
                f"Умный вход/регистрация на {target_domain or site_val} через PostgreSQL"
            )

        def _next_surface_param() -> str:
            nonlocal has_opened_site
            if has_opened_site:
                return "current"
            if target_site_url:
                has_opened_site = True
                return target_site_url
            return "current"

        # Case C: Read Latest Article
        if any(w in low for w in ("стать", "публикац", "новост", "пост прочит", "прочитать")):
            blocks.append(
                PipelineBlock(
                    block_id=f"b{len(blocks) + 1}_read_article",
                    kind="service_action",
                    service_id="universal_interaction",
                    action_id="read_latest_article",
                    fault_policy="isolate_and_continue",
                    ai_enabled=True,
                    params={
                        "platform_or_url": _next_surface_param(),
                        "read_swipes": "3",
                    },
                )
            )
            changes_create.append("Открытие и плавное чтение последней статьи")

        # Case D: Fill Profile
        if any(w in low for w in ("профил", "анкету о себе", "edit profile")):
            blocks.append(
                PipelineBlock(
                    block_id=f"b{len(blocks) + 1}_fill_profile",
                    kind="service_action",
                    service_id="universal_interaction",
                    action_id="fill_profile",
                    fault_policy="isolate_and_continue",
                    ai_enabled=True,
                    params={
                        "platform_or_url": _next_surface_param(),
                        "display_name": "Алексей Смирнов",
                        "bio": "Интересуюсь технологиями и доступной средой",
                        "city": "Санкт-Петербург",
                    },
                )
            )
            changes_create.append("Заполнение полей профиля пользователя и сохранение")

        # Case E: Explore Site Pages
        if any(w in low for w in ("по страниц", "раздел", "что есть на сайте", "обойти сайт")):
            cnt_m = _COUNT_BEFORE_NOUN_RE.search(prompt)
            pg_cnt = cnt_m.group(1) if cnt_m else "4"
            blocks.append(
                PipelineBlock(
                    block_id=f"b{len(blocks) + 1}_explore_pages",
                    kind="service_action",
                    service_id="universal_interaction",
                    action_id="explore_site_pages",
                    fault_policy="isolate_and_continue",
                    ai_enabled=True,
                    params={
                        "platform_or_url": _next_surface_param(),
                        "pages_count": pg_cnt,
                    },
                )
            )
            changes_create.append(f"Цикл обхода и просмотра страниц сайта ({pg_cnt} стр.)")

        # Case F: Standalone Toggle Like (when not already part of reels stream)
        if not is_reels_stream and any(w in low for w in ("лайк", "нравится", "like")):
            st_val = "off" if any(w in low for w in ("убери", "выключи", "сними")) else "on"
            blocks.append(
                PipelineBlock(
                    block_id=f"b{len(blocks) + 1}_toggle_like",
                    kind="service_action",
                    service_id="universal_interaction",
                    action_id="toggle_like",
                    fault_policy="isolate_and_continue",
                    ai_enabled=True,
                    params={
                        "platform_or_url": _next_surface_param(),
                        "toggle_state": st_val,
                    },
                )
            )
            changes_create.append(f"Переключатель лайка установлен в {st_val.upper()}")

        # Case G: Reaction
        if "реакц" in low:
            em = "❤️" if "серд" in low else ("👍" if "палец" in low else "🔥")
            blocks.append(
                PipelineBlock(
                    block_id=f"b{len(blocks) + 1}_reaction",
                    kind="service_action",
                    service_id="universal_interaction",
                    action_id="set_reaction",
                    fault_policy="isolate_and_continue",
                    ai_enabled=True,
                    params={"platform_or_url": _next_surface_param(), "reaction": em},
                )
            )
            changes_create.append(f"Добавлена реакция {em}")

        # Case H: Post Comment
        if any(w in low for w in ("коммент", "отзыв", "написать под")):
            c_text = quoted[0] if quoted else "Отличный материал, спасибо автору!"
            blocks.append(
                PipelineBlock(
                    block_id=f"b{len(blocks) + 1}_post_comment",
                    kind="service_action",
                    service_id="universal_interaction",
                    action_id="post_comment",
                    fault_policy="isolate_and_continue",
                    ai_enabled=True,
                    params={
                        "platform_or_url": _next_surface_param(),
                        "comment_text": c_text,
                    },
                )
            )
            changes_create.append(f"Публикация комментария по Gboard («{c_text}»)")

        # Case I: Google Search / Notes / Android Settings
        if any(w in low for w in ("поиск", "найди", "google")) and "recaptcha" not in low:
            queries = quoted if quoted else [prompt[:80] or "PhoneFarm AI помощник"]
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
                changes_create.append(f"Поиск в Google: «{q}»")

        if any(w in low for w in ("заметк", "notes")):
            nt = quoted[-1] if quoted else (prompt[:90] or "Заметка AI-помощника")
            blocks.append(
                PipelineBlock(
                    block_id=f"b{len(blocks) + 1}_fossify_note",
                    kind="service_action",
                    service_id="fossify_notes",
                    action_id="create_note",
                    params={"note_text": nt},
                )
            )
            changes_create.append(f"Сохранение заметки в Fossify Notes: «{nt}»")

        if any(w in low for w in ("настройк", "battery", "батар")):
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
            changes_create.append("Переход в системные Настройки Android (Battery)")

        if not blocks:
            q_def = prompt[:80] or "PhoneFarm автоматизация"
            blocks.append(
                PipelineBlock(
                    block_id="b1_google_search",
                    kind="service_action",
                    service_id="google_search",
                    action_id="search",
                    ai_enabled=True,
                    params={"query": q_def},
                )
            )
            changes_create.append(f"Поиск в Google: «{q_def}»")

        title = (
            f"TikTok: Поток рилсов ({blocks[0].params.get('repeat_count', '100')} шт.)"
            if is_reels_stream
            else (
                f"Сценарий на сайте {target_domain} ({len(blocks)} мод.)"
                if target_domain
                else f"Сценарий AI-помощника ({len(blocks)} мод.)"
            )
        )
        summary = "Собрано по Базе Знаний PhoneFarm v3.0: " + " -> ".join(changes_create) + "."
        return title, summary, blocks, changes_create
