import React, { useEffect, useRef, useState } from "react";
import {
  apiClient,
  DashboardUnauthorizedError,
  getDashboardSessionToken,
  onDashboardUnauthorized,
  type SystemKeyName,
} from "./api/client";
import { ApkManagerPanel } from "./components/ApkManagerPanel";
import { DeviceScreenCanvas } from "./components/DeviceScreenCanvas";
import { EntityVaultPanel } from "./components/EntityVaultPanel";
import { ExecutionLogPanel } from "./components/ExecutionLogPanel";
import { IncidentHistoryPanel } from "./components/IncidentHistoryPanel";
import { MakeLeftSidebar, type StudioDrawerId } from "./components/MakeLeftSidebar";
import type { ScenarioChatSubmitOptions } from "./components/ScenarioChatPopover";
import { ScenarioFlowCanvas } from "./components/ScenarioFlowCanvas";
import { SettingsModal, type SettingsTabId } from "./components/SettingsModal";
import {
  buildCanvasBlockFromActionPreset,
  buildCanvasBlockFromInspectedTarget,
  buildYamlStepFromInspectedTarget,
  decodePfvfFrame,
  type AiDecisionRecord,
  type ApkFileItem,
  type ChatRequestedMode,
  type ConfigOverrideRecord,
  type ControlTierKind,
  type CredentialPromptRequest,
  type DecodedPfvfFrame,
  type DeviceEntityRecord,
  type DeviceSnapshot,
  type EntityCredentialPublicDto,
  type ExecutionModulesSnapshot,
  type IncidentDecisionAction,
  type InspectedCanvasBlockMode,
  type InspectedTarget,
  type MotoricsOverlay,
  type PauseReasonKind,
  type PipelineBlock,
  type ProvideRunCredentialsPayload,
  type RunLogEntry,
  type RunState,
  type RunStatus,
  type ScenarioChatMessageDto,
  type ScenarioCoachAdvice,
  type ScenarioDetail,
  type ScenarioGraphDto,
  type ScenarioIncidentDto,
  type ScenarioPresetSpec,
  type ScenarioSummary,
  type ServiceDocSummaryDto,
  type ServiceMapSummaryDto,
  type ServiceSpec,
  type StepTransitionRecord,
  type StoredActionPresetDto,
  type TouchPoint,
  type UiBounds,
  type UiNodeDto,
  type UpdateModulesPayload,
  type UpsertEntityCredentialPayload,
} from "./types/protocol";
import { buildClientFallbackGraph } from "./utils/scenarioGraphLayout";

function boundsContains(b: UiBounds, x: number, y: number): boolean {
  return x >= b.left && x <= b.right && y >= b.top && y <= b.bottom;
}

function boundsArea(b: UiBounds): number {
  return Math.max(1, b.right - b.left) * Math.max(1, b.bottom - b.top);
}

function isFullScreenContainerWrapper(
  node: UiNodeDto,
  totalScreenArea: number
): boolean {
  const rid = (node.resource_id || "").toLowerCase();
  if (
    rid.endsWith(":id/compositor_view_holder") ||
    rid.endsWith(":id/content") ||
    rid.endsWith(":id/coordinator") ||
    rid.endsWith(":id/action_bar_root")
  ) {
    return true;
  }
  const areaRatio = boundsArea(node.bounds) / Math.max(1, totalScreenArea);
  if (areaRatio > 0.72 && !node.editable) {
    return true;
  }
  return false;
}

function isModulesSnapshot(val: unknown): val is ExecutionModulesSnapshot {
  return (
    typeof val === "object" &&
    val !== null &&
    "effective_mode_label_ru" in val &&
    typeof (val as ExecutionModulesSnapshot).effective_mode_label_ru === "string"
  );
}

function isLiveRunState(val: unknown): val is RunState {
  if (typeof val !== "object" || val === null || !("run_id" in val)) {
    return false;
  }
  const st = (val as RunState).status;
  return st === "running" || st === "paused" || st === "paused_operator";
}

export const App: React.FC = () => {
  const [authReady, setAuthReady] = useState<boolean>(false);
  const [authRequired, setAuthRequired] = useState<boolean>(false);
  const [authLocked, setAuthLocked] = useState<boolean>(false);
  const [authNodeLabel, setAuthNodeLabel] = useState<string>("phonefarm-stand");
  const [authEpoch, setAuthEpoch] = useState<number>(0);
  const [loginPassword, setLoginPassword] = useState<string>("");
  const [loginError, setLoginError] = useState<string | null>(null);
  const [loginSubmitting, setLoginSubmitting] = useState<boolean>(false);

  const [devices, setDevices] = useState<DeviceSnapshot[]>([]);
  const [selectedDeviceId, setSelectedDeviceId] = useState<string>("");
  const [entities, setEntities] = useState<DeviceEntityRecord[]>([]);
  const [entityCredentials, setEntityCredentials] = useState<
    EntityCredentialPublicDto[]
  >([]);
  const [apps, setApps] = useState<ApkFileItem[]>([]);
  const [services, setServices] = useState<ServiceSpec[]>([]);
  const [presets, setPresets] = useState<ScenarioPresetSpec[]>([]);
  const [actionPresets, setActionPresets] = useState<StoredActionPresetDto[]>([]);
  const [serviceMaps, setServiceMaps] = useState<ServiceMapSummaryDto[]>([]);
  const [serviceDocs, setServiceDocs] = useState<ServiceDocSummaryDto[]>([]);
  const [scenarios, setScenarios] = useState<ScenarioSummary[]>([]);
  const [selectedScenarioId, setSelectedScenarioId] = useState<string>("");
  const [rawScenarioText, setRawScenarioText] = useState<string>("");
  const [blocks, setBlocks] = useState<PipelineBlock[]>([]);
  const [scenarioGraph, setScenarioGraph] = useState<ScenarioGraphDto>(() =>
    buildClientFallbackGraph([])
  );
  const [variables, setVariables] = useState<Record<string, string>>({});
  const [validationNotice, setValidationNotice] = useState<{
    valid: boolean;
    message: string;
  } | null>(null);

  const [aiModules, setAiModules] = useState<ExecutionModulesSnapshot | null>(null);
  const [activeRun, setActiveRun] = useState<RunState | null>(null);
  const [incidents, setIncidents] = useState<ScenarioIncidentDto[]>([]);
  const [delayScale, setDelayScale] = useState<number>(0.35);
  const [pauseOnError, setPauseOnError] = useState<boolean>(true);
  const [latestFrame, setLatestFrame] = useState<DecodedPfvfFrame | null>(null);
  const [overlay, setOverlay] = useState<MotoricsOverlay | null>(null);
  const [showOverlay, setShowOverlay] = useState<boolean>(true);
  const [inspectorMode, setInspectorMode] = useState<boolean>(false);
  const [inspecting, setInspecting] = useState<boolean>(false);
  const [inspectedTarget, setInspectedTarget] = useState<InspectedTarget | null>(null);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  const [activeDrawer, setActiveDrawer] = useState<StudioDrawerId>(null);
  const [settingsOpen, setSettingsOpen] = useState<boolean>(false);
  const [settingsTab, setSettingsTab] = useState<SettingsTabId>("execution");
  const [addModuleOpen, setAddModuleOpen] = useState<boolean>(false);
  const [aiGeneratorOpen, setAiGeneratorOpen] = useState<boolean>(false);
  const [aiGenerating, setAiGenerating] = useState<boolean>(false);
  const [aiSummaryNotice, setAiSummaryNotice] = useState<string | null>(null);
  const [chatSessionId, setChatSessionId] = useState<string | null>(null);
  const [chatMessages, setChatMessages] = useState<ScenarioChatMessageDto[]>([]);
  const [chatMode, setChatMode] = useState<ChatRequestedMode>("auto");

  const [coachOpen, setCoachOpen] = useState<boolean>(false);
  const [coachLoading, setCoachLoading] = useState<boolean>(false);
  const [coachAdvice, setCoachAdvice] = useState<ScenarioCoachAdvice | null>(null);

  const wsRef = useRef<WebSocket | null>(null);
  const startingRunRef = useRef<boolean>(false);
  const compileSeqRef = useRef<number>(0);

  useEffect(() => {
    return onDashboardUnauthorized(() => {
      setAuthRequired(true);
      setAuthLocked(true);
      setAuthReady(true);
    });
  }, []);

  const applyScenarioDetail = (detail: ScenarioDetail) => {
    setRawScenarioText(detail.raw_text);
    setVariables(detail.variables ?? {});
    setBlocks(Array.isArray(detail.blocks) ? detail.blocks : []);
    setScenarioGraph(
      detail.graph ?? buildClientFallbackGraph(detail.steps ?? [])
    );
    setValidationNotice(null);
  };

  const upsertCatalogScenarioSummary = (detail: ScenarioDetail) => {
    if (!detail.id) return;
    setScenarios((prev) => {
      const summary: ScenarioSummary = {
        id: detail.id,
        name: detail.name,
        description: detail.description ?? "",
        variables: detail.variables ?? {},
        step_count: detail.step_count,
        block_count: detail.block_count,
      };
      const exists = prev.some((s) => s.id === detail.id);
      return exists
        ? prev.map((s) => (s.id === detail.id ? summary : s))
        : [summary, ...prev];
    });
    setSelectedScenarioId(detail.id);
  };

  const refreshEntitiesAndVault = async () => {
    try {
      const [entList, credList] = await Promise.all([
        typeof apiClient.listEntities === "function"
          ? apiClient.listEntities().catch(() => [] as DeviceEntityRecord[])
          : Promise.resolve([] as DeviceEntityRecord[]),
        typeof apiClient.listEntityCredentials === "function"
          ? apiClient
              .listEntityCredentials()
              .catch(() => [] as EntityCredentialPublicDto[])
          : Promise.resolve([] as EntityCredentialPublicDto[]),
      ]);
      if (Array.isArray(entList)) setEntities(entList);
      if (Array.isArray(credList)) setEntityCredentials(credList);
    } catch {
      // non-fatal
    }
  };

  const refreshPresetsAndMaps = async () => {
    try {
      const [apList, smList, sdList] = await Promise.all([
        typeof apiClient.listActionPresets === "function"
          ? apiClient
              .listActionPresets()
              .catch(() => [] as StoredActionPresetDto[])
          : Promise.resolve([] as StoredActionPresetDto[]),
        typeof apiClient.listServiceMaps === "function"
          ? apiClient.listServiceMaps().catch(() => [] as ServiceMapSummaryDto[])
          : Promise.resolve([] as ServiceMapSummaryDto[]),
        typeof apiClient.listServiceDocs === "function"
          ? apiClient.listServiceDocs().catch(() => [] as ServiceDocSummaryDto[])
          : Promise.resolve([] as ServiceDocSummaryDto[]),
      ]);
      if (Array.isArray(apList)) setActionPresets(apList);
      if (Array.isArray(smList)) setServiceMaps(smList);
      if (Array.isArray(sdList)) setServiceDocs(sdList);
    } catch {
      // non-fatal
    }
  };

  const refreshApps = async () => {
    try {
      if (typeof apiClient.listApps === "function") {
        const list = await apiClient.listApps();
        if (Array.isArray(list)) {
          setApps(list);
        }
      }
    } catch {
      // non-fatal
    }
  };

  const refreshIncidents = async () => {
    try {
      const list = await apiClient.listIncidents();
      setIncidents(list);
    } catch {
      // non-fatal
    }
  };

  const refreshAiModules = async () => {
    try {
      const snap = await apiClient.getAiStatus();
      if (isModulesSnapshot(snap)) {
        setAiModules(snap);
      }
    } catch {
      // non-fatal
    }
  };

  const loadScenarioDetail = async (scenarioId: string) => {
    try {
      const detail = await apiClient.getScenarioDetail(scenarioId);
      applyScenarioDetail(detail);
    } catch (err) {
      if (!(err instanceof DashboardUnauthorizedError)) {
        setErrorBanner(err instanceof Error ? err.message : String(err));
      }
    }
  };

  useEffect(() => {
    let cancelled = false;
    const bootstrap = async () => {
      try {
        if (typeof apiClient.getAuthStatus === "function") {
          try {
            const st = await apiClient.getAuthStatus();
            if (cancelled) return;
            if (st && typeof st.auth_required === "boolean") {
              setAuthRequired(st.auth_required);
              if (st.node_label) {
                setAuthNodeLabel(st.node_label);
              }
              if (st.auth_required && !st.authenticated) {
                setAuthLocked(true);
                setAuthReady(true);
                return;
              }
              setAuthLocked(false);
            }
          } catch (authErr) {
            if (authErr instanceof DashboardUnauthorizedError) {
              if (!cancelled) {
                setAuthRequired(true);
                setAuthLocked(true);
                setAuthReady(true);
              }
              return;
            }
          }
        }
        if (!cancelled) {
          setAuthReady(true);
        }

        const appsPromise =
          typeof apiClient.listApps === "function"
            ? apiClient.listApps().catch(() => [] as ApkFileItem[])
            : Promise.resolve([] as ApkFileItem[]);
        const servicesPromise =
          typeof apiClient.listServices === "function"
            ? apiClient.listServices().catch(() => [] as ServiceSpec[])
            : Promise.resolve([] as ServiceSpec[]);
        const presetsPromise =
          typeof apiClient.listBlockPresets === "function"
            ? apiClient.listBlockPresets().catch(() => [] as ScenarioPresetSpec[])
            : Promise.resolve([] as ScenarioPresetSpec[]);
        const runsPromise =
          typeof apiClient.listRuns === "function"
            ? apiClient.listRuns().catch(() => [] as RunState[])
            : Promise.resolve([] as RunState[]);

        const [devs, scens, incs, aiSnap, apkList, svcList, presetList, runsList] =
          await Promise.all([
            apiClient.listDevices(),
            apiClient.listScenarios(),
            apiClient.listIncidents().catch(() => [] as ScenarioIncidentDto[]),
            apiClient.getAiStatus().catch(() => null),
            appsPromise,
            servicesPromise,
            presetsPromise,
            runsPromise,
          ]);
        if (cancelled) return;
        setAuthLocked(false);
        setDevices(devs);
        const initialDevId = devs.length > 0 ? devs[0]!.device_id : "";
        if (initialDevId) {
          setSelectedDeviceId(initialDevId);
        }
        setIncidents(incs);
        if (Array.isArray(apkList)) setApps(apkList);
        if (Array.isArray(svcList)) setServices(svcList);
        if (Array.isArray(presetList)) setPresets(presetList);
        if (isModulesSnapshot(aiSnap)) setAiModules(aiSnap);
        void refreshEntitiesAndVault();
        void refreshPresetsAndMaps();

        if (Array.isArray(runsList) && runsList.length > 0) {
          const liveRuns = runsList.filter(isLiveRunState);
          const restoredRun =
            liveRuns.find(
              (r) => !initialDevId || r.device_id === initialDevId
            ) ?? liveRuns[0];
          if (restoredRun) {
            setActiveRun(restoredRun);
          }
        }

        setScenarios(scens);
        if (scens.length > 0) {
          const preferred =
            scens.find((s) => s.id === "blueprint_account_auth") ??
            scens.find((s) => s.id === "physical_pixel_apk_and_russian_notes") ??
            scens[0]!;
          setSelectedScenarioId(preferred.id);
          await loadScenarioDetail(preferred.id);
        }
      } catch (err) {
        if (!cancelled) {
          if (err instanceof DashboardUnauthorizedError) {
            setAuthRequired(true);
            setAuthLocked(true);
            setAuthReady(true);
            return;
          }
          setErrorBanner(err instanceof Error ? err.message : String(err));
        }
      }
    };
    void bootstrap();
    return () => {
      cancelled = true;
    };
  }, [authEpoch]);

  useEffect(() => {
    if (!authReady || authLocked) {
      return;
    }
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const host = window.location.host || "127.0.0.1:8000";
    const params = new URLSearchParams();
    if (selectedDeviceId) {
      params.set("device_id", selectedDeviceId);
    }
    const sessionTok = getDashboardSessionToken();
    if (sessionTok) {
      params.set("token", sessionTok);
    }
    const qs = params.toString();
    const query = qs ? `?${qs}` : "";
    const ws = new WebSocket(`${proto}//${host}/ws/dashboard${query}`);
    ws.binaryType = "arraybuffer";
    wsRef.current = ws;

    const ensureOrMatchRun = (
      prev: RunState | null,
      runId: string,
      deviceId: string
    ): RunState | null => {
      if (prev && prev.run_id === runId) return prev;
      if (
        runId &&
        (startingRunRef.current || Boolean(deviceId)) &&
        (!deviceId || deviceId === selectedDeviceId)
      ) {
        return {
          run_id: runId,
          device_id: deviceId || selectedDeviceId,
          scenario_id: selectedScenarioId || "live",
          scenario_name: "Выполнение сценария",
          status: "running",
          active_tier: "tier1_algorithm",
          current_step_index: 0,
          total_steps: Math.max(1, scenarioGraph.nodes.length - 1),
          current_step_id: null,
          started_at_ms: Date.now(),
          finished_at_ms: null,
          error_message: null,
          variables: {},
          logs: [],
          transitions: [],
          ai_decisions: [],
          config_overrides: [],
          verification_report: null,
        };
      }
      return null;
    };

    ws.onmessage = (ev: MessageEvent) => {
      if (ev.data instanceof ArrayBuffer) {
        try {
          setLatestFrame(decodePfvfFrame(ev.data));
        } catch {
          // ignore malformed frame
        }
        return;
      }
      if (typeof ev.data === "string") {
        try {
          const msg = JSON.parse(ev.data) as Record<string, unknown>;
          const evtType = msg.event;
          if (evtType === "device.connected") {
            const dev = msg.device as DeviceSnapshot;
            setDevices((prev) => {
              const filtered = prev.filter((d) => d.device_id !== dev.device_id);
              return [...filtered, dev];
            });
            setSelectedDeviceId((cur) => cur || dev.device_id);
            void refreshEntitiesAndVault();
          } else if (evtType === "device.disconnected") {
            const goneId = String(msg.device_id ?? "");
            setDevices((prev) => prev.filter((d) => d.device_id !== goneId));
          } else if (evtType === "ai.modules.updated") {
            if (isModulesSnapshot(msg.modules)) {
              setAiModules(msg.modules);
            }
          } else if (evtType === "run.step.motorics") {
            setOverlay({
              gesture_kind:
                (msg.gesture_kind as "tap" | "swipe" | "long_press") ?? "tap",
              fitts_delay_ms: Number(msg.fitts_delay_ms ?? 0),
              target_bounds: (msg.target_bounds as UiBounds | null) ?? null,
              points: (msg.points as TouchPoint[]) ?? [],
              created_at_ms: Date.now(),
            });
          } else if (evtType === "run.config.override") {
            const ov = msg.override as ConfigOverrideRecord | undefined;
            const runId = String(msg.run_id ?? "");
            const devId = String(msg.device_id ?? "");
            if (ov) {
              setActiveRun((prev) => {
                const base = ensureOrMatchRun(prev, runId, devId);
                if (!base) return prev;
                const others = (base.config_overrides ?? []).filter(
                  (x) => x.override_id !== ov.override_id
                );
                return {
                  ...base,
                  config_overrides: [...others, ov],
                };
              });
            }
          } else if (evtType === "run.step.transition") {
            const tr = msg.transition as StepTransitionRecord | undefined;
            const runId = String(msg.run_id ?? "");
            const devId = String(msg.device_id ?? "");
            if (tr) {
              setActiveRun((prev) => {
                const base = ensureOrMatchRun(prev, runId, devId);
                if (!base) return prev;
                return {
                  ...base,
                  transitions: [...(base.transitions ?? []), tr],
                };
              });
            }
          } else if (evtType === "run.ai.decision") {
            const dec = msg.decision as AiDecisionRecord | undefined;
            const runId = String(msg.run_id ?? "");
            const devId = String(msg.device_id ?? "");
            if (dec) {
              setActiveRun((prev) => {
                const base = ensureOrMatchRun(prev, runId, devId);
                if (!base) return prev;
                return {
                  ...base,
                  ai_decisions: [...(base.ai_decisions ?? []), dec],
                };
              });
              void refreshAiModules();
            }
          } else if (evtType === "run.incident") {
            const inc = msg.incident as ScenarioIncidentDto | undefined;
            if (inc) {
              setIncidents((prev) => [
                inc,
                ...prev.filter((item) => item.incident_id !== inc.incident_id),
              ]);
            }
          } else if (evtType === "run.log") {
            const entry = msg.entry as RunLogEntry;
            const runId = String(msg.run_id ?? "");
            const devId = String(msg.device_id ?? "");
            setActiveRun((prev) => {
              const base = ensureOrMatchRun(prev, runId, devId);
              if (!base) return prev;
              return { ...base, logs: [...base.logs, entry] };
            });
          } else if (evtType === "run.status") {
            const runId = String(msg.run_id ?? "");
            const devId = String(msg.device_id ?? "");
            const nextStatus = msg.status as RunStatus;
            setActiveRun((prev) => {
              const base = ensureOrMatchRun(prev, runId, devId);
              if (!base) return prev;
              return {
                ...base,
                status: nextStatus,
                active_tier:
                  (msg.active_tier as ControlTierKind | undefined) ??
                  base.active_tier,
                pause_reason:
                  msg.pause_reason !== undefined
                    ? (msg.pause_reason as PauseReasonKind | null)
                    : base.pause_reason,
                security_hint_ru:
                  msg.security_hint_ru !== undefined
                    ? (msg.security_hint_ru as string | null)
                    : base.security_hint_ru,
                credential_request:
                  msg.credential_request !== undefined
                    ? (msg.credential_request as CredentialPromptRequest | null)
                    : base.credential_request,
                current_step_index: Number(
                  msg.current_step_index ?? base.current_step_index
                ),
                total_steps: Number(msg.total_steps ?? base.total_steps),
                current_step_id:
                  (msg.current_step_id as string | null) ?? base.current_step_id,
                error_message:
                  (msg.error_message as string | null) ?? base.error_message,
                operator_message:
                  msg.operator_message !== undefined
                    ? (msg.operator_message as string | null)
                    : base.operator_message,
                active_incident_id:
                  msg.active_incident_id !== undefined
                    ? (msg.active_incident_id as string | null)
                    : base.active_incident_id,
              };
            });
            if (
              runId &&
              (nextStatus === "completed" || nextStatus === "failed") &&
              typeof apiClient.getRun === "function"
            ) {
              void apiClient
                .getRun(runId)
                .then((full) => {
                  if (full && full.run_id === runId) {
                    setActiveRun(full);
                  }
                })
                .catch(() => {});
              if (nextStatus === "completed") {
                void refreshPresetsAndMaps();
              }
            }
            void refreshIncidents();
            void refreshAiModules();
          } else if (evtType === "run.step.started") {
            const runId = String(msg.run_id ?? "");
            const devId = String(msg.device_id ?? "");
            const rawStepIdx = Number(msg.step_index ?? 1);
            setActiveRun((prev) => {
              const base = ensureOrMatchRun(prev, runId, devId);
              if (!base) return prev;
              return {
                ...base,
                current_step_index: Math.max(0, rawStepIdx - 1),
                total_steps: Number(msg.total_steps ?? base.total_steps),
                current_step_id: String(msg.step_id ?? ""),
              };
            });
          }
        } catch {
          // ignore non-JSON
        }
      }
    };

    return () => {
      ws.close();
    };
  }, [selectedDeviceId, authReady, authLocked, authEpoch]);

  const handleDashboardLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!loginPassword.trim()) return;
    setLoginSubmitting(true);
    setLoginError(null);
    try {
      const res = await apiClient.loginDashboard(loginPassword);
      setAuthRequired(res.auth_required);
      if (res.node_label) {
        setAuthNodeLabel(res.node_label);
      }
      setLoginPassword("");
      setErrorBanner(null);
      setAuthLocked(false);
      setAuthReady(true);
      setAuthEpoch((v) => v + 1);
    } catch (err) {
      setLoginError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoginSubmitting(false);
    }
  };

  const handleDashboardLogout = async () => {
    wsRef.current?.close();
    wsRef.current = null;
    await apiClient.logoutDashboard();
    setDevices([]);
    setSelectedDeviceId("");
    setLatestFrame(null);
    setActiveRun(null);
    setLoginPassword("");
    setLoginError(null);
    setAuthLocked(true);
  };

  const selectedDevice =
    devices.find((d) => d.device_id === selectedDeviceId) ?? null;

  const handleSelectDevice = async (nextDeviceId: string) => {
    setSelectedDeviceId(nextDeviceId);
    setInspectedTarget(null);
    try {
      if (typeof apiClient.listRuns === "function") {
        const runsList = await apiClient.listRuns();
        if (Array.isArray(runsList)) {
          const match = runsList.find(
            (r) => isLiveRunState(r) && r.device_id === nextDeviceId
          );
          setActiveRun(match ?? null);
        }
      }
    } catch {
      // non-fatal
    }
  };

  const handleSelectScenario = (id: string) => {
    setSelectedScenarioId(id);
    setAiSummaryNotice(null);
    setCoachAdvice(null);
    void loadScenarioDetail(id);
  };

  const handleChangeBlocks = async (nextBlocks: PipelineBlock[]) => {
    setBlocks(nextBlocks);
    if (nextBlocks.length === 0) return;
    setErrorBanner(null);
    const seq = ++compileSeqRef.current;
    const activeSummary = scenarios.find((s) => s.id === selectedScenarioId);
    try {
      const compiled = await apiClient.compileBlocks({
        id: selectedScenarioId || "make_custom_flow",
        name:
          activeSummary?.name || `Make Сборка (${nextBlocks.length} модул.)`,
        description: activeSummary?.description ?? "",
        blocks: nextBlocks,
      });
      if (seq !== compileSeqRef.current) return;
      setRawScenarioText(compiled.raw_text);
      setVariables(compiled.variables ?? {});
      if (compiled.graph) {
        setScenarioGraph(compiled.graph);
      }
    } catch (err) {
      if (seq === compileSeqRef.current) {
        setErrorBanner(err instanceof Error ? err.message : String(err));
      }
    }
  };

  const handleApplyActionPreset = (presetDto: StoredActionPresetDto) => {
    const newBlock = buildCanvasBlockFromActionPreset(
      presetDto,
      blocks.length + 1
    );
    void handleChangeBlocks([...blocks, newBlock]);
  };

  const handleNewChatSession = () => {
    setChatSessionId(null);
    setChatMessages([]);
    setChatMode("auto");
  };

  const handleSubmitScenarioChat = async (opts: ScenarioChatSubmitOptions) => {
    setAiGenerating(true);
    setErrorBanner(null);
    if (opts.autoStartRun) {
      startingRunRef.current = true;
    }
    try {
      const chatRes = await apiClient.sendScenarioChat({
        prompt: opts.prompt,
        session_id: chatSessionId,
        mode: opts.mode,
        preset_id: opts.presetId ?? null,
        current_blocks: blocks,
        device_id: selectedDeviceId || null,
        save_to_catalog: true,
        auto_start_run: Boolean(opts.autoStartRun),
        delay_scale: delayScale,
      });

      if (
        chatRes &&
        typeof chatRes === "object" &&
        "detail" in chatRes &&
        chatRes.detail
      ) {
        setChatSessionId(chatRes.session_id);
        setChatMessages(
          Array.isArray(chatRes.messages) ? chatRes.messages : []
        );
        upsertCatalogScenarioSummary(chatRes.detail);
        applyScenarioDetail(chatRes.detail);
        setAiSummaryNotice(chatRes.reply_ru);
        void refreshPresetsAndMaps();
        if (opts.mode === "recreate") {
          setChatMode("auto");
        }
        if (chatRes.started_run) {
          setActiveRun(chatRes.started_run);
        }
        return;
      }

      // Legacy fallback when unit tests mock only /api/blocks/generate-ai
      const legacyRes = await apiClient.generateScenarioAi({
        prompt: opts.prompt,
        preset_id: opts.presetId ?? null,
      });
      upsertCatalogScenarioSummary(legacyRes.detail);
      applyScenarioDetail(legacyRes.detail);
      setAiSummaryNotice(legacyRes.summary_ru);
      const nowMs = Date.now();
      setChatMessages((prev) => [
        ...prev,
        {
          message_id: `local_u_${nowMs}`,
          role: "user",
          mode: "create",
          content_ru: opts.prompt || "Пресет сценария",
          changes_ru: [],
          blocks: [],
          scenario_name: "",
          used_ai: false,
          ai_model: "",
          latency_ms: null,
          created_at_ms: nowMs,
        },
        {
          message_id: `local_a_${nowMs + 1}`,
          role: "assistant",
          mode: "create",
          content_ru: legacyRes.summary_ru,
          changes_ru: [],
          blocks: Array.isArray(legacyRes.detail.blocks)
            ? legacyRes.detail.blocks
            : [],
          scenario_name: legacyRes.detail.name,
          used_ai: legacyRes.used_ai,
          ai_model: legacyRes.ai_model,
          latency_ms: legacyRes.latency_ms,
          created_at_ms: nowMs + 1,
        },
      ]);
      if (opts.autoStartRun && selectedDeviceId) {
        const started = await apiClient.startRun({
          device_id: selectedDeviceId,
          scenario_id: legacyRes.detail.id,
          raw_scenario_text: legacyRes.detail.raw_text,
          variables: legacyRes.detail.variables ?? {},
          delay_scale: delayScale,
          pause_on_error: pauseOnError,
          replace_paused: true,
        });
        setActiveRun(started);
      }
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : String(err));
    } finally {
      startingRunRef.current = false;
      setAiGenerating(false);
    }
  };

  const handleGenerateWithAi = async (
    prompt: string,
    presetId?: string | null
  ) => {
    await handleSubmitScenarioChat({
      prompt,
      mode: chatMode,
      presetId: presetId ?? null,
      autoStartRun: false,
    });
  };

  const handleRequestAiCoach = async () => {
    setCoachOpen(true);
    setCoachLoading(true);
    setErrorBanner(null);
    try {
      const advice = await apiClient.coachScenario({
        scenario_id: selectedScenarioId || null,
        raw_scenario_text: rawScenarioText.trim() ? rawScenarioText : null,
        run_id: activeRun?.run_id ?? null,
        device_id: selectedDeviceId || null,
      });
      setCoachAdvice(advice);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : String(err));
    } finally {
      setCoachLoading(false);
    }
  };

  const handleChangeLegacyVariable = (key: string, value: string) => {
    setVariables((prev) => ({ ...prev, [key]: value }));
  };

  const handleSaveEntityCredential = async (
    payload: UpsertEntityCredentialPayload
  ) => {
    setErrorBanner(null);
    try {
      await apiClient.upsertEntityCredential(payload);
      await refreshEntitiesAndVault();
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : String(err));
    }
  };

  const handleDeleteEntityCredential = async (
    deviceId: string,
    serviceDomain: string
  ) => {
    setErrorBanner(null);
    try {
      await apiClient.deleteEntityCredential(deviceId, serviceDomain);
      await refreshEntitiesAndVault();
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : String(err));
    }
  };

  const handleProvideRunCredentials = async (
    payload: ProvideRunCredentialsPayload
  ) => {
    if (!activeRun) return;
    setErrorBanner(null);
    try {
      const updated = await apiClient.provideRunCredentials(
        activeRun.run_id,
        payload
      );
      setActiveRun(updated);
      await refreshEntitiesAndVault();
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : String(err));
    }
  };

  const handlePersistOverride = async (runId: string, overrideId: string) => {
    setErrorBanner(null);
    try {
      const res = await apiClient.persistRunOverride(runId, overrideId);
      setActiveRun((prev) => {
        if (!prev || prev.run_id !== runId) return prev;
        return {
          ...prev,
          config_overrides: (prev.config_overrides ?? []).map((item) =>
            item.override_id === overrideId ? res.override : item
          ),
        };
      });
      if (res.scenario) {
        applyScenarioDetail(res.scenario);
      }
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : String(err));
    }
  };

  const handleRollbackOverride = async (runId: string, overrideId: string) => {
    setErrorBanner(null);
    try {
      const res = await apiClient.rollbackRunOverride(runId, overrideId);
      setActiveRun((prev) => {
        if (!prev || prev.run_id !== runId) return prev;
        return {
          ...prev,
          config_overrides: (prev.config_overrides ?? []).map((item) =>
            item.override_id === overrideId ? res.override : item
          ),
        };
      });
      if (res.scenario) {
        applyScenarioDetail(res.scenario);
      }
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : String(err));
    }
  };

  const handleUploadApk = async (filename: string, contentBase64: string) => {
    setErrorBanner(null);
    try {
      await apiClient.uploadApk(filename, contentBase64);
      await refreshApps();
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : String(err));
      throw err;
    }
  };

  const handleInstallApk = async (filename: string) => {
    if (!selectedDeviceId) return;
    setErrorBanner(null);
    try {
      await apiClient.installApkOnDevice(selectedDeviceId, filename, true);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : String(err));
      throw err;
    }
  };

  const handleUpdateAiModules = async (payload: UpdateModulesPayload) => {
    setErrorBanner(null);
    try {
      const updated = await apiClient.updateAiModules(payload);
      if (isModulesSnapshot(updated)) {
        setAiModules(updated);
      }
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : String(err));
    }
  };

  const handleEnsureGraphFsm = () => {
    if (aiModules && !aiModules.graph_fsm_enabled) {
      void handleUpdateAiModules({ graph_fsm_enabled: true });
    }
  };

  const handleValidateYaml = async () => {
    try {
      const res = await apiClient.validateScenario(rawScenarioText);
      setValidationNotice({ valid: res.valid, message: res.message });
      if (res.valid && res.graph) {
        setScenarioGraph(res.graph);
      }
    } catch (err) {
      setValidationNotice({
        valid: false,
        message: err instanceof Error ? err.message : String(err),
      });
    }
  };

  const handleStartRun = async () => {
    if (!selectedDeviceId) return;
    setErrorBanner(null);
    startingRunRef.current = true;
    try {
      const run = await apiClient.startRun({
        device_id: selectedDeviceId,
        scenario_id: selectedScenarioId || undefined,
        raw_scenario_text: rawScenarioText.trim() ? rawScenarioText : undefined,
        variables,
        delay_scale: delayScale,
        pause_on_error: pauseOnError,
        replace_paused: true,
      });
      setActiveRun((prev) => {
        if (prev && prev.run_id === run.run_id) {
          return {
            ...run,
            status: prev.status !== "running" ? prev.status : run.status,
            active_tier: prev.active_tier ?? run.active_tier,
            pause_reason: prev.pause_reason ?? run.pause_reason,
            security_hint_ru: prev.security_hint_ru ?? run.security_hint_ru,
            credential_request: prev.credential_request ?? run.credential_request,
            current_step_id: prev.current_step_id ?? run.current_step_id,
            current_step_index: Math.max(
              prev.current_step_index,
              run.current_step_index
            ),
            error_message: prev.error_message ?? run.error_message,
            operator_message: prev.operator_message ?? run.operator_message,
            active_incident_id: prev.active_incident_id ?? run.active_incident_id,
            logs: prev.logs.length > run.logs.length ? prev.logs : run.logs,
            transitions:
              (prev.transitions?.length ?? 0) > (run.transitions?.length ?? 0)
                ? prev.transitions
                : run.transitions,
            ai_decisions:
              (prev.ai_decisions?.length ?? 0) > (run.ai_decisions?.length ?? 0)
                ? prev.ai_decisions
                : run.ai_decisions,
            config_overrides:
              (prev.config_overrides?.length ?? 0) >
              (run.config_overrides?.length ?? 0)
                ? prev.config_overrides
                : run.config_overrides,
            verification_report:
              prev.verification_report ?? run.verification_report,
          };
        }
        return run;
      });
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : String(err));
    } finally {
      startingRunRef.current = false;
    }
  };

  const handlePause = async () => {
    if (!activeRun) return;
    const updated = await apiClient.pauseRun(activeRun.run_id);
    setActiveRun(updated);
  };

  const handleResolveRun = async (
    decision: IncidentDecisionAction,
    note: string,
    operatorGuidance: string = ""
  ) => {
    if (!activeRun) return;
    setErrorBanner(null);
    try {
      const updated = await apiClient.resolveRun(
        activeRun.run_id,
        decision,
        note,
        operatorGuidance
      );
      setActiveRun(updated);
      await refreshIncidents();
      if (operatorGuidance.trim()) {
        void refreshPresetsAndMaps();
      }
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : String(err));
    }
  };

  const handleCompileLinearScenario = async (serviceKey: string) => {
    setErrorBanner(null);
    try {
      const res = await apiClient.compileLinearServiceScenario(serviceKey, {
        intent: "login",
        save_to_catalog: true,
      });
      if (res.detail) {
        applyScenarioDetail(res.detail);
        upsertCatalogScenarioSummary(res.detail);
      }
      setAiSummaryNotice(res.summary_ru);
      setAiGeneratorOpen(false);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : String(err));
    }
  };

  const handleStop = async () => {
    if (!activeRun) return;
    const updated = await apiClient.stopRun(activeRun.run_id);
    setActiveRun(updated);
    await refreshIncidents();
  };

  const handleResetDevice = async () => {
    if (!selectedDeviceId) return;
    await apiClient.resetDevice(selectedDeviceId);
    setOverlay(null);
    setInspectedTarget(null);
  };

  const handlePressSystemKey = async (key: SystemKeyName) => {
    if (!selectedDeviceId) return;
    setErrorBanner(null);
    try {
      await apiClient.pressDeviceKey(selectedDeviceId, key);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : String(err));
    }
  };

  const handleManualTypeText = async (text: string) => {
    if (!selectedDeviceId || !text) return;
    setErrorBanner(null);
    try {
      await apiClient.typeOnDevice(selectedDeviceId, text);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : String(err));
    }
  };

  const handleManualTypeAndEnter = async (text: string) => {
    if (!selectedDeviceId || !text) return;
    setErrorBanner(null);
    try {
      await apiClient.typeOnDevice(selectedDeviceId, text);
      await apiClient.pressDeviceKey(selectedDeviceId, "enter");
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : String(err));
    }
  };

  const handleConnectAdb = async (serial: string) => {
    setErrorBanner(null);
    try {
      const snap = await apiClient.connectAdb(serial);
      setDevices((prev) => [
        ...prev.filter((d) => d.device_id !== snap.device_id),
        snap,
      ]);
      setSelectedDeviceId(snap.device_id);
      await refreshEntitiesAndVault();
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : String(err));
    }
  };

  const handleInspectPoint = async (x: number, y: number) => {
    if (!selectedDeviceId) return;
    setErrorBanner(null);
    setInspecting(true);
    try {
      const res = await apiClient.inspectDevice(selectedDeviceId);
      const totalScreenArea =
        (selectedDevice?.info.screen.width ?? 1080) *
        (selectedDevice?.info.screen.height ?? 2424);

      const matchingUi = res.hierarchy.nodes
        .filter(
          (n) =>
            boundsContains(n.bounds, x, y) &&
            (n.resource_id || n.text || n.content_desc) &&
            !isFullScreenContainerWrapper(n, totalScreenArea)
        )
        .sort((a, b) => boundsArea(a.bounds) - boundsArea(b.bounds));

      if (matchingUi.length > 0) {
        const best = matchingUi[0]!;
        setInspectedTarget({
          source: "ui_tree",
          label: best.text || best.content_desc || best.resource_id || best.node_id,
          resourceId: best.resource_id,
          text: best.text || best.content_desc,
          bounds: best.bounds,
          editable: best.editable,
        });
        return;
      }

      const matchingOcr = res.ocr_blocks
        .filter((b) => boundsContains(b.bounds, x, y))
        .sort((a, b) => boundsArea(a.bounds) - boundsArea(b.bounds));

      if (matchingOcr.length > 0) {
        const bestOcr = matchingOcr[0]!;
        setInspectedTarget({
          source: "ocr",
          label: bestOcr.text,
          resourceId: "",
          text: bestOcr.text,
          bounds: bestOcr.bounds,
        });
      }
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : String(err));
    } finally {
      setInspecting(false);
    }
  };

  const handleAppendInspectedBlock = (
    target: InspectedTarget,
    mode: InspectedCanvasBlockMode
  ) => {
    if (mode === "condition") {
      handleEnsureGraphFsm();
    }
    const newBlk = buildCanvasBlockFromInspectedTarget(
      target,
      blocks.length + 1,
      mode
    );
    const nextBlocks = [...blocks, newBlk];
    void handleChangeBlocks(nextBlocks);
  };

  const handleInsertInspectedStep = (target: InspectedTarget) => {
    const existingStepMatches = rawScenarioText.match(/^\s*-\s+id:/gm);
    const nextStepNum = (existingStepMatches ? existingStepMatches.length : 0) + 1;
    const yamlBlock = buildYamlStepFromInspectedTarget(target, nextStepNum);
    const base = rawScenarioText.trimEnd();
    const updated = base ? `${base}\n\n${yamlBlock}\n` : `${yamlBlock}\n`;
    setRawScenarioText(updated);
    setActiveDrawer("scenarios");
    setValidationNotice({
      valid: true,
      message: `Добавлен шаг «${target.label}» в текст YAML-сценария.`,
    });
  };

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const content = await file.text();
    setRawScenarioText(content);
  };

  const sendManualTap = (x: number, y: number) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ action: "manual_tap", x, y }));
    }
  };

  const sendManualSwipe = (x1: number, y1: number, x2: number, y2: number) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ action: "manual_swipe", x1, y1, x2, y2 }));
    }
  };

  const pendingIncidentsCount = incidents.filter(
    (i) => i.status === "pending"
  ).length;

  if (authLocked) {
    return (
      <div className="dashboard-login-shell" data-testid="dashboard-login-gate">
        <form
          className="dashboard-login-card"
          onSubmit={(e) => void handleDashboardLogin(e)}
        >
          <div className="dashboard-login-head">
            <div className="make-brand-mark">PF</div>
            <div>
              <h1>Вход в PhoneFarm Стенд</h1>
              <p className="dashboard-login-sub">
                Узел: <strong>{authNodeLabel}</strong> · Доступ по внутренней сети офиса
              </p>
            </div>
          </div>

          <label className="dashboard-login-field" htmlFor="pf-office-password">
            <span>Пароль доступа к стенду</span>
            <input
              id="pf-office-password"
              data-testid="dashboard-password-input"
              type="password"
              autoComplete="current-password"
              autoFocus
              placeholder="Введите офисный пароль"
              value={loginPassword}
              onChange={(e) => setLoginPassword(e.target.value)}
              disabled={loginSubmitting}
            />
          </label>

          {loginError && (
            <div role="alert" className="validation-banner err">
              {loginError}
            </div>
          )}

          <button
            type="submit"
            data-testid="dashboard-login-submit"
            className="btn btn-primary dashboard-login-btn"
            disabled={loginSubmitting || !loginPassword.trim()}
          >
            {loginSubmitting ? "Проверка пароля..." : "Войти в Веб-дашборд"}
          </button>
        </form>
      </div>
    );
  }

  return (
    <div className="make-studio-shell">
      {errorBanner && (
        <div className="make-error-toast">
          <span>{errorBanner}</span>
          <button
            type="button"
            className="mini-action-btn"
            onClick={() => setErrorBanner(null)}
          >
            ✕
          </button>
        </div>
      )}

      <MakeLeftSidebar
        activeDrawer={activeDrawer}
        onToggleDrawer={(drawer) => {
          const next = activeDrawer === drawer ? null : drawer;
          setActiveDrawer(next);
          if (next === "entities") {
            void refreshEntitiesAndVault();
          }
        }}
        onOpenAddModule={() => {
          setActiveDrawer(null);
          setAiGeneratorOpen(false);
          setAddModuleOpen((v) => !v);
        }}
        onOpenAiGenerator={() => {
          setActiveDrawer(null);
          setAddModuleOpen(false);
          setAiGeneratorOpen((v) => {
            const next = !v;
            if (next) {
              void refreshPresetsAndMaps();
            }
            return next;
          });
        }}
        onOpenSettings={() => {
          setSettingsTab("execution");
          setSettingsOpen(true);
        }}
        onLogout={authRequired ? () => void handleDashboardLogout() : undefined}
        pendingIncidentsCount={pendingIncidentsCount}
        logsCount={activeRun?.logs.length ?? 0}
      />

      <DeviceScreenCanvas
        devices={devices}
        selectedDeviceId={selectedDeviceId}
        onSelectDevice={(id) => void handleSelectDevice(id)}
        onConnectAdb={(serial) => void handleConnectAdb(serial)}
        device={selectedDevice}
        activeRun={activeRun}
        onResolveRun={(decision, note, guidance) =>
          void handleResolveRun(decision, note, guidance ?? "")
        }
        onProvideRunCredentials={handleProvideRunCredentials}
        latestFrame={latestFrame}
        overlay={overlay}
        showOverlay={showOverlay}
        inspectorMode={inspectorMode}
        inspecting={inspecting}
        onToggleInspectorMode={(next) => {
          setInspectorMode(next);
          if (!next) setInspectedTarget(null);
        }}
        inspectedTarget={inspectedTarget}
        onInspectPoint={(x, y) => void handleInspectPoint(x, y)}
        onInsertInspectedStep={handleInsertInspectedStep}
        onAppendInspectedBlock={handleAppendInspectedBlock}
        onManualTap={sendManualTap}
        onManualSwipe={sendManualSwipe}
        onPressSystemKey={(key) => void handlePressSystemKey(key)}
        onManualTypeText={(text) => void handleManualTypeText(text)}
        onManualTypeAndEnter={(text) => void handleManualTypeAndEnter(text)}
      />

      <ScenarioFlowCanvas
        scenarios={scenarios}
        selectedScenarioId={selectedScenarioId}
        onSelectScenario={handleSelectScenario}
        services={services}
        presets={presets}
        actionPresets={actionPresets}
        serviceMaps={serviceMaps}
        serviceDocs={serviceDocs}
        onApplyActionPreset={handleApplyActionPreset}
        onCompileLinearScenario={(svcKey) => void handleCompileLinearScenario(svcKey)}
        graph={scenarioGraph}
        blocks={blocks}
        onChangeBlocks={(next) => void handleChangeBlocks(next)}
        variables={variables}
        onChangeLegacyVariable={handleChangeLegacyVariable}
        aiModules={aiModules}
        onEnsureGraphFsm={handleEnsureGraphFsm}
        activeRun={activeRun}
        hasDevice={Boolean(selectedDevice)}
        onStartRun={() => void handleStartRun()}
        onPauseRun={() => void handlePause()}
        onResolveRun={(decision, note) => void handleResolveRun(decision, note)}
        onPersistOverride={(rId, ovId) => void handlePersistOverride(rId, ovId)}
        onRollbackOverride={(rId, ovId) => void handleRollbackOverride(rId, ovId)}
        onStopRun={() => void handleStop()}
        onResetDevice={() => void handleResetDevice()}
        onOpenSettings={(tab = "execution") => {
          setSettingsTab(tab);
          setSettingsOpen(true);
        }}
        addModuleOpen={addModuleOpen}
        onSetAddModuleOpen={setAddModuleOpen}
        aiGeneratorOpen={aiGeneratorOpen}
        onSetAiGeneratorOpen={(nextOpen) => {
          setAiGeneratorOpen(nextOpen);
          if (nextOpen) {
            void refreshPresetsAndMaps();
          }
        }}
        onGenerateWithAi={handleGenerateWithAi}
        chatSessionId={chatSessionId}
        chatMessages={chatMessages}
        chatMode={chatMode}
        onChangeChatMode={setChatMode}
        onNewChatSession={handleNewChatSession}
        onSubmitChat={handleSubmitScenarioChat}
        aiGenerating={aiGenerating}
        aiSummaryNotice={aiSummaryNotice}
        coachOpen={coachOpen}
        onSetCoachOpen={setCoachOpen}
        coachLoading={coachLoading}
        coachAdvice={coachAdvice}
        onRequestAiCoach={() => void handleRequestAiCoach()}
      />

      {/* Slide-over Sidebar Drawers (Scenarios/YAML, Entities Vault, APK, Logs/Incidents) */}
      {activeDrawer && (
        <aside className="make-slide-drawer" aria-label="Боковая панель инструментов">
          <div className="make-popover-head">
            <strong>
              {activeDrawer === "scenarios"
                ? "📂 Каталог сценариев и YAML-код"
                : activeDrawer === "entities"
                  ? "🗄️ Единая БД телефонов-сущностей (EntityVaultDB)"
                  : activeDrawer === "apk"
                    ? "📦 Приложения Android (.apk)"
                    : "📜 Журнал выполнения и Инциденты"}
            </strong>
            <button
              type="button"
              className="mini-action-btn"
              onClick={() => setActiveDrawer(null)}
            >
              ✕
            </button>
          </div>

          <div className="make-drawer-body">
            {activeDrawer === "scenarios" && (
              <div className="drawer-stack">
                <div className="inline-actions">
                  <label className="btn btn-secondary btn-compact file-upload-btn">
                    Загрузить (.yaml/.json)
                    <input
                      type="file"
                      accept=".yaml,.yml,.json"
                      onChange={handleFileUpload}
                      hidden
                    />
                  </label>
                  <button
                    type="button"
                    className="btn btn-primary btn-compact"
                    onClick={() => void handleValidateYaml()}
                  >
                    Проверить сценарий
                  </button>
                </div>

                {validationNotice && (
                  <div
                    role="status"
                    className={`validation-banner ${
                      validationNotice.valid ? "ok" : "err"
                    }`}
                  >
                    {validationNotice.message}
                  </div>
                )}

                <div className="yaml-editor-box">
                  <label htmlFor="raw-yaml-textarea">
                    Скомпилированный граф Scenario DSL v1.5 (YAML):
                  </label>
                  <textarea
                    id="raw-yaml-textarea"
                    rows={16}
                    value={rawScenarioText}
                    onChange={(e) => setRawScenarioText(e.target.value)}
                  />
                </div>
              </div>
            )}

            {activeDrawer === "entities" && (
              <EntityVaultPanel
                entities={entities}
                credentials={entityCredentials}
                selectedDeviceId={selectedDeviceId}
                onSaveCredential={handleSaveEntityCredential}
                onDeleteCredential={handleDeleteEntityCredential}
                onRefresh={refreshEntitiesAndVault}
              />
            )}

            {activeDrawer === "apk" && (
              <ApkManagerPanel
                apps={apps}
                hasDevice={Boolean(selectedDevice)}
                onUploadApk={handleUploadApk}
                onInstallApk={handleInstallApk}
              />
            )}

            {activeDrawer === "logs" && (
              <div className="drawer-stack">
                <ExecutionLogPanel activeRun={activeRun} />
                <IncidentHistoryPanel incidents={incidents} />
              </div>
            )}
          </div>
        </aside>
      )}

      <SettingsModal
        open={settingsOpen}
        initialTab={settingsTab}
        onClose={() => setSettingsOpen(false)}
        delayScale={delayScale}
        onChangeDelayScale={setDelayScale}
        pauseOnError={pauseOnError}
        onChangePauseOnError={setPauseOnError}
        showOverlay={showOverlay}
        onToggleOverlay={setShowOverlay}
        inspectorMode={inspectorMode}
        onToggleInspectorMode={(next) => {
          setInspectorMode(next);
          if (!next) setInspectedTarget(null);
        }}
        aiModules={aiModules}
        onUpdateAiModules={(payload) => void handleUpdateAiModules(payload)}
      />
    </div>
  );
};

export default App;
