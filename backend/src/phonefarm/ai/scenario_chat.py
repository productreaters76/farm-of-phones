"""Conversational Scenario Architect (`ChatScenarioArchitect`) & PostgreSQL Chat Session Store
(`ScenarioChatStore`, Track 16 + Track 22 «Изучи интерфейс») supporting on-the-fly scenario
creation, multi-turn refinement, full recreation, and active interface exploration grounded in
`PhoneFarmKnowledgeBase` and `ServiceDocVault`.
"""

from __future__ import annotations

import json
import re
import threading
import time
import uuid
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from phonefarm.ai.client import AiGatewayError, AiStructuredClient, HttpAiGatewayClient
from phonefarm.ai.knowledge_base import PhoneFarmKnowledgeBase, ScenarioArchitectMode
from phonefarm.ai.modules import RuntimeModuleController
from phonefarm.ai.scenario_generator import AiScenarioGenerator
from phonefarm.config import CoreSettings
from phonefarm.db.sql_adapter import DatabaseBackendKind, SqlAdapter, build_sql_adapter
from phonefarm.domain.entity_vault import EntityVaultDB
from phonefarm.domain.service_blocks import (
    BlockCompileRequest,
    CompiledPipelineResult,
    PipelineBlock,
    ServiceRegistry,
    compile_block_pipeline,
)

if TYPE_CHECKING:
    from phonefarm.dal.registry import DeviceRegistry
    from phonefarm.domain.linear_scenario_compiler import LinearBlockScenarioCompiler
    from phonefarm.domain.procedural_memory import ServiceProceduralMemory
    from phonefarm.domain.service_docs import ServiceDocVault
    from phonefarm.engine.interface_explorer import InterfaceExplorer

ChatRequestedMode = Literal["auto", "create", "refine", "recreate"]

_EXPLORE_TRIGGER_PHRASES: tuple[str, ...] = (
    "изучи интерфейс",
    "изучить интерфейс",
    "исследуй интерфейс",
    "исследовать интерфейс",
    "задокументируй интерфейс",
    "составь документацию по интерфейсу",
    "проанализируй интерфейс",
)
_CHAT_URL_RE = re.compile(
    r"(?:https?://[^\s«»\"',;]+|(?:[a-zA-Z0-9-]+\.)+(?:ru|com|org|net|io|me|dev|app|live|su|рф)(?:/[^\s«»\"',;]*)?)",
    re.IGNORECASE,
)
_CHAT_APP_PKG_RE = re.compile(
    r"\b(?:app:)?((?:com|org|net|io|ru|me|dev|app)\.[a-zA-Z0-9_]+(?:\.[a-zA-Z0-9_]+)+)\b"
)


def _detect_explore_interface_target(prompt: str) -> str | None:
    """If `prompt` asks to explore/document an interface, return the target URL/package or `''`."""
    low = prompt.strip().lower()
    if not any(phrase in low for phrase in _EXPLORE_TRIGGER_PHRASES):
        return None
    pkg_match = _CHAT_APP_PKG_RE.search(prompt)
    if pkg_match is not None:
        return f"app:{pkg_match.group(1).lower()}"
    url_match = _CHAT_URL_RE.search(prompt)
    if url_match is not None:
        raw_u = url_match.group(0).rstrip(".,;)")
        return raw_u if raw_u.startswith(("http://", "https://")) else f"https://{raw_u}"
    if "fossify" in low or "заметк" in low:
        return "app:org.fossify.notes"
    return ""


class ScenarioChatMessageDto(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message_id: str
    role: Literal["user", "assistant"]
    mode: ScenarioArchitectMode
    content_ru: str
    changes_ru: list[str] = Field(default_factory=list)
    blocks: list[PipelineBlock] = Field(default_factory=list)
    scenario_name: str = ""
    used_ai: bool = False
    ai_model: str = ""
    latency_ms: int | None = None
    created_at_ms: int


class ScenarioChatSessionSummaryDto(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str
    title_ru: str
    device_id: str = "*"
    active_scenario_id: str = ""
    message_count: int = 0
    created_at_ms: int
    updated_at_ms: int


class ScenarioChatSessionDetailDto(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str
    title_ru: str
    device_id: str = "*"
    active_scenario_id: str = ""
    created_at_ms: int
    updated_at_ms: int
    messages: list[ScenarioChatMessageDto] = Field(default_factory=list)


class ScenarioChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: str = ""
    session_id: str | None = None
    mode: ChatRequestedMode = "auto"
    preset_id: str | None = None
    current_blocks: list[PipelineBlock] = Field(default_factory=list)
    device_id: str | None = None
    save_to_catalog: bool = True
    auto_start_run: bool = False
    delay_scale: float = Field(default=0.35, ge=0.0, le=5.0)


class ScenarioChatTurnResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str
    mode_used: ScenarioArchitectMode
    used_ai: bool
    ai_model: str
    reply_ru: str
    changes_ru: list[str]
    latency_ms: int | None = None
    compiled: CompiledPipelineResult
    messages: list[ScenarioChatMessageDto]


class ScenarioChatStore:
    """PostgreSQL-backed multi-turn conversation store for Scenario Architect sessions."""

    def __init__(
        self,
        *,
        dsn: str | None = None,
        schema: str = "public",
        db_path: Path | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._db: SqlAdapter = build_sql_adapter(dsn=dsn, schema=schema, db_path=db_path)
        with self._lock:
            self._init_schema()

    @property
    def backend_kind(self) -> DatabaseBackendKind:
        return self._db.backend_kind

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _init_schema(self) -> None:
        self._db.execute(
            """
            CREATE TABLE IF NOT EXISTS scenario_chat_sessions (
                session_id TEXT PRIMARY KEY,
                title_ru TEXT NOT NULL DEFAULT '',
                device_id TEXT NOT NULL DEFAULT '*',
                active_scenario_id TEXT NOT NULL DEFAULT '',
                created_at_ms BIGINT NOT NULL,
                updated_at_ms BIGINT NOT NULL
            )
            """
        )
        self._db.execute(
            """
            CREATE TABLE IF NOT EXISTS scenario_chat_messages (
                message_id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                role TEXT NOT NULL,
                mode TEXT NOT NULL,
                content_ru TEXT NOT NULL,
                changes_json TEXT NOT NULL DEFAULT '[]',
                blocks_json TEXT NOT NULL DEFAULT '[]',
                scenario_name TEXT NOT NULL DEFAULT '',
                used_ai INTEGER NOT NULL DEFAULT 0,
                ai_model TEXT NOT NULL DEFAULT '',
                latency_ms INTEGER,
                created_at_ms BIGINT NOT NULL
            )
            """
        )
        self._db.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_scenario_chat_msg_session
            ON scenario_chat_messages (session_id, created_at_ms)
            """
        )

    def ensure_session(
        self,
        *,
        session_id: str | None = None,
        title_ru: str = "Новый диалог сценария",
        device_id: str = "*",
    ) -> str:
        sid = (session_id or "").strip() or f"chat_{uuid.uuid4().hex[:12]}"
        now_ms = int(time.time() * 1000)
        with self._lock:
            existing = self._db.fetchone(
                "SELECT session_id FROM scenario_chat_sessions WHERE session_id = %s",
                (sid,),
            )
            if existing is None:
                self._db.execute(
                    """
                    INSERT INTO scenario_chat_sessions (
                        session_id, title_ru, device_id, active_scenario_id,
                        created_at_ms, updated_at_ms
                    ) VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (sid, title_ru[:120], device_id.strip() or "*", "", now_ms, now_ms),
                )
        return sid

    def append_message(
        self,
        *,
        session_id: str,
        role: Literal["user", "assistant"],
        mode: ScenarioArchitectMode,
        content_ru: str,
        changes_ru: list[str] | None = None,
        blocks: list[PipelineBlock] | None = None,
        scenario_name: str = "",
        active_scenario_id: str = "",
        used_ai: bool = False,
        ai_model: str = "",
        latency_ms: int | None = None,
    ) -> ScenarioChatMessageDto:
        now_ms = int(time.time() * 1000)
        msg = ScenarioChatMessageDto(
            message_id=f"msg_{uuid.uuid4().hex[:12]}",
            role=role,
            mode=mode,
            content_ru=content_ru,
            changes_ru=list(changes_ru or []),
            blocks=[b.model_copy(deep=True) for b in (blocks or [])],
            scenario_name=scenario_name,
            used_ai=used_ai,
            ai_model=ai_model,
            latency_ms=latency_ms,
            created_at_ms=now_ms,
        )
        blocks_serialized = json.dumps(
            [b.model_dump() for b in msg.blocks],
            ensure_ascii=False,
        )
        changes_serialized = json.dumps(msg.changes_ru, ensure_ascii=False)
        with self._lock:
            self._db.execute(
                """
                INSERT INTO scenario_chat_messages (
                    message_id, session_id, role, mode, content_ru,
                    changes_json, blocks_json, scenario_name, used_ai,
                    ai_model, latency_ms, created_at_ms
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    msg.message_id,
                    session_id,
                    msg.role,
                    msg.mode,
                    msg.content_ru,
                    changes_serialized,
                    blocks_serialized,
                    msg.scenario_name,
                    1 if msg.used_ai else 0,
                    msg.ai_model,
                    msg.latency_ms,
                    msg.created_at_ms,
                ),
            )
            if scenario_name or active_scenario_id:
                self._db.execute(
                    """
                    UPDATE scenario_chat_sessions
                    SET title_ru = CASE WHEN %s != '' THEN %s ELSE title_ru END,
                        active_scenario_id = CASE
                            WHEN %s != '' THEN %s
                            ELSE active_scenario_id
                        END,
                        updated_at_ms = %s
                    WHERE session_id = %s
                    """,
                    (
                        scenario_name[:120],
                        scenario_name[:120],
                        active_scenario_id,
                        active_scenario_id,
                        now_ms,
                        session_id,
                    ),
                )
            else:
                self._db.execute(
                    "UPDATE scenario_chat_sessions SET updated_at_ms = %s WHERE session_id = %s",
                    (now_ms, session_id),
                )
        return msg

    def get_session(self, session_id: str) -> ScenarioChatSessionDetailDto | None:
        with self._lock:
            s_row = self._db.fetchone(
                "SELECT * FROM scenario_chat_sessions WHERE session_id = %s",
                (session_id.strip(),),
            )
            if s_row is None:
                return None
            m_rows = self._db.fetchall(
                """
                SELECT * FROM scenario_chat_messages
                WHERE session_id = %s
                ORDER BY created_at_ms ASC, message_id ASC
                """,
                (session_id.strip(),),
            )
        return ScenarioChatSessionDetailDto(
            session_id=str(s_row["session_id"]),
            title_ru=str(s_row["title_ru"]),
            device_id=str(s_row["device_id"]),
            active_scenario_id=str(s_row["active_scenario_id"]),
            created_at_ms=int(s_row["created_at_ms"]),
            updated_at_ms=int(s_row["updated_at_ms"]),
            messages=[self._row_to_msg(r) for r in m_rows],
        )

    def list_sessions(self, *, limit: int = 30) -> list[ScenarioChatSessionSummaryDto]:
        with self._lock:
            rows = self._db.fetchall(
                """
                SELECT s.*,
                       (SELECT COUNT(*) FROM scenario_chat_messages m
                        WHERE m.session_id = s.session_id) AS msg_cnt
                FROM scenario_chat_sessions s
                ORDER BY s.updated_at_ms DESC
                LIMIT %s
                """,
                (max(1, limit),),
            )
        return [
            ScenarioChatSessionSummaryDto(
                session_id=str(r["session_id"]),
                title_ru=str(r["title_ru"]),
                device_id=str(r["device_id"]),
                active_scenario_id=str(r["active_scenario_id"]),
                message_count=int(r["msg_cnt"] or 0),
                created_at_ms=int(r["created_at_ms"]),
                updated_at_ms=int(r["updated_at_ms"]),
            )
            for r in rows
        ]

    def delete_session(self, session_id: str) -> bool:
        sid = session_id.strip()
        with self._lock:
            self._db.execute(
                "DELETE FROM scenario_chat_messages WHERE session_id = %s",
                (sid,),
            )
            deleted = self._db.execute(
                "DELETE FROM scenario_chat_sessions WHERE session_id = %s",
                (sid,),
            )
        return deleted > 0

    @staticmethod
    def _row_to_msg(row: Mapping[str, Any]) -> ScenarioChatMessageDto:
        try:
            raw_chg = json.loads(str(row["changes_json"] or "[]"))
            changes = [str(x) for x in raw_chg] if isinstance(raw_chg, list) else []
        except Exception:
            changes = []
        try:
            raw_blks = json.loads(str(row["blocks_json"] or "[]"))
            blks = (
                [PipelineBlock.model_validate(b) for b in raw_blks if isinstance(b, dict)]
                if isinstance(raw_blks, list)
                else []
            )
        except Exception:
            blks = []
        role_lit: Literal["user", "assistant"] = (
            "assistant" if str(row["role"]) == "assistant" else "user"
        )
        raw_m = str(row["mode"])
        mode_lit: ScenarioArchitectMode = (
            "refine" if raw_m == "refine" else ("recreate" if raw_m == "recreate" else "create")
        )
        return ScenarioChatMessageDto(
            message_id=str(row["message_id"]),
            role=role_lit,
            mode=mode_lit,
            content_ru=str(row["content_ru"]),
            changes_ru=changes,
            blocks=blks,
            scenario_name=str(row["scenario_name"] or ""),
            used_ai=bool(int(row["used_ai"] or 0)),
            ai_model=str(row["ai_model"] or ""),
            latency_ms=int(row["latency_ms"]) if row["latency_ms"] is not None else None,
            created_at_ms=int(row["created_at_ms"]),
        )


class ChatScenarioArchitect:
    """Multi-turn conversational scenario builder, interface explorer & on-the-fly recreator."""

    def __init__(
        self,
        *,
        registry: ServiceRegistry,
        knowledge_base: PhoneFarmKnowledgeBase,
        chat_store: ScenarioChatStore,
        module_controller: RuntimeModuleController,
        generator: AiScenarioGenerator,
        entity_vault: EntityVaultDB | None = None,
        client: AiStructuredClient | None = None,
        interface_explorer: InterfaceExplorer | None = None,
        device_registry: DeviceRegistry | None = None,
        service_doc_vault: ServiceDocVault | None = None,
        procedural_memory: ServiceProceduralMemory | None = None,
        linear_compiler: LinearBlockScenarioCompiler | None = None,
    ) -> None:
        self._registry = registry
        self._kb = knowledge_base
        self._store = chat_store
        self._modules = module_controller
        self._generator = generator
        self._entity_vault = entity_vault
        self._client = client
        self._interface_explorer = interface_explorer
        self._device_registry = device_registry
        self._service_doc_vault = service_doc_vault
        self._procedural_memory = procedural_memory
        self._linear_compiler = linear_compiler

    @classmethod
    def from_settings(
        cls,
        *,
        settings: CoreSettings,
        registry: ServiceRegistry,
        knowledge_base: PhoneFarmKnowledgeBase,
        chat_store: ScenarioChatStore,
        module_controller: RuntimeModuleController,
        generator: AiScenarioGenerator,
        entity_vault: EntityVaultDB | None = None,
        client: AiStructuredClient | None = None,
        interface_explorer: InterfaceExplorer | None = None,
        device_registry: DeviceRegistry | None = None,
        service_doc_vault: ServiceDocVault | None = None,
        procedural_memory: ServiceProceduralMemory | None = None,
        linear_compiler: LinearBlockScenarioCompiler | None = None,
    ) -> ChatScenarioArchitect:
        active_client: AiStructuredClient | None = client
        if active_client is None and module_controller.ai_configured:
            active_client = HttpAiGatewayClient.from_settings(settings)
        return cls(
            registry=registry,
            knowledge_base=knowledge_base,
            chat_store=chat_store,
            module_controller=module_controller,
            generator=generator,
            entity_vault=entity_vault,
            client=active_client,
            interface_explorer=interface_explorer,
            device_registry=device_registry,
            service_doc_vault=service_doc_vault,
            procedural_memory=procedural_memory,
            linear_compiler=linear_compiler,
        )

    def _resolve_effective_mode(
        self,
        requested: ChatRequestedMode,
        prompt: str,
        existing_messages: list[ScenarioChatMessageDto],
        current_blocks: list[PipelineBlock],
    ) -> ScenarioArchitectMode:
        if requested in ("create", "refine", "recreate"):
            return requested
        low = prompt.lower()
        if any(w in low for w in ("пересоздай", "с нуля", "заново", "новый сценарий")):
            return "recreate"
        has_prior_assistant = any(m.role == "assistant" and m.blocks for m in existing_messages)
        if has_prior_assistant or (
            current_blocks
            and any(
                w in low
                for w in ("измени", "поменяй", "добавь", "убери", "выключи", "включи", "вместо")
            )
        ):
            return "refine"
        return "create"

    def _build_exploration_preview_blocks(
        self,
        *,
        service_key: str,
        service_kind: str,
        entry_point: str,
        revealed_drawer: bool,
    ) -> list[PipelineBlock]:
        blocks: list[PipelineBlock] = []
        if service_kind == "android_app":
            blocks.append(
                PipelineBlock(
                    block_id="b1_open_app",
                    kind="atomic_step",
                    atomic_action="launch_app",
                    title=f"📱 Открыть приложение {entry_point}",
                    params={"package": entry_point, "screen_hint": ""},
                )
            )
        else:
            blocks.append(
                PipelineBlock(
                    block_id="b1_open_site",
                    kind="atomic_step",
                    atomic_action="launch_app",
                    title=f"🌐 Открыть {service_key}",
                    params={"package": "com.android.chrome", "screen_hint": entry_point},
                )
            )
        if revealed_drawer:
            blocks.append(
                PipelineBlock(
                    block_id="b2_open_burger_menu",
                    kind="atomic_step",
                    atomic_action="human_tap",
                    title="☰ Открыть мобильное меню навигации",
                    params={"target_text": "☰"},
                )
            )
        return blocks

    async def process_turn(self, req: ScenarioChatRequest) -> ScenarioChatTurnResult:
        dev_id = (req.device_id or "").strip() or "*"
        clean_prompt = req.prompt.strip()
        preset = self._generator._find_preset(req.preset_id)
        preset_label = preset.title_ru if preset is not None else (req.preset_id or "шаблон")
        session_id = self._store.ensure_session(
            session_id=req.session_id,
            title_ru=(
                clean_prompt[:80]
                or (preset.title_ru[:80] if preset is not None else "Диалог со сценарием")
            ),
            device_id=dev_id,
        )
        session_detail = self._store.get_session(session_id)
        prior_messages = session_detail.messages if session_detail is not None else []

        active_blocks = list(req.current_blocks)
        if not active_blocks and prior_messages:
            for msg in reversed(prior_messages):
                if msg.role == "assistant" and msg.blocks:
                    active_blocks = [b.model_copy(deep=True) for b in msg.blocks]
                    break

        explore_target = _detect_explore_interface_target(clean_prompt)
        eff_mode: ScenarioArchitectMode = (
            "create"
            if explore_target is not None
            else self._resolve_effective_mode(
                req.mode,
                clean_prompt,
                prior_messages,
                active_blocks,
            )
        )
        self._store.append_message(
            session_id=session_id,
            role="user",
            mode=eff_mode,
            content_ru=clean_prompt or f"[Пресет: {preset_label}]",
        )

        # Handle «Изучи интерфейс ...» directly through InterfaceExplorer -> ServiceDocVault
        if explore_target is not None and self._interface_explorer is not None:
            driver = None
            if self._device_registry is not None:
                if dev_id != "*":
                    driver = self._device_registry.get(dev_id)
                if driver is None:
                    devs = self._device_registry.list_devices()
                    if devs:
                        driver = self._device_registry.get(devs[0].device_id)
            exp_res = await self._interface_explorer.explore(
                target=explore_target,
                driver=driver,
                task_hint_ru=clean_prompt,
            )
            doc = exp_res.doc
            preview_blocks = self._build_exploration_preview_blocks(
                service_key=doc.service_key,
                service_kind=doc.service_kind,
                entry_point=doc.entry_point,
                revealed_drawer=exp_res.revealed_hidden_navigation,
            )
            cap_list = [f"«{c.title_ru}» ({c.intent})" for c in doc.capabilities]
            changes_exp = [
                f"Сохранена документация сервиса `{doc.service_key}` (версия {doc.doc_version})",
                f"Паттерн навигации: `{doc.navigation_pattern}`, экранов: {len(doc.screens)}",
            ]
            if cap_list:
                changes_exp.append("Изученные маршруты: " + ", ".join(cap_list[:6]))
            scen_name = f"Изученный интерфейс: {doc.display_name}"
            compiled_exp = compile_block_pipeline(
                BlockCompileRequest(
                    id=f"explored_{int(time.time())}_{uuid.uuid4().hex[:4]}",
                    name=scen_name,
                    description=doc.overview_ru or exp_res.summary_ru,
                    blocks=preview_blocks,
                    save_to_catalog=req.save_to_catalog,
                ),
                registry=self._registry,
                entity_vault=self._entity_vault,
            )
            self._store.append_message(
                session_id=session_id,
                role="assistant",
                mode="create",
                content_ru=exp_res.summary_ru,
                changes_ru=changes_exp,
                blocks=preview_blocks,
                scenario_name=scen_name,
                active_scenario_id=compiled_exp.scenario.id,
                used_ai=exp_res.used_ai,
                ai_model=exp_res.ai_model,
                latency_ms=exp_res.latency_ms,
            )
            updated_exp_sess = self._store.get_session(session_id)
            return ScenarioChatTurnResult(
                session_id=session_id,
                mode_used="create",
                used_ai=exp_res.used_ai,
                ai_model=exp_res.ai_model,
                reply_ru=exp_res.summary_ru,
                changes_ru=changes_exp,
                latency_ms=exp_res.latency_ms,
                compiled=compiled_exp,
                messages=updated_exp_sess.messages if updated_exp_sess is not None else [],
            )

        # Recall studied service into ready-made LINEAR ordinary-block scenario when applicable
        if (
            eff_mode in ("create", "recreate")
            and clean_prompt
            and self._linear_compiler is not None
        ):
            low_p = clean_prompt.lower()
            wants_linear_or_studied = any(
                phrase in low_p
                for phrase in (
                    "линейный сценарий",
                    "обычными блоками",
                    "по изученному",
                    "из постоянной памяти",
                    "запомни в постоянную память",
                    "нужно помнить как это делать",
                )
            )
            target_cand = ""
            pkg_m = _CHAT_APP_PKG_RE.search(clean_prompt)
            url_m = _CHAT_URL_RE.search(clean_prompt)
            if pkg_m is not None:
                target_cand = f"app:{pkg_m.group(1).lower()}"
            elif url_m is not None:
                target_cand = url_m.group(0).rstrip(".,;)")

            has_studied_memory = False
            if target_cand:
                if self._procedural_memory is not None and (
                    self._procedural_memory.recall_procedure(target_cand, clean_prompt) is not None
                ):
                    has_studied_memory = True
                elif wants_linear_or_studied and self._service_doc_vault is not None:
                    doc_cand = self._service_doc_vault.get_service_doc(target_cand)
                    if doc_cand is not None and doc_cand.trust_status in ("explored", "verified"):
                        has_studied_memory = True

            if target_cand and has_studied_memory:
                built_lin = self._linear_compiler.compile_for_service(
                    target=target_cand,
                    goal_ru=clean_prompt,
                )
                changes_lin = [
                    (
                        f"Собран линейный сценарий из {len(built_lin.blocks)} "
                        f"обычных блоков для `{built_lin.service_key}`"
                    ),
                    f"Источник памяти: `{built_lin.source}`, задача: `{built_lin.intent}`",
                ]
                self._store.append_message(
                    session_id=session_id,
                    role="assistant",
                    mode=eff_mode,
                    content_ru=built_lin.summary_ru,
                    changes_ru=changes_lin,
                    blocks=built_lin.blocks,
                    scenario_name=built_lin.compiled.scenario.name,
                    active_scenario_id=built_lin.compiled.scenario.id,
                    used_ai=False,
                    ai_model=self._modules.snapshot().ai_model,
                )
                upd_lin = self._store.get_session(session_id)
                return ScenarioChatTurnResult(
                    session_id=session_id,
                    mode_used=eff_mode,
                    used_ai=False,
                    ai_model=self._modules.snapshot().ai_model,
                    reply_ru=built_lin.summary_ru,
                    changes_ru=changes_lin,
                    compiled=built_lin.compiled,
                    messages=upd_lin.messages if upd_lin is not None else [],
                )

        dialogue_pairs = [{"role": m.role, "text": m.content_ru[:260]} for m in prior_messages[-6:]]
        model_label = self._modules.snapshot().ai_model
        can_call_ai = (
            bool(clean_prompt)
            and self._client is not None
            and self._modules.ai_configured
            and not self._modules.circuit_open
            and (self._modules.ai_branching_enabled or self._modules.ai_healing_enabled)
        )

        used_ai = False
        latency_ms: int | None = None
        scen_name = ""
        scen_desc = ""
        reply_ru = ""
        changes_ru: list[str] = []
        final_blocks: list[PipelineBlock] = []

        if preset is not None and not clean_prompt:
            final_blocks = [b.model_copy(deep=True) for b in preset.blocks]
            scen_name = preset.title_ru
            scen_desc = preset.description_ru
            reply_ru = f"Загружен пресет «{preset.title_ru}» ({len(final_blocks)} модулей)."
            changes_ru = [f"Вставлен пресет «{preset.title_ru}»"]

        if not final_blocks and can_call_ai:
            sys_prompt, usr_prompt = self._kb.build_scenario_architect_prompts(
                user_prompt=clean_prompt,
                mode=eff_mode,
                current_blocks=active_blocks if eff_mode == "refine" else None,
                chat_history=dialogue_pairs,
                device_id=dev_id,
            )
            t0 = time.monotonic()
            assert self._client is not None
            try:
                raw_resp = await self._client.complete_json(
                    system_prompt=sys_prompt,
                    user_prompt=usr_prompt,
                )
                latency_ms = int((time.monotonic() - t0) * 1000)
                raw_blocks = raw_resp.get("blocks")
                sanitized = (
                    self._generator._sanitize_blocks(raw_blocks)
                    if isinstance(raw_blocks, list)
                    else []
                )
                if sanitized:
                    self._modules.record_ai_success(
                        latency_ms,
                        operation="ai_chat",
                        usage=getattr(self._client, "last_call_usage", None),
                        rate_limits=getattr(self._client, "last_rate_limits", None),
                    )
                    used_ai = True
                    final_blocks = sanitized
                    scen_name = (
                        str(raw_resp.get("name", "")).strip() or "Сценарий AI Чат-архитектора"
                    )
                    scen_desc = str(raw_resp.get("description", "")).strip() or clean_prompt
                    reply_ru = (
                        str(raw_resp.get("summary_ru", "")).strip()
                        or f"Собрано {len(sanitized)} модулей по вашему запросу."
                    )
                    raw_ch = raw_resp.get("changes_ru")
                    if isinstance(raw_ch, list):
                        changes_ru = [str(x).strip() for x in raw_ch if str(x).strip()]
            except AiGatewayError as exc:
                self._modules.record_ai_failure(
                    exc.error_kind,
                    str(exc),
                    operation="ai_chat",
                    rate_limits=getattr(self._client, "last_rate_limits", None),
                )

        if not final_blocks:
            scen_name, reply_ru, final_blocks, changes_ru = (
                self._kb.synthesize_blocks_from_knowledge(
                    user_prompt=clean_prompt,
                    mode=eff_mode,
                    current_blocks=active_blocks if eff_mode == "refine" else None,
                )
            )
            scen_desc = clean_prompt or scen_name

        scen_id = (
            session_detail.active_scenario_id
            if (
                eff_mode == "refine"
                and session_detail is not None
                and session_detail.active_scenario_id
            )
            else f"chat_flow_{int(time.time())}_{uuid.uuid4().hex[:4]}"
        )
        compiled = compile_block_pipeline(
            BlockCompileRequest(
                id=scen_id,
                name=scen_name,
                description=scen_desc,
                blocks=final_blocks,
                save_to_catalog=req.save_to_catalog,
            ),
            registry=self._registry,
            entity_vault=self._entity_vault,
        )

        self._store.append_message(
            session_id=session_id,
            role="assistant",
            mode=eff_mode,
            content_ru=reply_ru,
            changes_ru=changes_ru,
            blocks=final_blocks,
            scenario_name=scen_name,
            active_scenario_id=compiled.scenario.id,
            used_ai=used_ai,
            ai_model=model_label,
            latency_ms=latency_ms,
        )
        updated_session = self._store.get_session(session_id)
        all_msgs = updated_session.messages if updated_session is not None else []
        return ScenarioChatTurnResult(
            session_id=session_id,
            mode_used=eff_mode,
            used_ai=used_ai,
            ai_model=model_label,
            reply_ru=reply_ru,
            changes_ru=changes_ru,
            latency_ms=latency_ms,
            compiled=compiled,
            messages=all_msgs,
        )
