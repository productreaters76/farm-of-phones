"""Unified Entity & Credentials Database (`EntityVaultDB`) on PostgreSQL 17 + Domain Profile Memory
and Assistive Onboarding Persona / Pre-Submit Credential Persistence (`Track 07` .. `Track 12`).

Each smartphone (`device_id`) is treated as a first-class entity in PostgreSQL
(`phonefarm-postgres` on `127.0.0.1:5439`), holding isolated per-device and shared (`*`)
service credentials `(device_id, service_domain)` and positive-feedback domain profiles.
"""

from __future__ import annotations

import json
import secrets
import string
import threading
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field

from phonefarm.db.sql_adapter import DatabaseBackendKind, SqlAdapter, build_sql_adapter


def normalize_service_domain(url_or_domain: str) -> str:
    """Normalize a login/register URL or hostname into a canonical service domain key."""
    raw = (url_or_domain or "").strip().lower()
    if not raw:
        return "generic"
    if "://" in raw:
        parsed = urlparse(raw)
        host = (parsed.hostname or "").strip().lower()
    else:
        host = raw.split("/", 1)[0].split(":", 1)[0].strip().lower()

    if host.startswith("www."):
        host = host[4:]
    if not host:
        return "generic"

    if host == "google.com" or host.endswith(".google.com") or host.endswith(".google.ru"):
        return "google.com"
    if (
        host in ("ya.ru", "yandex.ru", "dzen.ru")
        or host.endswith(".yandex.ru")
        or host.endswith(".yandex.com")
        or host.endswith(".ya.ru")
    ):
        return "ya.ru"
    if (
        host in ("proton.me", "protonmail.com", "proton.com")
        or host.endswith(".proton.me")
        or host.endswith(".proton.com")
        or host.endswith(".protonmail.com")
    ):
        return "proton.me"
    if host == "automationexercise.com" or host.endswith(".automationexercise.com"):
        return "automationexercise.com"
    return host


def mask_secret_value(secret: str) -> str:
    """Mask password for safe REST/UI display without exposing plaintext."""
    cleaned = secret.strip()
    if not cleaned:
        return ""
    return "•" * min(10, max(6, len(cleaned)))


def generate_strong_onboarding_password(length: int = 16) -> str:
    """Generate a high-entropy password meeting Google, Yandex ID, Proton, and web policies."""
    eff_len = max(12, length)
    alphabet = string.ascii_letters + string.digits
    core = "".join(secrets.choice(alphabet) for _ in range(eff_len - 4))
    return f"Pf!9{core}Aa"


class OnboardingPersona(BaseModel):
    """User/assistant onboarding profile for assistive account creation across services."""

    model_config = ConfigDict(extra="forbid")

    first_name: str = Field(default="Алексей", min_length=1)
    last_name: str = Field(default="Смирнов", min_length=1)
    username_seed: str = Field(default="zia.assist.user", min_length=3)
    birth_day: str = "14"
    birth_month: str = "05"
    birth_year: str = "1994"
    recovery_email: str = ""


class DeviceEntityRecord(BaseModel):
    """Registered smartphone entity in the farm database."""

    model_config = ConfigDict(extra="forbid")

    device_id: str = Field(min_length=1)
    display_name: str = ""
    model: str = ""
    driver_kind: str = ""
    assigned_proxy: str = ""
    notes: str = ""
    updated_at_ms: int = 0


class EntityCredentialRecord(BaseModel):
    """Internal full credential record bound to `(device_id, service_domain)`."""

    model_config = ConfigDict(extra="forbid")

    device_id: str = Field(min_length=1)
    service_domain: str = Field(min_length=1)
    login: str = ""
    password: str = ""
    display_name: str = ""
    extra_fields: dict[str, str] = Field(default_factory=dict)
    updated_at_ms: int = 0

    def to_public_dto(self) -> EntityCredentialPublicDto:
        return EntityCredentialPublicDto(
            device_id=self.device_id,
            service_domain=self.service_domain,
            login=self.login,
            masked_password=mask_secret_value(self.password),
            has_password=bool(self.password.strip()),
            display_name=self.display_name,
            extra_fields=dict(self.extra_fields),
            updated_at_ms=self.updated_at_ms,
        )


class EntityCredentialPublicDto(BaseModel):
    """Masked credential summary safe for Dashboard REST responses."""

    model_config = ConfigDict(extra="forbid")

    device_id: str
    service_domain: str
    login: str
    masked_password: str
    has_password: bool
    display_name: str = ""
    extra_fields: dict[str, str] = Field(default_factory=dict)
    updated_at_ms: int = 0


class DomainProfileSpec(BaseModel):
    """Positive-feedback domain memory storing verified login/register selectors & overrides."""

    model_config = ConfigDict(extra="forbid")

    domain: str = Field(min_length=1)
    title_ru: str = ""
    default_login_url: str = ""
    default_register_url: str = ""
    email_suffix: str = ""
    two_step_flow: bool = True
    requires_identity_step: bool = False
    requires_username_next_step: bool = False
    requires_password_confirm: bool = True
    entry_login_button_selectors: list[dict[str, Any]] = Field(default_factory=list)
    login_input_selectors: list[dict[str, Any]] = Field(default_factory=list)
    next_button_selectors: list[dict[str, Any]] = Field(default_factory=list)
    password_input_selectors: list[dict[str, Any]] = Field(default_factory=list)
    submit_button_selectors: list[dict[str, Any]] = Field(default_factory=list)
    logged_in_selectors: list[dict[str, Any]] = Field(default_factory=list)
    entry_register_button_selectors: list[dict[str, Any]] = Field(default_factory=list)
    first_name_input_selectors: list[dict[str, Any]] = Field(default_factory=list)
    last_name_input_selectors: list[dict[str, Any]] = Field(default_factory=list)
    register_username_input_selectors: list[dict[str, Any]] = Field(default_factory=list)
    register_password_input_selectors: list[dict[str, Any]] = Field(default_factory=list)
    register_password_confirm_selectors: list[dict[str, Any]] = Field(default_factory=list)
    register_next_button_selectors: list[dict[str, Any]] = Field(default_factory=list)
    register_submit_button_selectors: list[dict[str, Any]] = Field(default_factory=list)
    register_terms_selectors: list[dict[str, Any]] = Field(default_factory=list)
    step_overrides: dict[str, dict[str, Any]] = Field(default_factory=dict)
    updated_at_ms: int = 0


class CredentialPromptRequest(BaseModel):
    """Operator prompt payload raised immediately when an entity lacks required credentials."""

    model_config = ConfigDict(extra="forbid")

    device_id: str
    service_domain: str
    login_url: str = ""
    block_id: str = ""
    step_id: str = ""
    missing_fields: list[str] = Field(default_factory=list)
    existing_login: str = ""
    prompt_ru: str = ""


_DEFAULT_EMAIL_SUFFIXES: dict[str, str] = {
    "google.com": "@gmail.com",
    "ya.ru": "@yandex.ru",
    "proton.me": "@proton.me",
}


def _generic_domain_profile(domain: str) -> DomainProfileSpec:
    return DomainProfileSpec(
        domain=domain,
        title_ru=f"Веб-сервис ({domain})",
        default_login_url=f"https://{domain}" if domain != "generic" else "",
        default_register_url=f"https://{domain}/register" if domain != "generic" else "",
        email_suffix=_DEFAULT_EMAIL_SUFFIXES.get(domain, ""),
        two_step_flow=True,
        requires_identity_step=(domain in ("google.com", "ya.ru")),
        requires_username_next_step=(domain in ("google.com", "ya.ru")),
        requires_password_confirm=True,
        entry_login_button_selectors=[
            {"text": "Войти"},
            {"text": "Sign in"},
            {"text": "Log in"},
            {"text_contains": "Login"},
        ],
        login_input_selectors=[
            {"resource_id": "identifierId"},
            {"resource_id": "passp-field-login"},
            {"resource_id": "username"},
            {"resource_id": "login-email"},
            {"class_name": "android.widget.EditText"},
        ],
        next_button_selectors=[
            {"class_name": "android.widget.Button", "text_contains": "Далее"},
            {"class_name": "android.widget.Button", "text_contains": "Next"},
            {"class_name": "android.widget.Button", "text_contains": "Войти"},
            {"class_name": "android.widget.Button", "text_contains": "Sign in"},
            {"class_name": "android.widget.Button", "text_contains": "Login"},
            {"class_name": "android.widget.Button", "text_contains": "Continue"},
        ],
        password_input_selectors=[
            {"resource_id": "Passwd"},
            {"resource_id": "passp-field-passwd"},
            {"resource_id": "password"},
            {"resource_id": "login-password"},
            {"text_contains": "Пароль"},
            {"text_contains": "Password"},
        ],
        submit_button_selectors=[
            {"class_name": "android.widget.Button", "text_contains": "Войти"},
            {"class_name": "android.widget.Button", "text_contains": "Sign in"},
            {"class_name": "android.widget.Button", "text_contains": "Login"},
            {"class_name": "android.widget.Button", "text_contains": "Далее"},
            {"class_name": "android.widget.Button", "text_contains": "Next"},
        ],
        logged_in_selectors=[
            {"text_contains": "Logged in as"},
            {"text_contains": "Logout"},
            {"text_contains": "Профиль"},
            {"text_contains": "Inbox"},
            {"text_contains": "Входящие"},
            {"text_contains": "Аккаунт"},
            {"text_contains": "Добро пожаловать"},
            {"text_contains": "Яндекс ID"},
        ],
        entry_register_button_selectors=[
            {"text_contains": "Создать аккаунт"},
            {"text_contains": "Create account"},
            {"text_contains": "Создать ID"},
            {"text_contains": "Proton Free"},
            {"text_contains": "Зарегистрироваться"},
            {"text_contains": "Register"},
        ],
        first_name_input_selectors=[
            {"resource_id": "firstName"},
            {"resource_id": "firstname"},
            {"resource_id": "passp-field-firstname"},
            {"content_desc": "Имя"},
            {"content_desc": "First name"},
        ],
        last_name_input_selectors=[
            {"resource_id": "lastName"},
            {"resource_id": "lastname"},
            {"resource_id": "passp-field-lastname"},
            {"content_desc": "Фамилия"},
            {"content_desc": "Last name"},
        ],
        register_username_input_selectors=[
            {"resource_id": "Username"},
            {"resource_id": "username"},
            {"resource_id": "user_login"},
            {"resource_id": "passp-field-login"},
            {"content_desc": "Имя пользователя"},
            {"content_desc": "Username"},
        ],
        register_password_input_selectors=[
            {"resource_id": "Passwd"},
            {"resource_id": "password"},
            {"resource_id": "passp-field-passwd"},
            {"resource_id": "user_pass"},
            {"content_desc": "Пароль"},
            {"content_desc": "Password"},
        ],
        register_password_confirm_selectors=[
            {"resource_id": "PasswdAgain"},
            {"resource_id": "repeat-password"},
            {"resource_id": "password_confirm"},
            {"content_desc": "Подтвердите"},
            {"content_desc": "Repeat password"},
        ],
        register_next_button_selectors=[
            {"text_contains": "Далее"},
            {"text_contains": "Next"},
            {"text_contains": "Продолжить"},
            {"text_contains": "Continue"},
        ],
        register_submit_button_selectors=[
            {"text_contains": "Create account"},
            {"text_contains": "Зарегистрироваться"},
            {"text_contains": "Создать"},
            {"text_contains": "Далее"},
            {"text_contains": "Продолжить"},
            {"text_contains": "Register"},
        ],
        register_terms_selectors=[
            {"text_contains": "Принимаю"},
            {"text_contains": "I agree"},
            {"text_contains": "Завершить"},
            {"text_contains": "Start using Proton"},
        ],
    )


def load_builtin_domain_profiles(blocks_dir: Path | None = None) -> dict[str, DomainProfileSpec]:
    """Load baseline domain profiles from `./blocks/domain_profiles.json`."""
    target_dir = (
        blocks_dir if blocks_dir is not None else Path(__file__).resolve().parents[4] / "blocks"
    )
    json_path = target_dir / "domain_profiles.json"
    result: dict[str, DomainProfileSpec] = {}
    if json_path.is_file():
        try:
            raw = json.loads(json_path.read_text(encoding="utf-8"))
            profiles_obj = raw.get("profiles", {}) if isinstance(raw, dict) else {}
            if isinstance(profiles_obj, dict):
                for key, val in profiles_obj.items():
                    if isinstance(val, dict):
                        norm = normalize_service_domain(str(key))
                        spec = DomainProfileSpec.model_validate({**val, "domain": norm})
                        result[norm] = spec
        except Exception:
            pass
    return result


class EntityVaultDB:
    """Thread-safe PostgreSQL database for entities, credentials, and domain profiles."""

    def __init__(
        self,
        db_path: Path | None = None,
        *,
        dsn: str | None = None,
        schema: str = "public",
        domain_profiles_path: Path | None = None,
        seed_defaults: bool = True,
    ) -> None:
        self._db_path = db_path
        self._dsn = (dsn or "").strip() or None
        self._schema = schema
        self._domain_profiles_path = domain_profiles_path
        self._lock = threading.RLock()
        self._db: SqlAdapter = build_sql_adapter(dsn=self._dsn, schema=schema, db_path=db_path)
        with self._lock:
            self._init_schema()
            self._bootstrap_domain_profiles()
            if seed_defaults:
                self._seed_verified_defaults()

    @property
    def backend_kind(self) -> DatabaseBackendKind:
        return self._db.backend_kind

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _init_schema(self) -> None:
        self._db.execute(
            """
            CREATE TABLE IF NOT EXISTS device_entities (
                device_id TEXT PRIMARY KEY,
                display_name TEXT NOT NULL DEFAULT '',
                model TEXT NOT NULL DEFAULT '',
                driver_kind TEXT NOT NULL DEFAULT '',
                assigned_proxy TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '',
                updated_at_ms BIGINT NOT NULL DEFAULT 0
            )
            """
        )
        self._db.execute(
            """
            CREATE TABLE IF NOT EXISTS entity_credentials (
                device_id TEXT NOT NULL,
                service_domain TEXT NOT NULL,
                login TEXT NOT NULL DEFAULT '',
                password TEXT NOT NULL DEFAULT '',
                display_name TEXT NOT NULL DEFAULT '',
                extra_fields_json TEXT NOT NULL DEFAULT '{}',
                updated_at_ms BIGINT NOT NULL DEFAULT 0,
                PRIMARY KEY (device_id, service_domain)
            )
            """
        )
        self._db.execute(
            """
            CREATE TABLE IF NOT EXISTS domain_profiles (
                domain TEXT PRIMARY KEY,
                profile_json TEXT NOT NULL,
                updated_at_ms BIGINT NOT NULL DEFAULT 0
            )
            """
        )

    def _bootstrap_domain_profiles(self) -> None:
        builtin = load_builtin_domain_profiles()
        if self._domain_profiles_path is not None and self._domain_profiles_path.is_file():
            try:
                raw = json.loads(self._domain_profiles_path.read_text(encoding="utf-8"))
                profiles_map = raw.get("profiles", {}) if isinstance(raw, dict) else {}
                if isinstance(profiles_map, dict):
                    for k, v in profiles_map.items():
                        if isinstance(v, dict):
                            norm = normalize_service_domain(str(k))
                            builtin[norm] = DomainProfileSpec.model_validate({**v, "domain": norm})
            except Exception:
                pass

        for dom, spec in builtin.items():
            existing = self._db.fetchone(
                "SELECT domain FROM domain_profiles WHERE domain = %s",
                (dom,),
            )
            if existing is None:
                now_ms = spec.updated_at_ms or int(time.time() * 1000)
                self._db.execute(
                    "INSERT INTO domain_profiles (domain, profile_json, updated_at_ms) "
                    "VALUES (%s, %s, %s)",
                    (dom, spec.model_dump_json(), now_ms),
                )

    def _seed_verified_defaults(self) -> None:
        existing = self._db.fetchone(
            "SELECT login FROM entity_credentials WHERE device_id = '*' AND service_domain = %s",
            ("automationexercise.com",),
        )
        if existing is None:
            self.upsert_credentials(
                device_id="*",
                service_domain="automationexercise.com",
                login="phonefarm.verified.20261220@mailinator.com",
                password="PfLive!Pass2026",
                display_name="KArtem PhoneFarm (Shared Verified)",
                extra_fields={"onboarding_status": "verified"},
            )

    def prepare_onboarding_credentials(
        self,
        *,
        device_id: str,
        service_domain: str,
        persona: OnboardingPersona,
        password: str = "",
        external_email: str = "",
    ) -> EntityCredentialRecord:
        """Pre-save newly generated onboarding credentials BEFORE submitting registration form."""
        dom_key = normalize_service_domain(service_domain)
        profile = self.get_domain_profile(dom_key)
        suffix = profile.email_suffix or _DEFAULT_EMAIL_SUFFIXES.get(dom_key, "")
        raw_seed = persona.username_seed.strip().split("@", 1)[0]
        if external_email.strip():
            full_login = external_email.strip()
        elif suffix:
            full_login = f"{raw_seed}{suffix}"
        else:
            full_login = persona.username_seed.strip()

        resolved_pwd = password.strip() or generate_strong_onboarding_password()
        full_name = f"{persona.first_name.strip()} {persona.last_name.strip()}".strip()
        return self.upsert_credentials(
            device_id=device_id,
            service_domain=dom_key,
            login=full_login,
            password=resolved_pwd,
            display_name=full_name,
            extra_fields={
                "onboarding_status": "pending_verification",
                "username_local": raw_seed,
                "first_name": persona.first_name.strip(),
                "last_name": persona.last_name.strip(),
                "birth_date": f"{persona.birth_year}-{persona.birth_month}-{persona.birth_day}",
            },
        )

    def resolve_preferred_email_for_device(
        self,
        device_id: str = "*",
    ) -> str:
        """Resolve the device's verified primary mailbox (`google.com -> ya.ru -> proton.me`)."""
        dev_key = device_id.strip() or "*"
        priority_domains = ("google.com", "ya.ru", "proton.me")
        with self._lock:
            if dev_key != "*":
                for dom in priority_domains:
                    rec = self.get_credentials(dev_key, dom, include_wildcard_fallback=False)
                    if rec is not None and "@" in rec.login:
                        return rec.login.strip()
            for dom in priority_domains:
                row = self._db.fetchone(
                    """
                    SELECT login FROM entity_credentials
                    WHERE service_domain = %s AND login LIKE %s
                    ORDER BY CASE WHEN device_id != '*' THEN 0 ELSE 1 END, updated_at_ms DESC
                    LIMIT 1
                    """,
                    (dom, "%@%"),
                )
                if row is not None and str(row["login"]).strip():
                    return str(row["login"]).strip()
            any_row = self._db.fetchone(
                """
                SELECT login FROM entity_credentials
                WHERE login LIKE %s
                ORDER BY CASE WHEN device_id = %s THEN 0 WHEN device_id != '*' THEN 1 ELSE 2 END,
                         updated_at_ms DESC
                LIMIT 1
                """,
                ("%@%", dev_key),
            )
            if any_row is not None and str(any_row["login"]).strip():
                return str(any_row["login"]).strip()
        return "alexey.assist.2026@proton.me"

    def mark_onboarding_verified(
        self,
        device_id: str,
        service_domain: str,
    ) -> EntityCredentialRecord | None:
        """Mark pre-saved onboarding credentials as `verified` after post-HITL session check."""
        dom_key = normalize_service_domain(service_domain)
        cur = self.get_credentials(device_id, dom_key, include_wildcard_fallback=False)
        if cur is None:
            return None
        return self.upsert_credentials(
            device_id=device_id,
            service_domain=dom_key,
            login=cur.login,
            password=cur.password,
            display_name=cur.display_name,
            extra_fields={**cur.extra_fields, "onboarding_status": "verified"},
        )

    def upsert_device_entity(
        self,
        *,
        device_id: str,
        display_name: str = "",
        model: str = "",
        driver_kind: str = "",
        assigned_proxy: str = "",
        notes: str = "",
    ) -> DeviceEntityRecord:
        cleaned_id = device_id.strip()
        if not cleaned_id:
            raise ValueError("device_id сущности не может быть пустым")
        now_ms = int(time.time() * 1000)
        with self._lock:
            cur = self.get_device_entity(cleaned_id)
            rec = DeviceEntityRecord(
                device_id=cleaned_id,
                display_name=display_name.strip() or (cur.display_name if cur else cleaned_id),
                model=model.strip() or (cur.model if cur else ""),
                driver_kind=driver_kind.strip() or (cur.driver_kind if cur else ""),
                assigned_proxy=assigned_proxy.strip() or (cur.assigned_proxy if cur else ""),
                notes=notes.strip() or (cur.notes if cur else ""),
                updated_at_ms=now_ms,
            )
            self._db.execute(
                """
                INSERT INTO device_entities (
                    device_id, display_name, model, driver_kind,
                    assigned_proxy, notes, updated_at_ms
                ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT(device_id) DO UPDATE SET
                    display_name = EXCLUDED.display_name,
                    model = EXCLUDED.model,
                    driver_kind = EXCLUDED.driver_kind,
                    assigned_proxy = EXCLUDED.assigned_proxy,
                    notes = EXCLUDED.notes,
                    updated_at_ms = EXCLUDED.updated_at_ms
                """,
                (
                    rec.device_id,
                    rec.display_name,
                    rec.model,
                    rec.driver_kind,
                    rec.assigned_proxy,
                    rec.notes,
                    rec.updated_at_ms,
                ),
            )
            return rec

    def get_device_entity(self, device_id: str) -> DeviceEntityRecord | None:
        with self._lock:
            row = self._db.fetchone(
                "SELECT * FROM device_entities WHERE device_id = %s",
                (device_id.strip(),),
            )
            if row is None:
                return None
            return DeviceEntityRecord(
                device_id=str(row["device_id"]),
                display_name=str(row["display_name"]),
                model=str(row["model"]),
                driver_kind=str(row["driver_kind"]),
                assigned_proxy=str(row["assigned_proxy"]),
                notes=str(row["notes"]),
                updated_at_ms=int(row["updated_at_ms"]),
            )

    def list_device_entities(self) -> list[DeviceEntityRecord]:
        with self._lock:
            rows = self._db.fetchall(
                "SELECT * FROM device_entities ORDER BY device_id ASC"
            )
            return [
                DeviceEntityRecord(
                    device_id=str(r["device_id"]),
                    display_name=str(r["display_name"]),
                    model=str(r["model"]),
                    driver_kind=str(r["driver_kind"]),
                    assigned_proxy=str(r["assigned_proxy"]),
                    notes=str(r["notes"]),
                    updated_at_ms=int(r["updated_at_ms"]),
                )
                for r in rows
            ]

    def upsert_credentials(
        self,
        *,
        device_id: str,
        service_domain: str,
        login: str,
        password: str = "",
        display_name: str = "",
        extra_fields: dict[str, str] | None = None,
    ) -> EntityCredentialRecord:
        dev_key = device_id.strip() or "*"
        dom_key = normalize_service_domain(service_domain)
        now_ms = int(time.time() * 1000)
        with self._lock:
            if dev_key != "*" and self.get_device_entity(dev_key) is None:
                self.upsert_device_entity(device_id=dev_key)
            existing = self.get_credentials(dev_key, dom_key, include_wildcard_fallback=False)
            resolved_pass = (
                password if password != "" else (existing.password if existing is not None else "")
            )
            merged_extra = dict(existing.extra_fields) if existing is not None else {}
            if extra_fields:
                for k, v in extra_fields.items():
                    merged_extra[str(k)] = str(v)

            rec = EntityCredentialRecord(
                device_id=dev_key,
                service_domain=dom_key,
                login=login.strip(),
                password=resolved_pass,
                display_name=display_name.strip()
                or (existing.display_name if existing is not None else ""),
                extra_fields=merged_extra,
                updated_at_ms=now_ms,
            )
            self._db.execute(
                """
                INSERT INTO entity_credentials (
                    device_id, service_domain, login, password, display_name,
                    extra_fields_json, updated_at_ms
                ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT(device_id, service_domain) DO UPDATE SET
                    login = EXCLUDED.login,
                    password = EXCLUDED.password,
                    display_name = EXCLUDED.display_name,
                    extra_fields_json = EXCLUDED.extra_fields_json,
                    updated_at_ms = EXCLUDED.updated_at_ms
                """,
                (
                    rec.device_id,
                    rec.service_domain,
                    rec.login,
                    rec.password,
                    rec.display_name,
                    json.dumps(rec.extra_fields, ensure_ascii=False),
                    rec.updated_at_ms,
                ),
            )
            return rec

    def get_credentials(
        self,
        device_id: str,
        service_domain: str,
        *,
        include_wildcard_fallback: bool = True,
    ) -> EntityCredentialRecord | None:
        dev_key = device_id.strip()
        dom_key = normalize_service_domain(service_domain)
        with self._lock:
            row = self._db.fetchone(
                "SELECT * FROM entity_credentials WHERE device_id = %s AND service_domain = %s",
                (dev_key, dom_key),
            )
            if row is None and include_wildcard_fallback and dev_key != "*":
                row = self._db.fetchone(
                    "SELECT * FROM entity_credentials "
                    "WHERE device_id = '*' AND service_domain = %s",
                    (dom_key,),
                )
            if row is None:
                return None
            return self._row_to_credential(row)

    def list_credentials(self, device_id: str | None = None) -> list[EntityCredentialPublicDto]:
        with self._lock:
            if device_id and device_id.strip():
                rows = self._db.fetchall(
                    "SELECT * FROM entity_credentials WHERE device_id IN (%s, '*') "
                    "ORDER BY device_id DESC, service_domain ASC",
                    (device_id.strip(),),
                )
            else:
                rows = self._db.fetchall(
                    "SELECT * FROM entity_credentials ORDER BY device_id DESC, service_domain ASC"
                )
            return [self._row_to_credential(r).to_public_dto() for r in rows]

    def list_credential_records_internal(
        self,
        device_id: str | None = None,
    ) -> list[EntityCredentialRecord]:
        """Internal full records for migrations and safe metadata summaries (never raw REST)."""
        with self._lock:
            if device_id and device_id.strip():
                rows = self._db.fetchall(
                    "SELECT * FROM entity_credentials WHERE device_id IN (%s, '*') "
                    "ORDER BY device_id DESC, service_domain ASC",
                    (device_id.strip(),),
                )
            else:
                rows = self._db.fetchall(
                    "SELECT * FROM entity_credentials ORDER BY device_id DESC, service_domain ASC"
                )
            return [self._row_to_credential(r) for r in rows]

    def delete_credentials(self, device_id: str, service_domain: str) -> bool:
        dev_key = device_id.strip()
        dom_key = normalize_service_domain(service_domain)
        with self._lock:
            deleted_cnt = self._db.execute(
                "DELETE FROM entity_credentials WHERE device_id = %s AND service_domain = %s",
                (dev_key, dom_key),
            )
            return deleted_cnt > 0

    def upsert_domain_profile(self, profile: DomainProfileSpec) -> DomainProfileSpec:
        dom = normalize_service_domain(profile.domain)
        now_ms = profile.updated_at_ms or int(time.time() * 1000)
        normalized = profile.model_copy(update={"domain": dom, "updated_at_ms": now_ms})
        with self._lock:
            self._db.execute(
                """
                INSERT INTO domain_profiles (domain, profile_json, updated_at_ms)
                VALUES (%s, %s, %s)
                ON CONFLICT(domain) DO UPDATE SET
                    profile_json = EXCLUDED.profile_json,
                    updated_at_ms = EXCLUDED.updated_at_ms
                """,
                (dom, normalized.model_dump_json(), now_ms),
            )
            self._export_domain_profiles_json_locked()
        return normalized

    def get_domain_profile(self, url_or_domain: str) -> DomainProfileSpec:
        dom = normalize_service_domain(url_or_domain)
        with self._lock:
            row = self._db.fetchone(
                "SELECT profile_json FROM domain_profiles WHERE domain = %s",
                (dom,),
            )
            if row is not None:
                try:
                    return DomainProfileSpec.model_validate_json(str(row["profile_json"]))
                except Exception:
                    pass
            return _generic_domain_profile(dom)

    def list_domain_profiles(self) -> list[DomainProfileSpec]:
        with self._lock:
            rows = self._db.fetchall(
                "SELECT profile_json FROM domain_profiles ORDER BY domain ASC"
            )
            items: list[DomainProfileSpec] = []
            for r in rows:
                try:
                    items.append(DomainProfileSpec.model_validate_json(str(r["profile_json"])))
                except Exception:
                    continue
            return items

    def save_domain_step_override(
        self,
        url_or_domain: str,
        step_suffix: str,
        step_patch: dict[str, Any],
    ) -> DomainProfileSpec:
        dom = normalize_service_domain(url_or_domain)
        cleaned_suffix = step_suffix.strip()
        now_ms = int(time.time() * 1000)
        with self._lock:
            profile = self.get_domain_profile(dom)
            overrides = dict(profile.step_overrides)
            overrides[cleaned_suffix] = dict(step_patch)
            updated = profile.model_copy(
                update={
                    "step_overrides": overrides,
                    "updated_at_ms": now_ms,
                }
            )
            self._db.execute(
                """
                INSERT INTO domain_profiles (domain, profile_json, updated_at_ms)
                VALUES (%s, %s, %s)
                ON CONFLICT(domain) DO UPDATE SET
                    profile_json = EXCLUDED.profile_json,
                    updated_at_ms = EXCLUDED.updated_at_ms
                """,
                (dom, updated.model_dump_json(), now_ms),
            )
            self._export_domain_profiles_json_locked()
            return updated

    def replace_domain_step_overrides(
        self,
        url_or_domain: str,
        new_overrides: dict[str, dict[str, Any]],
    ) -> DomainProfileSpec:
        """Atomically replace all `step_overrides` for `url_or_domain` (Ratchet rollback)."""
        dom = normalize_service_domain(url_or_domain)
        now_ms = int(time.time() * 1000)
        with self._lock:
            profile = self.get_domain_profile(dom)
            updated = profile.model_copy(
                update={
                    "step_overrides": {str(k): dict(v) for k, v in new_overrides.items()},
                    "updated_at_ms": now_ms,
                }
            )
            self._db.execute(
                """
                INSERT INTO domain_profiles (domain, profile_json, updated_at_ms)
                VALUES (%s, %s, %s)
                ON CONFLICT(domain) DO UPDATE SET
                    profile_json = EXCLUDED.profile_json,
                    updated_at_ms = EXCLUDED.updated_at_ms
                """,
                (dom, updated.model_dump_json(), now_ms),
            )
            self._export_domain_profiles_json_locked()
            return updated

    def remove_domain_step_override(
        self,
        url_or_domain: str,
        step_suffix: str,
    ) -> DomainProfileSpec:
        dom = normalize_service_domain(url_or_domain)
        now_ms = int(time.time() * 1000)
        with self._lock:
            profile = self.get_domain_profile(dom)
            overrides = dict(profile.step_overrides)
            overrides.pop(step_suffix.strip(), None)
            updated = profile.model_copy(
                update={
                    "step_overrides": overrides,
                    "updated_at_ms": now_ms,
                }
            )
            self._db.execute(
                """
                INSERT INTO domain_profiles (domain, profile_json, updated_at_ms)
                VALUES (%s, %s, %s)
                ON CONFLICT(domain) DO UPDATE SET
                    profile_json = EXCLUDED.profile_json,
                    updated_at_ms = EXCLUDED.updated_at_ms
                """,
                (dom, updated.model_dump_json(), now_ms),
            )
            self._export_domain_profiles_json_locked()
            return updated

    def _export_domain_profiles_json_locked(self) -> None:
        if self._domain_profiles_path is None:
            return
        all_profiles = self.list_domain_profiles()
        payload = {
            "schema_version": "1.5",
            "profiles": {p.domain: p.model_dump(mode="json") for p in all_profiles},
        }
        try:
            self._domain_profiles_path.parent.mkdir(parents=True, exist_ok=True)
            self._domain_profiles_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        except OSError:
            pass

    @staticmethod
    def _row_to_credential(row: Mapping[str, Any]) -> EntityCredentialRecord:
        try:
            extra_raw = json.loads(str(row["extra_fields_json"] or "{}"))
            extra = (
                {str(k): str(v) for k, v in extra_raw.items()}
                if isinstance(extra_raw, dict)
                else {}
            )
        except Exception:
            extra = {}
        return EntityCredentialRecord(
            device_id=str(row["device_id"]),
            service_domain=str(row["service_domain"]),
            login=str(row["login"]),
            password=str(row["password"]),
            display_name=str(row["display_name"]),
            extra_fields=extra,
            updated_at_ms=int(row["updated_at_ms"]),
        )
