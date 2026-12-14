"""ROS 2 node that runs safe CAN bus auto-discovery on startup and on demand.

Published topics:
  - /can_autofind/bus_profile   (std_msgs/msg/String — latched JSON BusProfile)
  - /diagnostics                (diagnostic_msgs/msg/DiagnosticArray)

Services:
  - /can_autofind/rescan        (std_srvs/srv/Trigger — re-run safe bus scan)

Manual override:
  Edit `config/can_autofind_params.yaml` to lock a specific interface or bitrate,
  disable active probing (`allow_active_probe: false`), or export a YAML profile.
"""

from __future__ import annotations

import json
from pathlib import Path

import rclpy
from diagnostic_msgs.msg import DiagnosticArray, DiagnosticStatus, KeyValue
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import String
from std_srvs.srv import Trigger

from can_autofind_core.exporter import export_bus_profile
from can_autofind_core.models import BusProfile
from can_autofind_core.scanner import CanBusDiscoveryEngine


class CanAutofindNode(Node):
    """ROS 2 lifecycle-friendly CAN bus auto-discovery and diagnostics node."""

    def __init__(self) -> None:
        super().__init__("can_autofind_node")

        # ── Configurable parameters (override via YAML or CLI -p) ─────────────
        self.declare_parameter("interface", "")                 # Empty = auto-pick first can*
        self.declare_parameter("fixed_bitrate", 0)              # 0 = run auto-baud; >0 = skip sweep
        self.declare_parameter("bitrates", [500000, 250000, 1000000, 125000])
        self.declare_parameter("listen_window_s", 1.0)
        self.declare_parameter("capture_window_s", 0.8)
        self.declare_parameter("allow_active_probe", True)
        self.declare_parameter("node_scan_min", 1)
        self.declare_parameter("node_scan_max", 16)
        self.declare_parameter("export_path", "")               # Optional YAML/JSON export file
        self.declare_parameter("extra_signatures_dir", "")      # Optional custom YAML signatures dir

        latched_qos = QoSProfile(
            depth=1,
            reliability=ReliabilityPolicy.RELIABLE,
            durability=DurabilityPolicy.TRANSIENT_LOCAL,
        )
        self._profile_pub = self.create_publisher(String, "/can_autofind/bus_profile", latched_qos)
        self._diag_pub = self.create_publisher(DiagnosticArray, "/diagnostics", 10)
        self._rescan_srv = self.create_service(Trigger, "/can_autofind/rescan", self._on_rescan)

        extra_dir = self.get_parameter("extra_signatures_dir").get_parameter_value().string_value
        self._engine = CanBusDiscoveryEngine(
            extra_signature_dirs=[Path(extra_dir)] if extra_dir else None
        )

        # Perform initial discovery once at node startup.
        self._run_scan()

    def _run_scan(self) -> BusProfile:
        iface = self.get_parameter("interface").get_parameter_value().string_value or None
        fixed_rate = self.get_parameter("fixed_bitrate").get_parameter_value().integer_value
        rates = list(self.get_parameter("bitrates").get_parameter_value().integer_array_value)
        listen_s = self.get_parameter("listen_window_s").get_parameter_value().double_value
        capture_s = self.get_parameter("capture_window_s").get_parameter_value().double_value
        active = self.get_parameter("allow_active_probe").get_parameter_value().bool_value
        n_min = self.get_parameter("node_scan_min").get_parameter_value().integer_value
        n_max = self.get_parameter("node_scan_max").get_parameter_value().integer_value
        export_path = self.get_parameter("export_path").get_parameter_value().string_value

        self.get_logger().info(
            f"Starting CAN discovery (interface={iface or 'auto'}, fixed_bitrate={fixed_rate or 'auto'})..."
        )
        profile = self._engine.discover(
            interface=iface,
            fixed_bitrate=fixed_rate if fixed_rate > 0 else None,
            bitrates=rates or None,
            listen_window_s=listen_s,
            capture_window_s=capture_s,
            allow_active_probe=active,
            scan_node_range=(n_min, n_max),
        )

        msg = String()
        msg.data = json.dumps(profile.to_dict(), indent=2)
        self._profile_pub.publish(msg)
        self._publish_diagnostics(profile)

        if export_path:
            out = export_bus_profile(profile, Path(export_path))
            self.get_logger().info(f"Exported discovered bus profile to {out}")

        if profile.bitrate is not None:
            self.get_logger().info(
                f"Locked {profile.interface} @ {profile.bitrate} bps ({profile.detection_method}); "
                f"found {len(profile.devices)} device(s)."
            )
        else:
            self.get_logger().warn(f"No CAN bitrate detected on {profile.interface}.")

        return profile

    def _publish_diagnostics(self, profile: BusProfile) -> None:
        arr = DiagnosticArray()
        arr.header.stamp = self.get_clock().now().to_msg()

        status = DiagnosticStatus()
        status.name = f"can_autofind: {profile.interface}"
        status.hardware_id = profile.adapter.usb_vid_pid if profile.adapter else profile.interface
        if profile.bitrate is None:
            status.level = DiagnosticStatus.ERROR
            status.message = "No active CAN bus bitrate detected"
        elif not profile.devices:
            status.level = DiagnosticStatus.WARN
            status.message = f"Bitrate locked at {profile.bitrate} bps, no devices matched"
        else:
            status.level = DiagnosticStatus.OK
            status.message = f"{profile.bitrate} bps — {len(profile.devices)} device(s) discovered"

        status.values = [
            KeyValue(key="interface", value=str(profile.interface)),
            KeyValue(key="bitrate", value=str(profile.bitrate or 0)),
            KeyValue(key="detection_method", value=profile.detection_method),
            KeyValue(key="device_count", value=str(len(profile.devices))),
        ]
        for dev in profile.devices:
            status.values.append(
                KeyValue(
                    key=f"node_{dev.node_id}",
                    value=f"{dev.vendor} {dev.model} ({dev.protocol}, {dev.recommended_ros2_driver})",
                )
            )

        arr.status.append(status)
        self._diag_pub.publish(arr)

    def _on_rescan(self, _request: Trigger.Request, response: Trigger.Response) -> Trigger.Response:
        profile = self._run_scan()
        response.success = profile.bitrate is not None
        response.message = (
            f"{profile.interface} @ {profile.bitrate} bps — {len(profile.devices)} device(s)"
            if profile.bitrate is not None
            else "Scan failed to lock onto a CAN bitrate."
        )
        return response


def main(args=None) -> None:
    rclpy.init(args=args)
    node = CanAutofindNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()
