"""Dashboard markup and script markers for the critique fixes (2026-12-02).

Rendered through the Flask test client (template) plus the static scripts, so
the checks see what the browser gets: landmarks, heading order, accessible
names, empty and error states, and the unified reset wording.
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
def script():
    return _read('static/dashboard.js') + _read('static/dashboard-logic.js')


def test_scripts_are_versioned(page):
    assert re.search(r'dashboard-logic\.js\?v=\d+\.\d+\.\d+', page)
    assert re.search(r'dashboard\.js\?v=\d+\.\d+\.\d+', page)


def test_main_landmark_and_heading_order(page):
    assert '<main' in page and '</main>' in page
    assert '<h4' not in page                      # no H1 -> H4 skip
    assert page.count('<h1') == 1
    h1 = re.search(r'<h1.*?</h1>', page, re.S).group(0)
    # The version chip stays visible but out of the heading's accessible name.
    assert re.search(r'class="version-badge"[^>]*aria-hidden="true"', h1)
    for section in ('Accounts', 'History'):
        assert re.search(r'<h2 class="section-label[^"]*"[^>]*>\s*' + section, page), section
    # Round 2: the time range is a labelled group in the History header, not its own section.
    assert 'role="group" aria-label="Time range"' in page
    assert re.search(r'<h2[^>]*id="selected-account"', page)
    assert len(re.findall(r'<h3 class="status-name"', page)) == 3   # one card per limit
    assert len(re.findall(r'<h3 class="chart-title"', page)) == 3


def test_prediction_section_is_merged_into_limit_cards(page):
    assert 'prediction-panel' not in page
    assert 'id="prediction-weekly"' not in page
    for key in ('weekly', 'session', 'model'):
        for hook in (f'id="{key}-verdict"', f'id="{key}-trend"', f'id="{key}-at-reset"',
                     f'id="{key}-reset"', f'id="{key}-used"'):
            assert hook in page, hook


def test_charts_have_text_alternatives_and_empty_states(page, script):
    assert len(re.findall(r'<canvas[^>]*role="img"[^>]*aria-label="', page)) == 3
    assert len(re.findall(r'class="chart-empty"', page)) == 3
    assert 'No readings in this range' in script
    assert 'No current per-model limit' in script          # round 2 wording
    assert "setAttribute('aria-label'" in script


def test_live_region_and_error_states(page, script):
    assert 'aria-live="polite"' in page
    for hook in ('id="accounts-error"', 'id="status-error"', 'id="charts-error"'):
        assert hook in page, hook
    assert 'Updated ' in script
    assert "classList.add('error')" in script or "'freshness error'" in script


def test_time_range_and_account_cards_expose_pressed_state(page, script):
    assert len(re.findall(r'class="time-btn[^"]*"[^>]*aria-pressed="(true|false)"', page)) == 8
    assert "setAttribute('aria-pressed'" in script
    assert 'best now' in script
    assert 'last read ' in script


def test_account_section_reserves_space_while_loading(page):
    section = re.search(r'<section[^>]*id="account-section"[^>]*>', page).group(0)
    assert 'hidden' not in section
    assert 'acc-skeleton' in page


def test_unified_wording(page, script):
    for old in ('Reset!', 'reset --', 'Reset — waiting for data', 'click to switch',
                'Will exceed limit', "'∞'"):
        assert old not in page and old not in script, old
    assert 'Reset due — waiting for the next reading' in script


def test_charts_are_readable(script):
    assert 'pointRadius: 0' in script
    assert "unit: hours >= 72 ? 'day' : 'hour'" in script
    assert 'prefers-reduced-motion' in script
    assert '(max-width: 599px)' in script


def _contrast(fg, bg):
    def lum(rgb):
        def ch(c):
            c /= 255
            return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
        r, g, b = (ch(c) for c in rgb)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b
    hi, lo = sorted((lum(fg), lum(bg)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_label_token_meets_aa_on_every_surface():
    css = _read('static/style.css')

    def token(name):
        hexval = re.search(r'--' + name + r':#([0-9a-fA-F]{6})', css).group(1)
        return tuple(int(hexval[i:i + 2], 16) for i in (0, 2, 4))

    label, panel, bg, accent = token('label'), token('panel'), token('bg'), token('accent')
    active = tuple(p * 0.9 + a * 0.1 for p, a in zip(panel, accent))   # accent-soft (.10) over panel
    for name, surface in (('panel', panel), ('bg', bg), ('active card', active)):
        assert _contrast(label, surface) >= 4.5, name


# ---- verdict as colour + tooltip, not a text line (owner feedback 2026-12-02) ----

def test_account_card_verdict_is_a_dot_with_tooltip_not_a_line():
    with open(os.path.join(BASE, 'static/dashboard.js'), encoding='utf-8') as f:
        js = f.read()
    assert "el('p', 'acc-verdict')" not in js           # no long verdict line on the card
    assert "'acc-vdot '" in js                           # a coloured verdict dot instead
    assert 'btn.title = cardTooltip(a, v)' in js         # full sentence in the card tooltip
    assert 'function cardTooltip(' in js
    assert "' — ' + bestNowNote(a)" in js       # wording tested in test_dashboard_logic


def test_limit_card_sentence_moves_to_tooltip_and_colour():
    with open(os.path.join(BASE, 'static/dashboard.js'), encoding='utf-8') as f:
        js = f.read()
    with open(os.path.join(BASE, 'static/style.css'), encoding='utf-8') as f:
        css = f.read()
    assert 'card.title = v.text' in js                      # full sentence on hover
    assert "'at-reset-' + row.cls" in js                    # forecast value takes the severity colour (round 2: forecastRow)
    # the sentence stays in the DOM for screen readers and empty states, but is
    # visually hidden on cards that have a reading
    assert '.status-card:not(.is-empty) .verdict{position:absolute' in css
    for cls in ('ok', 'warning', 'critical'):
        assert f'.at-reset-{cls}{{color:var(--' in css


def test_account_load_error_reveals_the_account_section():
    """Greptile on PR #3: with one account the section is hidden, so a failed
    /api/accounts must reveal it or its error message is never seen."""
    with open(os.path.join(BASE, 'static/dashboard.js'), encoding='utf-8') as f:
        js = f.read()
    body = js[js.index('function renderErrors()'):js.index('function anyFailed()')]
    assert "if (failures.accounts) $('account-section').hidden = false;" in body
    assert 'L.bestNowNote(a)' in js or 'bestNowNote(a)' in js
