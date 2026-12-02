"""Route + template tests for the per-account 'Auto 5h' toggle and status line."""
import os
import re

os.environ.setdefault('ALLOW_DEFAULT_CREDENTIALS', '1')

from datetime import datetime, timedelta, timezone

import pytest
from cryptography.fernet import Fernet
from flask import render_template

import app as app_module
import config
import crypto_util
from database import UsageDatabase

FAR = 9_999_999_999_999
BASE = os.path.dirname(os.path.abspath(__file__))


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'TOKEN_ENCRYPTION_KEY', Fernet.generate_key().decode())
    crypto_util._reset_cache()
    db = UsageDatabase(str(tmp_path / 'route.db'))
    monkeypatch.setattr(app_module, '_db', db)
    app_module.app.config.update(TESTING=True)
    c = app_module.app.test_client()
    with c.session_transaction() as sess:
        sess['logged_in'] = True
    yield c
    db.close()


def _add(db):
    return db.add_or_update_account(label='a', email='a@x.com', account_type='max',
                                    access_token='AT', refresh_token='RT', expires_at=FAR)


def test_auto_prime_enable_and_disable(client):
    db = app_module._db
    a = _add(db)
    r = client.post(f'/accounts/{a}/auto_prime', data={'enabled': '1'})
    assert r.status_code == 200
    assert r.get_json() == {'ok': True, 'enabled': True}
    assert db.get_auto_prime_state(a)['enabled'] is True
    r = client.post(f'/accounts/{a}/auto_prime', data={'enabled': '0'})
    assert r.status_code == 200
    assert r.get_json()['enabled'] is False
    assert db.get_auto_prime_state(a)['enabled'] is False


def test_auto_prime_unknown_account_404(client):
    r = client.post('/accounts/999/auto_prime', data={'enabled': '1'})
    assert r.status_code == 404
    assert r.get_json() == {'error': 'No such account.'}


def test_auto_prime_enable_clears_error(client):
    db = app_module._db
    a = _add(db)
    db.disable_auto_prime(a, 'Disabled: HTTP 403')
    assert db.get_auto_prime_state(a)['last_error']
    client.post(f'/accounts/{a}/auto_prime', data={'enabled': '1'})
    assert db.get_auto_prime_state(a)['last_error'] is None


def test_accounts_page_renders_toggle_and_status(client):
    db = app_module._db
    a = _add(db)
    db.set_auto_prime_enabled(a, True)
    db.record_auto_prime_sent(a, datetime.now(timezone.utc))
    html = client.get('/accounts').get_data(as_text=True)
    assert 'Auto 5h: on' in html
    assert 'auto-on' in html
    assert 'data-ok-at=' in html


def test_accounts_page_shows_disable_reason(client):
    db = app_module._db
    a = _add(db)
    db.disable_auto_prime(a, 'Disabled: HTTP 403')
    html = client.get('/accounts').get_data(as_text=True)
    assert 'auto: Disabled: HTTP 403' in html
    assert 'Auto 5h: off' in html


def test_template_renders_account_without_auto_key():
    with app_module.app.test_request_context('/accounts'):
        html = render_template('accounts.html', version='x', accounts=[{
            'id': 1, 'label': 'a', 'email': 'a@x.com', 'account_type': 'max',
            'is_active': 1, 'needs_reauth': False, 'last_error': None}])
    assert 'Auto 5h: off' in html


def test_toggle_handler_uses_data_attributes():
    with open(os.path.join(BASE, 'templates/accounts.html'), encoding='utf-8') as f:
        src = f.read()
    assert "querySelectorAll('.auto-toggle')" in src
    assert 'toggleAuto({{' not in src


# ---- F1: shared hold on the panel ----

def _status_line(html):
    """Plain text of the first Auto 5h status line in the page (tags stripped)."""
    m = re.search(r'<span class="acc-auto"[^>]*>(.*?)</span>', html, re.S)
    assert m, 'no Auto 5h status line rendered'
    return ' '.join(re.sub(r'<[^>]+>', '', m.group(1)).split())


def test_panel_shows_global_hold_line(client):
    db = app_module._db
    a = _add(db)
    db.set_auto_prime_enabled(a, True)
    until = datetime.now(timezone.utc) + timedelta(minutes=30)
    db.set_auto_prime_global_hold(until, 'HTTP 429 rate_limit_error on account 7')
    html = client.get('/accounts').get_data(as_text=True)
    line = _status_line(html)
    assert line.startswith('auto: all accounts paused until ')
    assert line.endswith(' (HTTP 429 rate_limit_error on account 7)')
    assert f'data-global-until="{until.isoformat(timespec="seconds")}"' in html


def test_panel_own_hold_wins_over_global_hold(client):
    db = app_module._db
    a = _add(db)
    db.set_auto_prime_enabled(a, True)
    now = datetime.now(timezone.utc)
    db.record_auto_prime_soft_failure(a, now + timedelta(minutes=5), 'HTTP 529')
    db.set_auto_prime_global_hold(now + timedelta(minutes=30), 'HTTP 429 on account 9')
    line = _status_line(client.get('/accounts').get_data(as_text=True))
    assert line.startswith('auto: waiting after error until ')
    assert line.endswith(' (HTTP 529)')


def test_panel_ignores_global_hold_in_the_past(client):
    db = app_module._db
    a = _add(db)
    db.set_auto_prime_enabled(a, True)
    db.set_auto_prime_global_hold(datetime.now(timezone.utc) - timedelta(minutes=1),
                                  'HTTP 429 on account 9')
    line = _status_line(client.get('/accounts').get_data(as_text=True))
    assert line == 'auto: on — starts the next window when this one ends'


def test_panel_global_hold_not_shown_for_disabled_account(client):
    db = app_module._db
    _add(db)
    db.set_auto_prime_global_hold(datetime.now(timezone.utc) + timedelta(minutes=30),
                                  'HTTP 403 on account 9')
    html = client.get('/accounts').get_data(as_text=True)
    assert 'class="acc-auto"' not in html


def test_panel_shows_last_start_after_a_send(client):
    db = app_module._db
    a = _add(db)
    db.set_auto_prime_enabled(a, True)
    db.record_auto_prime_sent(a, datetime.now(timezone.utc) - timedelta(minutes=40))
    line = _status_line(client.get('/accounts').get_data(as_text=True))
    assert line.startswith('auto: last start ')
    assert line.endswith(' UTC')


# ---- F6: failing state after the hold passed ----

def test_panel_shows_retrying_after_hold_passed(client):
    db = app_module._db
    a = _add(db)
    db.set_auto_prime_enabled(a, True)
    now = datetime.now(timezone.utc)
    db.record_auto_prime_sent(a, now - timedelta(hours=6))
    db.record_auto_prime_soft_failure(a, now - timedelta(minutes=1),
                                      'HTTP 529 overloaded_error')
    line = _status_line(client.get('/accounts').get_data(as_text=True))
    assert line == 'auto: retrying after error (HTTP 529 overloaded_error)'


def test_panel_global_hold_wins_over_retrying(client):
    db = app_module._db
    a = _add(db)
    db.set_auto_prime_enabled(a, True)
    now = datetime.now(timezone.utc)
    db.record_auto_prime_soft_failure(a, now - timedelta(minutes=1), 'HTTP 529')
    db.set_auto_prime_global_hold(now + timedelta(minutes=10), 'HTTP 429 on account 9')
    line = _status_line(client.get('/accounts').get_data(as_text=True))
    assert line.startswith('auto: all accounts paused until ')


# ---- F8: seconds precision in the time attributes ----

_ISO_SECONDS = re.compile(r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00$')


def test_time_attributes_have_no_microseconds(client):
    db = app_module._db
    a = _add(db)
    db.set_auto_prime_enabled(a, True)
    now = datetime.now(timezone.utc).replace(microsecond=123456)
    db.record_auto_prime_sent(a, now - timedelta(hours=6))
    db.record_auto_prime_soft_failure(a, now + timedelta(minutes=5), 'HTTP 529')
    db.set_auto_prime_global_hold(now + timedelta(minutes=30), 'HTTP 429 on account 9')
    html = client.get('/accounts').get_data(as_text=True)
    for attr in ('data-ok-at', 'data-hold-until', 'data-global-until', 'datetime'):
        values = re.findall(rf'\b{attr}="([^"]*)"', html)
        assert values, attr
        for value in values:
            assert _ISO_SECONDS.match(value), (attr, value)


# ---- F9: risk sentence in the enable dialog ----

def test_enable_dialog_mentions_terms_risk():
    with open(os.path.join(BASE, 'templates/accounts.html'), encoding='utf-8') as f:
        src = f.read()
    start = src.index("title: 'Turn on Auto 5h?'")
    body = src[start:src.index('confirmLabel', start)]
    assert ("to start the next one. Automated use of a subscription account may "
            "break Anthropic\\'s terms.'") in body
