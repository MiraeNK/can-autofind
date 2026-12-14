"""Linux SocketCAN link configuration and hardware error counter reader.

Wraps `ip link` (iproute2) safely so bitrate changes, `listen-only`, `one-shot`,
and `restart-ms` work consistently across Fedora, Ubuntu, Debian, and Jetson.

Manual setup note:
  Changing CAN bitrate requires root or `CAP_NET_ADMIN`. If you prefer not to
  run with sudo, run `scripts/install.sh` to install the narrow sudoers rule
  for `ip link set can*`, or bring up the interface manually with:
      sudo ip link set can0 down
      sudo ip link set can0 type can bitrate 250000 restart-ms 100
      sudo ip link set can0 up
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from abc import ABC, abstractmethod

from .models import LinkStats


class LinkManager(ABC):
    """Abstract interface for bringing CAN interfaces up/down and reading error stats."""

    @abstractmethod
    def configure_and_up(
        self,
        interface: str,
        bitrate: int,
        listen_only: bool = False,
        one_shot: bool = False,
        restart_ms: int = 100,
    ) -> tuple[bool, str]:
        """Configure bitrate/ctrlmode and bring the CAN link UP."""

    @abstractmethod
    def bring_down(self, interface: str) -> None:
        """Bring the CAN link DOWN cleanly."""

    @abstractmethod
    def get_stats(self, interface: str) -> LinkStats:
        """Read CAN state and TX/RX error counters."""


class LinuxIpLinkManager(LinkManager):
    """Manages SocketCAN links via `iproute2` (`ip link`), with graceful flag fallback."""

    def __init__(self, use_sudo: bool | None = None) -> None:
        self._ip_bin = shutil.which("ip") or "/usr/sbin/ip"
        # Auto-enable non-interactive sudo (`sudo -n`) if not running as root.
        if use_sudo is None:
            is_root = hasattr(os, "geteuid") and os.geteuid() == 0
            self._use_sudo = not is_root
        else:
            self._use_sudo = use_sudo

    def _run(self, args: list[str], require_priv: bool = False) -> subprocess.CompletedProcess:
        cmd = [self._ip_bin, *args]
        if require_priv and self._use_sudo:
            cmd = ["sudo", "-n", *cmd]
        return subprocess.run(cmd, capture_output=True, text=True, check=False)

    def bring_down(self, interface: str) -> None:
        if interface.startswith("vcan"):
            return
        self._run(["link", "set", interface, "down"], require_priv=True)

    def configure_and_up(
        self,
        interface: str,
        bitrate: int,
        listen_only: bool = False,
        one_shot: bool = False,
        restart_ms: int = 100,
    ) -> tuple[bool, str]:
        # Virtual CAN interfaces (`vcan0`) ignore bitrates; just ensure UP.
        if interface.startswith("vcan"):
            res = self._run(["link", "set", interface, "up"], require_priv=True)
            return res.returncode == 0, res.stderr.strip()

        self.bring_down(interface)

        # Build candidate argument sets in order of strictness so adapters that do not
        # support `one-shot` or `listen-only` (e.g. certain USB-CAN firmwares) fall back cleanly.
        base = ["link", "set", interface, "type", "can", "bitrate", str(bitrate)]
        attempts: list[list[str]] = []

        full = list(base)
        if listen_only:
            full += ["listen-only", "on"]
        if one_shot:
            full += ["one-shot", "on"]
        if restart_ms > 0 and not listen_only:
            full += ["restart-ms", str(restart_ms)]
        attempts.append(full)

        # Fallback without one-shot (some candleLight/gs_usb builds reject one-shot)
        if one_shot:
            no_oneshot = list(base)
            if listen_only:
                no_oneshot += ["listen-only", "on"]
            if restart_ms > 0 and not listen_only:
                no_oneshot += ["restart-ms", str(restart_ms)]
            attempts.append(no_oneshot)

        # Final minimal fallback (bitrate only)
        if len(full) > len(base):
            attempts.append(list(base))

        last_err = ""
        configured = False
        used_fallback = ""
        for idx, cmd_args in enumerate(attempts):
            res = self._run(cmd_args, require_priv=True)
            if res.returncode == 0:
                configured = True
                if idx > 0:
                    used_fallback = f"adapter fallback applied: {' '.join(cmd_args)}"
                break
            last_err = res.stderr.strip() or res.stdout.strip()

        if not configured:
            return False, (
                f"Failed to configure {interface} at {bitrate} bps: {last_err}. "
                "Ensure you have CAP_NET_ADMIN or passwordless sudo for `ip link`."
            )

        up_res = self._run(["link", "set", interface, "up"], require_priv=True)
        if up_res.returncode != 0:
            return False, up_res.stderr.strip() or "Failed to bring CAN interface UP."
        return True, used_fallback

    def get_stats(self, interface: str) -> LinkStats:
        res = self._run(["-details", "-statistics", "link", "show", interface], require_priv=False)
        if res.returncode != 0:
            return LinkStats(state="UNAVAILABLE")
        return parse_ip_link_stats(res.stdout)


def parse_ip_link_stats(output: str) -> LinkStats:
    """Parse `ip -details -statistics link show can0` stdout into LinkStats."""
    stats = LinkStats()

    m_state = re.search(r"can\s+state\s+([A-Z\-]+)", output)
    if m_state:
        stats.state = m_state.group(1)

    m_berr = re.search(r"berr-counter\s+tx\s+(\d+)\s+rx\s+(\d+)", output)
    if m_berr:
        stats.tx_errors = int(m_berr.group(1))
        stats.rx_errors = int(m_berr.group(2))

    # Parse RX/TX packet counters from the statistics block
    lines = output.splitlines()
    for i, line in enumerate(lines):
        if "RX:" in line and i + 1 < len(lines):
            nums = re.findall(r"\d+", lines[i + 1])
            if len(nums) >= 2:
                stats.rx_packets = int(nums[1])
            if len(nums) >= 3 and stats.rx_errors == 0:
                stats.bus_errors = int(nums[2])
        if "TX:" in line and i + 1 < len(lines):
            nums = re.findall(r"\d+", lines[i + 1])
            if len(nums) >= 2:
                stats.tx_packets = int(nums[1])

    return stats
