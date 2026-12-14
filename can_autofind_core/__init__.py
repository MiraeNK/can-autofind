"""can-autofind core library.

Safe automated CAN bus bitrate detection, multi-protocol device fingerprinting,
and bus topology export for industrial motor drivers on Linux SocketCAN.
"""

__version__ = "0.1.0"

from .models import (
    BaudDetectionResult,
    BusProfile,
    CanAdapter,
    CanFrame,
    DiscoveredDevice,
    DriverSignature,
)

__all__ = [
    "BaudDetectionResult",
    "BusProfile",
    "CanAdapter",
    "CanFrame",
    "DiscoveredDevice",
    "DriverSignature",
    "__version__",
]
