# Спецификация Трека 25 (`Задача 4/4`): Автоматический Полный Перепрогон с Шага 0 при сбое на выученном месте (`DriftFullRerunOrchestrator`), Единый Кешируемый Префикс во всех AI-модулях (`KnowledgeBase v4.0`) и UI в Make Studio

**Дата:** `2026-12-29`  
**Статус:** `ЗАВЕРШЕНО ЛОКАЛЬНО И ЗАПУШЕНО В GIT (2026-12-29)`  
**Контур:** `Общее Ядро + Веб-дашборд (engine + ai/skills + ai/knowledge_base + frontend + artifacts)`  
**Связанные треки:** `Track 22 -> Track 23 -> Track 24 -> Track 25`

---

## 1. Назначение

1. **Автоматический полный перепрогон с Шага 0 при повторной ошибке на выученном месте (утверждённая политика `drift_full_rerun_policy = Автоматически сразу`):**
   - Если ошибка возникает на шаге, который шёл по ранее выученной памяти сервиса (`fast_mapped_run`, готовый линейный сценарий, скомпилированный по изученному сервису, рецепт `ServiceProceduralMemory`, `domain_step_override` или `operator_verified` правило), значит на сервисе изменился интерфейс/логика.
   - Агент **автоматически сразу**:
     1. Помечает устаревшую память сервиса невалидной (`status = "invalidated_drift"`, `trust_status = "needs_revalidation"`, `drift_count += 1`, сбрасывает устаревшие `domain_step_override` и рёбра карты).
     2. Сбрасывает выполнение на **Шаг `0`** в режиме **`execution_strategy = "full_rerun_ai_and_operator"`** (с защитой `max_drift_full_reruns = 1`, чтобы исключить бесконечный цикл перезапусков) с обязательным AI-контролем и включённой эскалацией к Оператору (`pause_on_error = True`).
     3. После успешного полного перепрогона обновляет паспорт `ServiceDocVault` (`trust_status = "verified"`, `doc_version += 1`), `ServiceProceduralMemory` и готовый линейный набор обычных блоков сервиса.
2. **Перевод ВСЕХ AI-вызовов платформы на 100% единый кешируемый базовый артефакт (`PhoneFarmKnowledgeBase v4.0` + `LLM Skills 01..09`):**
   - `AiSupervisorAdvisor`, `ChatScenarioArchitect`, `AiScenarioGenerator` и `InterfaceExplorer` используют **один и тот же байт-в-байт неизменный `system_prompt`** из `./artifacts/30_UNIVERSAL_CACHED_LLM_FOUNDATION_PROMPT.md`, а данные PostgreSQL подгружают строго под целевой `service_key` в `user_prompt` (100% совместимость с Prompt Cache модели при сотнях сервисов).
3. **Обновление Веб-дашборда Make Studio (`React 19 + TypeScript`):**
   - Карточка обучения от Оператора в `RunControlsBar.tsx` (вывод AI по скриншоту, предпринятые попытки AI, вопрос оператору, поле ввода подсказки оператора и кнопка **`🤖 Повторить совет оператора, перепроверить и запомнить`**).
   - Панель Документации сервисов, кнопка **`🔍 Изучить интерфейс`** и кнопка **`🧱 Линейный сценарий из обычных блоков`** в 1 клик по любому изученному сервису (`ScenarioChatPopover.tsx` + `ScenarioFlowCanvas.tsx`) + индикатор `🔄 Полный перепрогон: переобучение AI + Оператор`.
   - Итоговый инженерный отчёт: `./artifacts/29_SERVICE_DOCS_PROCEDURAL_MEMORY_AND_CACHED_LINEAR_BLOCKS_V4_REPORT.md`.
