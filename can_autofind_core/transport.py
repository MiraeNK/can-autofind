"""Low-level CAN frame transport built on native Linux SocketCAN (AF_CAN).

Using Python's built-in `socket.AF_CAN` avoids binary wheel compilation issues
on Fedora/Ubuntu/Jetson while keeping latency minimal. A `MockCanTransport`
is also provided for deterministic offline testing and CI on non-Linux hosts.
"""

from __future__ import annotations

import select
import socket
import struct
import time
from abc import ABC, abstractmethod
from collections import deque

from .models import CanFrame

# Linux SocketCAN struct can_frame layout (16 bytes):
#   uint32 can_id  (with flags in top 3 bits)
#   uint8  can_dlc (0..8)
#   uint8  __pad, __res0, __res1 (3 padding bytes)
#   uint8  data[8]
CAN_FRAME_FMT = "=IB3x8s"
CAN_FRAME_SIZE = struct.calcsize(CAN_FRAME_FMT)

# Linux <linux/can.h> ID bit masks
CAN_EFF_FLAG = 0x80000000  # 29-bit Extended Frame Format
CAN_RTR_FLAG = 0x40000000  # Remote Transmission Request
CAN_ERR_FLAG = 0x20000000  # Error Message Frame
CAN_SFF_MASK = 0x000007FF  # 11-bit Standard ID mask
CAN_EFF_MASK = 0x1FFFFFFF  # 29-bit Extended ID mask


class CanTransport(ABC):
    """Abstract transport interface used by baud_scanner and protocol probes."""

    @abstractmethod
    def send(self, frame: CanFrame) -> None:
        """Transmit a single CAN frame."""

    @abstractmethod
    def recv(self, timeout: float = 0.1) -> CanFrame | None:
        """Receive one CAN frame, returning None on timeout."""

    def drain(self, max_frames: int = 256) -> int:
        """Flush any queued incoming frames before starting an SDO transaction."""
        count = 0
        while count < max_frames and self.recv(timeout=0.0) is not None:
            count += 1
        return count

    @abstractmethod
    def close(self) -> None:
        """Release underlying socket resources."""

    def __enter__(self) -> CanTransport:
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()


class SocketCanTransport(CanTransport):
    """Native Linux SocketCAN raw socket transport (zero third-party deps)."""

    def __init__(self, interface: str, receive_own_messages: bool = False) -> None:
        if not hasattr(socket, "AF_CAN"):
            raise RuntimeError(
                "Linux SocketCAN (socket.AF_CAN) is not available on this OS. "
                "Run on Linux (Fedora/Ubuntu/Jetson) or use MockCanTransport for tests."
            )
        self.interface = interface
        self._sock = socket.socket(socket.AF_CAN, socket.SOCK_RAW, socket.CAN_RAW)

        # Subscribe to CAN error frames so the scanner can inspect bus faults if needed.
        if hasattr(socket, "CAN_RAW_ERR_FILTER"):
            self._sock.setsockopt(
                socket.SOL_CAN_RAW, socket.CAN_RAW_ERR_FILTER, 0x1FFFFFFF
            )
        if hasattr(socket, "CAN_RAW_RECV_OWN_MSGS"):
            self._sock.setsockopt(
                socket.SOL_CAN_RAW,
                socket.CAN_RAW_RECV_OWN_MSGS,
                1 if receive_own_messages else 0,
            )

        self._sock.bind((interface,))
        self._sock.setblocking(False)

    def send(self, frame: CanFrame) -> None:
        raw_id = frame.arbitration_id & (CAN_EFF_MASK if frame.is_extended_id else CAN_SFF_MASK)
        if frame.is_extended_id:
            raw_id |= CAN_EFF_FLAG
        if frame.is_remote_frame:
            raw_id |= CAN_RTR_FLAG
        payload = frame.data[:8].ljust(8, b"\x00")
        packed = struct.pack(CAN_FRAME_FMT, raw_id, min(len(frame.data), 8), payload)
        self._sock.send(packed)

    def recv(self, timeout: float = 0.1) -> CanFrame | None:
        ready, _, _ = select.select([self._sock], [], [], max(0.0, timeout))
        if not ready:
            return None
        try:
            raw = self._sock.recv(CAN_FRAME_SIZE)
        except BlockingIOError:
            return None
        if len(raw) < CAN_FRAME_SIZE:
            return None

        raw_id, dlc, raw_data = struct.unpack(CAN_FRAME_FMT, raw[:CAN_FRAME_SIZE])
        is_err = bool(raw_id & CAN_ERR_FLAG)
        is_rtr = bool(raw_id & CAN_RTR_FLAG)
        is_eff = bool(raw_id & CAN_EFF_FLAG)
        arb_id = raw_id & (CAN_EFF_MASK if is_eff else CAN_SFF_MASK)
        return CanFrame(
            arbitration_id=arb_id,
            data=raw_data[: min(dlc, 8)],
            is_extended_id=is_eff,
            is_remote_frame=is_rtr,
            is_error_frame=is_err,
            timestamp=time.monotonic(),
        )

    def close(self) -> None:
        try:
            self._sock.close()
        except OSError:
            pass


class MockCanTransport(CanTransport):
    """In-memory CAN transport for deterministic unit testing without hardware."""

    def __init__(self, rx_frames: list[CanFrame] | None = None, responder=None) -> None:
        self.rx_queue: deque[CanFrame] = deque(rx_frames or [])
        self.tx_log: list[CanFrame] = []
        self._responder = responder  # Optional callable(frame) -> list[CanFrame]

    def push_rx(self, frame: CanFrame) -> None:
        self.rx_queue.append(frame)

    def send(self, frame: CanFrame) -> None:
        self.tx_log.append(frame)
        if self._responder is not None:
            replies = self._responder(frame) or []
            for rep in replies:
                self.rx_queue.append(rep)

    def recv(self, timeout: float = 0.1) -> CanFrame | None:
        if self.rx_queue:
            return self.rx_queue.popleft()
        return None

    def close(self) -> None:
        pass
