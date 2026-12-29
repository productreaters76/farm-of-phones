"""REST API router for v4.0 Service & Software Documentation (`/api/service-docs`),
On-Demand Safe Interface Exploration (`POST /api/service-docs/explore`), Permanent Procedural
Memory (`/api/procedural-memory`), and Ready-Made Linear Ordinary-Block Scenario Compilation
(`POST /api/service-docs/{service_key}/compile-linear-scenario`).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from phonefarm.dal.registry import DeviceRegistry
from phonefarm.domain.action_presets import AtomicActionPreset
from phonefarm.domain.linear_scenario_compiler import LinearBlockScenarioCompiler
from phonefarm.domain.procedural_memory import (
    ProceduralMemoryRecord,
    ProceduralMemorySource,
    ProceduralMemoryStatus,
    ServiceProceduralMemory,
)
from phonefarm.domain.service_blocks import PipelineBlock
from phonefarm.domain.service_docs import (
    ServiceDocRecord,
    ServiceDocSummaryDto,
    ServiceDocVault,
)
from phonefarm.engine.interface_explorer import (
    InterfaceExplorationResult,
    InterfaceExplorer,
)


class ExploreServiceInterfaceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target: str = ""
    device_id: str | None = None
    task_hint_ru: str = ""


class CompileLinearScenarioRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent: str = "login"
    goal_ru: str = ""
    custom_text: str = ""
    save_to_catalog: bool = False


class RememberProcedureRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target: str = Field(min_length=1)
    action_intent: str = Field(min_length=1)
    title_ru: str = Field(min_length=1)
    presets: list[AtomicActionPreset] = Field(default_factory=list)
    linear_blocks: list[PipelineBlock] = Field(default_factory=list)
    trigger_queries: list[str] = Field(default_factory=list)
    expected_outcome_ru: str = ""
    postcheck_markers: list[str] = Field(default_factory=list)
    source: ProceduralMemorySource = "operator_verified"


class RecallProcedureRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target: str = Field(min_length=1)
    query: str = Field(min_length=1)


def build_v4_service_docs_router(
    *,
    doc_vault: ServiceDocVault,
    explorer: InterfaceExplorer,
    device_registry: DeviceRegistry,
    procedural_memory: ServiceProceduralMemory | None = None,
    linear_compiler: LinearBlockScenarioCompiler | None = None,
    to_scenario_detail_fn: Callable[[Any, str, bool], Any] | None = None,
) -> APIRouter:
    router = APIRouter()

    @router.get("/api/service-docs")
    async def list_service_docs() -> list[ServiceDocSummaryDto]:
        return doc_vault.list_service_docs()

    @router.post("/api/service-docs/explore")
    async def explore_service_interface(
        req: ExploreServiceInterfaceRequest,
    ) -> InterfaceExplorationResult:
        driver = None
        if req.device_id:
            driver = device_registry.get(req.device_id)
            if driver is None:
                raise HTTPException(
                    status_code=404,
                    detail=f"Устройство «{req.device_id}» не найдено или отключено",
                )
        else:
            devices = device_registry.list_devices()
            if devices:
                driver = device_registry.get(devices[0].device_id)

        if not req.target.strip() and driver is None:
            raise HTTPException(
                status_code=400,
                detail="Укажите target (URL или package приложения) либо подключите устройство",
            )

        return await explorer.explore(
            target=req.target,
            driver=driver,
            task_hint_ru=req.task_hint_ru,
        )

    @router.post("/api/service-docs/{service_key:path}/compile-linear-scenario")
    async def compile_linear_scenario_for_service(
        service_key: str,
        req: CompileLinearScenarioRequest,
    ) -> dict[str, Any]:
        if linear_compiler is None:
            raise HTTPException(status_code=503, detail="Компилятор линейных сценариев не активен")
        built = linear_compiler.compile_for_service(
            target=service_key,
            intent=req.intent,
            goal_ru=req.goal_ru,
            custom_text=req.custom_text,
        )
        detail_obj = (
            to_scenario_detail_fn(
                built.compiled.scenario,
                built.compiled.raw_text,
                req.save_to_catalog,
            )
            if to_scenario_detail_fn is not None
            else None
        )
        return {
            "service_key": built.service_key,
            "service_kind": built.service_kind,
            "intent": built.intent,
            "source": built.source,
            "summary_ru": built.summary_ru,
            "detail": detail_obj.model_dump() if detail_obj is not None else None,
        }

    @router.get("/api/service-docs/{service_key:path}")
    async def get_service_doc_detail(service_key: str) -> ServiceDocRecord:
        doc = doc_vault.get_service_doc(service_key)
        if doc is None:
            raise HTTPException(
                status_code=404,
                detail=f"Документация сервиса «{service_key}» ещё не создана",
            )
        return doc

    @router.get("/api/procedural-memory")
    async def list_procedural_memory(
        service_key: str | None = None,
        status: ProceduralMemoryStatus | None = None,
        query: str | None = None,
    ) -> list[ProceduralMemoryRecord]:
        if procedural_memory is None:
            return []
        return procedural_memory.list_procedures(
            service_key=service_key,
            status=status,
            query=query,
        )

    @router.post("/api/procedural-memory")
    async def remember_procedure_endpoint(
        req: RememberProcedureRequest,
    ) -> ProceduralMemoryRecord:
        if procedural_memory is None:
            raise HTTPException(status_code=503, detail="Хранилище процедурной памяти не активно")
        return procedural_memory.remember_procedure(
            target=req.target,
            action_intent=req.action_intent,
            title_ru=req.title_ru,
            presets=req.presets or None,
            linear_blocks=req.linear_blocks or None,
            trigger_queries=req.trigger_queries or None,
            expected_outcome_ru=req.expected_outcome_ru,
            postcheck_markers=req.postcheck_markers or None,
            source=req.source,
        )

    @router.post("/api/procedural-memory/recall")
    async def recall_procedure_endpoint(req: RecallProcedureRequest) -> dict[str, Any]:
        if procedural_memory is None:
            return {"found": False, "record": None}
        rec = procedural_memory.recall_procedure(req.target, req.query)
        return {
            "found": rec is not None,
            "record": rec.model_dump() if rec is not None else None,
        }

    return router
