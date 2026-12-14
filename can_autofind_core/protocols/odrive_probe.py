"""ODrive CANSimple passive protocol detector (11-bit CAN IDs).

ODrive CANSimple packs `arbitration_id = (node_id << 5) | cmd_id`, where
`cmd_id == 0x001` is the 8-byte periodic Heartbeat message (`axis_error`,
`axis_state`, `flags`). Avoids false positives on CANopen COB-IDs by requiring
8-byte payload and valid ODrive `axis_state` values (0..14) outside CANopen ranges.
"""

from __future__ import annotations

from ..models import CanFrame, DiscoveredDevice
from ..transport import CanTransport
from .base import ProtocolProbe


class ODriveProbe(ProtocolProbe):
    """Detects ODrive v3/Pro/S1 controllers via passive CANSimple Heartbeat frames."""

    name = "odrive_cansimple"

    def detect(
        self,
        transport: CanTransport,
        observed_frames: list[CanFrame],
        allow_active_sdo: bool = True,
        scan_node_range: tuple[int, int] = (1, 16),
    ) -> list[DiscoveredDevice]:
        # Ignore frames that look like standard CANopen NMT/TPDO/SDO traffic.
        canopen_present = any(
            (not f.is_extended_id) and (0x701 <= f.arbitration_id <= 0x77F)
            for f in observed_frames
        )
        if canopen_present:
            return []

        found: dict[int, set[str]] = {}
        for frame in observed_frames:
            if frame.is_extended_id or frame.is_error_frame or len(frame.data) != 8:
                continue
            cmd_id = frame.arbitration_id & 0x1F
            node_id = frame.arbitration_id >> 5
            # ODrive Heartbeat: cmd_id == 0x001, axis_state (byte 4) in 0..14
            if cmd_id == 0x001 and 0 <= node_id <= 63 and frame.data[4] <= 14:
                found.setdefault(node_id, set()).add(f"0x{frame.arbitration_id:03X}")

        return [
            DiscoveredDevice(
                node_id=nid,
                protocol="odrive_cansimple",
                device_name="ODrive CANSimple Axis",
                observed_cob_ids=sorted(cobs),
            )
            for nid, cobs in sorted(found.items())
        ]
