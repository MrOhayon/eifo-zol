# 05 · Adding items (add bar, suggestions, aisle chip, quantity, multi-add)

Designer 05 of 10. Scope: everything between "I need X" and "X is on the list in the right aisle".
Inputs read: `SPEC.md` §3–§8, `web/index.html` (smart-add, per-category add-row, paste modal, toast, `parseQuantity`, `detectCategory`), `server/server.js` (`addItem`, `addPasted`, `catByName`, `pushItem`, `LIMITS`). I took screenshots of the current UI at 390×844.
Skills applied: apple-design (response on press, materials, spatial origin, reduced motion), emil-design-eng (frequency-based motion budget, custom ease-out, no keystroke animation, exits faster than enters), mobile-native (16px inputs, visualViewport, safe areas, tap highlight, `touch-action`).

---

## 0. What is wrong today (and drives this design)

| Today | Problem | This spec |
|---|---|---|
| The smart-add box shows only in edit mode (`smartAdd.style.display = editing ? 'flex' : 'none'`) | Adding takes 2 taps of setup. The person in the supermarket can't add "oh, we also need eggs" without entering edit mode. | The add bar is **always present** on the list screen, in view mode and in edit mode. |
| The box sits at the top of the page, under 2–3 rows of toolbar buttons | Out of thumb reach, and it scrolls away. | It is a **fixed bar at the bottom** that rides on top of the keyboard. |
| Inputs are 15px | iOS zooms the page on focus and doesn't zoom back. | 17px text (≥16px everywhere). |
| `type=number` qty input | Can't hold "1.5 ק״ג" or "500 גרם", though the server accepts a 10-char string. | Quantity is parsed from the text, plus a qty pill with a stepper and units. |
| The hint line "מזוהה: מוצרי חלב" is plain text, and "חלב קוקוס" → מוצרי חלב | The category is wrong and can't be fixed before adding. | A live **aisle chip** inside the field. One tap opens the aisle picker, and the choice is remembered. |
| Paste skips lines that start with `- • * #` | A WhatsApp or Notes list written as "- חלב" loses every line. | Bullets are **stripped, not skipped**, with a live preview before adding. |
| One toast at `bottom:20px` | It will collide with a bottom bar. | The toast and the add receipt sit above the bar through `--addbar-h`. |
| The add goes into a category by Hebrew name | With the new taxonomy, a list that still has the legacy "מוצרי חלב" would get a second dairy card, "מוצרי חלב וביצים". | The client resolves the target category through the taxonomy id and the legacy map, and **sends the existing `catId`** (§6). |

---

## 1. Principles for this facet

1. **Adding is a tens-of-times-a-day action, so motion stays small.** Nothing animates per keystroke: suggestions, the chip label and the highlight update instantly while typing. Motion is spent only where it explains something: the panel appears from the bar, the add button appears when there is text, and the new item lands in its aisle.
2. **The keyboard never drops during a multi-add.** Every control in the bar and in the panel keeps focus in the input (`pointerdown` → `preventDefault()`), so "חלב ↵ לחם ↵ ביצים ↵" works without re-tapping the field.
3. **Enter adds exactly what was typed.** Suggestions are alternatives you tap (or arrow to). They never silently replace your text.
4. **The aisle is visible before the add and fixable after it:** the chip before, the receipt pill after.
5. **Don't create duplicates.** An exact match that is already on the list (or in the cart) is handled as "need more", not as a second row (§8).
6. **Contrast first.** It's used in supermarket light and one-handed. No white text on brand green `#1baf7a` (2.82:1). Filled green controls use `--ab-accent-fill` `#11845b` (4.69:1 with white).

---

## 2. Tokens

Use the shared tokens from the foundations spec where they exist (`--accent`, `--bg`, `--surface`, `--ink`, `--muted`, `--border`). Everything below is **facet-local** and prefixed `--ab-` (add bar). Each one falls back to a concrete value so this spec can be built alone. **On merge, rename or alias these to the foundations names. Don't keep two sets.**

```css
/* ==== 05-add-flow: facet-local tokens (rename on merge) ==== */
:root {
  /* color – light */
  --ab-accent:        var(--accent, #1baf7a);        /* brand: tints, rings, icons on light bg */
  --ab-accent-fill:   var(--accent-strong, #11845b); /* filled buttons with white glyph: 4.69:1 */
  --ab-accent-ink:    #0f6e4c;                       /* green text on white/tint: 6.26:1 / 5.59:1 */
  --ab-accent-tint:   rgba(27,175,122,.12);          /* chip bg, fresh-row bg */
  --ab-ring:          #11845b;                       /* focus rings, selected/manual outlines: 4.69:1 on white (brand green is 2.82:1 and fails 3:1) */
  --ab-ink:           var(--ink, #111214);
  --ab-ink-2:         #3c3c43;                       /* secondary text: 10.9:1 on white */
  --ab-muted:         #6b6b70;                       /* placeholder/meta: 5.3:1 on white */
  --ab-fill:          rgba(120,120,128,.12);         /* row highlight, ghost buttons */
  --ab-fill-press:    rgba(120,120,128,.22);
  --ab-hairline:      rgba(0,0,0,.08);
  --ab-material:      rgba(255,255,255,.86);         /* bar field + panel */
  --ab-material-solid:#ffffff;
  --ab-shadow-bar:    0 1px 0 var(--ab-hairline), 0 8px 24px rgba(0,0,0,.10);
  --ab-shadow-panel:  0 12px 40px rgba(0,0,0,.16), 0 0 0 1px var(--ab-hairline);
  --ab-danger:        #c4291c;
  --ab-danger-tint:   rgba(196,41,28,.10);

  /* geometry */
  --ab-field-h: 52px;   /* outer capsule */
  --ab-hit: 44px;       /* min touch target */
  --ab-gutter: 12px;    /* side gutter of the floating bar */
  --ab-row-h: 52px;     /* suggestion row */
  --ab-radius-field: 26px;   /* capsule = h/2 */
  --ab-radius-panel: 20px;
  --ab-radius-chip: 999px;

  /* type */
  --ab-font-input: 17px;  /* never below 16px: iOS zoom */
  --ab-font-row: 17px;
  --ab-font-meta: 13px;
  --ab-font-chip: 14px;

  /* motion */
  --ab-ease-out: cubic-bezier(0.23, 1, 0.32, 1);    /* enters, presses */
  --ab-ease-drawer: cubic-bezier(0.32, 0.72, 0, 1); /* follows the iOS keyboard / sheet curve */
  --ab-dur-press: 100ms;
  --ab-dur-in: 200ms;
  --ab-dur-out: 140ms;   /* exit faster than enter */
  --ab-dur-swap: 160ms;  /* label crossfades */
  --ab-dur-kbd: 250ms;   /* bar riding the keyboard */
  --ab-dur-fresh: 1400ms;/* new-row tint fade */

  /* set from JS (ResizeObserver) — other facets read it */
  --addbar-h: 76px;      /* bar height incl. safe-area; toast/receipt/list padding use it */
  --kbd-offset: 0px;     /* keyboard overlap, from visualViewport */
}
:root[data-theme="dark"] {
  --ab-accent:        var(--accent, #2ec98f);
  --ab-accent-fill:   var(--accent-strong, #11845b); /* white glyph still 4.69:1 */
  --ab-accent-ink:    #5fe0ad;                       /* 10.3:1 on #1c1c1e */
  --ab-accent-tint:   rgba(46,201,143,.16);
  --ab-ring:          #2ec98f;                       /* 7.99:1 on #1c1c1e */
  --ab-ink:           var(--ink, #f2f2f5);
  --ab-ink-2:         #ebebf0;
  --ab-muted:         #9a9aa0;                       /* 6.1:1 on #1c1c1e */
  --ab-fill:          rgba(120,120,128,.24);
  --ab-fill-press:    rgba(120,120,128,.36);
  --ab-hairline:      rgba(255,255,255,.10);
  --ab-material:      rgba(28,28,30,.86);
  --ab-material-solid:#1c1c1e;
  --ab-shadow-bar:    0 1px 0 var(--ab-hairline), 0 8px 24px rgba(0,0,0,.5);
  --ab-shadow-panel:  0 12px 40px rgba(0,0,0,.55), 0 0 0 1px var(--ab-hairline);
  --ab-danger:        #ff6b5e;
  --ab-danger-tint:   rgba(255,107,94,.14);
}
/* the app sets data-theme on <html> today (light|dark); if foundations add an OS-follow mode,
   mirror the dark block under @media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) {…} } */
```

Viewport meta (required, replaces the current one):
```html
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover, interactive-widget=resizes-content">
```
`interactive-widget=resizes-content` makes Android Chrome shrink the layout viewport when the keyboard opens, so the fixed bar rises with it. iOS ignores it, and §4.3 handles iOS. Never add `maximum-scale` or `user-scalable=no`.

Global baseline this facet relies on (no-ops if foundations already set them):
```css
html { -webkit-tap-highlight-color: transparent; -webkit-text-size-adjust: 100%; }
.ab button, .ab [role="option"], .ab .ab-chip { touch-action: manipulation; user-select: none; -webkit-user-select: none; -webkit-touch-callout: none; }
```

---

## 3. Anatomy

```
                     ┌──────────────────────────────────────────────┐
                     │  [panel] suggestions / aisle picker / qty    │  ← grows upward, anchored to the bar
                     └──────────────────────────────────────────────┘
   ┌──────────────────────────────┐
   │ ✓ חלב קוקוס · 🥫 שימורים  שינוי │                                   ← receipt pill (after an add)
   └──────────────────────────────┘
 ╭──────────────────────────────────────────────────────────────────────╮
 │ (+)  (×2)  (🥫 שימורים ▾)   חלב קוקוס|                                  │ ← capsule field (RTL: text starts at the right)
 ╰──────────────────────────────────────────────────────────────────────╯
 ░░░░░░░░░░░░░░░░░░ safe-area-inset-bottom (keyboard closed only) ░░░░░░░░░
```
In RTL the DOM order is input → chip → qty → add, so the text starts at the right edge (under the right thumb) and the add button sits at the inline-end (left). Most adds go through the keyboard's return key anyway, which is bottom-right on the Hebrew iOS and Gboard layouts.

### 3.1 DOM

Replace `#smartAdd` (currently inside `.wrap` and edit-only) with this, placed **directly before `</body>`**, outside `#app`, so `render()` never rebuilds it and typing survives every incoming `state`:

```html
<div class="ab" id="addBar" data-state="idle" hidden>
  <div class="ab-receipt" id="abReceipt" role="status" aria-live="polite" hidden>
    <span class="ab-receipt-text" id="abReceiptText"></span>
    <button type="button" class="ab-receipt-act" id="abReceiptAct">שינוי</button>
  </div>

  <div class="ab-panel" id="abPanel" data-mode="none" hidden>
    <!-- mode=suggest -->
    <div class="ab-suggest" id="abSuggest" role="listbox" aria-label="הצעות"></div>
    <!-- mode=staples (focused, empty input) -->
    <div class="ab-staples" id="abStaples"></div>
    <!-- mode=aisle -->
    <div class="ab-aisles" id="abAisles" role="radiogroup" aria-label="מחלקה"></div>
    <!-- mode=qty -->
    <div class="ab-qty" id="abQtyPop"></div>
  </div>

  <div class="ab-msg" id="abMsg" role="alert" hidden></div>

  <form class="ab-field" id="abForm" autocomplete="off" novalidate>
    <input id="abInput" class="ab-input" type="text" dir="auto"
           role="combobox" aria-autocomplete="list" aria-expanded="false"
           aria-controls="abSuggest" aria-activedescendant=""
           aria-label="הוספת מוצר לרשימה" placeholder="מה צריך לקנות?"
           maxlength="80" enterkeyhint="enter" autocapitalize="off" autocorrect="on" spellcheck="false">
    <button type="button" class="ab-chip" id="abChip" hidden aria-haspopup="true" aria-expanded="false">
      <span class="ab-chip-emoji" aria-hidden="true">🛒</span>
      <span class="ab-chip-label">שונות</span>
      <svg class="ab-chip-caret" viewBox="0 0 12 12" aria-hidden="true"><path d="M3 4.5 6 7.5 9 4.5" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"/></svg>
    </button>
    <button type="button" class="ab-qtybtn" id="abQty" hidden aria-haspopup="true" aria-label="כמות">
      <span class="ab-qty-val">×1</span>
    </button>
    <button type="button" class="ab-paste" id="abPaste" aria-label="הוספת כמה מוצרים">
      <!-- list-plus icon -->
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 6h11M4 12h11M4 18h7M18 15v6M15 18h6" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"/></svg>
    </button>
    <button type="submit" class="ab-add" id="abAdd" hidden aria-label="הוספה">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"/></svg>
    </button>
  </form>
  <div class="ab-sr" id="abLive" aria-live="polite"></div>
</div>
```
- `#addBar` is shown when the list screen (`#app`) is shown and hidden on the login screen.
- When any modal is open (`.modal.show`), set `addBar.inert = true` and `aria-hidden="true"`. It stays visible under the scrim.
- In the empty field, `#abPaste` shows. Once there is text, `#abPaste` hides and `#abChip`, `#abQty` and `#abAdd` show. Show and hide with the `hidden` attribute plus the enter transition in §3.3.

### 3.2 CSS

```css
.ab {
  position: fixed; inset-inline: 0; bottom: 0; z-index: 90;          /* under .modal (100) and toast (200) */
  padding: 8px var(--ab-gutter) calc(8px + env(safe-area-inset-bottom, 0px));
  transform: translate3d(0, calc(-1 * var(--kbd-offset)), 0);
  pointer-events: none;                                               /* only children are hit targets */
  /* scroll-edge effect instead of a hard border: content fades into the bar */
  background: linear-gradient(to top, var(--bg) 0%, var(--bg) 45%, color-mix(in srgb, var(--bg) 0%, transparent) 100%);
}
.ab > * { pointer-events: auto; max-width: 616px; margin-inline: auto; } /* 640 wrap − 2×12 */
.ab.kbd-open { padding-bottom: 8px; }                                 /* safe-area only when the keyboard is closed */

.ab-field {
  position: relative; display: flex; align-items: center; gap: 4px;
  height: var(--ab-field-h); padding: 4px; padding-inline-start: 0;
  background: var(--ab-material);
  -webkit-backdrop-filter: blur(20px) saturate(180%); backdrop-filter: blur(20px) saturate(180%);
  border-radius: var(--ab-radius-field);
  box-shadow: var(--ab-shadow-bar);
  transition: box-shadow var(--ab-dur-swap) ease;
}
.ab-field:focus-within { box-shadow: var(--ab-shadow-bar), 0 0 0 2px var(--ab-ring); }
.ab[data-state="error"] .ab-field { box-shadow: var(--ab-shadow-bar), 0 0 0 2px var(--ab-danger); }

.ab-input {
  flex: 1 1 auto; min-width: 0; height: 44px; border: 0; outline: 0; background: transparent;
  padding-inline: 18px 6px; color: var(--ab-ink);
  font: 400 var(--ab-font-input)/22px inherit; letter-spacing: -0.01em;
}
.ab-input::placeholder { color: var(--ab-muted); opacity: 1; }

/* aisle chip — inside the field, at the end of the text */
.ab-chip {
  position: relative; flex: 0 1 auto; max-width: 40%; height: 32px;
  display: inline-flex; align-items: center; gap: 4px; padding-inline: 10px 8px;
  border: 0; border-radius: var(--ab-radius-chip);
  background: var(--ab-accent-tint); color: var(--ab-accent-ink);
  font: 600 var(--ab-font-chip)/1 inherit; white-space: nowrap; cursor: pointer;
  transition: transform var(--ab-dur-press) var(--ab-ease-out), background-color var(--ab-dur-swap) ease;
}
.ab-chip::before { content: ""; position: absolute; inset: -6px -2px; }          /* 44px hit area */
.ab-chip-label { overflow: hidden; text-overflow: ellipsis; }
.ab-chip-caret { width: 12px; height: 12px; flex: none; opacity: .7; }
.ab-chip:active { transform: scale(0.96); }
.ab-chip[data-conf="low"]  { background: transparent; color: var(--ab-ink-2); box-shadow: inset 0 0 0 1.5px var(--ab-muted); }  /* "not sure" */
.ab-chip[data-manual]      { background: var(--ab-accent-tint); box-shadow: inset 0 0 0 1.5px var(--ab-ring); }            /* user chose it */
.ab-chip-label.swap        { animation: ab-swap var(--ab-dur-swap) ease; }  /* only when the aisle *changes*, max once per 120ms */
@keyframes ab-swap { 0% { opacity: .2; filter: blur(2px); } 100% { opacity: 1; filter: blur(0); } }

/* qty pill */
.ab-qtybtn {
  flex: none; min-width: 44px; height: 44px; padding-inline: 8px; border: 0; border-radius: 22px;
  background: transparent; color: var(--ab-muted); font: 600 15px/1 inherit; font-variant-numeric: tabular-nums;
  transition: transform var(--ab-dur-press) var(--ab-ease-out), background-color var(--ab-dur-press) ease;
}
.ab-qtybtn[data-set] { color: var(--ab-accent-ink); background: var(--ab-accent-tint); }
.ab-qtybtn:active { transform: scale(0.94); background: var(--ab-fill-press); }

/* paste (empty field) */
.ab-paste { flex: none; width: 44px; height: 44px; border: 0; border-radius: 22px; background: transparent; color: var(--ab-ink-2); display: grid; place-items: center; }
.ab-paste svg { width: 22px; height: 22px; }
.ab-paste:active { background: var(--ab-fill-press); transform: scale(0.94); }

/* add button */
.ab-add {
  flex: none; width: 44px; height: 44px; border: 0; border-radius: 50%;
  background: var(--ab-accent-fill); color: #fff; display: grid; place-items: center;
  transition: transform var(--ab-dur-press) var(--ab-ease-out), opacity var(--ab-dur-in) var(--ab-ease-out), background-color var(--ab-dur-press) ease;
}
.ab-add svg { width: 22px; height: 22px; }
.ab-add:active { transform: scale(0.92); }
.ab-add:disabled { background: var(--ab-fill-press); color: var(--ab-muted); }
@media (hover: hover) and (pointer: fine) {
  .ab-add:hover:not(:disabled) { background: color-mix(in srgb, var(--ab-accent-fill) 88%, #000); }
  .ab-paste:hover, .ab-qtybtn:hover { background: var(--ab-fill); }
}
:where(.ab button):focus-visible { outline: 2px solid var(--ab-ring); outline-offset: 2px; }

/* appear when the field gets text (iMessage send-button morph) */
.ab-add, .ab-qtybtn, .ab-chip { opacity: 1; transform: scale(1); }
@starting-style { .ab-add:not([hidden]), .ab-qtybtn:not([hidden]), .ab-chip:not([hidden]) { opacity: 0; transform: scale(0.9); } }
/* no @starting-style support (iOS < 17.5): they just appear. That is acceptable. */

/* receipt pill */
.ab-receipt {
  display: flex; align-items: center; gap: 10px; width: max-content; max-width: 100%;
  margin: 0 0 8px; margin-inline-start: 4px; padding-block: 6px; padding-inline: 14px 6px;
  min-height: 36px; border-radius: 18px;
  background: var(--ab-ink); color: var(--ab-material-solid);         /* inverted, like the existing toast */
  font: 500 14px/1.3 inherit; box-shadow: 0 6px 20px rgba(0,0,0,.18);
  transition: opacity var(--ab-dur-in) var(--ab-ease-out), transform var(--ab-dur-in) var(--ab-ease-out);
}
.ab-receipt-text { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ab-receipt-act { border: 0; background: transparent; color: var(--ab-accent); font: 700 14px/1 inherit; min-height: 32px; padding-inline: 10px; border-radius: 12px; }
:root[data-theme="dark"] .ab-receipt-act { color: var(--ab-accent-fill); }  /* on the light pill in dark mode */
.ab-receipt-act:active { background: rgba(127,127,127,.2); }
.ab-receipt[data-leaving] { opacity: 0; transform: translateY(4px); transition-duration: var(--ab-dur-out); }
@starting-style { .ab-receipt:not([hidden]) { opacity: 0; transform: translateY(6px); } }

/* inline error / offline message */
.ab-msg { margin: 0 4px 8px; padding: 8px 12px; border-radius: 12px; background: var(--ab-danger-tint); color: var(--ab-danger); font: 500 14px/1.35 inherit; }

/* panel */
.ab-panel {
  margin-bottom: 8px; border-radius: var(--ab-radius-panel); overflow: hidden;
  background: var(--ab-material);
  -webkit-backdrop-filter: blur(24px) saturate(180%); backdrop-filter: blur(24px) saturate(180%);
  box-shadow: var(--ab-shadow-panel);
  max-height: var(--ab-panel-max, 320px);
  transform-origin: 50% 100%;                     /* grows out of the bar (spatial origin) */
  transition: opacity var(--ab-dur-in) var(--ab-ease-out), transform var(--ab-dur-in) var(--ab-ease-out);
}
@starting-style { .ab-panel:not([hidden]) { opacity: 0; transform: translateY(8px) scale(0.98); } }
.ab-panel[data-leaving] { opacity: 0; transform: translateY(6px) scale(0.98); transition-duration: var(--ab-dur-out); }
.ab-panel { display: flex; flex-direction: column; }
.ab-panel > * { display: none; min-height: 0; max-height: var(--ab-panel-max, 320px); }  /* each mode scrolls itself; without this the panel would clip the best rows of the column-reverse list */
.ab-staples { flex-direction: column; overflow-y: auto; overscroll-behavior: contain; }
.ab-panel[data-mode="suggest"] .ab-suggest,
.ab-panel[data-mode="staples"] .ab-staples,
.ab-panel[data-mode="aisle"]   .ab-aisles,
.ab-panel[data-mode="qty"]     .ab-qty { display: flex; }
/* mode switches inside an open panel: content swaps instantly. No slide, because it happens per keystroke or per tap. */

.ab-sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }

/* reduced transparency / more contrast */
@media (prefers-reduced-transparency: reduce) {
  .ab-field, .ab-panel { background: var(--ab-material-solid); -webkit-backdrop-filter: none; backdrop-filter: none; }
}
@media (prefers-contrast: more) {
  .ab-field, .ab-panel { background: var(--ab-material-solid); box-shadow: 0 0 0 1.5px var(--ab-ink); }
  .ab-chip[data-conf="low"] { box-shadow: inset 0 0 0 1.5px var(--ab-ink); }
}
```

### 3.3 Bar states

| State | Trigger | Field | Trailing controls | Panel |
|---|---|---|---|---|
| **idle** | not focused, empty | placeholder "מה צריך לקנות?" | paste icon | hidden |
| **focused-empty** | focus, empty | caret, placeholder stays | paste icon | `staples` (§7.1) until the first add of this focus session, then hidden |
| **typing** | ≥1 char | text | chip (from 2 chars), qty pill, add button | `suggest` if there are rows, else hidden |
| **aisle** | tap the chip | text kept, focus kept | chip `aria-expanded=true` | `aisle` grid |
| **qty** | tap the qty pill | text kept | qty pill pressed | `qty` popover |
| **error** | add failed (no WS) | text **kept**, red ring | add button enabled (retry) | hidden. `#abMsg` is shown |
| **offline** | `ws.readyState !== 1` for >2s (the "מתחבר מחדש…" state) | text can be typed and is kept | add button `disabled` | hidden. `#abMsg` (persistent): "אין חיבור כרגע. אפשר להוסיף כשהחיבור יחזור." There is no offline queue (§12) |
| **disabled** | modal open | inert | — | — |

Hover (fine pointer only): ghost buttons get the `--ab-fill` background. Active: scale 0.92–0.96 on round buttons, `--ab-fill-press` on rows, all on press (`:active`), never on release. Focus-visible: 2px accent outline. There is no loading state on the add button: the add is one WS message and the result arrives as `state` within milliseconds.

---

## 4. Placement, keyboard and scroll

### 4.1 Always reachable
- It is fixed to the bottom in view mode and in edit mode. It is not hidden on scroll: adding is the primary action besides checking.
- The list must clear it, so `.wrap` gets `padding-bottom: calc(var(--addbar-h) + 24px)`. The cart section from the list facet is the last thing on the page and must stay fully visible above the bar.
- **The toast moves above the bar:** `.toast { bottom: calc(var(--addbar-h) + var(--kbd-offset) + 12px); }` (the current value is `20px`). Toasts from other facets, such as undo or "X עזב/ה", then never sit under the bar.

### 4.2 `--addbar-h`
Only the field row counts: field + 8px top + 8px bottom + safe-area. The panel, receipt and message are overlays above it and must **not** change `--addbar-h`, or the list would jump on every focus.
```js
const bar = document.getElementById('addBar');
const field = document.getElementById('abForm');
function measureBar() {
  const cs = getComputedStyle(bar);
  const h = field.offsetHeight + parseFloat(cs.paddingTop) + parseFloat(cs.paddingBottom);
  document.documentElement.style.setProperty('--addbar-h', Math.round(h) + 'px');
}
new ResizeObserver(measureBar).observe(field);   // field height changes with Dynamic Type / zoom
addEventListener('resize', measureBar);
```
While `#addBar` is hidden (login screen), set `--addbar-h: 0px` so login toasts sit at the normal bottom.
Skip `measureBar` while `.kbd-open` is set. The keyboard removes the safe-area padding, and the list must not reflow under the keyboard.

### 4.3 Riding the keyboard (iOS needs this; Android gets it from `interactive-widget`)
```js
const vv = window.visualViewport;
let lastOff = 0;
function placeBar() {
  if (!vv) return;
  const off = Math.max(0, Math.round(window.innerHeight - vv.height - vv.offsetTop));
  const big = Math.abs(off - lastOff) > 40;                 // keyboard open/close, not a 1px wobble
  bar.style.transition = big && !reduceMotion() ? `transform var(--ab-dur-kbd) var(--ab-ease-drawer)` : 'none';
  document.documentElement.style.setProperty('--kbd-offset', off + 'px');
  bar.classList.toggle('kbd-open', off > 80);
  // panel can use the space between the top chrome and the bar
  const room = vv.height - (bar.querySelector('.ab-field').offsetHeight + 16) - 72 /* top breathing room */;
  bar.style.setProperty('--ab-panel-max', Math.max(160, Math.min(room, 6 * 52 + 40)) + 'px');
  lastOff = off;
}
vv && vv.addEventListener('resize', placeBar);
vv && vv.addEventListener('scroll', placeBar);
addEventListener('orientationchange', placeBar);
placeBar();
const reduceMotion = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
```
- Opening the keyboard on iOS can scroll the window. `vv.offsetTop` is in the formula, so the bar still lands right on the keyboard.
- **Needs a real iPhone.** Safari fires `visualViewport.resize` at different points of the keyboard animation depending on the version. If the bar visibly trails the keyboard, set `--ab-dur-kbd` to `0ms`, since snapping beats lagging. This cannot be verified in Chromium emulation.

### 4.4 Focus rules (the heart of fast multi-add)
- Every button in `.ab` and every row or tile in the panel does this: `el.addEventListener('pointerdown', e => e.preventDefault())`. This stops the input from blurring, so the keyboard stays up. Their `click` handlers do the work.
- After a successful add: `input.value = ''`, and the input keeps focus. If focus was lost anyway (iOS can drop it after a DOM update), call `input.focus({ preventScroll: true })` inside the same tick of the user gesture.
- Tapping anywhere outside `.ab` (on the list, the header) blurs the input natively, which drops the keyboard and closes the panel. Checking an item while typing works in one tap: iOS blurs and dispatches the click.
- `Escape` closes the panel first; a second `Escape` blurs. `Tab` follows the DOM order (input → chip → qty → add).

---

## 5. Suggestions

### 5.1 Sources and order (priority, best first)
1. **On this list.** These are existing items whose normalized name equals or starts with the query. At most 2 rows. They prevent duplicates (§8).
2. **Generic terms.** These come from the categorizer's dictionary (`Aisles.suggest(q, 5)`), with prefix matches before substring matches. Terms this device added before are boosted (`shop_hist` count × recency). At most 5 rows. Each row carries its aisle.
3. **Supermarket products.** These come from `/api/catalog/search` and appear only when the query is ≥2 chars. At most 4 rows, under a header "מוצרים מהסופר".

Hide a generic row that is identical (normalized) to the typed text: Enter already adds that text.
Total visible rows are capped by `--ab-panel-max` (about 6 rows). The panel scrolls internally with `overscroll-behavior: contain`.

### 5.2 Order on screen: best match closest to the thumb
The panel sits *above* the bar, so priority runs **bottom-up**. The best row touches the input, where the thumb already is. The DOM stays in priority order (screen readers read best-first), and CSS reverses it visually:
```css
.ab-suggest { flex-direction: column-reverse; overflow-y: auto; overscroll-behavior: contain; padding-block: 6px; }
.ab-group { display: flex; flex-direction: column-reverse; }
.ab-group-head { order: 99; }   /* in column-reverse, highest order = visual top of its group */
```
Column-reverse scroll containers start scrolled to the end (the bottom), so the best rows are visible first. Keyboard: `ArrowUp` moves to the next suggestion by priority (visually upward). `ArrowDown` moves back, and from the first row it returns to the input. `Enter` on an active row picks it.

### 5.3 Row DOM and CSS
```html
<div class="ab-group" role="group" aria-label="מוצרים מהסופר">
  <div class="ab-group-head" aria-hidden="true">מוצרים מהסופר</div>
  <div class="ab-row" role="option" id="abo-7" aria-selected="false" data-kind="product">
    <span class="ab-row-aisle" aria-hidden="true">🥫</span>
    <span class="ab-row-main">
      <span class="ab-row-name"><span class="m">חלב קוק</span>וס</span>
      <span class="ab-row-meta">תבורי · 400 מ״ל</span>
    </span>
    <span class="ab-row-end"></span>
  </div>
</div>
```
```css
.ab-row { display: flex; align-items: center; gap: 12px; min-height: var(--ab-row-h); padding-inline: 14px 12px; cursor: pointer; }
.ab-row[aria-selected="true"] { background: var(--ab-fill); }
.ab-row:active { background: var(--ab-fill-press); }                   /* instant, on press */
@media (hover: hover) and (pointer: fine) { .ab-row:hover { background: var(--ab-fill); } }
.ab-row-aisle { flex: none; width: 32px; height: 32px; border-radius: 10px; display: grid; place-items: center; background: var(--ab-fill); font-size: 18px; }
.ab-row-main { flex: 1; min-width: 0; display: flex; flex-direction: column; }
.ab-row-name { font: 600 var(--ab-font-row)/22px inherit; color: var(--ab-ink); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ab-row-name .m { font-weight: 400; color: var(--ab-ink-2); }        /* the typed part is quiet, the completion is strong */
.ab-row-meta { font: 400 var(--ab-font-meta)/17px inherit; color: var(--ab-muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ab-row-end { flex: none; display: inline-flex; gap: 6px; align-items: center; }
.ab-badge { font: 600 12px/1 inherit; padding: 5px 8px; border-radius: 999px; background: var(--ab-fill); color: var(--ab-ink-2); }
.ab-badge.cart { background: var(--ab-accent-tint); color: var(--ab-accent-ink); }
.ab-row-btn { min-width: 44px; height: 36px; padding-inline: 12px; border: 0; border-radius: 18px; background: var(--ab-accent-tint); color: var(--ab-accent-ink); font: 700 14px/1 inherit; }
.ab-row-btn:active { transform: scale(0.95); }
.ab-group-head { padding: 10px 16px 4px; font: 600 12px/16px inherit; letter-spacing: .02em; color: var(--ab-muted); }
.ab-group + .ab-group { border-bottom: 0.5px solid var(--ab-hairline); }  /* visual separator between blocks */
```
Match highlighting: compare *normalized* strings (via `Aisles.normalize`: strip niqqud, unify ׳/'/` and ״/", collapse spaces, final letters → regular for comparison only). Map the match back to the original characters for the `<span class="m">`. If the mapping fails, render without the highlight. Never render wrong highlight boundaries.

Per kind:
| kind | name | meta line | end | tap |
|---|---|---|---|---|
| `onlist` (unchecked) | item name | `×2` if it has a qty, else nothing | badge "כבר ברשימה" + button "+1" | Row: scrolls the item into view and flashes it (§10.3); the input is cleared. "+1": §8 increment. |
| `oncart` (checked) | item name | — | badge "בעגלה" + button "להחזיר" | "להחזיר" (or the row): uncheck, §8. |
| `term` | dictionary term | aisle name, e.g. "שימורים" | — | adds the term to its aisle (with the current qty) |
| `product` | product name (clipped, §5.5) | brand · size | — | adds the clipped product name to the product's aisle (or classify(name) if the API gives none) |

Rows update **instantly** on input: no fade, no stagger, no height animation. This is keystroke-frequency UI.

### 5.4 Catalog API — required contract (not in `server.js` today)
`/api/catalog/search` **does not exist yet**. This is what the UI needs. The dev agent that builds it owns the final shape; the UI must tolerate any missing field.
```
GET /api/catalog/search?q=<urlencoded, trimmed, ≥2 chars>&limit=4
Authorization: Bearer <token>
200 → { "items": [ { "name": "חלב קוקוס תבורי 400 מ\"ל", "brand": "תבורי", "size": "400 מ\"ל", "catKey": "canned", "code": "7290000000000" } ] }
```
- Client: debounce **150ms** after the last keystroke. One request in flight; `AbortController` aborts the previous one. Timeout **1200ms**. Keep an in-memory LRU cache of 50 queries. If the query is a prefix of a cached query that returned 0 items, don't refetch.
- If the API fails (404, 5xx, timeout, offline, or SW-served without network), **the products group simply doesn't render.** There is no error UI, and generic suggestions are never delayed by the network.
- Loading: if the request takes >400ms, show one muted row "מחפשים בסופר…" in the products group, with a 14px spinner (`.spinner` scaled, 0.6s linear). Otherwise show nothing, so fast responses don't flash.
- A stale response (for an older query) is dropped.

### 5.5 Clipping product names to the item limit (80 chars)
Use the product's `name` as-is when it is ≤ 40 chars. Otherwise build `brand ? name without a leading duplicate brand : name`, cut at the last word boundary ≤ 40 chars, and drop a trailing size if one is present in `size` (the size already shows in the meta line). This makes long feed names like "שימורי תירס מתוק גמבו 540 גרם מארז 3 יח'" readable in the list. The hard cap is 80 (the server's `LIMITS.item`). If the API returns `code`, send it as `code` on `addItem`. The server may store it (other facets: barcode/price later). Old servers ignore it.

---

## 6. Aisle chip and aisle picker

### 6.1 Detection contract (consumed, not built here)
The categorizer module (another dev agent) is assumed to expose:
```js
Aisles.TAXONOMY            // [{ id:'canned', name:'שימורים', emoji:'🥫', order:11 }, …] — the fixed 24
Aisles.classify(text)      // → { id:'canned', confidence: 0..1 }   (sync, <1ms)
Aisles.normalize(text)     // shared normalization for matching
Aisles.suggest(q, n)       // → [{ name:'חלב קוקוס', id:'canned' }, …]
Aisles.legacyId(catName)   // 'מוצרי חלב' → 'dairy_eggs', unknown → null
```
If the real module uses other names, adapt the calls. The behaviour below is what matters.

### 6.2 Chip behaviour
- It appears once the parsed name (after qty extraction, §7.3) is ≥2 chars, and it is hidden below that.
- Label: the emoji and the taxonomy Hebrew name, or the name of the custom category when the target is custom. It truncates with an ellipsis at `max-width: 40%`. Below a 340px viewport, show only the emoji and the caret; the full name stays in `aria-label`.
- `aria-label`: `מחלקה: שימורים. הקשה לשינוי`.
- **Resolution order** for the chip's aisle:
  1. the manual choice for this add (set from the picker or from a per-category "add here", §11),
  2. the device override map `shop_aisle_fix[normalize(name)]` (learned from past manual choices),
  3. the active suggestion row's aisle (while one is arrow- or hover-selected),
  4. `Aisles.classify(name)`.
- Confidence < 0.5 or `id === 'other'` → `data-conf="low"` (outlined, neutral color). It reads as "I'm not sure; tap to choose" without extra words.
- Manual choice → `data-manual` (accent ring). It stays while the user edits the same text and resets when the field is cleared or after an add.
- Label updates: the text changes immediately. When the **aisle id** changes, play the `ab-swap` blur-in, throttled so it runs at most once per 120ms. If the id stays the same, nothing plays.

### 6.3 Aisle picker (`data-mode="aisle"`)
It opens **in the panel above the bar**, not as a separate sheet, so the keyboard stays up and the text stays visible. The picker replaces the suggestion list while it's open.
```html
<div class="ab-aisles" role="radiogroup" aria-label="באיזו מחלקה?">
  <div class="ab-aisles-head">באיזו מחלקה? <span>נזכור את הבחירה בפעם הבאה</span></div>
  <div class="ab-aisle-grid">
    <button type="button" role="radio" aria-checked="true" class="ab-aisle" data-key="canned"><span class="e">🥫</span><span class="t">שימורים</span></button>
    … 24 taxonomy tiles in walking order (`order` 1→23), then the list's custom categories, then "שונות" (24) …
    <button type="button" class="ab-aisle ab-aisle-new"><span class="e">＋</span><span class="t">מחלקה חדשה</span></button>
  </div>
</div>
```
```css
.ab-aisles { flex-direction: column; max-height: var(--ab-panel-max); }
.ab-aisles-head { padding: 12px 16px 8px; font: 600 15px/20px inherit; color: var(--ab-ink); display: flex; justify-content: space-between; gap: 8px; }
.ab-aisles-head span { font: 400 12px/20px inherit; color: var(--ab-muted); }
.ab-aisle-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; padding: 0 10px 10px; overflow-y: auto; overscroll-behavior: contain; }
@media (max-width: 359px) { .ab-aisle-grid { grid-template-columns: repeat(3, 1fr); } }
.ab-aisle { min-height: 64px; padding: 8px 4px; border: 0; border-radius: 14px; background: var(--ab-fill); color: var(--ab-ink);
  display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 4px; text-align: center;
  transition: transform var(--ab-dur-press) var(--ab-ease-out), background-color var(--ab-dur-press) ease; }
.ab-aisle .e { font-size: 22px; line-height: 1; }
.ab-aisle .t { font: 500 12.5px/15px inherit; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.ab-aisle:active { transform: scale(0.95); background: var(--ab-fill-press); }
.ab-aisle[aria-checked="true"] { background: var(--ab-accent-tint); box-shadow: inset 0 0 0 2px var(--ab-ring); color: var(--ab-accent-ink); }
.ab-aisle-custom .e { font-size: 15px; }  /* custom categories show "🏷️" */
```
- On open, the grid scrolls so the checked tile is in view (`block: 'nearest'`).
- Tapping a tile sets the manual choice, writes `shop_aisle_fix[normalize(name)] = key` (or `cat:<category name>` for a custom category), closes the picker and returns to `suggest` mode. Focus stays in the input.
- A remembered `cat:<name>` that doesn't exist on the current list is still honored: the server creates the category by name. If the user would rather not have that, picking another aisle overwrites the memory.
- "מחלקה חדשה" uses the existing `askText('מחלקה חדשה', '', 'הוספה')` modal. The keyboard re-targets to the modal input, which is acceptable for this rare action. When it closes, the new name becomes the manual choice (a custom category, created by the `addItem` `catName`) and the add bar re-focuses.
- Tapping the chip again, or `Escape`, closes the picker without changing anything.
- Cap `shop_aisle_fix` at 300 entries and drop the oldest. It is per device; sharing it across the family is out of scope here.

### 6.4 Resolving the target category when sending (fixes the duplicate-card bug)
```js
// key: taxonomy id ('canned') or 'cat:<name>' for a custom category.
// Custom choices are stored BY NAME, never by catId: a catId belongs to one list and dies with its category.
const PRIMARY_LEGACY = { dairy_eggs: 'מוצרי חלב' };   // 'משקאות חלבון' also maps to dairy_eggs; prefer the primary
function targetFor(key, name) {
  if (key.startsWith('cat:')) {
    const cn = key.slice(4);
    const hit = state.find(c => c.name === cn);
    return hit ? { catId: hit.id, catName: cn } : { catName: cn };  // server creates it by name if missing
  }
  const t = Aisles.TAXONOMY.find(a => a.id === key) || Aisles.TAXONOMY.find(a => a.id === 'other');
  // 1) a category already tagged with this key (if the server stores cat.key)
  // 2) a category whose name is the taxonomy name
  // 3) the primary legacy name for this key, then any legacy-named category that maps to it
  const hit = state.find(c => c.key === key) || state.find(c => c.name === t.name)
           || (PRIMARY_LEGACY[key] && state.find(c => c.name === PRIMARY_LEGACY[key]))
           || state.find(c => Aisles.legacyId(c.name) === key);
  return hit ? { catId: hit.id, catKey: key, catName: hit.name } : { catKey: key, catName: t.name };
}
// send({ type:'addItem', ...targetFor(key), name, qty, code })
```
Always sending `catName` alongside `catId` means a stale `catId` still lands in the right place: the server's `findCat` misses, and `catByName(catName)` finds or creates the category, instead of falling back to "נלווים".
`catKey` is additive: today's server ignores it, and the server agent may use it to store `cat.key` and sort by aisle order. `catId` wins whenever a matching category exists. Old clients and servers keep working, which satisfies SPEC §8 compatibility.

---

## 7. Quantity

### 7.1 Inline parsing (main path: no extra taps)
Parse the input live. The parsed qty shows in the qty pill (`data-set`), and the *name* is what gets classified and sent.

| Typed | name | qty |
|---|---|---|
| `3 חלב` | חלב | 3 |
| `חלב 3` | חלב | 3 |
| `חלב x3` / `חלב ×3` / `חלב *3` / `3x חלב` | חלב | 3 |
| `2 ק"ג עגבניות` / `2 קילו עגבניות` / `עגבניות 2 ק״ג` | עגבניות | 2 ק״ג |
| `1.5 ק"ג תפוחים` / `1,5 ק״ג תפוחים` | תפוחים | 1.5 ק״ג |
| `500 גרם גבינה צהובה` / `500 ג' גבינה` | גבינה צהובה | 500 גרם |
| `2 ליטר חלב` | חלב | 2 ליטר |
| `3 חבילות פסטה` / `3 אריזות פסטה` | פסטה | 3 אריזות |
| `חלב 3%` / `חלב 1%` | **חלב 3%** | — (a `%` is a product variant, never a qty) |
| `קוקה קולה 1.5` | **קוקה קולה 1.5** | — (a bare trailing decimal without a unit is part of the name) |
| `7 up` / `סבון 3 ב-1` | unchanged | — (a number glued to words or followed by `ב-` stays in the name) |
| `3` | — | — (no name → add is blocked, hint "צריך גם שם מוצר") |

Rules:
- A leading integer 1–99, or a decimal *with a unit*, followed by a space.
- A trailing integer 1–99 preceded by a space, or `x|×|*` followed by an integer. Never when followed by `%`.
- Units are normalized to `ק״ג`, `גרם`, `ליטר`, `מ״ל`, `יח׳`, `אריזות`. Recognized forms: ק"ג/ק״ג/קג/קילו, גרם/גר/גר'/ג', ליטר/ל', מ"ל/מל, יח'/יחידות, חבילה/חבילות/אריזה/אריזות/מארז.
- The qty string is clipped to 10 chars (`LIMITS.qty`). `1` without a unit is sent as `''`, because the list shows `×N` only when it is meaningful.

This replaces `parseQuantity()`. The paste flow (§9) uses the same function.

### 7.2 Qty pill and popover (secondary path)
- The pill shows `×1` in muted text when nothing is set. When a qty is set it shows `×3` or `2 ק״ג`, tinted.
- Tap → `data-mode="qty"` popover, anchored above the pill. In RTL the pill is at the inline-end, so use `transform-origin` at the pill's x position and the bottom: `--ab-pop-x` is set from the pill's rect.
```html
<div class="ab-qty" role="group" aria-label="כמות">
  <button type="button" class="ab-step" data-d="-1" aria-label="פחות">−</button>
  <output class="ab-qty-out" aria-live="polite">2</output>
  <button type="button" class="ab-step" data-d="1" aria-label="יותר">+</button>
  <div class="ab-units" role="radiogroup" aria-label="יחידה">
    <button type="button" role="radio" aria-checked="true" data-u="">יח׳</button>
    <button type="button" role="radio" data-u="ק״ג">ק״ג</button>
    <button type="button" role="radio" data-u="גרם">גרם</button>
    <button type="button" role="radio" data-u="ליטר">ליטר</button>
    <button type="button" role="radio" data-u="אריזות">אריזות</button>
  </div>
</div>
```
```css
.ab-qty { flex-wrap: wrap; align-items: center; justify-content: center; gap: 10px; padding: 12px; }
.ab-step { width: 52px; height: 52px; border: 0; border-radius: 50%; background: var(--ab-fill); color: var(--ab-ink); font: 500 26px/1 inherit; }
.ab-step:active { transform: scale(0.92); background: var(--ab-fill-press); }
.ab-qty-out { min-width: 64px; text-align: center; font: 600 28px/1 inherit; font-variant-numeric: tabular-nums; letter-spacing: -0.02em; }
.ab-units { flex-basis: 100%; display: flex; gap: 6px; justify-content: center; }
.ab-units button { min-height: 36px; padding-inline: 12px; border: 0; border-radius: 18px; background: var(--ab-fill); color: var(--ab-ink-2); font: 500 14px/1 inherit; }
.ab-units [aria-checked="true"] { background: var(--ab-accent-fill); color: #fff; }
```
- Steps: integers 1–99 for יח׳ and אריזות. For ק״ג: 0.5 steps (0.5–20). For גרם: 100 steps (100–2000). For ליטר: 0.5 steps.
- **Press and hold** repeats after 400ms, then every 120ms, then every 60ms after 1s. The value change is instant, with no tween. `navigator.vibrate?.(5)` fires on each step on Android; nothing on iOS.
- When the user changes the pill, rewrite the input to the bare name (strip any inline qty), so the field never disagrees with the pill.
- Enter (the keyboard stays open) adds with this qty. Tapping the pill again, `Escape`, or typing in the input closes the popover.

---

## 8. What happens on add

### 8.1 The commit pipeline (Enter, the add button, a term or product row, or a staple chip)
```
parse → name, qty
if !name                          → hint "צריך גם שם מוצר" (inline #abMsg, 2.5s), keep focus, stop
multi? (contains "," or ";")       → §9.1 quick multi-add
dup = find(normalize(name)) on list
  unchecked dup                    → §8.2
  checked dup (in cart)            → §8.3
key = chip resolution (§6.2)
ok = send({type:'addItem', ...targetFor(key), name, qty, code?})
!ok                                → error state (§3.3), text kept, stop
remember: shop_hist[norm] = {name, key, n+1, t:now}
pendingFresh.push({ norm, key, at: now })   // to find the new row in the next `state`
clear input, reset qty/chip/manual, keep focus
receipt (§8.4), live region, haptic (§10.4)
```

### 8.2 Duplicate of an unchecked item
- If the existing qty is empty or a bare integer, send `setQty` to `n+1`; an empty qty counts as 1, so it becomes `2`. Receipt: **"חלב כבר ברשימה · עכשיו ×2"** with action **"ביטול"**, which sends `setQty` back to the old value.
- If the existing qty has a unit (`1 ק״ג`), add nothing. Receipt: **"חלב כבר ברשימה"** with action **"להוסיף בכל זאת"**, which forces the `addItem`.
- In both cases the existing row gets the flash (§10.3).

### 8.3 Duplicate of a checked item (it's in "בעגלה")
- Send `toggle` with `done:false`. The list facet moves it back to its aisle. Receipt: **"חלב חזר מהעגלה לרשימה"** with action **"ביטול"**, which sends `toggle` `done:true`.
- Rationale: typing an item you already put in the cart means "I need more of it". Unchecking puts it back in front of the shopper without a second row.

### 8.4 Receipt pill
- Text: `✓ {name} · {emoji} {aisle}`, for example **"✓ חלב קוקוס · 🥫 שימורים"**. Action: **"שינוי"**.
- It sits above the bar at the inline-start and lasts **4s**. Each new add **replaces** it in place: the text crossfades with `ab-swap` and the pill doesn't stack or re-enter. The 4s restarts on each replace. Pause the timer while the pill is pressed and while `document.hidden`.
- It is hidden while the panel is open, because typing the next item takes over the space.
- "שינוי" opens the aisle picker for **that just-added item**. Picking an aisle moves it:
  - Preferred: a new WS message `moveItem { itemId, ...targetFor(key) }`. **The server does not have this today.** The server agent should add it; it keeps `id`, `qty`, `img` and `done`.
  - Fallback if the server lacks `moveItem`: `deleteItem` followed by `addItem` into the new target. Suppress the `undoable` toast caused by this delete (match `label:'item'` within 1s of our own move).
  - The pick is also written to `shop_aisle_fix`, so next time it lands right.
  - The picker for a past item shows one extra row at the bottom: **"🗑️ להסיר מהרשימה"** (danger text), which sends `deleteItem`. The server's undo toast then appears as usual.
- Multi-add receipt: **"✓ נוספו 3 מוצרים"** with action **"הצגה"**, which scrolls to the first one.

### 8.5 Where the item appears
- The item lands in its aisle card. Aisle cards are sorted in walking order by the list facet, so a new aisle card appears in its place, not at the end.
- **No auto-scroll while the keyboard is open.** Jumping the list under a typing user is disorienting, and the receipt is the feedback.
- If the add came while the keyboard was **closed** (a tap on a staple chip after blur, a paste-sheet add, or "הצגה" in the receipt) and the new row is off-screen, scroll it into view: `row.scrollIntoView({ block: 'center', behavior: reduceMotion() ? 'auto' : 'smooth' })`, accounting for `--addbar-h` (use `scroll-margin-bottom: calc(var(--addbar-h) + 16px)` on `.item`).
- To find the new row: on the next `state`, the item id that wasn't in the previous `state` and whose normalized name matches a `pendingFresh` entry (≤5s old) is "ours". Mark it `data-fresh="mine"`. Items others added get `data-fresh="remote"`.
- **Never mark rows fresh on `init`**, on the first `state` after `switchList`, or after a reconnect. On those, silently reset `prevIds` to the current ids. Mark fresh only on a `state` message that follows a `state` or `init` of the **same** list on the **same** socket. Otherwise the whole list flashes on load.

---

## 9. Multi-add

### 9.1 Quick multi-add from the bar
If the parsed text contains `,`, `;` or `،`, Enter splits it into parts, trims them, runs `parseQuantity` on each, and drops parts shorter than 2 chars. If ≥2 parts remain, everything goes in **one** `addPasted` with per-item `catKey`, `catName` and `catId` from `targetFor`. Today's server reads `it.cat` as the name, so also send `cat: <resolved category name>` for compatibility. Duplicates follow §8.2/§8.3, applied before sending, and they are excluded from the `addPasted`. Receipt: "✓ נוספו 3 מוצרים".

### 9.2 Pasting a list into the bar
On `paste` into `#abInput`: if the clipboard text contains a newline or ≥2 commas, `preventDefault()` and open the **paste sheet** pre-filled with the text. A single line pastes normally.

### 9.3 Paste sheet ("הוספת כמה מוצרים")
Entry points: the paste icon in the empty bar, the "הדבקת רשימה" row in the staples panel, and §9.2. The current `pasteBtn` in the edit-mode toolbar is **removed**; the paste icon in the bar replaces it in both modes. It reuses the `#pasteModal` element, restyled as a bottom sheet according to the sheets/modals facet. Content and behaviour:

```
┌────────────────────────────────────────────┐
│ הוספת כמה מוצרים                    ביטול   │
│ מדביקים רשימה מוואטסאפ או מהפתקים — מוצר  │
│ בכל שורה או מופרדים בפסיק. כמות: ״3 חלב״.  │
│ ┌────────────────────────────────────────┐ │
│ │ textarea (5 rows, 16px+, dir=auto)     │ │
│ └────────────────────────────────────────┘ │
│ יתווספו 9 מוצרים ב-5 מחלקות                │
│ 🥬 ירקות                                    │
│  ☑ עגבניות          ×2        [🥬 ירקות ▾]  │
│  ☑ מלפפונים                   [🥬 ירקות ▾]  │
│ 🥫 שימורים                                  │
│  ☑ חלב קוקוס                  [🥫 שימורים ▾]│
│  ☐ טונה   כבר ברשימה          [🥫 שימורים ▾]│
│ …                                          │
│ [        הוספת 9 מוצרים        ]            │  ← sticky footer, --ab-accent-fill, white text
└────────────────────────────────────────────┘
```
- The preview updates 150ms after typing stops. Rows are grouped by aisle in walking order, and each group header shows its emoji, name and a count.
- Each row has a checkbox (44px hit area, default on), the name, the qty (from `parseQuantity`), and an aisle chip in the same style as `.ab-chip`. Tapping the chip opens the aisle grid from §6.3 inside the sheet, as an inline expander under that row. Changes there are also written to `shop_aisle_fix`.
- Duplicates already on the list (unchecked) get the badge "כבר ברשימה" and are unchecked by default. Items in the cart get "בעגלה" and are also unchecked by default. If the user re-checks one, it follows §8.2/§8.3 on submit.
- Duplicate lines inside the paste merge into one row: if both have integer qtys they are summed; otherwise the first wins.
- Line cleanup, which fixes the current bug where bullet lines are dropped:
  - strip a WhatsApp export prefix `^\[?\d{1,2}[./]\d{1,2}[./]\d{2,4},? \d{1,2}:\d{2}\]?\s*(-\s*)?[^:]{1,30}:\s*`
  - strip leading bullets and checkboxes `^[\s\-–—•*·▪◦○●☐☑✓✔✗✘\[\]xX]+\s*` (an `x` counts only when it stands alone before a space)
  - strip numbering `^\d{1,2}[.)]\s+`
  - strip emoji
  - skip lines that end with `:` (section headers like "ירקות:")
  - skip lines shorter than 2 chars
  - then split each line on `,` / `;`.
- More than 300 items: show the first 300 and the note **"אפשר להוסיף עד 300 מוצרים בבת אחת"** (server cap).
- Footer button: **"הוספת N מוצרים"**. When N = 0 it is disabled and reads **"אין מה להוסיף"**. Submitting sends one `addPasted` and closes the sheet. Receipt: **"✓ נוספו N מוצרים"** with "הצגה", then the scroll from §8.5 to the first new row.
- Empty textarea state: the preview area shows the muted line "הרשימה תופיע כאן, מחולקת למחלקות".

---

## 10. Motion spec (complete)

| What | Frequency | Animate? | Spec |
|---|---|---|---|
| Typing → suggestions update | per keystroke | **No** | instant DOM swap |
| Chip label when the aisle **changes** | a few times per item | yes, tiny | `ab-swap` 160ms ease: opacity .2→1, blur 2px→0, throttled to 120ms |
| Panel open | per focus | yes | opacity 0→1, translateY(8px) scale(.98) → 0/1, 200ms `--ab-ease-out`, origin bottom-center, `@starting-style` |
| Panel close | per blur/add | yes, faster | → opacity 0, translateY(6px) scale(.98), 140ms; set `hidden` on `transitionend` (or after 160ms) |
| Panel mode switch (suggest ⇄ aisle ⇄ qty) | per tap | **No** | instant |
| Add/qty/chip buttons appear (first char) | per item | yes | from scale .9 + opacity 0, 200ms `--ab-ease-out` (`@starting-style`) |
| …disappear (field cleared) | per item | **No** | instant `hidden` (the field is clearing anyway) |
| Press feedback | every tap | yes | `:active` scale .92 (round) / .95–.96 (chips, tiles), 100ms `--ab-ease-out`; rows: background only |
| Bar follows keyboard | per focus/blur | yes if Δ>40px | transform 250ms `--ab-ease-drawer`; 0ms if it lags on device |
| Receipt in / replace / out | per add | yes | in: translateY(6px)+opacity, 200ms; replace: text `ab-swap`; out: 140ms |
| New row (mine/remote) | per add | yes | see 10.3 |
| Error ring | rare | yes | box-shadow color 160ms ease. **No shake** (a shake on a daily action reads as scolding) |

All transitions are CSS transitions or `@starting-style`, so they are interruptible. The only `@keyframes` is `ab-swap`, which is a self-contained 160ms flourish.

### 10.3 New-row landing (applies to `.item[data-fresh]`; the list facet owns `.item`)
```css
.item[data-fresh] { animation: ab-fresh var(--ab-dur-fresh) var(--ab-ease-out) both; }
@keyframes ab-fresh {
  0%   { background-color: var(--ab-accent-tint); }
  35%  { background-color: var(--ab-accent-tint); }
  100% { background-color: transparent; }
}
.item[data-fresh="mine"] .name { animation: ab-fresh-in 260ms var(--ab-ease-out) both; }
@keyframes ab-fresh-in { from { opacity: 0; transform: translateY(-4px); } to { opacity: 1; transform: none; } }
```
- If the row is **off-screen** when it is created, don't start the animation yet. Keep `data-fresh-pending`, observe the row with an `IntersectionObserver` (threshold 0.6, `rootMargin: '0px 0px -' + (addbarH + kbdOffset) + 'px 0px'`, so a row hidden under the bar or the keyboard doesn't count as visible; recreate the observer when those values change by more than 40px), and swap `data-fresh-pending` to `data-fresh` when it becomes visible. The user then *sees* the highlight after closing the keyboard and scrolling. Drop pending flags after 60s.
- Remove `data-fresh` on `animationend`. Re-renders (`render()` rebuilds `#list`) must re-apply `data-fresh` from a `Map<itemId, {kind, until}>` so an incoming `state` mid-animation doesn't cut it. Restart with a negative `animation-delay` equal to the elapsed time so the fade continues instead of restarting.
- "Show me" flash (tapping an `onlist` suggestion, or a duplicate in §8.2): the same `ab-fresh` animation on the existing row, after `scrollIntoView` when the keyboard is closed. With the keyboard open, scroll only if the row is partly visible above the bar; otherwise just flash.

### 10.4 Haptics
`navigator.vibrate?.(8)` fires on a successful add and on a qty step (Android only; iOS Safari has no Vibration API, and nothing is faked). Nothing fires on errors. It goes off on the same frame as the receipt.

### 10.5 Reduced motion
```css
@media (prefers-reduced-motion: reduce) {
  .ab, .ab-panel, .ab-receipt, .ab-add, .ab-qtybtn, .ab-chip { transition-property: opacity !important; transition-duration: 120ms !important; }
  @starting-style { .ab-panel:not([hidden]), .ab-receipt:not([hidden]), .ab-add:not([hidden]), .ab-qtybtn:not([hidden]), .ab-chip:not([hidden]) { transform: none; } }
  .ab-panel[data-leaving], .ab-receipt[data-leaving] { transform: none; }
  .ab-chip:active, .ab-add:active, .ab-qtybtn:active, .ab-aisle:active, .ab-step:active { transform: none; }  /* keep the bg/opacity press */
  .ab-chip-label.swap { animation: none; }
  .item[data-fresh="mine"] .name { animation: none; }
  /* the background tint fade on .item[data-fresh] STAYS (a color change, not motion) */
}
```
The JS also sets the keyboard-follow transition to `none` and uses `scrollIntoView({behavior:'auto'})`.

---

## 11. Existing features: where each one lives now

| Before | After |
|---|---|
| `#smartAdd` (edit mode only, top of page) | removed → `#addBar` (always, bottom) |
| `#smartQty` `type=number` | inline qty parsing + qty pill (§7) |
| `#smartHint` "מזוהה: …" | the aisle chip (§6) |
| Per-category `.add-row` in edit mode (input + qty + "הוסף" in every card) | Replaced by **one compact row** at the bottom of each card in edit mode: **"＋ הוספה ל{שם המחלקה}"** (44px, accent-ink text, no input). Tapping it focuses `#abInput` with the chip preset to that category as a manual choice (`data-manual`), and detection is skipped for that add. One input on screen instead of N, and it is still one tap to add straight into a category. |
| `#pasteBtn` in the toolbar (edit mode only) | removed → paste icon in the empty bar, the staples panel row, and auto-detect on paste (§9) |
| `#pasteModal` | kept by id, restyled as a sheet with a live preview (§9.3) |
| `toast()` at `bottom:20px` | same function, positioned above the bar (§4.1). Add receipts use `#abReceipt`, not `toast()` |
| `detectCategory()` / `CATEGORY_RULES` | replaced by `Aisles.classify` (other agent). Nothing in this facet calls `detectCategory` |
| `parseQuantity()` | replaced by the §7.1 parser (same name is fine) |
| `addCatBtn` "➕ קטגוריה" | unchanged here (toolbar facet). Also reachable as "מחלקה חדשה" in the aisle picker |
| `addItem` / `addPasted` messages | unchanged shape; additive `catKey`, `code` and `cat` (compatibility) fields |

### 11.1 Staples panel (`data-mode="staples"`: focused with an empty field)
```
┌──────────────────────────────────────────────┐
│ נפוצים אצלכם                                  │
│ (חלב) (לחם) (ביצים) (עגבניות) (קוטג׳) (בננות)  │  ← wrap of chips, 44px tall
│ (מלפפונים) (אורז)                              │
│ ──────────────────────────────────────────── │
│ 📋  הדבקת רשימה שלמה                           │  ← 52px row
└──────────────────────────────────────────────┘
```
- Chips: the top 8 from `shop_hist` by `n × 0.5^(days/30)`. Skip names already unchecked on the list. A name that is in the cart *is* shown: tapping it means "need more", §8.3.
- With no history, the header reads **"נפוצים"** and the defaults are חלב, לחם, ביצים, עגבניות, מלפפונים, בננות, קוטג׳, גבינה צהובה.
- A chip tap adds immediately through the commit pipeline, so the chip's own aisle comes from classify or the override. The tapped chip then fades out (opacity 140ms) and the rest reflow instantly.
- After the first add of a focus session, the staples panel stops showing, as in §3.3.
- Chip CSS: `min-height: 44px; padding-inline: 14px; border-radius: 22px; background: var(--ab-fill); font: 500 15px/1 inherit; color: var(--ab-ink);` with the active state `--ab-fill-press` plus `scale(.96)`. Container: `display:flex; flex-wrap:wrap; gap:8px; padding: 4px 12px 12px;`.

`shop_hist` shape: `{ [norm]: { name, key, n, t } }`, capped at 200. Every `store.get/set` already goes through the try/catch wrapper. When storage is unavailable, the app runs with defaults and without learning.

---

## 12. Error, offline and edge cases

| Case | Behaviour |
|---|---|
| `send()` fails (WS not open) | `data-state="error"`, red ring, text **kept**, `#abMsg` "אין חיבור כרגע. המוצר לא נוסף." The add button stays enabled (it doubles as retry). The message clears on the next successful add or after 4s. The global "אין חיבור — השינוי לא נשמר" toast is **suppressed** for bar adds to avoid a double message. |
| Offline for >2s (live dot "מתחבר מחדש…") | The add button is `disabled` (`aria-disabled` reason: "אין חיבור"). `#abMsg` is persistent: "אין חיבור כרגע. אפשר להוסיף כשהחיבור יחזור." On reconnect (`init`) it clears automatically. **No offline queue**: v2 offline is read-only (SPEC §8 #11), and a queue would need conflict rules that belong to the server/sync facet. |
| A name of only digits or symbols | Blocked, `#abMsg` "צריך גם שם מוצר" (2.5s, neutral color, not danger). |
| Over 80 chars | The input `maxlength=80` stops typing at the limit, so there is no error. |
| The list switches (`switchList`) while typing | Keep the text. The resolution in §6.4 runs against the new `state` at send time. Close the panel. |
| Another member deletes the category we're targeting | `targetFor` runs at send time against the current `state`. Because `catName` is always sent next to `catId`, even a stale `catId` lands in a category with the right name (the server re-creates it), never in "נלווים". |
| Very long Hebrew name or emoji in a suggestion | Single-line ellipsis in rows; 2-line clamp in aisle tiles. |
| RTL + LTR mix ("Coca Cola 1.5") | `dir="auto"` on the input and `unicode-bidi: plaintext` on `.ab-row-name` and the receipt text, so the brand order doesn't scramble. |
| Desktop (fine pointer, no virtual keyboard) | The same bar, centered at max 640px. Hover states apply. `--kbd-offset` stays 0. |
| Landscape phone with the keyboard open | `--ab-panel-max` falls to its 160px minimum (about 3 rows). The panel scrolls. |

---

## 13. Microcopy (Hebrew)

This facet uses gender-neutral forms only: infinitives, nouns and plural impersonal. No string here needs `user.gender`. If the copy is ever reworded to address the user directly, use the existing `gender==='f'` pattern (for example "הוספת" is the same in writing for both genders, but "תבחר/תבחרי" is not).

| Key | Text |
|---|---|
| placeholder | מה צריך לקנות? |
| input aria-label | הוספת מוצר לרשימה |
| add button aria | הוספה |
| paste button aria | הוספת כמה מוצרים |
| qty aria / stepper | כמות · פחות · יותר |
| units | יח׳ · ק״ג · גרם · ליטר · אריזות |
| chip aria | מחלקה: {שם}. הקשה לשינוי |
| picker title / sub | באיזו מחלקה? · נזכור את הבחירה בפעם הבאה |
| picker new | מחלקה חדשה |
| picker remove (past item) | להסיר מהרשימה |
| new category modal | מחלקה חדשה · (ok) הוספה |
| group: products | מוצרים מהסופר |
| loading products | מחפשים בסופר… |
| badges | כבר ברשימה · בעגלה |
| row buttons | ‎+1‎ · להחזיר |
| staples header | נפוצים אצלכם / נפוצים |
| staples paste row | הדבקת רשימה שלמה |
| receipt (single) | ✓ {שם} · {אימוג׳י} {מחלקה} — action: שינוי |
| receipt (multi) | ✓ נוספו {N} מוצרים — action: הצגה |
| receipt (dup, qty bumped) | {שם} כבר ברשימה · עכשיו ×{N} — action: ביטול |
| receipt (dup, unit qty) | {שם} כבר ברשימה — action: להוסיף בכל זאת |
| receipt (from cart) | חזרה מהעגלה לרשימה: {שם} — action: ביטול |
| receipt (moved) | ✓ {שם} ← {אימוג׳י} {מחלקה} |
| live region (SR) | הוספה למחלקת {מחלקה}: {שם} / נוספו {N} מוצרים |

Item names can be grammatically feminine (עגבנייה) or plural (ביצים), so no verb may agree with `{שם}`. Use noun forms or put the name after a colon, as above. "{שם} כבר ברשימה" has no verb and is safe.
| empty name | צריך גם שם מוצר |
| send failed | אין חיבור כרגע. המוצר לא נוסף. |
| offline | אין חיבור כרגע. אפשר להוסיף כשהחיבור יחזור. |
| edit-mode card row | ＋ הוספה ל{שם המחלקה} |
| paste title | הוספת כמה מוצרים |
| paste hint | מדביקים רשימה מוואטסאפ או מהפתקים — מוצר בכל שורה או מופרדים בפסיק. כמות: ״3 חלב״. |
| paste placeholder | 3 חלב⏎קוטג׳⏎חלב קוקוס, טונה, אורז |
| paste preview summary | יתווספו {N} מוצרים ב-{M} מחלקות (N=1: יתווסף מוצר אחד; M=1: במחלקה אחת) |
| paste empty preview | הרשימה תופיע כאן, מחולקת למחלקות |
| paste cap | אפשר להוסיף עד 300 מוצרים בבת אחת |
| paste CTA | הוספת {N} מוצרים (N=1: הוספת מוצר אחד) · disabled: אין מה להוסיף |
| paste cancel | ביטול |

Number agreement: the noun "מוצר" for 1 ("מוצר אחד") and "מוצרים" for 2+. Use the masculine numeral word only for 1; show digits for 2+.

---

## 14. Implementation notes for the dev agent

1. **Remove** from `render()`: `smartAdd.style.display=…` and `pasteBtn.style.display=…`. Remove the per-category `.add-row` builder and replace it with the "＋ הוספה ל…" row (§11). Remove `#smartAdd` from the HTML.
2. The add bar's JS is self-contained and reads `state`, `send`, `store`, `askText`, `toast` and `currentListId`. It must not call `render()`. It subscribes to state changes through a small hook called at the end of `render()`: `afterRender?.()`. That hook applies `data-fresh` and refreshes the `onlist`/`oncart` rows if the panel is open.
3. Wrap `send` for bar adds so the global offline toast is suppressed: `sendQuiet(obj)` returns a boolean without toasting.
4. `pendingFresh` matching (§8.5) needs the previous item-id set: keep `prevIds` (a Set) updated at the end of each `state` handling.
5. **Server changes requested** (not my file; for the server agent):
   - accept and store `catKey` on `addItem`/`addPasted` as `cat.key`, used for aisle sorting;
   - add `moveItem {itemId, catId? | catKey+catName}`;
   - optionally store `code` on an item;
   - `GET /api/catalog/search` per §5.4.

   Everything in this spec degrades without them: no products group, and the move uses the delete+add fallback.
6. **No new files** and no fonts. Icons are inline SVG. Nothing needs adding to the SW cache.
7. **Test on a real phone:**
   - iOS keyboard follow (§4.3),
   - the focus kept across button taps (`pointerdown` `preventDefault`),
   - no zoom on focus,
   - the safe-area bottom with the keyboard closed,
   - paste interception from WhatsApp and Notes.

   Chromium emulation can't verify these.

### 14.1 Test checklist (for the testing team)
- Type "חלב קוקוס": the chip shows 🥫 שימורים. Enter: the item lands in שימורים, the keyboard stays up, the receipt shows.
- On a list that still has the legacy "מוצרי חלב" card, add "קוטג׳": it goes into the **existing** card, with no second dairy card.
- "חלב 3%" adds a name of "חלב 3%" with no qty. "3 חלב" adds חלב ×3. "2 ק"ג עגבניות" adds עגבניות / 2 ק״ג.
- "חלב, לחם, ביצים" + Enter: one `addPasted`, 3 items, receipt "נוספו 3 מוצרים".
- Add "חלב" while חלב is unchecked: qty becomes ×2, and "ביטול" restores it. Add while חלב is checked: it leaves the cart.
- Paste "- חלב\n- לחם\n• ביצים": 3 rows in the preview (the regression from the bullet bug).
- Catalog endpoint missing (404): no products group, no error, and generic suggestions still work.
- Kill the WS and press Enter: the text is kept, the red ring shows, the inline message shows, and only one message appears.
- `prefers-reduced-motion`: no transforms anywhere in the bar, and the fresh tint still fades.
- `prefers-reduced-transparency`: the bar and panel are solid.
- A 390×844 viewport with 40 items: the last item and the cart section are fully visible above the bar, and toasts sit above the bar.
- Screen reader: the combobox announces the suggestion count, arrows move the active descendant, and the add is announced through `#abLive`.
