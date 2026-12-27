import "@testing-library/jest-dom/vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "../src/App";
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

const SAMPLE_CONDITION_GRAPH: ScenarioGraphDto = {
  nodes: [
    {
      id: "b1_cond__condition",
      index: 1,
      title: "🟠 Условие: Проверка текста",
      action: "branch_on_element",
      kind: "branch",
      block_id: "b1_cond",
      block_title: "🟠 Условие",
      service_id: "logic",
      branch_only: false,
      ai_connected: false,
      summary_ru: "Logged in as",
    },
    {
      id: "b2_search__open",
      index: 2,
      title: "Открыть поиск Google",
      action: "launch_app",
      kind: "action",
      block_id: "b2_search",
      block_title: "🔍 Поиск",
      service_id: "google_search",
      branch_only: false,
      ai_connected: false,
      summary_ru: "google.com",
    },
    {
      id: "__complete__",
      index: 3,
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
      id: "e_cond_yes",
      from_step_id: "b1_cond__condition",
      to_step_id: "b2_search__open",
      kind: "branch_match",
      label: "Да",
    },
    {
      id: "e_cond_no",
      from_step_id: "b1_cond__condition",
      to_step_id: "__complete__",
      kind: "branch_default",
      label: "Нет",
    },
    {
      id: "e_search_done",
      from_step_id: "b2_search__open",
      to_step_id: "__complete__",
      kind: "linear",
      label: "",
    },
  ],
  blocks: [
    {
      block_id: "b1_cond",
      block_title: "🟠 Условие",
      service_id: "logic",
      step_ids: ["b1_cond__condition"],
      has_branch: true,
      has_ai_branch: false,
    },
    {
      block_id: "b2_search",
      block_title: "🔍 Поиск",
      service_id: "google_search",
      step_ids: ["b2_search__open"],
      has_branch: false,
      has_ai_branch: false,
    },
  ],
};

function buildBaseFetchMock(overrides?: {
  existingRuns?: unknown[];
  onStartRun?: (body: Record<string, unknown>) => void;
  onCompileBlocks?: (body: Record<string, unknown>) => void;
  onCoach?: (body: Record<string, unknown>) => void;
}) {
  return vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = (init?.method ?? "GET").toUpperCase();

    if (url.endsWith("/api/devices") && method === "GET") {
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
              capabilities: ["uinput", "pfvf_jpeg"],
              root_provider: "KernelSU-Next",
              battery_level: 84,
              current_package: "com.android.chrome",
            },
          },
        ]),
        { status: 200 }
      );
    }

    if (url.endsWith("/api/runs") && method === "GET") {
      return new Response(JSON.stringify(overrides?.existingRuns ?? []), { status: 200 });
    }

    if (url.endsWith("/api/runs") && method === "POST") {
      const parsed = JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>;
      overrides?.onStartRun?.(parsed);
      return new Response(
        JSON.stringify({
          run_id: "run-fresh-06b",
          device_id: "67031JEA321773",
          scenario_id: "blueprint_account_auth",
          scenario_name: "Тест Условия и Поиска",
          status: "running",
          current_step_index: 0,
          total_steps: 2,
          current_step_id: "b1_cond__condition",
          started_at_ms: 3000,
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

    if (url.includes("/api/runs/") && url.endsWith("/stop") && method === "POST") {
      return new Response(
        JSON.stringify({
          run_id: "run-paused-stale",
          device_id: "67031JEA321773",
          scenario_id: "blueprint_account_auth",
          scenario_name: "Тест Условия и Поиска",
          status: "stopped",
          current_step_index: 0,
          total_steps: 2,
          current_step_id: "b1_cond__condition",
          started_at_ms: 1000,
          finished_at_ms: 2500,
          error_message: null,
          variables: {},
          logs: [],
          transitions: [],
          ai_decisions: [],
        }),
        { status: 200 }
      );
    }

    if (url.endsWith("/api/ai/status") && method === "GET") {
      return new Response(
        JSON.stringify({
          ai_configured: true,
          ai_base_url: "https://apiai.cods.live/v1",
          ai_model: "grok-4.7",
          ai_protocol: "responses",
          ai_effort: "medium",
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
          total_ai_calls: 3,
          last_latency_ms: 290,
          effective_mode_label_ru: "Гибридный (Графовый FSM + AI-супервизор)",
        }),
        { status: 200 }
      );
    }

    if (url.endsWith("/api/services") && method === "GET") {
      return new Response(
        JSON.stringify([
          {
            id: "google_search",
            name: "Google Поиск",
            icon: "🔍",
            category: "web",
            package: "com.android.chrome",
            description: "Поиск в Google",
            actions: [
              {
                id: "search",
                intent: "search",
                name: "Поиск в Google",
                description: "Ввод поискового запроса",
                supports_ai_branch: false,
                supports_session_policy: false,
                default_session_policy: "relogin",
                parameters: [
                  { key: "query", label_ru: "Поисковый запрос", default_value: "Pixel 10a" },
                ],
              },
            ],
          },
        ]),
        { status: 200 }
      );
    }

    if (url.endsWith("/api/scenarios") && method === "GET") {
      return new Response(
        JSON.stringify([
          {
            id: "blueprint_account_auth",
            name: "Тест Условия и Поиска",
            description: "Проверка Track 06.B",
            variables: { b1_cond__condition_text: "Logged in as" },
            step_count: 2,
            block_count: 2,
          },
        ]),
        { status: 200 }
      );
    }

    if (url.endsWith("/api/scenarios/blueprint_account_auth") && method === "GET") {
      return new Response(
        JSON.stringify({
          id: "blueprint_account_auth",
          name: "Тест Условия и Поиска",
          description: "Проверка Track 06.B",
          variables: { b1_cond__condition_text: "Logged in as" },
          step_count: 2,
          block_count: 2,
          raw_text: "schema_version: '1.4'\nid: blueprint_account_auth\n",
          steps: [],
          blocks: [
            {
              block_id: "b1_cond",
              kind: "condition_branch",
              title: "🟠 Условие: Если текст на экране",
              params: {
                condition_type: "text_contains",
                condition_value: "Logged in as",
                text_contains: "Logged in as",
              },
              if_found_target: "__next__",
              else_target: "__complete__",
              ai_enabled: false,
            },
            {
              block_id: "b2_search",
              kind: "service_action",
              service_id: "google_search",
              action_id: "search",
              params: { query: "Pixel 10a" },
            },
          ],
          graph: SAMPLE_CONDITION_GRAPH,
        }),
        { status: 200 }
      );
    }

    if (url.endsWith("/api/blocks/compile") && method === "POST") {
      const parsed = JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>;
      overrides?.onCompileBlocks?.(parsed);
      const nextBlocks = (parsed.blocks as unknown[]) ?? [];
      return new Response(
        JSON.stringify({
          id: "blueprint_account_auth",
          name: "Тест Условия и Поиска",
          description: "Проверка Track 06.B",
          variables: {},
          step_count: nextBlocks.length,
          block_count: nextBlocks.length,
          raw_text: "schema_version: '1.4'\nid: blueprint_account_auth\n",
          steps: [],
          blocks: nextBlocks,
          graph: SAMPLE_CONDITION_GRAPH,
        }),
        { status: 200 }
      );
    }

    if (url.endsWith("/api/devices/67031JEA321773/inspect") && method === "GET") {
      return new Response(
        JSON.stringify({
          device_id: "67031JEA321773",
          hierarchy: {
            package_name: "com.android.chrome",
            activity_name: "org.chromium.chrome.browser.ChromeTabbedActivity",
            nodes: [
              {
                node_id: "n0",
                class_name: "android.widget.FrameLayout",
                resource_id: "com.android.chrome:id/compositor_view_holder",
                text: "",
                content_desc: "Веб-просмотр",
                clickable: false,
                editable: false,
                focused: false,
                bounds: { left: 0, top: 152, right: 1080, bottom: 2424 },
              },
              {
                node_id: "n1",
                class_name: "android.widget.EditText",
                resource_id: "input-1",
                text: "",
                content_desc: "First Name",
                clickable: true,
                editable: true,
                focused: false,
                bounds: { left: 60, top: 420, right: 980, bottom: 540 },
              },
            ],
          },
          ocr_blocks: [
            {
              text: "Submit",
              confidence: 0.96,
              bounds: { left: 80, top: 1480, right: 340, bottom: 1580 },
            },
          ],
        }),
        { status: 200 }
      );
    }

    if (url.endsWith("/api/ai/coach") && method === "POST") {
      const parsed = JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>;
      overrides?.onCoach?.(parsed);
      return new Response(
        JSON.stringify({
          used_ai: true,
          ai_model: "grok-4.7",
          summary_ru: "Рекомендации AI по повышению стабильности сценария",
          tips: [
            "Используйте resource_id для полей формы вместо позиционного EditText.",
            "Скрывайте клавиатуру Gboard перед нажатием нижней кнопки Submit.",
          ],
          suggested_condition_patch: {
            condition_type: "resource_id_exists",
            condition_value: "logout-link",
          },
          latency_ms: 310,
        }),
        { status: 200 }
      );
    }

    return new Response(JSON.stringify([]), { status: 200 });
  });
}

describe("Track 06.B Make Studio Stabilization, Canvas Reset, Inspector, Condition Config & AI Coach", () => {
  beforeEach(() => {
    MockWebSocket.instances = [];
    vi.stubGlobal("WebSocket", MockWebSocket);
  });

  it("restores hanging paused_operator run on F5 with Stop button and sends replace_paused=true on restart", async () => {
    const startPayloads: Array<Record<string, unknown>> = [];
    const fetchMock = buildBaseFetchMock({
      existingRuns: [
        {
          run_id: "run-paused-stale",
          device_id: "67031JEA321773",
          scenario_id: "blueprint_account_auth",
          scenario_name: "Вход в аккаунт",
          status: "paused_operator",
          current_step_index: 1,
          total_steps: 4,
          current_step_id: "b1_cond__condition",
          started_at_ms: 1000,
          finished_at_ms: null,
          error_message: null,
          operator_message: "Пройдите проверку вручную или перезапустите прогон.",
          variables: {},
          logs: [],
          transitions: [],
          ai_decisions: [],
        },
      ],
      onStartRun: (body) => startPayloads.push(body),
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<App />);

    await waitFor(() => {
      expect(screen.getByRole("region", { name: /Карточка решения оператора/i })).toBeInTheDocument();
    });
    expect(screen.getByText(/Пройдите проверку вручную/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /■ Стоп/i })).toBeInTheDocument();

    // Restart directly while paused: sends replace_paused=true without needing manual Stop first
    const restartBtn = screen.getByRole("button", { name: /Запустить заново|Запустить сценарий/i });
    fireEvent.click(restartBtn);

    await waitFor(() => {
      expect(startPayloads.length).toBe(1);
    });
    expect(startPayloads[0]!.replace_paused).toBe(true);
  });

  it("automatically resets Canvas nodes from completed (green) back to initial start state (blue) after run finishes", async () => {
    const fetchMock = buildBaseFetchMock();
    vi.stubGlobal("fetch", fetchMock);

    render(<App />);

    const flowCanvas = await screen.findByTestId("scenario-flow-canvas");
    fireEvent.click(screen.getByRole("button", { name: /▶ Запустить сценарий/i }));

    await waitFor(() => {
      expect(flowCanvas.getAttribute("data-active-step")).toBe("b1_cond__condition");
    });

    const ws = MockWebSocket.instances[MockWebSocket.instances.length - 1]!;
    act(() => {
      ws.onmessage?.(
        new MessageEvent("message", {
          data: JSON.stringify({
            event: "run.step.transition",
            run_id: "run-fresh-06b",
            device_id: "67031JEA321773",
            transition: {
              timestamp_ms: 3200,
              from_step_id: "b1_cond__condition",
              to_step_id: "__complete__",
              transition_kind: "branch_default",
              label: "Нет",
            },
          }),
        })
      );
      ws.onmessage?.(
        new MessageEvent("message", {
          data: JSON.stringify({
            event: "run.status",
            run_id: "run-fresh-06b",
            device_id: "67031JEA321773",
            status: "completed",
            current_step_index: 2,
            total_steps: 2,
            current_step_id: "__complete__",
          }),
        })
      );
    });

    await waitFor(() => {
      expect(Number(flowCanvas.getAttribute("data-completed-count") ?? "0")).toBeGreaterThan(0);
    });

    // Wait for automatic visual reset (~1.6s) back to initial blue state ("idle", 0 completed nodes)
    await waitFor(
      () => {
        expect(flowCanvas.getAttribute("data-completed-count")).toBe("0");
        expect(flowCanvas.getAttribute("data-canvas-run-visual")).toBe("idle");
        expect(flowCanvas.getAttribute("data-active-step")).toBe("");
      },
      { timeout: 3200 }
    );
  });

  it("filters full-screen compositor_view_holder in Step Inspector and appends '+ Тап на Canvas' module directly", async () => {
    const compiledPayloads: Array<Record<string, unknown>> = [];
    const fetchMock = buildBaseFetchMock({
      onCompileBlocks: (body) => compiledPayloads.push(body),
    });
    vi.stubGlobal("fetch", fetchMock);

    const { container } = render(<App />);
    await screen.findByTestId("scenario-flow-canvas");

    // Verify phone bezel preserves exact 1080/2424 aspect ratio without horizontal cropping
    const bezel = container.querySelector(".phone-bezel") as HTMLElement | null;
    expect(bezel).not.toBeNull();
    expect(bezel?.getAttribute("data-aspect-ratio")).toBe("1080/2424");

    // Enable Step Inspector in phone dock
    const inspectorCheckbox = screen.getByRole("checkbox", { name: /Инспектор шагов/i });
    fireEvent.click(inspectorCheckbox);
    expect(screen.getByText(/Режим Инспектора активен/i)).toBeInTheDocument();

    const phoneCanvas = screen.getByLabelText(/Экран смартфона для касаний/i) as HTMLCanvasElement;
    vi.spyOn(phoneCanvas, "getBoundingClientRect").mockReturnValue({
      x: 0,
      y: 0,
      left: 0,
      top: 0,
      width: 270,
      height: 606,
      right: 270,
      bottom: 606,
      toJSON: () => ({}),
    });

    // Click at (50, 380) -> device coords (200, 1520) where full-screen compositor_view_holder overlaps OCR "Submit"
    fireEvent.mouseDown(phoneCanvas, { clientX: 50, clientY: 380 });
    fireEvent.mouseUp(phoneCanvas, { clientX: 50, clientY: 380 });

    // Must ignore full-screen compositor_view_holder ("Веб-просмотр") and pick OCR "Submit"!
    await waitFor(() => {
      expect(screen.getByRole("region", { name: /Найденный элемент экрана/i })).toHaveTextContent(
        /Submit/i
      );
    });

    fireEvent.click(screen.getByRole("button", { name: /\+ Тап на Canvas/i }));

    await waitFor(() => {
      expect(compiledPayloads.length).toBeGreaterThanOrEqual(1);
    });
    const sentBlocks = compiledPayloads[compiledPayloads.length - 1]!.blocks as Array<{
      kind: string;
      atomic_action?: string;
      params?: Record<string, string>;
    }>;
    expect(sentBlocks.length).toBe(3);
    expect(sentBlocks[2]!.kind).toBe("atomic_step");
    expect(sentBlocks[2]!.atomic_action).toBe("human_tap");
  });

  it("exposes extensible Condition block config (type, routes, AI-assist) and renders AI Scenario Coach advice", async () => {
    const compiledPayloads: Array<Record<string, unknown>> = [];
    const coachPayloads: Array<Record<string, unknown>> = [];
    const fetchMock = buildBaseFetchMock({
      onCompileBlocks: (body) => compiledPayloads.push(body),
      onCoach: (body) => coachPayloads.push(body),
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<App />);
    await screen.findByTestId("scenario-flow-canvas");

    // Open Condition block chip on Canvas
    fireEvent.click(screen.getByTestId("canvas-block-chip-b1_cond"));

    const condTypeSelect = screen.getByLabelText(/Тип условия/i) as HTMLSelectElement;
    expect(condTypeSelect.value).toBe("text_contains");
    fireEvent.change(condTypeSelect, { target: { value: "resource_id_exists" } });

    await waitFor(() => {
      expect(compiledPayloads.length).toBeGreaterThanOrEqual(1);
    });

    const aiAssistToggle = screen.getByRole("button", { name: /AI-помощь на условии/i });
    fireEvent.click(aiAssistToggle);

    await waitFor(() => {
      const latestBlocks = compiledPayloads[compiledPayloads.length - 1]!.blocks as Array<{
        ai_enabled?: boolean;
        params?: Record<string, string>;
      }>;
      expect(latestBlocks[0]!.params?.condition_type).toBe("resource_id_exists");
      expect(latestBlocks[0]!.ai_enabled).toBe(true);
    });

    // Open AI Scenario Coach
    fireEvent.click(screen.getByTestId("ai-coach-btn"));
    await waitFor(() => {
      expect(coachPayloads.length).toBe(1);
      expect(
        screen.getByText(/Рекомендации AI по повышению стабильности сценария/i)
      ).toBeInTheDocument();
      expect(
        screen.getByText(/Скрывайте клавиатуру Gboard перед нажатием нижней кнопки Submit/i)
      ).toBeInTheDocument();
    });
  });
});
