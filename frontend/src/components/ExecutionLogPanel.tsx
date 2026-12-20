import React from "react";
import type { RunState, RunStatus } from "../types/protocol";

const STATUS_LABELS_RU: Record<RunStatus, string> = {
  running: "Выполняется",
  paused: "На паузе",
  paused_operator: "Ожидает оператора",
  completed: "Завершено успешно",
  failed: "Ошибка выполнения",
  stopped: "Остановлено",
};

interface Props {
  activeRun: RunState | null;
}

export const ExecutionLogPanel: React.FC<Props> = ({ activeRun }) => {
  const total = activeRun?.total_steps ?? 0;
  const current = activeRun?.current_step_index ?? 0;
  const pct = total > 0 ? Math.min(100, Math.round((current / total) * 100)) : 0;

  return (
    <section className="card-panel log-panel" aria-label="Журнал выполнения шагов">
      <div className="panel-title-row">
        <h2>Ход выполнения и телеметрия моторики</h2>
        {activeRun && (
          <span className={`status-pill status-${activeRun.status}`}>
            {STATUS_LABELS_RU[activeRun.status]} • Шаг {current} из {total} ({pct}%)
          </span>
        )}
      </div>

      <div className="progress-track" role="progressbar" aria-valuenow={pct}>
        <div className="progress-fill" style={{ width: `${pct}%` }} />
      </div>

      {activeRun?.error_message && (
        <div className="validation-banner err">{activeRun.error_message}</div>
      )}

      <div className="log-list">
        {!activeRun || activeRun.logs.length === 0 ? (
          <p className="empty-log">
            Журнал пуст. Выберите сценарий и нажмите «Запустить сценарий», чтобы наблюдать
            выполнение шагов на экране смартфона.
          </p>
        ) : (
          activeRun.logs.map((entry, idx) => {
            const timeStr = new Date(entry.timestamp_ms).toLocaleTimeString("ru-RU");
            return (
              <div key={`${entry.timestamp_ms}-${idx}`} className={`log-item log-${entry.level}`}>
                <span className="log-time">{timeStr}</span>
                <span className="log-msg">{entry.message}</span>
              </div>
            );
          })
        )}
      </div>
    </section>
  );
};
