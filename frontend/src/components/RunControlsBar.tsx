import React from "react";
import type { RunState } from "../types/protocol";

interface Props {
  hasDevice: boolean;
  activeRun: RunState | null;
  delayScale: number;
  onChangeDelayScale: (scale: number) => void;
  onStart: () => void;
  onPause: () => void;
  onResume: () => void;
  onStop: () => void;
  onResetDevice: () => void;
}

export const RunControlsBar: React.FC<Props> = ({
  hasDevice,
  activeRun,
  delayScale,
  onChangeDelayScale,
  onStart,
  onPause,
  onResume,
  onStop,
  onResetDevice,
}) => {
  const status = activeRun?.status;
  const isActive =
    status === "running" || status === "paused" || status === "paused_operator";
  const isPaused = status === "paused" || status === "paused_operator";

  return (
    <section className="card-panel controls-panel" aria-label="Управление выполнением">
      <div className="controls-buttons">
        <button
          type="button"
          className="btn btn-primary btn-large"
          disabled={!hasDevice || isActive}
          onClick={onStart}
        >
          ▶ Запустить сценарий
        </button>

        {status === "running" && (
          <button type="button" className="btn btn-warning btn-large" onClick={onPause}>
            ⏸ Пауза
          </button>
        )}

        {isPaused && (
          <button type="button" className="btn btn-success btn-large" onClick={onResume}>
            ▶ Продолжить
          </button>
        )}

        <button
          type="button"
          className="btn btn-danger btn-large"
          disabled={!isActive}
          onClick={onStop}
        >
          ■ Остановить
        </button>

        <button
          type="button"
          className="btn btn-secondary"
          disabled={!hasDevice || isActive}
          onClick={onResetDevice}
        >
          ↺ Сбросить экран
        </button>
      </div>

      <div className="speed-row">
        <label htmlFor="speed-select">Режим таймингов моторики:</label>
        <select
          id="speed-select"
          value={String(delayScale)}
          onChange={(e) => onChangeDelayScale(Number(e.target.value))}
        >
          <option value="1">1.0× — Естественный темп живого человека</option>
          <option value="0.35">0.35× — Ускоренная демонстрация моторики</option>
          <option value="0">0× — Мгновенный автотест без пауз</option>
        </select>
      </div>
    </section>
  );
};
