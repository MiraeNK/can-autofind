"""VESC 29-bit Extended CAN passive status frame detector.

VESC / Flipsky / Trampa motor controllers broadcast 29-bit extended frames
where `packet_id = (arb_id >> 8) & 0xFF` and `controller_id = arb_id & 0xFF`.
Standard periodic status packet IDs: 9 (STATUS_1), 14..16 (STATUS_2..4), 27 (STATUS_5).
"""

from __future__ import annotations

from ..models import CanFrame, DiscoveredDevice
from ..transport import CanTransport
from .base import ProtocolProbe

VESC_STATUS_PACKET_IDS = {9, 14, 15, 16, 27}


class VescProbe(ProtocolProbe):
    """Detects VESC controllers passively via 29-bit Extended CAN status frames."""

    name = "vesc"

    def detect(
        self,
        transport: CanTransport,
        observed_frames: list[CanFrame],
        allow_active_sdo: bool = True,
        scan_node_range: tuple[int, int] = (1, 16),
    ) -> list[DiscoveredDevice]:
        found: dict[int, set[str]] = {}
        for frame in observed_frames:
            if not frame.is_extended_id or frame.is_error_frame:
                continue
            packet_id = (frame.arbitration_id >> 8) & 0xFF
            upper_bits = frame.arbitration_id >> 16
            ctrl_id = frame.arbitration_id & 0xFF
            if upper_bits == 0 and packet_id in VESC_STATUS_PACKET_IDS:
                found.setdefault(ctrl_id, set()).add(f"0x{frame.arbitration_id:08X}")

        return [
            DiscoveredDevice(
                node_id=cid,
                protocol="vesc",
                device_name="VESC Motor Controller",
                observed_cob_ids=sorted(cobs),
            )
            for cid, cobs in sorted(found.items())
        ]
