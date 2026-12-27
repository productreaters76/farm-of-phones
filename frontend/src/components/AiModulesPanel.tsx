import React from "react";
import type { ExecutionModulesSnapshot, UpdateModulesPayload } from "../types/protocol";

interface Props {
  modules: ExecutionModulesSnapshot | null;
  onUpdate: (payload: UpdateModulesPayload) => void;
}

export const AiModulesPanel: React.FC<Props> = ({ modules, onUpdate }) => {
  if (!modules) {
    return null;
  }

  const isSequentialOnly =
    !modules.graph_fsm_enabled &&
    !modules.ai_branching_enabled &&
    !modules.ai_healing_enabled;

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
          • Вызовов AI: <strong>{modules.total_ai_calls}</strong>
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
