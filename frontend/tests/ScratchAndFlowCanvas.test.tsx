import "@testing-library/jest-dom/vitest";
import { render, screen, fireEvent, waitFor, act } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import App from "../src/App";
import { computeScenarioGraphLayout } from "../src/utils/scenarioGraphLayout";
import type { ScenarioGraphDto } from "../src/types/protocol";

class MockWebSocket {
  static OPEN = 1;
  static instances: MockWebSocket[] = [];
  readyState = MockWebSocket.OPEN;
  binaryType = "arraybuffer";
  onmessage: ((ev: MessageEvent) => void) | null = null;
  onopen: (() => void) | null = null;
  onclose: (() => void) | null = null;
  sent: string[] = [];

  constructor(_url: string) {
    MockWebSocket.instances.push(this);
    setTimeout(() => this.onopen?.(), 0);
  }

  send(data: string) {
    this.sent.push(data);
  }

  close() {
    this.onclose?.();
  }
}

describe("Scratch Service Block Builder & Interactive Flow Canvas", () => {
  beforeEach(() => {
    MockWebSocket.instances = [];
    vi.stubGlobal("WebSocket", MockWebSocket);
  });

  it("lays out branching and AI decision graph without overlapping nodes and preserves all edges", () => {
    const sampleGraph: ScenarioGraphDto = {
      nodes: [
        {
          id: "open",
          index: 1,
          title: "Открыть сайт",
          action: "launch_app",
          kind: "action",
          block_id: "b1",
          block_title: "🛒 Вход",
          service_id: "automationexercise",
          branch_only: false,
          ai_connected: false,
          summary_ru: "https://automationexercise.com/login",
        },
        {
          id: "ai_route",
          index: 2,
          title: "🤖 AI-Развилка: Проверка сессии",
          action: "ai_branch",
          kind: "ai_branch",
          block_id: "b1",
          block_title: "🛒 Вход",
          service_id: "automationexercise",
          branch_only: false,
          ai_connected: true,
          summary_ru: "Проверить активный вход",
        },
        {
          id: "logout_branch",
          index: 3,
          title: "Выход из прошлой сессии",
          action: "launch_app",
          kind: "action",
          block_id: "b1",
          block_title: "🛒 Вход",
          service_id: "automationexercise",
          branch_only: true,
          ai_connected: false,
          summary_ru: "/logout",
        },
        {
          id: "type_login",
          index: 4,
          title: "Ввести Email и Пароль",
          action: "human_type",
          kind: "action",
          block_id: "b1",
          block_title: "🛒 Вход",
          service_id: "automationexercise",
          branch_only: false,
          ai_connected: false,
          summary_ru: "email",
        },
        {
          id: "__complete__",
          index: 5,
          title: "🏁 Сценарий завершен",
          action: "complete",
          kind: "terminal",
          block_id: "",
          block_title: "",
          service_id: "",
          branch_only: false,
          ai_connected: false,
          summary_ru: "Готово",
        },
      ],
      edges: [
        { id: "e1", from_step_id: "open", to_step_id: "ai_route", kind: "linear", label: "" },
        {
          id: "e2",
          from_step_id: "ai_route",
          to_step_id: "logout_branch",
          kind: "ai_branch",
          label: "🤖 AI: Сессия активна -> Выйти",
          branch_key: "active_session",
        },
        {
          id: "e3",
          from_step_id: "ai_route",
          to_step_id: "type_login",
          kind: "ai_branch",
          label: "🤖 AI: Форма входа",
          branch_key: "login_form",
        },
        {
          id: "e4",
          from_step_id: "ai_route",
          to_step_id: "type_login",
          kind: "ai_fallback",
          label: "🛡️ Резерв без AI",
        },
        {
          id: "e5",
          from_step_id: "logout_branch",
          to_step_id: "type_login",
          kind: "explicit",
          label: "Переход",
        },
        {
          id: "e6",
          from_step_id: "type_login",
          to_step_id: "__complete__",
          kind: "linear",
          label: "Завершение",
        },
      ],
      blocks: [
        {
          block_id: "b1",
          block_title: "🛒 Вход",
          service_id: "automationexercise",
          step_ids: ["open", "ai_route", "logout_branch", "type_login"],
          has_branch: true,
          has_ai_branch: true,
        },
      ],
    };

    const layout = computeScenarioGraphLayout(sampleGraph);
    expect(layout.nodes).toHaveLength(5);
    expect(layout.edges).toHaveLength(6);

    for (let i = 0; i < layout.nodes.length; i += 1) {
      for (let j = i + 1; j < layout.nodes.length; j += 1) {
        const a = layout.nodes[i]!;
        const b = layout.nodes[j]!;
        const overlapX = a.x < b.x + b.width && a.x + a.width > b.x;
        const overlapY = a.y < b.y + b.height && a.y + a.height > b.y;
        expect(overlapX && overlapY).toBe(false);
      }
    }
  });

  it("assembles service modules inside Make Canvas and displays live AI decisions", async () => {
    const compileCalls: Array<Record<string, unknown>> = [];

    const sampleGraph: ScenarioGraphDto = {
      nodes: [
        {
          id: "b1__open_login",
          index: 1,
          title: "Открыть страницу входа",
          action: "launch_app",
          kind: "action",
          block_id: "b1_site_login",
          block_title: "🛒 AutomationExercise • Вход в аккаунт",
          service_id: "automationexercise",
          branch_only: false,
          ai_connected: false,
          summary_ru: "https://automationexercise.com/login",
        },
        {
          id: "b1__ai_route_session",
          index: 2,
          title: "🤖 AI-Развилка: Проверка активной сессии",
          action: "ai_branch",
          kind: "ai_branch",
          block_id: "b1_site_login",
          block_title: "🛒 AutomationExercise • Вход в аккаунт",
          service_id: "automationexercise",
          branch_only: false,
          ai_connected: true,
          summary_ru: "Определи состояние экрана входа",
        },
        {
          id: "b1__logout_active_session",
          index: 3,
          title: "Выход из прошлой сессии (/logout)",
          action: "launch_app",
          kind: "action",
          block_id: "b1_site_login",
          block_title: "🛒 AutomationExercise • Вход в аккаунт",
          service_id: "automationexercise",
          branch_only: true,
          ai_connected: false,
          summary_ru: "/logout",
        },
        {
          id: "__complete__",
          index: 4,
          title: "🏁 Сценарий завершен",
          action: "complete",
          kind: "terminal",
          block_id: "",
          block_title: "",
          service_id: "",
          branch_only: false,
          ai_connected: false,
          summary_ru: "Готово",
        },
      ],
      edges: [
        {
          id: "e1",
          from_step_id: "b1__open_login",
          to_step_id: "b1__ai_route_session",
          kind: "linear",
          label: "",
        },
        {
          id: "e2",
          from_step_id: "b1__ai_route_session",
          to_step_id: "b1__logout_active_session",
          kind: "ai_branch",
          label: "🤖 AI: Сессия активна -> Выйти и войти заново",
          branch_key: "active_session",
        },
        {
          id: "e3",
          from_step_id: "b1__ai_route_session",
          to_step_id: "__complete__",
          kind: "ai_fallback",
          label: "🛡️ Резерв без AI -> Проверка UI",
        },
      ],
      blocks: [
        {
          block_id: "b1_site_login",
          block_title: "🛒 AutomationExercise • Вход в аккаунт",
          service_id: "automationexercise",
          step_ids: ["b1__open_login", "b1__ai_route_session", "b1__logout_active_session"],
          has_branch: true,
          has_ai_branch: true,
        },
      ],
    };

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/devices")) {
        return new Response(
          JSON.stringify([
            {
              device_id: "67031JEA321773",
              driver_kind: "physical",
              online: true,
              connected_at_ms: 1000,
              last_seen_ms: 2000,
              info: {
                model: "Pixel 10a",
                android_version: "17",
                screen: { width: 1080, height: 2424, density_dpi: 420 },
                capabilities: ["uinput_native", "gboard_uinput_tap"],
                root_provider: "KernelSU-Next+SUSFS",
                battery_level: 80,
                current_package: "com.android.chrome",
              },
            },
          ]),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/services")) {
        return new Response(
          JSON.stringify([
            {
              id: "automationexercise",
              name: "AutomationExercise (Веб-магазин)",
              icon: "🛒",
              category: "web",
              package: "com.android.chrome",
              description: "E-commerce",
              actions: [
                {
                  id: "login",
                  intent: "login",
                  name: "Вход в аккаунт",
                  description: "Умный вход с ветвлением сессии",
                  supports_ai_branch: true,
                  supports_session_policy: true,
                  default_session_policy: "relogin",
                  parameters: [
                    {
                      key: "email",
                      label_ru: "Email аккаунта",
                      default_value: "phonefarm.verified.20261220@mailinator.com",
                      secret: false,
                    },
                  ],
                },
              ],
            },
            {
              id: "google_search",
              name: "Google Поиск (google.com)",
              icon: "🔎",
              category: "web",
              package: "com.android.chrome",
              description: "Поиск",
              actions: [
                {
                  id: "search",
                  intent: "search",
                  name: "Поиск запроса в Google",
                  description: "Поиск UTF-8",
                  supports_ai_branch: true,
                  supports_session_policy: false,
                  default_session_policy: "relogin",
                  parameters: [
                    {
                      key: "query",
                      label_ru: "Поисковый запрос",
                      default_value: "Привет PhoneFarm",
                      secret: false,
                    },
                  ],
                },
              ],
            },
          ]),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/ai/status")) {
        return new Response(
          JSON.stringify({
            ai_configured: true,
            ai_base_url: "https://apiai.cods.live/v1",
            ai_model: "grok-4.7",
            ai_protocol: "responses",
            ai_effort: "low",
            masked_api_key: "sk-***",
            graph_fsm_enabled: true,
            ai_branching_enabled: true,
            ai_healing_enabled: true,
            ai_vision_enabled: true,
            auto_sequential_fallback: true,
            effective_ai_branching: true,
            effective_ai_healing: true,
            circuit_open: false,
            degraded_reason: null,
            consecutive_failures: 0,
            auto_fallback_count: 0,
            total_ai_calls: 1,
            last_latency_ms: 412,
            effective_mode_label_ru: "Гибридный граф (FSM + AI)",
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/scenarios")) {
        return new Response(
          JSON.stringify([
            {
              id: "blueprint_account_auth",
              name: "1. Сборка: Вход в аккаунт на сайте",
              description: "Вход с ветвлением",
              variables: { email: "phonefarm.verified.20261220@mailinator.com" },
              step_count: 13,
              block_count: 1,
            },
          ]),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/scenarios/blueprint_account_auth")) {
        return new Response(
          JSON.stringify({
            id: "blueprint_account_auth",
            name: "1. Сборка: Вход в аккаунт на сайте",
            description: "Вход с ветвлением",
            variables: { email: "phonefarm.verified.20261220@mailinator.com" },
            step_count: 13,
            block_count: 1,
            raw_text: 'schema_version: "1.4"\nid: "blueprint_account_auth"\n',
            steps: [],
            blocks: [
              {
                block_id: "b1_site_login",
                kind: "service_action",
                service_id: "automationexercise",
                action_id: "login",
                session_policy: "relogin",
                ai_enabled: true,
                params: { email: "phonefarm.verified.20261220@mailinator.com" },
              },
            ],
            graph: sampleGraph,
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/blocks/compile") && init?.method === "POST") {
        const body = JSON.parse(String(init.body ?? "{}")) as Record<string, unknown>;
        compileCalls.push(body);
        return new Response(
          JSON.stringify({
            id: "blueprint_account_auth",
            name: "1. Сборка: Вход в аккаунт на сайте",
            description: "Обновленная сборка",
            variables: {
              email: "phonefarm.verified.20261220@mailinator.com",
              query: "Привет PhoneFarm",
            },
            step_count: 18,
            block_count: 2,
            raw_text: 'schema_version: "1.4"\nid: "blueprint_account_auth"\n',
            steps: [],
            blocks: body.blocks,
            graph: sampleGraph,
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/runs") && init?.method === "POST") {
        return new Response(
          JSON.stringify({
            run_id: "run-live-777",
            device_id: "67031JEA321773",
            scenario_id: "blueprint_account_auth",
            scenario_name: "1. Сборка: Вход в аккаунт на сайте",
            status: "running",
            current_step_index: 1,
            total_steps: 13,
            current_step_id: "b1__ai_route_session",
            started_at_ms: 1000,
            finished_at_ms: null,
            error_message: null,
            variables: { email: "phonefarm.verified.20261220@mailinator.com" },
            logs: [],
            transitions: [],
            ai_decisions: [],
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });

    vi.stubGlobal("fetch", fetchMock);
    render(<App />);

    await waitFor(() => {
      expect(screen.getByTestId("scenario-flow-canvas")).toBeInTheDocument();
    });

    expect(screen.getAllByText(/Вход в аккаунт/i).length).toBeGreaterThan(0);

    // Add a second module via inside-Canvas floating palette
    fireEvent.click(screen.getByRole("button", { name: /\+ Добавить блок в цепочку/i }));
    fireEvent.click(screen.getByRole("button", { name: /\+ Вставить сервисный модуль/i }));
    await waitFor(() => {
      expect(compileCalls.length).toBeGreaterThanOrEqual(1);
    });

    // Start run and simulate real-time AI decision + transition over WebSocket
    const startBtn = screen.getByRole("button", { name: /Запустить сценарий/i });
    fireEvent.click(startBtn);
    await waitFor(() => {
      expect(MockWebSocket.instances.length).toBeGreaterThan(0);
    });

    const ws = MockWebSocket.instances[MockWebSocket.instances.length - 1]!;
    act(() => {
      ws.onmessage?.(
        new MessageEvent("message", {
          data: JSON.stringify({
            event: "run.ai.decision",
            run_id: "run-live-777",
            device_id: "67031JEA321773",
            decision: {
              timestamp_ms: 5000,
              step_id: "b1__ai_route_session",
              decision_kind: "ai_branch",
              used_ai: true,
              ai_model: "grok-4.7",
              chosen_branch: "active_session",
              target_step_id: "b1__logout_active_session",
              action: null,
              reason: "На экране уже видна кнопка Logout — выполняем выход перед новым входом",
              latency_ms: 412,
              fallback_used: false,
            },
          }),
        })
      );
      ws.onmessage?.(
        new MessageEvent("message", {
          data: JSON.stringify({
            event: "run.step.transition",
            run_id: "run-live-777",
            device_id: "67031JEA321773",
            transition: {
              timestamp_ms: 5005,
              from_step_id: "b1__ai_route_session",
              to_step_id: "b1__logout_active_session",
              transition_kind: "ai_branch",
              label: "🤖 AI: Сессия активна -> Выйти и войти заново",
            },
          }),
        })
      );
    });

    await waitFor(() => {
      expect(
        screen.getByText(/На экране уже видна кнопка Logout/i)
      ).toBeInTheDocument();
    });
  });
});
