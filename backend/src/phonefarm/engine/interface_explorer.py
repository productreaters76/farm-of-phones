"""On-Demand Safe Interface Explorer («Изучи интерфейс», `InterfaceExplorer`, `Track 22`).

Studies any website (`https://nordelvpn.com`) or Android app (`org.fossify.notes`), safely reveals
collapsed non-destructive navigation drawers (`☰` / `Open navigation`) while strictly enforcing
Safety Interlock (never tapping CAPTCHA/Turnstile/2FA or destructive buttons), sends a 100%
prefix-cached request (`CachedPromptFoundation`) with live `PFVF` vision + UI snapshots, correlates
discovered elements with standard tasks (`login`, `register`, `open_profile`, `create_item`), and
persists the structured passport into PostgreSQL `ServiceDocVault` + `./artifacts/service_docs/`.
"""

from __future__ import annotations

import time
from typing import Any

from pydantic import BaseModel, ConfigDict

from phonefarm.ai.cached_foundation import build_cached_task_envelope
from phonefarm.ai.client import AiGatewayError, AiStructuredClient
from phonefarm.ai.modules import RuntimeModuleController
from phonefarm.dal.base import DeviceDriver
from phonefarm.domain.action_presets import AtomicActionPreset, PresetPostCheckSpec
from phonefarm.domain.linear_scenario_compiler import LinearBlockScenarioCompiler
from phonefarm.domain.pfdp import ScreenHierarchyPayload, UiNode
from phonefarm.domain.procedural_memory import ServiceProceduralMemory
from phonefarm.domain.service_docs import (
    NavigationPatternKind,
    ServiceCapabilityDocSpec,
    ServiceDocRecord,
    ServiceDocVault,
    ServiceKind,
    ServiceScreenDocSpec,
    normalize_service_key,
)
from phonefarm.engine.incidents import (
    compute_screen_signature,
    extract_browser_url_bar,
    is_protected_security_widget,
    summarize_visible_elements,
)
from phonefarm.engine.precheck import (
    find_burger_menu_node,
    is_browser_omnibox_node,
    is_navigation_drawer_already_open,
)
from phonefarm.engine.service_map import (
    ContinuousSnapshotRecorder,
    ServiceMapStore,
    classify_screen_role,
)
from phonefarm.motorics.synthesizer import HumanMotoricsSynthesizer
from phonefarm.vision.ocr import LocalPfvfOcrEngine, OcrEngine

_EXPLORE_RESPONSE_SCHEMA_HINT = (
    '{"display_name": "<name>", "overview_ru": "<Russian summary>", '
    '"navigation_pattern": "burger_drawer"|"bottom_tabs"|"top_nav"|"native_screens"|'
    '"single_screen", "screens": [{"screen_role": "landing"|"nav_drawer"|"login_form"|'
    '"register_form"|"content", "title_ru": "<title>", "url_or_activity": "<url/pkg>", '
    '"key_elements": ["..."], "notes_ru": "..."}], "capabilities": [{"intent": '
    '"login"|"register"|"create_item"|"search"|"open_profile"|"navigate_sections", '
    '"title_ru": "<Russian task title>", "navigation_steps_ru": ["step 1", "step 2"], '
    '"target_selectors": [{"text": "..."}]}]}'
)


class InterfaceExplorationResult(BaseModel):
    """Structured result of `InterfaceExplorer.explore(...)` (`POST /api/service-docs/explore`)."""

    model_config = ConfigDict(extra="forbid")

    doc: ServiceDocRecord
    used_ai: bool = False
    ai_model: str = "local"
    revealed_hidden_navigation: bool = False
    captured_screens_count: int = 1
    summary_ru: str
    latency_ms: int | None = None


def _bounds_overlap_any_security_widget(
    candidate: UiNode,
    hierarchy: ScreenHierarchyPayload,
) -> bool:
    cx, cy = candidate.bounds.center
    for node in hierarchy.nodes:
        if node.node_id == candidate.node_id:
            continue
        if is_protected_security_widget(node):
            b = node.bounds
            if b.left <= cx <= b.right and b.top <= cy <= b.bottom:
                return True
    return False


def _extract_meaningful_labels(hierarchy: ScreenHierarchyPayload | None) -> list[str]:
    if hierarchy is None:
        return []
    labels: list[str] = []
    for node in hierarchy.nodes:
        if is_browser_omnibox_node(node) or is_protected_security_widget(node):
            continue
        label = (node.text or node.content_desc or node.resource_id).strip()
        if label and label not in labels:
            labels.append(label[:80])
    return labels[:20]


def _synthesize_deterministic_exploration(
    *,
    service_key: str,
    service_kind: ServiceKind,
    entry_point: str,
    initial_hierarchy: ScreenHierarchyPayload | None,
    revealed_hierarchy: ScreenHierarchyPayload | None,
    revealed_drawer: bool,
) -> tuple[
    str,
    str,
    NavigationPatternKind,
    list[ServiceScreenDocSpec],
    list[ServiceCapabilityDocSpec],
]:
    display_name = service_key[4:] if service_kind == "android_app" else service_key
    nav_pattern: NavigationPatternKind = (
        "burger_drawer"
        if revealed_drawer
        else ("native_screens" if service_kind == "android_app" else "single_screen")
    )

    screens: list[ServiceScreenDocSpec] = []
    init_elems = _extract_meaningful_labels(initial_hierarchy)
    if initial_hierarchy is not None:
        role_0 = classify_screen_role(initial_hierarchy)
        url_0 = (
            extract_browser_url_bar(initial_hierarchy)
            or initial_hierarchy.activity_name
            or entry_point
        )
        screens.append(
            ServiceScreenDocSpec(
                screen_role=role_0,
                title_ru="Стартовый экран сервиса",
                url_or_activity=url_0,
                key_elements=init_elems,
                notes_ru=(
                    "Обнаружено скрытое бургер-меню навигации ☰."
                    if revealed_drawer
                    else "Прямой доступ к элементам стартового экрана."
                ),
            )
        )

    drawer_elems = _extract_meaningful_labels(revealed_hierarchy)
    if revealed_drawer and revealed_hierarchy is not None:
        url_1 = (
            extract_browser_url_bar(revealed_hierarchy)
            or revealed_hierarchy.activity_name
            or entry_point
        )
        screens.append(
            ServiceScreenDocSpec(
                screen_role="nav_drawer",
                title_ru="Раскрытое меню навигации (☰)",
                url_or_activity=url_1,
                key_elements=drawer_elems,
                notes_ru="Дочерние пункты навигации доступны только после нажатия ☰.",
            )
        )

    active_hierarchy = revealed_hierarchy or initial_hierarchy
    capabilities: list[ServiceCapabilityDocSpec] = []
    if active_hierarchy is not None:
        for node in active_hierarchy.nodes:
            if is_browser_omnibox_node(node) or is_protected_security_widget(node):
                continue
            txt = (node.text or node.content_desc).strip()
            low = f"{node.text} {node.content_desc} {node.resource_id}".lower()
            if not txt and not node.resource_id:
                continue

            sel: dict[str, Any] = (
                {"text": txt}
                if node.text.strip()
                else (
                    {"content_desc": node.content_desc.strip()}
                    if node.content_desc.strip()
                    else {"resource_id": node.resource_id.strip()}
                )
            )
            prefix_steps = ["Открыть бургер-меню ☰"] if revealed_drawer else []
            prefix_sels: list[dict[str, Any]] = [{"text": "☰"}] if revealed_drawer else []

            if any(k in low for k in ("sign in", "log in", "login", "войти", "вход")):
                if not any(c.intent == "login" for c in capabilities):
                    capabilities.append(
                        ServiceCapabilityDocSpec(
                            intent="login",
                            title_ru="Вход в существующий аккаунт",
                            navigation_steps_ru=[*prefix_steps, f"Нажать «{txt or 'Sign in'}»"],
                            target_selectors=[*prefix_sels, sel],
                        )
                    )
            elif any(
                k in low
                for k in (
                    "create account",
                    "sign up",
                    "register",
                    "регистрац",
                    "создать аккаунт",
                )
            ):
                if not any(c.intent == "register" for c in capabilities):
                    capabilities.append(
                        ServiceCapabilityDocSpec(
                            intent="register",
                            title_ru="Регистрация нового аккаунта",
                            navigation_steps_ru=[
                                *prefix_steps,
                                f"Нажать «{txt or 'Create account'}»",
                            ],
                            target_selectors=[*prefix_sels, sel],
                        )
                    )
            elif any(k in low for k in ("new note", "create_note", "fab", "добавить", "создать")):
                if not any(c.intent == "create_item" for c in capabilities):
                    capabilities.append(
                        ServiceCapabilityDocSpec(
                            intent="create_item",
                            title_ru="Создание новой записи / элемента",
                            navigation_steps_ru=[f"Нажать «{txt or node.resource_id}»"],
                            target_selectors=[sel],
                        )
                    )
            elif any(k in low for k in ("search", "поиск", "найти")):
                if not any(c.intent == "search" for c in capabilities):
                    capabilities.append(
                        ServiceCapabilityDocSpec(
                            intent="search",
                            title_ru="Поиск по сервису",
                            navigation_steps_ru=[f"Открыть поиск «{txt or node.resource_id}»"],
                            target_selectors=[sel],
                        )
                    )

    cap_titles = ", ".join(c.title_ru for c in capabilities) or "базовая навигация"
    overview_ru = (
        f"Изучен интерфейс `{display_name}` (паттерн: `{nav_pattern}`, экранов: `{len(screens)}`). "
        f"Обнаруженные задачи: {cap_titles}."
    )
    return display_name, overview_ru, nav_pattern, screens, capabilities


class InterfaceExplorer:
    """Active non-destructive UI explorer saving service documentation via cached foundation LLM."""

    def __init__(
        self,
        *,
        doc_vault: ServiceDocVault,
        service_map_store: ServiceMapStore | None = None,
        procedural_memory: ServiceProceduralMemory | None = None,
        ai_client: AiStructuredClient | None = None,
        module_controller: RuntimeModuleController | None = None,
        ocr_engine: OcrEngine | None = None,
    ) -> None:
        self._doc_vault = doc_vault
        self._map_store = service_map_store
        self._procedural_memory = procedural_memory
        self._recorder = (
            ContinuousSnapshotRecorder(map_store=service_map_store)
            if service_map_store is not None
            else None
        )
        self._ai_client = ai_client
        self._modules = module_controller
        self._ocr: OcrEngine = ocr_engine or LocalPfvfOcrEngine()
        self._motorics = HumanMotoricsSynthesizer()

    async def explore(
        self,
        *,
        target: str = "",
        driver: DeviceDriver | None = None,
        hierarchy: ScreenHierarchyPayload | None = None,
        pfvf_frame: bytes | None = None,
        task_hint_ru: str = "",
    ) -> InterfaceExplorationResult:
        cleaned_target = target.strip()
        initial_h = hierarchy
        active_frame = pfvf_frame

        # 1. Resolve target from driver if user said simply «Изучи интерфейс» on current screen
        if driver is not None and not cleaned_target:
            initial_h = await driver.request_hierarchy()
            active_frame = driver.latest_frame
            cur_url = extract_browser_url_bar(initial_h)
            if cur_url:
                cleaned_target = cur_url
            elif initial_h.package_name and initial_h.package_name != "com.android.chrome":
                cleaned_target = f"app:{initial_h.package_name}"
            else:
                cleaned_target = "current.local"

        service_key, service_kind = normalize_service_key(cleaned_target or "current.local")
        entry_point = (
            service_key[4:]
            if service_kind == "android_app"
            else (
                cleaned_target
                if cleaned_target.startswith(("http://", "https://"))
                else f"https://{service_key}/"
            )
        )

        # 2. Navigate & inspect initial screen safely on live/simulated device
        revealed_drawer = False
        revealed_h: ScreenHierarchyPayload | None = None

        if driver is not None:
            if cleaned_target:
                if service_kind == "android_app":
                    await driver.launch_app(service_key[4:], "")
                else:
                    existing_h = driver.latest_hierarchy
                    cur_dom = ""
                    if existing_h is not None:
                        cur_url = extract_browser_url_bar(existing_h)
                        if cur_url:
                            cur_dom, _ = normalize_service_key(cur_url)
                    if cur_dom != service_key or existing_h is None:
                        await driver.launch_app("com.android.chrome", entry_point)

            initial_h = await driver.request_hierarchy()
            active_frame = driver.latest_frame

            if self._recorder is not None and service_kind == "website":
                self._recorder.capture_snapshot(
                    service_domain=service_key,
                    hierarchy=initial_h,
                    pfvf_frame=active_frame,
                )

            # Check for collapsed mobile burger menu ☰ (Strict Safety Interlock!)
            burger_node = find_burger_menu_node(initial_h)
            if (
                burger_node is not None
                and not is_navigation_drawer_already_open(initial_h)
                and not is_protected_security_widget(burger_node)
                and not _bounds_overlap_any_security_widget(burger_node, initial_h)
            ):
                before_sig = compute_screen_signature(initial_h)
                cx, cy = burger_node.bounds.center
                tap_cmd = self._motorics.synthesize_point_tap(cx, cy, driver.info.screen)
                await driver.send_touch_path(tap_cmd)
                revealed_h = await driver.request_hierarchy()
                active_frame = driver.latest_frame or active_frame
                after_sig = compute_screen_signature(revealed_h)
                if after_sig != before_sig:
                    revealed_drawer = True
                    if (
                        self._recorder is not None
                        and self._map_store is not None
                        and service_kind == "website"
                    ):
                        snap_before = self._recorder.capture_snapshot(
                            service_domain=service_key,
                            hierarchy=initial_h,
                            pfvf_frame=pfvf_frame,
                        )
                        snap_after = self._recorder.capture_snapshot(
                            service_domain=service_key,
                            hierarchy=revealed_h,
                            pfvf_frame=active_frame,
                        )
                        if snap_before is not None and snap_after is not None:
                            drawer_preset = AtomicActionPreset(
                                preset_id="explore_open_burger_drawer",
                                kind="open_navigation_drawer",
                                intent="open_navigation",
                                title_ru="Открыть мобильное бургер-меню ☰",
                                service_domain=service_key,
                                unlocks_capabilities=["nav_drawer_open"],
                                params={"target_text": "☰", "timeout_ms": 4000},
                                postcheck=PresetPostCheckSpec(expect_screen_change=True),
                            )
                            self._recorder.record_transition(
                                service_domain=service_key,
                                before_snapshot=snap_before,
                                after_snapshot=snap_after,
                                preset=drawer_preset,
                                parent_action_id="",
                            )

        # 3. Build deterministic baseline & optionally enrich via 100% Cached Foundation LLM
        (
            det_name,
            det_overview,
            det_nav,
            det_screens,
            det_caps,
        ) = _synthesize_deterministic_exploration(
            service_key=service_key,
            service_kind=service_kind,
            entry_point=entry_point,
            initial_hierarchy=initial_h,
            revealed_hierarchy=revealed_h,
            revealed_drawer=revealed_drawer,
        )

        used_ai = False
        latency_ms: int | None = None
        ai_model = (
            self._modules.snapshot().ai_model
            if self._modules is not None and self._modules.snapshot().ai_model
            else "local"
        )
        can_use_ai = self._ai_client is not None and (
            self._modules is None
            or (self._modules.ai_configured and not self._modules.circuit_open)
        )

        final_name = det_name
        final_overview = det_overview
        final_nav: NavigationPatternKind = det_nav
        final_screens = det_screens
        final_caps = det_caps

        if can_use_ai and self._ai_client is not None:
            ocr_0 = (
                [b.text for b in self._ocr.extract_text_blocks(active_frame)]
                if active_frame is not None
                else []
            )
            vis_initial = (
                summarize_visible_elements(initial_h, ocr_0) if initial_h is not None else []
            )
            vis_revealed = (
                summarize_visible_elements(revealed_h, ocr_0) if revealed_h is not None else []
            )
            scoped_ctx = self._doc_vault.build_scoped_prompt_context(service_key)
            sys_prompt, usr_prompt = build_cached_task_envelope(
                task_role="explore_interface",
                response_schema_hint=_EXPLORE_RESPONSE_SCHEMA_HINT,
                service_context=scoped_ctx,
                task_payload={
                    "service_key": service_key,
                    "service_kind": service_kind,
                    "entry_point": entry_point,
                    "task_hint_ru": task_hint_ru
                    or "Изучи интерфейс и соотнеси элементы с задачами",
                    "revealed_hidden_navigation": revealed_drawer,
                    "initial_visible_elements": vis_initial[:45],
                    "revealed_drawer_elements": vis_revealed[:45],
                },
            )
            t0 = time.monotonic()
            try:
                raw_ai = await self._ai_client.complete_json(
                    system_prompt=sys_prompt,
                    user_prompt=usr_prompt,
                    pfvf_frame=active_frame,
                )
                latency_ms = int((time.monotonic() - t0) * 1000)
                used_ai = True
                if self._modules is not None:
                    self._modules.record_ai_success(
                        latency_ms,
                        operation="ai_chat",
                        usage=getattr(self._ai_client, "last_call_usage", None),
                        rate_limits=getattr(self._ai_client, "last_rate_limits", None),
                    )
                if str(raw_ai.get("display_name") or "").strip():
                    final_name = str(raw_ai["display_name"]).strip()
                if str(raw_ai.get("overview_ru") or "").strip():
                    final_overview = str(raw_ai["overview_ru"]).strip()
                raw_nav = str(raw_ai.get("navigation_pattern") or "")
                if raw_nav in (
                    "burger_drawer",
                    "bottom_tabs",
                    "top_nav",
                    "native_screens",
                    "single_screen",
                ):
                    final_nav = raw_nav  # type: ignore[assignment]
                if isinstance(raw_ai.get("screens"), list) and raw_ai["screens"]:
                    parsed_screens = [
                        ServiceScreenDocSpec.model_validate(s)
                        for s in raw_ai["screens"]
                        if isinstance(s, dict) and s.get("title_ru")
                    ]
                    if parsed_screens:
                        final_screens = parsed_screens
                if isinstance(raw_ai.get("capabilities"), list) and raw_ai["capabilities"]:
                    parsed_caps = [
                        ServiceCapabilityDocSpec.model_validate(c)
                        for c in raw_ai["capabilities"]
                        if isinstance(c, dict) and c.get("intent") and c.get("title_ru")
                    ]
                    if parsed_caps:
                        final_caps = parsed_caps
            except AiGatewayError as exc:
                if self._modules is not None:
                    self._modules.record_ai_failure(
                        exc.error_kind,
                        str(exc),
                        operation="ai_chat",
                        rate_limits=getattr(self._ai_client, "last_rate_limits", None),
                    )
            except Exception:
                pass

        saved_doc = self._doc_vault.upsert_service_doc(
            target=service_key,
            display_name=final_name,
            entry_point=entry_point,
            overview_ru=final_overview,
            navigation_pattern=final_nav,
            screens=final_screens,
            capabilities=final_caps,
            trust_status="explored",
        )
        if self._procedural_memory is not None and saved_doc.capabilities:
            LinearBlockScenarioCompiler(
                doc_vault=self._doc_vault,
                procedural_memory=self._procedural_memory,
            ).seed_procedures_from_doc(saved_doc)
        screens_cnt = max(1, len(saved_doc.screens))
        summary_ru = (
            f"Интерфейс «{saved_doc.display_name}» (`{saved_doc.service_key}`) изучен и сохранён "
            f"в постоянную документацию PostgreSQL (экранов: {screens_cnt}, задач: "
            f"{len(saved_doc.capabilities)}"
            + (", раскрыто скрытое меню ☰" if revealed_drawer else "")
            + ")."
        )
        return InterfaceExplorationResult(
            doc=saved_doc,
            used_ai=used_ai,
            ai_model=ai_model if used_ai else "local",
            revealed_hidden_navigation=revealed_drawer,
            captured_screens_count=screens_cnt,
            summary_ru=summary_ru,
            latency_ms=latency_ms,
        )
