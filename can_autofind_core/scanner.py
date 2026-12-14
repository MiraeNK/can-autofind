"""High-level CAN bus auto-discovery orchestrator.

Combines adapter discovery -> two-stage safe bitrate scan -> passive frame capture ->
multi-protocol read-only probes -> YAML motor driver signature matching.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path

from .adapter_discovery import discover_adapters
from .baud_scanner import DEFAULT_BITRATES, BaudScanner
from .fingerprint import load_signatures, match_device
from .link_manager import LinkManager, LinuxIpLinkManager
from .models import BusProfile, CanAdapter, CanFrame, DiscoveredDevice, DriverSignature
from .protocols import DEFAULT_PROBES, ProtocolProbe
from .transport import CanTransport, SocketCanTransport


class CanBusDiscoveryEngine:
    """End-to-end automated CAN bus scanner and motor driver fingerprinter."""

    def __init__(
        self,
        link_manager: LinkManager | None = None,
        transport_factory: Callable[[str], CanTransport] | None = None,
        probes: list[ProtocolProbe] | None = None,
        extra_signature_dirs: list[Path] | None = None,
    ) -> None:
        self._link = link_manager or LinuxIpLinkManager()
        self._open_transport = transport_factory or (lambda iface: SocketCanTransport(iface))
        self._probes = list(probes if probes is not None else DEFAULT_PROBES)
        self._signatures: list[DriverSignature] = load_signatures(extra_signature_dirs)

    def list_adapters(self, include_vcan: bool = True) -> list[CanAdapter]:
        """List all detected Linux CAN interfaces."""
        return discover_adapters(include_vcan=include_vcan)

    def discover(
        self,
        interface: str | None = None,
        fixed_bitrate: int | None = None,
        bitrates: list[int] | None = None,
        listen_window_s: float = 1.0,
        capture_window_s: float = 0.8,
        allow_active_probe: bool = True,
        scan_node_range: tuple[int, int] = (1, 16),
    ) -> BusProfile:
        """Run full discovery on one CAN interface and return a structured BusProfile."""
        adapters = self.list_adapters(include_vcan=True)
        selected_adapter: CanAdapter | None = None

        if interface is None:
            sock_adapters = [a for a in adapters if a.kind in ("socketcan", "vcan")]
            if not sock_adapters:
                return BusProfile(
                    interface="none",
                    warnings=[
                        (
                            "No SocketCAN interface found under /sys/class/net. "
                            "Plug in a USB-CAN adapter (e.g. CANable gs_usb) or attach slcan via slcand."
                        )
                    ],
                )
            selected_adapter = sock_adapters[0]
            interface = selected_adapter.interface
        else:
            for a in adapters:
                if a.interface == interface:
                    selected_adapter = a
                    break

        warnings: list[str] = []

        # Step 1: Detect or apply bitrate
        if fixed_bitrate is not None:
            ok, msg = self._link.configure_and_up(
                interface, bitrate=fixed_bitrate, listen_only=False, one_shot=False, restart_ms=100
            )
            if not ok:
                warnings.append(msg)
            bitrate: int | None = fixed_bitrate if ok else None
            method = "manual"
        else:
            scanner = BaudScanner(self._link, self._open_transport)
            baud_res = scanner.scan(
                interface=interface,
                bitrates=bitrates or DEFAULT_BITRATES,
                listen_window_s=listen_window_s,
                allow_active_probe=allow_active_probe,
            )
            bitrate = baud_res.bitrate
            method = baud_res.method
            warnings.extend(baud_res.notes)

        if bitrate is None:
            return BusProfile(
                interface=interface,
                adapter=selected_adapter,
                bitrate=None,
                detection_method=method,
                warnings=warnings,
            )

        # Step 2: Capture live frames & execute read-only protocol probes
        observed: list[CanFrame] = []
        devices: list[DiscoveredDevice] = []
        with self._open_transport(interface) as bus:
            deadline = time.monotonic() + capture_window_s
            while time.monotonic() < deadline:
                frame = bus.recv(timeout=0.05)
                if frame is not None and not frame.is_error_frame:
                    observed.append(frame)

            seen_keys: set[tuple[str, int]] = set()
            for probe in self._probes:
                found = probe.detect(
                    transport=bus,
                    observed_frames=observed,
                    allow_active_sdo=allow_active_probe,
                    scan_node_range=scan_node_range,
                )
                for dev in found:
                    key = (dev.protocol, dev.node_id)
                    if key in seen_keys:
                        continue
                    seen_keys.add(key)
                    match_device(dev, self._signatures)
                    devices.append(dev)

        # Step 3: Collect any observed CAN IDs not claimed by identified devices
        claimed_ids: set[str] = set()
        for dev in devices:
            claimed_ids.update(dev.observed_cob_ids)
        unclassified = sorted(
            {
                (f"0x{f.arbitration_id:08X}" if f.is_extended_id else f"0x{f.arbitration_id:03X}")
                for f in observed
            }
            - claimed_ids
        )

        return BusProfile(
            interface=interface,
            adapter=selected_adapter,
            bitrate=bitrate,
            detection_method=method,
            devices=devices,
            unclassified_ids=unclassified,
            warnings=warnings,
        )
