# 02 · Item row and the check interaction

Designer 02. Scope: the item row (anatomy, hit targets, states), the check/uncheck micro-interaction, the hand-off of a checked row to the "בעגלה" section, haptics, quantity display and stepper, long names, and the swipe decision.

**Not in scope:** the cart section's header and collapse, category headers and their collapse, tokens shared across the whole app, modals and the toast. Those belong to other facets. This spec defines only what a row exposes to them: `data-id`, the `.is-done` styling, the leave and enter hooks, and the `doneAt` ordering. If a global token file (for example `01-*.md`) defines an equivalent token, use the global name and keep these values.

This spec follows the apple-design, emil-design-eng and mobile-native skills, which the brief required. Primary context: one thumb, a phone, a supermarket aisle, bad light, hurry.

---

## 0. What is broken today (functional bugs this spec fixes)

| # | Today (web/index.html) | Effect | Fix in this spec |
|---|---|---|---|
| B1 | Only the 24px `.check` has a click handler, but the whole `.item` has `cursor:pointer` | Tapping the product name does nothing. That is the most common tap in a store | §2: the whole row is the toggle target, at least 56px tall |
| B2 | `render()` does `listEl.innerHTML=''` and rebuilds everything on every `state` message, including the echo of your own toggle | Any animation is killed mid-flight. A row being pressed loses its `:active`. Focus in a qty input is lost when someone else edits | §6: keyed reconcile by `item.id`, plus FLIP |
| B3 | The toggle sends `done: !item.done` from the last server state | Two fast taps before the echo send `true` twice, so the second tap is lost | §6.2: optimistic state. The next tap reads the optimistic value |
| B4 | `.item-qty` is `font-size:14px` | iOS zooms the whole page on focus and doesn't zoom back | §5: every input in a row is 16px |
| B5 | `×6` without bidi isolation renders as `6×` in RTL (visible in the screenshot) | Reads oddly | §5: `<bdi dir="ltr">` |
| B6 | The 🖼️ badge sits inside the row with no `stopPropagation` and a 15px target | Mis-taps, and the target is too small | §2: a separate 44×44 button |
| B7 | No `role`, no `aria-checked`, no keyboard focus. The `✕` has no label | Screen readers see plain text | §8 |
| B8 | Edit mode packs name, 📷, qty and ✕ into one line | Long names get about 100px at 390px width | §4: edit mode uses a two-line row |

---

## 1. Tokens (row facet)

Define these on `:root` and again under `html[data-theme="dark"]`. The app always sets `data-theme` from JS (see `applyTheme`), so no media-query duplicate is needed.

```css
:root {
  /* geometry */
  --row-min-h: 56px;            /* one-thumb target; Apple's 44pt min + margin for gloves/hurry */
  --row-pad-inline: 16px;
  --row-pad-block: 16px;        /* 16 + 24 line + 16 = 56 */
  --check-col: 44px;            /* column the check sits in (visual 26, hit = the whole row anyway) */
  --check-size: 26px;
  --check-stroke: 2px;
  --thumb-size: 36px;
  --hit-min: 44px;

  /* type */
  --item-font: 17px;            /* iOS body size; readable at arm's length */
  --item-line: 24px;
  --item-font-cart: 15px;
  --item-line-cart: 20px;

  /* color, light */
  --item-ink: #111412;
  --item-ink-done: #848a86;     /* 3.6:1 on #fff, still readable but clearly "taken" */
  --item-hairline: #e4e6e2;
  --check-border: #8e948f;      /* 3.2:1 on #fff, meets the 3:1 non-text UI contrast rule */
  --check-fill: #1baf7a;        /* brand */
  --check-tick: #ffffff;
  --row-press: rgba(17, 20, 18, 0.06);
  --row-hover: rgba(17, 20, 18, 0.035);
  --row-land: rgba(27, 175, 122, 0.16);  /* "it came back here" highlight */
  --qty-bg: #eef3ef;
  --qty-ink: #2f3632;
  --tool-bg: #f1f3f0;
  --tool-ink: #2f3632;
  --danger: #d0342c;

  /* motion */
  --ease-out: cubic-bezier(0.23, 1, 0.32, 1);       /* enters, presses, fills */
  --ease-ios: cubic-bezier(0.32, 0.72, 0, 1);       /* on-screen moves (FLIP), iOS sheet curve */
  --ease-std: ease;                                  /* pure color changes */
  --dur-press: 100ms;
  --dur-fill: 180ms;
  --dur-tick: 200ms;
  --dur-strike: 220ms;
  --dur-exit: 180ms;
  --dur-move: 320ms;
  --dur-enter: 240ms;
  --dur-land: 1200ms;
  --hold-check: 900ms;          /* dwell before a checked row leaves its category */
  --hold-uncheck: 350ms;        /* dwell before an unchecked cart row leaves the cart */
  --hold-remote: 1400ms;        /* someone else's toggle: longer, so you notice it */
}

html[data-theme="dark"] {
  --item-ink: #f2f3f1;
  --item-ink-done: #8b908c;
  --item-hairline: #2c2e2c;
  --check-border: #7c817d;
  --check-fill: #2ec98f;        /* existing dark accent */
  --check-tick: #06231a;        /* dark tick on the light-green fill: 8:1 (white would be about 2:1) */
  --row-press: rgba(255, 255, 255, 0.08);
  --row-hover: rgba(255, 255, 255, 0.045);
  --row-land: rgba(46, 201, 143, 0.20);
  --qty-bg: #263029;
  --qty-ink: #d9e2dc;
  --tool-bg: #2a2c2a;
  --tool-ink: #e6e8e5;
  --danger: #ff6b61;
}

@media (prefers-contrast: more) {
  :root { --check-border: #4d524e; --item-ink-done: #5c625e; --item-hairline: #b9bdb7; }
  html[data-theme="dark"] { --check-border: #b4b9b5; --item-ink-done: #b0b5b1; --item-hairline: #5a5d5a; }
}
```

The JS reads the hold values from constants, not from CSS. They appear here only so one table holds them all: `HOLD_CHECK=900`, `HOLD_UNCHECK=350`, `HOLD_REMOTE=1400`.

---

## 2. Anatomy and DOM

### 2.1 Shopping mode (default)

```
RTL, right → left
┌───────────────────────────────────────────────────────────────┐
│  (○)   קוטג׳ 5% תנובה גביע גדול 500 גרם —          [×3]  [▣] │
│        לא של טרה בבקשה                                         │
└───────────────────────────────────────────────────────────────┘
 check   name (wraps, never truncated)                 qty  thumb (only if img)
```

```html
<li class="item" data-id="{item.id}" data-cat="{cat.id}">
  <button type="button" class="item-main" role="checkbox" aria-checked="false">
    <span class="check" aria-hidden="true">
      <svg viewBox="0 0 24 24" class="tick"><path pathLength="1" d="M6.5 12.5l3.6 3.6 7.4-8.2"/></svg>
    </span>
    <span class="name">{name}</span>
    <!-- only when qty is non-empty -->
    <span class="qty"><bdi dir="ltr"><span class="qty-x" aria-hidden="true">×</span>{qty}</bdi><span class="sr">, כמות {qty}</span></span>
    <!-- only during a remote dwell, see §3.5 -->
    <span class="by" aria-hidden="true">{first name} לקחה</span>
  </button>
  <!-- only when item.img -->
  <button type="button" class="thumb" aria-label="צפייה בתמונה של {name}">
    <img src="{item.img}" alt="" width="36" height="36" loading="lazy" decoding="async">
  </button>
</li>
```

- The `<li>` lives in a `<ul class="items" role="list">` (replacing today's `<div class="items">`).
- **The whole `.item-main` button is the toggle target.** It covers the full row width minus the thumb, and is at least 56px tall. This fixes B1.
- The thumb is a **sibling** button, never nested inside the checkbox button (interactive content can't nest). It has its own 44×44 target.
- `.sr` is the standard visually-hidden class:
  ```css
  .sr { position:absolute; width:1px; height:1px; overflow:hidden; clip-path:inset(50%); white-space:nowrap; }
  ```
- The checkmark SVG is **not mirrored in RTL**. A tick is not directional (Apple HIG).

### 2.2 CSS (shopping mode)

```css
.items { list-style:none; margin:0; padding:0; }

.item {
  position: relative;
  display: flex;
  align-items: stretch;
  background: var(--surface);
  transition: background-color 1200ms var(--ease-out);   /* used only by the landing highlight */
}
/* inset hairline, iOS style: starts at the name, not under the check */
.item + .item::before {
  content: "";
  position: absolute; top: 0;
  inset-inline-start: calc(var(--row-pad-inline) + var(--check-col));
  inset-inline-end: 0;
  height: 1px; background: var(--item-hairline);
  transform: scaleY(0.5); transform-origin: top;      /* 0.5px on retina */
}
@media (max-resolution: 1dppx) { .item + .item::before { transform: none; } }

.item-main {
  flex: 1 1 auto; min-width: 0;
  display: grid;
  grid-template-columns: var(--check-col) minmax(0, 1fr) auto;   /* RTL: col 1 is on the right */
  align-items: start;
  column-gap: 4px;
  min-height: var(--row-min-h);
  padding: var(--row-pad-block) var(--row-pad-inline);
  padding-inline-end: 12px;
  margin: 0; border: 0; border-radius: 0;
  background: transparent;
  color: var(--item-ink);
  font: inherit; text-align: start;
  cursor: pointer;
  touch-action: manipulation;          /* no 300ms delay, no double-tap zoom */
  user-select: none; -webkit-user-select: none;
  -webkit-touch-callout: none;
  transition: background-color var(--dur-press) var(--ease-out);
}
.item.has-thumb .item-main { padding-inline-end: 4px; }

.item-main.is-pressed { background: var(--row-press); }
@media (hover: hover) and (pointer: fine) {
  .item-main:hover { background: var(--row-hover); }
  .item-main.is-pressed { background: var(--row-press); }
}
.item-main:focus-visible {
  outline: 2px solid var(--check-fill);
  outline-offset: -3px;
  border-radius: 12px;
}

/* check */
.check {
  grid-column: 1;
  width: var(--check-size); height: var(--check-size);
  margin-top: -1px;                     /* centre on the first 24px line */
  border-radius: 50%;
  border: var(--check-stroke) solid var(--check-border);
  display: grid; place-items: center;
  transform: scale(1);
  transition:
    transform var(--dur-press) var(--ease-out),
    background-color var(--dur-fill) var(--ease-out),
    border-color var(--dur-fill) var(--ease-out),
    opacity 200ms ease;                 /* for .is-pending; keep it in THIS list, never override the list elsewhere */
}
.item-main.is-pressed .check { transform: scale(0.9); }
.tick { width: 18px; height: 18px; overflow: visible; }
.tick path {
  fill: none; stroke: var(--check-tick); stroke-width: 2.8;
  stroke-linecap: round; stroke-linejoin: round;
  stroke-dasharray: 1; stroke-dashoffset: 1;            /* hidden */
  transition: stroke-dashoffset var(--dur-tick) var(--ease-out);
}

/* name */
.name {
  grid-column: 2;
  font-size: var(--item-font);
  line-height: var(--item-line);
  font-weight: 400;
  overflow-wrap: anywhere;              /* unbroken strings (URLs, "ללללל") never overflow */
  word-break: normal;
  hyphens: none;
  text-decoration-line: line-through;
  text-decoration-thickness: 1.5px;
  text-decoration-color: transparent;   /* strike is always "there", only its colour animates */
  transition: color 200ms var(--ease-std), text-decoration-color var(--dur-strike) var(--ease-out);
}

/* qty pill */
.qty {
  grid-column: 3;
  align-self: start;
  margin-inline-start: 8px;
  min-width: 32px; height: 24px; padding: 0 9px;
  border-radius: 12px;
  background: var(--qty-bg); color: var(--qty-ink);
  font-size: 15px; line-height: 24px; font-weight: 600;
  font-variant-numeric: tabular-nums;
  text-align: center; white-space: nowrap;
  transition: opacity 200ms var(--ease-std);
}
.qty-x { opacity: 0.55; font-weight: 500; margin-inline-end: 1px; }

/* remote attribution caption, see §3.5 */
.by {
  grid-column: 2; grid-row: 2;
  font-size: 13px; line-height: 18px; color: var(--check-fill);
  font-weight: 600;
}

/* thumbnail button */
.thumb {
  flex: 0 0 auto;
  width: 52px;                          /* 36 visual + padding → at least a 44 target */
  min-height: var(--row-min-h);
  display: grid; place-items: center;
  padding: 0; margin: 0; border: 0; background: transparent;
  padding-inline-end: 8px;
  cursor: zoom-in;
  touch-action: manipulation;
  -webkit-touch-callout: none;
}
.thumb img {
  width: var(--thumb-size); height: var(--thumb-size);
  border-radius: 8px; object-fit: cover; display: block;
  background: var(--qty-bg);            /* skeleton colour while loading */
  box-shadow: 0 0 0 0.5px var(--item-hairline);
  transition: transform var(--dur-press) var(--ease-out), opacity 200ms var(--ease-std);
}
.thumb:active img { transform: scale(0.94); }
.thumb.is-broken img { display: none; }
.thumb.is-broken::after {               /* offline: /img isn't SW-cached → show an icon, not a broken image */
  content: ""; width: 36px; height: 36px; border-radius: 8px; background: var(--qty-bg)
    url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23848a86' stroke-width='1.75' stroke-linecap='round' stroke-linejoin='round'%3E%3Crect x='3' y='5' width='18' height='14' rx='2'/%3E%3Ccircle cx='9' cy='10' r='1.6'/%3E%3Cpath d='M21 16l-5-5-8 8'/%3E%3C/svg%3E") center / 20px no-repeat;
}
```

`img.onerror = () => thumbBtn.classList.add('is-broken')`. A broken thumb still opens the viewer; the viewer shows its own error state.

### 2.3 The "done" look

```css
.item.is-done .check { background: var(--check-fill); border-color: var(--check-fill); }
.item.is-done .tick path { stroke-dashoffset: 0; transition-delay: 40ms; }
.item.is-done .name { color: var(--item-ink-done); text-decoration-color: currentColor; }
.item.is-done .qty { opacity: 0.5; }
```

`text-decoration` (not a pseudo-element line) is deliberate: it strikes every line of a wrapped name.

### 2.4 Cart variant (rows inside "בעגלה")

The section itself belongs to another facet. The row inside it is this one plus `.item.in-cart`:

```css
.item.in-cart .item-main { --row-min-h: 48px; padding-block: 13px; }
.item.in-cart .name {
  font-size: var(--item-font-cart); line-height: var(--item-line-cart);
  text-decoration-color: transparent;   /* no strike in the cart: muted colour is enough, and it reads better in bad light */
  display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; overflow: hidden;
}
.item.in-cart .check { --check-size: 22px; margin-top: -1px; }
.item.in-cart .tick { width: 15px; height: 15px; }
.item.in-cart + .item.in-cart::before { inset-inline-start: calc(var(--row-pad-inline) + var(--check-col)); }
```

- A cart row is `is-done in-cart`: filled check, muted ink, no strike, and a 2-line clamp, because it is already taken and the full note no longer matters.
- Order: `doneAt` descending. A missing `doneAt` (legacy items, v1 data) counts as `0`, so those rows sort last, by their original order.
- Tapping a cart row unchecks it (§3.4).

---

## 3. The check interaction

### 3.1 Timeline: my own tap on an unchecked row

| t (ms) | What | Property | Easing | Duration |
|---|---|---|---|---|
| pointerdown + 70 (if no move > 8px) | Row tint, check shrinks | `background-color` → `--row-press`, `.check` `scale(.9)` | `--ease-out` | 100 |
| click (pointerup) = 0 | **Haptic** (§3.6), optimistic state, `aria-checked="true"` | none | none | none |
| 0 | Check fills | `background-color`, `border-color` | `--ease-out` | 180 |
| 0 | Check releases the press | `scale(.9)` → `1` | `--ease-out` | 100 |
| 40 | Tick draws | `stroke-dashoffset` 1 → 0 | `--ease-out` | 200 |
| 0 | Name greys and strikes through | `color`, `text-decoration-color` | `ease` / `--ease-out` | 200 / 220 |
| 0 | Qty fades | `opacity` 1 → .5 | `ease` | 200 |
| 0 → 900 | **Dwell**: the row stays where it is, checked | none | none | 900 after the *last* check (see §3.3) |
| 900 | **Leave**: a ghost of the row fades in place | ghost `opacity` 1 → 0, `scale(1)` → `scale(.98)` | `--ease-out` | 180 |
| 900 | Siblings close the gap | FLIP `translateY(Δ)` → `none` | `--ease-ios` | 320 |
| 900 | The category count drops (category facet). If the category is now empty, the category collapses with the same FLIP (category facet) | none | none | none |
| 980 | If the cart top is in the viewport, the new row enters at the top of the cart | `opacity` 0 → 1, `translateY(-8px)` → `0` (it comes *from above*) | `--ease-out` | 240 |
| 900 | Cart header count bump (cart facet hook `onCartAdd()`) | `scale` 1 → 1.12 → 1 | `--ease-out` | 220 |

**No cross-screen flight.** The cart is usually far below the fold. A row flying 1,500px down is slow, disorienting, and fights the user's scroll. "Fade in place, appear at the top of the cart" plus the count bump keeps the spatial story (it went *down*, into the cart) without the travel. The enter offset is `-8px` (from above) for checks and `+8px` (from below) for returns. That is the apple-design rule of entering from where the item came from, at small scale.

Per Emil: everything is under 300ms except the gap-closing move (320ms, an on-screen move of several rows), and nothing uses `ease-in`.

### 3.2 Why the dwell exists

1. **Confirmation.** The user has to *see* the tick land on the row they meant. If the row vanished instantly, they'd have to hunt to confirm.
2. **Forgiveness.** A wrong tap is fixed by tapping the same place again, with no hunting in the cart.
3. **No layout shift under the thumb** (see §3.3). This is the main reason.

### 3.3 Batching: the anti-mis-tap rule

In an aisle, people check 3–4 items in a row. If each row left 900ms after its own tap, the list would shift *between* taps and the next tap would land on the wrong product.

**Rule:** there is one shared departure timer for the whole list.

- Every check or uncheck commit **restarts** the timer: `deadline = now + HOLD`, where HOLD is the larger of the remaining time and the new item's hold.
- When the timer fires, departure is **postponed** if either of these holds:
  - a pointer is currently down anywhere in the list, or
  - the list scrolled in the last 250ms.

  In that case, re-arm the timer for 250ms.
- When it finally fires, **every** row in the hold set leaves in **one** FLIP pass.

So rapid sequential checks all stay put, checked, until the thumb rests. Then they all glide out together.

```js
const HOLD_CHECK = 900, HOLD_UNCHECK = 350, HOLD_REMOTE = 1400;
const holdIds = new Set();          // ids rendered in their OLD place despite their done state
let departAt = 0, departTimer = 0, pointerDown = false, lastScrollAt = 0;

function hold(id, ms) {
  holdIds.add(id);
  departAt = Math.max(departAt, performance.now() + ms);
  clearTimeout(departTimer);
  departTimer = setTimeout(tryDepart, departAt - performance.now());
}
function tryDepart() {
  if (pointerDown || performance.now() - lastScrollAt < 250) {
    departTimer = setTimeout(tryDepart, 250); return;
  }
  departAt = 0;
  flip(() => { holdIds.clear(); reconcile(); });   // §6
}
listEl.addEventListener('pointerdown', () => { pointerDown = true; }, { passive: true });
addEventListener('pointerup', () => { pointerDown = false; }, { passive: true });
addEventListener('pointercancel', () => { pointerDown = false; }, { passive: true });
addEventListener('scroll', () => { lastScrollAt = performance.now(); }, { passive: true });
```

`reconcile()` places an item by its *effective* done state (§6.2), **except** that ids in `holdIds` stay in their current container, showing their current done styling.

### 3.4 Interruptions and reversal

| Situation | Behavior |
|---|---|
| Tap a checked row **during its dwell** | Uncheck immediately. The fill fades (180ms), the tick un-draws (`dashoffset` 0 → 1, 120ms, no delay), the strike colour goes back to transparent, and the qty returns to opacity 1. Because the item's effective state now matches its container, the id is simply removed from `holdIds` and nothing moves. Light haptic (§3.6). |
| Tap the same row twice fast (before the server echo) | The second tap reads the **optimistic** value (§6.2), so it sends `done:false`. That fixes B3. Every visual is a CSS **transition**, so each property retargets from its current value with no jump. Never `@keyframes` for the check. |
| A new state arrives while a FLIP is in flight | `flip()` measures "First" with `getBoundingClientRect()`, which includes the in-flight transform (the presentation value). It then cancels the running animations, measures "Last", and starts the new animation from where the row actually is (§6.3). No jump. |
| Tap a row in the cart | Uncheck. The check empties (180ms), then `hold(id, HOLD_UNCHECK)`. After about 350ms (or later, if the batching rule postpones it), a ghost fades out of the cart (180ms) and the row enters its category: `opacity` 0 → 1, `translateY(8px)` → `0` (it comes *from below*), 240ms `--ease-out`. It then gets the **landing highlight**: the `.item` background is set to `--row-land` instantly, then on the next frame back to `--surface`, using the 1200ms `--ease-out` transition on `.item`. |
| The returned row lands off-screen | Don't scroll. The user is at the cart, and yanking them away is worse. Show a toast instead: `"{name}" חזר ל{category name}` (2s). Example: `"עגבניות שרי" חזר לירקות`. |
| The row was deleted by someone else during its dwell | Its ghost fades (180ms) and siblings FLIP. No toast; the list-level "deleted" toast is someone else's. |

### 3.5 Remote toggles (someone else checked it)

The `state` message carries `toggler`, `togglerName` and `togglerGender`. When an item's done state flips and `toggler !== me`:

- Same fill, tick and strike transitions, but **no press and no haptic**. Haptics only follow the user's own action (causality).
- `hold(id, HOLD_REMOTE)`. The 1400ms dwell is longer so the change is noticed.
- During the dwell, show the caption `.by` under the name: `{first name} לקחה` when `togglerGender==='f'`, `{first name} לקח` otherwise. For an uncheck: `{first name} החזירה` or `{first name} החזיר`. Fade it in with `opacity` 0 → 1 over 160ms. It leaves with the row.
- Remote departures obey the same batching rule as local ones. That matters most here: if I'm tapping, someone else's check must not shift my list. Because the timer is postponed while `pointerDown` is true or the list has just scrolled, that is already covered.
- Rows that leave from **above the viewport** would shift content up. iOS Safari has no CSS scroll anchoring, so `flip()` compensates manually (§6.3).

### 3.6 Haptics

`navigator.vibrate` exists on Android Chrome and Firefox only. **iOS Safari has no Vibration API.** Treat it as progressive enhancement, feature-detected, and never as a substitute for the visual.

```js
const canVibrate = typeof navigator.vibrate === 'function';
function haptic(kind) {
  if (!canVibrate) return;
  const p = { check: 12, uncheck: 6, error: [30, 40, 30], allDone: [12, 80, 18] }[kind];
  try { navigator.vibrate(p); } catch (e) {}
}
```

- Fire it **in the click handler, before** setting the classes, so the buzz and the fill land on the same frame (harmony).
- **check** 12ms: a crisp tick. **uncheck** 6ms: lighter, because reversing is a smaller event.
- **error** `[30,40,30]`: used when a tap can't be saved (§7).
- **allDone** `[12,80,18]`: fired by the "everything is checked" flow, owned by another facet.
- Never for remote changes, list loads, or edit-mode controls. Overused feedback trains people to ignore it.
- `vibrate` needs a user activation. The click provides it.

**Optional, verify on a real iPhone before shipping:** Safari 18+ is reported to give a system haptic when the user's tap toggles an `<input type="checkbox" switch>` through its `<label>`. If someone wants to try it: put a visually hidden `<label><input type="checkbox" switch></label>` in the page and call `label.click()` inside the row's click handler. Ship it only if a device test confirms (a) the tick is felt and (b) it causes no focus or scroll side effects. Otherwise leave iOS without haptics. Do not present this as working until it is tested.

### 3.7 Press handling (tap vs. scroll)

- **The press highlight is delayed 70ms** and cancelled if the pointer moves more than 8px or a `pointercancel` arrives (the browser started a pan). This works like `UITableView`'s touch delay: without it, every scroll that starts on a row flashes the row grey, which is a "website" tell. 70ms is under the perception threshold for a real tap.
- **Commit on `click`**, not `pointerdown`. A scroll then never toggles anything, and the browser already cancels `click` when the finger moved.

```js
listEl.addEventListener('pointerdown', e => {
  const main = e.target.closest('.item-main'); if (!main) return;
  const x0 = e.clientX, y0 = e.clientY;
  const t = setTimeout(() => main.classList.add('is-pressed'), 70);
  const end = () => { clearTimeout(t); main.classList.remove('is-pressed'); off(); };
  const move = ev => { if (Math.hypot(ev.clientX - x0, ev.clientY - y0) > 8) end(); };
  const off = () => { removeEventListener('pointermove', move); removeEventListener('pointerup', end); removeEventListener('pointercancel', end); };
  addEventListener('pointermove', move, { passive: true });
  addEventListener('pointerup', end); addEventListener('pointercancel', end);
}, { passive: true });
```

- Keyboard (Space or Enter on the focused `button`) toggles through the same click handler, with the same transitions.
- Keep the baseline from the mobile-native skill app-wide: `-webkit-tap-highlight-color: transparent` (already present).

---

## 4. Edit mode row

In edit mode the row keeps **one** primary action, the toggle, which stays consistent across modes. A second line carries the tools, aligned under the name. Long names keep the full width.

```
┌───────────────────────────────────────────────────────────────┐
│  (○)   קוטג׳ 5% תנובה גביע גדול 500 גרם — לא של טרה בבקשה       │
│        [ − │ 3 │ + ]                         [📷]  [🗑]       │
└───────────────────────────────────────────────────────────────┘
```

```html
<li class="item is-editing" data-id="…">
  <button class="item-main" role="checkbox" aria-checked="false">…check + name (no qty pill)…</button>
  <div class="item-tools">
    <div class="stepper" role="group" aria-label="כמות של {name}">
      <button type="button" class="step dec" aria-label="הפחתת כמות"><svg …minus/></button>
      <input class="step-val" type="text" inputmode="decimal" enterkeyhint="done"
             value="{qty}" placeholder="—" aria-label="כמות" maxlength="6">
      <button type="button" class="step inc" aria-label="הוספת כמות"><svg …plus/></button>
    </div>
    <span class="tools-spacer"></span>
    <label class="tool photo" aria-label="{item.img ? 'החלפת תמונה' : 'הוספת תמונה'}">
      <svg …camera/><input type="file" accept="image/*" hidden>
    </label>
    <button type="button" class="tool del" aria-label="מחיקת {name}"><svg …trash/></button>
  </div>
</li>
```

```css
.item.is-editing { flex-wrap: wrap; }
.item.is-editing .item-main { flex-basis: 100%; padding-bottom: 6px; min-height: 48px; }
.item-tools {
  flex-basis: 100%;
  display: flex; align-items: center; gap: 8px;
  padding: 0 var(--row-pad-inline) 12px;
  padding-inline-start: calc(var(--row-pad-inline) + var(--check-col) + 4px);
}
.tools-spacer { flex: 1; }
.stepper {
  display: inline-flex; align-items: center;
  height: 40px; border-radius: 12px; background: var(--tool-bg);
}
.step {
  width: 44px; height: 40px; border: 0; background: transparent; color: var(--tool-ink);
  display: grid; place-items: center; cursor: pointer;
  touch-action: manipulation; user-select: none; -webkit-user-select: none;
  border-radius: 12px;
  transition: transform var(--dur-press) var(--ease-out), opacity 150ms ease;
}
.step:active { transform: scale(0.92); }
.step:disabled { opacity: 0.35; cursor: default; }
.step-val {
  width: 48px; height: 40px; border: 0; background: transparent;
  color: var(--item-ink); text-align: center;
  font-family: inherit; font-weight: 600;
  font-size: 16px; line-height: 40px;    /* 16px: no iOS zoom (fixes B4) */
  font-variant-numeric: tabular-nums;
  direction: ltr;                          /* "1.5" types naturally */
}
.step-val:focus-visible { outline: 2px solid var(--check-fill); outline-offset: -2px; border-radius: 8px; }
.tool {
  width: 44px; height: 40px; border-radius: 12px; border: 0;
  background: var(--tool-bg); color: var(--tool-ink);
  display: grid; place-items: center; cursor: pointer;
  touch-action: manipulation; user-select: none; -webkit-user-select: none;
  transition: transform var(--dur-press) var(--ease-out);
}
.tool:active { transform: scale(0.94); }
.tool.del { color: var(--danger); }
.tool svg, .step svg { width: 20px; height: 20px; fill: none; stroke: currentColor; stroke-width: 1.75; stroke-linecap: round; stroke-linejoin: round; }
.tool.is-loading svg { opacity: 0; }
.tool.is-loading::after {
  content: ""; position: absolute; width: 18px; height: 18px; border-radius: 50%;
  border: 2px solid currentColor; border-top-color: transparent;
  animation: spin 600ms linear infinite;   /* fast spinner reads as faster */
}
.tool { position: relative; }
```

**Icons.** Replace the emoji controls in rows with inline SVG, `currentColor`, 1.75 stroke, 24 viewBox. Emoji render differently per OS and can't take the theme colour.

| Icon | `<path>`/shapes (viewBox 0 0 24 24) |
|---|---|
| minus | `<path d="M6 12h12"/>` |
| plus | `<path d="M12 6v12M6 12h12"/>` |
| camera | `<path d="M4 8h3l1.5-2h7L17 8h3a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V9a1 1 0 0 1 1-1z"/><circle cx="12" cy="13" r="3.5"/>` |
| trash | `<path d="M4 7h16M10 11v6M14 11v6M6 7l1 12a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1l1-12M9 7V5a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/>` |

**Rules in edit mode:**

- The qty pill is hidden, because the stepper replaces it. A thumbnail, if present, stays on line 1 and still opens the viewer.
- **Delete is immediate**, with no confirm. The server already sends `undoable`, which shows the existing toast `הפריט נמחק · ביטול`. The row leaves like a departure: ghost fade 180ms and sibling FLIP 320ms. No haptic.
- **Photo upload:**
  - While uploading, the camera button shows `.is-loading` and the existing toast `מעלה תמונה…`.
  - On success, the thumb appears with `opacity` 0 → 1 over 200ms, and the existing toast `התמונה נשמרה ✓` shows.
  - On error, the spinner clears, the existing toast `שגיאה בהעלאת התמונה` shows, and `haptic('error')` fires.
- Rows in the cart in edit mode show only the delete tool. They have no stepper, since quantity no longer matters once the item is taken.

---

## 5. Quantity

`qty` is a free string. It can be empty, an integer, a decimal (`"0.5"`, `"1.5"`), or v1 free text.

**Display (shopping mode):**

- Empty: no pill.
- Numeric (`/^\d+(\.\d+)?$/`): pill `×{qty}` inside `<bdi dir="ltr">`, so it always reads `×6` and never `6×` (fixes B5).
- Anything else: show it as-is in the pill, `<bdi dir="auto">`, without `×`, max 10 characters, then `…`.
- `"1"` **is shown**. The user typed it, and hiding typed data is surprising.

**Stepper (edit mode only).** There is no stepper in shopping mode. A cart-side `+` invites accidental changes while walking, and the edit mode is the established home for changes (SPEC §6.2).

| State | `−` | `+` |
|---|---|---|
| empty | disabled | → `1` |
| `1` | → empty (no qty) | → `2` |
| integer n > 1 | → n−1 | → n+1 |
| decimal (e.g. `1.5`) | → `0.5`; `0.5` → empty (anything ≤ 0 → empty) | → `2.5` |
| `99` | → `98` | disabled (max 99) |
| non-numeric | disabled, input shown as text | disabled. The user edits by typing |

- Typing in the input: on `change` or `blur`, normalize `,` to `.` and trim. Empty is allowed.
- **Sending:** update the input optimistically on every tap. Send **one** `setQty` 500ms after the last tap, or immediately on blur. Never one message per tap.
- While the input is focused, incoming `state` messages must **not** overwrite its value (§6.1).

---

## 6. Rendering contract (required for any of the above to work)

### 6.1 Keyed reconcile, not `innerHTML`

`render()` today rebuilds the list on every message (B2). Replace the item part with a reconcile that reuses DOM nodes by id:

```js
const rowById = new Map();   // item.id → <li>
function reconcile() {
  // for each container (category list, cart list) in display order:
  //   for each item that belongs there (effective state + holdIds):
  //     li = rowById.get(id) || createRow(item)
  //     updateRow(li, item)                    // class toggles + text only if changed
  //     if (li.parentNode !== container || li !== expectedPositionNode) container.insertBefore(li, expectedPositionNode)
  //   remove <li>s whose id no longer exists (after taking their ghost, §6.3)
}
function updateRow(li, item) {
  const done = effectiveDone(item);
  li.classList.toggle('is-done', done);
  li.querySelector('.item-main').setAttribute('aria-checked', String(done));
  setTextIfChanged(li.querySelector('.name'), item.name);
  // qty / thumb: create or remove nodes only when presence changes
  // never touch an <input> that is document.activeElement
}
```

- Class toggles on a live node are what let the CSS transitions in §2–3 run. A rebuilt node has no "from" value, so nothing animates.
- A row's `is-pressed` class and focus survive incoming `state` messages.
- `updateRow` also toggles `.has-thumb` (when `item.img` is set) and `.is-editing` (from `editing`). In `.is-editing` the qty pill is not rendered.
- The category and cart containers come from the other facets. This spec only requires that they be stable nodes with `data-box` set to the category id, or to `"cart"`.
- **Contract: the cart container lives inside `#list`** (or `flip()` runs on a root that contains both). `flip()` queries one root. If "בעגלה" sat outside it, every check would look like a removal and the cart row would never get its enter animation.
- **Contract: keep every item field.** The `init`/`state` handler (web/index.html around line 578) today rebuilds items as `{id,name,qty,done,img}` and drops everything else. That silently loses `doneAt`, so cart ordering would fall back to 0 for every item, and it would also lose any new field other facets add (for example a category id). Change it to `{ ...it, name: it.name||'', qty: it.qty||'', done: !!it.done, img: it.img||'' }`.

### 6.2 Optimistic state

```js
const pending = new Map();   // id → { done, at }
function effectiveDone(item) { const p = pending.get(item.id); return p ? p.done : !!item.done; }

function onRowClick(item) {
  const next = !effectiveDone(item);           // fixes B3: read the optimistic value
  haptic(next ? 'check' : 'uncheck');
  if (!send({ type: 'toggle', itemId: item.id, done: next })) { rejectTap(item); return; }  // §7
  const li = rowById.get(item.id), prev = pending.get(item.id);
  if (prev) clearTimeout(prev.timer);
  pending.set(item.id, { done: next, at: Date.now(),
                         timer: setTimeout(() => li && li.classList.add('is-pending'), 800) });  // echo: clearTimeout + remove class
  if (next) item.doneAt = Date.now();          // local ordering until the server's doneAt arrives
  const inCart = !!(li && li.closest('[data-box="cart"]'));
  if (holdIds.has(item.id) && next === inCart) holdIds.delete(item.id);   // §3.4: reversed during its dwell → state matches container, nothing moves
  else hold(item.id, next ? HOLD_CHECK : HOLD_UNCHECK);
  reconcile();                                 // the class flips → transitions run
  announce(next ? `"${item.name}" בעגלה` : `"${item.name}" חזר לרשימה`);
}
```

When a `state` message arrives:

- If the server's `done` equals `pending.done`, delete the pending entry. Nothing re-animates, because the class is already right. This is the echo of my own toggle.
- If they differ and the entry is under 5s old, keep the pending value (my newer tap is still in flight).
- If the entry is 5s old or more and still unconfirmed, drop it and roll back (§7).
- Detect a remote flip: an item whose effective done changed, isn't pending, and `msg.toggler !== me`. Apply §3.5.

### 6.3 FLIP with interruption and scroll compensation

```js
function flip(mutate) {
  const rows = [...listEl.querySelectorAll('.item[data-id]')];
  const first = new Map(rows.map(el => [el.dataset.id, { r: el.getBoundingClientRect(), box: el.parentNode.dataset.box }]));
  // scroll anchor: first visible row that will NOT move container or disappear in this pass.
  // Never a held row: the row the user just checked is usually the first visible one, and anchoring on it would scroll to the cart.
  const anchor = rows.find(el => el.getBoundingClientRect().top >= 0
                              && !holdIds.has(el.dataset.id) && !willBeRemoved(el.dataset.id));  // willBeRemoved: id absent from the incoming state
                                                                                                  // no anchor → skip compensation
  const anchorTop = anchor && anchor.getBoundingClientRect().top;
  // snapshot the look of rows about to change container BEFORE reconcile() restyles them (is-done → in-cart etc.)
  const snap = new Map(rows.filter(el => holdIds.has(el.dataset.id)).map(el => [el.dataset.id, el.cloneNode(true)]));

  mutate();                                              // reconcile(): DOM now in final order

  // rows that left the list or changed container (category ↔ cart): ghost fade in place
  for (const [id, f] of first) {
    const el = rowById.get(id);
    if (el && el.isConnected && el.parentNode.dataset.box === f.box) continue;
    makeGhost(snap.get(id) || el, f.r);                  // removed rows: reconcile never restyles them, the node itself is fine
  }
  if (anchor && anchor.isConnected) {                    // keep what the user is looking at still (iOS has no overflow-anchor)
    const d = anchor.getBoundingClientRect().top - anchorTop;
    if (Math.abs(d) > 1) window.scrollBy(0, d);
  }
  for (const el of listEl.querySelectorAll('.item[data-id]')) {
    el.getAnimations().forEach(a => a.cancel());         // cancel AFTER "first" was read (it included the in-flight transform)
  }
  for (const el of listEl.querySelectorAll('.item[data-id]')) {
    const f = first.get(el.dataset.id);
    const last = el.getBoundingClientRect();
    if (!f || f.box !== el.parentNode.dataset.box) { enter(el); continue; }
    const dy = f.r.top - last.top;
    if (Math.abs(dy) < 1) continue;
    el.animate([{ transform: `translateY(${dy}px)` }, { transform: 'none' }],
               { duration: REDUCED ? 0 : 320, easing: 'cubic-bezier(0.32,0.72,0,1)' });
  }
}
function enter(el) {
  if (!inViewport(el)) return;                           // off-screen enters cost frames and nobody sees them
  const fromCart = el.closest('[data-box="cart"]');
  const y = fromCart ? -8 : 8;                           // into cart: from above; back to category: from below
  el.animate(REDUCED ? [{ opacity: 0 }, { opacity: 1 }]
                     : [{ opacity: 0, transform: `translateY(${y}px)` }, { opacity: 1, transform: 'none' }],
             { duration: REDUCED ? 150 : 240, delay: REDUCED ? 0 : 80, easing: 'cubic-bezier(0.23,1,0.32,1)', fill: 'backwards' });
  if (!fromCart) land(el);
}
function land(el) {
  el.style.transition = 'none'; el.style.backgroundColor = 'var(--row-land)';
  requestAnimationFrame(() => requestAnimationFrame(() => { el.style.transition = ''; el.style.backgroundColor = ''; }));
}
function makeGhost(src, r) {
  if (!src) return;
  const g = src.cloneNode(true);
  g.classList.add('ghost'); g.removeAttribute('data-id'); g.setAttribute('aria-hidden', 'true');
  Object.assign(g.style, { position: 'fixed', top: r.top + 'px', left: r.left + 'px', width: r.width + 'px',
                           height: r.height + 'px', margin: 0, pointerEvents: 'none', zIndex: 5 });
  document.body.appendChild(g);
  g.animate(REDUCED ? [{ opacity: 1 }, { opacity: 0 }]
                    : [{ opacity: 1, transform: 'scale(1)' }, { opacity: 0, transform: 'scale(0.98)' }],
            { duration: REDUCED ? 120 : 180, easing: 'cubic-bezier(0.23,1,0.32,1)', fill: 'forwards' })
   .finished.then(() => g.remove(), () => g.remove());
}
const REDUCED = matchMedia('(prefers-reduced-motion: reduce)').matches;
```

- Only `transform` and `opacity` are animated. Row heights are never animated (the gap closes through FLIP translate).
- Ghosts show the row as it looked *before* the move. The `snap` clones are taken before `mutate()`, because `reconcile()` restyles moved rows (for example `is-done` → `in-cart`). Rows deleted by someone else are detached and never restyled, so the node itself serves as its own ghost.
- `reconcile()` must also remove ids from `rowById` when an item no longer exists, but only *after* `flip()` reads them. Do that removal at the end of `flip()`.
- Ghosts are `position:fixed` at viewport coordinates. They are taken before the scroll compensation and last only 180ms, so the scroll correction is not applied to them. This is intentional: they fade where the user saw them.
- Every FLIP is a WAAPI animation, so it can be cancelled and restarted from the presentation value. No `@keyframes` are used for movement.

---

## 7. States (every row state, in one place)

| State | Trigger | Visual | Copy |
|---|---|---|---|
| **default** | none | Empty circle, `--item-ink` 17px | none |
| **hover** (fine pointer only) | mouse over | `--row-hover` background | none |
| **pressed** | pointerdown held 70ms, no move | `--row-press` bg, check `scale(.9)` | none |
| **focus** | keyboard | 2px `--check-fill` ring inset −3px, radius 12px | none |
| **checked, dwelling** | own or remote check | Filled check, tick, grey strike, qty .5. Remote dwell adds the `.by` caption | `נועה לקחה` / `דני לקח` |
| **in cart** | after departure | `.in-cart`: 48px row, 15px muted name, no strike, 2-line clamp | none |
| **returned** | unchecked from the cart | Enters the category from below, plus the 1200ms green landing tint | Off-screen only: `"{name}" חזר ל{category}` |
| **pending** (sent, no echo) | none | No visual for 800ms. JS adds `.is-pending` with `setTimeout(800)` started at tap, cleared on echo (and the class removed). The check then fades to `opacity:.6` through the base `.check` transition | none |
| **empty** | no items | Not a row state. Owned by the list facet | none |
| **rejected / error** | `send()` returned false (WS closed), or pending ≥ 5s without echo | Roll back to the previous state with normal transitions. `.check` shakes: WAAPI `translateX` 0, −4, 4, −3, 3, 0 px, 240ms, `ease-out` (reduced motion: no shake, the border flashes `--danger` for 400ms instead). `haptic('error')` | WS closed: existing `send()` toast `אין חיבור — השינוי לא נשמר`. Timeout: `הסימון לא נשמר — כדאי לנסות שוב` |
| **offline (read-only)** | WS not open (`#live` not `.on`) | `ul.items` gets `data-offline`. Checks show `border-style: dashed`. Rows stay full-contrast and readable (this is the "show my list in the store with no reception" case) | Tap: shake plus the existing toast `אין חיבור — השינוי לא נשמר` |
| **image loading** | thumb `<img>` not decoded | `--qty-bg` square (skeleton), no shimmer | none |
| **image error / offline** | `img.onerror` | `.thumb.is-broken` icon (§2.2). Still opens the viewer | none |
| **uploading photo** | edit mode | Camera tool `.is-loading` spinner | `מעלה תמונה…` (existing) |
| **edit mode** | `editing=true` | Two-line row (§4) | aria labels in §4 |
| **disabled** | none | There is no disabled row: the list is always readable, and offline is the only blocked case (above) | none |
| **list loading** | before the first `init` | 4 skeleton rows: a 26px circle in `--item-hairline` and a 10px bar at 38%, 62%, 48% and 55% width, radius 5px. Opacity pulse 1 ↔ .55, 1.4s `ease-in-out`, infinite. Reduced motion: static | none |

```css
.item.is-pending .check { opacity: 0.6; }   /* no transition override here: it would kill the fill animation */
.items[data-offline] .check { border-style: dashed; }
```

---

## 8. Accessibility and RTL

- `.item-main` is `role="checkbox"` with `aria-checked` set to the **effective** state. Its accessible name is its content: the name plus `, כמות 6` from the `.sr` span. Space and Enter work natively.
- Live region: one `<div id="rowLive" class="sr" aria-live="polite"></div>` in the page. `announce(text)` sets its `textContent`. Messages:
  - own check: `"{name}" בעגלה`
  - own uncheck: `"{name}" חזר לרשימה`
  - remote change: `{first name} {לקחה|לקח} את "{name}"`
- Thumb: `aria-label="צפייה בתמונה של {name}"`. Stepper, photo and delete labels are in §4.
- **RTL:**
  - Use only logical properties (`inset-inline-*`, `padding-inline-*`, `margin-inline-*`).
  - The grid flips automatically: check on the right, qty and thumb on the left.
  - The hairline insets from the right.
  - The tick and the shake are *not* mirrored.
  - Numbers sit in `<bdi dir="ltr">`.
  - The stepper's `−` is on the right and `+` on the left. That is DOM order in RTL, matching the reading direction "less → more" for Hebrew readers. The value input is `direction:ltr`.
- Text size: all sizes are in px tokens. If the app adopts `rem` globally (typography facet), convert at 16px = 1rem. The row has no fixed heights, only `min-height`, so larger text grows the row.

---

## 9. Reduced motion (`prefers-reduced-motion: reduce`)

Reduced motion means **no movement, but still feedback**. The meaning (tick, colour, where it went) stays.

```css
@media (prefers-reduced-motion: reduce) {
  .check, .item-main.is-pressed .check, .step:active, .tool:active, .thumb:active img { transform: none !important; }
  .tick path { transition: opacity 120ms ease; stroke-dashoffset: 0; opacity: 0; }
  .item.is-done .tick path { opacity: 1; transition-delay: 0ms; }
  .name { transition: color 120ms ease, text-decoration-color 120ms ease; }
}
```

- FLIP duration is 0: siblings jump. The ghost is an opacity-only fade (120ms), and enters are opacity-only (150ms, no delay). See `REDUCED` in §6.3.
- The dwell and batching **stay**, because they protect against mis-taps, not decoration. The landing tint stays, because it is colour, not motion.
- The error shake becomes a 400ms `--danger` border flash.
- Haptics are unaffected. Vibration is not vestibular.

---

## 10. Decision: swipe-to-delete — **no**

No swipe gestures on rows, in any mode.

1. **Accidental deletes in a shared live list are expensive.** A one-handed thumb scroll in a moving cart produces diagonal drags. The v2 undo works only "if the list hasn't changed since" (`undo_failed`, SPEC §8). In a list two people are editing at the same moment, an accidental swipe can be unrecoverable, and it deletes the item for *everyone*.
2. **Deleting is rare in a store; checking is constant.** The row's single gesture should be the frequent one. A row that is both a big tap target and a horizontal drag surface needs `touch-action: pan-y` plus direction hysteresis. That adds ambiguity to every tap and every scroll for a feature used about once a trip.
3. **RTL makes direction ambiguous.** iOS Hebrew users expect a swipe to the right to reveal actions, web conventions say left, and either one fights the browser's back-swipe on the screen edge.
4. **There is already a "done" path.** Removing an item from view is what checking does: it goes to "בעגלה". Real deletion lives in edit mode (trash tool, immediate, with the existing undo toast) and in "נקה מסומנים" for the cart.

For the same reasons there is **no long-press menu**: it is undiscoverable, it conflicts with scroll-start on iOS, and edit mode is the documented home for changes.

---

## 11. Hebrew microcopy (all strings this facet adds or keeps)

| Where | String |
|---|---|
| Row accessible qty suffix | `, כמות {qty}` |
| Live region: checked | `"{name}" בעגלה` |
| Live region: unchecked | `"{name}" חזר לרשימה` |
| Live region: remote | `{first name} לקחה את "{name}"` / `{first name} לקח את "{name}"` |
| Remote caption, check | `{first name} לקחה` / `{first name} לקח` |
| Remote caption, uncheck | `{first name} החזירה` / `{first name} החזיר` |
| Toast: returned row off-screen | `"{name}" חזר ל{category}` |
| Toast: toggle not confirmed in 5s | `הסימון לא נשמר — כדאי לנסות שוב` |
| Toast: no connection (existing, keep) | `אין חיבור — השינוי לא נשמר` |
| Toast: item deleted (existing, keep) | `הפריט נמחק` + action `ביטול` |
| Thumb label | `צפייה בתמונה של {name}` |
| Stepper group | `כמות של {name}` |
| Stepper buttons | `הפחתת כמות` · `הוספת כמות` |
| Qty input | aria `כמות`, placeholder `—` |
| Photo tool | `הוספת תמונה` / `החלפת תמונה` |
| Delete tool | `מחיקת {name}` |
| Upload (existing, keep) | `מעלה תמונה…` · `התמונה נשמרה ✓` · `שגיאה בהעלאת התמונה` |

The first name is `togglerName.split(' ')[0]`, the same rule the app already uses. Gender comes from `togglerGender`, defaulting to `'m'` as in the existing code.

---

## 12. Acceptance checklist (for the tester agents)

1. Tapping anywhere on a row, including the name, toggles it. Tapping the thumbnail opens the image and does **not** toggle.
2. Check 4 rows in under 2 seconds. None of them moves until about 900ms after the last tap. All 4 then leave together, and no tap landed on the wrong row.
3. A finger resting on the list, or a scroll in progress, postpones departures.
4. Tap a row, then tap it again within 900ms. It ends unchecked, in its category, with no movement and no stray `toggle:true` left on the server.
5. A double tap before the server echo sends `true` then `false` (check the WS frames).
6. Echo of my own toggle: no second animation and no flicker.
7. When another client checks an item: the caption `X לקחה` or `X לקח` with the right gender, a 1400ms dwell, no haptic on my device.
8. Uncheck from the cart: the row returns to its category with the green landing tint. If the category is off-screen, the toast `"…" חזר ל…` shows.
9. A 120-character name with no spaces never overflows. The check stays aligned to the first line.
10. `qty="6"` renders `×6` in RTL. `qty="1.5"` with `+` becomes `2.5`, and `−` from `0.5` empties it. Only one `setQty` is sent after a burst of taps.
11. Focusing the qty input in edit mode on an iPhone does not zoom the page.
12. With WS disconnected, a tap rolls back, shakes, shows the toast, and buzzes `[30,40,30]` on Android.
13. With reduced motion on, nothing translates or scales, and ticks, colours, the dwell and the landing tint still work.
14. Dark mode: the tick is dark on the light-green fill, and the check border is visible on `#1e1e1e`.
15. Keyboard: Tab reaches each row, Space toggles, and the focus ring is visible.
16. Legacy items without `doneAt` sort to the bottom of the cart, and v1 `qty` free text displays without `×`.
