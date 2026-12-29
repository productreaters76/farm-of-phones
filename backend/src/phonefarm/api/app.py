"""FastAPI application providing REST endpoints, `/ws/device` (PFDP/1.0), `/ws/dashboard`,
PostgreSQL EntityVaultDB, ActionPresetVault & ServiceMapStore endpoints, Office LAN Password Auth,
LLM Telemetry, Self-Learning Experience API, Live Pre-Check Rebuilder, and Runtime JSON Overrides.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hmac
import json
import os
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx
import yaml
from fastapi import FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from phonefarm.ai.advisor import (
    AiSupervisorAdvisor,
    ScenarioCoachAdvice,
    build_heuristic_coach_tips,
)
from phonefarm.ai.client import AiStructuredClient
from phonefarm.ai.experience import ExperienceSummary, LlmExperienceStore
from phonefarm.ai.knowledge_base import PhoneFarmKnowledgeBase, SystemKnowledgeSnapshot
from phonefarm.ai.modules import (
    ExecutionModulesSnapshot,
    ModulePresetName,
    RuntimeModuleController,
)
from phonefarm.ai.scenario_chat import (
    ChatScenarioArchitect,
    ScenarioChatMessageDto,
    ScenarioChatRequest,
    ScenarioChatSessionDetailDto,
    ScenarioChatSessionSummaryDto,
    ScenarioChatStore,
)
from phonefarm.ai.scenario_generator import (
    AiGenerateScenarioRequest,
    AiScenarioGenerator,
    ScenarioPresetSpec,
)
from phonefarm.ai.skills import LlmSkillsRegistry
from phonefarm.ai.telemetry import (
    GatewayQuotaProbeResult,
    LlmTelemetryStore,
    LlmUsageTelemetrySnapshot,
    probe_gateway_quota,
)
from phonefarm.api.auth import (
    DASHBOARD_SESSION_COOKIE,
    DASHBOARD_SESSION_TTL_SEC,
    DashboardAuthManager,
    DashboardAuthStatusResponse,
    DashboardLoginRequest,
    is_public_api_path,
)
from phonefarm.api.v3_routes import build_v3_presets_router
from phonefarm.api.v4_routes import build_v4_service_docs_router
from phonefarm.config import CoreSettings, load_dotenv_into_environ
from phonefarm.dal.adb_driver import AdbDeviceDriver
from phonefarm.dal.base import DriverKind
from phonefarm.dal.registry import DeviceRegistry
from phonefarm.dal.ws_driver import PfdpWebSocketDriver
from phonefarm.domain.action_presets import (
    ActionPresetVault,
    AtomicActionPreset,
    extract_presets_from_scenario,
)
from phonefarm.domain.entity_vault import (
    DeviceEntityRecord,
    DomainProfileSpec,
    EntityCredentialPublicDto,
    EntityVaultDB,
)
from phonefarm.domain.linear_scenario_compiler import LinearBlockScenarioCompiler
from phonefarm.domain.pfdp import (
    DeviceHelloPayload,
    PfdpEnvelope,
    PfdpMessageType,
    ScreenHierarchyPayload,
    SystemKeyName,
    parse_pfdp_payload,
)
from phonefarm.domain.procedural_memory import ServiceProceduralMemory
from phonefarm.domain.scenario import (
    ScenarioDefinition,
    ScenarioValidationError,
    parse_scenario_text,
)
from phonefarm.domain.service_blocks import (
    BlockCompileRequest,
    JsonBlockCatalog,
    JsonBlockModuleSpec,
    ScenarioGraphDto,
    ServiceRegistry,
    ServiceSpec,
    compile_block_pipeline,
    extract_scenario_graph,
)
from phonefarm.domain.service_docs import ServiceDocVault
from phonefarm.engine.incidents import (
    IncidentAdvisor,
    IncidentDecisionAction,
    IncidentStore,
    ScenarioIncident,
    summarize_visible_elements,
)
from phonefarm.engine.interface_explorer import InterfaceExplorer
from phonefarm.engine.precheck import DynamicScenarioRebuilder, LiveStepPreCheckGuard
from phonefarm.engine.runner import (
    RunManager,
    RunState,
    install_apk_on_registered_device,
    resolve_safe_apk_path,
)
from phonefarm.engine.service_map import ServiceMapStore
from phonefarm.motorics.synthesizer import HumanMotoricsSynthesizer
from phonefarm.vision.ocr import LocalPfvfOcrEngine, OcrEngine


class ScenarioSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    description: str
    variables: dict[str, str]
    step_count: int
    block_count: int = 0


class ScenarioDetail(ScenarioSummary):
    raw_text: str
    steps: list[dict[str, Any]]
    blocks: list[dict[str, Any]] | None = None
    presets: list[dict[str, Any]] = Field(default_factory=list)
    graph: ScenarioGraphDto


class AiGenerateScenarioResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    used_ai: bool
    ai_model: str
    summary_ru: str
    latency_ms: int | None = None
    detail: ScenarioDetail


class ScenarioChatTurnResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str
    mode_used: str
    used_ai: bool
    ai_model: str
    reply_ru: str
    changes_ru: list[str]
    latency_ms: int | None = None
    detail: ScenarioDetail
    messages: list[ScenarioChatMessageDto]
    started_run: RunState | None = None


class AiCoachRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario_id: str | None = None
    raw_scenario_text: str | None = None
    run_id: str | None = None
    device_id: str | None = None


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
    pause_on_error: bool = False
    replace_paused: bool = True


class ResolveRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: IncidentDecisionAction = "retry_step"
    note: str = ""
    operator_guidance: str = ""
    guided_preset: AtomicActionPreset | None = None
    patched_selector: dict[str, Any] | None = None


class ProvideRunCredentialsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    login: str = ""
    password: str = ""
    display_name: str = ""
    extra_fields: dict[str, str] = Field(default_factory=dict)


class UpsertDeviceEntityRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device_id: str = Field(min_length=1)
    display_name: str = ""
    model: str = ""
    driver_kind: str = ""
    assigned_proxy: str = ""
    notes: str = ""


class UpsertEntityCredentialRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device_id: str = Field(default="*", min_length=1)
    service_domain: str = Field(min_length=1)
    login: str = Field(min_length=1)
    password: str = ""
    display_name: str = ""
    extra_fields: dict[str, str] = Field(default_factory=dict)


class UpdateModulesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preset: ModulePresetName | None = None
    graph_fsm_enabled: bool | None = None
    ai_branching_enabled: bool | None = None
    ai_healing_enabled: bool | None = None
    ai_vision_enabled: bool | None = None
    auto_sequential_fallback: bool | None = None
    reset_circuit: bool = False


class ConnectAdbRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    serial: str = Field(min_length=1)


class OpenDeviceUrlRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str = Field(min_length=1)


class PressDeviceKeyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: SystemKeyName


class ManualDeviceTypeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1)


class ApkFileItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str
    size_bytes: int


class UploadApkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str = Field(min_length=1)
    content_base64: str = Field(min_length=4)


class InstallApkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str = Field(min_length=1)
    grant_permissions: bool = True


class StopDeviceAppRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    package: str = Field(min_length=1)
    clear_data: bool = False


class ScenarioCatalog:
    """Loads YAML/JSON scenarios from `./scenarios` and stores runtime scenarios."""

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

    def replace_step_config(
        self,
        scenario_id: str,
        step_id: str,
        replacement_step: dict[str, Any],
    ) -> ScenarioDetail | None:
        pair = self._items.get(scenario_id)
        if pair is None:
            return None
        scen_dict = pair[0].model_dump(mode="json", exclude_none=True)
        steps_list = scen_dict.get("steps", [])
        replaced = False
        for idx, st in enumerate(steps_list):
            if isinstance(st, dict) and st.get("id") == step_id:
                steps_list[idx] = dict(replacement_step)
                replaced = True
                break
        if not replaced:
            return None
        new_yaml = yaml.safe_dump(
            scen_dict,
            allow_unicode=True,
            sort_keys=False,
            default_flow_style=False,
        )
        return self.upsert(new_yaml)

    def list_summaries(self) -> list[ScenarioSummary]:
        return [
            ScenarioSummary(
                id=s.id,
                name=s.name,
                description=s.description,
                variables=s.variables,
                step_count=len(s.steps),
                block_count=len(s.blocks) if s.blocks else 0,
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
        extracted_presets = [p.model_dump(mode="json") for p in extract_presets_from_scenario(scen)]
        return ScenarioDetail(
            id=scen.id,
            name=scen.name,
            description=scen.description,
            variables=scen.variables,
            step_count=len(scen.steps),
            block_count=len(scen.blocks) if scen.blocks else 0,
            raw_text=raw,
            steps=[step.model_dump(exclude_none=True) for step in scen.steps],
            blocks=scen.blocks,
            presets=extracted_presets,
            graph=extract_scenario_graph(scen),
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
    services_dir: Path | None = None,
    blocks_dir: Path | None = None,
    static_dir: Path | None = None,
    apps_dir: Path | None = None,
    settings: CoreSettings | None = None,
    ocr_engine: OcrEngine | None = None,
    incident_store: IncidentStore | None = None,
    incident_advisor: IncidentAdvisor | None = None,
    module_controller: RuntimeModuleController | None = None,
    ai_generator_client: AiStructuredClient | None = None,
    entity_vault: EntityVaultDB | None = None,
    experience_store: LlmExperienceStore | None = None,
    preset_vault: ActionPresetVault | None = None,
    service_map_store: ServiceMapStore | None = None,
    service_doc_vault: ServiceDocVault | None = None,
    procedural_memory: ServiceProceduralMemory | None = None,
    interface_explorer: InterfaceExplorer | None = None,
    precheck_guard: LiveStepPreCheckGuard | None = None,
    scenario_chat_store: ScenarioChatStore | None = None,
    registry: DeviceRegistry | None = None,
    run_manager: RunManager | None = None,
    quota_probe_transport: httpx.AsyncBaseTransport | None = None,
    lifespan: Any = None,
) -> FastAPI:
    repo_root = Path(__file__).resolve().parents[4]
    in_pytest = bool(os.environ.get("PYTEST_CURRENT_TEST"))
    if settings is None and not in_pytest:
        load_dotenv_into_environ(repo_root / ".env")
    active_settings = settings or CoreSettings.from_env()
    effective_pg_dsn = (
        active_settings.database_url.strip() if (not in_pytest or settings is not None) else ""
    )

    dashboard_auth = DashboardAuthManager(
        password=active_settings.dashboard_password,
        node_label=active_settings.node_label,
    )
    active_ocr: OcrEngine = ocr_engine or LocalPfvfOcrEngine()
    env_incidents_path = os.environ.get("PHONEFARM_INCIDENTS_LOG_PATH", "").strip()
    active_incident_store = incident_store or IncidentStore(
        jsonl_path=Path(env_incidents_path) if env_incidents_path else None
    )
    if module_controller is not None:
        active_module_controller = module_controller
    else:
        env_tel_path = os.environ.get("PHONEFARM_AI_TELEMETRY_PATH", "").strip()
        if env_tel_path:
            tel_path: Path | None = Path(env_tel_path)
        elif in_pytest or effective_pg_dsn:
            tel_path = None
        else:
            tel_path = repo_root / "data" / "llm_usage_telemetry.json"
        default_telemetry = LlmTelemetryStore(
            storage_path=tel_path,
            dsn=effective_pg_dsn or None,
            daily_call_budget=active_settings.ai_daily_call_budget,
            daily_token_budget=active_settings.ai_daily_token_budget,
        )
        active_module_controller = RuntimeModuleController.from_settings(
            active_settings,
            telemetry_store=default_telemetry,
        )

    if experience_store is not None:
        active_experience_store = experience_store
    elif effective_pg_dsn:
        active_experience_store = LlmExperienceStore(dsn=effective_pg_dsn)
    else:
        env_exp_path = os.environ.get("PHONEFARM_AI_EXPERIENCE_DB_PATH", "").strip()
        if env_exp_path:
            active_experience_store = LlmExperienceStore(db_path=Path(env_exp_path))
        else:
            active_experience_store = LlmExperienceStore(db_path=None)

    resolved_blocks_root = blocks_dir or (repo_root / "blocks")
    resolved_atomic_catalog = resolved_blocks_root / "atomic_presets_catalog.json"
    active_preset_vault = preset_vault or ActionPresetVault(
        dsn=effective_pg_dsn or None,
        catalog_path=resolved_atomic_catalog if resolved_atomic_catalog.is_file() else None,
    )
    active_service_map_store = service_map_store or ServiceMapStore(
        dsn=effective_pg_dsn or None,
    )
    default_docs_export_dir = (repo_root / "artifacts" / "service_docs") if not in_pytest else None
    active_service_doc_vault = service_doc_vault or ServiceDocVault(
        dsn=effective_pg_dsn or None,
        docs_export_dir=default_docs_export_dir,
    )
    active_procedural_memory = procedural_memory or ServiceProceduralMemory(
        dsn=effective_pg_dsn or None,
    )
    active_skills_registry = LlmSkillsRegistry.load_default()

    coach_supervisor = AiSupervisorAdvisor.from_settings(
        active_settings,
        active_module_controller,
        client=ai_generator_client,
        experience_store=active_experience_store,
        skills_registry=active_skills_registry,
    )
    active_incident_advisor: IncidentAdvisor = incident_advisor or coach_supervisor
    active_precheck_guard = precheck_guard or LiveStepPreCheckGuard(
        rebuilder=DynamicScenarioRebuilder(
            advisor=coach_supervisor,
            preset_vault=active_preset_vault,
            service_map_store=active_service_map_store,
        )
    )
    default_apps_dir = repo_root / "apps"
    active_apps_dir = apps_dir if apps_dir is not None else default_apps_dir
    active_apps_dir.mkdir(parents=True, exist_ok=True)

    resolved_profiles_json = resolved_blocks_root / "domain_profiles.json"
    if entity_vault is not None:
        active_entity_vault = entity_vault
    elif effective_pg_dsn:
        active_entity_vault = EntityVaultDB(
            dsn=effective_pg_dsn,
            domain_profiles_path=resolved_profiles_json,
        )
    else:
        env_db_path = os.environ.get("PHONEFARM_ENTITY_DB_PATH", "").strip()
        if env_db_path:
            active_entity_vault = EntityVaultDB(
                db_path=Path(env_db_path),
                domain_profiles_path=resolved_profiles_json,
            )
        else:
            active_entity_vault = EntityVaultDB(db_path=None)

    json_block_catalog = JsonBlockCatalog.load_default(blocks_dir=blocks_dir)
    service_registry = ServiceRegistry.load_default(
        services_dir=services_dir,
        blocks_dir=blocks_dir,
    )
    knowledge_base = PhoneFarmKnowledgeBase(
        registry=service_registry,
        entity_vault=active_entity_vault,
        experience_store=active_experience_store,
        preset_vault=active_preset_vault,
        service_map_store=active_service_map_store,
        service_doc_vault=active_service_doc_vault,
        procedural_memory=active_procedural_memory,
        skills_registry=active_skills_registry,
        apps_dir=active_apps_dir,
    )
    scenario_generator = AiScenarioGenerator.from_settings(
        settings=active_settings,
        registry=service_registry,
        module_controller=active_module_controller,
        client=ai_generator_client,
        knowledge_base=knowledge_base,
        entity_vault=active_entity_vault,
    )
    active_registry = registry if registry is not None else DeviceRegistry()
    resolved_explorer_ai = ai_generator_client or getattr(coach_supervisor, "_client", None)
    active_linear_compiler = LinearBlockScenarioCompiler(
        doc_vault=active_service_doc_vault,
        procedural_memory=active_procedural_memory,
        registry=service_registry,
        entity_vault=active_entity_vault,
    )
    active_interface_explorer = interface_explorer or InterfaceExplorer(
        doc_vault=active_service_doc_vault,
        service_map_store=active_service_map_store,
        procedural_memory=active_procedural_memory,
        ai_client=resolved_explorer_ai,
        module_controller=active_module_controller,
        ocr_engine=active_ocr,
    )
    active_chat_store = scenario_chat_store or ScenarioChatStore(
        dsn=effective_pg_dsn or None,
    )
    chat_architect = ChatScenarioArchitect.from_settings(
        settings=active_settings,
        registry=service_registry,
        knowledge_base=knowledge_base,
        chat_store=active_chat_store,
        module_controller=active_module_controller,
        generator=scenario_generator,
        entity_vault=active_entity_vault,
        client=ai_generator_client,
        interface_explorer=active_interface_explorer,
        device_registry=active_registry,
        service_doc_vault=active_service_doc_vault,
        procedural_memory=active_procedural_memory,
        linear_compiler=active_linear_compiler,
    )

    app = FastAPI(
        title="PhoneFarm Orchestrator Core",
        version="0.10.0",
        description=(
            "Closed-Loop Adaptive Control Platform v3.0 (PFDP/1.0, PostgreSQL 17, "
            "LLM Skills, Causal ServiceActionTree, Make Studio, DSL v1.5)"
        ),
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def enforce_dashboard_password_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        if (
            dashboard_auth.enabled
            and request.method != "OPTIONS"
            and request.url.path.startswith("/api/")
            and not is_public_api_path(request.url.path)
            and not dashboard_auth.is_http_authenticated(request)
        ):
            return JSONResponse(
                status_code=401,
                content={"detail": "Требуется вход по паролю в Веб-дашборд PhoneFarm"},
            )
        return await call_next(request)

    active_run_manager = (
        run_manager
        if run_manager is not None
        else RunManager(
            registry=active_registry,
            ocr_engine=active_ocr,
            incident_store=active_incident_store,
            incident_advisor=active_incident_advisor,
            module_controller=active_module_controller,
            entity_vault=active_entity_vault,
            experience_store=active_experience_store,
            preset_vault=active_preset_vault,
            precheck_guard=active_precheck_guard,
            service_map_store=active_service_map_store,
            service_doc_vault=active_service_doc_vault,
            procedural_memory=active_procedural_memory,
            apps_dir=active_apps_dir,
        )
    )
    catalog = ScenarioCatalog(scenarios_dir=scenarios_dir)
    manual_synth = HumanMotoricsSynthesizer()

    app.state.settings = active_settings
    app.state.dashboard_auth = dashboard_auth
    app.state.registry = active_registry
    app.state.run_manager = active_run_manager
    app.state.entity_vault = active_entity_vault
    app.state.experience_store = active_experience_store
    app.state.preset_vault = active_preset_vault
    app.state.service_map_store = active_service_map_store
    app.state.service_doc_vault = active_service_doc_vault
    app.state.procedural_memory = active_procedural_memory
    app.state.linear_compiler = active_linear_compiler
    app.state.interface_explorer = active_interface_explorer
    app.state.skills_registry = active_skills_registry
    app.state.precheck_guard = active_precheck_guard
    app.state.json_block_catalog = json_block_catalog
    app.state.incident_store = active_incident_store
    app.state.module_controller = active_module_controller
    app.state.incident_advisor = active_incident_advisor
    app.state.coach_supervisor = coach_supervisor
    app.state.catalog = catalog
    app.state.service_registry = service_registry
    app.state.knowledge_base = knowledge_base
    app.state.scenario_generator = scenario_generator
    app.state.scenario_chat_store = active_chat_store
    app.state.chat_architect = chat_architect
    app.state.ocr_engine = active_ocr
    app.state.apps_dir = active_apps_dir

    app.include_router(build_v3_presets_router(active_preset_vault, active_service_map_store))

    def _compile_to_detail(
        scen: ScenarioDefinition, raw_txt: str, save_cat: bool
    ) -> ScenarioDetail:
        if save_cat:
            return catalog.upsert(raw_txt)
        return ScenarioCatalog._to_detail(scen, raw_txt)

    app.include_router(
        build_v4_service_docs_router(
            doc_vault=active_service_doc_vault,
            explorer=active_interface_explorer,
            device_registry=active_registry,
            procedural_memory=active_procedural_memory,
            linear_compiler=active_linear_compiler,
            to_scenario_detail_fn=_compile_to_detail,
        )
    )

    @app.get("/api/health")
    async def get_health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": "0.10.0",
            "protocol": "PFDP/1.0",
            "node_label": active_settings.node_label,
            "database_backend": active_entity_vault.backend_kind,
            "agent_auth_required": bool(active_settings.agent_token),
            "dashboard_auth_required": dashboard_auth.enabled,
            "connected_devices": len(active_registry.list_devices()),
            "registered_entities": len(active_entity_vault.list_device_entities()),
            "execution_mode": active_module_controller.compute_mode_label_ru(),
            "ai_circuit_open": active_module_controller.circuit_open,
        }

    @app.get("/api/auth/status", response_model_exclude_none=True)
    async def get_dashboard_auth_status(request: Request) -> DashboardAuthStatusResponse:
        return DashboardAuthStatusResponse(
            auth_required=dashboard_auth.enabled,
            authenticated=dashboard_auth.is_http_authenticated(request),
            node_label=active_settings.node_label,
        )

    @app.post("/api/auth/login")
    async def login_dashboard(
        req: DashboardLoginRequest,
        response: Response,
    ) -> DashboardAuthStatusResponse:
        if not dashboard_auth.enabled:
            return DashboardAuthStatusResponse(
                auth_required=False,
                authenticated=True,
                node_label=active_settings.node_label,
                token="",
            )
        if not dashboard_auth.verify_password(req.password):
            await asyncio.sleep(0.25)
            raise HTTPException(
                status_code=401,
                detail="Неверный пароль входа в Веб-дашборд",
            )
        tok = dashboard_auth.issue_session_token()
        response.set_cookie(
            key=DASHBOARD_SESSION_COOKIE,
            value=tok,
            max_age=DASHBOARD_SESSION_TTL_SEC,
            httponly=True,
            samesite="lax",
            path="/",
        )
        return DashboardAuthStatusResponse(
            auth_required=True,
            authenticated=True,
            node_label=active_settings.node_label,
            token=tok,
        )

    @app.post("/api/auth/logout")
    async def logout_dashboard(response: Response) -> dict[str, Any]:
        response.delete_cookie(key=DASHBOARD_SESSION_COOKIE, path="/")
        return {
            "status": "ok",
            "auth_required": dashboard_auth.enabled,
            "authenticated": not dashboard_auth.enabled,
        }

    @app.get("/api/services")
    async def list_services() -> list[ServiceSpec]:
        return service_registry.list_services()

    @app.get("/api/blocks/catalog")
    async def list_json_blocks_catalog() -> list[JsonBlockModuleSpec]:
        return json_block_catalog.list_blocks()

    @app.get("/api/blocks/domain-profiles")
    async def list_domain_profiles() -> list[DomainProfileSpec]:
        return active_entity_vault.list_domain_profiles()

    @app.get("/api/blocks/presets")
    async def list_block_presets() -> list[ScenarioPresetSpec]:
        return scenario_generator.list_presets()

    @app.post("/api/blocks/compile")
    async def compile_blocks(req: BlockCompileRequest) -> ScenarioDetail:
        try:
            compiled = compile_block_pipeline(
                req,
                registry=service_registry,
                entity_vault=active_entity_vault,
            )
        except ScenarioValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if req.save_to_catalog:
            return catalog.upsert(compiled.raw_text)
        return ScenarioCatalog._to_detail(compiled.scenario, compiled.raw_text)

    @app.post("/api/blocks/generate-ai")
    async def generate_blocks_with_ai(
        req: AiGenerateScenarioRequest,
    ) -> AiGenerateScenarioResponse:
        try:
            generated = await scenario_generator.generate(req)
        except ScenarioValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if req.save_to_catalog:
            detail = catalog.upsert(generated.compiled.raw_text)
        else:
            detail = ScenarioCatalog._to_detail(
                generated.compiled.scenario,
                generated.compiled.raw_text,
            )
        active_registry.publish_event(
            {
                "event": "ai.modules.updated",
                "modules": active_module_controller.snapshot().model_dump(),
            }
        )
        return AiGenerateScenarioResponse(
            used_ai=generated.used_ai,
            ai_model=generated.ai_model,
            summary_ru=generated.summary_ru,
            latency_ms=generated.latency_ms,
            detail=detail,
        )

    @app.get("/api/entities")
    async def list_device_entities() -> list[DeviceEntityRecord]:
        for dev in active_registry.list_devices():
            active_entity_vault.upsert_device_entity(
                device_id=dev.device_id,
                model=dev.info.model,
                driver_kind=dev.driver_kind,
            )
        return active_entity_vault.list_device_entities()

    @app.post("/api/entities")
    async def upsert_device_entity(req: UpsertDeviceEntityRequest) -> DeviceEntityRecord:
        return active_entity_vault.upsert_device_entity(
            device_id=req.device_id,
            display_name=req.display_name,
            model=req.model,
            driver_kind=req.driver_kind,
            assigned_proxy=req.assigned_proxy,
            notes=req.notes,
        )

    @app.get("/api/entities/credentials")
    async def list_entity_credentials(
        device_id: str | None = None,
    ) -> list[EntityCredentialPublicDto]:
        return active_entity_vault.list_credentials(device_id=device_id)

    @app.post("/api/entities/credentials")
    async def upsert_entity_credential(
        req: UpsertEntityCredentialRequest,
    ) -> EntityCredentialPublicDto:
        rec = active_entity_vault.upsert_credentials(
            device_id=req.device_id,
            service_domain=req.service_domain,
            login=req.login,
            password=req.password,
            display_name=req.display_name,
            extra_fields=req.extra_fields,
        )
        return rec.to_public_dto()

    @app.delete("/api/entities/credentials")
    async def delete_entity_credential(
        device_id: str,
        service_domain: str,
    ) -> dict[str, Any]:
        deleted = active_entity_vault.delete_credentials(device_id, service_domain)
        return {"status": "ok", "deleted": deleted}

    @app.post("/api/ai/coach")
    async def coach_scenario_endpoint(req: AiCoachRequest) -> ScenarioCoachAdvice:
        scenario: ScenarioDefinition | None = None
        if req.raw_scenario_text and req.raw_scenario_text.strip():
            try:
                scenario = parse_scenario_text(req.raw_scenario_text)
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
            summaries = catalog.list_summaries()
            if summaries:
                pair = catalog.get(summaries[0].id)
                scenario = pair[0] if pair is not None else None
        if scenario is None:
            raise HTTPException(
                status_code=400,
                detail="Укажите scenario_id или raw_scenario_text для получения советов AI",
            )

        last_run_summary: dict[str, Any] | None = None
        target_run: RunState | None = active_run_manager.get_run(req.run_id) if req.run_id else None
        if target_run is None:
            for item in active_run_manager.list_runs():
                if item.scenario_id == scenario.id:
                    target_run = item
                    break
        if target_run is not None:
            last_run_summary = {
                "status": target_run.status,
                "current_step_id": target_run.current_step_id,
                "error_message": target_run.error_message,
                "transitions_count": len(target_run.transitions),
            }

        visible_elements: list[str] = []
        screen_pkg = ""
        frame_bytes: bytes | None = None
        if req.device_id:
            drv = active_registry.get(req.device_id)
            if drv is not None:
                frame_bytes = drv.latest_frame
                if drv.latest_hierarchy is not None:
                    screen_pkg = drv.latest_hierarchy.package_name
                    visible_elements = summarize_visible_elements(drv.latest_hierarchy, [])

        if isinstance(active_incident_advisor, AiSupervisorAdvisor):
            advice = await active_incident_advisor.coach_scenario(
                scenario=scenario,
                last_run_summary=last_run_summary,
                visible_elements=visible_elements,
                screen_package=screen_pkg,
                pfvf_frame=frame_bytes,
            )
        else:
            summary, tips = build_heuristic_coach_tips(scenario, last_run_summary)
            advice = ScenarioCoachAdvice(
                used_ai=False,
                ai_model=active_module_controller.snapshot().ai_model or "local",
                summary_ru=summary,
                tips=tips,
            )
        active_registry.publish_event(
            {
                "event": "ai.modules.updated",
                "modules": active_module_controller.snapshot().model_dump(),
            }
        )
        return advice

    @app.get("/api/ai/status")
    async def get_ai_modules_status() -> ExecutionModulesSnapshot:
        return active_module_controller.snapshot()

    @app.get("/api/ai/usage")
    async def get_ai_usage_telemetry() -> LlmUsageTelemetrySnapshot:
        return active_module_controller.telemetry.snapshot()

    @app.post("/api/ai/usage/probe")
    async def probe_ai_gateway_quota() -> GatewayQuotaProbeResult:
        probe_res = await probe_gateway_quota(
            active_settings,
            transport=quota_probe_transport,
        )
        active_module_controller.record_quota_probe(probe_res)
        active_registry.publish_event(
            {
                "event": "ai.modules.updated",
                "modules": active_module_controller.snapshot().model_dump(),
            }
        )
        return probe_res

    @app.post("/api/ai/usage/reset")
    async def reset_ai_usage_telemetry() -> LlmUsageTelemetrySnapshot:
        snap = active_module_controller.reset_usage_stats()
        active_registry.publish_event(
            {
                "event": "ai.modules.updated",
                "modules": active_module_controller.snapshot().model_dump(),
            }
        )
        return snap

    @app.get("/api/ai/experience")
    async def get_ai_self_learning_experience() -> ExperienceSummary:
        return active_experience_store.summary()

    @app.get("/api/ai/knowledge-base")
    async def get_system_knowledge_base(device_id: str = "*") -> SystemKnowledgeSnapshot:
        return knowledge_base.snapshot(device_id=device_id)

    @app.get("/api/ai/scenario-chat")
    async def list_scenario_chat_sessions() -> list[ScenarioChatSessionSummaryDto]:
        return active_chat_store.list_sessions()

    @app.get("/api/ai/scenario-chat/{session_id}")
    async def get_scenario_chat_session(session_id: str) -> ScenarioChatSessionDetailDto:
        sess = active_chat_store.get_session(session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail=f"Сессия чата «{session_id}» не найдена")
        return sess

    @app.delete("/api/ai/scenario-chat/{session_id}")
    async def delete_scenario_chat_session(session_id: str) -> dict[str, Any]:
        deleted = active_chat_store.delete_session(session_id)
        return {"status": "ok", "deleted": deleted}

    @app.post("/api/scenarios/chat", include_in_schema=False)
    @app.post("/api/ai/scenario-chat")
    async def post_scenario_chat_turn(req: ScenarioChatRequest) -> ScenarioChatTurnResponse:
        try:
            turn = await chat_architect.process_turn(req)
        except ScenarioValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        if req.save_to_catalog or req.auto_start_run:
            detail = catalog.upsert(turn.compiled.raw_text)
        else:
            detail = ScenarioCatalog._to_detail(
                turn.compiled.scenario,
                turn.compiled.raw_text,
            )

        started_run: RunState | None = None
        if req.auto_start_run and req.device_id and active_registry.get(req.device_id) is not None:
            for existing_run in active_run_manager.list_runs():
                if existing_run.device_id == req.device_id and existing_run.status in (
                    "running",
                    "paused",
                    "paused_operator",
                ):
                    with contextlib.suppress(Exception):
                        await active_run_manager.stop_run(existing_run.run_id)
            started_run = await active_run_manager.start_run(
                device_id=req.device_id,
                scenario=turn.compiled.scenario,
                delay_scale=req.delay_scale,
                replace_paused=True,
            )

        active_registry.publish_event(
            {
                "event": "ai.modules.updated",
                "modules": active_module_controller.snapshot().model_dump(),
            }
        )
        return ScenarioChatTurnResponse(
            session_id=turn.session_id,
            mode_used=turn.mode_used,
            used_ai=turn.used_ai,
            ai_model=turn.ai_model,
            reply_ru=turn.reply_ru,
            changes_ru=turn.changes_ru,
            latency_ms=turn.latency_ms,
            detail=detail,
            messages=turn.messages,
            started_run=started_run,
        )

    @app.post("/api/ai/modules")
    async def update_ai_modules(req: UpdateModulesRequest) -> ExecutionModulesSnapshot:
        if req.preset is not None:
            active_module_controller.apply_preset(req.preset)
        snap = active_module_controller.update_modules(
            graph_fsm_enabled=req.graph_fsm_enabled,
            ai_branching_enabled=req.ai_branching_enabled,
            ai_healing_enabled=req.ai_healing_enabled,
            ai_vision_enabled=req.ai_vision_enabled,
            auto_sequential_fallback=req.auto_sequential_fallback,
            reset_circuit=req.reset_circuit,
        )
        active_registry.publish_event({"event": "ai.modules.updated", "modules": snap.model_dump()})
        return snap

    @app.get("/api/apps")
    async def list_apk_files() -> list[ApkFileItem]:
        active_apps_dir.mkdir(parents=True, exist_ok=True)
        items: list[ApkFileItem] = []
        for path in sorted(active_apps_dir.glob("*.apk")):
            if path.is_file():
                items.append(ApkFileItem(filename=path.name, size_bytes=path.stat().st_size))
        return items

    @app.post("/api/apps/upload")
    async def upload_apk_file(req: UploadApkRequest) -> ApkFileItem:
        try:
            target = resolve_safe_apk_path(active_apps_dir, req.filename)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        try:
            raw_bytes = base64.b64decode(req.content_base64, validate=True)
        except Exception as exc:
            raise HTTPException(
                status_code=400, detail=f"Некорректные данные base64 APK: {exc}"
            ) from exc

        if not raw_bytes.startswith(b"PK\x03\x04"):
            raise HTTPException(
                status_code=400,
                detail=(
                    "Файл не является корректным архивом Android APK (отсутствует заголовок ZIP PK)"
                ),
            )
        active_apps_dir.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw_bytes)
        return ApkFileItem(filename=target.name, size_bytes=len(raw_bytes))

    @app.post("/api/devices/{device_id}/apps/install")
    async def install_apk_on_device(device_id: str, req: InstallApkRequest) -> dict[str, Any]:
        driver = active_registry.get(device_id)
        if driver is None:
            raise HTTPException(status_code=404, detail=f"Устройство «{device_id}» не найдено")
        try:
            target = resolve_safe_apk_path(active_apps_dir, req.filename)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        try:
            result = await install_apk_on_registered_device(
                registry=active_registry,
                driver=driver,
                apk_path=target,
                grant_permissions=req.grant_permissions,
            )
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        return {
            "status": "ok",
            "device_id": device_id,
            "filename": target.name,
            "output": result,
        }

    @app.post("/api/devices/{device_id}/apps/stop")
    async def stop_app_on_device(device_id: str, req: StopDeviceAppRequest) -> dict[str, Any]:
        driver = active_registry.get(device_id)
        if driver is None:
            raise HTTPException(status_code=404, detail=f"Устройство «{device_id}» не найдено")
        ack = await driver.stop_app(req.package.strip(), clear_data=req.clear_data)
        return {"status": ack.status, "device_id": device_id, "package": req.package.strip()}

    @app.get("/api/devices")
    async def list_devices() -> list[dict[str, Any]]:
        return [d.model_dump() for d in active_registry.list_devices()]

    @app.post("/api/devices/adb/connect")
    async def connect_adb_device(req: ConnectAdbRequest) -> dict[str, Any]:
        try:
            driver = await AdbDeviceDriver.connect(serial=req.serial, registry=active_registry)
        except Exception as exc:
            raise HTTPException(
                status_code=400,
                detail=f"Не удалось подключить ADB-устройство «{req.serial}»: {exc}",
            ) from exc
        active_registry.register(driver)
        active_entity_vault.upsert_device_entity(
            device_id=driver.device_id,
            model=driver.info.model,
            driver_kind=driver.driver_kind,
        )
        driver.start_screen_polling()
        return driver.to_snapshot().model_dump()

    @app.get("/api/devices/{device_id}/inspect")
    async def inspect_device_screen(
        device_id: str,
        use_cached: bool = False,
    ) -> dict[str, Any]:
        driver = active_registry.get(device_id)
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

    @app.post("/api/devices/{device_id}/open-url")
    async def open_device_url(device_id: str, req: OpenDeviceUrlRequest) -> dict[str, Any]:
        driver = active_registry.get(device_id)
        if driver is None:
            raise HTTPException(status_code=404, detail=f"Устройство «{device_id}» не найдено")
        target_url = req.url.strip()
        if not target_url.startswith(("http://", "https://", "about:")):
            target_url = f"https://{target_url}"
        ack = await driver.launch_app("com.android.chrome", target_url)
        return {"status": ack.status, "device_id": device_id, "url": target_url}

    @app.post("/api/devices/{device_id}/key")
    async def press_device_key(device_id: str, req: PressDeviceKeyRequest) -> dict[str, Any]:
        driver = active_registry.get(device_id)
        if driver is None:
            raise HTTPException(status_code=404, detail=f"Устройство «{device_id}» не найдено")
        ack = await driver.press_key(req.key)
        return {"status": ack.status, "device_id": device_id, "key": req.key}

    @app.post("/api/devices/{device_id}/type")
    async def manual_type_on_device(device_id: str, req: ManualDeviceTypeRequest) -> dict[str, Any]:
        driver = active_registry.get(device_id)
        if driver is None:
            raise HTTPException(status_code=404, detail=f"Устройство «{device_id}» не найдено")
        seq = manual_synth.synthesize_typing(req.text)
        ack = await driver.send_type_sequence(seq)
        return {"status": ack.status, "device_id": device_id, "length": len(req.text)}

    @app.post("/api/devices/{device_id}/reset")
    async def reset_device(device_id: str) -> dict[str, Any]:
        driver = active_registry.get(device_id)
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
            "graph": extract_scenario_graph(scen).model_dump(),
        }

    @app.post("/api/scenarios")
    async def upload_scenario(req: ValidateScenarioRequest) -> ScenarioDetail:
        try:
            return catalog.upsert(req.raw_text)
        except ScenarioValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/api/incidents")
    async def list_incidents() -> list[ScenarioIncident]:
        return active_incident_store.list_incidents()

    @app.get("/api/runs")
    async def list_runs() -> list[RunState]:
        return active_run_manager.list_runs()

    @app.get("/api/runs/{run_id}")
    async def get_run(run_id: str) -> RunState:
        state = active_run_manager.get_run(run_id)
        if state is None:
            raise HTTPException(status_code=404, detail=f"Запуск «{run_id}» не найден")
        return state

    @app.post("/api/runs")
    async def start_run(req: StartRunRequest) -> RunState:
        scenario: ScenarioDefinition | None = None
        if req.raw_scenario_text and req.raw_scenario_text.strip():
            try:
                scenario = parse_scenario_text(req.raw_scenario_text)
                if catalog.get(scenario.id) is not None:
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
            return await active_run_manager.start_run(
                device_id=req.device_id,
                scenario=scenario,
                variables=req.variables,
                delay_scale=req.delay_scale,
                pause_on_error=req.pause_on_error,
                replace_paused=req.replace_paused,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/api/runs/{run_id}/pause")
    async def pause_run(run_id: str) -> RunState:
        try:
            return await active_run_manager.pause_run(run_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/runs/{run_id}/resume")
    async def resume_run(run_id: str) -> RunState:
        try:
            return await active_run_manager.resume_run(run_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/runs/{run_id}/resolve")
    async def resolve_run(run_id: str, req: ResolveRunRequest) -> RunState:
        try:
            return await active_run_manager.resolve_run(
                run_id,
                decision=req.decision,
                note=req.note,
                operator_guidance=req.operator_guidance,
                guided_preset=req.guided_preset,
                patched_selector=req.patched_selector,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/runs/{run_id}/credentials")
    async def provide_run_credentials(
        run_id: str,
        req: ProvideRunCredentialsRequest,
    ) -> RunState:
        try:
            return await active_run_manager.provide_credentials_and_resume(
                run_id,
                login=req.login,
                password=req.password,
                display_name=req.display_name,
                extra_fields=req.extra_fields,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/runs/{run_id}/overrides/{override_id}/persist")
    async def persist_runtime_override(
        run_id: str,
        override_id: str,
    ) -> dict[str, Any]:
        try:
            run_state, ov = active_run_manager.find_override(run_id, override_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        ov.status = "persisted"
        updated_detail = catalog.replace_step_config(
            run_state.scenario_id,
            ov.step_id,
            ov.new_config,
        )
        if ov.service_domain and ov.step_suffix and "selector" in ov.new_config:
            active_entity_vault.save_domain_step_override(
                ov.service_domain,
                ov.step_suffix,
                {"selector": ov.new_config["selector"]},
            )
        active_registry.publish_event(
            {
                "event": "run.config.override",
                "run_id": run_id,
                "device_id": run_state.device_id,
                "override": ov.model_dump(),
            }
        )
        return {
            "status": "ok",
            "override": ov.model_dump(),
            "scenario": updated_detail.model_dump() if updated_detail is not None else None,
        }

    @app.post("/api/runs/{run_id}/overrides/{override_id}/rollback")
    async def rollback_runtime_override(
        run_id: str,
        override_id: str,
    ) -> dict[str, Any]:
        try:
            run_state, ov = active_run_manager.find_override(run_id, override_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        ov.status = "rolled_back"
        updated_detail = catalog.replace_step_config(
            run_state.scenario_id,
            ov.step_id,
            ov.previous_config,
        )
        if ov.service_domain and ov.step_suffix:
            active_entity_vault.remove_domain_step_override(
                ov.service_domain,
                ov.step_suffix,
            )
        active_registry.publish_event(
            {
                "event": "run.config.override",
                "run_id": run_id,
                "device_id": run_state.device_id,
                "override": ov.model_dump(),
            }
        )
        return {
            "status": "ok",
            "override": ov.model_dump(),
            "scenario": updated_detail.model_dump() if updated_detail is not None else None,
        }

    @app.post("/api/runs/{run_id}/stop")
    async def stop_run(run_id: str) -> RunState:
        try:
            return await active_run_manager.stop_run(run_id)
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

            inferred_kind: DriverKind = (
                "physical" if "uinput_native" in hello_payload.capabilities else "pfdp_ws"
            )
            driver = PfdpWebSocketDriver(
                device_id=hello_env.device_id,
                hello=hello_payload,
                send_text_fn=websocket.send_text,
                close_fn=_safe_close,
                registry=active_registry,
                driver_kind=inferred_kind,
            )
            active_registry.register(driver)
            active_entity_vault.upsert_device_entity(
                device_id=driver.device_id,
                model=driver.info.model,
                driver_kind=inferred_kind,
            )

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
            if driver is not None and active_registry.get(driver.device_id) is driver:
                await active_registry.unregister(driver.device_id)

    @app.websocket("/ws/dashboard")
    async def ws_dashboard_endpoint(
        websocket: WebSocket,
        device_id: str | None = None,
    ) -> None:
        if not dashboard_auth.is_ws_authenticated(websocket):
            await websocket.close(code=1008)
            return

        await websocket.accept()
        event_queue = active_registry.subscribe_events()
        active_device_id = device_id
        frame_queue: asyncio.Queue[bytes] | None = (
            active_registry.subscribe_frames(active_device_id) if active_device_id else None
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
                        active_registry.unsubscribe_frames(active_device_id, frame_queue)
                    active_device_id = new_id or None
                    frame_queue = (
                        active_registry.subscribe_frames(active_device_id)
                        if active_device_id
                        else None
                    )

                elif action == "manual_tap" and active_device_id:
                    drv = active_registry.get(active_device_id)
                    if drv is not None:
                        x = float(cmd.get("x", 0))
                        y = float(cmd.get("y", 0))
                        touch = manual_synth.synthesize_point_tap(x, y, drv.info.screen)
                        active_registry.publish_event(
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
                    drv = active_registry.get(active_device_id)
                    if drv is not None:
                        x1 = float(cmd.get("x1", 0))
                        y1 = float(cmd.get("y1", 0))
                        x2 = float(cmd.get("x2", 0))
                        y2 = float(cmd.get("y2", 0))
                        swipe = manual_synth.synthesize_swipe_between(
                            (x1, y1), (x2, y2), drv.info.screen
                        )
                        active_registry.publish_event(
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
            active_registry.unsubscribe_events(event_queue)
            if active_device_id and frame_queue is not None:
                active_registry.unsubscribe_frames(active_device_id, frame_queue)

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
