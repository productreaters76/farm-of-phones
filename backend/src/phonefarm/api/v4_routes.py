"""REST API router for v4.0 Service & Software Documentation (`/api/service-docs`) and
On-Demand Safe Interface Exploration (`POST /api/service-docs/explore`).
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict

from phonefarm.dal.registry import DeviceRegistry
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


def build_v4_service_docs_router(
    *,
    doc_vault: ServiceDocVault,
    explorer: InterfaceExplorer,
    device_registry: DeviceRegistry,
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

    @router.get("/api/service-docs/{service_key:path}")
    async def get_service_doc_detail(service_key: str) -> ServiceDocRecord:
        doc = doc_vault.get_service_doc(service_key)
        if doc is None:
            raise HTTPException(
                status_code=404,
                detail=f"Документация сервиса «{service_key}» ещё не создана",
            )
        return doc

    return router
