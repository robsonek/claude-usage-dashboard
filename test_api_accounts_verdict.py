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


def _account(db, label, active=True):
    acc = db.add_or_update_account(label=label, email=f'{label}@x.com', account_type='team',
                                   access_token='AT', refresh_token='RT', expires_at=1)
    if not active:
        db.set_account_active(acc, False)
    return acc


def _snap(db, acc, weekly, session, model=None, weekly_reset_h=60, session_reset_h=3,
          model_reset_h=60):
    now = datetime.now(timezone.utc)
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
