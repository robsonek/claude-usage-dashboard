"""calculate_prediction answers "will it last until reset?" without capping.

The dashboard builds one sentence per limit from these fields ("Runs out ~13h
before reset", "Lasts to reset · ~15% to spare", "Limit reached"), so the
projection must stay uncapped, a limit already at 100% must report
hours_to_100 == 0 (not a falsy None that renders as "infinity"), and the
severity is graded by how early the limit runs out relative to its period.
"""
import os
from datetime import datetime, timedelta, timezone

os.environ.setdefault('ALLOW_DEFAULT_CREDENTIALS', '1')

import app  # noqa: E402


def _iso(dt):
    return dt.strftime('%Y-%m-%dT%H:%M:%S+00:00')


def _linear(now, kind, used_now, rate_per_hour, reset_in_hours, span_hours=6):
    """Points every 10 min over `span_hours`, climbing `rate_per_hour` to `used_now`."""
    reset_at = _iso(now + timedelta(hours=reset_in_hours))
    out = []
    steps = max(1, int(span_hours * 6))
    for i in range(steps + 1):
        hours_ago = span_hours * (1 - i / steps)
        used = max(0.0, used_now - rate_per_hour * hours_ago)
        out.append({'timestamp': _iso(now - timedelta(hours=hours_ago)),
                    'limits': {kind: {'percent_remaining': 100 - used,
                                      'resets_at': reset_at}}})
    return out


def test_projection_is_not_capped_at_100():
    now = datetime.now(timezone.utc)
    pred = app.calculate_prediction(_linear(now, 'weekly', 50, 1.0, 100), 'weekly')
    assert pred['predicted_at_reset'] > 140, pred['predicted_at_reset']


def test_runs_out_early_is_critical():
    now = datetime.now(timezone.utc)
    pred = app.calculate_prediction(_linear(now, 'weekly', 50, 1.0, 100), 'weekly')
    assert pred['runs_out_before_reset'] is True
    assert pred['will_exceed'] is True
    assert pred['limit_reached'] is False
    assert abs(pred['hours_to_100'] - 50) < 0.5, pred['hours_to_100']
    assert abs(pred['hours_early'] - 50) < 0.5, pred['hours_early']
    assert pred['runs_out_at'] is not None
    runs_out = datetime.fromisoformat(pred['runs_out_at'])
    assert abs((runs_out - (now + timedelta(hours=50))).total_seconds()) < 1800
    # 50h early > 10% of the 168h period -> critical.
    assert pred['forecast_severity'] == 'critical'


def test_runs_out_late_is_warning():
    now = datetime.now(timezone.utc)
    # 90% used, +1%/h, resets in 12h -> 100% in 10h, only 2h early (<16.8h).
    pred = app.calculate_prediction(_linear(now, 'weekly', 90, 1.0, 12), 'weekly')
    assert pred['runs_out_before_reset'] is True
    assert abs(pred['hours_early'] - 2) < 0.3, pred['hours_early']
    assert pred['forecast_severity'] == 'warning'


def test_limit_reached_reports_zero_hours_to_100():
    now = datetime.now(timezone.utc)
    pred = app.calculate_prediction(_linear(now, 'weekly', 100, 0.0, 30), 'weekly')
    assert pred['limit_reached'] is True
    assert pred['hours_to_100'] == 0.0           # not None (falsy 0 used to vanish)
    assert pred['runs_out_before_reset'] is False
    assert pred['forecast_severity'] == 'critical'
    assert pred['predicted_at_reset'] == 100.0


def test_lasts_to_reset_is_ok():
    now = datetime.now(timezone.utc)
    pred = app.calculate_prediction(_linear(now, 'weekly', 10, 0.1, 50), 'weekly')
    assert pred['runs_out_before_reset'] is False
    assert pred['will_exceed'] is False
    assert pred['limit_reached'] is False
    assert pred['hours_early'] is None
    assert pred['runs_out_at'] is None
    assert pred['forecast_severity'] == 'ok'
    assert 14 < pred['predicted_at_reset'] < 16, pred['predicted_at_reset']


def test_session_severity_uses_5h_period():
    now = datetime.now(timezone.utc)
    # 60% used, +24%/h, resets in 2.5h -> 100% in ~1.67h, ~0.83h early (>0.5h).
    early = app.calculate_prediction(_linear(now, 'session', 60, 24.0, 2.5, span_hours=2.5), 'session')
    assert early['forecast_severity'] == 'critical'
    # 80% used, +24%/h, resets in 1.0h -> 100% in ~0.83h, ~0.17h early (<=0.5h).
    late = app.calculate_prediction(_linear(now, 'session', 80, 24.0, 1.0, span_hours=2.5), 'session')
    assert late['runs_out_before_reset'] is True
    assert late['forecast_severity'] == 'warning'


def test_low_confidence_has_no_verdict():
    now = datetime.now(timezone.utc)
    history = _linear(now, 'weekly', 40, 1.0, 100, span_hours=1 / 30)  # ~2 min of data
    pred = app.calculate_prediction(history, 'weekly')
    assert pred['low_confidence'] is True
    assert pred['forecast_severity'] is None
    assert pred['runs_out_before_reset'] is False
    assert pred['will_exceed'] is False
    assert pred['limit_reached'] is False
