"""Unit tests for VirtualAndroidSimulator screens, Google Registration flow, and PFVF frames."""

from __future__ import annotations

import random

from phonefarm.domain.pfdp import PfvfCodec, decode_pfvf_frame
from phonefarm.domain.scenario import ElementSelector, HumanProfile
from phonefarm.motorics.synthesizer import HumanMotoricsSynthesizer
from phonefarm.simulator.device_state import VirtualAndroidStateMachine


def _find_node(sim: VirtualAndroidStateMachine, selector: ElementSelector):  # type: ignore[no-untyped-def]
    hierarchy = sim.get_hierarchy()
    for node in hierarchy.nodes:
        if selector.matches(node):
            return node
    raise AssertionError(f"Element not found for selector {selector} on screen {sim.screen_id}")


def test_virtual_android_simulator_full_google_registration_state_machine() -> None:
    sim = VirtualAndroidStateMachine(device_id="sim-pixel7-01")
    synth = HumanMotoricsSynthesizer(profile=HumanProfile(), rng=random.Random(1234))

    # Initial frame must decode cleanly as 1080x2400 PFVF
    initial_pfvf = sim.render_pfvf_frame()
    decoded = decode_pfvf_frame(initial_pfvf)
    assert decoded.codec == PfvfCodec.SVG
    assert decoded.width == 1080
    assert decoded.height == 2400
    assert b"<svg" in decoded.payload

    # 1. Launch Settings -> Add Google Account
    sim.launch_app("com.android.settings", screen_hint="accounts_add_google")
    create_btn = _find_node(sim, ElementSelector(text_contains="Создать аккаунт"))
    sim.apply_touch_path(synth.synthesize_tap(create_btn.bounds))

    personal_item = _find_node(sim, ElementSelector(text_contains="Для личного использования"))
    sim.apply_touch_path(synth.synthesize_tap(personal_item.bounds))

    # 2. Enter First & Last Name
    first_field = _find_node(sim, ElementSelector(resource_id="firstName"))
    sim.apply_touch_path(synth.synthesize_tap(first_field.bounds))
    sim.apply_type_sequence(synth.synthesize_typing("Alexey"))

    last_field = _find_node(sim, ElementSelector(resource_id="lastName"))
    sim.apply_touch_path(synth.synthesize_tap(last_field.bounds))
    sim.apply_type_sequence(synth.synthesize_typing("Smirnov"))

    next_btn = _find_node(sim, ElementSelector(text="Далее"))
    sim.apply_touch_path(synth.synthesize_tap(next_btn.bounds))

    # 3. Enter Birthday & Gender (including dropdown popups)
    day_field = _find_node(sim, ElementSelector(resource_id="day"))
    sim.apply_touch_path(synth.synthesize_tap(day_field.bounds))
    sim.apply_type_sequence(synth.synthesize_typing("14"))

    month_btn = _find_node(sim, ElementSelector(resource_id="month"))
    sim.apply_touch_path(synth.synthesize_tap(month_btn.bounds))
    may_opt = _find_node(sim, ElementSelector(text="Май"))
    sim.apply_touch_path(synth.synthesize_tap(may_opt.bounds))

    year_field = _find_node(sim, ElementSelector(resource_id="year"))
    sim.apply_touch_path(synth.synthesize_tap(year_field.bounds))
    sim.apply_type_sequence(synth.synthesize_typing("1996"))

    gender_btn = _find_node(sim, ElementSelector(resource_id="gender"))
    sim.apply_touch_path(synth.synthesize_tap(gender_btn.bounds))
    male_opt = _find_node(sim, ElementSelector(text="Мужской"))
    sim.apply_touch_path(synth.synthesize_tap(male_opt.bounds))

    sim.apply_touch_path(synth.synthesize_tap(_find_node(sim, ElementSelector(text="Далее")).bounds))

    # 4. Enter Username
    user_field = _find_node(sim, ElementSelector(resource_id="username"))
    sim.apply_touch_path(synth.synthesize_tap(user_field.bounds))
    sim.apply_type_sequence(synth.synthesize_typing("alexey.smirnov.1996.dev"))
    sim.apply_touch_path(synth.synthesize_tap(_find_node(sim, ElementSelector(text="Далее")).bounds))

    # 5. Enter Password
    pass_field = _find_node(sim, ElementSelector(resource_id="passwd"))
    sim.apply_touch_path(synth.synthesize_tap(pass_field.bounds))
    sim.apply_type_sequence(synth.synthesize_typing("Str0ng!HumanPass26"))
    sim.apply_touch_path(synth.synthesize_tap(_find_node(sim, ElementSelector(text="Далее")).bounds))

    # 6. Privacy & Terms: "Принимаю" MUST be unavailable before upward Bezier swipe
    pre_scroll_nodes = sim.get_hierarchy().nodes
    assert not any("Принимаю" in n.text for n in pre_scroll_nodes)

    swipe_up = synth.synthesize_swipe(screen=sim.screen_info, direction="up", distance_ratio=0.55)
    sim.apply_touch_path(swipe_up)

    accept_btn = _find_node(sim, ElementSelector(text_contains="Принимаю"))
    sim.apply_touch_path(synth.synthesize_tap(accept_btn.bounds))

    # 7. Final confirmation screen
    success_node = _find_node(sim, ElementSelector(text_contains="Аккаунт Google добавлен"))
    assert "Аккаунт Google добавлен" in success_node.text
    final_frame = decode_pfvf_frame(sim.render_pfvf_frame())
    assert b"alexey.smirnov.1996.dev@gmail.com" in final_frame.payload
