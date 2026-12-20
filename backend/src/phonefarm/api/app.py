"""FastAPI application providing REST endpoints, `/ws/device` (PFDP/1.0), and `/ws/dashboard`."""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import json
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from phonefarm.config import CoreSettings
from phonefarm.dal.adb_driver import AdbDeviceDriver
from phonefarm.dal.registry import DeviceRegistry
from phonefarm.dal.ws_driver import PfdpWebSocketDriver
from phonefarm.domain.pfdp import (
    DeviceHelloPayload,
    PfdpEnvelope,
    PfdpMessageType,
    ScreenHierarchyPayload,
    parse_pfdp_payload,
)
from phonefarm.domain.scenario import (
    ScenarioDefinition,
    ScenarioValidationError,
    parse_scenario_text,
)
from phonefarm.engine.runner import RunManager, RunState
from phonefarm.motorics.synthesizer import HumanMotoricsSynthesizer
from phonefarm.vision.ocr import LocalPfvfOcrEngine, OcrEngine


class ScenarioSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    description: str
    variables: dict[str, str]
    step_count: int


class ScenarioDetail(ScenarioSummary):
    raw_text: str
    steps: list[dict[str, Any]]


class ValidateScenarioRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    raw_text: str


class StartRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device_id: str
    scenario_id: str | None = None
    raw_scenario_text: str | None = None
    variables: dict[str, str] = Field(default_factory=dict)
    delay_scale: float = Field(default=1.0, ge=0.0, le=5.0)


class ConnectAdbRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    serial: str = Field(min_length=1)


class ScenarioCatalog:
    """Loads YAML/JSON scenarios from `./scenarios` and stores uploaded runtime scenarios."""

    def __init__(self, scenarios_dir: Path | None = None) -> None:
        self._items: dict[str, tuple[ScenarioDefinition, str]] = {}
        if scenarios_dir is not None and scenarios_dir.is_dir():
            for file_path in sorted(scenarios_dir.glob("*.y*ml")):
                raw = file_path.read_text(encoding="utf-8")
                scen = parse_scenario_text(raw)
                self._items[scen.id] = (scen, raw)
            for file_path in sorted(scenarios_dir.glob("*.json")):
                raw = file_path.read_text(encoding="utf-8")
                scen = parse_scenario_text(raw)
                self._items[scen.id] = (scen, raw)

    def upsert(self, raw_text: str) -> ScenarioDetail:
        scen = parse_scenario_text(raw_text)
        self._items[scen.id] = (scen, raw_text)
        return self._to_detail(scen, raw_text)

    def list_summaries(self) -> list[ScenarioSummary]:
        return [
            ScenarioSummary(
                id=s.id,
                name=s.name,
                description=s.description,
                variables=s.variables,
                step_count=len(s.steps),
            )
            for s, _ in self._items.values()
        ]

    def get(self, scenario_id: str) -> tuple[ScenarioDefinition, str] | None:
        return self._items.get(scenario_id)

    def get_detail(self, scenario_id: str) -> ScenarioDetail | None:
        pair = self._items.get(scenario_id)
        if pair is None:
            return None
        return self._to_detail(pair[0], pair[1])

    @staticmethod
    def _to_detail(scen: ScenarioDefinition, raw: str) -> ScenarioDetail:
        return ScenarioDetail(
            id=scen.id,
            name=scen.name,
            description=scen.description,
            variables=scen.variables,
            step_count=len(scen.steps),
            raw_text=raw,
            steps=[step.model_dump() for step in scen.steps],
        )


def _verify_ws_agent_token(websocket: WebSocket, expected_token: str) -> bool:
    if not expected_token:
        return True
    query_tok = websocket.query_params.get("token", "")
    if query_tok and hmac.compare_digest(query_tok, expected_token):
        return True
    auth_hdr = websocket.headers.get("authorization", "")
    if auth_hdr.lower().startswith("bearer "):
        bearer_tok = auth_hdr[7:].strip()
        if bearer_tok and hmac.compare_digest(bearer_tok, expected_token):
            return True
    return False


def create_app(
    *,
    scenarios_dir: Path | None = None,
    static_dir: Path | None = None,
    settings: CoreSettings | None = None,
    ocr_engine: OcrEngine | None = None,
    lifespan: Any = None,
) -> FastAPI:
    active_settings = settings or CoreSettings.from_env()
    active_ocr: OcrEngine = ocr_engine or LocalPfvfOcrEngine()

    app = FastAPI(
        title="PhoneFarm Orchestrator Core",
        version="0.2.0",
        description="Universal smartphone scenario platform using PFDP/1.0 and Human Motorics",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    registry = DeviceRegistry()
    run_manager = RunManager(registry=registry, ocr_engine=active_ocr)
    catalog = ScenarioCatalog(scenarios_dir=scenarios_dir)
    manual_synth = HumanMotoricsSynthesizer()

    app.state.settings = active_settings
    app.state.registry = registry
    app.state.run_manager = run_manager
    app.state.catalog = catalog
    app.state.ocr_engine = active_ocr

    @app.get("/api/health")
    async def get_health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": "0.2.0",
            "protocol": "PFDP/1.0",
            "node_label": active_settings.node_label,
            "agent_auth_required": bool(active_settings.agent_token),
            "connected_devices": len(registry.list_devices()),
        }

    @app.get("/api/devices")
    async def list_devices() -> list[dict[str, Any]]:
        return [d.model_dump() for d in registry.list_devices()]

    @app.post("/api/devices/adb/connect")
    async def connect_adb_device(req: ConnectAdbRequest) -> dict[str, Any]:
        try:
            driver = await AdbDeviceDriver.connect(serial=req.serial, registry=registry)
        except Exception as exc:
            raise HTTPException(
                status_code=400,
                detail=f"Не удалось подключить ADB-устройство «{req.serial}»: {exc}",
            ) from exc
        registry.register(driver)
        driver.start_screen_polling()
        return driver.to_snapshot().model_dump()

    @app.get("/api/devices/{device_id}/inspect")
    async def inspect_device_screen(
        device_id: str,
        use_cached: bool = False,
    ) -> dict[str, Any]:
        driver = registry.get(device_id)
        if driver is None:
            raise HTTPException(status_code=404, detail=f"Устройство «{device_id}» не найдено")

        hierarchy: ScreenHierarchyPayload
        if use_cached and driver.latest_hierarchy is not None:
            hierarchy = driver.latest_hierarchy
        else:
            try:
                hierarchy = await driver.request_hierarchy()
            except Exception:
                hierarchy = driver.latest_hierarchy or ScreenHierarchyPayload(
                    package_name=driver.info.current_package,
                    nodes=[],
                )

        ocr_blocks = (
            [b.model_dump() for b in active_ocr.extract_text_blocks(driver.latest_frame)]
            if driver.latest_frame is not None
            else []
        )
        return {
            "device_id": device_id,
            "hierarchy": hierarchy.model_dump(),
            "ocr_blocks": ocr_blocks,
        }

    @app.post("/api/devices/{device_id}/reset")
    async def reset_device(device_id: str) -> dict[str, Any]:
        driver = registry.get(device_id)
        if driver is None:
            raise HTTPException(status_code=404, detail=f"Устройство «{device_id}» не найдено")
        ack = await driver.reset_state()
        return {"status": ack.status, "device_id": device_id}

    @app.get("/api/scenarios")
    async def list_scenarios() -> list[ScenarioSummary]:
        return catalog.list_summaries()

    @app.get("/api/scenarios/{scenario_id}")
    async def get_scenario(scenario_id: str) -> ScenarioDetail:
        detail = catalog.get_detail(scenario_id)
        if detail is None:
            raise HTTPException(status_code=404, detail=f"Сценарий «{scenario_id}» не найден")
        return detail

    @app.post("/api/scenarios/validate")
    async def validate_scenario(req: ValidateScenarioRequest) -> dict[str, Any]:
        try:
            scen = parse_scenario_text(req.raw_text)
        except ScenarioValidationError as exc:
            return {
                "valid": False,
                "message": str(exc),
                "errors": exc.errors,
            }
        return {
            "valid": True,
            "message": f"Сценарий «{scen.name}» корректен ({len(scen.steps)} шагов).",
            "scenario": {
                "id": scen.id,
                "name": scen.name,
                "description": scen.description,
                "variables": scen.variables,
                "step_count": len(scen.steps),
            },
        }

    @app.post("/api/scenarios")
    async def upload_scenario(req: ValidateScenarioRequest) -> ScenarioDetail:
        try:
            return catalog.upsert(req.raw_text)
        except ScenarioValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/api/runs")
    async def list_runs() -> list[RunState]:
        return run_manager.list_runs()

    @app.get("/api/runs/{run_id}")
    async def get_run(run_id: str) -> RunState:
        state = run_manager.get_run(run_id)
        if state is None:
            raise HTTPException(status_code=404, detail=f"Запуск «{run_id}» не найден")
        return state

    @app.post("/api/runs")
    async def start_run(req: StartRunRequest) -> RunState:
        scenario: ScenarioDefinition | None = None
        if req.raw_scenario_text and req.raw_scenario_text.strip():
            try:
                scenario = parse_scenario_text(req.raw_scenario_text)
                catalog.upsert(req.raw_scenario_text)
            except ScenarioValidationError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
        elif req.scenario_id:
            pair = catalog.get(req.scenario_id)
            if pair is None:
                raise HTTPException(
                    status_code=404,
                    detail=f"Сценарий «{req.scenario_id}» не найден",
                )
            scenario = pair[0]
        else:
            raise HTTPException(
                status_code=400,
                detail="Необходимо указать scenario_id или raw_scenario_text",
            )

        try:
            return await run_manager.start_run(
                device_id=req.device_id,
                scenario=scenario,
                variables=req.variables,
                delay_scale=req.delay_scale,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/api/runs/{run_id}/pause")
    async def pause_run(run_id: str) -> RunState:
        try:
            return await run_manager.pause_run(run_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/runs/{run_id}/resume")
    async def resume_run(run_id: str) -> RunState:
        try:
            return await run_manager.resume_run(run_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/runs/{run_id}/stop")
    async def stop_run(run_id: str) -> RunState:
        try:
            return await run_manager.stop_run(run_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.websocket("/ws/device")
    async def ws_device_endpoint(websocket: WebSocket) -> None:
        if not _verify_ws_agent_token(websocket, active_settings.agent_token):
            await websocket.close(code=1008)
            return

        await websocket.accept()
        driver: PfdpWebSocketDriver | None = None
        try:
            first_text = await asyncio.wait_for(websocket.receive_text(), timeout=10.0)
            hello_env = PfdpEnvelope.model_validate_json(first_text)
            if hello_env.type != PfdpMessageType.EVENT_DEVICE_HELLO:
                await websocket.close(code=1008)
                return
            hello_payload = parse_pfdp_payload(hello_env)
            if not isinstance(hello_payload, DeviceHelloPayload):
                await websocket.close(code=1008)
                return

            async def _safe_close() -> None:
                with contextlib.suppress(Exception):
                    await websocket.close()

            inferred_kind = (
                "physical"
                if "uinput_native" in hello_payload.capabilities
                else "pfdp_ws"
            )
            driver = PfdpWebSocketDriver(
                device_id=hello_env.device_id,
                hello=hello_payload,
                send_text_fn=websocket.send_text,
                close_fn=_safe_close,
                registry=registry,
                driver_kind=inferred_kind,
            )
            registry.register(driver)

            while True:
                msg = await websocket.receive()
                if msg.get("type") == "websocket.disconnect":
                    break
                raw_bytes = msg.get("bytes")
                raw_text = msg.get("text")
                if raw_bytes is not None:
                    driver.handle_incoming_binary(raw_bytes)
                elif raw_text is not None:
                    env = PfdpEnvelope.model_validate_json(raw_text)
                    driver.handle_incoming_envelope(env)
        except WebSocketDisconnect:
            pass
        except Exception:
            with contextlib.suppress(Exception):
                await websocket.close()
        finally:
            if driver is not None and registry.get(driver.device_id) is driver:
                await registry.unregister(driver.device_id)

    @app.websocket("/ws/dashboard")
    async def ws_dashboard_endpoint(
        websocket: WebSocket,
        device_id: str | None = None,
    ) -> None:
        await websocket.accept()
        event_queue = registry.subscribe_events()
        active_device_id = device_id
        frame_queue: asyncio.Queue[bytes] | None = (
            registry.subscribe_frames(active_device_id) if active_device_id else None
        )
        stop_flag = asyncio.Event()

        async def _event_sender() -> None:
            while not stop_flag.is_set():
                evt = await event_queue.get()
                await websocket.send_text(json.dumps(evt, ensure_ascii=False))

        async def _frame_sender() -> None:
            nonlocal frame_queue
            while not stop_flag.is_set():
                if frame_queue is None:
                    await asyncio.sleep(0.05)
                    continue
                try:
                    frame = await asyncio.wait_for(frame_queue.get(), timeout=0.25)
                    await websocket.send_bytes(frame)
                except TimeoutError:
                    continue

        event_task = asyncio.create_task(_event_sender())
        frame_task = asyncio.create_task(_frame_sender())

        try:
            while True:
                raw_cmd = await websocket.receive_text()
                cmd = json.loads(raw_cmd)
                action = cmd.get("action")

                if action == "subscribe_device":
                    new_id = str(cmd.get("device_id") or "")
                    if active_device_id and frame_queue is not None:
                        registry.unsubscribe_frames(active_device_id, frame_queue)
                    active_device_id = new_id or None
                    frame_queue = (
                        registry.subscribe_frames(active_device_id)
                        if active_device_id
                        else None
                    )

                elif action == "manual_tap" and active_device_id:
                    drv = registry.get(active_device_id)
                    if drv is not None:
                        x = float(cmd.get("x", 0))
                        y = float(cmd.get("y", 0))
                        touch = manual_synth.synthesize_point_tap(x, y, drv.info.screen)
                        registry.publish_event(
                            {
                                "event": "run.step.motorics",
                                "run_id": "manual",
                                "device_id": active_device_id,
                                "step_id": "manual_tap",
                                "gesture_kind": "tap",
                                "fitts_delay_ms": 0,
                                "target_bounds": None,
                                "points": [p.model_dump() for p in touch.points],
                            }
                        )
                        await drv.send_touch_path(touch)

                elif action == "manual_swipe" and active_device_id:
                    drv = registry.get(active_device_id)
                    if drv is not None:
                        x1 = float(cmd.get("x1", 0))
                        y1 = float(cmd.get("y1", 0))
                        x2 = float(cmd.get("x2", 0))
                        y2 = float(cmd.get("y2", 0))
                        swipe = manual_synth.synthesize_swipe_between(
                            (x1, y1), (x2, y2), drv.info.screen
                        )
                        registry.publish_event(
                            {
                                "event": "run.step.motorics",
                                "run_id": "manual",
                                "device_id": active_device_id,
                                "step_id": "manual_swipe",
                                "gesture_kind": "swipe",
                                "fitts_delay_ms": 0,
                                "target_bounds": None,
                                "points": [p.model_dump() for p in swipe.points],
                            }
                        )
                        await drv.send_touch_path(swipe)
        except WebSocketDisconnect:
            pass
        except Exception:
            pass
        finally:
            stop_flag.set()
            event_task.cancel()
            frame_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await event_task
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await frame_task
            registry.unsubscribe_events(event_queue)
            if active_device_id and frame_queue is not None:
                registry.unsubscribe_frames(active_device_id, frame_queue)

    if static_dir is not None and (static_dir / "index.html").is_file():
        assets_dir = static_dir / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}")
        async def serve_spa(full_path: str) -> FileResponse:
            candidate = (static_dir / full_path).resolve()
            if (
                full_path
                and candidate.is_file()
                and str(candidate).startswith(str(static_dir.resolve()))
            ):
                return FileResponse(str(candidate))
            return FileResponse(str(static_dir / "index.html"))

    return app
