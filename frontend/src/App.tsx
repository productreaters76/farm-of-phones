import React, { useEffect, useRef, useState } from "react";
import { apiClient } from "./api/client";
import { DeviceScreenCanvas } from "./components/DeviceScreenCanvas";
import { ExecutionLogPanel } from "./components/ExecutionLogPanel";
import { RunControlsBar } from "./components/RunControlsBar";
import { ScenarioEditorPanel } from "./components/ScenarioEditorPanel";
import {
  buildYamlStepFromInspectedTarget,
  decodePfvfFrame,
  type DecodedPfvfFrame,
  type DeviceSnapshot,
  type InspectedTarget,
  type MotoricsOverlay,
  type RunLogEntry,
  type RunState,
  type RunStatus,
  type ScenarioSummary,
  type TouchPoint,
  type UiBounds,
} from "./types/protocol";

function boundsContains(b: UiBounds, x: number, y: number): boolean {
  return x >= b.left && x <= b.right && y >= b.top && y <= b.bottom;
}

function boundsArea(b: UiBounds): number {
  return Math.max(1, b.right - b.left) * Math.max(1, b.bottom - b.top);
}

export const App: React.FC = () => {
  const [devices, setDevices] = useState<DeviceSnapshot[]>([]);
  const [selectedDeviceId, setSelectedDeviceId] = useState<string>("");
  const [adbSerialInput, setAdbSerialInput] = useState<string>("emulator-5554");
  const [scenarios, setScenarios] = useState<ScenarioSummary[]>([]);
  const [selectedScenarioId, setSelectedScenarioId] = useState<string>("");
  const [rawScenarioText, setRawScenarioText] = useState<string>("");
  const [variables, setVariables] = useState<Record<string, string>>({});
  const [validationNotice, setValidationNotice] = useState<{
    valid: boolean;
    message: string;
  } | null>(null);

  const [activeRun, setActiveRun] = useState<RunState | null>(null);
  const [delayScale, setDelayScale] = useState<number>(0.35);
  const [latestFrame, setLatestFrame] = useState<DecodedPfvfFrame | null>(null);
  const [overlay, setOverlay] = useState<MotoricsOverlay | null>(null);
  const [showOverlay, setShowOverlay] = useState<boolean>(true);
  const [inspectorMode, setInspectorMode] = useState<boolean>(false);
  const [inspectedTarget, setInspectedTarget] = useState<InspectedTarget | null>(null);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  const wsRef = useRef<WebSocket | null>(null);

  const loadScenarioDetail = async (scenarioId: string) => {
    try {
      const detail = await apiClient.getScenarioDetail(scenarioId);
      setRawScenarioText(detail.raw_text);
      setVariables(detail.variables);
      setValidationNotice(null);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : String(err));
    }
  };

  useEffect(() => {
    let cancelled = false;
    const bootstrap = async () => {
      try {
        const [devs, scens] = await Promise.all([
          apiClient.listDevices(),
          apiClient.listScenarios(),
        ]);
        if (cancelled) return;
        setDevices(devs);
        if (devs.length > 0) {
          setSelectedDeviceId(devs[0].device_id);
        }
        setScenarios(scens);
        if (scens.length > 0) {
          const firstId = scens[0].id;
          setSelectedScenarioId(firstId);
          await loadScenarioDetail(firstId);
        }
      } catch (err) {
        if (!cancelled) {
          setErrorBanner(err instanceof Error ? err.message : String(err));
        }
      }
    };
    void bootstrap();
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const host = window.location.host || "127.0.0.1:8000";
    const query = selectedDeviceId
      ? `?device_id=${encodeURIComponent(selectedDeviceId)}`
      : "";
    const ws = new WebSocket(`${proto}//${host}/ws/dashboard${query}`);
    ws.binaryType = "arraybuffer";
    wsRef.current = ws;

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
          } else if (evtType === "device.disconnected") {
            const goneId = String(msg.device_id ?? "");
            setDevices((prev) => prev.filter((d) => d.device_id !== goneId));
          } else if (evtType === "run.step.motorics") {
            setOverlay({
              gesture_kind: (msg.gesture_kind as "tap" | "swipe") ?? "tap",
              fitts_delay_ms: Number(msg.fitts_delay_ms ?? 0),
              target_bounds: (msg.target_bounds as UiBounds | null) ?? null,
              points: (msg.points as TouchPoint[]) ?? [],
              created_at_ms: Date.now(),
            });
          } else if (evtType === "run.log") {
            const entry = msg.entry as RunLogEntry;
            const runId = String(msg.run_id ?? "");
            setActiveRun((prev) => {
              if (!prev || prev.run_id !== runId) return prev;
              return { ...prev, logs: [...prev.logs, entry] };
            });
          } else if (evtType === "run.status") {
            const runId = String(msg.run_id ?? "");
            setActiveRun((prev) => {
              if (!prev || prev.run_id !== runId) return prev;
              return {
                ...prev,
                status: msg.status as RunStatus,
                current_step_index: Number(msg.current_step_index ?? prev.current_step_index),
                total_steps: Number(msg.total_steps ?? prev.total_steps),
                current_step_id: (msg.current_step_id as string | null) ?? prev.current_step_id,
                error_message: (msg.error_message as string | null) ?? prev.error_message,
              };
            });
          } else if (evtType === "run.step.started") {
            const runId = String(msg.run_id ?? "");
            setActiveRun((prev) => {
              if (!prev || prev.run_id !== runId) return prev;
              return {
                ...prev,
                current_step_index: Number(msg.step_index ?? prev.current_step_index),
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
  }, [selectedDeviceId]);

  const selectedDevice = devices.find((d) => d.device_id === selectedDeviceId) ?? null;

  const handleSelectScenario = (id: string) => {
    setSelectedScenarioId(id);
    void loadScenarioDetail(id);
  };

  const handleValidate = async () => {
    try {
      const res = await apiClient.validateScenario(rawScenarioText);
      setValidationNotice({ valid: res.valid, message: res.message });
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
    try {
      const run = await apiClient.startRun({
        device_id: selectedDeviceId,
        scenario_id: selectedScenarioId || undefined,
        raw_scenario_text: rawScenarioText.trim() ? rawScenarioText : undefined,
        variables,
        delay_scale: delayScale,
      });
      setActiveRun(run);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : String(err));
    }
  };

  const handlePause = async () => {
    if (!activeRun) return;
    const updated = await apiClient.pauseRun(activeRun.run_id);
    setActiveRun(updated);
  };

  const handleResume = async () => {
    if (!activeRun) return;
    const updated = await apiClient.resumeRun(activeRun.run_id);
    setActiveRun(updated);
  };

  const handleStop = async () => {
    if (!activeRun) return;
    const updated = await apiClient.stopRun(activeRun.run_id);
    setActiveRun(updated);
  };

  const handleResetDevice = async () => {
    if (!selectedDeviceId) return;
    await apiClient.resetDevice(selectedDeviceId);
    setOverlay(null);
    setInspectedTarget(null);
  };

  const handleConnectAdb = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!adbSerialInput.trim()) return;
    setErrorBanner(null);
    try {
      const snap = await apiClient.connectAdb(adbSerialInput.trim());
      setDevices((prev) => [
        ...prev.filter((d) => d.device_id !== snap.device_id),
        snap,
      ]);
      setSelectedDeviceId(snap.device_id);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : String(err));
    }
  };

  const handleInspectPoint = async (x: number, y: number) => {
    if (!selectedDeviceId) return;
    setErrorBanner(null);
    try {
      const res = await apiClient.inspectDevice(selectedDeviceId);
      const matchingUi = res.hierarchy.nodes
        .filter((n) => boundsContains(n.bounds, x, y) && (n.resource_id || n.text || n.content_desc))
        .sort((a, b) => boundsArea(a.bounds) - boundsArea(b.bounds));

      if (matchingUi.length > 0) {
        const best = matchingUi[0];
        setInspectedTarget({
          source: "ui_tree",
          label: best.text || best.content_desc || best.resource_id || best.node_id,
          resourceId: best.resource_id,
          text: best.text || best.content_desc,
          bounds: best.bounds,
        });
        return;
      }

      const matchingOcr = res.ocr_blocks
        .filter((b) => boundsContains(b.bounds, x, y))
        .sort((a, b) => boundsArea(a.bounds) - boundsArea(b.bounds));

      if (matchingOcr.length > 0) {
        const bestOcr = matchingOcr[0];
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
    }
  };

  const handleInsertInspectedStep = (target: InspectedTarget) => {
    const existingStepMatches = rawScenarioText.match(/^\s*-\s+id:/gm);
    const nextStepNum = (existingStepMatches ? existingStepMatches.length : 0) + 1;
    const yamlBlock = buildYamlStepFromInspectedTarget(target, nextStepNum);
    const base = rawScenarioText.trimEnd();
    const updated = base ? `${base}\n\n${yamlBlock}\n` : `${yamlBlock}\n`;
    setRawScenarioText(updated);
    setValidationNotice({
      valid: true,
      message: `Добавлен шаг «${target.label}» в текст YAML-сценария.`,
    });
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

  return (
    <div className="dashboard-root">
      <header className="topbar">
        <div className="brand">
          <h1>PhoneFarm — Универсальный Дашборд Управления Смартфонами</h1>
          <span className="protocol-tag">Протокол PFDP/1.0 • WebCodecs H.264 • UI + OCR</span>
        </div>

        <div className="device-bar">
          <label htmlFor="device-select">Устройство:</label>
          <select
            id="device-select"
            value={selectedDeviceId}
            onChange={(e) => setSelectedDeviceId(e.target.value)}
          >
            {devices.length === 0 && <option value="">Нет активных устройств</option>}
            {devices.map((d) => (
              <option key={d.device_id} value={d.device_id}>
                {d.info.model} ({d.device_id})
              </option>
            ))}
          </select>

          <form className="adb-form" onSubmit={handleConnectAdb}>
            <input
              type="text"
              value={adbSerialInput}
              onChange={(e) => setAdbSerialInput(e.target.value)}
              placeholder="ADB serial (emulator-5554)"
              aria-label="Серийный номер ADB устройства"
            />
            <button type="submit" className="btn btn-secondary">
              + Подключить ADB
            </button>
          </form>
        </div>
      </header>

      {errorBanner && <div className="validation-banner err global-err">{errorBanner}</div>}

      <main className="workspace-grid">
        <DeviceScreenCanvas
          device={selectedDevice}
          latestFrame={latestFrame}
          overlay={overlay}
          showOverlay={showOverlay}
          onToggleOverlay={setShowOverlay}
          inspectorMode={inspectorMode}
          onToggleInspectorMode={(next) => {
            setInspectorMode(next);
            if (!next) setInspectedTarget(null);
          }}
          inspectedTarget={inspectedTarget}
          onInspectPoint={(x, y) => void handleInspectPoint(x, y)}
          onInsertInspectedStep={handleInsertInspectedStep}
          onManualTap={sendManualTap}
          onManualSwipe={sendManualSwipe}
        />

        <div className="right-column">
          <RunControlsBar
            hasDevice={Boolean(selectedDevice)}
            activeRun={activeRun}
            delayScale={delayScale}
            onChangeDelayScale={setDelayScale}
            onStart={() => void handleStartRun()}
            onPause={() => void handlePause()}
            onResume={() => void handleResume()}
            onStop={() => void handleStop()}
            onResetDevice={() => void handleResetDevice()}
          />

          <ScenarioEditorPanel
            scenarios={scenarios}
            selectedScenarioId={selectedScenarioId}
            onSelectScenario={handleSelectScenario}
            rawScenarioText={rawScenarioText}
            onChangeRawScenarioText={setRawScenarioText}
            variables={variables}
            onChangeVariable={(k, v) => setVariables((prev) => ({ ...prev, [k]: v }))}
            onValidate={() => void handleValidate()}
            validationNotice={validationNotice}
          />

          <ExecutionLogPanel activeRun={activeRun} />
        </div>
      </main>
    </div>
  );
};

export default App;
