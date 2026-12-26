"""Count correction based exclusively on the daily snapshot archive."""
from bisect import bisect_right
from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
from math import isfinite

from .visibility import CHICAGO

UNAVAILABLE = "UNAVAILABLE"
MAX_FACTOR = 5.0
MIN_ARCHIVE_DAYS = 56


@dataclass(frozen=True)
class ArchiveCurve:
    ages: tuple
    cdf: tuple
    cutoff: datetime


def mature_end(cutoff, lag_weeks=2):
    day = cutoff.astimezone(CHICAGO).date()
    return day - timedelta(days=day.weekday(), weeks=lag_weeks)


def nowcast_meta(value):
    if value == UNAVAILABLE or value is None:
        return {"nowcast": "unavailable", "status": "NO_NOWCAST",
                "message": "近期计数未做回填校正，可能偏低"}
    return {"nowcast": "ok"}


def count_feature(observed, event_day, cutoff, curve, *, settled=False):
    if cutoff.tzinfo is None:
        raise ValueError("cutoff needs an offset")
    age = (cutoff.astimezone(CHICAGO).date() - event_day).days
    if age < 0 or (observed is not None and observed < 0):
        raise ValueError("invalid count or event day")
    if observed is None:
        return UNAVAILABLE
    if settled:
        return float(observed)
    if not isinstance(curve, ArchiveCurve) or cutoff != curve.cutoff:
        return UNAVAILABLE
    idx = bisect_right(curve.ages, age) - 1
    if idx < 0:
        return UNAVAILABLE
    p = curve.cdf[idx]
    factor = 1 / p if p > 0 else float("inf")
    if not isfinite(factor) or not 1 <= factor <= MAX_FACTOR:
        logging.getLogger(__name__).error("NOWCAST_FACTOR_OUT_OF_RANGE age=%d factor=%s", age, factor)
        raise ValueError("NOWCAST_FACTOR_OUT_OF_RANGE")
    return observed * factor
