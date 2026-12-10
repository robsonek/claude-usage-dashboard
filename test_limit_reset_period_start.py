"""Regression test: the window after a Limit reset gets its own period start.

A Limit reset clears the running 5h window before its deadline. The next
window gets a new resets_at while the old deadline is still in the future, so
the insert-time heuristic read it as a SHIFT and kept the old window's
period_start_at. The Even pace ramp of every following window then started
hours too early.

A window counts as cleared when a reading in between showed no window (no
reset and nothing used: the dashboard's snapshot right after the claim) or
when usage fell (a reset made elsewhere, read only once the new window was
already in use). A reading whose reset date was unreadable keeps its usage
and does not count.

All readings below are made up.

Runs under pytest or standalone: python3 test_limit_reset_period_start.py
"""
import os
import tempfile
from datetime import datetime, timezone

from database import UsageDatabase


def _session_snapshot(captured: str, used: float, resets) -> dict:
    return {
        "captured_at": captured,
        "account_type": "max",
        "email": "x@example.com",
        "account_id": 1,
        "quotas": [{"type": "session", "model": None,
                    "percent_remaining": 100.0 - used,
                    "resets_at": resets, "time_remaining_seconds": None}],
    }


def _fresh_db():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    os.unlink(path)
    return UsageDatabase(path), path


def _pstarts(db: UsageDatabase):
    cur = db.conn.cursor()
    cur.execute("""
        SELECT s.captured_at AS cap, q.period_start_at AS pstart
        FROM snapshots s JOIN quotas q ON q.snapshot_id = s.id
        ORDER BY s.captured_at ASC
    """)
    return {db._parse_dt(r["cap"]): db._parse_dt(r["pstart"]) for r in cur.fetchall()}


def _utc(h, m=0, day=15):
    return datetime(2030, 1, day, h, m, tzinfo=timezone.utc)


def _at(rows, t):
    return rows[datetime.fromisoformat(t)]


# A window from 08:10, used up, a Limit reset from the dashboard at 09:50:14
# (snapshot with no window), a new window to 14:50, a second reset at 11:24:42,
# a window to 16:20. Window starts are rounded down, so a new window can start
# a few minutes before the reading that first shows it.
DASHBOARD_RESETS = [
    ("2030-01-15T08:10:01+00:00", 0.0, "2030-01-15T13:10:00+00:00"),
    ("2030-01-15T09:50:01+00:00", 100.0, "2030-01-15T13:10:00+00:00"),
    ("2030-01-15T09:50:14+00:00", 0.0, None),
    ("2030-01-15T09:52:01+00:00", 2.0, "2030-01-15T14:50:00+00:00"),
    ("2030-01-15T09:54:01+00:00", 4.0, "2030-01-15T14:50:00+00:00"),
    ("2030-01-15T11:24:01+00:00", 98.0, "2030-01-15T14:50:00+00:00"),
    ("2030-01-15T11:24:42+00:00", 0.0, None),
    ("2030-01-15T11:26:01+00:00", 0.0, "2030-01-15T16:20:00+00:00"),
    ("2030-01-15T11:28:02+00:00", 7.0, "2030-01-15T16:20:00+00:00"),
]


def _assert_dashboard_resets(rows):
    assert _at(rows, "2030-01-15T09:50:01+00:00") == _utc(8, 10)
    assert _at(rows, "2030-01-15T09:52:01+00:00") == _utc(9, 50), \
        "window after the first Limit reset kept the old period start"
    assert _at(rows, "2030-01-15T09:54:01+00:00") == _utc(9, 50)
    assert _at(rows, "2030-01-15T11:24:01+00:00") == _utc(9, 50)
    assert _at(rows, "2030-01-15T11:26:01+00:00") == _utc(11, 20), \
        "window after the second Limit reset kept the old period start"
    assert _at(rows, "2030-01-15T11:28:02+00:00") == _utc(11, 20)


def test_window_after_dashboard_limit_reset_starts_new_period():
    db, path = _fresh_db()
    try:
        for snap in DASHBOARD_RESETS:
            db.insert_snapshot(_session_snapshot(*snap))
        _assert_dashboard_resets(_pstarts(db))
    finally:
        db.close()
        os.unlink(path)


def test_usage_drop_with_new_reset_starts_new_period():
    # Reset made elsewhere: no reading without a window in between, the first
    # reading already shows the new window in use, with less usage than before.
    db, path = _fresh_db()
    try:
        for snap in [
            ("2030-01-15T08:10:01+00:00", 0.0, "2030-01-15T13:10:00+00:00"),
            ("2030-01-15T09:50:01+00:00", 100.0, "2030-01-15T13:10:00+00:00"),
            ("2030-01-15T09:52:01+00:00", 3.0, "2030-01-15T14:50:00+00:00"),
            ("2030-01-15T09:54:01+00:00", 5.0, "2030-01-15T14:50:00+00:00"),
        ]:
            db.insert_snapshot(_session_snapshot(*snap))
        rows = _pstarts(db)
        assert _at(rows, "2030-01-15T09:52:01+00:00") == _utc(9, 50)
        assert _at(rows, "2030-01-15T09:54:01+00:00") == _utc(9, 50)
    finally:
        db.close()
        os.unlink(path)


def test_shift_without_clearing_keeps_period_start():
    # The deadline moves while usage keeps growing and every reading has a
    # reset: still a SHIFT, the period start stays.
    db, path = _fresh_db()
    try:
        for snap in [
            ("2030-01-15T08:10:01+00:00", 0.0, "2030-01-15T13:10:00+00:00"),
            ("2030-01-15T08:50:01+00:00", 40.0, "2030-01-15T13:10:00+00:00"),
            ("2030-01-15T08:52:01+00:00", 41.0, "2030-01-15T14:10:00+00:00"),
        ]:
            db.insert_snapshot(_session_snapshot(*snap))
        rows = _pstarts(db)
        assert _at(rows, "2030-01-15T08:52:01+00:00") == _utc(8, 10)
    finally:
        db.close()
        os.unlink(path)


def test_unreadable_reset_then_shift_keeps_period_start():
    # A reading whose reset date could not be parsed is stored without a reset
    # but with its usage. It is not a cleared window: a moved deadline after
    # it, with usage still growing, is a SHIFT.
    db, path = _fresh_db()
    try:
        for snap in [
            ("2030-01-15T08:10:01+00:00", 0.0, "2030-01-15T13:10:00+00:00"),
            ("2030-01-15T08:50:01+00:00", 40.0, "2030-01-15T13:10:00+00:00"),
            ("2030-01-15T08:52:01+00:00", 41.0, "not-a-date"),
            ("2030-01-15T08:54:01+00:00", 42.0, "2030-01-15T14:10:00+00:00"),
        ]:
            db.insert_snapshot(_session_snapshot(*snap))
        rows = _pstarts(db)
        assert _at(rows, "2030-01-15T08:52:01+00:00") is None
        assert _at(rows, "2030-01-15T08:54:01+00:00") == _utc(8, 10), \
            "an unreadable reset date restarted the running window"
        db.conn.execute("UPDATE quotas SET period_start_at = NULL")
        db.conn.commit()
        db.backfill_period_start_at()
        assert _at(_pstarts(db), "2030-01-15T08:54:01+00:00") == _utc(8, 10)
    finally:
        db.close()
        os.unlink(path)


def test_cleared_weekly_with_earlier_deadline_keeps_period_start():
    # Weekly usage cleared and its deadline moved a few days earlier.
    # resets_at - 7d would start the new window before the one it replaced;
    # the period start stays where it was.
    db, path = _fresh_db()
    try:
        for captured, used, resets in [
            ("2030-01-12T06:00:01+00:00", 0.0, "2030-01-19T06:00:00+00:00"),
            ("2030-01-15T09:30:01+00:00", 53.0, "2030-01-19T06:00:00+00:00"),
            ("2030-01-15T09:46:01+00:00", 0.0, "2030-01-16T09:59:59+00:00"),
        ]:
            snap = _session_snapshot(captured, used, resets)
            snap["quotas"][0]["type"] = "weekly"
            db.insert_snapshot(snap)
        rows = _pstarts(db)
        assert _at(rows, "2030-01-15T09:46:01+00:00") == _utc(6, 0, day=12)
        assert db.backfill_period_start_at()["period_start_updates"] == 0
    finally:
        db.close()
        os.unlink(path)


def test_backfill_repairs_period_start_frozen_by_limit_reset():
    # Rows stored before the fix carry the frozen start; the one-shot backfill
    # must apply the same rule as insert time and repair them.
    db, path = _fresh_db()
    try:
        for snap in DASHBOARD_RESETS:
            db.insert_snapshot(_session_snapshot(*snap))
        db.conn.execute(
            "UPDATE quotas SET period_start_at = ? WHERE resets_at IS NOT NULL",
            (_utc(8, 10),))
        db.conn.commit()
        result = db.backfill_period_start_at()
        assert result["period_start_updates"] == 5
        _assert_dashboard_resets(_pstarts(db))
        assert db.backfill_period_start_at()["period_start_updates"] == 0
    finally:
        db.close()
        os.unlink(path)


if __name__ == '__main__':
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except Exception as e:
                failures += 1
                print(f"FAIL {name}: {type(e).__name__}: {e}")
    raise SystemExit(failures)
