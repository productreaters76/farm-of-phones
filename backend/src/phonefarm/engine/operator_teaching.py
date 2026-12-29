"""Operator Guidance Compiler & Safety Interlock Guard (`OperatorGuidanceCompiler`, `Track 24`).

Compiles human-operator guidance (Russian/English natural instructions, structured `guided_preset`,
or `patched_selector`) into executable `AtomicActionPreset` steps so the agent can REPLAY what the
operator taught, DOUBLE-CHECK on a live snapshot whether the failed step now succeeds, and commit
the rule into permanent service memory ONLY when the operator's guidance is verified correct.
"""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from phonefarm.domain.action_presets import AtomicActionPreset
from phonefarm.domain.entity_vault import normalize_service_domain
from phonefarm.domain.scenario import ElementSelector
from phonefarm.engine.incidents import SwipeDirectionName

_FORBIDDEN_SECURITY_TEACHING_MARKERS: tuple[str, ...] = (
    "recaptcha-anchor",
    "rc-imageselect",
    "g-recaptcha",
    "hcaptcha",
    "cf-turnstile",
    "turnstile",
    "altcha",
    "я не робот",
    "i'm not a robot",
    "i am not a robot",
    "not a robot",
    "verify you are human",
    "подтвердите, что вы человек",
)

_QUOTED_TARGET_RE = re.compile(r"[«\"']([^»\"']{1,120})[»\"']")
_ID_REF_RE = re.compile(r"(?:id=|#)([a-zA-Z0-9_.:-]+)")
_SPLIT_CLAUSES_RE = re.compile(
    r"\s*(?:->|→|;|\bпотом\b|\bзатем\b|\bпосле чего\b|\bдалее\b)\s*",
    re.IGNORECASE,
)
_TAP_AFTER_VERB_RE = re.compile(
    r"(?:нажми|тапни|кликни|открой|выбери)\s+(?:на\s+)?(?:кнопку\s+|пункт\s+|ссылку\s+)?(.+)$",
    re.IGNORECASE,
)


class CompiledOperatorGuidance(BaseModel):
    """Compiled executable plan derived from human-operator advice."""

    model_config = ConfigDict(extra="forbid")

    raw_guidance_ru: str = ""
    blocked_security_widget: bool = False
    blocked_reason_ru: str = ""
    prerequisite_presets: list[AtomicActionPreset] = Field(default_factory=list)
    patched_selector: dict[str, Any] | None = None
    swipe_direction: SwipeDirectionName | None = None
    navigate_back: bool = False

    @property
    def has_executable_plan(self) -> bool:
        return bool(
            self.prerequisite_presets
            or self.patched_selector
            or self.swipe_direction is not None
            or self.navigate_back
        )


def _contains_forbidden_security_marker(raw_text: str) -> str | None:
    low = raw_text.lower()
    for marker in _FORBIDDEN_SECURITY_TEACHING_MARKERS:
        if marker in low:
            return marker
    return None


def compile_operator_guidance(
    *,
    operator_guidance: str = "",
    service_domain: str = "",
    guided_preset: AtomicActionPreset | None = None,
    patched_selector: dict[str, Any] | None = None,
) -> CompiledOperatorGuidance:
    """Compile human-operator guidance into safe, replayable `AtomicActionPreset` steps."""
    cleaned = (operator_guidance or "").strip()
    dom = normalize_service_domain(service_domain) if service_domain.strip() else ""
    if dom == "generic":
        dom = ""

    combined_inspection = " ".join(
        [
            cleaned,
            guided_preset.model_dump_json() if guided_preset is not None else "",
            json.dumps(patched_selector, ensure_ascii=False) if patched_selector else "",
        ]
    )
    bad_marker = _contains_forbidden_security_marker(combined_inspection)
    if bad_marker is not None:
        return CompiledOperatorGuidance(
            raw_guidance_ru=cleaned,
            blocked_security_widget=True,
            blocked_reason_ru=(
                f"Safety Interlock: автоматический клик по защитному виджету («{bad_marker}») "
                "запрещён даже по текстовой команде — пройдите CAPTCHA/2FA вручную на экране."
            ),
        )

    validated_patch: dict[str, Any] | None = None
    if isinstance(patched_selector, dict) and patched_selector:
        try:
            el = ElementSelector.model_validate(patched_selector)
            validated_patch = el.model_dump(exclude_none=True)
        except Exception:
            validated_patch = None

    presets: list[AtomicActionPreset] = []
    if guided_preset is not None:
        gp = (
            guided_preset.model_copy(update={"service_domain": dom})
            if dom and not guided_preset.service_domain
            else guided_preset
        )
        presets.append(gp)

    swipe_dir: SwipeDirectionName | None = None
    navigate_back = False

    if cleaned:
        clauses = [c.strip(" ,.") for c in _SPLIT_CLAUSES_RE.split(cleaned) if c.strip(" ,.")]
        for idx, clause in enumerate(clauses, start=1):
            low_c = clause.lower()
            if any(w in low_c for w in ("вернись назад", "назад в браузере", "кнопку назад")):
                navigate_back = True
                continue

            if any(w in low_c for w in ("прокрути", "доскролль", "скролл", "свайп")):
                swipe_dir = "down" if "вверх" in low_c else "up"
                quoted_s = _QUOTED_TARGET_RE.findall(clause)
                if quoted_s:
                    presets.append(
                        AtomicActionPreset(
                            preset_id=f"op_scroll_{idx}",
                            kind="scroll_and_scan",
                            intent="operator_scroll",
                            title_ru=f"Прокрутка к «{quoted_s[0]}» (совет оператора)",
                            service_domain=dom,
                            params={"target_text": quoted_s[0], "timeout_ms": 4000},
                        )
                    )
                continue

            if any(w in low_c for w in ("бургер", "меню ☰", "открой меню", "open navigation")) or (
                "☰" in clause
            ):
                presets.append(
                    AtomicActionPreset(
                        preset_id=f"op_burger_{idx}",
                        kind="open_navigation_drawer",
                        intent="open_navigation",
                        title_ru="Открыть бургер-меню ☰ (совет оператора)",
                        service_domain=dom,
                        unlocks_capabilities=["nav_drawer_open"],
                        params={"target_text": "☰", "timeout_ms": 4000},
                    )
                )
                continue

            quoted = _QUOTED_TARGET_RE.findall(clause)
            id_m = _ID_REF_RE.search(clause)
            if any(w in low_c for w in ("селектор", "используй поле", "поле id=")) and (
                id_m is not None or quoted
            ):
                if id_m is not None:
                    validated_patch = {"resource_id": id_m.group(1)}
                elif quoted:
                    validated_patch = {"text_contains": quoted[0]}
                continue

            if quoted:
                target_lbl = quoted[0].strip()
                p_params: dict[str, Any] = {"target_text": target_lbl, "timeout_ms": 4000}
                if id_m is not None:
                    p_params["resource_id"] = id_m.group(1)
                presets.append(
                    AtomicActionPreset(
                        preset_id=f"op_tap_{idx}",
                        kind="find_and_tap",
                        intent="operator_prerequisite_tap",
                        title_ru=f"Нажать «{target_lbl}» (совет оператора)",
                        service_domain=dom,
                        params=p_params,
                    )
                )
                continue

            if id_m is not None:
                rid_val = id_m.group(1)
                presets.append(
                    AtomicActionPreset(
                        preset_id=f"op_tap_id_{idx}",
                        kind="find_and_tap",
                        intent="operator_prerequisite_tap",
                        title_ru=f"Нажать id={rid_val} (совет оператора)",
                        service_domain=dom,
                        params={"resource_id": rid_val, "timeout_ms": 4000},
                    )
                )
                continue

            verb_m = _TAP_AFTER_VERB_RE.search(clause)
            if verb_m is not None:
                tail_lbl = verb_m.group(1).strip(" «»\"'.,")
                if tail_lbl:
                    presets.append(
                        AtomicActionPreset(
                            preset_id=f"op_tap_tail_{idx}",
                            kind="find_and_tap",
                            intent="operator_prerequisite_tap",
                            title_ru=f"Нажать «{tail_lbl}» (совет оператора)",
                            service_domain=dom,
                            params={"target_text": tail_lbl, "timeout_ms": 4000},
                        )
                    )

    return CompiledOperatorGuidance(
        raw_guidance_ru=cleaned,
        blocked_security_widget=False,
        prerequisite_presets=presets,
        patched_selector=validated_patch,
        swipe_direction=swipe_dir,
        navigate_back=navigate_back,
    )
