"""PostgreSQL + Markdown Service & Software Documentation Vault (`ServiceDocVault`, `Track 22`).

Stores living structured documentation for both Websites (`nordelvpn.com`) and Android Apps
(`app:org.fossify.notes`) in PostgreSQL 17 (`service_documentation`) and exports human-readable
Markdown passports into `./artifacts/service_docs/`.

Also provides `build_scoped_prompt_context(service_key)` so LLM prompts load ONLY the single
target service's documentation slice rather than dumping hundreds of services into `system_prompt`.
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
from phonefarm.domain.entity_vault import normalize_service_domain

ServiceKind = Literal["website", "android_app"]
NavigationPatternKind = Literal[
    "burger_drawer",
    "bottom_tabs",
    "top_nav",
    "native_screens",
    "single_screen",
]
ServiceDocTrustStatus = Literal["new", "explored", "verified", "needs_revalidation"]

_ANDROID_REVERSE_DNS_PREFIXES: tuple[str, ...] = (
    "com.",
    "org.",
    "net.",
    "io.",
    "ru.",
    "me.",
    "dev.",
    "app.",
    "de.",
    "fr.",
    "uk.",
    "jp.",
    "cn.",
    "tv.",
    "cc.",
    "xyz.",
)
_ANDROID_PKG_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_]*(?:\.[a-zA-Z][a-zA-Z0-9_]*){2,}$")
_SAFE_SLUG_RE = re.compile(r"[^a-zA-Z0-9._-]+")


def normalize_service_key(target: str) -> tuple[str, ServiceKind]:
    """Normalize a URL, domain, or Android package name into `(service_key, service_kind)`."""
    cleaned = (target or "").strip()
    if not cleaned:
        return "generic", "website"

    low = cleaned.lower()
    if low.startswith("app:"):
        pkg = low[4:].strip().strip("/")
        return f"app:{pkg or 'unknown'}", "android_app"

    if "://" not in low and "/" not in low and _ANDROID_PKG_RE.match(cleaned):
        if low.startswith(_ANDROID_REVERSE_DNS_PREFIXES):
            return f"app:{low}", "android_app"

    domain = normalize_service_domain(cleaned)
    return (domain or "generic"), "website"


def service_key_to_markdown_filename(service_key: str) -> str:
    slug = service_key.replace(":", "__")
    slug = _SAFE_SLUG_RE.sub("_", slug).strip("_.") or "generic"
    return f"{slug}.md"


class ServiceScreenDocSpec(BaseModel):
    """Documented screen or overlay state within a website or Android app."""

    model_config = ConfigDict(extra="forbid")

    screen_role: str = "landing"
    title_ru: str
    url_or_activity: str = ""
    key_elements: list[str] = Field(default_factory=list)
    notes_ru: str = ""


class ServiceCapabilityDocSpec(BaseModel):
    """Documented task capability (e.g. `login`, `register`, `create_note`) and its UI route."""

    model_config = ConfigDict(extra="forbid")

    intent: str
    title_ru: str
    navigation_steps_ru: list[str] = Field(default_factory=list)
    target_selectors: list[dict[str, Any]] = Field(default_factory=list)


class ServiceDocSummaryDto(BaseModel):
    """Compact card returned by `GET /api/service-docs`."""

    model_config = ConfigDict(extra="forbid")

    service_key: str
    service_kind: ServiceKind
    display_name: str
    entry_point: str
    overview_ru: str
    navigation_pattern: NavigationPatternKind
    screens_count: int
    capabilities_count: int
    operator_notes_count: int
    trust_status: ServiceDocTrustStatus
    doc_version: int
    drift_count: int
    updated_at_ms: int


class ServiceDocRecord(BaseModel):
    """Full service documentation passport stored in PostgreSQL & exported to Markdown."""

    model_config = ConfigDict(extra="forbid")

    service_key: str
    service_kind: ServiceKind
    display_name: str
    entry_point: str = ""
    overview_ru: str = ""
    navigation_pattern: NavigationPatternKind = "single_screen"
    screens: list[ServiceScreenDocSpec] = Field(default_factory=list)
    capabilities: list[ServiceCapabilityDocSpec] = Field(default_factory=list)
    operator_notes_ru: list[str] = Field(default_factory=list)
    trust_status: ServiceDocTrustStatus = "new"
    doc_version: int = 1
    drift_count: int = 0
    markdown_ru: str = ""
    created_at_ms: int
    updated_at_ms: int

    def to_summary(self) -> ServiceDocSummaryDto:
        return ServiceDocSummaryDto(
            service_key=self.service_key,
            service_kind=self.service_kind,
            display_name=self.display_name,
            entry_point=self.entry_point,
            overview_ru=self.overview_ru,
            navigation_pattern=self.navigation_pattern,
            screens_count=len(self.screens),
            capabilities_count=len(self.capabilities),
            operator_notes_count=len(self.operator_notes_ru),
            trust_status=self.trust_status,
            doc_version=self.doc_version,
            drift_count=self.drift_count,
            updated_at_ms=self.updated_at_ms,
        )


def render_service_doc_markdown(doc: ServiceDocRecord) -> str:
    """Render a clean, portable Russian Markdown passport for `./artifacts/service_docs/`."""
    kind_label = "Веб-сайт" if doc.service_kind == "website" else "Android-приложение (APK)"
    lines: list[str] = [
        f"# Паспорт интерфейса: {doc.display_name} (`{doc.service_key}`)",
        "",
        f"- **Тип сервиса:** `{kind_label}` (`{doc.service_kind}`)",
        f"- **Точка входа:** `{doc.entry_point or doc.service_key}`",
        f"- **Паттерн навигации:** `{doc.navigation_pattern}`",
        (
            f"- **Статус доверия:** `{doc.trust_status}` "
            f"(версия `{doc.doc_version}`, смен интерфейса: `{doc.drift_count}`)"
        ),
        "",
        "## 1. Обзор интерфейса",
        doc.overview_ru or "Автоматически зарегистрированный сервис PhoneFarm.",
        "",
        "## 2. Изученные экраны и панели",
    ]
    if not doc.screens:
        lines.append("- _Экраны ожидают глубокого обхода «Изучи интерфейс»._")
    else:
        for idx, scr in enumerate(doc.screens, start=1):
            elems = ", ".join(f"`{e}`" for e in scr.key_elements[:12]) or "—"
            lines.append(
                f"{idx}. **{scr.title_ru}** (`{scr.screen_role}`, `{scr.url_or_activity or '—'}`)"
            )
            lines.append(f"   - Ключевые элементы: {elems}")
            if scr.notes_ru:
                lines.append(f"   - Примечание: {scr.notes_ru}")

    lines.extend(["", "## 3. Доступные действия и маршруты (соотнесение с задачами)"])
    if not doc.capabilities:
        lines.append("- _Маршруты задач ещё не зафиксированы._")
    else:
        for cap in doc.capabilities:
            route = (
                " → ".join(cap.navigation_steps_ru)
                if cap.navigation_steps_ru
                else "Прямое действие"
            )
            lines.append(f"- **`{cap.intent}`** — {cap.title_ru}: {route}")

    if doc.operator_notes_ru:
        lines.extend(["", "## 4. Проверенные уроки Оператора (`operator_verified`)"])
        for note in doc.operator_notes_ru:
            lines.append(f"- {note}")

    lines.append("")
    return "\n".join(lines)


class ServiceDocVault:
    """PostgreSQL-backed documentation store with automatic Markdown passport export."""

    def __init__(
        self,
        *,
        dsn: str | None = None,
        schema: str = "public",
        db_path: Path | None = None,
        docs_export_dir: Path | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._db: SqlAdapter = build_sql_adapter(dsn=dsn, schema=schema, db_path=db_path)
        self._docs_export_dir = docs_export_dir
        with self._lock:
            self._init_schema()

    @property
    def backend_kind(self) -> DatabaseBackendKind:
        return self._db.backend_kind

    @property
    def docs_export_dir(self) -> Path | None:
        return self._docs_export_dir

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _init_schema(self) -> None:
        self._db.execute(
            """
            CREATE TABLE IF NOT EXISTS service_documentation (
                service_key TEXT PRIMARY KEY,
                service_kind TEXT NOT NULL,
                display_name TEXT NOT NULL,
                entry_point TEXT NOT NULL DEFAULT '',
                overview_ru TEXT NOT NULL DEFAULT '',
                navigation_pattern TEXT NOT NULL DEFAULT 'single_screen',
                screens_json TEXT NOT NULL DEFAULT '[]',
                capabilities_json TEXT NOT NULL DEFAULT '[]',
                operator_notes_json TEXT NOT NULL DEFAULT '[]',
                trust_status TEXT NOT NULL DEFAULT 'new',
                doc_version INTEGER NOT NULL DEFAULT 1,
                drift_count INTEGER NOT NULL DEFAULT 0,
                created_at_ms BIGINT NOT NULL,
                updated_at_ms BIGINT NOT NULL
            )
            """
        )

    def _export_markdown_if_configured(self, doc: ServiceDocRecord) -> None:
        if self._docs_export_dir is None:
            return
        self._docs_export_dir.mkdir(parents=True, exist_ok=True)
        out_path = self._docs_export_dir / service_key_to_markdown_filename(doc.service_key)
        out_path.write_text(doc.markdown_ru, encoding="utf-8")

    def _row_to_record(self, row: Mapping[str, Any]) -> ServiceDocRecord:
        try:
            raw_screens = json.loads(str(row["screens_json"] or "[]"))
            screens = [
                ServiceScreenDocSpec.model_validate(s) for s in raw_screens if isinstance(s, dict)
            ]
        except Exception:
            screens = []

        try:
            raw_caps = json.loads(str(row["capabilities_json"] or "[]"))
            caps = [
                ServiceCapabilityDocSpec.model_validate(c) for c in raw_caps if isinstance(c, dict)
            ]
        except Exception:
            caps = []

        try:
            raw_notes = json.loads(str(row["operator_notes_json"] or "[]"))
            notes = [str(n) for n in raw_notes if str(n).strip()]
        except Exception:
            notes = []

        kind_val: ServiceKind = (
            "android_app" if str(row["service_kind"]) == "android_app" else "website"
        )
        raw_nav = str(row["navigation_pattern"] or "single_screen")
        nav_val: NavigationPatternKind = (
            raw_nav  # type: ignore[assignment]
            if raw_nav
            in ("burger_drawer", "bottom_tabs", "top_nav", "native_screens", "single_screen")
            else "single_screen"
        )
        raw_trust = str(row["trust_status"] or "new")
        trust_val: ServiceDocTrustStatus = (
            raw_trust  # type: ignore[assignment]
            if raw_trust in ("new", "explored", "verified", "needs_revalidation")
            else "new"
        )
        rec = ServiceDocRecord(
            service_key=str(row["service_key"]),
            service_kind=kind_val,
            display_name=str(row["display_name"]),
            entry_point=str(row["entry_point"] or ""),
            overview_ru=str(row["overview_ru"] or ""),
            navigation_pattern=nav_val,
            screens=screens,
            capabilities=caps,
            operator_notes_ru=notes,
            trust_status=trust_val,
            doc_version=int(row["doc_version"] or 1),
            drift_count=int(row["drift_count"] or 0),
            created_at_ms=int(row["created_at_ms"]),
            updated_at_ms=int(row["updated_at_ms"]),
        )
        return rec.model_copy(update={"markdown_ru": render_service_doc_markdown(rec)})

    def get_service_doc(self, target_or_key: str) -> ServiceDocRecord | None:
        service_key, _ = normalize_service_key(target_or_key)
        if service_key == "generic":
            return None
        with self._lock:
            row = self._db.fetchone(
                "SELECT * FROM service_documentation WHERE service_key = %s",
                (service_key,),
            )
        if row is None:
            return None
        return self._row_to_record(row)

    def list_service_docs(self) -> list[ServiceDocSummaryDto]:
        with self._lock:
            rows = self._db.fetchall(
                "SELECT * FROM service_documentation ORDER BY updated_at_ms DESC, service_key ASC"
            )
        return [self._row_to_record(r).to_summary() for r in rows]

    def ensure_service_registered(
        self,
        target: str,
        *,
        entry_point: str = "",
        display_name: str = "",
    ) -> ServiceDocRecord | None:
        """Auto-register a newly encountered website or Android APK without overwriting."""
        service_key, service_kind = normalize_service_key(target)
        if service_key in ("", "generic", "app:com.android.chrome"):
            return None
        existing = self.get_service_doc(service_key)
        if existing is not None:
            return existing

        default_name = display_name.strip() or (
            service_key[4:] if service_kind == "android_app" else service_key
        )
        default_entry = entry_point.strip() or (
            service_key[4:] if service_kind == "android_app" else f"https://{service_key}/"
        )
        default_nav: NavigationPatternKind = (
            "native_screens" if service_kind == "android_app" else "single_screen"
        )
        default_overview = (
            (
                f"Android-приложение `{default_entry}`, "
                "автоматически добавленное в документацию при запуске."
            )
            if service_kind == "android_app"
            else (
                f"Веб-сервис `{service_key}`, "
                "автоматически добавленный в документацию при запуске."
            )
        )
        return self.upsert_service_doc(
            target=service_key,
            display_name=default_name,
            entry_point=default_entry,
            overview_ru=default_overview,
            navigation_pattern=default_nav,
            trust_status="new",
        )

    def upsert_service_doc(
        self,
        *,
        target: str,
        display_name: str = "",
        entry_point: str = "",
        overview_ru: str = "",
        navigation_pattern: NavigationPatternKind | None = None,
        screens: list[ServiceScreenDocSpec] | None = None,
        capabilities: list[ServiceCapabilityDocSpec] | None = None,
        operator_notes_ru: list[str] | None = None,
        trust_status: ServiceDocTrustStatus | None = None,
    ) -> ServiceDocRecord:
        service_key, service_kind = normalize_service_key(target)
        now_ms = int(time.time() * 1000)

        with self._lock:
            existing = self.get_service_doc(service_key)
            if existing is None:
                eff_name = display_name.strip() or (
                    service_key[4:] if service_kind == "android_app" else service_key
                )
                eff_entry = entry_point.strip() or (
                    service_key[4:] if service_kind == "android_app" else f"https://{service_key}/"
                )
                eff_nav: NavigationPatternKind = navigation_pattern or (
                    "native_screens" if service_kind == "android_app" else "single_screen"
                )
                eff_screens = list(screens or [])
                eff_caps = list(capabilities or [])
                eff_notes = list(operator_notes_ru or [])
                eff_trust: ServiceDocTrustStatus = trust_status or "new"
                self._db.execute(
                    """
                    INSERT INTO service_documentation (
                        service_key, service_kind, display_name, entry_point,
                        overview_ru, navigation_pattern, screens_json, capabilities_json,
                        operator_notes_json, trust_status, doc_version, drift_count,
                        created_at_ms, updated_at_ms
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 1, 0, %s, %s)
                    """,
                    (
                        service_key,
                        service_kind,
                        eff_name,
                        eff_entry,
                        overview_ru.strip(),
                        eff_nav,
                        json.dumps([s.model_dump() for s in eff_screens], ensure_ascii=False),
                        json.dumps([c.model_dump() for c in eff_caps], ensure_ascii=False),
                        json.dumps(eff_notes, ensure_ascii=False),
                        eff_trust,
                        now_ms,
                        now_ms,
                    ),
                )
            else:
                eff_name = display_name.strip() or existing.display_name
                eff_entry = entry_point.strip() or existing.entry_point
                eff_overview = overview_ru.strip() or existing.overview_ru
                eff_nav = navigation_pattern or existing.navigation_pattern
                eff_screens = list(screens) if screens is not None else existing.screens
                eff_caps = list(capabilities) if capabilities is not None else existing.capabilities
                merged_notes = list(existing.operator_notes_ru)
                for n in operator_notes_ru or []:
                    if n.strip() and n.strip() not in merged_notes:
                        merged_notes.append(n.strip())
                eff_trust = trust_status or existing.trust_status
                next_ver = existing.doc_version + 1
                self._db.execute(
                    """
                    UPDATE service_documentation
                    SET display_name = %s,
                        entry_point = %s,
                        overview_ru = %s,
                        navigation_pattern = %s,
                        screens_json = %s,
                        capabilities_json = %s,
                        operator_notes_json = %s,
                        trust_status = %s,
                        doc_version = %s,
                        updated_at_ms = %s
                    WHERE service_key = %s
                    """,
                    (
                        eff_name,
                        eff_entry,
                        eff_overview,
                        eff_nav,
                        json.dumps([s.model_dump() for s in eff_screens], ensure_ascii=False),
                        json.dumps([c.model_dump() for c in eff_caps], ensure_ascii=False),
                        json.dumps(merged_notes, ensure_ascii=False),
                        eff_trust,
                        next_ver,
                        now_ms,
                        service_key,
                    ),
                )
            saved = self.get_service_doc(service_key)
            assert saved is not None
            self._export_markdown_if_configured(saved)
            return saved

    def append_operator_note(self, target_or_key: str, note_ru: str) -> ServiceDocRecord | None:
        cleaned_note = note_ru.strip()
        if not cleaned_note:
            return self.get_service_doc(target_or_key)
        self.ensure_service_registered(target_or_key)
        return self.upsert_service_doc(
            target=target_or_key,
            operator_notes_ru=[cleaned_note],
            trust_status="verified",
        )

    def mark_verified(self, target_or_key: str) -> ServiceDocRecord | None:
        existing = self.get_service_doc(target_or_key)
        if existing is None:
            return None
        return self.upsert_service_doc(target=existing.service_key, trust_status="verified")

    def mark_needs_revalidation(
        self,
        target_or_key: str,
        *,
        reason_ru: str = "",
    ) -> ServiceDocRecord | None:
        service_key, _ = normalize_service_key(target_or_key)
        with self._lock:
            existing = self.get_service_doc(service_key)
            if existing is None:
                return None
            now_ms = int(time.time() * 1000)
            notes = list(existing.operator_notes_ru)
            if reason_ru.strip():
                notes.append(f"[Дрейф интерфейса] {reason_ru.strip()}")
            self._db.execute(
                """
                UPDATE service_documentation
                SET trust_status = 'needs_revalidation',
                    drift_count = drift_count + 1,
                    operator_notes_json = %s,
                    updated_at_ms = %s
                WHERE service_key = %s
                """,
                (json.dumps(notes, ensure_ascii=False), now_ms, service_key),
            )
            updated = self.get_service_doc(service_key)
            if updated is not None:
                self._export_markdown_if_configured(updated)
            return updated

    def build_scoped_prompt_context(self, target_or_key: str) -> dict[str, Any]:
        """Return ONLY the target service's documentation slice (O(1), never all services)."""
        doc = self.get_service_doc(target_or_key)
        if doc is None:
            service_key, service_kind = normalize_service_key(target_or_key)
            return {
                "service_key": service_key,
                "service_kind": service_kind,
                "documented": False,
            }
        return {
            "service_key": doc.service_key,
            "service_kind": doc.service_kind,
            "documented": True,
            "display_name": doc.display_name,
            "entry_point": doc.entry_point,
            "navigation_pattern": doc.navigation_pattern,
            "trust_status": doc.trust_status,
            "overview_ru": doc.overview_ru,
            "screens": [s.model_dump() for s in doc.screens[:8]],
            "capabilities": [c.model_dump() for c in doc.capabilities[:12]],
            "operator_notes_ru": doc.operator_notes_ru[-8:],
        }
