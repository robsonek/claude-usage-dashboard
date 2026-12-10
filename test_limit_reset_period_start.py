"""Regression test for the 2026-12-10 session-chart bug after Limit resets.

A Limit reset clears the running 5h window before its deadline. The next
window got a new resets_at while the old deadline was still in the future,
so the insert-time heuristic read it as a SHIFT and kept the old window's
period_start_at. The Even pace ramp of every following window then started
hours too early (account 10: 19:20 UTC kept for windows ending 02:00 and 03:30).

A window counts as cleared when a reading in between had no reset (the
dashboard's snapshot right after the claim) or when usage fell (a reset made
elsewhere, read only once the new window was already in use).

Runs under pytest or standalone: python3 test_limit_reset_period_start.py
"""
import os
import tempfile
from datetime import datetime, timezone

from database import UsageDatabase


def _session_snapshot(captured: str, used: float, resets) -> dict:
    return {
        "captured_at": captured,
        "account_type": "team",
        "email": "x@example.com",
        "account_id": 10,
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
        WHERE q.quota_type = 'session' ORDER BY s.captured_at ASC
    """)
    return {db._parse_dt(r["cap"]): db._parse_dt(r["pstart"]) for r in cur.fetchall()}


def _utc(h, m=0):
    return datetime(2026, 12, 10, h, m, tzinfo=timezone.utc)


def _at(rows, t):
    return rows[datetime.fromisoformat(t)]


# Real-shaped sequence from account 10 on 2026-12-10 (UTC): a window from 19:20,
# used up, a Limit reset from the dashboard at 21:00:14 (snapshot with no
# reset), a new window to 02:00, a second reset at 22:34:42, a window to 03:30.
DASHBOARD_RESETS = [
    ("2026-12-10T19:20:01+00:00", 0.0, "2026-12-11T00:20:00+00:00"),
    ("2026-12-10T21:00:01+00:00", 100.0, "2026-12-11T00:20:00+00:00"),
    ("2026-12-10T21:00:14+00:00", 0.0, None),
    ("2026-12-10T21:02:01+00:00", 2.0, "2026-12-11T02:00:00+00:00"),
    ("2026-12-10T21:04:01+00:00", 4.0, "2026-12-11T02:00:00+00:00"),
    ("2026-12-10T22:34:01+00:00", 98.0, "2026-12-11T02:00:00+00:00"),
    ("2026-12-10T22:34:42+00:00", 0.0, None),
    ("2026-12-10T22:36:01+00:00", 0.0, "2026-12-11T03:30:00+00:00"),
    ("2026-12-10T22:38:02+00:00", 7.0, "2026-12-11T03:30:00+00:00"),
]


def _assert_dashboard_resets(rows):
    assert _at(rows, "2026-12-10T21:00:01+00:00") == _utc(19, 20)
    assert _at(rows, "2026-12-10T21:02:01+00:00") == _utc(21, 0), \
        "window after the first Limit reset kept the old period start"
    assert _at(rows, "2026-12-10T21:04:01+00:00") == _utc(21, 0)
    assert _at(rows, "2026-12-10T22:34:01+00:00") == _utc(21, 0)
    assert _at(rows, "2026-12-10T22:36:01+00:00") == _utc(22, 30), \
        "window after the second Limit reset kept the old period start"
    assert _at(rows, "2026-12-10T22:38:02+00:00") == _utc(22, 30)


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
    # Reset made elsewhere: no reading without a reset in between, the first
    # reading already shows the new window in use, with less usage than before.
    db, path = _fresh_db()
    try:
        for snap in [
            ("2026-12-10T19:20:01+00:00", 0.0, "2026-12-11T00:20:00+00:00"),
            ("2026-12-10T21:00:01+00:00", 100.0, "2026-12-11T00:20:00+00:00"),
            ("2026-12-10T21:02:01+00:00", 3.0, "2026-12-11T02:00:00+00:00"),
            ("2026-12-10T21:04:01+00:00", 5.0, "2026-12-11T02:00:00+00:00"),
        ]:
            db.insert_snapshot(_session_snapshot(*snap))
        rows = _pstarts(db)
        assert _at(rows, "2026-12-10T21:02:01+00:00") == _utc(21, 0)
        assert _at(rows, "2026-12-10T21:04:01+00:00") == _utc(21, 0)
    finally:
        db.close()
        os.unlink(path)


def test_shift_without_clearing_keeps_period_start():
    # The deadline moves while usage keeps growing and every reading has a
    # reset: still a SHIFT, the period start stays.
    db, path = _fresh_db()
    try:
        for snap in [
            ("2026-12-10T19:20:01+00:00", 0.0, "2026-12-11T00:20:00+00:00"),
            ("2026-12-10T20:00:01+00:00", 40.0, "2026-12-11T00:20:00+00:00"),
            ("2026-12-10T20:02:01+00:00", 41.0, "2026-12-11T01:20:00+00:00"),
        ]:
            db.insert_snapshot(_session_snapshot(*snap))
        rows = _pstarts(db)
        assert _at(rows, "2026-12-10T20:02:01+00:00") == _utc(19, 20)
    finally:
        db.close()
        os.unlink(path)


def test_cleared_weekly_with_earlier_deadline_keeps_period_start():
    # Account 11 on 2026-12-09: weekly usage cleared and its deadline moved a
    # few days earlier. resets_at - 7d would start the new window before the
    # one it replaced; the period start stays where it was.
    db, path = _fresh_db()
    try:
        for captured, used, resets in [
            ("2026-12-06T13:00:01+00:00", 0.0, "2026-12-13T13:00:00+00:00"),
            ("2026-12-09T16:30:01+00:00", 53.0, "2026-12-13T13:00:00+00:00"),
            ("2026-12-09T16:46:01+00:00", 0.0, "2026-12-10T16:59:59+00:00"),
        ]:
            snap = _session_snapshot(captured, used, resets)
            snap["quotas"][0]["type"] = "weekly"
            db.insert_snapshot(snap)
        cur = db.conn.cursor()
        cur.execute("SELECT q.period_start_at FROM quotas q JOIN snapshots s ON s.id = q.snapshot_id"
                    " ORDER BY s.captured_at DESC LIMIT 1")
        assert db._parse_dt(cur.fetchone()[0]) == datetime(2026, 12, 6, 13, 0, tzinfo=timezone.utc)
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
            (_utc(19, 20),))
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
