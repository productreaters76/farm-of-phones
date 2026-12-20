import React, { useEffect, useRef, useState } from "react";
import type { DecodedPfvfFrame, DeviceSnapshot, MotoricsOverlay } from "../types/protocol";

interface Props {
  device: DeviceSnapshot | null;
  latestFrame: DecodedPfvfFrame | null;
  overlay: MotoricsOverlay | null;
  showOverlay: boolean;
  onToggleOverlay: (next: boolean) => void;
  onManualTap: (x: number, y: number) => void;
  onManualSwipe: (x1: number, y1: number, x2: number, y2: number) => void;
}

export const DeviceScreenCanvas: React.FC<Props> = ({
  device,
  latestFrame,
  overlay,
  showOverlay,
  onToggleOverlay,
  onManualTap,
  onManualSwipe,
}) => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const lastImageRef = useRef<HTMLImageElement | null>(null);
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
    return () => window.clearInterval(timer);
  }, []);

  const paintCanvas = () => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    ctx.clearRect(0, 0, canvas.width, canvas.height);
    if (lastImageRef.current) {
      ctx.drawImage(lastImageRef.current, 0, 0, canvas.width, canvas.height);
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
  }, [overlay, showOverlay, device]);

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
        <label className="overlay-toggle">
          <input
            type="checkbox"
            checked={showOverlay}
            onChange={(e) => onToggleOverlay(e.target.checked)}
          />
          <span>Траектории моторики (Безье / Гаусс)</span>
        </label>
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
      <p className="phone-hint">
        Поддерживается ручной клик и свайп мышью прямо по экрану (через синтезатор человеческой
        моторики).
      </p>
    </section>
  );
};
