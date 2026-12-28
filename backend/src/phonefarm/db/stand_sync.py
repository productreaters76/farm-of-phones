"""Idempotent export/import of PostgreSQL seed snapshots (`EntityVaultDB` + `LlmExperienceStore`)
for deploying entities, service credentials, domain profiles, and LLM self-learning records
onto isolated stand servers (`Track 17`).
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from phonefarm.ai.experience import ExperienceOutcomeRecord, LlmExperienceStore
from phonefarm.domain.entity_vault import (
    DeviceEntityRecord,
    DomainProfileSpec,
    EntityCredentialRecord,
    EntityVaultDB,
)


class PostgresSeedSnapshot(BaseModel):
    """Serializable bundle of core relational tables for stand deployment synchronization."""

    model_config = ConfigDict(extra="forbid")

    entities: list[DeviceEntityRecord] = Field(default_factory=list)
    credentials: list[EntityCredentialRecord] = Field(default_factory=list)
    domain_profiles: list[DomainProfileSpec] = Field(default_factory=list)
    experience_records: list[ExperienceOutcomeRecord] = Field(default_factory=list)


class PostgresSeedImportReport(BaseModel):
    """Summary counts produced by `import_postgres_seed_snapshot`."""

    model_config = ConfigDict(extra="forbid")

    imported_entities: int = 0
    imported_credentials: int = 0
    imported_domain_profiles: int = 0
    imported_experience_records: int = 0
    total_entities: int = 0
    total_credentials: int = 0
    total_experience_records: int = 0


def export_postgres_seed_snapshot(
    *,
    vault: EntityVaultDB,
    experience_store: LlmExperienceStore,
    max_experience_records: int = 50000,
) -> PostgresSeedSnapshot:
    """Export all device entities, service credentials, domain profiles, and LLM outcomes."""
    return PostgresSeedSnapshot(
        entities=vault.list_device_entities(),
        credentials=vault.list_credential_records_internal(),
        domain_profiles=vault.list_domain_profiles(),
        experience_records=experience_store.list_records(limit=max_experience_records),
    )


def import_postgres_seed_snapshot(
    *,
    snapshot: PostgresSeedSnapshot,
    vault: EntityVaultDB,
    experience_store: LlmExperienceStore,
) -> PostgresSeedImportReport:
    """Idempotently import a `PostgresSeedSnapshot` into a target PostgreSQL database."""
    before_exp = experience_store.summary().total_records

    imported_entities = 0
    for ent in snapshot.entities:
        vault.upsert_device_entity(
            device_id=ent.device_id,
            display_name=ent.display_name,
            model=ent.model,
            driver_kind=ent.driver_kind,
            assigned_proxy=ent.assigned_proxy,
            notes=ent.notes,
        )
        imported_entities += 1

    imported_creds = 0
    for cred in snapshot.credentials:
        existing = vault.get_credentials(
            cred.device_id,
            cred.service_domain,
            include_wildcard_fallback=False,
        )
        if (
            existing is not None
            and existing.extra_fields.get("onboarding_status") == "verified"
            and cred.extra_fields.get("onboarding_status") != "verified"
        ):
            continue
        vault.upsert_credentials(
            device_id=cred.device_id,
            service_domain=cred.service_domain,
            login=cred.login,
            password=cred.password,
            display_name=cred.display_name,
            extra_fields=dict(cred.extra_fields),
        )
        imported_creds += 1

    imported_profiles = 0
    for prof in snapshot.domain_profiles:
        cur_prof = vault.get_domain_profile(prof.domain)
        merged_overrides = {**prof.step_overrides, **cur_prof.step_overrides}
        vault.upsert_domain_profile(
            prof.model_copy(update={"step_overrides": merged_overrides})
        )
        imported_profiles += 1

    for rec in snapshot.experience_records:
        experience_store.upsert_historical_record(rec)

    after_exp = experience_store.summary().total_records
    added_exp = max(0, after_exp - before_exp)

    return PostgresSeedImportReport(
        imported_entities=imported_entities,
        imported_credentials=imported_creds,
        imported_domain_profiles=imported_profiles,
        imported_experience_records=added_exp,
        total_entities=len(vault.list_device_entities()),
        total_credentials=len(vault.list_credential_records_internal()),
        total_experience_records=after_exp,
    )
