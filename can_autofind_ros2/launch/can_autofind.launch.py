"""Launch file for can_autofind_ros2 discovery node.

Usage:
  ros2 launch can_autofind_ros2 can_autofind.launch.py
  ros2 launch can_autofind_ros2 can_autofind.launch.py interface:=can0 fixed_bitrate:=250000
"""

from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description() -> LaunchDescription:
    default_params = str(
        Path(get_package_share_directory("can_autofind_ros2"))
        / "config"
        / "can_autofind_params.yaml"
    )

    return LaunchDescription(
        [
            DeclareLaunchArgument("params_file", default_value=default_params),
            DeclareLaunchArgument("interface", default_value=""),
            DeclareLaunchArgument("fixed_bitrate", default_value="0"),
            Node(
                package="can_autofind_ros2",
                executable="discovery_node",
                name="can_autofind_node",
                output="screen",
                parameters=[
                    LaunchConfiguration("params_file"),
                    {
                        "interface": LaunchConfiguration("interface"),
                        "fixed_bitrate": LaunchConfiguration("fixed_bitrate"),
                    },
                ],
            ),
        ]
    )
