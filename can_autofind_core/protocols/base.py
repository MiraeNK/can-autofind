"""Abstract base class for pluggable CAN protocol detectors.

To add support for a new CAN protocol (e.g. UAVCAN/Cyphal or proprietary OEM):
  1. Subclass `ProtocolProbe` in `can_autofind_core/protocols/`.
  2. Implement `detect(...)` using ONLY passive inspection or read-only queries.
  3. Register the instance in `DEFAULT_PROBES` inside `protocols/__init__.py`.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from ..models import CanFrame, DiscoveredDevice
from ..transport import CanTransport


class ProtocolProbe(ABC):
    """Plugin interface for identifying devices speaking a specific CAN protocol."""

    name: str = "generic"

    @abstractmethod
    def detect(
        self,
        transport: CanTransport,
        observed_frames: list[CanFrame],
        allow_active_sdo: bool = True,
        scan_node_range: tuple[int, int] = (1, 16),
    ) -> list[DiscoveredDevice]:
        """Inspect passively captured frames and optionally run read-only queries."""
