"""Data models for CAN adapters, frames, baud scan results, and discovered devices.

All structures are pure dataclasses so they serialize cleanly to JSON/YAML
for CLI reports, ROS 2 parameter files, and automated bring-up pipelines.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any


@dataclass(slots=True)
class CanFrame:
    """Single CAN 2.0 frame (11-bit standard or 29-bit extended)."""

    arbitration_id: int
    data: bytes = b""
    is_extended_id: bool = False
    is_remote_frame: bool = False
    is_error_frame: bool = False
    timestamp: float = 0.0

    @property
    def dlc(self) -> int:
        return len(self.data)


@dataclass(slots=True)
class CanAdapter:
    """Detected Linux CAN interface (SocketCAN netdev or unattached slcan serial)."""

    interface: str                 # e.g., "can0", "can1", or "/dev/ttyACM0" (slcan)
    kind: str                      # "socketcan" | "vcan" | "slcan_serial"
    kernel_driver: str = "unknown" # e.g., "gs_usb", "peak_usb", "kvaser_usb", "mttcan"
    usb_vid_pid: str = ""          # e.g., "1d50:606f" (CANable / candleLight)
    product_name: str = ""         # Human-readable USB product string if available
    operstate: str = "unknown"     # "up" | "down" | "unknown"
    current_bitrate: int | None = None
    supports_listen_only: bool = True
    supports_one_shot: bool = True


@dataclass(slots=True)
class LinkStats:
    """Hardware error counters and bus state read from Linux SocketCAN netlink/ip."""

    state: str = "UNKNOWN"   # ERROR-ACTIVE | ERROR-WARNING | ERROR-PASSIVE | BUS-OFF | STOPPED
    tx_errors: int = 0
    rx_errors: int = 0
    rx_packets: int = 0
    tx_packets: int = 0
    bus_errors: int = 0


@dataclass(slots=True)
class BaudDetectionResult:
    """Result returned by the two-stage safe bitrate detector."""

    interface: str
    bitrate: int | None
    method: str                          # "passive_listen_only" | "active_one_shot_ack" | "active_sdo_probe" | "manual" | "not_found"
    frames_observed: int = 0
    rx_errors: int = 0
    tx_errors: int = 0
    candidates_tried: list[int] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass(slots=True)
class DriverSignature:
    """Declarative motor driver fingerprint loaded from signatures/*.yaml."""

    id: str                                # Unique key, e.g. "roboteq_fblg23xx"
    vendor: str                            # e.g. "Roboteq"
    model_family: str                      # e.g. "FBLG2360T / RoboG4 Dual-Channel BLDC"
    protocol: str                          # "canopen" | "odrive_cansimple" | "vesc" | "j1939"
    dual_channel: bool = False             # True for 1-Node-ID dual-axis drives (Roboteq, ZLTECH)
    default_bitrates: list[int] = field(default_factory=list)
    vendor_ids: list[int] = field(default_factory=list)          # CiA 0x1018:01 Vendor IDs
    product_codes: list[int] = field(default_factory=list)       # CiA 0x1018:02 Product Codes
    device_name_regex: str = ""                                  # Regex matched against 0x1008:00
    require_cia402: bool = False                                 # Match 0x1000 profile == 402
    recommended_ros2_driver: str = ""                            # Suggested ROS 2 package name
    notes: str = ""
    raw_metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class DiscoveredDevice:
    """Single motor controller or CAN node identified on the bus."""

    node_id: int
    protocol: str                          # "canopen" | "odrive_cansimple" | "vesc" | "j1939"
    vendor: str = "Unknown"
    model: str = "Unknown"
    signature_id: str = "unmatched"
    confidence: str = "low"                # "exact" | "high" | "medium" | "low"
    dual_channel: bool = False
    nmt_state: str = ""                    # e.g. "Operational", "Pre-Operational", "Stopped"
    device_type: int | None = None         # CANopen 0x1000:00
    cia_profile: int | None = None         # Lower 16 bits of 0x1000 (e.g. 402 for CiA-402)
    vendor_id: int | None = None           # CANopen 0x1018:01
    product_code: int | None = None        # CANopen 0x1018:02
    revision: int | None = None            # CANopen 0x1018:03
    serial_number: int | None = None       # CANopen 0x1018:04
    device_name: str = ""                  # CANopen 0x1008:00
    hw_version: str = ""                   # CANopen 0x1009:00
    sw_version: str = ""                   # CANopen 0x100A:00
    supported_drive_modes: list[str] = field(default_factory=list)  # From 0x6502:00
    observed_cob_ids: list[str] = field(default_factory=list)       # Hex strings e.g. ["0x181", "0x701"]
    recommended_ros2_driver: str = ""
    notes: str = ""


@dataclass(slots=True)
class BusProfile:
    """Complete exported snapshot of a discovered CAN bus topology."""

    schema_version: str = "1.0"
    generated_at_utc: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds")
    )
    interface: str = "can0"
    adapter: CanAdapter | None = None
    bitrate: int | None = None
    detection_method: str = "not_found"
    devices: list[DiscoveredDevice] = field(default_factory=list)
    unclassified_ids: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
