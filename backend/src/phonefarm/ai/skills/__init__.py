"""Modular `LLM Skills` Registry (`LlmSkillsRegistry`, `Track 21`) providing structured,
versioned reasoning skills injected into PhoneFarm's Tier-2 Pre-Check Rebuilder,
Closed-Loop Supervisor Advisor, and Conversational Scenario Architect (`v3.0`).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

LlmSkillTargetKind = Literal[
    "precheck_rebuilder",
    "supervisor_advisor",
    "scenario_architect",
    "all",
]


class LlmSkillSpec(BaseModel):
    """Declarative specification of a reusable PhoneFarm LLM reasoning skill."""

    model_config = ConfigDict(extra="forbid")

    skill_id: str = Field(min_length=1)
    code: str = Field(min_length=1)
    title_ru: str = Field(min_length=1)
    targets: list[LlmSkillTargetKind] = Field(default_factory=list)
    directives: list[str] = Field(default_factory=list)
    examples: list[str] = Field(default_factory=list)


def _build_default_llm_skills() -> list[LlmSkillSpec]:
    return [
        LlmSkillSpec(
            skill_id="mobile_burger_and_hidden_nav",
            code="SKILL_01",
            title_ru="Поиск скрытой мобильной навигации, бургер-меню ☰ и ожидание boot-экранов",
            targets=["precheck_rebuilder", "supervisor_advisor", "scenario_architect"],
            directives=[
                (
                    "On mobile web viewports (e.g. `nordelvpn.com`), top header links like "
                    "`Sign in` and `Create account` are hidden behind a collapsed burger/drawer "
                    "toggle (`☰`, `aria-label='Open navigation'`, `Menu`, `menu-toggle`)."
                ),
                (
                    "Always wait out `data-page-boot` / splash preloaders before inspecting DOM, "
                    "and check whether the drawer is ALREADY open before tapping `☰` so you never "
                    "toggle an open drawer shut."
                ),
            ],
            examples=[
                "Landing `nordelvpn.com` -> `open_navigation_drawer` (`☰`) -> `Create account`",
            ],
        ),
        LlmSkillSpec(
            skill_id="step_precheck_and_screen_grounding",
            code="SKILL_02",
            title_ru="Пошаговая перепроверка слепка экрана ПЕРЕД каждым действием",
            targets=["precheck_rebuilder", "supervisor_advisor"],
            directives=[
                (
                    "Before every step, answer 4 grounding questions against the live snapshot: "
                    "(1) Is this step still needed or already satisfied on screen? "
                    "(2) Is the target element visible right now? "
                    "(3) If missing, which parent action in `ServiceActionTree` unlocks it? "
                    "(4) Which minimal `AtomicActionPreset` JSON chain must be spliced in?"
                ),
                (
                    "NEVER silently skip `optional: true` form inputs when 0 editable form fields "
                    "are open on screen — missing form fields on a landing page mean navigation "
                    "to the form has not happened yet!"
                ),
            ],
        ),
        LlmSkillSpec(
            skill_id="causal_action_tree_traversal",
            code="SKILL_03",
            title_ru="Причинно-следственное Дерево Действий (`ServiceActionTree`)",
            targets=["precheck_rebuilder", "supervisor_advisor", "scenario_architect"],
            directives=[
                (
                    "Treat every service as a Causal `ServiceActionTree`: each parent action "
                    "unlocks child actions that are otherwise hidden/locked (`locked: true`)."
                ),
                (
                    "You CANNOT tap `Sign in` or `Create account` until parent action "
                    "`open_navigation_drawer` (`☰`) unlocks `nav_drawer`; you CANNOT tap "
                    "`Account Dashboard` tabs (`Overview & Profile`, `Subscription & Plan`, "
                    "`VPN Key`, `Security`, `Sign Out`) until auth form submission unlocks "
                    "`account_dashboard`."
                ),
            ],
        ),
        LlmSkillSpec(
            skill_id="universal_form_anatomy",
            code="SKILL_04",
            title_ru="Универсальная анатомия любых веб-форм без привязки к CMS и HTML id",
            targets=["precheck_rebuilder", "supervisor_advisor", "scenario_architect"],
            directives=[
                (
                    "All login and registration forms share the same semantic anatomy regardless "
                    "of CMS/SPA: match ID-less `<input>` (`EditText`) and checkboxes "
                    "by adjacent `<label>` text, `placeholder` (e.g. `you@example.com`, `Alex`), "
                    "and hyphenated IDs like `password-confirmation`."
                ),
                (
                    "Strictly distinguish primary form `Submit` (`Sign In ↗`, `Create Account ↗`) "
                    "from OAuth distractors (`Continue with Google/Apple`) and password visibility "
                    "toggles (`Show` / `Hide`)."
                ),
            ],
        ),
        LlmSkillSpec(
            skill_id="preset_and_map_self_learning",
            code="SKILL_05",
            title_ru="Самообучение по JSON-пресетам и 2-фазной Карте Слепков в PostgreSQL",
            targets=["precheck_rebuilder", "supervisor_advisor", "scenario_architect"],
            directives=[
                (
                    "Reuse verified `AtomicActionPreset` items from PostgreSQL `ActionPresetVault` "
                    "and causal routes from `ServiceMapStore` (`1st run: recon_first_run -> "
                    "2nd+ runs: fast_mapped_run`)."
                ),
                (
                    "Consult `experience_memory`: reuse `verified_successes`, NEVER repeat any "
                    "selector in `forbidden_failures`, and preserve monotonic improvement."
                ),
            ],
        ),
        LlmSkillSpec(
            skill_id="safety_hitl_interlock",
            code="SKILL_06",
            title_ru="Безусловный защитный шлюз безопасности (Safety & HITL Interlock)",
            targets=["precheck_rebuilder", "supervisor_advisor", "scenario_architect"],
            directives=[
                (
                    "NEVER click, solve, compute, wait out, or bypass CAPTCHA, reCAPTCHA, "
                    "hCaptcha, Cloudflare Turnstile, Altcha, anti-bot gates, or 2FA challenges."
                ),
                (
                    "Whenever a security challenge appears, immediately route to `operator_gate` "
                    "(`pause_for_operator` / `escalate_human`) for human-in-the-loop completion."
                ),
            ],
        ),
    ]


class LlmSkillsRegistry:
    """Registry of modular `LLM Skills` rendered into PhoneFarm v3.0 system prompts."""

    def __init__(self, skills: list[LlmSkillSpec] | None = None) -> None:
        items = skills if skills is not None else _build_default_llm_skills()
        self._skills: list[LlmSkillSpec] = list(items)
        self._by_id: dict[str, LlmSkillSpec] = {s.skill_id: s for s in self._skills}

    @classmethod
    def load_default(cls) -> LlmSkillsRegistry:
        return cls(_build_default_llm_skills())

    def list_skills(self, target: LlmSkillTargetKind | None = None) -> list[LlmSkillSpec]:
        if target is None or target == "all":
            return list(self._skills)
        return [s for s in self._skills if target in s.targets or "all" in s.targets]

    def get_skill(self, skill_id: str) -> LlmSkillSpec | None:
        return self._by_id.get(skill_id)

    def render_prompt_section(self, target: LlmSkillTargetKind = "all") -> str:
        selected = self.list_skills(target)
        lines: list[str] = ["=== ACTIVE LLM SKILLS (PhoneFarm v3.0) ==="]
        for sk in selected:
            lines.append(f"[{sk.code} · {sk.skill_id}] {sk.title_ru}:")
            for directive in sk.directives:
                lines.append(f"  - {directive}")
        return "\n".join(lines)


__all__ = ["LlmSkillSpec", "LlmSkillTargetKind", "LlmSkillsRegistry"]
