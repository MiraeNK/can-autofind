"""SAE J1939 (29-bit Extended CAN) passive detector for heavy AGV / traction drives.

Detects J1939 nodes broadcasting Address Claim (PGN 60928 / 0x00EE00) or
standard 29-bit J1939 frames (Curtis, Sevcon, ZAPI, industrial traction controllers).
"""

from __future__ import annotations

from ..models import CanFrame, DiscoveredDevice
from ..transport import CanTransport
from .base import ProtocolProbe


class J1939Probe(ProtocolProbe):
    """Detects SAE J1939 source addresses from 29-bit Extended CAN frames."""

    name = "j1939"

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
            # Exclude VESC (upper 13 bits == 0)
            if (frame.arbitration_id >> 16) == 0:
                continue
            pf = (frame.arbitration_id >> 16) & 0xFF
            sa = frame.arbitration_id & 0xFF
            # Address Claim (PF=0xEE) or standard J1939 broadcast PGNs (PF >= 0xF0)
            if (pf == 0xEE or pf >= 0xF0) and sa < 0xFE:
                found.setdefault(sa, set()).add(f"0x{frame.arbitration_id:08X}")

        return [
            DiscoveredDevice(
                node_id=sa,
                protocol="j1939",
                device_name=f"SAE J1939 Node (SA 0x{sa:02X})",
                observed_cob_ids=sorted(cobs),
            )
            for sa, cobs in sorted(found.items())
        ]
