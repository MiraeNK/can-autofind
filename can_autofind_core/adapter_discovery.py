"""Automatic discovery of Linux SocketCAN interfaces and USB-to-CAN adapters.

Inspects `/sys/class/net` for kernel-managed CAN devices (e.g., `can0`, `can1`,
`vcan0`) and resolves USB vendor/product metadata for popular adapters such as
CANable / candleLight (`gs_usb`), PEAK PCAN-USB, Kvaser, Innomaker, and
NVIDIA Jetson `mttcan`. Also detects unattached serial `slcan` dongles.
"""

from __future__ import annotations

import os
from pathlib import Path

from .models import CanAdapter

# Linux ARPHRD_CAN interface type constant (<linux/if_arp.h>)
ARPHRD_CAN = 280

# Well-known USB-to-CAN VID:PID table for friendly display and udev hints.
# Manual extension: add your adapter's `lsusb` VID:PID here if it shows as generic.
KNOWN_USB_CAN_DEVICES: dict[str, str] = {
    "1d50:606f": "CANable / candleLight (gs_usb SocketCAN)",
    "1209:2323": "CANable Pro / gs_usb (SocketCAN)",
    "16d0:0f30": "CANable / Geschwister Schneider (gs_usb)",
    "0c72:000c": "PEAK-System PCAN-USB",
    "0c72:0012": "PEAK-System PCAN-USB FD",
    "0c72:0011": "PEAK-System PCAN-USB Pro FD",
    "0bfd:0120": "Kvaser Leaf Light v2",
    "0bfd:0010": "Kvaser Leaf Professional",
    "0483:5740": "STM32 Virtual COM / slcan USB-CAN",
    "1a86:7523": "CH340 Serial / Waveshare USB-CAN-A (slcan)",
}


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore").strip()
    except OSError:
        return ""


def _resolve_usb_info(net_dir: Path) -> tuple[str, str]:
    """Walk sysfs parent chain of a CAN netdev to locate USB VID:PID and product name."""
    dev_path = (net_dir / "device").resolve()
    cur = dev_path
    for _ in range(6):
        vid_file = cur / "idVendor"
        pid_file = cur / "idProduct"
        if vid_file.exists() and pid_file.exists():
            vid = _read_text(vid_file).lower()
            pid = _read_text(pid_file).lower()
            vid_pid = f"{vid}:{pid}"
            product = _read_text(cur / "product") or KNOWN_USB_CAN_DEVICES.get(vid_pid, "")
            return vid_pid, product
        if cur.parent == cur:
            break
        cur = cur.parent
    return "", ""


def _resolve_kernel_driver(net_dir: Path) -> str:
    driver_link = net_dir / "device" / "driver"
    if driver_link.exists():
        try:
            return os.path.basename(os.readlink(driver_link))
        except OSError:
            pass
    # Virtual CAN interfaces (`vcan0`) have no physical device symlink.
    if net_dir.name.startswith("vcan"):
        return "vcan"
    return "unknown"


def discover_adapters(
    sys_net_root: str = "/sys/class/net",
    include_vcan: bool = True,
    include_slcan_candidates: bool = True,
) -> list[CanAdapter]:
    """Return all detected SocketCAN interfaces (and optional slcan serial ports)."""
    adapters: list[CanAdapter] = []
    net_root = Path(sys_net_root)

    if net_root.exists():
        for entry in sorted(net_root.iterdir()):
            if not entry.is_dir():
                continue
            type_str = _read_text(entry / "type")
            if type_str != str(ARPHRD_CAN):
                continue

            iface = entry.name
            is_vcan = iface.startswith("vcan")
            if is_vcan and not include_vcan:
                continue

            driver = _resolve_kernel_driver(entry)
            vid_pid, product = ("", "Virtual SocketCAN") if is_vcan else _resolve_usb_info(entry)
            operstate = _read_text(entry / "operstate") or "unknown"

            adapters.append(
                CanAdapter(
                    interface=iface,
                    kind="vcan" if is_vcan else "socketcan",
                    kernel_driver=driver,
                    usb_vid_pid=vid_pid,
                    product_name=product or KNOWN_USB_CAN_DEVICES.get(vid_pid, ""),
                    operstate=operstate,
                )
            )

    # Optionally check `/sys/class/tty/ttyACM*` for unattached slcan firmware dongles.
    if include_slcan_candidates and not adapters:
        tty_root = Path("/sys/class/tty")
        if tty_root.exists():
            for entry in sorted(tty_root.iterdir()):
                if not entry.name.startswith(("ttyACM", "ttyUSB")):
                    continue
                vid_pid, product = _resolve_usb_info(entry)
                if vid_pid in ("1d50:606f", "0483:5740") or "can" in product.lower():
                    adapters.append(
                        CanAdapter(
                            interface=f"/dev/{entry.name}",
                            kind="slcan_serial",
                            kernel_driver="slcan",
                            usb_vid_pid=vid_pid,
                            product_name=product or "Serial SLCAN candidate (attach via slcand)",
                            operstate="unattached",
                            supports_listen_only=False,
                            supports_one_shot=False,
                        )
                    )

    return adapters
