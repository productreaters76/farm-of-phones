import "@testing-library/jest-dom/vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "../src/App";
import { setDashboardSessionToken } from "../src/api/client";

class MockWebSocket {
  static OPEN = 1;
  static instances: MockWebSocket[] = [];
  url: string;
  readyState = MockWebSocket.OPEN;
  binaryType = "arraybuffer";
  onmessage: ((ev: MessageEvent) => void) | null = null;
  onopen: (() => void) | null = null;
  onclose: (() => void) | null = null;
  sent: string[] = [];

  constructor(url: string) {
    this.url = url;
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

describe("Office LAN Dashboard Password Login Gate (Track 08)", () => {
  beforeEach(() => {
    MockWebSocket.instances = [];
    setDashboardSessionToken(null);
    vi.stubGlobal("WebSocket", MockWebSocket);
  });

  it("blocks guests with password gate, rejects bad password, unlocks studio on valid login, and logs out", async () => {
    let authenticated = false;

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/auth/status")) {
        return new Response(
          JSON.stringify({
            auth_required: true,
            authenticated,
            node_label: "phonefarm-stand",
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/auth/login")) {
        const payload = JSON.parse(String(init?.body ?? "{}")) as { password?: string };
        if (payload.password !== "PF-Office-Secret") {
          return new Response(
            JSON.stringify({ detail: "Неверный пароль входа в Веб-дашборд" }),
            { status: 401 }
          );
        }
        authenticated = true;
        return new Response(
          JSON.stringify({
            auth_required: true,
            authenticated: true,
            node_label: "phonefarm-stand",
            token: "v1.1999999999.nonce.sig",
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/auth/logout")) {
        authenticated = false;
        return new Response(
          JSON.stringify({ status: "ok", auth_required: true, authenticated: false }),
          { status: 200 }
        );
      }
      if (!authenticated) {
        return new Response(
          JSON.stringify({ detail: "Требуется вход по паролю" }),
          { status: 401 }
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
              last_seen_ms: 2000,
              info: {
                model: "Pixel 10a",
                android_version: "17",
                screen: { width: 1080, height: 2424, density_dpi: 420 },
                capabilities: ["uinput_native"],
                root_provider: "KernelSU-Next+SUSFS",
                battery_level: 80,
                node_origin: "on_device_root_agent",
              },
            },
          ]),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/scenarios")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<App />);

    await waitFor(() => {
      expect(screen.getByTestId("dashboard-login-gate")).toBeInTheDocument();
    });
    expect(screen.getByText(/Вход в PhoneFarm Стенд/i)).toBeInTheDocument();
    expect(screen.getByText(/phonefarm-stand/i)).toBeInTheDocument();
    // Guest must NOT open /ws/dashboard
    expect(MockWebSocket.instances).toHaveLength(0);

    // Wrong password attempt
    fireEvent.change(screen.getByTestId("dashboard-password-input"), {
      target: { value: "wrong-pass" },
    });
    fireEvent.click(screen.getByTestId("dashboard-login-submit"));

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(
        "Неверный пароль входа в Веб-дашборд"
      );
    });
    expect(MockWebSocket.instances).toHaveLength(0);

    // Valid password attempt
    fireEvent.change(screen.getByTestId("dashboard-password-input"), {
      target: { value: "PF-Office-Secret" },
    });
    fireEvent.click(screen.getByTestId("dashboard-login-submit"));

    await waitFor(() => {
      expect(screen.queryByTestId("dashboard-login-gate")).not.toBeInTheDocument();
      expect(screen.getByTestId("rail-logout-btn")).toBeInTheDocument();
    });
    expect(MockWebSocket.instances.length).toBeGreaterThan(0);
    expect(MockWebSocket.instances[MockWebSocket.instances.length - 1]!.url).toContain(
      "token=v1.1999999999.nonce.sig"
    );

    // Logout locks the dashboard again
    fireEvent.click(screen.getByTestId("rail-logout-btn"));
    await waitFor(() => {
      expect(screen.getByTestId("dashboard-login-gate")).toBeInTheDocument();
    });
  });
});
