import React, { useEffect, useRef, useState } from "react";
import {
  PFVF_CODEC_H264,
  isAnnexBKeyframe,
  type DecodedPfvfFrame,
  type DeviceSnapshot,
  type InspectedTarget,
  type MotoricsOverlay,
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
  device: DeviceSnapshot | null;
  latestFrame: DecodedPfvfFrame | null;
  overlay: MotoricsOverlay | null;
  showOverlay: boolean;
  onToggleOverlay: (next: boolean) => void;
  inspectorMode: boolean;
  onToggleInspectorMode: (next: boolean) => void;
  inspectedTarget: InspectedTarget | null;
  onInspectPoint: (x: number, y: number) => void;
  onInsertInspectedStep: (target: InspectedTarget) => void;
  onManualTap: (x: number, y: number) => void;
  onManualSwipe: (x1: number, y1: number, x2: number, y2: number) => void;
}

export const DeviceScreenCanvas: React.FC<Props> = ({
  device,
  latestFrame,
  overlay,
  showOverlay,
  onToggleOverlay,
  inspectorMode,
  onToggleInspectorMode,
  inspectedTarget,
  onInspectPoint,
  onInsertInspectedStep,
  onManualTap,
  onManualSwipe,
}) => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const lastImageRef = useRef<CanvasImageSource | null>(null);
  const h264DecoderRef = useRef<WebCodecsDecoderLike | null>(null);
  const h264GotKeyframeRef = useRef<boolean>(false);
  const dragStartRef = useRef<{ x: number; y: number } | null>(null);
  const [fpsCount, setFpsCount] = useState<number>(0);
  const frameCounterRef = useRef<number>(0);

  const screenWidth = device?.info.screen.width ?? 1080;
  const screenHeight = device?.info.screen.height ?? 2400;

  useEffect(() => {
    const timer = window.setInterval(() => {
      setFpsCount(frameCounterRef.current);
      frameCounterRef.current = 0;
    }, 1000);
    return () => {
      window.clearInterval(timer);
      if (h264DecoderRef.current && h264DecoderRef.current.state !== "closed") {
        h264DecoderRef.current.close();
      }
      h264DecoderRef.current = null;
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
      ctx.fillStyle = "#0f172a";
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
      ctx.fillStyle = "rgba(56, 189, 248, 0.16)";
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
    const objectUrl = URL.createObjectURL(blob);
    const img = new Image();
    img.onload = () => {
      lastImageRef.current = img;
      paintCanvas();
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
    const dist = Math.hypot(end.x - start.x, end.y - start.y);
    if (dist >= 45) {
      onManualSwipe(start.x, start.y, end.x, end.y);
    } else {
      onManualTap(end.x, end.y);
    }
  };

  return (
    <section className="phone-panel" aria-label="Живой экран смартфона">
      <div className="phone-panel-header">
        <div>
          <span className="status-dot online" />
          <strong>{device ? device.info.model : "Ожидание подключения..."}</strong>
          {device && (
            <span className="meta-badge">
              {device.info.screen.width}×{device.info.screen.height} • Android{" "}
              {device.info.android_version} • {fpsCount} кадр/с
            </span>
          )}
        </div>
        <div className="toggle-row">
          <label className="overlay-toggle">
            <input
              type="checkbox"
              checked={showOverlay}
              onChange={(e) => onToggleOverlay(e.target.checked)}
            />
            <span>Траектории моторики</span>
          </label>
          <label className="overlay-toggle">
            <input
              type="checkbox"
              checked={inspectorMode}
              onChange={(e) => onToggleInspectorMode(e.target.checked)}
            />
            <span>Инспектор шагов (UI + OCR)</span>
          </label>
        </div>
      </div>

      <div className="phone-bezel">
        <canvas
          ref={canvasRef}
          width={screenWidth}
          height={screenHeight}
          className="phone-canvas"
          onMouseDown={handleMouseDown}
          onMouseUp={handleMouseUp}
        />
      </div>

      {inspectorMode && inspectedTarget && (
        <div className="inspector-card" role="region" aria-label="Найденный элемент экрана">
          <div className="inspector-meta">
            <strong>
              [{inspectedTarget.source === "ui_tree" ? "UI-дерево" : "OCR Зрение"}]{" "}
              {inspectedTarget.label}
            </strong>
            {inspectedTarget.resourceId && (
              <span className="var-code">id: {inspectedTarget.resourceId}</span>
            )}
          </div>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => onInsertInspectedStep(inspectedTarget)}
          >
            + Вставить шаг в YAML
          </button>
        </div>
      )}

      <p className="phone-hint">
        {inspectorMode
          ? "Режим Инспектора: кликните по любой кнопке или тексту на экране, чтобы сгенерировать шаг YAML."
          : "Поддерживается ручной клик и свайп мышью прямо по экрану (через синтезатор человеческой моторики)."}
      </p>
    </section>
  );
};
