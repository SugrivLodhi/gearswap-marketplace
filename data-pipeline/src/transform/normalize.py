"""Small, strict value normalizers. Each raises ValueError on bad input; callers turn that into a reject."""
from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Optional

_OID = re.compile(r"^[0-9a-fA-F]{24}$")
MAX_MONEY = Decimal("1000000000000")  # 1e12: anything larger is a data error, not an order


def oid(value: Any) -> str:
    text = str(value) if value is not None else ""
    if not _OID.match(text):
        raise ValueError(f"not an ObjectId: {text[:30]!r}")
    return text.lower()


def utc_timestamp(value: Any) -> Optional[str]:
    """Format as 'YYYY-MM-DD HH:MM:SS.mmm' in UTC. Naive datetimes are treated as UTC (MongoDB's convention)."""
    if value is None:
        return None
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            raise ValueError(f"not a timestamp: {value[:30]!r}") from None
    if not isinstance(value, datetime):
        raise ValueError(f"not a timestamp: {type(value).__name__}")
    value = value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
    return value.strftime("%Y-%m-%d %H:%M:%S.") + f"{value.microsecond // 1000:03d}"


def money(value: Any) -> Optional[str]:
    """Non-negative amount rounded to 2 decimals, as a string (no float error reaches the warehouse)."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError("boolean is not an amount")
    if hasattr(value, "to_decimal"):  # bson Decimal128
        value = value.to_decimal()
    try:
        d = Decimal(str(value))
    except InvalidOperation:
        raise ValueError(f"not a number: {str(value)[:30]!r}") from None
    if not d.is_finite():
        raise ValueError("amount is not finite")
    if d < 0 or d >= MAX_MONEY:
        raise ValueError(f"amount out of range: {d}")
    return str(d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def rate(value: Any) -> Optional[str]:
    """A percentage between 0 and 100."""
    if value is None:
        return None
    text = money(value)
    if Decimal(text) > 100:
        raise ValueError(f"rate out of range: {text}")
    return text


def integer(value: Any, minimum: int = 0) -> int:
    if isinstance(value, bool) or value is None:
        raise ValueError("not an integer")
    if isinstance(value, float):
        if not math.isfinite(value) or value != int(value):
            raise ValueError(f"not a whole number: {value}")
        value = int(value)
    if not isinstance(value, int):
        raise ValueError(f"not an integer: {type(value).__name__}")
    if value < minimum:
        raise ValueError(f"{value} is below {minimum}")
    return value


def text(value: Any, max_len: int, *, upper: bool = False) -> Optional[str]:
    """Trim; empty becomes None (NULL); over-long is truncated."""
    if value is None:
        return None
    out = str(value).strip()
    if not out:
        return None
    out = out[:max_len]
    return out.upper() if upper else out


def boolean(value: Any, default: bool = False) -> bool:
    return default if value is None else bool(value)
