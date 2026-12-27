import "@testing-library/jest-dom/vitest";
import { render, screen, fireEvent, waitFor, act } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import App from "../src/App";
import {
  computeScenarioGraphLayout,
  sampleBezierEdgePoints,
} from "../src/utils/scenarioGraphLayout";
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

const LOGIN_GRAPH_WITH_STEP4_AND_STEP5: ScenarioGraphDto = {
  nodes: [
    {
      id: "step1_open",
      index: 1,
      title: "Открыть страницу входа",
      action: "launch_app",
      kind: "action",
      block_id: "b1_login",
      block_title: "🛒 Вход",
      service_id: "automationexercise",
      branch_only: false,
      ai_connected: false,
      summary_ru: "/login",
    },
    {
      id: "step4_ai_route",
      index: 4,
      title: "🤖 AI-Развилка: Проверка активной сессии",
      action: "ai_branch",
      kind: "ai_branch",
      block_id: "b1_login",
      block_title: "🛒 Вход",
      service_id: "automationexercise",
      branch_only: false,
      ai_connected: true,
      summary_ru: "AI проверка",
    },
    {
      id: "step5_ui_check",
      index: 5,
      title: "Развилка: Уже выполнен вход?",
      action: "branch_on_element",
      kind: "branch",
      block_id: "b1_login",
      block_title: "🛒 Вход",
      service_id: "automationexercise",
      branch_only: false,
      ai_connected: false,
      summary_ru: "UI проверка",
    },
    {
      id: "step6_logout",
      index: 6,
      title: "Выход из прошлой сессии",
      action: "launch_app",
      kind: "action",
      block_id: "b1_login",
      block_title: "🛒 Вход",
      service_id: "automationexercise",
      branch_only: true,
      ai_connected: false,
      summary_ru: "/logout",
    },
    {
      id: "step8_scroll_login",
      index: 8,
      title: "Прокрутить к кнопке Login",
      action: "scroll_to_element",
      kind: "action",
      block_id: "b1_login",
      block_title: "🛒 Вход",
      service_id: "automationexercise",
      branch_only: false,
      ai_connected: false,
      summary_ru: "Login",
    },
    {
      id: "__complete__",
      index: 9,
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
    { id: "e_1_4", from_step_id: "step1_open", to_step_id: "step4_ai_route", kind: "linear", label: "" },
    {
      id: "e_4_6_active",
      from_step_id: "step4_ai_route",
      to_step_id: "step6_logout",
      kind: "ai_branch",
      label: "🤖 AI: Сессия активна",
      branch_key: "active_session",
    },
    {
      id: "e_4_8_form",
      from_step_id: "step4_ai_route",
      to_step_id: "step8_scroll_login",
      kind: "ai_branch",
      label: "🤖 AI: Форма входа открыта",
      branch_key: "login_form",
    },
    {
      id: "e_4_5_fb",
      from_step_id: "step4_ai_route",
      to_step_id: "step5_ui_check",
      kind: "ai_fallback",
      label: "🛡️ Резерв без AI",
    },
    {
      id: "e_5_6",
      from_step_id: "step5_ui_check",
      to_step_id: "step6_logout",
      kind: "branch_match",
      label: "Сессия активна",
    },
    {
      id: "e_5_8",
      from_step_id: "step5_ui_check",
      to_step_id: "step8_scroll_login",
      kind: "branch_default",
      label: "К форме",
    },
    {
      id: "e_6_8",
      from_step_id: "step6_logout",
      to_step_id: "step8_scroll_login",
      kind: "explicit",
      label: "Переход",
    },
    {
      id: "e_8_end",
      from_step_id: "step8_scroll_login",
      to_step_id: "__complete__",
      kind: "linear",
      label: "",
    },
  ],
  blocks: [
    {
      block_id: "b1_login",
      block_title: "🛒 Вход",
      service_id: "automationexercise",
      step_ids: [
        "step1_open",
        "step4_ai_route",
        "step5_ui_check",
        "step6_logout",
        "step8_scroll_login",
      ],
      has_branch: true,
      has_ai_branch: true,
    },
  ],
};

describe("Track 06: Make.com Single-Canvas Studio, Obstacle Routing, Node Drag, AutoFocus & Grok AI", () => {
  beforeEach(() => {
    MockWebSocket.instances = [];
    vi.stubGlobal("WebSocket", MockWebSocket);
  });

  it("routes Step 4 AI-branch around Step 5 without crossing Step 5 box in horizontal & vertical modes, and applies node drag overrides", () => {
    for (const orientation of ["horizontal", "vertical"] as const) {
      const layout = computeScenarioGraphLayout(LOGIN_GRAPH_WITH_STEP4_AND_STEP5, {
        orientation,
      });

      const step1 = layout.nodes.find((n) => n.id === "step1_open")!;
      const step4 = layout.nodes.find((n) => n.id === "step4_ai_route")!;
      const step5 = layout.nodes.find((n) => n.id === "step5_ui_check")!;
      const jumpEdge = layout.edges.find((e) => e.id === "e_4_8_form")!;

      if (orientation === "horizontal") {
        expect(step4.x).toBeGreaterThan(step1.x);
      } else {
        expect(step4.y).toBeGreaterThan(step1.y);
      }

      const curvePoints = sampleBezierEdgePoints(jumpEdge, 28);
      for (const pt of curvePoints) {
        const insideStep5 =
          pt.x >= step5.x + 2 &&
          pt.x <= step5.x + step5.width - 2 &&
          pt.y >= step5.y + 2 &&
          pt.y <= step5.y + step5.height - 2;
        expect(insideStep5).toBe(false);
      }
    }

    // Manual Drag & Drop node position override
    const draggedLayout = computeScenarioGraphLayout(LOGIN_GRAPH_WITH_STEP4_AND_STEP5, {
      orientation: "horizontal",
      positionOverrides: { step5_ui_check: { x: 777, y: 555 } },
    });
    const moved5 = draggedLayout.nodes.find((n) => n.id === "step5_ui_check")!;
    expect(moved5.x).toBe(777);
    expect(moved5.y).toBe(555);
  });

  it("removes clutter, puts Settings in popup, isolates per-block search inputs inside Canvas, tracks live AutoFocus, and generates scenarios via Grok AI", async () => {
    const compileBodies: Array<Record<string, unknown>> = [];
    const generateBodies: Array<Record<string, unknown>> = [];

    const twoSearchGraph: ScenarioGraphDto = {
      nodes: [
        {
          id: "b1_s1__type_query",
          index: 1,
          title: "Набрать поисковый запрос #1",
          action: "human_type",
          kind: "action",
          block_id: "b1_s1",
          block_title: "🔎 Google Поиск #1",
          service_id: "google_search",
          branch_only: false,
          ai_connected: false,
          summary_ru: "Курс BTC",
        },
        {
          id: "b2_s2__type_query",
          index: 2,
          title: "Набрать поисковый запрос #2",
          action: "human_type",
          kind: "action",
          block_id: "b2_s2",
          block_title: "🔎 Google Поиск #2",
          service_id: "google_search",
          branch_only: false,
          ai_connected: false,
          summary_ru: "Погода СПб",
        },
        {
          id: "__complete__",
          index: 3,
          title: "🏁 Завершено",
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
          from_step_id: "b1_s1__type_query",
          to_step_id: "b2_s2__type_query",
          kind: "linear",
          label: "",
        },
        {
          id: "e2",
          from_step_id: "b2_s2__type_query",
          to_step_id: "__complete__",
          kind: "linear",
          label: "",
        },
      ],
      blocks: [
        {
          block_id: "b1_s1",
          block_title: "🔎 Google Поиск #1",
          service_id: "google_search",
          step_ids: ["b1_s1__type_query"],
          has_branch: false,
          has_ai_branch: false,
        },
        {
          block_id: "b2_s2",
          block_title: "🔎 Google Поиск #2",
          service_id: "google_search",
          step_ids: ["b2_s2__type_query"],
          has_branch: false,
          has_ai_branch: false,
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
              id: "google_search",
              name: "Google Поиск",
              icon: "🔎",
              category: "web",
              package: "com.android.chrome",
              description: "Поиск в Google",
              actions: [
                {
                  id: "search",
                  intent: "search",
                  name: "Поиск запроса в Google",
                  description: "Поиск по Gboard",
                  supports_ai_branch: true,
                  supports_session_policy: false,
                  default_session_policy: "relogin",
                  parameters: [
                    {
                      key: "query",
                      label_ru: "Поисковый запрос",
                      default_value: "Привет",
                    },
                  ],
                },
              ],
            },
          ]),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/blocks/presets")) {
        return new Response(
          JSON.stringify([
            {
              id: "preset_multi_search_and_note",
              title_ru: "Два разных поиска в Google + Заметка",
              icon: "🔎",
              description_ru: "Два поиска",
              sample_prompt_ru: "Найди BTC и погоду",
              blocks: [],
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
            masked_api_key: "agk_01...124121",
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
            total_ai_calls: 2,
            last_latency_ms: 340,
            effective_mode_label_ru: "Гибридный (Графовый FSM + AI-супервизор)",
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/scenarios")) {
        return new Response(
          JSON.stringify([
            {
              id: "blueprint_account_auth",
              name: "Два поиска подряд",
              description: "Тест",
              variables: { b1_s1__query: "Курс BTC", b2_s2__query: "Погода СПб" },
              step_count: 2,
              block_count: 2,
            },
          ]),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/scenarios/blueprint_account_auth")) {
        return new Response(
          JSON.stringify({
            id: "blueprint_account_auth",
            name: "Два поиска подряд",
            description: "Тест",
            variables: { b1_s1__query: "Курс BTC", b2_s2__query: "Погода СПб" },
            step_count: 2,
            block_count: 2,
            raw_text: "schema_version: '1.4'\nid: blueprint_account_auth\n",
            steps: [],
            blocks: [
              {
                block_id: "b1_s1",
                kind: "service_action",
                service_id: "google_search",
                action_id: "search",
                ai_enabled: true,
                params: { query: "Курс BTC" },
              },
              {
                block_id: "b2_s2",
                kind: "service_action",
                service_id: "google_search",
                action_id: "search",
                ai_enabled: true,
                params: { query: "Погода СПб" },
              },
            ],
            graph: twoSearchGraph,
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/blocks/compile") && init?.method === "POST") {
        const parsed = JSON.parse(String(init.body ?? "{}")) as Record<string, unknown>;
        compileBodies.push(parsed);
        return new Response(
          JSON.stringify({
            id: "blueprint_account_auth",
            name: "Два поиска подряд",
            description: "Тест",
            variables: {},
            step_count: 2,
            block_count: 2,
            raw_text: "schema_version: '1.4'\nid: blueprint_account_auth\n",
            steps: [],
            blocks: parsed.blocks,
            graph: twoSearchGraph,
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/blocks/generate-ai") && init?.method === "POST") {
        const parsed = JSON.parse(String(init.body ?? "{}")) as Record<string, unknown>;
        generateBodies.push(parsed);
        return new Response(
          JSON.stringify({
            used_ai: true,
            ai_model: "grok-4.7",
            summary_ru: "Grok собрал 2 независимых блока поиска",
            latency_ms: 480,
            detail: {
              id: "ai_gen_flow",
              name: "AI Сценарий: 2 поиска",
              description: "Сгенерировано Grok",
              variables: { b1_s1__query: "Новости ИИ", b2_s2__query: "Курс ETH" },
              step_count: 2,
              block_count: 2,
              raw_text: "schema_version: '1.4'\nid: ai_gen_flow\n",
              steps: [],
              blocks: [
                {
                  block_id: "b1_s1",
                  kind: "service_action",
                  service_id: "google_search",
                  action_id: "search",
                  ai_enabled: true,
                  params: { query: "Новости ИИ" },
                },
                {
                  block_id: "b2_s2",
                  kind: "service_action",
                  service_id: "google_search",
                  action_id: "search",
                  ai_enabled: true,
                  params: { query: "Курс ETH" },
                },
              ],
              graph: twoSearchGraph,
            },
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/runs") && init?.method === "POST") {
        return new Response(
          JSON.stringify({
            run_id: "run-autofocus-1",
            device_id: "67031JEA321773",
            scenario_id: "blueprint_account_auth",
            scenario_name: "Два поиска подряд",
            status: "running",
            current_step_index: 0,
            total_steps: 2,
            current_step_id: "b1_s1__type_query",
            started_at_ms: 1000,
            finished_at_ms: null,
            error_message: null,
            variables: {},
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
    const { container } = render(<App />);

    await waitFor(() => {
      expect(screen.getByTestId("scenario-flow-canvas")).toBeInTheDocument();
    });

    // 1. Clutter removed from main screen: no browser-url-bar, no branches-inspector-grid, no inline speed-row/AiModulesPanel
    expect(screen.queryByLabelText(/URL мобильного браузера/i)).toBeNull();
    expect(container.querySelector(".branches-inspector-grid")).toBeNull();
    expect(screen.queryByLabelText(/Режим таймингов моторики/i)).toBeNull();

    // 2. Settings Popup opens and contains BOTH speed-row and AI Supervisor Modules
    fireEvent.click(screen.getByTestId("open-settings-btn"));
    expect(screen.getByLabelText(/Режим таймингов моторики/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: /Модули исполнения и AI-супервизор/i }));
    expect(screen.getByText(/Гибридный \(Графовый FSM \+ AI-супервизор\)/i)).toBeInTheDocument();
    fireEvent.click(screen.getByTestId("close-settings-btn"));

    // 3. Per-block encapsulated parameters inside Canvas: Block 1 and Block 2 have independent query inputs
    fireEvent.click(screen.getByTestId("canvas-block-chip-b1_s1"));
    const block1Query = screen.getByTestId("block-param-b1_s1-query") as HTMLInputElement;
    expect(block1Query.value).toBe("Курс BTC");
    fireEvent.change(block1Query, { target: { value: "Курс BTC обновлен" } });

    await waitFor(() => {
      expect(compileBodies.length).toBeGreaterThanOrEqual(1);
    });
    const lastBlocks = compileBodies[compileBodies.length - 1]!.blocks as Array<{
      block_id: string;
      params: Record<string, string>;
    }>;
    expect(lastBlocks[0]!.params.query).toBe("Курс BTC обновлен");
    expect(lastBlocks[1]!.params.query).toBe("Погода СПб");

    // 4. Live AutoFocus updates Canvas camera pan when active step advances during running scenario
    const flowCanvas = screen.getByTestId("scenario-flow-canvas");
    fireEvent.click(screen.getByRole("button", { name: /Запустить/i }));
    await waitFor(() => {
      expect(flowCanvas.getAttribute("data-active-step")).toBe("b1_s1__type_query");
    });
    const panBefore = flowCanvas.getAttribute("data-pan-x");

    const ws = MockWebSocket.instances[MockWebSocket.instances.length - 1]!;
    act(() => {
      ws.onmessage?.(
        new MessageEvent("message", {
          data: JSON.stringify({
            event: "run.step.started",
            run_id: "run-autofocus-1",
            device_id: "67031JEA321773",
            step_index: 2,
            total_steps: 2,
            step_id: "b2_s2__type_query",
            action: "human_type",
          }),
        })
      );
    });

    await waitFor(() => {
      expect(flowCanvas.getAttribute("data-active-step")).toBe("b2_s2__type_query");
      expect(flowCanvas.getAttribute("data-pan-x")).not.toBe(panBefore);
    });

    // 5. Grok AI Scenario Generator from prompt & presets
    fireEvent.click(screen.getByTestId("open-ai-generator-btn"));
    const promptBox = screen.getByPlaceholderText(/Опишите сценарий для Grok/i);
    fireEvent.change(promptBox, { target: { value: "Найди новости ИИ, а потом курс ETH" } });
    fireEvent.click(screen.getByTestId("submit-ai-generate-btn"));

    await waitFor(() => {
      expect(generateBodies.length).toBe(1);
      expect(screen.getByText(/Grok собрал 2 независимых блока поиска/i)).toBeInTheDocument();
    });
  });
});
