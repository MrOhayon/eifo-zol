# 07 — מחלקות (Category sections)

Designer 07. Facet: aisle sections — headers, remaining count, per-aisle collapse, aisle ordering, empty/hidden behavior, edit mode (rename/delete), the "סדר לפי מחלקות" action with undo, and the visual rhythm of long (50+) lists.

Built on `apple-design` (response on press, interruptible motion, spatial consistency, materials, restraint), `emil-design-eng` (animation decision framework, custom curves, sub-300ms UI, keyed transitions over keyframes) and `mobile-native` (tap highlight, `:active` feedback, hover gating, `touch-action`, `user-select`).

Primary context: one thumb, phone, supermarket aisle, bad light, moving fast. Every decision below is judged against that.

Out of scope here (other facets own them, this spec only states the seams): the item row internals and the check animation, the "בעגלה" cart section, the app bar and toolbar layout, global tokens/typography, the classifier itself.

---

## 1. Principles for this facet

1. **The section is the aisle.** One section per aisle, in walking order. A shopper reads the list top to bottom as they walk the store.
2. **Only what's left is shown.** Header count = remaining items. A section with nothing left disappears (normal mode). Checked items live in "בעגלה" (other facet).
3. **Big, calm headers.** Readable at arm's length in bad light: 17px semibold name, emoji tile, a count pill. No colored bands, no per-aisle colors (24 hues = noise; the emoji carries the color).
4. **Motion only where it explains.** Collapse/expand, a section leaving when it empties, and the re-sort move. Nothing animates on every count change.
5. **Undo, not confirm,** for re-sort. Confirm only for deleting a category that still has items (existing v2 behavior), which also gets the server undo.

---

## 2. Data and ordering (what the renderer must compute)

### 2.1 Aisle table (fixed taxonomy)

Use the shared `AISLES` table if the classifier work already defines one in `index.html`. If not, this is the table (keep it the single source):

```js
const AISLES = [
  ['produce_veg','ירקות','🥬'], ['produce_fruit','פירות','🍎'], ['dried_nuts','פירות יבשים ואגוזים','🥜'],
  ['bakery','לחם ומאפים','🍞'], ['deli_salads','מעדנייה וסלטים','🥙'], ['dairy_eggs','מוצרי חלב וביצים','🥛'],
  ['meat','בשר ועוף','🍗'], ['fish','דגים','🐟'], ['frozen','קפואים','🧊'],
  ['dry_goods','פסטה, אורז וקטניות','🍝'], ['canned','שימורים','🥫'], ['baking','מוצרי אפייה','🧁'],
  ['sauces_spices','שמנים, רטבים ותבלינים','🧂'], ['breakfast_spreads','דגני בוקר וממרחים','🥣'],
  ['snacks_sweets','חטיפים וממתקים','🍫'], ['coffee_tea','קפה ותה','☕'], ['drinks','משקאות','🥤'],
  ['baby','תינוקות','👶'], ['cleaning','ניקיון וכביסה','🧽'], ['paper_disposable','נייר וחד-פעמי','🧻'],
  ['hygiene','פארם וטיפוח','🧴'], ['home','לבית ולמטבח','🏠'], ['pets','חיות מחמד','🐾'], ['other','שונות','🛒'],
].map(([id, he, emoji], i) => ({ id, he, emoji, order: i + 1 }));
const AISLE_BY_ID = Object.fromEntries(AISLES.map(a => [a.id, a]));
const AISLE_BY_NAME = Object.fromEntries(AISLES.map(a => [a.he, a.id]));
const LEGACY_AISLE = { 'ירקות':'produce_veg', 'פירות':'produce_fruit', 'מוצרי חלב':'dairy_eggs',
  'משקאות חלבון':'dairy_eggs', 'מקפיא':'frozen', 'חומרי ניקוי':'cleaning', 'נלווים':'other' };
const CUSTOM_ORDER = 23.5;   // after pets (23), before other (24)
const CUSTOM_EMOJI = '🏷️';  // custom categories; never 🛒 (that is "שונות")
```

### 2.2 Resolving a stored category to an aisle

```js
// cat = { id, name, items, aisle? }  — `aisle` is the new optional field (see §8); old data has only name
function aisleOf(cat) {
  if (cat.aisle && AISLE_BY_ID[cat.aisle]) return cat.aisle;
  return AISLE_BY_NAME[cat.name] || LEGACY_AISLE[cat.name] || null;   // null = custom category
}
function sectionKey(cat) { return 'c:' + cat.id; }       // DOM key and collapse key (stable across renames)
function sortKey(cat, storedIndex) {
  const a = aisleOf(cat);
  return [a ? AISLE_BY_ID[a].order : CUSTOM_ORDER, storedIndex];
}
```

- Sections are **one per stored category** (never merged at render time; edit actions must target a real `catId`). Two stored categories that map to the same aisle (e.g. legacy "מוצרי חלב" + "משקאות חלבון") render adjacent, tie-broken by stored index. The re-sort action (§6) merges them.
- Display name = `cat.name` as stored (a renamed taxonomy aisle keeps its `aisle` id, its emoji and its position).
- Emoji = `AISLE_BY_ID[aisleOf(cat)].emoji`, or `CUSTOM_EMOJI` for custom.
- Items inside a section keep stored (insertion) order. No manual drag-reorder of sections or items (deliberately not built).

### 2.3 Visibility rules

| Situation | Normal mode | Edit mode |
|---|---|---|
| Category has remaining (unchecked) items | Shown | Shown |
| Category has items, all checked | **Hidden** (animates away, §5.3) | Shown, count `0`, body line "כל המוצרים כאן כבר בעגלה" |
| Category has no items at all | Hidden | Shown with empty card (§4.4) |
| Collapsed by the user | Header only + peek line | Same, except empty categories always render expanded |

Header count = `items.filter(i => !i.done).length`.

---

## 3. Tokens

These are component tokens. If the global token spec (another designer's file) defines the same roles, map to those names; the values below are the fallback and are tuned for this facet. Theme switching stays on `html[data-theme="dark"]` (existing mechanism).

```css
:root {
  /* color — light */
  --bg: #f2f3f0;
  --bg-glass: rgba(242, 243, 240, 0.82);
  --surface: #ffffff;
  --ink: #111511;
  --ink-2: #5b615d;            /* secondary text, 6.4:1 on #fff */
  --ink-3: #868c88;            /* tertiary / peek, 3.6:1 — only for non-essential text */
  --hairline: rgba(17, 21, 17, 0.10);
  --hairline-strong: rgba(17, 21, 17, 0.18);
  --fill: rgba(116, 126, 118, 0.12);
  --fill-pressed: rgba(116, 126, 118, 0.20);
  --accent: #1baf7a;
  --accent-ink: #0f7a54;       /* accent as text on light, 5.6:1 */
  --accent-wash: rgba(27, 175, 122, 0.14);
  --danger: #d6342c;

  /* geometry */
  --appbar-h: 56px;            /* set by the app bar owner; sticky offset for aisle heads */
  --aisle-gap: 20px;           /* space between sections */
  --aisle-head-min: 52px;
  --aisle-tile: 32px;
  --row-min: 52px;             /* item row height (row owner), used for rhythm + intrinsic size */
  --row-inset: 52px;           /* separator starts after the check circle */
  --radius-card: 16px;
  --radius-head: 12px;

  /* motion */
  --ease-out: cubic-bezier(0.23, 1, 0.32, 1);
  --ease-in-out: cubic-bezier(0.77, 0, 0.175, 1);
  --ease-drawer: cubic-bezier(0.32, 0.72, 0, 1);
  --dur-press-out: 200ms;      /* highlight fade after release; press-in is 0ms */
  --dur-chevron: 220ms;
  --dur-expand: 300ms;
  --dur-collapse: 220ms;       /* exit faster than enter */
  --dur-section-leave: 260ms;
  --dur-section-enter: 280ms;
  --dur-flip: 320ms;
}
html[data-theme="dark"] {
  --bg: #0e100f;
  --bg-glass: rgba(14, 16, 15, 0.78);
  --surface: #1b1e1c;
  --ink: #f1f3f1;
  --ink-2: #a6ada8;
  --ink-3: #7d847f;
  --hairline: rgba(255, 255, 255, 0.09);
  --hairline-strong: rgba(255, 255, 255, 0.18);
  --fill: rgba(150, 160, 152, 0.16);
  --fill-pressed: rgba(150, 160, 152, 0.26);
  --accent: #2ec98f;
  --accent-ink: #4ad8a0;
  --accent-wash: rgba(46, 201, 143, 0.16);
  --danger: #ff6b61;
}
```

Emoji font stack (system, nothing downloaded): `"Apple Color Emoji","Segoe UI Emoji","Noto Color Emoji",sans-serif` on `.aisle-tile`.

---

## 4. DOM and CSS

### 4.1 Structure

```html
<div id="list" class="aisles">              <!-- existing #list container -->
  <!-- optional regroup suggestion card (§6.2) renders first -->
  <section class="aisle" data-key="c:k3f9a1" data-aisle="produce_veg" aria-labelledby="ah-k3f9a1">
    <div class="aisle-inner">                 <!-- wrapper used only by the leave/enter animation -->
      <div class="aisle-head">
        <h2 class="aisle-h">
          <button class="aisle-btn" id="ah-k3f9a1" type="button"
                  aria-expanded="true" aria-controls="ab-k3f9a1"
                  aria-label="ירקות, 7 מוצרים נותרו">
            <span class="aisle-tile" aria-hidden="true">🥬</span>
            <span class="aisle-txt">
              <bdi class="aisle-name">ירקות</bdi>
              <span class="aisle-peek" aria-hidden="true">
                <span class="peek-names">מלפפון · עגבנייה · בצל</span><span class="peek-more"> ועוד 4</span>
              </span>
            </span>
            <span class="aisle-count" aria-hidden="true">7</span>
            <svg class="aisle-chev" viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
              <path d="M6 9l6 6 6-6" fill="none" stroke="currentColor" stroke-width="2.4"
                    stroke-linecap="round" stroke-linejoin="round"/>
            </svg>
          </button>
        </h2>
        <!-- edit mode only -->
        <div class="aisle-tools">
          <button class="icon-btn" type="button" data-act="rename" aria-label="שינוי שם המחלקה ירקות">
            <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path d="M4 20h4L19 9l-4-4L4 16v4z M13.5 6.5l4 4" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/></svg>
          </button>
          <button class="icon-btn icon-btn--danger" type="button" data-act="delete" aria-label="מחיקת המחלקה ירקות">
            <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v6M14 11v6" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/></svg>
          </button>
        </div>
      </div>
      <div class="aisle-body" id="ab-k3f9a1" role="region" aria-labelledby="ah-k3f9a1">
        <div class="aisle-clip">
          <ul class="aisle-card" role="list" style="--n:7">
            <!-- item rows (row owner), each <li class="item" data-item-id="..."> -->
          </ul>
          <!-- edit mode: existing add-row, restyled by the row/forms owner -->
        </div>
      </div>
    </div>
  </section>
  ...
  <!-- "בעגלה" cart section (other facet) always renders last -->
</div>
```

Notes:
- `data-key` = `c:<catId>` — never the index, never the name (renames must not reset collapse or break transitions).
- `<bdi>` around the name: user-made category names may contain Latin or digits ("Costco", "7 שקלים").
- The tools are a sibling of the `<h2>`, not inside it (buttons inside a heading button are invalid).

### 4.2 Section and header CSS

```css
.aisles { padding-block-end: 8px; }

.aisle { margin-block-end: var(--aisle-gap); }

.aisle-head {
  position: sticky;
  top: calc(var(--appbar-h) - 1px);       /* -1px lets the IntersectionObserver detect "stuck" */
  z-index: 2;
  display: flex;
  align-items: center;
  gap: 4px;
  margin-inline: -8px;                    /* bleed so the glass covers card edges while stuck */
  padding: 4px 8px;
  background: transparent;
  transition: background-color 160ms var(--ease-out), box-shadow 160ms var(--ease-out);
}
.aisle-head.is-stuck {
  background: var(--bg-glass);
  -webkit-backdrop-filter: blur(18px) saturate(170%);
  backdrop-filter: blur(18px) saturate(170%);
  box-shadow: 0 1px 0 var(--hairline);
}

.aisle-h { margin: 0; flex: 1; min-width: 0; font: inherit; }

.aisle-btn {
  all: unset;                             /* then rebuild: */
  box-sizing: border-box;
  display: flex;
  align-items: center;
  gap: 12px;
  width: 100%;
  min-height: var(--aisle-head-min);
  padding: 8px 8px;
  border-radius: var(--radius-head);
  cursor: pointer;
  color: var(--ink);
  text-align: start;
  touch-action: manipulation;
  -webkit-user-select: none;
  user-select: none;
  -webkit-touch-callout: none;
  transition: background-color var(--dur-press-out) var(--ease-out);
}
.aisle-btn:active { background: var(--fill-pressed); transition-duration: 0ms; } /* instant on press */
@media (hover: hover) and (pointer: fine) {
  .aisle-btn:hover { background: var(--fill); }
}
.aisle-btn:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }

.aisle-tile {
  flex: none;
  width: var(--aisle-tile);
  height: var(--aisle-tile);
  border-radius: 9px;
  background: var(--fill);
  display: grid;
  place-items: center;
  font-size: 19px;
  line-height: 1;
  font-family: "Apple Color Emoji", "Segoe UI Emoji", "Noto Color Emoji", sans-serif;
}

.aisle-txt { flex: 1; min-width: 0; display: flex; flex-direction: column; }
.aisle-name {
  font-size: 17px;
  line-height: 22px;
  font-weight: 650;                       /* 600 if the font has no variable weight */
  letter-spacing: 0;                      /* Hebrew: no tracking tweaks */
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.aisle-peek {
  display: none;                          /* only when collapsed */
  font-size: 13px;
  line-height: 18px;
  color: var(--ink-3);
  white-space: nowrap;
  min-width: 0;
}
.aisle-peek .peek-names { overflow: hidden; text-overflow: ellipsis; min-width: 0; }
.aisle-peek .peek-more { flex: none; }
.aisle[data-collapsed] .aisle-peek { display: flex; animation: peek-in 180ms var(--ease-out) 60ms both; }
@keyframes peek-in { from { opacity: 0; } to { opacity: 1; } }

.aisle-count {
  flex: none;
  min-width: 28px;
  height: 26px;
  padding: 0 9px;
  border-radius: 13px;
  background: var(--fill);
  color: var(--ink-2);
  font-size: 15px;
  line-height: 26px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  text-align: center;
  unicode-bidi: isolate;
}

.aisle-chev {
  flex: none;
  color: var(--ink-3);
  transition: transform var(--dur-chevron) var(--ease-out);
}
/* expanded: points down. collapsed: points to the inline-end (left in RTL, right in LTR) */
.aisle[data-collapsed] .aisle-chev { transform: rotate(-90deg); }
[dir="rtl"] .aisle[data-collapsed] .aisle-chev { transform: rotate(90deg); }
```

RTL read order of the header (right to left): emoji tile → name (+peek) → count pill → chevron at the far left. That is the iOS trailing disclosure position in Hebrew.

### 4.3 Body, collapse and the card

```css
.aisle-body {
  display: grid;
  grid-template-rows: 1fr;
  opacity: 1;
  transition:
    grid-template-rows var(--dur-expand) var(--ease-drawer),
    opacity 200ms var(--ease-out);
}
.aisle[data-collapsed] .aisle-body {
  grid-template-rows: 0fr;
  opacity: 0;
  transition:
    grid-template-rows var(--dur-collapse) var(--ease-out),
    opacity 140ms var(--ease-out);
}
.aisle-clip { min-height: 0; overflow: hidden; padding-block-start: 4px; }

.aisle-card {
  list-style: none;
  margin: 0;
  padding: 0;
  background: var(--surface);
  border-radius: var(--radius-card);
  box-shadow: 0 0 0 1px var(--hairline);  /* hairline as shadow: no layout, crisp on retina */
  overflow: hidden;                        /* rounds the row press highlight */
  content-visibility: auto;                /* long lists: skip offscreen rendering */
  contain-intrinsic-size: auto calc(var(--n, 4) * var(--row-min));
}
html[data-theme="dark"] .aisle-card { box-shadow: none; } /* surface vs bg contrast is enough */

/* rhythm hook for the row owner: inset separators, none after the last row
   (replaces the current `.item { border-bottom }`) */
.aisle-card > .item:not(:last-child)::after {
  content: "";
  position: absolute;
  inset-inline-start: var(--row-inset);
  inset-inline-end: 0;
  bottom: 0;
  height: 1px;
  background: var(--hairline);
}
/* rows need position: relative (row owner) */
```

JS toggle (also set `inert` so collapsed rows leave the tab order and the accessibility tree):

```js
function setCollapsed(sec, collapsed) {
  sec.toggleAttribute('data-collapsed', collapsed);
  sec.querySelector('.aisle-btn').setAttribute('aria-expanded', String(!collapsed));
  sec.querySelector('.aisle-body').inert = collapsed;
  updateHeadLabel(sec);
}
```

Collapse is a plain CSS transition on an attribute, so a fast double tap reverses smoothly from the current height (interruptible; never use keyframes here). The whole header row is the hit target (not only the chevron).

### 4.4 Edit mode additions

```css
.aisle-tools { display: none; flex: none; gap: 2px; }
.editing .aisle-tools { display: flex; }

.icon-btn {
  all: unset;
  box-sizing: border-box;
  width: 44px; height: 44px;
  display: grid; place-items: center;
  border-radius: 12px;
  color: var(--ink-2);
  cursor: pointer;
  touch-action: manipulation;
  -webkit-user-select: none; user-select: none;
  transition: background-color var(--dur-press-out) var(--ease-out), transform 120ms var(--ease-out);
}
.icon-btn:active { background: var(--fill-pressed); transform: scale(0.94); transition-duration: 0ms; }
.icon-btn--danger { color: var(--danger); }
.icon-btn:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
@media (hover: hover) and (pointer: fine) { .icon-btn:hover { background: var(--fill); } }

/* empty category (edit mode only) */
.aisle-card--empty {
  background: transparent;
  box-shadow: none;
  border: 1.5px dashed var(--hairline-strong);
  padding: 14px 16px;
  color: var(--ink-3);
  font-size: 15px;
  text-align: center;
}
```

In edit mode the header row is: `[aisle button (tile, name, count, chevron)] [rename] [delete]`. Rename/delete sit between the count and the screen edge on the left in RTL; the chevron stays inside the button so collapse still works.

---

## 5. States and behavior

### 5.1 Header states

| State | Visual |
|---|---|
| Default | Transparent background, tile + name + count + chevron down |
| Pressed (`:active`) | `--fill-pressed` background immediately (0ms), fades back in 200ms after release |
| Hover (fine pointer only) | `--fill` background |
| Focus-visible | 2px accent outline, 2px offset, 12px radius |
| Collapsed | Chevron rotates to inline-end; peek line appears under the name; body height → 0 |
| Stuck (scrolled under app bar) | Glass background + 1px hairline shadow below |
| Leaving (last item checked) | Whole section fades + height → 0 (§5.3) |
| Disabled | Not used. Headers are never disabled |
| Loading (no state yet, cache empty) | 3 skeleton sections (§5.6) |
| Error | None at header level; actions report via toast |

Peek line (collapsed only): first 3 remaining item names in stored order joined with ` · `, single line, ellipsis on the names part; `peek-more` = ` ועוד N` (N = remaining − 3; N = 1 → ` ועוד אחד`). Not shown if remaining = 0.

Accessible label on `.aisle-btn` (expanded/collapsed is announced by `aria-expanded`):
- n = 1: `"<שם>, מוצר אחד נותר"`
- n > 1: `"<שם>, <n> מוצרים נותרו"`
- n = 0 (edit mode): `"<שם>, אין מוצרים שנותרו"`

### 5.2 Collapse persistence

- Per device, per list: `localStorage['shop_collapsed']` = `{ "<listId>": ["c:<catId>", ...] }`, read/written only through the existing `store` wrapper (try/catch). Prune keys of categories that no longer exist when writing.
- Default: expanded.
- Smart-add / paste by **this user** into a collapsed aisle expands that aisle (they should see the item land). Items added by others do not change collapse; the count updates.
- Edit mode does not override collapse, except empty categories render expanded (otherwise the add-row is unreachable).
- Collapse state survives the section hiding and reappearing.

### 5.3 A section empties (all items checked) and comes back

Checking the last remaining item of an aisle: the row leaves toward the cart (row/cart facet's move animation), and **in the same frame** the section starts leaving:

```css
.aisle { display: grid; grid-template-rows: 1fr; }
.aisle > .aisle-inner { min-height: 0; }
.aisle.is-leaving, .aisle.is-entering {
  grid-template-rows: 0fr;
  opacity: 0;
  margin-block-end: 0;
}
.aisle.is-leaving > .aisle-inner, .aisle.is-entering > .aisle-inner { overflow: clip; }
.aisle {
  transition:
    grid-template-rows var(--dur-section-leave) var(--ease-in-out),
    margin-block-end var(--dur-section-leave) var(--ease-in-out),
    opacity 180ms var(--ease-out);
}
```

- `overflow: clip` is added **only** during the animation. A permanent `overflow: hidden` on an ancestor would break the sticky header.
- Leave: add `.is-leaving`; on `transitionend` for `grid-template-rows` (fallback timer 320ms) re-check `remaining === 0`; only then remove the node. If an item came back in the meantime (unchecked from the cart), just remove `.is-leaving`: the transition reverses from the current height. Never queue.
- Enter (an item returns to an aisle that was hidden, or a new aisle gets its first item): insert the node with `.is-entering`, force a style read (`sec.offsetHeight`), then remove the class in the next `requestAnimationFrame`, using `--dur-section-enter` with `--ease-drawer`.
- Scroll anchoring: leave `overflow-anchor` at its default, so sections collapsing above the viewport don't yank the view.
- Mis-tap guard (coordinate with the row owner): while any section is leaving, rows below shift up under the thumb. Ignore `pointerdown` on `.item` rows whose `getBoundingClientRect().top` changed by > 8px in the last 250ms (cheap: set `data-moved-at` during FLIP/leave and compare `performance.now()`). This prevents checking the wrong product when checking fast.

### 5.4 Keyed rendering (required for any of this to animate)

The current `render()` rebuilds `#list` with `innerHTML`, which kills every transition and the collapse state. Sections must be reconciled by key:

```js
const sectionEls = new Map();            // key → <section>
function renderAisles(visibleCats) {     // already filtered (§2.3) and sorted (§2.2)
  let prev = null;
  const seen = new Set();
  for (const cat of visibleCats) {
    const key = sectionKey(cat);
    seen.add(key);
    let sec = sectionEls.get(key);
    const isNew = !sec;
    if (isNew) { sec = buildSection(cat); sectionEls.set(key, sec); }
    updateSection(sec, cat);             // name, emoji, count, peek, aria-label, tools, rows (keyed by item id)
    const want = prev ? prev.nextSibling : listEl.firstChild;
    if (want !== sec) listEl.insertBefore(sec, want);   // move only when order changed
    if (isNew && hasRenderedOnce) playEnter(sec);
    sec.classList.remove('is-leaving');
    prev = sec;
  }
  for (const [key, sec] of sectionEls) if (!seen.has(key)) playLeave(sec, () => sectionEls.delete(key));
  // cart section (other facet) is appended after the loop
}
```

First render after load or list switch: no enter animations (`hasRenderedOnce = false` until after the first paint).

### 5.5 Sticky detection

One `IntersectionObserver` for all heads; cheap enough for 24 sections:

```js
const stuckIO = new IntersectionObserver(entries => {
  for (const e of entries) e.target.classList.toggle('is-stuck',
    e.intersectionRatio < 1 && e.boundingClientRect.top < e.rootBounds.top + 2);
}, { threshold: [1], rootMargin: `-${appbarHeight}px 0px 0px 0px` });
```

Recreate the observer if `--appbar-h` changes. The glass is applied only while stuck, so only one header pays for `backdrop-filter` at a time.

### 5.6 Loading and empty

- **Loading** (logged in, no cache, waiting for `init`): 3 skeleton sections. Head: 32px tile + 120px bar (12px tall, radius 6px), all `--fill`. Card: 3 rows of 52px with a 60%-width bar. Pulse `opacity 1 → 0.55` 1.2s `ease-in-out` infinite alternate; reduced motion: static. Replace without animation when state arrives.
- **Whole list empty:** owned by the empty-state facet. This facet renders no sections.
- **Everything checked:** all sections have left; only "בעגלה" remains. Done celebration is the existing flow.

### 5.7 Long lists (50+ items): rhythm

- Row 52px min (17px item text), header 52px, 20px between sections. On a 390×844 phone that is ~11 rows per screen with headers, so an aisle of 6–8 items fits in one view.
- Separators inset to the text (52px from the inline-start), never under the check circle; no separator above the first or below the last row. The card edge does that job.
- Sections, not zebra stripes or dividers, carry the grouping. No section footers.
- Sticky header: while deep inside "מוצרי חלב וביצים" (12 items) the shopper always sees which aisle the visible rows belong to. Each header is pushed off by the next one (sticky is bounded by its own `<section>`), which is the iOS behavior.
- `content-visibility: auto` on each card keeps 100+ items smooth on older phones. `contain-intrinsic-size` uses `--n` (set inline from the remaining-row count) so the scrollbar doesn't jump.
- Optional (P2, build after everything else): **aisle overview rail** at the top of the list, not sticky, shown only when ≥ 5 visible aisles and ≥ 20 remaining items. Horizontal `scroll-snap-type: x proximity` row of chips `🥬 3`, `🥛 5`… (chip: 36px high, radius 18px, `--fill`, 15px 600 tabular). Tap → `window.scrollTo({ top: sectionTop − appbarHeight, behavior: reduced ? 'auto' : 'smooth' })` and expand the target if collapsed. `aria-label` per chip: `"קפיצה ל<שם>, <n> נותרו"`. It doubles as a glanceable "what's left, by aisle" summary.

---

## 6. "סדר לפי מחלקות" (re-sort into aisles) with undo

### 6.1 What it does

One tap moves every item that is not in its aisle into the right aisle, merges legacy categories into the canonical ones, and stores the categories in walking order. Applies to checked items too (so they come back to the right aisle when unchecked).

Per item (client computes, using the classifier facet's `classify(name) → aisleId`):

```js
function regroupPlan(state) {
  const moves = [];
  for (const cat of state) {
    const cur = aisleOf(cat);
    if (cur === null) continue;                          // custom category: user's choice, never touched
    for (const it of cat.items) {
      let target = classify(it.name);
      if (target === 'other' && cur !== 'other') target = cur;   // classifier unsure → keep current aisle
      const canonical = AISLE_BY_ID[target].he;
      // move when the aisle differs, or when the category is a legacy/renamed name for that aisle
      // (a user-renamed taxonomy category that has `cat.aisle === target` is NOT moved)
      if (target !== cur || (!cat.aisle && cat.name !== canonical)) {
        moves.push({ itemId: it.id, aisle: target, catName: canonical });
      }
    }
  }
  return moves;
}
```

- Nothing to move → no request; toast `הכול כבר מסודר לפי מחלקות ✓`.
- No confirmation dialog: the result is fully undoable and visible (agency + forgiveness).

### 6.2 Entry points

1. **Edit-mode toolbar button** (always present in edit mode). Label `סדר לפי מחלקות`, leading icon: three horizontal lines of decreasing length (SVG, 20px, `currentColor`).
2. **Suggestion card** at the top of the list (normal and edit mode) when `moves.length >= 3` **or** any category with items has a legacy name (`LEGACY_AISLE` key that is not also a taxonomy name, e.g. "נלווים", "מקפיא", "מוצרי חלב"):

```html
<div class="regroup-card" role="region" aria-label="הצעה לסידור הרשימה">
  <span class="rg-icon" aria-hidden="true">🗂️</span>
  <div class="rg-txt">
    <div class="rg-title">אפשר לסדר את הרשימה לפי המחלקות בסופר</div>
    <div class="rg-sub">7 מוצרים יעברו למחלקה המתאימה</div>
  </div>
  <div class="rg-actions">
    <button class="btn btn-primary rg-go" type="button">סדר עכשיו</button>
    <button class="btn-text rg-later" type="button">לא עכשיו</button>
  </div>
</div>
```

```css
.regroup-card {
  display: grid;
  grid-template-columns: auto 1fr;
  gap: 4px 12px;
  align-items: center;
  padding: 14px 16px;
  margin-block-end: var(--aisle-gap);
  background: var(--accent-wash);
  border-radius: var(--radius-card);
}
.rg-icon { font-size: 22px; line-height: 1; }
.rg-title { font-size: 16px; line-height: 21px; font-weight: 650; color: var(--ink); }
.rg-sub { font-size: 14px; line-height: 19px; color: var(--ink-2); }
.rg-actions { grid-column: 1 / -1; display: flex; gap: 8px; margin-block-start: 8px; }
.rg-actions .rg-go { flex: 1; }
.btn-text {
  all: unset; box-sizing: border-box; min-height: 44px; padding: 0 14px;
  border-radius: 12px; color: var(--accent-ink); font-weight: 600; font-size: 15px;
  cursor: pointer; touch-action: manipulation; user-select: none; -webkit-user-select: none;
}
.btn-text:active { background: var(--fill-pressed); }
```

Sub-line copy: `מוצר אחד יעבור למחלקה המתאימה` (n = 1) / `<n> מוצרים יעברו למחלקה המתאימה`; legacy-only case (n = 0 moves but legacy names): `נאחד את הקטגוריות הישנות למחלקות של הסופר`.

"לא עכשיו" snoozes per list: `localStorage['shop_regroup_snooze'] = { "<listId>": <moves.length at dismissal> }`. The card returns only when the count grows past that number. The card enters/leaves with the same `.is-entering`/`.is-leaving` grid technique as sections (§5.3).

### 6.3 States of the action

| State | Behavior |
|---|---|
| Default | Button/card enabled |
| Offline (`ws` not open) | `aria-disabled="true"`, opacity .45; tap → toast `צריך חיבור לאינטרנט כדי לסדר` |
| Pending (sent, waiting for the `state` broadcast) | Button text `מסדר…`, disabled, max 4s. Timeout → toast `לא הצלחנו לסדר, נסו שוב` and restore |
| Nothing to move | Toast `הכול כבר מסודר לפי מחלקות ✓`, no request |
| Success, initiator | FLIP move (§6.4) + toast from `undoable`: `סודרו 7 מוצרים ב-4 מחלקות` with action `ביטול` (6s) |
| Success, other members | Same FLIP + toast `<שם פרטי> סידר את הרשימה לפי מחלקות` / `<שם פרטי> סידרה את הרשימה לפי מחלקות` (by the actor's gender) |
| Undo | Server restores snapshot; same FLIP plays back; toast `הסידור בוטל` |
| Undo failed | Existing toast `אי אפשר לבטל — הרשימה השתנתה מאז` |

Toast counts: initiator keeps `{moved: moves.length, aisles: new Set(moves.map(m => m.aisle)).size}` from the request and uses it when `undoable` with label `regroup` arrives. Singulars: `סודר מוצר אחד`, `ב-מחלקה אחת` → write as `סודר מוצר אחד למחלקה אחת` / `סודרו <n> מוצרים למחלקה אחת` / `סודרו <n> מוצרים ב-<k> מחלקות`.

### 6.4 The move animation (FLIP)

Purpose: explanation. The shopper must see where things went, otherwise a re-sorted list feels like a different list.

1. Before applying the new state: `first = Map(itemId → rect)` for every visible `.item[data-item-id]`, plus `firstHead = Map(key → rect)` for headers.
2. Apply the state via keyed render (§5.4).
3. For each item in `first` that is still rendered: `dx/dy = first − last`. Skip rows where both rects are outside the viewport (no point animating offscreen rows; it also caps work for 100+ items).
4. Play with WAAPI (compositor, interruptible via `.cancel()` if another regroup/undo arrives):

```js
row.animate(
  [{ transform: `translate(${dx}px, ${dy}px)` }, { transform: 'none' }],
  { duration: 320, easing: 'cubic-bezier(0.77, 0, 0.175, 1)' }   // on-screen movement → ease-in-out
);
```

5. Moved rows (ids in `moves`, or every row whose category changed when the update came from another user/undo) get a highlight: `background: var(--accent-wash)` fading to transparent over 900ms `ease-out`, starting at 200ms. This is what tells the shopper "these moved".
6. New section headers fade in (`opacity 0 → 1`, 200ms `--ease-out`); emptied legacy sections use the normal leave (§5.3).
7. Raise `z-index: 1` on moving rows (they cross section boundaries); rows have `position: relative` already.

Trigger only on `state` messages with `op: 'regroup'` or `op: 'undo'` (see §8), not on every state update, so normal syncing stays calm.

---

## 7. Rename and delete (edit mode)

### Rename
- Opens the existing prompt modal (restyled by the modal owner). Title `שינוי שם המחלקה`, input prefilled with the current name, `maxlength="40"`, `enterkeyhint="done"`, 16px font. OK `שמירה`, cancel `ביטול`.
- OK disabled while the trimmed value is empty or unchanged.
- Duplicate name (another category already has it): inline error under the input, `--danger`, 13px: `כבר יש מחלקה בשם הזה`. Don't close the modal, don't send.
- Renaming a taxonomy category keeps its `aisle` id (position, emoji, and future auto-placement stay). The server should set `cat.aisle` when it is missing before applying the rename (§8), so the mapping isn't lost when a legacy name changes.
- No undo for rename (it's trivially reversible by renaming again).

### Delete
- Category with items: existing confirm. Title `למחוק את "<שם>"?`. Text: n = 1 → `המחלקה והמוצר שבה יימחקו מהרשימה אצל כל המשתתפים.`; n > 1 → `המחלקה ו-<n> המוצרים שבה יימחקו מהרשימה אצל כל המשתתפים.` OK button `מחיקה` (danger), cancel `ביטול`.
- Empty category: deleted immediately, no confirm.
- Both: section leaves (§5.3); the server's `undoable('cat')` toast `המחלקה נמחקה` + `ביטול` (rename the existing label from "הקטגוריה נמחקה" for consistency with the word "מחלקה").

### Add category (toolbar "➕ מחלקה", existing `addCat`)
With a fixed taxonomy, a blank-name prompt is mostly a dead end. The prompt modal gets a chip grid above the input: every taxonomy aisle **not currently present** (emoji + name chips, 40px high, wrap), and below it the free-text field labeled `או שם משלכם`. Tapping a chip sends `addCat` with the canonical name (and `aisle` id, §8) and closes. Free text creates a custom category. The new section enters (§5.3) and, being empty, is visible only in edit mode. Toast: `המחלקה "<שם>" נוספה`.

### Microcopy: "קטגוריה" → "מחלקה"
User-facing text in this facet says **מחלקה** (what the shopper calls an aisle/department in an Israeli supermarket). Toolbar `➕ קטגוריה` → `➕ מחלקה`. Existing toast `כבר יש קטגוריה בשם הזה` → `כבר יש מחלקה בשם הזה`.

---

## 8. Contract with server/dev agents

Needed for this facet (proposed; the server owner decides the final shape, the UI only depends on these fields):

1. **`cat.aisle`** (optional string, taxonomy id) on stored categories. Old clients and the v1 server ignore it (SPEC §8 compatibility). `catByName(L, name, aisle)` sets it when creating a canonical category; `addCat` accepts optional `aisle`; `renameCat` fills `aisle` from the legacy/taxonomy name map before renaming if it was missing.
2. **WS `regroup`**: `{ type: 'regroup', moves: [{ itemId, aisle, catName }] }` (cap 500).
   Server: `snapshot(lid, phone, 'regroup')`; for each move, find the item by id, splice it out of its category and push **the same object** (keeps `id`, `done`, `doneAt`, `qty`, `img`) into `catByName(L, catName)` (set `aisle`); then delete categories that became empty **and** have an aisle/legacy name (never empty custom categories); then stable-sort `L.items` by aisle order (custom at 23.5, by previous index) so legacy clients also see walking order; then broadcast `{ type:'state', listId, state, op:'regroup', by, byName, byGender }` and `undoable('regroup')`.
3. **`undo`** broadcast adds `op: 'undo'` so clients can play the FLIP back.
4. Client label map gains `regroup` (`סודרו … ` text built client-side, fallback `הרשימה סודרה לפי מחלקות`), and `cat` becomes `המחלקה נמחקה`.

---

## 9. Reduced motion, transparency, contrast

```css
@media (prefers-reduced-motion: reduce) {
  .aisle, .aisle-body, .aisle-chev { transition-duration: 0ms !important; }
  .aisle-body { transition: opacity 150ms ease !important; }     /* keep a gentle cross-fade */
  .aisle.is-leaving, .aisle.is-entering { transition: opacity 150ms ease !important; }
  .aisle[data-collapsed] .aisle-peek { animation: none; }
}
@media (prefers-reduced-transparency: reduce) {
  .aisle-head.is-stuck { background: var(--bg); -webkit-backdrop-filter: none; backdrop-filter: none; }
}
@media (prefers-contrast: more) {
  :root { --hairline: rgba(17, 21, 17, 0.35); --ink-3: #5b615d; }
  html[data-theme="dark"] { --hairline: rgba(255, 255, 255, 0.35); --ink-3: #c2c8c4; }
  .aisle-count { box-shadow: inset 0 0 0 1px var(--hairline); }
}
```

In JS: `const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches` → skip FLIP entirely (state just updates), keep the moved-row highlight (a color change, not motion), and use `behavior: 'auto'` for rail scrolling. Leaving sections are removed after the 150ms fade.

No haptics in this facet: collapsing and re-sorting are not moments that need them.

---

## 10. RTL checklist

- Logical properties only (`margin-inline`, `padding-inline`, `inset-inline-start`, `text-align: start`). No `left`/`right` in this facet.
- Chevron: down when expanded, `rotate(90deg)` (points left) when collapsed in RTL; `-90deg` under LTR.
- `<bdi>` around user-provided names; counts in an isolated pill (`unicode-bidi: isolate`) so "7" never jumps sides next to Latin names.
- Peek separator ` · ` (U+00B7 with spaces) reads correctly in both directions; `ועוד N` sits after the names at the visual left.
- Toast strings put the number before the noun, as written above. Hebrew `ב-` before a digit uses a hyphen (`ב-4 מחלקות`).

---

## 11. Microcopy (all strings in this facet)

| Where | Text |
|---|---|
| Header a11y, 1 left | `<שם>, מוצר אחד נותר` |
| Header a11y, n left | `<שם>, <n> מוצרים נותרו` |
| Header a11y, none (edit) | `<שם>, אין מוצרים שנותרו` |
| Peek tail | ` ועוד אחד` / ` ועוד <n>` |
| Edit: all checked | `כל המוצרים כאן כבר בעגלה` |
| Edit: empty category | `אין כאן מוצרים עדיין` |
| Rename aria / title | `שינוי שם המחלקה <שם>` / `שינוי שם המחלקה` |
| Delete aria | `מחיקת המחלקה <שם>` |
| Rename duplicate | `כבר יש מחלקה בשם הזה` |
| Delete confirm title | `למחוק את "<שם>"?` |
| Delete confirm text | `המחלקה והמוצר שבה יימחקו מהרשימה אצל כל המשתתפים.` / `המחלקה ו-<n> המוצרים שבה יימחקו מהרשימה אצל כל המשתתפים.` |
| Delete OK | `מחיקה` |
| Undo toast (delete) | `המחלקה נמחקה` · `ביטול` |
| Toolbar | `➕ מחלקה` · `סדר לפי מחלקות` |
| Add-category sheet | title `מחלקה חדשה`, free-text label `או שם משלכם`, OK `הוספה` |
| Added toast | `המחלקה "<שם>" נוספה` |
| Suggestion title | `אפשר לסדר את הרשימה לפי המחלקות בסופר` |
| Suggestion sub | `מוצר אחד יעבור למחלקה המתאימה` / `<n> מוצרים יעברו למחלקה המתאימה` / `נאחד את הקטגוריות הישנות למחלקות של הסופר` |
| Suggestion buttons | `סדר עכשיו` · `לא עכשיו` |
| Pending | `מסדר…` |
| Offline | `צריך חיבור לאינטרנט כדי לסדר` |
| Timeout | `לא הצלחנו לסדר, נסו שוב` |
| Nothing to move | `הכול כבר מסודר לפי מחלקות ✓` |
| Success (me) | `סודר מוצר אחד למחלקה אחת` / `סודרו <n> מוצרים למחלקה אחת` / `סודרו <n> מוצרים ב-<k> מחלקות` · `ביטול` |
| Success (other) | `<שם> סידר את הרשימה לפי מחלקות` / `<שם> סידרה את הרשימה לפי מחלקות` |
| Undo done | `הסידור בוטל` |
| Rail chip aria (P2) | `קפיצה ל<שם>, <n> נותרו` |

The imperative "סדר עכשיו" / "סדר לפי מחלקות" is the masculine-singular form used as a neutral button label (like the existing "הוסף"); all longer sentences are written gender-free or by the actor's `gender`.

---

## 12. Seams with other facets

- **Item rows / check animation:** rows must be `<li class="item" data-item-id>` with `position: relative`, min-height `var(--row-min)`; separators come from §4.3. Use the same FLIP helper for the check-to-cart move and the regroup move.
- **"בעגלה" cart section:** renders after the last aisle, reuses `.aisle-head` / `.aisle-btn` / `.aisle-count` styling for visual consistency, but its tile must **not** be 🛒 (that is "שונות"); use a green check-circle SVG on `--accent-wash`. Its collapse key is separate (`shop_cart_open`, cart facet).
- **App bar:** must publish its height as `--appbar-h` (and update it on resize) so sticky aisle heads sit under it.
- **Classifier:** exposes `classify(name) → aisleId` and the `AISLES` table; this facet uses only those two.
- **Toolbar:** hosts `➕ מחלקה` and, in edit mode, `סדר לפי מחלקות`.

---

## 13. Acceptance checklist

- [ ] Sections render in walking order (§2.1), custom categories after "חיות מחמד" and before "שונות", including lists from v1 db.json with legacy names.
- [ ] Count shows remaining only; checking the last item makes the section leave smoothly; unchecking from the cart brings it back with the item.
- [ ] Rapid double-tap on a header reverses the collapse mid-way without a jump.
- [ ] Collapse state survives reload, list switch and back, and the section hiding/reappearing.
- [ ] Sticky header stays under the app bar and is pushed off by the next one; glass only while stuck.
- [ ] Re-sort on a legacy list (נלווים, מקפיא, מוצרי חלב, משקאות חלבון) merges into canonical aisles, items fly to their new places with a highlight, undo puts everything back.
- [ ] Custom categories are never touched by re-sort.
- [ ] 120-item list scrolls at 60fps on a mid-range Android; FLIP animates only on-screen rows.
- [ ] Reduced motion: no movement, only fades; reduced transparency: solid headers.
- [ ] VoiceOver/TalkBack read "ירקות, 7 מוצרים נותרו, מורחב/מכווץ"; collapsed rows are not focusable (`inert`).
- [ ] Light and dark both checked in a dim room at 50% screen brightness (the in-store case).
