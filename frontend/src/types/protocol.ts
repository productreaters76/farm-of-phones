export const PFVF_CODEC_JPEG = 0x01;
export const PFVF_CODEC_H264 = 0x02;
export const PFVF_CODEC_PNG = 0x03;
export const PFVF_CODEC_SVG = 0x04;

export type DriverKind = "pfdp_ws" | "adb" | "virtual" | "physical";
export type ControlTierKind = "tier1_algorithm" | "tier2_ai" | "tier3_operator";
export type ExecutionStrategyName =
  | "standard"
  | "recon_first_run"
  | "fast_mapped_run"
  | "full_rerun_ai_and_operator";
export type PauseReasonKind =
  | "manual_pause"
  | "operator_step"
  | "security_gate"
  | "missing_credentials"
  | "incident_escalation";
export type BlockFaultPolicy = "stop_on_error" | "isolate_and_continue";

export type IncidentDecisionAction =
  | "retry_step"
  | "skip_step"
  | "fail_run"
  | "tap_element_and_retry"
  | "swipe_and_retry"
  | "jump_to_step"
  | "patch_step_and_retry"
  | "navigate_back_and_retry";

export type ModulePresetName = "hybrid_full" | "graph_no_ai" | "sequential_only";

export type ServiceCategory = "web" | "app" | "system";
export type SessionPolicyKind = "relogin" | "skip_if_active";
export type BlockKind =
  | "service_action"
  | "ai_branch"
  | "condition_branch"
  | "operator_pause"
  | "atomic_step";

export type ConditionKind =
  | "text_contains"
  | "text_not_contains"
  | "resource_id_exists"
  | "package_is"
  | "ocr_text_contains"
  | "ai_context_check";

export type InspectedCanvasBlockMode = "tap" | "type" | "condition";

export type GraphNodeKind = "action" | "branch" | "ai_branch" | "pause" | "terminal";
export type GraphEdgeKind =
  | "linear"
  | "explicit"
  | "branch_match"
  | "branch_default"
  | "ai_branch"
  | "ai_fallback";

export type GraphOrientation = "horizontal" | "vertical";
export type NodePositionMap = Record<string, { x: number; y: number }>;

export type TransitionKind =
  | "linear"
  | "explicit"
  | "branch_match"
  | "branch_default"
  | "ai_branch"
  | "ai_fallback"
  | "ai_healing_jump"
  | "operator_skip"
  | "block_fault_isolated";

export type AtomicPresetKind =
  | "inspect_snapshot"
  | "wait_page_ready"
  | "open_navigation_drawer"
  | "find_and_tap"
  | "focus_and_type"
  | "toggle_control"
  | "scroll_and_scan"
  | "submit_and_verify"
  | "operator_gate";

export interface AtomicActionPresetDto {
  schema_version?: string;
  preset_id: string;
  kind: AtomicPresetKind;
  intent: string;
  title_ru: string;
  service_domain?: string;
  parent_preset_id?: string | null;
  requires_capability?: string | null;
  unlocks_capabilities?: string[];
  params?: Record<string, unknown>;
}

export interface StoredActionPresetDto {
  preset_key: string;
  scope: "universal" | "domain";
  service_domain: string;
  intent: string;
  kind: AtomicPresetKind;
  title_ru: string;
  preset: AtomicActionPresetDto;
  success_count: number;
  failure_count: number;
  avg_duration_ms: number;
  source: string;
  updated_at_ms: number;
}

export interface ServiceMapSummaryDto {
  service_domain: string;
  execution_mode_ready: "recon_first_run" | "fast_mapped_run";
  snapshots_count: number;
  edges_count: number;
  screen_roles: string[];
  updated_at_ms: number;
}

export interface ServiceDocSummaryDto {
  service_key: string;
  service_kind: "website" | "android_app";
  display_name: string;
  entry_point: string;
  overview_ru: string;
  navigation_pattern: string;
  screens_count: number;
  capabilities_count: number;
  operator_notes_count: number;
  trust_status: "new" | "explored" | "verified" | "needs_revalidation";
  doc_version: number;
  drift_count: number;
  updated_at_ms: number;
}

export interface CompiledLinearScenarioResponseDto {
  service_key: string;
  service_kind: "website" | "android_app";
  intent: string;
  source: string;
  summary_ru: string;
  detail: ScenarioDetail | null;
}

export interface ActionParameterSpec {
  key: string;
  label_ru: string;
  default_value: string;
  secret?: boolean;
  placeholder?: string;
}

export interface ServiceActionSpec {
  id: string;
  intent: string;
  name: string;
  description: string;
  supports_ai_branch: boolean;
  supports_session_policy: boolean;
  default_session_policy: SessionPolicyKind;
  parameters: ActionParameterSpec[];
}

export interface ServiceSpec {
  id: string;
  name: string;
  icon: string;
  category: ServiceCategory;
  package: string;
  description: string;
  actions: ServiceActionSpec[];
}

export interface PipelineBlock {
  block_id: string;
  kind: BlockKind;
  title?: string;
  service_id?: string;
  action_id?: string;
  session_policy?: SessionPolicyKind;
  fault_policy?: BlockFaultPolicy;
  ai_enabled?: boolean;
  params?: Record<string, string>;
  goal?: string;
  branches?: Record<string, string>;
  branch_labels?: Record<string, string>;
  fallback_target?: string;
  if_found_target?: string;
  else_target?: string;
  atomic_action?: string;
}

export interface DeviceEntityRecord {
  device_id: string;
  display_name: string;
  model: string;
  driver_kind: string;
  assigned_proxy: string;
  notes: string;
  updated_at_ms: number;
}

export interface EntityCredentialPublicDto {
  device_id: string;
  service_domain: string;
  login: string;
  masked_password: string;
  has_password: boolean;
  display_name: string;
  extra_fields: Record<string, string>;
  updated_at_ms: number;
}

export interface UpsertEntityCredentialPayload {
  device_id: string;
  service_domain: string;
  login: string;
  password?: string;
  display_name?: string;
  extra_fields?: Record<string, string>;
}

export interface CredentialPromptRequest {
  device_id: string;
  service_domain: string;
  login_url: string;
  block_id: string;
  step_id: string;
  missing_fields: string[];
  existing_login: string;
  prompt_ru: string;
}

export interface ProvideRunCredentialsPayload {
  login: string;
  password?: string;
  display_name?: string;
  extra_fields?: Record<string, string>;
}

export interface ConfigOverrideRecord {
  override_id: string;
  timestamp_ms: number;
  step_id: string;
  block_id: string;
  service_domain: string;
  step_suffix: string;
  previous_config: Record<string, unknown>;
  new_config: Record<string, unknown>;
  reason: string;
  status: "active" | "persisted" | "rolled_back";
}

export interface BlockVerificationItem {
  block_id: string;
  block_title: string;
  service_domain: string;
  status: "verified" | "warning" | "failed";
  isolated: boolean;
  used_ai_check: boolean;
  summary_ru: string;
}

export interface RunVerificationReport {
  overall_status: "verified" | "partial" | "failed";
  summary_ru: string;
  verified_steps_count: number;
  overridden_steps_count: number;
  blocks: BlockVerificationItem[];
}

export interface ScenarioPresetSpec {
  id: string;
  title_ru: string;
  icon: string;
  description_ru: string;
  sample_prompt_ru: string;
  blocks: PipelineBlock[];
}

export interface AiGenerateScenarioRequest {
  prompt: string;
  preset_id?: string | null;
  save_to_catalog?: boolean;
}

export interface AiCoachRequest {
  scenario_id?: string | null;
  raw_scenario_text?: string | null;
  run_id?: string | null;
  device_id?: string | null;
}

export interface ScenarioCoachAdvice {
  used_ai: boolean;
  ai_model: string;
  summary_ru: string;
  tips: string[];
  suggested_condition_patch?: Record<string, string> | null;
  latency_ms: number | null;
}

export interface BlockCompileRequest {
  id: string;
  name: string;
  description?: string;
  blocks: PipelineBlock[];
  save_to_catalog?: boolean;
}

export interface GraphNodeDto {
  id: string;
  index: number;
  title: string;
  action: string;
  kind: GraphNodeKind;
  block_id: string;
  block_title: string;
  service_id: string;
  branch_only: boolean;
  ai_connected: boolean;
  summary_ru: string;
}

export interface GraphEdgeDto {
  id: string;
  from_step_id: string;
  to_step_id: string;
  kind: GraphEdgeKind;
  label: string;
  branch_key?: string | null;
}

export interface GraphBlockGroupDto {
  block_id: string;
  block_title: string;
  service_id: string;
  step_ids: string[];
  has_branch: boolean;
  has_ai_branch: boolean;
}

export interface ScenarioGraphDto {
  nodes: GraphNodeDto[];
  edges: GraphEdgeDto[];
  blocks: GraphBlockGroupDto[];
}

export interface StepTransitionRecord {
  timestamp_ms: number;
  from_step_id: string;
  to_step_id: string;
  transition_kind: TransitionKind;
  label: string;
}

export interface AiDecisionRecord {
  timestamp_ms: number;
  step_id: string;
  decision_kind:
    | "ai_branch"
    | "ai_healing"
    | "ai_override"
    | "ai_security_hint"
    | "ai_verification";
  used_ai: boolean;
  ai_model: string;
  chosen_branch: string | null;
  target_step_id: string | null;
  action: string | null;
  reason: string;
  latency_ms: number | null;
  fallback_used: boolean;
}

export interface ApkFileItem {
  filename: string;
  size_bytes: number;
}

export interface GatewayRateLimitHeaders {
  limit_requests: number | null;
  remaining_requests: number | null;
  limit_tokens: number | null;
  remaining_tokens: number | null;
  reset_hint: string;
}

export interface LlmBucketStats {
  calls: number;
  success_calls: number;
  failed_calls: number;
  quota_exhausted_calls: number;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  cached_tokens: number;
  reasoning_tokens: number;
  cache_hit_rate_pct?: number | null;
  last_latency_ms: number | null;
}

export interface GatewayQuotaProbeResult {
  checked_at_ms: number;
  reachable: boolean;
  key_valid: boolean;
  quota_exhausted: boolean;
  supports_remote_quota: boolean;
  available_models: string[];
  remote_quota: Record<string, unknown> | null;
  rate_limits: GatewayRateLimitHeaders | null;
  latency_ms: number;
  message_ru: string;
}

export interface LlmCallRecord {
  timestamp_ms: number;
  operation: string;
  model: string;
  status: string;
  latency_ms: number | null;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  cached_tokens: number;
  reasoning_tokens: number;
  error_detail: string;
}

export interface LlmUsageSummary {
  total_calls: number;
  success_calls: number;
  failed_calls: number;
  quota_exhausted_calls: number;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  cached_tokens: number;
  reasoning_tokens: number;
  today_date_utc: string;
  today_calls: number;
  today_input_tokens: number;
  today_output_tokens: number;
  today_total_tokens: number;
  today_quota_exhausted_calls: number;
  daily_call_budget: number;
  daily_token_budget: number;
  daily_call_utilization_pct: number | null;
  daily_token_utilization_pct: number | null;
  avg_latency_ms: number | null;
  by_operation: Record<string, LlmBucketStats>;
  by_model: Record<string, LlmBucketStats>;
  rate_limits: GatewayRateLimitHeaders | null;
  last_quota_probe: GatewayQuotaProbeResult | null;
}

export interface LlmUsageTelemetrySnapshot extends LlmUsageSummary {
  recent_calls: LlmCallRecord[];
}

export interface ExecutionModulesSnapshot {
  ai_configured: boolean;
  ai_base_url: string;
  ai_model: string;
  ai_protocol: "responses" | "chat_completions";
  ai_effort: string;
  masked_api_key: string;
  graph_fsm_enabled: boolean;
  ai_branching_enabled: boolean;
  ai_healing_enabled: boolean;
  ai_vision_enabled: boolean;
  auto_sequential_fallback: boolean;
  effective_ai_branching: boolean;
  effective_ai_healing: boolean;
  circuit_open: boolean;
  degraded_reason: string | null;
  consecutive_failures: number;
  auto_fallback_count: number;
  total_ai_calls: number;
  last_latency_ms: number | null;
  effective_mode_label_ru: string;
  llm_usage?: LlmUsageSummary;
}

export interface UpdateModulesPayload {
  preset?: ModulePresetName;
  graph_fsm_enabled?: boolean;
  ai_branching_enabled?: boolean;
  ai_healing_enabled?: boolean;
  ai_vision_enabled?: boolean;
  auto_sequential_fallback?: boolean;
  reset_circuit?: boolean;
}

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
  block_count?: number;
}

export interface ScenarioDetail extends ScenarioSummary {
  raw_text: string;
  steps: Record<string, unknown>[];
  blocks?: PipelineBlock[] | null;
  presets?: Record<string, unknown>[];
  graph?: ScenarioGraphDto;
}

export interface AiGenerateScenarioResponse {
  used_ai: boolean;
  ai_model: string;
  summary_ru: string;
  latency_ms: number | null;
  detail: ScenarioDetail;
}

export type ScenarioArchitectMode = "create" | "refine" | "recreate";
export type ChatRequestedMode = "auto" | ScenarioArchitectMode;

export interface ScenarioChatMessageDto {
  message_id: string;
  role: "user" | "assistant";
  mode: ScenarioArchitectMode;
  content_ru: string;
  changes_ru: string[];
  blocks: PipelineBlock[];
  scenario_name: string;
  used_ai: boolean;
  ai_model: string;
  latency_ms: number | null;
  created_at_ms: number;
}

export interface ScenarioChatSessionSummaryDto {
  session_id: string;
  title_ru: string;
  device_id: string;
  active_scenario_id: string;
  message_count: number;
  created_at_ms: number;
  updated_at_ms: number;
}

export interface ScenarioChatSessionDetailDto {
  session_id: string;
  title_ru: string;
  device_id: string;
  active_scenario_id: string;
  created_at_ms: number;
  updated_at_ms: number;
  messages: ScenarioChatMessageDto[];
}

export interface ScenarioChatRequest {
  prompt: string;
  session_id?: string | null;
  mode?: ChatRequestedMode;
  preset_id?: string | null;
  current_blocks?: PipelineBlock[];
  device_id?: string | null;
  save_to_catalog?: boolean;
  auto_start_run?: boolean;
  delay_scale?: number;
}

export interface ScenarioChatTurnResponse {
  session_id: string;
  mode_used: ScenarioArchitectMode;
  used_ai: boolean;
  ai_model: string;
  reply_ru: string;
  changes_ru: string[];
  latency_ms: number | null;
  detail: ScenarioDetail;
  messages: ScenarioChatMessageDto[];
  started_run?: RunState | null;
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
  execution_strategy?: ExecutionStrategyName;
  recorded_snapshots_count?: number;
  map_drift_recoveries?: number;
  drift_full_rerun_count?: number;
  active_tier?: ControlTierKind;
  pause_reason?: PauseReasonKind | null;
  security_hint_ru?: string | null;
  credential_request?: CredentialPromptRequest | null;
  current_step_index: number;
  total_steps: number;
  current_step_id: string | null;
  started_at_ms: number;
  finished_at_ms: number | null;
  error_message: string | null;
  pause_on_error?: boolean;
  operator_message?: string | null;
  operator_question_ru?: string | null;
  ai_visual_diagnosis_ru?: string | null;
  ai_attempted_actions?: string[];
  last_operator_guidance_verified?: boolean | null;
  active_incident_id?: string | null;
  variables: Record<string, string>;
  logs: RunLogEntry[];
  transitions?: StepTransitionRecord[];
  ai_decisions?: AiDecisionRecord[];
  config_overrides?: ConfigOverrideRecord[];
  dynamic_rebuilds?: Record<string, unknown>[];
  verification_report?: RunVerificationReport | null;
}

export interface ScenarioIncidentDto {
  incident_id: string;
  created_at_ms: number;
  resolved_at_ms: number | null;
  run_id: string;
  device_id: string;
  scenario_id: string;
  scenario_name: string;
  step_index: number;
  total_steps: number;
  step_id: string;
  step_action: string;
  error_type: string;
  error_message: string;
  screen_package: string;
  screen_activity: string;
  service_domain?: string;
  current_url_bar?: string;
  domain_hijack_reason?: string;
  visible_elements_sample: string[];
  requires_human_security_gate: boolean;
  security_gate_hint_ru?: string;
  status: "pending" | "resolved";
  decision: IncidentDecisionAction | null;
  resolved_by: "human_operator" | "ai_advisor" | null;
  resolution_note: string;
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
  checked?: boolean;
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
  editable?: boolean;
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

function extractShortResourceId(resourceId: string): string {
  return resourceId.includes(":id/")
    ? resourceId.split(":id/")[1] ?? resourceId
    : resourceId;
}

function escapeYamlDoubleQuoted(input: string): string {
  return input.replace(/\\/g, "\\\\").replace(/"/g, '\\"');
}

export function buildYamlStepFromInspectedTarget(
  target: InspectedTarget,
  stepNumber: number
): string {
  const shortId = extractShortResourceId(target.resourceId);
  const stepSlug =
    (shortId || target.text || "screen_target")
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

export function buildCanvasBlockFromInspectedTarget(
  target: InspectedTarget,
  blockNumber: number,
  mode: InspectedCanvasBlockMode
): PipelineBlock {
  const shortId = extractShortResourceId(target.resourceId).trim();
  const textVal = (target.text || target.label || "Элемент").trim();
  const suffix = Date.now().toString().slice(-3);

  if (mode === "condition") {
    const condType: ConditionKind =
      target.source === "ui_tree" && shortId
        ? "resource_id_exists"
        : target.source === "ocr"
          ? "ocr_text_contains"
          : "text_contains";
    const condValue =
      target.source === "ui_tree" && shortId ? shortId : textVal;
    return {
      block_id: `b${blockNumber}_inspected_cond_${suffix}`,
      kind: "condition_branch",
      title: `🟠 Условие: ${target.label.slice(0, 28)}`,
      params: {
        condition_type: condType,
        condition_value: condValue,
        text_contains: condValue,
      },
      if_found_target: "__next__",
      else_target: "__complete__",
      ai_enabled: false,
    };
  }

  const selectorParams: Record<string, string> = {};
  if (target.source === "ui_tree" && shortId) {
    selectorParams.resource_id = shortId;
    if (target.text) {
      selectorParams.target_text = target.text;
    }
  } else if (target.source === "ocr") {
    selectorParams.ocr_contains = textVal;
  } else {
    selectorParams.target_text = textVal;
  }

  if (mode === "type") {
    return {
      block_id: `b${blockNumber}_inspected_type_${suffix}`,
      kind: "atomic_step",
      atomic_action: "human_type",
      title: `⌨️ Ввод: ${target.label.slice(0, 26)}`,
      params: {
        ...selectorParams,
        text: "PhoneFarm",
      },
    };
  }

  return {
    block_id: `b${blockNumber}_inspected_tap_${suffix}`,
    kind: "atomic_step",
    atomic_action: "human_tap",
    title: `👆 Тап: ${target.label.slice(0, 28)}`,
    params: selectorParams,
  };
}

export function buildCanvasBlockFromActionPreset(
  dto: StoredActionPresetDto,
  blockNumber: number
): PipelineBlock {
  const suffix = Date.now().toString().slice(-3);
  const rawParams = dto.preset.params ?? {};
  const selectorParams: Record<string, string> = {};
  if (typeof rawParams.resource_id === "string" && rawParams.resource_id.trim()) {
    selectorParams.resource_id = rawParams.resource_id.trim();
  }
  if (typeof rawParams.target_text === "string" && rawParams.target_text.trim()) {
    selectorParams.target_text = rawParams.target_text.trim();
  }

  if (dto.kind === "operator_gate") {
    return {
      block_id: `b${blockNumber}_preset_gate_${suffix}`,
      kind: "operator_pause",
      title: dto.title_ru,
      params: {
        message:
          typeof rawParams.message === "string" && rawParams.message.trim()
            ? rawParams.message.trim()
            : dto.title_ru,
      },
    };
  }

  if (dto.kind === "focus_and_type") {
    return {
      block_id: `b${blockNumber}_preset_type_${suffix}`,
      kind: "atomic_step",
      atomic_action: "human_type",
      title: dto.title_ru,
      params: {
        ...selectorParams,
        target_text: selectorParams.target_text ?? dto.intent,
        text: typeof rawParams.text === "string" ? rawParams.text : "PhoneFarm",
      },
    };
  }

  if (dto.kind === "scroll_and_scan") {
    return {
      block_id: `b${blockNumber}_preset_scroll_${suffix}`,
      kind: "atomic_step",
      atomic_action: "scroll_to_element",
      title: dto.title_ru,
      params: {
        ...selectorParams,
        target_text: selectorParams.target_text ?? dto.title_ru,
      },
    };
  }

  if (dto.kind === "inspect_snapshot" || dto.kind === "wait_page_ready") {
    return {
      block_id: `b${blockNumber}_preset_assert_${suffix}`,
      kind: "atomic_step",
      atomic_action: "assert_element",
      title: dto.title_ru,
      params: {
        ...selectorParams,
        target_text: selectorParams.target_text ?? "OK",
      },
    };
  }

  return {
    block_id: `b${blockNumber}_preset_tap_${suffix}`,
    kind: "atomic_step",
    atomic_action: "human_tap",
    title: dto.title_ru,
    params: {
      ...selectorParams,
      target_text:
        selectorParams.target_text ??
        (dto.kind === "open_navigation_drawer" ? "☰" : dto.title_ru),
    },
  };
}
