"""Auto 5h: the collector starts an account's 5-hour window by itself.

collect_all calls maybe_prime once per account per run, in a second phase after
every account has been polled, with the usage response from that run's poll — this
module never reads usage itself. maybe_prime walks a fixed list of gates; only when
all of them pass does it draw a prompt from auto_primer_prompts.PROMPTS (each drawn
prompt is locked for 24 h across all accounts) and send it with
auf.send_auto_primer, a request shaped like the Claude Code CLI's. The answer is
classified: 2xx = sent (unconfirmed until a later poll shows the window running),
transient errors climb a back-off ladder, permanent errors switch the automat off
for that account until it is turned back on by hand. A transient error or a 403
also sets a hold shared by every account (stored in the DB, so it outlives the
collector run): at most one rejected send per back-off step across all accounts.

Modelled on the auto-refresh of tombii/better-ccflare (MIT): the same prompt pool,
24 h prompt lock and back-off ladder. Deliberate difference: one permanent (4xx)
error is enough to disable the automat — the same request would get the same
answer, and a rejected request must not be repeated.

Prompt text, request/response bodies and tokens are never logged or stored; the
messages name a prompt only by its index (`prompt #137`).
"""
import random
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Tuple

import api_usage_fetcher as auf
import primer
from auto_primer_prompts import PROMPTS

# Tried in this order; a 404 (model not available) moves on to the next one.
MODELS = ('claude-haiku-4-5-20251001',
          'claude-sonnet-4-5-20250929',
          'claude-sonnet-4-20250514')
# Back-off after transient errors (429, 5xx, network); the last step repeats.
LADDER_S = (60, 300, 600, 1800, 3600, 21600, 43200)
# After an accepted send the usage endpoint shows the new window only after a
# delay, so no new send for this long after the last accepted one.
SETTLE_S = 1800
# An accepted send whose window never showed up within this long disables the
# automat (older than this, the window may have come and gone unobserved).
UNCONFIRMED_LIMIT_S = 18000
# A drawn prompt is not drawn again (by any account) for this long.
PROMPT_COOLDOWN_S = 86400
# A 403 (possibly an IP-wide block) holds every account's automat this long.
GLOBAL_HOLD_AFTER_403_S = 3600
# A window that ended less than this long ago still counts as running (clock
# skew and usage-endpoint lag around the boundary).
WINDOW_END_MARGIN_S = 30
# The usage API reports the same weekly reset a second apart on alternate reads
# (04:59:59 / 05:00:00); resets closer than this are one reset (weeks are days apart).
WEEKLY_RESET_SAME_S = 3600
# Stored as the logged weekly reset when the response carries no reset time.
_WEEKLY_RESET_UNKNOWN = 'unknown'

REASON_UNCONFIRMED = 'Disabled: the message was accepted but no 5h window started.'
# {} is the error text: 'HTTP 401' or 'HTTP 401 <error type>'.
_REASON_401_FMT = 'Disabled: {} — use Refresh session, then turn Auto 5h back on.'
_REASON_404_FMT = 'Disabled: {} — none of the auto 5h models is available.'
REASON_401 = _REASON_401_FMT.format('HTTP 401')
REASON_404 = _REASON_404_FMT.format('HTTP 404')


@dataclass
class RunState:
    """Per-collector-run state shared by all accounts' maybe_prime calls."""
    stopped: bool = False
    pool_empty_logged: bool = False


@dataclass(frozen=True)
class Outcome:
    """What maybe_prime decided. `message` is a log line, or None to stay quiet."""
    kind: str
    message: Optional[str] = None


def _utc_text(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def claim_prompt(db, now: float, rng=random) -> Tuple[Optional[int], Optional[float]]:
    """Lock one random prompt not drawn in the last 24 h.

    now: epoch seconds. Returns (index, None) once the index is locked, or
    (None, earliest_release_epoch) when every prompt is locked.
    """
    locks = db.get_prompt_locks(now - PROMPT_COOLDOWN_S)
    free = [i for i in range(len(PROMPTS)) if i not in locks]
    if not free:
        oldest = min(locks[i] for i in range(len(PROMPTS)))
        return None, oldest + PROMPT_COOLDOWN_S
    index = rng.choice(free)
    db.lock_prompt(index, now)
    return index, None


def _parse_reset(text: str) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(text.replace('Z', '+00:00'))
    except ValueError:
        return None


def _same_reset(a: str, b: str) -> bool:
    ta, tb = _parse_reset(a), _parse_reset(b)
    if ta is None or tb is None:
        return a == b
    return abs((ta - tb).total_seconds()) < WEEKLY_RESET_SAME_S


def _weekly_exhausted(db, acc_id: int, reset: Optional[str], now: datetime,
                      tag: str) -> Outcome:
    """Gate 4: no send while the weekly limit is used up; say so once per reset.

    reset: the weekly quota's resets_at ('2026-12-06T05:00:00Z') or None. A
    reading without a reset keeps the logged reset while that one is still
    ahead, so known -> missing -> known logs once. A second used-up stretch
    before the same reset (after a Limit reset) is not logged again.
    """
    logged = db.get_auto_prime_weekly_wait(acc_id)
    if logged is not None:
        if reset is None:
            logged_at = _parse_reset(logged)
            if logged == _WEEKLY_RESET_UNKNOWN or (logged_at is not None and logged_at > now):
                return Outcome('weekly_exhausted')
        elif _same_reset(logged, reset):
            return Outcome('weekly_exhausted')
    db.set_auto_prime_weekly_wait(acc_id, reset or _WEEKLY_RESET_UNKNOWN)
    until = f' at {reset}' if reset else ''
    return Outcome('weekly_exhausted',
                   f'{tag} — weekly limit used up; waiting for the weekly reset{until}')


def _is_transient(status: Optional[int]) -> bool:
    return status is None or status == 429 or status >= 500


def _error_text(status: Optional[int], error_type: Optional[str]) -> str:
    """'HTTP 429', 'HTTP 429 rate_limit_error', or 'network error'."""
    if status is None:
        return 'network error'
    return f'HTTP {status} {error_type}' if error_type else f'HTTP {status}'


def _disable_reason(status: int, error: str, error_detail: Optional[str]) -> str:
    """last_error for a permanent error; `error` is _error_text()."""
    if status == 401:
        return _REASON_401_FMT.format(error)
    if status == 404:
        return _REASON_404_FMT.format(error)
    return f'Disabled: {error}: {error_detail}' if error_detail else f'Disabled: {error}'


def maybe_prime(db, account: Dict[str, Any], api: Dict[str, Any],
                run_state: RunState, now: Optional[datetime] = None,
                rng=random) -> Outcome:
    """Decide for one account whether to start its 5h window now, and do it.

    account: a get_pollable_accounts() row (needs 'id' and 'access_token').
    api: the usage response from this run's poll of that account.
    The first gate that applies returns; only the last step sends anything:
      1. automat off (or account gone)          -> off
      2. no 5h session quota in the response    -> no_session_data
      3. window running: confirm a pending send -> confirmed / active
         (or it ended < WINDOW_END_MARGIN_S ago -> active)
      4. weekly limit used up                   -> weekly_exhausted
                                                   (logged once per weekly reset)
      5. back-off hold not over                 -> holding
      6. last accepted send < SETTLE_S ago      -> settling
      7. last send never showed a window        -> unconfirmed_disabled
      8. a transient error / 403 earlier in this
         run, or the shared hold not over       -> run_stopped
      9. access token about to expire           -> token_expiring
     10. no free prompt                         -> pool_empty
     11. send                                   -> sent / soft_error / disabled
    """
    if now is None:
        now = datetime.now(timezone.utc)
    acc_id = account['id']
    tag = f'auto 5h: account {acc_id}'

    # 1. Automat switched on for this account.
    state = db.get_auto_prime_state(acc_id)
    if state is None or not state['enabled']:
        return Outcome('off')

    # 2. Without a session quota we cannot tell whether a window is running.
    quotas = auf.map_usage_response(api, now)
    if not any(q['type'] == 'session' for q in quotas):
        return Outcome('no_session_data')

    # 3. A running window confirms the previous send (if one is pending).
    if primer._session_status(api)['active']:
        if state['unconfirmed']:
            db.confirm_auto_prime(acc_id)
            return Outcome('confirmed', f'{tag} — window started (confirmed)')
        return Outcome('active')
    # A window that ended only seconds ago is left alone until the next run.
    session = next(q for q in quotas if q['type'] == 'session')
    if session.get('resets_at'):
        ended = datetime.fromisoformat(session['resets_at'].replace('Z', '+00:00'))
        if ended > now - timedelta(seconds=WINDOW_END_MARGIN_S):
            return Outcome('active')

    # 4. A used-up weekly limit would only answer 429; not an error. The wait
    # is logged once per weekly reset, so a long gap is explained in cron.log.
    weekly = next((q for q in quotas if q['type'] == 'weekly'), None)
    if weekly is not None and weekly['percent_remaining'] <= 0:
        return _weekly_exhausted(db, acc_id, weekly.get('resets_at'), now, tag)

    # 5. Back-off after a transient error.
    hold_until = state['hold_until']
    if hold_until is not None and hold_until > now:
        return Outcome('holding')

    # 6. The usage endpoint shows a freshly started window only after a delay.
    last_ok = state['last_ok_at']
    since_ok = (now - last_ok).total_seconds() if last_ok is not None else None
    if since_ok is not None and since_ok < SETTLE_S:
        return Outcome('settling')

    # 7. Accepted send, settle period over, still no window: stop for good. A
    # pending send without a recorded time is treated as recent (never resend).
    if state['unconfirmed'] and (since_ok is None or since_ok < UNCONFIRMED_LIMIT_S):
        db.disable_auto_prime(acc_id, REASON_UNCONFIRMED)
        return Outcome('unconfirmed_disabled', f'{tag}: {REASON_UNCONFIRMED}')

    # 8. A transient error or a 403 earlier in this run stops every send; the
    # shared hold it set keeps later runs quiet until it is over.
    if run_state.stopped:
        return Outcome('run_stopped')
    global_hold = db.get_auto_prime_global_hold()
    if global_hold is not None and global_hold[0] > now:
        return Outcome('run_stopped')

    # 9. A token this close to expiry may die mid-request; the next poll
    # refreshes it. No refresh here (the collector's poll owns that).
    expires_at = account.get('expires_at')
    if expires_at is not None and auf.needs_refresh_ms(expires_at):
        return Outcome('token_expiring')

    # 10. Draw a prompt (24 h lock across all accounts).
    index, release_at = claim_prompt(db, now.timestamp(), rng)
    if index is None:
        if run_state.pool_empty_logged:
            return Outcome('pool_empty')
        run_state.pool_empty_logged = True
        release = datetime.fromtimestamp(release_at, timezone.utc)
        return Outcome('pool_empty',
                       f'auto 5h: prompt pool empty (all {len(PROMPTS)} prompts used '
                       f'in the last 24 h); next one frees up at {_utc_text(release)}')

    # 11. Send.
    return _send(db, account, index, state, run_state, now, tag)


def _send(db, account: Dict[str, Any], index: int, state: Dict[str, Any],
          run_state: RunState, now: datetime, tag: str) -> Outcome:
    """Send prompt `index` (already locked) and classify the answer.

    No token refresh and no retry: a rejected request is read once. Only a 404
    (model not available) moves on to the next model, with the same prompt.
    """
    acc_id = account['id']
    answered = False    # an earlier attempt got an HTTP answer: the prompt left
    for pos, model in enumerate(MODELS):
        try:
            auf.send_auto_primer(account['access_token'], PROMPTS[index], model)
        except auf.UsageApiError as e:
            status = e.status
            # Set by send_auto_primer from the error body (prompt/token scrubbed).
            error_type = getattr(e, 'error_type', None)
            error_detail = getattr(e, 'error_detail', None)
        except Exception:
            # Failed before the request went out: give the prompt back to the
            # pool — unless an earlier attempt already carried it out.
            if not answered:
                db.unlock_prompt(index)
            raise
        else:
            db.record_auto_prime_sent(acc_id, now)
            return Outcome('sent', f'{tag}: sent prompt #{index} ({model}); '
                                   f'waiting for the 5h window to show up')

        if status == 404 and pos < len(MODELS) - 1:
            answered = True
            continue
        error = _error_text(status, error_type)
        # Stop the run before any DB write, so a failing write cannot let the
        # next account send after a transient error or a 403 (either may be an
        # IP-wide penalty). The shared hold is written before the account's own
        # state; the account's write happens even if the shared one fails.
        if _is_transient(status) or status == 403:
            run_state.stopped = True
        if _is_transient(status):
            step = LADDER_S[min(state['soft_streak'], len(LADDER_S) - 1)]
            hold = now + timedelta(seconds=step)
            try:
                db.set_auto_prime_global_hold(hold, f'{error} on account {acc_id}')
            finally:
                db.record_auto_prime_soft_failure(acc_id, hold, error)
            return Outcome('soft_error', f'{tag}: {error} on prompt #{index} '
                                         f'({model}); next try after {_utc_text(hold)}')
        reason = _disable_reason(status, error, error_detail)
        try:
            if status == 403:
                db.set_auto_prime_global_hold(
                    now + timedelta(seconds=GLOBAL_HOLD_AFTER_403_S),
                    f'HTTP 403 on account {acc_id}')
        finally:
            db.disable_auto_prime(acc_id, reason)
        return Outcome('disabled', f'{tag}: {reason} (prompt #{index}, {model})')
    raise AssertionError('unreachable: the last model always returns')
