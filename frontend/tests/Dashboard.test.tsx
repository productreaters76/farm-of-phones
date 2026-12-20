import "@testing-library/jest-dom/vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import App from "../src/App";
import {
  PFVF_CODEC_H264,
  buildYamlStepFromInspectedTarget,
  decodePfvfFrame,
  isAnnexBKeyframe,
} from "../src/types/protocol";

class MockWebSocket {
  static OPEN = 1;
  readyState = MockWebSocket.OPEN;
  binaryType = "arraybuffer";
  onmessage: ((ev: MessageEvent) => void) | null = null;
  onopen: (() => void) | null = null;
  onclose: (() => void) | null = null;
  sent: string[] = [];

  constructor(_url: string) {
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

  it("renders devices, loads Google Registration scenario variables, validates YAML and triggers run", async () => {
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
                capabilities: ["uinput_touch", "ui_hierarchy", "svg_stream"],
                root_provider: "KernelSU-Next+SUSFS",
                battery_level: 88,
                current_package: "com.android.settings",
              },
            },
          ]),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/scenarios")) {
        return new Response(
          JSON.stringify([
            {
              id: "google_account_registration",
              name: "Регистрация аккаунта Google (Android)",
              description: "Пошаговое создание аккаунта Google",
              variables: { first_name: "Alexey", desired_username: "alexey.dev" },
              step_count: 21,
            },
          ]),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/scenarios/google_account_registration")) {
        return new Response(
          JSON.stringify({
            id: "google_account_registration",
            name: "Регистрация аккаунта Google (Android)",
            description: "Пошаговое создание аккаунта Google",
            variables: { first_name: "Alexey", desired_username: "alexey.dev" },
            step_count: 21,
            raw_text: 'schema_version: "1.1"\nid: "google_account_registration"\nsteps:\n',
            steps: [],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/scenarios/validate")) {
        return new Response(
          JSON.stringify({
            valid: true,
            message: "Сценарий «Регистрация аккаунта Google (Android)» корректен (21 шагов).",
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/runs") && init?.method === "POST") {
        return new Response(
          JSON.stringify({
            run_id: "run-001",
            device_id: "sim-pixel7-01",
            scenario_id: "google_account_registration",
            scenario_name: "Регистрация аккаунта Google (Android)",
            status: "running",
            current_step_index: 1,
            total_steps: 21,
            current_step_id: "open_add_account",
            started_at_ms: 3000,
            finished_at_ms: null,
            error_message: null,
            variables: { first_name: "Dmitry", desired_username: "alexey.dev" },
            logs: [
              {
                timestamp_ms: 3010,
                level: "info",
                step_id: "open_add_account",
                message: "[1/21] Запуск приложения com.android.settings",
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

    const firstNameInput = await screen.findByDisplayValue("Alexey");
    fireEvent.change(firstNameInput, { target: { value: "Dmitry" } });
    expect((firstNameInput as HTMLInputElement).value).toBe("Dmitry");

    const validateBtn = screen.getByRole("button", { name: /Проверить сценарий/i });
    fireEvent.click(validateBtn);
    await waitFor(() => {
      expect(screen.getByText(/корректен \(21 шагов\)/i)).toBeInTheDocument();
    });

    const startBtn = screen.getByRole("button", { name: /Запустить сценарий/i });
    fireEvent.click(startBtn);
    await waitFor(() => {
      expect(screen.getByText(/Запуск приложения com\.android\.settings/i)).toBeInTheDocument();
    });
  });
});
