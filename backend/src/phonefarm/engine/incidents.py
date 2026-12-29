"""Unexpected-case (incident) collector, Safety Interlock (`CAPTCHA` / `2FA`),
Domain Guard (`url_bar` ad-hijack / foreign-domain detector), Screen Signature Loop Guard,
and 3-Tier Closed-Loop AI-Advisor -> Human-Operator escalation contracts.
"""

from __future__ import annotations

import hashlib
import re
import time
import uuid
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field

from phonefarm.domain.entity_vault import normalize_service_domain
from phonefarm.domain.pfdp import ScreenHierarchyPayload, UiNode

SwipeDirectionName = Literal["up", "down", "left", "right"]

IncidentDecisionAction = Literal[
    "retry_step",
    "skip_step",
    "fail_run",
    "tap_element_and_retry",
    "swipe_and_retry",
    "jump_to_step",
    "patch_step_and_retry",
    "navigate_back_and_retry",
]
IncidentResolverKind = Literal["human_operator", "ai_advisor"]
IncidentAdviceAction = Literal[
    "retry_step",
    "skip_step",
    "fail_run",
    "escalate_human",
    "tap_element_and_retry",
    "swipe_and_retry",
    "jump_to_step",
    "patch_step_and_retry",
    "navigate_back_and_retry",
]

_BIDI_FORMAT_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]")
_VISIBLE_URL_BAR_EXTRACT_RE = re.compile(r"id=url_bar\s+«([^»]+)»", re.IGNORECASE)

_BROWSER_URL_BAR_SHORT_IDS: frozenset[str] = frozenset(
    {
        "url_bar",
        "mozac_browser_toolbar_url_view",
        "location_bar_edit_text",
    }
)

_AD_HIJACK_URL_MARKERS: tuple[str, ...] = (
    "gclid=",
    "dclid=",
    "gclsrc=",
    "gbraid=",
    "wbraid=",
    "doubleclick",
    "googlesyndication.com",
    "googleadservices.com",
    "adservice.google.",
    "/aclk?",
    "/pagead/",
)

_TRUSTED_SSO_COMPANIONS: dict[str, frozenset[str]] = {
    "google.com": frozenset({"youtube.com", "gstatic.com"}),
}

# Widget IDs that belong to normal form buttons/containers even if they contain "recaptcha"
_BENIGN_FORM_SUBMIT_IDS: frozenset[str] = frozenset(
    {
        "recaptcha-demo-submit",
        "submit",
        "login-button",
        "signup-button",
    }
)

# Exact protected CAPTCHA / anti-bot / 2FA interactive widget IDs & labels (NEVER auto-click!)
_PROTECTED_WIDGET_ID_MARKERS: tuple[str, ...] = (
    "recaptcha-anchor",
    "g-recaptcha",
    "rc-imageselect",
    "rc-anchor",
    "hcaptcha",
    "cf-turnstile",
    "turnstile-wrapper",
    "altcha",
    "captcha-box",
    "captcha_input",
    "otp_input",
    "totp",
)

_PROTECTED_WIDGET_TEXT_MARKERS: tuple[str, ...] = (
    "i'm not a robot",
    "i am not a robot",
    "not a robot",
    "я не робот",
    "verify you are human",
    "подтвердите, что вы человек",
    "подтвердите, что вы не робот",
    "select all images",
    "select all squares",
    "выберите все изображения",
    "введите символы с картинки",
    "символы с картинки",
    "текст с картинки",
    "введите символы",
    "код двухэтапной",
    "двухэтапная аутентификация",
    "two-factor",
    "verification code",
    "authenticator",
)

_HUMAN_SECURITY_GATE_MARKERS: tuple[str, ...] = (
    "i'm not a robot",
    "not a robot",
    "я не робот",
    "verify you are human",
    "select all images",
    "выберите все изображения",
    "символы с картинки",
    "текст с картинки",
    "введите символы",
    "hcaptcha",
    "turnstile",
    "altcha",
    "2fa",
    "двухэтапн",
    "код подтверждения",
    "verification code",
    "authenticator",
)


def _short_resource_id(raw_rid: str) -> str:
    cleaned = raw_rid.strip().lower()
    if ":id/" in cleaned:
        return cleaned.split(":id/", 1)[-1]
    return cleaned


class DomainHijackVerdict(BaseModel):
    """Structured verdict when `Domain Guard` detects an ad redirect or foreign domain."""

    model_config = ConfigDict(extra="forbid")

    expected_domain: str
    actual_url: str
    actual_domain: str
    ad_marker: str | None = None
    is_foreign_domain: bool = False
    reason_ru: str


def clean_omnibox_url_text(raw_text: str) -> str:
    """Strip Android Chrome bidi characters and reject non-URL omnibox search placeholders."""
    cleaned = _BIDI_FORMAT_RE.sub("", raw_text or "").strip()
    if not cleaned:
        return ""
    low = cleaned.lower()
    if low.startswith(("about:", "chrome://", "chrome-native://", "javascript:", "data:")):
        return ""

    if "://" in cleaned:
        if " " in cleaned.split("?", 1)[0]:
            return ""
        parsed = urlparse(cleaned)
        host = (parsed.hostname or "").strip().lower()
        if not host or ("." not in host and host != "localhost"):
            return ""
        return cleaned

    before_query = cleaned.split("?", 1)[0]
    if " " in before_query:
        return ""
    parsed_no_scheme = urlparse(f"https://{cleaned}")
    host_no_scheme = (parsed_no_scheme.hostname or "").strip().lower()
    if not host_no_scheme or "." not in host_no_scheme:
        return ""
    return cleaned


def extract_browser_url_bar(hierarchy: ScreenHierarchyPayload | None) -> str:
    """Extract active browser URL from Chrome `id=url_bar` (or virtual CDP `activity_name`)."""
    if hierarchy is None:
        return ""
    for node in hierarchy.nodes:
        short_id = _short_resource_id(node.resource_id)
        if short_id in _BROWSER_URL_BAR_SHORT_IDS:
            for candidate in (node.text, node.content_desc):
                cleaned = clean_omnibox_url_text(candidate)
                if cleaned:
                    return cleaned

    act = (hierarchy.activity_name or "").strip()
    if act.lower().startswith(("http://", "https://")):
        return clean_omnibox_url_text(act)
    return ""


def extract_url_bar_from_visible_summary(visible_elements: list[str]) -> str:
    """Extract `id=url_bar` URL from summarized UI element lines when hierarchy is omitted."""
    for entry in visible_elements:
        match = _VISIBLE_URL_BAR_EXTRACT_RE.search(entry)
        if match:
            cleaned = clean_omnibox_url_text(match.group(1))
            if cleaned:
                return cleaned
    return ""


def inspect_domain_hijack(
    current_url: str,
    expected_service_domain: str,
) -> DomainHijackVerdict | None:
    """Check if `current_url` left `expected_service_domain` or contains ad-hijack markers."""
    raw_expected = (expected_service_domain or "").strip()
    if not raw_expected:
        return None
    expected = normalize_service_domain(raw_expected)
    if not expected or expected == "generic":
        return None

    cleaned_url = clean_omnibox_url_text(current_url)
    if not cleaned_url:
        return None

    url_low = cleaned_url.lower()
    ad_marker = next((m for m in _AD_HIJACK_URL_MARKERS if m in url_low), None)

    parsed = urlparse(cleaned_url if "://" in cleaned_url else f"https://{cleaned_url}")
    host = (parsed.hostname or "").strip().lower()
    actual = normalize_service_domain(host) if host else ""

    trusted_companions = _TRUSTED_SSO_COMPANIONS.get(expected, frozenset())
    is_trusted_companion = bool(actual) and any(
        actual == comp or actual.endswith(f".{comp}") for comp in trusted_companions
    )
    same_service = bool(actual) and (
        actual == expected
        or actual.endswith(f".{expected}")
        or expected.endswith(f".{actual}")
        or is_trusted_companion
    )
    is_foreign = bool(actual) and not same_service

    if ad_marker is None and not is_foreign:
        return None

    if ad_marker and is_foreign:
        reason_ru = (
            f"перехват клика рекламой ({ad_marker}) с уходом на чужой домен "
            f"«{actual}» вместо «{expected}»"
        )
    elif ad_marker:
        reason_ru = f"обнаружен рекламный редирект ({ad_marker}) в URL «{cleaned_url[:96]}»"
    else:
        reason_ru = f"уход с целевого домена «{expected}» на посторонний сайт «{actual}»"

    return DomainHijackVerdict(
        expected_domain=expected,
        actual_url=cleaned_url,
        actual_domain=actual or host,
        ad_marker=ad_marker,
        is_foreign_domain=is_foreign,
        reason_ru=reason_ru,
    )


def is_protected_security_widget(node: UiNode) -> bool:
    """Safety Interlock (`SIS`): return True if `node` is a CAPTCHA / anti-bot / 2FA widget.

    Automatic clicking, typing, or bypassing of protected widgets is strictly prohibited.
    Normal form buttons (such as `id=recaptcha-demo-submit` with text `Submit`) return False.
    """
    short_id = _short_resource_id(node.resource_id)
    if short_id in _BENIGN_FORM_SUBMIT_IDS:
        return False

    label = f"{node.text} {node.content_desc}".strip().lower()
    if short_id and any(marker in short_id for marker in _PROTECTED_WIDGET_ID_MARKERS):
        return True
    if label and any(marker in label for marker in _PROTECTED_WIDGET_TEXT_MARKERS):
        return True
    return False


def detect_active_security_widget(
    hierarchy: ScreenHierarchyPayload | None,
    ocr_texts: list[str] | None = None,
) -> str | None:
    """Inspect live DOM/UI nodes and OCR to detect an *actually active/unsolved* CAPTCHA or 2FA.

    Returns a concise Russian diagnostic hint for the human operator if an unsolved security
    gate is active on screen, or `None` if no unsolved security gate is blocking (for example,
    after the operator already checked `recaptcha-anchor` (`checked=True`) on `ReCAPTCHA demo`).
    """
    if hierarchy is not None:
        saw_checked_captcha_anchor = False
        for node in hierarchy.nodes:
            short_id = _short_resource_id(node.resource_id)
            label = f"{node.text} {node.content_desc}\n".strip()
            label_low = label.lower()

            if short_id in _BENIGN_FORM_SUBMIT_IDS:
                continue

            # Distinguish solved vs unsolved reCAPTCHA checkbox anchor!
            is_checkbox_anchor = (
                "recaptcha-anchor" in short_id
                or "rc-anchor" in short_id
                or "i'm not a robot" in label_low
                or "i am not a robot" in label_low
                or "я не робот" in label_low
            )
            if is_checkbox_anchor:
                if node.checked:
                    saw_checked_captcha_anchor = True
                    continue
                return (
                    "Обнаружена активная проверка CAPTCHA («Я не робот» не отмечен). "
                    "Пройдите проверку вручную в окне смартфона и нажмите «▶ Продолжить»."
                )

            if "rc-imageselect" in short_id or any(
                m in label_low
                for m in (
                    "select all images",
                    "select all squares",
                    "выберите все изображения",
                )
            ):
                return (
                    "Открыто графическое задание CAPTCHA (выбор изображений). "
                    "Выполните задание вручную на экране смартфона и нажмите «▶ Продолжить»."
                )

            if any(m in short_id for m in ("hcaptcha", "cf-turnstile", "turnstile", "altcha")):
                if not node.checked:
                    return (
                        "Обнаружен активный антибот-шлюз (Turnstile / hCaptcha / Altcha). "
                        "Завершите проверку вручную на экране смартфона и нажмите «▶ Продолжить»."
                    )

            if any(
                m in label_low
                for m in (
                    "verify you are human",
                    "подтвердите, что вы человек",
                    "символы с картинки",
                    "текст с картинки",
                    "введите символы",
                )
            ):
                return (
                    f"Обнаружен защитный запрос проверки человека («{label[:56]}»). "
                    "Выполните ввод вручную на смартфоне и нажмите «▶ Продолжить»."
                )

            if any(
                m in label_low
                for m in (
                    "двухэтапн",
                    "two-factor",
                    "verification code",
                    "authenticator",
                    "код двухэтапной",
                )
            ):
                return (
                    "Запрошено подтверждение двухфакторной защиты (2FA). "
                    "Подтвердите вход вручную на устройстве и нажмите «▶ Продолжить»."
                )

        if saw_checked_captcha_anchor:
            return None

    if ocr_texts:
        ocr_joined = " ".join(ocr_texts).lower()
        for marker in (
            "я не робот",
            "i'm not a robot",
            "verify you are human",
            "выберите все изображения",
            "select all images",
            "символы с картинки",
        ):
            if marker in ocr_joined:
                return (
                    f"По визуальному кадру обнаружена активная CAPTCHA («{marker}»). "
                    "Пройдите проверку вручную в окне смартфона и нажмите «▶ Продолжить»."
                )
    return None


class ScenarioIncident(BaseModel):
    """Captured unexpected screen/error state during execution for operator decision & learning."""

    model_config = ConfigDict(extra="forbid")

    incident_id: str
    created_at_ms: int
    resolved_at_ms: int | None = None
    run_id: str
    device_id: str
    scenario_id: str
    scenario_name: str
    step_index: int
    total_steps: int
    step_id: str
    step_action: str
    error_type: str
    error_message: str
    screen_package: str = ""
    screen_activity: str = ""
    service_domain: str = ""
    current_url_bar: str = ""
    domain_hijack_reason: str = ""
    visible_elements_sample: list[str] = Field(default_factory=list)
    requires_human_security_gate: bool = False
    security_gate_hint_ru: str = ""
    screenshot_captured: bool = False
    screenshot_digest: str = ""
    screen_signature: str = ""
    ai_visual_diagnosis_ru: str = ""
    ai_attempted_actions: list[str] = Field(default_factory=list)
    operator_question_ru: str = ""
    operator_guidance_ru: str = ""
    operator_guidance_verified: bool | None = None
    status: Literal["pending", "resolved"] = "pending"
    decision: IncidentDecisionAction | None = None
    resolved_by: IncidentResolverKind | None = None
    resolution_note: str = ""


class IncidentAdvice(BaseModel):
    """Decision returned by Tier-2 AI Supervisor before escalating to Tier-3 Human Operator."""

    model_config = ConfigDict(extra="forbid")

    action: IncidentAdviceAction
    reason: str = ""
    target_text: str | None = None
    target_resource_id: str | None = None
    swipe_direction: SwipeDirectionName | None = None
    goto_step_id: str | None = None
    patched_selector: dict[str, Any] | None = None
    security_hint_ru: str | None = None
    latency_ms: int | None = None


class AiBranchOutcome(BaseModel):
    """Structured result of an `ai_branch` evaluation (with graceful non-AI fallback)."""

    model_config = ConfigDict(extra="forbid")

    used_ai: bool
    branch_key: str | None = None
    target_step_id: str | None = None
    reason: str = ""
    latency_ms: int | None = None


class BlockSemanticCheckOutcome(BaseModel):
    """Structured result of an AI block-level correctness check (`BlockVerificationSpec`)."""

    model_config = ConfigDict(extra="forbid")

    used_ai: bool
    verified: bool
    summary_ru: str
    latency_ms: int | None = None


class IncidentAdvisor(Protocol):
    """Pluggable Tier-2 AI Operator Advisor protocol (escalates to human on uncertainty)."""

    async def advise(self, incident: ScenarioIncident) -> IncidentAdvice: ...


@runtime_checkable
class HybridSupervisorAdvisor(IncidentAdvisor, Protocol):
    """Extended AI Supervisor protocol supporting `ai_branch` and context-aware UI self-healing."""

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
    ) -> AiBranchOutcome: ...

    async def advise_with_context(
        self,
        incident: ScenarioIncident,
        *,
        allowed_step_ids: list[str] | None = None,
        pfvf_frame: bytes | None = None,
    ) -> IncidentAdvice: ...


@runtime_checkable
class BlockVerifierAdvisor(Protocol):
    """Optional protocol for semantic AI block-outcome verification."""

    async def verify_block_outcome(
        self,
        *,
        block_id: str,
        block_title: str,
        goal_ru: str,
        visible_elements: list[str],
        screen_package: str = "",
        pfvf_frame: bytes | None = None,
    ) -> BlockSemanticCheckOutcome: ...


class HumanOnlyIncidentAdvisor:
    """Default advisor when no external VLM/LLM operator is configured: escalates to human."""

    async def advise(self, incident: ScenarioIncident) -> IncidentAdvice:
        return IncidentAdvice(
            action="escalate_human",
            reason="Внешний AI-помощник не подключен — решение передано человеку-оператору.",
        )


_NOISY_CONTAINER_IDS: frozenset[str] = frozenset(
    {
        "content",
        "coordinator",
        "compositor_view_holder",
        "control_container",
        "toolbar_container",
        "toolbar",
        "location_bar",
        "location_bar_status",
        "location_bar_status_icon_view",
        "toolbar_buttons",
        "optional_toolbar_button_container",
        "menu_button_wrapper",
        "toolbar_hairline",
        "toolbar_progress_bar_container",
        "edge_to_edge_bottom_chin",
    }
)


def compute_screen_signature(
    hierarchy: ScreenHierarchyPayload | None,
    ocr_texts: list[str] | None = None,
) -> str:
    """Compute a stable 16-char SHA-256 fingerprint of the active UI screen for `Loop Guard`."""
    parts: list[str] = []
    if hierarchy is not None:
        parts.append(f"pkg={hierarchy.package_name.strip().lower()}")
        parts.append(f"url={extract_browser_url_bar(hierarchy).lower()}")
        for node in hierarchy.nodes[:80]:
            short_id = _short_resource_id(node.resource_id)
            label = (node.text.strip() or node.content_desc.strip())[:64]
            if not label and short_id in _NOISY_CONTAINER_IDS:
                continue
            if not short_id and not label and not node.editable and not node.clickable:
                continue
            b = node.bounds
            q_bounds = f"{b.left // 16},{b.top // 16},{b.right // 16},{b.bottom // 16}"
            flags = f"{int(node.editable)}{int(node.clickable)}{int(node.checked)}"
            parts.append(f"{short_id}|{node.class_name}|{label}|{flags}|{q_bounds}")
    if ocr_texts:
        cleaned_ocr = [t.strip().lower()[:64] for t in ocr_texts if t.strip()]
        if cleaned_ocr:
            parts.append("ocr=" + ";".join(cleaned_ocr[:20]))
    if not parts:
        return "empty_screen_000"
    raw = "\n".join(parts).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def summarize_visible_elements(
    hierarchy: ScreenHierarchyPayload | None,
    ocr_texts: list[str] | None = None,
    max_items: int = 40,
) -> list[str]:
    """Build a compact human- and AI-readable summary of visible UI/OCR elements on screen."""
    items: list[str] = []
    seen: set[str] = set()

    if hierarchy is not None:
        for node in hierarchy.nodes:
            short_id = (
                node.resource_id.split(":id/", 1)[-1]
                if ":id/" in node.resource_id
                else node.resource_id
            )
            label = node.text.strip() or node.content_desc.strip()
            if not label and short_id in _NOISY_CONTAINER_IDS:
                continue
            parts: list[str] = []
            if short_id:
                parts.append(f"id={short_id}")
            if label:
                parts.append(f"«{label[:70]}»")
            if node.checked:
                parts.append("checked=true")
            if not parts:
                continue
            tag = "input" if node.editable else ("btn" if node.clickable else "text")
            entry = f"[{tag}] {' '.join(parts)}"
            if entry not in seen:
                seen.add(entry)
                items.append(entry)
            if len(items) >= max_items:
                return items

    if ocr_texts:
        for raw_ocr in ocr_texts:
            cleaned = raw_ocr.strip()
            if not cleaned:
                continue
            entry = f"[ocr] «{cleaned[:70]}»"
            if entry not in seen:
                seen.add(entry)
                items.append(entry)
            if len(items) >= max_items:
                break

    return items


def detect_human_security_gate(
    *,
    screen_activity: str,
    visible_elements: list[str],
) -> bool:
    """Return True when summarized elements show an active unsolved CAPTCHA/2FA challenge.

    Ignores solved checkboxes (`checked=true`) and normal submit buttons (`recaptcha-demo-submit`)
    or static demo page titles (`ReCAPTCHA demo`).
    """
    act_low = screen_activity.lower()
    if "/challenge" in act_low and "recaptcha/api2/demo" not in act_low:
        return True

    for item in visible_elements:
        low = item.lower()
        if "id=recaptcha-demo-submit" in low:
            continue
        if "checked=true" in low:
            continue
        if any(marker in low for marker in _HUMAN_SECURITY_GATE_MARKERS):
            return True
    return False


class IncidentStore:
    """In-memory and optional JSONL collector of unexpected incidents and operator decisions."""

    def __init__(self, jsonl_path: Path | None = None) -> None:
        self._jsonl_path = jsonl_path
        self._incidents: dict[str, ScenarioIncident] = {}

    def record_incident(
        self,
        *,
        run_id: str,
        device_id: str,
        scenario_id: str,
        scenario_name: str,
        step_index: int,
        total_steps: int,
        step_id: str,
        step_action: str,
        error_type: str,
        error_message: str,
        screen_package: str = "",
        screen_activity: str = "",
        service_domain: str = "",
        visible_elements_sample: list[str] | None = None,
        hierarchy: ScreenHierarchyPayload | None = None,
        ocr_texts: list[str] | None = None,
        pfvf_frame: bytes | None = None,
    ) -> ScenarioIncident:
        elements = list(visible_elements_sample or [])
        norm_domain = normalize_service_domain(service_domain) if service_domain.strip() else ""
        if norm_domain == "generic":
            norm_domain = ""
        url_bar_val = extract_browser_url_bar(hierarchy) or extract_url_bar_from_visible_summary(
            elements
        )
        hijack = inspect_domain_hijack(url_bar_val, norm_domain) if norm_domain else None

        gate_hint = detect_active_security_widget(hierarchy, ocr_texts)
        if gate_hint is not None:
            is_security_gate = True
        elif hierarchy is not None:
            # Live hierarchy was inspected and had NO active security widget!
            is_security_gate = False
        else:
            is_security_gate = detect_human_security_gate(
                screen_activity=screen_activity,
                visible_elements=elements,
            )
        incident = ScenarioIncident(
            incident_id=str(uuid.uuid4()),
            created_at_ms=int(time.time() * 1000),
            run_id=run_id,
            device_id=device_id,
            scenario_id=scenario_id,
            scenario_name=scenario_name,
            step_index=step_index,
            total_steps=total_steps,
            step_id=step_id,
            step_action=step_action,
            error_type=error_type,
            error_message=error_message,
            screen_package=screen_package,
            screen_activity=screen_activity,
            service_domain=norm_domain,
            current_url_bar=url_bar_val,
            domain_hijack_reason=hijack.reason_ru if hijack is not None else "",
            visible_elements_sample=elements,
            requires_human_security_gate=is_security_gate,
            security_gate_hint_ru=gate_hint or "",
            screenshot_captured=bool(pfvf_frame),
            screenshot_digest=(hashlib.sha256(pfvf_frame).hexdigest()[:16] if pfvf_frame else ""),
            screen_signature=compute_screen_signature(hierarchy, ocr_texts),
            status="pending",
        )
        self._incidents[incident.incident_id] = incident
        self._append_jsonl(incident)
        return incident

    def resolve_incident(
        self,
        incident_id: str,
        *,
        decision: IncidentDecisionAction,
        resolved_by: IncidentResolverKind,
        note: str = "",
    ) -> ScenarioIncident | None:
        existing = self._incidents.get(incident_id)
        if existing is None:
            return None
        updated = existing.model_copy(
            update={
                "status": "resolved",
                "resolved_at_ms": int(time.time() * 1000),
                "decision": decision,
                "resolved_by": resolved_by,
                "resolution_note": note.strip(),
            }
        )
        self._incidents[incident_id] = updated
        self._append_jsonl(updated)
        return updated

    def enrich_for_operator(
        self,
        incident_id: str,
        *,
        ai_visual_diagnosis_ru: str,
        ai_attempted_actions: list[str],
        operator_question_ru: str,
    ) -> ScenarioIncident | None:
        existing = self._incidents.get(incident_id)
        if existing is None:
            return None
        updated = existing.model_copy(
            update={
                "ai_visual_diagnosis_ru": ai_visual_diagnosis_ru.strip(),
                "ai_attempted_actions": list(ai_attempted_actions),
                "operator_question_ru": operator_question_ru.strip(),
            }
        )
        self._incidents[incident_id] = updated
        return updated

    def record_operator_guidance_attempt(
        self,
        incident_id: str,
        *,
        guidance_ru: str,
        verified: bool,
    ) -> ScenarioIncident | None:
        existing = self._incidents.get(incident_id)
        if existing is None:
            return None
        updated = existing.model_copy(
            update={
                "operator_guidance_ru": guidance_ru.strip(),
                "operator_guidance_verified": verified,
            }
        )
        self._incidents[incident_id] = updated
        return updated

    def get_incident(self, incident_id: str) -> ScenarioIncident | None:
        return self._incidents.get(incident_id)

    def list_incidents(self) -> list[ScenarioIncident]:
        return list(reversed(list(self._incidents.values())))

    def _append_jsonl(self, incident: ScenarioIncident) -> None:
        if self._jsonl_path is None:
            return
        try:
            self._jsonl_path.parent.mkdir(parents=True, exist_ok=True)
            with self._jsonl_path.open("a", encoding="utf-8") as fh:
                fh.write(incident.model_dump_json() + "\n")
        except OSError:
            pass
