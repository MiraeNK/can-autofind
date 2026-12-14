"""YAML-driven motor driver fingerprinting and signature matcher.

Signatures live in `can_autofind_core/signatures/*.yaml` and can be extended by
passing `--signatures-dir /path/to/custom_signatures` without modifying source code.

Matching precedence (highest to lowest confidence):
  1. Exact match   : CiA Vendor ID (`0x1018:01`) + Product Code (`0x1018:02`)
  2. High match    : CiA Vendor ID OR `device_name_regex` matched against `0x1008:00`
  3. Medium match  : Protocol match + CiA-402 profile (`0x1000` == 402) fallback
  4. Low / Unknown : Raw node detected on bus without vendor signature match
"""

from __future__ import annotations

import re
from pathlib import Path

from .models import DiscoveredDevice, DriverSignature
from .yaml_compat import load_yaml

BUILTIN_SIGNATURES_DIR = Path(__file__).parent / "signatures"


def _parse_int_list(values: object) -> list[int]:
    if not isinstance(values, list):
        return []
    out: list[int] = []
    for item in values:
        if isinstance(item, int):
            out.append(item)
        elif isinstance(item, str):
            try:
                out.append(int(item, 0))
            except ValueError:
                pass
    return out


def load_signatures(extra_dirs: list[Path] | None = None) -> list[DriverSignature]:
    """Load all built-in and user-supplied YAML motor driver signatures."""
    dirs = [BUILTIN_SIGNATURES_DIR]
    if extra_dirs:
        dirs.extend(extra_dirs)

    signatures: list[DriverSignature] = []
    seen_ids: set[str] = set()

    for directory in dirs:
        if not directory.exists():
            continue
        for path in sorted(directory.glob("*.yaml")):
            raw = load_yaml(path.read_text(encoding="utf-8"))
            sig_id = str(raw.get("id", path.stem))
            if sig_id in seen_ids:
                continue
            seen_ids.add(sig_id)
            signatures.append(
                DriverSignature(
                    id=sig_id,
                    vendor=str(raw.get("vendor", "Unknown")),
                    model_family=str(raw.get("model_family", "Unknown")),
                    protocol=str(raw.get("protocol", "canopen")).lower(),
                    dual_channel=bool(raw.get("dual_channel", False)),
                    default_bitrates=_parse_int_list(raw.get("default_bitrates", [])),
                    vendor_ids=_parse_int_list(raw.get("vendor_ids", [])),
                    product_codes=_parse_int_list(raw.get("product_codes", [])),
                    device_name_regex=str(raw.get("device_name_regex", "")),
                    require_cia402=bool(raw.get("require_cia402", False)),
                    recommended_ros2_driver=str(raw.get("recommended_ros2_driver", "")),
                    notes=str(raw.get("notes", "")),
                    raw_metadata=raw,
                )
            )
    return signatures


def match_device(
    device: DiscoveredDevice,
    signatures: list[DriverSignature],
) -> DiscoveredDevice:
    """Enrich a DiscoveredDevice in place with the highest-scoring signature match."""
    best_sig: DriverSignature | None = None
    best_score = 0
    best_conf = "low"

    for sig in signatures:
        if sig.protocol != device.protocol:
            continue

        score = 0
        conf = "low"

        # 1) Exact Vendor ID + Product Code match (CiA 0x1018)
        vid_match = device.vendor_id is not None and device.vendor_id in sig.vendor_ids
        pcode_match = device.product_code is not None and device.product_code in sig.product_codes

        if vid_match and pcode_match:
            score = 100
            conf = "exact"
        elif vid_match:
            score = 80
            conf = "high"

        # 2) Device name regex match (0x1008 or passive protocol name)
        if sig.device_name_regex and device.device_name:
            if re.search(sig.device_name_regex, device.device_name):
                score = max(score, 85 if vid_match else 75)
                conf = "exact" if vid_match else "high"

        # 3) Generic CiA-402 fallback (0x1000 lower 16 bits == 402)
        if score == 0 and sig.require_cia402 and device.cia_profile == 402:
            score = 40
            conf = "medium"

        # 4) Protocol-specific non-CANopen fallback (ODrive / VESC / J1939)
        if (
            score == 0
            and sig.protocol != "canopen"
            and not sig.vendor_ids
            and not sig.device_name_regex
        ):
            score = 50
            conf = "medium"

        if score > best_score:
            best_score = score
            best_sig = sig
            best_conf = conf

    if best_sig is not None:
        device.signature_id = best_sig.id
        device.vendor = best_sig.vendor
        device.model = device.device_name or best_sig.model_family
        device.dual_channel = best_sig.dual_channel
        device.confidence = best_conf
        device.recommended_ros2_driver = best_sig.recommended_ros2_driver
        device.notes = best_sig.notes
    return device
