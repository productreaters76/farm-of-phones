import React, { useState } from "react";
import type { ScenarioSummary } from "../types/protocol";

const VARIABLE_LABELS_RU: Record<string, string> = {
  first_name: "Имя",
  last_name: "Фамилия",
  birth_day: "День рождения",
  birth_month: "Месяц рождения",
  birth_year: "Год рождения",
  gender: "Пол",
  desired_username: "Желаемый логин Gmail",
  password: "Пароль аккаунта",
};

interface Props {
  scenarios: ScenarioSummary[];
  selectedScenarioId: string;
  onSelectScenario: (id: string) => void;
  rawScenarioText: string;
  onChangeRawScenarioText: (text: string) => void;
  variables: Record<string, string>;
  onChangeVariable: (key: string, value: string) => void;
  onValidate: () => void;
  validationNotice: { valid: boolean; message: string } | null;
}

export const ScenarioEditorPanel: React.FC<Props> = ({
  scenarios,
  selectedScenarioId,
  onSelectScenario,
  rawScenarioText,
  onChangeRawScenarioText,
  variables,
  onChangeVariable,
  onValidate,
  validationNotice,
}) => {
  const [showYamlEditor, setShowYamlEditor] = useState<boolean>(false);

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const content = await file.text();
    onChangeRawScenarioText(content);
    setShowYamlEditor(true);
  };

  const varEntries = Object.entries(variables);

  return (
    <section className="card-panel" aria-label="Настройка сценария">
      <div className="panel-title-row">
        <h2>Сценарий и входные данные (Вариант А — YAML/JSON)</h2>
        <div className="inline-actions">
          <label className="btn btn-secondary file-upload-btn">
            Загрузить файл (.yaml/.json)
            <input
              type="file"
              accept=".yaml,.yml,.json"
              onChange={handleFileUpload}
              hidden
            />
          </label>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => setShowYamlEditor((v) => !v)}
          >
            {showYamlEditor ? "Скрыть код YAML" : "Код сценария"}
          </button>
          <button type="button" className="btn btn-secondary" onClick={onValidate}>
            Проверить сценарий
          </button>
        </div>
      </div>

      <div className="form-row">
        <label htmlFor="scenario-select">Выбранный сценарий из библиотеки:</label>
        <select
          id="scenario-select"
          value={selectedScenarioId}
          onChange={(e) => onSelectScenario(e.target.value)}
        >
          {scenarios.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name} ({s.step_count} шагов)
            </option>
          ))}
        </select>
      </div>

      {validationNotice && (
        <div
          role="status"
          className={`validation-banner ${validationNotice.valid ? "ok" : "err"}`}
        >
          {validationNotice.message}
        </div>
      )}

      {varEntries.length > 0 && (
        <div className="variables-grid">
          {varEntries.map(([key, val]) => (
            <div key={key} className="var-field">
              <label htmlFor={`var-${key}`}>
                {VARIABLE_LABELS_RU[key] ?? key}{" "}
                <span className="var-code">{`{{${key}}}`}</span>
              </label>
              <input
                id={`var-${key}`}
                type="text"
                value={val}
                onChange={(e) => onChangeVariable(key, e.target.value)}
              />
            </div>
          ))}
        </div>
      )}

      {showYamlEditor && (
        <div className="yaml-editor-box">
          <label htmlFor="raw-yaml-textarea">Текст сценария (Scenario DSL v1):</label>
          <textarea
            id="raw-yaml-textarea"
            rows={12}
            value={rawScenarioText}
            onChange={(e) => onChangeRawScenarioText(e.target.value)}
          />
        </div>
      )}
    </section>
  );
};
