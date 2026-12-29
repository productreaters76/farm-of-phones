import React, { useEffect, useRef, useState } from "react";
import type {
  ChatRequestedMode,
  PipelineBlock,
  ScenarioChatMessageDto,
  ScenarioPresetSpec,
  ServiceDocSummaryDto,
  ServiceMapSummaryDto,
  StoredActionPresetDto,
} from "../types/protocol";

export interface ScenarioChatSubmitOptions {
  prompt: string;
  mode: ChatRequestedMode;
  presetId?: string | null;
  autoStartRun?: boolean;
}

interface Props {
  aiModel: string;
  presets: ScenarioPresetSpec[];
  actionPresets?: StoredActionPresetDto[];
  serviceMaps?: ServiceMapSummaryDto[];
  serviceDocs?: ServiceDocSummaryDto[];
  onApplyActionPreset?: (preset: StoredActionPresetDto) => void;
  onCompileLinearScenario?: (serviceKey: string) => void;
  sessionId: string | null;
  messages: ScenarioChatMessageDto[];
  mode: ChatRequestedMode;
  onChangeMode: (mode: ChatRequestedMode) => void;
  onNewSession: () => void;
  onSubmitChat: (opts: ScenarioChatSubmitOptions) => Promise<void>;
  onRestoreBlocks: (blocks: PipelineBlock[]) => void;
  onClose: () => void;
  submitting: boolean;
  hasDevice: boolean;
}

const HANDS_FREE_QUICK_PROMPTS: Array<{
  id: string;
  label_ru: string;
  prompt_ru: string;
}> = [
  {
    id: "hf_tiktok_100",
    label_ru: "🎵 TikTok: 100 рилсов + лайк каждого",
    prompt_ru:
      "Хочу зайти в сервис TikTok, посмотреть 100 рилсов и пролайкать каждый из них",
  },
  {
    id: "hf_reg_article_comment",
    label_ru: "📝 Сайт: регистрация + статья + коммент",
    prompt_ru:
      "Хочу зарегистрироваться на сайте https://blog.example.org, прочитать последнюю статью и оставить комментарий: Отличный и полезный материал!",
  },
  {
    id: "hf_profile_explore",
    label_ru: "👤 Сайт: вход + профиль + обход страниц",
    prompt_ru:
      "Хочу зайти на сайт https://portal.example.org, заполнить свой профиль, а затем пройтись по страницам и посмотреть что есть на сайте",
  },
];

const MODE_LABELS_RU: Record<string, string> = {
  create: "Создание",
  refine: "Доработка",
  recreate: "Пересоздание",
};

export const ScenarioChatPopover: React.FC<Props> = ({
  aiModel,
  presets,
  actionPresets = [],
  serviceMaps = [],
  serviceDocs = [],
  onApplyActionPreset,
  onCompileLinearScenario,
  sessionId,
  messages,
  mode,
  onChangeMode,
  onNewSession,
  onSubmitChat,
  onRestoreBlocks,
  onClose,
  submitting,
  hasDevice,
}) => {
  const [prompt, setPrompt] = useState<string>("");
  const [selectedPresetId, setSelectedPresetId] = useState<string | null>(null);
  const feedEndRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (
      feedEndRef.current &&
      typeof feedEndRef.current.scrollIntoView === "function"
    ) {
      feedEndRef.current.scrollIntoView({ behavior: "smooth", block: "end" });
    }
  }, [messages.length]);

  const triggerSubmit = async (autoStartRun: boolean, overridePrompt?: string) => {
    const effectivePrompt =
      overridePrompt !== undefined ? overridePrompt : prompt;
    if (submitting || (!effectivePrompt.trim() && !selectedPresetId)) {
      return;
    }
    await onSubmitChat({
      prompt: effectivePrompt,
      mode,
      presetId: selectedPresetId,
      autoStartRun,
    });
    setPrompt("");
    setSelectedPresetId(null);
  };

  return (
    <div
      className="make-ai-generator-popover make-scenario-chat-popover"
      data-testid="scenario-chat-dialog"
      role="dialog"
      aria-label="Чат-архитектор сценариев AI"
    >
      <div className="make-popover-head">
        <div>
          <strong>
            💬 Чат-архитектор сценариев ({aiModel || "grok-4.7"})
          </strong>
          <div className="popover-sub">
            База Знаний v4.0 · 9 LLM Skills · 100% Кешируемая Основа · Линейные блоки по памяти PostgreSQL
            {sessionId ? ` · сессия ${sessionId.slice(0, 12)}` : ""}
          </div>
        </div>
        <div className="inline-actions">
          <button
            type="button"
            data-testid="chat-new-session-btn"
            className="mini-action-btn"
            disabled={submitting}
            onClick={() => {
              setPrompt("");
              setSelectedPresetId(null);
              onNewSession();
            }}
            title="Начать новый чистый диалог создания сценария"
          >
            + Новый диалог
          </button>
          <button
            type="button"
            className="mini-action-btn"
            onClick={onClose}
            aria-label="Закрыть чат-архитектор"
          >
            ✕
          </button>
        </div>
      </div>

      <div className="make-popover-body">
        <div className="scenario-chat-toolbar">
          <div className="scenario-chat-mode-pills" role="group" aria-label="Режим диалога">
            <button
              type="button"
              data-testid="chat-mode-auto"
              className={`chat-mode-pill ${mode !== "recreate" ? "active" : ""}`}
              onClick={() => onChangeMode("auto")}
            >
              💬 Авто (создание / правка текущего)
            </button>
            <button
              type="button"
              data-testid="chat-mode-recreate"
              className={`chat-mode-pill ${mode === "recreate" ? "active" : ""}`}
              onClick={() => onChangeMode("recreate")}
            >
              🔄 Пересоздать с нуля
            </button>
            <button
              type="button"
              data-testid="chat-explore-interface-btn"
              className="chat-mode-pill"
              disabled={submitting}
              onClick={() => {
                const targetTxt = prompt.trim() || "текущего экрана";
                void triggerSubmit(false, `Изучи интерфейс ${targetTxt}`);
              }}
              title="Безопасно изучить интерфейс сайта или Android-приложения (с раскрытием меню ☰) и сохранить документацию в PostgreSQL"
            >
              🔍 Изучить интерфейс
            </button>
          </div>
        </div>

        <div className="scenario-chat-quick-strip">
          {HANDS_FREE_QUICK_PROMPTS.map((qp) => (
            <button
              key={qp.id}
              type="button"
              className="chat-quick-chip"
              onClick={() => {
                setSelectedPresetId(null);
                setPrompt(qp.prompt_ru);
              }}
            >
              {qp.label_ru}
            </button>
          ))}
        </div>

        {(serviceDocs.length > 0 || serviceMaps.length > 0 || actionPresets.length > 0) && (
          <div
            className="pg-presets-and-trees-box"
            data-testid="pg-presets-and-trees-panel"
          >
            {serviceDocs.length > 0 && (
              <div className="pg-maps-row">
                <div className="popover-sub">
                  📚 <strong>Документация сервисов → Готовые линейные сценарии:</strong>
                </div>
                <div className="scenario-chat-quick-strip">
                  {serviceDocs.slice(0, 6).map((sd) => (
                    <button
                      key={sd.service_key}
                      type="button"
                      data-testid={`compile-linear-blocks-btn-${sd.service_key}`}
                      className="chat-quick-chip"
                      onClick={() => {
                        if (onCompileLinearScenario) {
                          onCompileLinearScenario(sd.service_key);
                        } else {
                          setSelectedPresetId(null);
                          setPrompt(
                            `Собери готовый линейный сценарий по изученному интерфейсу ${sd.service_key}`
                          );
                        }
                      }}
                      title={`Собрать готовый линейный сценарий из обычных блоков для ${sd.display_name} (${sd.navigation_pattern}, v${sd.doc_version})`}
                    >
                      🧱 Линейный сценарий: {sd.display_name} ({sd.service_key})
                    </button>
                  ))}
                </div>
              </div>
            )}

            {serviceMaps.length > 0 && (
              <div className="pg-maps-row">
                <div className="popover-sub">
                  🌳 <strong>Изученные Деревья Действий (PostgreSQL):</strong>
                </div>
                <div className="scenario-chat-quick-strip">
                  {serviceMaps.slice(0, 5).map((sm) => (
                    <button
                      key={sm.service_domain}
                      type="button"
                      className="chat-quick-chip"
                      onClick={() => {
                        setSelectedPresetId(null);
                        setPrompt(
                          `Зайди на сайт https://${sm.service_domain}, выполни вход или регистрацию по сохранённому Дереву Действий и обойди страницы кабинета`
                        );
                      }}
                      title={`Слепков: ${sm.snapshots_count}, переходов дерева: ${sm.edges_count}`}
                    >
                      {sm.execution_mode_ready === "fast_mapped_run" ? "⚡" : "🔍"}{" "}
                      {sm.service_domain} ({sm.snapshots_count} слепк. / {sm.edges_count} связ.)
                    </button>
                  ))}
                </div>
              </div>
            )}

            {actionPresets.length > 0 && (
              <div className="pg-presets-row">
                <div className="popover-sub">
                  🧩 <strong>Выученные JSON-пресеты действий (PostgreSQL):</strong>
                </div>
                <div className="scenario-chat-quick-strip">
                  {actionPresets.slice(0, 6).map((ap) => (
                    <button
                      key={ap.preset_key}
                      type="button"
                      data-testid={`apply-pg-preset-btn-${ap.preset_key}`}
                      className="chat-quick-chip"
                      onClick={() => {
                        if (onApplyActionPreset) {
                          onApplyActionPreset(ap);
                        } else {
                          setPrompt((cur) =>
                            cur ? `${cur} + ${ap.title_ru}` : ap.title_ru
                          );
                        }
                      }}
                      title={`Добавить JSON-пресет «${ap.title_ru}» (${ap.kind}, проверок: ${ap.success_count})`}
                    >
                      + {ap.title_ru}{" "}
                      {ap.success_count > 0 ? `(✓${ap.success_count})` : ""}
                    </button>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}

        {presets.length > 0 && messages.length === 0 && (
          <div className="ai-presets-grid">
            {presets.map((pr) => (
              <button
                key={pr.id}
                type="button"
                className={`ai-preset-chip ${
                  selectedPresetId === pr.id ? "active" : ""
                }`}
                onClick={() => {
                  setSelectedPresetId(pr.id);
                  setPrompt(pr.sample_prompt_ru);
                }}
              >
                <span>
                  {pr.icon} <strong>{pr.title_ru}</strong>
                </span>
                <small>{pr.description_ru}</small>
              </button>
            ))}
          </div>
        )}

        <div className="scenario-chat-feed" data-testid="scenario-chat-feed">
          {messages.length === 0 ? (
            <div className="scenario-chat-empty">
              Опишите желаемый сценарий своими словами (например:{" "}
              <em>
                «Зайди в TikTok, посмотри 100 рилсов и пролайкай каждый»
              </em>{" "}
              или{" "}
              <em>
                «Зарегистрируйся на сайте, прочитай последнюю статью и оставь
                комментарий»
              </em>
              ). В следующих сообщениях можно менять любые параметры налету.
            </div>
          ) : (
            messages.map((msg) => (
              <div
                key={msg.message_id}
                className={`scenario-chat-bubble role-${msg.role}`}
              >
                <div className="scenario-chat-bubble-head">
                  <strong>
                    {msg.role === "user"
                      ? "🧑 Вы"
                      : `🤖 Архитектор (${msg.ai_model || aiModel || "grok-4.7"})`}
                  </strong>
                  <span className="chat-mode-tag">
                    {MODE_LABELS_RU[msg.mode] ?? msg.mode}
                    {msg.latency_ms !== null ? ` · ${msg.latency_ms} мс` : ""}
                  </span>
                </div>
                <div className="scenario-chat-bubble-text">{msg.content_ru}</div>
                {msg.changes_ru && msg.changes_ru.length > 0 && (
                  <ul className="scenario-chat-changes">
                    {msg.changes_ru.map((ch, idx) => (
                      <li key={idx}>{ch}</li>
                    ))}
                  </ul>
                )}
                {msg.role === "assistant" && msg.blocks && msg.blocks.length > 0 && (
                  <div className="scenario-chat-bubble-foot">
                    <span className="meta-badge">
                      {msg.scenario_name ? `${msg.scenario_name} · ` : ""}
                      {msg.blocks.length} модул.
                    </span>
                    <button
                      type="button"
                      className="mini-action-btn"
                      onClick={() => onRestoreBlocks(msg.blocks)}
                      title="Применить эту версию модулей обратно на Canvas"
                    >
                      ↩ Вернуть версию
                    </button>
                  </div>
                )}
              </div>
            ))
          )}
          <div ref={feedEndRef} />
        </div>

        <textarea
          rows={2}
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
              e.preventDefault();
              void triggerSubmit(false);
            }
          }}
          placeholder="Опишите сценарий для Grok (или напишите, что изменить в текущем сценарии налету)..."
        />

        <div className="inline-actions scenario-chat-actions">
          <button
            type="button"
            data-testid="submit-ai-generate-btn"
            className="btn btn-primary"
            disabled={submitting || (!prompt.trim() && !selectedPresetId)}
            onClick={() => {
              void triggerSubmit(false);
            }}
          >
            {submitting
              ? "⏳ Архитектор обновляет граф..."
              : messages.length > 0 && mode !== "recreate"
                ? "✨ Применить к сценарию на Canvas"
                : "✨ Сгенерировать на Canvas"}
          </button>

          <button
            type="button"
            data-testid="chat-generate-and-run-btn"
            className="btn make-run-btn"
            disabled={
              !hasDevice || submitting || (!prompt.trim() && !selectedPresetId)
            }
            onClick={() => {
              void triggerSubmit(true);
            }}
            title="Собрать или пересоздать сценарий и немедленно запустить на подключённом смартфоне (предыдущий активный прогон остановится автоматически)"
          >
            ⚡ Пересоздать и запустить налету
          </button>

          {selectedPresetId && (
            <button
              type="button"
              className="btn btn-secondary btn-compact"
              disabled={submitting}
              onClick={() => {
                void triggerSubmit(false, "");
              }}
            >
              ⚡ Вставить пресет
            </button>
          )}
        </div>
      </div>
    </div>
  );
};
