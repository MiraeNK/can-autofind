#!/usr/bin/env bash
# =============================================================================
# scripts/install.sh — One-command Linux installer for can-autofind
# Supports Fedora (dnf) and Ubuntu/Debian (apt).
#
# What this script does:
#   1. Installs `can-utils` and `iproute2` system packages.
#   2. Installs `can-autofind` Python CLI in editable mode (`pip install -e .`).
#   3. Optionally installs udev rules + narrow passwordless sudo rule for
#      `ip link set can*` so `can-autofind scan` works without typing sudo.
# =============================================================================
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WITH_PERMS="${1:-}"

echo "[can-autofind] Installing Linux SocketCAN tools..."
if command -v dnf >/dev/null 2>&1; then
    sudo dnf install -y can-utils iproute python3-pip python3-pyyaml
elif command -v apt-get >/dev/null 2>&1; then
    sudo apt-get update
    sudo apt-get install -y can-utils iproute2 python3-pip python3-yaml
else
    echo "[warn] Unsupported package manager; ensure `can-utils` and `ip` (iproute2) are installed."
fi

echo "[can-autofind] Installing Python package (editable)..."
python3 -m pip install --user -e "${REPO_ROOT}"

if [[ "${WITH_PERMS}" == "--with-permissions" ]]; then
    echo "[can-autofind] Installing udev rule -> /etc/udev/rules.d/99-can-autofind.rules"
    sudo cp "${REPO_ROOT}/scripts/99-can-autofind.rules" /etc/udev/rules.d/99-can-autofind.rules
    sudo udevadm control --reload-rules
    sudo udevadm trigger

    # Narrow sudoers rule: ONLY allows changing `can*` link state/bitrate (no root shell).
    IP_PATH="$(command -v ip)"
    SUDO_FILE="/etc/sudoers.d/99-can-autofind"
    echo "[can-autofind] Writing narrow sudoers rule -> ${SUDO_FILE}"
    printf "%s ALL=(root) NOPASSWD: %s link set can*\n" "${USER}" "${IP_PATH}" | sudo tee "${SUDO_FILE}" >/dev/null
    sudo chmod 0440 "${SUDO_FILE}"
fi

echo ""
echo "[done] Installation complete!"
echo "  Quick test : can-autofind adapters"
echo "  Auto-scan  : can-autofind scan --export discovered_bus.yaml"
echo "  Tip        : Re-run with '--with-permissions' to skip sudo prompts during auto-baud."
