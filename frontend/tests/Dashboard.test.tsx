import "@testing-library/jest-dom/vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import App from "../src/App";
import {
  PFVF_CODEC_H264,
  buildYamlStepFromInspectedTarget,
  decodePfvfFrame,
  isAnnexBKeyframe,
  type ExecutionModulesSnapshot,
} from "../src/types/protocol";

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

describe("PFVF binary frame decoder (SVG + H.264 WebCodecs) & Operator Dashboard UI", () => {
  beforeEach(() => {
    MockWebSocket.instances = [];
    vi.stubGlobal("WebSocket", MockWebSocket);
  });

  it("decodes 17-byte PFVF binary frame header for SVG and H.264 keyframes accurately", () => {
    const svgBytes = new TextEncoder().encode("<svg>pixel10</svg>");
    const buf = new ArrayBuffer(17 + svgBytes.length);
    const view = new DataView(buf);
    view.setUint8(0, 0x50);
    view.setUint8(1, 0x46);
    view.setUint8(2, 0x56);
    view.setUint8(3, 0x46);
    view.setUint8(4, 0x04);
    view.setUint16(5, 1080, false);
    view.setUint16(7, 2424, false);
    view.setBigUint64(9, 1797777600123n, false);
    new Uint8Array(buf, 17).set(svgBytes);

    const frame = decodePfvfFrame(buf);
    expect(frame.mimeType).toBe("image/svg+xml;charset=utf-8");
    expect(frame.width).toBe(1080);
    expect(frame.height).toBe(2424);

    // H.264 Annex-B SPS + IDR NAL frame
    const h264Key = new Uint8Array([0x00, 0x00, 0x00, 0x01, 0x67, 0x42, 0x00, 0x1f]);
    const h264Delta = new Uint8Array([0x00, 0x00, 0x00, 0x01, 0x41, 0x9a]);
    expect(isAnnexBKeyframe(h264Key)).toBe(true);
    expect(isAnnexBKeyframe(h264Delta)).toBe(false);

    const h264Buf = new ArrayBuffer(17 + h264Key.length);
    const h264View = new DataView(h264Buf);
    h264View.setUint8(0, 0x50);
    h264View.setUint8(1, 0x46);
    h264View.setUint8(2, 0x56);
    h264View.setUint8(3, 0x46);
    h264View.setUint8(4, PFVF_CODEC_H264);
    h264View.setUint16(5, 1080, false);
    h264View.setUint16(7, 2424, false);
    h264View.setBigUint64(9, 1797777600999n, false);
    new Uint8Array(h264Buf, 17).set(h264Key);

    const decodedH264 = decodePfvfFrame(h264Buf);
    expect(decodedH264.codec).toBe(PFVF_CODEC_H264);
    expect(decodedH264.mimeType).toBe("video/h264");
  });

  it("generates Scenario DSL v1.1 YAML step from native or OCR inspected screen element", () => {
    const yamlNative = buildYamlStepFromInspectedTarget(
      {
        source: "ui_tree",
        label: "Создать аккаунт",
        resourceId: "com.google.android.gms:id/create_account_btn",
        text: "Создать аккаунт",
        bounds: { left: 72, top: 1940, right: 520, bottom: 2090 },
      },
      22
    );
    expect(yamlNative).toContain('action: "human_tap"');
    expect(yamlNative).toContain('resource_id: "create_account_btn"');

    const yamlOcr = buildYamlStepFromInspectedTarget(
      {
        source: "ocr",
        label: "Принимаю",
        resourceId: "",
        text: "Принимаю",
        bounds: { left: 680, top: 2010, right: 980, bottom: 2130 },
      },
      23
    );
    expect(yamlOcr).toContain('ocr_contains: "Принимаю"');
  });

  it("renders devices, inside-canvas unique email generator, YAML drawer validation, and triggers run with pause_on_error", async () => {
    const startedRunPayloads: Array<Record<string, unknown>> = [];

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/devices")) {
        return new Response(
          JSON.stringify([
            {
              device_id: "sim-pixel7-01",
              driver_kind: "pfdp_ws",
              online: true,
              connected_at_ms: 1000,
              last_seen_ms: 2000,
              info: {
                model: "Google Pixel 10 (Virtual Android 16)",
                android_version: "16",
                screen: { width: 1080, height: 2424, density_dpi: 420 },
                capabilities: ["uinput_touch", "ui_hierarchy", "live_mobile_browser"],
                root_provider: "KernelSU-Next+SUSFS",
                battery_level: 88,
                current_package: "com.android.chrome",
              },
            },
          ]),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/incidents")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/api/scenarios")) {
        return new Response(
          JSON.stringify([
            {
              id: "live_web_automationexercise_signup",
              name: "Живая регистрация аккаунта (automationexercise.com)",
              description: "Реальная регистрация аккаунта",
              variables: { first_name: "Alexey", email: "demo@example.com" },
              step_count: 21,
            },
          ]),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/scenarios/live_web_automationexercise_signup")) {
        return new Response(
          JSON.stringify({
            id: "live_web_automationexercise_signup",
            name: "Живая регистрация аккаунта (automationexercise.com)",
            description: "Реальная регистрация аккаунта",
            variables: { first_name: "Alexey", email: "demo@example.com" },
            step_count: 21,
            raw_text: 'schema_version: "1.1"\nid: "live_web_automationexercise_signup"\nsteps:\n',
            steps: [],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/scenarios/validate")) {
        return new Response(
          JSON.stringify({
            valid: true,
            message: "Сценарий корректен (21 шагов).",
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/runs") && init?.method === "POST") {
        startedRunPayloads.push(JSON.parse(String(init.body ?? "{}")) as Record<string, unknown>);
        return new Response(
          JSON.stringify({
            run_id: "run-001",
            device_id: "sim-pixel7-01",
            scenario_id: "live_web_automationexercise_signup",
            scenario_name: "Живая регистрация аккаунта (automationexercise.com)",
            status: "running",
            current_step_index: 1,
            total_steps: 21,
            current_step_id: "open_site",
            started_at_ms: 3000,
            finished_at_ms: null,
            error_message: null,
            pause_on_error: true,
            operator_message: null,
            active_incident_id: null,
            variables: { first_name: "Dmitry", email: "demo@example.com" },
            logs: [
              {
                timestamp_ms: 3010,
                level: "info",
                step_id: "open_site",
                message: "[1/21] Запуск приложения com.android.chrome",
              },
            ],
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });

    vi.stubGlobal("fetch", fetchMock);

    render(<App />);

    await waitFor(() => {
      expect(screen.getAllByText(/Google Pixel 10/i).length).toBeGreaterThanOrEqual(1);
    });

    expect(screen.getByText(/Инспектор шагов/i)).toBeInTheDocument();

    // Open inside-canvas legacy scenario parameters popover & generate unique Email
    fireEvent.click(screen.getByRole("button", { name: /Параметры сценария/i }));
    const genEmailBtn = screen.getByRole("button", { name: /Новый Email/i });
    fireEvent.click(genEmailBtn);
    const emailInput = screen.getByLabelText(/Email/i) as HTMLInputElement;
    expect(emailInput.value).not.toBe("demo@example.com");
    expect(emailInput.value).toContain("@");

    const firstNameInput = await screen.findByDisplayValue("Alexey");
    fireEvent.change(firstNameInput, { target: { value: "Dmitry" } });
    expect((firstNameInput as HTMLInputElement).value).toBe("Dmitry");

    // Open Scenarios / YAML slide-over drawer from Make Left Rail and validate YAML
    fireEvent.click(screen.getByTitle(/Сценарии, загрузка и код YAML/i));
    const validateBtn = screen.getByRole("button", { name: /Проверить сценарий/i });
    fireEvent.click(validateBtn);
    await waitFor(() => {
      expect(screen.getByText(/корректен \(21 шагов\)/i)).toBeInTheDocument();
    });

    // Launch scenario from Make Bottom Dock & inspect log in Logs drawer
    const startBtn = screen.getByRole("button", { name: /Запустить сценарий/i });
    fireEvent.click(startBtn);
    fireEvent.click(screen.getByTestId("rail-logs-btn"));
    await waitFor(() => {
      expect(screen.getByText(/Запуск приложения com\.android\.chrome/i)).toBeInTheDocument();
    });
    expect(startedRunPayloads[0]?.pause_on_error).toBe(true);
  });

  it("supports direct PC keyboard typing & Backspace on canvas, compact manual text input, and operator incident resolution", async () => {
    const typedTexts: string[] = [];
    const pressedKeys: string[] = [];
    const resolvedDecisions: Array<{ decision: string; note: string }> = [];

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/devices")) {
        return new Response(
          JSON.stringify([
            {
              device_id: "virtual-pixel10-01",
              driver_kind: "pfdp_ws",
              online: true,
              connected_at_ms: 1000,
              last_seen_ms: 2000,
              info: {
                model: "Google Pixel 10 (Phone-Free Android 16)",
                android_version: "16",
                screen: { width: 1080, height: 2400, density_dpi: 420 },
                capabilities: ["live_mobile_browser"],
                root_provider: null,
                battery_level: 95,
                current_package: "com.android.chrome",
              },
            },
          ]),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/incidents")) {
        return new Response(
          JSON.stringify([
            {
              incident_id: "inc-101",
              created_at_ms: 5000,
              resolved_at_ms: null,
              run_id: "run-google-1",
              device_id: "virtual-pixel10-01",
              scenario_id: "live_web_google_account_login",
              scenario_name: "3. Живой вход в готовый аккаунт Google",
              step_index: 5,
              total_steps: 10,
              step_id: "wait_google_password_field",
              step_action: "wait_for_element",
              error_type: "TimeoutError",
              error_message: "Элемент не найден за 8000 мс",
              screen_package: "com.android.chrome",
              screen_activity: "https://accounts.google.com/signin/v2/challenge",
              visible_elements_sample: ["[input] id=ca «Введите текст»"],
              requires_human_security_gate: true,
              status: "pending",
              decision: null,
              resolved_by: null,
              resolution_note: "",
            },
          ]),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/scenarios")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/api/devices/virtual-pixel10-01/type") && init?.method === "POST") {
        const parsed = JSON.parse(String(init.body ?? "{}")) as { text: string };
        typedTexts.push(parsed.text);
        return new Response(
          JSON.stringify({
            status: "ok",
            device_id: "virtual-pixel10-01",
            length: parsed.text.length,
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/devices/virtual-pixel10-01/key") && init?.method === "POST") {
        const parsed = JSON.parse(String(init.body ?? "{}")) as { key: string };
        pressedKeys.push(parsed.key);
        return new Response(
          JSON.stringify({ status: "ok", device_id: "virtual-pixel10-01", key: parsed.key }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/runs") && init?.method === "POST") {
        return new Response(
          JSON.stringify({
            run_id: "run-google-1",
            device_id: "virtual-pixel10-01",
            scenario_id: "live_web_google_account_login",
            scenario_name: "3. Живой вход в готовый аккаунт Google",
            status: "paused_operator",
            current_step_index: 4,
            total_steps: 10,
            current_step_id: "wait_google_password_field",
            started_at_ms: 4000,
            finished_at_ms: null,
            error_message: null,
            pause_on_error: true,
            operator_message:
              "Нештатная ситуация на шаге 5/10 «wait_google_password_field»: промежуточный экран проверки",
            active_incident_id: "inc-101",
            variables: {},
            logs: [],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/runs/run-google-1/resolve") && init?.method === "POST") {
        const parsed = JSON.parse(String(init.body ?? "{}")) as {
          decision: string;
          note: string;
        };
        resolvedDecisions.push(parsed);
        return new Response(
          JSON.stringify({
            run_id: "run-google-1",
            device_id: "virtual-pixel10-01",
            scenario_id: "live_web_google_account_login",
            scenario_name: "3. Живой вход в готовый аккаунт Google",
            status: "running",
            current_step_index: 4,
            total_steps: 10,
            current_step_id: "wait_google_password_field",
            started_at_ms: 4000,
            finished_at_ms: null,
            error_message: null,
            pause_on_error: true,
            operator_message: null,
            active_incident_id: null,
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

    await waitFor(() => {
      expect(screen.getAllByText(/Google Pixel 10/i).length).toBeGreaterThanOrEqual(1);
    });

    // 1. Direct PC keyboard typing + Backspace on phone screen <canvas>
    const phoneCanvas = screen.getByLabelText(/Экран смартфона для касаний и ввода с клавиатуры/i);
    fireEvent.focus(phoneCanvas);
    fireEvent.keyDown(phoneCanvas, { key: "a" });
    fireEvent.keyDown(phoneCanvas, { key: "7" });
    await waitFor(() => {
      expect(typedTexts).toEqual(["a7"]);
    });

    fireEvent.keyDown(phoneCanvas, { key: "Backspace" });
    await waitFor(() => {
      expect(pressedKeys).toContain("backspace");
    });

    // 2. Compact manual text input bar with "Ввести + ↵"
    const topManualInput = screen.getByLabelText(/Ручной ввод текста на экран/i);
    fireEvent.change(topManualInput, { target: { value: "MANUAL_OK" } });
    fireEvent.click(screen.getByRole("button", { name: /Ввести \+ ↵/i }));
    await waitFor(() => {
      expect(typedTexts).toContain("MANUAL_OK");
      expect(pressedKeys).toContain("enter");
    });

    // 3. Incident History inside Logs drawer & Operator Intervention Card in Phone Dock
    fireEvent.click(screen.getByTestId("rail-logs-btn"));
    expect(screen.getByText(/Журнал нештатных ситуаций/i)).toBeInTheDocument();
    expect(screen.getByText(/wait_google_password_field/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Запустить сценарий/i }));
    await waitFor(() => {
      expect(screen.getByText(/промежуточный экран проверки/i)).toBeInTheDocument();
    });

    const noteField = screen.getByPlaceholderText(/Комментарий к ситуации/i);
    fireEvent.change(noteField, { target: { value: "Прошел экран вручную" } });

    const retryBtn = screen.getByRole("button", { name: /Повторить шаг и продолжить/i });
    fireEvent.click(retryBtn);

    await waitFor(() => {
      expect(resolvedDecisions).toEqual([
        { decision: "retry_step", note: "Прошел экран вручную" },
      ]);
    });
  });

  it("opens AI Modules & Supervisor tab inside Settings Modal, switches preset, and resets quota circuit breaker", async () => {
    const modulePayloads: Array<Record<string, unknown>> = [];
    let currentModules: ExecutionModulesSnapshot = {
      ai_configured: true,
      ai_base_url: "https://apiai.cods.live/v1",
      ai_model: "grok-4.7",
      ai_protocol: "responses",
      ai_effort: "",
      masked_api_key: "agk_01...124121",
      graph_fsm_enabled: true,
      ai_branching_enabled: true,
      ai_healing_enabled: true,
      ai_vision_enabled: false,
      auto_sequential_fallback: true,
      effective_ai_branching: false,
      effective_ai_healing: false,
      circuit_open: true,
      degraded_reason: "Лимит/доступ AI исчерпан (HTTP 429) — включен последовательный фолбэк",
      consecutive_failures: 1,
      auto_fallback_count: 1,
      total_ai_calls: 4,
      last_latency_ms: 820,
      effective_mode_label_ru: "Авто-фолбэк без AI (лимит или недоступность шлюза)",
    };

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/ai/status")) {
        return new Response(JSON.stringify(currentModules), { status: 200 });
      }
      if (url.endsWith("/api/ai/modules") && init?.method === "POST") {
        const body = JSON.parse(String(init.body ?? "{}")) as Record<string, unknown>;
        modulePayloads.push(body);
        if (body.reset_circuit) {
          currentModules = {
            ...currentModules,
            circuit_open: false,
            degraded_reason: null,
            effective_ai_branching: true,
            effective_ai_healing: true,
            effective_mode_label_ru: "Гибридный (Графовый FSM + AI-супервизор)",
          };
        } else if (body.preset === "sequential_only") {
          currentModules = {
            ...currentModules,
            graph_fsm_enabled: false,
            ai_branching_enabled: false,
            ai_healing_enabled: false,
            effective_ai_branching: false,
            effective_ai_healing: false,
            circuit_open: false,
            effective_mode_label_ru: "Простой последовательный сценарий",
          };
        }
        return new Response(JSON.stringify(currentModules), { status: 200 });
      }
      if (url.endsWith("/api/incidents")) {
        return new Response(
          JSON.stringify([
            {
              incident_id: "inc-heal-01",
              created_at_ms: 6000,
              resolved_at_ms: 6500,
              run_id: "run-heal-1",
              device_id: "virtual-pixel10-01",
              scenario_id: "live_web_hybrid_ai_login_and_check",
              scenario_name: "4. Гибридный вход с AI-супервизором",
              step_index: 4,
              total_steps: 9,
              step_id: "tap_submit",
              step_action: "human_tap",
              error_type: "TimeoutError",
              error_message: "Кнопка ниже видимого экрана",
              screen_package: "com.android.chrome",
              screen_activity: "https://automationexercise.com/login",
              visible_elements_sample: ["[input] id=login-email"],
              requires_human_security_gate: false,
              status: "resolved",
              decision: "swipe_and_retry",
              resolved_by: "ai_advisor",
              resolution_note: "Доскролл до кнопки Login",
            },
          ]),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });

    vi.stubGlobal("fetch", fetchMock);
    render(<App />);

    // Open Logs drawer to confirm incident history badge, then open Settings -> AI Supervisor tab
    fireEvent.click(screen.getByTestId("rail-logs-btn"));
    await waitFor(() => {
      expect(screen.getByText(/Доскролл экрана \+ повтор/i)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId("open-settings-btn"));
    fireEvent.click(screen.getByRole("tab", { name: /Модули исполнения и AI-супервизор/i }));

    await waitFor(() => {
      expect(screen.getAllByText(/Модули исполнения и AI-супервизор/i).length).toBeGreaterThanOrEqual(1);
      expect(screen.getByText(/Сработал авто-фолбэк без AI/i)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Сбросить блокировку лимита AI/i }));
    await waitFor(() => {
      expect(modulePayloads[0]).toEqual({ reset_circuit: true });
      expect(screen.getByText(/Гибридный \(Графовый FSM \+ AI-супервизор\)/i)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Простой последовательный сценарий/i }));
    await waitFor(() => {
      expect(modulePayloads[1]).toEqual({ preset: "sequential_only" });
    });
  });
});
