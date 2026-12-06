"""Tests for auto_primer: gates, prompt draw with 24 h locks, result classification.

All offline — the sender is monkeypatched via auto_primer.auf.send_auto_primer.
primer._session_status reads the real clock, so usage samples use far-away reset
times (PAST = window ended, FUTURE = window running); the injected `now` only
drives the state arithmetic (hold / settle / unconfirmed / prompt locks).
"""
import io
import json
import random
import urllib.error
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.fernet import Fernet

import auto_primer
import config
import crypto_util
from auto_primer_prompts import PROMPTS
from database import UsageDatabase

FAR = 9_999_999_999_999
PAST = "2020-01-01T00:00:00+00:00"
FUTURE = "2999-01-01T00:00:00+00:00"
NOW = datetime(2026, 12, 2, 12, 0, 0, tzinfo=timezone.utc)
TOKEN = 'TOKEN-SENTINEL-7f3c'


def _sample(five_reset, weekly_util=10.0):
    """Usage response: 5h window resets at five_reset (active iff future)."""
    return {
        "five_hour": {"utilization": 0.0, "resets_at": five_reset},
        "seven_day": {"utilization": weekly_util, "resets_at": FUTURE},
        "seven_day_sonnet": {"utilization": 0.0, "resets_at": FUTURE},
    }


IDLE = _sample(PAST)
ACTIVE = _sample(FUTURE)


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'TOKEN_ENCRYPTION_KEY', Fernet.generate_key().decode())
    crypto_util._reset_cache()
    d = UsageDatabase(str(tmp_path / 'auto.db'))
    yield d
    d.close()


def _add(db, email='a@x.com', enabled=True):
    acc_id = db.add_or_update_account(
        label=email, email=email, account_type='max',
        access_token=TOKEN, refresh_token='RT', expires_at=FAR)
    if enabled:
        db.set_auto_prime_enabled(acc_id, True)
    return acc_id


def _account(db, acc_id):
    """The account dict as the collector sees it (a get_pollable_accounts row)."""
    return next(a for a in db.get_pollable_accounts() if a['id'] == acc_id)


class _Pick:
    """Deterministic rng stub: choice() returns the element at position k."""

    def __init__(self, k):
        self.k = k

    def choice(self, seq):
        return seq[self.k]


class _Sender:
    """Fake send_auto_primer: records calls, replays scripted results per call.

    A script item is either an Exception instance (raised) or a dict (returned).
    The last item repeats once the script is exhausted.
    """

    def __init__(self, *script):
        self.script = list(script) or [{'id': 'msg_1'}]
        self.calls = []

    def __call__(self, access_token, prompt, model, **kw):
        self.calls.append((access_token, prompt, model))
        item = self.script[min(len(self.calls) - 1, len(self.script) - 1)]
        if isinstance(item, BaseException):
            raise item
        return item


def _api_error(status, msg='auto primer request failed'):
    return auto_primer.auf.UsageApiError(msg, status=status)


@pytest.fixture
def sender(monkeypatch):
    s = _Sender()
    monkeypatch.setattr(auto_primer.auf, 'send_auto_primer', s)
    return s


def _use(monkeypatch, *script):
    s = _Sender(*script)
    monkeypatch.setattr(auto_primer.auf, 'send_auto_primer', s)
    return s


def _run(db, acc_id, api=IDLE, run_state=None, now=NOW, rng=None):
    return auto_primer.maybe_prime(
        db, _account(db, acc_id), api, run_state or auto_primer.RunState(),
        now=now, rng=rng or random.Random(1))


def _lock_all(db, at):
    for i in range(len(PROMPTS)):
        db.lock_prompt(i, at)


# ---- constants ----

def test_constants_match_spec():
    assert auto_primer.MODELS == ('claude-haiku-4-5-20251001',
                                  'claude-sonnet-4-5-20250929',
                                  'claude-sonnet-4-20250514')
    assert tuple(auto_primer.LADDER_S) == (60, 300, 600, 1800, 3600, 21600, 43200)
    assert auto_primer.SETTLE_S == 1800
    assert auto_primer.UNCONFIRMED_LIMIT_S == 18000
    assert auto_primer.PROMPT_COOLDOWN_S == 86400


# ---- kind: off ----

def test_state_none_is_off(db, sender):
    a = _add(db)
    account = _account(db, a)
    account['id'] = 424242                      # account vanished mid-run
    out = auto_primer.maybe_prime(db, account, IDLE, auto_primer.RunState(), now=NOW)
    assert out.kind == 'off'
    assert sender.calls == []
    assert db.get_prompt_locks(0) == {}


def test_auto_disabled_is_off(db, sender):
    a = _add(db, enabled=False)
    out = _run(db, a)
    assert out == auto_primer.Outcome('off')
    assert sender.calls == []
    assert db.get_prompt_locks(0) == {}


# ---- kind: no_session_data (RF 1) ----

def test_no_session_block_sends_nothing(db, sender):
    a = _add(db)
    api = {'seven_day': {'utilization': 10.0, 'resets_at': FUTURE}}
    out = _run(db, a, api=api)
    assert out.kind == 'no_session_data'
    assert sender.calls == []
    assert db.get_prompt_locks(0) == {}


# ---- kinds: confirmed / active ----

def test_confirmed_clears_unconfirmed_and_sends_nothing(db, sender):
    a = _add(db)
    db.record_auto_prime_sent(a, NOW - timedelta(minutes=3))
    out = _run(db, a, api=ACTIVE)
    assert out.kind == 'confirmed'
    state = db.get_auto_prime_state(a)
    assert state['unconfirmed'] is False
    assert state['enabled'] is True
    assert state['last_ok_at'] == NOW - timedelta(minutes=3)
    assert sender.calls == []
    assert db.get_prompt_locks(0) == {}


def test_active_window_sends_nothing(db, sender):
    a = _add(db)
    out = _run(db, a, api=ACTIVE)
    assert out.kind == 'active'
    assert out.message is None
    assert sender.calls == []
    assert db.get_prompt_locks(0) == {}


def test_confirm_happens_even_when_run_is_stopped(db, sender):
    a = _add(db)
    db.record_auto_prime_sent(a, NOW - timedelta(minutes=3))
    out = _run(db, a, api=ACTIVE, run_state=auto_primer.RunState(stopped=True))
    assert out.kind == 'confirmed'
    assert db.get_auto_prime_state(a)['unconfirmed'] is False


# ---- kind: weekly_exhausted ----

def test_weekly_exhausted_skips(db, sender):
    a = _add(db)
    out = _run(db, a, api=_sample(PAST, weekly_util=100.0))
    assert out.kind == 'weekly_exhausted'
    assert sender.calls == []
    assert db.get_prompt_locks(0) == {}
    state = db.get_auto_prime_state(a)
    assert state['soft_streak'] == 0 and state['last_error'] is None


def _weekly_used_up(reset):
    """Usage response: no 5h window, weekly limit used up until `reset`."""
    weekly = {"utilization": 100.0}
    if reset is not None:
        weekly["resets_at"] = reset
    return {"five_hour": {"utilization": 0.0, "resets_at": PAST}, "seven_day": weekly}


def test_weekly_exhausted_logged_once_per_week(db, sender):
    a = _add(db)
    first = _run(db, a, api=_weekly_used_up('2026-12-06T05:00:00Z'))
    assert first.kind == 'weekly_exhausted'
    assert first.message == (f'auto 5h: account {a} — weekly limit used up; '
                             'waiting for the weekly reset at 2026-12-06T05:00:00Z')
    # The usage API reports the same reset a second early on alternate reads.
    again = _run(db, a, api=_weekly_used_up('2026-12-06T04:59:59Z'))
    assert again.kind == 'weekly_exhausted' and again.message is None
    assert _run(db, a, api=_weekly_used_up('2026-12-06T05:00:00Z')).message is None
    next_week = _run(db, a, api=_weekly_used_up('2026-12-13T05:00:00Z'))
    assert next_week.message.endswith('waiting for the weekly reset at 2026-12-13T05:00:00Z')
    assert sender.calls == []


def test_weekly_exhausted_without_reset_time_logged_once(db, sender):
    a = _add(db)
    first = _run(db, a, api=_weekly_used_up(None))
    assert first.message == f'auto 5h: account {a} — weekly limit used up; waiting for the weekly reset'
    assert _run(db, a, api=_weekly_used_up(None)).message is None


def test_weekly_reading_without_reset_keeps_the_logged_reset(db, sender):
    # Greptile on PR #10: known -> missing -> known must not log three times.
    a = _add(db)
    assert _run(db, a, api=_weekly_used_up('2026-12-06T05:00:00Z')).message is not None
    assert _run(db, a, api=_weekly_used_up(None)).message is None
    assert _run(db, a, api=_weekly_used_up('2026-12-06T05:00:00Z')).message is None
    assert db.get_auto_prime_weekly_wait(a) == '2026-12-06T05:00:00Z'


def test_weekly_reading_without_reset_after_a_past_wait_is_logged(db, sender):
    # The logged reset is already over: this is a new wait, even without a time.
    a = _add(db)
    db.set_auto_prime_weekly_wait(a, '2026-11-29T05:00:00Z')    # before NOW
    out = _run(db, a, api=_weekly_used_up(None))
    assert out.message == f'auto 5h: account {a} — weekly limit used up; waiting for the weekly reset'


def test_weekly_exhausted_logged_for_each_account(db, sender):
    a = _add(db, 'a@x.com')
    b = _add(db, 'b@x.com')
    api = _weekly_used_up('2026-12-06T05:00:00Z')
    assert _run(db, a, api=api).message is not None
    assert _run(db, b, api=api).message is not None
    assert _run(db, a, api=api).message is None


def test_missing_weekly_still_sends(db, sender):
    a = _add(db)
    api = {'five_hour': {'utilization': 0.0, 'resets_at': PAST}}
    out = _run(db, a, api=api)
    assert out.kind == 'sent'
    assert len(sender.calls) == 1


# ---- kinds: holding / settling ----

def test_holding_until_future(db, sender):
    a = _add(db)
    db.record_auto_prime_soft_failure(a, NOW + timedelta(minutes=10), 'HTTP 529')
    out = _run(db, a)
    assert out.kind == 'holding'
    assert sender.calls == []
    assert db.get_prompt_locks(0) == {}
    # Once the hold has passed, the next run sends.
    out = _run(db, a, now=NOW + timedelta(minutes=10, seconds=1))
    assert out.kind == 'sent'


def test_settling_within_30_min(db, sender):
    a = _add(db)
    db.record_auto_prime_sent(a, NOW - timedelta(minutes=29))   # window not visible yet
    out = _run(db, a)
    assert out.kind == 'settling'
    assert sender.calls == []
    assert db.get_prompt_locks(0) == {}
    assert db.get_auto_prime_state(a)['enabled'] is True


# ---- kind: unconfirmed_disabled ----

def test_unconfirmed_after_settle_disables(db, sender):
    a = _add(db)
    db.record_auto_prime_sent(a, NOW - timedelta(minutes=31))
    out = _run(db, a)
    assert out.kind == 'unconfirmed_disabled'
    assert out.message.startswith(f'auto 5h: account {a}')
    state = db.get_auto_prime_state(a)
    assert state['enabled'] is False
    assert state['last_error'] == ('Disabled: the message was accepted but no 5h '
                                   'window started.')
    assert sender.calls == []
    assert db.get_prompt_locks(0) == {}


def test_unconfirmed_just_under_5h_still_disables(db, sender):
    a = _add(db)
    db.record_auto_prime_sent(a, NOW - timedelta(hours=4, minutes=59))
    out = _run(db, a)
    assert out.kind == 'unconfirmed_disabled'
    assert sender.calls == []


def test_unconfirmed_older_than_5h_is_ignored_and_sends(db, sender):
    a = _add(db)
    db.record_auto_prime_sent(a, NOW - timedelta(hours=5, minutes=1))
    out = _run(db, a)
    assert out.kind == 'sent'
    assert len(sender.calls) == 1
    state = db.get_auto_prime_state(a)
    assert state['enabled'] is True
    assert state['unconfirmed'] is True
    assert state['last_ok_at'] == NOW


def test_unconfirmed_without_send_time_disables(db, sender):
    # Not reachable through the DB API (record_auto_prime_sent sets both); if it
    # ever happens, assume the send was recent rather than risk another one.
    a = _add(db)
    db.conn.execute("UPDATE accounts SET auto_prime_unconfirmed=1 WHERE id=?", (a,))
    db.conn.commit()
    out = _run(db, a)
    assert out.kind == 'unconfirmed_disabled'
    assert sender.calls == []


# ---- kind: run_stopped ----

def test_run_stopped_blocks_send(db, sender):
    a = _add(db)
    out = _run(db, a, run_state=auto_primer.RunState(stopped=True))
    assert out.kind == 'run_stopped'
    assert sender.calls == []
    assert db.get_prompt_locks(0) == {}


# ---- kind: sent ----

def test_sent_records_state_and_locks_prompt(db, sender):
    a = _add(db)
    out = _run(db, a, rng=_Pick(137))
    assert out.kind == 'sent'
    assert out.message.startswith(f'auto 5h: account {a}')
    assert 'prompt #137' in out.message
    assert auto_primer.MODELS[0] in out.message
    state = db.get_auto_prime_state(a)
    assert state['unconfirmed'] is True
    assert state['last_ok_at'] == NOW
    assert state['soft_streak'] == 0 and state['hold_until'] is None
    assert db.get_prompt_locks(0) == {137: NOW.timestamp()}
    assert sender.calls == [(TOKEN, PROMPTS[137], auto_primer.MODELS[0])]


# ---- kind: soft_error ----

def test_soft_ladder_climbs_and_caps(db, monkeypatch):
    a = _add(db)
    s = _use(monkeypatch, _api_error(529))
    now = NOW
    for expected in (60, 300, 600, 1800, 3600, 21600, 43200, 43200):
        out = _run(db, a, now=now)
        assert out.kind == 'soft_error'
        state = db.get_auto_prime_state(a)
        assert (state['hold_until'] - now).total_seconds() == expected
        assert state['last_error'] == 'HTTP 529'
        assert state['enabled'] is True
        now = state['hold_until'] + timedelta(seconds=1)
    assert db.get_auto_prime_state(a)['soft_streak'] == 8
    s.script = [{'id': 'msg_ok'}]
    out = _run(db, a, now=now)
    assert out.kind == 'sent'
    state = db.get_auto_prime_state(a)
    assert state['soft_streak'] == 0
    assert state['hold_until'] is None
    assert state['last_error'] is None


def test_network_error_is_soft(db, monkeypatch):
    a = _add(db)
    s = _use(monkeypatch, _api_error(None))
    rs = auto_primer.RunState()
    out = _run(db, a, run_state=rs, rng=_Pick(5))
    assert out.kind == 'soft_error'
    assert out.message.startswith(f'auto 5h: account {a}')
    assert 'prompt #5' in out.message
    state = db.get_auto_prime_state(a)
    assert state['last_error'] == 'network error'
    assert state['soft_streak'] == 1
    assert state['hold_until'] == NOW + timedelta(seconds=60)
    assert state['enabled'] is True
    assert rs.stopped is True                 # F1: any transient error stops the run
    assert len(s.calls) == 1                  # no retry on another model
    assert 5 in db.get_prompt_locks(0)        # the request may have left: lock kept


@pytest.mark.parametrize('status', [500, 502, 503, 529])
def test_5xx_is_soft(db, monkeypatch, status):
    a = _add(db)
    s = _use(monkeypatch, _api_error(status))
    rs = auto_primer.RunState()
    out = _run(db, a, run_state=rs)
    assert out.kind == 'soft_error'
    state = db.get_auto_prime_state(a)
    assert state['last_error'] == f'HTTP {status}'
    assert state['soft_streak'] == 1
    assert state['enabled'] is True
    assert rs.stopped is True                 # F1: any transient error stops the run
    assert len(s.calls) == 1


def test_429_stops_rest_of_run(db, monkeypatch):
    a = _add(db, 'a@x.com')
    b = _add(db, 'b@x.com')
    s = _use(monkeypatch, _api_error(429))
    rs = auto_primer.RunState()
    out_a = _run(db, a, run_state=rs)
    assert out_a.kind == 'soft_error'
    assert rs.stopped is True
    state_a = db.get_auto_prime_state(a)
    assert state_a['enabled'] is True
    assert state_a['last_error'] == 'HTTP 429'
    assert state_a['hold_until'] == NOW + timedelta(seconds=60)
    out_b = _run(db, b, run_state=rs)
    assert out_b.kind == 'run_stopped'
    assert len(s.calls) == 1
    assert len(db.get_prompt_locks(0)) == 1   # b never claimed a prompt


@pytest.mark.parametrize('status, writer', [
    (429, 'record_auto_prime_soft_failure'),
    (403, 'disable_auto_prime'),
])
def test_run_stops_even_if_state_write_fails(db, monkeypatch, status, writer):
    a = _add(db)
    _use(monkeypatch, _api_error(status))

    def broken(*args, **kw):
        raise RuntimeError('db write failed')

    monkeypatch.setattr(db, writer, broken)
    rs = auto_primer.RunState()
    with pytest.raises(RuntimeError):
        _run(db, a, run_state=rs)
    assert rs.stopped is True


# ---- kind: disabled ----

def test_403_disables_and_stops_rest_of_run(db, monkeypatch):
    a = _add(db, 'a@x.com')
    b = _add(db, 'b@x.com')
    s = _use(monkeypatch, _api_error(403))
    rs = auto_primer.RunState()
    out_a = _run(db, a, run_state=rs)
    assert out_a.kind == 'disabled'
    assert rs.stopped is True
    state_a = db.get_auto_prime_state(a)
    assert state_a['enabled'] is False
    assert state_a['last_error'] == 'Disabled: HTTP 403'
    out_b = _run(db, b, run_state=rs)
    assert out_b.kind == 'run_stopped'
    assert len(s.calls) == 1
    assert db.get_auto_prime_state(b)['enabled'] is True


def test_401_disables_without_token_refresh(db, monkeypatch):
    def no_refresh(*a, **kw):
        raise AssertionError('refresh_access_token must not be called')

    monkeypatch.setattr(auto_primer.auf, 'refresh_access_token', no_refresh)
    a = _add(db)
    s = _use(monkeypatch, _api_error(401))
    rs = auto_primer.RunState()
    out = _run(db, a, run_state=rs)
    assert out.kind == 'disabled'
    state = db.get_auto_prime_state(a)
    assert state['enabled'] is False
    assert state['last_error'].startswith('Disabled: HTTP 401')
    assert state['last_error'] == ('Disabled: HTTP 401 — use Refresh session, then '
                                   'turn Auto 5h back on.')
    assert len(s.calls) == 1                  # read the error once, no retry
    assert rs.stopped is False
    # Token in the DB untouched (no refresh happened).
    assert _account(db, a)['access_token'] == TOKEN


@pytest.mark.parametrize('status', [400, 402, 409, 413, 422])
def test_other_4xx_disables(db, monkeypatch, status):
    a = _add(db)
    s = _use(monkeypatch, _api_error(status))
    rs = auto_primer.RunState()
    out = _run(db, a, run_state=rs)
    assert out.kind == 'disabled'
    assert db.get_auto_prime_state(a)['last_error'] == f'Disabled: HTTP {status}'
    assert len(s.calls) == 1
    assert rs.stopped is False


def test_404_falls_back_to_next_model(db, monkeypatch):
    a = _add(db)
    s = _use(monkeypatch, _api_error(404), {'id': 'msg_ok'})
    out = _run(db, a, rng=_Pick(9))
    assert out.kind == 'sent'
    assert [c[2] for c in s.calls] == list(auto_primer.MODELS[:2])
    assert all(c[1] == PROMPTS[9] for c in s.calls)     # same prompt, next model
    assert auto_primer.MODELS[1] in out.message
    state = db.get_auto_prime_state(a)
    assert state['enabled'] is True and state['unconfirmed'] is True


def test_404_on_all_models_disables(db, monkeypatch):
    a = _add(db)
    s = _use(monkeypatch, _api_error(404))
    rs = auto_primer.RunState()
    out = _run(db, a, run_state=rs)
    assert out.kind == 'disabled'
    assert [c[2] for c in s.calls] == list(auto_primer.MODELS)
    state = db.get_auto_prime_state(a)
    assert state['enabled'] is False
    assert state['last_error'] == ('Disabled: HTTP 404 — none of the auto 5h models '
                                   'is available.')
    assert rs.stopped is False


def test_404_then_soft_error_stops_trying_models(db, monkeypatch):
    a = _add(db)
    s = _use(monkeypatch, _api_error(404), _api_error(529))
    out = _run(db, a)
    assert out.kind == 'soft_error'
    assert [c[2] for c in s.calls] == list(auto_primer.MODELS[:2])
    assert db.get_auto_prime_state(a)['last_error'] == 'HTTP 529'


# ---- prompt pool ----

def test_claim_never_repeats_within_24h(db):
    now = NOW.timestamp()
    rng = random.Random(42)
    seen = []
    for _ in range(500):
        idx, release = auto_primer.claim_prompt(db, now, rng)
        assert release is None
        seen.append(idx)
    assert sorted(seen) == list(range(500))
    assert auto_primer.claim_prompt(db, now, rng) == (None, now + 86400)
    idx, release = auto_primer.claim_prompt(db, now + 86401, rng)
    assert idx is not None and 0 <= idx < 500
    assert release is None


def test_claim_earliest_release_is_oldest_lock(db):
    now = NOW.timestamp()
    _lock_all(db, now)
    db.lock_prompt(42, now - 3600)            # oldest lock frees first
    assert auto_primer.claim_prompt(db, now) == (None, now - 3600 + 86400)


def test_pool_empty_logs_once_per_run(db, sender):
    a = _add(db, 'a@x.com')
    b = _add(db, 'b@x.com')
    _lock_all(db, NOW.timestamp() - 60)
    before = {x: db.get_auto_prime_state(x) for x in (a, b)}
    rs = auto_primer.RunState()
    out_a = _run(db, a, run_state=rs)
    out_b = _run(db, b, run_state=rs)
    assert out_a.kind == 'pool_empty' and out_b.kind == 'pool_empty'
    assert out_a.message and out_a.message.startswith('auto 5h:')
    assert out_b.message is None
    assert rs.pool_empty_logged is True
    assert {x: db.get_auto_prime_state(x) for x in (a, b)} == before
    assert sender.calls == []
    # A new run (new RunState) logs again.
    assert _run(db, a, run_state=auto_primer.RunState()).message


def test_unexpected_exception_releases_prompt(db, monkeypatch):
    a = _add(db)
    _use(monkeypatch, RuntimeError('boom'))
    with pytest.raises(RuntimeError):
        _run(db, a)
    assert db.get_prompt_locks(0) == {}
    state = db.get_auto_prime_state(a)
    assert state['enabled'] is True
    assert state['last_ok_at'] is None and state['soft_streak'] == 0


def test_exception_after_a_404_keeps_prompt_locked(db, monkeypatch):
    # The 404 attempt already carried the prompt out of the process, so the
    # prompt must stay locked for 24 h even if the next attempt blows up locally.
    a = _add(db)
    _use(monkeypatch, _api_error(404), RuntimeError('boom'))
    with pytest.raises(RuntimeError):
        _run(db, a, rng=_Pick(3))
    assert 3 in db.get_prompt_locks(0)


def test_db_failure_after_send_keeps_prompt_locked(db, monkeypatch, sender):
    a = _add(db)

    def broken(*args, **kw):
        raise RuntimeError('db write failed')

    monkeypatch.setattr(db, 'record_auto_prime_sent', broken)
    with pytest.raises(RuntimeError):
        _run(db, a, rng=_Pick(8))
    assert len(sender.calls) == 1
    assert 8 in db.get_prompt_locks(0)


# ---- RF 5: prompt text never leaks ----

@pytest.mark.parametrize('script, kind', [
    (({'id': 'msg_ok'},), 'sent'),
    (('soft',), 'soft_error'),
    (('hard',), 'disabled'),
])
def test_prompt_text_never_in_messages_or_errors(db, monkeypatch, script, kind):
    a = _add(db)
    idx = 77
    prompt = PROMPTS[idx]
    # Error messages deliberately carry the prompt and token: they must not leak.
    leak = f'{prompt} {TOKEN}'
    items = []
    for item in script:
        if item == 'soft':
            items.append(_api_error(529, leak))
        elif item == 'hard':
            items.append(_api_error(400, leak))
        else:
            items.append(item)
    _use(monkeypatch, *items)
    out = _run(db, a, rng=_Pick(idx))
    assert out.kind == kind
    assert f'prompt #{idx}' in out.message
    state = db.get_auto_prime_state(a)
    hold = db.get_auto_prime_global_hold()
    for text in (out.message, state['last_error'] or '', hold[1] if hold else ''):
        assert prompt not in text
        assert TOKEN not in text


# ---- F1: shared hold across runs and accounts ----

def test_constant_global_hold_after_403():
    assert auto_primer.GLOBAL_HOLD_AFTER_403_S == 3600


@pytest.mark.parametrize('status, error', [
    (429, 'HTTP 429'), (529, 'HTTP 529'), (500, 'HTTP 500'), (None, 'network error'),
])
def test_transient_error_stops_run_and_sets_global_hold(db, monkeypatch, status, error):
    a = _add(db)
    _use(monkeypatch, _api_error(status))
    rs = auto_primer.RunState()
    out = _run(db, a, run_state=rs)
    assert out.kind == 'soft_error'
    assert rs.stopped is True
    hold = db.get_auto_prime_state(a)['hold_until']
    assert hold == NOW + timedelta(seconds=60)
    assert db.get_auto_prime_global_hold() == (hold, f'{error} on account {a}')


def test_global_hold_follows_the_accounts_ladder_rung(db, monkeypatch):
    a = _add(db)
    _use(monkeypatch, _api_error(529))
    db.record_auto_prime_soft_failure(a, NOW - timedelta(seconds=1), 'HTTP 529')
    db.record_auto_prime_soft_failure(a, NOW - timedelta(seconds=1), 'HTTP 529')
    out = _run(db, a)                          # third rung: 600 s
    assert out.kind == 'soft_error'
    assert db.get_auto_prime_global_hold()[0] == NOW + timedelta(seconds=600)


def test_global_hold_blocks_other_accounts_in_later_runs(db, monkeypatch):
    a = _add(db, 'a@x.com')
    b = _add(db, 'b@x.com')
    s = _use(monkeypatch, _api_error(429), {'id': 'msg_ok'})
    assert _run(db, a).kind == 'soft_error'
    # A new collector run (fresh RunState) 30 s later: the shared hold is on.
    out = _run(db, b, now=NOW + timedelta(seconds=30))
    assert out == auto_primer.Outcome('run_stopped')
    assert len(s.calls) == 1
    assert len(db.get_prompt_locks(0)) == 1    # b never claimed a prompt
    # Once the shared hold has passed, b sends.
    assert _run(db, b, now=NOW + timedelta(seconds=61)).kind == 'sent'


def test_persistent_429_one_send_per_ladder_step_across_accounts(db, monkeypatch):
    """4 accounts, Auto on, idle windows, every send answered 429: one collector
    run every 120 s for 60 min sends once per elapsed ladder step, never while
    the shared hold is on."""
    ids = [_add(db, f'{c}@x.com') for c in 'abcd']
    s = _use(monkeypatch, _api_error(429))
    send_minutes = []
    for tick in range(30):                     # 0, 2, ..., 58 min
        now = NOW + timedelta(seconds=120 * tick)
        hold = db.get_auto_prime_global_hold()
        before = len(s.calls)
        rs = auto_primer.RunState()
        for acc_id in ids:
            _run(db, acc_id, run_state=rs, now=now)
        sent = len(s.calls) - before
        assert sent <= 1
        if sent:
            assert hold is None or hold[0] <= now
            send_minutes.append(tick * 2)
    # Sends at 0, then after each elapsed rung: +60 s -> 2, +300 s -> 8,
    # +600 s -> 18, +1800 s -> 48; the 3600 s rung runs past the hour.
    assert send_minutes == [0, 2, 8, 18, 48]


def test_403_holds_every_other_account_for_an_hour(db, monkeypatch):
    a = _add(db, 'a@x.com')
    b = _add(db, 'b@x.com')
    c = _add(db, 'c@x.com')
    s = _use(monkeypatch, _api_error(403), {'id': 'msg_ok'})
    assert _run(db, a).kind == 'disabled'
    assert db.get_auto_prime_global_hold() == (
        NOW + timedelta(seconds=3600), f'HTTP 403 on account {a}')
    for minutes in range(2, 60, 2):
        now = NOW + timedelta(minutes=minutes)
        rs = auto_primer.RunState()
        for x in (b, c):
            assert _run(db, x, run_state=rs, now=now).kind == 'run_stopped'
    assert _run(db, b, now=NOW + timedelta(seconds=3599)).kind == 'run_stopped'
    assert len(s.calls) == 1
    assert _run(db, b, now=NOW + timedelta(seconds=3601)).kind == 'sent'


@pytest.mark.parametrize('status, writer', [
    (429, 'record_auto_prime_soft_failure'),
    (403, 'disable_auto_prime'),
])
def test_global_hold_write_failure_still_records_account_state(db, monkeypatch,
                                                               status, writer):
    a = _add(db)
    _use(monkeypatch, _api_error(status))
    calls = []
    real = getattr(db, writer)

    def broken(*args, **kw):
        raise RuntimeError('db write failed')

    def spy(*args, **kw):
        calls.append(writer)
        return real(*args, **kw)

    monkeypatch.setattr(db, 'set_auto_prime_global_hold', broken)
    monkeypatch.setattr(db, writer, spy)
    rs = auto_primer.RunState()
    with pytest.raises(RuntimeError):
        _run(db, a, run_state=rs)
    assert rs.stopped is True
    assert calls == [writer]


# ---- F2: error type and short message kept; F3: 2xx with an unparsable body ----

class _HttpResp:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, *a):
        return self.body


def _http(monkeypatch, status, body=b''):
    """Run the real send_auto_primer against a fake _urlopen answering status/body."""
    calls = []

    def fake(req, timeout=None):
        calls.append(req)
        if status >= 400:
            raise urllib.error.HTTPError(req.full_url, status, 'Err', {}, io.BytesIO(body))
        return _HttpResp(body)

    monkeypatch.setattr(auto_primer.auf, '_urlopen', fake)
    return calls


def _err_body(etype, message):
    return json.dumps({'type': 'error',
                       'error': {'type': etype, 'message': message}}).encode()


def test_400_keeps_type_and_scrubbed_detail(db, monkeypatch):
    a = _add(db)
    idx = 77
    prompt = PROMPTS[idx]
    _http(monkeypatch, 400, _err_body(
        'invalid_request_error', f'messages.0.content: "{prompt}" rejected ({TOKEN})'))
    out = _run(db, a, rng=_Pick(idx))
    assert out.kind == 'disabled'
    last_error = db.get_auto_prime_state(a)['last_error']
    assert last_error.startswith('Disabled: HTTP 400 invalid_request_error: ')
    assert last_error == ('Disabled: HTTP 400 invalid_request_error: '
                          'messages.0.content: "[prompt]" rejected ([token])')
    assert last_error in out.message
    for text in (last_error, out.message):
        assert prompt not in text
        assert TOKEN not in text


@pytest.mark.parametrize('body', [b'', b'not json', b'<html>blocked</html>'])
def test_400_without_usable_body_keeps_old_reason(db, monkeypatch, body):
    a = _add(db)
    _http(monkeypatch, 400, body)
    out = _run(db, a)
    assert out.kind == 'disabled'
    assert db.get_auto_prime_state(a)['last_error'] == 'Disabled: HTTP 400'


def test_429_soft_error_keeps_type(db, monkeypatch):
    a = _add(db)
    _http(monkeypatch, 429, _err_body('rate_limit_error', 'Too many requests'))
    out = _run(db, a, rng=_Pick(4))
    assert out.kind == 'soft_error'
    assert db.get_auto_prime_state(a)['last_error'] == 'HTTP 429 rate_limit_error'
    assert out.message.startswith(f'auto 5h: account {a}: HTTP 429 rate_limit_error '
                                  'on prompt #4')
    assert db.get_auto_prime_global_hold()[1] == (
        f'HTTP 429 rate_limit_error on account {a}')


def test_401_keeps_guidance_and_type(db, monkeypatch):
    a = _add(db)
    _http(monkeypatch, 401, _err_body('authentication_error', 'invalid token'))
    assert _run(db, a).kind == 'disabled'
    assert db.get_auto_prime_state(a)['last_error'] == (
        'Disabled: HTTP 401 authentication_error — use Refresh session, then turn '
        'Auto 5h back on.')


def test_404_on_all_models_keeps_reason_and_type(db, monkeypatch):
    a = _add(db)
    calls = _http(monkeypatch, 404, _err_body('not_found_error', 'model: x'))
    assert _run(db, a).kind == 'disabled'
    assert len(calls) == len(auto_primer.MODELS)
    assert db.get_auto_prime_state(a)['last_error'] == (
        'Disabled: HTTP 404 not_found_error — none of the auto 5h models is available.')


def test_403_reason_with_type_and_detail(db, monkeypatch):
    a = _add(db)
    _http(monkeypatch, 403, _err_body('permission_error', 'Request not allowed'))
    out = _run(db, a)
    assert out.kind == 'disabled'
    assert db.get_auto_prime_state(a)['last_error'] == (
        'Disabled: HTTP 403 permission_error: Request not allowed')
    assert db.get_auto_prime_global_hold()[1] == f'HTTP 403 on account {a}'


def test_200_whose_body_times_out_counts_as_sent(db, monkeypatch):
    """Greptile on PR #2: a read timeout after a 2xx answer must not become a
    soft error (60 s hold, no settle) that sends a second prompt next tick."""
    a = _add(db)

    class _SlowBody(_HttpResp):
        def read(self):
            raise TimeoutError('The read operation timed out')

    monkeypatch.setattr(auto_primer.auf, '_urlopen',
                        lambda req, timeout=None: _SlowBody(b''))
    out = _run(db, a)
    assert out.kind == 'sent'
    state = db.get_auto_prime_state(a)
    assert state['unconfirmed'] is True
    assert state['hold_until'] is None
    assert state['soft_streak'] == 0


def test_200_with_unparsable_body_counts_as_sent(db, monkeypatch):
    a = _add(db)
    _http(monkeypatch, 200, b'not json')
    out = _run(db, a)
    assert out.kind == 'sent'
    state = db.get_auto_prime_state(a)
    assert state['unconfirmed'] is True
    assert state['last_ok_at'] == NOW


# ---- F4: window boundary margin ----
# primer._session_status reads the real clock, so `now` here is the real time.

def test_constant_window_end_margin():
    assert auto_primer.WINDOW_END_MARGIN_S == 30


def test_window_ended_10s_ago_counts_as_active(db, sender):
    a = _add(db)
    now = datetime.now(timezone.utc)
    api = _sample((now - timedelta(seconds=10)).isoformat())
    out = _run(db, a, api=api, now=now)
    assert out == auto_primer.Outcome('active')
    assert sender.calls == []
    assert db.get_prompt_locks(0) == {}


def test_window_ended_60s_ago_proceeds(db, sender):
    a = _add(db)
    now = datetime.now(timezone.utc)
    api = _sample((now - timedelta(seconds=60)).isoformat())
    out = _run(db, a, api=api, now=now)
    assert out.kind == 'sent'
    assert len(sender.calls) == 1


# ---- F5: token about to expire ----

def test_token_expiring_skips_without_side_effects(db, sender):
    a = _add(db)
    account = _account(db, a)
    account['expires_at'] = 0
    before = db.get_auto_prime_state(a)
    out = auto_primer.maybe_prime(db, account, IDLE, auto_primer.RunState(), now=NOW,
                                  rng=random.Random(1))
    assert out == auto_primer.Outcome('token_expiring')
    assert out.message is None
    assert sender.calls == []
    assert db.get_prompt_locks(0) == {}
    assert db.get_auto_prime_state(a) == before
    assert db.get_auto_prime_global_hold() is None


def test_missing_expires_at_is_not_treated_as_expiring(db, sender):
    a = _add(db)
    account = _account(db, a)
    del account['expires_at']
    out = auto_primer.maybe_prime(db, account, IDLE, auto_primer.RunState(), now=NOW,
                                  rng=random.Random(1))
    assert out.kind == 'sent'


# ---- F7: confirmation is logged ----

def test_confirmed_has_info_message(db, sender):
    a = _add(db)
    db.record_auto_prime_sent(a, NOW - timedelta(minutes=3))
    out = _run(db, a, api=ACTIVE)
    assert out == auto_primer.Outcome(
        'confirmed', f'auto 5h: account {a} — window started (confirmed)')
