"""Lightweight YAML loader/dumper wrapper with a zero-dependency fallback.

Uses `PyYAML` (`yaml.safe_load` / `yaml.safe_dump`) whenever installed, and falls
back to a clean minimal parser/dumper for flat + inline-list YAML files so core
CLI and unit tests also work on bare Python installations.
"""

from __future__ import annotations

import json
from typing import Any

try:
    import yaml as _pyyaml
except ImportError:  # pragma: no cover
    _pyyaml = None


def _parse_scalar(val: str) -> Any:
    v = val.strip()
    if not v or v in ("null", "None", "~"):
        return None
    if v in ("true", "True"):
        return True
    if v in ("false", "False"):
        return False
    if (v.startswith('"') and v.endswith('"')) or (v.startswith("'") and v.endswith("'")):
        return v[1:-1]
    if v.startswith("[") and v.endswith("]"):
        inner = v[1:-1].strip()
        if not inner:
            return []
        return [_parse_scalar(item) for item in inner.split(",")]
    try:
        return int(v, 0)
    except ValueError:
        pass
    try:
        return float(v)
    except ValueError:
        pass
    return v


def _fallback_load_yaml(text: str) -> dict[str, Any]:
    """Minimal parser supporting key: value, inline lists, and block string lists."""
    data: dict[str, Any] = {}
    current_list_key: str | None = None
    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        stripped = line.lstrip()
        if stripped.startswith("- ") and current_list_key is not None:
            data.setdefault(current_list_key, []).append(_parse_scalar(stripped[2:]))
            continue
        if ":" in stripped and not line.startswith("  "):
            key, val = stripped.split(":", 1)
            key = key.strip()
            val = val.strip()
            if val == "":
                data[key] = []
                current_list_key = key
            else:
                data[key] = _parse_scalar(val)
                current_list_key = None
    return data


def load_yaml(text: str) -> dict[str, Any]:
    """Parse YAML text into a Python dictionary."""
    if _pyyaml is not None:
        loaded = _pyyaml.safe_load(text)
        return loaded if isinstance(loaded, dict) else {}
    return _fallback_load_yaml(text)


def dump_yaml(data: Any) -> str:
    """Serialize a Python dict/list to clean YAML (or indented JSON-compatible YAML)."""
    if _pyyaml is not None:
        return _pyyaml.safe_dump(data, sort_keys=False, allow_unicode=True)
    return json.dumps(data, indent=2) + "\n"
