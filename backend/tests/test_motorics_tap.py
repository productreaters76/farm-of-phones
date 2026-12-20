"""Statistical and biometric unit tests for Gaussian taps and Fitts's Law pauses (Phase 2.1)."""

from __future__ import annotations

import random
import statistics

from phonefarm.domain.pfdp import UiBounds
from phonefarm.domain.scenario import HumanProfile
from phonefarm.motorics.synthesizer import HumanMotoricsSynthesizer


def test_gaussian_tap_200_samples_never_overflow_and_never_repeat_exact_center() -> None:
    rng = random.Random(20261219)
    synth = HumanMotoricsSynthesizer(profile=HumanProfile(), rng=rng)
    bounds = UiBounds(left=100, top=1800, right=500, bottom=1960)  # 400 x 160 button

    safe_left = bounds.left + 0.15 * bounds.width
    safe_right = bounds.left + 0.85 * bounds.width
    safe_top = bounds.top + 0.15 * bounds.height
    safe_bottom = bounds.top + 0.85 * bounds.height
    cx, cy = bounds.center

    xs: list[float] = []
    ys: list[float] = []

    for _ in range(200):
        tap_cmd = synth.synthesize_tap(bounds)
        assert tap_cmd.gesture_kind == "tap"
        assert 4 <= len(tap_cmd.points) <= 7

        # Monotonic timestamps and realistic tap duration (50..130 ms)
        offsets = [p.t_offset_ms for p in tap_cmd.points]
        assert offsets[0] == 0
        assert offsets == sorted(offsets)
        assert 50 <= offsets[-1] <= 130

        # Touch release must drop pressure to 0.0
        assert tap_cmd.points[0].pressure > 0.0
        assert max(p.pressure for p in tap_cmd.points[:-1]) >= 0.65
        assert tap_cmd.points[-1].pressure == 0.0
        assert tap_cmd.points[-1].touch_major == 0.0

        start_x = tap_cmd.points[0].x
        start_y = tap_cmd.points[0].y
        assert safe_left <= start_x <= safe_right
        assert safe_top <= start_y <= safe_bottom
        xs.append(start_x)
        ys.append(start_y)

    # Non-zero variance (never hitting identical dead-center pixel)
    assert statistics.pstdev(xs) > 10.0
    assert statistics.pstdev(ys) > 4.0
    exact_center_hits = sum(1 for x, y in zip(xs, ys, strict=True) if x == cx and y == cy)
    assert exact_center_hits == 0


def test_fitts_law_pause_increases_with_distance_and_smaller_target() -> None:
    synth_near = HumanMotoricsSynthesizer(profile=HumanProfile(), rng=random.Random(42))
    synth_far = HumanMotoricsSynthesizer(profile=HumanProfile(), rng=random.Random(42))

    large_near_btn = UiBounds(left=200, top=500, right=600, bottom=700)
    small_far_btn = UiBounds(left=850, top=2150, right=930, bottom=2210)

    near_samples = [
        synth_near.compute_fitts_delay_ms(prev_pos=(380.0, 580.0), target=large_near_btn)
        for _ in range(50)
    ]
    far_samples = [
        synth_far.compute_fitts_delay_ms(prev_pos=(100.0, 150.0), target=small_far_btn)
        for _ in range(50)
    ]

    assert min(near_samples) >= 220
    assert statistics.mean(far_samples) > statistics.mean(near_samples) + 180
