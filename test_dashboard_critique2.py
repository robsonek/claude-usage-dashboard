"""Markup, style and script markers for dashboard critique round 2 (2026-12-02).

The pure logic is tested under node in test_dashboard_logic.py; these checks
pin how the page wires it: one severity function for every limit colour,
honest chart ranges and gaps, the account grid, the Runs out row, Even pace
wording, focus restore and the History header controls.
"""
import os
import re

os.environ.setdefault('ALLOW_DEFAULT_CREDENTIALS', '1')

import pytest

import app as app_module

BASE = os.path.dirname(os.path.abspath(__file__))


def _read(rel):
    with open(os.path.join(BASE, rel), encoding='utf-8') as f:
        return f.read()


@pytest.fixture(scope='module')
def page():
    c = app_module.app.test_client()
    with c.session_transaction() as sess:
        sess['logged_in'] = True
    r = c.get('/')
    assert r.status_code == 200
    return r.get_data(as_text=True)


@pytest.fixture(scope='module')
def js():
    return _read('static/dashboard.js')


@pytest.fixture(scope='module')
def css():
    return _read('static/style.css')


def _rule(css, selector):
    m = re.search(re.escape(selector) + r'\{([^}]*)\}', css)
    assert m, selector
    return m.group(1)


# 1. Colour
def test_every_limit_colour_comes_from_one_severity_function(js):
    assert 'meterClass' not in js and 'levelClass' not in js
    assert js.count('limitSeverity(') >= 1                  # account meters
    assert 'limitVerdict(' in js                             # limit cards (cls = limitSeverity)
    assert 'blockingLimit(' in js                            # same blocked rule on both


def test_blocked_account_dims_only_the_other_meters(js, css):
    assert "row.classList.add('is-dimmed')" in js
    assert '.acc-mini-meter.is-dimmed .acc-mini-bar{opacity:' in css
    assert '.acc-mini.is-blocked .acc-mini-bar' not in css   # no longer dims the binding meter


def test_blocked_forecast_value_is_muted(js):
    # forecastRow (tested under node) returns cls '' for a blocked limit.
    assert 'forecastRow({ prediction: p, severity: v.cls, blocked })' in js


def test_active_card_rose_is_lighter(css):
    assert 'color:#fb7185' in _rule(css, '.acc-mini.active .acc-mini-meter .m-val.critical')


# 2. Honest history
def test_charts_span_the_selected_range_and_break_at_gaps(js):
    assert 'spanGaps: false' in js
    assert 'xRange(hours)' in js
    assert 'chart.options.scales.x.min = min' in js and 'chart.options.scales.x.max = max' in js
    assert 'breakGaps(series, gapLimit(currentTimeRange))' in js     # expected interval, not the median
    # the partial first day's peak sits at the range start, inside the axis (Greptile on PR #4)
    assert 'const range = applyTimeRange(currentTimeRange)' in js
    assert 'breakGaps(dailyPeakEnvelope(session, range.min), DAILY_GAP_MS)' in js
    assert 'function dailyPeakEnvelope' not in js                  # pure helper in dashboard-logic.js


def test_empty_series_are_hidden_and_unlisted(js):
    assert 'const isEmpty = !hasPoints(usage)' in js
    assert 'filter: (item, data) => hasPoints(data.datasets[item.datasetIndex].data)' in js


def test_model_card_says_no_current_limit(js):
    assert "'No current per-model limit'" in js
    assert 'No per-model limit on this account' not in js


# 3. Layout (revised by the owner: balanced rows; the shorter last row stretches to full width)
def test_account_bar_balances_rows_of_equal_cards(css, js):
    bar = _rule(css, '.account-bar')
    assert 'display:flex' in bar and 'flex-wrap:wrap' in bar
    card = _rule(css, '.account-bar>.acc-mini')
    assert 'flex:1 1 calc((100% - (var(--cols) - 1) * var(--acc-gap)) / var(--cols)' in card
    assert 'min-width:0' in card                             # last-row cards grow to fill the row
    assert 'flex:1 1 250px' not in css                       # cards no longer stretch to fill a row
    assert "b.style.setProperty('--cols', String(cols))" in js
    # each bar is balanced on its own (owner: 5 active stay 3 + 2 even with disabled shown)
    assert 'balancedColumns(b.children.length, maxCols)' in js
    assert 'accountGridColumns' not in js
    body = js[js.index('function renderAccountBar()'):]
    assert 'layoutAccountBars();' in body[:body.index('\n}\n')]
    toggle = js[js.index('function toggleDisabledAccounts()'):]
    assert 'layoutAccountBars();' in toggle[:toggle.index('\n}\n')]   # Show/Hide disabled
    assert "window.addEventListener('resize', layoutAccountBars)" in js


# 4. Clarify
def test_runs_out_row_replaces_at_reset(page, js):
    for key in ('weekly', 'session', 'model'):
        assert f'<dt id="{key}-at-reset-label">At reset</dt>' in page
    assert "$(prefix + '-at-reset-label').textContent = row.label" in js
    assert 'atReset.title = row.title' in js


def test_target_is_called_even_pace(page, js):
    assert "label: 'Even pace'" in js
    assert "label: 'Target'" not in js
    assert 'Target' not in page
    assert "'; Even pace line shown.'" in js               # chart text alternative


# 5. Focus and touch
def test_account_bar_rerender_restores_focus_by_account_id(js):
    assert 'btn.dataset.accountId = String(a.id)' in js
    body = js[js.index('function renderAccountBar()'):]
    body = body[:body.index('\n}\n')]
    # captured before the cards are replaced, restored after both bars render
    assert body.index('const focusId = focusedAccountId()') < body.index('replaceChildren')
    assert body.rstrip().endswith('restoreAccountFocus(focusId);')
    assert "closest('#account-bar, #account-bar-disabled')" in js
    assert 'focus({ preventScroll: true })' in js


def test_card_hover_is_neutral_and_pointer_only(css):
    assert not re.search(r'(^|[}\n])\.acc-mini:hover\{', css)   # no sticky hover on touch
    m = re.search(r'@media\(hover:hover\)\{(.*?)\n\}', css, re.S)
    assert m and '.acc-mini:not(.active):hover{' in m.group(1)
    assert 'accent' not in m.group(1)                        # neutral, not the selected look


# 6. Polish
def test_limit_meters_have_the_even_pace_tick(page, js, css):
    for key in ('weekly', 'session', 'model'):
        assert f'<span class="pace-tick" id="{key}-tick" hidden></span>' in page
    assert js.count('paceFraction(') == 2                   # account meters and limit cards
    assert '.acc-mini-tick,.pace-tick{' in css
    assert 'overflow:hidden' not in _rule(css, '.progress-container')   # the tick overhangs the track


def test_disabled_accounts_bar_looks_like_the_active_one(css):
    # The same panel as the active bar (background, padding, no frame): the only
    # rule of its own pulls it closer to the active bar.
    rules = re.findall(r'([^{}]*\.account-bar-off[^{}]*)\{([^}]*)\}', css)
    assert rules
    for _, body in rules:
        assert body.replace(' ', '') == 'margin-top:-12px'


def test_account_cards_do_not_animate_their_layout(css):
    # Show disabled inserts cards while the hidden bar still has --cols: 1, then
    # sets the real column count; `transition: all` animated that flex-basis
    # change, so the cards visibly squeezed into their row one by one.
    rule = _rule(css, '\n.acc-mini')                      # not '.account-bar>.acc-mini'
    assert 'transition:all' not in rule.replace(' ', '')
    transition = re.search(r'transition:([^;]*)', rule).group(1)
    for prop in ('background-color', 'border-color', 'color', 'transform', 'box-shadow'):
        assert prop in transition                            # hover and selection still ease
    for prop in ('flex', 'width'):
        assert not re.search(rf'(^|[\s,]){prop}', transition)


def test_resets_value_is_absolute_on_cards_and_relative_on_accounts(js):
    # The cards say when (date and time), the account meters how long: never both twice.
    assert "$(prefix + '-reset').title = resets.title" in js
    assert 'resetsAtCell(q.resets_at' in js
    assert 'resetsCell(q.resets_at' not in js
    assert 'eta.textContent = resetsCell(resetsAt).text' in js


def test_time_range_buttons_sit_in_the_history_header(page, css):
    history = page[page.index('aria-labelledby="history-heading"'):]
    head = history[:history.index('id="charts-error"')]
    assert 'id="history-heading">History</h2>' in head
    assert 'class="chart-controls" role="group" aria-label="Time range"' in head
    assert len(re.findall(r'class="time-btn', head)) == 8
    assert 'range-heading' not in page
    # phone keeps the 4x2 grid of 44px targets
    assert 'grid-template-columns:repeat(4,1fr)' in css and 'min-height:44px;padding:0;font-size:.74rem' in css


# ---- Greptile on PR #4 ----

def test_phone_breakpoint_caps_the_account_bar_at_one_column(css, js):
    """The inline --cols written by layoutAccountBars() beats the stylesheet, so
    the script applies the same phone breakpoint as the CSS phone rule."""
    assert '@media(max-width:599.98px)' in css and '.dashboard-page .account-bar{--cols:1}' in css
    assert "window.matchMedia('(max-width: 599.98px)')" in js
    body = js[js.index('function layoutAccountBars()'):]
    assert 'maxColumns(width, phoneLayout.matches)' in body[:body.index('\n}\n')]
