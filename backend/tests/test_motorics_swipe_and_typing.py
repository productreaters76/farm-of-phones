"""Biometric unit tests for Cubic Bezier swipes (minimum-jerk profile) and human typing cadence."""

from __future__ import annotations

import math
import random
import statistics

from phonefarm.domain.pfdp import ScreenInfo
from phonefarm.domain.scenario import HumanProfile
from phonefarm.motorics.synthesizer import HumanMotoricsSynthesizer


def _point_to_line_distance(
    px: float, py: float, x1: float, y1: float, x2: float, y2: float
) -> float:
    dx = x2 - x1
    dy = y2 - y1
    length = math.hypot(dx, dy)
    if length == 0:
        return math.hypot(px - x1, py - y1)
    return abs(dy * px - dx * py + x2 * y1 - y2 * x1) / length


def test_cubic_bezier_swipe_is_curved_and_follows_minimum_jerk_velocity() -> None:
    synth = HumanMotoricsSynthesizer(profile=HumanProfile(), rng=random.Random(777))
    screen = ScreenInfo(width=1080, height=2400)

    swipe = synth.synthesize_swipe(screen=screen, direction="up", distance_ratio=0.55)
    assert swipe.gesture_kind == "swipe"
    assert 25 <= len(swipe.points) <= 65

    p0 = swipe.points[0]
    pn = swipe.points[-1]
    # Upward finger swipe moves from lower half toward upper half of screen
    assert p0.y > pn.y
    assert (p0.y - pn.y) > 0.40 * screen.height
    assert pn.pressure == 0.0

    # Verify non-linear Bezier arc (cannot be a robotic straight line)
    deviations = [
        _point_to_line_distance(p.x, p.y, p0.x, p0.y, pn.x, pn.y) for p in swipe.points[1:-1]
    ]
    assert max(deviations) >= 25.0

    # Verify bell-shaped minimum-jerk speed profile: peak speed in middle > start & end speeds
    segment_speeds: list[float] = []
    for a, b in zip(swipe.points[:-1], swipe.points[1:], strict=True):
        dt = max(1, b.t_offset_ms - a.t_offset_ms)
        dist = math.hypot(b.x - a.x, b.y - a.y)
        segment_speeds.append(dist / dt)

    n = len(segment_speeds)
    start_speed = statistics.mean(segment_speeds[: max(2, n // 6)])
    mid_speed = statistics.mean(segment_speeds[n // 3 : 2 * n // 3])
    end_speed = statistics.mean(segment_speeds[-max(2, n // 6) :])

    assert mid_speed > start_speed * 1.4
    assert mid_speed > end_speed * 1.4


def test_human_typing_cadence_supports_latin_cyrillic_and_punctuation() -> None:
    synth = HumanMotoricsSynthesizer(profile=HumanProfile(), rng=random.Random(99))
    text = "Алексей_Smirnov!1996"
    seq = synth.synthesize_typing(text)

    reconstructed = "".join(k.char for k in seq.keystrokes)
    assert reconstructed == text

    delays = [k.delay_before_ms for k in seq.keystrokes[1:]]
    holds = [k.hold_ms for k in seq.keystrokes]

    assert all(35 <= h <= 160 for h in holds)
    assert all(40 <= d <= 650 for d in delays)
    assert statistics.pstdev(delays) > 15.0
