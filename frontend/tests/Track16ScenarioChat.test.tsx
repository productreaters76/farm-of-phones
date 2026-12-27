import "@testing-library/jest-dom/vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import App from "../src/App";

class MockWebSocket {
  static OPEN = 1;
  readyState = MockWebSocket.OPEN;
  binaryType = "arraybuffer";
  onmessage: ((ev: MessageEvent) => void) | null = null;
  onopen: (() => void) | null = null;
  onclose: (() => void) | null = null;
  constructor(_url: string) {
    setTimeout(() => this.onopen?.(), 0);
  }
  send(_data: string) {}
  close() {
    this.onclose?.();
  }
}

describe("Track 16: Interactive Scenario Architect Chat (Create, Refine & Recreate On-The-Fly)", () => {
  beforeEach(() => {
    vi.stubGlobal("WebSocket", MockWebSocket);
  });

  it("conducts multi-turn scenario creation, conversational refinement, and on-the-fly run launch", async () => {
    const chatRequests: Array<Record<string, unknown>> = [];

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/auth/status")) {
        return new Response(
          JSON.stringify({ auth_required: false, authenticated: true, node_label: "local-dev" }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/devices")) {
        return new Response(
          JSON.stringify([
            {
              device_id: "67031JEA321773",
              driver_kind: "physical",
              online: true,
              connected_at_ms: 1000,
              last_seen_ms: 1000,
              info: {
                model: "Pixel 10a",
                android_version: "17",
                screen: { width: 1080, height: 2424, density_dpi: 420 },
                capabilities: ["uinput_native"],
                root_provider: "KernelSU-Next",
                battery_level: 80,
                current_package: "com.android.chrome",
              },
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
            ai_vision_enabled: false,
            auto_sequential_fallback: true,
            effective_ai_branching: true,
            effective_ai_healing: true,
            circuit_open: false,
            degraded_reason: null,
            consecutive_failures: 0,
            auto_fallback_count: 0,
            total_ai_calls: 2,
            last_latency_ms: 350,
            effective_mode_label_ru: "Гибридный (Графовый FSM + AI-супервизор)",
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/ai/scenario-chat") && init?.method === "POST") {
        const body = JSON.parse(String(init.body ?? "{}")) as Record<string, unknown>;
        chatRequests.push(body);
        const turnNum = chatRequests.length;
        const isSecond = turnNum >= 2;
        const blocks = [
          {
            block_id: "b1_tt_stream",
            kind: "service_action",
            service_id: "universal_interaction",
            action_id: "watch_stream_loop",
            ai_enabled: true,
            params: {
              platform_or_url: "tiktok",
              repeat_count: isSecond ? "25" : "100",
              like_each: isSecond ? "off" : "on",
            },
          },
        ];
        return new Response(
          JSON.stringify({
            session_id: "chat-sess-01",
            mode_used: body.mode ?? "create",
            used_ai: true,
            ai_model: "grok-4.7",
            reply_ru: isSecond
              ? "Обновил поток TikTok: 25 рилсов, лайки ВЫКЛ."
              : "Собрал поток TikTok: 100 рилсов и лайк каждого.",
            changes_ru: isSecond
              ? ["Повторов потока: 25", "Лайк каждого: ВЫКЛ"]
              : ["Поток TikTok: 100 рилсов, лайк каждого: ВКЛ"],
            latency_ms: 410,
            detail: {
              id: "chat_tiktok_flow",
              name: isSecond ? "TikTok: 25 рилсов" : "TikTok: 100 рилсов",
              description: "Чат-сценарий",
              variables: {},
              step_count: 1,
              block_count: 1,
              raw_text: "schema_version: '1.4'\nid: chat_tiktok_flow\n",
              steps: [],
              blocks,
              graph: {
                nodes: [
                  {
                    id: "b1_tt_stream__reel_loop_gate",
                    index: 1,
                    title: isSecond ? "🔁 Цикл (25)" : "🔁 Цикл (100)",
                    action: "loop_gate",
                    kind: "branch",
                    block_id: "b1_tt_stream",
                    block_title: "🎛️ TikTok Поток",
                    service_id: "universal_interaction",
                    branch_only: false,
                    ai_connected: false,
                    summary_ru: "Поток TikTok",
                  },
                  {
                    id: "__complete__",
                    index: 2,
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
                    from_step_id: "b1_tt_stream__reel_loop_gate",
                    to_step_id: "__complete__",
                    kind: "branch_default",
                    label: "✅ Цикл завершен",
                  },
                ],
                blocks: [
                  {
                    block_id: "b1_tt_stream",
                    block_title: "🎛️ TikTok Поток",
                    service_id: "universal_interaction",
                    step_ids: ["b1_tt_stream__reel_loop_gate"],
                    has_branch: true,
                    has_ai_branch: false,
                  },
                ],
              },
            },
            messages: [
              {
                message_id: "m1",
                role: "user",
                mode: "create",
                content_ru: String(body.prompt),
                changes_ru: [],
                blocks: [],
                scenario_name: "",
                used_ai: false,
                ai_model: "",
                latency_ms: null,
                created_at_ms: 1000,
              },
              {
                message_id: "m2",
                role: "assistant",
                mode: String(body.mode ?? "create"),
                content_ru: isSecond
                  ? "Обновил поток TikTok: 25 рилсов, лайки ВЫКЛ."
                  : "Собрал поток TikTok: 100 рилсов и лайк каждого.",
                changes_ru: isSecond
                  ? ["Повторов потока: 25", "Лайк каждого: ВЫКЛ"]
                  : ["Поток TikTok: 100 рилсов, лайк каждого: ВКЛ"],
                blocks,
                scenario_name: isSecond ? "TikTok: 25 рилсов" : "TikTok: 100 рилсов",
                used_ai: true,
                ai_model: "grok-4.7",
                latency_ms: 410,
                created_at_ms: 1050,
              },
            ],
            started_run: body.auto_start_run
              ? {
                  run_id: "run-on-the-fly-1",
                  device_id: "67031JEA321773",
                  scenario_id: "chat_tiktok_flow",
                  scenario_name: "TikTok: 25 рилсов",
                  status: "running",
                  current_step_index: 0,
                  total_steps: 1,
                  current_step_id: "b1_tt_stream__reel_loop_gate",
                  started_at_ms: 2000,
                  finished_at_ms: null,
                  error_message: null,
                  variables: {},
                  logs: [],
                }
              : null,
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

    // Open Chat Architect
    fireEvent.click(screen.getByTestId("open-ai-generator-btn"));
    expect(screen.getByTestId("scenario-chat-dialog")).toBeInTheDocument();

    // Turn 1: Create 100 TikTok reels scenario
    const input = screen.getByPlaceholderText(/Опишите сценарий для Grok/i);
    fireEvent.change(input, {
      target: { value: "Зайти в TikTok, посмотреть 100 рилсов и пролайкать каждый" },
    });
    fireEvent.click(screen.getByTestId("submit-ai-generate-btn"));

    await waitFor(() => {
      expect(chatRequests.length).toBe(1);
      expect(
        screen.getAllByText(/Собрал поток TikTok: 100 рилсов и лайк каждого/i).length
      ).toBeGreaterThanOrEqual(1);
    });

    // Turn 2: Refine & Launch on the fly!
    fireEvent.change(input, {
      target: { value: "Измени на 25 рилсов и выключи лайки" },
    });
    fireEvent.click(screen.getByTestId("chat-generate-and-run-btn"));

    await waitFor(() => {
      expect(chatRequests.length).toBe(2);
      expect(chatRequests[1]!.auto_start_run).toBe(true);
      expect(chatRequests[1]!.session_id).toBe("chat-sess-01");
      expect(
        screen.getAllByText(/Обновил поток TikTok: 25 рилсов, лайки ВЫКЛ/i).length
      ).toBeGreaterThanOrEqual(1);
    });
  });
});
