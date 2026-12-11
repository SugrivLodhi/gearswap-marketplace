from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from bson import Decimal128, ObjectId

from src.transform import normalize as n


def test_oid():
    o = ObjectId()
    assert n.oid(o) == str(o)
    assert n.oid(str(o).upper()) == str(o)
    for bad in [None, "", "xyz", "1" * 23, 123]:
        with pytest.raises(ValueError):
            n.oid(bad)


def test_utc_timestamp_converts_and_formats():
    assert n.utc_timestamp(None) is None
    assert n.utc_timestamp(datetime(2026, 3, 1, 10, 30, 5, 123456)) == "2026-03-01 10:30:05.123"  # naive = UTC
    ist = timezone(timedelta(hours=5, minutes=30))
    assert n.utc_timestamp(datetime(2026, 3, 1, 16, 0, 0, tzinfo=ist)) == "2026-03-01 10:30:00.000"
    assert n.utc_timestamp("2026-03-01T10:30:00Z") == "2026-03-01 10:30:00.000"
    for bad in ["not a date", 12345, object()]:
        with pytest.raises(ValueError):
            n.utc_timestamp(bad)


def test_money_rounds_half_up_and_rejects_nonsense():
    assert n.money(None) is None
    assert n.money(10) == "10.00"
    assert n.money(2.675) == "2.68"  # float repr 2.675 -> HALF_UP, not banker's/binary error
    assert n.money(Decimal128("19.999")) == "20.00"
    for bad in [-1, "abc", float("nan"), float("inf"), True, 10**12]:
        with pytest.raises(ValueError):
            n.money(bad)


def test_rate_and_integer_and_text():
    assert n.rate(18) == "18.00"
    with pytest.raises(ValueError):
        n.rate(101)
    assert n.integer(5.0) == 5
    for bad in [True, None, 1.5, "7", float("nan")]:
        with pytest.raises(ValueError):
            n.integer(bad)
    with pytest.raises(ValueError):
        n.integer(0, minimum=1)
    assert n.text("  hi  ", 10) == "hi"
    assert n.text("   ", 10) is None
    assert n.text("abcdef", 3) == "abc"
    assert n.text("upi", 10, upper=True) == "UPI"
    assert n.boolean(None) is False and n.boolean(True) is True
