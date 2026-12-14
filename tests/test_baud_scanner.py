"""Unit tests for the two-stage safe auto-baud scanner and ip-link stats parser."""

from __future__ import annotations

import unittest

from can_autofind_core.baud_scanner import BaudScanner
from can_autofind_core.link_manager import LinkManager, parse_ip_link_stats
from can_autofind_core.models import CanFrame, LinkStats
from can_autofind_core.transport import MockCanTransport


class FakeLinkManager(LinkManager):
    """Simulates a CAN interface whose real attached drive runs at `true_bitrate`."""

    def __init__(self, true_bitrate: int, silent_bus: bool = False) -> None:
        self.true_bitrate = true_bitrate
        self.silent_bus = silent_bus
        self.active_bitrate: int | None = None
        self.listen_only: bool = False
        self.tx_count = 0

    def configure_and_up(
        self,
        interface: str,
        bitrate: int,
        listen_only: bool = False,
        one_shot: bool = False,
        restart_ms: int = 100,
    ) -> tuple[bool, str]:
        self.active_bitrate = bitrate
        self.listen_only = listen_only
        self.tx_count = 0
        return True, ""

    def bring_down(self, interface: str) -> None:
        self.active_bitrate = None

    def get_stats(self, interface: str) -> LinkStats:
        if self.active_bitrate == self.true_bitrate:
            return LinkStats(state="ERROR-ACTIVE", tx_errors=0, rx_errors=0, tx_packets=self.tx_count)
        # Wrong bitrate causes TX errors if we attempted active probing
        return LinkStats(
            state="ERROR-PASSIVE" if self.tx_count > 0 else "ERROR-ACTIVE",
            tx_errors=128 if self.tx_count > 0 else 0,
            rx_errors=0,
            tx_packets=self.tx_count,
        )


class TestBaudScanner(unittest.TestCase):
    def test_stage1_passive_listen_only_locks_roboteq_250k(self) -> None:
        link = FakeLinkManager(true_bitrate=250_000, silent_bus=False)

        def open_bus(_iface: str) -> MockCanTransport:
            if link.active_bitrate == 250_000:
                return MockCanTransport(
                    rx_frames=[CanFrame(0x701, b"\x05"), CanFrame(0x181, b"\x01\x02\x03\x04")]
                )
            return MockCanTransport()

        scanner = BaudScanner(link, open_bus)
        res = scanner.scan("can0", bitrates=[500_000, 250_000, 125_000], listen_window_s=0.05)
        self.assertEqual(res.bitrate, 250_000)
        self.assertEqual(res.method, "passive_listen_only")
        self.assertEqual(res.candidates_tried, [500_000, 250_000])

    def test_stage2_active_one_shot_ack_locks_silent_500k_bus(self) -> None:
        link = FakeLinkManager(true_bitrate=500_000, silent_bus=True)

        def open_bus(_iface: str) -> MockCanTransport:
            def on_tx(_frame: CanFrame):
                link.tx_count += 1
                return []  # Silent node still hardware-ACKs at 500k -> tx_errors == 0
            return MockCanTransport(responder=on_tx)

        scanner = BaudScanner(link, open_bus)
        res = scanner.scan(
            "can0",
            bitrates=[250_000, 500_000],
            listen_window_s=0.02,
            allow_active_probe=True,
            active_probe_node_ids=[1],
        )
        self.assertEqual(res.bitrate, 500_000)
        self.assertEqual(res.method, "active_one_shot_ack")

    def test_parse_ip_link_stats(self) -> None:
        sample = """
3: can0: <NOARP,UP,LOWER_UP,ECHO> mtu 16 qdisc pfifo_fast state UP mode DEFAULT group default qlen 10
    link/can  promiscuity 0 allmulti 0 minmtu 0 maxmtu 0
    can state ERROR-ACTIVE (berr-counter tx 0 rx 0) restart-ms 100
          bitrate 250000 sample-point 0.875
    RX:  bytes packets errors dropped  missed   mcast
           160      20      0       0       0       0
    TX:  bytes packets errors dropped carrier collsns
            24       3      0       0       0       0
"""
        st = parse_ip_link_stats(sample)
        self.assertEqual(st.state, "ERROR-ACTIVE")
        self.assertEqual(st.tx_errors, 0)
        self.assertEqual(st.rx_errors, 0)
        self.assertEqual(st.rx_packets, 20)
        self.assertEqual(st.tx_packets, 3)


if __name__ == "__main__":
    unittest.main()
