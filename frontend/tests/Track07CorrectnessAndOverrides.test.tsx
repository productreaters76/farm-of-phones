import "@testing-library/jest-dom/vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "../src/App";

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

describe("Track 07: Closed-Loop САР Studio UI (3-Tier Badge, Missing Credentials -> EntityVaultDB, JSON Override Persist/Rollback, Verification Report)", () => {
  beforeEach(() => {
    MockWebSocket.instances = [];
    vi.stubGlobal("WebSocket", MockWebSocket);
  });

  it("prompts operator with credential inputs on missing_credentials, saves to EntityVaultDB, and opens Entities drawer", async () => {
    let submittedCreds: Record<string, unknown> | null = null;

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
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
                capabilities: ["uinput_native", "jpeg_stream"],
                root_provider: "KernelSU-Next",
                battery_level: 80,
                current_package: "com.android.chrome",
              },
            },
          ]),
          { status: 200 }
        );
      }

      if (url.endsWith("/api/runs") && method === "GET") {
        return new Response(
          JSON.stringify([
            {
              run_id: "run-missing-creds-07",
              device_id: "67031JEA321773",
              scenario_id: "blueprint_account_auth",
              scenario_name: "Адаптивный вход Proton",
              status: "paused_operator",
              active_tier: "tier3_operator",
              pause_reason: "missing_credentials",
              credential_request: {
                device_id: "67031JEA321773",
                service_domain: "proton.me",
                login_url: "https://account.proton.me/login",
                block_id: "b1_proton",
                step_id: "b1_proton__open_login",
                missing_fields: ["login", "password"],
                existing_login: "",
                prompt_ru:
                  "Для телефона-сущности «67031JEA321773» не хватает доступов к сервису «proton.me».",
              },
              operator_message:
                "Для телефона-сущности «67031JEA321773» не хватает доступов к сервису «proton.me».",
              current_step_index: 0,
              total_steps: 6,
              current_step_id: "b1_proton__open_login",
              started_at_ms: 1000,
              finished_at_ms: null,
              error_message: null,
              variables: {},
              logs: [],
              transitions: [],
              ai_decisions: [],
              config_overrides: [],
              verification_report: null,
            },
          ]),
          { status: 200 }
        );
      }

      if (url.endsWith("/api/runs/run-missing-creds-07/credentials") && method === "POST") {
        submittedCreds = JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>;
        return new Response(
          JSON.stringify({
            run_id: "run-missing-creds-07",
            device_id: "67031JEA321773",
            scenario_id: "blueprint_account_auth",
            scenario_name: "Адаптивный вход Proton",
            status: "running",
            active_tier: "tier1_algorithm",
            pause_reason: null,
            credential_request: null,
            current_step_index: 1,
            total_steps: 6,
            current_step_id: "b1_proton__type_login",
            started_at_ms: 1000,
            finished_at_ms: null,
            error_message: null,
            variables: {},
            logs: [],
            transitions: [],
            ai_decisions: [],
            config_overrides: [],
            verification_report: null,
          }),
          { status: 200 }
        );
      }

      if (url.endsWith("/api/entities") && method === "GET") {
        return new Response(
          JSON.stringify([
            {
              device_id: "67031JEA321773",
              display_name: "Pixel 10a Основной",
              model: "Pixel 10a",
              driver_kind: "physical",
              assigned_proxy: "usb:eth9",
              notes: "",
              updated_at_ms: 2000,
            },
          ]),
          { status: 200 }
        );
      }

      if (url.includes("/api/entities/credentials") && method === "GET") {
        return new Response(
          JSON.stringify([
            {
              device_id: "67031JEA321773",
              service_domain: "proton.me",
              login: "zia.pixel10a@proton.me",
              masked_password: "••••••••",
              has_password: true,
              display_name: "",
              extra_fields: {},
              updated_at_ms: 3000,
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
              name: "Адаптивный вход Proton",
              description: "",
              variables: {},
              step_count: 6,
              block_count: 1,
            },
          ]),
          { status: 200 }
        );
      }

      if (url.endsWith("/api/scenarios/blueprint_account_auth") && method === "GET") {
        return new Response(
          JSON.stringify({
            id: "blueprint_account_auth",
            name: "Адаптивный вход Proton",
            description: "",
            variables: {},
            step_count: 1,
            block_count: 1,
            raw_text: "schema_version: '1.5'\nid: blueprint_account_auth\nname: Proton\nsteps:\n  - id: s1\n    action: launch_app\n    package: com.android.chrome\n",
            steps: [{ id: "s1", action: "launch_app", package: "com.android.chrome" }],
            blocks: [],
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
            ai_effort: "",
            masked_api_key: "agk_***",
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
            total_ai_calls: 0,
            last_latency_ms: null,
            effective_mode_label_ru: "Гибридный (Графовый FSM + AI-супервизор)",
          }),
          { status: 200 }
        );
      }

      return new Response(JSON.stringify([]), { status: 200 });
    });

    vi.stubGlobal("fetch", fetchMock);
    render(<App />);

    const form = await screen.findByTestId("operator-missing-credentials-form");
    expect(form).toBeInTheDocument();
    expect(screen.getByTestId("control-tier-badge")).toHaveTextContent(/Ур\.3/i);

    fireEvent.change(screen.getByLabelText("Логин для сохранения в БД"), {
      target: { value: "zia.pixel10a@proton.me" },
    });
    fireEvent.change(screen.getByLabelText("Пароль для сохранения в БД"), {
      target: { value: "Proton!Vault2026" },
    });
    fireEvent.click(screen.getByTestId("save-run-credentials-btn"));

    await waitFor(() => {
      expect(submittedCreds).toEqual({
        login: "zia.pixel10a@proton.me",
        password: "Proton!Vault2026",
      });
    });

    // Open EntityVaultDB drawer from left rail
    fireEvent.click(screen.getByTestId("rail-entities-btn"));
    expect(await screen.findByText(/zia\.pixel10a@proton\.me/i)).toBeInTheDocument();
  });

  it("renders JSON Override cards with Persist to Scenario + Domain Profile / Rollback and 3-Level Verification Report", async () => {
    let persistedCalled = false;
    let rollbackCalled = false;

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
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

      if (url.endsWith("/api/runs") && method === "POST") {
        return new Response(
          JSON.stringify({
            run_id: "run-sar-ov-07",
            device_id: "67031JEA321773",
            scenario_id: "blueprint_account_auth",
            scenario_name: "Адаптивный конвейер САР",
            status: "completed",
            active_tier: "tier1_algorithm",
            current_step_index: 4,
            total_steps: 4,
            current_step_id: "b1_ya__type_login",
            started_at_ms: 1000,
            finished_at_ms: 2500,
            error_message: null,
            variables: {},
            logs: [],
            transitions: [],
            ai_decisions: [],
            config_overrides: [
              {
                override_id: "ov-ya-01",
                timestamp_ms: 1800,
                step_id: "b1_ya__type_login",
                block_id: "b1_ya",
                service_domain: "ya.ru",
                step_suffix: "type_login",
                previous_config: { selector: { resource_id: "old-login" } },
                new_config: { selector: { resource_id: "passp-field-login" } },
                reason: "Обновлен селектор поля логина Яндекс ID",
                status: "active",
              },
            ],
            verification_report: {
              overall_status: "verified",
              summary_ru: "Все блоки (2/2) подтверждены контуром САР.",
              verified_steps_count: 4,
              overridden_steps_count: 1,
              blocks: [
                {
                  block_id: "b1_ya",
                  block_title: "🌐 Адаптивный вход (ya.ru)",
                  service_domain: "ya.ru",
                  status: "verified",
                  isolated: false,
                  used_ai_check: true,
                  summary_ru: "Форма Яндекс ID подтверждена.",
                },
              ],
            },
          }),
          { status: 200 }
        );
      }

      if (url.endsWith("/api/runs/run-sar-ov-07/overrides/ov-ya-01/persist") && method === "POST") {
        persistedCalled = true;
        return new Response(
          JSON.stringify({
            status: "ok",
            override: {
              override_id: "ov-ya-01",
              timestamp_ms: 1800,
              step_id: "b1_ya__type_login",
              block_id: "b1_ya",
              service_domain: "ya.ru",
              step_suffix: "type_login",
              previous_config: { selector: { resource_id: "old-login" } },
              new_config: { selector: { resource_id: "passp-field-login" } },
              reason: "Обновлен селектор поля логина Яндекс ID",
              status: "persisted",
            },
            scenario: null,
          }),
          { status: 200 }
        );
      }

      if (url.endsWith("/api/runs/run-sar-ov-07/overrides/ov-ya-01/rollback") && method === "POST") {
        rollbackCalled = true;
        return new Response(
          JSON.stringify({
            status: "ok",
            override: {
              override_id: "ov-ya-01",
              timestamp_ms: 1800,
              step_id: "b1_ya__type_login",
              block_id: "b1_ya",
              service_domain: "ya.ru",
              step_suffix: "type_login",
              previous_config: { selector: { resource_id: "old-login" } },
              new_config: { selector: { resource_id: "passp-field-login" } },
              reason: "Обновлен селектор поля логина Яндекс ID",
              status: "rolled_back",
            },
            scenario: null,
          }),
          { status: 200 }
        );
      }

      if (url.endsWith("/api/scenarios") && method === "GET") {
        return new Response(
          JSON.stringify([
            {
              id: "blueprint_account_auth",
              name: "Адаптивный конвейер САР",
              description: "",
              variables: {},
              step_count: 4,
              block_count: 1,
            },
          ]),
          { status: 200 }
        );
      }

      if (url.endsWith("/api/scenarios/blueprint_account_auth") && method === "GET") {
        return new Response(
          JSON.stringify({
            id: "blueprint_account_auth",
            name: "Адаптивный конвейер САР",
            description: "",
            variables: {},
            step_count: 1,
            block_count: 1,
            raw_text: "schema_version: '1.5'\nid: blueprint_account_auth\nname: Demo\nsteps:\n  - id: s1\n    action: launch_app\n    package: com.android.chrome\n",
            steps: [{ id: "s1", action: "launch_app", package: "com.android.chrome" }],
            blocks: [],
          }),
          { status: 200 }
        );
      }

      return new Response(JSON.stringify([]), { status: 200 });
    });

    vi.stubGlobal("fetch", fetchMock);
    render(<App />);

    const startBtn = await screen.findByRole("button", { name: /Запустить сценарий/i });
    await waitFor(() => expect(startBtn).not.toBeDisabled());
    await act(async () => {
      fireEvent.click(startBtn);
    });

    expect(await screen.findByTestId("verification-report-badge")).toHaveTextContent(
      /Все блоки \(2\/2\) подтверждены/i
    );
    expect(screen.getByTestId("runtime-overrides-panel")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("persist-override-btn-ov-ya-01"));
    await waitFor(() => expect(persistedCalled).toBe(true));

    fireEvent.click(screen.getByTestId("rollback-override-btn-ov-ya-01"));
    await waitFor(() => expect(rollbackCalled).toBe(true));
  });
});
