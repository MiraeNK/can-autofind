"""Two-stage safe CAN bus auto-baudrate detection engine.

Design principles (industrial safety):
  1. Stage 1 (Passive Listen-Only): Sweeps standard bitrates with `listen-only on`.
     The CAN controller never drives ACK or Error Frames onto the bus, guaranteeing
     zero risk of forcing active motor drives into BUS-OFF.
  2. Stage 2 (Safe Active Probe, optional): Only executed if the bus is completely
     silent (e.g., CANopen nodes in Pre-Operational with Heartbeat disabled).
     Uses `one-shot on` + `restart-ms 100` and transmits ONLY non-moving read-only
     frames (CANopen SYNC 0x080 or SDO Upload of 0x1000:00). Hardware ACK with
     `tx_errors == 0` identifies the exact bitrate even when the Node ID is unknown.
"""

from __future__ import annotations

import time
from collections.abc import Callable

from .link_manager import LinkManager
from .models import BaudDetectionResult, CanFrame
from .transport import CanTransport

# Ordered by prevalence on industrial AMR/AGV motor controllers:
#   500k (TongYi, Kinco, ZLTECH, ODrive, VESC)
#   250k (Roboteq factory default, J1939, Curtis/Sevcon)
#   1M   (High-speed servo / CANopen)
#   125k (Long-cable CANopen default)
DEFAULT_BITRATES: list[int] = [
    500_000,
    250_000,
    1_000_000,
    125_000,
    800_000,
    100_000,
    50_000,
]


def _make_sync_probe_frame() -> CanFrame:
    """Harmless CANopen SYNC frame (COB-ID 0x080, DLC=0) — never commands motion."""
    return CanFrame(arbitration_id=0x080, data=b"")


def _make_sdo_read_device_type_frame(node_id: int) -> CanFrame:
    """Read-only CANopen SDO Upload request for Object 0x1000:00 (Device Type)."""
    return CanFrame(
        arbitration_id=0x600 + node_id,
        data=bytes([0x40, 0x00, 0x10, 0x00, 0x00, 0x00, 0x00, 0x00]),
    )


class BaudScanner:
    """Detects the active CAN bus bitrate safely using a two-stage strategy."""

    def __init__(
        self,
        link_manager: LinkManager,
        transport_factory: Callable[[str], CanTransport],
    ) -> None:
        self._link = link_manager
        self._open_transport = transport_factory

    def scan(
        self,
        interface: str,
        bitrates: list[int] | None = None,
        listen_window_s: float = 1.0,
        allow_active_probe: bool = True,
        active_probe_node_ids: list[int] | None = None,
    ) -> BaudDetectionResult:
        """Sweep candidate bitrates and lock onto the first valid, error-free rate."""
        candidates = list(bitrates or DEFAULT_BITRATES)
        probe_ids = list(active_probe_node_ids or [1, 2, 10, 11, 127])
        notes: list[str] = []

        # ── STAGE 1: Passive Listen-Only Sweep (zero bus disruption) ──────────
        for rate in candidates:
            ok, msg = self._link.configure_and_up(
                interface, bitrate=rate, listen_only=True, one_shot=False, restart_ms=0
            )
            if not ok:
                notes.append(f"{rate} bps setup failed: {msg}")
                continue
            if msg:
                notes.append(f"{rate} bps: {msg}")

            valid_frames = 0
            error_frames = 0
            with self._open_transport(interface) as bus:
                deadline = time.monotonic() + listen_window_s
                while time.monotonic() < deadline:
                    frame = bus.recv(timeout=min(0.05, max(0.0, deadline - time.monotonic())))
                    if frame is None:
                        continue
                    if frame.is_error_frame:
                        error_frames += 1
                    else:
                        valid_frames += 1
                        # Two clean frames are enough to lock early without waiting full window.
                        if valid_frames >= 2 and error_frames == 0:
                            break

            stats = self._link.get_stats(interface)
            if valid_frames > 0 and error_frames == 0 and stats.rx_errors == 0:
                # Re-open in normal active mode so subsequent protocol probes can query SDOs.
                self._link.configure_and_up(
                    interface, bitrate=rate, listen_only=False, one_shot=False, restart_ms=100
                )
                return BaudDetectionResult(
                    interface=interface,
                    bitrate=rate,
                    method="passive_listen_only",
                    frames_observed=valid_frames,
                    rx_errors=stats.rx_errors,
                    tx_errors=stats.tx_errors,
                    candidates_tried=candidates[: candidates.index(rate) + 1],
                    notes=notes,
                )

        if not allow_active_probe:
            notes.append("Bus silent during listen-only sweep and active probing is disabled.")
            return BaudDetectionResult(
                interface=interface,
                bitrate=None,
                method="not_found",
                candidates_tried=candidates,
                notes=notes,
            )

        # ── STAGE 2: Safe Active One-Shot Probe (for silent CANopen buses) ────
        # Only sends read-only SYNC (0x080) and SDO Upload (0x1000:00) frames.
        for rate in candidates:
            ok, msg = self._link.configure_and_up(
                interface, bitrate=rate, listen_only=False, one_shot=True, restart_ms=100
            )
            if not ok:
                notes.append(f"active {rate} bps setup failed: {msg}")
                continue

            replies = 0
            with self._open_transport(interface) as bus:
                bus.drain()
                # 1) Send a harmless SYNC frame to test hardware ACK on the bus.
                try:
                    bus.send(_make_sync_probe_frame())
                except OSError:
                    pass
                time.sleep(0.04)

                # 2) Send read-only SDO 0x1000 requests to common node IDs.
                for nid in probe_ids:
                    try:
                        bus.send(_make_sdo_read_device_type_frame(nid))
                    except OSError:
                        break
                    deadline = time.monotonic() + 0.04
                    while time.monotonic() < deadline:
                        frame = bus.recv(timeout=0.01)
                        if frame and not frame.is_error_frame:
                            replies += 1

            stats = self._link.get_stats(interface)
            # Lock if we received a real reply OR if hardware ACK kept TX errors at 0.
            if replies > 0 or (
                stats.state == "ERROR-ACTIVE"
                and stats.tx_errors == 0
                and stats.rx_errors == 0
                and stats.tx_packets > 0
            ):
                method = "active_sdo_probe" if replies > 0 else "active_one_shot_ack"
                self._link.configure_and_up(
                    interface, bitrate=rate, listen_only=False, one_shot=False, restart_ms=100
                )
                return BaudDetectionResult(
                    interface=interface,
                    bitrate=rate,
                    method=method,
                    frames_observed=replies,
                    rx_errors=stats.rx_errors,
                    tx_errors=stats.tx_errors,
                    candidates_tried=candidates,
                    notes=notes,
                )

        notes.append(
            "No CAN traffic or hardware ACK detected across candidate bitrates. "
            "Check physical wiring (CANH/CANL polarity), 120-Ohm termination (~60 Ohm), "
            "and ensure motor controller power (e.g. PwrCtrl) is ON."
        )
        return BaudDetectionResult(
            interface=interface,
            bitrate=None,
            method="not_found",
            candidates_tried=candidates,
            notes=notes,
        )
