"""Pure dashboard logic (static/dashboard-logic.js), run under node.

Covers the one date/time format, the per-limit verdict sentence and colour,
the per-account verdict line and the session Target line that skips idle
windows. Skipped when node is not installed (the logic file is plain JS with a
CommonJS export guard, so the browser loads the same file unchanged).
"""
import json
import os
import shutil
import subprocess

import pytest

BASE = os.path.dirname(os.path.abspath(__file__))
LOGIC = os.path.join(BASE, 'static', 'dashboard-logic.js')
NODE = shutil.which('node')
pytestmark = pytest.mark.skipif(NODE is None, reason='node is not installed')

NOW = "new Date('2026-12-01T12:00:00Z')"   # a Tuesday; TZ=UTC below


def js(expr):
    script = (f"const L = require({json.dumps(LOGIC)}); const NOW = {NOW};"
              f"process.stdout.write(JSON.stringify({expr}));")
    r = subprocess.run([NODE, '-e', script], capture_output=True, text=True, timeout=30,
                       env={**os.environ, 'TZ': 'UTC'})
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_absolute_time_omits_date_today():
    assert js("L.fmtAbs('2026-12-01T17:30:00Z', NOW)") == '17:30'
    assert js("L.fmtAbs('2026-12-03T01:05:00Z', NOW)") == 'Thu 3 Dec, 01:05'
    assert js("L.fmtAbs('2026-12-01 09:15:00', NOW)") == '09:15'   # DB style, UTC
    assert js("L.fmtAbs(null, NOW)") == '--'


def test_absolute_time_can_keep_the_date_today():
    assert js("L.fmtAbs('2026-12-01T17:30:00Z', NOW, true)") == 'Tue 1 Dec, 17:30'
    assert js("L.fmtAbs('2026-12-03T01:05:00Z', NOW, true)") == 'Thu 3 Dec, 01:05'


def test_relative_time():
    assert js("[L.fmtRel(132), L.fmtRel(120), L.fmtRel(3.5), L.fmtRel(0.75), L.fmtRel(0.001)]") \
        == ['5d 12h', '5d', '3h 30m', '45m', '<1m']
    assert js("L.fmtRelSpoken(132)") == '5 days 12 hours'
    assert js("L.fmtRelSpoken(1.0167)") == '1 hour 1 minute'


def _verdict(used, resets, pred='null', blocked='null'):
    return js(f"L.limitVerdict({{used: {used}, resetsAt: {json.dumps(resets)}, "
              f"prediction: {pred}, blockedBy: {blocked}, now: NOW}})")


def test_limit_reached_verdict():
    v = _verdict(100, '2026-12-02T13:30:00Z')
    assert v['cls'] == 'critical'
    assert v['text'] == 'Limit reached · resets in 1d 1h'


def test_runs_out_verdicts_are_graded():
    early = _verdict(50, '2026-12-05T16:00:00Z',
                     "{runs_out_before_reset: true, forecast_severity: 'critical', "
                     "hours_early: 50, runs_out_at: '2026-12-03T14:00:00Z', predicted_at_reset: 150}")
    assert early['cls'] == 'warning'          # run-out is amber at any lead (round 2)
    assert early['text'] == 'Runs out ~2d 2h before reset (Thu 3 Dec, 14:00)'
    late = _verdict(90, '2026-12-02T00:00:00Z',
                    "{runs_out_before_reset: true, forecast_severity: 'warning', "
                    "hours_early: 2, runs_out_at: '2026-12-01T22:00:00Z', predicted_at_reset: 102}")
    assert late['cls'] == 'warning'
    assert late['text'] == 'Runs out ~2h before reset (22:00)'


def test_lasts_and_not_enough_data():
    lasts = _verdict(10, '2026-12-03T14:00:00Z',
                     "{runs_out_before_reset: false, forecast_severity: 'ok', predicted_at_reset: 85.4}")
    assert lasts == {'cls': 'ok', 'text': 'Lasts to reset · ~15% to spare'}
    low = _verdict(10, '2026-12-03T14:00:00Z', "{low_confidence: true}")
    assert low == {'cls': 'none', 'text': 'Not enough data for a forecast yet'}


def test_blocked_by_other_limit_overrides_green_session():
    v = _verdict(0, None, "{runs_out_before_reset: false, forecast_severity: 'ok', predicted_at_reset: 0}",
                 "{name: 'weekly', resetsAt: '2026-12-04T01:00:00Z'}")
    assert v == {'cls': 'critical', 'text': 'Blocked by weekly · resets Fri 4 Dec, 01:00'}


def test_reset_due_wording():
    v = _verdict(100, '2026-12-01T11:00:00Z')
    assert v == {'cls': 'none', 'text': 'Reset due — waiting for the next reading'}


def test_account_verdict_lines():
    base = "model_name: 'fable', binding_resets_at: '2026-12-04T01:00:00Z'"
    assert js(f"L.accountVerdictLine({{verdict: 'blocked', binding_limit: 'weekly', binding_remaining: 0, {base}}}, NOW)") \
        == {'cls': 'critical', 'word': 'Blocked', 'detail': 'weekly resets Fri 4 Dec, 01:00'}
    assert js(f"L.accountVerdictLine({{verdict: 'tight', binding_limit: 'model', binding_remaining: 12, {base}}}, NOW)") \
        == {'cls': 'warning', 'word': 'Tight', 'detail': 'Fable 88% used'}
    assert js(f"L.accountVerdictLine({{verdict: 'ready', binding_limit: 'session', binding_remaining: 68.4, {base}}}, NOW)") \
        == {'cls': 'ok', 'word': 'Ready', 'detail': '68% left'}
    assert js("L.accountVerdictLine({verdict: 'no_reading'}, NOW)") \
        == {'cls': 'none', 'word': 'No reading', 'detail': ''}
    assert js(f"L.accountVerdictLine({{verdict: 'ready', binding_limit: 'session', binding_remaining: 49, early_limit: 'session', early_hours: 1.8, {base}}}, NOW)") \
        == {'cls': 'warning', 'word': 'Ready', 'detail': 'session runs out ~1h 48m early'}


def test_session_target_ramps_every_running_window():
    # Auto 5h starts windows nobody has used yet: a running window with 0% used
    # still gets its ramp. Only a reading without a window (no resetAt) gets none.
    data = ("[{x: new Date('2026-12-01T01:00:00Z'), y: 0, resetAt: '2026-12-01T05:00:00Z', periodStartAt: '2026-12-01T00:00:00Z'},"
            " {x: new Date('2026-12-01T02:00:00Z'), y: 0, resetAt: '2026-12-01T05:00:00Z', periodStartAt: '2026-12-01T00:00:00Z'},"
            " {x: new Date('2026-12-01T05:30:00Z'), y: 0, resetAt: null, periodStartAt: null},"
            " {x: new Date('2026-12-01T07:00:00Z'), y: 0, resetAt: '2026-12-01T11:00:00Z', periodStartAt: '2026-12-01T06:00:00Z'},"
            " {x: new Date('2026-12-01T08:00:00Z'), y: 12, resetAt: '2026-12-01T11:00:00Z', periodStartAt: '2026-12-01T06:00:00Z'}]")
    assert js("L.idealLine.length") == 2       # no idle-window filter left to switch on
    ys = js(f"L.idealLine({data}, 5).map(p => p.y)")
    assert ys[:2] == [20, 40]                  # idle but running window: ramp
    assert ys[2] is None                       # no window: no ramp
    assert ys[3] == 20 and ys[4] == 40         # used window: ramp as before


def test_best_now_note_only_promises_what_forecasts_support():
    """Greptile on PR #3: never claim every limit lasts unless every limit with a
    reading has a forecast that says so."""
    lasts = ("{weekly_remaining: 80, weekly_forecast: 'ok', session_remaining: 70, session_forecast: 'ok', "
             "model_remaining: null, model_forecast: null}")
    assert js(f"L.bestNowNote({lasts})") == 'best now: most headroom, and every limit lasts to its reset'
    unknown = ("{weekly_remaining: 80, weekly_forecast: null, session_remaining: 70, session_forecast: 'ok', "
               "model_remaining: null, model_forecast: null}")
    assert js(f"L.bestNowNote({unknown})") == 'best now: most headroom'
    early = ("{weekly_remaining: 80, weekly_forecast: 'critical', session_remaining: 70, session_forecast: 'ok', "
             "early_limit: 'weekly', early_hours: 18}")
    assert js(f"L.bestNowNote({early})") == 'best now: most headroom'


def test_best_now_note_names_the_weekly_reset():
    # NOW is 2026-12-01 12:00 UTC; this week resets in 2d 22h.
    soonest = ("{weekly_remaining: 92, weekly_resets_at: '2026-12-04T10:00:00Z', weekly_forecast: 'ok', "
               "session_remaining: 100, session_forecast: 'ok', model_remaining: null, "
               "best_resets_soonest: true}")
    assert js(f"L.bestNowNote({soonest}, NOW)") == \
        'best now: week resets soonest (in 2d 22h), 92% left, and every limit lasts to its reset'
    # Passed over a sooner week that runs out early: state the facts, claim no ranking.
    later = ("{weekly_remaining: 92, weekly_resets_at: '2026-12-04T10:00:00Z', weekly_forecast: null, "
             "session_remaining: 100, session_forecast: 'ok', best_resets_soonest: false}")
    assert js(f"L.bestNowNote({later}, NOW)") == 'best now: week resets in 2d 22h, 92% left'
    # A weekly reading from before its reset says nothing about the new week.
    passed = ("{weekly_remaining: 92, weekly_resets_at: '2026-11-30T10:00:00Z', weekly_forecast: null, "
              "best_resets_soonest: false}")
    assert js(f"L.bestNowNote({passed}, NOW)") == 'best now: most headroom'


# ---- Critique round 2 (2026-12-02) ----

def _sev(args):
    return js(f"L.limitSeverity({args})")


def test_severity_rose_only_when_exhausted_or_blocked():
    assert _sev("{used: 100}") == 'critical'
    assert _sev("{used: 104, forecast: 'critical'}") == 'critical'
    assert _sev("{used: 18, forecast: 'ok', blocked: true}") == 'critical'
    # A forecast run-out is amber at any lead, never rose (backend 'critical'
    # only grades how early it runs out).
    assert _sev("{used: 40, forecast: 'critical'}") == 'warning'
    assert _sev("{used: 40, forecast: 'warning'}") == 'warning'


def test_severity_tight_lasting_and_unknown():
    assert _sev("{used: 80, forecast: 'ok'}") == 'warning'     # <= 20% remaining is tight
    assert _sev("{used: 85}") == 'warning'                     # tight even without a forecast
    assert _sev("{used: 79.6, forecast: 'ok'}") == 'ok'
    assert _sev("{used: 30}") == 'none'                         # no forecast, not tight: grey
    assert _sev("{used: 30, forecast: null}") == 'none'
    assert _sev("{used: null, forecast: 'ok'}") == 'none'
    assert _sev("{used: 100, resetPassed: true}") == 'none'     # reset due: waiting for a reading


def test_blocking_limit_rule():
    assert js("L.blockingLimit('session', {weekly: true})") == 'weekly'
    assert js("L.blockingLimit('session', {model: true})") == 'model'
    assert js("L.blockingLimit('model', {weekly: true})") == 'weekly'
    assert js("L.blockingLimit('weekly', {session: true, model: true})") is None
    assert js("L.blockingLimit('session', {session: true})") is None


def test_limit_verdict_colour_follows_severity():
    # Not enough data, but tight: amber, like the dot and meter.
    v = _verdict(85, '2026-12-03T14:00:00Z', "{low_confidence: true}")
    assert v == {'cls': 'warning', 'text': 'Not enough data for a forecast yet'}
    # Blocked by another limit: rose sentence (the account is blocked).
    b = _verdict(18, '2026-12-01T14:00:00Z', "{runs_out_before_reset: false, forecast_severity: 'ok', predicted_at_reset: 30}",
                 "{name: 'weekly', resetsAt: '2026-12-04T01:00:00Z'}")
    assert b['cls'] == 'critical'


def test_x_range_is_pinned_to_the_selected_range():
    r = js("L.xRange(24, NOW)")
    assert r == {'min': 1796126400000 - 24 * 3600000, 'max': 1796126400000}   # now - 24h .. now
    assert js("L.xRange(1440, NOW).max - L.xRange(1440, NOW).min") == 1440 * 3600000


def _pts(minutes):
    return ("[" + ",".join(f"{{x: new Date(NOW.getTime() + {m} * 60000), y: {i}}}"
                           for i, m in enumerate(minutes)) + "]")


def test_gap_limit_follows_the_expected_sampling_interval():
    # 3x the expected step: the 2-min collector interval, or the step of a range
    # thinned to ~2000 points by /api/history; never below 10 min.
    assert js("L.gapLimit(24)") == 10 * 60000                    # 3 x 2 min = 6 -> 10 min floor
    assert js("L.gapLimit(168)") == 3 * 168 * 3600000 // 2000      # 7d: ~5 min step -> ~15 min
    assert js("L.gapLimit(1440)") == 3 * 1440 * 3600000 // 2000    # 2m: ~43 min step -> ~130 min
    assert js("L.gapLimit(0)") is None
    assert js("L.gapLimit(null)") is None


def test_sparse_series_still_break_at_long_holes():
    """Greptile on PR #4: readings at 0, 5 and 120 min have a 60-min median
    step, so a median-based limit (3h) left the 115-min hole connected."""
    out = js(f"L.breakGaps({_pts([0, 5, 120])}, L.gapLimit(24)).map(p => p.y)")
    assert out == [0, 1, None, 2]


def test_lines_break_at_gaps():
    out = js(f"L.breakGaps({_pts([0, 2, 4, 40, 42])}, 6 * 60000).map(p => p.y)")
    assert out == [0, 1, 2, None, 3, 4]          # one null between 4 and 40 min
    assert js(f"L.breakGaps({_pts([0, 2, 4])}, 6 * 60000).length") == 3
    assert js("L.breakGaps([], 1000)") == []
    assert js(f"L.breakGaps({_pts([0, 2, 40])}, null).length") == 3   # no limit: unchanged


def test_daily_peaks_break_across_days_without_data():
    days = ("[{x: new Date('2026-11-01T00:00:00Z'), y: 40}, {x: new Date('2026-11-02T00:00:00Z'), y: 55},"
            " {x: new Date('2026-11-18T00:00:00Z'), y: 20}, {x: new Date('2026-11-19T00:00:00Z'), y: 30}]")
    out = js(f"L.breakGaps({days}, L.DAILY_GAP_MS).map(p => p.y)")
    assert out == [40, 55, None, 20, 30]


def test_has_points_ignores_gap_and_empty_values():
    assert js("L.hasPoints([{x: 1, y: null}, {x: 2, y: null}])") is False
    assert js("L.hasPoints([])") is False
    assert js("L.hasPoints([{x: 1, y: null}, {x: 2, y: 0}])") is True


def _row(args):
    return js(f"L.forecastRow({{now: NOW, {args}}})")


RUNS_OUT = ("{runs_out_before_reset: true, forecast_severity: 'critical', hours_early: 50, "
            "runs_out_at: '2026-12-03T14:00:00Z', predicted_at_reset: 163}")


def test_forecast_row_says_when_it_runs_out():
    r = _row(f"used: 50, severity: 'warning', prediction: {RUNS_OUT}")
    assert r['label'] == 'Runs out' and r['value'] == 'Thu 3 Dec, 14:00' and r['cls'] == 'warning'
    assert r['title'] == 'Forecast: runs out ~2d 2h before its reset, at the current pace'
    blocked = _row(f"used: 50, severity: 'critical', blocked: true, prediction: {RUNS_OUT}")
    assert blocked['label'] == 'Runs out' and blocked['cls'] == ''      # blocked: muted


def test_forecast_row_keeps_at_reset_otherwise():
    lasts = _row("used: 40, severity: 'ok', prediction: {runs_out_before_reset: false, "
                 "forecast_severity: 'ok', predicted_at_reset: 85.4}")
    assert lasts == {'label': 'At reset', 'value': '~85%', 'cls': 'ok',
                     'title': 'Forecast: ~85% used at the reset, at the current pace'}
    none = _row("used: 40, severity: 'none', prediction: {low_confidence: true}")
    assert none == {'label': 'At reset', 'value': '--', 'cls': '', 'title': ''}
    # Exhausted: usage cannot exceed 100% at the reset.
    full = _row("used: 100, severity: 'critical', prediction: {runs_out_before_reset: false, "
                "forecast_severity: 'critical', predicted_at_reset: 163}")
    assert full['value'] == '~100%' and full['cls'] == 'critical'


def test_pace_fraction_for_the_even_pace_tick():
    # 7d period that started 42h ago: 25% of the way to the reset.
    assert js("L.paceFraction('2026-12-06T18:00:00Z', '2026-11-29T18:00:00Z', 168, NOW)") == 0.25
    # no stored period start: fall back to the period length (5h session, 1h left)
    assert js("L.paceFraction('2026-12-01T13:00:00Z', null, 5, NOW)") == 0.8
    assert js("L.paceFraction('2026-12-01T11:00:00Z', null, 5, NOW)") == 1          # clamped
    assert js("L.paceFraction(null, null, 5, NOW)") is None


def test_resets_cell_is_relative_with_absolute_title():
    assert js("L.resetsCell('2026-12-06T23:00:00Z', NOW)") == \
        {'text': '5d 11h', 'title': 'Resets Sun 6 Dec, 23:00'}
    assert js("L.resetsCell('2026-12-01T11:00:00Z', NOW)") == \
        {'text': 'reset due', 'title': 'Reset was due 11:00'}
    assert js("L.resetsCell(null, NOW, 'not started')") == {'text': 'not started', 'title': ''}
    assert js("L.resetsCell(null, NOW)") == {'text': '--', 'title': ''}


def test_resets_at_cell_is_absolute_with_relative_title():
    assert js("L.resetsAtCell('2026-12-06T23:00:00Z', NOW)") == \
        {'text': 'Sun 6 Dec, 23:00', 'title': 'Resets in 5d 11h'}
    assert js("L.resetsAtCell('2026-12-01T16:30:00Z', NOW)") == \
        {'text': 'Tue 1 Dec, 16:30', 'title': 'Resets in 4h 30m'}     # the date even today
    assert js("L.resetsAtCell('2026-12-01T11:00:00Z', NOW)") == \
        {'text': 'reset due', 'title': 'Reset was due 11:00'}
    assert js("L.resetsAtCell(null, NOW, 'not started')") == {'text': 'not started', 'title': ''}
    assert js("L.resetsAtCell(null, NOW)") == {'text': '--', 'title': ''}


# Decision 3 as revised by the owner: balanced rows of equal-width cards.
def test_balanced_columns_at_four_and_one_max():
    assert js("[1,2,3,4,5,6,7,8,9].map(n => L.balancedColumns(n, 4))") == [1, 2, 3, 4, 3, 3, 4, 4, 3]
    # 5 -> 3 + 2, 6 -> 3 + 3, 7 -> 4 + 3, 9 -> 3 + 3 + 3
    assert js("[1,2,3,4,5,6,7,8,9].map(n => L.balancedColumns(n, 1))") == [1] * 9
    assert js("L.balancedColumns(0, 4)") == 1


def test_max_columns_that_fit_the_bar():
    assert js("L.maxColumns(1210)") == 4          # ~260px cards with 10px gaps
    assert js("L.maxColumns(1069)") == 3          # 4 cards need 4*260 + 3*10 = 1070
    assert js("L.maxColumns(306)") == 1           # phone
    assert js("L.maxColumns(0)") == 1


def test_account_bars_share_one_card_width():
    # active and disabled bars: each balanced, the wider column count wins
    assert js("typeof L.accountGridColumns") == 'undefined'   # bars are balanced separately


# ---- Greptile on PR #4 ----

def test_phone_layout_is_always_one_column():
    """Greptile on PR #4: at 590-599px the bar still fits two cards, and the
    inline --cols would override the phone rule's --cols:1."""
    assert js("L.maxColumns(560)") == 2                 # what fits the bar's width
    assert js("L.maxColumns(560, true)") == 1           # phone breakpoint wins
    assert js("L.maxColumns(1210, false)") == 4


def test_blocked_wins_over_a_passed_reset():
    """Greptile on PR #4: a session whose reset has passed while the weekly limit
    is still exhausted reads "Blocked by weekly"; its colour must say so too."""
    assert _sev("{used: 30, forecast: 'ok', blocked: true, resetPassed: true}") == 'critical'
    assert _sev("{used: 100, resetPassed: true}") == 'none'      # unblocked: still grey
    v = _verdict(30, '2026-12-01T11:00:00Z', 'null', "{name: 'weekly', resetsAt: '2026-12-04T01:00:00Z'}")
    assert v == {'cls': 'critical', 'text': 'Blocked by weekly · resets Fri 4 Dec, 01:00'}


def test_daily_peak_of_a_partial_first_day_stays_in_range():
    """Greptile on PR #4: a day's peak sits at its midnight, so the partial first
    day of a 1m/2m range landed before the x axis' lower bound (now - range)."""
    data = ("[{x: new Date('2026-11-01T13:00:00Z'), y: 10}, {x: new Date('2026-11-01T20:00:00Z'), y: 30},"
            " {x: new Date('2026-11-02T03:00:00Z'), y: 20}, {x: new Date('2026-11-02T08:00:00Z'), y: 25}]")
    env = js(f"L.dailyPeakEnvelope({data}, L.xRange(720, NOW).min).map(p => [p.x.toISOString(), p.y])")
    assert env == [['2026-11-01T12:00:00.000Z', 30],      # range start (now - 30d), not midnight
                   ['2026-11-02T00:00:00.000Z', 25]]      # full days keep their midnight
    # without a range start: every peak at its midnight, as before
    assert js(f"L.dailyPeakEnvelope({data}).map(p => p.x.toISOString())") == \
        ['2026-11-01T00:00:00.000Z', '2026-11-02T00:00:00.000Z']
