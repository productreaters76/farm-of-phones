"""PostgreSQL Permanent Procedural Action Memory (`ServiceProceduralMemory`, `Track 23`).

Implements «Нужно помнить как это делать в постоянную память»: stores reproducible, secret-scrubbed
action recipes (`AtomicActionPreset[]` + ready-made linear `PipelineBlock[]`) per `service_key`
(`nordelvpn.com` or `app:org.fossify.notes`), enforcing `operator_verified > ai_autonomous >
interface_exploration` priority and instant recall.
"""

from __future__ import annotations

import json
import re
import threading
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from phonefarm.db.sql_adapter import DatabaseBackendKind, SqlAdapter, build_sql_adapter
from phonefarm.domain.action_presets import AtomicActionPreset
from phonefarm.domain.service_blocks import PipelineBlock
from phonefarm.domain.service_docs import ServiceKind, normalize_service_key

ProceduralMemorySource = Literal[
    "operator_verified",
    "ai_autonomous",
    "interface_exploration",
]
ProceduralMemoryStatus = Literal["active", "invalidated_drift"]

_SOURCE_PRIORITY: dict[ProceduralMemorySource, int] = {
    "interface_exploration": 1,
    "ai_autonomous": 2,
    "operator_verified": 3,
}

_SECRET_FIELD_MARKERS: tuple[str, ...] = (
    "pass",
    "pwd",
    "secret",
    "token",
    "парол",
)
_LOGIN_FIELD_MARKERS: tuple[str, ...] = (
    "email",
    "login",
    "user",
    "mail",
    "почт",
    "логин",
)
_WORD_RE = re.compile(r"[a-zA-Zа-яА-ЯёЁ0-9]{3,}")


def normalize_action_intent(raw_query_or_intent: str) -> str:
    """Map free-form Russian/English task text or intent code to a canonical `action_intent`."""
    cleaned = (raw_query_or_intent or "").strip().lower()
    if not cleaned:
        return "navigate_sections"

    exact_intents = {
        "login",
        "register",
        "logout",
        "create_item",
        "search",
        "open_profile",
        "edit_profile",
        "post_comment",
        "toggle_reaction",
        "read_content",
        "watch_stream",
        "navigate_sections",
    }
    if cleaned in exact_intents:
        return cleaned

    if any(
        w in cleaned
        for w in (
            "зарегистр",
            "регистрац",
            "создать аккаунт",
            "новый аккаунт",
            "create account",
            "sign up",
            "register",
        )
    ):
        return "register"
    if any(
        w in cleaned
        for w in ("войд", "войти", "вход", "авториз", "залогин", "sign in", "log in", "login")
    ):
        return "login"
    if any(w in cleaned for w in ("выйти", "выход", "разлогин", "sign out", "log out", "logout")):
        return "logout"
    if any(
        w in cleaned
        for w in ("заметк", "запись", "создай", "создать", "добавь", "new note", "create_note")
    ):
        return "create_item"
    if any(w in cleaned for w in ("найди", "найти", "поиск", "ищи", "search")):
        return "search"
    if any(w in cleaned for w in ("коммент", "отзыв", "comment")):
        return "post_comment"
    if any(w in cleaned for w in ("лайк", "реакц", "like", "heart")):
        return "toggle_reaction"
    if any(w in cleaned for w in ("профил", "анкет", "кабинет", "profile", "account")):
        return "open_profile"
    if any(w in cleaned for w in ("рилс", "шортс", "лент", "reels", "shorts", "stream")):
        return "watch_stream"
    if any(w in cleaned for w in ("стать", "прочита", "читат", "article", "read")):
        return "read_content"

    slug = re.sub(r"[^a-zA-Zа-яА-Я0-9]+", "_", cleaned).strip("_")
    return slug[:48] or "custom_action"


def _is_password_preset(preset: AtomicActionPreset) -> bool:
    hay = " ".join(
        [
            preset.preset_id,
            preset.intent,
            preset.title_ru,
            str(preset.params.get("resource_id") or ""),
            str(preset.params.get("target_text") or ""),
            str(preset.params.get("credential_role") or ""),
        ]
    ).lower()
    return any(m in hay for m in _SECRET_FIELD_MARKERS)


def _is_login_preset(preset: AtomicActionPreset, *, overall_intent: str) -> bool:
    if overall_intent not in ("login", "register"):
        return False
    hay = " ".join(
        [
            preset.preset_id,
            preset.intent,
            preset.title_ru,
            str(preset.params.get("resource_id") or ""),
            str(preset.params.get("target_text") or ""),
            str(preset.params.get("credential_role") or ""),
        ]
    ).lower()
    return any(m in hay for m in _LOGIN_FIELD_MARKERS)


def scrub_presets_for_memory(
    presets: list[AtomicActionPreset],
    *,
    action_intent: str,
) -> list[AtomicActionPreset]:
    """Scrub plaintext passwords/secrets from presets before persisting to PostgreSQL."""
    cleaned_list: list[AtomicActionPreset] = []
    for preset in presets:
        p_copy = dict(preset.params)
        for k in list(p_copy.keys()):
            low_k = str(k).lower()
            if any(m in low_k for m in ("password", "secret", "token", "pwd")):
                p_copy[k] = "{{account_password}}"

        if preset.kind == "focus_and_type":
            if _is_password_preset(preset):
                p_copy["text"] = "{{account_password}}"
                p_copy["credential_role"] = "password"
            elif _is_login_preset(preset, overall_intent=action_intent):
                p_copy["text"] = "{{account_login}}"
                p_copy["credential_role"] = "login"

        cleaned_list.append(preset.model_copy(update={"params": p_copy}, deep=True))
    return cleaned_list


def scrub_linear_blocks_for_memory(
    blocks: list[PipelineBlock],
    *,
    action_intent: str,
) -> list[PipelineBlock]:
    """Ensure linear `PipelineBlock[]` contain zero plaintext passwords/secrets."""
    cleaned: list[PipelineBlock] = []
    for blk in blocks:
        p_copy = dict(blk.params)
        hay = " ".join(
            [
                blk.block_id,
                blk.title,
                p_copy.get("resource_id", ""),
                p_copy.get("target_text", ""),
                p_copy.get("credential_role", ""),
            ]
        ).lower()
        for k in list(p_copy.keys()):
            if any(m in k.lower() for m in ("password", "secret", "token", "pwd")):
                p_copy[k] = "" if blk.kind == "service_action" else "{{account_password}}"
        if blk.kind == "atomic_step" and blk.atomic_action == "human_type":
            if any(m in hay for m in _SECRET_FIELD_MARKERS):
                p_copy["text"] = "{{account_password}}"
                p_copy["credential_role"] = "password"
            elif action_intent in ("login", "register") and any(
                m in hay for m in _LOGIN_FIELD_MARKERS
            ):
                p_copy["text"] = "{{account_login}}"
                p_copy["credential_role"] = "login"
        cleaned.append(blk.model_copy(update={"params": p_copy}, deep=True))
    return cleaned


def presets_to_linear_ordinary_blocks(
    *,
    service_key: str,
    service_kind: ServiceKind,
    entry_point: str,
    action_intent: str,
    presets: list[AtomicActionPreset],
    postcheck_markers: list[str] | None = None,
) -> list[PipelineBlock]:
    """Compile `AtomicActionPreset[]` into a pure linear chain of ordinary Make Studio blocks."""
    dom = "" if service_kind == "android_app" else service_key
    blocks: list[PipelineBlock] = []

    if service_kind == "android_app":
        pkg = entry_point.strip() or service_key.removeprefix("app:")
        blocks.append(
            PipelineBlock(
                block_id="b1_launch_app",
                kind="atomic_step",
                atomic_action="launch_app",
                title=f"📱 Открыть приложение {pkg}",
                params={"package": pkg, "screen_hint": ""},
            )
        )
    else:
        url = entry_point.strip() or f"https://{service_key}/"
        blocks.append(
            PipelineBlock(
                block_id="b1_open_url",
                kind="atomic_step",
                atomic_action="launch_app",
                title=f"🌐 Открыть {service_key}",
                params={
                    "package": "com.android.chrome",
                    "screen_hint": url,
                    "service_domain": dom,
                },
            )
        )

    for idx, preset in enumerate(presets, start=2):
        raw_p = preset.params
        sel_params: dict[str, str] = {}
        if dom:
            sel_params["service_domain"] = dom
        if str(raw_p.get("resource_id") or "").strip():
            sel_params["resource_id"] = str(raw_p["resource_id"]).strip()
        if str(raw_p.get("target_text") or "").strip():
            sel_params["target_text"] = str(raw_p["target_text"]).strip()
        elif isinstance(raw_p.get("selector"), dict):
            sel_d = raw_p["selector"]
            if sel_d.get("resource_id"):
                sel_params["resource_id"] = str(sel_d["resource_id"])
            if sel_d.get("text") or sel_d.get("text_contains") or sel_d.get("content_desc"):
                sel_params["target_text"] = str(
                    sel_d.get("text") or sel_d.get("text_contains") or sel_d.get("content_desc")
                )

        if preset.kind == "operator_gate":
            blocks.append(
                PipelineBlock(
                    block_id=f"b{idx}_{preset.preset_id}",
                    kind="operator_pause",
                    title=f"👤 {preset.title_ru}",
                    params={
                        "message": str(raw_p.get("message") or preset.title_ru),
                    },
                )
            )
        elif preset.kind == "open_navigation_drawer":
            sel_params.setdefault("target_text", "☰")
            blocks.append(
                PipelineBlock(
                    block_id=f"b{idx}_{preset.preset_id}",
                    kind="atomic_step",
                    atomic_action="human_tap",
                    title=f"☰ {preset.title_ru}",
                    params=sel_params,
                )
            )
        elif preset.kind == "focus_and_type":
            typed = str(raw_p.get("text") or "")
            cred_role = str(raw_p.get("credential_role") or "")
            if _is_password_preset(preset) or cred_role == "password":
                typed = "{{account_password}}"
                cred_role = "password"
            elif _is_login_preset(preset, overall_intent=action_intent) or cred_role == "login":
                typed = "{{account_login}}"
                cred_role = "login"
            type_params = {**sel_params, "text": typed or "PhoneFarm"}
            if cred_role:
                type_params["credential_role"] = cred_role
            blocks.append(
                PipelineBlock(
                    block_id=f"b{idx}_{preset.preset_id}",
                    kind="atomic_step",
                    atomic_action="human_type",
                    title=f"⌨️ {preset.title_ru}",
                    params=type_params,
                )
            )
        elif preset.kind == "scroll_and_scan":
            blocks.append(
                PipelineBlock(
                    block_id=f"b{idx}_{preset.preset_id}",
                    kind="atomic_step",
                    atomic_action="scroll_to_element",
                    title=f"📜 {preset.title_ru}",
                    params=sel_params,
                )
            )
        elif preset.kind in ("inspect_snapshot", "wait_page_ready"):
            if sel_params.get("resource_id") or sel_params.get("target_text"):
                blocks.append(
                    PipelineBlock(
                        block_id=f"b{idx}_{preset.preset_id}",
                        kind="atomic_step",
                        atomic_action="assert_element",
                        title=f"✅ {preset.title_ru}",
                        params={**sel_params, "optional": "true"},
                    )
                )
        else:
            sel_params.setdefault("target_text", preset.title_ru)
            blocks.append(
                PipelineBlock(
                    block_id=f"b{idx}_{preset.preset_id}",
                    kind="atomic_step",
                    atomic_action="human_tap",
                    title=f"👆 {preset.title_ru}",
                    params=sel_params,
                )
            )

    if postcheck_markers:
        marker = postcheck_markers[0].strip()
        if marker:
            assert_params: dict[str, str] = {"target_text": marker, "optional": "true"}
            if dom:
                assert_params["service_domain"] = dom
            blocks.append(
                PipelineBlock(
                    block_id=f"b{len(blocks) + 1}_verify_outcome",
                    kind="atomic_step",
                    atomic_action="assert_element",
                    title=f"✅ Проверка результата: {marker}",
                    params=assert_params,
                )
            )

    return scrub_linear_blocks_for_memory(blocks, action_intent=action_intent)


class ProceduralMemoryRecord(BaseModel):
    """Persistent action recipe stored in PostgreSQL `service_procedural_memory`."""

    model_config = ConfigDict(extra="forbid")

    memory_id: str
    service_key: str
    service_kind: ServiceKind
    action_intent: str
    title_ru: str
    trigger_queries: list[str] = Field(default_factory=list)
    presets: list[AtomicActionPreset] = Field(default_factory=list)
    linear_blocks: list[PipelineBlock] = Field(default_factory=list)
    entry_screen_role: str = "landing"
    expected_outcome_ru: str = ""
    postcheck_markers: list[str] = Field(default_factory=list)
    source: ProceduralMemorySource = "ai_autonomous"
    status: ProceduralMemoryStatus = "active"
    success_count: int = 1
    failure_count: int = 0
    last_verified_at_ms: int
    updated_at_ms: int


class ServiceProceduralMemory:
    """PostgreSQL 17 store of verified service action procedures & ready-made linear blocks."""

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
            CREATE TABLE IF NOT EXISTS service_procedural_memory (
                memory_id TEXT PRIMARY KEY,
                service_key TEXT NOT NULL,
                service_kind TEXT NOT NULL,
                action_intent TEXT NOT NULL,
                title_ru TEXT NOT NULL,
                trigger_queries_json TEXT NOT NULL DEFAULT '[]',
                presets_json TEXT NOT NULL DEFAULT '[]',
                linear_blocks_json TEXT NOT NULL DEFAULT '[]',
                entry_screen_role TEXT NOT NULL DEFAULT 'landing',
                expected_outcome_ru TEXT NOT NULL DEFAULT '',
                postcheck_markers_json TEXT NOT NULL DEFAULT '[]',
                source TEXT NOT NULL DEFAULT 'ai_autonomous',
                status TEXT NOT NULL DEFAULT 'active',
                success_count INTEGER NOT NULL DEFAULT 1,
                failure_count INTEGER NOT NULL DEFAULT 0,
                last_verified_at_ms BIGINT NOT NULL,
                updated_at_ms BIGINT NOT NULL
            )
            """
        )
        self._db.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_proc_mem_service_status
            ON service_procedural_memory (service_key, status)
            """
        )

    def _row_to_record(self, row: Mapping[str, Any]) -> ProceduralMemoryRecord:
        try:
            raw_q = json.loads(str(row["trigger_queries_json"] or "[]"))
            queries = [str(q) for q in raw_q if str(q).strip()]
        except Exception:
            queries = []
        try:
            raw_p = json.loads(str(row["presets_json"] or "[]"))
            presets = [AtomicActionPreset.model_validate(p) for p in raw_p if isinstance(p, dict)]
        except Exception:
            presets = []
        try:
            raw_b = json.loads(str(row["linear_blocks_json"] or "[]"))
            blocks = [PipelineBlock.model_validate(b) for b in raw_b if isinstance(b, dict)]
        except Exception:
            blocks = []
        try:
            raw_m = json.loads(str(row["postcheck_markers_json"] or "[]"))
            markers = [str(m) for m in raw_m if str(m).strip()]
        except Exception:
            markers = []

        kind_val: ServiceKind = (
            "android_app" if str(row["service_kind"]) == "android_app" else "website"
        )
        raw_src = str(row["source"] or "ai_autonomous")
        src_val: ProceduralMemorySource = (
            raw_src  # type: ignore[assignment]
            if raw_src in ("operator_verified", "ai_autonomous", "interface_exploration")
            else "ai_autonomous"
        )
        raw_st = str(row["status"] or "active")
        st_val: ProceduralMemoryStatus = (
            "invalidated_drift" if raw_st == "invalidated_drift" else "active"
        )
        return ProceduralMemoryRecord(
            memory_id=str(row["memory_id"]),
            service_key=str(row["service_key"]),
            service_kind=kind_val,
            action_intent=str(row["action_intent"]),
            title_ru=str(row["title_ru"]),
            trigger_queries=queries,
            presets=presets,
            linear_blocks=blocks,
            entry_screen_role=str(row["entry_screen_role"] or "landing"),
            expected_outcome_ru=str(row["expected_outcome_ru"] or ""),
            postcheck_markers=markers,
            source=src_val,
            status=st_val,
            success_count=int(row["success_count"] or 0),
            failure_count=int(row["failure_count"] or 0),
            last_verified_at_ms=int(row["last_verified_at_ms"] or 0),
            updated_at_ms=int(row["updated_at_ms"] or 0),
        )

    def get_procedure(self, target: str, action_intent: str) -> ProceduralMemoryRecord | None:
        service_key, _ = normalize_service_key(target)
        norm_intent = normalize_action_intent(action_intent)
        mem_id = f"{service_key}::{norm_intent}"
        with self._lock:
            row = self._db.fetchone(
                "SELECT * FROM service_procedural_memory WHERE memory_id = %s",
                (mem_id,),
            )
        return self._row_to_record(row) if row is not None else None

    def remember_procedure(
        self,
        *,
        target: str,
        action_intent: str,
        title_ru: str,
        presets: list[AtomicActionPreset] | None = None,
        linear_blocks: list[PipelineBlock] | None = None,
        trigger_queries: list[str] | None = None,
        entry_point: str = "",
        entry_screen_role: str = "landing",
        expected_outcome_ru: str = "",
        postcheck_markers: list[str] | None = None,
        source: ProceduralMemorySource = "ai_autonomous",
    ) -> ProceduralMemoryRecord:
        service_key, service_kind = normalize_service_key(target)
        norm_intent = normalize_action_intent(action_intent)
        mem_id = f"{service_key}::{norm_intent}"
        now_ms = int(time.time() * 1000)

        scrubbed_presets = scrub_presets_for_memory(
            list(presets or []),
            action_intent=norm_intent,
        )
        eff_entry = entry_point.strip() or (
            service_key.removeprefix("app:")
            if service_kind == "android_app"
            else f"https://{service_key}/"
        )
        if linear_blocks is not None and linear_blocks:
            scrubbed_blocks = scrub_linear_blocks_for_memory(
                list(linear_blocks),
                action_intent=norm_intent,
            )
        else:
            scrubbed_blocks = presets_to_linear_ordinary_blocks(
                service_key=service_key,
                service_kind=service_kind,
                entry_point=eff_entry,
                action_intent=norm_intent,
                presets=scrubbed_presets,
                postcheck_markers=postcheck_markers,
            )

        with self._lock:
            existing = self.get_procedure(service_key, norm_intent)
            if existing is not None and existing.status == "active":
                if _SOURCE_PRIORITY[source] < _SOURCE_PRIORITY[existing.source]:
                    # Never overwrite active higher-priority (`operator_verified`) memory!
                    return existing

            merged_queries: list[str] = list(existing.trigger_queries) if existing else []
            for q in trigger_queries or []:
                if q.strip() and q.strip() not in merged_queries:
                    merged_queries.append(q.strip())

            next_success = (
                (existing.success_count + 1) if existing and existing.status == "active" else 1
            )
            if existing is None:
                self._db.execute(
                    """
                    INSERT INTO service_procedural_memory (
                        memory_id, service_key, service_kind, action_intent, title_ru,
                        trigger_queries_json, presets_json, linear_blocks_json,
                        entry_screen_role, expected_outcome_ru, postcheck_markers_json,
                        source, status, success_count, failure_count,
                        last_verified_at_ms, updated_at_ms
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        'active', %s, 0, %s, %s
                    )
                    """,
                    (
                        mem_id,
                        service_key,
                        service_kind,
                        norm_intent,
                        title_ru.strip() or f"{norm_intent} ({service_key})",
                        json.dumps(merged_queries, ensure_ascii=False),
                        json.dumps([p.model_dump() for p in scrubbed_presets], ensure_ascii=False),
                        json.dumps([b.model_dump() for b in scrubbed_blocks], ensure_ascii=False),
                        entry_screen_role.strip() or "landing",
                        expected_outcome_ru.strip(),
                        json.dumps(list(postcheck_markers or []), ensure_ascii=False),
                        source,
                        next_success,
                        now_ms,
                        now_ms,
                    ),
                )
            else:
                self._db.execute(
                    """
                    UPDATE service_procedural_memory
                    SET title_ru = %s,
                        trigger_queries_json = %s,
                        presets_json = %s,
                        linear_blocks_json = %s,
                        entry_screen_role = %s,
                        expected_outcome_ru = %s,
                        postcheck_markers_json = %s,
                        source = %s,
                        status = 'active',
                        success_count = %s,
                        last_verified_at_ms = %s,
                        updated_at_ms = %s
                    WHERE memory_id = %s
                    """,
                    (
                        title_ru.strip() or existing.title_ru,
                        json.dumps(merged_queries, ensure_ascii=False),
                        json.dumps([p.model_dump() for p in scrubbed_presets], ensure_ascii=False),
                        json.dumps([b.model_dump() for b in scrubbed_blocks], ensure_ascii=False),
                        entry_screen_role.strip() or existing.entry_screen_role,
                        expected_outcome_ru.strip() or existing.expected_outcome_ru,
                        json.dumps(
                            list(postcheck_markers)
                            if postcheck_markers is not None
                            else existing.postcheck_markers,
                            ensure_ascii=False,
                        ),
                        source,
                        next_success,
                        now_ms,
                        now_ms,
                        mem_id,
                    ),
                )
            saved = self.get_procedure(service_key, norm_intent)
            assert saved is not None
            return saved

    def list_procedures(
        self,
        *,
        service_key: str | None = None,
        status: ProceduralMemoryStatus | None = None,
        query: str | None = None,
    ) -> list[ProceduralMemoryRecord]:
        clauses: list[str] = []
        params: list[Any] = []
        if service_key and service_key.strip():
            norm_key, _ = normalize_service_key(service_key)
            clauses.append("service_key = %s")
            params.append(norm_key)
        if status:
            clauses.append("status = %s")
            params.append(status)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._lock:
            rows = self._db.fetchall(
                f"SELECT * FROM service_procedural_memory {where_sql} ORDER BY updated_at_ms DESC",
                tuple(params),
            )
        records = [self._row_to_record(r) for r in rows]
        if query and query.strip():
            q_low = query.strip().lower()
            q_intent = normalize_action_intent(q_low)
            records = [
                r
                for r in records
                if r.action_intent == q_intent
                or q_low in r.title_ru.lower()
                or any(q_low in tq.lower() for tq in r.trigger_queries)
            ]
        return sorted(
            records,
            key=lambda r: (_SOURCE_PRIORITY[r.source], r.success_count, r.updated_at_ms),
            reverse=True,
        )

    def recall_procedure(
        self,
        target: str,
        query: str,
    ) -> ProceduralMemoryRecord | None:
        """Recall the highest-priority active procedure matching `(target, query)`."""
        service_key, _ = normalize_service_key(target)
        if service_key == "generic":
            return None
        active = self.list_procedures(service_key=service_key, status="active")
        if not active:
            return None

        target_intent = normalize_action_intent(query)
        q_tokens = {w.lower() for w in _WORD_RE.findall(query)}

        scored: list[tuple[int, int, int, ProceduralMemoryRecord]] = []
        for rec in active:
            intent_score = 100 if rec.action_intent == target_intent else 0
            hay_text = " ".join([rec.title_ru, rec.action_intent, *rec.trigger_queries]).lower()
            hay_tokens = {w.lower() for w in _WORD_RE.findall(hay_text)}
            overlap = len(q_tokens & hay_tokens) * 10
            total_match = intent_score + overlap
            if total_match > 0:
                scored.append(
                    (
                        total_match,
                        _SOURCE_PRIORITY[rec.source],
                        rec.success_count,
                        rec,
                    )
                )

        if not scored:
            return None
        scored.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
        return scored[0][3]

    def record_execution_success(self, target: str, action_intent: str) -> None:
        rec = self.get_procedure(target, action_intent)
        if rec is None or rec.status != "active":
            return
        now_ms = int(time.time() * 1000)
        with self._lock:
            self._db.execute(
                """
                UPDATE service_procedural_memory
                SET success_count = success_count + 1,
                    last_verified_at_ms = %s,
                    updated_at_ms = %s
                WHERE memory_id = %s
                """,
                (now_ms, now_ms, rec.memory_id),
            )

    def invalidate_service_procedures(
        self,
        target: str,
        *,
        action_intent: str | None = None,
    ) -> int:
        """Mark active procedural memory for `target` as `invalidated_drift` on layout drift."""
        service_key, _ = normalize_service_key(target)
        now_ms = int(time.time() * 1000)
        with self._lock:
            if action_intent:
                norm_intent = normalize_action_intent(action_intent)
                return self._db.execute(
                    """
                    UPDATE service_procedural_memory
                    SET status = 'invalidated_drift',
                        failure_count = failure_count + 1,
                        updated_at_ms = %s
                    WHERE service_key = %s AND action_intent = %s AND status = 'active'
                    """,
                    (now_ms, service_key, norm_intent),
                )
            return self._db.execute(
                """
                UPDATE service_procedural_memory
                SET status = 'invalidated_drift',
                    failure_count = failure_count + 1,
                    updated_at_ms = %s
                WHERE service_key = %s AND status = 'active'
                """,
                (now_ms, service_key),
            )

    def build_scoped_prompt_context(self, target_or_key: str) -> list[dict[str, Any]]:
        """Return ONLY active procedural recipes for ONE target service (zero secret leakage)."""
        items = self.list_procedures(service_key=target_or_key, status="active")[:8]
        return [
            {
                "action_intent": it.action_intent,
                "title_ru": it.title_ru,
                "source": it.source,
                "success_count": it.success_count,
                "linear_blocks": [b.model_dump() for b in it.linear_blocks],
            }
            for it in items
        ]
