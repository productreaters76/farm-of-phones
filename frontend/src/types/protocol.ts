export interface ScreenInfo {
  width: number;
  height: number;
  density_dpi: number;
}

export interface DeviceHelloInfo {
  model: string;
  android_version: string;
  screen: ScreenInfo;
  capabilities: string[];
  root_provider: string | null;
  battery_level: number;
  current_package: string;
}

export interface DeviceSnapshot {
  device_id: string;
  driver_kind: "pfdp_ws" | "adb";
  info: DeviceHelloInfo;
  connected_at_ms: number;
  last_seen_ms: number;
  online: boolean;
}

export interface ScenarioSummary {
  id: string;
  name: string;
  description: string;
  variables: Record<string, string>;
  step_count: number;
}

export interface ScenarioDetail extends ScenarioSummary {
  raw_text: string;
  steps: Record<string, unknown>[];
}

export type RunStatus =
  | "running"
  | "paused"
  | "paused_operator"
  | "completed"
  | "failed"
  | "stopped";

export interface RunLogEntry {
  timestamp_ms: number;
  level: "info" | "success" | "warning" | "error";
  step_id: string | null;
  message: string;
}

export interface RunState {
  run_id: string;
  device_id: string;
  scenario_id: string;
  scenario_name: string;
  status: RunStatus;
  current_step_index: number;
  total_steps: number;
  current_step_id: string | null;
  started_at_ms: number;
  finished_at_ms: number | null;
  error_message: string | null;
  variables: Record<string, string>;
  logs: RunLogEntry[];
}

export interface UiBounds {
  left: number;
  top: number;
  right: number;
  bottom: number;
}

export interface TouchPoint {
  t_offset_ms: number;
  x: number;
  y: number;
  pressure: number;
  touch_major: number;
}

export interface MotoricsOverlay {
  gesture_kind: "tap" | "swipe" | "long_press";
  fitts_delay_ms: number;
  target_bounds: UiBounds | null;
  points: TouchPoint[];
  created_at_ms: number;
}

export interface DecodedPfvfFrame {
  codec: number;
  mimeType: string;
  width: number;
  height: number;
  timestampMs: number;
  payload: Uint8Array<ArrayBuffer>;
}

const PFVF_HEADER_BYTES = 17;

export function decodePfvfFrame(buffer: ArrayBuffer): DecodedPfvfFrame {
  if (buffer.byteLength <= PFVF_HEADER_BYTES) {
    throw new Error(`Invalid PFVF frame length: ${buffer.byteLength}`);
  }
  const view = new DataView(buffer);
  const m0 = view.getUint8(0);
  const m1 = view.getUint8(1);
  const m2 = view.getUint8(2);
  const m3 = view.getUint8(3);
  if (m0 !== 0x50 || m1 !== 0x46 || m2 !== 0x56 || m3 !== 0x46) {
    throw new Error("Invalid PFVF magic bytes");
  }
  const codec = view.getUint8(4);
  const width = view.getUint16(5, false);
  const height = view.getUint16(7, false);
  const timestampMs = Number(view.getBigUint64(9, false));

  let mimeType = "image/jpeg";
  if (codec === 0x01) {
    mimeType = "image/jpeg";
  } else if (codec === 0x03) {
    mimeType = "image/png";
  } else if (codec === 0x04) {
    mimeType = "image/svg+xml;charset=utf-8";
  } else {
    mimeType = "application/octet-stream";
  }

  return {
    codec,
    mimeType,
    width,
    height,
    timestampMs,
    payload: new Uint8Array(buffer, PFVF_HEADER_BYTES),
  };
}
