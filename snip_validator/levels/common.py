from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Optional


def parse_ccyymmdd(v: str) -> Optional[date]:
    if not re.fullmatch(r"\d{8}", v or ""):
        return None
    try:
        return datetime.strptime(v, "%Y%m%d").date()
    except ValueError:
        return None


def parse_dtp_range(fmt: str, value: str) -> tuple[Optional[date], Optional[date]]:
    """Return (from, to) for a DTP D8 or RD8 value."""
    if fmt == "D8":
        d = parse_ccyymmdd(value)
        return d, d
    if fmt == "RD8" and "-" in value:
        a, b = value.split("-", 1)
        return parse_ccyymmdd(a), parse_ccyymmdd(b)
    return None, None


def dec(v: str) -> Optional[Decimal]:
    try:
        return Decimal(v) if v not in ("", None) else None
    except InvalidOperation:
        return None
