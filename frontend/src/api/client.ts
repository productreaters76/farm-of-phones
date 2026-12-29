import type {
  AiCoachRequest,
  AiGenerateScenarioRequest,
  AiGenerateScenarioResponse,
  ApkFileItem,
  BlockCompileRequest,
  ConfigOverrideRecord,
  DeviceEntityRecord,
  DeviceInspectResponse,
  DeviceSnapshot,
  EntityCredentialPublicDto,
  ExecutionModulesSnapshot,
  GatewayQuotaProbeResult,
  IncidentDecisionAction,
  LlmUsageTelemetrySnapshot,
  ProvideRunCredentialsPayload,
  RunState,
  ScenarioChatRequest,
  ScenarioChatSessionDetailDto,
  ScenarioChatSessionSummaryDto,
  ScenarioChatTurnResponse,
  ScenarioCoachAdvice,
  ScenarioDetail,
  ScenarioGraphDto,
  ScenarioIncidentDto,
  ScenarioPresetSpec,
  CompiledLinearScenarioResponseDto,
  ScenarioSummary,
  ServiceDocSummaryDto,
  ServiceMapSummaryDto,
  ServiceSpec,
  StoredActionPresetDto,
  UpdateModulesPayload,
  UpsertEntityCredentialPayload,
} from "../types/protocol";

export type SystemKeyName = "back" | "home" | "enter" | "backspace";

export interface DashboardAuthStatus {
  auth_required: boolean;
  authenticated: boolean;
  node_label: string;
  token?: string;
}

export class DashboardUnauthorizedError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "DashboardUnauthorizedError";
  }
}

const SESSION_STORAGE_KEY = "pf_dashboard_session_token";
let inMemorySessionToken: string | null = null;
const unauthorizedListeners = new Set<() => void>();

export function getDashboardSessionToken(): string {
  if (inMemorySessionToken) {
    return inMemorySessionToken;
  }
  try {
    if (typeof window !== "undefined" && window.sessionStorage) {
      return window.sessionStorage.getItem(SESSION_STORAGE_KEY) ?? "";
    }
  } catch {
    // ignore storage restrictions
  }
  return "";
}

export function setDashboardSessionToken(token: string | null): void {
  const cleaned = token?.trim() || null;
  inMemorySessionToken = cleaned;
  try {
    if (typeof window !== "undefined" && window.sessionStorage) {
      if (cleaned) {
        window.sessionStorage.setItem(SESSION_STORAGE_KEY, cleaned);
      } else {
        window.sessionStorage.removeItem(SESSION_STORAGE_KEY);
      }
    }
  } catch {
    // ignore storage restrictions
  }
}

export function onDashboardUnauthorized(listener: () => void): () => void {
  unauthorizedListeners.add(listener);
  return () => {
    unauthorizedListeners.delete(listener);
  };
}

function notifyDashboardUnauthorized(): void {
  for (const fn of unauthorizedListeners) {
    fn();
  }
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  const tok = getDashboardSessionToken();
  if (tok) {
    headers["Authorization"] = `Bearer ${tok}`;
  }
  if (init?.headers) {
    Object.assign(headers, init.headers as Record<string, string>);
  }
  const resp = await fetch(url, {
    credentials: "same-origin",
    ...init,
    headers,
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
    if (resp.status === 401) {
      if (!url.endsWith("/api/auth/login")) {
        setDashboardSessionToken(null);
        notifyDashboardUnauthorized();
      }
      throw new DashboardUnauthorizedError(detail);
    }
    throw new Error(detail);
  }
  return (await resp.json()) as T;
}

export const apiClient = {
  getAuthStatus: () => requestJson<DashboardAuthStatus>("/api/auth/status"),

  loginDashboard: async (password: string): Promise<DashboardAuthStatus> => {
    const res = await requestJson<DashboardAuthStatus>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ password }),
    });
    setDashboardSessionToken(res.token ?? null);
    return res;
  },

  logoutDashboard: async (): Promise<void> => {
    try {
      await requestJson<{ status: string }>("/api/auth/logout", {
        method: "POST",
      });
    } finally {
      setDashboardSessionToken(null);
    }
  },

  listDevices: () => requestJson<DeviceSnapshot[]>("/api/devices"),

  listServices: () => requestJson<ServiceSpec[]>("/api/services"),

  listBlockPresets: () => requestJson<ScenarioPresetSpec[]>("/api/blocks/presets"),

  listActionPresets: (domain?: string) =>
    requestJson<StoredActionPresetDto[]>(
      domain
        ? `/api/presets?domain=${encodeURIComponent(domain)}&verified_only=true`
        : "/api/presets?verified_only=true"
    ),

  listServiceMaps: () => requestJson<ServiceMapSummaryDto[]>("/api/service-maps"),

  listServiceDocs: () => requestJson<ServiceDocSummaryDto[]>("/api/service-docs"),

  exploreServiceInterface: (payload: {
    target: string;
    device_id?: string | null;
    task_hint_ru?: string;
  }) =>
    requestJson<Record<string, unknown>>("/api/service-docs/explore", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  compileLinearServiceScenario: (
    serviceKey: string,
    payload: { intent?: string; goal_ru?: string; save_to_catalog?: boolean } = {}
  ) =>
    requestJson<CompiledLinearScenarioResponseDto>(
      `/api/service-docs/${encodeURIComponent(serviceKey)}/compile-linear-scenario`,
      {
        method: "POST",
        body: JSON.stringify({
          intent: payload.intent ?? "login",
          goal_ru: payload.goal_ru ?? "",
          save_to_catalog: payload.save_to_catalog ?? true,
        }),
      }
    ),

  compileBlocks: (req: BlockCompileRequest) =>
    requestJson<ScenarioDetail>("/api/blocks/compile", {
      method: "POST",
      body: JSON.stringify(req),
    }),

  generateScenarioAi: (req: AiGenerateScenarioRequest) =>
    requestJson<AiGenerateScenarioResponse>("/api/blocks/generate-ai", {
      method: "POST",
      body: JSON.stringify(req),
    }),

  listScenarioChats: () =>
    requestJson<ScenarioChatSessionSummaryDto[]>("/api/ai/scenario-chat"),

  getScenarioChat: (sessionId: string) =>
    requestJson<ScenarioChatSessionDetailDto>(
      `/api/ai/scenario-chat/${encodeURIComponent(sessionId)}`
    ),

  deleteScenarioChat: (sessionId: string) =>
    requestJson<{ status: string; deleted: boolean }>(
      `/api/ai/scenario-chat/${encodeURIComponent(sessionId)}`,
      { method: "DELETE" }
    ),

  sendScenarioChat: (req: ScenarioChatRequest) =>
    requestJson<ScenarioChatTurnResponse>("/api/ai/scenario-chat", {
      method: "POST",
      body: JSON.stringify(req),
    }),

  coachScenario: (req: AiCoachRequest) =>
    requestJson<ScenarioCoachAdvice>("/api/ai/coach", {
      method: "POST",
      body: JSON.stringify(req),
    }),

  listEntities: () => requestJson<DeviceEntityRecord[]>("/api/entities"),

  listEntityCredentials: (deviceId?: string) =>
    requestJson<EntityCredentialPublicDto[]>(
      deviceId
        ? `/api/entities/credentials?device_id=${encodeURIComponent(deviceId)}`
        : "/api/entities/credentials"
    ),

  upsertEntityCredential: (payload: UpsertEntityCredentialPayload) =>
    requestJson<EntityCredentialPublicDto>("/api/entities/credentials", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  deleteEntityCredential: (deviceId: string, serviceDomain: string) =>
    requestJson<{ status: string; deleted: boolean }>(
      `/api/entities/credentials?device_id=${encodeURIComponent(
        deviceId
      )}&service_domain=${encodeURIComponent(serviceDomain)}`,
      { method: "DELETE" }
    ),

  getAiStatus: () => requestJson<ExecutionModulesSnapshot>("/api/ai/status"),

  getAiUsage: () => requestJson<LlmUsageTelemetrySnapshot>("/api/ai/usage"),

  probeAiQuota: () =>
    requestJson<GatewayQuotaProbeResult>("/api/ai/usage/probe", {
      method: "POST",
    }),

  resetAiUsage: () =>
    requestJson<LlmUsageTelemetrySnapshot>("/api/ai/usage/reset", {
      method: "POST",
    }),

  updateAiModules: (payload: UpdateModulesPayload) =>
    requestJson<ExecutionModulesSnapshot>("/api/ai/modules", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  listApps: () => requestJson<ApkFileItem[]>("/api/apps"),

  uploadApk: (filename: string, contentBase64: string) =>
    requestJson<ApkFileItem>("/api/apps/upload", {
      method: "POST",
      body: JSON.stringify({ filename, content_base64: contentBase64 }),
    }),

  installApkOnDevice: (deviceId: string, filename: string, grantPermissions = true) =>
    requestJson<{ status: string; device_id: string; filename: string; output: string }>(
      `/api/devices/${encodeURIComponent(deviceId)}/apps/install`,
      {
        method: "POST",
        body: JSON.stringify({ filename, grant_permissions: grantPermissions }),
      }
    ),

  connectAdb: (serial: string) =>
    requestJson<DeviceSnapshot>("/api/devices/adb/connect", {
      method: "POST",
      body: JSON.stringify({ serial }),
    }),

  inspectDevice: (deviceId: string) =>
    requestJson<DeviceInspectResponse>(
      `/api/devices/${encodeURIComponent(deviceId)}/inspect`
    ),

  openDeviceUrl: (deviceId: string, url: string) =>
    requestJson<{ status: string; device_id: string; url: string }>(
      `/api/devices/${encodeURIComponent(deviceId)}/open-url`,
      {
        method: "POST",
        body: JSON.stringify({ url }),
      }
    ),

  pressDeviceKey: (deviceId: string, key: SystemKeyName) =>
    requestJson<{ status: string; device_id: string; key: SystemKeyName }>(
      `/api/devices/${encodeURIComponent(deviceId)}/key`,
      {
        method: "POST",
        body: JSON.stringify({ key }),
      }
    ),

  typeOnDevice: (deviceId: string, text: string) =>
    requestJson<{ status: string; device_id: string; length: number }>(
      `/api/devices/${encodeURIComponent(deviceId)}/type`,
      {
        method: "POST",
        body: JSON.stringify({ text }),
      }
    ),

  resetDevice: (deviceId: string) =>
    requestJson<{ status: string }>(`/api/devices/${encodeURIComponent(deviceId)}/reset`, {
      method: "POST",
    }),

  listScenarios: () => requestJson<ScenarioSummary[]>("/api/scenarios"),

  getScenarioDetail: (scenarioId: string) =>
    requestJson<ScenarioDetail>(`/api/scenarios/${encodeURIComponent(scenarioId)}`),

  validateScenario: (rawText: string) =>
    requestJson<{
      valid: boolean;
      message: string;
      errors?: string[];
      graph?: ScenarioGraphDto;
    }>("/api/scenarios/validate", {
      method: "POST",
      body: JSON.stringify({ raw_text: rawText }),
    }),

  uploadScenario: (rawText: string) =>
    requestJson<ScenarioDetail>("/api/scenarios", {
      method: "POST",
      body: JSON.stringify({ raw_text: rawText }),
    }),

  listIncidents: () => requestJson<ScenarioIncidentDto[]>("/api/incidents"),

  listRuns: () => requestJson<RunState[]>("/api/runs"),

  getRun: (runId: string) =>
    requestJson<RunState>(`/api/runs/${encodeURIComponent(runId)}`),

  startRun: (params: {
    device_id: string;
    scenario_id?: string;
    raw_scenario_text?: string;
    variables: Record<string, string>;
    delay_scale: number;
    pause_on_error?: boolean;
    replace_paused?: boolean;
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

  resolveRun: (
    runId: string,
    decision: IncidentDecisionAction,
    note: string = "",
    operatorGuidance: string = ""
  ) =>
    requestJson<RunState>(`/api/runs/${encodeURIComponent(runId)}/resolve`, {
      method: "POST",
      body: JSON.stringify({
        decision,
        note,
        ...(operatorGuidance.trim()
          ? { operator_guidance: operatorGuidance.trim() }
          : {}),
      }),
    }),

  provideRunCredentials: (runId: string, payload: ProvideRunCredentialsPayload) =>
    requestJson<RunState>(`/api/runs/${encodeURIComponent(runId)}/credentials`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  persistRunOverride: (runId: string, overrideId: string) =>
    requestJson<{
      status: string;
      override: ConfigOverrideRecord;
      scenario?: ScenarioDetail | null;
    }>(
      `/api/runs/${encodeURIComponent(runId)}/overrides/${encodeURIComponent(
        overrideId
      )}/persist`,
      { method: "POST" }
    ),

  rollbackRunOverride: (runId: string, overrideId: string) =>
    requestJson<{
      status: string;
      override: ConfigOverrideRecord;
      scenario?: ScenarioDetail | null;
    }>(
      `/api/runs/${encodeURIComponent(runId)}/overrides/${encodeURIComponent(
        overrideId
      )}/rollback`,
      { method: "POST" }
    ),

  stopRun: (runId: string) =>
    requestJson<RunState>(`/api/runs/${encodeURIComponent(runId)}/stop`, {
      method: "POST",
    }),
};
