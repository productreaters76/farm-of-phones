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

describe("Track 21: PostgreSQL JSON Presets, Causal Action Tree Summary & 2-Phase Recon/Fast Mode UI", () => {
  beforeEach(() => {
    vi.stubGlobal("WebSocket", MockWebSocket);
  });

  it("displays PostgreSQL JSON presets, mapped Service Action Trees, and 2-phase execution strategy badge", async () => {
    const compileCalls: Array<Record<string, unknown>> = [];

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
      if (url.includes("/api/presets")) {
        return new Response(
          JSON.stringify([
            {
              preset_key: "domain::nordelvpn.com::open_burger_menu::abc123",
              scope: "domain",
              service_domain: "nordelvpn.com",
              intent: "open_burger_menu",
              kind: "open_navigation_drawer",
              title_ru: "Раскрыть бургер-меню ☰ (nordelvpn.com)",
              preset: {
                schema_version: "phonefarm.preset.v1",
                preset_id: "nordel_open_burger",
                kind: "open_navigation_drawer",
                intent: "open_burger_menu",
                title_ru: "Раскрыть бургер-меню ☰ (nordelvpn.com)",
                service_domain: "nordelvpn.com",
                requires_capability: null,
                unlocks_capabilities: ["nav_drawer_open"],
                params: { target_text: "☰" },
              },
              success_count: 7,
              failure_count: 0,
              avg_duration_ms: 140,
              source: "llm_discovered",
              updated_at_ms: 1700000000,
            },
          ]),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/service-maps")) {
        return new Response(
          JSON.stringify([
            {
              service_domain: "nordelvpn.com",
              execution_mode_ready: "fast_mapped_run",
              snapshots_count: 4,
              edges_count: 3,
              screen_roles: ["landing", "nav_drawer", "register_form", "account_dashboard"],
              updated_at_ms: 1700000100,
            },
          ]),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/runs") && (!init || !init.method || init.method === "GET")) {
        return new Response(
          JSON.stringify([
            {
              run_id: "run-fast-map-1",
              device_id: "67031JEA321773",
              scenario_id: "nordel_fast_flow",
              scenario_name: "NordelVPN Fast Run",
              status: "running",
              execution_strategy: "fast_mapped_run",
              recorded_snapshots_count: 4,
              map_drift_recoveries: 0,
              current_step_index: 1,
              total_steps: 6,
              current_step_id: "b1__open_burger",
              started_at_ms: 2000,
              finished_at_ms: null,
              error_message: null,
              variables: {},
              logs: [],
            },
          ]),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/blocks/compile") && init?.method === "POST") {
        const body = JSON.parse(String(init.body ?? "{}")) as Record<string, unknown>;
        compileCalls.push(body);
        return new Response(
          JSON.stringify({
            id: "make_custom_flow",
            name: "Сборка с JSON-пресетом",
            description: "",
            variables: {},
            step_count: 1,
            block_count: 1,
            raw_text: "schema_version: '1.5'\nid: make_custom_flow\n",
            steps: [],
            blocks: body.blocks ?? [],
            graph: { nodes: [], edges: [], blocks: [] },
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
      expect(screen.getByTestId("run-execution-strategy-badge")).toHaveTextContent(
        /Быстро по Дереву Действий PostgreSQL/i
      );
    });

    // Open Chat Architect and inspect PostgreSQL JSON Presets & Mapped Action Trees
    fireEvent.click(screen.getByTestId("open-ai-generator-btn"));
    expect(screen.getByTestId("pg-presets-and-trees-panel")).toBeInTheDocument();
    expect(screen.getAllByText(/nordelvpn\.com/i).length).toBeGreaterThanOrEqual(1);
    expect(
      screen.getByText(/Раскрыть бургер-меню ☰ \(nordelvpn\.com\)/i)
    ).toBeInTheDocument();

    // Apply the learned PostgreSQL atomic JSON preset onto Canvas!
    fireEvent.click(
      screen.getByTestId("apply-pg-preset-btn-domain::nordelvpn.com::open_burger_menu::abc123")
    );

    await waitFor(() => {
      expect(compileCalls.length).toBeGreaterThanOrEqual(1);
    });
  });
});
