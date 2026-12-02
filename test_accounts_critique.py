"""Accounts page critique fixes (2026-12-02).

Source and rendered-page checks for templates/accounts.html and its rules in
static/style.css: safe confirm dialogs that name the account, the per-row
"More actions" menu, accessibility hooks and visible outcomes of every op.
The pure request/flash helpers of the page script run under node.
"""
import os
import re

os.environ.setdefault('ALLOW_DEFAULT_CREDENTIALS', '1')

BASE = os.path.dirname(os.path.abspath(__file__))


def _read(rel):
    with open(os.path.join(BASE, rel), encoding='utf-8') as f:
        return f.read()


def _func(src, name):
    """Source of one top-level function of the page script (from its
    declaration to the first line that is a lone closing brace)."""
    m = re.search(r'^(?:async )?function ' + re.escape(name) + r'\(', src, re.M)
    assert m, name
    end = src.index('\n}\n', m.start())
    return src[m.start():end + 2]


# ---- 1. Safe confirms: Cancel has the focus, the title names the account ----

def test_confirm_dialog_can_focus_cancel_and_defaults_to_confirm():
    fn = _func(_read('templates/accounts.html'), 'confirmDialog')
    assert "defaultFocus = 'confirm'" in fn            # today's behaviour stays the default
    assert "const startBtn = defaultFocus === 'cancel' ? cancelBtn : confirmBtn;" in fn
    assert 'startBtn.focus();' in fn
    # Tab from outside the dialog lands on the same safe button.
    assert '{ startBtn.focus(); return; }' in fn


def test_account_name_comes_from_the_row_not_from_inlined_js():
    src = _read('templates/accounts.html')
    assert 'id="acc-name-{{ a.id }}"' in src
    fn = _func(src, 'accLabel')
    assert 'getElementById(`acc-name-${id}`)' in fn
    assert '.textContent' in fn


def test_start_5h_confirm_names_the_account_and_focuses_cancel():
    fn = _func(_read('templates/accounts.html'), 'startSession')
    assert 'const name = accLabel(id);' in fn
    assert 'title: `Start a fresh 5h window for ${name}?`' in fn
    assert "defaultFocus: 'cancel'" in fn


def test_delete_confirm_names_the_account_and_focuses_cancel():
    fn = _func(_read('templates/accounts.html'), 'delAcc')
    assert 'title: `Delete ${name}?`' in fn
    assert "defaultFocus: 'cancel'" in fn
    assert 'danger: true' in fn


def test_use_reset_confirms_name_the_account_and_focus_cancel():
    fn = _func(_read('templates/accounts.html'), 'resetLimit')
    assert 'const name = accLabel(id);' in fn
    assert 'title: `Use ${resetName(g)} on ${name}?`' in fn
    assert 'title: `Use a limit reset on ${name}?`' in fn       # the no-grant (juniper) path
    # Both "Use reset" confirmations start on Cancel; the picker already does.
    assert fn.count("confirmLabel: 'Use reset', cancelLabel: 'Cancel', defaultFocus: 'cancel'") == 2
    picker = _func(_read('templates/accounts.html'), 'chooseDialog')
    assert 'cancelBtn.focus();' in picker


# ---- rendered page helpers ----

from html.parser import HTMLParser          # noqa: E402

_VOID = {'input', 'br', 'img', 'meta', 'link', 'hr', 'source', 'wbr'}


class _Page(HTMLParser):
    """Every element with its ancestors and its visible text. Text inside
    .sr-only or [hidden] elements is left out, except a closed menu's items."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.buttons, self.elements = [], [], []

    def handle_starttag(self, tag, attrs):
        node = {'tag': tag, 'attrs': dict(attrs), 'text': '', 'up': list(self.stack)}
        self.elements.append(node)
        if tag == 'button':
            self.buttons.append(node)
        if tag not in _VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.elements.append({'tag': tag, 'attrs': dict(attrs), 'text': '', 'up': list(self.stack)})

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i]['tag'] == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        if any(('hidden' in n['attrs'] and n['attrs'].get('role') != 'menu')
               or 'sr-only' in (n['attrs'].get('class') or '').split()
               for n in self.stack):
            return
        for n in self.stack:
            n['text'] += data


def _cls(node):
    return (node['attrs'].get('class') or '').split()


def _within(node, cls):
    return any(cls in _cls(n) for n in node['up'])


def _row_of(node):
    for n in node['up']:
        if 'account-row' in _cls(n):
            return n['attrs']['data-id']
    return None


def _text(node):
    return ' '.join(node['text'].split())


ACCOUNTS = [
    {'id': 1, 'label': 'Robert', 'email': 'r@x.com', 'account_type': 'team', 'is_active': 1,
     'needs_reauth': False, 'last_error': None, 'grant_age_days': 3},
    {'id': 2, 'label': 'Kasia', 'email': 'k@x.com', 'account_type': 'max', 'is_active': 0,
     'needs_reauth': False, 'last_error': None, 'grant_age_days': 26},
    {'id': 3, 'label': 'Ola', 'email': 'o@x.com', 'account_type': 'team', 'is_active': 1,
     'needs_reauth': True, 'auth_failures': 3, 'last_error': 'invalid_grant', 'grant_age_days': None},
]


def _render(accounts=ACCOUNTS):
    import app as app_module
    from flask import render_template
    with app_module.app.test_request_context('/accounts'):
        html = render_template('accounts.html', version='x', accounts=accounts)
    p = _Page()
    p.feed(html)
    return html, p


def _row_buttons(p, row_id, container):
    return [_text(b) for b in p.buttons if _row_of(b) == str(row_id) and _within(b, container)]


# ---- 2 + 3. Grouping: four visible actions, the rest in a per-row menu ----

def test_active_row_shows_the_four_actions_in_a_fixed_order():
    _, p = _render()
    assert _row_buttons(p, 1, 'acc-actions') == ['Start 5h…', 'Auto 5h: off', 'Limit resets…',
                                                  'Refresh session']
    assert _row_buttons(p, 3, 'acc-actions') == _row_buttons(p, 1, 'acc-actions')


def test_disabled_row_shows_refresh_session_and_enable():
    _, p = _render()
    assert _row_buttons(p, 2, 'acc-actions') == ['Refresh session', 'Enable']


def test_menu_holds_disable_rename_delete_with_delete_last():
    _, p = _render()
    assert _row_buttons(p, 1, 'acc-menu') == ['Rename…', 'Disable', 'Delete…']
    assert _row_buttons(p, 2, 'acc-menu') == ['Rename…', 'Delete…']
    for row in ('1', '2', '3'):
        items = [b for b in p.buttons if _row_of(b) == row and _within(b, 'acc-menu')]
        assert 'danger' in _cls(items[-1])
        for b in items:
            assert b['attrs'].get('role') == 'menuitem'
            assert b['attrs'].get('tabindex') == '-1'
            assert b['attrs'].get('type') == 'button'


def test_no_disable_rename_or_delete_button_outside_the_menu():
    _, p = _render()
    for b in p.buttons:
        if _row_of(b) and not _within(b, 'acc-menu'):
            assert _text(b).rstrip('…') not in ('Disable', 'Rename', 'Delete'), _text(b)


def test_menu_button_is_an_accessible_menu_button():
    html, p = _render()
    for row in ('1', '2', '3'):
        btns = [b for b in p.buttons if _row_of(b) == row and 'acc-more-btn' in _cls(b)]
        assert len(btns) == 1
        a = btns[0]['attrs']
        assert a['type'] == 'button'
        assert a['aria-haspopup'] == 'menu'
        assert a['aria-expanded'] == 'false'
        assert a['aria-controls'] == f'acc-menu-{row}'
        assert a['aria-label'] == 'More actions'
        menu = [e for e in p.elements if e['attrs'].get('id') == f'acc-menu-{row}']
        assert len(menu) == 1
        assert menu[0]['attrs'].get('role') == 'menu'
        assert 'hidden' in menu[0]['attrs']
        assert _within(menu[0], 'acc-more')
    # The menu sits after the visible actions, last in the row (desktop order = tab order).
    row = html[html.index('data-id="1"'):html.index('data-id="2"')]
    assert row.index('class="acc-actions"') < row.index('class="acc-more"')


def test_menu_script_opens_closes_and_returns_focus():
    src = _read('templates/accounts.html')
    open_fn, close_fn = _func(src, 'openMenu'), _func(src, 'closeMenu')
    assert "setAttribute('aria-expanded', 'true')" in open_fn
    assert 'menu.hidden = false' in open_fn
    assert "setAttribute('aria-expanded', 'false')" in close_fn
    assert 'if (returnFocus) btn.focus();' in close_fn
    wire = _func(src, 'wireMenu')
    assert "e.key === 'Escape'" in wire and 'closeMenu(btn, true)' in wire
    for key in ('ArrowDown', 'ArrowUp', 'Home', 'End'):
        assert f"'{key}'" in wire
    # Picking an item closes the menu first, so a dialog returns focus to the button.
    pick = wire[wire.index("menu.addEventListener('click'"):]
    assert pick.index('closeMenu(btn, true)') < pick.index('runMenuAction(')
    # A click anywhere else closes an open menu.
    assert "document.addEventListener('click'" in src
    assert "closest('.acc-more')" in src


def test_menu_actions_keep_their_safeguards():
    fn = _func(_read('templates/accounts.html'), 'runMenuAction')
    assert 'delAcc(id)' in fn                 # Delete still goes through its confirm dialog
    assert 'renameAcc(id)' in fn
    assert "op(id, action)" in fn


def _rule(css, selector):
    m = re.search(r'(?:^|[}\s])' + re.escape(selector) + r'\{([^}]*)\}', css)
    assert m, selector
    return m.group(1)


def test_delete_is_rose_at_rest_with_a_rose_hover_fill():
    css = _read('static/style.css')
    assert 'color:var(--crit)' in _rule(css, '.acc-menu button.danger')
    hover = _rule(css, '.acc-menu button.danger:hover,.acc-menu button.danger:focus-visible')
    # Rose on its own fill stays AA: 4.56:1 at .10 (it would be 4.46:1 at .12).
    assert 'background:rgba(244,63,94,.1)' in hover


def test_menu_floats_and_hides():
    css = _read('static/style.css')
    menu = _rule(css, '.acc-menu')
    assert 'position:absolute' in menu and 'box-shadow:0 4px 16px rgba(0,0,0,.4)' in menu
    assert 'display:none' in _rule(css, '.acc-menu[hidden]')
    assert 'position:relative' in _rule(css, '.acc-more')


def _phone_block(css, first_rule):
    start = css.index('@media(max-width:600px){\n  ' + first_rule)
    depth, i = 0, css.index('{', start)
    while True:
        if css[i] == '{':
            depth += 1
        elif css[i] == '}':
            depth -= 1
            if depth == 0:
                return css[start:i + 1]
        i += 1


def test_phone_row_puts_more_top_right_and_actions_in_one_row():
    css = _read('static/style.css')
    phone = _phone_block(css, '/* Fixed grid')
    assert 'grid-template-columns:auto minmax(0,1fr) auto auto' in _rule(phone, '.account-row')
    more = _rule(phone, '.acc-more')
    assert 'grid-row:1' in more and 'grid-column:4' in more
    assert 'grid-template-columns:repeat(4,minmax(0,1fr))' in _rule(phone, '.acc-actions')
    # Disabled rows: Refresh session and Enable share the row half and half.
    assert 'grid-column:span 2' in _rule(phone, '.account-row.is-off .acc-actions button')


def test_disabled_rows_carry_is_off():
    html, _ = _render()
    assert '<div class="account-row is-off" data-id="2">' in html
    assert '<div class="account-row" data-id="1">' in html


# ---- 4. Accessibility ----

def test_status_dot_has_a_name_and_a_tooltip():
    _, p = _render()
    dots = {_row_of(e): e['attrs'] for e in p.elements if 'acc-dot' in _cls(e)}
    for row, word in (('1', 'Active'), ('2', 'Disabled'), ('3', 'Re-auth required')):
        assert dots[row].get('role') == 'img'
        assert dots[row].get('aria-label') == word
        assert dots[row].get('title') == word


def test_grant_chip_is_keyboard_focusable():
    _, p = _render()
    chips = [e for e in p.elements if 'acc-age' in _cls(e)]
    assert len(chips) == 2                    # rows with a known grant age
    for chip in chips:
        assert chip['attrs'].get('tabindex') == '0'
        assert 'grants expire' in chip['attrs'].get('title', '')
    css = _read('static/style.css')
    assert 'outline' in _rule(css, '.acc-age:focus-visible')


def test_every_row_button_carries_the_account_name():
    _, p = _render()
    row_buttons = [b for b in p.buttons if _row_of(b)]
    assert len(row_buttons) == (4 + 1 + 3) + (2 + 1 + 2) + (4 + 1 + 3)   # actions, menu button, items
    for b in row_buttons:
        ids = b['attrs'].get('aria-describedby', '').split()
        assert f'acc-name-{_row_of(b)}' in ids, _text(b)
    names = {e['attrs']['id']: _text(e) for e in p.elements
             if e['attrs'].get('id', '').startswith('acc-name-')}
    assert names == {'acc-name-1': 'Robert', 'acc-name-2': 'Kasia', 'acc-name-3': 'Ola'}


def test_auto_toggle_keeps_its_state_sentence_for_screen_readers():
    _, p = _render()
    toggle = next(b for b in p.buttons if _row_of(b) == '1' and 'auto-toggle' in _cls(b))
    assert toggle['attrs']['aria-describedby'].split() == ['acc-name-1', 'acc-auto-tip-1']
    tip = next(e for e in p.elements if e['attrs'].get('id') == 'acc-auto-tip-1')
    assert 'hidden' in tip['attrs']
    src = _read('templates/accounts.html')
    assert '<span id="acc-auto-tip-{{ a.id }}" hidden>{{ auto_title }}</span>' in src
    # The local-time rewrite of the tooltip updates the same sentence.
    loop = src[src.index(".auto-toggle[data-auto-at]').forEach"):]
    loop = loop[:loop.index('});') + 3]
    assert 'getElementById(`acc-auto-tip-${btn.dataset.id}`)' in loop
    assert 'tip.textContent = btn.title' in loop


def test_menu_is_named_by_its_button_and_the_account():
    _, p = _render()
    menu = next(e for e in p.elements if e['attrs'].get('id') == 'acc-menu-1')
    assert menu['attrs'].get('aria-labelledby') == 'acc-more-1 acc-name-1'
    btn = next(b for b in p.buttons if 'acc-more-btn' in _cls(b) and _row_of(b) == '1')
    assert btn['attrs'].get('id') == 'acc-more-1'


def test_section_labels_are_headings_that_name_their_sections():
    html, _ = _render()
    assert '<p class="section-label"' not in html
    assert '<h2 class="section-label" id="accounts-heading">Connected accounts</h2>' in html
    assert '<h2 class="section-label" id="add-heading">Add account</h2>' in html
    assert 'id="accounts-list" aria-labelledby="accounts-heading"' in html
    assert 'class="accounts-panel add-account" aria-labelledby="add-heading"' in html


def test_oauth_inputs_have_real_labels():
    html, p = _render()
    labels = {e['attrs'].get('for'): _text(e) for e in p.elements if e['tag'] == 'label'}
    assert labels['code-input'] == ''         # visually hidden: text lives in .sr-only
    assert '<label class="sr-only" for="code-input">Authorization code (code#state)</label>' in html
    assert '<label class="sr-only" for="label-input">Account label (optional)</label>' in html


def test_page_scope_class_is_on_the_body():
    html, _ = _render()
    assert '<body class="accounts-page">' in html
    dash = _read('templates/dashboard.html')
    assert 'accounts-page' not in dash


def test_phone_touch_targets_are_44px_on_the_accounts_page_only():
    css = _read('static/style.css')
    block = _phone_block(css, '/* Accounts page only')
    rule = _rule(block, '.accounts-page :is(.btn-refresh,.btn-logout,.btn-ghost,.acc-actions button,'
                        '.acc-more-btn,.acc-menu button,.modal-actions button,.modal-choice)')
    assert 'min-height:44px' in rule
    assert 'min-width:44px' in _rule(block, '.accounts-page .acc-more-btn')
    # Every selector in the block is scoped to this page: the dashboard keeps its own rules.
    for sel in re.findall(r'([^{}]+)\{[^{}]*\}', block[block.index('{') + 1:]):
        sel = re.sub(r'/\*.*?\*/', '', sel, flags=re.S).strip()
        for part in re.split(r',(?![^()]*\))', sel):
            assert part.strip().startswith('.accounts-page'), part


def test_accounts_page_has_themed_focus_rings():
    css = _read('static/style.css')
    rule = _rule(css, '.accounts-page :is(.btn-refresh,.btn-logout,.btn-ghost,.acc-actions button,'
                      '.acc-more-btn):focus-visible')
    assert 'outline:2px solid var(--accent)' in rule


# ---- 5. Visible outcomes ----

import json                                 # noqa: E402
import shutil                               # noqa: E402
import subprocess                           # noqa: E402

import pytest                               # noqa: E402

NODE = shutil.which('node')
needs_node = pytest.mark.skipif(NODE is None, reason='node is not installed')


def _node(src, script):
    r = subprocess.run([NODE, '-e', src + '\n' + script], capture_output=True, text=True,
                       timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@needs_node
def test_account_request_reads_success_and_every_kind_of_failure():
    src = _func(_read('templates/accounts.html'), 'accountRequest')
    out = _node(src, r"""
function resp(status, body, redirected = false) {
    return {ok: status >= 200 && status < 300, status, redirected,
            json: async () => { if (body === undefined) throw new SyntaxError('not JSON'); return body; }};
}
const cases = {
    ok: () => resp(200, {ok: true}),
    badLabel: () => resp(400, {error: 'Empty label.'}),
    missing: () => resp(404, {error: 'No such account.'}),
    html500: () => resp(500, undefined),
    loginPage: () => resp(200, undefined, true),
    unconfirmed: () => resp(200, {}),
    network: () => { throw new TypeError('Failed to fetch'); },
};
(async () => {
    const out = {calls: []};
    for (const [k, f] of Object.entries(cases)) {
        global.fetch = async (url, init) => {
            out.calls.push([url, init.method, init.body ? String(init.body) : null]);
            return f();
        };
        out[k] = await accountRequest('/accounts/1/rename', k === 'ok' ? {label: 'New name'} : undefined);
    }
    process.stdout.write(JSON.stringify(out));
})();
""")
    assert out['ok'] == {'ok': True, 'data': {'ok': True}}
    assert out['badLabel'] == {'ok': False, 'error': 'Empty label.'}       # the server's message
    assert out['missing'] == {'ok': False, 'error': 'No such account.'}
    assert out['html500'] == {'ok': False, 'error': 'The server answered HTTP 500.'}
    assert out['loginPage'] == {'ok': False,
                                'error': 'Your login has expired. Reload the page and log in again.'}
    assert out['unconfirmed'] == {'ok': False, 'error': 'The server did not confirm the change. '
                                                        'Reload the page to check.'}
    assert out['network'] == {'ok': False,
                              'error': 'Could not reach the server. Check the connection and try again.'}
    assert out['calls'][0] == ['/accounts/1/rename', 'POST', 'label=New+name']
    assert out['calls'][1] == ['/accounts/1/rename', 'POST', None]
    for k in ('badLabel', 'missing', 'html500', 'loginPage', 'unconfirmed', 'network'):
        assert not out[k]['error'].startswith('Error')


@needs_node
def test_success_toast_survives_the_reload_once():
    page = _read('templates/accounts.html')
    key = re.search(r"^const FLASH_KEY = '[^']+';$", page, re.M).group(0)
    src = '\n'.join([key, _func(page, 'reloadWithToast'), _func(page, 'takeFlash')])
    out = _node(src, r"""
const store = {}, toasts = [];
let reloads = 0;
global.sessionStorage = {getItem: k => (k in store ? store[k] : null),
                         setItem: (k, v) => { store[k] = String(v); },
                         removeItem: k => { delete store[k]; }};
global.location = {reload: () => { reloads++; }};
global.showToast = (m, v) => toasts.push([m, v]);
const out = {};
reloadWithToast('Robert disabled.');
out.reloads = reloads; out.toastsBefore = toasts.length;
out.first = takeFlash(); out.second = takeFlash();
// No storage (private mode, blocked site data): toast now, reload a moment later.
global.sessionStorage = {getItem: () => { throw new Error('denied'); },
                         setItem: () => { throw new Error('denied'); },
                         removeItem: () => { throw new Error('denied'); }};
global.setTimeout = (fn, ms) => { out.delay = ms; fn(); };
reloadWithToast('Kasia enabled.');
out.toasts = toasts; out.reloads2 = reloads; out.takeWithoutStorage = takeFlash();
process.stdout.write(JSON.stringify(out));
""")
    assert out['reloads'] == 1 and out['toastsBefore'] == 0
    assert out['first'] == 'Robert disabled.' and out['second'] is None   # shown once
    assert out['toasts'] == [['Kasia enabled.', 'ok']]
    assert out['delay'] >= 1000 and out['reloads2'] == 2
    assert out['takeWithoutStorage'] is None


def test_flash_is_shown_once_after_load():
    src = _read('templates/accounts.html')
    assert 'const flash = takeFlash();' in src
    assert "if (flash) showToast(flash, 'ok');" in src


def test_ops_check_the_answer_and_report_both_outcomes():
    src = _read('templates/accounts.html')
    for name in ('op', 'delAcc', 'renameAcc', 'toggleAuto'):
        fn = _func(src, name)
        assert 'accountRequest(' in fn, name
        assert "'Error: '" not in fn, name
        assert 'location.reload()' not in fn, name           # reloads go through reloadWithToast
        assert re.search(r"if \(!res\.ok\) \{ showToast\(`[^`]*\$\{res\.error\}`, 'err'\); return; \}", fn), name
    assert 'reloadWithToast(' in _func(src, 'op')
    assert 'reloadWithToast(`${name} deleted.' in _func(src, 'delAcc')
    toggle = _func(src, 'toggleAuto')
    assert 'reloadWithToast(turnOn' in toggle
    assert 'Auto 5h turned on for ${name}.' in toggle and 'Auto 5h turned off for ${name}.' in toggle


def test_rename_updates_the_row_in_place():
    fn = _func(_read('templates/accounts.html'), 'renameAcc')
    assert 'title: `Rename ${current}`' in fn
    assert "getElementById(`acc-name-${id}`).textContent = trimmed;" in fn
    # A later Refresh session pre-fills the new label, not the old one.
    assert 'dataset.label = trimmed' in fn
    assert "showToast(`Renamed ${current} to ${trimmed}.`, 'ok');" in fn
    assert "'The name cannot be empty. Nothing was changed.'" in fn


def test_op_routes_answer_with_ok_json(tmp_path, monkeypatch):
    """The contract the page relies on: {ok: true} on success, {error} otherwise."""
    from cryptography.fernet import Fernet
    import app as app_module
    import config
    import crypto_util
    from database import UsageDatabase
    monkeypatch.setattr(config, 'TOKEN_ENCRYPTION_KEY', Fernet.generate_key().decode())
    crypto_util._reset_cache()
    db = UsageDatabase(str(tmp_path / 'ops.db'))
    monkeypatch.setattr(app_module, '_db', db)
    app_module.app.config.update(TESTING=True)
    c = app_module.app.test_client()
    with c.session_transaction() as sess:
        sess['logged_in'] = True
    try:
        a = db.add_or_update_account(label='a', email='a@x.com', account_type='max',
                                     access_token='AT', refresh_token='RT', expires_at=9_999_999_999_999)
        for op in ('disable', 'enable'):
            r = c.post(f'/accounts/{a}/{op}')
            assert r.status_code == 200 and r.get_json() == {'ok': True}
        r = c.post(f'/accounts/{a}/rename', data={'label': 'New'})
        assert r.status_code == 200 and r.get_json() == {'ok': True}
        r = c.post(f'/accounts/{a}/rename', data={'label': '  '})
        assert r.status_code == 400 and r.get_json() == {'error': 'Empty label.'}
        r = c.post(f'/accounts/{a}/delete')
        assert r.status_code == 200 and r.get_json() == {'ok': True}
    finally:
        db.close()


# ---- minor: --warn token, "…" on buttons that open a dialog ----

def test_warn_chips_use_the_warn_token():
    css = _read('static/style.css')
    assert 'rgba(251,191,36' not in css
    assert 'border-color:color-mix(in srgb,var(--warn) 35%,transparent)' in _rule(css, '.acc-age.warn')
    assert 'border-color:color-mix(in srgb,var(--warn) 35%,transparent)' in _rule(css, '.acc-auto')


def test_only_buttons_that_open_a_dialog_end_with_an_ellipsis():
    _, p = _render()
    labels = {_text(b) for b in p.buttons if _row_of(b)}
    assert {l for l in labels if l.endswith('…')} == {'Start 5h…', 'Limit resets…', 'Rename…', 'Delete…'}
    # Commit buttons inside the dialogs keep their plain verbs.
    src = _read('templates/accounts.html')
    assert "confirmLabel: 'Start 5h', cancelLabel: 'Cancel'" in src
    assert "confirmLabel: 'Delete', cancelLabel: 'Cancel'" in src


def test_row_menu_closes_when_focus_leaves_its_items_even_to_its_button():
    """Greptile on PR #5: Shift+Tab from the first item lands on the "⋯" button,
    which shares the menu's parent, so the old parent-contains check kept the menu
    open with aria-expanded="true". The menu must close whenever focus leaves its
    own items (normal focus movement is not prevented)."""
    import os
    src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            'templates/accounts.html'), encoding='utf-8').read()
    handler = src[src.index("menu.addEventListener('focusout'"):]
    handler = handler[:handler.index('});') + 3]
    assert 'menu.contains(e.relatedTarget)) return' in handler
    assert 'btn.parentElement.contains' not in handler
    assert 'preventDefault' not in handler


def test_row_menu_second_click_on_its_button_closes_it():
    """Greptile on PR #5: mouse-down moves focus from an item to the "⋯" button
    before the click, so focusout closed the menu and the click reopened it.
    A press on the button must leave the toggle to the click handler, while
    Shift+Tab onto the button (no press) still closes the menu."""
    import os
    src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            'templates/accounts.html'), encoding='utf-8').read()
    wire = src[src.index('function wireMenu(btn)'):]
    wire = wire[:wire.index("document.querySelectorAll('.acc-more-btn').forEach(wireMenu);")]
    assert "btn.addEventListener('pointerdown'" in wire
    assert 'e.relatedTarget === btn && pressing' in wire
    assert 'menu.contains(e.relatedTarget)) return' in wire
