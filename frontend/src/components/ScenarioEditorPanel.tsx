import React, { useState } from "react";
import type { ScenarioSummary } from "../types/protocol";

const VARIABLE_LABELS_RU: Record<string, string> = {
  signup_url: "URL страницы регистрации",
  login_url: "URL страницы входа",
  search_query_ru: "Поисковый запрос (на русском / UTF-8)",
  note_title_ru: "Заголовок заметки (UTF-8)",
  note_body_ru: "Текст заметки (Кириллица + спецсимволы)",
  account_name: "Отображаемое имя аккаунта",
  email: "Email аккаунта",
  google_email: "Логин / Email Google",
  google_password: "Пароль аккаунта Google",
  first_name: "Имя",
  last_name: "Фамилия",
  birth_day: "День рождения",
  birth_month: "Месяц рождения",
  birth_year: "Год рождения",
  gender: "Пол",
  desired_username: "Желаемый логин Gmail",
  password: "Пароль аккаунта",
  address: "Адрес",
  state: "Регион / Штат",
  city: "Город",
  zipcode: "Почтовый индекс",
  mobile_number: "Мобильный телефон",
  expected_logged_in_text: "Проверочный текст успешного входа",
};

function generateFreshUniqueEmail(): string {
  const stamp = Date.now().toString().slice(-6);
  const rand = Math.floor(100 + Math.random() * 899);
  return `phonefarm.live.${stamp}${rand}@mailinator.com`;
}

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
  const [revealedPasswords, setRevealedPasswords] = useState<Record<string, boolean>>({});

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
        <h2>Сценарий и входные данные (Scenario DSL v1.3 — YAML/JSON)</h2>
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
          {varEntries.map(([key, val]) => {
            const isEmailField = key === "email";
            const isPasswordField = key.toLowerCase().includes("password");
            const isRevealed = Boolean(revealedPasswords[key]);

            return (
              <div key={key} className="var-field">
                <div className="var-label-row">
                  <label htmlFor={`var-${key}`}>
                    {VARIABLE_LABELS_RU[key] ?? key}{" "}
                    <span className="var-code">{`{{${key}}}`}</span>
                  </label>
                  {isEmailField && (
                    <button
                      type="button"
                      className="mini-action-btn"
                      onClick={() => onChangeVariable(key, generateFreshUniqueEmail())}
                    >
                      🎲 Новый Email
                    </button>
                  )}
                  {isPasswordField && (
                    <button
                      type="button"
                      className="mini-action-btn"
                      onClick={() =>
                        setRevealedPasswords((prev) => ({
                          ...prev,
                          [key]: !prev[key],
                        }))
                      }
                    >
                      {isRevealed ? "Скрыть" : "Показать"}
                    </button>
                  )}
                </div>
                <input
                  id={`var-${key}`}
                  type={isPasswordField && !isRevealed ? "password" : "text"}
                  value={val}
                  onChange={(e) => onChangeVariable(key, e.target.value)}
                />
              </div>
            );
          })}
        </div>
      )}

      {showYamlEditor && (
        <div className="yaml-editor-box">
          <label htmlFor="raw-yaml-textarea">
            Текст сценария (Scenario DSL v1.3: ensure_app, stop_app, scroll_to_element, human_long_press):
          </label>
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
