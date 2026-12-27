import React, { useMemo, useState } from "react";
import type {
  PipelineBlock,
  ScenarioSummary,
  ServiceActionSpec,
  ServiceSpec,
  SessionPolicyKind,
} from "../types/protocol";

const VARIABLE_LABELS_RU: Record<string, string> = {
  signup_url: "URL страницы регистрации",
  login_url: "URL страницы входа",
  logout_url: "URL выхода",
  query: "Поисковый запрос (RU / EN)",
  search_query_ru: "Поисковый запрос (на русском / UTF-8)",
  note_text: "Текст заметки (Кириллица + спецсимволы)",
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
  demo_input_text: "Текст поля формы",
  section_title: "Раздел Настроек",
  expected_text: "Ожидаемый текст проверки",
  expected_logged_in_text: "Проверочный текст успешного входа",
};

const INTENT_LABELS_RU: Record<string, string> = {
  all: "🌐 Все действия",
  login: "🔑 Вход на сайт / в аккаунт",
  logout: "🚪 Выход из аккаунта",
  register: "📝 Регистрация нового аккаунта",
  search: "🔎 Поиск запроса",
  captcha_hitl: "🛡️ Форма с CAPTCHA (Оператор HITL)",
  app_task: "📦 Действие в APK-приложении",
  system_nav: "⚙️ Навигация в системе Android",
  verify: "✅ Проверка состояния",
};

export function generateFreshUniqueEmail(): string {
  const stamp = Date.now().toString().slice(-6);
  const rand = Math.floor(100 + Math.random() * 899);
  return `phonefarm.live.${stamp}${rand}@mailinator.com`;
}

interface Props {
  scenarios: ScenarioSummary[];
  selectedScenarioId: string;
  onSelectScenario: (id: string) => void;
  services: ServiceSpec[];
  blocks: PipelineBlock[];
  onChangeBlocks: (nextBlocks: PipelineBlock[]) => void;
  rawScenarioText: string;
  onChangeRawScenarioText: (text: string) => void;
  variables: Record<string, string>;
  onChangeVariable: (key: string, value: string) => void;
  onValidate: () => void;
  validationNotice: { valid: boolean; message: string } | null;
}

export const ScratchScenarioBuilder: React.FC<Props> = ({
  scenarios,
  selectedScenarioId,
  onSelectScenario,
  services,
  blocks,
  onChangeBlocks,
  rawScenarioText,
  onChangeRawScenarioText,
  variables,
  onChangeVariable,
  onValidate,
  validationNotice,
}) => {
  const [selectedIntent, setSelectedIntent] = useState<string>("all");
  const [paletteServiceId, setPaletteServiceId] = useState<string>("automationexercise");
  const [paletteActionId, setPaletteActionId] = useState<string>("login");
  const [showYamlEditor, setShowYamlEditor] = useState<boolean>(false);
  const [revealedPasswords, setRevealedPasswords] = useState<Record<string, boolean>>({});

  const filteredServices = useMemo(() => {
    if (selectedIntent === "all") return services;
    return services.filter((svc) =>
      svc.actions.some((a) => a.intent === selectedIntent)
    );
  }, [services, selectedIntent]);

  const activePaletteService = useMemo(() => {
    return (
      filteredServices.find((s) => s.id === paletteServiceId) ??
      filteredServices[0] ??
      services[0] ??
      null
    );
  }, [filteredServices, paletteServiceId, services]);

  const availablePaletteActions = useMemo(() => {
    if (!activePaletteService) return [] as ServiceActionSpec[];
    if (selectedIntent === "all") return activePaletteService.actions;
    const matching = activePaletteService.actions.filter(
      (a) => a.intent === selectedIntent
    );
    return matching.length > 0 ? matching : activePaletteService.actions;
  }, [activePaletteService, selectedIntent]);

  const activePaletteAction = useMemo(() => {
    return (
      availablePaletteActions.find((a) => a.id === paletteActionId) ??
      availablePaletteActions[0] ??
      null
    );
  }, [availablePaletteActions, paletteActionId]);

  const handleAddServiceBlock = () => {
    const svc = activePaletteService;
    const act = activePaletteAction;
    if (!svc || !act) return;
    const defaults: Record<string, string> = {};
    for (const p of act.parameters) {
      defaults[p.key] = p.default_value;
    }
    const nextId = `b${blocks.length + 1}_${svc.id}_${act.id}`;
    const newBlock: PipelineBlock = {
      block_id: nextId,
      kind: "service_action",
      service_id: svc.id,
      action_id: act.id,
      session_policy: act.default_session_policy ?? "relogin",
      ai_enabled: act.supports_ai_branch,
      params: defaults,
    };
    onChangeBlocks([...blocks, newBlock]);
  };

  const handleAddAiBranchBlock = () => {
    const nextId = `b${blocks.length + 1}_ai_decision`;
    const newBlock: PipelineBlock = {
      block_id: nextId,
      kind: "ai_branch",
      title: "🤖 AI-Развилка: Принятие решения по экрану",
      goal:
        "Проверь текущий экран смартфона: если целевое действие выполнено успешно — выбери continue_next; если требуется завершить сценарий — выбери finish_now.",
      branches: {
        continue_next: "__next__",
        finish_now: "__complete__",
      },
      branch_labels: {
        continue_next: "🤖 AI: Идти к следующему блоку",
        finish_now: "🤖 AI: Завершить сценарий",
      },
      fallback_target: "__next__",
    };
    onChangeBlocks([...blocks, newBlock]);
  };

  const handleAddConditionBlock = () => {
    const nextId = `b${blocks.length + 1}_condition`;
    const newBlock: PipelineBlock = {
      block_id: nextId,
      kind: "condition_branch",
      title: "🟠 Условие: Если текст есть на экране",
      params: { text_contains: "Logged in as" },
      if_found_target: "__next__",
      else_target: "__complete__",
    };
    onChangeBlocks([...blocks, newBlock]);
  };

  const handleAddOperatorPauseBlock = () => {
    const nextId = `b${blocks.length + 1}_hitl_pause`;
    const newBlock: PipelineBlock = {
      block_id: nextId,
      kind: "operator_pause",
      title: "👤 Пауза оператора (ручная CAPTCHA / 2FA)",
      params: {
        message:
          "Выполните ручную проверку на экране смартфона (например, CAPTCHA или 2FA) и нажмите «▶ Повторить шаг и продолжить».",
      },
    };
    onChangeBlocks([...blocks, newBlock]);
  };

  const updateBlockAt = (idx: number, patch: Partial<PipelineBlock>) => {
    const next = blocks.map((b, i) => (i === idx ? { ...b, ...patch } : b));
    onChangeBlocks(next);
  };

  const moveBlock = (idx: number, delta: -1 | 1) => {
    const targetIdx = idx + delta;
    if (targetIdx < 0 || targetIdx >= blocks.length) return;
    const copy = [...blocks];
    const [item] = copy.splice(idx, 1);
    if (!item) return;
    copy.splice(targetIdx, 0, item);
    onChangeBlocks(copy);
  };

  const removeBlock = (idx: number) => {
    if (blocks.length <= 1) return;
    onChangeBlocks(blocks.filter((_, i) => i !== idx));
  };

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const content = await file.text();
    onChangeRawScenarioText(content);
    setShowYamlEditor(true);
  };

  const varEntries = Object.entries(variables);

  return (
    <section className="card-panel scratch-studio-panel" aria-label="Scratch-конструктор сценария">
      <div className="panel-title-row">
        <div>
          <h2>Конструктор Сценария (Scratch-блоки: Действия + Сервисы + AI)</h2>
          <span className="flow-subtitle">
            Собирайте действия друг за другом, привязывайте к сервисам и управляйте ветвлениями без дублирования YAML-файлов
          </span>
        </div>
        <div className="inline-actions">
          <label className="btn btn-secondary btn-compact file-upload-btn">
            Загрузить (.yaml/.json)
            <input
              type="file"
              accept=".yaml,.yml,.json"
              onChange={handleFileUpload}
              hidden
            />
          </label>
          <button
            type="button"
            className="btn btn-secondary btn-compact"
            onClick={() => setShowYamlEditor((v) => !v)}
          >
            {showYamlEditor ? "Скрыть YAML" : "Код YAML"}
          </button>
          <button
            type="button"
            className="btn btn-secondary btn-compact"
            onClick={onValidate}
          >
            Проверить сценарий
          </button>
        </div>
      </div>

      <div className="form-row">
        <label htmlFor="scenario-select">Эталонная сборка:</label>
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

      {/* Scratch Palette: Pick Action Intent -> Service -> Add Block */}
      {services.length > 0 && (
        <div className="scratch-palette-box">
          <div className="scratch-palette-title">
            🧩 Палитра блоков (выберите Действие и Сервис — шаги и ветвления подтянутся автоматически):
          </div>
          <div className="scratch-palette-controls">
            <select
              aria-label="Фильтр по типу действия"
              value={selectedIntent}
              onChange={(e) => setSelectedIntent(e.target.value)}
            >
              {Object.entries(INTENT_LABELS_RU).map(([k, lbl]) => (
                <option key={k} value={k}>
                  {lbl}
                </option>
              ))}
            </select>

            <select
              aria-label="Выбор сервиса для блока"
              value={activePaletteService?.id ?? ""}
              onChange={(e) => {
                const nextSvcId = e.target.value;
                setPaletteServiceId(nextSvcId);
                const svc = services.find((s) => s.id === nextSvcId);
                if (svc && svc.actions[0]) {
                  setPaletteActionId(svc.actions[0].id);
                }
              }}
            >
              {filteredServices.map((svc) => (
                <option key={svc.id} value={svc.id}>
                  {svc.icon} {svc.name}
                </option>
              ))}
            </select>

            <select
              aria-label="Выбор действия сервиса"
              value={activePaletteAction?.id ?? ""}
              onChange={(e) => setPaletteActionId(e.target.value)}
            >
              {availablePaletteActions.map((act) => (
                <option key={act.id} value={act.id}>
                  {act.name}
                </option>
              ))}
            </select>

            <button
              type="button"
              className="btn btn-primary btn-compact"
              onClick={handleAddServiceBlock}
            >
              + Добавить блок в цепочку
            </button>
          </div>

          <div className="scratch-control-blocks-row">
            <button
              type="button"
              className="scratch-add-chip ai"
              onClick={handleAddAiBranchBlock}
            >
              + 🤖 AI-Развилка (Решение ИИ)
            </button>
            <button
              type="button"
              className="scratch-add-chip branch"
              onClick={handleAddConditionBlock}
            >
              + 🟠 Условие (Если / Иначе)
            </button>
            <button
              type="button"
              className="scratch-add-chip pause"
              onClick={handleAddOperatorPauseBlock}
            >
              + 👤 Пауза оператора (CAPTCHA / 2FA)
            </button>
          </div>
        </div>
      )}

      {/* Assembled Scratch Block Chain */}
      {blocks.length > 0 && (
        <div className="scratch-blocks-stack" aria-label="Цепочка блоков сценария">
          {blocks.map((blk, idx) => {
            const svc = services.find((s) => s.id === blk.service_id);
            const act = svc?.actions.find((a) => a.id === blk.action_id);

            return (
              <React.Fragment key={blk.block_id}>
                <div className={`scratch-block-card kind-${blk.kind}`}>
                  <div className="scratch-block-header">
                    <div className="scratch-block-badge-group">
                      <span className="scratch-step-num">Блок #{idx + 1}</span>
                      {blk.kind === "service_action" && services.length > 0 ? (
                        <>
                          <select
                            aria-label={`Сервис блока ${idx + 1}`}
                            value={blk.service_id ?? ""}
                            onChange={(e) => {
                              const nextSvc = services.find(
                                (s) => s.id === e.target.value
                              );
                              if (!nextSvc) return;
                              const sameIntentAct =
                                nextSvc.actions.find(
                                  (a) => a.intent === act?.intent
                                ) ?? nextSvc.actions[0];
                              if (!sameIntentAct) return;
                              const nextParams: Record<string, string> = {};
                              for (const p of sameIntentAct.parameters) {
                                nextParams[p.key] = p.default_value;
                              }
                              updateBlockAt(idx, {
                                service_id: nextSvc.id,
                                action_id: sameIntentAct.id,
                                session_policy:
                                  sameIntentAct.default_session_policy ?? "relogin",
                                ai_enabled: sameIntentAct.supports_ai_branch,
                                params: nextParams,
                              });
                            }}
                          >
                            {services.map((s) => (
                              <option key={s.id} value={s.id}>
                                {s.icon} {s.name}
                              </option>
                            ))}
                          </select>

                          <select
                            aria-label={`Действие блока ${idx + 1}`}
                            value={blk.action_id ?? ""}
                            onChange={(e) => {
                              const nextAct = svc?.actions.find(
                                (a) => a.id === e.target.value
                              );
                              if (!nextAct) return;
                              const nextParams: Record<string, string> = {};
                              for (const p of nextAct.parameters) {
                                nextParams[p.key] =
                                  blk.params?.[p.key] ?? p.default_value;
                              }
                              updateBlockAt(idx, {
                                action_id: nextAct.id,
                                session_policy:
                                  nextAct.default_session_policy ?? "relogin",
                                ai_enabled: nextAct.supports_ai_branch,
                                params: nextParams,
                              });
                            }}
                          >
                            {(svc?.actions ?? []).map((a) => (
                              <option key={a.id} value={a.id}>
                                {a.name}
                              </option>
                            ))}
                          </select>
                        </>
                      ) : (
                        <strong className="scratch-control-title">
                          {blk.title || blk.kind}
                        </strong>
                      )}
                    </div>

                    <div className="scratch-block-actions">
                      {blk.kind === "service_action" && act?.supports_ai_branch && (
                        <button
                          type="button"
                          className={`scratch-ai-toggle ${blk.ai_enabled ? "on" : "off"}`}
                          onClick={() =>
                            updateBlockAt(idx, { ai_enabled: !blk.ai_enabled })
                          }
                        >
                          {blk.ai_enabled
                            ? "🤖 AI на развилке: ВКЛ"
                            : "⚡ Без AI (только UI)"}
                        </button>
                      )}
                      <button
                        type="button"
                        className="mini-action-btn"
                        disabled={idx === 0}
                        onClick={() => moveBlock(idx, -1)}
                        title="Переместить блок выше"
                      >
                        ▲
                      </button>
                      <button
                        type="button"
                        className="mini-action-btn"
                        disabled={idx === blocks.length - 1}
                        onClick={() => moveBlock(idx, 1)}
                        title="Переместить блок ниже"
                      >
                        ▼
                      </button>
                      <button
                        type="button"
                        className="mini-action-btn danger"
                        disabled={blocks.length <= 1}
                        onClick={() => removeBlock(idx)}
                        title="Удалить блок"
                      >
                        ✕
                      </button>
                    </div>
                  </div>

                  {act?.description && (
                    <p className="scratch-block-desc">{act.description}</p>
                  )}

                  {blk.kind === "service_action" && act?.supports_session_policy && (
                    <div className="session-policy-row">
                      <span>Если аккаунт уже открыт:</span>
                      <select
                        aria-label={`Поведение при активной сессии в блоке ${idx + 1}`}
                        value={blk.session_policy ?? "relogin"}
                        onChange={(e) =>
                          updateBlockAt(idx, {
                            session_policy: e.target.value as SessionPolicyKind,
                          })
                        }
                      >
                        <option value="relogin">
                          🔄 Выйти из старого аккаунта и войти заново (По умолчанию)
                        </option>
                        <option value="skip_if_active">
                          ⏭️ Пропустить вход и идти дальше, если сессия активна
                        </option>
                      </select>
                    </div>
                  )}

                  {blk.kind === "ai_branch" && (
                    <div className="var-field">
                      <label>Задание для AI-супервизора на развилке:</label>
                      <input
                        type="text"
                        value={blk.goal ?? ""}
                        onChange={(e) => updateBlockAt(idx, { goal: e.target.value })}
                      />
                    </div>
                  )}

                  {blk.kind === "condition_branch" && (
                    <div className="var-field">
                      <label>Искомый текст на экране для ветки «Да»:</label>
                      <input
                        type="text"
                        value={blk.params?.text_contains ?? "Logged in as"}
                        onChange={(e) =>
                          updateBlockAt(idx, {
                            params: {
                              ...(blk.params ?? {}),
                              text_contains: e.target.value,
                            },
                          })
                        }
                      />
                    </div>
                  )}

                  {blk.kind === "operator_pause" && (
                    <div className="var-field">
                      <label>Инструкция оператору на паузе:</label>
                      <input
                        type="text"
                        value={blk.params?.message ?? ""}
                        onChange={(e) =>
                          updateBlockAt(idx, {
                            params: { ...(blk.params ?? {}), message: e.target.value },
                          })
                        }
                      />
                    </div>
                  )}
                </div>

                {idx < blocks.length - 1 && (
                  <div className="scratch-connector" aria-hidden="true">
                    ▼ Переход к следующему блоку ▼
                  </div>
                )}
              </React.Fragment>
            );
          })}
        </div>
      )}

      {/* Unified Runtime Variables Grid (synced with compiled blocks & legacy YAML) */}
      {varEntries.length > 0 && (
        <div className="variables-grid">
          {varEntries.map(([key, val]) => {
            const isEmailField = key === "email" || key.endsWith("_email");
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
            Скомпилированный граф Scenario DSL v1.4 (YAML):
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
