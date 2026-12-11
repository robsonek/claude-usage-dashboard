// Dashboard logic without DOM or Chart.js: time formats, verdict sentences and
// the even-pace line. Loaded as a plain script by the dashboard (functions become
// globals) and required by the tests under node (CommonJS guard at the end).

const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
                'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

function pad2(n) { return String(n).padStart(2, '0'); }

function capitalize(s) {
    return s ? s.charAt(0).toUpperCase() + s.slice(1) : s;
}

// Stored timestamps are UTC: ISO with an offset, or DB style with a space
// separator and (legacy rows) no offset at all.
function parseTs(ts) {
    if (ts === null || ts === undefined || ts === '') return null;
    if (ts instanceof Date) return isFinite(ts.getTime()) ? ts : null;
    if (typeof ts === 'number') return new Date(ts);
    let s = String(ts).trim().replace(' ', 'T');
    if (!/(Z|[+-]\d{2}:?\d{2})$/.test(s)) s += 'Z';
    const d = new Date(s);
    return isFinite(d.getTime()) ? d : null;
}

// One absolute format for the whole page, local time: "17:30" today,
// "Tue 2 Dec, 17:30" on any other day. `withDate` keeps the date today too.
function fmtAbs(ts, now, withDate) {
    const d = parseTs(ts);
    if (!d) return '--';
    now = now || new Date();
    const time = `${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
    if (!withDate && d.toDateString() === now.toDateString()) return time;
    return `${WEEKDAYS[d.getDay()]} ${d.getDate()} ${MONTHS[d.getMonth()]}, ${time}`;
}

// Day label for long chart ranges: "Tue 2 Dec".
function fmtDay(ts) {
    const d = parseTs(ts);
    return d ? `${WEEKDAYS[d.getDay()]} ${d.getDate()} ${MONTHS[d.getMonth()]}` : '';
}

function splitHours(hours) {
    const mins = Math.max(0, Math.round(hours * 60));
    return { d: Math.floor(mins / 1440), h: Math.floor((mins % 1440) / 60), m: mins % 60, mins };
}

// One relative format: "5d 12h", "3h 30m", "45m", "<1m".
function fmtRel(hours) {
    if (hours === null || hours === undefined || !isFinite(hours)) return '--';
    const { d, h, m, mins } = splitHours(hours);
    if (mins < 1) return '<1m';
    if (d > 0) return h > 0 ? `${d}d ${h}h` : `${d}d`;
    if (h > 0) return m > 0 ? `${h}h ${m}m` : `${h}h`;
    return `${m}m`;
}

// The same duration for screen readers: "5 days 12 hours".
function fmtRelSpoken(hours) {
    if (hours === null || hours === undefined || !isFinite(hours)) return 'unknown';
    const { d, h, m, mins } = splitHours(hours);
    if (mins < 1) return 'less than a minute';
    const unit = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;
    if (d > 0) return h > 0 ? `${unit(d, 'day')} ${unit(h, 'hour')}` : unit(d, 'day');
    if (h > 0) return m > 0 ? `${unit(h, 'hour')} ${unit(m, 'minute')}` : unit(h, 'hour');
    return unit(m, 'minute');
}

function hoursUntil(ts, now) {
    const d = parseTs(ts);
    if (!d) return null;
    return (d.getTime() - (now || new Date()).getTime()) / 3600000;
}

// "8m ago", "3h ago", "12d ago".
function fmtAgo(ts, now) {
    const h = hoursUntil(ts, now);
    if (h === null) return null;
    const mins = Math.max(0, Math.round(-h * 60));
    if (mins < 1) return 'just now';
    if (mins < 60) return `${mins}m ago`;
    const hrs = Math.floor(mins / 60);
    return hrs < 48 ? `${hrs}h ago` : `${Math.floor(hrs / 24)}d ago`;
}

// The one state colour for a limit ('critical' | 'warning' | 'ok' | 'none'),
// shared by every dot, meter and value that describes it:
//   rose    only when the limit is exhausted, or another limit blocks the account;
//   amber   when it is forecast to run out before its reset (any lead) or is
//           tight (<= 20% remaining);
//   emerald when the forecast says it lasts to the reset;
//   grey    with no forecast and room left, or once the reset is due (unless
//           another limit still blocks the account: that stays rose).
// `forecast` is the backend forecast_severity: 'warning' and 'critical' both
// mean "runs out early" here ('critical' only grades how early).
const TIGHT_USED_PCT = 80;
function limitSeverity({ used, forecast, blocked, resetPassed }) {
    if (used === null || used === undefined || !isFinite(used)) return 'none';
    if (blocked) return 'critical';
    if (resetPassed) return 'none';
    if (used >= 100) return 'critical';
    if (forecast === 'warning' || forecast === 'critical') return 'warning';
    if (used >= TIGHT_USED_PCT) return 'warning';
    return forecast === 'ok' ? 'ok' : 'none';
}

// An exhausted weekly (or model) limit blocks the account even while the
// session limit has room. `exhausted` = {weekly, session, model} booleans;
// returns the key of the limit blocking `key`, or null.
function blockingLimit(key, exhausted) {
    const candidates = key === 'session' ? ['weekly', 'model'] : key === 'model' ? ['weekly'] : [];
    return candidates.find(k => exhausted && exhausted[k]) || null;
}

function limitName(key, modelName) {
    if (key === 'model') return capitalize(modelName) || 'model';
    return key;
}

// The one sentence a limit card leads with, and its state colour
// (limitSeverity: 'critical' | 'warning' | 'ok' | 'none'). `used` is the status reading;
// `blockedBy` = {name, resetsAt} when another limit is exhausted.
function limitVerdict({ used, resetsAt, prediction, blockedBy, now }) {
    now = now || new Date();
    const p = prediction;
    if (used === null || used === undefined) {
        return { cls: 'none', text: 'No reading for this limit yet' };
    }
    const toReset = hoursUntil(resetsAt, now);
    const resetPassed = toReset !== null && toReset <= 0;
    const usable = !!(p && !p.low_confidence && !p.stale_data && p.forecast_severity);
    const cls = limitSeverity({ used, forecast: usable ? p.forecast_severity : null,
                                blocked: !!blockedBy, resetPassed });
    if (used >= 100 && !resetPassed) {
        return { cls,
                 text: toReset === null ? 'Limit reached' : `Limit reached · resets in ${fmtRel(toReset)}` };
    }
    if (blockedBy) {
        return { cls, text: `Blocked by ${blockedBy.name} · resets ${fmtAbs(blockedBy.resetsAt, now)}` };
    }
    if (resetPassed) {
        return { cls, text: 'Reset due — waiting for the next reading' };
    }
    if (used <= 0 && toReset === null) {
        return { cls, text: 'No active window — starts on first use' };
    }
    if (!usable) {
        return { cls, text: 'Not enough data for a forecast yet' };
    }
    if (p.runs_out_before_reset) {
        return { cls,
                 text: `Runs out ~${fmtRel(p.hours_early)} before reset (${fmtAbs(p.runs_out_at, now)})` };
    }
    const spare = Math.max(0, Math.round(100 - p.predicted_at_reset));
    return { cls, text: `Lasts to reset · ~${spare}% to spare` };
}

// Where an even burn rate would put the meter now (0..1), for the amber
// even-pace tick on account and limit meters; null without a reset time.
function paceFraction(resetsAt, periodStart, periodHours, now) {
    const reset = parseTs(resetsAt);
    if (!reset) return null;
    const resetMs = reset.getTime();
    const startTs = parseTs(periodStart);
    const startMs = startTs ? startTs.getTime() : resetMs - periodHours * 3600000;
    const frac = ((now || new Date()).getTime() - startMs) / (resetMs - startMs);
    return isFinite(frac) ? Math.max(0, Math.min(1, frac)) : null;
}

// The Resets value: relative time ("5d 11h"), the absolute time in its title.
function resetsCell(resetsAt, now, idleText) {
    const hrs = hoursUntil(resetsAt, now);
    if (hrs === null) return { text: idleText || '--', title: '' };
    if (hrs <= 0) return { text: 'reset due', title: `Reset was due ${fmtAbs(resetsAt, now)}` };
    return { text: fmtRel(hrs), title: `Resets ${fmtAbs(resetsAt, now)}` };
}

// The limit card's Resets value: the date and time ("Sun 6 Dec, 23:00", with
// the date even today), the time left in its title. The account meters show
// the time left (resetsCell), so the page does not say the same thing twice.
function resetsAtCell(resetsAt, now, idleText) {
    const hrs = hoursUntil(resetsAt, now);
    if (hrs === null) return { text: idleText || '--', title: '' };
    if (hrs <= 0) return { text: 'reset due', title: `Reset was due ${fmtAbs(resetsAt, now)}` };
    return { text: fmtAbs(resetsAt, now, true), title: `Resets in ${fmtRel(hrs)}` };
}

// The forecast row of a limit card: "Runs out <time>" (amber) when the limit
// is forecast to run out before its reset, otherwise "At reset ~N%" in the
// limit's severity colour. A blocked limit's forecast is muted (cls '').
// Usage cannot pass 100%, so an exhausted limit never shows more at reset.
function forecastRow({ prediction, severity, blocked, now }) {
    const p = prediction;
    const usable = !!(p && !p.low_confidence && !p.stale_data);
    if (usable && p.runs_out_before_reset && p.runs_out_at) {
        return { label: 'Runs out', value: fmtAbs(p.runs_out_at, now), cls: blocked ? '' : 'warning',
                 title: `Forecast: runs out ~${fmtRel(p.hours_early)} before its reset, at the current pace` };
    }
    if (!usable || p.predicted_at_reset === null || p.predicted_at_reset === undefined) {
        return { label: 'At reset', value: '--', cls: '', title: '' };
    }
    const pct = Math.round(Math.min(p.predicted_at_reset, 100));
    return { label: 'At reset', value: `~${pct}%`,
             cls: blocked || severity === 'none' ? '' : severity,
             title: `Forecast: ~${pct}% used at the reset, at the current pace` };
}

// Why an account is "best now". Only promise that every limit lasts to its reset
// when every limit with a reading has a forecast saying so: a missing forecast
// (too little data) or an early run-out must not read as reassurance. Name the
// weekly reset (the quota that expires first is used first); say "soonest" only
// when the server found no other ready account whose week ends sooner.
function bestNowNote(a, now) {
    const keys = ['weekly', 'session', 'model'].filter(k => a[`${k}_remaining`] !== null
                                                       && a[`${k}_remaining`] !== undefined);
    const lasts = !a.early_limit && keys.length > 0
        && keys.every(k => a[`${k}_forecast`] === 'ok');
    const hrs = a.weekly_resets_at ? hoursUntil(a.weekly_resets_at, now) : null;
    let note = 'best now: most headroom';
    if (hrs !== null && hrs > 0) {
        note = a.best_resets_soonest ? `best now: week resets soonest (in ${fmtRel(hrs)})`
                                     : `best now: week resets in ${fmtRel(hrs)}`;
        if (a.weekly_remaining !== null && a.weekly_remaining !== undefined) {
            note += `, ${Math.round(a.weekly_remaining)}% left`;
        }
    }
    return lasts ? note + ', and every limit lasts to its reset' : note;
}

// First line of an account card, from /api/accounts' verdict fields.
function accountVerdictLine(a, now) {
    const name = limitName(a.binding_limit, a.model_name);
    switch (a.verdict) {
    case 'blocked':
        return { cls: 'critical', word: 'Blocked',
                 detail: a.binding_resets_at ? `${name} resets ${fmtAbs(a.binding_resets_at, now)}`
                                             : `${name} limit reached` };
    case 'tight':
        return { cls: 'warning', word: 'Tight', detail: `${name} ${Math.round(100 - a.binding_remaining)}% used` };
    case 'ready':
        // Usable now, but a limit is forecast to run out before its reset: say so in amber.
        if (a.early_limit) {
            return { cls: 'warning', word: 'Ready',
                     detail: `${limitName(a.early_limit, a.model_name)} runs out ~${fmtRel(a.early_hours)} early` };
        }
        return { cls: 'ok', word: 'Ready', detail: `${Math.round(a.binding_remaining)}% left` };
    default:
        return { cls: 'none', word: 'No reading', detail: '' };
    }
}

// Even-pace line ("Even pace" in the legend): even use from 0% at period start to 100% at reset.
// Each point carries periodStartAt frozen at insert time; the fallback period
// length only covers rows that predate that column. Output stays 1:1 aligned
// with the input. Every running window gets its ramp, used or not (Auto 5h
// starts windows before anyone uses them); a reading without a reset has none.
function idealLine(data, fallbackPeriodHours) {
    if (!Array.isArray(data) || data.length < 1) return [];
    const fallbackMs = fallbackPeriodHours * 3600000;
    return data.map(point => {
        const empty = { x: point.x, y: null, periodStart: null };
        if (!point.resetAt) return empty;
        const resetMs = new Date(point.resetAt).getTime();
        const startMs = point.periodStartAt ? new Date(point.periodStartAt).getTime()
                                            : resetMs - fallbackMs;
        if (resetMs - startMs <= 0) return empty;
        const ideal = ((new Date(point.x).getTime() - startMs) / (resetMs - startMs)) * 100;
        return { x: point.x, y: Math.max(0, Math.min(ideal, 100)), periodStart: startMs };
    });
}

// ---- Account bar: balanced rows of equal-width cards ----

// How many ~260px cards (10px gaps) fit a bar `width` px wide; at least one.
// On a phone (`phone`: the CSS phone breakpoint matches) always one: the inline
// --cols the script writes would otherwise override the phone rule's --cols:1.
const CARD_MIN_PX = 260;
const CARD_GAP_PX = 10;
function maxColumns(width, phone) {
    if (phone) return 1;
    return Math.max(1, Math.floor((width + CARD_GAP_PX) / (CARD_MIN_PX + CARD_GAP_PX)));
}

// Columns for n cards: as few rows as fit, then as few columns as fill those
// rows evenly (5 -> 3 + 2, 7 -> 4 + 3), so no last card sits alone.
function balancedColumns(n, maxCols) {
    const max = Math.max(1, maxCols || 1);
    if (!n || n < 1) return 1;
    const rows = Math.ceil(n / max);
    return Math.ceil(n / rows);
}

// ---- History charts: honest range and gaps ----

// The x axis spans the whole selected range (now - range .. now), so a range
// with little data shows how little, instead of stretching it edge to edge.
function xRange(hours, now) {
    const max = (now || new Date()).getTime();
    return { min: max - hours * 3600000, max };
}

function xMs(p) { return p.x instanceof Date ? p.x.getTime() : new Date(p.x).getTime(); }

// A gap is a step longer than 3x the expected sampling interval for a range of
// `hours`: the collector's 2-min poll, or the step of a long range thinned to
// ~2000 points by /api/history (app.HISTORY_CHART_MAX_POINTS); never below
// 10 min. Not the series' own median: a sparse series (a new account, a limit
// that is rarely returned) would hide its long holes behind a long median.
const SAMPLE_INTERVAL_MS = 2 * 60000;
const HISTORY_MAX_POINTS = 2000;
const MIN_GAP_MS = 10 * 60000;
function gapLimit(hours) {
    if (!(hours > 0)) return null;
    const step = Math.max(SAMPLE_INTERVAL_MS, hours * 3600000 / HISTORY_MAX_POINTS);
    return Math.max(MIN_GAP_MS, 3 * step);
}

// Session at long ranges: one peak (max %) per calendar day instead of ~5h
// ramps piling into a solid band. Each peak sits at its day's local midnight;
// with `minMs` (the x axis' lower bound) a partial first day's peak sits at
// that bound instead, so it is not drawn before the range starts.
function dailyPeakEnvelope(data, minMs) {
    const peak = new Map();
    for (const p of data) {
        const d = new Date(p.x);
        d.setHours(0, 0, 0, 0);
        const key = d.getTime();
        const prev = peak.get(key);
        if (prev === undefined || p.y > prev) peak.set(key, p.y);
    }
    const lo = Number.isFinite(minMs) ? minMs : -Infinity;
    return Array.from(peak.keys()).sort((a, b) => a - b)
        .map(k => ({ x: new Date(Math.max(k, lo)), y: peak.get(k) }));
}

// Daily peaks: any calendar day without data breaks the line (36h leaves
// room for 23h/25h DST days).
const DAILY_GAP_MS = 36 * 3600000;

// Insert a null point inside every step longer than `maxGapMs`, so the line
// (with spanGaps off) breaks there instead of drawing across missing data.
function breakGaps(points, maxGapMs) {
    if (!Array.isArray(points) || points.length < 2 || !maxGapMs) return points || [];
    const out = [points[0]];
    for (let i = 1; i < points.length; i++) {
        const a = xMs(points[i - 1]);
        const b = xMs(points[i]);
        if (b - a > maxGapMs) out.push({ x: new Date((a + b) / 2), y: null });
        out.push(points[i]);
    }
    return out;
}

// Whether a series draws anything (gap markers carry y = null).
function hasPoints(data) {
    return Array.isArray(data) && data.some(p => p && p.y !== null && p.y !== undefined);
}

if (typeof module === 'object' && module.exports) {
    module.exports = { bestNowNote, parseTs, fmtAbs, fmtDay, fmtRel, fmtRelSpoken, fmtAgo, hoursUntil,
                       limitSeverity, blockingLimit, limitName, limitVerdict, accountVerdictLine,
                       idealLine, capitalize, forecastRow, paceFraction, resetsCell, resetsAtCell, maxColumns, balancedColumns,
                       xRange, gapLimit, breakGaps, hasPoints, DAILY_GAP_MS, dailyPeakEnvelope };
}
