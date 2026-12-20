"""Cross-distro preflight capability checker for any Linux machine, Wi-Fi stand, or server.

Uses only the Python standard library so it can run on a fresh Ubuntu, Debian, Rocky,
or Arch Linux machine before installing project dependencies.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
from pathlib import Path
from typing import Any

DEFAULT_UDEV_DIRS: tuple[Path, ...] = (
    Path("/etc/udev/rules.d"),
    Path("/usr/lib/udev/rules.d"),
    Path("/lib/udev/rules.d"),
)


def _detect_android_udev(rule_paths: list[Path]) -> bool:
    markers = ("18d1", "phonefarm", "android", "adbusers")
    for p in rule_paths:
        try:
            if p.is_file():
                text = p.read_text(encoding="utf-8", errors="ignore").lower()
                if any(m in text for m in markers):
                    return True
            elif p.is_dir():
                for child in p.glob("*.rules"):
                    text = child.read_text(encoding="utf-8", errors="ignore").lower()
                    if any(m in text for m in markers):
                        return True
        except OSError:
            continue
    return False


def analyze_host_environment(
    *,
    kvm_path: Path = Path("/dev/kvm"),
    dri_dir: Path = Path("/dev/dri"),
    proc_filesystems_text: str | None = None,
    udev_rules_paths: list[Path] | None = None,
) -> dict[str, Any]:
    """Inspect host OS capabilities for both Phone-Free (Track A) and Physical Phone (Track B)."""
    kvm_exists = kvm_path.exists()
    kvm_accessible = kvm_exists and os.access(kvm_path, os.R_OK | os.W_OK)

    dri_available = False
    if dri_dir.is_dir():
        with_render = list(dri_dir.glob("renderD*"))
        dri_available = any(os.access(n, os.R_OK | os.W_OK) for n in with_render)

    if proc_filesystems_text is None:
        try:
            proc_filesystems_text = Path("/proc/filesystems").read_text(encoding="utf-8")
        except OSError:
            proc_filesystems_text = ""

    binderfs_supported = any(
        line.strip().endswith("\tbinder") or line.strip() == "binder"
        for line in proc_filesystems_text.splitlines()
    )

    rules_to_scan = udev_rules_paths if udev_rules_paths is not None else list(DEFAULT_UDEV_DIRS)
    android_udev_configured = _detect_android_udev(rules_to_scan)

    if kvm_accessible:
        recommended_virtual_backend = "kvm_qemu"
    elif binderfs_supported:
        recommended_virtual_backend = "redroid_binder"
    else:
        recommended_virtual_backend = "fast_sim"

    return {
        "hostname": platform.node(),
        "machine": platform.machine(),
        "kernel": platform.release(),
        "kvm_available": kvm_accessible,
        "dri_gpu_available": dri_available,
        "binderfs_supported": binderfs_supported,
        "android_udev_configured": android_udev_configured,
        "docker_installed": shutil.which("docker") is not None,
        "adb_installed": shutil.which("adb") is not None,
        "sshd_installed": shutil.which("sshd") is not None,
        "tailscale_installed": shutil.which("tailscale") is not None,
        "recommended_virtual_backend": recommended_virtual_backend,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Check Linux host readiness for PhoneFarm deployment"
    )
    parser.add_argument("--json", action="store_true", help="Output machine-readable JSON")
    args = parser.parse_args()

    report = analyze_host_environment()
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return

    print("=== Проверка готовности хоста / сервера PhoneFarm ===")
    print(f"Хост / Ядро:              {report['hostname']} ({report['machine']}, {report['kernel']})")
    print(f"Docker установлен:        {'ДА' if report['docker_installed'] else 'НЕТ'}")
    print(f"Аппаратный /dev/kvm:      {'ДОСТУПЕН' if report['kvm_available'] else 'НЕТ'}")
    print(f"3D GPU /dev/dri:          {'ДОСТУПЕН' if report['dri_gpu_available'] else 'НЕТ'}")
    print(f"Ядерный binderfs:         {'ДОСТУПЕН' if report['binderfs_supported'] else 'НЕТ'}")
    print(f"Рекомендуемый режим А:    {report['recommended_virtual_backend']}")
    print(f"USB udev для Android:     {'НАСТРОЕН' if report['android_udev_configured'] else 'НЕ НАСТРОЕН'}")
    print(f"ADB / OpenSSH / Tailscale: adb={report['adb_installed']}, sshd={report['sshd_installed']}, tailscale={report['tailscale_installed']}")


if __name__ == "__main__":
    main()
