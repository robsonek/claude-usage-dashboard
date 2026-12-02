"""Route + template tests for the per-account 'Auto 5h' toggle and status line."""
import os

os.environ.setdefault('ALLOW_DEFAULT_CREDENTIALS', '1')

from datetime import datetime, timezone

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
