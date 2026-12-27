import React, { useState } from "react";
import { apiClient } from "../api/client";
import type {
  ExecutionModulesSnapshot,
  GatewayQuotaProbeResult,
  LlmUsageSummary,
  UpdateModulesPayload,
} from "../types/protocol";

interface Props {
  modules: ExecutionModulesSnapshot | null;
  onUpdate: (payload: UpdateModulesPayload) => void;
}

const OPERATION_LABELS_RU: Record<string, string> = {
  ai_branch: "AI-ветвления графа",
  ai_healing: "AI-саморемонт шагов",
  ai_verification: "Проверка блоков САР",
  ai_coach: "ИИ-коуч сценариев",
  ai_generator: "Генератор сборок",
  other: "Прочие вызовы",
};

function formatTokens(n: number): string {
  if (n >= 1_000_000) {
    return `${(n / 1_000_000).toFixed(2)}M`;
  }
  if (n >= 10_000) {
    return `${(n / 1_000).toFixed(1)}k`;
  }
  return n.toLocaleString("ru-RU");
}

export const AiModulesPanel: React.FC<Props> = ({ modules, onUpdate }) => {
  const [probing, setProbing] = useState(false);
  const [resetting, setResetting] = useState(false);
  const [localProbe, setLocalProbe] = useState<GatewayQuotaProbeResult | null>(null);
  const [localUsageOverride, setLocalUsageOverride] = useState<LlmUsageSummary | null>(null);
  const [probeError, setProbeError] = useState<string | null>(null);

  if (!modules) {
    return null;
  }

  const isSequentialOnly =
    !modules.graph_fsm_enabled &&
    !modules.ai_branching_enabled &&
    !modules.ai_healing_enabled;

  const usage: LlmUsageSummary | undefined = localUsageOverride ?? modules.llm_usage;
  const activeProbe: GatewayQuotaProbeResult | null =
    localProbe ?? usage?.last_quota_probe ?? null;
  const opEntries = usage ? Object.entries(usage.by_operation) : [];

  const handleProbeQuota = async () => {
    setProbing(true);
    setProbeError(null);
    try {
      const res = await apiClient.probeAiQuota();
      setLocalProbe(res);
    } catch (err) {
      setProbeError(err instanceof Error ? err.message : "Ошибка проверки шлюза");
    } finally {
      setProbing(false);
    }
  };

  const handleResetUsage = async () => {
    setResetting(true);
    setProbeError(null);
    try {
      const snap = await apiClient.resetAiUsage();
      setLocalUsageOverride(snap);
    } catch (err) {
      setProbeError(err instanceof Error ? err.message : "Ошибка сброса статистики");
    } finally {
      setResetting(false);
    }
  };

  return (
    <section
      className="card-panel ai-modules-panel"
      aria-label="Модули исполнения и AI-супервизор"
    >
      <div className="panel-title-row">
        <h2>🧩 Модули исполнения и AI-супервизор</h2>
        <span
          className={`status-pill ${
            modules.circuit_open
              ? "status-paused_operator"
              : isSequentialOnly
                ? ""
                : "status-completed"
          }`}
        >
          {modules.effective_mode_label_ru}
        </span>
      </div>

      <div className="ai-gateway-meta">
        <span>
          Шлюз: <strong>{modules.ai_base_url}</strong> • Модель:{" "}
          <strong>{modules.ai_model}</strong> ({modules.ai_protocol}
          {modules.ai_effort ? `, effort=${modules.ai_effort}` : ""})
        </span>
        <span>
          Ключ:{" "}
          <strong>
            {modules.ai_configured
              ? modules.masked_api_key || "подключен"
              : "не задан (работает без AI)"}
          </strong>{" "}
          • Вызовов AI:{" "}
          <strong>{usage ? usage.total_calls : modules.total_ai_calls}</strong>
          {modules.last_latency_ms !== null ? ` (${modules.last_latency_ms} мс)` : ""}
          {modules.auto_fallback_count > 0
            ? ` • Фолбэков: ${modules.auto_fallback_count}`
            : ""}
        </span>
      </div>

      {modules.circuit_open && (
        <div className="circuit-alert-banner" role="alert">
          <div>
            <strong>⚡ Сработал авто-фолбэк без AI:</strong>{" "}
            {modules.degraded_reason ??
              "Лимит запросов исчерпан или AI-шлюз временно недоступен. Сценарии выполняются по резервному последовательному маршруту."}
          </div>
          <button
            type="button"
            className="btn btn-warning btn-compact"
            onClick={() => onUpdate({ reset_circuit: true })}
          >
            🔄 Сбросить блокировку лимита AI
          </button>
        </div>
      )}

      <div
        className="settings-field-card"
        data-testid="llm-usage-telemetry-card"
        style={{ marginTop: "10px", marginBottom: "12px" }}
      >
        <div
          className="panel-title-row"
          style={{ marginBottom: "8px", gap: "8px", flexWrap: "wrap" }}
        >
          <strong>📊 Статистика расхода и лимиты LLM</strong>
          <div style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
            <button
              type="button"
              data-testid="probe-ai-quota-btn"
              className="btn btn-secondary btn-compact"
              disabled={probing}
              onClick={handleProbeQuota}
            >
              {probing ? "⏳ Проверка..." : "🔍 Проверить лимиты шлюза"}
            </button>
            <button
              type="button"
              data-testid="reset-ai-usage-btn"
              className="btn btn-secondary btn-compact"
              disabled={resetting}
              onClick={handleResetUsage}
            >
              {resetting ? "..." : "🧹 Сбросить счётчик"}
            </button>
          </div>
        </div>

        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))",
            gap: "8px",
            fontSize: "0.86rem",
          }}
        >
          <div>
            <div>Вызовы (сегодня / всего):</div>
            <strong>
              {usage ? `${usage.today_calls} / ${usage.total_calls}` : `0 / ${modules.total_ai_calls}`}
            </strong>
            {usage?.daily_call_utilization_pct !== null &&
            usage?.daily_call_utilization_pct !== undefined
              ? ` (${usage.daily_call_utilization_pct}% лимита)`
              : ""}
          </div>
          <div>
            <div>Токены (сегодня / всего):</div>
            <strong data-testid="llm-total-tokens">
              {usage
                ? `${formatTokens(usage.today_total_tokens)} / ${formatTokens(usage.total_tokens)}`
                : "0 / 0"}
            </strong>
            {usage?.daily_token_utilization_pct !== null &&
            usage?.daily_token_utilization_pct !== undefined
              ? ` (${usage.daily_token_utilization_pct}%)`
              : ""}
          </div>
          <div>
            <div>Детализация токенов:</div>
            <span>
              вход <strong>{formatTokens(usage?.input_tokens ?? 0)}</strong> • выход{" "}
              <strong>{formatTokens(usage?.output_tokens ?? 0)}</strong>
              {(usage?.cached_tokens ?? 0) > 0
                ? ` • кэш ${formatTokens(usage?.cached_tokens ?? 0)}`
                : ""}
              {(usage?.reasoning_tokens ?? 0) > 0
                ? ` • мысли ${formatTokens(usage?.reasoning_tokens ?? 0)}`
                : ""}
            </span>
          </div>
          <div>
            <div>Срабатываний 429 (квота):</div>
            <strong>{usage?.quota_exhausted_calls ?? 0}</strong>
            {usage?.avg_latency_ms ? ` • средн. ${usage.avg_latency_ms} мс` : ""}
          </div>
        </div>

        {opEntries.length > 0 && (
          <div style={{ marginTop: "8px", fontSize: "0.82rem", opacity: 0.9 }}>
            По контурам:{" "}
            {opEntries.map(([opKey, bucket], idx) => (
              <span key={opKey}>
                {idx > 0 ? " • " : ""}
                {OPERATION_LABELS_RU[opKey] ?? opKey}:{" "}
                <strong>
                  {bucket.calls} выз. ({formatTokens(bucket.total_tokens)} ток.)
                </strong>
              </span>
            ))}
          </div>
        )}

        {usage?.rate_limits &&
          (usage.rate_limits.remaining_requests !== null ||
            usage.rate_limits.remaining_tokens !== null) && (
            <div style={{ marginTop: "6px", fontSize: "0.82rem" }}>
              Заголовки квот шлюза: остаток запросов{" "}
              <strong>{usage.rate_limits.remaining_requests ?? "—"}</strong>
              {usage.rate_limits.limit_requests !== null
                ? ` / ${usage.rate_limits.limit_requests}`
                : ""}
              {usage.rate_limits.remaining_tokens !== null
                ? ` • остаток токенов ${formatTokens(usage.rate_limits.remaining_tokens)}`
                : ""}
            </div>
          )}

        {activeProbe && (
          <div
            data-testid="llm-quota-probe-banner"
            style={{
              marginTop: "8px",
              padding: "6px 10px",
              borderRadius: "6px",
              fontSize: "0.83rem",
              background: activeProbe.quota_exhausted || !activeProbe.key_valid
                ? "rgba(239, 68, 68, 0.14)"
                : "rgba(34, 197, 94, 0.12)",
            }}
          >
            <strong>
              {activeProbe.quota_exhausted
                ? "⚠️ Лимит исчерпан: "
                : activeProbe.key_valid
                  ? "✅ Статус шлюза: "
                  : "❌ Ошибка ключа: "}
            </strong>
            {activeProbe.message_ru}
          </div>
        )}

        {probeError && (
          <div style={{ marginTop: "6px", color: "#ef4444", fontSize: "0.83rem" }}>
            {probeError}
          </div>
        )}
      </div>

      <div className="modules-preset-row">
        <button
          type="button"
          className={`btn btn-compact ${
            modules.graph_fsm_enabled &&
            modules.ai_branching_enabled &&
            modules.ai_healing_enabled &&
            !modules.circuit_open
              ? "btn-primary"
              : "btn-secondary"
          }`}
          onClick={() => onUpdate({ preset: "hybrid_full" })}
        >
          🤖 Гибрид (Граф FSM + AI)
        </button>
        <button
          type="button"
          className={`btn btn-compact ${
            modules.graph_fsm_enabled &&
            !modules.ai_branching_enabled &&
            !modules.ai_healing_enabled
              ? "btn-primary"
              : "btn-secondary"
          }`}
          onClick={() => onUpdate({ preset: "graph_no_ai" })}
        >
          🔀 Граф FSM без AI
        </button>
        <button
          type="button"
          className={`btn btn-compact ${isSequentialOnly ? "btn-primary" : "btn-secondary"}`}
          onClick={() => onUpdate({ preset: "sequential_only" })}
        >
          ➡ Простой последовательный сценарий
        </button>
      </div>

      <p className="modules-hint-note">
        Визуальные блоки «🟠 Условие» на Make.com Canvas всегда выполняют проверку своих
        веток «Да / Нет». Пресет «Простой последовательный сценарий» отключает внешние
        вызовы AI и линейно обходит старые плоские YAML-файлы без блоков.
      </p>

      <div className="modules-toggles-grid">
        <label className="module-checkbox-card">
          <input
            type="checkbox"
            checked={modules.graph_fsm_enabled}
            onChange={(e) => onUpdate({ graph_fsm_enabled: e.target.checked })}
          />
          <span>Графовый FSM (ветвления сценария)</span>
        </label>

        <label className="module-checkbox-card">
          <input
            type="checkbox"
            checked={modules.ai_branching_enabled}
            onChange={(e) => onUpdate({ ai_branching_enabled: e.target.checked })}
          />
          <span>AI-ветвления (ai_branch)</span>
        </label>

        <label className="module-checkbox-card">
          <input
            type="checkbox"
            checked={modules.ai_healing_enabled}
            onChange={(e) => onUpdate({ ai_healing_enabled: e.target.checked })}
          />
          <span>AI-саморемонт и мониторинг сбоев</span>
        </label>

        <label className="module-checkbox-card">
          <input
            type="checkbox"
            checked={modules.ai_vision_enabled}
            onChange={(e) => onUpdate({ ai_vision_enabled: e.target.checked })}
          />
          <span>AI Vision (кадр экрана PFVF)</span>
        </label>

        <label className="module-checkbox-card">
          <input
            type="checkbox"
            checked={modules.auto_sequential_fallback}
            onChange={(e) => onUpdate({ auto_sequential_fallback: e.target.checked })}
          />
          <span>Авто-фолбэк при лимите/недоступности AI</span>
        </label>
      </div>
    </section>
  );
};
