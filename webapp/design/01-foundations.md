# 01 · Foundations: type, color, space, materials, icons, layout

**Owner:** designer 01. **Scope:** the visual foundations every other spec (02–10) builds on. This file sets tokens and base primitives (buttons, fields, icon buttons, the check mark, focus) and their states. Row layout, the "בעגלה" cart section, sheets/modals and motion choreography belong to the other specs. They must consume these tokens and not fork new values.

**Sources applied:** apple-design (system type, size-specific tracking and leading, materials, reduced-motion/transparency/contrast), emil-design-eng (press feedback, custom curves, exact properties, no `transition: all`), mobile-native (16px inputs, tap highlight, `dvh`, safe areas, gated hover, `theme-color` per scheme).

**Primary context:** one hand on a phone inside a supermarket, often in bad light or glare, glancing between shelf and screen. Every decision below favors **legibility at a glance** and **thumb reach** over decoration.

---

## 0. Principles (what to check against)

1. **Color means state.** Green means "action" or "taken". Red means "destructive". Nothing else is colored. Categories are told apart by emoji and order, not by hue. In bad light a second color system would fight the state signal.
2. **Contrast is real, not nominal.** Every text pair passes WCAG AA at 4.5:1. Every meaningful non-text indicator (check ring, check fill, focus ring, field outline in high-contrast mode) passes 3:1. The brand green `#1baf7a` fails both against white, so it is **decorative only** (logo, progress fill, live dot). Interactive green uses the deeper variant `--accent`.
3. **Big, calm, few.** Item names are 18px. Tap targets are at least 44px, and list rows at least 56px. One translucent material at most on screen.
4. **System-native.** System font, iOS-like grouped background, inset grouped cards, SF-style line icons. The app should feel installed, not like a website.

---

## 1. Typography

### 1.1 Font: the system stack (no webfont)

```css
:root {
  --font-ui: system-ui, -apple-system, "SF Hebrew", "Segoe UI", "Noto Sans Hebrew", "Arial Hebrew", Arial, sans-serif;
  --font-emoji: "Apple Color Emoji", "Segoe UI Emoji", "Noto Color Emoji", sans-serif;
}
```

**Why a system stack and not a self-hosted face:**
- **iOS** gets SF Hebrew, which has optical sizing, tuned Hebrew metrics and native feel. This is the Apple look the user asked for. A webfont would make the iPhone look *less* native.
- **Android** `system-ui` resolves to Roboto with Noto Sans Hebrew for Hebrew glyphs, which is clean and has full weights. **Windows** gets Segoe UI, which has Hebrew and a 600 weight.
- It costs zero bytes and needs no change to `sw.js`, so the app still opens offline on first paint with no FOUT.

**Considered and rejected:** Heebo (OFL). The woff2 files already exist on disk at a local fonts folder (`heebo-hebrew-{400,600,700}-normal.woff2`), so no download would be needed. It was rejected because it de-natives iOS, adds about 60 KB across three weights, and needs a SW cache change.

**Fallback if the owner later wants identical rendering on all phones:** copy those three files to `web/fonts/`. Add `@font-face { font-family: "Heebo"; src: url("/fonts/heebo-hebrew-400-normal.woff2") format("woff2"); font-weight: 400; font-display: swap; unicode-range: U+0590-05FF, U+200C-2010, U+20AA, U+25CC, U+FB1D-FB4F; }`, the same for 600 and 700, and the three URLs to the SW precache list. Then put `"Heebo"` first in `--font-ui`. Do **not** do this in this round.

### 1.2 Type scale

Values are in `rem` so that OS and browser text zoom scales the layout too. The root stays `100%`, so 1rem = 16px. **Hebrew tracking stays at 0 at every size.** Hebrew letterforms collide sooner than Latin, so the Latin −0.02em display tightening is deliberately **not** applied. Hierarchy comes from size, weight and leading together.

| Token | px | rem | weight | line-height | Use |
|---|---|---|---|---|---|
| `--t-large` | 30 | 1.875 | 700 | 1.15 | Screen title "רשימת קניות" (main header, login) |
| `--t-title` | 22 | 1.375 | 700 | 1.25 | Sheet/modal titles, celebration message |
| `--t-head` | 17 | 1.0625 | 600 | 1.3 | Category header name, section headers ("בעגלה") |
| `--t-item` | 18 | 1.125 | 400 (500 for unchecked in `prefers-contrast: more`) | 1.35 | **List item name.** Larger than iOS body on purpose, for glance reading in the aisle |
| `--t-body` | 17 | 1.0625 | 400 | 1.45 | Body text, inputs, list rows in sheets (members, lists) |
| `--t-btn` | 16 | 1 | 600 | 1.2 | Button labels |
| `--t-sub` | 15 | 0.9375 | 400 | 1.4 | Secondary text, hints under a sheet title, link previews |
| `--t-foot` | 13 | 0.8125 | 500 | 1.35 | Counts ("3"), progress "4/12 נלקחו", live status, field helper and error text |
| `--t-cap` | 12 | 0.75 | 600 | 1.3 | Smallest allowed. Tags (merge legend, "את/ה", 👑 label). **Nothing smaller than 12px.** |

Each token is set as a full shorthand:

```css
.t-large { font: 700 1.875rem/1.15 var(--font-ui); }
.t-title { font: 700 1.375rem/1.25 var(--font-ui); }
.t-head  { font: 600 1.0625rem/1.3 var(--font-ui); }
.t-item  { font: 400 1.125rem/1.35 var(--font-ui); }
.t-body  { font: 400 1.0625rem/1.45 var(--font-ui); }
.t-btn   { font: 600 1rem/1.2 var(--font-ui); }
.t-sub   { font: 400 0.9375rem/1.4 var(--font-ui); }
.t-foot  { font: 500 0.8125rem/1.35 var(--font-ui); }
.t-cap   { font: 600 0.75rem/1.3 var(--font-ui); }
```

**Numbers:**
- Every count, quantity and progress figure uses `font-variant-numeric: tabular-nums;`, so the counters don't jitter as they change.
- Quantities render as `×2` inside `<bdi class="qty">`, with `.qty { unicode-bidi: isolate; direction: ltr; }`. Without this the bidi algorithm can flip it to `2×` next to Hebrew.
- Progress text reads `4 מתוך 12` (preferred, see microcopy) or `4/12`. The `4/12` form also goes in a `<bdi>`.

### 1.3 Inputs: always 17px (above the 16px iOS zoom threshold)

Every text-entry control uses `font: 400 1.0625rem/1.3 var(--font-ui)`. Selectors that are under 16px today and **must** change:

| Selector (current) | Now | New |
|---|---|---|
| `.smart-add input[type=text]`, `.smart-add input[type=number]` (`#smartInput`, `#smartQty`) | 15px | 17px |
| `.add-row input` (per-category add row) | 15px | 17px |
| `.item .item-qty` (qty field in edit mode) | 14px | 17px |
| `.modal-box input[type=text]`, `input[type=tel]` (`#loginName`, `#loginPhone`, `#existingPhone`, `#promptInput`) | 15px | 17px |
| `.modal-box textarea` (`#pasteText`) | 15px | 17px |

Add this rule as a safety net:

```css
input, textarea, select { font-size: max(1rem, 16px); }
```

Never use `maximum-scale` or `user-scalable=no`.

**Keyboard hints, set as attributes:**

| Field | Attributes |
|---|---|
| Phone fields | `type="tel" inputmode="tel" autocomplete="tel" dir="ltr"`, with CSS `text-align: right` so the digits sit on the RTL side |
| Qty fields | `inputmode="decimal" enterkeyhint="done"` |
| Smart add | `enterkeyhint="send" autocomplete="off" autocorrect="on" autocapitalize="off"` |
| Name | `autocomplete="name" enterkeyhint="next"` |

---

## 2. Color

### 2.1 Theme mechanism (unchanged, so the JS keeps working)

- Light tokens live on `:root`. Dark tokens live on `html[data-theme="dark"]`, exactly as today.
- The JS still decides the theme: the `shop_theme` value if set, otherwise `matchMedia('(prefers-color-scheme: dark)')`.
- Each theme block sets `color-scheme` (`light` / `dark`) so form controls and scrollbars follow.
- Add `<meta name="color-scheme" content="light dark">` to `<head>`.

**`theme-color` values.** The JS swaps `#themeColor` on toggle. The value matches the **top of the page** (the header material), not the brand:

| Theme | `theme-color` |
|---|---|
| Light | `#f2f3f0` |
| Dark | `#0e100f` |

`manifest.webmanifest` should use `background_color: "#f2f3f0"` and `theme_color: "#f2f3f0"`. That file is owned by another agent, so this is a recommendation only.

Theme switching animates `background-color` and `color` on `body` over `var(--dur-fast)` `ease` to avoid an abrupt brightness jump. It is instant under reduced motion.

### 2.2 Tokens

```css
:root {
  color-scheme: light;

  /* surfaces */
  --bg:            #f2f3f0;  /* grouped background (page) */
  --surface:       #ffffff;  /* cards: category groups, cart section */
  --surface-2:     #ffffff;  /* elevated: sheets, modals, popovers (separated by shadow in light) */
  --fill:          #eceee9;  /* inset fields, neutral buttons, emoji tile, segmented track */
  --fill-pressed:  #e1e4de;  /* :active on neutral fills and rows */
  --separator:     #e3e5e0;  /* hairlines between rows (decorative, not meaningful) */

  /* text */
  --ink:           #1a1d1b;  /* primary text (17.0 on surface, 15.7 on bg) */
  --ink-2:         #646a65;  /* secondary text, checked items, placeholders (5.54 surface / 4.97 bg / 4.74 fill) */
  --ink-3:         #8a908b;  /* disabled only (WCAG-exempt); never for readable info */

  /* controls */
  --control-border:#878d88;  /* unchecked check ring, field outline in high-contrast (3.39 surface / 3.04 bg) */

  /* brand + accent */
  --brand:         #1baf7a;  /* logo, progress bar fill, live dot. DECORATIVE ONLY */
  --accent:        #0d7a55;  /* filled buttons, check fill, links, focus ring, accent text (5.34 surface / 4.79 bg) */
  --accent-pressed:#0b6b4a;  /* :active on filled accent (white on it 6.53) */
  --on-accent:     #ffffff;  /* text/glyph on --accent (5.34) */
  --accent-tint:   #e3f5ec;  /* tinted button bg, selected row, success chip (accent text on it 4.71) */

  /* semantic */
  --danger:        #c62828;  /* destructive text/icon (5.62 surface / 5.05 bg); white on it 5.62 */
  --on-danger:     #ffffff;
  --danger-tint:   #fdecea;  /* destructive tinted button bg (danger on it 4.92) */
  --warn-ink:      #8a5a00;  /* offline / read-only notice text */
  --warn-tint:     #fff4dc;  /* (5.43) */

  /* people (gender dots, merge legend) */
  --male:          #2563b8;  /* text/border; white on fill 5.91; on --male-tint 5.14 */
  --male-tint:     #e8f0fb;
  --on-male:       #ffffff;
  --female:        #b8326e;  /* white on fill 5.65; on --female-tint 4.85 */
  --female-tint:   #fbe9f1;
  --on-female:     #ffffff;

  /* third-party */
  --wa:            #25d366;  /* WhatsApp button bg */
  --on-wa:         #06301a;  /* dark text on WA green (7.33). White fails at 1.98 */

  /* toast (always a dark HUD in both themes, never inverted) */
  --toast-bg:      #1f2220;
  --toast-ink:     #f2f4f2;  /* 14.5 */
  --toast-action:  #4fdca6;  /* 9.27 */

  /* overlays + materials */
  --scrim:         rgba(10, 14, 12, 0.36);
  --material-bar:  rgba(242, 243, 240, 0.72);  /* translucent sticky header/bottom bar over --bg */
  --material-edge: rgba(0, 0, 0, 0.06);         /* hairline under/over a material bar when content scrolls beneath */

  /* focus */
  --focus:         #0d7a55;
}

html[data-theme="dark"] {
  color-scheme: dark;

  --bg:            #0e100f;
  --surface:       #1b1d1c;
  --surface-2:     #242725;  /* elevated = lighter in dark (no reliance on shadows) */
  --fill:          #2a2d2b;
  --fill-pressed:  #343835;
  --separator:     #2c2f2d;

  --ink:           #f2f4f2;  /* 15.3 surface / 17.3 bg / 13.7 surface-2 */
  --ink-2:         #a3aaa4;  /* 7.14 surface / 6.35 surface-2 / 5.86 fill */
  --ink-3:         #6f756f;  /* disabled only */

  --control-border:#7c837d;  /* 4.36 surface / 3.88 surface-2 / 4.91 bg */

  --brand:         #1baf7a;  /* 6.02 on surface: may also be used as non-text indicator in dark */
  --accent:        #34d39a;  /* bright tint in dark (8.82 surface / 7.85 surface-2 / 9.94 bg) */
  --accent-pressed:#22b884;
  --on-accent:     #07231a;  /* dark text on bright green (8.64). White on #34d39a fails */
  --accent-tint:   #12392a;  /* accent-tint text in dark uses --accent-tint-ink */

  --danger:        #ff6961;  /* 6.77 bg / 5.35 surface-2 */
  --on-danger:     #2a0705;  /* 6.58 */
  --danger-tint:   #3a1614;  /* text on it: #ff8a80 (7.05), use --danger-tint-ink */
  --warn-ink:      #ffcf66;
  --warn-tint:     #3a2c0c;  /* 9.30 */

  --male:          #7fb2ff;  /* 7.84 surface */
  --male-tint:     #16243a;  /* 7.21 */
  --on-male:       #0b1a2e;  /* 8.09 */
  --female:        #ff8fbf;  /* 8.02 surface */
  --female-tint:   #3a1626;  /* 7.51 */
  --on-female:     #33061a;  /* 8.41 */

  --wa:            #25d366;
  --on-wa:         #06301a;

  --toast-bg:      #2c302e;
  --toast-ink:     #f2f4f2;  /* 12.1 */
  --toast-action:  #34d39a;  /* 6.96 */

  --scrim:         rgba(0, 0, 0, 0.55);
  --material-bar:  rgba(14, 16, 15, 0.72);
  --material-edge: rgba(255, 255, 255, 0.08);

  --focus:         #34d39a;
}

/* tint-ink helpers (same value in light; lifted in dark) */
:root                  { --accent-tint-ink: var(--accent); --danger-tint-ink: var(--danger); }
html[data-theme="dark"]{ --accent-tint-ink: #7ee2bb;        --danger-tint-ink: #ff8a80; }  /* 8.20 / 7.05 */
```

### 2.3 Backward-compatible aliases (keep old names alive)

`index.html` has inline styles and JS template strings that reference the old variables. Keep them as aliases, defined once after both theme blocks (they resolve per theme automatically):

```css
:root {
  --muted:       var(--ink-2);
  --accent-dark: var(--accent-pressed);
  --border:      var(--separator);
  --done:        var(--ink-2);
  --cat:         var(--fill);
  --shadow:      var(--shadow-2);
}
```

New code uses the new names only. `--accent` keeps its name but changes value: it is now the AA-safe deep green, not `#1baf7a`. Anything that wanted the bright logo green must use `--brand`.

### 2.4 Contrast table

All ratios were measured with the WCAG 2.x formula. **4.5** = text minimum, **3.0** = non-text minimum.

| Pair | Light | Dark | Requirement |
|---|---|---|---|
| `--ink` on `--surface` | 17.00 | 15.33 | text ✓ |
| `--ink` on `--bg` | 15.67 | 17.28 | text ✓ |
| `--ink` on `--fill` | 14.55 | — | text ✓ |
| `--ink-2` on `--surface` | 5.54 | 7.14 | text ✓ |
| `--ink-2` on `--bg` | 4.97 | 8.04 | text ✓ |
| `--ink-2` on `--fill` (placeholder) | 4.74 | 5.86 | text ✓ |
| `--ink-2` on `--surface-2` | 5.54 | 6.35 | text ✓ |
| `--on-accent` on `--accent` (buttons, check glyph) | 5.34 | 8.64 | text ✓ |
| `--on-accent` on `--accent-pressed` | 6.53 | 6.53 | text ✓ |
| `--accent` on `--surface` (link/accent text) | 5.34 | 8.82 | text ✓ |
| `--accent` on `--bg` | 4.79 | 9.94 | text ✓ |
| `--accent-tint-ink` on `--accent-tint` | 4.71 | 8.20 | text ✓ |
| `--control-border` (check ring) on `--surface` | 3.39 | 4.36 | non-text ✓ |
| `--control-border` on `--bg` | 3.04 | 4.91 | non-text ✓ |
| `--control-border` on `--surface-2` | 3.39 | 3.88 | non-text ✓ |
| `--focus` ring on `--surface` / `--bg` | 5.34 / 4.79 | 8.82 / 9.94 | non-text ✓ |
| `--danger` on `--surface` | 5.62 | — | text ✓ |
| `--danger` on `--bg` | 5.05 | 6.77 | text ✓ |
| `--danger` on `--surface-2` | 5.62 | 5.35 | text ✓ |
| `--on-danger` on `--danger` (filled destructive) | 5.62 | 6.58 | text ✓ |
| `--danger-tint-ink` on `--danger-tint` | 4.92 | 7.05 | text ✓ |
| `--warn-ink` on `--warn-tint` | 5.43 | 9.30 | text ✓ |
| `--male` / `--female` text on `--bg` | 5.30 / 5.07 | 7.84 / 8.02 (on surface) | text ✓ |
| `--on-male` on `--male`, `--on-female` on `--female` (selected dot) | 5.91 / 5.65 | 8.09 / 8.41 | ✓ |
| `--male` on `--male-tint`, `--female` on `--female-tint` (merge tags) | 5.14 / 4.85 | 7.21 / 7.51 | text ✓ |
| `--on-wa` on `--wa` | 7.33 | 7.33 | text ✓ |
| `--toast-ink` on `--toast-bg` | 14.53 | 12.11 | text ✓ |
| `--toast-action` on `--toast-bg` | 9.27 | 6.96 | text ✓ |
| `--brand` (#1baf7a) on white | **2.82** | 6.02 (on surface) | **decorative only in light** |
| White on `#1baf7a` (old buttons) | **2.82** | — | **fails, retired** |
| Old `--done` `#9aa09b` on white (old checked text) | **2.67** | — | **fails, retired** |
| Old `--border` as check ring | about **1.2** | — | **fails, replaced by `--control-border`** |
| Old `#4a90d9` / `#e87ba4` as text on white | **3.34 / 2.69** | — | **fails, replaced** |
| White on old WA `#25D366` | **1.98** | — | **fails, replaced by dark `--on-wa`** |

**Checked items** (in "בעגלה") stay tappable, since tapping unchecks them. So their text is `--ink-2` (≥4.97) **with** a strikethrough in `--ink-2`. They are never dimmed with `opacity`, because opacity silently breaks the ratio.

---

## 3. Spacing (4-pt grid)

```css
:root {
  --sp-1: 4px;  --sp-2: 8px;  --sp-3: 12px; --sp-4: 16px;
  --sp-5: 20px; --sp-6: 24px; --sp-8: 32px; --sp-10: 40px; --sp-12: 48px;

  --gutter: 16px;                 /* page side padding at 360–430px */
  --row-pad-y: 14px;              /* list row vertical padding → 18px*1.35 + 28 ≈ 56px row */
  --row-pad-x: 16px;
  --stack: 12px;                  /* default gap between stacked controls */
  --section-gap: 20px;            /* gap between category groups */
}
@media (min-width: 768px) { :root { --gutter: 24px; --section-gap: 24px; } }
```

**Rules:**
- Use only these values. Use `gap` on flex/grid containers instead of margins on children.
- Use logical properties throughout: `padding-inline`, `margin-inline-start`, `inset-inline-end`. Never `left` or `right` for layout. Today `.install-banner .ib-close { left:10px }` and the toast's `left:50%` centering are the only physical ones. The toast centering may stay, because it is symmetric.

---

## 4. Radii (concentric)

```css
:root {
  --r-xs: 6px;     /* tags, merge legend swatches */
  --r-sm: 10px;    /* small buttons inside rows (qty stepper, image), QR frame */
  --r-md: 12px;    /* buttons, text fields */
  --r-lg: 16px;    /* category group cards, cart section card, banners */
  --r-xl: 22px;    /* sheets (top corners) and centered dialogs */
  --r-pill: 999px; /* chips, user chip, icon buttons, check circle, toast */
}
```

**Concentric rule:** inner radius = outer radius − padding. Example: a 12px-radius field inside a 16px card with 4px inset. Never put a rounder child inside a squarer parent.

The logo `<img>` uses `border-radius: 22.5%`, which is the same ratio as the SVG's `rx=14/64`, so it matches at any size.

---

## 5. Elevation and materials

### 5.1 Shadows (light mode carries depth; dark mode uses surface lightness)

```css
:root {
  --shadow-1: 0 1px 2px rgba(16, 24, 20, 0.05), 0 0 0 0.5px rgba(16, 24, 20, 0.06); /* cards on --bg */
  --shadow-2: 0 4px 16px rgba(16, 24, 20, 0.10), 0 1px 3px rgba(16, 24, 20, 0.06); /* floating bar, toast, banner */
  --shadow-3: 0 18px 48px rgba(16, 24, 20, 0.18), 0 2px 8px rgba(16, 24, 20, 0.08); /* sheets, dialogs */
}
html[data-theme="dark"] {
  --shadow-1: 0 0 0 0.5px rgba(255, 255, 255, 0.06);
  --shadow-2: 0 6px 20px rgba(0, 0, 0, 0.45), 0 0 0 0.5px rgba(255, 255, 255, 0.06);
  --shadow-3: 0 24px 60px rgba(0, 0, 0, 0.60), 0 0 0 0.5px rgba(255, 255, 255, 0.08);
}
```

**Levels:**

| Level | What | Surface | Shadow |
|---|---|---|---|
| 0 | Page | `--bg` | none |
| 1 | Category groups, cart section, install banner | `--surface` | `--shadow-1` |
| 2 | Toast, sticky add bar | `--toast-bg` / material | `--shadow-2` |
| 3 | Sheets, dialogs, celebration card | `--surface-2` | `--shadow-3`, over `--scrim` |

Cards have **no 1px border**; the `0.5px` ring inside `--shadow-1` replaces it. Rows inside a card are separated by a hairline `1px solid var(--separator)`. The hairline is inset from the start edge by `var(--row-pad-x)` plus the check column, which 02-item-row.md defines, in the iOS inset-grouped style.

### 5.2 Translucent material (at most one on screen)

Use it only for the **sticky top header** and/or the **bottom add bar**, never both translucent at once. If both exist, the top one is translucent and the bottom one is solid `--surface-2` with `--shadow-2`. Blur is expensive on low-end Android and in Safari.

```css
.material-bar {
  background: var(--material-bar);
  -webkit-backdrop-filter: blur(20px) saturate(180%);
  backdrop-filter: blur(20px) saturate(180%);
}
/* scroll-edge hairline: only when content is actually underneath (JS toggles .is-scrolled) */
.material-bar.is-scrolled { box-shadow: 0 0.5px 0 var(--material-edge); }

@supports not ((backdrop-filter: blur(1px)) or (-webkit-backdrop-filter: blur(1px))) {
  .material-bar { background: var(--bg); }
}
@media (prefers-reduced-transparency: reduce) {
  .material-bar { background: var(--bg); -webkit-backdrop-filter: none; backdrop-filter: none; }
}
```

Never put a translucent surface on top of another translucent surface. Sheets are opaque `--surface-2`.

---

## 6. Iconography: inline SVG for chrome, emoji for categories

**Decision:**
- **Category headers keep emoji.** The taxonomy fixes them, they are instantly recognizable in the aisle, and they cost nothing.
- **Celebration 🎉 keeps emoji.** It is rare and it is the delight moment.
- **Every other control icon becomes an inline SVG line icon.** Emoji render differently on iOS, Android and Windows, can't take `currentColor`, can't respect dark mode or disabled states, and read as "website". Today's toolbar mixes them: ✏️🔗👥📲🚪➕📋🗑️🔄📷🖼️✕🌙👑🔓👋🗂️🔀⏹️✔️✋.

### 6.1 Icon system

- One hidden sprite right after `<body>`. Each icon is a `<symbol viewBox="0 0 24 24">`. Use: `<svg class="icon" aria-hidden="true"><use href="#i-edit"/></svg>`.
- Stroke-based. Presentation is set **in CSS on `.icon`**, not on the sprite: a `<use>` clone inherits from the `<use>` element's ancestors (the `.icon` svg), not from the sprite where the symbol is defined, so attributes on the sprite root would be ignored. `i-more` is the one filled glyph: its circles carry explicit `fill="currentColor" stroke="none"`.
- Sizes: 22px default (buttons, icon buttons), 18px `.icon--sm` (inline with `--t-foot`/`--t-sub` text, row tools, owner crown, image badge), 28px `.icon--lg` (empty states, sheet headers).
- Icons inherit `color`, so they are never colored independently from their label.
- **RTL mirroring:** directional icons get `.icon--dir`: `i-logout`, `i-chevron-back`, `i-chevron-fwd`, `i-reset`. Non-directional icons (check, plus, camera, cart, QR, gender) are **not** mirrored.

```css
.icon {
  inline-size: 22px; block-size: 22px; flex: none; display: block;
  fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round;
  overflow: visible;
}
.icon--sm { inline-size: 18px; block-size: 18px; }
.icon--lg { inline-size: 28px; block-size: 28px; }
[dir="rtl"] .icon--dir { transform: scaleX(-1); }
```

### 6.2 Sprite (paste as-is)

```html
<svg width="0" height="0" style="position:absolute" aria-hidden="true" focusable="false">
  <symbol id="i-check"   viewBox="0 0 24 24"><path d="M5 12.5l4.5 4.5L19 7.5"/></symbol>
  <symbol id="i-x"       viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></symbol>
  <symbol id="i-plus"    viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></symbol>
  <symbol id="i-edit"    viewBox="0 0 24 24"><path d="M4 20h4L19 9l-4-4L4 16v4z"/><path d="M13.5 6.5l4 4"/></symbol>
  <symbol id="i-trash"   viewBox="0 0 24 24"><path d="M4 7h16"/><path d="M9 7V4.5h6V7"/><path d="M6 7l1 13h10l1-13"/><path d="M10 11v5M14 11v5"/></symbol>
  <symbol id="i-share"   viewBox="0 0 24 24"><path d="M12 3v12"/><path d="M8 7l4-4 4 4"/><path d="M7 10H5v11h14V10h-2"/></symbol>
  <symbol id="i-users"   viewBox="0 0 24 24"><circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c.8-3.6 3.4-5.5 6.5-5.5s5.7 1.9 6.5 5.5"/><path d="M16 4.8a3.5 3.5 0 010 6.4"/><path d="M18 14.8c1.8.7 3 2.4 3.5 5.2"/></symbol>
  <symbol id="i-home-add" viewBox="0 0 24 24"><rect x="4" y="4" width="16" height="16" rx="4.5"/><path d="M12 8.5v7M8.5 12h7"/></symbol>
  <symbol id="i-logout"  viewBox="0 0 24 24"><path d="M14 4h4a2 2 0 012 2v12a2 2 0 01-2 2h-4"/><path d="M10 8l-4 4 4 4"/><path d="M6 12h10"/></symbol>
  <symbol id="i-paste"   viewBox="0 0 24 24"><rect x="6" y="4.5" width="12" height="16" rx="2"/><path d="M9 4.5V3h6v1.5"/><path d="M9 10h6M9 14h4"/></symbol>
  <symbol id="i-reset"   viewBox="0 0 24 24"><path d="M4 12a8 8 0 108-8 8.2 8.2 0 00-5.7 2.3L4 8.5"/><path d="M4 4v4.5h4.5"/></symbol>
  <symbol id="i-camera"  viewBox="0 0 24 24"><path d="M4 8h3l1.5-2.5h7L17 8h3v11H4z"/><circle cx="12" cy="13" r="3.5"/></symbol>
  <symbol id="i-image"   viewBox="0 0 24 24"><rect x="4" y="5" width="16" height="14" rx="2.5"/><circle cx="9" cy="10" r="1.5"/><path d="M20 16l-5-5-8 8"/></symbol>
  <symbol id="i-moon"    viewBox="0 0 24 24"><path d="M20 14.5A8 8 0 019.5 4a8 8 0 1010.5 10.5z"/></symbol>
  <symbol id="i-sun"     viewBox="0 0 24 24"><circle cx="12" cy="12" r="4"/><path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4"/></symbol>
  <symbol id="i-chevron-down" viewBox="0 0 24 24"><path d="M6 9l6 6 6-6"/></symbol>
  <symbol id="i-chevron-back" viewBox="0 0 24 24"><path d="M15 6l-6 6 6 6"/></symbol>
  <symbol id="i-chevron-fwd"  viewBox="0 0 24 24"><path d="M9 6l6 6-6 6"/></symbol>
  <symbol id="i-crown"   viewBox="0 0 24 24"><path d="M4 19h16"/><path d="M4 15.5L3 6.5l5 4 4-6 4 6 5-4-1 9z"/></symbol>
  <symbol id="i-qr"      viewBox="0 0 24 24"><rect x="4" y="4" width="6" height="6" rx="1"/><rect x="14" y="4" width="6" height="6" rx="1"/><rect x="4" y="14" width="6" height="6" rx="1"/><path d="M14 14h2.5v2.5H14zM17.5 17.5H20V20h-2.5z"/></symbol>
  <symbol id="i-scan"    viewBox="0 0 24 24"><path d="M4 8V5a1 1 0 011-1h3M16 4h3a1 1 0 011 1v3M20 16v3a1 1 0 01-1 1h-3M8 20H5a1 1 0 01-1-1v-3"/><path d="M7 12h10"/></symbol>
  <symbol id="i-copy"    viewBox="0 0 24 24"><rect x="8" y="8" width="12" height="12" rx="2.5"/><path d="M16 8V6a2 2 0 00-2-2H6a2 2 0 00-2 2v8a2 2 0 002 2h2"/></symbol>
  <symbol id="i-lists"   viewBox="0 0 24 24"><path d="M4 7h16M4 12h16M4 17h10"/></symbol>
  <symbol id="i-chat"    viewBox="0 0 24 24"><path d="M4 20l1.3-3.9A8 8 0 1112 20a8 8 0 01-4-1.1z"/></symbol>
  <symbol id="i-stop"    viewBox="0 0 24 24"><rect x="6" y="6" width="12" height="12" rx="2"/></symbol>
  <symbol id="i-merge"   viewBox="0 0 24 24"><path d="M6 4v5a5 5 0 005 5h7"/><path d="M15 11l3 3-3 3"/><path d="M6 20v-6"/></symbol>
  <symbol id="i-cart"    viewBox="0 0 24 24"><path d="M3 4h2.2l2.1 10.5h10.4L20 7H6.4"/><circle cx="9" cy="19" r="1.5"/><circle cx="17" cy="19" r="1.5"/></symbol>
  <symbol id="i-more"    viewBox="0 0 24 24"><circle cx="6" cy="12" r="1.6" fill="currentColor" stroke="none"/><circle cx="12" cy="12" r="1.6" fill="currentColor" stroke="none"/><circle cx="18" cy="12" r="1.6" fill="currentColor" stroke="none"/></symbol>
  <symbol id="i-male"    viewBox="0 0 24 24"><circle cx="10" cy="14" r="5"/><path d="M13.5 10.5L19 5M14.5 5H19v4.5"/></symbol>
  <symbol id="i-female"  viewBox="0 0 24 24"><circle cx="12" cy="9" r="5"/><path d="M12 14v7M9 18h6"/></symbol>
  <symbol id="i-offline" viewBox="0 0 24 24"><path d="M3 3l18 18"/><path d="M8.5 16.5a5 5 0 017 0M5 12.5a10 10 0 015.2-2.8M14.5 9.8A10 10 0 0119 12.5M2 9a15 15 0 014.3-2.8M12 5a15 15 0 0110 4"/><path d="M12 20h.01"/></symbol>
</svg>
```

`i-chat` is a generic speech bubble for the WhatsApp actions. Do not draw the WhatsApp logo. The label carries the name ("וואטסאפ ל-…") and the button carries the WA green.

### 6.3 Every existing control keeps a home

Labels use gender-neutral **nouns and infinitives**, as the app already does ("עריכה", "שיתוף"), so they need no `user.gender` branching. Gendered phrasing remains where it already exists: toasts, celebration and done messages.

| Control (SPEC §6) | Today | Icon | Visible label / `aria-label` |
|---|---|---|---|
| Edit mode toggle `#editBtn` | ✏️ עריכה / ✔️ סיום | `i-edit` / `i-check` | עריכה / סיום |
| Share `#shareBtn` | 🔗 שיתוף | `i-share` | שיתוף |
| Members `#membersBtn` | 👥 משתתפים | `i-users` | משתתפים |
| Add to home `#installBtn` | 📲 למסך הבית | `i-home-add` | למסך הבית |
| Logout `#logoutBtn` | 🚪 יציאה | `i-logout` (dir) | יציאה |
| Add category `#addCatBtn` | ➕ קטגוריה | `i-plus` | קטגוריה חדשה |
| Paste list `#pasteBtn` | 📋 הדבקת רשימה | `i-paste` | הדבקת רשימה |
| Clear checked `#clearDoneBtn` | 🗑️ נקה מסומנים | `i-trash` | ניקוי העגלה |
| Reset `#resetBtn` | 🔄 איפוס | `i-reset` (dir) | איפוס הרשימה |
| Theme toggle `#themeToggle` | 🌙 | `i-moon` (shown in light) / `i-sun` (shown in dark) | aria: מצב לילה / מצב יום |
| List switcher `#listSwitch` | text | `i-lists` + `i-chevron-down` | the current list name |
| Category rename / delete | ✏️ / 🗑️ | `i-edit` / `i-trash` | aria: שינוי שם הקטגוריה / מחיקת הקטגוריה |
| Item image upload | 📷 | `i-camera` | aria: הוספת תמונה |
| Item has image | 🖼️ | `i-image` (`.icon--sm`, `--ink-2`) | aria: צפייה בתמונה |
| Item delete | ✕ | `i-x` | aria: מחיקת "<שם>" |
| Banner / sheet close | ✕ | `i-x` | aria: סגירה |
| Share: copy link | 📋 | `i-copy` | העתקת קישור |
| Share: scan QR | 📷 | `i-scan` | סריקת קוד QR |
| Scan: stop | ⏹️ | `i-stop` | עצירה |
| Owner badge in members | 👑 | `i-crown` (`.icon--sm`, `--ink-2`) | aria by the owner's gender: מנהל הרשימה / מנהלת הרשימה |
| Leave list | 🚪 | `i-logout` (dir) | עזיבת הרשימה |
| Lists sheet title | 🗂️ | `i-lists` | הרשימות שלי |
| Merge sheet title | 🔀 | `i-merge` | למזג את הרשימה הקודמת? |
| Merge discard / apply | 🗑️ / ✔️ | `i-trash` / `i-check` | מחיקה בלי מיזוג / מיזוג הפריטים שנבחרו |
| Done → WhatsApp | (green btn) | `i-chat` | וואטסאפ ל<שם> |
| Login title | 👋 | logo 56px instead | ברוכים הבאים |
| Existing user title | 🔓 | none | משתמש/ת קיים/ת |
| Install banner | 📲, ✋ כבר הוספתי | `i-home-add` / none | כבר הוספתי |
| Gender dots | ♂ / ♀ (SVG text) | `i-male` / `i-female` | aria: זכר / נקבה, with `aria-pressed` |
| Cart section header (new) | — | `i-cart` | בעגלה · N |
| Live/offline status | dot | dot / `i-offline` | מחובר / אין חיבור, מוצג מהזיכרון |
| Celebration | 🎉 | **emoji kept** | — |
| Category headers | — | **taxonomy emoji kept** | the category name |

### 6.4 Category emoji tile

```css
.cat-emoji {
  inline-size: 32px; block-size: 32px; border-radius: 10px;   /* concentric with 16px card at 6px inset */
  background: var(--fill);
  display: grid; place-items: center;
  font: 20px/1 var(--font-emoji);
  flex: none;
}
```

All categories use the same neutral tile, with no per-category color (Principle 1). Custom categories with no taxonomy id get `🛒`, the same as "other", unless 07-categories.md decides otherwise.

---

## 7. Layout grid

### 7.1 Phone (360–430px), the design target

```css
*, *::before, *::after { box-sizing: border-box; }   /* already in index.html; keep it, .field relies on it */
html {
  -webkit-text-size-adjust: 100%;
  -webkit-tap-highlight-color: transparent;
  overscroll-behavior-y: contain;                 /* blocks Android pull-to-refresh, keeps the iOS bounce */
}
body {
  margin: 0; min-block-size: 100dvh;
  background: var(--bg); color: var(--ink);
  font: 400 1.0625rem/1.45 var(--font-ui);
  transition: background-color var(--dur-fast) ease, color var(--dur-fast) ease;
}
.wrap {
  max-inline-size: var(--content-max);
  margin-inline: auto;
  padding-inline: calc(var(--gutter) + env(safe-area-inset-right, 0px)) calc(var(--gutter) + env(safe-area-inset-left, 0px));
  padding-block: calc(var(--sp-2) + env(safe-area-inset-top, 0px)) calc(96px + env(safe-area-inset-bottom, 0px));
}
:root { --content-max: 640px; }
```

- The viewport meta becomes `width=device-width, initial-scale=1, viewport-fit=cover, interactive-widget=resizes-content`.
- **Safe areas** are applied to the content wrapper, the sticky bars and the toast, **not** to `body`. Today `body` pads all four sides, which double-pads once sticky bars add their own insets.
- In the logical padding pair, `padding-inline` start is the right side in RTL, so the order is right-inset then left-inset.
- At **360px** the content width is 328px. Every row must fit: a 44px check column, a name that wraps to two lines and never truncates, and a qty pill up to `×99`. Toolbar labels must not wrap. If they don't fit, they go behind `i-more` (the IA decision belongs to 04-header-nav.md).
- **Thumb zone:** frequent actions (add item, check off) live in the bottom half. Rare and destructive actions (reset, logout, delete list) live one level deeper, in the more-menu or edit mode, and never sit next to frequent ones.
- **Keyboard:** with `interactive-widget=resizes-content` the layout viewport shrinks, so a bottom add bar pinned with `position: sticky; bottom: 0` rides on top of the keyboard on both iOS and Android.

### 7.2 Desktop (≥ 768px)

- The content column is centered at `--content-max: 640px` with a 24px gutter, on `--bg`.
- Sheets become centered dialogs at `max-inline-size: 440px` with radius `--r-xl` on all corners. Below 768px they are bottom sheets with top corners `--r-xl` (behavior belongs to 06-sheets.md).
- Hover styles exist **only** inside `@media (hover: hover) and (pointer: fine)`.

### 7.3 Z-index scale

```css
:root { --z-sticky: 10; --z-sheet: 100; --z-toast: 200; --z-celebrate: 300; --z-confetti: 350; }
```

These match today's values (modal 100, toast 200, celebrate 300, confetti 350).

---

## 8. Base primitives and their states

### 8.1 Touch tokens

```css
:root {
  --tap-min: 44px;   /* any tappable element's hit box */
  --row-min: 56px;   /* list rows: whole row is the hit area, not the 24px circle */
  --check-size: 28px;
}
button, a, [role="button"], label, .item, .tappable {
  touch-action: manipulation;
  -webkit-user-select: none; user-select: none;
  -webkit-touch-callout: none;
}
```

Item names stay selectable only in edit mode, where the user might copy them. In shopping mode the row is a control.

### 8.2 Buttons

```css
.btn {
  display: inline-flex; align-items: center; justify-content: center; gap: var(--sp-2);
  min-block-size: var(--tap-min); padding-inline: var(--sp-4);
  border: 0; border-radius: var(--r-md);
  font: 600 1rem/1.2 var(--font-ui);
  background: var(--fill); color: var(--ink);                 /* neutral look; add .btn-neutral for its pressed tone */
  cursor: pointer;
  transition: transform var(--dur-press) var(--ease-out),
              background-color var(--dur-press) ease,
              opacity var(--dur-press) ease;
}
.btn:active          { transform: scale(0.97); }                       /* scale for every variant */
.btn-neutral:active  { background: var(--fill-pressed); }              /* gray pressed bg: neutral only */
.btn-primary         { background: var(--accent); color: var(--on-accent); }
.btn-primary:active  { background: var(--accent-pressed); }
.btn-tinted          { background: var(--accent-tint); color: var(--accent-tint-ink); }
.btn-tinted:active   { filter: brightness(0.95); }
.btn-plain           { background: transparent; color: var(--accent); padding-inline: var(--sp-3); }
.btn-plain:active    { background: var(--fill); }
.btn-danger          { background: var(--danger-tint); color: var(--danger-tint-ink); }   /* e.g. "איפוס" entry */
.btn-danger:active   { filter: brightness(0.95); }
.btn-danger-fill     { background: var(--danger); color: var(--on-danger); }              /* confirm OK in a destructive dialog */
.btn-danger-fill:active { filter: brightness(0.92); }
.btn-wa              { background: var(--wa); color: var(--on-wa); }
.btn-wa:active       { filter: brightness(0.92); }
html[data-theme="dark"] :is(.btn-tinted, .btn-danger):active { filter: brightness(1.15); }
.btn-block           { inline-size: 100%; min-block-size: 50px; }                         /* primary sheet actions */

.icon-btn {                                                    /* header/tool icon-only buttons */
  inline-size: var(--tap-min); block-size: var(--tap-min);
  display: inline-grid; place-items: center;
  border: 0; border-radius: var(--r-pill);
  background: transparent; color: var(--ink-2);
  transition: transform var(--dur-press) var(--ease-out), background-color var(--dur-press) ease;
}
.icon-btn:active { transform: scale(0.94); background: var(--fill); }

.btn:disabled, .btn[aria-disabled="true"] {
  background: var(--fill); color: var(--ink-3); cursor: default; transform: none; filter: none;
}
.btn[aria-busy="true"] { position: relative; pointer-events: none; }
.btn[aria-busy="true"] > :not(.spinner) { opacity: 0; }
.btn[aria-busy="true"] > .spinner { position: absolute; inset: 0; margin: auto; }

@media (hover: hover) and (pointer: fine) {
  .btn:hover                          { filter: brightness(0.97); }
  html[data-theme="dark"] .btn:hover  { filter: brightness(1.08); }
  .btn.btn-primary:hover              { background: var(--accent-pressed); filter: none; }
  .icon-btn:hover                     { background: var(--fill); }
}
```

| State | Treatment |
|---|---|
| Default | As above |
| Hover (fine pointer only) | Slight darken (light) or lighten (dark); primary goes to `--accent-pressed` |
| Active / pressed | `scale(0.97)` (icon-btn `0.94`) **on press**, plus a per-variant pressed tone (neutral → `--fill-pressed`, primary → `--accent-pressed`, colored variants → brightness shift). Never a gray bg on a colored variant. Use 120ms `--ease-out` (`--dur-press`) |
| Focus-visible | See 8.5 |
| Disabled (`:disabled`, `[aria-disabled="true"]`) | `background: var(--fill); color: var(--ink-3); cursor: default; transform: none;`. No opacity on the whole button |
| Loading (`[aria-busy="true"]`) | Label `opacity: 0`, with a centered 18px spinner in `currentColor`. Width stays locked, so the button doesn't jump. `pointer-events: none` |
| Destructive | `.btn-danger` (tinted) to trigger, `.btn-danger-fill` to confirm |

**Spinner:**

```css
.spinner { inline-size: 18px; block-size: 18px; border-radius: 50%; border: 2px solid currentColor; border-inline-end-color: transparent; animation: spin 0.7s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
```

The 0.7s period is faster than today's 0.8s. A faster spinner reads as faster loading.

### 8.3 Text fields

```css
.field {
  inline-size: 100%; min-block-size: 48px;
  padding-inline: var(--sp-4); padding-block: var(--sp-3);
  border: 0; border-radius: var(--r-md);
  background: var(--fill); color: var(--ink);
  font: 400 1.0625rem/1.3 var(--font-ui);
  box-shadow: inset 0 0 0 1px transparent;
  transition: box-shadow var(--dur-press) ease, background-color var(--dur-press) ease;
}
.field::placeholder { color: var(--ink-2); opacity: 1; }
.field:focus { outline: none; background: var(--surface); box-shadow: inset 0 0 0 2px var(--accent); }
html[data-theme="dark"] .field:focus { background: var(--surface-2); }
.field[aria-invalid="true"] { box-shadow: inset 0 0 0 2px var(--danger); }
.field:disabled { color: var(--ink-3); }
.field-help  { font: 500 0.8125rem/1.35 var(--font-ui); color: var(--ink-2); margin-block-start: var(--sp-1); }
.field-error { font: 500 0.8125rem/1.35 var(--font-ui); color: var(--danger); margin-block-start: var(--sp-1); display: flex; gap: var(--sp-1); align-items: center; }
textarea.field { min-block-size: 140px; resize: vertical; line-height: 1.45; }
input[type="number"].field { text-align: center; font-variant-numeric: tabular-nums; }
```

On a field, `:focus` (not `:focus-visible`) shows the 2px accent inset ring. The ring is the 3:1 indicator: 5.34 in light, 8.82 in dark.

**Field error and helper microcopy:**

| Case | Text |
|---|---|
| Phone missing or invalid | "צריך מספר טלפון תקין" |
| Name missing (new user) | "איך קוראים לך?" |
| Unknown phone in "משתמש קיים" | "לא מצאנו משתמש עם המספר הזה" |
| Category name taken | "כבר יש קטגוריה בשם הזה" (existing toast copy) |
| Smart-add hint, empty | "למשל: טונה → שימורים · שמנת לבישול → מוצרי חלב" |
| Smart-add hint, live | "יתווסף ל: 🥫 שימורים" (emoji plus taxonomy name) |

### 8.4 Check mark (token-level; row placement is 02-item-row.md)

```css
.check {
  inline-size: var(--check-size); block-size: var(--check-size); border-radius: var(--r-pill);
  box-shadow: inset 0 0 0 2px var(--control-border);       /* 3.39 / 4.36 */
  display: grid; place-items: center; color: transparent; flex: none;
  transition: background-color var(--dur-fast) var(--ease-out), box-shadow var(--dur-fast) var(--ease-out);
}
.check .icon { inline-size: 18px; block-size: 18px; stroke-width: 3; }
.is-done .check { background: var(--accent); box-shadow: none; color: var(--on-accent); }   /* 5.34 / 8.64 */
```

The check glyph is the `i-check` SVG, replacing today's "✓" text character. The 28px visual sits centered in a ≥44px hit column, and the whole row toggles. Checked text uses `color: var(--ink-2); text-decoration: line-through; text-decoration-color: var(--ink-2); text-decoration-thickness: 1.5px;`.

### 8.5 Focus

```css
:focus-visible { outline: 2.5px solid var(--focus); outline-offset: 2px; }   /* outlines follow the element's own radius */
.check:focus-visible, .icon-btn:focus-visible { outline-offset: 3px; }
```

Never `outline: none` without a replacement. Fields use the inset ring from 8.3.

### 8.6 Toast (visual only; timing belongs to the motion spec)

```css
.toast {
  background: var(--toast-bg); color: var(--toast-ink);
  font: 500 0.9375rem/1.35 var(--font-ui);
  border-radius: var(--r-pill); padding: 12px 18px; min-block-size: 44px;
  box-shadow: var(--shadow-2);
  max-inline-size: calc(100vw - 2 * var(--gutter));
  inset-block-end: calc(var(--sp-4) + env(safe-area-inset-bottom, 0px));
}
.toast .toast-act { color: var(--toast-action); font-weight: 700; min-block-size: 44px; padding-inline: var(--sp-2); }
```

The toast is always a dark HUD and never inverts to `--ink` on `--bg`. The inversion was what made the green "ביטול" action unreadable in dark mode. If a bottom add bar exists, the toast sits above it: 05-add-flow.md sets `--toast-offset`.

### 8.7 Empty, loading, error and offline states (foundation styling)

| State | Visual | Copy (Hebrew) |
|---|---|---|
| Empty list | `i-cart` `.icon--lg` in `--ink-2`, `--t-head` title, `--t-sub` line, centered, `padding-block: var(--sp-12)` | **"הרשימה ריקה"** / "מה צריך לקנות? אפשר להקליד מוצר או להדביק רשימה" |
| All taken (list not empty, nothing left) | Same layout, `i-check` in `--accent` | **"הכול בעגלה"** / "אפשר לגשת לקופה" |
| Initial loading | Centered `.spinner` (24px) in `--ink-2`; no skeleton (the list comes from SW cache almost instantly) | "טוען את הרשימה…" (aria-live) |
| Offline / read-only | Full-width notice under the header: `--warn-tint` bg, `--warn-ink` text, `i-offline` `.icon--sm`, `--r-md`, `--t-foot` | "אין חיבור — מוצגת הגרסה האחרונה. שינויים יתאפשרו כשהחיבור יחזור" |
| Live status (header) | 8px dot: `--brand` when connected, `--control-border` when connecting, `--danger` when disconnected; with `--t-foot` text in `--ink-2` | "מחובר" / "מתחבר…" / "אין חיבור" |
| Action failed | Toast | "לא הצלחנו לשמור. נסו שוב" |
| Image upload | Toast | "מעלה תמונה…" → "התמונה נשמרה" / "התמונה לא נשמרה — אין חיבור" |

---

## 9. Platform baseline (`<head>` and global CSS)

```html
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover, interactive-widget=resizes-content">
<meta name="color-scheme" content="light dark">
<meta name="theme-color" content="#f2f3f0" id="themeColor">   <!-- JS sets #0e100f in dark -->
<meta name="apple-mobile-web-app-status-bar-style" content="default">
```

- Move `overscroll-behavior-y: contain` from `body` to `html` (§7.1). It is `contain`, not `none`, so iOS keeps its rubber-band at the list edges. Inner scrollers (sheet bodies, the merge list) get `overscroll-behavior: contain`.
- `min-height: 100vh` on `#loginScreen` becomes `min-block-size: 100dvh`. `max-height: 52vh` on `.merge-list` becomes `52dvh`.
- `.item { user-select: none }` already exists. Add `-webkit-user-select: none` and `-webkit-touch-callout: none` (Safari).

---

## 10. Accessibility modes

```css
/* Glare / bad light: the user can turn on "Increase Contrast" (iOS) or high contrast */
@media (prefers-contrast: more) {
  :root {
    --ink-2: #4a504b;            /* 8.27 on white */
    --separator: #b9beb9;
    --control-border: #5d635e;   /* 6.16 */
    --fill: #e2e5df;
    --material-bar: var(--bg);
  }
  html[data-theme="dark"] {
    --ink-2: #c2c8c3;            /* 9.96 */
    --separator: #4a4f4b;
    --control-border: #a3aaa4;
    --material-bar: var(--bg);
  }
  .field { box-shadow: inset 0 0 0 1.5px var(--control-border); }
  .material-bar { -webkit-backdrop-filter: none; backdrop-filter: none; }
  .t-item, .item .name { font-weight: 500; }
}

@media (prefers-reduced-transparency: reduce) {
  :root, html[data-theme="dark"] { --material-bar: var(--bg); }
}

@media (prefers-reduced-motion: reduce) {
  :root { --dur-move: 0ms; }
  *, *::before, *::after { scroll-behavior: auto !important; }
  .btn:active, .icon-btn:active { transform: none; }  /* keep the background change as feedback */
  /* position/scale motion → opacity cross-fade; other specs implement per component */
}
```

**Text zoom.** Everything is in `rem`, so OS text scaling enlarges type and the row heights follow (min-heights are minimums, not fixed heights). At 200% text zoom, rows wrap and must not clip. The testers should check this at 360px.

**Color is never the only signal.** Checked state = fill + glyph + strikethrough + position (cart section). Destructive = red + verb in the label. Live = dot + word.

---

## 11. Motion tokens (names and values only; choreography is in the motion spec)

These tokens exist so no other spec forks a curve:

```css
:root {
  --ease-out:    cubic-bezier(0.23, 1, 0.32, 1);    /* enter, press, most UI */
  --ease-in-out: cubic-bezier(0.77, 0, 0.175, 1);   /* on-screen moves (item → cart) */
  --ease-drawer: cubic-bezier(0.32, 0.72, 0, 1);    /* sheets */
  --dur-press:   120ms;  /* :active feedback */
  --dur-fast:    180ms;  /* color/fill changes, check fill, theme switch, toast fade */
  --dur-base:    240ms;  /* small popovers, collapse of an emptied category */
  --dur-move:    300ms;  /* item leaving its category / entering "בעגלה" */
  --dur-sheet:   420ms;  /* bottom sheet enter (exit uses --dur-base) */
}
```

**Rules:**
- No `transition: all`. List exact properties.
- Only `transform` and `opacity` for motion.
- `ease-in` is never used.
- Hover effects are gated behind `(hover: hover) and (pointer: fine)`.

---

## 12. Migration checklist for the implementer

1. Replace the two theme lines (`:root{…}` and `html[data-theme="dark"]{…}`) with §2.2, then add the aliases from §2.3.
2. Add the §3, §4, §5.1, §7.3, §8.1 and §11 token blocks to `:root`.
3. Replace `body`'s `font-family` and `line-height` with §7.1. Move safe-area padding off `body` and onto `.wrap`, the sticky bars and the toast.
4. Raise every input to 17px (§1.3 table) and add the attribute hints.
5. Insert the icon sprite (§6.2) after `<body>`. Swap each emoji per the §6.3 table, in the HTML and in the JS template strings (`render()`, members, lists, install, merge).
6. Restyle `.btn*`, inputs, `.check`, `.toast` and `:focus-visible` per §8. `#confirmOk` (today `.btn-danger`) becomes `.btn .btn-danger-fill`; `#resetBtn`, `#clearDoneBtn`, `#mergeDiscard`, `#leaveListBtn` stay `.btn-danger` (tinted); neutral buttons get `.btn-neutral`. The `.item.done .check` selector becomes whatever 02-item-row.md names the checked row; the token usage stays.
7. Update the `theme-color` values in the JS theme toggle to `#f2f3f0` / `#0e100f`.
8. Add the §10 media blocks last, so they override.
9. Verify with the §2.4 table, in light and dark, at 360px and 430px, at 200% text zoom, and with emulated `prefers-contrast: more`, `prefers-reduced-motion` and `prefers-reduced-transparency`.

### Bug noticed while screenshotting (for the dev owning `index.html`)

At 390px in edit mode, the smart-add "הוסף" button overflows the card's end (left, in RTL) edge (`.smart-add` is `display:flex` with an unconstrained inner `div style="flex:1"` and an 80px qty field). Fix: give the inner wrapper `min-inline-size: 0` and let the text field `flex: 1 1 auto; min-inline-size: 0`, or move the qty into a compact stepper (05-add-flow.md).
