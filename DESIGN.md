---
name: Claude Usage Dashboard
description: Precise, technical readout of Claude subscription limits across many accounts, readable on a phone.
colors:
  bg: "#0a0e12"
  panel: "#0f161d"
  panel-2: "#0a1018"
  border: "#15202b"
  text: "#cfd3d6"
  mid: "#8499ab"
  label: "#7a8fa5"
  accent: "#22d3ee"
  accent-soft: "rgba(34,211,238,.10)"
  accent-border: "rgba(34,211,238,.35)"
  ok: "#10b981"
  warn: "#f5a524"
  crit: "#f43f5e"
  line-model: "#a78bfa"
typography:
  display:
    fontFamily: "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"
    fontSize: "1.9rem"
    fontWeight: 700
    letterSpacing: "-0.02em"
  title:
    fontFamily: "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"
    fontSize: "0.86rem"
    fontWeight: 600
    letterSpacing: "0.02em"
  body:
    fontFamily: "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Oxygen, Ubuntu, sans-serif"
    fontSize: "0.88rem"
    fontWeight: 400
  data:
    fontFamily: "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"
    fontSize: "0.72rem"
    fontWeight: 400
  label:
    fontFamily: "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"
    fontSize: "0.62rem"
    fontWeight: 400
    letterSpacing: "0.1em"
rounded:
  chip: "6px"
  control: "7px"
  input: "8px"
  card: "9px"
  dialog: "12px"
  round: "50%"
spacing:
  tight: "7px"
  base: "14px"
  page: "22px"
components:
  button-ghost:
    backgroundColor: "rgba(255,255,255,.045)"
    textColor: "{colors.mid}"
    typography: "{typography.data}"
    rounded: "{rounded.chip}"
    padding: "5px 11px"
  button-ghost-hover:
    textColor: "{colors.accent}"
  button-accent:
    backgroundColor: "{colors.accent-soft}"
    textColor: "{colors.accent}"
    typography: "{typography.data}"
    rounded: "{rounded.control}"
    padding: "6px 13px"
  button-danger:
    backgroundColor: "{colors.panel}"
    textColor: "{colors.crit}"
    typography: "{typography.data}"
    rounded: "{rounded.control}"
    padding: "6px 13px"
  chip-type:
    backgroundColor: "{colors.accent-soft}"
    textColor: "{colors.accent}"
    rounded: "{rounded.chip}"
    padding: "3px 9px"
  chip-meta:
    textColor: "{colors.label}"
    rounded: "{rounded.chip}"
    padding: "3px 9px"
  chip-warn:
    textColor: "{colors.warn}"
    rounded: "{rounded.chip}"
    padding: "3px 9px"
  card:
    backgroundColor: "{colors.panel}"
    textColor: "{colors.text}"
    rounded: "{rounded.card}"
    padding: "15px 16px"
  input:
    backgroundColor: "{colors.panel-2}"
    textColor: "{colors.text}"
    rounded: "{rounded.input}"
    padding: "11px 14px"
---

# Design System: Claude Usage Dashboard

## Overview

**Creative North Star: "Cyan Terminal"**

The interface reads like a terminal session that happens to draw charts: near-black slate surfaces, a single cyan signal colour, and monospace type for everything that is a number, a label or a control. It is an instrument, not a page. Each account is reduced to the readings that answer its questions (how much of each limit is left, and when it resets), and every reading sits next to its time frame.

The system is precise and technical. Hierarchy comes from type size, weight and colour steps on a dark ground, not from decoration: uppercase micro-labels name each block, large tabular monospace figures carry the headline values, and colour appears only when it means something (the active or actionable item, or the state of a limit). Depth comes from tonal steps between the page and its panels; shadows are kept for layers that float.

It is built to be read on a phone as well as a desktop. Below 600px wide, rows become a fixed grid, action buttons become a two-column grid of large tap targets, and nothing scrolls sideways at 390px.

**Key Characteristics:**
- Monospace for numbers, labels, chips and buttons; a system sans only for names and running text.
- One accent hue (Signal Cyan) for active, selected and actionable things.
- Three fixed state colours (emerald, amber, rose) for ok, warning and critical, used the same way everywhere.
- Flat tonal panels; shadows only on floating layers and hover lift.
- Small, consistent radii (6 to 12px) and 1px hairline borders.
- Phone-first responsiveness: one column, two-column button grids, no horizontal scroll.

## Colors

A near-black slate ground with one cyan signal and a fixed state triad; everything else is a grey-blue step.

### Primary
- **Signal Cyan** (`accent`): the only accent. It marks the active or selected item (active account card, active time range, an Auto 5h toggle that is on), actionable primary buttons (Refresh, Log in), the account-type chip, step numbers, and the weekly chart line. Its tinted fill (`accent-soft`) and border (`accent-border`) form every "on" state.

### Secondary
- **Model Violet** (`line-model`): reserved for the per-model chart series and its legend. It never appears on controls.

### Neutral
- **Night Ink** (`bg`): the page ground.
- **Panel Slate** (`panel`): cards, chart containers, the accounts panel, toasts and dialogs; one tonal step above the ground.
- **Deep Well** (`panel-2`): recessed areas inside panels, such as meter tracks and input fields.
- **Hairline** (`border`): 1px borders, row dividers and chart grid lines.
- **Readout White** (`text`): primary values and account names.
- **Steel** (`mid`): secondary text, idle button labels, chart titles.
- **Dim Steel** (`label`, #7a8fa5): micro-labels, units, e-mails, chart axes, meta chips. Lightened from #5b7083 (2026-12-02) to pass AA everywhere dim text sits: 5.46:1 on Panel Slate, 5.81:1 on Night Ink, 4.55:1 on the active account card (accent-soft over panel).

### State
- **Emerald OK** (`ok`): a limit with room left, healthy dots, the session chart line.
- **Amber Warning** (`warn`): a limit getting tight, the grant-age warning, the Auto 5h attention chip, stale-reading outlines, the Target line and reset ticks.
- **Rose Critical** (`crit`): a limit at or near exhaustion, "will exceed" predictions, destructive actions (Delete, Logout), re-auth required.

### Named Rules
**The Signal Rule.** Signal Cyan means "this is active or actionable". It is never used as decoration, a background wash or a second chart colour.

**The State Triad Rule.** Emerald, amber and rose mean ok, warning and critical, and only that. A dot, a meter fill, a value and a badge describing the same state use the same colour.

## Typography

**Display Font:** system monospace stack (`ui-monospace, SFMono-Regular, Menlo, Consolas, monospace`)
**Body Font:** system sans stack (`-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, …`)
**Label/Mono Font:** the same monospace stack

**Character:** Platform-native and zero-download. The monospace does almost all the work (about 40 of 41 font-family declarations), so figures line up like a terminal readout; the sans appears only where people read names and sentences.

### Hierarchy
- **Display** (700, 1.9rem, −0.02em): the headline value of a status card (for example "12.0 % used"). Its unit follows in Dim Steel at 0.8rem, weight 400.
- **Title** (600, 0.86rem, monospace): account names on dashboard account cards. Account names in the accounts list use the body sans at weight 600.
- **Body** (400, 0.88rem, sans): account rows, step instructions, running text.
- **Data** (400 to 600, 0.72–0.8rem, monospace): buttons, key/value lists, toasts, meter values, chart titles.
- **Label** (400, 0.62–0.68rem, uppercase, 0.1–0.14em tracking): section labels ("CONNECTED ACCOUNTS"), card headings ("WEEKLY · 7D"), form labels. Chips use 0.66rem with 0.05–0.08em tracking.

### Named Rules
**The Readout Rule.** Numbers, labels, chips and controls are monospace. The sans is only for names and sentences.

## Layout

A centred column up to 1320px wide with 22px page padding. Sections stack vertically, each introduced by an uppercase section label. Status, prediction and account cards use three-column grids with 14px gaps; charts are full-width panels with a fixed 280px plot height. The accounts list is a single panel of rows separated by hairlines; each row puts the status dot, name and grant chip, e-mail and type chip on the left and the action buttons, pushed right, in one line.

Breakpoints step down at 768, 600, 480 and 380px. At 600px and below, account rows switch to a fixed grid (dot, identity, type chip, then chips, then actions) and action buttons become a two-column grid with 9px vertical padding for touch. Every page must hold at 390px with no horizontal overflow.

Spacing rhythm: 7px between inline controls, 14px between cards and row items, 22px around the page and below the header.

### Named Rules
**The One-Line Row Rule.** An account row keeps one line of controls at desktop width. Healthy secondary status goes into a tooltip; only a state that needs attention earns a visible chip.

## Elevation & Depth

Flat by default. Depth is tonal: Night Ink ground, Panel Slate surfaces, Deep Well recesses, separated by hairline borders rather than shadows. Shadows appear only on layers that float above the page (toasts and confirm dialogs) and as a small lift when a dashboard account card is hovered. State dots glow with a 7px halo in their own state colour.

### Shadow Vocabulary
- **Dialog** (`box-shadow: 0 10px 32px rgba(0,0,0,.5)`): confirm dialogs.
- **Toast** (`box-shadow: 0 4px 16px rgba(0,0,0,.4)`): toast notifications.
- **Hover lift** (`box-shadow: 0 3px 10px rgba(0,0,0,.35)` with `translateY(-1px)`): dashboard account cards on hover.
- **State glow** (`box-shadow: 0 0 7px <state colour>`): status dots.
- **Stale outline** (`box-shadow: inset 0 0 0 1px rgba(245,165,36,.32)`): a status card showing a carried-over reading.

### Named Rules
**The Flat Panel Rule.** Resting panels never carry a drop shadow. Shadows are for floating layers and hover feedback only.

## Shapes

Small, consistent rounding with 1px hairline borders. Chips and small buttons use 6px, header controls 7px, inputs 8px, cards and chart panels 9px, dashboard account cards 10px, and the login box 12px. Dots, radios and step numbers are full circles. Meter tracks and fills use 3px. Nothing is pill-shaped or sharp-cornered.

## Components

### Buttons
Quiet, bordered, monospace.
- **Shape:** gently rounded (6px in lists, 7px in the header).
- **Ghost (default):** faint white fill, Steel label, hairline border, 5px 11px padding. On hover the border and label turn Signal Cyan.
- **Accent:** Signal Cyan label on the tinted cyan fill with the cyan border. Used for Refresh, the login button, the active time range and an Auto 5h toggle that is on.
- **Danger:** Rose label (and on hover a faint rose fill) for Logout and Delete.
- **Toggle:** the Auto 5h toggle keeps one width whether on or off, and states its value in its label ("Auto 5h: on").
- **Transitions:** 0.15s on all properties.

### Chips
- **Type chip:** uppercase account type (TEAM, MAX) in Signal Cyan on the tinted fill with the cyan border, 0.66rem, 3px 9px.
- **Meta chip:** "grant 22d" in Dim Steel with a hairline border, on the account-name line; it turns amber when the grant is 25 days or older.
- **Attention chip:** amber text and amber border; shown only when Auto 5h needs attention. Long text is cut with an ellipsis and repeated in full in the tooltip.

### Cards / Containers
- **Corner Style:** 9px (dashboard account cards 10px).
- **Background:** Panel Slate on Night Ink.
- **Shadow Strategy:** none at rest (see Elevation & Depth).
- **Border:** none on status, prediction and chart cards; a hairline on account cards, the brand chip and the version chip.
- **Internal Padding:** 15px 16px.

### Inputs / Fields
- **Style:** Deep Well fill, hairline border, 8px radius, 11px 14px padding, Readout White text.
- **Focus:** the border turns Signal Cyan; no glow.
- **Labels:** uppercase monospace micro-labels in Steel above the field.

### Navigation
The header carries the brand chip (a ">_" glyph in Signal Cyan with the product name) and the version chip (shown only after login) on the left, and the Dashboard or Accounts and Logout buttons on the right. Time ranges (1h to 2m) are a row of ghost buttons; the active range takes the accent treatment.

### Account card (signature)
The dashboard's account switcher: a Panel Slate card per account with a radio dot, the name in the monospace title style, the type chip, and one meter row per limit (label, 6px Deep Well track with a state-coloured fill, an amber tick at the ideal pace, the percent, and the time to reset). The selected card takes the accent fill and border.

### Status card (signature)
An uppercase heading with a state dot, a 1.9rem monospace headline value, a progress meter, and a footer line with "% left" and the reset time in Dim Steel.

### Toast and confirm dialog
Toasts float bottom-centre on Panel Slate with the toast shadow and an icon in the state colour. Confirm dialogs are Panel Slate panels on a dimmed backdrop with the dialog shadow; the confirming button takes the accent (or danger) treatment.

## Do's and Don'ts

### Do:
- **Do** set every number, label, chip and button in the monospace stack (The Readout Rule).
- **Do** use Signal Cyan only for what is active, selected or actionable (The Signal Rule).
- **Do** use emerald, amber and rose only for ok, warning and critical, identically across dots, meters, values and badges (The State Triad Rule).
- **Do** put each limit's reset time or time-to-reset next to its value.
- **Do** keep account rows to one line of controls; move healthy status into tooltips and show a chip only for states that need attention (The One-Line Row Rule).
- **Do** check every page at 390px wide with no horizontal overflow, and give touch targets the two-column grid below 600px.

### Don't:
- **Don't** put drop shadows on resting panels; shadows belong to toasts, dialogs and hover lift (The Flat Panel Rule).
- **Don't** introduce a second accent hue for controls; Model Violet is for its chart series only.
- **Don't** use rose for anything other than critical states and destructive actions.
- **Don't** let a status line add a second line to every account row.
