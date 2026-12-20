import type {
  DeviceInspectResponse,
  DeviceSnapshot,
  RunState,
  ScenarioDetail,
  ScenarioSummary,
} from "../types/protocol";

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`;
    try {
      const body = (await resp.json()) as { detail?: string };
      if (body.detail) {
        detail = body.detail;
      }
    } catch {
      // ignore json parse failure
    }
    throw new Error(detail);
  }
  return (await resp.json()) as T;
}

export const apiClient = {
  listDevices: () => requestJson<DeviceSnapshot[]>("/api/devices"),

  connectAdb: (serial: string) =>
    requestJson<DeviceSnapshot>("/api/devices/adb/connect", {
      method: "POST",
      body: JSON.stringify({ serial }),
    }),

  inspectDevice: (deviceId: string) =>
    requestJson<DeviceInspectResponse>(
      `/api/devices/${encodeURIComponent(deviceId)}/inspect`
    ),

  resetDevice: (deviceId: string) =>
    requestJson<{ status: string }>(`/api/devices/${encodeURIComponent(deviceId)}/reset`, {
      method: "POST",
    }),

  listScenarios: () => requestJson<ScenarioSummary[]>("/api/scenarios"),

  getScenarioDetail: (scenarioId: string) =>
    requestJson<ScenarioDetail>(`/api/scenarios/${encodeURIComponent(scenarioId)}`),

  validateScenario: (rawText: string) =>
    requestJson<{ valid: boolean; message: string; errors?: string[] }>(
      "/api/scenarios/validate",
      {
        method: "POST",
        body: JSON.stringify({ raw_text: rawText }),
      }
    ),

  uploadScenario: (rawText: string) =>
    requestJson<ScenarioDetail>("/api/scenarios", {
      method: "POST",
      body: JSON.stringify({ raw_text: rawText }),
    }),

  startRun: (params: {
    device_id: string;
    scenario_id?: string;
    raw_scenario_text?: string;
    variables: Record<string, string>;
    delay_scale: number;
  }) =>
    requestJson<RunState>("/api/runs", {
      method: "POST",
      body: JSON.stringify(params),
    }),

  pauseRun: (runId: string) =>
    requestJson<RunState>(`/api/runs/${encodeURIComponent(runId)}/pause`, {
      method: "POST",
    }),

  resumeRun: (runId: string) =>
    requestJson<RunState>(`/api/runs/${encodeURIComponent(runId)}/resume`, {
      method: "POST",
    }),

  stopRun: (runId: string) =>
    requestJson<RunState>(`/api/runs/${encodeURIComponent(runId)}/stop`, {
      method: "POST",
    }),
};
