# 03 · The "בעגלה" section, the move into it and back, and the all-done moment

Designer 03.

**What this facet owns:**
- the cart section: container, header, count, collapse, ordering, edit mode, appearing and disappearing
- the choreography of the move category → cart → category, as an extension of the row facet's `flip()`
- the off-screen destination: the floating cart pill
- the timing of the all-done moment

Skills applied:
- **apple-design:** spatial consistency (leave toward where you land), interruptible motion from the presentation value, multimodal harmony, reduced-motion equivalents.
- **emil-design-eng:** frequency-gated motion, transform/opacity only, no `ease-in`, exits faster than enters.
- **mobile-native:** the thumb zone, safe areas, hover gated, no scroll hijacking.

## 0. Seams: what this spec takes from the others (read first)

Other facets already decided most row-level and global things. To keep **one** source of truth for each decision, this spec **consumes** them and does not restate them:

| Topic | Owner | What this spec uses |
|---|---|---|
| Tokens (color, radius, shadow, z-index, motion) | **01-foundations** | `--surface --ink --ink-2 --accent --on-accent --accent-tint --accent-tint-ink --brand --danger --wa --on-wa --r-md --r-lg --r-pill --shadow-1 --shadow-2 --ease-out --ease-drawer --dur-press --dur-fast --dur-base --z-sticky --z-sheet --z-toast`, icon sprite (`i-cart`, `i-check`, `i-trash`, `i-chevron-*`), the "all taken" state (§8.7) |
| Row anatomy, check micro-interaction, dwell (`HOLD_CHECK 900 / HOLD_UNCHECK 350 / HOLD_REMOTE 1400`), batching rule, optimistic state, keyed `reconcile()`, `flip()`, `makeGhost()`, `enter()`, `land()`, haptics, cart row look (`.item.in-cart`) | **02-item-row** | All of it, unchanged. §5 of this spec **adds** to `flip()`, and does not replace it. |
| Section markup and styling (`.aisle`, `.aisle-head`, `.aisle-btn`, `.aisle-count`, `.aisle-peek`, `.aisle-body`/`.aisle-clip` collapse, `.is-entering`/`.is-leaving`), remaining-only header counts, hiding emptied sections | **07-categories** | The cart **reuses** these classes, so it looks and moves like a section. |
| Progress text "X מתוך Y בעגלה" / "הכול בעגלה", the 2 px progress line, ⋯ menu "מחיקת הפריטים שבעגלה", clear-cart confirm and undo copy | **04-header-nav** | Used as is. §7 adds one timing hook. |
| The all-done sheet (its content, copy per branch and gender, WhatsApp buttons and text, confetti and haptic per branch) | **08-onboarding §5–6**, on **06-sheets** mechanics (`Sheet.open('doneModal')`) | Opened at the time this spec sets (§8). Nothing about its content is restated. |

Where those specs disagree with each other on something this facet touches, this spec states which one it follows:
- **Row id attribute:** 02 `data-id`; 07 writes `data-item-id`. This spec follows 02.
- **Strike in cart rows:** 01 says yes; 02 says no. This spec follows 02, the row owner.
- **Cart icon:** 07 says "not 🛒"; 01 assigns `i-cart`. This spec uses the `i-cart` **line SVG** on a green tile, which is not the 🛒 emoji that marks "שונות", so both constraints hold.
- **Spelling:** 08 writes "הכל"; 01 and 04 write "הכול". This spec follows 01.
- **Cart disclosure semantics:** 09 §6.3 sets them (an `h2` wrapping the toggle button, `aria-expanded`, collapsed rows out of the accessibility tree). The §3.1 markup satisfies them on 07's classes. 09's example ids (`cartToggle`, `cartList`) are illustrative; use the ids here.

---

## 1. Decisions

| # | Decision | Why |
|---|---|---|
| D1 | The cart is a **section like the aisles**: the same header, the same collapse and the same enter/leave. It always renders last, keyed `"cart"`. | It is familiar: one pattern for "a group of products". The cart differs by its green tile, its muted rows (02 §2.4) and its position. |
| D2 | The cart sorts by **`doneAt` descending**. Items without `doneAt` (v1/legacy data) go after all timestamped ones, in aisle order, then stored order. | Product decision. Legacy data needs a deterministic place. |
| D3 | The cart is **expanded by default**. Collapse is remembered **per device** in `shop_cart_open`. | It sits below every remaining item, so being open never costs scrolling to the next thing to buy. Open is also how a first-time user discovers where checked items went. |
| D4 | The cart section is **not rendered when it is empty**. It enters with the first check and leaves when the last item is unchecked. | Zero-state chrome is noise. The first check explains the section by creating it. |
| D5 | **Visible-destination flight.** When a departing row's start *and* its destination are both inside the visible band (§5.2), the row **travels** there: a clone flies with a slight lift, then crossfades into the real row. Otherwise 02's default applies: a ghost fades in place, the row enters at the destination, and the count bumps. | The product decision asks for a smooth *move*. 02 is right that a 1,500 px flight is bad, but a short on-screen trip reads as one continuous event, while fade-then-appear reads as two. This mostly happens on short lists and at the end of the trip, when the cart is in view. |
| D6 | **Off-screen destination = the cart pill.** A floating pill shows the cart count whenever the cart header is below the viewport. It bumps when rows arrive, and tapping it scrolls to the cart. | On a long list the cart is far below. The pill gives the departing row a visible place to have gone, and gives the thumb a one-tap route to the cart. It sits in the thumb zone. |
| D7 | **The last remaining item departs after 350 ms**, not 900. | Nothing is left below it to mis-tap, and the all-done moment should not lag. |
| D8 | **All-done:** the live moment opens 08's all-done sheet **after** the last row has landed, not on the tap. The in-list "הכול בעגלה" state (01 §8.7) stays on screen afterwards, with a way back to the sheet's WhatsApp actions. | The sheet is the moment and the in-list state is the state. Once the sheet is dismissed, nothing should be lost. |
| D9 | **Edit mode:** the cart header gains a **"ניקוי העגלה"** action, which uses the same handler as 04's ⋯ item. Cart rows show only 02's delete tool. | Every feature keeps a home, next to what it affects (apple-design: grouping and mapping). |

---

## 2. Data (client)

- **Keep `doneAt` when normalizing state.** The current normalizer (`index.html` ~L578) whitelists item fields and drops the rest. It must keep `doneAt: +it.doneAt || 0`, plus the category's `aisle` (07 §8).
- **Write `doneAt` optimistically.** 02 §6.2 already sets `item.doneAt = Date.now()` on a local check. On a local uncheck, also set `item.doneAt = 0`. When the server's value arrives in the echo, it replaces the local one; a few milliseconds of reordering is invisible.
- **Cart order** (D2):
  ```js
  function cartOrder(a, b) {
    if (a.doneAt && b.doneAt) return b.doneAt - a.doneAt;     // newest first
    if (a.doneAt !== b.doneAt) return a.doneAt ? -1 : 1;       // timestamped before legacy
    return aisleOrder(a.cat) - aisleOrder(b.cat) || a.idx - b.idx;   // legacy: aisle order, then stored order
  }
  ```
- **Cart membership:** the cart holds every item whose **effective** done is true (02 `effectiveDone`) and that is **not** in 02's `holdIds`. It also holds held rows that are unchecking, which stay in the cart until departure. 02's `reconcile()` already routes this way; the cart container just has to be the node with `data-box="cart"`.

---

## 3. Cart section: DOM and CSS

### 3.1 Structure (07's section markup with a cart modifier)

```html
<!-- appended to #list after the last aisle; stable node, created once, kept in a variable -->
<section class="aisle aisle--cart" data-key="cart" aria-labelledby="ah-cart">
  <div class="aisle-inner">
    <div class="aisle-head">
      <h2 class="aisle-h">
        <button class="aisle-btn" id="ah-cart" type="button" aria-expanded="true" aria-controls="ab-cart"
                aria-label="בעגלה, 7 מוצרים">
          <span class="aisle-tile cart-tile" aria-hidden="true"><svg class="icon icon--sm"><use href="#i-cart"/></svg></span>
          <span class="aisle-txt">
            <bdi class="aisle-name">בעגלה</bdi>
            <span class="aisle-peek" aria-hidden="true">
              <span class="peek-names">חלב · לחם · ביצים</span><span class="peek-more"> ועוד 4</span>
            </span>
          </span>
          <span class="aisle-count cart-count" aria-hidden="true">7</span>
          <svg class="aisle-chev" viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
            <path d="M6 9l6 6 6-6" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>
          </svg>
        </button>
      </h2>
      <!-- edit mode only -->
      <div class="aisle-tools">
        <button class="cart-clear" id="cartClear" type="button">
          <svg class="icon icon--sm" aria-hidden="true"><use href="#i-trash"/></svg><span>ניקוי העגלה</span>
        </button>
      </div>
    </div>
    <div class="aisle-body" id="ab-cart" role="region" aria-labelledby="ah-cart">
      <div class="aisle-clip">
        <ul class="aisle-card items" role="list" data-box="cart">
          <!-- 02's rows with .is-done.in-cart, ordered by cartOrder -->
        </ul>
      </div>
    </div>
  </div>
</section>

<!-- once, before </body> -->
<button class="cart-pill" id="cartPill" type="button" hidden aria-label="בעגלה 7 מוצרים. מעבר לעגלה">
  <svg class="icon" aria-hidden="true"><use href="#i-cart"/></svg>
  <span class="cart-pill-n" aria-hidden="true">7</span>
</button>
<div class="sr-only" id="cartLive" aria-live="polite" aria-atomic="true"></div>
```

- `data-aisle` is **not** set on the cart section. 07's aisle code addresses sections through its own `sectionEls` map, so the cart never gets into its collapse or regroup logic. The cart is rendered by `renderCart()` (§3.4) right after 07's `renderAisles()`.
- The **peek line** (07's collapsed-state summary) shows the three most recent cart names, using the same `peek-names` / `peek-more` format: `"{a} · {b} · {c}"` + `" ועוד {k}"`.

### 3.2 Cart-specific CSS (on top of 07's `.aisle*` rules)

```css
.aisle--cart { margin-block-start: var(--sp-6); }          /* a slightly larger gap: "finished" starts here */
.cart-tile { background: var(--accent-tint); color: var(--accent-tint-ink); }   /* replaces the emoji tile */
.cart-count { color: var(--accent-tint-ink); background: var(--accent-tint); }  /* count pill tinted, not neutral */

.cart-clear {
  display: inline-flex; align-items: center; gap: var(--sp-1);
  min-block-size: var(--tap-min); padding-inline: var(--sp-3);
  border: 0; border-radius: var(--r-pill);
  background: transparent; color: var(--danger);
  font: 600 0.9375rem/1 var(--font-ui);
  transition: background-color var(--dur-press) var(--ease-out);
}
.cart-clear:active { background: var(--danger-tint); }
.cart-clear:focus-visible { outline: 2px solid var(--focus); outline-offset: 2px; }
.app:not(.is-editing) .aisle--cart .aisle-tools { display: none; }  /* or don't render it; either is fine */

/* count bump (onCartAdd / onCartRemove) — WAAPI, see §6.1; this is the reduced-motion fallback: none */
.cart-count, .cart-pill-n { font-variant-numeric: tabular-nums; display: inline-block; }
```

- The card surface, radius, shadow, header height (52 px min), sticky head, chevron rotation, collapse and peek all come from 07 unchanged.
- In RTL the closed chevron points to inline-end, as 07 defines it. The cart does not fork it.

### 3.3 Collapse and expand

- **Mechanism:** 07's (`data-collapsed` on the section, the `.aisle-body` grid `1fr ↔ 0fr` transition, `inert` on the body when collapsed). Expand uses 07's `--dur-expand` 300 ms with `--ease-drawer`. Collapse uses `--dur-collapse` 220 ms with `--ease-out`; the exit is faster.
- **Persistence:** `store.set('shop_cart_open', open ? '1' : '0')`, through the existing `store` wrapper. Reading it: `store.get('shop_cart_open') !== '0'`, so the default is **open** (D3). The key is per device, not per list.
- **First paint:** apply the remembered state with transitions off, in the same frame the section is created, so a collapsed cart does not animate shut on load.
- **Expanding at the bottom of the page:** after the expand finishes (300 ms), if the body's bottom is below the viewport, call `document.getElementById('ah-cart').scrollIntoView({ block: 'start', behavior: REDUCED ? 'auto' : 'smooth' })`. The user then sees what opened. Because the cart head is sticky (07), `block: 'start'` lands it under the app bar.
- **Collapsing never moves anything** above the cart. Nothing to do here.
- **Pending departures:** collapse or expand first calls 02's `tryDepart` path immediately (flush the hold set), so the cart being opened is complete.

### 3.4 `renderCart()` and the section's own enter/leave

```js
let cartSec = null, cartRendered = false;
function renderCart(cartItems) {                // cartItems: already filtered (§2) and sorted (cartOrder)
  const n = cartItems.length;
  if (n === 0) {
    if (cartSec && cartSec.isConnected && !cartSec.classList.contains('is-leaving')) playLeave(cartSec, () => {});   // 07 §5.3
    updateCartCounts(0); return;
  }
  const isNew = !cartSec || !cartSec.isConnected || cartSec.classList.contains('is-leaving');
  if (!cartSec) cartSec = buildCartSection();          // markup §3.1, collapse state from shop_cart_open (§3.3)
  cartSec.classList.remove('is-leaving');
  if (cartSec.parentNode !== listEl || cartSec !== listEl.lastElementChild) listEl.appendChild(cartSec);
  if (isNew && cartRendered) playEnter(cartSec);       // 07 §5.3; never on the first render after load or list switch
  cartRendered = true;
  updateCartHeader(cartItems);                          // count, aria-label, peek, edit tools
  // rows: 02's reconcile() fills cartSec.querySelector('[data-box="cart"]') in cartOrder
}
```
- `playEnter` and `playLeave` are 07's section functions (grid `0fr ↔ 1fr` plus opacity, 280 / 260 ms). When a section that is leaving receives an item again, it simply drops `.is-leaving` and the transition reverses from its current height, as 07 specifies. The cart behaves exactly the same way.
- **The first check of a trip:** the cart section enters at the same time as the first row departs. If the cart's position is inside the visible band, the D5 flight lands into a section that is growing. This is intended: the tray materializes as the item arrives. The flight targets the row's final rect, which is measured after `reconcile()` (§5.3), so it lands correctly while the section opens. The 280 ms enter and the 320 ms flight end within 40 ms of each other.

---

## 4. Ordering, counts and copy

| Element | Rule | Copy |
|---|---|---|
| Header name | Fixed | **"בעגלה"** |
| Header count | Number of rows in the cart (§2). It updates when departures happen, not on tap, so it never counts a row that is still sitting in its aisle. | `7` |
| Header `aria-label` | Kept in sync with the count | n=1: **"בעגלה, מוצר אחד"**; n>1: **"בעגלה, {n} מוצרים"** |
| Peek (collapsed only) | The 3 newest names, then the rest | **"{a} · {b} · {c} ועוד {k}"** (k=1: **"ועוד אחד"**) |
| Edit action | Visible in edit mode while the cart has rows | **"ניקוי העגלה"** |
| Clear confirm and undo | 04's strings, exactly as written: title "למחוק את {n} הפריטים שבעגלה?" (n=1 variant), body, OK "מחיקה", undo label "הפריטים שבעגלה נמחקו" | — |

Aisle header counts (remaining only) and emptied aisles disappearing belong to 07. Nothing is added here.

---

## 5. The move: additions to 02's `flip()`

02's `flip(mutate)` stays the single FLIP helper, also used by 07's regroup. This section adds **one branch** (the D5 flight) and **two hooks** (counts and the pill). The order of operations inside `flip()` changes slightly, because the flight needs the *last* rect after scroll compensation.

### 5.1 Revised order inside `flip()`

1. Read **First** for rows: rects and the `box` of each row (02). Also take the snapshot clones of held rows (02).
2. Note the scroll anchor (02).
3. `mutate()`: 02's `reconcile()`, then 07's `renderAisles()`, then `renderCart()`.
4. Collect **crossers**: ids whose `box` changed, or whose row is gone. **Do not** ghost them yet.
5. Compensate scroll (02).
6. Cancel running animations on rows (02).
7. For each crosser that still exists, measure **Last**. Choose a **flight** (§5.2) or **02's ghost**, which is `makeGhost` at First, followed by 02's `enter(el)`. Rows that are gone always get 02's ghost.
8. Sibling FLIP for the remaining rows (02), skipping rows that were flown.
9. Call `afterDepart(delta)` (§6).

### 5.2 When to fly (D5)

```js
function visibleBand() {
  const top = navBottom();                                   // 04's sticky bar bottom edge (0 if none)
  const bottom = innerHeight - addbarHeight() - 8;          // 05's fixed add bar (--addbar-h)
  return { top, bottom };
}
function canFly(first, last) {
  if (REDUCED) return false;
  const b = visibleBand();
  const inside = r => r.top >= b.top && r.bottom <= b.bottom;
  return inside(first) && inside(last)
      && Math.abs(last.top - first.top) <= 0.75 * innerHeight
      && !isCollapsed(cartSec);                              // a collapsed cart has no visible destination row
}
```
- **Category → cart:** this happens when the cart's top is visible near the bottom of the screen, which is typical at the end of a trip and on short lists.
- **Cart → category:** this happens when the returning row's aisle is visible above. The same rule applies in reverse, so the item returns along the path it left by (apple-design: spatial consistency).

### 5.3 The flight

```js
const FLY_MS = 320, FLY_STAGGER = 24, FLY_STAGGER_CAP = 5;      // 320 = 02's sibling FLIP, so everything lands together
function fly(src, first, last, el, i) {                         // src = 02's pre-reconcile snapshot clone
  const g = src.cloneNode(true);
  g.classList.add('ghost', 'is-flying'); g.removeAttribute('data-id'); g.setAttribute('aria-hidden', 'true');
  Object.assign(g.style, { position: 'fixed', top: first.top + 'px', left: first.left + 'px',
    width: first.width + 'px', height: first.height + 'px', margin: 0, pointerEvents: 'none',
    zIndex: 5,                                                  // below --z-sticky (10): it passes UNDER the app bar and sticky heads
    background: 'var(--surface)', borderRadius: 'var(--r-md)' });
  document.body.appendChild(g);
  const dx = last.left - first.left, dy = last.top - first.top, delay = Math.min(i, FLY_STAGGER_CAP) * FLY_STAGGER;
  const shadow = getComputedStyle(document.documentElement).getPropertyValue('--shadow-2').trim();
  const a = g.animate([
      { transform: 'translate(0,0) scale(1)',                         boxShadow: 'none', opacity: 1 },
      { transform: `translate(${dx*0.3}px,${dy*0.3}px) scale(1.02)`,  boxShadow: shadow, opacity: 1, offset: 0.3 },
      { transform: `translate(${dx*0.97}px,${dy*0.97}px) scale(1)`,   boxShadow: 'none', opacity: 1, offset: 0.7 },
      { transform: `translate(${dx}px,${dy}px) scale(1)`,             boxShadow: 'none', opacity: 0 } ],
    { duration: FLY_MS, delay, easing: 'cubic-bezier(0.32, 0.72, 0, 1)', fill: 'both' });   // = --ease-drawer
  // the real row is already in place; it fades in under the clone's last 30% → a crossfade hides the 56→48px row-height change
  el.animate([{ opacity: 0 }, { opacity: 0, offset: 0.7 }, { opacity: 1 }],
             { duration: FLY_MS, delay, easing: 'linear', fill: 'backwards' });
  liveFlights.add(a);
  a.finished.then(done, done);
  function done() {
    liveFlights.delete(a); g.remove();
    if (el.closest('[data-box="cart"]')) cartArrival(); else land(el);   // 02's land(): "it came back here" tint
  }
}
```
- **The lift:** at 30% the clone is at `scale(1.02)` with `--shadow-2`. It reads as *picked up* and *set down*. Only clones get a shadow, and at most 6 are in flight.
- **Easing:** `--ease-drawer` (iOS curve, the same as 02's sibling FLIP). This is an on-screen move, and it starts fast, so the response feels immediate. No overshoot: a tap carries no momentum (apple-design §4).
- **Batch order:** 02's hold set departs in one pass. Flights are staggered in **newest-checked first** order, 24 ms apart, capped at 5 steps (≤ 120 ms). The newest item lands at the top of the cart first, which matches the cart order.
- **Interruption:** if a new `flip()` starts while clones are flying, call `a.finish()` on every live flight **before** step 1. Each real row is already at its destination and fully visible, so the new First rects are true. Clones are decorative, so finishing them early never jumps real content.
- **Scrolling during a flight:** the clone is `position: fixed`, so it would drift. A passive `scroll` listener calls `finish()` on every live flight.

### 5.4 Keyboard focus across a move

02 toggles from the keyboard through the same click handler, with the same dwell. When the departing row holds focus and the last input was a keyboard (`:focus-visible` matches):
- **Category → cart:** move focus to the row that now occupies the departed row's old slot, i.e. the next remaining row in that aisle. If there is none, use the first row of the next aisle. If there is none, use `#ah-cart`. Repeated Space then walks down the list, instead of focus following the item to the bottom of the page.
- **Cart → category:** move focus to the next cart row. If there is none, use `#ah-cart`.

For pointer input, focus is left alone.

---

## 6. Arrival feedback: counts and the cart pill

### 6.1 `afterDepart(delta)` → `cartArrival()`

`afterDepart` runs once per `flip()`, with `delta` = the change in the cart count.
- **delta > 0:** update the header count and the pill digit, bump the header count if it is visible, and bump the pill if it is shown. When the destination row was **not** flown, the bump happens at the moment of departure. When it was flown, `cartArrival()` fires the bump on landing, so the bump marks the arrival.
- **delta < 0:** update the numbers only; no bump. Leaving is a smaller event (02 does the same with its haptics).

```js
function bump(node, peak) {                     // header count: peak 1.12 / 220ms (02 §3.1). pill: 1.08 / 260ms
  if (REDUCED || !node) return;
  node.getAnimations().forEach(x => x.cancel());   // restart, never queue
  node.animate([{ transform: 'scale(1)' }, { transform: `scale(${peak})`, offset: 0.4 }, { transform: 'scale(1)' }],
               { duration: peak > 1.1 ? 220 : 260, easing: 'cubic-bezier(0.23, 1, 0.32, 1)' });
}
```

### 6.2 The cart pill (D6)

**When it shows:** the cart has rows **and** the cart header (`#ah-cart`) is **below** the visible band.
- Use an IntersectionObserver on `#ah-cart` with `rootMargin: 0px 0px -(addbarHeight)px 0px`. Re-create it when `--addbar-h` changes. Show the pill when `!isIntersecting && boundingClientRect.top > rootBounds.bottom`.
- The pill also hides:
  - while a sheet is open (`html.sheet-open`, 06);
  - while the add field is focused (below);
  - **while 05's add receipt (`#abReceipt`) is showing.** The receipt sits in the same spot, just above the bar at inline-start. Watch its `hidden` attribute with a MutationObserver. The receipt wins, because it is the answer to the user's last action.

**Position and look:**
```css
.cart-pill {
  position: fixed; z-index: calc(var(--z-sticky) + 5);        /* above content and sticky heads; below 05's add bar (90), sheets (100), toast (200) */
  inset-inline-start: calc(var(--gutter) + env(safe-area-inset-right, 0px));   /* RTL: right edge = thumb side */
  inset-block-end: calc(max(var(--addbar-h, 0px), env(safe-area-inset-bottom, 0px)) + 12px);   /* 05's bar height already includes the safe area */
  display: inline-flex; align-items: center; gap: var(--sp-2);
  min-block-size: 48px; padding-inline: var(--sp-4) var(--sp-4);
  border: 0; border-radius: var(--r-pill);
  background: var(--accent); color: var(--on-accent);         /* 5.34 light / 8.64 dark (01 §2.4) */
  font: 700 1.0625rem/1 var(--font-ui);
  box-shadow: var(--shadow-2);
  touch-action: manipulation; -webkit-user-select: none; user-select: none;
  opacity: 1; transform: none;
  transition: opacity 220ms var(--ease-out), transform 220ms var(--ease-out);
}
.cart-pill[data-hidden] { opacity: 0; transform: translateY(12px) scale(.96); pointer-events: none;
  transition-duration: 160ms; }                                 /* exit faster than enter */
.cart-pill:active { transform: scale(.96); transition-duration: var(--dur-press); }
.cart-pill:focus-visible { outline: 2px solid var(--focus); outline-offset: 3px; }
@media (hover: hover) and (pointer: fine) { .cart-pill:hover { background: var(--accent-pressed); } }
```
- **Show and hide** toggle `data-hidden`, not `display`, so a rapid show/hide re-targets the transition instead of restarting it.
- **The `hidden` attribute:** use it only before the first show, so the pill is not focusable on load. When hiding, set `data-hidden`, then set `hidden` again on `transitionend` so it leaves the tab order.
- **Digit change:** the old number does `translateY(0 → -8px)` and `opacity → 0`, and the new one does `translateY(8px → 0)` and `opacity 0 → 1`. 160 ms, `--ease-out`. This is a two-span swap inside `.cart-pill-n`; under reduced motion the text simply changes.
- **Tap:**
  1. flush the hold set (02 `tryDepart` path, immediate);
  2. if the cart is collapsed, expand it (§3.3);
  3. `document.getElementById('ah-cart').scrollIntoView({ block: 'start', behavior: REDUCED ? 'auto' : 'smooth' })`;
  4. move focus to `#ah-cart` when the tap came from the keyboard.
- **Toast coexistence:** 05-add-flow already lifts the toast above its bar: `.toast { bottom: calc(var(--addbar-h) + var(--kbd-offset) + 12px) }`. While the pill is visible, set `--toast-pill-lift: 60px` on `<html>`, remove it when the pill hides, and append `+ var(--toast-pill-lift, 0px)` to that formula. The toast then stays centered above both the bar and the pill. The toast (z 200) never sits under the pill.
- **Add bar:** the pill rides 12 px above 05's fixed add bar (`--addbar-h`, which includes the safe area). It **hides while the add field is focused** (`.ab.kbd-open`, or the input is `document.activeElement`), because the keyboard and 05's suggestion panel own the bottom then.
- **Copy:**
  - the visible text is the number only, next to `i-cart`;
  - `aria-label`: n=1 **"מוצר אחד בעגלה. מעבר לעגלה"**, n>1 **"בעגלה {n} מוצרים. מעבר לעגלה"**.
- **Why bottom-start:** frequent actions live in the bottom half (01 §7.1). The right edge is under a right thumb, and the toast keeps the center.

---

## 7. Progress (04 owns it; one timing hook)

04 renders "X מתוך Y בעגלה" and the 2 px line (`#progressFill`, `--p`). For the move to read as one event:
- **The text** updates on **tap**, from effective state. It is information, and the user wants it immediately.
- **The line** updates on **departure**: `afterDepart()` sets `--p`, so the fill animates together with the rows leaving.

Implementation: `updateProgress()` takes `{ line: false }` from `reconcile()` during a hold, and `{ line: true }` from `afterDepart()`. All copy and styling stay 04's.

---

## 8. The all-done moment

### 8.1 Trigger (logic unchanged)

`checkAllDone()` keeps its semantics: `lastToggler`, `doneFired`, never firing on a fresh load, and re-arming when something is unchecked or added. Two changes:
- **When it runs:** it is evaluated in `afterDepart()`, not on every `state` message. The moment then starts after the last row has actually left.
- **Capture the finisher at toggle time, not at departure.** Today `onmessage` resets `lastToggler` to `null` on every `state` without a `toggler`: a partner's `setQty`, an `addItem`, a reconnect `init`. Such a message can arrive during the hold. If `checkAllDone` then read the global, it would take the fresh-load branch, set `doneFired = true` and never open the sheet. So:
  - when a toggle makes `remaining === 0`, store the finisher on the pending departure: `pendingFinisher = { phone, name, gender }`, taken from me for a local toggle, or from `toggler`/`togglerName`/`togglerGender` for a remote one;
  - `afterDepart()` calls `checkAllDone(pendingFinisher)` and clears it;
  - if anything un-completes the list before departure (an uncheck or an add), clear `pendingFinisher`.
- **Hold for the local finisher (D7):** when a local check makes `remaining === 0`, 02's `hold()` is called with **350 ms** instead of 900 (`HOLD_LAST = 350`). Remote finishers keep `HOLD_REMOTE` (1400), so the person at home *sees* the partner's last tick before the moment starts.

### 8.2 Timeline (local finisher)

| t (ms) | What | Owner |
|---|---|---|
| 0 | Tap: the check fills, the tick draws, the strike, haptic `check` | 02 |
| departure (350 when not postponed) | The last row flies or fades (§5). Its aisle leaves (07, 260 ms). The progress line runs to 100% (§7). The cart count bumps. | 03 / 07 / 04 |
| departure | The **"all taken" state** (01 §8.7) enters at the top of `#list`, using 07's enter technique (grid plus opacity, 280 ms). If `scrollY > 0`, scroll to the top (`behavior: REDUCED ? 'auto' : 'smooth'`). The list just became short, so this is the only scroll the design ever initiates on its own. | 03 |
| **departure + 350** (≈ 700 from the tap when nothing postpones departure) | `Sheet.open('doneModal')`, with content, confetti and haptic exactly per 08 §5.1 and §6: the finisher gets confetti and a haptic; others get the "last call" variant with neither; reduced motion means no confetti. **Schedule this from `afterDepart()`** (`setTimeout(openDone, 350)`, i.e. the 320 ms move plus 30 ms). Never measure it from the tap: the batching rule can postpone departure (a finger still down, a recent scroll), and the sheet must rise only after the last row has landed. | 08 / 06 / 03 |

**Remote members** get the same sequence, with 08's "last call" sheet, when the departure of the remote last tick runs, about 1.4 s after it arrives (`HOLD_REMOTE`).

### 8.3 The in-list "all taken" state

01 §8.7 defines the layout: `i-check` `.icon--lg` in `--accent`, a `--t-head` title and a `--t-sub` line, centered. This facet adds its actions, so that nothing in the sheet is lost after it closes:

```html
<div class="all-taken" data-key="done" role="status">
  <svg class="icon icon--lg" aria-hidden="true"><use href="#i-check"/></svg>
  <h2 class="at-title">הכול בעגלה</h2>
  <p class="at-sub">אפשר לגשת לקופה</p>
  <div class="at-actions"> … per branch, below … </div>
</div>
```
```css
.at-actions { display: grid; gap: var(--sp-2); inline-size: min(100%, 320px); margin: var(--sp-4) auto 0; }
.at-actions .btn { min-block-size: 50px; }
.at-actions .btn-wa { background: var(--wa); color: var(--on-wa); }     /* 7.33 (01) */
```

| Branch | Subtitle (`.at-sub`) | Actions |
|---|---|---|
| **Me / neutral** (I finished, or page loaded already complete) | **"אפשר לגשת לקופה"** | If the list has other members: **"לעדכן בוואטסאפ"** (`.btn-wa`), which reopens 08's sheet in its finisher variant. Always: **"ניקוי העגלה"** (`.btn`, neutral), which runs the clear-cart flow (04 confirm and undo). |
| **Someone else finished** (live session, `lastToggler` ≠ me) | **"{שם פרטי} {סיים/סיימה} את הרשימה. הזדמנות אחרונה להוסיף מוצר"** (verb from `togglerGender`; wording matches 08's title) | **"הוספת מוצר"** (`.btn-primary`), which focuses 05's add-bar input. Then **"לשלוח ל{שם פרטי} בוואטסאפ"** (`.btn-wa`), with the same link and text as 08 §6. |

- The state **renders whenever** `total > 0 && remaining === 0` outside edit mode, including after a reload, without confetti or a sheet.
- When an item is added or unchecked, it leaves using 07's leave technique (260 ms), and `doneFired` resets as today.
- The cart stays below it, expanded or collapsed as remembered. "הכול בעגלה" plus the cart is the whole screen at the checkout.

---

## 9. Edit mode in the cart

- The header shows `#cartClear` "ניקוי העגלה" (§3.2). Tapping it calls the existing `clearDoneBtn` handler with 04's confirm. The server's undo toast follows.
- Cart rows show only 02's delete tool. There is no stepper, as 02 §4 specifies.
- A cart row still unchecks on tap of its `.item-main` (02's single primary action), with the same dwell. In edit mode no flight is used: `canFly()` returns false when `editing`, because rows carry tool lines and change height.
- Entering or leaving edit mode never animates the cart. 07's edit-mode visibility changes are layout, not events.

---

## 10. Accessibility

- **`#cartLive`** (polite, atomic, visually hidden) announces only what 02's per-row `announce()` does not:
  - a batch departure of **k ≥ 2** rows: **"{k} מוצרים עברו לעגלה"**;
  - the all-done moment: **"הכול בעגלה"**;
  - remote changes are never announced, to avoid chatter.
- `#ah-cart` carries `aria-expanded` and the count in its `aria-label` (§4). The collapsed body is `inert` (07).
- **Pill:** `aria-label` per §6.2, and it is focusable only while shown.
- **Contrast:** the pill is `--on-accent` on `--accent` (5.34 / 8.64). The tile is `--accent-tint-ink` on `--accent-tint` (4.71 / 8.20). Cart row text is 02's.
- **`prefers-contrast: more`:** the pill gets `outline: 2px solid var(--ink); outline-offset: -2px`, and the cart tile gets a 1 px `--control-border` ring.

---

## 11. Reduced motion (`prefers-reduced-motion: reduce`)

| Motion | Reduced equivalent |
|---|---|
| Dwell and batching (02) | **Kept.** It is about tap safety, not decoration. |
| Flight (§5.3) | Never used (`canFly` returns false). 02's reduced ghost fade (120 ms) and opacity enter (150 ms) apply. |
| Count bump, pill bump, pill digit roll | None. Numbers change in place. |
| Pill show/hide | Opacity only, 150 ms. No translate or scale. |
| Cart collapse/expand, section enter/leave | 07's reduced rules: opacity only, removed after a 150 ms fade. |
| Scroll to the cart, scroll to the top on all-done | `behavior: 'auto'`. |
| Confetti | Off (08). The sheet and the in-list state carry the moment. |

`REDUCED` is read once and refreshed on the media query's `change` event, as 02 does.

---

## 12. Edge cases

| Case | Behavior |
|---|---|
| Empty list | No cart, no pill, 01's empty state. |
| Items remaining, cart empty | No cart section, no pill. |
| First check of the session | The cart section enters (§3.4). If its rect is in the band, the row flies into it. Otherwise the ghost fades, the pill appears and bumps. |
| Last item unchecked from the cart | The row departs to its aisle after 350 ms (02). The cart section leaves (07 technique). The pill hides. |
| 4 items checked within 2 s, cart far below | All stay in place, checked, until the thumb rests (02). Then one departure: 4 ghosts fade, siblings close the gap, the pill bumps once and the number rolls from 3 to 7. One announcement: "4 מוצרים עברו לעגלה". |
| 4 items checked, cart visible (end of trip) | One departure: 4 flights, staggered 24 ms, newest first. Siblings shift. The cart count bumps on the first landing. |
| A remote state arrives mid-flight | `finish()` all flights, then a new `flip()` (§5.3). No jump. |
| Partner checks items above my viewport | 02's hold (1400 ms) plus scroll compensation. The cart count and pill update on departure. |
| Legacy item, done, no `doneAt` | It sorts after all timestamped rows (D2). Uncheck and recheck gives it a timestamp. |
| Legacy client toggles (`catIndex/itemIndex`) | The server stamps `doneAt` the same way, and the change arrives as a remote flip. |
| Cart has 150 rows | No virtualization. 07's `content-visibility: auto` on the card and 02's "skip off-screen FLIP" keep it cheap. Collapse is the user's tool. |
| Undo of "ניקוי העגלה" restores 12 rows | The cart section enters, and rows appear without per-row animation (no First rects, out of band). The count bumps once. |
| List switch | 02 clears the hold set, the cart rebuilds without enter animations (`cartRendered = false`), and the pill re-evaluates. The collapse state carries over (per device). |
| Offline, read-only | Rows are disabled (02). The cart shows the cached state. The pill still works; it only navigates. |
| A sheet opens while the pill is visible | The pill hides (`html.sheet-open`) and returns when the sheet closes. |

---

## 13. Implementation checklist

1. Normalizer: keep `doneAt` and the category's `aisle` (§2).
2. `renderCart()` (§3.4), with the §3.1 markup on 07's `.aisle` classes, the §3.2 CSS, and `cartOrder`.
3. Collapse with `shop_cart_open`, default open, no animation on first paint, and scroll-into-view after expanding at the bottom (§3.3).
4. Inside 02's `flip()`: reorder the steps per §5.1. Add `canFly()` and `fly()` (§5.2–5.3), `liveFlights` with `finish()` on re-flip and on scroll, and keyboard focus handling (§5.4).
5. `afterDepart(delta)`: bumps and numbers (§6.1), the progress-line hook (§7), and `checkAllDone()` (§8.1).
6. Pill (§6.2): IntersectionObserver, `data-hidden` transitions, digit roll, tap behavior, `--toast-offset`.
7. `HOLD_LAST = 350` for a local check that empties the list (§8.1). Then the all-done timeline (§8.2), opening 08's sheet at about 700 ms, and the in-list state with branch actions (§8.3).
8. Edit-mode cart header action (§9). `#cartLive` messages (§10). The reduced-motion table (§11).
9. **Real-phone checks:**
   - check 4 items fast with the cart far below, and confirm one batched departure plus one pill bump;
   - check the last item on a short list, and confirm the flight lands in the cart, then the sheet opens at about 0.7 s;
   - uncheck from the cart while the aisle is visible, and confirm the item flies back up with the landing tint;
   - momentum-scroll during a departure, and confirm the flights finish instantly with no drifting clones and no momentum kill.
