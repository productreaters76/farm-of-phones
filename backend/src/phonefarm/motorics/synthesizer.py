"""Biometric Human Motorics Synthesizer (2D Truncated Gaussian, Cubic Bezier, Fitts's Law)."""

from __future__ import annotations

import math
import random
from typing import Literal

from phonefarm.domain.pfdp import (
    KeystrokeItem,
    ScreenInfo,
    TouchPathCommandPayload,
    TouchPoint,
    TypeSequenceCommandPayload,
    UiBounds,
)
from phonefarm.domain.scenario import HumanProfile


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _minimum_jerk_progress(tau: float) -> float:
    """Flash & Hogan (1985) minimum-jerk trajectory profile s(tau) = 10*t^3 - 15*t^4 + 6*t^5."""
    t = _clamp(tau, 0.0, 1.0)
    return (t**3) * (10.0 - 15.0 * t + 6.0 * (t**2))


def _cubic_bezier(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    s: float,
) -> tuple[float, float]:
    u = 1.0 - s
    b0 = u**3
    b1 = 3.0 * (u**2) * s
    b2 = 3.0 * u * (s**2)
    b3 = s**3
    x = b0 * p0[0] + b1 * p1[0] + b2 * p2[0] + b3 * p3[0]
    y = b0 * p0[1] + b1 * p1[1] + b2 * p2[1] + b3 * p3[1]
    return (x, y)


class HumanMotoricsSynthesizer:
    """Generates human-indistinguishable touch paths, cognitive pauses, and typing rhythms."""

    def __init__(
        self,
        profile: HumanProfile | None = None,
        rng: random.Random | None = None,
    ) -> None:
        self.profile = profile or HumanProfile()
        self._rng = rng or random.Random()
        self._last_touch_pos: tuple[float, float] = (540.0, 1400.0)

    @property
    def last_touch_pos(self) -> tuple[float, float]:
        return self._last_touch_pos

    def compute_reading_pause_ms(self) -> int:
        low, high = self.profile.reading_pause_ms
        mean = (low + high) / 2.0
        sigma = max(20.0, (high - low) / 3.5)
        sampled = self._rng.gauss(mean, sigma)
        return int(round(_clamp(sampled, float(low), float(high))))

    def compute_fitts_delay_ms(
        self,
        target: UiBounds,
        prev_pos: tuple[float, float] | None = None,
    ) -> int:
        """Compute motor transfer + visual reaction time T = a + b * log2(1 + D / S) + noise."""
        origin = prev_pos if prev_pos is not None else self._last_touch_pos
        cx, cy = target.center
        distance = math.hypot(cx - origin[0], cy - origin[1])
        target_size = max(8.0, float(min(target.width, target.height)))

        a = self._rng.uniform(280.0, 520.0)
        b = self._rng.uniform(98.0, 138.0)
        noise = self._rng.gauss(0.0, 20.0)
        delay = a + b * math.log2(1.0 + distance / target_size) + noise
        return max(220, int(round(delay)))

    def _sample_safe_gaussian_point(self, bounds: UiBounds) -> tuple[float, float]:
        w = float(max(1, bounds.width))
        h = float(max(1, bounds.height))
        cx, cy = bounds.center

        safe_left = bounds.left + 0.15 * w
        safe_right = bounds.left + 0.85 * w
        safe_top = bounds.top + 0.15 * h
        safe_bottom = bounds.top + 0.85 * h

        mean_x = cx + 0.04 * w
        mean_y = cy + 0.03 * h
        sigma_base = max(1.5, self.profile.tap_gaussian_sigma * min(w, h))
        sigma_x = max(1.5, min(sigma_base, 0.24 * w))
        sigma_y = max(1.5, min(sigma_base, 0.24 * h))

        x = mean_x
        y = mean_y
        for _ in range(16):
            cand_x = self._rng.gauss(mean_x, sigma_x)
            cand_y = self._rng.gauss(mean_y, sigma_y)
            if safe_left <= cand_x <= safe_right and safe_top <= cand_y <= safe_bottom:
                x, y = cand_x, cand_y
                break
        else:
            x = _clamp(self._rng.uniform(safe_left, safe_right), safe_left, safe_right)
            y = _clamp(self._rng.uniform(safe_top, safe_bottom), safe_top, safe_bottom)

        if abs(x - cx) < 1e-4 and abs(y - cy) < 1e-4:
            x = _clamp(x + 0.73, safe_left, safe_right)
            y = _clamp(y - 0.51, safe_top, safe_bottom)

        return (round(x, 2), round(y, 2))

    def synthesize_tap(self, bounds: UiBounds) -> TouchPathCommandPayload:
        """Synthesize a realistic human finger contact & release inside target bounds."""
        w = float(max(1, bounds.width))
        h = float(max(1, bounds.height))
        safe_left = bounds.left + 0.15 * w
        safe_right = bounds.left + 0.85 * w
        safe_top = bounds.top + 0.15 * h
        safe_bottom = bounds.top + 0.85 * h

        x0, y0 = self._sample_safe_gaussian_point(bounds)
        duration_ms = self._rng.randint(58, 114)
        mid_count = self._rng.randint(2, 4)
        total_points = mid_count + 2

        points: list[TouchPoint] = []
        cur_x, cur_y = x0, y0

        for idx in range(total_points):
            if idx == 0:
                t_ms = 0
                pressure = round(self._rng.uniform(0.38, 0.50), 3)
                major = round(self._rng.uniform(10.4, 12.2), 2)
            elif idx == total_points - 1:
                t_ms = duration_ms
                jx = self._rng.uniform(-0.6, 0.6)
                jy = self._rng.uniform(-0.6, 0.6)
                cur_x = round(_clamp(cur_x + jx, safe_left, safe_right), 2)
                cur_y = round(_clamp(cur_y + jy, safe_top, safe_bottom), 2)
                pressure = 0.0
                major = 0.0
            else:
                frac = idx / (total_points - 1)
                t_ms = max(
                    points[-1].t_offset_ms + 8,
                    min(duration_ms - 6, int(round(duration_ms * frac))),
                )
                jx = self._rng.uniform(-0.9, 0.9)
                jy = self._rng.uniform(-0.9, 0.9)
                cur_x = round(_clamp(cur_x + jx, safe_left, safe_right), 2)
                cur_y = round(_clamp(cur_y + jy, safe_top, safe_bottom), 2)
                pressure = round(self._rng.uniform(0.70, 0.88), 3)
                major = round(self._rng.uniform(13.6, 16.0), 2)

            points.append(
                TouchPoint(
                    t_offset_ms=t_ms,
                    x=cur_x,
                    y=cur_y,
                    pressure=pressure,
                    touch_major=major,
                )
            )

        self._last_touch_pos = (cur_x, cur_y)
        return TouchPathCommandPayload(gesture_kind="tap", points=points)

    def synthesize_long_press(
        self,
        bounds: UiBounds,
        duration_ms: int = 750,
    ) -> TouchPathCommandPayload:
        """Synthesize a sustained human finger press with physiological micro-tremor."""
        hold_ms = max(350, int(duration_ms))
        w = float(max(1, bounds.width))
        h = float(max(1, bounds.height))
        safe_left = bounds.left + 0.15 * w
        safe_right = bounds.left + 0.85 * w
        safe_top = bounds.top + 0.15 * h
        safe_bottom = bounds.top + 0.85 * h

        x0, y0 = self._sample_safe_gaussian_point(bounds)
        hold_samples = max(6, min(20, hold_ms // 85))
        total_points = hold_samples + 2

        points: list[TouchPoint] = []
        cur_x, cur_y = x0, y0
        last_t = -1

        for idx in range(total_points):
            if idx == 0:
                t_ms = 0
                pressure = round(self._rng.uniform(0.42, 0.54), 3)
                major = round(self._rng.uniform(11.0, 12.8), 2)
            elif idx == total_points - 1:
                t_ms = max(last_t + 1, hold_ms)
                jx = self._rng.uniform(-0.5, 0.5)
                jy = self._rng.uniform(-0.5, 0.5)
                cur_x = round(_clamp(cur_x + jx, safe_left, safe_right), 2)
                cur_y = round(_clamp(cur_y + jy, safe_top, safe_bottom), 2)
                pressure = 0.0
                major = 0.0
            else:
                frac = idx / (total_points - 1)
                t_ms = max(last_t + 15, min(hold_ms - 10, int(round(hold_ms * frac))))
                cur_x = round(
                    _clamp(x0 + self._rng.gauss(0.0, 0.55), safe_left, safe_right), 2
                )
                cur_y = round(
                    _clamp(y0 + self._rng.gauss(0.0, 0.55), safe_top, safe_bottom), 2
                )
                pressure = round(self._rng.uniform(0.76, 0.91), 3)
                major = round(self._rng.uniform(14.5, 16.8), 2)

            last_t = t_ms
            points.append(
                TouchPoint(
                    t_offset_ms=t_ms,
                    x=cur_x,
                    y=cur_y,
                    pressure=pressure,
                    touch_major=major,
                )
            )

        self._last_touch_pos = (cur_x, cur_y)
        return TouchPathCommandPayload(gesture_kind="long_press", points=points)

    def synthesize_point_tap(
        self,
        x: float,
        y: float,
        screen: ScreenInfo,
    ) -> TouchPathCommandPayload:
        """Synthesize a human tap around a manual operator point on the canvas."""
        pad = 14
        bounds = UiBounds(
            left=max(0, int(round(x)) - pad),
            top=max(0, int(round(y)) - pad),
            right=min(screen.width, int(round(x)) + pad),
            bottom=min(screen.height, int(round(y)) + pad),
        )
        return self.synthesize_tap(bounds)

    def synthesize_swipe_between(
        self,
        start: tuple[float, float],
        end: tuple[float, float],
        screen: ScreenInfo,
    ) -> TouchPathCommandPayload:
        """Synthesize a curved Cubic Bezier swipe with bell-shaped minimum-jerk speed."""
        dx = end[0] - start[0]
        dy = end[1] - start[1]
        chord_len = max(12.0, math.hypot(dx, dy))
        ux = dx / chord_len
        uy = dy / chord_len
        nx = -uy
        ny = ux

        curv_low, curv_high = self.profile.swipe_curvature
        curvature = self._rng.uniform(curv_low, curv_high)
        arc_sign = 1.0 if self._rng.random() < 0.72 else -1.0
        arc_offset = arc_sign * max(36.0, curvature * chord_len)

        p1 = (
            start[0] + 0.32 * dx + 1.12 * arc_offset * nx,
            start[1] + 0.32 * dy + 1.12 * arc_offset * ny,
        )
        p2 = (
            start[0] + 0.68 * dx + 0.96 * arc_offset * nx,
            start[1] + 0.68 * dy + 0.96 * arc_offset * ny,
        )

        duration_ms = int(
            round(_clamp(240.0 + 0.19 * chord_len + self._rng.uniform(-35.0, 45.0), 300.0, 620.0))
        )
        num_points = int(round(_clamp(duration_ms / 11.0, 30.0, 56.0)))

        points: list[TouchPoint] = []
        last_t = -1
        for i in range(num_points):
            tau = i / (num_points - 1)
            t_ms = int(round(duration_ms * tau))
            if t_ms <= last_t:
                t_ms = last_t + 1
            last_t = t_ms

            s = _minimum_jerk_progress(tau)
            bx, by = _cubic_bezier(start, p1, p2, end, s)

            envelope = math.sin(math.pi * tau)
            tremor_x = self._rng.gauss(0.0, 0.85) * envelope
            tremor_y = self._rng.gauss(0.0, 0.85) * envelope

            px = round(_clamp(bx + tremor_x, 4.0, float(screen.width - 4)), 2)
            py = round(_clamp(by + tremor_y, 4.0, float(screen.height - 4)), 2)

            if i == num_points - 1:
                pressure = 0.0
                major = 0.0
            else:
                pressure = round(
                    _clamp(0.45 + 0.38 * envelope + self._rng.uniform(-0.03, 0.03), 0.32, 0.94),
                    3,
                )
                major = round(11.5 + 4.2 * envelope, 2)

            points.append(
                TouchPoint(
                    t_offset_ms=t_ms,
                    x=px,
                    y=py,
                    pressure=pressure,
                    touch_major=major,
                )
            )

        self._last_touch_pos = (points[-1].x, points[-1].y)
        return TouchPathCommandPayload(gesture_kind="swipe", points=points)

    def synthesize_swipe(
        self,
        screen: ScreenInfo,
        direction: Literal["up", "down", "left", "right"],
        distance_ratio: float = 0.55,
    ) -> TouchPathCommandPayload:
        """Synthesize a directional human thumb swipe across the given screen."""
        w = float(screen.width)
        h = float(screen.height)
        ratio = _clamp(distance_ratio, 0.15, 0.85)

        if direction == "up":
            span = ratio * h
            x_start = w * self._rng.uniform(0.48, 0.60)
            y_start = h * self._rng.uniform(0.74, 0.82)
            x_end = x_start + self._rng.uniform(-42.0, 28.0)
            y_end = _clamp(y_start - span, 0.10 * h, 0.45 * h)
        elif direction == "down":
            span = ratio * h
            x_start = w * self._rng.uniform(0.46, 0.58)
            y_start = h * self._rng.uniform(0.22, 0.30)
            x_end = x_start + self._rng.uniform(-35.0, 35.0)
            y_end = _clamp(y_start + span, 0.55 * h, 0.88 * h)
        elif direction == "left":
            span = ratio * w
            x_start = w * self._rng.uniform(0.78, 0.88)
            y_start = h * self._rng.uniform(0.46, 0.56)
            x_end = _clamp(x_start - span, 0.10 * w, 0.40 * w)
            y_end = y_start + self._rng.uniform(-32.0, 28.0)
        else:  # right
            span = ratio * w
            x_start = w * self._rng.uniform(0.14, 0.24)
            y_start = h * self._rng.uniform(0.46, 0.56)
            x_end = _clamp(x_start + span, 0.60 * w, 0.90 * w)
            y_end = y_start + self._rng.uniform(-28.0, 32.0)

        return self.synthesize_swipe_between((x_start, y_start), (x_end, y_end), screen)

    def synthesize_typing(self, text: str) -> TypeSequenceCommandPayload:
        """Synthesize character-by-character human typing rhythm (UTF-8 / Cyrillic & ASCII)."""
        if not text:
            raise ValueError("Cannot synthesize typing for empty string")

        wpm_low, wpm_high = self.profile.typing_wpm_range
        wpm = self._rng.uniform(float(wpm_low), float(wpm_high))
        base_delay = 60000.0 / max(20.0, wpm * 6.5)

        keystrokes: list[KeystrokeItem] = []
        for idx, ch in enumerate(text):
            if idx == 0:
                delay_ms = self._rng.randint(75, 165)
            else:
                jitter = self._rng.gauss(0.0, 28.0)
                delay = base_delay + jitter
                if ch.isupper():
                    delay += self._rng.uniform(45.0, 95.0)
                elif not ch.isalnum():
                    delay += self._rng.uniform(70.0, 145.0)
                if ch in (" ", ".", "@", "_", "-") or self._rng.random() < 0.14:
                    delay += self._rng.uniform(110.0, 240.0)
                delay_ms = int(round(_clamp(delay, 45.0, 620.0)))

            hold_ms = int(round(_clamp(self._rng.gauss(64.0, 14.0), 38.0, 145.0)))
            keystrokes.append(
                KeystrokeItem(char=ch, delay_before_ms=delay_ms, hold_ms=hold_ms)
            )

        return TypeSequenceCommandPayload(keystrokes=keystrokes)
