"""CANopen (CiA-301 / CiA-402) passive listener and read-only SDO identity scanner.

Supports industrial CANopen motor drives including Roboteq (FBLG2360T/Gen4),
TongYi Automation (IxLII), Kinco, ZLTECH, Maxon, Elmo, Faulhaber, and Curtis.

Read-only objects queried (never writes controlwords or velocity setpoints):
  - 0x1000:00  Device Type (lower 16 bits = 402 -> CiA-402 Motion Drive)
  - 0x1008:00  Manufacturer Device Name (supports Segmented SDO Upload > 4 bytes)
  - 0x1009:00  Manufacturer Hardware Version
  - 0x100A:00  Manufacturer Software/Firmware Version
  - 0x1018:01  Vendor ID (official CiA Vendor ID)
  - 0x1018:02  Product Code
  - 0x1018:03  Revision Number
  - 0x1018:04  Serial Number
  - 0x6502:00  CiA-402 Supported Drive Modes bitmask (PP, PV, PT, HM, CSP, CSV, CST)
"""

from __future__ import annotations

import struct
import time

from ..models import CanFrame, DiscoveredDevice
from ..transport import CanTransport
from .base import ProtocolProbe

# CANopen NMT Heartbeat state mapping (COB-ID 0x700 + node_id, byte 0 & 0x7F)
NMT_STATES: dict[int, str] = {
    0x00: "Boot-up",
    0x04: "Stopped",
    0x05: "Operational",
    0x7F: "Pre-Operational",
}

# CiA-402 Object 0x6502 (Supported Drive Modes) bit definitions
CIA402_DRIVE_MODES: dict[int, str] = {
    0: "PP (Profile Position)",
    1: "VL (Velocity)",
    2: "PV (Profile Velocity)",
    3: "TQ (Profile Torque)",
    5: "HM (Homing)",
    6: "IP (Interpolated Position)",
    7: "CSP (Cyclic Sync Position)",
    8: "CSV (Cyclic Sync Velocity)",
    9: "CST (Cyclic Sync Torque)",
}


def decode_cia402_modes(bitmask: int) -> list[str]:
    """Decode CiA-402 0x6502 bitmask into human-readable mode names."""
    return [label for bit, label in CIA402_DRIVE_MODES.items() if bitmask & (1 << bit)]


def sdo_upload(
    transport: CanTransport,
    node_id: int,
    index: int,
    subindex: int = 0,
    timeout_s: float = 0.08,
    max_segments: int = 16,
) -> bytes | None:
    """Perform a read-only CANopen SDO Upload (supports both Expedited & Segmented).

    Returns raw bytes on success, or None on SDO abort (0x80) or timeout.
    """
    req_cob = 0x600 + node_id
    rep_cob = 0x580 + node_id

    # Initiate Upload Request: cs=2 (0x40), index (uint16 LE), subindex (uint8)
    init_req = CanFrame(
        arbitration_id=req_cob,
        data=struct.pack("<BHB4x", 0x40, index, subindex),
    )
    transport.send(init_req)

    deadline = time.monotonic() + timeout_s
    init_rep: CanFrame | None = None
    while time.monotonic() < deadline:
        frame = transport.recv(timeout=0.01)
        if frame is None or frame.is_extended_id or frame.is_error_frame:
            continue
        if frame.arbitration_id != rep_cob or len(frame.data) < 4:
            continue
        # Verify index/subindex matches our request (or abort 0x80)
        cmd = frame.data[0]
        rep_idx, rep_sub = struct.unpack_from("<HB", frame.data, 1)
        if cmd == 0x80 and rep_idx == index and rep_sub == subindex:
            return None  # SDO Abort — object unsupported on this drive
        if (cmd >> 5) == 2 and rep_idx == index and rep_sub == subindex:
            init_rep = frame
            break

    if init_rep is None:
        return None

    cmd = init_rep.data[0]
    expedited = bool(cmd & 0x02)
    size_indicated = bool(cmd & 0x01)

    # Case 1: Expedited transfer (payload <= 4 bytes inside init_rep.data[4:8])
    if expedited:
        unused = ((cmd >> 2) & 0x03) if size_indicated else 0
        n_bytes = max(0, 4 - unused)
        return init_rep.data[4 : 4 + n_bytes]

    # Case 2: Segmented transfer (e.g., ASCII strings in 0x1008/0x1009/0x100A)
    expected_size = (
        struct.unpack_from("<I", init_rep.data, 4)[0] if size_indicated and len(init_rep.data) >= 8 else None
    )
    buf = bytearray()
    toggle = 0
    for _ in range(max_segments):
        seg_cmd = 0x60 | (toggle << 4)  # ccs=3 (Upload Segment), t=toggle
        transport.send(CanFrame(arbitration_id=req_cob, data=bytes([seg_cmd]) + b"\x00" * 7))
        seg_deadline = time.monotonic() + timeout_s
        seg_rep: CanFrame | None = None
        while time.monotonic() < seg_deadline:
            frame = transport.recv(timeout=0.01)
            if frame is None or frame.is_extended_id or frame.is_error_frame:
                continue
            if frame.arbitration_id != rep_cob or len(frame.data) < 1:
                continue
            rcmd = frame.data[0]
            if rcmd == 0x80:
                return None
            if (rcmd >> 5) == 0 and ((rcmd >> 4) & 0x01) == toggle:
                seg_rep = frame
                break
        if seg_rep is None:
            break
        rcmd = seg_rep.data[0]
        unused = (rcmd >> 1) & 0x07
        is_last = bool(rcmd & 0x01)
        chunk_len = max(0, min(7 - unused, len(seg_rep.data) - 1))
        buf.extend(seg_rep.data[1 : 1 + chunk_len])
        toggle ^= 1
        if is_last:
            break

    if expected_size is not None and len(buf) > expected_size:
        return bytes(buf[:expected_size])
    return bytes(buf)


def _sdo_read_u32(transport: CanTransport, node_id: int, index: int, subindex: int = 0) -> int | None:
    raw = sdo_upload(transport, node_id, index, subindex)
    if raw is None or len(raw) < 4:
        return None
    return struct.unpack_from("<I", raw, 0)[0]


def _sdo_read_str(transport: CanTransport, node_id: int, index: int, subindex: int = 0) -> str:
    raw = sdo_upload(transport, node_id, index, subindex)
    if not raw:
        return ""
    return raw.split(b"\x00", 1)[0].decode("ascii", errors="ignore").strip()


class CanopenProbe(ProtocolProbe):
    """Detects CANopen nodes via passive COB-ID analysis and read-only SDO queries."""

    name = "canopen"

    def detect(
        self,
        transport: CanTransport,
        observed_frames: list[CanFrame],
        allow_active_sdo: bool = True,
        scan_node_range: tuple[int, int] = (1, 16),
    ) -> list[DiscoveredDevice]:
        # 1) Extract candidate Node IDs & COB-IDs from passive traffic.
        node_cobs: dict[int, set[str]] = {}
        node_nmt: dict[int, str] = {}

        for frame in observed_frames:
            if frame.is_extended_id or frame.is_error_frame:
                continue
            cid = frame.arbitration_id
            # Standard CANopen pre-defined connection set (11-bit):
            #   0x701..0x77F Heartbeat / Boot-up
            #   0x181..0x1FF TPDO1 | 0x281..0x2FF TPDO2 | 0x381..0x3FF TPDO3 | 0x481..0x4FF TPDO4
            #   0x081..0x0FF EMCY  | 0x581..0x5FF SDO TX
            if 0x701 <= cid <= 0x77F:
                nid = cid - 0x700
                node_cobs.setdefault(nid, set()).add(f"0x{cid:03X}")
                if frame.data:
                    node_nmt[nid] = NMT_STATES.get(frame.data[0] & 0x7F, f"0x{frame.data[0]:02X}")
            elif (
                (0x181 <= cid <= 0x1FF)
                or (0x281 <= cid <= 0x2FF)
                or (0x381 <= cid <= 0x3FF)
                or (0x481 <= cid <= 0x4FF)
                or (0x581 <= cid <= 0x5FF)
            ):
                nid = cid & 0x7F
                if 1 <= nid <= 127:
                    node_cobs.setdefault(nid, set()).add(f"0x{cid:03X}")

        # 2) Build list of Node IDs to probe via SDO (observed first, then scan_node_range).
        candidate_ids: list[int] = sorted(node_cobs.keys())
        if allow_active_sdo:
            lo, hi = max(1, scan_node_range[0]), min(127, scan_node_range[1])
            for nid in range(lo, hi + 1):
                if nid not in node_cobs:
                    candidate_ids.append(nid)

        devices: list[DiscoveredDevice] = []
        for nid in candidate_ids:
            has_passive = nid in node_cobs
            dev_type: int | None = None
            vendor_id: int | None = None
            product_code: int | None = None
            revision: int | None = None
            serial_num: int | None = None
            dev_name = ""
            hw_ver = ""
            sw_ver = ""
            modes: list[str] = []

            if allow_active_sdo:
                transport.drain()
                dev_type = _sdo_read_u32(transport, nid, 0x1000, 0)
                if dev_type is not None or has_passive:
                    vendor_id = _sdo_read_u32(transport, nid, 0x1018, 1)
                    product_code = _sdo_read_u32(transport, nid, 0x1018, 2)
                    revision = _sdo_read_u32(transport, nid, 0x1018, 3)
                    serial_num = _sdo_read_u32(transport, nid, 0x1018, 4)
                    dev_name = _sdo_read_str(transport, nid, 0x1008, 0)
                    hw_ver = _sdo_read_str(transport, nid, 0x1009, 0)
                    sw_ver = _sdo_read_str(transport, nid, 0x100A, 0)
                    modes_raw = _sdo_read_u32(transport, nid, 0x6502, 0)
                    if modes_raw is not None:
                        modes = decode_cia402_modes(modes_raw)

            # Skip nodes that neither sent passive traffic nor answered SDO.
            if not has_passive and dev_type is None and vendor_id is None:
                continue

            cia_profile = (dev_type & 0xFFFF) if dev_type is not None else None
            devices.append(
                DiscoveredDevice(
                    node_id=nid,
                    protocol="canopen",
                    nmt_state=node_nmt.get(nid, ""),
                    device_type=dev_type,
                    cia_profile=cia_profile,
                    vendor_id=vendor_id,
                    product_code=product_code,
                    revision=revision,
                    serial_number=serial_num,
                    device_name=dev_name,
                    hw_version=hw_ver,
                    sw_version=sw_ver,
                    supported_drive_modes=modes,
                    observed_cob_ids=sorted(node_cobs.get(nid, set())),
                )
            )

        return devices
