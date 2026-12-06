"""Tests for the Auto 5h second phase of collect_all.run (offline)."""
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.fernet import Fernet

import auto_primer
import collect_all
import config
import crypto_util
from database import UsageDatabase

FAR = 9_999_999_999_999
PAST = "2020-01-01T00:00:00+00:00"
FUTURE = "2999-01-01T00:00:00+00:00"


def _sample(five_reset=PAST):
    return {
        "five_hour": {"utilization": 0.0, "resets_at": five_reset},
        "seven_day": {"utilization": 10.0, "resets_at": FUTURE},
    }


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'TOKEN_ENCRYPTION_KEY', Fernet.generate_key().decode())
    crypto_util._reset_cache()
    monkeypatch.setattr(collect_all, 'DATA_DIR', str(tmp_path / 'data'))
    d = UsageDatabase(str(tmp_path / 'c.db'))
    yield d
    d.close()


def _add(db, email, expires_at=FAR):
    return db.add_or_update_account(
        label=email, email=email, account_type='max',
        access_token='AT', refresh_token='RT', expires_at=expires_at)


def test_auto_phase_sends_after_all_polls(db, monkeypatch):
    a = _add(db, 'a@x.com')
    b = _add(db, 'b@x.com')
    db.set_auto_prime_enabled(a, True)
    db.set_auto_prime_enabled(b, True)
    events = []

    def usage(token):
        events.append('usage')
        return _sample()

    def send(token, prompt, model, **kw):
        events.append('send')
        return {}

    monkeypatch.setattr(collect_all.auf, '_http_get_usage', usage)
    monkeypatch.setattr(collect_all.auf, 'send_auto_primer', send)
    assert collect_all.run(db) == 0
    assert events == ['usage', 'usage', 'send', 'send']


def test_auto_exception_does_not_change_exit_code_or_last_error(db, monkeypatch, capsys):
    _add(db, 'a@x.com')
    monkeypatch.setattr(collect_all.auf, '_http_get_usage', lambda token: _sample())

    def boom(*a, **kw):
        raise RuntimeError('boom')

    monkeypatch.setattr(auto_primer, 'maybe_prime', boom)
    assert collect_all.run(db) == 0
    assert db.list_accounts()[0]['last_error'] is None
    assert 'WARN: auto 5h for account' in capsys.readouterr().err


def test_failed_poll_skips_auto_for_that_account(db, monkeypatch):
    a = _add(db, 'a@x.com')
    b = _add(db, 'b@x.com')

    def usage(token):
        if not usage.n:
            usage.n = 1
            raise collect_all.auf.UsageApiError('nope', status=500)
        return _sample()
    usage.n = 0

    seen = []

    def fake(db_, account, api, run_state, **kw):
        seen.append(account['id'])
        return auto_primer.Outcome('off')

    monkeypatch.setattr(collect_all.auf, '_http_get_usage', usage)
    monkeypatch.setattr(auto_primer, 'maybe_prime', fake)
    assert collect_all.run(db) == 2
    assert seen == [b]


def test_auto_uses_refreshed_token(db, monkeypatch):
    a = _add(db, 'a@x.com', expires_at=0)
    db.set_auto_prime_enabled(a, True)
    monkeypatch.setattr(collect_all.auf, 'refresh_access_token',
                        lambda rt, now_ms=None: {'access_token': 'AT2',
                                                 'refresh_token': 'RT2', 'expires_at': FAR})
    monkeypatch.setattr(collect_all.auf, '_http_get_usage', lambda token: _sample())
    tokens = []
    monkeypatch.setattr(collect_all.auf, 'send_auto_primer',
                        lambda token, prompt, model, **kw: tokens.append(token) or {})
    assert collect_all.run(db) == 0
    assert tokens == ['AT2']


def test_auto_off_by_default_sends_nothing(db, monkeypatch):
    _add(db, 'a@x.com')
    sent = []
    monkeypatch.setattr(collect_all.auf, '_http_get_usage', lambda token: _sample())
    monkeypatch.setattr(collect_all.auf, 'send_auto_primer',
                        lambda *a, **kw: sent.append(1) or {})
    assert collect_all.run(db) == 0
    assert sent == []


def test_confirmation_logged_as_info(db, monkeypatch, capsys):
    a = _add(db, 'a@x.com')
    db.set_auto_prime_enabled(a, True)
    db.record_auto_prime_sent(a, datetime.now(timezone.utc) - timedelta(minutes=40))
    monkeypatch.setattr(collect_all.auf, '_http_get_usage', lambda token: _sample(FUTURE))
    assert collect_all.run(db) == 0
    err = capsys.readouterr().err
    assert f'] auto 5h: account {a} — window started (confirmed)' in err
    assert 'WARN: auto 5h' not in err


def test_weekly_wait_logged_once_as_info(db, monkeypatch, capsys):
    a = _add(db, 'a@x.com')
    db.set_auto_prime_enabled(a, True)
    used_up = {"five_hour": {"utilization": 0.0, "resets_at": PAST},
               "seven_day": {"utilization": 100.0, "resets_at": "2999-01-01T00:00:00Z"}}
    monkeypatch.setattr(collect_all.auf, '_http_get_usage', lambda token: used_up)
    sent = []
    monkeypatch.setattr(collect_all.auf, 'send_auto_primer',
                        lambda *a, **kw: sent.append(1) or {})
    assert collect_all.run(db) == 0
    assert collect_all.run(db) == 0
    err = capsys.readouterr().err
    line = (f'] auto 5h: account {a} — weekly limit used up; '
            'waiting for the weekly reset at 2999-01-01T00:00:00Z')
    assert err.count(line) == 1
    assert 'WARN: auto 5h' not in err
    assert sent == []


def test_auto_failure_on_one_account_does_not_stop_the_next(db, monkeypatch, capsys):
    a = _add(db, 'a@x.com')
    b = _add(db, 'b@x.com')
    db.set_auto_prime_enabled(a, True)
    db.set_auto_prime_enabled(b, True)
    monkeypatch.setattr(collect_all.auf, '_http_get_usage', lambda token: _sample())
    real = auto_primer.maybe_prime
    seen = []

    def flaky(db_, account, api, run_state, **kw):
        seen.append(account['id'])
        if account['id'] == a:
            raise RuntimeError('boom')
        return real(db_, account, api, run_state, **kw)

    sent = []
    monkeypatch.setattr(auto_primer, 'maybe_prime', flaky)
    monkeypatch.setattr(collect_all.auf, 'send_auto_primer',
                        lambda token, prompt, model, **kw: sent.append(token) or {})
    assert collect_all.run(db) == 0
    assert seen == [a, b]
    assert sent == ['AT']
    assert db.get_auto_prime_state(b)['unconfirmed'] is True
    assert all(acc['last_error'] is None for acc in db.list_accounts())
    assert db.get_auto_prime_state(a)['last_error'] is None
    assert db.get_auto_prime_state(b)['last_error'] is None
    assert f'WARN: auto 5h for account {a} failed: RuntimeError: boom' in capsys.readouterr().err


def test_rejected_send_logs_no_prompt_or_token(db, monkeypatch, capsys):
    import io
    import json
    import urllib.error
    a = _add(db, 'a@x.com')
    db.set_auto_prime_enabled(a, True)
    monkeypatch.setattr(collect_all.auf, '_http_get_usage', lambda token: _sample())
    sent = []

    def fake_urlopen(req, timeout=None):
        prompt = json.loads(req.data)['messages'][0]['content']
        sent.append(prompt)
        body = json.dumps({'type': 'error', 'error': {
            'type': 'invalid_request_error',
            'message': f'bad content "{prompt}" for token AT'}}).encode()
        raise urllib.error.HTTPError(req.full_url, 400, 'Bad', {}, io.BytesIO(body))

    monkeypatch.setattr(collect_all.auf, '_urlopen', fake_urlopen)
    assert collect_all.run(db) == 0
    err = capsys.readouterr().err
    assert len(sent) == 1
    assert 'WARN: auto 5h: account' in err
    assert 'invalid_request_error' in err
    assert sent[0] not in err
    last_error = db.get_auto_prime_state(a)['last_error']
    assert sent[0] not in last_error
    assert '"[prompt]" for token [token]' in last_error
