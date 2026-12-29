import React, { useState } from "react";
import type { SystemKeyName } from "../api/client";
import type { IncidentDecisionAction, RunState } from "../types/protocol";

interface Props {
  hasDevice: boolean;
  activeRun: RunState | null;
  delayScale: number;
  onChangeDelayScale: (scale: number) => void;
  pauseOnError: boolean;
  onChangePauseOnError: (next: boolean) => void;
  onStart: () => void;
  onPause: () => void;
  onResolve: (
    decision: IncidentDecisionAction,
    note: string,
    operatorGuidance?: string
  ) => void;
  onStop: () => void;
  onResetDevice: () => void;
  onManualTypeText: (text: string) => void;
  onManualTypeAndEnter: (text: string) => void;
  onPressSystemKey: (key: SystemKeyName) => void;
}

export const RunControlsBar: React.FC<Props> = ({
  hasDevice,
  activeRun,
  delayScale,
  onChangeDelayScale,
  pauseOnError,
  onChangePauseOnError,
  onStart,
  onPause,
  onResolve,
  onStop,
  onResetDevice,
  onManualTypeText,
  onManualTypeAndEnter,
  onPressSystemKey,
}) => {
  const [operatorNote, setOperatorNote] = useState<string>("");
  const [operatorGuidance, setOperatorGuidance] = useState<string>("");
  const [quickCardText, setQuickCardText] = useState<string>("");

  const status = activeRun?.status;
  const isActive =
    status === "running" || status === "paused" || status === "paused_operator";
  const isPaused = status === "paused" || status === "paused_operator";

  const triggerResolve = (
    decision: IncidentDecisionAction,
    guidanceText: string = ""
  ) => {
    onResolve(decision, operatorNote, guidanceText);
    setOperatorNote("");
    if (guidanceText) {
      setOperatorGuidance("");
    }
  };

  const handleQuickTypeSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!hasDevice || !quickCardText) return;
    onManualTypeText(quickCardText);
    setQuickCardText("");
  };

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
            ⏸ Пауза (взять управление)
          </button>
        )}

        {isPaused && (
          <button
            type="button"
            className="btn btn-success btn-large"
            onClick={() => triggerResolve("retry_step")}
          >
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

        <label className="overlay-toggle hitl-toggle">
          <input
            type="checkbox"
            checked={pauseOnError}
            onChange={(e) => onChangePauseOnError(e.target.checked)}
          />
          <span>
            Умная пауза при нештатном экране / ошибке (сбор инцидентов вместо падения)
          </span>
        </label>
      </div>

      {isPaused && activeRun && (
        <div className="operator-alert-card" role="region" aria-label="Карточка решения оператора">
          <div className="operator-alert-header">
            <strong>
              ⚠ Ожидается действие оператора • Шаг{" "}
              {Math.min(activeRun.total_steps, activeRun.current_step_index + 1)} из{" "}
              {activeRun.total_steps}
              {activeRun.current_step_id ? ` («${activeRun.current_step_id}»)` : ""}
            </strong>
          </div>

          <p className="operator-alert-msg">
            {activeRun.operator_message ??
              "Выполнение приостановлено. Вы можете вручную кликать и печатать на экране смартфона слева, затем выбрать действие ниже."}
          </p>

          <form className="manual-type-bar" onSubmit={handleQuickTypeSubmit}>
            <input
              type="text"
              value={quickCardText}
              onChange={(e) => setQuickCardText(e.target.value)}
              placeholder="Быстрый ввод текста / кода в активное поле смартфона..."
              aria-label="Быстрый ввод текста из карточки оператора"
            />
            <button
              type="submit"
              className="btn btn-secondary btn-compact"
              disabled={!hasDevice || !quickCardText}
            >
              Отправить
            </button>
            <button
              type="button"
              className="btn btn-primary btn-compact"
              disabled={!hasDevice || !quickCardText}
              onClick={() => {
                onManualTypeAndEnter(quickCardText);
                setQuickCardText("");
              }}
            >
              Отправить + ↵
            </button>
            <button
              type="button"
              className="btn btn-secondary btn-compact"
              disabled={!hasDevice}
              onClick={() => onPressSystemKey("backspace")}
              title="Стереть символ"
            >
              ⌫ Стереть в поле
            </button>
          </form>

          <input
            type="text"
            className="operator-note-input"
            value={operatorGuidance}
            onChange={(e) => setOperatorGuidance(e.target.value)}
            placeholder='Подскажите агенту действие (напр.: Нажми "Sign in")...'
          />
          {operatorGuidance.trim() && (
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => triggerResolve("retry_step", operatorGuidance)}
            >
              🤖 Повторить совет оператора, перепроверить и запомнить
            </button>
          )}
          <input
            type="text"
            className="operator-note-input"
            value={operatorNote}
            onChange={(e) => setOperatorNote(e.target.value)}
            placeholder="Комментарий к ситуации для базы обучения сценариев (необязательно)..."
          />

          <div className="operator-decision-buttons">
            <button
              type="button"
              className="btn btn-success"
              onClick={() => triggerResolve("retry_step")}
            >
              ▶ Повторить шаг и продолжить
            </button>
            <button
              type="button"
              className="btn btn-warning"
              onClick={() => triggerResolve("skip_step")}
            >
              ⏭ Пропустить шаг
            </button>
            <button
              type="button"
              className="btn btn-danger"
              onClick={() => triggerResolve("fail_run")}
            >
              ✕ Завершить на ошибку (в журнал)
            </button>
          </div>
        </div>
      )}
    </section>
  );
};
