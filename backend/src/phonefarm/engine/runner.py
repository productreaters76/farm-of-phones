"""ScenarioRunner FSM executing Scenario DSL v1/v1.1 steps with UI + OCR hybrid resolution."""

from __future__ import annotations

import asyncio
import time
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from phonefarm.dal.base import DeviceDriver
from phonefarm.dal.registry import DeviceRegistry
from phonefarm.domain.pfdp import UiNode
from phonefarm.domain.scenario import (
    AssertElementStep,
    ElementSelector,
    HumanSwipeStep,
    HumanTapStep,
    HumanTypeStep,
    LaunchAppStep,
    PauseForOperatorStep,
    PressKeyStep,
    ScenarioDefinition,
    ScenarioStep,
    WaitForElementStep,
    render_template,
)
from phonefarm.motorics.synthesizer import HumanMotoricsSynthesizer
from phonefarm.vision.ocr import LocalPfvfOcrEngine, OcrEngine

RunStatus = Literal[
    "running",
    "paused",
    "paused_operator",
    "completed",
    "failed",
    "stopped",
]


class RunLogEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timestamp_ms: int
    level: Literal["info", "success", "warning", "error"]
    step_id: str | None = None
    message: str


class RunState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    device_id: str
    scenario_id: str
    scenario_name: str
    status: RunStatus
    current_step_index: int = 0
    total_steps: int
    current_step_id: str | None = None
    started_at_ms: int
    finished_at_ms: int | None = None
    error_message: str | None = None
    variables: dict[str, str] = Field(default_factory=dict)
    logs: list[RunLogEntry] = Field(default_factory=list)


class _ActiveRunContext:
    def __init__(
        self,
        *,
        state: RunState,
        driver: DeviceDriver,
        scenario: ScenarioDefinition,
        registry: DeviceRegistry,
        ocr_engine: OcrEngine,
        delay_scale: float,
    ) -> None:
        self.state = state
        self.driver = driver
        self.scenario = scenario
        self.registry = registry
        self.ocr_engine = ocr_engine
        self.delay_scale = max(0.0, delay_scale)
        self.synth = HumanMotoricsSynthesizer(profile=scenario.human_profile)
        self.resume_event = asyncio.Event()
        self.resume_event.set()
        self.stop_requested = False
        self.done_event = asyncio.Event()
        self.task: asyncio.Task[None] | None = None

    def add_log(
        self,
        level: Literal["info", "success", "warning", "error"],
        message: str,
        step_id: str | None = None,
    ) -> None:
        entry = RunLogEntry(
            timestamp_ms=int(time.time() * 1000),
            level=level,
            step_id=step_id,
            message=message,
        )
        self.state.logs.append(entry)
        self.registry.publish_event(
            {
                "event": "run.log",
                "run_id": self.state.run_id,
                "device_id": self.state.device_id,
                "entry": entry.model_dump(),
            }
        )

    def broadcast_status(self) -> None:
        self.registry.publish_event(
            {
                "event": "run.status",
                "run_id": self.state.run_id,
                "device_id": self.state.device_id,
                "status": self.state.status,
                "current_step_index": self.state.current_step_index,
                "total_steps": self.state.total_steps,
                "current_step_id": self.state.current_step_id,
                "error_message": self.state.error_message,
            }
        )

    async def checkpoint(self) -> None:
        if self.stop_requested:
            raise asyncio.CancelledError("Stopped by operator")
        await self.resume_event.wait()
        if self.stop_requested:
            raise asyncio.CancelledError("Stopped by operator")

    async def scaled_sleep_ms(self, duration_ms: int) -> None:
        if self.delay_scale <= 0.0 or duration_ms <= 0:
            return
        await asyncio.sleep((duration_ms * self.delay_scale) / 1000.0)

    async def wait_for_element(
        self,
        selector: ElementSelector,
        timeout_ms: int,
        step_id: str,
    ) -> UiNode:
        rendered = selector.render(self.state.variables)
        deadline = time.monotonic() + (timeout_ms / 1000.0)
        poll_sec = 0.015 if self.delay_scale <= 0.0 else min(0.20, max(0.05, timeout_ms / 4000.0))

        while True:
            await self.checkpoint()
            hierarchy = await self.driver.request_hierarchy()
            for node in hierarchy.nodes:
                if rendered.matches(node):
                    return node

            if rendered.uses_ocr() and self.driver.latest_frame is not None:
                ocr_blocks = self.ocr_engine.extract_text_blocks(self.driver.latest_frame)
                for idx, block in enumerate(ocr_blocks):
                    if rendered.matches_ocr_text(block.text):
                        return UiNode(
                            node_id=f"ocr_{idx}",
                            class_name="vision.OcrTextBlock",
                            text=block.text,
                            clickable=True,
                            bounds=block.bounds,
                        )

            if time.monotonic() >= deadline:
                raise TimeoutError(
                    f"Элемент не найден за {timeout_ms} мс ({rendered.describe_ru()}) "
                    f"на шаге «{step_id}»"
                )
            await asyncio.sleep(poll_sec)

    async def _resolve_or_skip_optional(
        self,
        *,
        selector: ElementSelector,
        timeout_ms: int,
        step_id: str,
        optional: bool,
        idx: int,
    ) -> UiNode | None:
        try:
            return await self.wait_for_element(selector, timeout_ms, step_id)
        except TimeoutError:
            if optional:
                self.add_log(
                    "info",
                    f"[{idx + 1}/{self.state.total_steps}] Опциональный шаг «{step_id}» пропущен "
                    f"(элемент не появился за {timeout_ms} мс)",
                    step_id,
                )
                return None
            raise

    async def execute_step(self, idx: int, step: ScenarioStep) -> None:
        await self.checkpoint()
        t0 = time.monotonic()
        self.state.current_step_index = idx
        self.state.current_step_id = step.id

        self.registry.publish_event(
            {
                "event": "run.step.started",
                "run_id": self.state.run_id,
                "device_id": self.state.device_id,
                "step_index": idx + 1,
                "total_steps": self.state.total_steps,
                "step_id": step.id,
                "action": step.action,
            }
        )

        if isinstance(step, LaunchAppStep):
            pkg = render_template(step.package, self.state.variables)
            hint = render_template(step.screen_hint, self.state.variables) if step.screen_hint else ""
            self.add_log("info", f"[{idx + 1}/{self.state.total_steps}] Запуск приложения {pkg}", step.id)
            await self.driver.launch_app(pkg, hint)
            await self.scaled_sleep_ms(self.synth.compute_reading_pause_ms())

        elif isinstance(step, WaitForElementStep):
            sel_desc = step.selector.render(self.state.variables).describe_ru()
            self.add_log("info", f"[{idx + 1}/{self.state.total_steps}] Ожидание элемента ({sel_desc})", step.id)
            await self._resolve_or_skip_optional(
                selector=step.selector,
                timeout_ms=step.timeout_ms,
                step_id=step.id,
                optional=step.optional,
                idx=idx,
            )

        elif isinstance(step, HumanTapStep):
            node = await self._resolve_or_skip_optional(
                selector=step.selector,
                timeout_ms=step.timeout_ms,
                step_id=step.id,
                optional=step.optional,
                idx=idx,
            )
            if node is not None:
                fitts_ms = self.synth.compute_fitts_delay_ms(target=node.bounds)
                await self.scaled_sleep_ms(fitts_ms)
                await self.checkpoint()

                touch_cmd = self.synth.synthesize_tap(node.bounds)
                pt0 = touch_cmd.points[0]
                self.registry.publish_event(
                    {
                        "event": "run.step.motorics",
                        "run_id": self.state.run_id,
                        "device_id": self.state.device_id,
                        "step_id": step.id,
                        "gesture_kind": "tap",
                        "fitts_delay_ms": fitts_ms,
                        "target_bounds": node.bounds.model_dump(),
                        "points": [p.model_dump() for p in touch_cmd.points],
                    }
                )
                self.add_log(
                    "info",
                    f"[{idx + 1}/{self.state.total_steps}] Живое касание «{node.text or step.id}» "
                    f"в ({pt0.x:.0f}, {pt0.y:.0f}), реакция Фиттса {fitts_ms} мс",
                    step.id,
                )
                await self.driver.send_touch_path(touch_cmd)

        elif isinstance(step, HumanTypeStep):
            node = await self._resolve_or_skip_optional(
                selector=step.selector,
                timeout_ms=step.timeout_ms,
                step_id=step.id,
                optional=step.optional,
                idx=idx,
            )
            if node is not None:
                fitts_ms = self.synth.compute_fitts_delay_ms(target=node.bounds)
                await self.scaled_sleep_ms(fitts_ms)
                await self.checkpoint()

                focus_tap = self.synth.synthesize_tap(node.bounds)
                self.registry.publish_event(
                    {
                        "event": "run.step.motorics",
                        "run_id": self.state.run_id,
                        "device_id": self.state.device_id,
                        "step_id": step.id,
                        "gesture_kind": "tap",
                        "fitts_delay_ms": fitts_ms,
                        "target_bounds": node.bounds.model_dump(),
                        "points": [p.model_dump() for p in focus_tap.points],
                    }
                )
                await self.driver.send_touch_path(focus_tap)
                await self.scaled_sleep_ms(140)
                await self.checkpoint()

                rendered_text = render_template(step.text, self.state.variables)
                type_cmd = self.synth.synthesize_typing(rendered_text)
                is_secret = "pass" in (step.selector.resource_id or "").lower()
                preview = "•" * len(rendered_text) if is_secret else rendered_text
                self.add_log(
                    "info",
                    f"[{idx + 1}/{self.state.total_steps}] Посимвольный ввод «{preview}» "
                    f"({len(type_cmd.keystrokes)} нажатий)",
                    step.id,
                )
                await self.driver.send_type_sequence(type_cmd)

        elif isinstance(step, HumanSwipeStep):
            read_ms = self.synth.compute_reading_pause_ms()
            await self.scaled_sleep_ms(read_ms)
            await self.checkpoint()

            swipe_cmd = self.synth.synthesize_swipe(
                screen=self.driver.info.screen,
                direction=step.direction,
                distance_ratio=step.distance_ratio,
            )
            self.registry.publish_event(
                {
                    "event": "run.step.motorics",
                    "run_id": self.state.run_id,
                    "device_id": self.state.device_id,
                    "step_id": step.id,
                    "gesture_kind": "swipe",
                    "fitts_delay_ms": read_ms,
                    "target_bounds": None,
                    "points": [p.model_dump() for p in swipe_cmd.points],
                }
            )
            self.add_log(
                "info",
                f"[{idx + 1}/{self.state.total_steps}] Плавный свайп Безье ({step.direction}, "
                f"{len(swipe_cmd.points)} точек)",
                step.id,
            )
            await self.driver.send_touch_path(swipe_cmd)

        elif isinstance(step, PressKeyStep):
            pause_ms = self.synth.compute_reading_pause_ms()
            await self.scaled_sleep_ms(pause_ms)
            await self.checkpoint()
            self.add_log(
                "info",
                f"[{idx + 1}/{self.state.total_steps}] Нажатие системной клавиши «{step.key}»",
                step.id,
            )
            await self.driver.press_key(step.key)

        elif isinstance(step, AssertElementStep):
            node = await self._resolve_or_skip_optional(
                selector=step.selector,
                timeout_ms=step.timeout_ms,
                step_id=step.id,
                optional=step.optional,
                idx=idx,
            )
            if node is not None:
                self.add_log(
                    "success",
                    f"[{idx + 1}/{self.state.total_steps}] Проверка пройдена: найден элемент «{node.text or node.node_id}»",
                    step.id,
                )

        elif isinstance(step, PauseForOperatorStep):
            msg = render_template(step.message, self.state.variables)
            self.state.status = "paused_operator"
            self.resume_event.clear()
            self.add_log("warning", f"[{idx + 1}/{self.state.total_steps}] Пауза для оператора: {msg}", step.id)
            self.broadcast_status()
            await self.checkpoint()

        dur_ms = int((time.monotonic() - t0) * 1000)
        self.registry.publish_event(
            {
                "event": "run.step.completed",
                "run_id": self.state.run_id,
                "device_id": self.state.device_id,
                "step_index": idx + 1,
                "total_steps": self.state.total_steps,
                "step_id": step.id,
                "duration_ms": dur_ms,
            }
        )

    async def run(self) -> None:
        self.add_log(
            "info",
            f"Запущен сценарий «{self.scenario.name}» на устройстве {self.driver.device_id}",
        )
        self.broadcast_status()
        try:
            for idx, step in enumerate(self.scenario.steps):
                await self.execute_step(idx, step)

            self.state.current_step_index = self.state.total_steps
            self.state.status = "completed"
            self.state.finished_at_ms = int(time.time() * 1000)
            self.add_log("success", f"Сценарий «{self.scenario.name}» успешно выполнен!")
            self.broadcast_status()
        except asyncio.CancelledError:
            self.state.status = "stopped"
            self.state.finished_at_ms = int(time.time() * 1000)
            self.add_log("warning", "Выполнение сценария остановлено оператором.")
            self.broadcast_status()
        except Exception as exc:
            self.state.status = "failed"
            self.state.error_message = str(exc)
            self.state.finished_at_ms = int(time.time() * 1000)
            self.add_log("error", f"Ошибка выполнения: {exc}", self.state.current_step_id)
            self.broadcast_status()
        finally:
            self.done_event.set()


class RunManager:
    """Coordinates active and historical scenario executions across devices."""

    def __init__(
        self,
        registry: DeviceRegistry,
        ocr_engine: OcrEngine | None = None,
    ) -> None:
        self._registry = registry
        self._ocr_engine: OcrEngine = ocr_engine or LocalPfvfOcrEngine()
        self._runs: dict[str, _ActiveRunContext] = {}
        self._device_active_run: dict[str, str] = {}

    def get_run(self, run_id: str) -> RunState | None:
        ctx = self._runs.get(run_id)
        return ctx.state if ctx is not None else None

    def list_runs(self) -> list[RunState]:
        return [ctx.state for ctx in reversed(list(self._runs.values()))]

    async def start_run(
        self,
        *,
        device_id: str,
        scenario: ScenarioDefinition,
        variables: dict[str, str] | None = None,
        delay_scale: float = 1.0,
    ) -> RunState:
        driver = self._registry.get(device_id)
        if driver is None:
            raise KeyError(f"Устройство «{device_id}» не найдено или отключено")

        existing_run_id = self._device_active_run.get(device_id)
        if existing_run_id is not None:
            existing_ctx = self._runs.get(existing_run_id)
            if existing_ctx is not None and not existing_ctx.done_event.is_set():
                raise RuntimeError(
                    f"На устройстве «{device_id}» уже выполняется сценарий ({existing_run_id})"
                )

        merged_vars = dict(scenario.variables)
        if variables:
            for k, v in variables.items():
                merged_vars[k] = str(v)

        run_id = str(uuid.uuid4())
        state = RunState(
            run_id=run_id,
            device_id=device_id,
            scenario_id=scenario.id,
            scenario_name=scenario.name,
            status="running",
            current_step_index=0,
            total_steps=len(scenario.steps),
            started_at_ms=int(time.time() * 1000),
            variables=merged_vars,
        )
        ctx = _ActiveRunContext(
            state=state,
            driver=driver,
            scenario=scenario,
            registry=self._registry,
            ocr_engine=self._ocr_engine,
            delay_scale=delay_scale,
        )
        self._runs[run_id] = ctx
        self._device_active_run[device_id] = run_id

        async def _supervised() -> None:
            try:
                await ctx.run()
            finally:
                if self._device_active_run.get(device_id) == run_id:
                    self._device_active_run.pop(device_id, None)

        ctx.task = asyncio.create_task(_supervised())
        return state

    async def pause_run(self, run_id: str) -> RunState:
        ctx = self._runs.get(run_id)
        if ctx is None:
            raise KeyError(f"Запуск «{run_id}» не найден")
        if ctx.state.status == "running":
            ctx.resume_event.clear()
            ctx.state.status = "paused"
            ctx.add_log("warning", "Выполнение поставлено на паузу оператором.")
            ctx.broadcast_status()
        return ctx.state

    async def resume_run(self, run_id: str) -> RunState:
        ctx = self._runs.get(run_id)
        if ctx is None:
            raise KeyError(f"Запуск «{run_id}» не найден")
        if ctx.state.status in ("paused", "paused_operator"):
            ctx.state.status = "running"
            ctx.add_log("info", "Выполнение продолжено оператором.")
            ctx.broadcast_status()
            ctx.resume_event.set()
        return ctx.state

    async def stop_run(self, run_id: str) -> RunState:
        ctx = self._runs.get(run_id)
        if ctx is None:
            raise KeyError(f"Запуск «{run_id}» не найден")
        if not ctx.done_event.is_set():
            ctx.stop_requested = True
            ctx.resume_event.set()
            if ctx.task is not None:
                ctx.task.cancel()
            await asyncio.wait_for(ctx.done_event.wait(), timeout=3.0)
        return ctx.state

    async def wait_for_run(self, run_id: str, timeout_sec: float = 30.0) -> RunState:
        ctx = self._runs.get(run_id)
        if ctx is None:
            raise KeyError(f"Запуск «{run_id}» не найден")
        await asyncio.wait_for(ctx.done_event.wait(), timeout=timeout_sec)
        return ctx.state
