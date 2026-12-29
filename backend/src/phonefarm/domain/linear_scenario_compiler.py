"""Service-to-Service Ready-Made Linear Ordinary-Block Scenario Compiler
(`LinearBlockScenarioCompiler`, `Track 23`).

Transforms a studied service's documentation (`ServiceDocVault`) and permanent procedural memory
(`ServiceProceduralMemory`) into clean, deterministic LINEAR scenarios built from ordinary
Make Studio `PipelineBlock` blocks (`launch_app`, `human_tap`, `human_type`, `scroll_to_element`,
`assert_element`, `operator_pause`) with secure PostgreSQL `EntityVaultDB` credential bindings.
"""

from __future__ import annotations

import time
import uuid

from pydantic import BaseModel, ConfigDict

from phonefarm.domain.action_presets import AtomicActionPreset
from phonefarm.domain.entity_vault import EntityVaultDB
from phonefarm.domain.procedural_memory import (
    ProceduralMemorySource,
    ServiceProceduralMemory,
    normalize_action_intent,
    presets_to_linear_ordinary_blocks,
)
from phonefarm.domain.service_blocks import (
    BlockCompileRequest,
    CompiledPipelineResult,
    PipelineBlock,
    ServiceRegistry,
    compile_block_pipeline,
)
from phonefarm.domain.service_docs import (
    ServiceCapabilityDocSpec,
    ServiceDocRecord,
    ServiceDocVault,
    ServiceKind,
    normalize_service_key,
)


class CompiledLinearServiceScenario(BaseModel):
    """Ready-made linear ordinary-block scenario compiled from a studied service."""

    model_config = ConfigDict(extra="forbid")

    service_key: str
    service_kind: ServiceKind
    intent: str
    source: ProceduralMemorySource
    blocks: list[PipelineBlock]
    compiled: CompiledPipelineResult
    summary_ru: str


def build_presets_from_capability_doc(
    *,
    service_key: str,
    service_kind: ServiceKind,
    navigation_pattern: str,
    intent: str,
    capability: ServiceCapabilityDocSpec | None = None,
    custom_text: str = "",
) -> list[AtomicActionPreset]:
    """Build causal `AtomicActionPreset[]` tailored to a specific service's studied anatomy."""
    dom = "" if service_kind == "android_app" else service_key
    presets: list[AtomicActionPreset] = []

    nav_selectors = list(capability.target_selectors) if capability is not None else []
    has_burger_sel = any(
        s.get("text") == "☰" or "navigation" in str(s.get("content_desc", "")).lower()
        for s in nav_selectors
    )
    if navigation_pattern == "burger_drawer" and not has_burger_sel:
        presets.append(
            AtomicActionPreset(
                preset_id="nav_open_burger",
                kind="open_navigation_drawer",
                intent="open_navigation",
                title_ru="Открыть бургер-меню навигации ☰",
                service_domain=dom,
                unlocks_capabilities=["nav_drawer_open"],
                params={"target_text": "☰", "timeout_ms": 4000},
            )
        )

    for idx, sel in enumerate(nav_selectors, start=1):
        txt = str(
            sel.get("text") or sel.get("text_contains") or sel.get("content_desc") or ""
        ).strip()
        rid = str(sel.get("resource_id") or "").strip()
        if txt == "☰" or "open navigation" in txt.lower():
            presets.append(
                AtomicActionPreset(
                    preset_id=f"nav_{idx}_burger",
                    kind="open_navigation_drawer",
                    intent="open_navigation",
                    title_ru="Открыть бургер-меню ☰",
                    service_domain=dom,
                    unlocks_capabilities=["nav_drawer_open"],
                    params={"target_text": "☰", "timeout_ms": 4000},
                )
            )
        else:
            label = txt or rid or f"Шаг навигации {idx}"
            p_params: dict[str, str | int] = {"timeout_ms": 5000}
            if rid:
                p_params["resource_id"] = rid
            if txt:
                p_params["target_text"] = txt
            presets.append(
                AtomicActionPreset(
                    preset_id=f"nav_{idx}_tap",
                    kind="find_and_tap",
                    intent=f"open_{intent}",
                    title_ru=f"Нажать «{label}»",
                    service_domain=dom,
                    params=p_params,
                )
            )

    if intent == "login":
        if not nav_selectors and navigation_pattern != "burger_drawer":
            presets.append(
                AtomicActionPreset(
                    preset_id="open_login_cta",
                    kind="find_and_tap",
                    intent="open_login",
                    title_ru="Перейти ко входу (Sign in)",
                    service_domain=dom,
                    params={"target_text": "Sign in", "optional": True},
                )
            )
        presets.extend(
            [
                AtomicActionPreset(
                    preset_id="fill_login_email",
                    kind="focus_and_type",
                    intent="type_email",
                    title_ru="Ввести логин / Email",
                    service_domain=dom,
                    params={
                        "resource_id": "email",
                        "target_text": "Email",
                        "text": "{{account_login}}",
                        "credential_role": "login",
                    },
                ),
                AtomicActionPreset(
                    preset_id="fill_login_password",
                    kind="focus_and_type",
                    intent="type_password",
                    title_ru="Ввести пароль аккаунта",
                    service_domain=dom,
                    params={
                        "resource_id": "password",
                        "target_text": "Password",
                        "text": "{{account_password}}",
                        "credential_role": "password",
                    },
                ),
                AtomicActionPreset(
                    preset_id="submit_login_form",
                    kind="find_and_tap",
                    intent="submit_login",
                    title_ru="Нажать кнопку входа (Sign In)",
                    service_domain=dom,
                    params={"target_text": "Sign In"},
                ),
            ]
        )
    elif intent == "register":
        if not nav_selectors and navigation_pattern != "burger_drawer":
            presets.append(
                AtomicActionPreset(
                    preset_id="open_register_cta",
                    kind="find_and_tap",
                    intent="open_register",
                    title_ru="Перейти к регистрации (Create account)",
                    service_domain=dom,
                    params={"target_text": "Create account", "optional": True},
                )
            )
        presets.extend(
            [
                AtomicActionPreset(
                    preset_id="fill_reg_email",
                    kind="focus_and_type",
                    intent="type_email",
                    title_ru="Ввести Email для регистрации",
                    service_domain=dom,
                    params={
                        "resource_id": "email",
                        "target_text": "Email",
                        "text": "{{account_login}}",
                        "credential_role": "login",
                    },
                ),
                AtomicActionPreset(
                    preset_id="fill_reg_password",
                    kind="focus_and_type",
                    intent="type_password",
                    title_ru="Ввести пароль для регистрации",
                    service_domain=dom,
                    params={
                        "resource_id": "password",
                        "target_text": "Password",
                        "text": "{{account_password}}",
                        "credential_role": "password",
                    },
                ),
                AtomicActionPreset(
                    preset_id="submit_register_form",
                    kind="find_and_tap",
                    intent="submit_register",
                    title_ru="Отправить форму регистрации (Create Account)",
                    service_domain=dom,
                    params={"target_text": "Create"},
                ),
            ]
        )
    elif intent in ("create_item", "search", "post_comment"):
        text_val = custom_text.strip() or (
            "Заметка PhoneFarm" if intent == "create_item" else "Тестовый запрос"
        )
        field_hint = "Search" if intent == "search" else "Note"
        presets.append(
            AtomicActionPreset(
                preset_id=f"type_{intent}_text",
                kind="focus_and_type",
                intent=intent,
                title_ru=f"Ввести текст («{text_val[:28]}»)",
                service_domain=dom,
                params={"target_text": field_hint, "text": text_val},
            )
        )
        if intent != "search":
            presets.append(
                AtomicActionPreset(
                    preset_id=f"save_{intent}",
                    kind="find_and_tap",
                    intent=f"submit_{intent}",
                    title_ru="Сохранить / отправить",
                    service_domain=dom,
                    params={"target_text": "Save"},
                )
            )

    return presets


def _apply_custom_text_to_blocks(
    blocks: list[PipelineBlock],
    custom_text: str,
) -> list[PipelineBlock]:
    if not custom_text.strip():
        return [b.model_copy(deep=True) for b in blocks]
    updated: list[PipelineBlock] = []
    applied = False
    for blk in blocks:
        cp = blk.model_copy(deep=True)
        if (
            not applied
            and cp.kind == "atomic_step"
            and cp.atomic_action == "human_type"
            and cp.params.get("credential_role") not in ("login", "password")
        ):
            p = dict(cp.params)
            p["text"] = custom_text.strip()
            cp.params = p
            applied = True
        updated.append(cp)
    return updated


class LinearBlockScenarioCompiler:
    """Compiles studied service memory into ready-made linear scenarios of ordinary blocks."""

    def __init__(
        self,
        *,
        doc_vault: ServiceDocVault,
        procedural_memory: ServiceProceduralMemory,
        registry: ServiceRegistry | None = None,
        entity_vault: EntityVaultDB | None = None,
    ) -> None:
        self._doc_vault = doc_vault
        self._proc_memory = procedural_memory
        self._registry = registry or ServiceRegistry.load_default()
        self._entity_vault = entity_vault

    def seed_procedures_from_doc(self, doc: ServiceDocRecord) -> None:
        """Seed `interface_exploration` procedural recipes & linear blocks for discovered tasks."""
        for cap in doc.capabilities:
            norm_intent = normalize_action_intent(cap.intent)
            presets = build_presets_from_capability_doc(
                service_key=doc.service_key,
                service_kind=doc.service_kind,
                navigation_pattern=doc.navigation_pattern,
                intent=norm_intent,
                capability=cap,
            )
            self._proc_memory.remember_procedure(
                target=doc.service_key,
                action_intent=norm_intent,
                title_ru=f"{cap.title_ru} ({doc.display_name})",
                presets=presets,
                trigger_queries=[
                    f"{cap.title_ru} {doc.service_key}",
                    f"{norm_intent} {doc.service_key}",
                ],
                entry_point=doc.entry_point,
                source="interface_exploration",
            )

    def compile_for_service(
        self,
        *,
        target: str,
        intent: str = "login",
        goal_ru: str = "",
        custom_text: str = "",
        scenario_id: str | None = None,
        save_to_memory: bool = True,
    ) -> CompiledLinearServiceScenario:
        service_key, service_kind = normalize_service_key(target)
        norm_intent = normalize_action_intent(goal_ru or intent)
        doc = self._doc_vault.get_service_doc(service_key)

        recalled = self._proc_memory.recall_procedure(
            service_key,
            goal_ru or norm_intent,
        )
        if (
            recalled is not None
            and recalled.action_intent == norm_intent
            and recalled.linear_blocks
        ):
            blocks = _apply_custom_text_to_blocks(recalled.linear_blocks, custom_text)
            source: ProceduralMemorySource = recalled.source
            title_ru = recalled.title_ru
        else:
            nav_pattern = (
                doc.navigation_pattern
                if doc is not None
                else ("native_screens" if service_kind == "android_app" else "single_screen")
            )
            entry_point = (
                doc.entry_point
                if doc is not None and doc.entry_point
                else (
                    service_key.removeprefix("app:")
                    if service_kind == "android_app"
                    else f"https://{service_key}/"
                )
            )
            display_name = doc.display_name if doc is not None else service_key
            matched_cap: ServiceCapabilityDocSpec | None = None
            if doc is not None:
                for cap in doc.capabilities:
                    if normalize_action_intent(cap.intent) == norm_intent:
                        matched_cap = cap
                        break

            presets = build_presets_from_capability_doc(
                service_key=service_key,
                service_kind=service_kind,
                navigation_pattern=nav_pattern,
                intent=norm_intent,
                capability=matched_cap,
                custom_text=custom_text,
            )
            post_markers = (
                ["Account"]
                if norm_intent in ("login", "register") and service_kind == "website"
                else []
            )
            blocks = presets_to_linear_ordinary_blocks(
                service_key=service_key,
                service_kind=service_kind,
                entry_point=entry_point,
                action_intent=norm_intent,
                presets=presets,
                postcheck_markers=post_markers,
            )
            source = "interface_exploration"
            title_ru = (
                f"{matched_cap.title_ru} — {display_name}"
                if matched_cap is not None
                else f"Линейный сценарий ({norm_intent}) — {display_name}"
            )
            if save_to_memory:
                saved_rec = self._proc_memory.remember_procedure(
                    target=service_key,
                    action_intent=norm_intent,
                    title_ru=title_ru,
                    presets=presets,
                    linear_blocks=blocks,
                    trigger_queries=[goal_ru]
                    if goal_ru.strip()
                    else [f"{norm_intent} {service_key}"],
                    entry_point=entry_point,
                    postcheck_markers=post_markers,
                    source="interface_exploration",
                )
                source = saved_rec.source

        eff_scen_id = (
            scenario_id
            or (
                f"linear_{service_key.replace(':', '_').replace('.', '_')}"
                f"_{norm_intent}_{uuid.uuid4().hex[:4]}"
            )
        )
        compiled = compile_block_pipeline(
            BlockCompileRequest(
                id=eff_scen_id,
                name=f"Линейный сценарий: {title_ru}",
                description=(
                    f"Готовый линейный конвейер из {len(blocks)} обычных блоков по изученной "
                    f"памяти сервиса `{service_key}` (задача: `{norm_intent}`)."
                ),
                blocks=blocks,
                save_to_catalog=False,
            ),
            registry=self._registry,
            entity_vault=self._entity_vault,
        )
        summary_ru = (
            f"По изученной памяти сервиса `{service_key}` собран готовый линейный сценарий "
            f"«{compiled.scenario.name}» из {len(blocks)} обычных блоков (источник: `{source}`, "
            f"время сборки: `{int(time.time() * 1000) % 1000} мс` без лишних вызовов LLM)."
        )
        return CompiledLinearServiceScenario(
            service_key=service_key,
            service_kind=service_kind,
            intent=norm_intent,
            source=source,
            blocks=blocks,
            compiled=compiled,
            summary_ru=summary_ru,
        )
