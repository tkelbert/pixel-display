"""Shared helpers: color parsing, enum resolution, defaults."""

from __future__ import annotations

import os
import re
from enum import Enum
from typing import Any

DEFAULT_MAC = os.environ.get("PIXELBRIDGE_MAC", "90:40:0A:DB:D7:B8")
DEFAULT_URL = os.environ.get("PIXELBRIDGE_URL", "http://127.0.0.1:8787")
DEFAULT_HOST = os.environ.get("PIXELBRIDGE_HOST", "127.0.0.1")
DEFAULT_PORT = int(os.environ.get("PIXELBRIDGE_PORT", "8787"))


class BridgeError(RuntimeError):
    """Raised when the pixelbridge HTTP API returns an error."""


def parse_color(value: Any) -> tuple[int, int, int] | None:
    """Parse '#RRGGBB', 'RRGGBB', 'r,g,b', [r,g,b] or int 0xRRGGBB."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError(f"invalid color: {value!r}")
    if isinstance(value, (list, tuple)):
        if len(value) != 3:
            raise ValueError(f"color array must have 3 components: {value!r}")
        return tuple(max(0, min(255, int(c))) for c in value)  # type: ignore[return-value]
    if isinstance(value, int):
        return ((value >> 16) & 0xFF, (value >> 8) & 0xFF, value & 0xFF)
    s = str(value).strip().lower()
    if s.startswith("0x"):
        s = s[2:]
    s = s.lstrip("#")
    if "," in s:
        parts = [p.strip() for p in s.split(",")]
        if len(parts) != 3:
            raise ValueError(f"invalid color: {value!r}")
        return tuple(max(0, min(255, int(p))) for p in parts)  # type: ignore[return-value]
    if re.fullmatch(r"[0-9a-f]{6}", s):
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    if re.fullmatch(r"[0-9a-f]{3}", s):
        return (int(s[0] * 2, 16), int(s[1] * 2, 16), int(s[2] * 2, 16))
    raise ValueError(f"invalid color: {value!r} (use #RRGGBB, r,g,b or [r,g,b])")


def resolve_enum(enum_cls: type[Enum], value: Any, default: Enum | None = None,
                 aliases: dict[str, str] | None = None) -> Enum:
    """Resolve an enum from int, numeric string, name (case/underscore-insensitive) or alias."""
    if value is None or value == "":
        if default is not None:
            return default
        valid = ", ".join(m.name for m in enum_cls)
        raise ValueError(f"{enum_cls.__name__} is required (one of: {valid})")
    if isinstance(value, enum_cls):
        return value
    if isinstance(value, bool):
        raise ValueError(f"invalid {enum_cls.__name__}: {value!r}")
    if isinstance(value, int):
        try:
            return enum_cls(value)
        except ValueError:
            valid = ", ".join(f"{m.name}={m.value}" for m in enum_cls)
            raise ValueError(f"invalid {enum_cls.__name__}: {value!r} (valid: {valid})") from None
    s = str(value).strip()
    if re.fullmatch(r"-?\d+", s):
        try:
            return enum_cls(int(s))
        except ValueError:
            valid = ", ".join(f"{m.name}={m.value}" for m in enum_cls)
            raise ValueError(f"invalid {enum_cls.__name__}: {value!r} (valid: {valid})") from None
    key = re.sub(r"[^a-z0-9]", "", s.lower())
    if aliases:
        key = aliases.get(key, key)
    for m in enum_cls:
        if re.sub(r"[^a-z0-9]", "", m.name.lower()) == key:
            return m
    if aliases:
        for m in enum_cls:
            if re.sub(r"[^a-z0-9]", "", m.name.lower()) in aliases.values() and aliases.get(re.sub(r"[^a-z0-9]", "", s.lower())) == re.sub(r"[^a-z0-9]", "", m.name.lower()):
                return m
    valid = ", ".join(m.name for m in enum_cls)
    raise ValueError(f"invalid {enum_cls.__name__}: {value!r} (valid: {valid})")
