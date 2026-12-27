import React, { useEffect, useState } from "react";
import type {
  ExecutionModulesSnapshot,
  UpdateModulesPayload,
} from "../types/protocol";
import { AiModulesPanel } from "./AiModulesPanel";

export type SettingsTabId = "execution" | "ai";

interface Props {
  open: boolean;
  initialTab?: SettingsTabId;
  onClose: () => void;
  delayScale: number;
  onChangeDelayScale: (scale: number) => void;
  pauseOnError: boolean;
  onChangePauseOnError: (next: boolean) => void;
  showOverlay: boolean;
  onToggleOverlay: (next: boolean) => void;
  inspectorMode: boolean;
  onToggleInspectorMode: (next: boolean) => void;
  aiModules: ExecutionModulesSnapshot | null;
  onUpdateAiModules: (payload: UpdateModulesPayload) => void;
}

export const SettingsModal: React.FC<Props> = ({
  open,
  initialTab = "execution",
  onClose,
  delayScale,
  onChangeDelayScale,
  pauseOnError,
  onChangePauseOnError,
  showOverlay,
  onToggleOverlay,
  inspectorMode,
  onToggleInspectorMode,
  aiModules,
  onUpdateAiModules,
}) => {
  const [activeTab, setActiveTab] = useState<SettingsTabId>(initialTab);

  useEffect(() => {
    if (open) {
      setActiveTab(initialTab);
    }
  }, [open, initialTab]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div
      className="make-modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Настройки платформы"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="make-modal-window">
        <div className="make-modal-header">
          <div>
            <h2>⚙️ Настройки студии и выполнения</h2>
            <span className="flow-subtitle">
              Параметры таймингов моторики, обработки инцидентов и модулей AI-супервизора
            </span>
          </div>
          <button
            type="button"
            data-testid="close-settings-btn"
            className="btn btn-secondary btn-compact"
            onClick={onClose}
          >
            ✕ Закрыть
          </button>
        </div>

        <div className="make-modal-tabs" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "execution"}
            className={`make-tab-btn ${activeTab === "execution" ? "active" : ""}`}
            onClick={() => setActiveTab("execution")}
          >
            ⚡ Тайминги и выполнение
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "ai"}
            className={`make-tab-btn ${activeTab === "ai" ? "active" : ""}`}
            onClick={() => setActiveTab("ai")}
          >
            🤖 Модули исполнения и AI-супервизор
          </button>
        </div>

        <div className="make-modal-body">
          {activeTab === "execution" ? (
            <div className="settings-section-stack">
              <div className="settings-field-card">
                <label htmlFor="speed-select" className="settings-label">
                  Режим таймингов моторики:
                </label>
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

              <label className="settings-toggle-card">
                <input
                  type="checkbox"
                  checked={pauseOnError}
                  onChange={(e) => onChangePauseOnError(e.target.checked)}
                />
                <div>
                  <strong>Умная пауза при нештатном экране / ошибке (HITL)</strong>
                  <p>
                    При появлении неожиданного окна или проверки безопасности сценарий не падает,
                    а ждет решения оператора.
                  </p>
                </div>
              </label>

              <label className="settings-toggle-card">
                <input
                  type="checkbox"
                  checked={showOverlay}
                  onChange={(e) => onToggleOverlay(e.target.checked)}
                />
                <div>
                  <strong>Показывать биометрические точки касаний на экране в дашборде</strong>
                  <p>
                    Отображает красную точку каждого нажатия /dev/uinput и траектории Безье на
                    потоке смартфона.
                  </p>
                </div>
              </label>

              <label className="settings-toggle-card">
                <input
                  type="checkbox"
                  checked={inspectorMode}
                  onChange={(e) => onToggleInspectorMode(e.target.checked)}
                />
                <div>
                  <strong>Режим Инспектора шагов (UI-дерево + OCR)</strong>
                  <p>
                    Позволяет кликнуть по элементу на экране смартфона для просмотра его resource-id
                    и генерации шага YAML.
                  </p>
                </div>
              </label>
            </div>
          ) : (
            <AiModulesPanel modules={aiModules} onUpdate={onUpdateAiModules} />
          )}
        </div>
      </div>
    </div>
  );
};
