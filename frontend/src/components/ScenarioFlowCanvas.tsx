import React, { useEffect, useMemo, useRef, useState } from "react";
import type {
  AiDecisionRecord,
  BlockFaultPolicy,
  ChatRequestedMode,
  ConditionKind,
  ExecutionModulesSnapshot,
  GraphOrientation,
  IncidentDecisionAction,
  NodePositionMap,
  PipelineBlock,
  RunState,
  ScenarioChatMessageDto,
  ScenarioCoachAdvice,
  ScenarioGraphDto,
  ScenarioPresetSpec,
  ScenarioSummary,
  ServiceActionSpec,
  ServiceDocSummaryDto,
  ServiceMapSummaryDto,
  ServiceSpec,
  SessionPolicyKind,
  StepTransitionRecord,
  StoredActionPresetDto,
} from "../types/protocol";
import {
  computeScenarioGraphLayout,
  edgeStrokeColor,
  type PositionedGraphNode,
} from "../utils/scenarioGraphLayout";
import {
  ScenarioChatPopover,
  type ScenarioChatSubmitOptions,
} from "./ScenarioChatPopover";
import { generateFreshUniqueEmail } from "./ScratchScenarioBuilder";

const VARIABLE_LABELS_RU: Record<string, string> = {
  signup_url: "URL регистрации",
  login_url: "URL входа",
  logout_url: "URL выхода",
  query: "Поисковый запрос",
  note_text: "Текст заметки",
  account_name: "Имя аккаунта",
  email: "Email",
  google_email: "Email Google",
  google_password: "Пароль Google",
  first_name: "Имя",
  last_name: "Фамилия",
  password: "Пароль",
  address: "Адрес",
  state: "Регион",
  city: "Город",
  zipcode: "Индекс",
  mobile_number: "Телефон",
  demo_input_text: "Текст поля",
  favorite_color: "Опция формы",
  section_title: "Раздел Настроек",
  expected_text: "Проверочный текст",
};

const CONDITION_TYPE_LABELS: Array<{ value: ConditionKind; label: string }> = [
  { value: "text_contains", label: "Текст на экране содержит" },
  { value: "text_not_contains", label: "Текста НЕТ на экране" },
  { value: "resource_id_exists", label: "Элемент resource_id присутствует" },
  { value: "package_is", label: "Открыто приложение (package)" },
  { value: "ocr_text_contains", label: "OCR-текст на кадре содержит" },
  { value: "ai_context_check", label: "Проверка экрана через AI по критерию" },
];

interface Props {
  scenarios: ScenarioSummary[];
  selectedScenarioId: string;
  onSelectScenario: (id: string) => void;
  services: ServiceSpec[];
  presets: ScenarioPresetSpec[];
  actionPresets?: StoredActionPresetDto[];
  serviceMaps?: ServiceMapSummaryDto[];
  serviceDocs?: ServiceDocSummaryDto[];
  onApplyActionPreset?: (preset: StoredActionPresetDto) => void;
  onCompileLinearScenario?: (serviceKey: string) => void;
  graph: ScenarioGraphDto;
  blocks: PipelineBlock[];
  onChangeBlocks: (nextBlocks: PipelineBlock[]) => void;
  variables: Record<string, string>;
  onChangeLegacyVariable: (key: string, value: string) => void;
  aiModules: ExecutionModulesSnapshot | null;
  onEnsureGraphFsm?: () => void;
  activeRun: RunState | null;
  hasDevice: boolean;
  onStartRun: () => void;
  onPauseRun: () => void;
  onResolveRun: (decision: IncidentDecisionAction, note: string) => void;
  onPersistOverride?: (runId: string, overrideId: string) => void;
  onRollbackOverride?: (runId: string, overrideId: string) => void;
  onStopRun: () => void;
  onResetDevice: () => void;
  onOpenSettings: (tab?: "execution" | "ai") => void;
  addModuleOpen: boolean;
  onSetAddModuleOpen: (open: boolean) => void;
  aiGeneratorOpen: boolean;
  onSetAiGeneratorOpen: (open: boolean) => void;
  onGenerateWithAi: (prompt: string, presetId?: string | null) => Promise<void>;
  chatSessionId?: string | null;
  chatMessages?: ScenarioChatMessageDto[];
  chatMode?: ChatRequestedMode;
  onChangeChatMode?: (mode: ChatRequestedMode) => void;
  onNewChatSession?: () => void;
  onSubmitChat?: (opts: ScenarioChatSubmitOptions) => Promise<void>;
  aiGenerating: boolean;
  aiSummaryNotice: string | null;
  coachOpen?: boolean;
  onSetCoachOpen?: (open: boolean) => void;
  coachLoading?: boolean;
  coachAdvice?: ScenarioCoachAdvice | null;
  onRequestAiCoach?: () => void;
}

function drawRoundedRect(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  w: number,
  h: number,
  r: number
) {
  const radius = Math.min(r, w / 2, h / 2);
  ctx.beginPath();
  ctx.moveTo(x + radius, y);
  ctx.lineTo(x + w - radius, y);
  ctx.quadraticCurveTo(x + w, y, x + w, y + radius);
  ctx.lineTo(x + w, y + h - radius);
  ctx.quadraticCurveTo(x + w, y + h, x + w - radius, y + h);
  ctx.lineTo(x + radius, y + h);
  ctx.quadraticCurveTo(x, y + h, x, y + h - radius);
  ctx.lineTo(x, y + radius);
  ctx.quadraticCurveTo(x, y, x + radius, y);
  ctx.closePath();
}

function truncateText(text: string, maxChars: number): string {
  if (text.length <= maxChars) return text;
  return `${text.slice(0, Math.max(1, maxChars - 1))}…`;
}

export const ScenarioFlowCanvas: React.FC<Props> = ({
  scenarios,
  selectedScenarioId,
  onSelectScenario,
  services,
  presets,
  actionPresets = [],
  serviceMaps = [],
  serviceDocs = [],
  onApplyActionPreset,
  onCompileLinearScenario,
  graph,
  blocks,
  onChangeBlocks,
  variables,
  onChangeLegacyVariable,
  aiModules,
  onEnsureGraphFsm,
  activeRun,
  hasDevice,
  onStartRun,
  onPauseRun,
  onResolveRun,
  onPersistOverride,
  onRollbackOverride,
  onStopRun,
  onResetDevice,
  onOpenSettings,
  addModuleOpen,
  onSetAddModuleOpen,
  aiGeneratorOpen,
  onSetAiGeneratorOpen,
  onGenerateWithAi,
  chatSessionId = null,
  chatMessages = [],
  chatMode = "auto",
  onChangeChatMode,
  onNewChatSession,
  onSubmitChat,
  aiGenerating,
  aiSummaryNotice,
  coachOpen = false,
  onSetCoachOpen,
  coachLoading = false,
  coachAdvice = null,
  onRequestAiCoach,
}) => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const wrapperRef = useRef<HTMLDivElement | null>(null);

  const [orientation, setOrientation] = useState<GraphOrientation>("horizontal");
  const [positionOverrides, setPositionOverrides] = useState<NodePositionMap>({});
  const [viewportSize, setViewportSize] = useState<{ width: number; height: number }>({
    width: 920,
    height: 580,
  });
  const [zoom, setZoom] = useState<number>(0.88);
  const [pan, setPan] = useState<{ x: number; y: number }>({ x: 34, y: 46 });
  const [autoFollow, setAutoFollow] = useState<boolean>(true);
  const [userDisabledAutoFollow, setUserDisabledAutoFollow] = useState<boolean>(false);

  const [visualResetRunId, setVisualResetRunId] = useState<string | null>(null);

  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [selectedBlockId, setSelectedBlockId] = useState<string | null>(null);
  const [showLegacyVarsPopover, setShowLegacyVarsPopover] = useState<boolean>(false);
  const [revealedSecrets, setRevealedSecrets] = useState<Record<string, boolean>>({});

  const [paletteServiceId, setPaletteServiceId] = useState<string>("adaptive_web_login");
  const [paletteActionId, setPaletteActionId] = useState<string>("adaptive_login");

  const dragRef = useRef<{
    mode: "none" | "pan" | "node";
    moved: boolean;
    nodeId: string | null;
    startX: number;
    startY: number;
    origX: number;
    origY: number;
  }>({
    mode: "none",
    moved: false,
    nodeId: null,
    startX: 0,
    startY: 0,
    origX: 0,
    origY: 0,
  });

  const lastRunIdRef = useRef<string | null>(null);
  const prevScenarioIdRef = useRef<string>("");

  useEffect(() => {
    const wrap = wrapperRef.current;
    if (!wrap) return;
    const syncSize = () => {
      const nextW = wrap.clientWidth || 920;
      const nextH = wrap.clientHeight || 580;
      setViewportSize((prev) =>
        prev.width === nextW && prev.height === nextH
          ? prev
          : { width: nextW, height: nextH }
      );
    };
    syncSize();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => syncSize());
    observer.observe(wrap);
    return () => observer.disconnect();
  }, []);

  const layout = useMemo(
    () =>
      computeScenarioGraphLayout(graph, {
        orientation,
        positionOverrides,
      }),
    [graph, orientation, positionOverrides]
  );

  const runStatus = activeRun?.status;
  const isRunActive =
    runStatus === "running" ||
    runStatus === "paused" ||
    runStatus === "paused_operator";
  const isRunPaused = runStatus === "paused" || runStatus === "paused_operator";
  const isTerminalResettable =
    runStatus === "completed" || runStatus === "stopped";
  const isVisuallyReset =
    !activeRun || (isTerminalResettable && visualResetRunId === activeRun.run_id);

  useEffect(() => {
    if (!activeRun || !isTerminalResettable) {
      return;
    }
    if (visualResetRunId === activeRun.run_id) {
      return;
    }
    const timer = window.setTimeout(() => {
      setVisualResetRunId(activeRun.run_id);
    }, 1500);
    return () => window.clearTimeout(timer);
  }, [activeRun?.run_id, activeRun?.status, isTerminalResettable, visualResetRunId]);

  const transitions: StepTransitionRecord[] = isVisuallyReset
    ? []
    : activeRun?.transitions ?? [];
  const aiDecisions: AiDecisionRecord[] = activeRun?.ai_decisions ?? [];
  const configOverrides = activeRun?.config_overrides ?? [];
  const verificationReport = activeRun?.verification_report ?? null;

  const effectiveTier =
    activeRun?.active_tier ??
    (isRunPaused ? "tier3_operator" : "tier1_algorithm");
  const tierLabelRu =
    effectiveTier === "tier3_operator"
      ? "👤 Ур.3 Оператор"
      : effectiveTier === "tier2_ai"
        ? "🧠 Ур.2 Алгоритм + AI"
        : "⚡ Ур.1 Алгоритм";

  const currentStepId = isVisuallyReset
    ? null
    : activeRun?.status === "completed"
      ? "__complete__"
      : activeRun?.current_step_id ?? null;

  const canvasRunVisual = isVisuallyReset
    ? "idle"
    : isRunPaused
      ? "paused"
      : activeRun?.status ?? "idle";

  const traversedEdgePairs = useMemo(() => {
    const set = new Set<string>();
    if (isVisuallyReset) return set;
    for (const tr of transitions) {
      set.add(`${tr.from_step_id}->${tr.to_step_id}:${tr.transition_kind}`);
      set.add(`${tr.from_step_id}->${tr.to_step_id}`);
    }
    return set;
  }, [transitions, isVisuallyReset]);

  const completedNodes = useMemo(() => {
    const set = new Set<string>();
    if (isVisuallyReset) return set;
    for (const tr of transitions) {
      set.add(tr.from_step_id);
      if (tr.to_step_id === "__complete__") {
        set.add("__complete__");
      }
    }
    if (activeRun?.status === "completed") {
      set.add("__complete__");
    }
    return set;
  }, [transitions, activeRun?.status, isVisuallyReset]);

  const latestDecisionByStep = useMemo(() => {
    const map = new Map<string, AiDecisionRecord>();
    if (isVisuallyReset) return map;
    for (const dec of aiDecisions) {
      map.set(dec.step_id, dec);
    }
    return map;
  }, [aiDecisions, isVisuallyReset]);

  const serviceIconById = useMemo(() => {
    const map = new Map<string, string>();
    for (const s of services) {
      map.set(s.id, s.icon);
    }
    return map;
  }, [services]);

  const fitAndResetLayout = () => {
    setPositionOverrides({});
    const wrap = wrapperRef.current;
    const viewW = wrap?.clientWidth || viewportSize.width || 920;
    const viewH = wrap?.clientHeight || viewportSize.height || 580;
    const scaleX = (viewW - 56) / Math.max(360, layout.totalWidth);
    const scaleY = (viewH - 110) / Math.max(260, layout.totalHeight);
    const bestScale = Math.min(1.05, Math.max(0.42, Math.min(scaleX, scaleY)));
    const nextX = Math.max(20, Math.round((viewW - layout.totalWidth * bestScale) / 2));
    const nextY = Math.max(36, Math.round((viewH - layout.totalHeight * bestScale) / 2));
    setZoom(Number(bestScale.toFixed(2)));
    setPan({ x: nextX, y: nextY });
  };

  useEffect(() => {
    const prevId = prevScenarioIdRef.current;
    prevScenarioIdRef.current = selectedScenarioId;
    const switchedBetweenLoadedScenarios =
      Boolean(prevId) && Boolean(selectedScenarioId) && prevId !== selectedScenarioId;
    if (switchedBetweenLoadedScenarios) {
      setPositionOverrides({});
      setSelectedNodeId(null);
      setSelectedBlockId(null);
      if (activeRun && isTerminalResettable) {
        setVisualResetRunId(activeRun.run_id);
      }
    }
    const wrap = wrapperRef.current;
    const viewW = wrap?.clientWidth || 920;
    const viewH = wrap?.clientHeight || 580;
    const scaleX = (viewW - 60) / Math.max(360, layout.totalWidth);
    const scaleY = (viewH - 120) / Math.max(260, layout.totalHeight);
    const bestScale = Math.min(0.96, Math.max(0.48, Math.min(scaleX, scaleY)));
    setZoom(Number(bestScale.toFixed(2)));
    setPan({
      x: 32,
      y: Math.max(38, Math.round((viewH - layout.totalHeight * bestScale) / 2)),
    });
  }, [selectedScenarioId, orientation]);

  useEffect(() => {
    if (!activeRun) return;
    if (activeRun.run_id !== lastRunIdRef.current) {
      lastRunIdRef.current = activeRun.run_id;
      setVisualResetRunId(null);
      if (!userDisabledAutoFollow) {
        setAutoFollow(true);
      }
    }
  }, [activeRun, userDisabledAutoFollow]);

  useEffect(() => {
    if (!autoFollow || !currentStepId) return;
    const activeNode = layout.nodes.find((n) => n.id === currentStepId);
    if (!activeNode) return;
    const wrap = wrapperRef.current;
    const viewW = wrap?.clientWidth || viewportSize.width || 920;
    const viewH = wrap?.clientHeight || viewportSize.height || 580;
    const targetPanX = Math.round(
      viewW / 2 - (activeNode.x + activeNode.width / 2) * zoom
    );
    const targetPanY = Math.round(
      viewH / 2 - (activeNode.y + activeNode.height / 2) * zoom
    );
    setPan((prev) =>
      prev.x === targetPanX && prev.y === targetPanY
        ? prev
        : { x: targetPanX, y: targetPanY }
    );
  }, [
    autoFollow,
    currentStepId,
    layout.nodes,
    zoom,
    viewportSize.width,
    viewportSize.height,
  ]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const wrap = wrapperRef.current;
    const cssWidth = Math.max(380, wrap?.clientWidth || viewportSize.width || 920);
    const cssHeight = Math.max(360, wrap?.clientHeight || viewportSize.height || 580);
    const dpr = typeof window !== "undefined" ? window.devicePixelRatio || 1 : 1;

    canvas.width = Math.floor(cssWidth * dpr);
    canvas.height = Math.floor(cssHeight * dpr);
    canvas.style.width = `${cssWidth}px`;
    canvas.style.height = `${cssHeight}px`;

    ctx.save();
    ctx.scale(dpr, dpr);

    ctx.fillStyle = "#0b0f1d";
    ctx.fillRect(0, 0, cssWidth, cssHeight);

    const gridStep = Math.max(18, Math.round(24 * zoom));
    const offsetX = ((pan.x % gridStep) + gridStep) % gridStep;
    const offsetY = ((pan.y % gridStep) + gridStep) % gridStep;
    ctx.fillStyle = "rgba(148, 163, 184, 0.16)";
    for (let gx = offsetX; gx < cssWidth; gx += gridStep) {
      for (let gy = offsetY; gy < cssHeight; gy += gridStep) {
        ctx.fillRect(gx, gy, 1.6, 1.6);
      }
    }

    ctx.translate(pan.x, pan.y);
    ctx.scale(zoom, zoom);

    for (const grp of layout.blockContainers) {
      const isBlkSelected = selectedBlockId === grp.block_id;
      drawRoundedRect(ctx, grp.x, grp.y, grp.width, grp.height, 20);
      ctx.fillStyle = grp.has_ai_branch
        ? "rgba(126, 34, 206, 0.10)"
        : "rgba(37, 99, 235, 0.09)";
      ctx.fill();
      ctx.lineWidth = isBlkSelected ? 2.2 : 1.3;
      ctx.setLineDash(isBlkSelected ? [] : [8, 6]);
      ctx.strokeStyle = isBlkSelected
        ? "#a855f7"
        : grp.has_ai_branch
          ? "rgba(192, 132, 252, 0.38)"
          : "rgba(96, 165, 250, 0.30)";
      ctx.stroke();
      ctx.setLineDash([]);

      ctx.fillStyle = grp.has_ai_branch ? "#e9d5ff" : "#bfdbfe";
      ctx.font = "600 12px Inter, system-ui, sans-serif";
      ctx.textAlign = "left";
      ctx.textBaseline = "alphabetic";
      ctx.fillText(truncateText(grp.block_title, 52), grp.x + 16, grp.y + 20);
    }

    for (const edge of layout.edges) {
      const exactKey = `${edge.from_step_id}->${edge.to_step_id}:${edge.kind}`;
      const pairKey = `${edge.from_step_id}->${edge.to_step_id}`;
      const isTraversed =
        traversedEdgePairs.has(exactKey) ||
        (edge.kind !== "ai_fallback" &&
          edge.kind !== "ai_branch" &&
          traversedEdgePairs.has(pairKey));

      const color = edgeStrokeColor(edge.kind, isTraversed);
      ctx.save();
      ctx.beginPath();
      ctx.moveTo(edge.startX, edge.startY);
      ctx.bezierCurveTo(
        edge.cp1X,
        edge.cp1Y,
        edge.cp2X,
        edge.cp2Y,
        edge.endX,
        edge.endY
      );
      if (edge.kind === "ai_fallback" && !isTraversed) {
        ctx.setLineDash([6, 5]);
      }
      ctx.strokeStyle = color;
      ctx.lineWidth = isTraversed ? 3.8 : edge.kind === "linear" ? 2.2 : 2.6;
      if (isTraversed) {
        ctx.shadowColor = "rgba(16, 185, 129, 0.55)";
        ctx.shadowBlur = 10;
      }
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.shadowBlur = 0;

      ctx.fillStyle = color;
      ctx.beginPath();
      ctx.arc(edge.startX, edge.startY, 3.5, 0, Math.PI * 2);
      ctx.fill();

      const angle = Math.atan2(edge.endY - edge.cp2Y, edge.endX - edge.cp2X);
      const arrowLen = isTraversed ? 11 : 9;
      ctx.beginPath();
      ctx.moveTo(edge.endX, edge.endY);
      ctx.lineTo(
        edge.endX - arrowLen * Math.cos(angle - Math.PI / 6),
        edge.endY - arrowLen * Math.sin(angle - Math.PI / 6)
      );
      ctx.lineTo(
        edge.endX - arrowLen * Math.cos(angle + Math.PI / 6),
        edge.endY - arrowLen * Math.sin(angle + Math.PI / 6)
      );
      ctx.closePath();
      ctx.fill();

      if (edge.label) {
        const prefix = isTraversed ? "✓ " : "";
        const lbl = truncateText(`${prefix}${edge.label}`, 34);
        ctx.font = "600 11px Inter, system-ui, sans-serif";
        const textW = ctx.measureText(lbl).width;
        const pillW = textW + 16;
        const pillH = 21;
        drawRoundedRect(
          ctx,
          edge.labelX - pillW / 2,
          edge.labelY - pillH / 2,
          pillW,
          pillH,
          10
        );
        ctx.fillStyle = isTraversed ? "#064e3b" : "rgba(15, 23, 42, 0.94)";
        ctx.fill();
        ctx.lineWidth = 1.2;
        ctx.strokeStyle = color;
        ctx.stroke();

        ctx.fillStyle = isTraversed ? "#a7f3d0" : "#f1f5f9";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(lbl, edge.labelX, edge.labelY + 0.5);
      }
      ctx.restore();
    }

    const aiEffective = Boolean(aiModules?.effective_ai_branching);
    const aiModelLabel = aiModules?.ai_model || "grok-4.7";

    for (const node of layout.nodes) {
      const isCurrent = currentStepId === node.id;
      const isDone = completedNodes.has(node.id);
      const isSelected =
        selectedNodeId === node.id ||
        (selectedNodeId === null &&
          Boolean(selectedBlockId) &&
          node.block_id === selectedBlockId);
      const isPausedHere =
        !isVisuallyReset && isCurrent && activeRun?.status === "paused_operator";
      const isFailedHere =
        !isVisuallyReset && isCurrent && activeRun?.status === "failed";
      const aiDec = latestDecisionByStep.get(node.id);

      let bg = "#131b2e";
      let border = "#334155";
      let orbColor = "#3b82f6";
      let orbIcon = serviceIconById.get(node.service_id) || "⚡";

      if (node.kind === "ai_branch") {
        bg = "#1e1238";
        border = "#a855f7";
        orbColor = "#9333ea";
        orbIcon = "🤖";
      } else if (node.kind === "branch") {
        bg = "#241b0c";
        border = "#f59e0b";
        orbColor = "#d97706";
        orbIcon = "🔀";
      } else if (node.kind === "pause") {
        bg = "#261d0a";
        border = "#eab308";
        orbColor = "#ca8a04";
        orbIcon = "👤";
      } else if (node.kind === "terminal") {
        bg = "#0d221f";
        border = "#14b8a6";
        orbColor = "#0d9488";
        orbIcon = "🏁";
      }

      if (isDone) border = "#10b981";
      if (isPausedHere) border = "#f59e0b";
      if (isFailedHere) border = "#ef4444";
      if (isCurrent && !isPausedHere && !isFailedHere) {
        border = node.id === "__complete__" ? "#10b981" : "#38bdf8";
      }

      ctx.save();
      if (isCurrent || isSelected) {
        ctx.shadowColor = isFailedHere
          ? "rgba(239, 68, 68, 0.55)"
          : isPausedHere
            ? "rgba(245, 158, 11, 0.55)"
            : isCurrent
              ? "rgba(56, 189, 248, 0.65)"
              : "rgba(168, 85, 247, 0.50)";
        ctx.shadowBlur = 18;
      }

      drawRoundedRect(ctx, node.x, node.y, node.width, node.height, 16);
      ctx.fillStyle = bg;
      ctx.fill();
      ctx.lineWidth = isCurrent || isSelected ? 2.6 : 1.6;
      ctx.strokeStyle = border;
      ctx.stroke();
      ctx.shadowBlur = 0;

      const orbX = node.x + 26;
      const orbY = node.y + node.height / 2;
      ctx.beginPath();
      ctx.arc(orbX, orbY, 17, 0, Math.PI * 2);
      ctx.fillStyle = isDone ? "#059669" : orbColor;
      ctx.fill();
      ctx.lineWidth = 2;
      ctx.strokeStyle = "rgba(255, 255, 255, 0.22)";
      ctx.stroke();

      ctx.font = "15px Inter, system-ui, sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillStyle = "#ffffff";
      ctx.fillText(isDone ? "✓" : orbIcon, orbX, orbY + 1);

      ctx.textAlign = "left";
      ctx.textBaseline = "alphabetic";
      ctx.font = "700 10.5px Inter, system-ui, sans-serif";
      ctx.fillStyle = isDone
        ? "#6ee7b7"
        : isCurrent
          ? "#7dd3fc"
          : "#94a3b8";
      const statusTag = isFailedHere
        ? "✕ ОШИБКА"
        : isPausedHere
          ? "⏸ ПАУЗА ОПЕРАТОРА"
          : isCurrent && node.id !== "__complete__"
            ? `▶ ВЫПОЛНЯЕТСЯ (#${node.index})`
            : isDone
              ? `✓ ГОТОВО (#${node.index})`
              : `МОДУЛЬ #${node.index}`;
      ctx.fillText(statusTag, node.x + 52, node.y + 21);

      if (node.kind === "ai_branch") {
        const aiTag = aiEffective ? aiModelLabel : "Резерв UI";
        ctx.font = "600 10px Inter, system-ui, sans-serif";
        const bw = ctx.measureText(aiTag).width + 12;
        drawRoundedRect(ctx, node.x + node.width - bw - 8, node.y + 7, bw, 17, 8);
        ctx.fillStyle = aiEffective
          ? "rgba(147, 51, 234, 0.36)"
          : "rgba(217, 119, 6, 0.28)";
        ctx.fill();
        ctx.fillStyle = "#f3e8ff";
        ctx.fillText(aiTag, node.x + node.width - bw - 2, node.y + 19);
      }

      ctx.font = "600 12.5px Inter, system-ui, sans-serif";
      ctx.fillStyle = "#f8fafc";
      ctx.fillText(truncateText(node.title, 26), node.x + 52, node.y + 44);

      ctx.font = "400 11px Inter, system-ui, sans-serif";
      ctx.fillStyle = "#94a3b8";
      ctx.fillText(truncateText(node.summary_ru, 29), node.x + 52, node.y + 65);

      if (aiDec) {
        const calloutW = 248;
        const calloutH = 54;
        const calloutX = node.x;
        const calloutY = node.y - calloutH - 10;
        drawRoundedRect(ctx, calloutX, calloutY, calloutW, calloutH, 11);
        ctx.fillStyle = aiDec.used_ai
          ? "rgba(76, 29, 149, 0.95)"
          : "rgba(30, 41, 59, 0.95)";
        ctx.fill();
        ctx.lineWidth = 1.5;
        ctx.strokeStyle = aiDec.used_ai ? "#c084fc" : "#38bdf8";
        ctx.stroke();

        ctx.font = "700 10.5px Inter, system-ui, sans-serif";
        ctx.fillStyle = "#f3e8ff";
        const lat = aiDec.latency_ms !== null ? ` (${aiDec.latency_ms} мс)` : "";
        const head = aiDec.used_ai
          ? `🧠 ${aiDec.ai_model}: ${aiDec.chosen_branch ?? aiDec.action ?? "OK"}${lat}`
          : "🛡️ Защитный контур САР";
        ctx.fillText(truncateText(head, 34), calloutX + 10, calloutY + 18);

        ctx.font = "400 10.5px Inter, system-ui, sans-serif";
        ctx.fillStyle = "#e2e8f0";
        ctx.fillText(truncateText(aiDec.reason, 36), calloutX + 10, calloutY + 37);
      }

      ctx.restore();
    }

    ctx.restore();
  }, [
    layout,
    zoom,
    pan,
    viewportSize.width,
    viewportSize.height,
    currentStepId,
    completedNodes,
    traversedEdgePairs,
    selectedNodeId,
    selectedBlockId,
    aiModules,
    activeRun?.status,
    isVisuallyReset,
    latestDecisionByStep,
    serviceIconById,
  ]);

  const toWorldCoords = (clientX: number, clientY: number) => {
    const rect = canvasRef.current?.getBoundingClientRect();
    if (!rect) return { x: 0, y: 0 };
    return {
      x: (clientX - rect.left - pan.x) / zoom,
      y: (clientY - rect.top - pan.y) / zoom,
    };
  };

  const handleMouseDown = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const world = toWorldCoords(e.clientX, e.clientY);
    let hitNode: PositionedGraphNode | null = null;
    for (let i = layout.nodes.length - 1; i >= 0; i -= 1) {
      const n = layout.nodes[i]!;
      if (
        world.x >= n.x &&
        world.x <= n.x + n.width &&
        world.y >= n.y &&
        world.y <= n.y + n.height
      ) {
        hitNode = n;
        break;
      }
    }

    if (hitNode) {
      dragRef.current = {
        mode: "node",
        moved: false,
        nodeId: hitNode.id,
        startX: e.clientX,
        startY: e.clientY,
        origX: hitNode.x,
        origY: hitNode.y,
      };
    } else {
      dragRef.current = {
        mode: "pan",
        moved: false,
        nodeId: null,
        startX: e.clientX,
        startY: e.clientY,
        origX: pan.x,
        origY: pan.y,
      };
    }
  };

  const handleMouseMove = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const st = dragRef.current;
    if (st.mode === "none") return;
    const dx = e.clientX - st.startX;
    const dy = e.clientY - st.startY;
    if (Math.abs(dx) > 4 || Math.abs(dy) > 4) {
      st.moved = true;
    }

    if (st.mode === "node" && st.nodeId && st.moved) {
      const nextX = Math.round(st.origX + dx / zoom);
      const nextY = Math.round(st.origY + dy / zoom);
      const targetId = st.nodeId;
      setPositionOverrides((prev) => ({
        ...prev,
        [targetId]: { x: nextX, y: nextY },
      }));
    } else if (st.mode === "pan" && st.moved) {
      if (isRunActive) {
        setAutoFollow(false);
      }
      setPan({
        x: Math.round(st.origX + dx),
        y: Math.round(st.origY + dy),
      });
    }
  };

  const handleMouseUp = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const st = dragRef.current;
    const wasMoved = st.moved;
    const mode = st.mode;
    const clickedNodeId = st.nodeId;
    dragRef.current.mode = "none";

    if (wasMoved) return;

    if (mode === "node" && clickedNodeId) {
      const node = graph.nodes.find((n) => n.id === clickedNodeId) ?? null;
      setSelectedNodeId(clickedNodeId);
      setSelectedBlockId(node?.block_id || null);
      setShowLegacyVarsPopover(false);
    } else {
      const world = toWorldCoords(e.clientX, e.clientY);
      const hitBlk = layout.blockContainers.find(
        (b) =>
          world.x >= b.x &&
          world.x <= b.x + b.width &&
          world.y >= b.y &&
          world.y <= b.y + b.height
      );
      if (hitBlk) {
        setSelectedBlockId(hitBlk.block_id);
        setSelectedNodeId(hitBlk.step_ids[0] ?? null);
      } else {
        setSelectedNodeId(null);
        setSelectedBlockId(null);
      }
    }
  };

  const handleWheel = (e: React.WheelEvent<HTMLCanvasElement>) => {
    e.preventDefault();
    const delta = e.deltaY < 0 ? 0.08 : -0.08;
    setZoom((z) => Math.min(1.55, Math.max(0.4, Number((z + delta).toFixed(2)))));
  };

  const selectedNode = useMemo(
    () => graph.nodes.find((n) => n.id === selectedNodeId) ?? null,
    [graph.nodes, selectedNodeId]
  );

  const activeBlockIndex = useMemo(() => {
    const targetBlkId = selectedBlockId || selectedNode?.block_id || "";
    if (!targetBlkId) return -1;
    return blocks.findIndex((b) => b.block_id === targetBlkId);
  }, [blocks, selectedBlockId, selectedNode]);

  const activeBlock = activeBlockIndex >= 0 ? blocks[activeBlockIndex]! : null;
  const activeBlockService = useMemo(
    () => services.find((s) => s.id === activeBlock?.service_id) ?? null,
    [services, activeBlock]
  );
  const activeBlockAction = useMemo(
    () =>
      activeBlockService?.actions.find((a) => a.id === activeBlock?.action_id) ??
      null,
    [activeBlockService, activeBlock]
  );

  const markCanvasIdleOnEdit = () => {
    if (activeRun && isTerminalResettable) {
      setVisualResetRunId(activeRun.run_id);
    }
  };

  const updateBlockAt = (idx: number, patch: Partial<PipelineBlock>) => {
    markCanvasIdleOnEdit();
    const next = blocks.map((b, i) => (i === idx ? { ...b, ...patch } : b));
    onChangeBlocks(next);
  };

  const moveBlock = (idx: number, delta: -1 | 1) => {
    const target = idx + delta;
    if (target < 0 || target >= blocks.length) return;
    markCanvasIdleOnEdit();
    const copy = [...blocks];
    const [item] = copy.splice(idx, 1);
    if (!item) return;
    copy.splice(target, 0, item);
    onChangeBlocks(copy);
  };

  const removeBlock = (idx: number) => {
    if (blocks.length <= 1) return;
    markCanvasIdleOnEdit();
    const removedId = blocks[idx]?.block_id;
    onChangeBlocks(blocks.filter((_, i) => i !== idx));
    if (removedId === selectedBlockId) {
      setSelectedBlockId(null);
      setSelectedNodeId(null);
    }
  };

  const activePaletteService =
    services.find((s) => s.id === paletteServiceId) ?? services[0] ?? null;
  const activePaletteAction: ServiceActionSpec | null =
    activePaletteService?.actions.find((a) => a.id === paletteActionId) ??
    activePaletteService?.actions[0] ??
    null;

  const handleAddServiceModule = () => {
    if (!activePaletteService || !activePaletteAction) return;
    markCanvasIdleOnEdit();
    const defaults: Record<string, string> = {};
    for (const p of activePaletteAction.parameters) {
      defaults[p.key] =
        activePaletteAction.id === "register" && p.key === "email"
          ? generateFreshUniqueEmail()
          : p.default_value;
    }
    const newId = `b${blocks.length + 1}_${activePaletteService.id}_${activePaletteAction.id}_${Date.now().toString().slice(-3)}`;
    const newBlk: PipelineBlock = {
      block_id: newId,
      kind: "service_action",
      service_id: activePaletteService.id,
      action_id: activePaletteAction.id,
      session_policy: activePaletteAction.default_session_policy ?? "relogin",
      fault_policy:
        activePaletteService.id === "adaptive_web_login"
          ? "isolate_and_continue"
          : "stop_on_error",
      ai_enabled: activePaletteAction.supports_ai_branch,
      params: defaults,
    };
    onChangeBlocks([...blocks, newBlk]);
    setSelectedBlockId(newId);
    onSetAddModuleOpen(false);
  };

  const handleAddControlModule = (
    kind: "ai_branch" | "condition_branch" | "operator_pause"
  ) => {
    markCanvasIdleOnEdit();
    const suffix = Date.now().toString().slice(-3);
    let newBlk: PipelineBlock;
    if (kind === "ai_branch") {
      onEnsureGraphFsm?.();
      newBlk = {
        block_id: `b${blocks.length + 1}_ai_${suffix}`,
        kind: "ai_branch",
        title: "🤖 AI-Развилка: Проверка экрана",
        goal: "Проверь экран смартфона: если цель достигнута — выбери continue_next; иначе finish_now.",
        branches: { continue_next: "__next__", finish_now: "__complete__" },
        branch_labels: {
          continue_next: "🤖 AI: Идти дальше",
          finish_now: "🤖 AI: Завершить",
        },
        fallback_target: "__next__",
      };
    } else if (kind === "condition_branch") {
      onEnsureGraphFsm?.();
      newBlk = {
        block_id: `b${blocks.length + 1}_cond_${suffix}`,
        kind: "condition_branch",
        title: "🟠 Условие: Проверка экрана",
        params: {
          condition_type: "text_contains",
          condition_value: "Logged in as",
          text_contains: "Logged in as",
        },
        if_found_target: "__next__",
        else_target: "__complete__",
        ai_enabled: false,
      };
    } else {
      newBlk = {
        block_id: `b${blocks.length + 1}_pause_${suffix}`,
        kind: "operator_pause",
        title: "👤 Пауза оператора (ручная проверка)",
        params: {
          message:
            "Выполните ручную проверку на экране смартфона и нажмите «Продолжить».",
        },
      };
    }
    onChangeBlocks([...blocks, newBlk]);
    setSelectedBlockId(newBlk.block_id);
    onSetAddModuleOpen(false);
  };

  const hasBranchNodesOnCanvas = useMemo(
    () => graph.nodes.some((n) => n.kind === "branch" || n.kind === "ai_branch"),
    [graph.nodes]
  );

  const routeTargetOptions = useMemo(() => {
    const opts: Array<{ value: string; label: string }> = [
      { value: "__next__", label: "➡ Следующий модуль цепочки" },
      { value: "__complete__", label: "🏁 Завершить сценарий" },
    ];
    blocks.forEach((b, idx) => {
      if (b.block_id !== activeBlock?.block_id) {
        opts.push({
          value: `block:${b.block_id}`,
          label: `Модуль #${idx + 1} (${b.title || b.action_id || b.kind})`,
        });
      }
    });
    return opts;
  }, [blocks, activeBlock?.block_id]);

  const latestAiDecision =
    aiDecisions.length > 0 ? aiDecisions[aiDecisions.length - 1]! : null;
  const legacyVarEntries = Object.entries(variables);

  const activeConditionType: ConditionKind =
    (activeBlock?.params?.condition_type as ConditionKind | undefined) ||
    "text_contains";
  const activeConditionValue =
    activeBlock?.params?.condition_value ??
    activeBlock?.params?.text_contains ??
    "";

  return (
    <section className="make-canvas-studio" aria-label="Make Studio Canvas">
      {/* Slim Top Make Studio Bar */}
      <header className="make-studio-topbar">
        <div className="make-scenario-picker">
          <label htmlFor="scenario-select" className="sr-only">
            Активный сценарий
          </label>
          <select
            id="scenario-select"
            value={selectedScenarioId}
            onChange={(e) => onSelectScenario(e.target.value)}
          >
            {scenarios.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name} ({s.step_count} шаг.)
              </option>
            ))}
          </select>
        </div>

        {/* Clickable Make Module Chain Chips */}
        <div className="make-module-chain-strip" aria-label="Модули сценария">
          {blocks.map((blk, idx) => {
            const svc = services.find((s) => s.id === blk.service_id);
            const act = svc?.actions.find((a) => a.id === blk.action_id);
            const isSel = selectedBlockId === blk.block_id;
            const chipLabel =
              blk.kind === "service_action"
                ? `${idx + 1}. ${svc?.icon ?? "⚡"} ${act?.name ?? blk.action_id}`
                : `${idx + 1}. ${blk.title || blk.kind}`;
            return (
              <button
                key={blk.block_id}
                type="button"
                data-testid={`canvas-block-chip-${blk.block_id}`}
                className={`make-module-chip ${isSel ? "selected" : ""}`}
                onClick={() => {
                  setSelectedBlockId(isSel ? null : blk.block_id);
                  setSelectedNodeId(null);
                  setShowLegacyVarsPopover(false);
                }}
              >
                {chipLabel}
              </button>
            );
          })}
          {blocks.length === 0 && legacyVarEntries.length > 0 && (
            <button
              type="button"
              className={`make-module-chip ${showLegacyVarsPopover ? "selected" : ""}`}
              onClick={() => setShowLegacyVarsPopover((v) => !v)}
            >
              📝 Параметры сценария ({legacyVarEntries.length})
            </button>
          )}
          <button
            type="button"
            className="make-module-chip add-chip"
            onClick={() => {
              onSetAiGeneratorOpen(false);
              onSetAddModuleOpen(!addModuleOpen);
            }}
          >
            + Добавить блок в цепочку
          </button>
        </div>

        <div className="make-topbar-right">
          <span
            data-testid="control-tier-badge"
            className={`control-tier-pill ${effectiveTier}`}
            title="Активный уровень каскадного регулятора САР (1: Алгоритм -> 2: Алгоритм + AI -> 3: Оператор)"
          >
            {tierLabelRu}
          </span>

          <button
            type="button"
            data-testid="ai-coach-btn"
            className="btn btn-secondary btn-compact"
            onClick={() => onRequestAiCoach?.()}
            title="Проанализировать сценарий и получить рекомендации AI"
          >
            💡 Совет AI
          </button>

          <button
            type="button"
            className="btn btn-secondary btn-compact"
            onClick={() =>
              setOrientation((cur) =>
                cur === "horizontal" ? "vertical" : "horizontal"
              )
            }
            title="Переключить направление потока графа"
          >
            {orientation === "horizontal" ? "⇄ Слева → Направо" : "⇅ Сверху → Вниз"}
          </button>

          <button
            type="button"
            className={`ai-status-pill ${
              aiModules?.circuit_open
                ? "warn"
                : aiModules?.effective_ai_branching
                  ? "ok"
                  : ""
            }`}
            onClick={() => onOpenSettings("ai")}
            title="Открыть настройки AI-супервизора"
          >
            🤖 {aiModules?.ai_model ?? "grok-4.7"}{" "}
            {aiModules?.circuit_open
              ? "• Лимит"
              : aiModules?.effective_ai_branching
                ? "• ВКЛ"
                : "• Резерв"}
          </button>
        </div>
      </header>

      {/* Main Full-Height Interactive Canvas Viewport */}
      <div ref={wrapperRef} className="make-canvas-viewport">
        <canvas
          ref={canvasRef}
          data-testid="scenario-flow-canvas"
          data-orientation={orientation}
          data-active-step={currentStepId ?? ""}
          data-completed-count={String(completedNodes.size)}
          data-canvas-run-visual={canvasRunVisual}
          data-pan-x={String(Math.round(pan.x))}
          data-pan-y={String(Math.round(pan.y))}
          className="make-flow-canvas"
          onMouseDown={handleMouseDown}
          onMouseMove={handleMouseMove}
          onMouseUp={handleMouseUp}
          onWheel={handleWheel}
          onMouseLeave={() => {
            dragRef.current.mode = "none";
          }}
        />

        {aiModules && !aiModules.graph_fsm_enabled && hasBranchNodesOnCanvas && (
          <div className="graph-fsm-warning-banner" role="status">
            <span>
              ⚠ На Canvas есть развилки, а модуль «Графовый FSM» отключён в настройках.
            </span>
            {onEnsureGraphFsm && (
              <button
                type="button"
                className="btn btn-primary btn-compact"
                onClick={onEnsureGraphFsm}
              >
                Включить Граф FSM
              </button>
            )}
          </div>
        )}

        {/* Closed-Loop САР Feedback & Verification Report Overlay */}
        {(verificationReport || configOverrides.length > 0) && activeRun && (
          <aside
            className="sar-feedback-overlay"
            aria-label="Обратная связь САР и патчи JSON"
          >
            {verificationReport && (
              <div
                data-testid="verification-report-badge"
                className={`sar-verification-banner status-${verificationReport.overall_status}`}
              >
                <strong>
                  {verificationReport.overall_status === "verified"
                    ? "✅ САР:"
                    : verificationReport.overall_status === "partial"
                      ? "⚠️ САР (частично):"
                      : "❌ САР:"}{" "}
                </strong>
                <span>{verificationReport.summary_ru}</span>
                {verificationReport.blocks.length > 0 && (
                  <div className="sar-block-pills">
                    {verificationReport.blocks.map((b) => (
                      <span
                        key={b.block_id}
                        className={`sar-block-pill status-${b.status}`}
                        title={b.summary_ru}
                      >
                        {b.status === "verified"
                          ? "✓"
                          : b.status === "warning"
                            ? "⚠"
                            : "✕"}{" "}
                        {b.service_domain || b.block_id}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            )}

            {configOverrides.length > 0 && (
              <div
                className="sar-overrides-list"
                data-testid="runtime-overrides-panel"
              >
                <div className="sar-overrides-title">
                  🔧 Горячие JSON-патчи САР ({configOverrides.length})
                </div>
                {configOverrides.map((ov) => (
                  <div key={ov.override_id} className="sar-override-card">
                    <div className="sar-override-head">
                      <strong>{ov.step_id}</strong>
                      {ov.service_domain && (
                        <span className="meta-badge">{ov.service_domain}</span>
                      )}
                      <span className={`meta-badge ov-${ov.status}`}>
                        {ov.status === "persisted"
                          ? "💾 Сохранён"
                          : ov.status === "rolled_back"
                            ? "↩ Откачен"
                            : "⚡ В прогоне"}
                      </span>
                    </div>
                    <div className="popover-sub">{ov.reason}</div>
                    <div className="inline-actions">
                      <button
                        type="button"
                        data-testid={`persist-override-btn-${ov.override_id}`}
                        className="btn btn-primary btn-compact"
                        disabled={ov.status === "persisted"}
                        onClick={() =>
                          onPersistOverride?.(activeRun.run_id, ov.override_id)
                        }
                        title="Закрепить патч в текущем сценарии и в доменном профиле хоста"
                      >
                        💾 Сохранить патч в сценарий
                      </button>
                      <button
                        type="button"
                        data-testid={`rollback-override-btn-${ov.override_id}`}
                        className="btn btn-secondary btn-compact"
                        disabled={ov.status === "rolled_back"}
                        onClick={() =>
                          onRollbackOverride?.(activeRun.run_id, ov.override_id)
                        }
                        title="Вернуть previous_config шага"
                      >
                        ↩ Откатить
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </aside>
        )}

        {/* AI Scenario Coach Popover */}
        {coachOpen && (
          <aside
            className="make-coach-popover"
            role="region"
            aria-label="Советник AI по сценарию"
          >
            <div className="make-popover-head">
              <div>
                <strong>
                  💡 Советник AI (
                  {coachAdvice?.ai_model ?? aiModules?.ai_model ?? "grok-4.7"})
                </strong>
                {coachAdvice && (
                  <div className="popover-sub">{coachAdvice.summary_ru}</div>
                )}
              </div>
              <button
                type="button"
                className="mini-action-btn"
                onClick={() => onSetCoachOpen?.(false)}
              >
                ✕
              </button>
            </div>
            <div className="make-popover-body">
              {coachLoading && (
                <div className="popover-sub">
                  ⏳ Анализ графа сценария, селекторов и последнего прогона...
                </div>
              )}
              {!coachLoading && coachAdvice && (
                <>
                  <ul className="coach-tips-list">
                    {coachAdvice.tips.map((tip, idx) => (
                      <li key={idx}>{tip}</li>
                    ))}
                  </ul>
                  {coachAdvice.suggested_condition_patch &&
                    blocks.some((b) => b.kind === "condition_branch") && (
                      <button
                        type="button"
                        className="btn btn-secondary btn-compact"
                        onClick={() => {
                          const patch = coachAdvice.suggested_condition_patch ?? {};
                          const condIdx = blocks.findIndex(
                            (b) => b.kind === "condition_branch"
                          );
                          if (condIdx >= 0) {
                            const cur = blocks[condIdx]!;
                            const nextVal =
                              patch.condition_value ??
                              cur.params?.condition_value ??
                              cur.params?.text_contains ??
                              "";
                            updateBlockAt(condIdx, {
                              params: {
                                ...(cur.params ?? {}),
                                ...patch,
                                condition_value: nextVal,
                                text_contains: nextVal,
                              },
                            });
                          }
                        }}
                      >
                        ⚡ Применить рекомендуемый конфиг к блоку «Условие»
                      </button>
                    )}
                  <div className="inline-actions">
                    <button
                      type="button"
                      className="btn btn-primary btn-compact"
                      onClick={() => onRequestAiCoach?.()}
                    >
                      🔄 Обновить совет
                    </button>
                  </div>
                </>
              )}
            </div>
          </aside>
        )}

        {!coachOpen && ((!aiGeneratorOpen && aiSummaryNotice) || latestAiDecision) && (
          <div className="make-canvas-toast">
            {!aiGeneratorOpen && aiSummaryNotice && (
              <div className="make-ai-summary-line">✨ {aiSummaryNotice}</div>
            )}
            {latestAiDecision && (
              <div className="make-ai-decision-line">
                <strong>
                  {latestAiDecision.used_ai
                    ? `🧠 ${latestAiDecision.ai_model} → «${latestAiDecision.chosen_branch ?? latestAiDecision.action ?? "OK"}»`
                    : "🛡️ Контур САР"}
                </strong>
                : {latestAiDecision.reason}
              </div>
            )}
          </div>
        )}

        {/* Encapsulated Inside-Canvas Module & Step Inspector Popover */}
        {(activeBlock || selectedNode || (blocks.length === 0 && showLegacyVarsPopover)) && (
          <aside
            className="make-inspector-popover"
            aria-label="Инспектор модуля на Canvas"
          >
            <div className="make-popover-head">
              <div>
                <strong>
                  {activeBlock
                    ? `Модуль #${activeBlockIndex + 1}: ${
                        activeBlockService
                          ? `${activeBlockService.icon} ${activeBlockService.name}`
                          : activeBlock.title || activeBlock.kind
                      }`
                    : selectedNode
                      ? `Узел #${selectedNode.index}: ${selectedNode.title}`
                      : "Параметры сценария"}
                </strong>
                {selectedNode && (
                  <div className="popover-sub">
                    Шаг #{selectedNode.index}: {selectedNode.title} —{" "}
                    {selectedNode.summary_ru}
                  </div>
                )}
              </div>
              <button
                type="button"
                className="mini-action-btn"
                onClick={() => {
                  setSelectedNodeId(null);
                  setSelectedBlockId(null);
                  setShowLegacyVarsPopover(false);
                }}
              >
                ✕
              </button>
            </div>

            {activeBlock && (
              <div className="make-popover-body">
                {activeBlock.kind === "service_action" && services.length > 0 && (
                  <div className="popover-grid-2">
                    <div className="var-field">
                      <label>Сервис:</label>
                      <select
                        aria-label="Сервис выбранного модуля"
                        value={activeBlock.service_id ?? ""}
                        onChange={(e) => {
                          const nextSvc = services.find(
                            (s) => s.id === e.target.value
                          );
                          if (!nextSvc || !nextSvc.actions[0]) return;
                          const nextAct = nextSvc.actions[0];
                          const nextParams: Record<string, string> = {};
                          for (const p of nextAct.parameters) {
                            nextParams[p.key] = p.default_value;
                          }
                          updateBlockAt(activeBlockIndex, {
                            service_id: nextSvc.id,
                            action_id: nextAct.id,
                            session_policy:
                              nextAct.default_session_policy ?? "relogin",
                            fault_policy:
                              nextSvc.id === "adaptive_web_login"
                                ? "isolate_and_continue"
                                : "stop_on_error",
                            ai_enabled: nextAct.supports_ai_branch,
                            params: nextParams,
                          });
                        }}
                      >
                        {services.map((s) => (
                          <option key={s.id} value={s.id}>
                            {s.icon} {s.name}
                          </option>
                        ))}
                      </select>
                    </div>

                    <div className="var-field">
                      <label>Действие:</label>
                      <select
                        aria-label="Действие выбранного модуля"
                        value={activeBlock.action_id ?? ""}
                        onChange={(e) => {
                          const nextAct = activeBlockService?.actions.find(
                            (a) => a.id === e.target.value
                          );
                          if (!nextAct) return;
                          const nextParams: Record<string, string> = {};
                          for (const p of nextAct.parameters) {
                            nextParams[p.key] =
                              activeBlock.params?.[p.key] ?? p.default_value;
                          }
                          updateBlockAt(activeBlockIndex, {
                            action_id: nextAct.id,
                            session_policy:
                              nextAct.default_session_policy ?? "relogin",
                            ai_enabled: nextAct.supports_ai_branch,
                            params: nextParams,
                          });
                        }}
                      >
                        {(activeBlockService?.actions ?? []).map((a) => (
                          <option key={a.id} value={a.id}>
                            {a.name}
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>
                )}

                {activeBlock.kind === "service_action" && (
                  <div className="var-field">
                    <label>При сбое модуля (конвейер САР):</label>
                    <select
                      aria-label="Политика сбоя модуля"
                      value={activeBlock.fault_policy ?? "stop_on_error"}
                      onChange={(e) =>
                        updateBlockAt(activeBlockIndex, {
                          fault_policy: e.target.value as BlockFaultPolicy,
                        })
                      }
                    >
                      <option value="stop_on_error">
                        ⏹ Строгий конвейер (пауза / стоп на сбое)
                      </option>
                      <option value="isolate_and_continue">
                        🛡️ Изолировать сбой и идти к следующему сервису
                      </option>
                    </select>
                  </div>
                )}

                {activeBlock.kind === "service_action" &&
                  activeBlockAction?.supports_session_policy && (
                    <div className="var-field">
                      <label>Если аккаунт уже открыт:</label>
                      <select
                        aria-label="Если аккаунт уже открыт"
                        value={activeBlock.session_policy ?? "relogin"}
                        onChange={(e) =>
                          updateBlockAt(activeBlockIndex, {
                            session_policy: e.target.value as SessionPolicyKind,
                          })
                        }
                      >
                        <option value="relogin">
                          🔄 Выйти и войти заново
                        </option>
                        <option value="skip_if_active">
                          ⏭️ Пропустить вход, если сессия активна
                        </option>
                      </select>
                    </div>
                  )}

                {activeBlock.kind === "service_action" &&
                  (activeBlockAction?.parameters ?? []).map((param) => {
                    const secretKey = `${activeBlock.block_id}:${param.key}`;
                    const isEmail =
                      param.key === "email" || param.key.endsWith("_email");
                    const isSecret =
                      Boolean(param.secret) ||
                      param.key.toLowerCase().includes("password");
                    const revealed = Boolean(revealedSecrets[secretKey]);
                    const curVal =
                      activeBlock.params?.[param.key] ?? param.default_value;

                    return (
                      <div key={param.key} className="var-field">
                        <div className="var-label-row">
                          <label
                            htmlFor={`blk-input-${activeBlock.block_id}-${param.key}`}
                          >
                            {param.label_ru}
                          </label>
                          {isEmail && (
                            <button
                              type="button"
                              className="mini-action-btn"
                              onClick={() =>
                                updateBlockAt(activeBlockIndex, {
                                  params: {
                                    ...(activeBlock.params ?? {}),
                                    [param.key]: generateFreshUniqueEmail(),
                                  },
                                })
                              }
                            >
                              🎲 Новый Email
                            </button>
                          )}
                          {isSecret && (
                            <button
                              type="button"
                              className="mini-action-btn"
                              onClick={() =>
                                setRevealedSecrets((prev) => ({
                                  ...prev,
                                  [secretKey]: !prev[secretKey],
                                }))
                              }
                            >
                              {revealed ? "Скрыть" : "Показать"}
                            </button>
                          )}
                        </div>
                        <input
                          id={`blk-input-${activeBlock.block_id}-${param.key}`}
                          data-testid={`block-param-${activeBlock.block_id}-${param.key}`}
                          type={isSecret && !revealed ? "password" : "text"}
                          value={curVal}
                          placeholder={param.placeholder}
                          onChange={(e) =>
                            updateBlockAt(activeBlockIndex, {
                              params: {
                                ...(activeBlock.params ?? {}),
                                [param.key]: e.target.value,
                              },
                            })
                          }
                        />
                      </div>
                    );
                  })}

                {activeBlock.kind === "ai_branch" && (
                  <div className="var-field">
                    <label>Задание для AI-развилки:</label>
                    <input
                      type="text"
                      value={activeBlock.goal ?? ""}
                      onChange={(e) =>
                        updateBlockAt(activeBlockIndex, { goal: e.target.value })
                      }
                    />
                  </div>
                )}

                {activeBlock.kind === "condition_branch" && (
                  <>
                    <div className="var-field">
                      <label htmlFor={`cond-type-${activeBlock.block_id}`}>
                        Тип условия:
                      </label>
                      <select
                        id={`cond-type-${activeBlock.block_id}`}
                        aria-label="Тип условия"
                        value={activeConditionType}
                        onChange={(e) => {
                          const nextType = e.target.value as ConditionKind;
                          updateBlockAt(activeBlockIndex, {
                            params: {
                              ...(activeBlock.params ?? {}),
                              condition_type: nextType,
                              condition_value: activeConditionValue,
                              text_contains: activeConditionValue,
                            },
                          });
                        }}
                      >
                        {CONDITION_TYPE_LABELS.map((opt) => (
                          <option key={opt.value} value={opt.value}>
                            {opt.label}
                          </option>
                        ))}
                      </select>
                    </div>

                    <div className="var-field">
                      <label htmlFor={`cond-val-${activeBlock.block_id}`}>
                        {activeConditionType === "resource_id_exists"
                          ? "Идентификатор элемента (resource_id):"
                          : activeConditionType === "package_is"
                            ? "Имя пакета Android (package):"
                            : activeConditionType === "ai_context_check"
                              ? "Критерий проверки экрана для AI:"
                              : "Искомый текст на экране:"}
                      </label>
                      <input
                        id={`cond-val-${activeBlock.block_id}`}
                        aria-label="Значение условия"
                        type="text"
                        value={activeConditionValue}
                        onChange={(e) => {
                          const val = e.target.value;
                          updateBlockAt(activeBlockIndex, {
                            params: {
                              ...(activeBlock.params ?? {}),
                              condition_type: activeConditionType,
                              condition_value: val,
                              text_contains: val,
                            },
                          });
                        }}
                      />
                    </div>

                    <div className="popover-grid-2">
                      <div className="var-field">
                        <label htmlFor={`cond-yes-${activeBlock.block_id}`}>
                          Ветка «Да»:
                        </label>
                        <select
                          id={`cond-yes-${activeBlock.block_id}`}
                          aria-label="Ветка «Да»"
                          value={activeBlock.if_found_target ?? "__next__"}
                          onChange={(e) =>
                            updateBlockAt(activeBlockIndex, {
                              if_found_target: e.target.value,
                            })
                          }
                        >
                          {routeTargetOptions.map((o) => (
                            <option key={o.value} value={o.value}>
                              {o.label}
                            </option>
                          ))}
                        </select>
                      </div>

                      <div className="var-field">
                        <label htmlFor={`cond-no-${activeBlock.block_id}`}>
                          Ветка «Нет»:
                        </label>
                        <select
                          id={`cond-no-${activeBlock.block_id}`}
                          aria-label="Ветка «Нет»"
                          value={activeBlock.else_target ?? "__complete__"}
                          onChange={(e) =>
                            updateBlockAt(activeBlockIndex, {
                              else_target: e.target.value,
                            })
                          }
                        >
                          {routeTargetOptions.map((o) => (
                            <option key={o.value} value={o.value}>
                              {o.label}
                            </option>
                          ))}
                        </select>
                      </div>
                    </div>

                    <button
                      type="button"
                      className={`scratch-ai-toggle ${
                        activeBlock.ai_enabled ? "on" : "off"
                      }`}
                      onClick={() => {
                        const nextAi = !activeBlock.ai_enabled;
                        updateBlockAt(activeBlockIndex, {
                          ai_enabled: nextAi,
                          params: {
                            ...(activeBlock.params ?? {}),
                            condition_type: activeConditionType,
                            condition_value: activeConditionValue,
                            text_contains: activeConditionValue,
                            ai_assist: nextAi ? "true" : "false",
                          },
                        });
                      }}
                    >
                      {activeBlock.ai_enabled
                        ? "🤖 AI-помощь на условии: ВКЛ"
                        : "🤖 AI-помощь на условии: ВЫКЛ"}
                    </button>
                  </>
                )}

                {activeBlock.kind === "atomic_step" && (
                  <>
                    <div className="var-field">
                      <label>Элемент (resource_id / текст / OCR):</label>
                      <input
                        type="text"
                        value={
                          activeBlock.params?.resource_id ||
                          activeBlock.params?.target_text ||
                          activeBlock.params?.ocr_contains ||
                          ""
                        }
                        onChange={(e) => {
                          const val = e.target.value;
                          const nextParams = { ...(activeBlock.params ?? {}) };
                          if (nextParams.resource_id !== undefined) {
                            nextParams.resource_id = val;
                          } else if (nextParams.ocr_contains !== undefined) {
                            nextParams.ocr_contains = val;
                          } else {
                            nextParams.target_text = val;
                          }
                          updateBlockAt(activeBlockIndex, { params: nextParams });
                        }}
                      />
                    </div>
                    {activeBlock.atomic_action === "human_type" && (
                      <div className="var-field">
                        <label>Текст для ввода Gboard:</label>
                        <input
                          type="text"
                          value={activeBlock.params?.text ?? ""}
                          onChange={(e) =>
                            updateBlockAt(activeBlockIndex, {
                              params: {
                                ...(activeBlock.params ?? {}),
                                text: e.target.value,
                              },
                            })
                          }
                        />
                      </div>
                    )}
                  </>
                )}

                {activeBlock.kind === "operator_pause" && (
                  <div className="var-field">
                    <label>Инструкция оператору:</label>
                    <input
                      type="text"
                      value={activeBlock.params?.message ?? ""}
                      onChange={(e) =>
                        updateBlockAt(activeBlockIndex, {
                          params: {
                            ...(activeBlock.params ?? {}),
                            message: e.target.value,
                          },
                        })
                      }
                    />
                  </div>
                )}

                <div className="popover-footer-actions">
                  {activeBlock.kind === "service_action" &&
                    activeBlockAction?.supports_ai_branch && (
                      <button
                        type="button"
                        className={`scratch-ai-toggle ${
                          activeBlock.ai_enabled ? "on" : "off"
                        }`}
                        onClick={() =>
                          updateBlockAt(activeBlockIndex, {
                            ai_enabled: !activeBlock.ai_enabled,
                          })
                        }
                      >
                        {activeBlock.ai_enabled
                          ? "🤖 AI на развилке: ВКЛ"
                          : "⚡ Без AI (только UI)"}
                      </button>
                    )}
                  <div className="inline-actions">
                    <button
                      type="button"
                      className="mini-action-btn"
                      disabled={activeBlockIndex === 0}
                      onClick={() => moveBlock(activeBlockIndex, -1)}
                      title="Сдвинуть модуль раньше"
                    >
                      ◀
                    </button>
                    <button
                      type="button"
                      className="mini-action-btn"
                      disabled={activeBlockIndex === blocks.length - 1}
                      onClick={() => moveBlock(activeBlockIndex, 1)}
                      title="Сдвинуть модуль позже"
                    >
                      ▶
                    </button>
                    <button
                      type="button"
                      className="mini-action-btn danger"
                      disabled={blocks.length <= 1}
                      onClick={() => removeBlock(activeBlockIndex)}
                      title="Удалить модуль"
                    >
                      🗑
                    </button>
                  </div>
                </div>
              </div>
            )}

            {blocks.length === 0 && legacyVarEntries.length > 0 && (
              <div className="make-popover-body">
                {legacyVarEntries.map(([k, v]) => {
                  const isEmail = k === "email" || k.endsWith("_email");
                  return (
                    <div key={k} className="var-field">
                      <div className="var-label-row">
                        <label htmlFor={`legacy-var-${k}`}>
                          {VARIABLE_LABELS_RU[k] ?? k}
                        </label>
                        {isEmail && (
                          <button
                            type="button"
                            className="mini-action-btn"
                            onClick={() =>
                              onChangeLegacyVariable(k, generateFreshUniqueEmail())
                            }
                          >
                            🎲 Новый Email
                          </button>
                        )}
                      </div>
                      <input
                        id={`legacy-var-${k}`}
                        type="text"
                        value={v}
                        onChange={(e) => onChangeLegacyVariable(k, e.target.value)}
                      />
                    </div>
                  );
                })}
              </div>
            )}
          </aside>
        )}

        {addModuleOpen && (
          <div
            className="make-floating-palette"
            role="dialog"
            aria-label="Добавление модуля на Canvas"
          >
            <div className="make-popover-head">
              <strong>➕ Добавить модуль в сценарий</strong>
              <button
                type="button"
                className="mini-action-btn"
                onClick={() => onSetAddModuleOpen(false)}
              >
                ✕
              </button>
            </div>
            {services.length > 0 && (
              <div className="make-popover-body">
                <div className="var-field">
                  <label>Сервис:</label>
                  <select
                    aria-label="Выбор сервиса для нового модуля"
                    value={activePaletteService?.id ?? ""}
                    onChange={(e) => {
                      const nextId = e.target.value;
                      setPaletteServiceId(nextId);
                      const svc = services.find((s) => s.id === nextId);
                      if (svc?.actions[0]) {
                        setPaletteActionId(svc.actions[0].id);
                      }
                    }}
                  >
                    {services.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.icon} {s.name}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="var-field">
                  <label>Действие:</label>
                  <select
                    aria-label="Выбор действия нового модуля"
                    value={activePaletteAction?.id ?? ""}
                    onChange={(e) => setPaletteActionId(e.target.value)}
                  >
                    {(activePaletteService?.actions ?? []).map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.name}
                      </option>
                    ))}
                  </select>
                </div>

                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={handleAddServiceModule}
                >
                  + Вставить сервисный модуль
                </button>

                <div className="palette-divider">Или управляющий модуль:</div>
                <div className="scratch-control-blocks-row">
                  <button
                    type="button"
                    className="scratch-add-chip ai"
                    onClick={() => handleAddControlModule("ai_branch")}
                  >
                    + 🤖 AI-Развилка
                  </button>
                  <button
                    type="button"
                    className="scratch-add-chip branch"
                    onClick={() => handleAddControlModule("condition_branch")}
                  >
                    + 🟠 Условие UI
                  </button>
                  <button
                    type="button"
                    className="scratch-add-chip pause"
                    onClick={() => handleAddControlModule("operator_pause")}
                  >
                    + 👤 Пауза оператора
                  </button>
                </div>
              </div>
            )}
          </div>
        )}

        {aiGeneratorOpen && (
          <ScenarioChatPopover
            aiModel={aiModules?.ai_model ?? "grok-4.7"}
            presets={presets}
            actionPresets={actionPresets}
            serviceMaps={serviceMaps}
            serviceDocs={serviceDocs}
            onCompileLinearScenario={(svcKey) => {
              markCanvasIdleOnEdit();
              onCompileLinearScenario?.(svcKey);
            }}
            onApplyActionPreset={(presetDto) => {
              markCanvasIdleOnEdit();
              onApplyActionPreset?.(presetDto);
            }}
            sessionId={chatSessionId}
            messages={chatMessages}
            mode={chatMode}
            onChangeMode={(nextMode) => onChangeChatMode?.(nextMode)}
            onNewSession={() => onNewChatSession?.()}
            onSubmitChat={
              onSubmitChat ??
              (async (opts) => {
                await onGenerateWithAi(opts.prompt, opts.presetId);
              })
            }
            onRestoreBlocks={(restored) => {
              markCanvasIdleOnEdit();
              onChangeBlocks(restored);
            }}
            onClose={() => onSetAiGeneratorOpen(false)}
            submitting={aiGenerating}
            hasDevice={hasDevice}
          />
        )}

        {/* Make.com Floating Bottom Control Dock */}
        <div
          className="make-bottom-dock"
          role="toolbar"
          aria-label="Панель запуска Make"
        >
          <div className="dock-run-group">
            {!isRunActive && (
              <button
                type="button"
                className="btn make-run-btn"
                disabled={!hasDevice}
                onClick={onStartRun}
              >
                ▶ Запустить сценарий
              </button>
            )}

            {runStatus === "running" && (
              <button
                type="button"
                className="btn btn-warning"
                onClick={onPauseRun}
              >
                ⏸ Пауза
              </button>
            )}

            {isRunPaused && (
              <>
                <button
                  type="button"
                  className="btn btn-success"
                  onClick={() => onResolveRun("retry_step", "")}
                >
                  ▶ Продолжить
                </button>
                <button
                  type="button"
                  className="btn btn-secondary btn-compact"
                  disabled={!hasDevice}
                  onClick={onStartRun}
                  title="Закрыть текущий прогон на паузе и запустить сценарий с начала"
                >
                  ↻ Запустить заново
                </button>
              </>
            )}

            {isRunActive && (
              <button
                type="button"
                className="btn btn-danger btn-compact"
                onClick={onStopRun}
              >
                ■ Стоп
              </button>
            )}

            <button
              type="button"
              className="btn btn-secondary btn-compact"
              onClick={() => {
                onSetAddModuleOpen(false);
                onSetAiGeneratorOpen(!aiGeneratorOpen);
              }}
              title="Открыть Чат-архитектор сценариев AI (создание и пересоздание налету)"
            >
              💬 Чат-архитектор AI
            </button>

            {activeRun && !isVisuallyReset && (
              <span className={`run-progress-pill status-${activeRun.status}`}>
                {activeRun.status === "completed"
                  ? `✓ Завершен (${activeRun.total_steps}/${activeRun.total_steps})`
                  : activeRun.status === "failed"
                    ? "✕ Ошибка"
                    : `Шаг ${Math.min(
                        activeRun.total_steps,
                        activeRun.current_step_index + 1
                      )} / ${activeRun.total_steps}`}
              </span>
            )}

            {activeRun &&
              !isVisuallyReset &&
              activeRun.execution_strategy &&
              activeRun.execution_strategy !== "standard" && (
                <span
                  data-testid="run-execution-strategy-badge"
                  className="meta-badge"
                  title="Двухфазный режим: 1-й прогон изучает слепки и строит Дерево Действий в PostgreSQL, со 2-го прогона идёт быстро по карте"
                >
                  {activeRun.execution_strategy === "full_rerun_ai_and_operator"
                    ? "🔄 Полный перепрогон: переобучение AI + Оператор"
                    : activeRun.execution_strategy === "fast_mapped_run"
                      ? "⚡ Быстро по Дереву Действий PostgreSQL"
                      : `🔍 1-й прогон: изучение слепков${
                          activeRun.recorded_snapshots_count
                            ? ` (${activeRun.recorded_snapshots_count})`
                            : ""
                        }`}
                </span>
              )}
          </div>

          <div className="dock-tools-group">
            <button
              type="button"
              className="btn btn-secondary btn-compact"
              disabled={!hasDevice || isRunActive}
              onClick={onResetDevice}
              title="Домой / сбросить экран телефона"
            >
              ↺ Экран
            </button>

            <button
              type="button"
              className="btn btn-secondary btn-compact"
              onClick={() =>
                setZoom((z) => Math.max(0.4, Number((z - 0.12).toFixed(2))))
              }
            >
              −
            </button>
            <span className="zoom-badge">{Math.round(zoom * 100)}%</span>
            <button
              type="button"
              className="btn btn-secondary btn-compact"
              onClick={() =>
                setZoom((z) => Math.min(1.55, Number((z + 0.12).toFixed(2))))
              }
            >
              +
            </button>

            <button
              type="button"
              className="btn btn-secondary btn-compact"
              onClick={fitAndResetLayout}
              title="Сбросить ручной сдвиг узлов и вписать весь граф"
            >
              ⟲ Выровнять
            </button>

            <label className="overlay-toggle dock-autofocus">
              <input
                type="checkbox"
                checked={autoFollow}
                onChange={(e) => {
                  const next = e.target.checked;
                  setAutoFollow(next);
                  setUserDisabledAutoFollow(!next);
                }}
              />
              <span>Автофокус</span>
            </label>
          </div>
        </div>
      </div>
    </section>
  );
};
