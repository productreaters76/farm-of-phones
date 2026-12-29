import React, { useEffect, useMemo, useRef, useState } from "react";
import type { SystemKeyName } from "../api/client";
import {
  PFVF_CODEC_H264,
  PFVF_CODEC_SVG,
  isAnnexBKeyframe,
  type DecodedPfvfFrame,
  type DeviceSnapshot,
  type IncidentDecisionAction,
  type InspectedCanvasBlockMode,
  type InspectedTarget,
  type MotoricsOverlay,
  type ProvideRunCredentialsPayload,
  type RunState,
} from "../types/protocol";

interface WebCodecsVideoFrameLike {
  close(): void;
}

interface WebCodecsDecoderLike {
  readonly state: string;
  configure(config: { codec: string; optimizeForLatency?: boolean }): void;
  decode(chunk: unknown): void;
  close(): void;
}

interface Props {
  devices: DeviceSnapshot[];
  selectedDeviceId: string;
  onSelectDevice: (id: string) => void;
  onConnectAdb: (serial: string) => void;
  device: DeviceSnapshot | null;
  activeRun: RunState | null;
  onResolveRun: (
    decision: IncidentDecisionAction,
    note: string,
    operatorGuidance?: string
  ) => void;
  onProvideRunCredentials?: (payload: ProvideRunCredentialsPayload) => Promise<void>;
  latestFrame: DecodedPfvfFrame | null;
  overlay: MotoricsOverlay | null;
  showOverlay: boolean;
  inspectorMode: boolean;
  inspecting?: boolean;
  onToggleInspectorMode: (next: boolean) => void;
  inspectedTarget: InspectedTarget | null;
  onInspectPoint: (x: number, y: number) => void;
  onInsertInspectedStep: (target: InspectedTarget) => void;
  onAppendInspectedBlock?: (
    target: InspectedTarget,
    mode: InspectedCanvasBlockMode
  ) => void;
  onManualTap: (x: number, y: number) => void;
  onManualSwipe: (x1: number, y1: number, x2: number, y2: number) => void;
  onPressSystemKey: (key: SystemKeyName) => void;
  onManualTypeText: (text: string) => void;
  onManualTypeAndEnter: (text: string) => void;
}

export const DeviceScreenCanvas: React.FC<Props> = ({
  devices,
  selectedDeviceId,
  onSelectDevice,
  onConnectAdb,
  device,
  activeRun,
  onResolveRun,
  onProvideRunCredentials,
  latestFrame,
  overlay,
  showOverlay,
  inspectorMode,
  inspecting = false,
  onToggleInspectorMode,
  inspectedTarget,
  onInspectPoint,
  onInsertInspectedStep,
  onAppendInspectedBlock,
  onManualTap,
  onManualSwipe,
  onPressSystemKey,
  onManualTypeText,
  onManualTypeAndEnter,
}) => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const stageRef = useRef<HTMLDivElement | null>(null);
  const lastImageRef = useRef<CanvasImageSource | null>(null);
  const lastBitmapRef = useRef<ImageBitmap | null>(null);
  const frameDecodeSeqRef = useRef<number>(0);
  const h264DecoderRef = useRef<WebCodecsDecoderLike | null>(null);
  const h264GotKeyframeRef = useRef<boolean>(false);
  const dragStartRef = useRef<{ x: number; y: number } | null>(null);
  const typedBufferRef = useRef<string>("");
  const flushTimerRef = useRef<number | null>(null);
  const frameCounterRef = useRef<number>(0);

  const [fpsCount, setFpsCount] = useState<number>(0);
  const [stageSize, setStageSize] = useState<{ width: number; height: number }>({
    width: 0,
    height: 0,
  });
  const [canvasFocused, setCanvasFocused] = useState<boolean>(false);
  const [manualTextInput, setManualTextInput] = useState<string>("");
  const [showAdbConnect, setShowAdbConnect] = useState<boolean>(false);
  const [adbSerial, setAdbSerial] = useState<string>("emulator-5554");
  const [operatorNote, setOperatorNote] = useState<string>("");
  const [operatorGuidance, setOperatorGuidance] = useState<string>("");

  // Missing-Credentials interactive prompt state
  const [credLogin, setCredLogin] = useState<string>("");
  const [credPassword, setCredPassword] = useState<string>("");
  const [savingCreds, setSavingCreds] = useState<boolean>(false);

  const screenWidth = device?.info.screen.width ?? 1080;
  const screenHeight = device?.info.screen.height ?? 2424;
  const isPaused =
    activeRun?.status === "paused" || activeRun?.status === "paused_operator";
  const isMissingCredentials =
    isPaused &&
    activeRun?.pause_reason === "missing_credentials" &&
    Boolean(activeRun.credential_request);

  useEffect(() => {
    if (activeRun?.credential_request) {
      setCredLogin(activeRun.credential_request.existing_login || "");
      setCredPassword("");
    }
  }, [activeRun?.run_id, activeRun?.credential_request?.service_domain]);

  useEffect(() => {
    const stageEl = stageRef.current;
    if (!stageEl) return;
    const syncStage = () => {
      const nextW = stageEl.clientWidth || 0;
      const nextH = stageEl.clientHeight || 0;
      setStageSize((prev) =>
        prev.width === nextW && prev.height === nextH
          ? prev
          : { width: nextW, height: nextH }
      );
    };
    syncStage();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => syncStage());
    observer.observe(stageEl);
    return () => observer.disconnect();
  }, []);

  const fittedBezelStyle = useMemo<React.CSSProperties>(() => {
    const baseStyle: React.CSSProperties = {
      aspectRatio: `${screenWidth} / ${screenHeight}`,
    };
    if (stageSize.width <= 40 || stageSize.height <= 40) {
      return baseStyle;
    }
    const chromePx = 18;
    const innerAvailW = Math.max(60, stageSize.width - chromePx - 2);
    const innerAvailH = Math.max(100, stageSize.height - chromePx - 2);
    const aspect = screenWidth / Math.max(1, screenHeight);
    let innerH = innerAvailH;
    let innerW = Math.round(innerH * aspect);
    if (innerW > innerAvailW) {
      innerW = innerAvailW;
      innerH = Math.round(innerW / aspect);
    }
    return {
      ...baseStyle,
      width: `${innerW + chromePx}px`,
      height: `${innerH + chromePx}px`,
    };
  }, [screenWidth, screenHeight, stageSize.width, stageSize.height]);

  const flushPendingTypedChars = () => {
    if (flushTimerRef.current !== null) {
      window.clearTimeout(flushTimerRef.current);
      flushTimerRef.current = null;
    }
    const pending = typedBufferRef.current;
    if (!pending) return;
    typedBufferRef.current = "";
    onManualTypeText(pending);
  };

  useEffect(() => {
    const timer = window.setInterval(() => {
      setFpsCount(frameCounterRef.current);
      frameCounterRef.current = 0;
    }, 1000);
    return () => {
      window.clearInterval(timer);
      if (flushTimerRef.current !== null) {
        window.clearTimeout(flushTimerRef.current);
      }
      if (h264DecoderRef.current && h264DecoderRef.current.state !== "closed") {
        h264DecoderRef.current.close();
      }
      h264DecoderRef.current = null;
      if (lastBitmapRef.current) {
        lastBitmapRef.current.close();
        lastBitmapRef.current = null;
      }
    };
  }, []);

  const paintCanvas = (overrideSource?: CanvasImageSource) => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const source = overrideSource ?? lastImageRef.current;
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    if (source) {
      ctx.drawImage(source, 0, 0, canvas.width, canvas.height);
    } else {
      ctx.fillStyle = "#090d16";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.fillStyle = "#94a3b8";
      ctx.font = "36px sans-serif";
      ctx.textAlign = "center";
      ctx.fillText(
        device ? "Ожидание видеокадра PFVF..." : "Нет подключенного устройства",
        canvas.width / 2,
        canvas.height / 2
      );
    }

    if (inspectorMode && inspectedTarget) {
      const b = inspectedTarget.bounds;
      ctx.save();
      ctx.strokeStyle = "#38bdf8";
      ctx.fillStyle = "rgba(56, 189, 248, 0.18)";
      ctx.lineWidth = 6;
      ctx.fillRect(b.left, b.top, b.right - b.left, b.bottom - b.top);
      ctx.strokeRect(b.left, b.top, b.right - b.left, b.bottom - b.top);
      ctx.restore();
    }

    if (showOverlay && overlay && overlay.points.length > 0) {
      if (overlay.target_bounds) {
        const b = overlay.target_bounds;
        ctx.save();
        ctx.strokeStyle = "rgba(16, 185, 129, 0.9)";
        ctx.lineWidth = 5;
        ctx.setLineDash([14, 10]);
        ctx.strokeRect(b.left, b.top, b.right - b.left, b.bottom - b.top);
        ctx.restore();
      }

      if (overlay.gesture_kind === "swipe" && overlay.points.length >= 2) {
        ctx.save();
        ctx.beginPath();
        ctx.moveTo(overlay.points[0].x, overlay.points[0].y);
        for (let i = 1; i < overlay.points.length; i += 1) {
          ctx.lineTo(overlay.points[i].x, overlay.points[i].y);
        }
        ctx.strokeStyle = "rgba(244, 63, 94, 0.92)";
        ctx.lineWidth = 10;
        ctx.lineCap = "round";
        ctx.stroke();

        const pStart = overlay.points[0];
        const pEnd = overlay.points[overlay.points.length - 1];
        ctx.fillStyle = "#fb7185";
        ctx.beginPath();
        ctx.arc(pStart.x, pStart.y, 18, 0, Math.PI * 2);
        ctx.fill();

        ctx.fillStyle = "#22c55e";
        ctx.beginPath();
        ctx.arc(pEnd.x, pEnd.y, 20, 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();
      } else {
        const pt = overlay.points[0];
        ctx.save();
        ctx.fillStyle = "rgba(244, 63, 94, 0.35)";
        ctx.beginPath();
        ctx.arc(pt.x, pt.y, 44, 0, Math.PI * 2);
        ctx.fill();

        ctx.fillStyle = "#f43f5e";
        ctx.beginPath();
        ctx.arc(pt.x, pt.y, 16, 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();
      }
    }
  };

  useEffect(() => {
    if (!latestFrame) {
      paintCanvas();
      return;
    }
    frameCounterRef.current += 1;

    if (latestFrame.codec === PFVF_CODEC_H264) {
      const globals = globalThis as unknown as {
        VideoDecoder?: new (init: {
          output: (frame: CanvasImageSource & WebCodecsVideoFrameLike) => void;
          error: () => void;
        }) => WebCodecsDecoderLike;
        EncodedVideoChunk?: new (init: {
          type: "key" | "delta";
          timestamp: number;
          data: Uint8Array;
        }) => unknown;
      };
      if (globals.VideoDecoder && globals.EncodedVideoChunk) {
        if (!h264DecoderRef.current || h264DecoderRef.current.state === "closed") {
          const dec = new globals.VideoDecoder({
            output: (videoFrame) => {
              paintCanvas(videoFrame);
              videoFrame.close();
            },
            error: () => {
              h264GotKeyframeRef.current = false;
            },
          });
          dec.configure({ codec: "avc1.42E01F", optimizeForLatency: true });
          h264DecoderRef.current = dec;
          h264GotKeyframeRef.current = false;
        }
        const isKey = isAnnexBKeyframe(latestFrame.payload);
        if (isKey || h264GotKeyframeRef.current) {
          if (isKey) h264GotKeyframeRef.current = true;
          const chunk = new globals.EncodedVideoChunk({
            type: isKey ? "key" : "delta",
            timestamp: latestFrame.timestampMs * 1000,
            data: latestFrame.payload,
          });
          h264DecoderRef.current.decode(chunk);
        }
      }
      return;
    }

    const blob = new Blob([latestFrame.payload], { type: latestFrame.mimeType });
    const seq = ++frameDecodeSeqRef.current;

    if (
      latestFrame.codec !== PFVF_CODEC_SVG &&
      typeof createImageBitmap === "function"
    ) {
      void createImageBitmap(blob)
        .then((bmp) => {
          if (seq !== frameDecodeSeqRef.current) {
            bmp.close();
            return;
          }
          if (lastBitmapRef.current) {
            lastBitmapRef.current.close();
          }
          lastBitmapRef.current = bmp;
          lastImageRef.current = bmp;
          paintCanvas();
        })
        .catch(() => {
          // ignore corrupted raster frame
        });
      return;
    }

    const objectUrl = URL.createObjectURL(blob);
    const img = new Image();
    img.onload = () => {
      if (seq === frameDecodeSeqRef.current) {
        lastImageRef.current = img;
        paintCanvas();
      }
      URL.revokeObjectURL(objectUrl);
    };
    img.onerror = () => {
      URL.revokeObjectURL(objectUrl);
    };
    img.src = objectUrl;
  }, [latestFrame]);

  useEffect(() => {
    paintCanvas();
  }, [overlay, showOverlay, device, inspectorMode, inspectedTarget]);

  const toDeviceCoords = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    if (!canvas) return { x: 0, y: 0 };
    const rect = canvas.getBoundingClientRect();
    const scaleX = screenWidth / Math.max(1, rect.width);
    const scaleY = screenHeight / Math.max(1, rect.height);
    return {
      x: Math.round((e.clientX - rect.left) * scaleX),
      y: Math.round((e.clientY - rect.top) * scaleY),
    };
  };

  const handleMouseDown = (e: React.MouseEvent<HTMLCanvasElement>) => {
    dragStartRef.current = toDeviceCoords(e);
  };

  const handleMouseUp = (e: React.MouseEvent<HTMLCanvasElement>) => {
    if (!dragStartRef.current) return;
    const start = dragStartRef.current;
    dragStartRef.current = null;
    const end = toDeviceCoords(e);
    if (inspectorMode) {
      onInspectPoint(end.x, end.y);
      return;
    }
    canvasRef.current?.focus();
    const dist = Math.hypot(end.x - start.x, end.y - start.y);
    if (dist >= 45) {
      onManualSwipe(start.x, start.y, end.x, end.y);
    } else {
      onManualTap(end.x, end.y);
    }
  };

  const handleCanvasKeyDown = (e: React.KeyboardEvent<HTMLCanvasElement>) => {
    if (!device || inspectorMode) return;
    if (e.key === "Backspace") {
      e.preventDefault();
      flushPendingTypedChars();
      onPressSystemKey("backspace");
      return;
    }
    if (e.key === "Enter") {
      e.preventDefault();
      flushPendingTypedChars();
      onPressSystemKey("enter");
      return;
    }
    if (e.key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey) {
      e.preventDefault();
      typedBufferRef.current += e.key;
      if (flushTimerRef.current !== null) {
        window.clearTimeout(flushTimerRef.current);
      }
      flushTimerRef.current = window.setTimeout(() => {
        flushPendingTypedChars();
      }, 95);
    }
  };

  const handleCanvasPaste = (e: React.ClipboardEvent<HTMLCanvasElement>) => {
    if (!device || inspectorMode) return;
    const pasted = e.clipboardData?.getData("text") ?? "";
    if (!pasted) return;
    e.preventDefault();
    flushPendingTypedChars();
    onManualTypeText(pasted);
  };

  const handleManualTypeSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!device || !manualTextInput) return;
    onManualTypeText(manualTextInput);
    setManualTextInput("");
  };

  const handleManualTypeWithEnter = () => {
    if (!device || !manualTextInput) return;
    onManualTypeAndEnter(manualTextInput);
    setManualTextInput("");
  };

  const triggerResolve = (
    decision: IncidentDecisionAction,
    guidanceText: string = ""
  ) => {
    onResolveRun(decision, operatorNote, guidanceText);
    setOperatorNote("");
    if (guidanceText) {
      setOperatorGuidance("");
    }
  };

  const handleSaveMissingCreds = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!onProvideRunCredentials) return;
    setSavingCreds(true);
    try {
      await onProvideRunCredentials({
        login: credLogin.trim(),
        password: credPassword,
      });
    } finally {
      setSavingCreds(false);
    }
  };

  return (
    <section className="make-phone-dock" aria-label="Живой экран смартфона">
      <div className="phone-dock-header">
        <div className="phone-device-selector-row">
          <span className={`status-dot ${device ? "online" : ""}`} />
          <select
            id="device-select"
            aria-label="Активное устройство"
            value={selectedDeviceId}
            onChange={(e) => onSelectDevice(e.target.value)}
          >
            {devices.length === 0 && <option value="">Нет активных устройств</option>}
            {devices.map((d) => (
              <option key={d.device_id} value={d.device_id}>
                {d.info.model} ({d.device_id})
              </option>
            ))}
          </select>
          <button
            type="button"
            className="mini-action-btn"
            onClick={() => setShowAdbConnect((v) => !v)}
            title="Подключить устройство по ADB"
          >
            + ADB
          </button>
        </div>

        <div className="phone-dock-meta-row">
          {device ? (
            <span className="meta-badge">
              Android {device.info.android_version} • 🔋{device.info.battery_level}% •{" "}
              {fpsCount} fps
            </span>
          ) : (
            <span className="meta-badge">Ожидание USB / PFDP...</span>
          )}
          <label className="overlay-toggle">
            <input
              type="checkbox"
              checked={inspectorMode}
              onChange={(e) => onToggleInspectorMode(e.target.checked)}
            />
            <span>Инспектор шагов</span>
          </label>
        </div>

        {showAdbConnect && (
          <form
            className="adb-inline-form"
            onSubmit={(e) => {
              e.preventDefault();
              if (adbSerial.trim()) {
                onConnectAdb(adbSerial.trim());
                setShowAdbConnect(false);
              }
            }}
          >
            <input
              type="text"
              value={adbSerial}
              onChange={(e) => setAdbSerial(e.target.value)}
              placeholder="ADB serial (emulator-5554)"
              aria-label="Серийный номер ADB устройства"
            />
            <button type="submit" className="btn btn-secondary btn-compact">
              Подключить
            </button>
          </form>
        )}
      </div>

      {inspectorMode && (
        <div className="inspector-active-banner" role="status">
          {inspecting
            ? "⏳ Режим Инспектора активен: сканирование UI и OCR..."
            : "🎯 Режим Инспектора активен: кликните по элементу экрана для вставки модуля на Canvas"}
        </div>
      )}

      {isPaused && activeRun && (
        <div
          className="operator-dock-alert"
          role="region"
          aria-label="Карточка решения оператора"
        >
          <div className="operator-alert-header">
            <strong>
              {isMissingCredentials
                ? `🗄️ Нужны доступы сущности (${activeRun.credential_request?.service_domain})`
                : `⚠ Пауза оператора (Ур.3) • Шаг ${Math.min(
                    activeRun.total_steps,
                    activeRun.current_step_index + 1
                  )}/${activeRun.total_steps}`}
            </strong>
          </div>

          {activeRun.security_hint_ru && (
            <div className="security-hint-pill" data-testid="security-gate-hint">
              🛡️ {activeRun.security_hint_ru}
            </div>
          )}

          <p className="operator-alert-msg">
            {activeRun.operator_message ??
              "Выполните ручное действие на экране смартфона ниже и продолжите сценарий."}
          </p>

          {(activeRun.ai_visual_diagnosis_ru ||
            activeRun.operator_question_ru ||
            (activeRun.ai_attempted_actions &&
              activeRun.ai_attempted_actions.length > 0)) && (
            <div
              className="security-hint-pill"
              data-testid="operator-ai-diagnosis-box"
            >
              {activeRun.ai_visual_diagnosis_ru && (
                <div>
                  <strong>📸 Скриншот AI:</strong> {activeRun.ai_visual_diagnosis_ru}
                </div>
              )}
              {activeRun.ai_attempted_actions &&
                activeRun.ai_attempted_actions.length > 0 && (
                  <div>
                    <strong>🤖 Попытки AI:</strong>{" "}
                    {activeRun.ai_attempted_actions.join(" · ")}
                  </div>
                )}
              {activeRun.operator_question_ru && (
                <div>
                  <strong>❓ Вопрос оператору:</strong> {activeRun.operator_question_ru}
                </div>
              )}
            </div>
          )}

          {isMissingCredentials && activeRun.credential_request ? (
            <form
              className="missing-creds-form"
              data-testid="operator-missing-credentials-form"
              onSubmit={(e) => void handleSaveMissingCreds(e)}
            >
              <input
                type="text"
                className="operator-note-input"
                aria-label="Логин для сохранения в БД"
                value={credLogin}
                onChange={(e) => setCredLogin(e.target.value)}
                placeholder={`Логин / Email для ${activeRun.credential_request.service_domain}`}
              />
              <input
                type="password"
                className="operator-note-input"
                aria-label="Пароль для сохранения в БД"
                value={credPassword}
                onChange={(e) => setCredPassword(e.target.value)}
                placeholder={`Пароль для ${activeRun.credential_request.service_domain}`}
              />
              <div className="operator-decision-row">
                <button
                  type="submit"
                  data-testid="save-run-credentials-btn"
                  className="btn btn-success btn-compact"
                  disabled={savingCreds || (!credLogin.trim() && !credPassword)}
                >
                  {savingCreds
                    ? "⏳ Запись в БД..."
                    : "💾 Сохранить в БД и продолжить"}
                </button>
                <button
                  type="button"
                  className="btn btn-secondary btn-compact"
                  onClick={() => triggerResolve("skip_step")}
                >
                  ⏭ Пропустить сервис
                </button>
                <button
                  type="button"
                  className="btn btn-danger btn-compact"
                  onClick={() => triggerResolve("fail_run")}
                >
                  ✕ Отмена
                </button>
              </div>
            </form>
          ) : (
            <>
              <input
                type="text"
                data-testid="operator-guidance-input"
                className="operator-note-input"
                value={operatorGuidance}
                onChange={(e) => setOperatorGuidance(e.target.value)}
                placeholder='Совет агенту (напр.: Нажми кнопку "Continue with Email" — агент повторит и проверит)...'
              />
              {operatorGuidance.trim() && (
                <div className="operator-decision-row">
                  <button
                    type="button"
                    data-testid="operator-teach-and-verify-btn"
                    className="btn btn-primary btn-compact"
                    onClick={() => triggerResolve("retry_step", operatorGuidance)}
                  >
                    🤖 Повторить совет оператора, перепроверить и запомнить
                  </button>
                </div>
              )}
              <input
                type="text"
                className="operator-note-input"
                value={operatorNote}
                onChange={(e) => setOperatorNote(e.target.value)}
                placeholder="Комментарий к ситуации (необязательно)..."
              />
              <div className="operator-decision-row">
                <button
                  type="button"
                  className="btn btn-success btn-compact"
                  onClick={() => triggerResolve("retry_step")}
                >
                  ▶ Повторить шаг и продолжить
                </button>
                <button
                  type="button"
                  className="btn btn-secondary btn-compact"
                  onClick={() => triggerResolve("skip_step")}
                >
                  ⏭ Пропустить
                </button>
                <button
                  type="button"
                  className="btn btn-danger btn-compact"
                  onClick={() => triggerResolve("fail_run")}
                >
                  ✕ Завершить
                </button>
              </div>
            </>
          )}
        </div>
      )}

      <div ref={stageRef} className="phone-stage-center">
        <div
          className={`phone-bezel ${canvasFocused ? "bezel-focused" : ""}`}
          data-aspect-ratio={`${screenWidth}/${screenHeight}`}
          style={fittedBezelStyle}
        >
          <canvas
            ref={canvasRef}
            tabIndex={0}
            aria-label="Экран смартфона для касаний и ввода с клавиатуры"
            width={screenWidth}
            height={screenHeight}
            className="phone-canvas"
            onFocus={() => setCanvasFocused(true)}
            onBlur={() => {
              flushPendingTypedChars();
              setCanvasFocused(false);
            }}
            onMouseDown={handleMouseDown}
            onMouseUp={handleMouseUp}
            onKeyDown={handleCanvasKeyDown}
            onPaste={handleCanvasPaste}
          />
        </div>
      </div>

      {inspectorMode && inspectedTarget && (
        <div
          className="inspector-card compact"
          role="region"
          aria-label="Найденный элемент экрана"
        >
          <div className="inspector-meta">
            <strong>
              [{inspectedTarget.source === "ui_tree" ? "UI" : "OCR"}]{" "}
              {inspectedTarget.label}
            </strong>
            {inspectedTarget.resourceId && (
              <span className="meta-badge"> ({inspectedTarget.resourceId})</span>
            )}
          </div>
          <div className="inspector-actions-row">
            {onAppendInspectedBlock && (
              <>
                <button
                  type="button"
                  className="btn btn-primary btn-compact"
                  onClick={() => onAppendInspectedBlock(inspectedTarget, "tap")}
                >
                  + Тап на Canvas
                </button>
                <button
                  type="button"
                  className="btn btn-secondary btn-compact"
                  onClick={() => onAppendInspectedBlock(inspectedTarget, "type")}
                >
                  + Ввод на Canvas
                </button>
                <button
                  type="button"
                  className="btn btn-secondary btn-compact"
                  onClick={() => onAppendInspectedBlock(inspectedTarget, "condition")}
                >
                  + Условие на Canvas
                </button>
              </>
            )}
            <button
              type="button"
              className="btn btn-secondary btn-compact"
              onClick={() => onInsertInspectedStep(inspectedTarget)}
            >
              + В YAML
            </button>
          </div>
        </div>
      )}

      <form className="manual-type-bar compact" onSubmit={handleManualTypeSubmit}>
        <input
          type="text"
          value={manualTextInput}
          onChange={(e) => setManualTextInput(e.target.value)}
          placeholder="⌨ Текст на Gboard..."
          aria-label="Ручной ввод текста на экран"
        />
        <button
          type="submit"
          className="btn btn-secondary btn-compact"
          disabled={!device || !manualTextInput}
        >
          Ввести
        </button>
        <button
          type="button"
          className="btn btn-primary btn-compact"
          disabled={!device || !manualTextInput}
          onClick={handleManualTypeWithEnter}
          title="Ввести текст и нажать Enter"
        >
          Ввести + ↵
        </button>
      </form>

      <div
        className="android-nav-row compact"
        role="group"
        aria-label="Системные кнопки Android"
      >
        <button
          type="button"
          className="btn btn-secondary btn-compact"
          disabled={!device}
          onClick={() => onPressSystemKey("back")}
        >
          ◀ Назад
        </button>
        <button
          type="button"
          className="btn btn-secondary btn-compact"
          disabled={!device}
          onClick={() => onPressSystemKey("home")}
        >
          ● Домой
        </button>
        <button
          type="button"
          className="btn btn-secondary btn-compact"
          disabled={!device}
          onClick={() => onPressSystemKey("backspace")}
        >
          ⌫
        </button>
        <button
          type="button"
          className="btn btn-secondary btn-compact"
          disabled={!device}
          onClick={() => onPressSystemKey("enter")}
        >
          ↵ Enter
        </button>
      </div>
    </section>
  );
};
