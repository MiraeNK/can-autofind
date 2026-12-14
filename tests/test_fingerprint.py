"""Unit tests verifying all built-in YAML motor driver signatures and matching."""

from __future__ import annotations

import unittest

from can_autofind_core.fingerprint import load_signatures, match_device
from can_autofind_core.models import DiscoveredDevice


class TestFingerprintSignatures(unittest.TestCase):
    def setUp(self) -> None:
        self.signatures = load_signatures()

    def test_builtin_signatures_loaded(self) -> None:
        ids = {s.id for s in self.signatures}
        for expected in ("roboteq_canopen", "tongyi_ixlii", "kinco_cia402", "zltech_zlac", "odrive_cansimple", "vesc_can", "generic_cia402"):
            self.assertIn(expected, ids)

    def test_match_roboteq_fblg2360t(self) -> None:
        dev = DiscoveredDevice(node_id=1, protocol="canopen", device_name="FBLG2360T", cia_profile=402)
        match_device(dev, self.signatures)
        self.assertEqual(dev.signature_id, "roboteq_canopen")
        self.assertTrue(dev.dual_channel)
        self.assertEqual(dev.confidence, "high")

    def test_match_tongyi_ixlii(self) -> None:
        dev = DiscoveredDevice(node_id=10, protocol="canopen", device_name="TongYi-IxLII", cia_profile=402)
        match_device(dev, self.signatures)
        self.assertEqual(dev.signature_id, "tongyi_ixlii")
        self.assertFalse(dev.dual_channel)
        self.assertIn("tongyi_canopen_driver", dev.recommended_ros2_driver)

    def test_match_generic_cia402_fallback(self) -> None:
        dev = DiscoveredDevice(node_id=5, protocol="canopen", device_name="UnknownServo9000", cia_profile=402)
        match_device(dev, self.signatures)
        self.assertEqual(dev.signature_id, "generic_cia402")
        self.assertEqual(dev.confidence, "medium")

    def test_match_odrive_and_vesc(self) -> None:
        od = DiscoveredDevice(node_id=0, protocol="odrive_cansimple", device_name="ODrive CANSimple Axis")
        match_device(od, self.signatures)
        self.assertEqual(od.signature_id, "odrive_cansimple")

        ve = DiscoveredDevice(node_id=12, protocol="vesc", device_name="VESC Motor Controller")
        match_device(ve, self.signatures)
        self.assertEqual(ve.signature_id, "vesc_can")


if __name__ == "__main__":
    unittest.main()
