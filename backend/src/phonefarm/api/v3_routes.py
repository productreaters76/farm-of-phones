"""REST API router for v3.0 Reconfigurable JSON Action Presets (`/api/presets`)."""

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


class UpsertActionPresetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preset: AtomicActionPreset
    scope: PresetScopeKind | None = None
    verified_success: bool = False


def build_v3_presets_router(preset_vault: ActionPresetVault) -> APIRouter:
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

    return router
