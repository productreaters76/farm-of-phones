"""Automated 10-point stealth & readiness diagnostic for flashed Android phones (Track B).

Supports Google Pixel 10 series (`Pixel 10 / 10 Pro / 10 Pro XL / 10a`), Pixel 6a / 7 / 8 / 9 / 5,
and OnePlus unlocked devices flashed with `KernelSU-Next + SUSFS + TrickyStore`.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from typing import Any

_WM_SIZE_RE = re.compile(r"(\d+)x(\d+)")


def evaluate_stealth_probes(probes: dict[str, str]) -> dict[str, Any]:
    """Pure evaluator inspecting 10 mandatory stealth, root, uinput, thermal, and radio checks."""
    model = probes.get("model", "").strip()
    is_pixel_10 = "pixel 10" in model.lower()
    has_init_boot = probes.get("ab_init_boot_present", "").strip().lower() == "true" or is_pixel_10
    partition_profile = "modern_gki_init_boot" if has_init_boot else "legacy_boot_img"

    temp_tenths = int(probes.get("battery_temp_tenths", "250") or "250")
    temp_c = temp_tenths / 10.0
    bat_level = int(probes.get("battery_level", "50") or "50")
    charge_opt_active = probes.get(
        "charge_optimization_mode", ""
    ).strip() == "1" or probes.get("charging_policy", "").strip() in {"1", "2", "3"}
    wm_match = _WM_SIZE_RE.search(probes.get("wm_size", ""))

    checks: list[dict[str, Any]] = [
        {
            "id": "1_root_kernelsu_uid0",
            "title": "Ядерный Root (KernelSU uid=0 доступен для демона)",
            "passed": "uid=0" in probes.get("root_id", ""),
        },
        {
            "id": "2_uinput_character_device",
            "title": "Доступность ядерного мультитача /dev/uinput на запись",
            "passed": probes.get("uinput_writable", "").strip() == "writable",
        },
        {
            "id": "3_selinux_enforcing",
            "title": "Режим SELinux строго Enforcing (не Permissive)",
            "passed": probes.get("selinux_mode", "").strip().lower() == "enforcing",
        },
        {
            "id": "4_no_unprivileged_su_leak",
            "title": "Скрытие бинарника su от обычных непривилегированных приложений (SUSFS)",
            "passed": probes.get("unprivileged_which_su", "").strip() == "",
        },
        {
            "id": "5_verified_boot_green",
            "title": "Статус загрузчика ro.boot.verifiedbootstate=green (TrickyStore)",
            "passed": probes.get("verified_boot_state", "").strip().lower() == "green",
        },
        {
            "id": "6_wifi_radio_disabled_no_bssid_leak",
            "title": "Wi-Fi на смартфоне выключен (защита от утечки домашнего/офисного BSSID)",
            "passed": "disabled" in probes.get("wifi_state", "").lower(),
        },
        {
            "id": "7_battery_thermal_safe",
            "title": "Температура АКБ в безопасной зоне (< 42.0 °C)",
            "passed": temp_c < 42.0,
        },
        {
            "id": "8_battery_charge_limit",
            "title": "Уровень заряда АКБ под контролем Bypass Charging / ACC (35%..85%)",
            "passed": (35 <= bat_level <= 85) or (bat_level >= 35 and charge_opt_active),
        },
        {
            "id": "9_screen_geometry_valid",
            "title": "Корректное определение геометрии дисплея (wm size)",
            "passed": wm_match is not None,
        },
        {
            "id": "10_kernel_aarch64_ready",
            "title": "Архитектура ядра aarch64 совместима со статическим arm64 агентом",
            "passed": "aarch64" in probes.get("kernel_uname", "").lower(),
        },
    ]

    passed_count = sum(1 for c in checks if c["passed"])
    return {
        "model": model or "Unknown Android",
        "android_version": probes.get("android_version", ""),
        "is_pixel_10_family": is_pixel_10,
        "partition_profile": partition_profile,
        "temperature_celsius": temp_c,
        "battery_level": bat_level,
        "passed_count": passed_count,
        "total_checks": len(checks),
        "all_passed": passed_count == len(checks),
        "checks": checks,
    }


def _adb_shell(serial: str, cmd: str) -> str:
    base = ["adb"]
    if serial:
        base.extend(["-s", serial])
    base.extend(["shell", cmd])
    proc = subprocess.run(base, capture_output=True, text=True, timeout=8.0, check=False)
    return proc.stdout.strip()


def collect_live_adb_probes(serial: str = "") -> dict[str, str]:
    batt = _adb_shell(serial, "dumpsys battery")
    temp_m = re.search(r"^\s*temperature:\s*(\d+)", batt, re.MULTILINE)
    lvl_m = re.search(r"^\s*level:\s*(\d+)", batt, re.MULTILINE)
    policy_m = re.search(r"^\s*Charging policy:\s*(\d+)", batt, re.MULTILINE)
    charge_opt = _adb_shell(serial, "settings get secure charge_optimization_mode")
    init_boot_chk = _adb_shell(
        serial,
        "ls /dev/block/by-name/init_boot_a >/dev/null 2>&1 && echo true || echo false",
    )
    uinput_chk = _adb_shell(
        serial,
        "su -c 'test -w /dev/uinput && echo writable || echo denied'",
    )
    unpriv_su = _adb_shell(
        serial,
        "su 10200 -c 'which su' 2>/dev/null || true",
    )
    wifi_state = _adb_shell(
        serial,
        "cmd wifi status 2>/dev/null | head -n 1 || dumpsys wifi | head -n 3",
    )
    return {
        "model": _adb_shell(serial, "getprop ro.product.model"),
        "device_codename": _adb_shell(serial, "getprop ro.product.device"),
        "android_version": _adb_shell(serial, "getprop ro.build.version.release"),
        "kernel_uname": _adb_shell(serial, "uname -a"),
        "ab_init_boot_present": init_boot_chk,
        "root_id": _adb_shell(serial, "su -c id"),
        "uinput_writable": uinput_chk,
        "selinux_mode": _adb_shell(serial, "getenforce"),
        "unprivileged_which_su": unpriv_su,
        "verified_boot_state": _adb_shell(serial, "getprop ro.boot.verifiedbootstate"),
        "wifi_state": wifi_state,
        "battery_temp_tenths": temp_m.group(1) if temp_m else "250",
        "battery_level": lvl_m.group(1) if lvl_m else "50",
        "charging_policy": policy_m.group(1) if policy_m else "0",
        "charge_optimization_mode": charge_opt if charge_opt.isdigit() else "0",
        "wm_size": _adb_shell(serial, "wm size"),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Verify 10 stealth Root & /dev/uinput criteria on connected Android phone"
    )
    parser.add_argument("--serial", default="", help="Optional ADB serial")
    parser.add_argument("--json", action="store_true", help="Output JSON report")
    args = parser.parse_args()

    probes = collect_live_adb_probes(args.serial)
    report = evaluate_stealth_probes(probes)
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(
            f"=== Проверка смартфона {report['model']} (профиль: {report['partition_profile']}) ==="
        )
        for c in report["checks"]:
            mark = "PASS" if c["passed"] else "FAIL"
            print(f"[{mark}] {c['title']}")
        print(f"Итог: {report['passed_count']}/{report['total_checks']}")
    sys.exit(0 if report["all_passed"] else 1)


if __name__ == "__main__":
    main()
