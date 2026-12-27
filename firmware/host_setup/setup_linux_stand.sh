#!/usr/bin/env bash
# Кросс-дистрибутивная подготовка выделенного сетевого ПК-стенда (Ubuntu 24.04 LTS / Debian / Arch Linux)
# для автономной круглосуточной работы 24/7 без монитора и автоподхвата физических Android-смартфонов по USB.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RULES_SRC="${SCRIPT_DIR}/99-phonefarm-android.rules"

STAND_HOSTNAME="phonefarm-stand"
TARGET_USER="${SUDO_USER:-$(whoami)}"
WITH_TAILSCALE=0
WITH_COCKPIT=0
WIFI_SSID=""
WIFI_PASS=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --hostname)
      STAND_HOSTNAME="$2"
      shift 2
      ;;
    --target-user)
      TARGET_USER="$2"
      shift 2
      ;;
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
      echo "Использование: sudo $0 [--hostname phonefarm-stand] [--target-user USER] [--wifi-ssid SSID --wifi-pass PASS] [--with-tailscale] [--with-cockpit]"
      exit 1
      ;;
  esac
done

if [[ "${EUID}" -ne 0 ]]; then
  echo "Запустите скрипт с правами root: sudo $0 ..."
  exit 1
fi

DISTRO_FAMILY="unknown"
if command -v apt-get >/dev/null 2>&1; then
  DISTRO_FAMILY="debian_ubuntu"
elif command -v pacman >/dev/null 2>&1; then
  DISTRO_FAMILY="arch"
else
  echo "Неподдерживаемый пакетный менеджер (ожидается apt-get для Ubuntu 24 / Debian или pacman для Arch Linux)."
  exit 1
fi

echo "[1/7] Установка системных пакетов стенда (${DISTRO_FAMILY})..."
if [[ "${DISTRO_FAMILY}" == "debian_ubuntu" ]]; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -y
  apt-get install -y \
    openssh-server \
    avahi-daemon \
    libnss-mdns \
    curl \
    ca-certificates \
    iputils-ping \
    iw \
    python3 \
    python3-venv \
    rsync \
    udev \
    unzip

  if [[ "${WITH_COCKPIT}" -eq 1 ]]; then
    apt-get install -y cockpit
    systemctl enable --now cockpit.socket
  fi
  if [[ "${WITH_TAILSCALE}" -eq 1 ]]; then
    if ! command -v tailscale >/dev/null 2>&1; then
      curl -fsSL https://tailscale.com/install.sh | sh
    fi
    systemctl enable --now tailscaled.service
  fi
else
  pacman -S --needed --noconfirm openssh avahi nss-mdns android-tools curl iputils iw python rsync unzip
  if [[ "${WITH_TAILSCALE}" -eq 1 ]]; then
    pacman -S --needed --noconfirm tailscale
    systemctl enable --now tailscaled.service
  fi
  if [[ "${WITH_COCKPIT}" -eq 1 ]]; then
    pacman -S --needed --noconfirm cockpit
    systemctl enable --now cockpit.socket
  fi
fi

echo "[2/7] Настройка сетевого имени стенда (${STAND_HOSTNAME}.local) и включение SSH + Avahi mDNS..."
if [[ -n "${STAND_HOSTNAME}" ]]; then
  hostnamectl set-hostname "${STAND_HOSTNAME}" || true
fi

if [[ "${DISTRO_FAMILY}" == "debian_ubuntu" ]]; then
  systemctl enable --now ssh 2>/dev/null || systemctl enable --now ssh.service 2>/dev/null || systemctl enable --now ssh.socket
  systemctl enable --now avahi-daemon.service
  systemctl restart avahi-daemon.service || true
else
  systemctl enable --now sshd.service avahi-daemon.service
  systemctl restart avahi-daemon.service || true
fi

echo "[3/7] Проверка брандмауэра UFW (разрешение портов 22/tcp, 8765/tcp, 5353/udp при активном UFW)..."
if command -v ufw >/dev/null 2>&1 && ufw status | grep -q "Status: active"; then
  ufw allow 22/tcp
  ufw allow 8765/tcp
  ufw allow 5353/udp
fi

echo "[4/7] Отключение автозасыпания, гибернации и реакции на закрытие крышки (Headless 24/7)..."
systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target
mkdir -p /etc/systemd/logind.conf.d
cat >/etc/systemd/logind.conf.d/99-phonefarm-headless.conf <<'EOF'
[Login]
HandleLidSwitch=ignore
HandleLidSwitchExternalPower=ignore
HandleLidSwitchDocked=ignore
IdleAction=ignore
EOF
systemctl kill -s HUP systemd-logind.service 2>/dev/null || true

echo "[5/7] Защита Wi-Fi от энергосбережения и сброса ARP в корпоративных сетях (24/7 Always-On)..."
if [[ -d /etc/NetworkManager ]]; then
  mkdir -p /etc/NetworkManager/conf.d
  cat >/etc/NetworkManager/conf.d/99-phonefarm-wifi-powersave.conf <<'EOF'
[connection]
wifi.powersave = 2
EOF
fi

if command -v nmcli >/dev/null 2>&1; then
  systemctl enable --now NetworkManager.service 2>/dev/null || true
  if [[ -n "${WIFI_SSID}" ]]; then
    if [[ -n "${WIFI_PASS}" ]]; then
      nmcli device wifi connect "${WIFI_SSID}" password "${WIFI_PASS}"
    fi
    nmcli connection modify "${WIFI_SSID}" \
      connection.autoconnect yes \
      connection.autoconnect-retries 0 \
      connection.permissions "" \
      802-11-wireless.powersave 2 || true
  else
    while IFS=: read -r conn_uuid conn_type; do
      if [[ "${conn_type}" == "802-11-wireless" && -n "${conn_uuid}" ]]; then
        nmcli connection modify "${conn_uuid}" \
          connection.autoconnect yes \
          connection.autoconnect-retries 0 \
          connection.permissions "" \
          802-11-wireless.powersave 2 || true
      fi
    done < <(nmcli -t -f UUID,TYPE connection show --active 2>/dev/null || true)
  fi
fi

if command -v iw >/dev/null 2>&1; then
  for wdev in $(iw dev 2>/dev/null | awk '$1=="Interface"{print $2}'); do
    iw dev "${wdev}" set power_save off 2>/dev/null || true
  done
fi

cat >/etc/systemd/system/phonefarm-net-keepalive.service <<'EOF'
[Unit]
Description=PhoneFarm Wi-Fi Gateway ARP Keepalive
After=network-online.target

[Service]
Type=oneshot
ExecStart=/bin/sh -c 'gw=$(ip -4 route show default | awk "NR==1{print \$3}"); [ -n "$gw" ] && ping -c 2 -W 2 "$gw" >/dev/null 2>&1 || true'
EOF

cat >/etc/systemd/system/phonefarm-net-keepalive.timer <<'EOF'
[Unit]
Description=Periodic Wi-Fi Gateway ARP Keepalive for Headless PhoneFarm Stand

[Timer]
OnBootSec=20s
OnUnitActiveSec=45s
AccuracySec=5s

[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now phonefarm-net-keepalive.timer 2>/dev/null || true

echo "[6/7] Установка USB udev-правил для Android-смартфонов (Google Pixel 10a / 10 / 7 / 6a и др.) и группы plugdev..."
groupadd -f plugdev
if [[ -n "${TARGET_USER}" ]] && id "${TARGET_USER}" >/dev/null 2>&1; then
  usermod -aG plugdev "${TARGET_USER}"
fi
install -m 0644 "${RULES_SRC}" /etc/udev/rules.d/99-phonefarm-android.rules
udevadm control --reload-rules
udevadm trigger

echo "[7/7] Проверка пакетного менеджера Python uv (/usr/local/bin/uv)..."
if ! command -v uv >/dev/null 2>&1 && [[ ! -x /usr/local/bin/uv ]]; then
  UV_TMP="$(mktemp -d)"
  env UV_UNMANAGED_INSTALL="${UV_TMP}" sh -c 'curl -LsSf https://astral.sh/uv/install.sh | sh'
  install -m 0755 "${UV_TMP}/uv" /usr/local/bin/uv
  if [[ -f "${UV_TMP}/uvx" ]]; then
    install -m 0755 "${UV_TMP}/uvx" /usr/local/bin/uvx
  fi
  rm -rf "${UV_TMP}"
elif command -v uv >/dev/null 2>&1 && [[ ! -x /usr/local/bin/uv ]] && [[ ! -x /usr/bin/uv ]]; then
  install -m 0755 "$(command -v uv)" /usr/local/bin/uv
fi

echo "Готово! Стенд (${STAND_HOSTNAME}) полностью подготовлен к автономной работе PhoneFarm 24/7."
ip -4 -brief addr show || true
