"""Parameterized relation shared by aggregate queries and cutoff regression tests."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

CHICAGO = ZoneInfo("America/Chicago")
LAST_BULK_REWRITE = date(2026, 10, 1)


class NoSourceCoverage(str):
    """Prevent a missing coverage status from being used as a boolean row filter."""
    def __bool__(self):
        raise ValueError("NO_SOURCE_COVERAGE")


NO_SOURCE_COVERAGE = NoSourceCoverage("NO_SOURCE_COVERAGE")
ASOF = """
SELECT * FROM (
    SELECT i.*, row_number() OVER (
        PARTITION BY i.ds,i.source_id
        ORDER BY i.ingested_at DESC,b.published_at DESC,i.batch DESC
    ) AS version_rank
    FROM incidents i JOIN batches b ON i.ds=b.ds AND i.batch=b.batch
    WHERE i.ds=:ds AND i.ingested_at<:cutoff AND b.status='PUBLISHED'
      AND b.published_at<:cutoff
) versions WHERE version_rank=1 AND NOT withdrawn
"""

# Latest-only source exports support a proxy for source-system visibility.
# Neither the public release time nor overwritten historical values are encoded.
def proxy_available(updated_on, event_time, cutoff):
    if cutoff.tzinfo is None:
        raise ValueError("cutoff needs an offset")
    if cutoff.astimezone(CHICAGO).date() < LAST_BULK_REWRITE:
        return NO_SOURCE_COVERAGE
    if updated_on is None or event_time is None:
        return False
    def latest_possible(dt):
        if dt.tzinfo is not None:
            return dt.timestamp()
        # On the repeated DST hour choose the later occurrence.
        return max(dt.replace(tzinfo=CHICAGO, fold=fold).timestamp() for fold in (0, 1))
    return max(latest_possible(updated_on), latest_possible(event_time)) < cutoff.timestamp()


def shift_start(when):
    if when.tzinfo is None:
        raise ValueError("cutoff needs an offset")
    local = when.astimezone(CHICAGO)
    return local.replace(hour=8 * (local.hour // 8), minute=0, second=0, microsecond=0)
