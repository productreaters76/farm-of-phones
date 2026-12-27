import React from "react";

export type StudioDrawerId = "scenarios" | "apk" | "entities" | "logs" | null;

interface Props {
  activeDrawer: StudioDrawerId;
  onToggleDrawer: (drawer: Exclude<StudioDrawerId, null>) => void;
  onOpenAddModule: () => void;
  onOpenAiGenerator: () => void;
  onOpenSettings: () => void;
  onLogout?: () => void;
  pendingIncidentsCount: number;
  logsCount: number;
}

export const MakeLeftSidebar: React.FC<Props> = ({
  activeDrawer,
  onToggleDrawer,
  onOpenAddModule,
  onOpenAiGenerator,
  onOpenSettings,
  onLogout,
  pendingIncidentsCount,
  logsCount,
}) => {
  const logBadge = pendingIncidentsCount > 0 ? pendingIncidentsCount : logsCount;

  return (
    <aside className="make-left-rail" aria-label="Боковая панель студии Make">
      <div className="make-brand-mark" title="PhoneFarm Make Studio">
        PF
      </div>

      <nav className="make-rail-nav">
        <button
          type="button"
          className={`make-rail-btn ${activeDrawer === "scenarios" ? "active" : ""}`}
          onClick={() => onToggleDrawer("scenarios")}
          title="Сценарии, загрузка и код YAML"
        >
          <span className="rail-icon">📂</span>
          <span className="rail-lbl">Сценарии</span>
        </button>

        <button
          type="button"
          data-testid="rail-add-module-btn"
          className="make-rail-btn"
          onClick={onOpenAddModule}
          title="Добавить сервисный модуль или развилку на Canvas"
        >
          <span className="rail-icon">➕</span>
          <span className="rail-lbl">Модуль</span>
        </button>

        <button
          type="button"
          data-testid="open-ai-generator-btn"
          className="make-rail-btn accent-ai"
          onClick={onOpenAiGenerator}
          title="Сгенерировать сценарий из промпта или пресета с Grok AI"
        >
          <span className="rail-icon">✨</span>
          <span className="rail-lbl">Grok AI</span>
        </button>

        <button
          type="button"
          data-testid="rail-entities-btn"
          className={`make-rail-btn ${activeDrawer === "entities" ? "active" : ""}`}
          onClick={() => onToggleDrawer("entities")}
          title="Единая БД телефонов-сущностей и доступов (EntityVaultDB)"
        >
          <span className="rail-icon">🗄️</span>
          <span className="rail-lbl">Сущности</span>
        </button>

        <button
          type="button"
          className={`make-rail-btn ${activeDrawer === "apk" ? "active" : ""}`}
          onClick={() => onToggleDrawer("apk")}
          title="Каталог и установка Android .apk"
        >
          <span className="rail-icon">📦</span>
          <span className="rail-lbl">APK</span>
        </button>

        <button
          type="button"
          data-testid="rail-logs-btn"
          className={`make-rail-btn ${activeDrawer === "logs" ? "active" : ""}`}
          onClick={() => onToggleDrawer("logs")}
          title="Журнал выполнения и нештатные ситуации"
        >
          <span className="rail-icon">📜</span>
          <span className="rail-lbl">Журнал</span>
          {logBadge > 0 && (
            <span
              className={`rail-badge ${pendingIncidentsCount > 0 ? "warn" : ""}`}
            >
              {logBadge > 99 ? "99+" : logBadge}
            </span>
          )}
        </button>
      </nav>

      <div className="make-rail-footer">
        <button
          type="button"
          data-testid="open-settings-btn"
          className="make-rail-btn"
          onClick={onOpenSettings}
          title="Настройки таймингов и AI-супервизора"
        >
          <span className="rail-icon">⚙️</span>
          <span className="rail-lbl">Настройки</span>
        </button>
        {onLogout && (
          <button
            type="button"
            data-testid="rail-logout-btn"
            className="make-rail-btn"
            onClick={onLogout}
            title="Выйти из защищенной сессии стенда"
          >
            <span className="rail-icon">🔒</span>
            <span className="rail-lbl">Выйти</span>
          </button>
        )}
      </div>
    </aside>
  );
};
