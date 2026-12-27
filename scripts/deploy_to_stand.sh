#!/usr/bin/env bash
# Однокомандное развертывание автономного сервера PhoneFarm 24/7 на сетевой ПК-стенд (Ubuntu 24/26 LTS / Arch Linux).
# Поддерживает как системный режим (с sudo -> /opt/phonefarm + /etc/systemd/system/phonefarm-stand.service),
# так и автономный пользовательский режим без sudo (~/phonefarm + ~/.config/systemd/user/phonefarm-stand.service + cron watchdog),
# включая автоматический подъем контейнера PostgreSQL 17 (phonefarm-postgres на 127.0.0.1:5439) и миграцию данных.
set -euo pipefail

export PATH="${HOME}/.local/bin:/usr/local/bin:/usr/bin:/bin:${PATH}"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if [[ $# -lt 1 ]]; then
  echo "Использование: $0 <user@stand-ip-or-host> [--port 22] [--ssh-key ~/.ssh/key] [--remote-dir /opt/phonefarm] [--hostname phonefarm-stand] [--dashboard-password PASS] [--user-mode] [--skip-host-setup] [--skip-build]"
  exit 1
fi

TARGET_SSH="$1"
shift

SSH_PORT="22"
SSH_KEY=""
REMOTE_DIR=""
REMOTE_DIR_EXPLICIT=0
STAND_HOSTNAME="phonefarm-stand"
CLI_DASHBOARD_PASSWORD=""
FORCE_USER_MODE=0
SKIP_HOST_SETUP=0
SKIP_BUILD=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --port)
      SSH_PORT="$2"
      shift 2
      ;;
    --ssh-key)
      SSH_KEY="$2"
      shift 2
      ;;
    --remote-dir)
      REMOTE_DIR="$2"
      REMOTE_DIR_EXPLICIT=1
      shift 2
      ;;
    --hostname)
      STAND_HOSTNAME="$2"
      shift 2
      ;;
    --dashboard-password)
      CLI_DASHBOARD_PASSWORD="$2"
      shift 2
      ;;
    --user-mode)
      FORCE_USER_MODE=1
      shift
      ;;
    --skip-host-setup)
      SKIP_HOST_SETUP=1
      shift
      ;;
    --skip-build)
      SKIP_BUILD=1
      shift
      ;;
    *)
      echo "Неизвестный параметр: $1"
      exit 1
      ;;
  esac
done

REMOTE_HOST="${TARGET_SSH#*@}"
if [[ "${TARGET_SSH}" == *"@"* ]]; then
  REMOTE_USER="${TARGET_SSH%@*}"
else
  REMOTE_USER="$(whoami)"
fi

SSH_OPTS=(-p "${SSH_PORT}" -o StrictHostKeyChecking=accept-new -o ConnectTimeout=10)
if [[ -n "${SSH_KEY}" ]]; then
  SSH_OPTS+=(-i "${SSH_KEY}" -o IdentitiesOnly=yes)
fi
RSYNC_RSH="ssh ${SSH_OPTS[*]}"

STAGE_DIR="$(mktemp -d)"
trap 'rm -rf "${STAGE_DIR}"' EXIT
mkdir -p "${STAGE_DIR}/tools/platform-tools"

echo "[1/6] Локальная подготовка сборки (frontend/dist + статический arm64-агент + platform-tools v37+)..."
if [[ "${SKIP_BUILD}" -eq 0 ]]; then
  if command -v npm >/dev/null 2>&1 && [[ -f "${REPO_ROOT}/frontend/package.json" ]]; then
    CI=true npm --prefix "${REPO_ROOT}/frontend" run build
  fi
  if command -v go >/dev/null 2>&1 && [[ -f "${REPO_ROOT}/device_agent_android/go.mod" ]]; then
    GOOS=linux GOARCH=arm64 CGO_ENABLED=0 \
      go -C "${REPO_ROOT}/device_agent_android" build \
      -o "${STAGE_DIR}/tools/phonefarm-agent-arm64" \
      ./cmd/phonefarm-agent
  fi
fi

if [[ ! -f "${STAGE_DIR}/tools/phonefarm-agent-arm64" ]]; then
  for cand in "${REPO_ROOT}/tools/phonefarm-agent-arm64" "${REPO_ROOT}/tmp/firmware_stallion/phonefarm-agent-arm64"; do
    if [[ -f "${cand}" ]]; then
      install -m 0755 "${cand}" "${STAGE_DIR}/tools/phonefarm-agent-arm64"
      break
    fi
  done
fi

if [[ ! -f "${STAGE_DIR}/tools/phonefarm-agent-arm64" ]]; then
  echo "Ошибка: не найден собранный arm64-агент phonefarm-agent-arm64."
  exit 1
fi

ADB_SOURCE_DIR=""
for cand_dir in "${REPO_ROOT}/tools/platform-tools" "${REPO_ROOT}/tmp/platform-tools"; do
  if [[ -x "${cand_dir}/adb" ]]; then
    ADB_SOURCE_DIR="${cand_dir}"
    break
  fi
done

if [[ -n "${ADB_SOURCE_DIR}" ]]; then
  cp -a "${ADB_SOURCE_DIR}/." "${STAGE_DIR}/tools/platform-tools/"
else
  echo "Скачивание официального комплекта Google platform-tools для Linux x86_64..."
  curl -fsSL "https://dl.google.com/android/repository/platform-tools-latest-linux.zip" -o "${STAGE_DIR}/pt.zip"
  unzip -q "${STAGE_DIR}/pt.zip" -d "${STAGE_DIR}/pt_unz"
  cp -a "${STAGE_DIR}/pt_unz/platform-tools/." "${STAGE_DIR}/tools/platform-tools/"
fi
chmod 0755 "${STAGE_DIR}/tools/platform-tools/adb"

REMOTE_HOME="$(ssh "${SSH_OPTS[@]}" "${TARGET_SSH}" 'printf "%s" "$HOME"')"
REMOTE_UID="$(ssh "${SSH_OPTS[@]}" "${TARGET_SSH}" 'id -u')"

HAS_SUDO=0
if [[ "${FORCE_USER_MODE}" -eq 0 ]]; then
  if [[ -n "${PHONEFARM_STAND_SUDO_PASS:-}" ]]; then
    if printf '%s\n' "${PHONEFARM_STAND_SUDO_PASS}" | ssh "${SSH_OPTS[@]}" "${TARGET_SSH}" "sudo -S -p '' true" >/dev/null 2>&1; then
      HAS_SUDO=1
    fi
  elif ssh "${SSH_OPTS[@]}" "${TARGET_SSH}" "sudo -n true" >/dev/null 2>&1; then
    HAS_SUDO=1
  fi
fi

if [[ "${REMOTE_DIR_EXPLICIT}" -eq 0 ]]; then
  if [[ "${HAS_SUDO}" -eq 1 ]]; then
    REMOTE_DIR="/opt/phonefarm"
  else
    REMOTE_DIR="${REMOTE_HOME}/phonefarm"
  fi
fi

run_remote_sudo() {
  local cmd="$1"
  if [[ -n "${PHONEFARM_STAND_SUDO_PASS:-}" ]]; then
    printf '%s\n' "${PHONEFARM_STAND_SUDO_PASS}" | ssh "${SSH_OPTS[@]}" "${TARGET_SSH}" "sudo -S -p '' bash -lc $(printf '%q' "${cmd}")"
  else
    ssh "${SSH_OPTS[@]}" "${TARGET_SSH}" "sudo -n bash -lc $(printf '%q' "${cmd}")"
  fi
}

echo "[2/6] Подготовка каталога ${REMOTE_DIR} на стенде ${TARGET_SSH} (режим: $([[ "${HAS_SUDO}" -eq 1 ]] && echo 'system/sudo' || echo 'user-space/no-sudo'))..."
if [[ "${HAS_SUDO}" -eq 1 ]]; then
  run_remote_sudo "mkdir -p '${REMOTE_DIR}' && chown -R '${REMOTE_USER}:${REMOTE_USER}' '${REMOTE_DIR}'"
else
  ssh "${SSH_OPTS[@]}" "${TARGET_SSH}" "mkdir -p '${REMOTE_DIR}'"
fi

echo "[3/6] Синхронизация кода проекта, фронтенда, сценариев, каталога ./apps/ и инструментов..."
rsync -az --delete -e "${RSYNC_RSH}" \
  --exclude '.git/' \
  --exclude '.venv/' \
  --exclude 'venv/' \
  --exclude 'node_modules/' \
  --exclude 'tmp/' \
  --exclude 'tools/' \
  --exclude 'logs/' \
  --exclude 'data/' \
  --exclude '__pycache__/' \
  --exclude '.pytest_cache/' \
  --exclude '.mypy_cache/' \
  --exclude '.ruff_cache/' \
  --exclude 'artifacts/00_ACCESS_AND_CREDENTIALS.md' \
  --exclude '.env' \
  "${REPO_ROOT}/" "${TARGET_SSH}:${REMOTE_DIR}/"

rsync -az -e "${RSYNC_RSH}" "${STAGE_DIR}/tools/" "${TARGET_SSH}:${REMOTE_DIR}/tools/"
if [[ -d "${REPO_ROOT}/apps" ]]; then
  rsync -az -e "${RSYNC_RSH}" "${REPO_ROOT}/apps/" "${TARGET_SSH}:${REMOTE_DIR}/apps/"
fi

if [[ "${HAS_SUDO}" -eq 1 ]]; then
  if [[ "${SKIP_HOST_SETUP}" -eq 0 ]]; then
    echo "[4/6] Настройка ОС стенда (SSH, Avahi mDNS ${STAND_HOSTNAME}.local, udev USB, запрет сна, Wi-Fi powersave OFF, uv)..."
    run_remote_sudo "bash '${REMOTE_DIR}/firmware/host_setup/setup_linux_stand.sh' --hostname '${STAND_HOSTNAME}' --target-user '${REMOTE_USER}'"
  else
    echo "[4/6] Настройка ОС стенда пропущена (--skip-host-setup)."
  fi
else
  echo "[4/6] Настройка пользовательского окружения стенда без sudo (uv x86_64 static + защита от сна сессии)..."
  ssh "${SSH_OPTS[@]}" "${TARGET_SSH}" "python3 - <<'PY'
import os, pathlib, subprocess, tarfile, tempfile, urllib.request

local_bin = pathlib.Path.home() / '.local' / 'bin'
local_bin.mkdir(parents=True, exist_ok=True)
uv_bin = local_bin / 'uv'
if not uv_bin.is_file():
    url = 'https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-unknown-linux-musl.tar.gz'
    with tempfile.TemporaryDirectory() as td:
        arc = pathlib.Path(td) / 'uv.tar.gz'
        urllib.request.urlretrieve(url, arc)
        with tarfile.open(arc, 'r:gz') as tf:
            for member in tf.getmembers():
                base = os.path.basename(member.name)
                if base in ('uv', 'uvx') and member.isfile():
                    f = tf.extractfile(member)
                    if f is not None:
                        dst = local_bin / base
                        dst.write_bytes(f.read())
                        dst.chmod(0o755)
try:
    subprocess.run(['gsettings', 'set', 'org.gnome.settings-daemon.plugins.power', 'sleep-inactive-ac-type', 'nothing'], check=False)
except Exception:
    pass
PY"
fi

echo "[5/6] Перенос доверенного ключа ~/.android/adbkey, запуск PostgreSQL 17 и сборка окружения Python + службы 24/7..."
if [[ -f "${HOME}/.android/adbkey" && -f "${HOME}/.android/adbkey.pub" ]]; then
  ssh "${SSH_OPTS[@]}" "${TARGET_SSH}" "mkdir -p '${REMOTE_HOME}/.android' && chmod 0700 '${REMOTE_HOME}/.android'"
  rsync -az -e "${RSYNC_RSH}" "${HOME}/.android/adbkey" "${HOME}/.android/adbkey.pub" "${TARGET_SSH}:${REMOTE_HOME}/.android/"
  ssh "${SSH_OPTS[@]}" "${TARGET_SSH}" "chmod 0600 '${REMOTE_HOME}/.android/adbkey' && chmod 0644 '${REMOTE_HOME}/.android/adbkey.pub' && '${REMOTE_DIR}/tools/platform-tools/adb' kill-server >/dev/null 2>&1 || true && '${REMOTE_DIR}/tools/platform-tools/adb' start-server >/dev/null 2>&1 || true"
fi

EXISTING_REMOTE_ENV="$(ssh "${SSH_OPTS[@]}" "${TARGET_SSH}" "cat '${REMOTE_DIR}/.env' 2>/dev/null || true")"
read_kv_from_text() {
  local key="$1"
  local text="$2"
  printf '%s\n' "${text}" | awk -F'=' -v k="${key}" '$1==k {sub(/^[^=]*=/, ""); print; exit}'
}

AI_BASE_URL="${PHONEFARM_AI_BASE_URL:-https://apiai.cods.live/v1}"
AI_API_KEY="${PHONEFARM_AI_API_KEY:-}"
AI_MODEL="${PHONEFARM_AI_MODEL:-grok-4.7}"
AI_PROTOCOL="${PHONEFARM_AI_PROTOCOL:-responses}"
AI_EFFORT="${PHONEFARM_AI_EFFORT:-low}"
AGENT_TOKEN="${PHONEFARM_AGENT_TOKEN:-}"
DASHBOARD_PASSWORD="${CLI_DASHBOARD_PASSWORD:-${PHONEFARM_DASHBOARD_PASSWORD:-}}"
PG_PORT="${PHONEFARM_PG_PORT:-5439}"
PG_DB="${PHONEFARM_PG_DB:-phonefarm}"
PG_USER="${PHONEFARM_PG_USER:-phonefarm}"
PG_PASSWORD="${PHONEFARM_PG_PASSWORD:-}"

if [[ -f "${REPO_ROOT}/.env" ]]; then
  while IFS='=' read -r k v; do
    [[ -z "${k}" || "${k}" =~ ^# ]] && continue
    case "${k}" in
      PHONEFARM_AI_BASE_URL) [[ -z "${PHONEFARM_AI_BASE_URL:-}" && -n "${v}" ]] && AI_BASE_URL="${v}" ;;
      PHONEFARM_AI_API_KEY)  [[ -z "${PHONEFARM_AI_API_KEY:-}" && -n "${v}" ]] && AI_API_KEY="${v}" ;;
      PHONEFARM_AI_MODEL)    [[ -z "${PHONEFARM_AI_MODEL:-}" && -n "${v}" ]] && AI_MODEL="${v}" ;;
      PHONEFARM_AI_PROTOCOL) [[ -z "${PHONEFARM_AI_PROTOCOL:-}" && -n "${v}" ]] && AI_PROTOCOL="${v}" ;;
      PHONEFARM_AI_EFFORT)   [[ -z "${PHONEFARM_AI_EFFORT:-}" && -n "${v}" ]] && AI_EFFORT="${v}" ;;
      PHONEFARM_AGENT_TOKEN) [[ -z "${AGENT_TOKEN}" && -n "${v}" ]] && AGENT_TOKEN="${v}" ;;
      PHONEFARM_DASHBOARD_PASSWORD) [[ -z "${DASHBOARD_PASSWORD}" && -n "${v}" ]] && DASHBOARD_PASSWORD="${v}" ;;
      PHONEFARM_PG_PASSWORD) [[ -z "${PG_PASSWORD}" && -n "${v}" ]] && PG_PASSWORD="${v}" ;;
    esac
  done < "${REPO_ROOT}/.env"
fi

if [[ -z "${AGENT_TOKEN}" && -n "${EXISTING_REMOTE_ENV}" ]]; then
  AGENT_TOKEN="$(read_kv_from_text "PHONEFARM_AGENT_TOKEN" "${EXISTING_REMOTE_ENV}")"
fi
if [[ -z "${AGENT_TOKEN}" ]]; then
  AGENT_TOKEN="pfa_$(python3 -c 'import secrets; print(secrets.token_hex(24))')"
fi
if [[ -z "${DASHBOARD_PASSWORD}" && -n "${EXISTING_REMOTE_ENV}" ]]; then
  DASHBOARD_PASSWORD="$(read_kv_from_text "PHONEFARM_DASHBOARD_PASSWORD" "${EXISTING_REMOTE_ENV}")"
fi
if [[ -z "${PG_PASSWORD}" && -n "${EXISTING_REMOTE_ENV}" ]]; then
  PG_PASSWORD="$(read_kv_from_text "PHONEFARM_PG_PASSWORD" "${EXISTING_REMOTE_ENV}")"
fi
if [[ -z "${PG_PASSWORD}" ]]; then
  PG_PASSWORD="PfPg_$(python3 -c 'import secrets; print(secrets.token_urlsafe(16))')"
fi

REMOTE_HAS_DOCKER="$(ssh "${SSH_OPTS[@]}" "${TARGET_SSH}" "docker compose version >/dev/null 2>&1 && docker info >/dev/null 2>&1 && echo 1 || echo 0")"
if [[ "${REMOTE_HAS_DOCKER}" == "1" ]]; then
  DATABASE_URL="postgresql://${PG_USER}:${PG_PASSWORD}@127.0.0.1:${PG_PORT}/${PG_DB}"
else
  DATABASE_URL=""
fi

cat > "${STAGE_DIR}/stand.env" <<EOF
PHONEFARM_BIND_HOST=0.0.0.0
PHONEFARM_PORT=8765
PHONEFARM_NODE_LABEL=${STAND_HOSTNAME}
PHONEFARM_AGENT_TOKEN=${AGENT_TOKEN}
PHONEFARM_DASHBOARD_PASSWORD=${DASHBOARD_PASSWORD}
PHONEFARM_PG_PORT=${PG_PORT}
PHONEFARM_PG_DB=${PG_DB}
PHONEFARM_PG_USER=${PG_USER}
PHONEFARM_PG_PASSWORD=${PG_PASSWORD}
PHONEFARM_DATABASE_URL=${DATABASE_URL}
PHONEFARM_INCIDENTS_LOG_PATH=${REMOTE_DIR}/logs/runtime_incidents.jsonl
PHONEFARM_AI_BASE_URL=${AI_BASE_URL}
PHONEFARM_AI_API_KEY=${AI_API_KEY}
PHONEFARM_AI_MODEL=${AI_MODEL}
PHONEFARM_AI_PROTOCOL=${AI_PROTOCOL}
PHONEFARM_AI_EFFORT=${AI_EFFORT}
PHONEFARM_MODULE_GRAPH_FSM=true
PHONEFARM_MODULE_AI_BRANCHING=true
PHONEFARM_MODULE_AI_HEALING=true
PHONEFARM_MODULE_AI_VISION=false
PHONEFARM_AI_AUTO_FALLBACK_SEQUENTIAL=true
EOF
chmod 0600 "${STAGE_DIR}/stand.env"
rsync -az -e "${RSYNC_RSH}" "${STAGE_DIR}/stand.env" "${TARGET_SSH}:${REMOTE_DIR}/.env"
ssh "${SSH_OPTS[@]}" "${TARGET_SSH}" "chmod 0600 '${REMOTE_DIR}/.env' && mkdir -p '${REMOTE_DIR}/logs' '${REMOTE_DIR}/data' && PATH='${REMOTE_HOME}/.local/bin:/usr/local/bin:/usr/bin:/bin' uv sync --project '${REMOTE_DIR}/backend' --no-dev"

if [[ "${REMOTE_HAS_DOCKER}" == "1" ]]; then
  ssh "${SSH_OPTS[@]}" "${TARGET_SSH}" "cd '${REMOTE_DIR}' && docker compose -p phonefarm-db -f docker-compose.postgres.yml --env-file '${REMOTE_DIR}/.env' up -d --wait && PATH='${REMOTE_HOME}/.local/bin:/usr/local/bin:/usr/bin:/bin' uv run --project '${REMOTE_DIR}/backend' python '${REMOTE_DIR}/scripts/migrate_to_postgres.py' --remove-sqlite"
fi

if [[ "${HAS_SUDO}" -eq 1 ]]; then
  sed \
    -e "s|__PHONEFARM_USER__|${REMOTE_USER}|g" \
    -e "s|__PHONEFARM_DIR__|${REMOTE_DIR}|g" \
    -e "s|__PHONEFARM_HOME__|${REMOTE_HOME}|g" \
    "${REPO_ROOT}/firmware/host_setup/phonefarm-stand.service" > "${STAGE_DIR}/phonefarm-stand.service"

  rsync -az -e "${RSYNC_RSH}" "${STAGE_DIR}/phonefarm-stand.service" "${TARGET_SSH}:${REMOTE_DIR}/tools/phonefarm-stand.service.rendered"
  run_remote_sudo "install -m 0644 '${REMOTE_DIR}/tools/phonefarm-stand.service.rendered' /etc/systemd/system/phonefarm-stand.service && systemctl daemon-reload && systemctl enable phonefarm-stand.service && systemctl restart phonefarm-stand.service"
else
  cat > "${STAGE_DIR}/phonefarm-stand.user.service" <<EOF
[Unit]
Description=PhoneFarm Autonomous 24/7 Physical Phone Stand Server (User Service, PFDP/1.0 + PostgreSQL + USB Hotplug + eth9 Relay)
After=network-online.target

[Service]
Type=simple
WorkingDirectory=${REMOTE_DIR}
Environment="HOME=${REMOTE_HOME}"
Environment="PATH=${REMOTE_DIR}/tools/platform-tools:${REMOTE_HOME}/.local/bin:/usr/local/bin:/usr/bin:/bin"
Environment="PYTHONUNBUFFERED=1"
EnvironmentFile=-${REMOTE_DIR}/.env
ExecStart=/usr/bin/env uv run --project ${REMOTE_DIR}/backend python ${REMOTE_DIR}/scripts/run_physical.py --host 0.0.0.0 --port 8765
Restart=always
RestartSec=3
TimeoutStopSec=15

[Install]
WantedBy=default.target
EOF

  cat > "${STAGE_DIR}/ensure_stand_alive.sh" <<EOF
#!/usr/bin/env bash
set -euo pipefail
export HOME="${REMOTE_HOME}"
export PATH="${REMOTE_DIR}/tools/platform-tools:${REMOTE_HOME}/.local/bin:/usr/local/bin:/usr/bin:/bin"
export XDG_RUNTIME_DIR="/run/user/${REMOTE_UID}"

gw="\$(ip -4 route show default 2>/dev/null | awk 'NR==1{print \$3}')"
if [[ -n "\${gw}" ]]; then
  ping -c 2 -W 2 "\${gw}" >/dev/null 2>&1 || true
fi

if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
  cd "${REMOTE_DIR}" && docker compose -p phonefarm-db -f docker-compose.postgres.yml --env-file "${REMOTE_DIR}/.env" up -d >/dev/null 2>&1 || true
fi

if python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/api/health', timeout=2)" >/dev/null 2>&1; then
  exit 0
fi

if [[ -d "\${XDG_RUNTIME_DIR}" ]] && systemctl --user is-system-running >/dev/null 2>&1; then
  systemctl --user start phonefarm-stand.service && exit 0
fi

cd "${REMOTE_DIR}"
nohup uv run --project "${REMOTE_DIR}/backend" python "${REMOTE_DIR}/scripts/run_physical.py" --host 0.0.0.0 --port 8765 >>"${REMOTE_DIR}/logs/stand-fallback.log" 2>&1 </dev/null &
EOF
  chmod 0755 "${STAGE_DIR}/ensure_stand_alive.sh"

  ssh "${SSH_OPTS[@]}" "${TARGET_SSH}" "mkdir -p '${REMOTE_HOME}/.config/systemd/user'"
  rsync -az -e "${RSYNC_RSH}" "${STAGE_DIR}/phonefarm-stand.user.service" "${TARGET_SSH}:${REMOTE_HOME}/.config/systemd/user/phonefarm-stand.service"
  rsync -az -e "${RSYNC_RSH}" "${STAGE_DIR}/ensure_stand_alive.sh" "${TARGET_SSH}:${REMOTE_DIR}/tools/ensure_stand_alive.sh"
  ssh "${SSH_OPTS[@]}" "${TARGET_SSH}" "chmod 0755 '${REMOTE_DIR}/tools/ensure_stand_alive.sh' && (crontab -l 2>/dev/null | grep -v 'ensure_stand_alive.sh' || true; echo '@reboot ${REMOTE_DIR}/tools/ensure_stand_alive.sh >/dev/null 2>&1'; echo '*/2 * * * * ${REMOTE_DIR}/tools/ensure_stand_alive.sh >/dev/null 2>&1') | crontab - && XDG_RUNTIME_DIR='/run/user/${REMOTE_UID}' systemctl --user daemon-reload && XDG_RUNTIME_DIR='/run/user/${REMOTE_UID}' systemctl --user enable phonefarm-stand.service && XDG_RUNTIME_DIR='/run/user/${REMOTE_UID}' systemctl --user restart phonefarm-stand.service"
fi

echo "[6/6] Проверка готовности автономного Веб-дашборда http://${REMOTE_HOST}:8765/api/health ..."
HEALTH_OK=0
for _ in $(seq 1 25); do
  if curl -fsS --max-time 3 "http://${REMOTE_HOST}:8765/api/health" | grep -q '"status":"ok"'; then
    HEALTH_OK=1
    break
  fi
  sleep 1
done

if [[ "${HEALTH_OK}" -ne 1 ]]; then
  echo "Ошибка: сервис phonefarm-stand не ответил на http://${REMOTE_HOST}:8765/api/health"
  if [[ "${HAS_SUDO}" -eq 1 ]]; then
    run_remote_sudo "journalctl -u phonefarm-stand.service -n 40 --no-pager" || true
  else
    ssh "${SSH_OPTS[@]}" "${TARGET_SSH}" "XDG_RUNTIME_DIR='/run/user/${REMOTE_UID}' journalctl --user -u phonefarm-stand.service -n 40 --no-pager" || true
  fi
  exit 1
fi

ACTUAL_REMOTE_HOSTNAME="$(ssh "${SSH_OPTS[@]}" "${TARGET_SSH}" 'hostname' 2>/dev/null || printf '%s' "${STAND_HOSTNAME}")"
AUTH_STATE="ОТКЛЮЧЕН (локальный режим)"
if [[ -n "${DASHBOARD_PASSWORD}" ]]; then
  AUTH_STATE="ВКЛЮЧЕН (вход для сотрудников офиса строго по паролю)"
fi

echo ""
echo "=================================================================="
echo " Автономный стенд PhoneFarm 24/7 успешно развернут и активен!"
echo " - По IP в офисной сети:    http://${REMOTE_HOST}:8765"
echo " - По имени mDNS (.local):  http://${ACTUAL_REMOTE_HOSTNAME}.local:8765"
echo " - Каталог на стенде:       ${REMOTE_DIR}"
echo " - Вход по паролю:          ${AUTH_STATE}"
echo " - USB Hotplug + eth9 Net:  АКТИВЕН (можно подключать смартфон)"
echo "=================================================================="
