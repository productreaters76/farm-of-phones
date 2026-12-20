#!/usr/bin/env bash
# Автоматическая подготовка выделенного ПК-стенда под столом (Arch Linux + Wi-Fi)
# для круглосуточного удаленного управления и подключения физических Android-смартфонов по USB.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RULES_SRC="${SCRIPT_DIR}/99-phonefarm-android.rules"

WITH_TAILSCALE=0
WITH_COCKPIT=0
WIFI_SSID=""
WIFI_PASS=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --wifi-ssid)
      WIFI_SSID="$2"
      shift 2
      ;;
    --wifi-pass)
      WIFI_PASS="$2"
      shift 2
      ;;
    --with-tailscale)
      WITH_TAILSCALE=1
      shift
      ;;
    --with-cockpit)
      WITH_COCKPIT=1
      shift
      ;;
    *)
      echo "Неизвестный аргумент: $1"
      echo "Использование: sudo $0 [--wifi-ssid SSID --wifi-pass PASS] [--with-tailscale] [--with-cockpit]"
      exit 1
      ;;
  esac
done

if [[ "${EUID}" -ne 0 ]]; then
  echo "Запустите скрипт через sudo: sudo $0 ..."
  exit 1
fi

echo "[1/6] Установка базовых пакетов стенда Arch Linux (openssh, avahi, android-tools)..."
pacman -S --needed --noconfirm openssh avahi nss-mdns android-tools

if [[ "${WITH_TAILSCALE}" -eq 1 ]]; then
  echo "[1b] Установка Tailscale для защищенного удаленного доступа к стенду из любой сети..."
  pacman -S --needed --noconfirm tailscale
  systemctl enable --now tailscaled.service
fi

if [[ "${WITH_COCKPIT}" -eq 1 ]]; then
  echo "[1c] Установка веб-админки ОС Arch Linux (Cockpit на порту 9090)..."
  pacman -S --needed --noconfirm cockpit
  systemctl enable --now cockpit.socket
fi

echo "[2/6] Отключение автозасыпания / гибернации без монитора (Headless 24/7)..."
systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target

echo "[3/6] Включение удаленного SSH и локального имени mDNS (.local)..."
systemctl enable --now sshd.service avahi-daemon.service

if [[ -n "${WIFI_SSID}" ]]; then
  if command -v nmcli >/dev/null 2>&1; then
    echo "[4/6] Настройка автоподключения Wi-Fi «${WIFI_SSID}» до входа пользователя (без энергосбережения)..."
    systemctl enable --now NetworkManager.service
    if [[ -n "${WIFI_PASS}" ]]; then
      nmcli device wifi connect "${WIFI_SSID}" password "${WIFI_PASS}"
    fi
    nmcli connection modify "${WIFI_SSID}" \
      connection.autoconnect yes \
      connection.autoconnect-retries 0 \
      connection.permissions "" \
      802-11-wireless.powersave 2
  else
    echo "[4/6] nmcli не найден; проверьте настройки iwd / systemd-networkd."
  fi
else
  echo "[4/6] Параметры --wifi-ssid не переданы (текущее сетевое подключение сохранено без изменений)."
fi

echo "[5/6] Установка USB udev-правил для смартфонов (Google Pixel 10 / 7 / 6a и др.)..."
groupadd -f plugdev
install -m 0644 "${RULES_SRC}" /etc/udev/rules.d/99-phonefarm-android.rules
udevadm control --reload-rules
udevadm trigger

echo "[6/6] Готово! Стенд Arch Linux настроен для удаленного управления и подключения USB-телефонов."
ip -brief addr show || true
