import React from "react";
import type { ScenarioIncidentDto } from "../types/protocol";

const DECISION_LABELS_RU: Record<string, string> = {
  retry_step: "Повтор шага",
  skip_step: "Шаг пропущен",
  fail_run: "Переведено в ошибку",
  tap_element_and_retry: "Закрыта помеха + повтор",
  swipe_and_retry: "Доскролл экрана + повтор",
  jump_to_step: "Переход по графу",
  patch_step_and_retry: "Горячий JSON-патч САР + повтор",
  navigate_back_and_retry: "Возврат назад (Domain Guard) + повтор",
};

interface Props {
  incidents: ScenarioIncidentDto[];
}

export const IncidentHistoryPanel: React.FC<Props> = ({ incidents }) => {
  return (
    <section
      className="card-panel incidents-panel"
      aria-label="Журнал нештатных ситуаций и решений оператора"
    >
      <div className="panel-title-row">
        <h2>Журнал нештатных ситуаций (база обучения сценариев и AI-помощника)</h2>
        <span className="status-pill">Записей: {incidents.length}</span>
      </div>

      {incidents.length === 0 ? (
        <p className="empty-log">
          Нештатных ситуаций пока не возникало. Любой новый или неожиданный экран во время
          выполнения сценария автоматически сохранится здесь со списком найденных элементов и
          принятым решением оператора (или AI-помощника).
        </p>
      ) : (
        <div className="incident-list">
          {incidents.map((inc) => {
            const timeStr = new Date(inc.created_at_ms).toLocaleTimeString("ru-RU");
            const decisionText = inc.decision
              ? DECISION_LABELS_RU[inc.decision] ?? inc.decision
              : "Ожидает решения";
            const actorText =
              inc.resolved_by === "ai_advisor"
                ? "🤖 AI-супервизор"
                : inc.resolved_by === "human_operator"
                  ? "👤 Человек-оператор"
                  : "⏸ На паузе";

            return (
              <div key={inc.incident_id} className="incident-item">
                <div className="incident-top-row">
                  <strong>
                    [{timeStr}] {inc.scenario_name} • Шаг {inc.step_index}/{inc.total_steps} «
                    {inc.step_id}»
                  </strong>
                  <span className="incident-badges">
                    {inc.requires_human_security_gate ? (
                      <span className="badge-human-only">🔒 Только человек (проверка/2FA)</span>
                    ) : (
                      <span className="badge-ai-ready">🤖 Доступно AI-супервизору</span>
                    )}
                    <span className={`badge-decision decision-${inc.decision ?? "pending"}`}>
                      {actorText}: {decisionText}
                    </span>
                  </span>
                </div>

                <div className="incident-error">{inc.error_message}</div>

                {inc.screen_activity && (
                  <div className="incident-meta">Экран / URL: {inc.screen_activity}</div>
                )}

                {inc.visible_elements_sample.length > 0 && (
                  <div className="incident-elements">
                    Видимые элементы экрана: {inc.visible_elements_sample.slice(0, 8).join(" • ")}
                  </div>
                )}

                {inc.resolution_note && (
                  <div className="incident-note">Комментарий: {inc.resolution_note}</div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
};
