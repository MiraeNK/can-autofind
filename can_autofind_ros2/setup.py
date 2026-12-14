import os
from glob import glob

from setuptools import find_packages, setup

package_name = "can_autofind_ros2"

setup(
    name=package_name,
    version="0.1.0",
    packages=find_packages(exclude=["test"]),
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/" + package_name]),
        ("share/" + package_name, ["package.xml"]),
        (os.path.join("share", package_name, "launch"), glob("launch/*.launch.py")),
        (os.path.join("share", package_name, "config"), glob("config/*.yaml")),
    ],
    install_requires=["setuptools", "can-autofind"],
    zip_safe=True,
    maintainer="Hafizh Husaini",
    maintainer_email="miraenk7@gmail.com",
    description="ROS 2 wrapper node for automated CAN bus bitrate detection and motor driver discovery.",
    license="MIT",
    entry_points={
        "console_scripts": [
            "discovery_node = can_autofind_ros2.discovery_node:main",
        ],
    },
)
