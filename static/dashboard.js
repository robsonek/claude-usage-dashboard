// Dashboard page: account switcher, one card per limit, history charts.
// Pure helpers (time formats, verdicts, even-pace line) live in dashboard-logic.js,
// loaded first: capitalize, fmtAbs, fmtRel, fmtRelSpoken, fmtAgo,
// hoursUntil, limitSeverity, blockingLimit, limitName, limitVerdict,
// maxColumns, balancedColumns,
// xRange, gapLimit, breakGaps, hasPoints, DAILY_GAP_MS, paceFraction, resetsCell,
// accountVerdictLine, bestNowNote, idealLine.

const $ = id => document.getElementById(id);

function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;     // textContent = no HTML injection
    return node;
}

// localStorage can throw (private mode, blocked site data); it only holds
// conveniences, so a failure just means the default.
function recall(key) {
    try { return localStorage.getItem(key); } catch (e) { return null; }
}
function remember(key, value) {
    try { localStorage.setItem(key, value); } catch (e) { /* not persisted */ }
}

// JSON fetch that tells a failed request apart from an answer. A session that
// expired redirects to the login HTML, which counts as a failure too.
async function getJson(url) {
    const res = await fetch(url, { headers: { Accept: 'application/json' } });
    const type = res.headers.get('content-type') || '';
    if (!type.includes('application/json')) throw new Error(`HTTP ${res.status}`);
    const body = await res.json();
    return { ok: res.ok, status: res.status, body };
}

// ---- Load failures: shown where the data would be, never only in the console ----
const failures = { accounts: false, current: false, prediction: false, history: false };
const RETRY_NOTE = 'Showing the last data, not updated. Retrying every 30 s.';

function setFailed(key, failed, error) {
    if (failed && error) console.warn(`Dashboard: ${key} load failed:`, error);
    failures[key] = failed;
    renderErrors();
}

function showError(id, text) {
    const node = $(id);
    node.textContent = text;
    node.hidden = !text;
}

function renderErrors() {
    showError('accounts-error', failures.accounts ? `Couldn't load the accounts. ${RETRY_NOTE}` : '');
    // With a single account the section is hidden; a failed load must still be seen.
    if (failures.accounts) $('account-section').hidden = false;
    const what = [failures.current && 'the latest reading', failures.prediction && 'the forecast']
        .filter(Boolean).join(' or ');
    showError('status-error', what ? `Couldn't load ${what}. ${RETRY_NOTE}` : '');
    showError('charts-error', failures.history ? `Couldn't load the history. ${RETRY_NOTE}` : '');
    updateFreshness(lastSnapshotTs);
}

function anyFailed() {
    return Object.values(failures).some(Boolean);
}

// Freshness pill: snapshots arrive every ~2 min. Green when fresh, amber when
// several cycles late, rose when the collector stalled or a load failed.
function updateFreshness(ts) {
    const box = $('freshness');
    const txt = $('fresh-text');
    if (anyFailed()) {
        box.className = 'freshness error';
        txt.textContent = 'update failed';
        return;
    }
    if (!ts) { box.className = 'freshness'; txt.textContent = '--'; return; }
    const ageMin = Math.max(0, Math.round((Date.now() - new Date(ts).getTime()) / 60000));
    let cls = 'fresh';
    if (ageMin > 30) cls = 'dead';
    else if (ageMin >= 12) cls = 'stale';
    box.className = 'freshness ' + cls;
    txt.textContent = ageMin < 1 ? 'now' : (fmtAgo(ts) || '--');
}

// Screen-reader announcement of a refresh result (polite live region): on
// first load, account switch and manual Refresh, and when loading starts or
// stops failing -- not on every background snapshot.
let lastAnnounced = '';
function announce(force) {
    const failed = anyFailed();
    const state = failed ? 'failed' : 'ok';
    if (!force && state === lastAnnounced) return;
    lastAnnounced = state;
    const text = failed ? 'Update failed — showing the last data' : `Updated ${fmtAbs(new Date())}`;
    const live = $('live');
    live.textContent = '';
    setTimeout(() => { live.textContent = text; }, 50);
}

// ---- Account switcher ----
let currentAccount = recall('account_id');
let showDisabled = recall('show_disabled') === '1';
let allAccounts = [];
let activeAccounts = [];
let disabledAccounts = [];

const METERS = [
    { key: 'weekly', label: 'Weekly', period: 168 },
    { key: 'session', label: 'Session', period: 5 },
    { key: 'model', label: null, period: 168 },
];

// One meter row: label, track with fill and pace tick, % used, time to reset.
// A missing reading draws an empty hatched track and says so, never a bar.
// Colour comes from limitSeverity, like the limit cards; `blocked` = another
// limit is exhausted (rose fill, muted value).
function accountMeter(lbl, remaining, forecast, resetsAt, periodStart, periodHours, blocked) {
    const row = el('span', 'acc-mini-meter');
    const track = el('span', 'acc-mini-bar');
    const fill = el('span', 'acc-mini-fill');
    track.append(fill);
    if (remaining === null || remaining === undefined) {
        row.classList.add('no-reading');
        fill.style.width = '0';
        row.append(el('span', 'm-lbl', lbl), track, el('span', 'm-val m-none', 'no reading'));
        return row;
    }
    const used = Math.round(100 - remaining);
    const hrsLeft = resetsAt ? hoursUntil(resetsAt) : null;
    const cls = limitSeverity({ used: 100 - remaining, forecast, blocked,
                                resetPassed: hrsLeft !== null && hrsLeft <= 0 });
    fill.classList.add(cls);
    fill.style.width = Math.max(0, Math.min(used, 100)) + '%';
    // A blocked limit's own number is out of play: no colour on the value.
    const val = el('span', 'm-val ' + (blocked ? 'none' : cls), `${used}%`);
    const eta = el('span', 'm-eta');
    if (resetsAt) {
        eta.textContent = resetsCell(resetsAt).text;
        // Pace tick: where the bar would be now at an even burn rate
        // (mirrors the charts' amber Even pace line).
        const frac = paceFraction(resetsAt, periodStart, periodHours);
        if (frac !== null) {
            const tick = el('span', 'acc-mini-tick');
            tick.style.left = (frac * 100) + '%';
            track.append(tick);
        }
    }
    row.append(el('span', 'm-lbl', lbl), track, val, eta);
    return row;
}

function meterFields(a, key) {
    return {
        remaining: a[`${key}_remaining`], resetsAt: a[`${key}_resets_at`],
        start: a[`${key}_period_start`], forecast: a[`${key}_forecast`],
    };
}

// The selectable card's accessible name, read as sentences.
function accountSentence(a, v) {
    const type = a.account_type && a.account_type !== 'unknown' ? `, ${capitalize(a.account_type)}` : '';
    const parts = [`${a.label}${type}.`, `${v.word}${v.detail ? ', ' + v.detail : ''}.`];
    for (const m of METERS) {
        const f = meterFields(a, m.key);
        const name = m.label || capitalize(a.model_name) || 'Model';
        if (f.remaining === null || f.remaining === undefined) {
            parts.push(`${name} no reading.`);
            continue;
        }
        const hrs = f.resetsAt ? hoursUntil(f.resetsAt) : null;
        const when = hrs === null ? '' : (hrs > 0 ? `, resets in ${fmtRelSpoken(hrs)}` : ', reset due');
        parts.push(`${name} ${Math.round(100 - f.remaining)}% used${when}.`);
    }
    if (a.best_now) parts.push('Best now.');
    if (!a.is_active) {
        const age = fmtAgo(a.last_reading_at);
        parts.push(`Disabled, ${age ? 'last read ' + age : 'never read'}.`);
    }
    return parts.join(' ');
}

// Hover text for an account card: the verdict sentence, plus why it is "best now".
function cardTooltip(a, v) {
    let text = v.word + (v.detail ? ` · ${v.detail}` : '');
    if (a.best_now) text += ' — ' + bestNowNote(a);
    return text;
}

// One card per account, active or disabled: verdict dot, meters, and the
// whole card selects the account (a stretched button inside the H3).
function accountCard(a) {
    const selected = String(a.id) === String(currentAccount);
    const v = accountVerdictLine(a);
    const card = el('div', 'acc-mini');
    card.classList.toggle('active', selected);
    card.classList.toggle('is-blocked', a.verdict === 'blocked');
    card.classList.toggle('is-off', !a.is_active);

    const head = el('h3', 'acc-mini-label');
    const btn = el('button', 'acc-mini-btn');
    btn.type = 'button';
    btn.dataset.accountId = String(a.id);
    btn.setAttribute('aria-pressed', selected ? 'true' : 'false');
    btn.setAttribute('aria-label', accountSentence(a, v));
    btn.addEventListener('click', () => switchAccount(a.id));
    // The verdict is a coloured dot next to the name; the full sentence lives in
    // the card's tooltip (the stretched button covers the whole card).
    btn.title = cardTooltip(a, v);
    const vdot = el('span', 'acc-vdot ' + v.cls);
    vdot.setAttribute('aria-hidden', 'true');
    btn.append(el('span', 'acc-mini-radio'), el('span', 'acc-mini-name', a.label), vdot);
    head.append(btn);
    // Everything below repeats the button's label visually; hide it from
    // screen readers so the card is read once.
    if (a.best_now) {
        const best = el('span', 'acc-best', 'best now');
        best.setAttribute('aria-hidden', 'true');
        head.append(best);
    }
    if (a.account_type && a.account_type !== 'unknown') {
        const type = el('span', 'acc-mini-type', a.account_type);
        type.setAttribute('aria-hidden', 'true');
        head.append(type);
    }

    // Exhausted limits (and what they block) use the same rule as the limit cards.
    const exhausted = {};
    for (const m of METERS) {
        const f = meterFields(a, m.key);
        const hrs = f.resetsAt ? hoursUntil(f.resetsAt) : null;
        exhausted[m.key] = f.remaining !== null && f.remaining !== undefined && f.remaining <= 0
            && !(hrs !== null && hrs <= 0);
    }
    const meters = METERS.map(m => {
        const f = meterFields(a, m.key);
        const row = accountMeter(m.label || capitalize(a.model_name) || 'Model', f.remaining,
                                 f.forecast, f.resetsAt, f.start, m.period,
                                 blockingLimit(m.key, exhausted) !== null);
        // Blocked account: the exhausted meter stays fully saturated, the others dim.
        if (a.verdict === 'blocked' && !exhausted[m.key]) row.classList.add('is-dimmed');
        row.setAttribute('aria-hidden', 'true');
        return row;
    });
    card.append(head, ...meters);

    if (!a.is_active) {
        const age = fmtAgo(a.last_reading_at);
        const line = el('p', 'acc-lastread', `Disabled · ${age ? 'last read ' + age : 'never read'}`);
        line.setAttribute('aria-hidden', 'true');
        card.append(line);
    }
    return card;
}

async function loadAccountBar() {
    try {
        const { ok, body } = await getJson('/api/accounts');
        if (!ok || !Array.isArray(body)) throw new Error('unexpected answer');
        allAccounts = body;
        activeAccounts = body.filter(a => a.is_active);
        disabledAccounts = body.filter(a => !a.is_active);
        // Every account with history is selectable, disabled ones included. The
        // stored id is only corrected when that account no longer exists.
        if (!currentAccount || !body.some(a => String(a.id) === String(currentAccount))) {
            const fallback = activeAccounts[0] || body[0];
            if (fallback) {
                currentAccount = String(fallback.id);
                remember('account_id', currentAccount);
            }
        }
        renderAccountBar();
        setFailed('accounts', false);
    } catch (error) {
        setFailed('accounts', true, error);
    }
}

// Re-rendering replaces every card button, which would drop keyboard focus
// to <body>: when focus was on a card, put it back on the same account's card.
function focusedAccountId() {
    const el = document.activeElement;
    if (!el || !el.closest || !el.closest('#account-bar, #account-bar-disabled')) return null;
    return el.dataset && el.dataset.accountId ? el.dataset.accountId : null;
}

function restoreAccountFocus(id) {
    if (!id) return;
    const btn = Array.from(document.querySelectorAll('.acc-mini-btn'))
        .find(b => b.dataset.accountId === id);
    if (btn) btn.focus({ preventScroll: true });
}

// Balanced rows of equal-width cards, each bar on its own (5 active -> 3 + 2
// even when the disabled bar is open), from how many ~260px cards fit;
// recomputed on every render, on Show/Hide disabled and on resize.
// Phones get one column: the same breakpoint as the CSS phone rule, which the
// inline --cols would otherwise override.
const phoneLayout = window.matchMedia('(max-width: 599.98px)');
function layoutAccountBars() {
    const bars = [$('account-bar'), $('account-bar-disabled')];
    const cs = getComputedStyle(bars[0]);
    const width = $('account-section').clientWidth
        - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
    const maxCols = maxColumns(width, phoneLayout.matches);
    for (const b of bars) {
        const cols = b.hidden ? 1 : balancedColumns(b.children.length, maxCols);
        b.style.setProperty('--cols', String(cols));
    }
}

function renderAccountBar() {
    const focusId = focusedAccountId();
    const bar = $('account-bar');
    $('account-section').hidden = allAccounts.length <= 1;
    bar.hidden = activeAccounts.length === 0;
    bar.replaceChildren(...activeAccounts.map(accountCard));
    renderDisabledAccounts();
    renderSelectedHeader();
    layoutAccountBars();
    restoreAccountFocus(focusId);
}

// The limits section names whose numbers these are: "<Label> · <TYPE>".
function renderSelectedHeader() {
    const acc = allAccounts.find(a => String(a.id) === String(currentAccount));
    if (!acc) return;
    $('selected-name').textContent = acc.label;
    const type = acc.account_type && acc.account_type !== 'unknown' ? ` · ${acc.account_type.toUpperCase()}` : '';
    $('selected-type').textContent = type + (acc.is_active ? '' : ' · disabled');
}

function switchAccount(id) {
    currentAccount = String(id);
    remember('account_id', currentAccount);
    renderAccountBar();
    refreshAll(true);
}

// ---- Disabled accounts ----
// Collapsed behind a toggle so the switcher stays about polled accounts; the
// choice lives in localStorage so the heartbeat re-render keeps it.
function viewingDisabled() {
    return disabledAccounts.some(a => String(a.id) === String(currentAccount));
}

function toggleDisabledAccounts() {
    const collapsing = showDisabled || viewingDisabled();
    showDisabled = !collapsing;
    remember('show_disabled', showDisabled ? '1' : '0');
    if (collapsing && viewingDisabled()) {
        // Collapsing the panel the dashboard is reading from would strand the
        // selection off-screen: hand it to an active account (or stay open).
        const fallback = activeAccounts[0];
        if (!fallback) {
            showDisabled = true;
            remember('show_disabled', '1');
        } else {
            switchAccount(fallback.id);
            return;
        }
    }
    renderDisabledAccounts();
    layoutAccountBars();
}

function renderDisabledAccounts() {
    const btn = $('disabled-toggle');
    const bar = $('account-bar-disabled');
    bar.replaceChildren();
    if (!disabledAccounts.length) {
        btn.hidden = true;
        bar.hidden = true;
        return;
    }
    const open = showDisabled || viewingDisabled();
    btn.hidden = false;
    btn.textContent = `${open ? 'Hide' : 'Show'} disabled (${disabledAccounts.length})`;
    btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    bar.hidden = !open;
    if (open) bar.replaceChildren(...disabledAccounts.map(accountCard));
}

function accountQuery() {
    return currentAccount ? `account=${encodeURIComponent(currentAccount)}` : '';
}

// ---- Limit cards: one per limit, the reading plus its forecast ----
const LIMIT_KEYS = ['weekly', 'session', 'model'];
const API_KEY = { weekly: 'weekly', session: 'session', model: 'model_specific' };
const PERIOD_HOURS = { weekly: 168, session: 5, model: 168 };
let currentLimits = null;        // /api/current limits (null = no reading)
let currentPredictions = {};     // /api/prediction

function usedOf(q) {
    return q && q.percent_remaining !== null && q.percent_remaining !== undefined
        ? 100 - q.percent_remaining : null;
}

function isExhausted(q) {
    const used = usedOf(q);
    const h = q ? hoursUntil(q.resets_at) : null;
    return used !== null && used >= 100 && !(h !== null && h <= 0);
}

// An exhausted weekly (or model) limit blocks the account even while the
// session limit has room, so the session card must not read as green.
function blockerFor(key, limits) {
    const exhausted = {};
    for (const k of LIMIT_KEYS) exhausted[k] = isExhausted(limits[API_KEY[k]]);
    const other = blockingLimit(key, exhausted);
    if (!other) return null;
    const q = limits[API_KEY[other]];
    return { name: limitName(other, q.model), resetsAt: q.resets_at };
}

function renderLimitCards() {
    const limits = currentLimits || {};
    const m = limits.model_specific && limits.model_specific.model;
    const modelName = m ? capitalize(m) : 'Model';
    $('model-name').textContent = `${modelName} · 7d`;
    $('model-chart-title').textContent = `${modelName} usage (% used)`;
    for (const key of LIMIT_KEYS) {
        setStatusCard(key, limits[API_KEY[key]], currentPredictions[API_KEY[key]], blockerFor(key, limits));
    }
}

// Fill one limit card: verdict sentence, used %, meter, Trend / At reset /
// Resets. Dot, meter, sentence and values share one state colour from
// limitSeverity (State Triad Rule).
function setStatusCard(prefix, q, p, blockedBy) {
    const card = $('card-' + prefix);
    const bar = $(prefix + '-progress');
    const verdict = $(prefix + '-verdict');
    // Toggle only these classes, never reassign className: setStaleBadge owns is-stale.
    card.classList.remove('ok', 'warning', 'critical');
    card.classList.remove('is-blocked', 'is-empty');
    if (!q) {
        // No reading for this limit (and nothing to carry forward): blank the
        // card and clear any stale marker instead of freezing an old value.
        card.classList.add('is-empty');
        verdict.className = 'verdict none';
        verdict.textContent = prefix === 'model' && currentLimits
            ? 'No current per-model limit' : 'No reading for this limit yet';
        $(prefix + '-used').textContent = '--';
        bar.className = 'progress-bar';
        bar.style.width = '0%';
        $(prefix + '-tick').hidden = true;
        for (const kv of ['trend', 'at-reset', 'reset']) $(`${prefix}-${kv}`).textContent = '--';
        $(prefix + '-reset').title = '';
        $(prefix + '-at-reset').className = '';
        $(prefix + '-at-reset').title = '';
        $(prefix + '-at-reset-label').textContent = 'At reset';
        card.title = verdict.textContent;
        setStaleBadge(prefix, null);
        return;
    }
    const used = usedOf(q);
    const v = limitVerdict({ used, resetsAt: q.resets_at, prediction: p, blockedBy });
    const state = v.cls !== 'none' ? v.cls : null;
    const blocked = !!blockedBy && v.text.startsWith('Blocked by');
    if (state) card.classList.add(state);
    if (blocked) card.classList.add('is-blocked');
    verdict.className = 'verdict ' + v.cls;
    verdict.textContent = v.text;
    // The sentence is visually hidden on a card with a reading: the dot and the
    // At reset value carry the colour, the full sentence is the card's tooltip.
    card.title = v.text;

    $(prefix + '-used').textContent = used === null ? '--' : used.toFixed(1);
    bar.className = 'progress-bar' + (state ? ' ' + state : '');
    bar.style.width = (used === null ? 0 : Math.max(0, Math.min(used, 100))) + '%';
    // The same amber even-pace tick as the account meters.
    const tick = $(prefix + '-tick');
    const frac = paceFraction(q.resets_at, q.period_start_at, PERIOD_HOURS[prefix]);
    tick.hidden = frac === null;
    if (frac !== null) tick.style.left = (frac * 100) + '%';

    const forecast = p && !p.low_confidence && !p.stale_data;
    $(prefix + '-trend').textContent = forecast && p.trend_per_hour !== null
        ? `${p.trend_per_hour.toFixed(1)}%/h` : '--';
    // "Runs out <time>" (amber) when the forecast runs out before the reset,
    // else "At reset ~N%" in the limit's colour; muted on a blocked limit.
    const row = forecastRow({ prediction: p, severity: v.cls, blocked });
    $(prefix + '-at-reset-label').textContent = row.label;
    const atReset = $(prefix + '-at-reset');
    atReset.textContent = row.value;
    atReset.title = row.title;
    atReset.className = row.cls ? 'at-reset-' + row.cls : '';
    // Relative like the account cards ("5d 11h"); the absolute time is the title.
    const resets = resetsCell(q.resets_at, undefined, prefix === 'session' ? 'not started' : '--');
    $(prefix + '-reset').textContent = resets.text;
    $(prefix + '-reset').title = resets.title;
    setStaleBadge(prefix, q);
}

// "Last known value" marker: the latest snapshot missed this quota, so
// /api/current carried the previous reading forward tagged stale.
function setStaleBadge(prefix, q) {
    const card = $('card-' + prefix);
    const badge = $(prefix + '-stale');
    if (q && q.stale) {
        card.classList.add('is-stale');
        badge.textContent = '↩ prev' + (q.stale_since ? ' · ' + staleAge(q.stale_since) : '');
        badge.title = q.stale_since
            ? 'Read failed — showing the last value, from ' + fmtAbs(q.stale_since)
            : 'Read failed — showing the last known value';
        badge.hidden = false;
    } else {
        card.classList.remove('is-stale');
        badge.hidden = true;
        badge.textContent = '';
    }
}

// Compact age ("8m", "2h", "3d") of a carried-forward value.
function staleAge(iso) {
    const ageMin = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
    if (ageMin < 1) return 'now';
    if (ageMin < 60) return ageMin + 'm';
    if (ageMin < 1440) return Math.floor(ageMin / 60) + 'h';
    return Math.floor(ageMin / 1440) + 'd';
}

async function updateCurrentStatus() {
    try {
        const { body } = await getJson('/api/current?' + accountQuery());
        setFailed('current', false);
        if (body.error) {
            // No snapshot for this account yet: an answer, not a failure.
            currentLimits = null;
            renderLimitCards();
            $('last-update').textContent = '--';
            updateFreshness(null);
            return null;
        }
        currentLimits = body.limits || {};
        renderLimitCards();
        $('last-update').textContent = body.timestamp ? fmtAbs(body.timestamp) : '--';
        updateFreshness(body.timestamp);
        return body.timestamp || null;
    } catch (error) {
        setFailed('current', true, error);
        return null;
    }
}

async function updatePredictions() {
    try {
        const { ok, body } = await getJson('/api/prediction?' + accountQuery());
        if (!ok) throw new Error('unexpected answer');
        currentPredictions = body || {};
        setFailed('prediction', false);
        renderLimitCards();
    } catch (error) {
        setFailed('prediction', true, error);
    }
}

// ---- Charts ----
const COLORS = { weekly: '#22d3ee', session: '#10b981', model: '#a78bfa', target: '#f5a524',
                 label: '#7a8fa5', mid: '#8499ab', grid: '#15202b' };
const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
const narrow = window.matchMedia('(max-width: 599px)');

// Vertical dotted lines at period boundaries, from chart.$resetMarkerLines
// (a plain instance property: Chart.js's option proxy would hide the array).
const resetMarkersPlugin = {
    id: 'resetMarkers',
    afterDraw(chart) {
        const lines = chart.$resetMarkerLines;
        if (!Array.isArray(lines) || lines.length === 0) return;
        const { ctx, chartArea, scales } = chart;
        const xScale = scales.x;
        if (!xScale) return;
        const color = getComputedStyle(document.documentElement)
            .getPropertyValue('--reset-marker-color').trim() || 'rgba(128,128,128,0.45)';
        ctx.save();
        ctx.beginPath();
        ctx.rect(chartArea.left, chartArea.top, chartArea.right - chartArea.left,
                 chartArea.bottom - chartArea.top);
        ctx.clip();
        ctx.strokeStyle = color;
        ctx.lineWidth = 1;
        ctx.setLineDash([4, 3]);
        for (const iso of lines) {
            const ts = new Date(iso).getTime();
            if (Number.isNaN(ts)) continue;
            const x = xScale.getPixelForValue(ts);
            if (x < chartArea.left || x > chartArea.right) continue;
            ctx.beginPath();
            ctx.moveTo(x, chartArea.top);
            ctx.lineTo(x, chartArea.bottom);
            ctx.stroke();
        }
        ctx.restore();
    }
};
Chart.register(resetMarkersPlugin);
Chart.defaults.color = COLORS.mid;
Chart.defaults.font.family = 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace';
Chart.defaults.borderColor = COLORS.grid;

// Period boundaries from the points' frozen periodStartAt. The marker sits at
// the END of the old cycle (previous point's resetAt): a session period only
// begins at first activity, hours after the limit actually reset. Falls back
// to the new periodStartAt when that resetAt is missing or glitched.
function extractResetMarkers(data) {
    if (!Array.isArray(data) || data.length === 0) return [];
    const out = [];
    let prevStart = null;
    let prevPoint = null;
    for (const p of data) {
        if (!p.periodStartAt) continue;
        if (p.periodStartAt !== prevStart) {
            if (prevStart !== null) {
                const prevResetMs = prevPoint && prevPoint.resetAt
                    ? new Date(prevPoint.resetAt).getTime() : NaN;
                const newStartMs = new Date(p.periodStartAt).getTime();
                out.push(prevResetMs && prevResetMs <= newStartMs ? prevPoint.resetAt : p.periodStartAt);
            }
            prevStart = p.periodStartAt;
        }
        prevPoint = p;
    }
    return out;
}

// Session at long ranges: one peak (max %) per calendar day instead of ~5h
// ramps piling into a solid band.
function dailyPeakEnvelope(data) {
    const peak = new Map();
    for (const p of data) {
        const d = new Date(p.x);
        d.setHours(0, 0, 0, 0);
        const key = d.getTime();
        const prev = peak.get(key);
        if (prev === undefined || p.y > prev) peak.set(key, p.y);
    }
    return Array.from(peak.keys()).sort((a, b) => a - b).map(k => ({ x: new Date(k), y: peak.get(k) }));
}

// Hide segments that cross a period boundary, so neither line draws a
// vertical drop across a reset (Usage is filled: hide the fill too).
const targetSegment = {
    borderColor: ctx => {
        const ds = ctx.chart.data.datasets[ctx.datasetIndex];
        const p0 = ds.data[ctx.p0DataIndex];
        const p1 = ds.data[ctx.p1DataIndex];
        return p0 && p1 && p0.periodStart !== p1.periodStart ? 'transparent' : undefined;
    }
};
function usageCrossesBoundary(ctx) {
    const ds = ctx.chart.data.datasets[ctx.datasetIndex];
    const p0 = ds.data[ctx.p0DataIndex];
    const p1 = ds.data[ctx.p1DataIndex];
    return !!(p0 && p1 && p0.periodStartAt !== p1.periodStartAt);
}
const usageSegment = {
    borderColor: ctx => usageCrossesBoundary(ctx) ? 'transparent' : undefined,
    backgroundColor: ctx => usageCrossesBoundary(ctx) ? 'transparent' : undefined
};

function chartOptions() {
    const axisTitle = text => ({ display: !narrow.matches, text, color: COLORS.mid });
    return {
        responsive: true,
        maintainAspectRatio: false,
        animation: reducedMotion.matches ? false : { duration: 400 },
        interaction: { mode: 'index', intersect: false },
        scales: {
            x: {
                type: 'time',
                time: { unit: 'hour', displayFormats: { hour: 'HH:mm', day: 'EEE d MMM' } },
                grid: { color: COLORS.grid },
                ticks: { color: COLORS.label, maxRotation: 0, autoSkipPadding: 14 },
                title: axisTitle('Time')
            },
            y: {
                min: 0,
                max: 100,
                grid: { color: COLORS.grid },
                ticks: { color: COLORS.label },
                title: axisTitle('% used')
            }
        },
        plugins: {
            legend: {
                display: true,
                position: 'top',
                // Dataset order (Usage, Even pace); `order` would flip it otherwise.
                // A series that draws nothing in this range is not listed.
                labels: { sort: (a, b) => a.datasetIndex - b.datasetIndex,
                          filter: (item, data) => hasPoints(data.datasets[item.datasetIndex].data) }
            },
            tooltip: {
                backgroundColor: '#0f161d',
                titleColor: '#e8f0f5',
                bodyColor: '#e8f0f5',
                borderColor: COLORS.grid,
                borderWidth: 1,
                padding: 12,
                displayColors: true,
                itemSort: (a, b) => b.parsed.y - a.parsed.y,
                callbacks: {
                    title: items => items.length ? fmtAbs(items[0].parsed.x) : '',
                    label: c => c.parsed.y === null ? null : `${c.dataset.label}: ${c.parsed.y.toFixed(1)}%`
                }
            }
        }
    };
}

function chartDatasets(color, fill) {
    // spanGaps off: null points (breakGaps) break the line at missing data.
    const line = { pointRadius: 0, pointHoverRadius: 4, pointHitRadius: 8, tension: 0.1, spanGaps: false };
    return [
        // order: lower draws later (on top) — keep Even pace above Usage.
        { ...line, label: 'Usage', borderColor: color, backgroundColor: fill, fill: true,
          data: [], segment: usageSegment, order: 2 },
        // backgroundColor gives the tooltip and legend swatch the Even pace colour.
        { ...line, label: 'Even pace', borderColor: COLORS.target, backgroundColor: COLORS.target,
          borderDash: [2, 2], fill: false, data: [], segment: targetSegment, order: 1 }
    ];
}

const charts = {};
const CHART_SPECS = {
    weekly: { color: COLORS.weekly, fill: 'rgba(34, 211, 238, 0.12)', name: 'Weekly usage' },
    session: { color: COLORS.session, fill: 'rgba(16, 185, 129, 0.12)', name: 'Session usage' },
    model: { color: COLORS.model, fill: 'rgba(167, 139, 250, 0.12)', name: 'Model usage' },
};

function initCharts() {
    for (const [key, spec] of Object.entries(CHART_SPECS)) {
        charts[key] = new Chart($('chart-' + key).getContext('2d'), {
            type: 'line',
            options: chartOptions(),
            data: { datasets: chartDatasets(spec.color, spec.fill) }
        });
    }
    // Phones: drop the axis titles so the plot keeps its height.
    narrow.addEventListener('change', () => {
        for (const chart of Object.values(charts)) {
            chart.options.scales.x.title.display = !narrow.matches;
            chart.options.scales.y.title.display = !narrow.matches;
            chart.update('none');
        }
    });
    reducedMotion.addEventListener('change', () => {
        for (const chart of Object.values(charts)) {
            chart.options.animation = reducedMotion.matches ? false : { duration: 400 };
        }
    });
}

let currentTimeRange = 24;

function rangeLabel(hours) {
    const btn = document.querySelector(`.time-btn[data-hours="${hours}"]`);
    return btn ? `last ${btn.textContent.trim()}` : `last ${hours}h`;
}

// Fill one chart, or show its in-panel empty state; keep the canvas's text
// alternative in step with what it draws.
function setChart(key, usage, target, markers, emptyText) {
    const chart = charts[key];
    chart.data.datasets[0].data = usage;
    chart.data.datasets[1].data = target;
    chart.$resetMarkerLines = markers;
    chart.update();
    const isEmpty = !hasPoints(usage);
    $('panel-' + key).classList.toggle('is-empty', isEmpty);
    const empty = $(`chart-${key}-empty`);
    empty.hidden = !isEmpty;
    empty.textContent = isEmpty ? emptyText : '';
    const title = $(`${key}-chart-title`).textContent.replace(' (% used)', '');
    let summary;
    if (isEmpty) {
        summary = `${title}, ${rangeLabel(currentTimeRange)}: ${emptyText}.`;
    } else {
        const last = usage[usage.length - 1];
        const n = markers.length;
        summary = `${title}, ${rangeLabel(currentTimeRange)}: latest ${last.y.toFixed(1)}% used at `
            + `${fmtAbs(last.x)}; ${n} reset${n === 1 ? '' : 's'} in range`
            + (hasPoints(target) ? '; Even pace line shown.' : '.');
    }
    $('chart-' + key).setAttribute('aria-label', summary);
}

// Time unit, and the x axis pinned to the whole selected range (now - range .. now).
function applyTimeRange(hours) {
    const { min, max } = xRange(hours);
    for (const chart of Object.values(charts)) {
        Object.assign(chart.options.scales.x.time, { unit: hours >= 72 ? 'day' : 'hour' });
        chart.options.scales.x.min = min;
        chart.options.scales.x.max = max;
    }
}

// A series with its gaps broken (null points where readings are missing).
function withGaps(series) {
    return breakGaps(series, gapLimit(currentTimeRange));
}

function seriesOf(history, apiKey) {
    const out = [];
    for (const record of history) {
        const q = (record.limits || {})[apiKey];
        if (!q || q.percent_remaining === null || q.percent_remaining === undefined) continue;
        out.push({ x: new Date(record.timestamp), y: 100 - q.percent_remaining,
                   resetAt: q.resets_at, periodStartAt: q.period_start_at });
    }
    return out;
}

async function updateCharts(hours = null) {
    if (hours !== null) currentTimeRange = hours;
    let history;
    try {
        const { ok, body } = await getJson(`/api/history?hours=${currentTimeRange}&` + accountQuery());
        if (!ok || !Array.isArray(body)) throw new Error('unexpected answer');
        history = body;
        setFailed('history', false);
    } catch (error) {
        setFailed('history', true, error);       // keep the last drawn data
        return;
    }
    applyTimeRange(currentTimeRange);
    const noModel = currentLimits !== null && !(currentLimits || {}).model_specific;
    const emptyText = 'No readings in this range';

    const weekly = withGaps(seriesOf(history, 'weekly'));
    setChart('weekly', weekly, idealLine(weekly, 168, false), extractResetMarkers(weekly), emptyText);

    // Session: ~5h windows pile up at 1m+, so collapse to a daily peak there.
    // Shorter ranges draw the Even pace line only for windows that saw any use.
    const session = seriesOf(history, 'session');
    charts.session.data.datasets[0].label = currentTimeRange >= 720 ? 'Daily peak' : 'Usage';
    if (currentTimeRange >= 720) {
        // Days without data break the peak line instead of a diagonal across them.
        setChart('session', breakGaps(dailyPeakEnvelope(session), DAILY_GAP_MS), [], [], emptyText);
    } else {
        const gapped = withGaps(session);
        setChart('session', gapped, idealLine(gapped, 5, true), extractResetMarkers(session), emptyText);
    }

    // Old per-model history may still be charted after the limit went away;
    // the card says there is none now.
    const model = withGaps(seriesOf(history, 'model_specific'));
    setChart('model', model, idealLine(model, 168, false), extractResetMarkers(model),
             noModel && !hasPoints(model) ? 'No current per-model limit' : emptyText);
}

// ---- Refresh ----
// New data lands every ~2 min, so a light heartbeat polls the latest
// snapshot and the heavy refresh runs only when it changed (or a load failed).
const POLL_INTERVAL_MS = 30 * 1000;
let lastSnapshotTs = null;

async function refreshHeavy() {
    await Promise.all([updateCharts(), updatePredictions(), loadAccountBar()]);
}

async function heartbeat() {
    const ts = await updateCurrentStatus();
    const retry = failures.history || failures.prediction || failures.accounts;
    if ((ts && ts !== lastSnapshotTs) || retry) {
        if (ts) lastSnapshotTs = ts;
        await refreshHeavy();
    }
    announce(false);
}

async function refreshAll(force) {           // first load, account switch, manual Refresh
    const ts = await updateCurrentStatus();
    if (ts) lastSnapshotTs = ts;
    await Promise.all([updateCharts(), updatePredictions()]);
    announce(force);
}

document.addEventListener('DOMContentLoaded', async () => {
    layoutAccountBars();                     // the loading skeleton too
    window.addEventListener('resize', layoutAccountBars);
    initCharts();
    // Resolve (and correct) currentAccount before the first data fetch, so a
    // stale stored id can't make /api/current?account=N fail on first paint.
    await loadAccountBar();
    refreshAll(false);
    setInterval(heartbeat, POLL_INTERVAL_MS);
    // Re-check as soon as a backgrounded tab is visible again.
    document.addEventListener('visibilitychange', () => { if (!document.hidden) heartbeat(); });
    $('refresh-btn').addEventListener('click', () => {
        refreshAll(true);
        loadAccountBar();
    });
    $('disabled-toggle').addEventListener('click', toggleDisabledAccounts);
    document.querySelectorAll('.time-btn').forEach(btn => {
        btn.addEventListener('click', () => {
            document.querySelectorAll('.time-btn').forEach(b => {
                b.classList.toggle('active', b === btn);
                b.setAttribute('aria-pressed', b === btn ? 'true' : 'false');
            });
            updateCharts(parseInt(btn.dataset.hours, 10));
        });
    });
});
