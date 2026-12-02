# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

One person: the owner, who administers a set of Claude subscription accounts (several Team seats and a Max account) and is the only one who logs in. They check it on a desktop and often on a phone, usually just before or during a work session, to decide where to work next.

## Product Purpose

Claude Usage Dashboard shows, for every connected Claude subscription account, how much of each usage limit is left (5-hour session, 7-day weekly, per-model weekly) and when each limit resets, with history charts and a trend-based prediction. Success is answering three questions at a glance:

1. **Which account should I use right now?** The one with room left on its 5-hour and weekly limits.
2. **Will this account's weekly limit last until it resets?** The prediction warns when the current pace would exceed 100% before the reset.
3. **How has usage developed over time?** History over 1 hour to 2 months, to judge whether the plan and number of accounts are right.

## Positioning

A self-hosted, single-owner view across many Claude subscription accounts at once, read from Anthropic's own OAuth usage endpoint every 2 minutes and kept as per-account history, rather than one account at a time inside claude.ai. It also acts on the accounts (starting 5-hour windows, using limit resets) from the same place.

## Operating Context

- Self-hosted Flask + SQLite app behind a single login; deployed by the owner on their own server and published as an open-source project (MIT) with a deployment guide in the README.
- A collector polls every active account every 2 minutes; the web app only reads the stored snapshots.
- Accounts are added by an OAuth flow (paste `code#state`); Anthropic grants expire about 28 days after authorization, so accounts need a periodic "Refresh session".
- Used on desktop and phone.

## Capabilities and Constraints

- Dashboard: account bar with live limits for every account, status cards (weekly, session, per-model), prediction cards, and three history charts (weekly, session, per-model) with ranges 1h / 6h / 24h / 3d / 7d / 14d / 1m / 2m.
- Accounts page: add, rename, enable/disable, delete, refresh session; **Start 5h** (manual window start), **Auto 5h** (automatic window start per account), **Limit resets** (spend an Anthropic usage-limit reset). These are secondary to the monitoring purpose.
- Every write action against Anthropic (Start 5h, Auto 5h, Limit resets) is consequential: it uses real quota or an irreversible reset, and Anthropic rate-limits and may penalise automated traffic. The UI must make such actions deliberate and show their outcome or reason for failure.
- Must work on a phone: about 390 px wide with no horizontal scrolling.
- All UI text, messages and repository content are in English.
- The version is shown only after login (header chip and footer); the login screen does not reveal it.

## Evidence on Hand

- `screenshot-dark.png` (README screenshot of the dashboard).
- Real usage data exists only in the owner's private database; there are no testimonials, customers or public metrics, and none may be invented.

## Product Principles

1. The answer comes first: which account has room, and when limits reset, must be readable without interpretation.
2. Every number states its time frame: a limit, its reset time, and how fresh the reading is belong together.
3. Actions that cost quota or cannot be undone are deliberate and report what actually happened.
4. Phone use is first-class, not a fallback.
5. Honest gaps: missing or stale readings are shown as such, never silently filled in.
