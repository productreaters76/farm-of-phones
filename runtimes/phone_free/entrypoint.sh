#!/usr/bin/env sh
set -eu

echo "[PhoneFarm Track A — Phone-Free Runtime]"
echo "Backend: ${PF_VIRTUAL_BACKEND:-kvm_qemu} | Model: ${PF_MODEL:-Google Pixel 10} | Screen: ${PF_SCREEN:-1080x2424x420}"

OVERLAY_DIR="/data/overlays"
mkdir -p "${OVERLAY_DIR}"

if [ -n "${PF_BASE_QCOW2:-}" ] && [ -f "${PF_BASE_QCOW2}" ]; then
  INSTANCE_OVERLAY="${OVERLAY_DIR}/${PF_INSTANCE_ID:-virt01}.qcow2"
  if [ ! -f "${INSTANCE_OVERLAY}" ]; then
    qemu-img create -f qcow2 -F qcow2 -b "${PF_BASE_QCOW2}" "${INSTANCE_OVERLAY}"
  fi
fi

# When connected to a local/remote QEMU-KVM Android or ReDroid container guest,
# forward or bridge guest ADB/PFDP traffic cleanly; otherwise run embedded PFDP virtual agent.
if [ -n "${PHONEFARM_SERVER_WS_URL:-}" ] && [ -n "${PF_USE_EMBEDDED_AGENT:-}" ]; then
  exec python3 -m phonefarm.simulator.agent \
    --server-url "${PHONEFARM_SERVER_WS_URL}" \
    --device-id "${PHONEFARM_DEVICE_ID:-virtual-pixel10-01}"
fi

exec tail -f /dev/null
