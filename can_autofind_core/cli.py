"""Command-line interface for `can-autofind`.

Usage examples:
  can-autofind adapters
  can-autofind scan --interface can0 --export discovered_bus.yaml
  can-autofind scan --interface can0 --bitrate 250000 --save-signature my_roboteq.yaml
  can-autofind signatures
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .baud_scanner import DEFAULT_BITRATES
from .exporter import (
    export_bus_profile,
    generate_manual_bringup_script,
    generate_signature_yaml,
)
from .fingerprint import load_signatures
from .link_manager import LinuxIpLinkManager
from .models import BusProfile
from .scanner import CanBusDiscoveryEngine


def _parse_bitrates(raw: str) -> list[int]:
    return [int(x.strip()) for x in raw.split(",") if x.strip()]


def _parse_node_range(raw: str) -> tuple[int, int]:
    parts = raw.split("-")
    if len(parts) == 2:
        return int(parts[0]), int(parts[1])
    val = int(parts[0])
    return val, val


def _print_profile(profile: BusProfile) -> None:
    print("=" * 72)
    print(f" can-autofind v{__version__} — CAN Bus Discovery Report")
    print("=" * 72)
    if profile.adapter:
        a = profile.adapter
        usb = f" (USB {a.usb_vid_pid} — {a.product_name})" if a.usb_vid_pid else ""
        print(f" Interface : {profile.interface} [{a.kernel_driver}]{usb}")
    else:
        print(f" Interface : {profile.interface}")
    print(f" Bitrate   : {profile.bitrate if profile.bitrate else 'NOT DETECTED'} bps ({profile.detection_method})")
    print("-" * 72)

    if not profile.devices:
        print(" Devices   : None identified.")
    else:
        print(f" Devices ({len(profile.devices)} found):")
        for d in profile.devices:
            ch = "Dual-Channel" if d.dual_channel else "Single-Channel"
            vid = f"0x{d.vendor_id:08X}" if d.vendor_id is not None else "n/a"
            pcode = f"0x{d.product_code:08X}" if d.product_code is not None else "n/a"
            print(
                f"  • Node {d.node_id:<3d} | {d.protocol.upper():<8s} | {d.vendor} — {d.model} "
                f"[{ch}, confidence={d.confidence}]"
            )
            print(
                f"      VendorID={vid}  ProductCode={pcode}  "
                f"NMT={d.nmt_state or 'n/a'}  SW={d.sw_version or 'n/a'}"
            )
            if d.supported_drive_modes:
                print(f"      CiA-402 Modes : {', '.join(d.supported_drive_modes)}")
            if d.observed_cob_ids:
                print(f"      Observed IDs  : {', '.join(d.observed_cob_ids)}")
            if d.recommended_ros2_driver:
                print(f"      ROS 2 Driver  : {d.recommended_ros2_driver}")

    if profile.unclassified_ids:
        print(f" Unclassified CAN IDs: {', '.join(profile.unclassified_ids)}")

    if profile.warnings:
        print("-" * 72)
        print(" Warnings / Notes:")
        for w in profile.warnings:
            print(f"  ! {w}")
    print("=" * 72)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="can-autofind",
        description="Safe automated CAN bus bitrate detection & industrial motor driver discovery.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    # 1) adapters
    p_ad = sub.add_parser("adapters", help="List detected Linux SocketCAN / USB-CAN adapters.")
    p_ad.add_argument("--json", action="store_true", help="Output adapter list as JSON.")

    # 2) scan
    p_sc = sub.add_parser("scan", help="Auto-detect bitrate and fingerprint connected CAN devices.")
    p_sc.add_argument("-i", "--interface", default=None, help="CAN interface (default: first SocketCAN adapter, e.g. can0).")
    p_sc.add_argument("-b", "--bitrate", type=int, default=None, help="Skip auto-baud and use a fixed bitrate (e.g. 250000 or 500000).")
    p_sc.add_argument(
        "--bitrates",
        default=",".join(str(b) for b in DEFAULT_BITRATES),
        help="Comma-separated candidate bitrates for auto-baud.",
    )
    p_sc.add_argument("--listen-window", type=float, default=1.0, help="Passive listen-only duration per bitrate (seconds).")
    p_sc.add_argument("--capture-window", type=float, default=0.8, help="Passive frame capture window after locking bitrate (seconds).")
    p_sc.add_argument("--passive-only", action="store_true", help="Never transmit active probe/SDO frames (100%% listen-only).")
    p_sc.add_argument("--nodes", default="1-16", help="CANopen Node ID range for read-only SDO scan (e.g. 1-16 or 1-127).")
    p_sc.add_argument("--no-sudo", action="store_true", help="Run `ip link` without `sudo -n` (use if already root or CAP_NET_ADMIN).")
    p_sc.add_argument("--signatures-dir", type=Path, default=None, help="Additional directory of custom YAML driver signatures.")
    p_sc.add_argument("--export", type=Path, default=None, help="Export BusProfile to YAML (.yaml) or JSON (.json).")
    p_sc.add_argument("--export-script", type=Path, default=None, help="Write standalone manual SocketCAN bring-up shell script.")
    p_sc.add_argument("--save-signature", type=Path, default=None, help="Capture the first discovered device into a reusable YAML signature.")
    p_sc.add_argument("--json", action="store_true", help="Print BusProfile as raw JSON.")

    # 3) signatures
    p_sig = sub.add_parser("signatures", help="List loaded motor driver fingerprint signatures.")
    p_sig.add_argument("--signatures-dir", type=Path, default=None, help="Additional signature directory.")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "adapters":
        engine = CanBusDiscoveryEngine()
        adapters = engine.list_adapters()
        if args.json:
            print(json.dumps([a.__dict__ for a in adapters], indent=2))
            return 0
        if not adapters:
            print("No Linux CAN adapters detected. Plug in a SocketCAN dongle (e.g. CANable) and retry.")
            return 1
        for a in adapters:
            print(f"{a.interface:<12s} | {a.kind:<12s} | driver={a.kernel_driver:<10s} | usb={a.usb_vid_pid or '-':<10s} | {a.product_name}")
        return 0

    if args.command == "signatures":
        extra = [args.signatures_dir] if args.signatures_dir else None
        sigs = load_signatures(extra)
        for s in sigs:
            rates = ",".join(str(r) for r in s.default_bitrates) or "any"
            print(f"{s.id:<22s} | {s.protocol:<16s} | {s.vendor:<18s} | bitrates={rates:<22s} | {s.model_family}")
        return 0

    if args.command == "scan":
        link_mgr = LinuxIpLinkManager(use_sudo=False if args.no_sudo else None)
        extra = [args.signatures_dir] if args.signatures_dir else None
        engine = CanBusDiscoveryEngine(link_manager=link_mgr, extra_signature_dirs=extra)

        profile = engine.discover(
            interface=args.interface,
            fixed_bitrate=args.bitrate,
            bitrates=_parse_bitrates(args.bitrates),
            listen_window_s=args.listen_window,
            capture_window_s=args.capture_window,
            allow_active_probe=not args.passive_only,
            scan_node_range=_parse_node_range(args.nodes),
        )

        if args.json:
            print(json.dumps(profile.to_dict(), indent=2))
        else:
            _print_profile(profile)

        if args.export:
            out = export_bus_profile(profile, args.export)
            print(f"[saved] Bus profile exported to {out}")

        if args.export_script:
            args.export_script.parent.mkdir(parents=True, exist_ok=True)
            args.export_script.write_text(generate_manual_bringup_script(profile), encoding="utf-8")
            print(f"[saved] Manual SocketCAN bring-up script written to {args.export_script}")

        if args.save_signature and profile.devices:
            args.save_signature.parent.mkdir(parents=True, exist_ok=True)
            args.save_signature.write_text(
                generate_signature_yaml(profile.devices[0], profile.bitrate), encoding="utf-8"
            )
            print(f"[saved] Captured live signature template written to {args.save_signature}")

        return 0 if profile.bitrate is not None else 2

    return 0


if __name__ == "__main__":
    sys.exit(main())
