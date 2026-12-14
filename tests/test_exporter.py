"""Unit tests for BusProfile YAML/JSON export, manual script, and signature capture."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from can_autofind_core.exporter import (
    export_bus_profile,
    generate_manual_bringup_script,
    generate_signature_yaml,
)
from can_autofind_core.models import BusProfile, DiscoveredDevice
from can_autofind_core.yaml_compat import load_yaml


class TestExporter(unittest.TestCase):
    def setUp(self) -> None:
        self.dev = DiscoveredDevice(
            node_id=1,
            protocol="canopen",
            vendor="Roboteq (Nidec)",
            model="FBLG2360T",
            device_name="FBLG2360T",
            dual_channel=True,
            vendor_id=0x00000100,
            product_code=0x00002360,
            cia_profile=402,
            sw_version="v3.0",
            recommended_ros2_driver="roboteq_canopen_driver",
        )
        self.profile = BusProfile(
            interface="can0",
            bitrate=250_000,
            detection_method="passive_listen_only",
            devices=[self.dev],
        )

    def test_export_json_and_yaml(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p_json = export_bus_profile(self.profile, Path(tmp) / "bus.json")
            data = json.loads(p_json.read_text(encoding="utf-8"))
            self.assertEqual(data["bitrate"], 250_000)
            self.assertEqual(data["devices"][0]["device_name"], "FBLG2360T")

            p_yaml = export_bus_profile(self.profile, Path(tmp) / "bus.yaml")
            self.assertIn("250000", p_yaml.read_text(encoding="utf-8"))

    def test_generate_manual_bringup_script(self) -> None:
        script = generate_manual_bringup_script(self.profile)
        self.assertIn("BITRATE=\"${2:-250000}\"", script)
        self.assertIn("restart-ms 100", script)

    def test_generate_signature_yaml_roundtrip(self) -> None:
        yml = generate_signature_yaml(self.dev, bitrate=250_000)
        parsed = load_yaml(yml)
        self.assertEqual(parsed["id"], "fblg2360t")
        self.assertEqual(parsed["vendor_ids"], [0x00000100])
        self.assertEqual(parsed["product_codes"], [0x00002360])
        self.assertTrue(parsed["dual_channel"])


if __name__ == "__main__":
    unittest.main()
