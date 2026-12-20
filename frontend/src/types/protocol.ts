export const PFVF_CODEC_JPEG = 0x01;
export const PFVF_CODEC_H264 = 0x02;
export const PFVF_CODEC_PNG = 0x03;
export const PFVF_CODEC_SVG = 0x04;

export type DriverKind = "pfdp_ws" | "adb" | "virtual" | "physical";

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
  node_origin?: string;
}

export interface DeviceSnapshot {
  device_id: string;
  driver_kind: DriverKind;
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

export interface UiNodeDto {
  node_id: string;
  class_name: string;
  resource_id: string;
  text: string;
  content_desc: string;
  clickable: boolean;
  editable: boolean;
  focused: boolean;
  bounds: UiBounds;
}

export interface OcrTextBlockDto {
  text: string;
  bounds: UiBounds;
  confidence: number;
}

export interface DeviceInspectResponse {
  device_id: string;
  hierarchy: {
    package_name: string;
    activity_name: string;
    nodes: UiNodeDto[];
  };
  ocr_blocks: OcrTextBlockDto[];
}

export interface InspectedTarget {
  source: "ui_tree" | "ocr";
  label: string;
  resourceId: string;
  text: string;
  bounds: UiBounds;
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
  if (codec === PFVF_CODEC_JPEG) {
    mimeType = "image/jpeg";
  } else if (codec === PFVF_CODEC_H264) {
    mimeType = "video/h264";
  } else if (codec === PFVF_CODEC_PNG) {
    mimeType = "image/png";
  } else if (codec === PFVF_CODEC_SVG) {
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

/**
 * Scan Annex-B H.264 NAL units (`00 00 01` or `00 00 00 01`) to detect IDR (5) or SPS (7) keyframes.
 */
export function isAnnexBKeyframe(payload: Uint8Array): boolean {
  const len = payload.length;
  for (let i = 0; i + 3 < len; i += 1) {
    let nalOffset = -1;
    if (payload[i] === 0x00 && payload[i + 1] === 0x00 && payload[i + 2] === 0x01) {
      nalOffset = i + 3;
    } else if (
      i + 4 < len &&
      payload[i] === 0x00 &&
      payload[i + 1] === 0x00 &&
      payload[i + 2] === 0x00 &&
      payload[i + 3] === 0x01
    ) {
      nalOffset = i + 4;
    }
    if (nalOffset !== -1 && nalOffset < len) {
      const nalType = payload[nalOffset] & 0x1f;
      if (nalType === 5 || nalType === 7) {
        return true;
      }
      i = nalOffset;
    }
  }
  return false;
}

function escapeYamlDoubleQuoted(input: string): string {
  return input.replace(/\\/g, "\\\\").replace(/"/g, '\\"');
}

export function buildYamlStepFromInspectedTarget(
  target: InspectedTarget,
  stepNumber: number
): string {
  const shortId = target.resourceId.includes(":id/")
    ? target.resourceId.split(":id/")[1] ?? target.resourceId
    : target.resourceId;
  const stepSlug = (shortId || target.text || "screen_target")
    .toLowerCase()
    .replace(/[^a-z0-9_]+/g, "_")
    .replace(/^_+|_+$/g, "") || "tap_target";

  const lines: string[] = [
    `  - id: "step_${stepNumber}_${stepSlug}"`,
    `    action: "human_tap"`,
    `    selector:`,
  ];

  if (target.source === "ui_tree" && shortId) {
    lines.push(`      resource_id: "${escapeYamlDoubleQuoted(shortId)}"`);
    if (target.text) {
      lines.push(`      text_contains: "${escapeYamlDoubleQuoted(target.text)}"`);
    }
  } else if (target.source === "ui_tree" && target.text) {
    lines.push(`      text_contains: "${escapeYamlDoubleQuoted(target.text)}"`);
  } else {
    lines.push(`      ocr_contains: "${escapeYamlDoubleQuoted(target.text || target.label)}"`);
  }

  return lines.join("\n");
}
