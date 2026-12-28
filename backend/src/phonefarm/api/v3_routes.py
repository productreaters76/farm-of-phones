"""REST API router for v3.0 Reconfigurable JSON Action Presets (`/api/presets`) and
2-Phase Causal Service Action Maps & Trees (`/api/service-maps`).
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict

from phonefarm.domain.action_presets import (
    ActionPresetVault,
    AtomicActionPreset,
    PresetScopeKind,
    StoredActionPresetDto,
    StoredPresetBundleDto,
)
from phonefarm.engine.service_map import (
    ServiceDomainMapDetailDto,
    ServiceMapStore,
    ServiceMapSummaryDto,
)


class UpsertActionPresetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preset: AtomicActionPreset
    scope: PresetScopeKind | None = None
    verified_success: bool = False


def build_v3_presets_router(
    preset_vault: ActionPresetVault,
    service_map_store: ServiceMapStore | None = None,
) -> APIRouter:
    router = APIRouter()

    @router.get("/api/presets")
    async def list_action_presets(
        domain: str | None = None,
        intent: str | None = None,
        scope: PresetScopeKind | None = None,
        verified_only: bool = False,
    ) -> list[StoredActionPresetDto]:
        return preset_vault.list_presets(
            domain=domain,
            intent=intent,
            scope=scope,
            verified_only=verified_only,
        )

    @router.post("/api/presets")
    async def upsert_action_preset(req: UpsertActionPresetRequest) -> StoredActionPresetDto:
        try:
            return preset_vault.upsert_preset(
                req.preset,
                scope=req.scope,
                source="operator",
                verified_success=req.verified_success,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.get("/api/presets/bundles")
    async def list_preset_bundles(domain: str | None = None) -> list[StoredPresetBundleDto]:
        return preset_vault.list_bundles(domain=domain)

    @router.get("/api/service-maps")
    async def list_service_maps() -> list[ServiceMapSummaryDto]:
        if service_map_store is None:
            return []
        return service_map_store.list_domain_summaries()

    @router.get("/api/service-maps/{domain}")
    async def get_service_map_detail(domain: str) -> ServiceDomainMapDetailDto:
        if service_map_store is None:
            raise HTTPException(status_code=404, detail="Хранилище карт сервисов не подключено")
        detail = service_map_store.get_domain_map(domain)
        if detail is None:
            raise HTTPException(
                status_code=404,
                detail=f"Карта слепков и Дерево Действий для «{domain}» ещё не записаны",
            )
        return detail

    return router
