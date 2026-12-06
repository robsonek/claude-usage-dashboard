"""Tests for the per-account Auto 5h state and prompt locks in the DB layer."""
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.fernet import Fernet

import config
import crypto_util
from database import UsageDatabase

FAR = 9_999_999_999_999


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'TOKEN_ENCRYPTION_KEY', Fernet.generate_key().decode())
    crypto_util._reset_cache()
    d = UsageDatabase(str(tmp_path / 'p.db'))
    yield d
    d.close()


def _add(db, email='a@x.com', expires_at=FAR):
    return db.add_or_update_account(
        label=email, email=email, account_type='max',
        access_token='AT', refresh_token='RT', expires_at=expires_at)


def test_new_account_has_auto_off(db):
    a = _add(db)
    assert db.get_auto_prime_state(a) == {
        'enabled': False, 'last_ok_at': None, 'unconfirmed': False,
        'hold_until': None, 'soft_streak': 0, 'last_error': None}


def test_state_for_missing_account_is_none(db):
    assert db.get_auto_prime_state(424242) is None
    assert db.set_auto_prime_enabled(424242, True) is False


def test_enable_resets_failure_state(db):
    a = _add(db)
    now = datetime.now(timezone.utc)
    db.record_auto_prime_soft_failure(a, now + timedelta(seconds=60), 'boom')
    db.disable_auto_prime(a, 'x')
    assert db.set_auto_prime_enabled(a, True) is True
    s = db.get_auto_prime_state(a)
    assert s['enabled'] is True
    assert s['soft_streak'] == 0
    assert s['hold_until'] is None
    assert s['last_error'] is None
    assert s['unconfirmed'] is False


def test_sent_then_confirm(db):
    a = _add(db)
    now = datetime.now(timezone.utc)
    db.record_auto_prime_sent(a, now)
    s = db.get_auto_prime_state(a)
    assert s['unconfirmed'] is True
    assert s['last_ok_at'] == now
    db.confirm_auto_prime(a)
    s = db.get_auto_prime_state(a)
    assert s['unconfirmed'] is False
    assert s['last_ok_at'] == now


def test_soft_failure_increments_streak(db):
    a = _add(db)
    now = datetime.now(timezone.utc)
    db.record_auto_prime_soft_failure(a, now + timedelta(seconds=60), 'e1')
    h2 = now + timedelta(seconds=300)
    db.record_auto_prime_soft_failure(a, h2, 'e2')
    s = db.get_auto_prime_state(a)
    assert s['soft_streak'] == 2
    assert s['hold_until'] == h2
    assert s['last_error'] == 'e2'


def test_times_roundtrip_are_aware_and_comparable(db):
    a = _add(db)
    now = datetime.now(timezone.utc)
    db.record_auto_prime_sent(a, now)
    s = db.get_auto_prime_state(a)
    assert s['last_ok_at'].tzinfo is not None
    assert s['last_ok_at'] <= datetime.now(timezone.utc)


def test_prompt_locks_upsert_filter_and_unlock(db):
    db.lock_prompt(3, 100.0)
    db.lock_prompt(3, 200.0)
    db.lock_prompt(7, 50.0)
    assert db.get_prompt_locks(60.0) == {3: 200.0}
    db.unlock_prompt(3)
    assert db.get_prompt_locks(0.0) == {7: 50.0}


def test_migration_is_idempotent(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'TOKEN_ENCRYPTION_KEY', Fernet.generate_key().decode())
    crypto_util._reset_cache()
    path = str(tmp_path / 'm.db')
    d1 = UsageDatabase(path)
    a = _add(d1)
    d1.set_auto_prime_enabled(a, True)
    d1.close()
    d2 = UsageDatabase(path)
    try:
        assert d2.get_auto_prime_state(a)['enabled'] is True
    finally:
        d2.close()


def test_get_auto_prime_states_keyed_by_id(db):
    a = _add(db, 'a@x.com')
    b = _add(db, 'b@x.com')
    db.set_auto_prime_enabled(a, True)
    states = db.get_auto_prime_states()
    assert states[a]['enabled'] is True
    assert states[b]['enabled'] is False


# ---- F1: shared hold across runs and accounts ----

def test_global_hold_absent_by_default(db):
    assert db.get_auto_prime_global_hold() is None


def test_global_hold_roundtrip_is_aware_utc(db):
    until = datetime.now(timezone.utc) + timedelta(seconds=60)
    db.set_auto_prime_global_hold(until, 'HTTP 429 on account 1')
    got_until, reason = db.get_auto_prime_global_hold()
    assert got_until == until
    assert got_until.tzinfo is not None
    assert got_until.utcoffset() == timedelta(0)
    assert reason == 'HTTP 429 on account 1'


def test_global_hold_never_shortened(db):
    now = datetime.now(timezone.utc)
    db.set_auto_prime_global_hold(now + timedelta(seconds=3600), 'HTTP 403 on account 1')
    db.set_auto_prime_global_hold(now + timedelta(seconds=60), 'HTTP 429 on account 2')
    assert db.get_auto_prime_global_hold() == (
        now + timedelta(seconds=3600), 'HTTP 403 on account 1')
    db.set_auto_prime_global_hold(now + timedelta(seconds=7200), 'network error on account 3')
    assert db.get_auto_prime_global_hold() == (
        now + timedelta(seconds=7200), 'network error on account 3')
    count = db.conn.execute("SELECT COUNT(*) FROM auto_prime_global").fetchone()[0]
    assert count == 1


def test_global_hold_survives_reopen(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'TOKEN_ENCRYPTION_KEY', Fernet.generate_key().decode())
    crypto_util._reset_cache()
    path = str(tmp_path / 'g.db')
    until = datetime.now(timezone.utc) + timedelta(seconds=300)
    d1 = UsageDatabase(path)
    d1.set_auto_prime_global_hold(until, 'HTTP 529 on account 4')
    d1.close()
    d2 = UsageDatabase(path)
    try:
        assert d2.get_auto_prime_global_hold() == (until, 'HTTP 529 on account 4')
    finally:
        d2.close()


def test_weekly_wait_roundtrip(db):
    a = _add(db)
    assert db.get_auto_prime_weekly_wait(a) is None
    db.set_auto_prime_weekly_wait(a, '2026-12-06T05:00:00Z')
    assert db.get_auto_prime_weekly_wait(a) == '2026-12-06T05:00:00Z'
    assert db.get_auto_prime_weekly_wait(a + 999) is None


def test_weekly_wait_column_added_to_an_existing_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'TOKEN_ENCRYPTION_KEY', Fernet.generate_key().decode())
    crypto_util._reset_cache()
    path = str(tmp_path / 'old.db')
    d1 = UsageDatabase(path)
    a = _add(d1)
    d1.conn.execute("ALTER TABLE accounts DROP COLUMN auto_prime_weekly_wait")
    d1.conn.commit()
    d1.close()
    d2 = UsageDatabase(path)
    try:
        assert d2.get_auto_prime_weekly_wait(a) is None
        d2.set_auto_prime_weekly_wait(a, '2026-12-06T05:00:00Z')
        assert d2.get_auto_prime_weekly_wait(a) == '2026-12-06T05:00:00Z'
    finally:
        d2.close()
