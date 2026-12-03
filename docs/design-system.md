# Al-Narjis Design System

The 3 December 2026 owner directive applies to all Al-Narjis-controlled materials, including external marketing. Orange, black and near-black are excluded from the brand palette. This supersedes earlier colour directions.

## Core colours

| Use | Value |
|---|---|
| Primary action | `#83d5ce` with marine text `#263d5a` |
| Links and emphasis on light backgrounds | `#21665f` |
| Marine text and deep panels | `#263d5a` and `#2d4968` |
| Light page and consent surfaces | `#fafaf9` and `#eef5fa` |
| Light accents on deep panels | `#a8dfdc` |

Check contrast for text and controls. The public site, cookie consent, our checkout, payment status, branded invoices, demos and social templates follow this palette. Provider-hosted screens and third-party logos belong to their respective providers.

## 1. Brand voice

**Apple-style / Premium SaaS.** Clean, professional interfaces built on a *cinematic luxury*
identity: generous white space, one decisive call to action per view, and motion that
supports reading rather than competing with it.

Arabic is the primary language and the layout is RTL. Type is **Cairo** (see §5).

---

## 3. Spacing & layout — the 8pt grid

All spacing is a multiple of **8px**. `spacing-16` is the default card padding; `spacing-32`
separates top-level sections.

| Token | Value | Typical use |
| --- | --- | --- |
| `--sp-1` | 8px | Icon gaps, chip padding |
| `--sp-2` | 16px | **Default card padding** (`spacing-16`) |
| `--sp-3` | 24px | Inner block gap |
| `--sp-4` | 32px | **Section separation** (`spacing-32`) |
| `--sp-6` | 48px | Card gap in a grid |
| `--sp-8` | 64px | Section padding (tablet) |
| `--sp-12` | 96px | Section padding (desktop) |
| `--sp-16` | 128px | Hero padding, footer breathing room |

- Content max width: **1200px** (`--wrap`), prose 720px.
- Section padding: 96px top/bottom on desktop, 64px tablet, 48px mobile. The 128px value is
  reserved for the hero and footer, not for every section.
- Grid: 12 columns, 24px gutter.

```css
:root {
  --sp-1: 8px;  --sp-2: 16px; --sp-3: 24px; --sp-4: 32px;
  --sp-6: 48px; --sp-8: 64px; --sp-12: 96px; --sp-16: 128px;
  --wrap: 1200px;
}
```

---

## 4. Typography

- **Cairo** is the only family, Arabic and Latin, 400/500/600/700.
  `Tajawal`, `Almarai`, `Manrope`, `IBM Plex Sans Arabic` and `Inter` are retired.
- Display sizes use weight 700 with a slight negative letter-spacing; body copy stays 400 and
  never drops below 16px. Line-height 1.7 for Arabic body, 1.2 for headlines.
- Numerals in tables and prices use `font-variant-numeric: tabular-nums`.

---

## 5. Components

### Buttons

| Class | Style |
| --- | --- |
| `.btn-primary` | `--accent` (`#FF5A36`) background, `#000000` text, `rounded-lg` (12px), weight 600. Hover `--accent-deep`. |
| `.btn-secondary` | Transparent background, 1px `--line` border, `--ink` text, `rounded-lg`. |
| `.btn-ghost` | No border, `--ink-2` text. Tertiary actions only. |

Every button: 48px min touch height, 16px×24px padding, visible `:focus-visible` ring in
`--accent-ink` at 2px offset. Disabled state uses `--ink-3` on `--bg`.

### Cards

- `--surface` background, 1px `--line` border, `rounded-lg` (12px), `--shadow-sm`
  (`0 1px 2px rgba(41,37,36,.06), 0 8px 24px rgba(41,37,36,.04)`).
- Hover lifts 2px and deepens the shadow to `--shadow-md` — never a glow, never a scale
  beyond `1.01`.
- `spacing-16` internal padding as the default.

### Sections

- Scroll-driven reveals: opacity + 16px translate, 600ms `cubic-bezier(.16,1,.3,1)`, staggered
  60ms per child, triggered by `IntersectionObserver` at 20% visibility.
- Every reveal is disabled under `prefers-reduced-motion: reduce`.
- No parallax on text. No autoplaying video with sound.

---

## 6. Support channel & integrations

- **Customer contact is the on-site assistant only; work is delivered by email.** No phone or email is published as a public contact channel; keep the operator legal identity (Ahmed Abdullah Al-Zahrani, FL-272182297).
  Public pages must not publish WhatsApp or Telegram short links, and must not tell visitors
  to message the company on WhatsApp or Telegram.
- The Telegram bot and the WhatsApp Cloud API stay owner-enabled product channels. Their
  routes stay live; do not assume either one is the public contact path.
- `src/services/intent_classify.py` holds the channel-neutral intent classification shared by
  inbound pipelines.
- Outreach drafts are private messages to one lead, never a WhatsApp or Telegram short link; no public page lists a phone or email as a contact channel.

---

## 7. Voice of customer-facing copy

Practical, clear, motivating, direct. No filler.

- Arabic first; English is a translation, not a rewrite.
- Say the price, the deliverable, and the next step. No "revolutionary", "game-changing",
  "unleash", "seamless".
- Never claim customers, results, or metrics that do not exist.

---
