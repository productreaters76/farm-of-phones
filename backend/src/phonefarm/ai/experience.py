"""Persistent LLM Self-Learning Experience Memory (`LlmExperienceStore`) on PostgreSQL 17 and
`MonotonicImprovementRatchet` ensuring every feedback iteration strictly improves or preserves
verified domain performance without repeating failed selectors (`Track 07.E` .. `Track 12`).
"""

from __future__ import annotations

import copy
import hashlib
import json
import threading
import time
import uuid
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from phonefarm.db.sql_adapter import DatabaseBackendKind, SqlAdapter, build_sql_adapter
from phonefarm.domain.entity_vault import normalize_service_domain

ExperienceOutcomeKind = Literal["success", "failure"]

_FORBIDDEN_SECURITY_MARKERS: tuple[str, ...] = (
    "recaptcha-anchor",
    "rc-imageselect",
    "g-recaptcha",
    "hcaptcha",
    "cf-turnstile",
    "altcha",
    "not a robot",
    "я не робот",
)


def canonical_selector_key(selector: dict[str, Any] | None) -> str:
    """Return a deterministic canonical JSON string for an `ElementSelector` dict."""
    if not selector:
        return ""
    return json.dumps(selector, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _contains_forbidden_security_selector(selector: dict[str, Any] | None) -> bool:
    if not selector:
        return False
    low = canonical_selector_key(selector).lower()
    return any(marker in low for marker in _FORBIDDEN_SECURITY_MARKERS)


def _norm_domain(service_domain: str) -> str:
    return normalize_service_domain(service_domain) if service_domain.strip() else "generic"


class ExperienceOutcomeRecord(BaseModel):
    """Single recorded step/LLM self-learning outcome (`success` or `failure`)."""

    model_config = ConfigDict(extra="forbid")

    record_id: str
    timestamp_ms: int
    service_domain: str
    step_suffix: str
    action_kind: str
    outcome: ExperienceOutcomeKind
    selector: dict[str, Any] | None = None
    branch_key: str | None = None
    screen_signature: str = ""
    detail_ru: str = ""
    iteration: int = 0
    score_before: float | None = None
    score_after: float | None = None


class DomainExperienceStats(BaseModel):
    """Aggregated self-learning metrics for a single normalized `service_domain`."""

    model_config = ConfigDict(extra="forbid")

    service_domain: str
    successes: int = 0
    failures: int = 0
    verified_selectors_count: int = 0


class ExperienceSummary(BaseModel):
    """Dashboard & REST snapshot of accumulated LLM self-learning experience."""

    model_config = ConfigDict(extra="forbid")

    total_records: int = 0
    total_successes: int = 0
    total_failures: int = 0
    by_domain: dict[str, DomainExperienceStats] = Field(default_factory=dict)
    recent_records: list[ExperienceOutcomeRecord] = Field(default_factory=list)


class RatchetEvaluation(BaseModel):
    """Outcome of a `MonotonicImprovementRatchet` step (`effective[k] >= effective[k-1]`)."""

    model_config = ConfigDict(extra="forbid")

    iteration: int
    candidate_score: float
    previous_best_score: float
    effective_score: float
    accepted: bool
    rolled_back: bool
    active_snapshot: dict[str, Any] = Field(default_factory=dict)
    reason_ru: str


class MonotonicImprovementRatchet:
    """Guarantees non-decreasing score across closed-loop iterations by rolling back regressions."""

    def __init__(
        self,
        *,
        initial_score: float = -1.0,
        initial_snapshot: dict[str, Any] | None = None,
    ) -> None:
        self._best_score = initial_score
        self._best_snapshot: dict[str, Any] = copy.deepcopy(initial_snapshot or {})
        self._history: list[RatchetEvaluation] = []

    @property
    def best_score(self) -> float:
        return max(0.0, self._best_score)

    @property
    def best_snapshot(self) -> dict[str, Any]:
        return copy.deepcopy(self._best_snapshot)

    @property
    def history(self) -> list[RatchetEvaluation]:
        return list(self._history)

    def evaluate(
        self,
        *,
        iteration: int,
        candidate_score: float,
        state_snapshot: dict[str, Any],
    ) -> RatchetEvaluation:
        prev_best = self._best_score if self._best_score >= 0.0 else 0.0
        if self._best_score < 0.0 or candidate_score >= self._best_score - 1e-9:
            improved = self._best_score < 0.0 or candidate_score > self._best_score + 1e-9
            self._best_score = max(self._best_score, candidate_score)
            self._best_snapshot = copy.deepcopy(state_snapshot)
            reason = (
                f"Итерация {iteration}: рост метрики ({prev_best:.3f} -> {self._best_score:.3f})"
                if improved
                else f"Итерация {iteration}: уровень сохранен ({self._best_score:.3f})"
            )
            verdict = RatchetEvaluation(
                iteration=iteration,
                candidate_score=candidate_score,
                previous_best_score=prev_best,
                effective_score=self._best_score,
                accepted=True,
                rolled_back=False,
                active_snapshot=copy.deepcopy(self._best_snapshot),
                reason_ru=reason,
            )
        else:
            verdict = RatchetEvaluation(
                iteration=iteration,
                candidate_score=candidate_score,
                previous_best_score=prev_best,
                effective_score=self._best_score,
                accepted=False,
                rolled_back=True,
                active_snapshot=copy.deepcopy(self._best_snapshot),
                reason_ru=(
                    f"Итерация {iteration}: откат регрессии ({candidate_score:.3f} < "
                    f"{self._best_score:.3f}) — восстановлен лучший профиль."
                ),
            )
        self._history.append(verdict)
        return verdict


class LlmExperienceStore:
    """Thread-safe and multi-process-safe PostgreSQL ledger of LLM/САР successes and failures."""

    def __init__(
        self,
        db_path: Path | None = None,
        *,
        dsn: str | None = None,
        schema: str = "public",
    ) -> None:
        self._db_path = db_path
        self._dsn = (dsn or "").strip() or None
        self._schema = schema
        self._lock = threading.RLock()
        self._db: SqlAdapter = build_sql_adapter(dsn=self._dsn, schema=schema, db_path=db_path)
        with self._lock:
            self._db.execute(
                """
                CREATE TABLE IF NOT EXISTS llm_experience (
                    record_id TEXT PRIMARY KEY,
                    timestamp_ms BIGINT NOT NULL,
                    service_domain TEXT NOT NULL,
                    step_suffix TEXT NOT NULL,
                    action_kind TEXT NOT NULL,
                    outcome TEXT NOT NULL,
                    selector_key TEXT NOT NULL,
                    selector_json TEXT NOT NULL,
                    branch_key TEXT NOT NULL,
                    screen_signature TEXT NOT NULL,
                    detail_ru TEXT NOT NULL,
                    iteration INTEGER NOT NULL,
                    score_before DOUBLE PRECISION,
                    score_after DOUBLE PRECISION
                )
                """
            )
            self._db.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_llm_exp_domain_step
                ON llm_experience (service_domain, step_suffix, outcome)
                """
            )

    @property
    def backend_kind(self) -> DatabaseBackendKind:
        return self._db.backend_kind

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def upsert_historical_record(self, rec: ExperienceOutcomeRecord) -> None:
        """Idempotently import a historical experience record preserving its `record_id`."""
        sel_key = canonical_selector_key(rec.selector)
        sel_hash = hashlib.sha256(sel_key.encode("utf-8")).hexdigest()[:24] if sel_key else ""
        with self._lock:
            self._db.execute(
                """
                INSERT INTO llm_experience (
                    record_id, timestamp_ms, service_domain, step_suffix, action_kind,
                    outcome, selector_key, selector_json, branch_key, screen_signature,
                    detail_ru, iteration, score_before, score_after
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT(record_id) DO NOTHING
                """,
                (
                    rec.record_id,
                    rec.timestamp_ms,
                    _norm_domain(rec.service_domain),
                    rec.step_suffix.strip() or "unknown_step",
                    rec.action_kind.strip() or "step_attempt",
                    rec.outcome,
                    sel_hash,
                    sel_key,
                    rec.branch_key or "",
                    rec.screen_signature,
                    rec.detail_ru[:300],
                    max(0, rec.iteration),
                    rec.score_before,
                    rec.score_after,
                ),
            )

    def record_outcome(
        self,
        *,
        service_domain: str,
        step_suffix: str,
        action_kind: str,
        outcome: ExperienceOutcomeKind,
        selector: dict[str, Any] | None = None,
        branch_key: str | None = None,
        screen_signature: str = "",
        detail_ru: str = "",
        iteration: int = 0,
        score_before: float | None = None,
        score_after: float | None = None,
    ) -> ExperienceOutcomeRecord:
        norm_domain = _norm_domain(service_domain)
        cleaned_suffix = step_suffix.strip() or "unknown_step"
        effective_outcome: ExperienceOutcomeKind = outcome
        cleaned_detail = detail_ru.strip()

        # Hard safety rule: never record a CAPTCHA/security widget selector as a "success"
        if effective_outcome == "success" and _contains_forbidden_security_selector(selector):
            effective_outcome = "failure"
            cleaned_detail = "Safety Interlock: селектор защитного виджета запрещен к обучению"

        sel_key = canonical_selector_key(selector)
        sel_hash = hashlib.sha256(sel_key.encode("utf-8")).hexdigest()[:24] if sel_key else ""
        rec = ExperienceOutcomeRecord(
            record_id=str(uuid.uuid4()),
            timestamp_ms=int(time.time() * 1000),
            service_domain=norm_domain,
            step_suffix=cleaned_suffix,
            action_kind=action_kind.strip() or "step_attempt",
            outcome=effective_outcome,
            selector=dict(selector) if selector else None,
            branch_key=branch_key.strip() if branch_key else None,
            screen_signature=screen_signature.strip(),
            detail_ru=cleaned_detail[:300],
            iteration=max(0, iteration),
            score_before=score_before,
            score_after=score_after,
        )
        with self._lock:
            self._db.execute(
                """
                INSERT INTO llm_experience (
                    record_id, timestamp_ms, service_domain, step_suffix, action_kind,
                    outcome, selector_key, selector_json, branch_key, screen_signature,
                    detail_ru, iteration, score_before, score_after
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    rec.record_id,
                    rec.timestamp_ms,
                    rec.service_domain,
                    rec.step_suffix,
                    rec.action_kind,
                    rec.outcome,
                    sel_hash,
                    sel_key,
                    rec.branch_key or "",
                    rec.screen_signature,
                    rec.detail_ru,
                    rec.iteration,
                    rec.score_before,
                    rec.score_after,
                ),
            )
        return rec

    def is_selector_known_failed(
        self,
        service_domain: str,
        step_suffix: str,
        selector: dict[str, Any] | None,
    ) -> bool:
        """Return True if `selector` failed on `(service_domain, step_suffix)` with 0 successes."""
        if not selector:
            return False
        norm_domain = _norm_domain(service_domain)
        cleaned_suffix = step_suffix.strip()
        sel_key = canonical_selector_key(selector)
        sel_hash = hashlib.sha256(sel_key.encode("utf-8")).hexdigest()[:24]
        with self._lock:
            rows = self._db.fetchall(
                """
                SELECT outcome, COUNT(*) AS cnt
                FROM llm_experience
                WHERE service_domain = %s AND step_suffix = %s AND selector_key = %s
                GROUP BY outcome
                """,
                (norm_domain, cleaned_suffix, sel_hash),
            )
        counts = {str(r["outcome"]): int(r["cnt"]) for r in rows}
        return counts.get("failure", 0) > 0 and counts.get("success", 0) == 0

    def build_prompt_memory(
        self,
        service_domain: str,
        step_suffix: str = "",
        *,
        limit: int = 6,
    ) -> dict[str, Any]:
        """Build few-shot self-learning context (`verified_successes` & `forbidden_failures`)."""
        norm_domain = _norm_domain(service_domain)
        cleaned_suffix = step_suffix.strip()
        with self._lock:
            if cleaned_suffix:
                succ_rows = self._db.fetchall(
                    """
                    SELECT service_domain, step_suffix, action_kind,
                           selector_json, branch_key, detail_ru
                    FROM llm_experience
                    WHERE outcome = 'success' AND (service_domain = %s OR step_suffix = %s)
                    ORDER BY CASE
                        WHEN service_domain = %s AND step_suffix = %s THEN 1
                        ELSE 0
                    END DESC, timestamp_ms DESC
                    LIMIT %s
                    """,
                    (norm_domain, cleaned_suffix, norm_domain, cleaned_suffix, limit * 2),
                )
                fail_rows = self._db.fetchall(
                    """
                    SELECT step_suffix, action_kind, selector_json, branch_key, detail_ru
                    FROM llm_experience
                    WHERE outcome = 'failure' AND service_domain = %s AND step_suffix = %s
                    ORDER BY timestamp_ms DESC
                    LIMIT %s
                    """,
                    (norm_domain, cleaned_suffix, limit * 2),
                )
            else:
                succ_rows = self._db.fetchall(
                    """
                    SELECT service_domain, step_suffix, action_kind,
                           selector_json, branch_key, detail_ru
                    FROM llm_experience
                    WHERE outcome = 'success' AND service_domain = %s
                    ORDER BY timestamp_ms DESC
                    LIMIT %s
                    """,
                    (norm_domain, limit * 2),
                )
                fail_rows = self._db.fetchall(
                    """
                    SELECT step_suffix, action_kind, selector_json, branch_key, detail_ru
                    FROM llm_experience
                    WHERE outcome = 'failure' AND service_domain = %s
                    ORDER BY timestamp_ms DESC
                    LIMIT %s
                    """,
                    (norm_domain, limit * 2),
                )

        verified_successes: list[dict[str, Any]] = []
        seen_succ: set[str] = set()
        for r in succ_rows:
            raw_sel = str(r["selector_json"] or "")
            dedup = f"{r['service_domain']}|{r['step_suffix']}|{raw_sel}|{r['branch_key']}"
            if dedup in seen_succ:
                continue
            seen_succ.add(dedup)
            item: dict[str, Any] = {
                "domain": str(r["service_domain"]),
                "step_suffix": str(r["step_suffix"]),
                "action": str(r["action_kind"]),
                "detail_ru": str(r["detail_ru"]),
            }
            if raw_sel:
                item["selector"] = json.loads(raw_sel)
            if r["branch_key"]:
                item["branch"] = str(r["branch_key"])
            verified_successes.append(item)
            if len(verified_successes) >= limit:
                break

        forbidden_failures: list[dict[str, Any]] = []
        seen_fail: set[str] = set()
        for r in fail_rows:
            raw_sel = str(r["selector_json"] or "")
            dedup = f"{r['step_suffix']}|{raw_sel}|{r['branch_key']}|{r['action_kind']}"
            if dedup in seen_fail:
                continue
            seen_fail.add(dedup)
            f_item: dict[str, Any] = {
                "step_suffix": str(r["step_suffix"]),
                "action": str(r["action_kind"]),
                "reason_failed_ru": str(r["detail_ru"]),
            }
            if raw_sel:
                f_item["forbidden_selector"] = json.loads(raw_sel)
            if r["branch_key"]:
                f_item["failed_branch"] = str(r["branch_key"])
            forbidden_failures.append(f_item)
            if len(forbidden_failures) >= limit:
                break

        return {
            "verified_successes": verified_successes,
            "forbidden_failures": forbidden_failures,
        }

    def list_records(
        self,
        service_domain: str | None = None,
        *,
        limit: int = 50,
    ) -> list[ExperienceOutcomeRecord]:
        with self._lock:
            if service_domain and service_domain.strip():
                dom = normalize_service_domain(service_domain)
                rows = self._db.fetchall(
                    """
                    SELECT * FROM llm_experience
                    WHERE service_domain = %s
                    ORDER BY timestamp_ms DESC
                    LIMIT %s
                    """,
                    (dom, max(1, limit)),
                )
            else:
                rows = self._db.fetchall(
                    """
                    SELECT * FROM llm_experience
                    ORDER BY timestamp_ms DESC
                    LIMIT %s
                    """,
                    (max(1, limit),),
                )
        return [self._row_to_record(r) for r in rows]

    def summary(self, *, recent_limit: int = 25) -> ExperienceSummary:
        with self._lock:
            agg_rows = self._db.fetchall(
                """
                SELECT
                    service_domain,
                    SUM(CASE WHEN outcome = 'success' THEN 1 ELSE 0 END) AS succ_cnt,
                    SUM(CASE WHEN outcome = 'failure' THEN 1 ELSE 0 END) AS fail_cnt,
                    COUNT(DISTINCT CASE
                        WHEN outcome = 'success' AND selector_key != '' THEN selector_key
                        ELSE NULL
                    END) AS sel_cnt
                FROM llm_experience
                GROUP BY service_domain
                ORDER BY service_domain ASC
                """
            )
            recent_rows = self._db.fetchall(
                """
                SELECT * FROM llm_experience
                ORDER BY timestamp_ms DESC
                LIMIT %s
                """,
                (max(1, recent_limit),),
            )

        by_dom: dict[str, DomainExperienceStats] = {}
        total_succ = 0
        total_fail = 0
        for r in agg_rows:
            dom = str(r["service_domain"])
            s_cnt = int(r["succ_cnt"] or 0)
            f_cnt = int(r["fail_cnt"] or 0)
            v_cnt = int(r["sel_cnt"] or 0)
            total_succ += s_cnt
            total_fail += f_cnt
            by_dom[dom] = DomainExperienceStats(
                service_domain=dom,
                successes=s_cnt,
                failures=f_cnt,
                verified_selectors_count=v_cnt,
            )

        return ExperienceSummary(
            total_records=total_succ + total_fail,
            total_successes=total_succ,
            total_failures=total_fail,
            by_domain=by_dom,
            recent_records=[self._row_to_record(r) for r in recent_rows],
        )

    @staticmethod
    def _row_to_record(row: Mapping[str, Any]) -> ExperienceOutcomeRecord:
        raw_sel = str(row["selector_json"] or "")
        sel_obj = json.loads(raw_sel) if raw_sel else None
        raw_outcome = str(row["outcome"])
        outcome_lit: ExperienceOutcomeKind = "success" if raw_outcome == "success" else "failure"
        return ExperienceOutcomeRecord(
            record_id=str(row["record_id"]),
            timestamp_ms=int(row["timestamp_ms"]),
            service_domain=str(row["service_domain"]),
            step_suffix=str(row["step_suffix"]),
            action_kind=str(row["action_kind"]),
            outcome=outcome_lit,
            selector=sel_obj if isinstance(sel_obj, dict) else None,
            branch_key=str(row["branch_key"]) if row["branch_key"] else None,
            screen_signature=str(row["screen_signature"] or ""),
            detail_ru=str(row["detail_ru"] or ""),
            iteration=int(row["iteration"] or 0),
            score_before=float(row["score_before"]) if row["score_before"] is not None else None,
            score_after=float(row["score_after"]) if row["score_after"] is not None else None,
        )
