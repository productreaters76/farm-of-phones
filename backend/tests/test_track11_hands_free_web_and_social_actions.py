"""TDD tests for Task 4 (Track 11):
Hands-Free Web & Social Interaction Blocks (`hands_free_web_actions`):
1. `feed_scroll_and_read` -> natural Bezier feed scrolling + topic focus verification.
2. `leave_like` -> taps Like + idempotent skip when already liked (`Liked` / `Вам нравится`).
3. `leave_reaction` -> leaves arbitrary reaction (`🔥`, `❤️`, `👏`) directly or via biometric
   `human_long_press` reaction-picker popup.
4. `write_and_post_comment` -> types comment via Gboard (`verify_text_applied=True`), auto-fills
   WordPress guest `#author` / `#email` from `EntityVaultDB`, submits `#submit`, verifies posted
   comment / moderation notice, and hands off anti-spam challenges cleanly to `paused_operator`.
5. `ParallelSocialActionsCalibrationEngine` -> runs 3 diverse sites in 3 parallel OS processes
   over strictly 10 closed-loop self-learning iterations with `LlmExperienceStore` and
   `MonotonicImprovementRatchet` converging monotonically to `1.0` (`3/3`).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from phonefarm.ai.experience import LlmExperienceStore
from phonefarm.ai.modules import RuntimeModuleController
from phonefarm.config import CoreSettings
from phonefarm.dal.base import DeviceDriver
from phonefarm.dal.registry import DeviceRegistry
from phonefarm.domain.entity_vault import EntityVaultDB, OnboardingPersona
from phonefarm.domain.pfdp import (
    AckResponsePayload,
    DeviceHelloPayload,
    ScreenHierarchyPayload,
    ScreenInfo,
    SystemKeyName,
    TouchPathCommandPayload,
    TypeSequenceCommandPayload,
    UiBounds,
    UiNode,
)
from phonefarm.domain.service_blocks import (
    BlockCompileRequest,
    JsonBlockCatalog,
    PipelineBlock,
    ServiceRegistry,
    compile_block_pipeline,
)
from phonefarm.domain.social_interaction_blocks import build_hands_free_social_action_steps
from phonefarm.engine.incidents import IncidentStore
from phonefarm.engine.runner import RunManager
from phonefarm.engine.social_calibration import ParallelSocialActionsCalibrationEngine


def _ack() -> AckResponsePayload:
    return AckResponsePayload(correlation_id="ack-11", status="ok", duration_ms=2)


class _HandsFreeSocialMockDriver(DeviceDriver):
    def __init__(self, device_id: str = "pixel10a-social") -> None:
        hello = DeviceHelloPayload(
            model="Pixel 10a",
            android_version="17",
            screen=ScreenInfo(width=1080, height=2424, density_dpi=420),
            capabilities=["uinput_native", "uinput_touch", "gboard_uinput_tap", "ui_hierarchy"],
            root_provider="KernelSU-Next+SUSFS",
            battery_level=86,
            current_package="com.android.chrome",
        )
        super().__init__(device_id=device_id, driver_kind="physical", hello=hello)
        self.scroll_count: int = 0
        self.liked: bool = False
        self.picker_open: bool = False
        self.selected_reaction: str = ""
        self.comment_val: str = ""
        self.author_val: str = ""
        self.email_val: str = ""
        self.comment_published: bool = False
        self.typed_texts: list[str] = []
        self.like_taps: int = 0

    def _build_nodes(self) -> list[UiNode]:
        nodes: list[UiNode] = [
            UiNode(
                node_id="url",
                class_name="android.widget.EditText",
                resource_id="com.android.chrome:id/url_bar",
                text="https://accessible-tech-blog.org/2026/ai-hands-free/",
                bounds=UiBounds(left=80, top=72, right=1000, bottom=148),
            ),
            UiNode(
                node_id="hdr",
                class_name="android.widget.TextView",
                text="Лента доступных технологий",
                bounds=UiBounds(left=80, top=180, right=1000, bottom=250),
            ),
        ]
        if self.scroll_count >= 1:
            nodes.extend(
                [
                    UiNode(
                        node_id="post_topic",
                        class_name="android.widget.TextView",
                        text="Голосовой и AI-помощник для управления смартфоном без рук",
                        bounds=UiBounds(left=80, top=280, right=1000, bottom=380),
                    ),
                    UiNode(
                        node_id="like_btn",
                        class_name="android.widget.Button",
                        resource_id="post-like-button",
                        text="Вам нравится (1)" if self.liked else "Нравится",
                        clickable=True,
                        bounds=UiBounds(left=80, top=420, right=380, bottom=510),
                    ),
                    UiNode(
                        node_id="react_trigger",
                        class_name="android.widget.Button",
                        resource_id="post-reaction-trigger",
                        text=f"Реакция {self.selected_reaction}".strip()
                        if self.selected_reaction
                        else "Добавить реакцию",
                        clickable=True,
                        bounds=UiBounds(left=410, top=420, right=780, bottom=510),
                    ),
                ]
            )
            if self.picker_open:
                nodes.append(
                    UiNode(
                        node_id="emoji_fire",
                        class_name="android.widget.Button",
                        resource_id="reaction-chip-fire",
                        text="🔥",
                        content_desc="Реакция 🔥",
                        clickable=True,
                        bounds=UiBounds(left=420, top=320, right=530, bottom=410),
                    )
                )
            nodes.extend(
                [
                    UiNode(
                        node_id="c_box",
                        class_name="android.widget.EditText",
                        resource_id="comment",
                        content_desc="Комментарий",
                        text=self.comment_val,
                        editable=True,
                        clickable=True,
                        bounds=UiBounds(left=80, top=560, right=1000, bottom=700),
                    ),
                    UiNode(
                        node_id="c_author",
                        class_name="android.widget.EditText",
                        resource_id="author",
                        content_desc="Имя",
                        text=self.author_val,
                        editable=True,
                        clickable=True,
                        bounds=UiBounds(left=80, top=730, right=1000, bottom=820),
                    ),
                    UiNode(
                        node_id="c_email",
                        class_name="android.widget.EditText",
                        resource_id="email",
                        content_desc="Email",
                        text=self.email_val,
                        editable=True,
                        clickable=True,
                        bounds=UiBounds(left=80, top=840, right=1000, bottom=930),
                    ),
                    UiNode(
                        node_id="c_sub",
                        class_name="android.widget.Button",
                        resource_id="submit",
                        text="Отправить комментарий",
                        clickable=True,
                        bounds=UiBounds(left=80, top=970, right=620, bottom=1080),
                    ),
                ]
            )
        if self.comment_published:
            nodes.append(
                UiNode(
                    node_id="c_published",
                    class_name="android.widget.TextView",
                    resource_id="published-comment-body",
                    text=f"Опубликовано: {self.comment_val}",
                    bounds=UiBounds(left=80, top=1120, right=1000, bottom=1240),
                )
            )
        return nodes

    async def launch_app(self, package: str, screen_hint: str = "") -> AckResponsePayload:
        _ = (package, screen_hint)
        return _ack()

    async def request_hierarchy(self) -> ScreenHierarchyPayload:
        snap = ScreenHierarchyPayload(
            package_name="com.android.chrome",
            activity_name="org.chromium.chrome.browser.ChromeTabbedActivity",
            nodes=self._build_nodes(),
        )
        self.latest_hierarchy = snap
        return snap

    async def send_touch_path(self, touch_path: TouchPathCommandPayload) -> AckResponsePayload:
        start_pt = touch_path.points[0]
        end_pt = touch_path.points[-1]
        dy = abs(end_pt.y - start_pt.y)
        duration_t = end_pt.t_offset_ms - start_pt.t_offset_ms

        if dy > 180:
            self.scroll_count += 1
            return _ack()

        for node in reversed(self._build_nodes()):
            if not node.clickable:
                continue
            b = node.bounds
            if b.left <= end_pt.x <= b.right and b.top <= end_pt.y <= b.bottom:
                if node.resource_id == "post-like-button":
                    self.like_taps += 1
                    self.liked = not self.liked
                elif node.resource_id == "post-reaction-trigger":
                    if duration_t >= 400 or not self.picker_open:
                        self.picker_open = True
                elif node.resource_id == "reaction-chip-fire":
                    self.selected_reaction = "🔥"
                    self.picker_open = False
                elif node.resource_id == "submit":
                    if self.comment_val:
                        self.comment_published = True
                break
        return _ack()

    async def send_type_sequence(self, sequence: TypeSequenceCommandPayload) -> AckResponsePayload:
        text = "".join(k.char for k in sequence.keystrokes)
        self.typed_texts.append(text)
        if "@" in text:
            self.email_val = text
        elif not self.comment_val:
            self.comment_val = text
        else:
            self.author_val = text
        return _ack()

    async def press_key(self, key: SystemKeyName) -> AckResponsePayload:
        _ = key
        return _ack()

    async def reset_state(self) -> AckResponsePayload:
        return _ack()

    async def close(self) -> None:
        return None


@pytest.mark.asyncio
async def test_hands_free_full_pipeline_scroll_like_reaction_and_comment(tmp_path: Path) -> None:
    assert callable(build_hands_free_social_action_steps)
    vault = EntityVaultDB(
        tmp_path / "entities_11.db",
        domain_profiles_path=tmp_path / "profiles_11.json",
    )
    vault.prepare_onboarding_credentials(
        device_id="pixel10a-social",
        service_domain="google.com",
        persona=OnboardingPersona(
            first_name="Алексей",
            last_name="Смирнов",
            username_seed="alexey.handsfree",
        ),
    )

    block_cat = JsonBlockCatalog.load_default()
    assert block_cat.get_block("hands_free_web_actions") is not None

    svc_reg = ServiceRegistry.load_default()
    comment_msg = "Отличная статья про управление без рук с помощью AI!"
    compiled = compile_block_pipeline(
        BlockCompileRequest(
            id="hands_free_social_chain",
            name="Hands-Free: Скролл + Лайк + Реакция + Комментарий",
            blocks=[
                PipelineBlock(
                    block_id="hf_scroll",
                    kind="service_action",
                    service_id="hands_free_web_actions",
                    action_id="feed_scroll_and_read",
                    params={
                        "target_url": "https://accessible-tech-blog.org/2026/ai-hands-free/",
                        "scroll_swipes": "2",
                        "direction": "up",
                        "focus_topic": "без рук",
                    },
                ),
                PipelineBlock(
                    block_id="hf_like",
                    kind="service_action",
                    service_id="hands_free_web_actions",
                    action_id="leave_like",
                    params={
                        "target_url": "current",
                        "target_hint": "Нравится",
                    },
                ),
                # Second `leave_like` verifies idempotency (must NOT tap again and un-like!)
                PipelineBlock(
                    block_id="hf_like_idempotent",
                    kind="service_action",
                    service_id="hands_free_web_actions",
                    action_id="leave_like",
                    params={
                        "target_url": "current",
                        "target_hint": "Нравится",
                    },
                ),
                PipelineBlock(
                    block_id="hf_react",
                    kind="service_action",
                    service_id="hands_free_web_actions",
                    action_id="leave_reaction",
                    params={
                        "target_url": "current",
                        "reaction": "🔥",
                    },
                ),
                PipelineBlock(
                    block_id="hf_comment",
                    kind="service_action",
                    service_id="hands_free_web_actions",
                    action_id="write_and_post_comment",
                    params={
                        "target_url": "current",
                        "comment_text": comment_msg,
                        "author_name": "Алексей Смирнов",
                        "author_email": "auto",
                    },
                ),
            ],
        ),
        registry=svc_reg,
        entity_vault=vault,
    )

    reg = DeviceRegistry()
    driver = _HandsFreeSocialMockDriver()
    reg.register(driver)

    manager = RunManager(
        registry=reg,
        incident_store=IncidentStore(),
        module_controller=RuntimeModuleController.from_settings(CoreSettings()),
        entity_vault=vault,
        delay_scale=0.0,
    )
    run = await manager.start_run(driver.device_id, compiled.scenario)
    done = await manager.wait_for_run(run.run_id, timeout_sec=6.0)
    assert done.status == "completed"
    assert driver.scroll_count >= 1
    assert driver.liked is True
    assert driver.like_taps == 1  # Idempotent second like block skipped cleanly!
    assert driver.selected_reaction == "🔥"
    assert driver.comment_published is True
    assert driver.comment_val == comment_msg
    assert driver.email_val == "alexey.handsfree@gmail.com"
    vault.close()


@pytest.mark.asyncio
async def test_parallel_3sites_social_actions_10_iterations_monotonic(tmp_path: Path) -> None:
    class _OfflineSocialAiClient:
        async def complete_json(
            self,
            *,
            system_prompt: str,
            user_prompt: str,
            pfvf_frame: bytes | None = None,
        ) -> dict[str, Any]:
            _ = (system_prompt, user_prompt, pfvf_frame)
            return {"patches": []}

    engine = ParallelSocialActionsCalibrationEngine(
        vault_db_path=tmp_path / "soc_vault.db",
        domain_profiles_path=tmp_path / "soc_profiles.json",
        experience_db_path=tmp_path / "soc_exp.db",
        ai_client=_OfflineSocialAiClient(),
        strict_iterations=10,
        max_workers=3,
    )
    report = await engine.run_calibration()
    assert len(report.iterations) == 10
    assert len(report.distinct_worker_pids) >= 2
    scores = [it.effective_score for it in report.iterations]
    for idx in range(1, len(scores)):
        assert scores[idx] >= scores[idx - 1] - 1e-9
    assert scores[-1] == pytest.approx(1.0)
    assert report.all_services_passed is True

    exp = LlmExperienceStore(tmp_path / "soc_exp.db")
    summary = exp.summary()
    assert summary.total_successes > 0
    assert summary.total_failures > 0
    exp.close()
