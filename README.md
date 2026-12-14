# can-autofind

[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Linux SocketCAN](https://img.shields.io/badge/Linux-SocketCAN-FCC624?logo=linux&logoColor=black)](https://docs.kernel.org/networking/can.html)
[![ROS 2 Humble / Jazzy](https://img.shields.io/badge/ROS%202-Humble%20%7C%20Jazzy-22314E?logo=ros&logoColor=white)](https://docs.ros.org/)
[![CI](https://github.com/MiraeNK/can-autofind/actions/workflows/ci.yml/badge.svg)](https://github.com/MiraeNK/can-autofind/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

**Safe automated CAN bus bitrate detection, multi-protocol industrial motor driver fingerprinting, and ROS 2 discovery for Linux SocketCAN.**

Plug in a USB-to-CAN adapter (such as **CANable / `gs_usb`**, **PEAK PCAN-USB**, **Kvaser**, **Innomaker**, or **NVIDIA Jetson `mttcan`**), run `can-autofind scan`, and automatically identify:

1. Which Linux SocketCAN adapter (`can0`, `can1`, `slcan`) is connected and its USB VID:PID / kernel driver.
2. The active **CAN bus bitrate** (`50k` – `1M` bps) using a **two-stage non-disruptive algorithm** (passive `listen-only` sweep first, then safe `one-shot` read-only ACK/SDO probe if silent).
3. Connected **industrial motor controllers**, their **protocol** (**CANopen CiA-301 / CiA-402**, **ODrive CANSimple**, **VESC 29-bit**, **SAE J1939**), **Node IDs**, **vendor/model**, **firmware**, and **recommended ROS 2 driver**.
4. Export a machine-readable **YAML/JSON bus profile**, a standalone **manual bring-up script**, or a **captured vendor signature YAML** ready for ROS 2 bring-up.

> **Safety Guarantee:** `can-autofind` is **100% read-only**. It never transmits CiA-402 controlwords (`0x6040`), target velocities (`0x60FF`), torque commands, or NMT reset frames. Motor shafts will never move during discovery.

---

## Table of Contents

- [Why can-autofind?](#why-can-autofind)
- [Supported Hardware & Protocols](#supported-hardware--protocols)
- [Architecture](#architecture)
- [Quick Start (Clone, Install, Run)](#quick-start-clone-install-run)
- [Manual Setup Guide (Without Auto-Permissions)](#manual-setup-guide-without-auto-permissions)
- [CLI Reference](#cli-reference)
- [ROS 2 Integration (Humble & Jazzy)](#ros-2-integration-humble--jazzy)
- [Adding New Motor Driver Signatures (YAML)](#adding-new-motor-driver-signatures-yaml)
- [Physical Wiring & Termination Checklist](#physical-wiring--termination-checklist)
- [Troubleshooting](#troubleshooting)
- [Machine-Readable Index (`llms.txt`)](#machine-readable-index-llmstxt)

---

## Why can-autofind?

Integrating industrial BLDC/servo drives (Roboteq, TongYi, Kinco, ZLTECH, Maxon, etc.) on AMR/AGV platforms typically wastes hours on manual trial-and-error: guessing bitrates (`250k` vs `500k` vs `1M`), accidentally pushing drives into `BUS-OFF` with naive TX probing, hunting down Node IDs, and deciphering Object Dictionary metadata.

`can-autofind` solves this with:
- **Zero-dependency Linux core** (`socket.AF_CAN` raw SocketCAN + `PyYAML`; no compiled C wheels required on Fedora, Ubuntu, or Jetson).
- **Hardware-safe auto-baud** (passive `listen-only on` first; optional `one-shot on` + `restart-ms 100` hardware-ACK probe only when the bus is silent).
- **Full CANopen SDO Upload client** supporting both **Expedited** (<= 4 bytes) and **Segmented** (> 4 bytes, required to read full ASCII model strings from `0x1008:00` such as `"FBLG2360T"` or `"IxLII"`).
- **YAML-driven fingerprint database** (`can_autofind_core/signatures/*.yaml`) — add new industrial motor drivers without touching Python code.

---

## Supported Hardware & Protocols

### Verified & Built-in Motor Driver Signatures

| Signature ID | Vendor / Family | Protocol | Channels / Node | Common Bitrates | Field Status |
| :--- | :--- | :--- | :---: | :--- | :--- |
| `roboteq_canopen` | **Roboteq (Nidec)** FBLG2360T / FBL / SBL / HBL | CANopen (DS301 / DS402) | Dual-Channel (1 Node ID) | `250k`, `500k`, `125k`, `1M` | Verified (`FBLG2360T @ 250k`) |
| `tongyi_ixlii` | **TongYi Automation** IxLII Servo Drives | CANopen (CiA-402 PV) | Single-Axis / Node | `500k`, `250k`, `1M` | Verified (`IxLII @ 500k`) |
| `kinco_cia402` | **Kinco** FD / CD / JD Servo Drives | CANopen (CiA-402) | Single / Dual | `500k`, `1M`, `250k` | Built-in signature |
| `zltech_zlac` | **ZLTECH** ZLAC8015D / ZLAC8030L Hub Drives | CANopen (CiA-402) | Dual-Channel (1 Node ID) | `500k`, `250k`, `1M` | Built-in signature |
| `odrive_cansimple` | **ODrive** v3 / Pro / S1 | CANSimple (11-bit) | Single-Axis / Node | `250k`, `500k`, `1M` | Passive Heartbeat detector |
| `vesc_can` | **VESC** / Flipsky / Trampa | VESC Extended (29-bit) | Single-Axis / ID | `500k`, `250k`, `1M` | Passive STATUS detector |
| `generic_cia402` | Any **CiA-402** drive (Maxon, Elmo, Faulhaber, etc.) | CANopen (CiA-402) | Auto | `500k`, `250k`, `1M`, `125k` | Profile `0x1000 == 402` fallback |
| *(J1939 probe)* | Heavy AGV / Traction Drives (Curtis, Sevcon, ZAPI) | SAE J1939 (29-bit) | Per Source Address | `250k`, `500k` | Passive PGN / Address Claim |

### Supported Linux CAN Adapters

Any adapter exposed as a Linux **SocketCAN** interface works out of the box:
- **CANable / CANable 2.0 / `LC_CANABLE_V1.1` / candleLight / Innomaker USB2CAN** (`gs_usb`)
- **PEAK-System PCAN-USB / PCAN-USB FD** (`peak_usb`)
- **Kvaser Leaf Light v2** (`kvaser_usb`)
- **NVIDIA Jetson Orin / Xavier built-in CAN** (`mttcan`)
- **Virtual CAN (`vcan0`)** for simulation and CI testing
- **Serial SLCAN dongles** (`/dev/ttyACM*`, `/dev/ttyUSB*` via `slcand`)

---

## Architecture

```text
                        ┌───────────────────────────────────────┐
                        │  1. Adapter Discovery (sysfs / USB)   │
                        │     /sys/class/net/can* + VID:PID     │
                        └───────────────────┬───────────────────┘
                                            ▼
                        ┌───────────────────────────────────────┐
                        │  2. Two-Stage Safe Auto-Baud Scanner  │
                        │   Stage A: Passive `listen-only on`   │
                        │   Stage B: Safe `one-shot` ACK/SDO    │
                        │            (only if bus is silent)    │
                        └───────────────────┬───────────────────┘
                                            ▼
                        ┌───────────────────────────────────────┐
                        │  3. Multi-Protocol Read-Only Probes   │
                        │   • CANopen SDO (0x1000/1008/1018/    │
                        │     6502) + Heartbeat / TPDO passive  │
                        │   • ODrive / VESC / SAE J1939 passive │
                        └───────────────────┬───────────────────┘
                                            ▼
                        ┌───────────────────────────────────────┐
                        │  4. YAML Signature Matcher & Export   │
                        │   • CLI report + discovered_bus.yaml  │
                        │   • ROS 2 `/can_autofind/bus_profile` │
                        └───────────────────────────────────────┘
```

---

## Quick Start (Clone, Install, Run)

Works on **Fedora**, **Ubuntu**, **Debian**, and **NVIDIA Jetson**:

```bash
# 1. Clone the repository
git clone https://github.com/MiraeNK/can-autofind.git
cd can-autofind

# 2. Install system tools (can-utils, iproute2) + Python CLI
#    Add `--with-permissions` to install udev rules and passwordless `ip link set can*`
./scripts/install.sh --with-permissions

# 3. Check detected USB-to-CAN adapters
can-autofind adapters

# 4. Auto-detect bitrate + identify connected motor drivers + export profile
can-autofind scan --export discovered_bus.yaml
```

### Example Output

```text
========================================================================
 can-autofind v0.1.0 — CAN Bus Discovery Report
========================================================================
 Interface : can0 [gs_usb] (USB 1d50:606f — CANable / candleLight)
 Bitrate   : 250000 bps (passive_listen_only)
------------------------------------------------------------------------
 Devices (1 found):
  • Node 1   | CANOPEN  | Roboteq (Nidec) — FBLG2360T [Dual-Channel, confidence=high]
      VendorID=0x00000100  ProductCode=0x00002360  NMT=Operational  SW=v3.0
      CiA-402 Modes : PP (Profile Position), PV (Profile Velocity), TQ (Profile Torque)
      Observed IDs  : 0x181, 0x281, 0x701
      ROS 2 Driver  : roboteq_canopen_driver (or ros2_canopen proxy)
========================================================================
```

---

## Manual Setup Guide (Without Auto-Permissions)

If you prefer full manual control over Linux networking permissions or already know your bitrate:

```bash
# 1. Install only the Python package (no sudoers/udev changes)
pip install -e .

# 2. Bring up your SocketCAN interface manually (choose 250000 for Roboteq, 500000 for TongYi)
./scripts/setup_can_manual.sh can0 250000

# 3. Run fingerprinting at the fixed bitrate (skips auto-baud, no sudo needed if link is already UP)
can-autofind scan --interface can0 --bitrate 250000 --no-sudo

# 4. Or run a 100% passive listen-only scan (never sends even read-only SDO frames)
can-autofind scan --interface can0 --passive-only
```

**Manual udev installation (optional):**
```bash
sudo cp scripts/99-can-autofind.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules && sudo udevadm trigger
```

---

## CLI Reference

| Command | Description |
| :--- | :--- |
| `can-autofind adapters` | List all detected SocketCAN interfaces (`can*`, `vcan*`, `slcan`) with USB VID:PID and kernel driver. |
| `can-autofind scan` | Run full two-stage auto-baud detection + multi-protocol fingerprinting on the first CAN adapter. |
| `can-autofind scan -i can0 -b 250000` | Skip auto-baud and scan devices at a known bitrate (`250000` bps). |
| `can-autofind scan --passive-only` | Strict listen-only scan (zero transmitted frames). |
| `can-autofind scan --nodes 1-127` | Expand CANopen SDO node scan range (default `1-16` for fast scans). |
| `can-autofind scan --export bus.yaml` | Export full `BusProfile` to YAML (`.yaml`) or JSON (`.json`). |
| `can-autofind scan --export-script up.sh` | Generate a standalone bash script locked to the discovered bitrate. |
| `can-autofind scan --save-signature my_drive.yaml` | Capture exact live `0x1018` Vendor ID / Product Code / `0x1008` name into a reusable YAML signature! |
| `can-autofind signatures` | Print all loaded motor driver signature definitions. |

---

## ROS 2 Integration (Humble & Jazzy)

The `can_autofind_ros2` package wraps `can_autofind_core` into a standard ROS 2 `ament_python` node.

### Build inside your ROS 2 Workspace

```bash
# 1. Install core Python library
pip install -e /path/to/can-autofind

# 2. Symlink or copy `can_autofind_ros2` into your ROS 2 workspace
ln -s /path/to/can-autofind/can_autofind_ros2 ~/ros2_ws/src/can_autofind_ros2
cd ~/ros2_ws
colcon build --packages-select can_autofind_ros2
source install/setup.bash
```

### Launch

```bash
# Automatic interface + bitrate detection
ros2 launch can_autofind_ros2 can_autofind.launch.py

# Manual override for a known drive (e.g. Roboteq FBLG2360T @ 250 kbps)
ros2 launch can_autofind_ros2 can_autofind.launch.py interface:=can0 fixed_bitrate:=250000
```

### ROS 2 Interfaces

| Kind | Name | Type | Description |
| :--- | :--- | :--- | :--- |
| **Topic** | `/can_autofind/bus_profile` | `std_msgs/msg/String` *(Transient Local)* | Latched JSON `BusProfile` consumed by downstream launch/orchestration nodes. |
| **Topic** | `/diagnostics` | `diagnostic_msgs/msg/DiagnosticArray` | Standard ROS 2 diagnostics status for `rqt_robot_monitor` / fleet dashboards. |
| **Service** | `/can_autofind/rescan` | `std_srvs/srv/Trigger` | Triggers a fresh safe bus scan on demand. |

Edit `can_autofind_ros2/config/can_autofind_params.yaml` to customize candidate bitrates, scan node ranges, export file paths, or custom signature folders.

---

## Adding New Motor Driver Signatures (YAML)

You do **not** need to edit Python code to add support for a new motor controller.

### Fast Path (Capture from Live Hardware)

```bash
can-autofind scan --interface can0 --save-signature my_vendor.yaml
```

Then drop `my_vendor.yaml` into `can_autofind_core/signatures/` (or pass `--signatures-dir ./my_sigs`).

### Signature Schema

```yaml
id: my_vendor_drive
vendor: "Vendor Name"
model_family: "Series X Servo Drive"
protocol: canopen                  # canopen | odrive_cansimple | vesc | j1939
dual_channel: false                # true if 1 Node ID drives 2 independent motors
default_bitrates: [500000, 250000]
vendor_ids: [0x00000000]           # Exact CiA 0x1018:01 Vendor ID (highest priority)
product_codes: [0x00000000]        # Exact CiA 0x1018:02 Product Code
device_name_regex: "(?i)(series_x)" # Matched against CANopen 0x1008:00 string
require_cia402: false              # Set true only for generic CiA-402 fallback
recommended_ros2_driver: "ros2_canopen"
notes: "Short wiring or scaling note for human engineers."
```

---

## Physical Wiring & Termination Checklist

Before blaming software if `can-autofind scan` finds `bitrate: NOT DETECTED`:

1. **Three-wire connection:** Connect `CANH ↔ CANH`, `CANL ↔ CANL`, and `CAN GND ↔ Signal GND` (never connect CAN GND to chassis shield pins or high-current battery minus terminals).
2. **Termination resistors:** Place **two `120 Ω` resistors** — one at each physical end of the bus. With power **OFF**, multimeter resistance between `CANH` and `CANL` must read **~`60 Ω`**.
3. **Twisted pair:** Twist `CANH` and `CANL` together (or use a Cat5e twisted pair) to reject BLDC motor EMI.
4. **Adapter isolation:** If using a non-isolated USB-CAN adapter (such as standard CANable `gs_usb`), run your laptop on battery or insert a USB isolator during bench bring-up to avoid ground loops.

---

## Troubleshooting

| Symptom | Likely Cause | Fix |
| :--- | :--- | :--- |
| `No SocketCAN interface found` | USB-CAN dongle not plugged in or running `slcan` serial firmware | Check `lsusb` and `dmesg \| tail`. For `slcan` dongles, attach with `sudo slcand -o -c -s5 /dev/ttyACM0 can0`. |
| `sudo: a password is required` | `ip link` needs `CAP_NET_ADMIN` | Run `./scripts/install.sh --with-permissions` or run with `sudo can-autofind scan`. |
| `Bitrate: NOT DETECTED` | Swapped `CANH`/`CANL`, missing `120 Ω` termination, or controller logic power off (`PwrCtrl`) | Verify `~60 Ω` across `CANH–CANL` powered off, check drive power LED, and verify CAN is enabled on the drive. |
| Adapter rejects `one-shot` or `listen-only` | Older USB-CAN firmware | `can-autofind` automatically falls back to standard `bitrate` mode and logs a note in `Warnings`. |

---

## Running Unit Tests

Tests use Python's standard `unittest` (and are compatible with `pytest`), running cleanly on both Linux and Windows without physical CAN hardware:

```bash
python3 -m unittest discover -s tests -v
# or with pytest:
pytest -v
```

---

## Machine-Readable Index (`llms.txt`)

This repository includes an [`llms.txt`](llms.txt) manifest at the root directory providing structured metadata, module paths, CLI commands, ROS 2 interfaces, and YAML signature schemas for AI coding assistants and search indexers.

---

## Related Repositories

- [`MiraeNK/tongyi_canopen_driver`](https://github.com/MiraeNK/tongyi_canopen_driver) — ROS 2 Jazzy SocketCAN driver for TongYi IxLII CiA-402 servo drives.
- [`MiraeNK/AMR-Core`](https://github.com/MiraeNK/AMR-Core) — ROS 2 modular AMR architecture framework.
- [`MiraeNK/AMR-VANTAGE`](https://github.com/MiraeNK/AMR-VANTAGE) — Multi-robot VDA 5050 / MQTT Fleet Management system.

## License

[MIT](LICENSE) © 2026 Hafizh Husaini (`MiraeNK`)
