#!/usr/bin/env bash
# =============================================================================
# scripts/setup_can_manual.sh — Manual SocketCAN bring-up helper
# Use this script if you already know your bitrate and want to configure
# the Linux CAN interface manually without running auto-baud detection.
#
# Usage:
#   ./scripts/setup_can_manual.sh [INTERFACE] [BITRATE]
#
# Examples:
#   ./scripts/setup_can_manual.sh can0 250000   # Roboteq FBLG2360T default
#   ./scripts/setup_can_manual.sh can0 500000   # TongYi IxLII / Kinco / ZLTECH
# =============================================================================
set -euo pipefail

IFACE="${1:-can0}"
BITRATE="${2:-250000}"

echo "[manual-can] Bringing up ${IFACE} at ${BITRATE} bps (restart-ms 100)..."
sudo ip link set "${IFACE}" down 2>/dev/null || true
sudo ip link set "${IFACE}" type can bitrate "${BITRATE}" restart-ms 100
sudo ip link set "${IFACE}" up

echo "[manual-can] Interface details:"
ip -details -statistics link show "${IFACE}"
echo ""
echo "[manual-can] Tip: monitor live frames with: candump -ta ${IFACE}"
