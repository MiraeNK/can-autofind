"""Extensible protocol probe plugins for industrial CAN motor drivers."""

from .base import ProtocolProbe
from .canopen_probe import CanopenProbe
from .j1939_probe import J1939Probe
from .odrive_probe import ODriveProbe
from .vesc_probe import VescProbe

DEFAULT_PROBES: list[ProtocolProbe] = [
    CanopenProbe(),
    ODriveProbe(),
    VescProbe(),
    J1939Probe(),
]

__all__ = [
    "ProtocolProbe",
    "CanopenProbe",
    "ODriveProbe",
    "VescProbe",
    "J1939Probe",
    "DEFAULT_PROBES",
]
