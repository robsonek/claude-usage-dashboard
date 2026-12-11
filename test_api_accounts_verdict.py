"""/api/accounts gives every account a verdict from its binding limit.

The account switcher answers "which account should I use right now?": the
binding limit is the one with the least remaining; any limit at 0% blocks the
account, <=20% left is tight, otherwise it is ready. Exactly one ready active
account (the most headroom, first on ties) is marked best_now.
"""
import os
from datetime import datetime, timedelta, timezone

os.environ.setdefault('ALLOW_DEFAULT_CREDENTIALS', '1')

import pytest
from cryptography.fernet import Fernet

import app as app_module
import config
import crypto_util
from database import UsageDatabase


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'TOKEN_ENCRYPTION_KEY', Fernet.generate_key().decode())
    crypto_util._reset_cache()
    db = UsageDatabase(str(tmp_path / 'verdict.db'))
    monkeypatch.setattr(app_module, '_db', db)
    c = app_module.app.test_client()
    with c.session_transaction() as sess:
        sess['logged_in'] = True
    yield c, db
    db.close()


def _z(dt):
    return dt.strftime('%Y-%m-%dT%H:%M:%SZ')


# One anchor for every snapshot, so equal *_reset_h give identical reset times.
_NOW = datetime.now(timezone.utc).replace(second=0, microsecond=0)


def _account(db, label, active=True):
    acc = db.add_or_update_account(label=label, email=f'{label}@x.com', account_type='team',
                                   access_token='AT', refresh_token='RT', expires_at=1)
    if not active:
        db.set_account_active(acc, False)
    return acc


def _snap(db, acc, weekly, session, model=None, weekly_reset_h=60, session_reset_h=3,
          model_reset_h=60):
    now = _NOW
    quotas = [
        {'type': 'weekly', 'percent_remaining': weekly,
         'resets_at': _z(now + timedelta(hours=weekly_reset_h)), 'time_remaining_seconds': 1},
        {'type': 'session', 'percent_remaining': session,
         'resets_at': _z(now + timedelta(hours=session_reset_h)), 'time_remaining_seconds': 1},
    ]
    if model is not None:
        quotas.append({'type': 'model_specific', 'model': 'fable', 'percent_remaining': model,
                       'resets_at': _z(now + timedelta(hours=model_reset_h)),
                       'time_remaining_seconds': 1})
    db.insert_snapshot({'account_id': acc, 'account_type': 'team', 'email': 'x@x.com',
                        'captured_at': _z(now - timedelta(minutes=1)), 'quotas': quotas})


def _by_label(c):
    r = c.get('/api/accounts')
    assert r.status_code == 200
    return {a['label']: a for a in r.get_json()}


def test_ready_account_names_binding_limit(client):
    c, db = client
    _snap(db, _account(db, 'A'), weekly=40, session=70)
    a = _by_label(c)['A']
    assert a['verdict'] == 'ready'
    assert a['binding_limit'] == 'weekly'
    assert a['binding_remaining'] == 40


def test_tight_when_binding_limit_at_most_20_left(client):
    c, db = client
    _snap(db, _account(db, 'A'), weekly=80, session=15)
    a = _by_label(c)['A']
    assert a['verdict'] == 'tight'
    assert a['binding_limit'] == 'session'


def test_blocked_by_weekly_even_with_session_room(client):
    c, db = client
    _snap(db, _account(db, 'A'), weekly=0, session=100, weekly_reset_h=30)
    a = _by_label(c)['A']
    assert a['verdict'] == 'blocked'
    assert a['binding_limit'] == 'weekly'
    assert a['binding_resets_at'] == a['weekly_resets_at']


def test_blocked_names_the_limit_that_resets_last(client):
    c, db = client
    _snap(db, _account(db, 'A'), weekly=50, session=0, model=0,
          session_reset_h=2, model_reset_h=40)
    a = _by_label(c)['A']
    assert a['verdict'] == 'blocked'
    assert a['binding_limit'] == 'model'


def test_no_reading_without_snapshots(client):
    c, db = client
    _account(db, 'A')
    a = _by_label(c)['A']
    assert a['verdict'] == 'no_reading'
    assert a['binding_limit'] is None
    assert a['best_now'] is False


def test_expired_reading_does_not_block(client):
    c, db = client
    # Weekly hit 0% but its reset time has passed: the limit has reset since.
    _snap(db, _account(db, 'A'), weekly=0, session=60, weekly_reset_h=-2)
    a = _by_label(c)['A']
    assert a['verdict'] == 'ready'
    assert a['binding_limit'] == 'session'


def test_best_now_marks_single_ready_account_with_most_headroom(client):
    c, db = client
    _snap(db, _account(db, 'A'), weekly=40, session=90)
    _snap(db, _account(db, 'B'), weekly=60, session=95)
    _snap(db, _account(db, 'C'), weekly=0, session=100)        # blocked
    _snap(db, _account(db, 'D', active=False), weekly=99, session=99)  # disabled
    acc = _by_label(c)
    assert [k for k, v in acc.items() if v['best_now']] == ['B']


def test_best_now_tie_goes_to_first(client):
    c, db = client
    _snap(db, _account(db, 'A'), weekly=60, session=90)
    _snap(db, _account(db, 'B'), weekly=60, session=95)
    acc = _by_label(c)
    assert acc['A']['best_now'] is True
    assert acc['B']['best_now'] is False


def test_forecast_severity_fields_present(client):
    c, db = client
    _snap(db, _account(db, 'A'), weekly=40, session=70)
    a = _by_label(c)['A']
    for key in ('weekly_forecast', 'session_forecast', 'model_forecast'):
        assert key in a
        assert a[key] in (None, 'ok', 'warning', 'critical')


# ---- a ready account whose limit runs out before reset gets an early warning ----

def test_forecast_warning_picks_the_worst_limit():
    fw = app_module._forecast_warning
    ok = {'runs_out_before_reset': False}
    assert fw({'weekly': ok, 'session': ok, 'model': {}}) == (None, None)
    warn = {'runs_out_before_reset': True, 'forecast_severity': 'warning', 'hours_early': 0.4}
    crit = {'runs_out_before_reset': True, 'forecast_severity': 'critical', 'hours_early': 18.4}
    assert fw({'weekly': ok, 'session': warn, 'model': None}) == ('session', 0.4)
    # critical beats warning even with fewer hours; among equals the larger lead wins
    assert fw({'weekly': crit, 'session': warn, 'model': ok}) == ('weekly', 18.4)
    crit2 = dict(crit, hours_early=30.0)
    assert fw({'weekly': crit, 'session': crit2, 'model': ok}) == ('session', 30.0)


def test_ready_account_carries_early_warning_and_loses_best_now(client, monkeypatch):
    c, db = client
    a = _account(db, 'alpha')
    b = _account(db, 'beta')
    _snap(db, a, weekly=90, session=90)      # more headroom, but session runs out early
    _snap(db, b, weekly=60, session=60)      # less headroom, lasts to reset
    calls = []

    def fake(history, limit_type='weekly'):
        # /api/accounts walks accounts in id order, three forecasts each:
        # calls 1-3 belong to alpha, 4-6 to beta.
        calls.append(limit_type)
        if limit_type == 'session' and len(calls) <= 3:
            return {'runs_out_before_reset': True, 'forecast_severity': 'critical',
                    'hours_early': 1.8, 'will_exceed': True}
        return {'runs_out_before_reset': False, 'forecast_severity': 'ok', 'will_exceed': False}

    monkeypatch.setattr(app_module, 'calculate_prediction', fake)
    data = {d['label']: d for d in c.get('/api/accounts').get_json()}
    assert data['alpha']['verdict'] == 'ready'
    assert data['alpha']['early_limit'] == 'session'
    assert data['alpha']['early_hours'] == 1.8
    assert data['beta']['early_limit'] is None and data['beta']['early_hours'] is None
    # best now prefers a ready account that lasts to reset
    assert data['beta']['best_now'] is True and data['alpha']['best_now'] is False


# ---- best now uses the quota that expires first ----

def test_best_now_prefers_the_week_that_resets_soonest(client):
    c, db = client
    _snap(db, _account(db, 'A'), weekly=98, session=99, weekly_reset_h=150)
    _snap(db, _account(db, 'B'), weekly=92, session=100, weekly_reset_h=70)
    _snap(db, _account(db, 'C'), weekly=97, session=91, weekly_reset_h=95)
    acc = _by_label(c)
    assert [k for k, v in acc.items() if v['best_now']] == ['B']
    assert acc['B']['best_resets_soonest'] is True
    assert acc['A']['best_resets_soonest'] is False


def test_best_now_same_reset_goes_to_most_headroom(client):
    c, db = client
    _snap(db, _account(db, 'A'), weekly=60, session=90, weekly_reset_h=70)
    _snap(db, _account(db, 'B'), weekly=80, session=95, weekly_reset_h=70)
    acc = _by_label(c)
    assert acc['B']['best_now'] is True and acc['A']['best_now'] is False
    assert acc['B']['best_resets_soonest'] is True


def test_best_now_passed_weekly_reset_counts_as_unknown(client):
    c, db = client
    # A's weekly reading is from before its reset: when the new week ends is unknown.
    _snap(db, _account(db, 'A'), weekly=0, session=95, weekly_reset_h=-2)
    _snap(db, _account(db, 'B'), weekly=50, session=95, weekly_reset_h=100)
    acc = _by_label(c)
    assert acc['B']['best_now'] is True and acc['A']['best_now'] is False


def test_best_now_skips_sooner_week_that_runs_out_early(client, monkeypatch):
    c, db = client
    _snap(db, _account(db, 'alpha'), weekly=90, session=90, weekly_reset_h=30)
    _snap(db, _account(db, 'beta'), weekly=60, session=60, weekly_reset_h=70)
    calls = []

    def fake(history, limit_type='weekly'):
        # Calls 1-3 belong to alpha (id order): its weekly runs out before reset.
        calls.append(limit_type)
        if limit_type == 'weekly' and len(calls) <= 3:
            return {'runs_out_before_reset': True, 'forecast_severity': 'critical',
                    'hours_early': 5.0, 'will_exceed': True}
        return {'runs_out_before_reset': False, 'forecast_severity': 'ok', 'will_exceed': False}

    monkeypatch.setattr(app_module, 'calculate_prediction', fake)
    acc = _by_label(c)
    assert acc['beta']['best_now'] is True and acc['alpha']['best_now'] is False
    # alpha's week resets sooner, so beta must not be described as resetting soonest
    assert acc['beta']['best_resets_soonest'] is False
