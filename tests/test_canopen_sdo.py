"""Unit tests for CANopen SDO Upload (Expedited & Segmented) and probe discovery."""

from __future__ import annotations

import struct
import unittest

from can_autofind_core.models import CanFrame
from can_autofind_core.protocols.canopen_probe import (
    CanopenProbe,
    decode_cia402_modes,
    sdo_upload,
)
from can_autofind_core.transport import MockCanTransport


class FakeRoboteqResponder:
    """Simulates a Roboteq FBLG2360T CANopen Node 1 responding to read-only SDOs."""

    def __init__(self, node_id: int = 1) -> None:
        self.node_id = node_id
        self._seg_data = b""
        self._seg_pos = 0
        self._objects: dict[tuple[int, int], bytes] = {
            (0x1000, 0): struct.pack("<I", 0x00020192),  # CiA-402 Servo Drive
            (0x1008, 0): b"FBLG2360T",                   # 9 bytes -> triggers Segmented SDO!
            (0x1009, 0): b"RevC",                        # 4 bytes -> Expedited
            (0x100A, 0): b"v3.0f",                       # 5 bytes -> Segmented
            (0x1018, 1): struct.pack("<I", 0x00000100),
            (0x1018, 2): struct.pack("<I", 0x00002360),
            (0x1018, 3): struct.pack("<I", 0x00030000),
            (0x1018, 4): struct.pack("<I", 0x12345678),
            (0x6502, 0): struct.pack("<I", (1 << 0) | (1 << 2) | (1 << 3)),  # PP, PV, TQ
        }

    def __call__(self, req: CanFrame) -> list[CanFrame]:
        if req.arbitration_id != 0x600 + self.node_id or len(req.data) < 4:
            return []
        rep_id = 0x580 + self.node_id
        cmd = req.data[0]

        # Initiate Upload Request (0x40)
        if cmd == 0x40:
            idx, sub = struct.unpack_from("<HB", req.data, 1)
            val = self._objects.get((idx, sub))
            if val is None:
                return [CanFrame(rep_id, struct.pack("<BHBI", 0x80, idx, sub, 0x06020000))]
            if len(val) <= 4:
                unused = 4 - len(val)
                hdr = 0x43 | (unused << 2)  # scs=2, e=1, s=1
                return [CanFrame(rep_id, struct.pack("<BHB", hdr, idx, sub) + val.ljust(4, b"\x00"))]
            # Segmented initiate (scs=2, e=0, s=1 -> 0x41)
            self._seg_data = val
            self._seg_pos = 0
            return [CanFrame(rep_id, struct.pack("<BHBI", 0x41, idx, sub, len(val)))]

        # Segment Upload Request (ccs=3 -> 0x60 or 0x70)
        if (cmd >> 5) == 3:
            toggle = (cmd >> 4) & 0x01
            chunk = self._seg_data[self._seg_pos : self._seg_pos + 7]
            self._seg_pos += len(chunk)
            is_last = 1 if self._seg_pos >= len(self._seg_data) else 0
            unused = 7 - len(chunk)
            rcmd = (toggle << 4) | (unused << 1) | is_last
            return [CanFrame(rep_id, bytes([rcmd]) + chunk.ljust(7, b"\x00"))]

        return []


class TestCanopenSdoAndProbe(unittest.TestCase):
    def test_expedited_and_segmented_sdo_upload(self) -> None:
        bus = MockCanTransport(responder=FakeRoboteqResponder(node_id=1))
        raw_type = sdo_upload(bus, 1, 0x1000, 0)
        self.assertIsNotNone(raw_type)
        self.assertEqual(struct.unpack("<I", raw_type)[0], 0x00020192)

        raw_name = sdo_upload(bus, 1, 0x1008, 0)
        self.assertEqual(raw_name, b"FBLG2360T")

        # Unsupported object returns None cleanly (SDO abort 0x80)
        self.assertIsNone(sdo_upload(bus, 1, 0x9999, 0))

    def test_canopen_probe_discovers_node_metadata(self) -> None:
        bus = MockCanTransport(responder=FakeRoboteqResponder(node_id=1))
        observed = [
            CanFrame(0x701, b"\x05"),                # Heartbeat Operational
            CanFrame(0x181, b"\x00\x00\x00\x00"),    # TPDO1
        ]
        probe = CanopenProbe()
        devices = probe.detect(bus, observed, allow_active_sdo=True, scan_node_range=(1, 4))
        self.assertEqual(len(devices), 1)
        dev = devices[0]
        self.assertEqual(dev.node_id, 1)
        self.assertEqual(dev.nmt_state, "Operational")
        self.assertEqual(dev.device_name, "FBLG2360T")
        self.assertEqual(dev.sw_version, "v3.0f")
        self.assertEqual(dev.cia_profile, 402)
        self.assertIn("PV (Profile Velocity)", dev.supported_drive_modes)
        self.assertEqual(dev.observed_cob_ids, ["0x181", "0x701"])

    def test_decode_cia402_modes(self) -> None:
        modes = decode_cia402_modes((1 << 2) | (1 << 8))
        self.assertEqual(modes, ["PV (Profile Velocity)", "CSV (Cyclic Sync Velocity)"])


if __name__ == "__main__":
    unittest.main()
