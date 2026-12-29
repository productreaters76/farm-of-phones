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

describe("Track 25: Service Documentation Explorer, Linear Ordinary Blocks, Verified Operator Teaching & Drift Full Rerun UI", () => {
  beforeEach(() => {
    vi.stubGlobal("WebSocket", MockWebSocket);
  });

  it("renders full_rerun_ai_and_operator badge, AI screenshot diagnosis + operator teaching input, and 1-click linear ordinary-block compilation", async () => {
    const resolveBodies: Array<Record<string, unknown>> = [];
    const linearCompileCalls: string[] = [];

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
                battery_level: 85,
                current_package: "com.android.chrome",
              },
            },
          ]),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/service-docs")) {
        return new Response(
          JSON.stringify([
            {
              service_key: "nordelvpn.com",
              service_kind: "website",
              display_name: "NordelVPN",
              entry_point: "https://nordelvpn.com/",
              overview_ru: "Мобильный сайт со скрытым меню ☰",
              navigation_pattern: "burger_drawer",
              screens_count: 2,
              capabilities_count: 2,
              operator_notes_count: 1,
              trust_status: "verified",
              doc_version: 2,
              drift_count: 0,
              updated_at_ms: 1700000200,
            },
          ]),
          { status: 200 }
        );
      }
      if (url.includes("/compile-linear-scenario") && init?.method === "POST") {
        linearCompileCalls.push(url);
        return new Response(
          JSON.stringify({
            service_key: "nordelvpn.com",
            service_kind: "website",
            intent: "login",
            source: "operator_verified",
            summary_ru: "Собран готовый линейный сценарий из обычных блоков",
            detail: {
              id: "linear_nordel_login",
              name: "Линейный сценарий: Вход NordelVPN",
              description: "",
              variables: {},
              step_count: 3,
              block_count: 3,
              raw_text: "schema_version: '1.5'\nid: linear_nordel_login\n",
              steps: [],
              blocks: [
                {
                  block_id: "b1_open",
                  kind: "atomic_step",
                  atomic_action: "launch_app",
                  title: "🌐 Открыть nordelvpn.com",
                  params: { package: "com.android.chrome", screen_hint: "https://nordelvpn.com/" },
                },
                {
                  block_id: "b2_burger",
                  kind: "atomic_step",
                  atomic_action: "human_tap",
                  title: "☰ Открыть бургер-меню",
                  params: { target_text: "☰" },
                },
                {
                  block_id: "b3_signin",
                  kind: "atomic_step",
                  atomic_action: "human_tap",
                  title: "👆 Нажать Sign in",
                  params: { target_text: "Sign in" },
                },
              ],
              graph: { nodes: [], edges: [], blocks: [] },
            },
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/runs") && (!init || !init.method || init.method === "GET")) {
        return new Response(
          JSON.stringify([
            {
              run_id: "run-drift-1",
              device_id: "67031JEA321773",
              scenario_id: "drift_flow",
              scenario_name: "DriftShop Login",
              status: "paused_operator",
              execution_strategy: "full_rerun_ai_and_operator",
              drift_full_rerun_count: 1,
              current_step_index: 1,
              total_steps: 4,
              current_step_id: "b1__tap_login",
              started_at_ms: 2000,
              finished_at_ms: null,
              error_message: null,
              operator_message: "Интерфейс изменился — подскажите новую кнопку",
              ai_visual_diagnosis_ru: "На скриншоте открыт обновлённый экран с кнопкой «Sign In v2».",
              ai_attempted_actions: ["tap_element_and_retry: попытка старого селектора"],
              operator_question_ru: "Нажать кнопку «Sign In v2»?",
              variables: {},
              logs: [],
            },
          ]),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/runs/run-drift-1/resolve") && init?.method === "POST") {
        const body = JSON.parse(String(init.body ?? "{}")) as Record<string, unknown>;
        resolveBodies.push(body);
        return new Response(
          JSON.stringify({
            run_id: "run-drift-1",
            device_id: "67031JEA321773",
            scenario_id: "drift_flow",
            scenario_name: "DriftShop Login",
            status: "running",
            execution_strategy: "full_rerun_ai_and_operator",
            current_step_index: 2,
            total_steps: 4,
            current_step_id: "b1__type_email",
            started_at_ms: 2000,
            finished_at_ms: null,
            error_message: null,
            variables: {},
            logs: [],
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });

    vi.stubGlobal("fetch", fetchMock);
    render(<App />);

    // 1. Verify full_rerun_ai_and_operator badge & AI screenshot diagnosis card
    await waitFor(() => {
      expect(screen.getByTestId("run-execution-strategy-badge")).toHaveTextContent(
        /Полный перепрогон: переобучение AI \+ Оператор/i
      );
      expect(screen.getByTestId("operator-ai-diagnosis-box")).toHaveTextContent(
        /Sign In v2/i
      );
    });

    // 2. Operator enters guidance & clicks «Повторить совет оператора, перепроверить и запомнить»
    const guidanceInput = screen.getByTestId("operator-guidance-input");
    fireEvent.change(guidanceInput, {
      target: { value: 'Нажми кнопку "Sign In v2"' },
    });
    fireEvent.click(screen.getByTestId("operator-teach-and-verify-btn"));

    await waitFor(() => {
      expect(resolveBodies.length).toBe(1);
      expect(resolveBodies[0].operator_guidance).toBe('Нажми кнопку "Sign In v2"');
    });

    // 3. Open Chat Architect, inspect studied ServiceDocVault passport, and compile linear blocks in 1 click!
    fireEvent.click(screen.getByTestId("open-ai-generator-btn"));
    await waitFor(() => {
      expect(screen.getByTestId("chat-explore-interface-btn")).toBeInTheDocument();
      expect(
        screen.getByTestId("compile-linear-blocks-btn-nordelvpn.com")
      ).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId("compile-linear-blocks-btn-nordelvpn.com"));
    await waitFor(() => {
      expect(linearCompileCalls.length).toBe(1);
    });
  });
});
