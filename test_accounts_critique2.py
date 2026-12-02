"""Accounts page critique, round 2 (2026-12-02).

1. Every request of the page goes through accountRequest: no raw exception
   text in a toast, writes whose answer is lost say the outcome is unknown,
   error toasts stay until dismissed.
2. Text that lived only in a tooltip (collector error, grant chip) opens on
   keyboard focus or a tap.
3. A one-line usage readout per active row on wide screens.
4. Auto 5h's confirm starts on Cancel; the row menu reads Rename, Disable, Delete.

Source and rendered-page checks; the page script's functions run under node.
"""
import os
import re

os.environ.setdefault('ALLOW_DEFAULT_CREDENTIALS', '1')

from test_accounts_critique import (  # noqa: E402
    ACCOUNTS, _cls, _func, _node, _phone_block, _read, _render, _row_buttons, _row_of, _rule,
    _text, needs_node,
)

PAGE = 'templates/accounts.html'


def _consts(src, *names):
    """Top-level `const NAME = ...;` lines of the page script."""
    out = []
    for n in names:
        m = re.search(r'^const ' + re.escape(n) + r' = [^\n]*', src, re.M)
        assert m, n
        out.append(m.group(0))
    return '\n'.join(out)


# ---- 1. One request helper; lost answers of writes are "unknown" ----

_RESP = r"""
function resp(status, body, redirected = false) {
    return {ok: status >= 200 && status < 300, status, redirected,
            json: async () => { if (body === undefined) throw new SyntaxError('Unexpected token <'); return body; }};
}
"""


@needs_node
def test_request_helper_reads_get_and_named_success_fields():
    src = _func(_read(PAGE), 'accountRequest')
    out = _node(src + _RESP, r"""
(async () => {
    const out = {calls: []};
    const run = async (answer, url, params, opts) => {
        global.fetch = async (u, init) => {
            out.calls.push([u, init.method, init.body ? String(init.body) : null,
                            (init.headers || {})['Content-Type'] || null]);
            return answer();
        };
        return accountRequest(url, params, opts);
    };
    out.status = await run(() => resp(200, {status: {juniper: null}}), '/accounts/1/reset_status', null,
                           {method: 'GET', expect: 'status'});
    out.link = await run(() => resp(200, {authorize_url: 'https://x'}), '/accounts/add', {action: 'start'},
                         {expect: 'authorize_url'});
    out.noLink = await run(() => resp(200, {}), '/accounts/add', {action: 'start'}, {expect: 'authorize_url'});
    out.claim = await run(() => resp(200, {ok: true, reset: true}), '/accounts/1/reset_limit',
                          {grant_id: 'g1'}, {unsure: 'whether the reset was used'});
    process.stdout.write(JSON.stringify(out));
})();
""")
    assert out['status'] == {'ok': True, 'data': {'status': {'juniper': None}}}
    assert out['link'] == {'ok': True, 'data': {'authorize_url': 'https://x'}}
    assert out['noLink']['ok'] is False
    assert out['claim'] == {'ok': True, 'data': {'ok': True, 'reset': True}}
    assert out['calls'][0] == ['/accounts/1/reset_status', 'GET', None, None]      # a read has no body
    assert out['calls'][1] == ['/accounts/add', 'POST', 'action=start', 'application/x-www-form-urlencoded']
    assert out['calls'][3] == ['/accounts/1/reset_limit', 'POST', 'grant_id=g1',
                               'application/x-www-form-urlencoded']


@needs_node
def test_a_write_whose_answer_is_lost_says_the_outcome_is_unknown():
    src = _func(_read(PAGE), 'accountRequest')
    out = _node(src + _RESP, r"""
const cases = {
    network: () => { throw new TypeError('Failed to fetch'); },
    bad502json: () => resp(502, {error: 'Could not reset the limit: reset claim failed: HTTPError: HTTP Error 503'}),
    html502: () => resp(502, undefined),
    html500: () => resp(500, undefined),
    unconfirmed: () => resp(200, {}),
    html200: () => resp(200, undefined),
    missing: () => resp(404, {error: 'No such account.'}),
    loginPage: () => resp(200, undefined, true),
    rateLimited: () => resp(502, {error: 'Anthropic is rate-limiting usage requests for this account. '
                                         + 'Wait a few minutes before trying again.', rate_limited: true}),
};
(async () => {
    const out = {};
    for (const [k, f] of Object.entries(cases)) {
        global.fetch = async () => f();
        out[k] = await accountRequest('/accounts/1/reset_limit', null, {unsure: 'whether the reset was used'});
    }
    process.stdout.write(JSON.stringify(out));
})();
""")
    unknown = "Couldn't confirm whether the reset was used ({}). Reload before retrying."
    assert out['network'] == {'ok': False, 'lost': True,
                              'error': unknown.format('no answer from the server')}
    for k, code in (('bad502json', 502), ('html502', 502), ('html500', 500),
                    ('unconfirmed', 200), ('html200', 200)):
        assert out[k] == {'ok': False, 'lost': True, 'error': unknown.format(f'HTTP {code}')}, k
    # Answers that prove nothing ran keep their own words.
    assert out['missing'] == {'ok': False, 'error': 'No such account.'}
    assert out['loginPage'] == {'ok': False,
                                'error': 'Your login has expired. Reload the page and log in again.'}
    # Anthropic refused a rate-limited claim: nothing was spent; the flag stops further sends.
    assert out['rateLimited'] == {'ok': False, 'rateLimited': True,
                                  'error': 'Anthropic is rate-limiting usage requests for this account. '
                                           'Wait a few minutes before trying again.'}
    for v in out.values():
        assert 'SyntaxError' not in v['error'] and 'TypeError' not in v['error']
        assert not v['error'].startswith('Error')


@needs_node
def test_a_read_keeps_the_servers_words_and_never_says_unknown():
    src = _func(_read(PAGE), 'accountRequest')
    out = _node(src + _RESP, r"""
(async () => {
    const out = {};
    global.fetch = async () => resp(502, {error: 'Could not read reset status: usage request failed'});
    out.api = await accountRequest('/accounts/1/reset_status', null, {method: 'GET', expect: 'status'});
    global.fetch = async () => resp(500, undefined);
    out.html = await accountRequest('/accounts/1/reset_status', null, {method: 'GET', expect: 'status'});
    global.fetch = async () => { throw new TypeError('Failed to fetch'); };
    out.net = await accountRequest('/accounts/1/reset_status', null, {method: 'GET', expect: 'status'});
    process.stdout.write(JSON.stringify(out));
})();
""")
    assert out['api'] == {'ok': False, 'error': 'Could not read reset status: usage request failed'}
    assert out['html'] == {'ok': False, 'error': 'The server answered HTTP 500.'}
    assert out['net'] == {'ok': False,
                          'error': 'Could not reach the server. Check the connection and try again.'}


def test_every_request_of_the_page_goes_through_the_helper():
    src = _read(PAGE)
    for name in ('startSession', 'resetLimit', 'startOAuth', 'completeOAuth'):
        fn = _func(src, name)
        assert 'accountRequest(' in fn, name
        assert 'fetch(' not in fn, name                 # no second, unchecked request path
        assert '.json()' not in fn, name
        assert "'Error: '" not in fn and '`Error ' not in fn, name
    # Outside the helper, the only fetch may be the usage readout's read of /api/accounts.
    script = src[src.index('<script>'):]
    helper = _func(src, 'accountRequest')
    rest = script.replace(helper, '')
    assert {m.group(0) for m in re.finditer(r'fetch\([^)]*\)', rest)} <= {"fetch('/api/accounts')"}


def test_writes_name_what_may_have_happened():
    src = _read(PAGE)
    assert "unsure: `whether the 5h window started for ${name}`" in _func(src, 'startSession')
    assert "unsure: `whether the reset was used on ${name}`" in _func(src, 'resetLimit')
    assert "unsure: 'whether the account was added'" in _func(src, 'completeOAuth')
    # Generate link and the status read only read or prepare: nothing to be unsure about.
    assert 'unsure' not in _func(src, 'startOAuth')
    status_read = _func(src, 'resetLimit')
    status_read = status_read[status_read.index('/reset_status'):]
    status_read = status_read[:status_read.index(');') + 2]
    assert "{method: 'GET', expect: 'status'}" in status_read


def _page_fns(*names):
    src = _read(PAGE)
    return '\n'.join(_func(src, n) for n in names)


_STUBS = r"""
const toasts = [];
global.showToast = (m, v, o) => { toasts.push([m, v]); return {}; };
global.dismissToast = () => {};
global.accLabel = () => 'Robert';
global.confirmDialog = async () => true;
let answers = [];
const requests = [];
global.accountRequest = async (url, params, opts) => { requests.push([url, params, opts || null]); return answers.shift(); };
"""


@needs_node
def test_start_5h_reports_unknown_outcomes_as_is_and_known_failures_with_the_account():
    out = _node(_page_fns('startSession') + _STUBS, r"""
(async () => {
    const out = {};
    answers = [{ok: false, lost: true, error: "Couldn't confirm whether the 5h window started for Robert (HTTP 502). Reload before retrying."}];
    await startSession(1);
    answers = [{ok: false, error: 'No such account.'}];
    await startSession(1);
    answers = [{ok: true, data: {ok: true, started: true, resets_at: null}}];
    await startSession(1);
    out.toasts = toasts; out.requests = requests;
    process.stdout.write(JSON.stringify(out));
})();
""")
    errs = [t for t in out['toasts'] if t[1] == 'err']
    assert errs == [
        ["Couldn't confirm whether the 5h window started for Robert (HTTP 502). Reload before retrying.", 'err'],
        ['Could not start a 5h window for Robert: No such account.', 'err'],
    ]
    assert out['toasts'][-1] == ['5h window started — reset time will appear after the next poll (~2 min).', 'ok']
    assert out['requests'][0] == ['/accounts/1/start_session', None,
                                  {'unsure': 'whether the 5h window started for Robert'}]


@needs_node
def test_limit_resets_report_failures_and_stop_after_a_rate_limit():
    page = _read(PAGE)
    src = '\n'.join([_consts(page, '_resetStatusCache', 'RESET_STATUS_TTL_MS', '_resetBlockedUntil',
                             'RESET_BLOCK_MS'),
                     _page_fns('noteResetRateLimit', 'groupResetGrants', 'resetLimit')])
    out = _node(src + _STUBS, r"""
const juniper = {status: {juniper: {available: true, eligible: true}, cedar: null, scoped_model: null}};
(async () => {
    const out = {};
    // The status read is rate-limited: say so, and send nothing more for this account.
    answers = [{ok: false, rateLimited: true, error: 'Anthropic is rate-limiting usage requests for this account. Wait a few minutes before trying again.'}];
    await resetLimit(1);
    out.blocked = _resetBlockedUntil.has(1);
    await resetLimit(1);
    out.afterBlock = requests.length;
    // The claim's answer is lost: the toast says the outcome is unknown, word for word.
    answers = [{ok: true, data: juniper},
               {ok: false, lost: true, error: "Couldn't confirm whether the reset was used on Robert (HTTP 502). Reload before retrying."}];
    await resetLimit(2);
    // A known refusal says that no reset was used.
    answers = [{ok: true, data: juniper}, {ok: false, error: 'No such account.'}];
    await resetLimit(3);
    out.toasts = toasts; out.requests = requests;
    process.stdout.write(JSON.stringify(out));
})();
""")
    assert out['blocked'] is True and out['afterBlock'] == 1
    errs = [t[0] for t in out['toasts'] if t[1] == 'err']
    assert errs == [
        'Anthropic is rate-limiting usage requests for this account. Wait a few minutes before trying again.',
        "Couldn't confirm whether the reset was used on Robert (HTTP 502). Reload before retrying.",
        'No reset was used on Robert: No such account.',
    ]
    infos = [t[0] for t in out['toasts'] if t[1] == 'info']
    assert len(infos) == 1 and infos[0].endswith('Nothing was sent.')     # the blocked second click
    assert out['requests'][1] == ['/accounts/2/reset_status', None, {'method': 'GET', 'expect': 'status'}]
    assert out['requests'][2] == ['/accounts/2/reset_limit', None,
                                  {'unsure': 'whether the reset was used on Robert'}]


_FAKE_DOM = r"""
class El {
    constructor(tag) { this.tagName = tag.toUpperCase(); this.children = []; this.attrs = {};
                       this.listeners = {}; this.className = ''; this.textContent = ''; this.hidden = false;
                       this.value = ''; this.dataset = {}; this.isConnected = true; this._html = '';
                       this.classList = {add: () => {}, remove: () => {}}; }
    set innerHTML(v) { this._html = v; if (v === '') this.children = []; }
    get innerHTML() { return this._html; }
    setAttribute(k, v) { this.attrs[k] = String(v); }
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
    append(...c) { this.children.push(...c); }
    appendChild(c) { this.children.push(c); return c; }
    addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); }
    remove() { this.isConnected = false; }
    scrollIntoView() {}
}
const byId = {};
global.document = {
    getElementById: id => (byId[id] = byId[id] || new El('div')),
    createElement: tag => new El(tag),
    querySelector: () => new El('section'),
};
global.requestAnimationFrame = fn => fn();
const timers = [];
global.setTimeout = (fn, ms) => { timers.push(ms); return timers.length; };
global.clearTimeout = () => {};
"""


@needs_node
def test_generate_link_and_add_account_surface_their_errors():
    out = _node(_page_fns('startOAuth', 'completeOAuth') + _FAKE_DOM + _STUBS + 'let authUrl = null;\n', r"""
(async () => {
    const out = {};
    document.getElementById('oauth-step2').hidden = true;
    answers = [{ok: false, error: 'TOKEN_ENCRYPTION_KEY is not set — tokens cannot be stored securely.'}];
    await startOAuth();
    out.step2HiddenAfterError = byId['oauth-step2'].hidden;
    answers = [{ok: true, data: {authorize_url: 'https://claude.ai/oauth/authorize?x=1'}}];
    await startOAuth();
    out.link = byId['auth-link'].href;
    document.getElementById('code-input').value = 'abc#st';
    document.getElementById('label-input').value = 'Work';
    answers = [{ok: false, error: 'Mismatched or missing state — start the authorization again.'}];
    await completeOAuth();
    answers = [{ok: false, lost: true, error: "Couldn't confirm whether the account was added (HTTP 502). Reload before retrying."}];
    await completeOAuth();
    out.toasts = toasts; out.requests = requests;
    process.stdout.write(JSON.stringify(out));
})();
""")
    errs = [t[0] for t in out['toasts'] if t[1] == 'err']
    assert errs == [
        "Couldn't generate the link: TOKEN_ENCRYPTION_KEY is not set — tokens cannot be stored securely.",
        "Couldn't add the account: Mismatched or missing state — start the authorization again.",
        "Couldn't confirm whether the account was added (HTTP 502). Reload before retrying.",
    ]
    assert out['step2HiddenAfterError'] is True       # a failed link never opens step 2
    assert out['link'] == 'https://claude.ai/oauth/authorize?x=1'
    assert out['requests'][0] == ['/accounts/add', {'action': 'start'}, {'expect': 'authorize_url'}]
    assert out['requests'][2] == ['/accounts/add', {'action': 'complete', 'code': 'abc#st', 'label': 'Work'},
                                  {'expect': 'id', 'unsure': 'whether the account was added'}]
    assert ['Adding account…', 'load'] in out['toasts']


@needs_node
def test_error_toasts_stay_until_dismissed_and_have_a_close_button():
    page = _read(PAGE)
    src = '\n'.join([_consts(page, 'TOAST_ICONS'), 'let _toastTimer = null;',
                     _func(page, 'showToast'), _func(page, 'dismissToast')])
    out = _node(_FAKE_DOM + src, r"""
const host = document.getElementById('toast-host');
const out = {};
const closeOf = t => t.children.find(c => c.className === 't-close') || null;
let t = showToast('Could not start a 5h window for Robert: No such account.', 'err');
out.errTimers = timers.slice(); timers.length = 0;
const close = closeOf(t);
out.errClose = close && {tag: close.tagName, type: close.type, label: close.getAttribute('aria-label'),
                         svgHidden: /aria-hidden="true"/.test(close.innerHTML)};
t = showToast('Renamed Robert to Bob.', 'ok');
out.okTimers = timers.slice(); timers.length = 0;
out.okClose = !!closeOf(t);
t = showToast('Checking reset availability…', 'load', {sticky: true});
out.loadTimers = timers.slice(); timers.length = 0;
out.loadClose = !!closeOf(t);
t = showToast('Refreshing the session of r@x.com — sign in to EXACTLY this account.', 'info', {sticky: true});
out.stickyInfoClose = !!closeOf(t);
// A click on the close button bubbles to the toast, which dismisses itself.
t = showToast('x', 'err');
timers.length = 0;
t.listeners.click.forEach(f => f());
out.dismissTimers = timers.slice();
process.stdout.write(JSON.stringify(out));
""")
    assert out['errTimers'] == []                     # no auto-dismiss for errors
    assert out['errClose'] == {'tag': 'BUTTON', 'type': 'button', 'label': 'Dismiss', 'svgHidden': True}
    assert out['okTimers'] == [4500] and out['okClose'] is False
    assert out['loadTimers'] == [] and out['loadClose'] is False      # replaced by the outcome
    assert out['stickyInfoClose'] is True
    assert out['dismissTimers'] == [300]              # dismissToast's fade-out fallback ran


def test_toast_close_button_is_styled_and_a_phone_touch_target():
    css = _read('static/style.css')
    rule = _rule(css, '.accounts-page .toast .t-close')
    assert 'background:none' in rule and 'cursor:pointer' in rule
    assert 'outline:2px solid var(--accent)' in _rule(css, '.accounts-page .toast .t-close:focus-visible')
    block = _phone_block(css, '/* Toast close button')
    tc = _rule(block, '.accounts-page .toast .t-close')
    assert 'min-width:44px' in tc and 'min-height:44px' in tc


# ---- 2. Tooltip-only text opens on keyboard focus or a tap ----

LONG_ERROR = ('usage request failed: HTTPError: HTTP Error 401: Unauthorized — token refresh failed: '
              'HTTP 400: invalid_grant (grant expired or revoked)')


def _chip(p, cls, row):
    return next(e for e in p.elements if cls in _cls(e) and _row_of(e) == str(row))


def test_collector_error_chip_is_focusable_and_holds_the_full_text():
    accounts = [dict(ACCOUNTS[0], last_error=LONG_ERROR)] + ACCOUNTS[1:]
    html, p = _render(accounts)
    chip = _chip(p, 'acc-error', 1)
    assert chip['attrs'].get('tabindex') == '0'
    assert chip['attrs'].get('title') == LONG_ERROR           # the mouse keeps its tooltip
    assert _text(chip).endswith(LONG_ERROR)                   # whole text in the chip, cut by CSS only
    assert '...' not in _text(chip)
    # Screen readers hear what the chip is; the glyph is decoration.
    assert '<span class="sr-only">Last poll error: </span>' in html
    assert '<span aria-hidden="true">⚠</span>' in html
    assert 'truncate(' not in _read(PAGE)


def test_grant_chip_carries_its_sentence_inside():
    _, p = _render()
    chip = _chip(p, 'acc-age', 1)
    assert chip['attrs'].get('tabindex') == '0'
    assert 'grants expire' in chip['attrs'].get('title', '')
    more = next(e for e in p.elements if 'chip-more' in _cls(e) and _row_of(e) == '1')
    assert chip in more['up']
    assert _text(chip).startswith('grant 3d')
    assert 'grants expire ~28 days after authorization' in _text(more)
    assert 'Refresh session' in _text(more)


def test_chips_open_on_focus_and_wrap_on_phones():
    css = _read('static/style.css')
    err = _rule(css, '.accounts-page .acc-error:focus')
    assert 'white-space:normal' in err and 'overflow:visible' in err and 'overflow-wrap:anywhere' in err
    assert 'outline' in _rule(css, '.accounts-page .acc-error:focus-visible')
    # The grant sentence is screen-reader text at rest and shown on focus.
    rest = _rule(css, '.accounts-page .acc-age .chip-more')
    assert 'clip:rect(0 0 0 0)' in rest and 'position:absolute' in rest
    shown = _rule(css, '.accounts-page .acc-age:focus .chip-more')
    assert 'position:static' in shown and 'clip:auto' in shown
    assert 'white-space:normal' in _rule(css, '.accounts-page .acc-age:focus')
    phone = _phone_block(css, '/* Open chips')
    assert 'max-width:100%' in _rule(phone, '.accounts-page .acc-age:focus')
    # No hover expansion: the mouse has the tooltip, and the row does not jump.
    assert '.acc-error:hover' not in css and '.acc-age:hover' not in css


def test_a_tap_focuses_the_chips():
    src = _read(PAGE)
    i = src.index("document.querySelectorAll('.acc-error, .acc-age').forEach(")
    wiring = src[i:src.index('});', i) + 3]
    assert "addEventListener('click', () => chip.focus())" in wiring
    assert "e.key === 'Escape'" in wiring and 'chip.blur()' in wiring


# ---- 3. Usage readout per active row ----

def _media_block(css, query):
    start = css.index('@media(' + query + '){')
    depth, i = 0, css.index('{', start)
    while True:
        if css[i] == '{':
            depth += 1
        elif css[i] == '}':
            depth -= 1
            if depth == 0:
                return css[start:i + 1]
        i += 1


def _readout_src():
    page = _read(PAGE)
    return '\n'.join([_read('static/dashboard-logic.js'),
                      _consts(page, 'USAGE_TIGHT_LEFT', 'USAGE_STALE_MIN'),
                      _func(page, 'usageSeverity'), _func(page, 'fmtUsageTime'),
                      _func(page, 'usageReadout'), _func(page, 'fillUsageReadout'),
                      _func(page, 'loadUsageReadouts')])


_NOW = r"""
const now = new Date(2026, 11, 2, 12, 0, 0);                  // Wed 2 Dec 2026, 12:00 local
const at = (h, m = 0, dayOffset = 0) => new Date(2026, 11, 2 + dayOffset, h, m, 0).toISOString();
const base = {id: 1, is_active: 1, last_reading_at: at(11, 57), model_remaining: null, model_name: null,
              session_remaining: 88, session_resets_at: at(14, 20),
              weekly_remaining: 60, weekly_resets_at: at(9, 0, 2)};
"""


@needs_node
def test_usage_readout_shows_used_and_the_next_reset_with_the_dashboard_colours():
    out = _node(_readout_src() + _NOW, r"""
const r = (o) => usageReadout(Object.assign({}, base, o), now);
process.stdout.write(JSON.stringify({
    normal: r({}),
    tight: r({session_remaining: 15, weekly_remaining: 0}),
    edges: [20, 20.5, 0.4, 0, -1, null].map(v => usageSeverity(v, at(14, 20), now)),
    noReading: r({session_remaining: null, session_resets_at: null}),
    resetDue: r({session_remaining: 5, session_resets_at: at(11, 50)}),
    idleWindow: r({session_remaining: 100, session_resets_at: null}),
    stale: r({last_reading_at: at(9, 58), session_remaining: 0}),
    never: r({last_reading_at: null, session_remaining: null, weekly_remaining: null,
              session_resets_at: null, weekly_resets_at: null}),
    model: r({model_remaining: 20, model_name: 'fable', model_resets_at: at(9, 0, 2)}),
}));
""")
    n = out['normal']
    assert n['parts'] == [{'text': '5h 12%', 'cls': 'ok'}, {'text': 'wk 40%', 'cls': 'ok'}]
    assert n['next'] == '14:20'
    assert n['lines'] == ['5-hour: 12% used, resets 14:20', 'Weekly: 40% used, resets Fri 4 Dec, 09:00',
                          'Last reading 3m ago']
    # Rose only when exhausted, amber when tight (<= 20% left), emerald otherwise.
    assert out['tight']['parts'] == [{'text': '5h 85%', 'cls': 'warning'},
                                     {'text': 'wk 100%', 'cls': 'critical'}]
    assert out['tight']['lines'][:2] == ['5-hour: 85% used (tight), resets 14:20',
                                         'Weekly: 100% used (limit reached), resets Fri 4 Dec, 09:00']
    assert out['edges'] == ['warning', 'ok', 'warning', 'critical', 'critical', 'none']
    # Grey without a current reading: none at all, a reset that is due, or an old reading.
    assert out['noReading']['parts'][0] == {'text': '5h —', 'cls': 'none'}
    assert out['noReading']['lines'][0] == '5-hour: no reading'
    assert out['noReading']['next'] == 'Fri 09:00'
    assert out['resetDue']['parts'][0] == {'text': '5h 95%', 'cls': 'none'}
    assert out['resetDue']['lines'][0] == '5-hour: 95% used, reset due'
    assert out['resetDue']['next'] == 'Fri 09:00'
    assert out['idleWindow']['parts'][0] == {'text': '5h 0%', 'cls': 'ok'}
    assert out['idleWindow']['lines'][0] == '5-hour: 0% used, no active window'
    assert [p['cls'] for p in out['stale']['parts']] == ['none', 'none']
    assert out['stale']['lines'][-1] == 'Last reading 2h ago (out of date)'
    assert out['never']['parts'] == [{'text': '5h —', 'cls': 'none'}, {'text': 'wk —', 'cls': 'none'}]
    assert out['never']['next'] is None and out['never']['lines'][-1] == 'No reading yet'
    # The per-model limit is detail: tooltip and screen readers, not the visible line.
    assert len(out['model']['parts']) == 2
    assert 'Fable: 80% used (tight), resets Fri 4 Dec, 09:00' in out['model']['lines']


_READOUT_DOM = r"""
class El {
    constructor(tag) { this.tagName = tag.toUpperCase(); this.children = []; this.attrs = {};
                       this.className = ''; this.textContent = ''; this.title = ''; this.dataset = {}; }
    setAttribute(k, v) { this.attrs[k] = String(v); }
    append(...c) { this.children.push(...c); }
    replaceChildren(...c) { this.children = c; }
}
const text = el => typeof el === 'string' ? el : (el.textContent || '') + el.children.map(text).join('');
const rows = ['1', '3'].map(id => { const e = new El('span'); e.dataset.id = id; return e; });
global.document = {querySelectorAll: () => rows, createElement: tag => new El(tag)};
"""


@needs_node
def test_usage_readouts_fill_from_api_accounts_and_stay_empty_on_failure():
    out = _node(_readout_src() + _NOW + _READOUT_DOM, r"""
(async () => {
    const out = {};
    const calls = [];
    global.fetch = async url => { calls.push(url); throw new TypeError('Failed to fetch'); };
    await loadUsageReadouts();
    out.afterNetwork = rows.map(e => e.children.length);
    global.fetch = async url => ({ok: true, json: async () => { throw new SyntaxError('login page'); }});
    await loadUsageReadouts();
    out.afterLoginPage = rows.map(e => e.children.length);
    global.fetch = async url => ({ok: false, status: 500, json: async () => ({})});
    await loadUsageReadouts();
    out.after500 = rows.map(e => e.children.length);
    global.fetch = async url => ({ok: true, json: async () => [
        Object.assign({}, base, {last_reading_at: new Date(Date.now() - 60000).toISOString(),
                                 session_resets_at: new Date(Date.now() + 2 * 3600e3).toISOString(),
                                 weekly_resets_at: new Date(Date.now() + 50 * 3600e3).toISOString()}),
        {id: 2, is_active: 0}]});
    await loadUsageReadouts();
    const r1 = rows[0];
    out.calls = calls;
    out.row3 = rows[1].children.length;
    out.vis = {cls: r1.children[0].className, hidden: r1.children[0].attrs['aria-hidden'],
               text: text(r1.children[0]),
               vals: r1.children[0].children.filter(c => c.className.startsWith('u-val')).map(c => c.className)};
    out.sr = {cls: r1.children[1].className, text: r1.children[1].textContent};
    out.title = r1.title;
    process.stdout.write(JSON.stringify(out));
})();
""")
    assert out['calls'] == ['/api/accounts']
    assert out['afterNetwork'] == [0, 0] and out['afterLoginPage'] == [0, 0] and out['after500'] == [0, 0]
    assert out['row3'] == 0                       # no data for that row: left empty
    assert out['vis']['cls'] == 'u-vis' and out['vis']['hidden'] == 'true'
    assert out['vis']['text'].startswith('5h 12% · wk 40% · ↻ ')
    assert out['vis']['vals'] == ['u-val ok', 'u-val ok']
    assert out['sr']['cls'] == 'sr-only'
    assert out['sr']['text'].startswith('Usage: 5-hour: 12% used, resets ')
    assert out['title'].split('\n')[0].startswith('5-hour: 12% used, resets ')
    assert out['title'].split('\n')[-1] == 'Last reading 1m ago'


def test_active_rows_get_a_readout_slot_before_their_actions():
    html, p = _render()
    slots = {_row_of(e): e['attrs'] for e in p.elements if 'acc-usage' in _cls(e)}
    assert set(slots) == {'1', '3'}                         # active rows only
    assert slots['1'].get('data-id') == '1'
    row = html[html.index('data-id="1"'):html.index('data-id="2"')]
    assert re.search(r'<span class="acc-usage" data-id="1"></span>\s*<span class="acc-actions">', row)


def test_readout_loads_after_the_page_without_blocking_it():
    src = _read(PAGE)
    tag = re.search(r'<script src="\{\{ url_for\(\'static\', filename=\'dashboard-logic\.js\'\) \}\}'
                    r'\?v=\{\{ version \}\}"([^>]*)></script>', src)
    assert tag and 'defer' in tag.group(1)
    assert "document.addEventListener('DOMContentLoaded', loadUsageReadouts);" in src
    fn = _func(src, 'loadUsageReadouts')
    assert "fetch('/api/accounts')" in fn and 'catch' in fn
    assert "typeof parseTs !== 'function'" in fn             # no helpers loaded: no request either


def test_readout_is_a_wide_screen_line_and_screen_reader_text_elsewhere():
    css = _read('static/style.css')
    rest = _rule(css, '.accounts-page .acc-usage')
    assert 'position:absolute' in rest and 'clip:rect(0 0 0 0)' in rest and 'white-space:nowrap' in rest
    wide = _media_block(css, 'min-width:1000px')
    shown = _rule(wide, '.accounts-page .acc-usage')
    for decl in ('position:static', 'clip:auto', 'margin:0 0 0 auto', 'min-width:0',
                 'text-overflow:ellipsis', 'font-family:var(--mono)', 'font-variant-numeric:tabular-nums'):
        assert decl in shown, decl
    assert 'margin-left:0' in _rule(wide, '.accounts-page .acc-usage+.acc-actions')
    for cls, token in (('ok', '--ok'), ('warning', '--warn'), ('critical', '--crit')):
        assert f'color:var({token})' in _rule(css, f'.accounts-page .acc-usage .u-val.{cls}')
    assert 'color:var(--mid)' in _rule(css, '.accounts-page .acc-usage .u-val')


@needs_node
def test_the_rendered_page_script_parses(tmp_path):
    import subprocess
    from test_accounts_critique import NODE
    html, _ = _render()
    script = html[html.index('<script>') + len('<script>'):html.rindex('</script>')]
    f = tmp_path / 'page.js'
    f.write_text(script, encoding='utf-8')
    r = subprocess.run([NODE, '--check', str(f)], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr


# ---- 4. Safe defaults: Auto 5h confirm starts on Cancel; menu order ----

def test_turning_on_auto_5h_starts_on_cancel():
    fn = _func(_read(PAGE), 'toggleAuto')
    assert "title: 'Turn on Auto 5h?'" in fn
    assert "confirmLabel: 'Turn on', cancelLabel: 'Cancel', defaultFocus: 'cancel'" in fn


def test_row_menu_reads_rename_disable_delete():
    _, p = _render()
    assert _row_buttons(p, 1, 'acc-menu') == ['Rename…', 'Disable', 'Delete…']
    assert _row_buttons(p, 3, 'acc-menu') == ['Rename…', 'Disable', 'Delete…']
    # A disabled row keeps Enable as a visible button; its menu is Rename, Delete.
    assert _row_buttons(p, 2, 'acc-menu') == ['Rename…', 'Delete…']
    assert 'Enable' in _row_buttons(p, 2, 'acc-actions')
