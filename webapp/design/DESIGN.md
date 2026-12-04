# DESIGN.md: the single source of truth for the v3 redesign

Design lead (designer 10). This file merges the nine facet specs in `design/01-*.md` … `design/09-*.md`, resolves every conflict between them, and checks them against the code that exists today (`server/server.js`, `web/js/categories.js`, `web/js/category-data.js`, `web/sw.js`, `web/index.html` v2).

Skills applied: **apple-design** (response on press, interruptible motion that starts from the current value, springs with velocity handoff, spatial consistency, one material, reduced motion/transparency/contrast), **emil-design-eng** (frequency decides whether something animates, custom curves, under 300 ms for UI, exits faster than enters, transitions instead of keyframes, transform/opacity only), **mobile-native** (16 px+ inputs, `dvh`, safe areas, tap highlight, gated hover, `theme-color` matched to the page, no pull-to-refresh, real-device checks).

**Primary use:** one hand on a phone inside an Israeli supermarket, often in bad light or glare, in a hurry. The right thumb does almost everything. Hebrew, RTL.

---

## 0. How to read this file (precedence)

1. **DESIGN.md wins** over every facet file. When a facet file says something different, this file is right.
2. Where a section says **"facet NN §X is normative, with these overrides"**, implement the facet section exactly as written, then apply the listed overrides. The facet files keep the long reference code (the spring engine, `flip()`, the paste parser, the confetti engine) so it isn't copied twice. Anything a facet says that contradicts a token, a name or a rule in this file is overridden even if it isn't listed.
3. **Global renames apply to every facet's code** (§3.3): one name per token, per JS-published variable, per live region, per open marker.
4. **The shipped code is the contract** (§2). Several facets asked for server features that already exist under other names, or don't exist. §2 says what is real.
5. Constraints that hold everywhere: vanilla JS/CSS in `web/`, no bundler, no framework, no browser npm deps, no CDN at runtime, opens offline through the SW, brand green `#1baf7a` and the existing logo stay, light + dark, all user-facing text in Hebrew with gender-aware phrasing, legacy `db.json` (v1/v2) and legacy clients keep working (SPEC §8).

---

## 1. Principles (check every decision against these)

1. **The list is the product.** Chrome above the first item is ≤ 140 px below the safe area (v2: ~600 px). Checking and adding live in the bottom half, under the thumb.
2. **The whole row is the button.** Rows are ≥ 56 px tall and the full width toggles. Nothing important is smaller than 44×44.
3. **Color means state, and contrast is real.** Green = taken/action, red = destructive, nothing else is colored. Every text pair is ≥ 4.5:1 and every meaningful indicator ≥ 3:1, measured. White never sits on `#1baf7a` (2.82:1) or on `#25d366` (1.98:1).
4. **Motion explains, it never decorates something frequent.** Checking (tens of times per trip) gets a tiny, fast, interruptible response. Sheets get standard motion. Rare moments (join, finished list) may delight. Nothing animates per keystroke or per keyboard shortcut.
5. **Nothing moves under the thumb.** A checked row waits in place, batched with its neighbours, until the thumb rests; remote changes never shift what the user is looking at.
6. **Forgiveness over confirmation.** Undo for everything the server can undo; a confirm only for deletions that hit other people's data or can't be undone.
7. **System-native.** System font, inset-grouped cards, line icons, one translucent material, `theme-color` matched to the page. It should feel installed.

---

## 1A. Conflict log (decision · facets · winner · why)

| # | Question | Facets in conflict | Decision |
|---|---|---|---|
| C1 | Green for buttons, links, focus | 01 `#0d7a55`, 04 `#0e7c55`, 05 `#11845b`, 08 `#0f7a55`, 09 `#0f7a54`/`#118059` | **01:** `--accent #0d7a55` light (5.34 on white), `#34d39a` dark with dark text `#07231a`. One value; the others are deleted. |
| C2 | Check-circle fill | 02 brand + white tick (fails 2.82), 01 deep accent + white, 09 option A brand + dark tick | **09 option A:** the check fill stays **brand `#1baf7a`** with a dark tick `#0a2e20` (5.24:1) in light; `#34d39a` + `#07231a` (8.64) in dark. The checked circle is the most repeated green on screen, so the brand stays visible exactly where the user looks. Filled *buttons* still use `--accent`. |
| C3 | Item name size | 01 18 px, 02/07/09 17 px | **18 px / 24 px** (01). Glance reading at arm's length in the aisle. Cart rows 15 px. |
| C4 | Row height | 01/02 56, 07/09 52 | **56 px min** in lists, **48 px** in the cart. 52 is the floor any tester can enforce. |
| C5 | Check size | 01 28, 02 26 | **28 px** visual in a 44 px column (cart: 22 px). |
| C6 | Tap on a row during its dwell | 02 unchecks in place, 09 ignores the tap | **Both, by time:** a second tap on the same row **< 350 ms** after its last commit is ignored (an accidental double tap; passes 09 acceptance #8). A later tap during the dwell unchecks in place (02 forgiveness). Plus 09's tap-through guard (§6.3.4). |
| C7 | Strikethrough on cart rows | 01 yes, 02 no | **02:** strike during the dwell only; cart rows are muted, no strike, 2-line clamp. Checked state is still never color-only: filled check + tick + position under "בעגלה". |
| C8 | Row id attribute | 02 `data-id`, 07 `data-item-id` | **`data-id`**. Containers carry `data-box="<catId>"` or `data-box="cart"`. |
| C9 | Modal technology | 06 div layer + `inert`, 09 native `<dialog>` | **06.** The toast and confetti must sit above sheets; `<dialog>`'s top layer would bury them. 06's controller meets every 09 requirement (focus trap, Esc, inert background, focus return, Android back). |
| C10 | Sheet motion | 06 rAF spring, 04/08 CSS transitions | **06 spring** for touch sheets (interruptible, velocity handoff, momentum projection); CSS transitions for desktop dialogs/popovers. 04's and 08's sheets (actions, account, people, lists, done, merge) all run on 06's `Sheet` controller. |
| C11 | Sheet title style | 04 13 px muted centered, 06 20 px bold start | **06** (20/700, start-aligned) for every sheet. |
| C12 | All-done sheet content | 06 §8.5 vs 08 §6 | **08 §6** content (badge, two variants, WhatsApp, clear cart) on **06** mechanics, keeping the id `doneModal`. Timing from **03 §8**. |
| C13 | Merge sheet content | 06 §8.11 vs 08 §4 | **08 §4** content (own items only, duplicates unchecked, read-only target disclosure, discard needs a confirm) on **06** blocking mechanics (`dismissible:false`, nudge, `setBusy`). Ids `mergeModal`, `mergeApply`, `mergeDiscard`, `mergeList` stay. |
| C14 | Existing-user entry | 06 restyles `existingModal`, 08 removes it | **08 phone-first login.** Verified: `POST /api/auth {phone}` without a name already returns `404 not_found` (server.js ~L470). `existingModal`, `existingBtn`, `genderM`, `genderF` are deleted. |
| C15 | Gender control | 09 radio dots ♂/♀ (default m), 08 segmented "אתה \| את", no default | **08.** No default; one required tap. Legacy users without gender still default to `'m'` in copy. |
| C16 | People colors (avatars, faces) | 04/06/01 gender tints, 08 hash tints | **Gender tints from the tokens** (`--male*`, `--female*`) everywhere: facepile, people sheet, join card, island. One rule. Gender is never the only signal: names are always shown. |
| C17 | WhatsApp button | 01 `#25d366` + dark text, 08 `#075E54` + white | **01** (`--wa #25d366`, `--on-wa #06301a`, 7.33:1, both themes). It stays recognisably WhatsApp green. Icon: 01 `i-chat`, never the WhatsApp logo. |
| C18 | Clear-cart wording | 04 "מחיקת הפריטים שבעגלה", 01/03 "ניקוי העגלה", 06 "לנקות את מה שבעגלה?" | Label **"ניקוי העגלה"**; confirm **"לנקות את העגלה?"**, body "{n} המוצרים שבעגלה יימחקו מהרשימה אצל כל המשתתפים. אפשר לבטל מיד אחרי.", OK **"ניקוי"**. "מוצר/מוצרים", never "פריט/פריטים", in all new copy. |
| C19 | "הכל" vs "הכול" | 08 vs 01/03/04 | **"הכול"** everywhere. |
| C20 | "קטגוריה" vs "מחלקה" | 01/04/06 vs 07 | **"מחלקה"** in every user-facing string. Code keeps `cat`. |
| C21 | Collapsed cart body | 09 `hidden`, 07 `inert` | **`inert`** + `aria-expanded` (07). Same accessibility result, no layout jump. |
| C22 | Translucent surfaces | 01 "one material", but 04 nav, 05 add bar, 06 sheet header, 07 stuck heads, 08 toast/island/conn | **Only the nav bar is glass** (and only once content scrolls under it). Add bar, panel, stuck aisle heads, sheet headers, toast, island, conn pill are **solid**. Cheaper on low-end Android, legible in glare. |
| C23 | `theme-color` | 01 `#f2f3f0/#0e100f`, 04/09 `#f6f7f5` / `#121212` or `#000` | **01 values.** One meta (`#themeColor`, existing id), set by a blocking `<head>` script before first paint and by `applyTheme()`. |
| C24 | Live-dot pulse | 04 pulses on retry, 08/09 no pulse | **No pulse** (vestibular, ambient). State = color + text. |
| C25 | Connection UI | 04 dot + floating pill, 08 expanding pill button + banner | **04 placement + 08 state machine.** Dot in the meta line; a floating pill under the nav for connecting/reconnecting/offline/recovered (it is a button: tap = reconnect now). No separate banner. Blocking alerts for 4001/4003/kicked/list_deleted (08 §8.6). |
| C26 | Offline writes | 05 none, 02 reject + shake, 08 outbox recommended | **Toggle outbox only** (§6.3.6): toggles made offline queue by item id and flush on `init`; adds, deletes and edits are disabled offline with a stated reason. A supermarket with no reception is the normal case, and checking is the action that must not fail. |
| C27 | Toast | 01 dark pill, 06 z 400 + lift, 08 single slot/priority/8 s undo, 09 ≥6 s | **08 §7** behavior, **01** solid dark colors, **06** z-index 400, one bottom formula (§6.7). |
| C28 | Paste | 05 preview sheet, 06 counter sheet | **05 §9.3** content on 06 mechanics (large sheet, discard guard). |
| C29 | Add category | 04 tile, 07 aisle-chip picker | **07 §7** picker (missing aisles as chips + free text) behind 04's "מחלקה חדשה" tile. |
| C30 | Re-sort into aisles | 07 client `regroup {moves}`, server ships `recategorize` | **Server's `recategorize`** (exists). 07's UI (suggestion card, FLIP, highlight, undo) is kept; triggers per §6.2.6. |
| C31 | Durations | press 100 vs 120; move 300 vs 320; sheet 380/420/spring | **press 100 ms; move 320 ms; sheets = 06 spring** (open ζ 1.0 / response 0.36 s, close ζ 1.0 / 0.28 s). Full table in §7. |
| C32 | Haptics | 02, 05, 06, 08, 09 all differ | **check 10 · uncheck 6 · add 8 · sheet-dismiss threshold 8 · QR found 8 · error `[30,40,30]` (rejected toggle only) · all-done `[12,60,18]` (finisher only).** Android only, feature-detected, user's own actions only. |
| C33 | Header type | 04 34/800, 01 30/700 | **01:** large title 30/700, Hebrew tracking 0 at every size. |
| C34 | Live regions | `rowLive`, `cartLive`, `abLive`, `sr-announce` | **One:** `#srLive` + `announce(text)` (§6.11). The toast is a separate `role=status` region. |
| C35 | Desktop sheets | 06 centered dialog, 04 anchored popovers for ⋯/account | **06 centered dialogs**, except `actionsSheet` and `accountSheet`, which become anchored popovers on fine-pointer ≥ 768 px (04 §6 desktop CSS). |
| C36 | Custom-category emoji | 01 🛒, 07 🏷️ | **🏷️** (🛒 already means "שונות"). |
| C37 | Peek-line color | 07 `--ink-3` (3.6:1) | **`--ink-2`**. It is information. |

---

## 2. The contract with the code that exists

The server and classifier were built in parallel with the facets. **These are the real names; facet code must be adapted to them.**

### 2.1 What already exists (use it, don't re-request it)

| Facets ask for | Reality | Use |
|---|---|---|
| `cat.aisle` (07) | **`cat.key`** (taxonomy id). `migrate()` fills it from legacy names on load (server.js ~L74). Custom categories have no `key`. | `cat.key` everywhere 07 says `cat.aisle`. |
| `regroup {moves}` (07) | **`{type:'recategorize'}`**. The server classifies every item, moves it when `confidence ≥ 0.25`, `id !== 'other'` and the item isn't `pinned`; merges legacy-named categories into canonical ones; sorts by aisle; sends `undoable('recategorize')`. | Send `{type:'recategorize'}`. No client move list. |
| `moveItem` "doesn't exist" + delete/add fallback (05) | **`{type:'moveItem', itemId, catKey \| catId \| catName}`** exists, keeps the item object, sets `item.pinned = true`. | Use it. **Delete** 05's delete+add fallback and its undo-suppression hack. |
| `catKey` on `addItem` / `addPasted` (05) | Exists. `catKey` is **authoritative** (`resolveCat`: catKey > catId > catIndex > catName > server classification). `addPasted` items: `{name, qty, catKey, cat}`. | Send `catKey` for taxonomy aisles; `catName` (+ `catId` when known) for custom categories. 05's `targetFor()` shrinks to §6.5.3. |
| `item.doneAt` (02, 03) | Set on `toggle` true (ms), deleted on false. | Cart order (§6.4). |
| `/api/catalog/search` (05) | `GET /api/catalog/search?q=&limit=` with `Authorization: Bearer`. Returns `{items:[{name, brand, generic?, cat, catName, emoji}]}`, generic dictionary terms mixed in first. **No** `catKey`, `code` or `size`. | Products = `items.filter(i => !i.generic)`, aisle = `i.cat`, meta line = `i.brand`. Generic terms come from the **client** classifier (instant, offline). |
| Aisle taxonomy + classifier (`Aisles.*` in 05, `AISLES` in 07) | **`window.ShopCategories`** (UMD in `web/js/categories.js`, data in `web/js/category-data.js`): `CATEGORIES[{id,name,emoji,order}]`, `classify(text) → {id,name,emoji,confidence,matched}`, `suggest(prefix, n) → [{term,id}]`, `normalize(text)`, `byId(id)`, `idForName(name)` (legacy names included), `sortKey(name)` (custom 50, other 99). | Use these names. Delete 07's local `AISLES` table and 05's `Aisles` shim. |
| Aisle order of categories | Server `sortCats()` stable-sorts `L.items` by `catRank` (taxonomy order, custom 50, other 99) on insert and on recategorize. | The client still sorts on render with the same `rank(cat)` (§6.2.1), so legacy lists that were never touched render in walking order too. |
| Phone-first login | `POST /api/auth {phone}` with no name → `404 {error:'not_found'}`. | 08 §1 works with no server change. |

### 2.2 What does NOT exist (degrade, or ask the server agent)

| Missing | Effect today | Client behavior | Server ask (optional) |
|---|---|---|---|
| `/js/categories.js` and `/js/category-data.js` routes | **`STATIC` (server.js ~L414) only serves `/js/jsqr.js`**, so the browser can't load the classifier. | Required. | **Add both to `STATIC`** (`application/javascript`, same cache header as jsqr). Blocking for this redesign. |
| `op` / actor on `state` after `recategorize` and `undo` | Remote members can't tell a re-sort from normal sync. | Trigger the re-sort FLIP locally (I sent it) or when ≥ 3 items change category in one `state` (§6.2.6). No "X סידר/ה" toast for others. | Add `op:'recategorize'\|'undo'`, `by`, `byName`, `byGender` to those broadcasts. |
| `name` in `undoable` | Toast can't name the item. | Client remembers its last destructive op (08 §7.4). | Optional. |
| `by` (phone) in `list_deleted` | Can't say "מחקת את הרשימה" on my other device. | Generic copy. | Optional. |
| Item `code` (barcode) | — | Don't send it. | Later. |

### 2.3 Client normalizer (mandatory first fix)

`index.html` ~L578 rebuilds every item as `{id,name,qty,done,img}` and **drops `doneAt`, `pinned` and every future field**, and drops `cat.key`. Replace with:

```js
state = (msg.state || []).map(c => ({ ...c, items: (c.items || []).map(it => ({
  ...it, name: it.name || '', qty: it.qty || '', done: !!it.done, img: it.img || '', doneAt: +it.doneAt || 0 })) }));
```

---
## 3. Design tokens

### 3.1 Paste-ready token block

Replace the two theme lines at the top of the `<style>` in `index.html` with this whole block. Values come from 01 §2.2 (contrast measured there) with the overrides from §1A. **Facet-local token names (`--ab-*`, `--sheet-*`, `--item-*`, `--check-*`, `--cta-*`, `--accent-ink`, `--accent-strong`, `--muted`, `--hairline`, `--bg-glass`, `--fill-quiet`, `--fill-press`, …) are not created.** Map them with the table in §3.2.

```css
/* ============ tokens: light (default) ============ */
:root {
  color-scheme: light;

  /* type */
  --font-ui: system-ui, -apple-system, "SF Hebrew", "Segoe UI", "Noto Sans Hebrew", "Arial Hebrew", Arial, sans-serif;
  --font-emoji: "Apple Color Emoji", "Segoe UI Emoji", "Noto Color Emoji", sans-serif;

  /* surfaces */
  --bg: #f2f3f0;            /* page, grouped background; = theme-color */
  --surface: #ffffff;       /* cards: aisles, cart, inset groups */
  --surface-2: #ffffff;     /* raised: sheets, dialogs, add-bar field, panel */
  --fill: #eceee9;          /* fields, neutral buttons, emoji tile, qty pill, segmented track */
  --fill-pressed: #e1e4de;
  --separator: #e3e5e0;     /* hairlines (decorative) */

  /* text */
  --ink: #1a1d1b;           /* 17.0 on surface */
  --ink-2: #646a65;         /* secondary, cart rows, placeholders, peek: 5.54 surface / 4.97 bg / 4.74 fill */
  --ink-3: #8a908b;         /* disabled only, never information */
  --control-border: #878d88;/* empty check ring, HC field outline: 3.39 surface / 3.04 bg */

  /* green */
  --brand: #1baf7a;         /* logo, progress line, live dot, check fill, tints. Never under white text */
  --accent: #0d7a55;        /* filled buttons, links, green text, focus ring, cart pill: 5.34 surface / 4.79 bg */
  --accent-pressed: #0b6b4a;
  --on-accent: #ffffff;
  --accent-tint: #e3f5ec;   /* tinted buttons, chips, cart tile, selected tiles */
  --accent-tint-ink: #0d7a55;/* 4.71 on accent-tint */
  --check-fill: #1baf7a;    /* C2: brand */
  --check-tick: #0a2e20;    /* 5.24 on check-fill */

  /* semantic */
  --danger: #c62828;  --on-danger: #ffffff;  --danger-tint: #fdecea;  --danger-tint-ink: #c62828;
  --warn-ink: #8a5a00; --warn-tint: #fff4dc;

  /* people */
  --male: #2563b8;   --male-tint: #e8f0fb;   --on-male: #ffffff;
  --female: #b8326e; --female-tint: #fbe9f1; --on-female: #ffffff;

  /* third party */
  --wa: #25d366; --on-wa: #06301a;           /* 7.33, both themes */

  /* toast / HUD (always dark, never inverted) */
  --toast-bg: #1f2220; --toast-ink: #f2f4f2; --toast-action: #4fdca6;

  /* overlays + the ONE material */
  --scrim: rgba(10, 14, 12, 0.40);
  --scrim-stacked: rgba(10, 14, 12, 0.22);
  --material-bar: rgba(242, 243, 240, 0.72);
  --material-edge: rgba(0, 0, 0, 0.06);

  /* row feedback */
  --row-press: rgba(26, 29, 27, 0.06);
  --row-hover: rgba(26, 29, 27, 0.035);
  --row-land: rgba(27, 175, 122, 0.16);    /* "came back here" / "new" / "moved" tint, fades out */

  --focus: #0d7a55;

  /* shadows */
  --shadow-1: 0 1px 2px rgba(16,24,20,.05), 0 0 0 .5px rgba(16,24,20,.06);
  --shadow-2: 0 4px 16px rgba(16,24,20,.10), 0 1px 3px rgba(16,24,20,.06);
  --shadow-3: 0 18px 48px rgba(16,24,20,.18), 0 2px 8px rgba(16,24,20,.08);

  /* spacing (4-pt) */
  --sp-1: 4px; --sp-2: 8px; --sp-3: 12px; --sp-4: 16px; --sp-5: 20px; --sp-6: 24px; --sp-8: 32px; --sp-10: 40px; --sp-12: 48px;
  --gutter: 16px; --section-gap: 20px; --content-max: 640px;

  /* radii (concentric) */
  --r-xs: 6px; --r-sm: 10px; --r-md: 12px; --r-lg: 16px; --r-xl: 22px; --r-pill: 999px;

  /* touch */
  --tap-min: 44px; --row-min: 56px; --row-min-cart: 48px; --row-pad-inline: 16px; --check-col: 44px; --check-size: 28px;

  /* z-index (whole app) */
  --z-sticky: 10;      /* aisle heads */
  --z-fly: 5;          /* flying row clones: pass UNDER sticky heads and the nav */
  --z-pill: 15;        /* cart pill */
  --z-nav: 50;
  --z-conn: 60;        /* connection pill */
  --z-addbar: 90;
  --z-sheet: 100;      /* +10 per stack depth: 100/110/120 */
  --z-celebrate: 300;
  --z-confetti: 350;
  --z-toast: 400;
  --z-island: 420;

  /* motion */
  --ease-out: cubic-bezier(0.23, 1, 0.32, 1);      /* enters, presses, fills, fades */
  --ease-in-out: cubic-bezier(0.77, 0, 0.175, 1);  /* on-screen re-sort moves */
  --ease-drawer: cubic-bezier(0.32, 0.72, 0, 1);   /* FLIP gap-close, flights, keyboard ride, iOS curve */
  --dur-press: 100ms;
  --dur-fast: 180ms;     /* fills, color, check, theme */
  --dur-tick: 200ms;
  --dur-strike: 220ms;
  --dur-exit: 180ms;     /* ghost fade, small exits */
  --dur-enter: 240ms;    /* row enter, pills */
  --dur-move: 320ms;     /* FLIP, flight, progress line */
  --dur-expand: 300ms;  --dur-collapse: 220ms;
  --dur-section-enter: 280ms; --dur-section-leave: 260ms;
  --dur-panel-in: 200ms; --dur-panel-out: 140ms;
  --dur-dialog-in: 220ms; --dur-dialog-out: 150ms;
  --dur-toast-in: 320ms; --dur-toast-out: 200ms;
  --dur-land: 1200ms;   --dur-fresh: 1400ms;

  /* published by JS (§3.3) — defaults */
  --nav-h: 44px; --addbar-h: 0px; --kbd: 0px; --toast-lift: 0px; --toast-pill-lift: 0px;
}

/* ============ tokens: dark (html[data-theme=dark], set by the head script) ============ */
html[data-theme="dark"] {
  color-scheme: dark;
  --bg: #0e100f; --surface: #1b1d1c; --surface-2: #242725;
  --fill: #2a2d2b; --fill-pressed: #343835; --separator: #2c2f2d;
  --ink: #f2f4f2; --ink-2: #a3aaa4; --ink-3: #6f756f; --control-border: #7c837d;
  --brand: #1baf7a;
  --accent: #34d39a; --accent-pressed: #22b884; --on-accent: #07231a;
  --accent-tint: #12392a; --accent-tint-ink: #7ee2bb;
  --check-fill: #34d39a; --check-tick: #07231a;
  --danger: #ff6961; --on-danger: #2a0705; --danger-tint: #3a1614; --danger-tint-ink: #ff8a80;
  --warn-ink: #ffcf66; --warn-tint: #3a2c0c;
  --male: #7fb2ff; --male-tint: #16243a; --on-male: #0b1a2e;
  --female: #ff8fbf; --female-tint: #3a1626; --on-female: #33061a;
  --toast-bg: #2c302e; --toast-ink: #f2f4f2; --toast-action: #34d39a;
  --scrim: rgba(0, 0, 0, 0.62); --scrim-stacked: rgba(0, 0, 0, 0.35);
  --material-bar: rgba(14, 16, 15, 0.72); --material-edge: rgba(255, 255, 255, 0.08);
  --row-press: rgba(255, 255, 255, 0.08); --row-hover: rgba(255, 255, 255, 0.045); --row-land: rgba(52, 211, 154, 0.20);
  --focus: #34d39a;
  --shadow-1: 0 0 0 .5px rgba(255,255,255,.06);
  --shadow-2: 0 6px 20px rgba(0,0,0,.45), 0 0 0 .5px rgba(255,255,255,.06);
  --shadow-3: 0 24px 60px rgba(0,0,0,.60), 0 0 0 .5px rgba(255,255,255,.08);
}

/* ============ legacy aliases (inline styles + JS strings in index.html still use them) ============ */
:root { --muted: var(--ink-2); --accent-dark: var(--accent-pressed); --border: var(--separator); --done: var(--ink-2); --cat: var(--fill); --shadow: var(--shadow-2); }

@media (min-width: 768px) { :root { --gutter: 24px; --section-gap: 24px; } }

/* ============ accessibility modes (keep LAST in the stylesheet) ============ */
@media (prefers-contrast: more) {
  :root { --ink-2: #4a504b; --separator: #b9beb9; --control-border: #5d635e; --fill: #e2e5df; --material-bar: var(--bg); }
  html[data-theme="dark"] { --ink-2: #c2c8c3; --separator: #4a4f4b; --control-border: #a3aaa4; --material-bar: var(--bg); }
}
@media (prefers-reduced-transparency: reduce) {
  :root, html[data-theme="dark"] { --material-bar: var(--bg); }
}
```

Contrast for every pair is in 01 §2.4. Added pairs: `--check-tick` on `--check-fill` 5.24 light / 8.64 dark; `--accent` on `--bg` 4.79 light (nav "עריכה", links).

### 3.2 Facet token → global token map (apply in every facet's code)

| Facet name | Use |
|---|---|
| 02 `--item-ink` / `--item-ink-done` / `--item-hairline` / `--check-border` / `--check-fill` / `--check-tick` / `--qty-bg` / `--qty-ink` / `--tool-bg` / `--tool-ink` | `--ink` / `--ink-2` (02's `#848a86` fails 4.5) / `--separator` / `--control-border` / `--check-fill` / `--check-tick` / `--fill` / `--ink` / `--fill` / `--ink` |
| 02 `--ease-ios`, `--ease-std` | `--ease-drawer`, `ease` |
| 02 `--item-font` 17 / `--item-line` 24 | 18 px / 24 px (`font: 400 1.125rem/1.5rem var(--font-ui)`) |
| 04 `--accent-ink`, `--danger-ink`, `--warn`, `--hairline`, `--fill-quiet`, `--fill-press`, `--material-sheet`, `--radius-group`, `--radius-sheet`, `--hit` | `--accent`, `--danger`, `--warn-ink`, `--separator`, `--fill`, `--row-press`, `--surface-2` (solid), `--r-md`, `--r-xl`, `--tap-min` |
| 04 `--dur-ui 220ms`, `--dur-sheet-in/out` | `--dur-dialog-in` for the compact-title fade; sheets use the 06 spring |
| 05 `--ab-accent` / `--ab-accent-fill` / `--ab-accent-ink` / `--ab-accent-tint` / `--ab-ring` | `--brand` (icons only) / `--accent` / `--accent-tint-ink` / `--accent-tint` / `--focus` |
| 05 `--ab-ink`, `--ab-ink-2`, `--ab-muted`, `--ab-fill`, `--ab-fill-press`, `--ab-hairline`, `--ab-material`, `--ab-material-solid`, `--ab-danger*` | `--ink`, `--ink`, `--ink-2`, `--fill`, `--fill-pressed`, `--separator`, `--surface-2` (solid, C22), `--surface-2`, `--danger*` |
| 05 `--ab-ease-*`, `--ab-dur-press/in/out/swap/kbd/fresh` | `--ease-*`, `--dur-press` / `--dur-panel-in` / `--dur-panel-out` / 160ms / 250ms / `--dur-fresh` |
| 05 `--kbd-offset`, 06 `--kb`, 09 `--kb` | **`--kbd`** |
| 05 `--addbar-h`, 08/09 `--bottom-bar-h` | **`--addbar-h`** |
| 04 `--nav-h` (44, bar only), 07 `--appbar-h`, 09 `--header-h` | **`--nav-h`** = the nav bar's full rendered height **including** the top safe area, published by JS |
| 06 `--sheet-bg` / `--sheet-bg-raised` / `--sheet-scrim(-stacked)` / `--sheet-hairline` / `--sheet-danger(-bg)` / `--sheet-radius` / `--dialog-radius` / `--ease-out-strong` / `--z-sheet-base` / `--z-toast` | `--surface-2` / `--bg` / `--scrim(-stacked)` / `--separator` / `--danger`, `--danger-tint` / `--r-xl` / 18px / `--ease-out` / `--z-sheet` / `--z-toast` |
| 06 `--sheet-grabber`, `--sheet-close-bg`, `--sheet-close-ink` | keep as decorative `color-mix(in srgb, var(--ink) 22% / 8% / 60%, transparent)` (allowed: decorative only) |
| 07 `--bg-glass`, `--hairline(-strong)`, `--accent-wash`, `--accent-ink`, `--radius-card`, `--radius-head`, `--row-inset`, `--aisle-gap` | `--bg` (solid, C22), `--separator`, `--accent-tint`/`--row-land`, `--accent`, `--r-lg`, `--r-md`, `calc(var(--row-pad-inline) + var(--check-col))`, `--section-gap` |
| 08 `--cta-bg`, `--cta-bg-pressed`, `--cta-fg`, `--accent-ink`, `--ok-fg`, `--surface-2` (08's `#eef0ec`), `--wa-bg/--wa-fg`, `--warn-fg/--warn-bg`, `--separator` | `--accent`, `--accent-pressed`, `--on-accent`, `--accent`, `--accent-tint-ink`, `--fill`, `--wa`/`--on-wa`, `--warn-ink`/`--warn-tint`, `--separator` |
| 08 `--dur-sheet 380`, `--dur-exit 220`, `--ease-pop` | toast/island: `--dur-toast-in/out`; `--ease-pop: cubic-bezier(0.34,1.36,0.64,1)` is allowed **only** for the join-card avatars and the done badge circle |
| 09 `--focus-ring`, `--press-tint`, `--ink-done` | `--focus`, `--row-press`, `--ink-2` |

**White-on-green sweep (every instance becomes token-correct):** 02 `.tick` stroke → `--check-tick`; 04 `.avatar` → `background: var(--accent); color: var(--on-accent)`; 04 progress fill → `--brand`; 05 `.ab-add` and `.ab-units [aria-checked]` → `--accent`/`--on-accent`; 06 `.sbtn-primary` → `--accent`/`--on-accent`, `.sbtn-wa` → `--wa`/`--on-wa`, `.sbtn-danger` → `--danger`/`--on-danger`, `.sbtn[aria-busy]::after` → `currentColor`; 08 `.mg-box` checked → `--check-fill` + stroke `--check-tick`; 08 `.dn-badge` circle → `--check-fill`, path stroke → `--check-tick`; 08 `.btn-wa` → `--wa`/`--on-wa`; merge and members avatars → gender tokens.

### 3.3 Variables and markers published by JS (one name, one owner)

| Name | Set by | On | Value / meaning |
|---|---|---|---|
| `--nav-h` | header `ResizeObserver` on `#nav` | `<html>` | nav height incl. safe-area top (sticky offset for aisle heads, scroll padding, IntersectionObserver margins) |
| `--addbar-h` | add bar `measureBar()` (05 §4.2) | `<html>` | field row + paddings + bottom safe area; `0px` while the add bar is hidden (login). Not updated while the keyboard is open |
| `--kbd` | **one** `visualViewport` listener (§4.4) | `<html>` | keyboard overlap in px (`0px` when < 40); `html[data-kbd]` set while > 80 |
| `--toast-lift` | `Sheet` controller | `<html>` | top sheet's sticky footer height minus its safe-area padding; `0px` with no sheet |
| `--toast-pill-lift` | cart pill | `<html>` | `60px` while the pill is visible, else `0px` |
| `--p` | progress (§6.1) | `#progressFill` | 0…1, set on departure, not on tap |
| `--ab-panel-max` | add bar `placeBar()` | `#addBar` | suggestion panel max height |
| `html.sheet-open` | `Sheet` controller | `<html>` | any sheet open: scroll lock, hides cart pill and conn pill |
| `html[data-conn]` | connection state machine | `<html>` | `connecting\|live\|recovered\|reconnecting\|offline\|expired\|no-access\|deleted` |
| `.app.is-editing` | edit toggle | `#app` | edit mode (replaces 07's `.editing`) |
| Open markers | — | — | **Sheets:** `hidden` removed + `.show` (06, read at ~L606). **Transient overlays** (toast, island, celebrate card): `hidden` removed + `data-open`, close = remove `data-open` + set `data-closing` (08 §5.3). Panels/pills in the add bar: `hidden` + `data-leaving` (05). No other markers. |

---

## 4. Platform baseline

### 4.1 `<head>`

```html
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover, interactive-widget=resizes-content">
<meta name="color-scheme" content="light dark">
<meta name="theme-color" id="themeColor" content="#f2f3f0">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="default">
<meta name="apple-mobile-web-app-title" content="רשימת קניות">
<meta name="format-detection" content="telephone=no">
<script>/* before <style>: theme before first paint, no flash in a dark aisle */
(function(){var t=null;try{t=localStorage.getItem('shop_theme')}catch(e){}
var d=t?t==='dark':matchMedia('(prefers-color-scheme: dark)').matches;
document.documentElement.setAttribute('data-theme',d?'dark':'light');
var m=document.getElementById('themeColor');if(m)m.setAttribute('content',d?'#0e100f':'#f2f3f0');})();
</script>
```

Classifier scripts (index.html's app script is an inline `<script>` near the end of `<body>`, ~L358, so `defer` would run **after** it and `ShopCategories` would be undefined). Put two **plain, non-deferred** tags immediately before the app script:

```html
<script src="/js/category-data.js"></script>
<script src="/js/categories.js"></script>
<script>/* app script (existing) */ … </script>
```

- Never `maximum-scale` or `user-scalable=no`.
- In the app script: `const CAT = window.ShopCategories || null; if (!CAT) console.warn('ShopCategories missing: aisle classification disabled');`. With `CAT` null the app still works: adds send no `catKey`/`catName` (`targetFor` returns `{}`), so the server's `resolveCat` classifies them, sections sort by stored order, the chip shows 🛒 שונות. A missing file must never stop the app.
- `apple-mobile-web-app-status-bar-style: default`. Verify on a real iPhone (09 §1.3).
- `manifest.webmanifest`: `background_color` and `theme_color` `#f2f3f0`, keep `lang:"he"`, `dir:"rtl"`, `display:"standalone"`, `orientation:"portrait"`.

### 4.2 Service worker

`web/sw.js`: bump `CACHE` to `'shop-v3'` and add `/js/categories.js` and `/js/category-data.js` to `SHELL`. Nothing else changes (no webfont: the system font is used, 01 §1.1).

### 4.3 Global CSS baseline

01 §7.1 and §8.1, 09 §2 are normative, with these overrides:
- `html { overscroll-behavior-y: none; }` on the document (no pull-to-refresh: an accidental pull in a store reloads the app and drops the socket; iOS standalone has none anyway). Inner scrollers (`.sheet-body`, `.ab-suggest`, `.mg-scroll`) use `contain`.
- `html { -webkit-tap-highlight-color: transparent; -webkit-text-size-adjust: 100%; scroll-padding-top: calc(var(--nav-h) + 8px); scroll-padding-bottom: calc(max(var(--addbar-h), env(safe-area-inset-bottom, 0px)) + 16px); }`
- Body: `margin:0; min-block-size:100dvh; background:var(--bg); color:var(--ink); font:400 1.0625rem/1.45 var(--font-ui);`. **No** padding on `body` (safe areas go on the nav, `.wrap`, the add bar, the toast, sheets).
- `.wrap { max-inline-size: var(--content-max); margin-inline: auto; padding-inline: calc(var(--gutter) + env(safe-area-inset-right,0px)) calc(var(--gutter) + env(safe-area-inset-left,0px)); padding-block-end: calc(max(var(--addbar-h), env(safe-area-inset-bottom,0px)) + 24px); }`
- `input, textarea, select { font-size: max(1rem, 16px); }` as a safety net; every field is 17 px (01 §1.3).
- `button, a, [role="button"], [role="checkbox"], label, .tappable { touch-action: manipulation; -webkit-user-select: none; user-select: none; -webkit-touch-callout: none; }`
- `document.addEventListener('touchstart', () => {}, { passive: true });` once, so `:active` fires on iOS.
- Every `:hover` rule lives inside `@media (hover: hover) and (pointer: fine)`.
- No `transition: all` anywhere. Theme switch: `document.startViewTransition` (200 ms cross-fade) when available and motion is not reduced, else instant. Do **not** transition `background-color` on `body`/`*` (repaints every row).

### 4.4 One keyboard listener

```js
const vv = window.visualViewport;
function syncKbd() {
  if (!vv) return;
  const k = Math.max(0, Math.round(innerHeight - vv.height - vv.offsetTop));
  const root = document.documentElement;
  root.style.setProperty('--kbd', (k > 40 ? k : 0) + 'px');
  root.toggleAttribute('data-kbd', k > 80);
  onKbdChange(k);            // add bar placeBar() + Sheet max-height; nothing else listens to visualViewport
}
vv && vv.addEventListener('resize', syncKbd); vv && vv.addEventListener('scroll', syncKbd);
```

05 §4.3 `placeBar()` and 06 §7.1 `syncKb()` become callers of `onKbdChange`, not separate listeners. The add bar uses `transform: translate3d(0, calc(-1 * var(--kbd)), 0)`; sheets use `padding-bottom: var(--kbd)` on `.modal`.

---

## 5. Icons

- **Sprite:** 01 §6.2, pasted once right after `<body>`, presentation in CSS on `.icon` (01 §6.1). Add these symbols to it (from 04, 05, 07):

```html
<symbol id="i-invite"   viewBox="0 0 24 24"><circle cx="9.5" cy="8" r="3.5"/><path d="M3 20c.8-3.4 3.3-5.5 6.5-5.5s5.7 2.1 6.5 5.5"/><path d="M19 7.5v6M16 10.5h6"/></symbol>
<symbol id="i-cat-add"  viewBox="0 0 24 24"><rect x="3.5" y="3.5" width="7" height="7" rx="1.8"/><rect x="13.5" y="3.5" width="7" height="7" rx="1.8"/><rect x="3.5" y="13.5" width="7" height="7" rx="1.8"/><path d="M17 14v6M14 17h6"/></symbol>
<symbol id="i-sort"     viewBox="0 0 24 24"><path d="M4 6h16M4 12h11M4 18h6"/></symbol>
<symbol id="i-list-add" viewBox="0 0 24 24"><path d="M4 6h11M4 12h11M4 18h7M18 15v6M15 18h6"/></symbol>
<symbol id="i-minus"    viewBox="0 0 24 24"><path d="M6 12h12"/></symbol>
```

- 04's own sprite and the inline SVGs in 02 §4, 03 §3.1, 05 §3.1 and 07 §4.1 are replaced by `<svg class="icon"><use href="#i-…"/></svg>` with the matching 01 symbol (`i-chevron-down` for every disclosure chevron, `i-camera`, `i-trash`, `i-plus`, `i-cart`, `i-x`, `i-edit`, `i-more`, `i-chevron-fwd`, …). The row tick is the one exception: 02 §2.1's `.tick` path stays inline (it needs `pathLength="1"` for the draw).
- Category headers, the aisle picker tiles, suggestion rows and the merge group headers keep the **taxonomy emoji** (`ShopCategories.byId(id).emoji`); custom categories 🏷️. 🎉 stays in the done/celebration moment. No other emoji in buttons, titles or toasts (strip ✓ glyphs from strings: the toast icon carries success).
- Directional icons get `.icon--dir` (mirrored in RTL): `i-chevron-back`, `i-chevron-fwd`, `i-reset`, `i-logout` (01 §6.1). Never mirror: check, x, plus, cart, camera, share, QR, emoji, logo.

---
## 6. Components

### 6.1 App shell and header

**04 §1, §4, §5, §6.2–6.5, §7 are normative, with these overrides:**

- **Layout at 390×844 with 6 items:** nav bar 44 px (+ safe area) · large title · meta line · first aisle head ≈ 132 px below the safe area. The old toolbar, user chip, theme toggle and in-app logo are removed (logo stays on login, icon, favicon).
- **Nav bar** (`<header class="nav" id="nav">`, sticky, `z-index: var(--z-nav)`, `padding-top: env(safe-area-inset-top)`): right/start = account button (32 px letter avatar, `--accent` bg, `--on-accent` letter, 44 px hit); centre = compact two-line title (fades in when the large title passes under the bar); left/end = text button **"עריכה" / "סיום"** (`--accent`, 17 px, `aria-pressed`) and the **⋯** icon button (`--accent` glyph on a 32 px `--fill` chip). It publishes `--nav-h` with a `ResizeObserver`.
- **Material:** `.nav-material` is the app's only glass surface (C22): `background: var(--material-bar); backdrop-filter: blur(20px) saturate(180%)`, `opacity: 0` at scroll top, `1` when `nav[data-scrolled=true]` (220 ms `--ease-out`; `backdrop-filter` itself never animates). Under it a 0.5 px `--material-edge` hairline only while scrolled. `@supports not (backdrop-filter…)` and reduced transparency → solid `--bg`.
- **Large title** (`h1`, the only `h1` on the app screen): 30/700, line-height 1.15, tracking 0, `--ink`, 2-line clamp. It is `#listSwitch`: a button with `i-chevron-down` when the user has ≥ 2 lists, otherwise `aria-disabled="true"` with no chevron. Never animated; it scrolls 1:1.
- **Meta line** (15 px / 20, 500, `--ink-2`, `tabular-nums`): live dot (8 px; `--brand` live, `--control-border` connecting, `--warn-ink` reconnecting, `--danger` offline; **no pulse**) · progress text · facepile or "הזמנה" pill at the end.
  - Progress text: `טוען את הרשימה…` / `אין עדיין מוצרים` / `{done} מתוך {total} בעגלה` / `הכול בעגלה`; in edit mode `מצב עריכה` in `--accent`.
  - Text updates on **tap** (from effective state); the 2 px progress line updates on **departure** (03 §7).
- **Progress line:** 2 px at the nav's bottom edge, track `--separator` (visible only while scrolled), fill `--brand`, `transform-origin: right` (RTL), `transform: scaleX(var(--p))`, 320 ms `--ease-out`.
- **Facepile:** up to 3 × 28 px faces (`--male-tint`/`--male` or `--female-tint`/`--female` by gender, initial of the first name, `box-shadow: 0 0 0 2px var(--bg)`), `+N` chip; on a solo list it is replaced by the **"הזמנה"** pill (`--accent-tint` / `--accent-tint-ink`, `i-invite`). No `color-mix` on these fills.
- **Install nudge** (04 §4, §7.5): one-line card on `--surface`, `--shadow-1`, `--r-lg`, no border.
- **Connection pill** (§6.8) floats under the nav, centered, `z-index: var(--z-conn)`, solid `--surface-2` + `--shadow-2`.
- **Sheets:** `#actionsSheet` (⋯, "this list"), `#accountSheet` (me), `#membersModal` (people), `#listsModal` (my lists) are `.modal` sheets on the 06 controller (§6.6). On fine-pointer ≥ 768 px, `actionsSheet` and `accountSheet` are anchored popovers (04 §6 desktop CSS, `transform-origin` at the trigger corner, 160 ms `--ease-out`).
- **⋯ actions sheet content** (replaces 04 §6.2):
  - Tiles: **הזמנה לרשימה** (`#shareBtn`, `i-invite`) · **הדבקת רשימה** (`#pasteBtn`, `i-paste`) · **מחלקה חדשה** (`#addCatBtn`, `i-cat-add`).
  - Group: **משתתפים** (`#menuMembers`, count) · **הרשימות שלי** (`#menuLists`, only with ≥ 2 lists) · **סידור לפי מחלקות** (`#menuRegroup`, `i-sort`; value = number of items that would move, §6.2.6).
  - Danger group: **ניקוי העגלה** (`#clearDoneBtn`, `i-trash`, value = cart count, shown when cart > 0) · **ריקון הרשימה** (`#resetBtn`, `i-reset`, shown when total > 0) · **עזיבת הרשימה** / **מחיקת הרשימה** (`#menuLeave`, `i-logout` / `i-trash`, by ownership).
  - Footer: **סגירה**. Offline: write rows disabled, title gets a second line "אין חיבור, אפשר רק לצפות".
- **Account sheet:** avatar 56 px + full name + phone (`dir="ltr"`); group **מראה** segmented control **אוטומטי · בהיר · כהה** (`shop_theme`: removed key = auto, `'light'`, `'dark'`; old clients still read light/dark) and **הוספה למסך הבית** (`#installBtn`, hidden in standalone); danger group **התנתקות** (`#logoutBtn`, confirm first).
- **Escape** while editing and no sheet open = "סיום".

### 6.2 List and aisle sections

**07 §2.3, §4, §5, §6.2–6.4, §7 are normative, with these overrides:**

#### 6.2.1 Data, order, keys

```js
const CAT = window.ShopCategories || null;
function aisleOf(cat) {                        // taxonomy id or null (= custom)
  if (cat.key && CAT && CAT.byId(cat.key)) return cat.key;
  return CAT ? CAT.idForName(cat.name) : null;
}
function rank(cat) {                           // mirrors server catRank: taxonomy order, custom 50, other 99
  const id = aisleOf(cat);
  return !id ? 50 : id === 'other' ? 99 : CAT.byId(id).order;
}
// sections sorted by [rank(cat), storedIndex]; one section per stored category, never merged on screen
const emojiOf = cat => { const id = aisleOf(cat); return id ? CAT.byId(id).emoji : '🏷️'; };
```

- Section key and collapse key: `c:<catId>`. Collapse state per device and list: `store` key `shop_collapsed` = `{ "<listId>": ["c:<catId>", …] }`.
- Display name = `cat.name` as stored.
- 07's `AISLES`, `LEGACY_AISLE`, `AISLE_BY_NAME`, `CUSTOM_ORDER 23.5` are deleted (C30, §2.1).

#### 6.2.2 Visibility (07 §2.3, unchanged)

| Category state | Normal mode | Edit mode |
|---|---|---|
| has unchecked items | shown, count = unchecked | shown |
| all items checked | **hidden** (leaves, 260 ms) | shown, count 0, body line "כל המוצרים כאן כבר בעגלה" |
| empty | hidden | shown, dashed card "אין כאן מוצרים עדיין" + "＋ הוספה ל{שם}" row |

#### 6.2.3 Header

Anatomy (RTL right → left): 32 px emoji tile (`--fill`, radius 10, `--font-emoji` 20 px) · name (`bdi`, 17/22, 600, ellipsis) + peek line when collapsed (13/18, `--ink-2`, "{a} · {b} · {c} ועוד {k}", k=1 "ועוד אחד") · count pill (26 px, `--fill`, `--ink-2`, 15/600, tabular, `unicode-bidi: isolate`) · chevron `i-chevron-down` 18 px, `--ink-2`, rotates `90deg` when collapsed in RTL (`-90deg` LTR), 220 ms `--ease-out`.

- The whole header row is one `<button class="aisle-btn" aria-expanded aria-controls>` inside an `<h2>` (≥ 52 px tall). Press: `--fill-pressed` instantly, fades back over 200 ms.
- Sticky: `position: sticky; top: calc(var(--nav-h) - 1px); z-index: var(--z-sticky);`. While stuck (one `IntersectionObserver`, 07 §5.5, root margin from `--nav-h`): **solid** `background: var(--bg)` + `box-shadow: 0 0.5px 0 var(--separator)`. No blur (C22).
- Edit-mode tools (siblings of the `h2`): rename `i-edit` and delete `i-trash` (`--danger`), 44×44 each, 8 px apart.
- `aria-label`: "{שם}, מוצר אחד נותר" / "{שם}, {n} מוצרים נותרו" / "{שם}, אין מוצרים שנותרו".

#### 6.2.4 Card and rows

`<ul class="aisle-card items" role="list" data-box="<catId>">` on `--surface`, `--r-lg`, `--shadow-1`, `overflow: hidden`, `content-visibility: auto; contain-intrinsic-size: auto calc(var(--n,4) * var(--row-min))`. Row separators come from 02 (`.item + .item::before`, inset `calc(var(--row-pad-inline) + var(--check-col))`); delete 07's `.aisle-card > .item::after` rule.

#### 6.2.5 Collapse, leave, enter

07 §4.3 and §5.3 exactly: `grid-template-rows 1fr ↔ 0fr` (expand 300 ms `--ease-drawer`, collapse 220 ms `--ease-out`), `inert` on a collapsed body, `.is-leaving` / `.is-entering` with `overflow: clip` only during the animation, reverse instead of re-queue. First render after load or list switch: no enter animations. Smart-add or paste **by me** into a collapsed aisle expands it.

#### 6.2.6 "סידור לפי מחלקות" (re-sort into aisles)

07 §6 UI with the server's `recategorize`:

- **Preview count** (card sub-line and the ⋯ row value), computed with the server's rule so the number matches the result:

```js
function regroupCount(state) {
  let n = 0, legacy = false;
  for (const c of state) {
    const key = aisleOf(c);
    if (!key) continue;                                   // custom category: never touched
    if (CAT.idForName(c.name) === key && c.name !== CAT.byId(key).name) legacy = true;   // known legacy alias only (not a user rename)
    for (const it of c.items) {
      if (it.pinned) continue;
      const r = CAT.classify(it.name);
      if (r.id !== 'other' && r.confidence >= 0.25 && r.id !== key) n++;
    }
  }
  return { n, legacy };
}
```

- **Suggestion card** (07 §6.2): shown when `n >= 3 || legacy`. Title "אפשר לסדר את הרשימה לפי המחלקות בסופר"; sub "{n} מוצרים יעברו למחלקה המתאימה" (n=1 "מוצר אחד יעבור למחלקה המתאימה"; n=0 + legacy "נאחד את הקטגוריות הישנות למחלקות של הסופר"); buttons **לסדר עכשיו** (`.btn-primary`) and **לא עכשיו** (plain). Snooze per list in `shop_regroup_snooze` until `n` grows. Background `--accent-tint`, `--r-lg`.
- **Action:** `send({type:'recategorize'})`, set `regroupUntil = now + 4000`. Pending: button "מסדר…", disabled, 4 s timeout → toast "לא הצלחנו לסדר. כדאי לנסות שוב".
- **Animation trigger:** a `state` arriving while `regroupUntil > now`, or one where ≥ 3 item ids changed category. Then run 07 §6.4's FLIP (320 ms `--ease-in-out`, on-screen rows only, moved rows get the `--row-land` tint fading over 900 ms from 200 ms). **Clipping:** `.aisle-card` has `overflow: hidden` and `content-visibility: auto`, so a row that changes card would be clipped at its new card's edge. Rows that change card animate as **fixed-position clones on `body`** (03 `fly()` technique: clone at First, translate to Last, 320 ms `--ease-in-out`, `z-index: var(--z-fly)`, real row fades in over the last 30 %); rows that only shift inside their card keep the plain WAAPI transform. The local undo of a `recategorize` (toast "ביטול") sets `regroupUntil` too, so the FLIP plays back.
- **Toasts:** initiator gets `undoable('recategorize')` → undo toast "הרשימה סודרה לפי מחלקות" + "ביטול" (8 s). Nothing to move → "הכול כבר מסודר לפי מחלקות", no request. Others: no toast (server sends no actor, §2.2).
- Offline: disabled, tap → toast "צריך חיבור כדי לסדר".

#### 6.2.7 Rename, delete, add (07 §7)

- **Rename semantics (server today):** `renameCat` recomputes `key` from the new name, so renaming "ירקות" to "ירקות ופירות" turns it into a custom category (rank 50, emoji 🏷️, re-sort no longer touches it), and `recategorize` renames every keyed category back to its canonical name. Until the server ask in §13 lands, the rename sheet shows the hint "שם שאינו שם של מחלקה בסופר יהפוך אותה למחלקה מותאמת אישית" when the current category is a taxonomy aisle.
- Rename: prompt sheet "שינוי שם המחלקה", input prefilled and selected, OK **שמירה** disabled while empty/unchanged, duplicate → inline error "כבר יש מחלקה בשם הזה" (sheet stays open).
- Delete: with items → confirm (§9); empty → immediate. Both → server undo toast "המחלקה נמחקה" + "ביטול".
- **מחלקה חדשה** (⋯ tile and the end-of-list "＋ מחלקה חדשה" row in edit mode, id `addCatRow`): prompt sheet with a wrap of chips for every taxonomy aisle **not present** (emoji + name, 40 px), then a free-text field labelled "או שם משלכם". Chip → `addCat` with the canonical name; free text → custom category. Toast "המחלקה "{שם}" נוספה".

#### 6.2.8 Long lists

07 §5.7. Rail of aisle chips (07 P2) is **out of scope** this round.

### 6.3 Item row and the check interaction

**02 is normative in full (§1–§11), with these overrides:**

#### 6.3.1 Look

- Font 18/24 (C3). Name `--ink`; done name `--ink-2` with strike (`text-decoration-color` animates, 02 §2.2); **cart rows: no strike**, 15/20, 2-line clamp (C7).
- Check: 28 px (cart 22 px), ring `inset 0 0 0 2px var(--control-border)`, done fill `--check-fill`, tick stroke `--check-tick` (C2). Tick SVG inline per 02 §2.1, `stroke-width 2.8`, draws with `stroke-dashoffset` 1 → 0, 200 ms `--ease-out`, 40 ms delay.
- Qty pill: `×N` inside `<bdi dir="ltr">`, `--fill` bg, `--ink`, 15/600 tabular, 24 px tall; free-text v1 qty shown without `×` (max 10 chars + "…"); `1` is shown.
- Focus ring: `outline: 2.5px solid var(--focus); outline-offset: -3px; border-radius: 12px`.
- Thumb button: separate 52×56 hit, 36 px image, radius 8; broken image → `i-image` placeholder.
- Row background is `--surface`; press tint `--row-press` after 70 ms, cancelled on > 8 px move or `pointercancel`; commit on `click` (02 §3.7).

#### 6.3.2 Timing constants (JS)

```js
const HOLD_CHECK = 900, HOLD_UNCHECK = 350, HOLD_REMOTE = 1400, HOLD_LAST = 350;
const DOUBLE_TAP_MS = 350;      // C6: second commit on the same row within this window is ignored
const TAP_THROUGH_MS = 300;     // C6/09 §5.1(2): a row that slid into a vacated slot ignores commits for this long
const PENDING_VISUAL_MS = 800, PENDING_ROLLBACK_MS = 5000;
```

#### 6.3.3 Dwell, batching, departure

02 §3.1–§3.5 and §6 (one shared departure timer, postponed while a pointer is down in the list or within 250 ms of a scroll; all held rows leave in one FLIP pass; ghost fades in place 180 ms; siblings close the gap 320 ms `--ease-drawer`; row enters the cart from −8 px, back to an aisle from +8 px with the 1200 ms `--row-land` tint). 03 §5 adds the visible-destination flight (§6.4.3). Remote toggles: `.by` caption "{first} לקח/לקחה" / "{first} החזיר/החזירה" in `--accent`, 13/600, `HOLD_REMOTE`.

#### 6.3.4 Tap rules (C6)

```js
const lastCommitAt = new Map();          // itemId → ms
let tapThroughUntil = 0, movedIds = new Set();
function onRowClick(item, li) {
  const now = performance.now();
  if (now - (lastCommitAt.get(item.id) || 0) < DOUBLE_TAP_MS) return;       // accidental double tap
  if (now < tapThroughUntil && movedIds.has(item.id)) return;                // row slid under the finger
  lastCommitAt.set(item.id, now);
  /* … 02 §6.2 onRowClick body (optimistic toggle, hold, reconcile, announce) … */
}
// in flip(), after the sibling FLIP starts: movedIds = ids whose NEW rect overlaps the FIRST rect of a row that
// departed in this pass (the row that slid into a vacated slot), not every row that shifted;
// tapThroughUntil = now + 320 + TAP_THROUGH_MS
```

Guards apply to the **commit** (`click`), never to `pointerdown`, so the press tint still shows and scrolling is never blocked. Taps on *different* rows in a quick sequence all register.

#### 6.3.5 Optimistic state and echo

02 §6.2. A local check sets `item.doneAt = Date.now()`, a local uncheck sets `item.doneAt = 0` (03 §2); the server's value replaces it on echo. Rollback: 5 s without echo → previous state with transitions, shake (`translateX` 0/−4/4/−3/3/0 px, 240 ms `--ease-out`; reduced motion: 400 ms `--danger` ring flash), `haptic('error')`, toast "הסימון לא נשמר. כדאי לנסות שוב".

#### 6.3.6 Offline toggles (C26)

- `send()` fails or `html[data-conn]` is `offline`/`reconnecting`: the toggle is applied optimistically and stored in `outbox` (`Map itemId → done`, the last value wins, persisted to `store` key `shop_outbox_<listId>`). No rollback, no shake, no toast.
- Queued rows get `data-queued` and `aria-description="ממתין לחיבור"`. Look: `.item[data-queued] .check { outline: 1.5px dashed var(--ink-2); outline-offset: 2px; }` (a dashed halo around the normal filled or empty circle). Rows stay full contrast; no opacity.
- On `init` for the same list: **first** seed every queued value into `pending` (02 §6.2, no rollback timer yet) so the first render of that `init` already shows the queued state (no bounce back to the aisle and into the cart again); then send every queued `{type:'toggle', itemId, done}` in insertion order, start the normal pending timers, clear the outbox, and drop ids that no longer exist. If any queued id is missing, toast "חלק מהסימונים לא נשמרו". Echoes of a flush never trigger the all-done sheet (they are not live taps); the in-list "הכול בעגלה" state still renders.
- Everything else that writes (add, delete, qty, image, rename, reset, clear, paste, regroup) is **disabled** while offline, with the reason shown where the control is.

#### 6.3.7 Edit mode

02 §4 (two-line row; stepper `−`/value/`+` 44×40 each, value input 17 px `inputmode="decimal"`; camera and trash 44×40; delete is immediate with the server undo; one `setQty` 500 ms after the last step). **Addition:** an aisle tool between the spacer and the camera: a 44×40 `--fill` button showing the item's aisle emoji (`aria-label` "מחלקה: {שם}. העברה למחלקה אחרת"); it opens `aisleSheet` (05 §6.3 grid in a fit sheet, title "לאיזו מחלקה להעביר?", checked tile = current aisle) and sends `moveItem {itemId, …targetFor(key)}`, writes `shop_aisle_fix`, and shows the info toast "{name} · עכשיו ב{aisle}" (noun form: no verb agrees with the item name). The row then moves with the normal FLIP + `--row-land` tint. In the cart: delete tool only. Stepper rules 02 §5.

#### 6.3.8 Swipe

**None** (02 §10). No long-press menu.

### 6.4 The "בעגלה" (cart) section, the move, and the all-done moment

**03 is normative in full, with these overrides:**

#### 6.4.1 Section

- 07's section markup with `.aisle--cart`, `data-key="cart"`, rows in `<ul class="aisle-card items" data-box="cart">`, always last inside `#list`, created once and kept (03 §3.1).
- Tile: `--accent-tint` bg with `i-cart` in `--accent-tint-ink`; count pill `--accent-tint` / `--accent-tint-ink`.
- Not rendered while empty; enters with the first departure, leaves after the last uncheck departs.
- Open by default; collapse remembered per device in `shop_cart_open` (`'0'` = collapsed); no animation on first paint; after expanding at the bottom of the page, `scrollIntoView({block:'start'})` the header.
- Order: `doneAt` descending; items with no `doneAt` after all stamped ones, in aisle order, then stored order (03 §2 `cartOrder`).
- Edit mode: header action **ניקוי העגלה** (`#cartClear`, `--danger` text, 44 px) → same handler as `#clearDoneBtn`.
- `aria-label` on the header button: "בעגלה, מוצר אחד" / "בעגלה, {n} מוצרים".

#### 6.4.2 Counts

Header count, pill digit and the progress **line** change on departure (`afterDepart(delta)`), never on tap; bump `scale 1 → 1.12 → 1`, 220 ms `--ease-out` (pill 1.08 / 260 ms); no bump on decrease; none under reduced motion.

#### 6.4.3 Flight (03 D5)

Only when the start and the destination rects are both inside the visible band (below `--nav-h`, above `--addbar-h`) and ≤ 75 % of the viewport apart; never in edit mode, never with a collapsed cart, never under reduced motion. Clone flies 320 ms `--ease-drawer` with a lift (`scale 1.02` + `--shadow-2` at 30 %), crossfades into the real row over the last 30 %, stagger 24 ms newest first (cap 5), `z-index: var(--z-fly)`. A new `flip()` or any scroll calls `finish()` on live flights.

#### 6.4.4 Cart pill

03 §6.2: `#cartPill`, fixed, inline-start (right, thumb side), `inset-block-end: calc(max(var(--addbar-h), env(safe-area-inset-bottom,0px)) + 12px)`, `z-index: var(--z-pill)`, 48 px, `--accent` / `--on-accent`, `--shadow-2`, `i-cart` + count. Shown when the cart has rows and `#ah-cart` is below the band. Hidden while `html.sheet-open`, while the add input is focused (`html[data-kbd]` or `document.activeElement === abInput`), and while `#abReceipt` is visible. Show/hide with `data-hidden` (enter 220 ms `--ease-out` from `translateY(12px) scale(.96)` + opacity; exit 160 ms). Tap: flush holds, expand the cart if collapsed, scroll to it. While visible it sets `--toast-pill-lift: 60px`.

#### 6.4.5 All-done

03 §8 timing (the finisher is captured at toggle time; `HOLD_LAST` 350 ms for a local last check; `Sheet.open('doneModal')` 350 ms **after departure**) + 08 §6 content (§6.6.4) + 03 §8.3 in-list "הכול בעגלה" state (`i-check` 28 px in `--accent`, title **הכול בעגלה**, sub **אפשר לגשת לקופה**; actions: **לעדכן בוואטסאפ** (`.btn-wa`, reopens the finisher sheet) when others exist, and **ניקוי העגלה** (neutral)). For someone else's finish: sub "{first} {סיים/סיימה} את הרשימה. הזדמנות אחרונה להוסיף מוצר", actions **הוספת מוצר** (`.btn-primary`, focuses `#abInput`) and **לשלוח ל{first} בוואטסאפ**.

---
### 6.5 Add bar, autocomplete, aisle chip, quantity, paste

**05 is normative in full, with these overrides:**

#### 6.5.1 Bar and materials

- `#addBar` lives directly before `</body>`, outside `#app`, `position: fixed; bottom: 0; z-index: var(--z-addbar)`, shown with `#app`, hidden on login. Present in view mode **and** edit mode. Inert while a sheet is open.
- The capsule field (52 px, radius 26) is **solid** `--surface-2` with `--shadow-2` (C22, no blur); the fade above the bar (05 §3.2 gradient to `--bg`) stays. Focus ring `0 0 0 2px var(--focus)`; error ring `--danger`.
- Input 17 px, `dir="auto"`, placeholder **"מה צריך לקנות?"**, `enterkeyhint="enter"`, `maxlength=80`, `role="combobox"`.
- Add button: 44 px circle, `--accent` / `--on-accent`, `i-plus`; paste button (empty field only): `i-list-add` in `--ink-2`.
- Keyboard ride: `transform: translate3d(0, calc(-1 * var(--kbd)), 0)`, 250 ms `--ease-drawer` only when the change is > 40 px (else none); set to `0ms` if it lags on a real iPhone.
- `pointerdown → preventDefault()` on every bar and panel control, so the keyboard never drops during multi-add (05 §4.4).

#### 6.5.2 Suggestions (best match nearest the thumb)

Panel above the bar, solid `--surface-2`, `--shadow-3`, radius 20, grows from the bar (`transform-origin: 50% 100%`, in 200 ms / out 140 ms `--ease-out`). Rows render **in priority order in the DOM**, reversed visually (`column-reverse`). Groups and caps:

1. **On this list** (max 2): normalized name equals/starts with the query. Badge **כבר ברשימה** + **+1** button, or **בעגלה** + **להחזיר**.
2. **Dictionary terms** (max 5): `CAT.suggest(q, 8)` → `{term, id}`, boosted by `shop_hist`; meta line = aisle name.
3. **מוצרים מהסופר** (max 4): `/api/catalog/search?q=&limit=8` → keep `!item.generic`; meta = `brand`; aisle = `item.cat`. 150 ms debounce, `AbortController`, 1200 ms timeout, LRU 50; on any failure the group is simply absent. "מחפשים בסופר…" row only after 400 ms.

No motion per keystroke. Match highlight via `CAT.normalize` (05 §5.3).

#### 6.5.3 Aisle chip and target resolution

Chip inside the field from 2 chars: `{emoji} {aisle name} ▾`, `--accent-tint` / `--accent-tint-ink`; low confidence (`confidence < 0.5` or `other`) = outlined `--control-border`, `--ink`; manual = `inset 0 0 0 1.5px var(--focus)`. Resolution order 05 §6.2 (manual → `shop_aisle_fix` → active suggestion → `CAT.classify`). The picker (05 §6.3) lists the 24 taxonomy aisles by `order`, then the list's custom categories (🏷️), then **מחלקה חדשה**. Replace 05 §6.4 with:

```js
function targetFor(key) {                    // key: taxonomy id, or 'cat:<name>' for a custom category
  if (key.startsWith('cat:')) {
    const name = key.slice(4), hit = state.find(c => c.name === name);
    return hit ? { catId: hit.id, catName: name } : { catName: name };
  }
  if (!CAT) return {};                                         // no client classifier: let the server's resolveCat classify
  return { catKey: CAT.byId(key) ? key : 'other' };            // server: catForKey finds the legacy-named category by its key
}
```

`addPasted` items: `{ name, qty, ...(key.startsWith('cat:') ? { cat: key.slice(4) } : { catKey: key }) }` (the category **name** comes from the key, never the item name).

#### 6.5.4 Quantity, duplicates, receipt, fresh row

- Quantity parsing 05 §7.1; the stepper pill and units 05 §7.2 (units chips `--accent` / `--on-accent` when selected).
- Duplicates 05 §8.2–8.3 (unchecked dup → qty +1 with undo; dup with a unit → "להוסיף בכל זאת"; dup in the cart → uncheck with undo).
- **Receipt pill** (`#abReceipt`): **dark HUD** colors (`--toast-bg` / `--toast-ink`, action `--toast-action`), above the bar at inline-start, 4 s, replaced in place with the 160 ms blur crossfade. Action **שינוי** opens the aisle picker for that item and sends **`moveItem {itemId, …targetFor(key)}`** (no fallback). The picker for a past item also offers **להסיר מהרשימה** (`--danger`).
- **Fresh row**: 05 §10.3 (`data-fresh`, `--row-land` tint 1400 ms, deferred until visible via `IntersectionObserver`; never on `init`, list switch or reconnect).
- Per-aisle add in edit mode: the "＋ הוספה ל{שם המחלקה}" row (05 §11) replaces every per-category `.add-row`.

#### 6.5.5 Paste sheet

05 §9.3 content (live preview grouped by aisle, per-row aisle chip, duplicates unchecked, bullets/numbering/WhatsApp prefixes stripped, header lines `…:` skipped, 300 cap) on the 06 controller: `#pasteModal`, `data-size="large"`, discard guard (`dismissible: () => !pasteText.value.trim()`, blocked dismiss → confirm "לוותר על הטקסט?"). Footer CTA **הוספת {N} מוצרים** / disabled **אין מה להוסיף**. One `addPasted`. Entry points: the bar's paste icon, the staples panel row, multi-line paste into the bar, the ⋯ tile.

#### 6.5.6 Errors and offline

`send()` fails → red ring, text kept, inline `#abMsg` "אין חיבור כרגע. המוצר לא נוסף." (no global toast). Offline > 2 s → add button `aria-disabled`, persistent `#abMsg` "אין חיבור כרגע. אפשר להוסיף כשהחיבור יחזור.", text can still be typed and is kept.

### 6.6 Sheets and dialogs

**06 is normative (controller §5–§7, anatomy §3, visual §4), with these overrides:**

#### 6.6.1 Look

- Sheet surface `--surface-2`, top radius `--r-xl` (22), `--shadow-3`, grabber 36×5. Scrim `--scrim` (stacked `--scrim-stacked`). Header **solid** `--surface-2`; the scroll-edge cue is the 0.5 px `--separator` line only (no blur, C22).
- Title 20/700 start-aligned; sub 15/1.45 `--ink-2`; close `.sheet-x` 30 px with a 44 px hit area at inline-end.
- Buttons `.sbtn` (52 px, radius 14, 17/600): `.sbtn-primary` `--accent`/`--on-accent`, `.sbtn-secondary` `--fill`/`--ink`, `.sbtn-plain` `--accent`, `.sbtn-danger` `--danger`/`--on-danger`, `.sbtn-danger-soft` `--danger-tint`/`--danger-tint-ink`, `.sbtn-wa` `--wa`/`--on-wa`. Disabled: `--fill` / `--ink-3`, no opacity. Busy: label hidden, 20 px `currentColor` spinner (0.7 s), other footer buttons disabled. Focus: `outline: 2.5px solid var(--focus); outline-offset: 2px` (no `color-mix` on focus).
- Fields `.sfield`: 52 px, 17 px, `--fill` bg, no border, focus = `--surface-2` bg + `inset 0 0 0 2px var(--accent)` (01 §8.3), invalid = `--danger` ring.
- Desktop (`(min-width: 640px) and (hover: hover) and (pointer: fine)`): centered dialog, radius 18, `scale .96 → 1` + opacity, in 220 ms `--ease-out`, out 150 ms; widths per 06 §4.4. Exception C35.

#### 6.6.2 Mechanics (06, unchanged)

Spring open ζ 1.0 / response 0.36 s; close ζ 1.0 / 0.28 s; drag release: dismiss if projected end > half the height or v > 500 px/s (spring to height with v₀), else snap back ζ 0.82 / 0.32 s with v₀; 8 px hysteresis; multi-touch guard; rubber-band above top; blocking sheets rubber-band both ways and nudge. `inert` under the top sheet, focus moved synchronously inside the opening gesture, Esc, history entry for Android back, focus return, `askConfirm`/`askText` always settle through `onClose`. Stack depth ≤ 3; parent pushed back `translateY(-8px) scale(.94)`.

#### 6.6.3 Inventory (every overlay, final)

| id | Variant | Content source | Notes |
|---|---|---|---|
| `actionsSheet` (new) | sheet / desktop popover | §6.1 | ⋯ |
| `accountSheet` (new) | sheet / desktop popover | §6.1 | theme, install, logout |
| `shareModal` | sheet, fit | 06 §8.2 | tabs **הקוד שלי** / **סריקת קוד**; QR on a white card in both themes; **שליחת קישור** (`navigator.share`) primary when supported, **העתקת קישור** → "הועתק" for 1.6 s; camera stops on every close path and on tab switch |
| `pasteModal` | large | §6.5.5 | discard guard |
| `imgView` | full-screen viewer | 06 §4.7 | `theme-color #000` while open |
| `doneModal` | sheet, fit | §6.6.4 | finisher / others |
| `membersModal` | sheet, fit | 06 §8.6 + 04 §6.4 | avatars by gender tokens; **הזמנת משתתפים** first; owner line "מנהל/ת הרשימה" by the owner's gender with `i-crown`; "· זה אתה / · זו את"; footer `.sbtn-danger-soft` **עזיבת הרשימה** / **מחיקת הרשימה** (`#leaveListBtn`) |
| `listsModal` | sheet, fit | 06 §8.7 | rows "3 מתוך 12 בעגלה · 2 משתתפים", check on the current list, "שלי" tag instead of 👑 |
| `promptModal` | compact, above the keyboard | 06 §8.8 + 07 §7 | inline footer (ביטול · OK); aisle chips for "מחלקה חדשה" |
| `confirmModal` | action sheet | 06 §4.6 | Cancel focused; `tone: 'danger' \| 'primary'`; copy in §9 |
| `installModal` | sheet, fit | 06 §8.10 | adds **כבר הוספתי** (`#installDone`) |
| `mergeModal` | large, **blocking** | 08 §4 content, 06 §8.11 mechanics | own items only, duplicates start unchecked "כבר ברשימה", target items read-only in a disclosure, discard opens a confirm |
| `aisleSheet` (new) | sheet, fit | 05 §6.3 grid | move an existing item (edit mode); `moveItem` |
| `alertModal` (new) | centered alert, **blocking** | 08 §8.6 | session expired / no access / left / list deleted; one button, no timer |
| `celebrate` | overlay, not a sheet | 08 §5.2 | §6.10 |

`existingModal` is removed (C14).

#### 6.6.4 Done sheet content (08 §6, ids from v2)

- Badge 64 px: circle `--check-fill` pops `scale .6 → 1` (360 ms `--ease-pop`), tick `--check-tick` draws 360 ms `--ease-out` from 140 ms. Reduced motion: static.
- **Finisher:** title **"סיימת! הכול בעגלה"**; sub **"לעדכן את {names} שאתה בדרך לקופות?"** / **"…שאת בדרך לקופות?"** (solo: **"קנייה טובה!"**); one `.sbtn-wa` per other member **"וואטסאפ ל{first}"** with text "סיימתי את הרשימה, בדרך לקופות. צריך עוד משהו?"; plain **"לפנות את העגלה לפעם הבאה"** (`clearDone`, no confirm, the undo toast follows after the sheet closes); secondary **סגירה**. Confetti (100 pieces from the badge) + `haptic('allDone')`.
- **Someone else finished:** title **"{first} סיים/סיימה את הרשימה"** (finisher's gender); sub "הזדמנות אחרונה להוסיף משהו לפני הקופות."; primary **הוספת מוצר** (closes, focuses `#abInput`); `.sbtn-wa` **"וואטסאפ ל{first}"** with text by the **viewer's** gender: "רגע לפני הקופות, אני מוסיף/מוסיפה עוד משהו לרשימה". No confetti, no haptic.
- Members with no numeric phone are skipped; if none remain, one button **שליחה בוואטסאפ** → `https://wa.me/?text=…`. Links: `target="_blank" rel="noopener"`.

### 6.7 Toasts

**08 §7 is normative, with these overrides:**

```css
.toast {
  position: fixed; z-index: var(--z-toast); inset-inline: var(--gutter); margin-inline: auto; max-inline-size: 420px;
  bottom: calc(max(var(--addbar-h), env(safe-area-inset-bottom, 0px)) + var(--kbd) + var(--toast-pill-lift) + 12px);
  min-block-size: 50px; padding: 12px 16px; padding-inline-end: 8px; border-radius: 16px;
  display: flex; align-items: center; gap: 10px;
  background: var(--toast-bg); color: var(--toast-ink); box-shadow: var(--shadow-2);   /* solid, both themes */
  font: 500 0.9375rem/1.35 var(--font-ui);
  transform: translateY(calc(100% + 16px)); opacity: 0; touch-action: none;
  transition: transform var(--dur-toast-in) var(--ease-drawer), opacity 240ms ease;
}
html.sheet-open .toast { bottom: calc(env(safe-area-inset-bottom, 0px) + var(--kbd) + var(--toast-lift) + 12px); }
.toast[data-open] { transform: none; opacity: 1; }
.toast[data-closing] { transition-duration: var(--dur-toast-out), var(--dur-toast-out); }
.toast-act { min-block-size: 44px; min-inline-size: 64px; padding-inline: 12px; border: 0; border-radius: 10px;
  background: rgba(255,255,255,.12); color: var(--toast-action); font: 700 0.9375rem/1 var(--font-ui); }
.toast-act:active { transform: scale(.95); background: rgba(255,255,255,.2); }
@media (prefers-reduced-motion: reduce) { .toast { transform: none !important; transition: opacity 200ms ease; } }
```

- One slot; priority error > undo > loading > success/info; lower priority queues (max 2), higher or equal replaces in place (120 ms blur crossfade, no slide).
- Durations: info/success 2400 ms, error 4500 ms, **undo 8000 ms**, loading until replaced. Pause while hidden, touched or focused.
- Swipe down dismisses (> 40 px or > 0.11 px/ms), 1:1 with pointer capture.
- `role="status" aria-live="polite" aria-atomic="true"`; errors switch to `role="alert"`. Never steals focus.
- **No toast on check/uncheck.** Exception: a row returned from the cart to an aisle that is off-screen → info "{name} שוב ב{aisle}".
- Queued while a sheet is open unless the sheet caused it (copy link, …); sheet errors render inline.

### 6.8 Connection status and blocking alerts

08 §8.2 state machine (grace periods: connecting 1500 ms, reconnecting 2000 ms; `offline` on `navigator.onLine === false`, 3 failed reconnects, or a cache-only boot; `recovered` for 1600 ms after a *visible* problem; `online` event → `connect()` now) shown with 04's placement:

| State | Meta-line dot | Floating pill `#connPill` (a `<button>`, tap = `connect()` now) |
|---|---|---|
| connecting (after 1.5 s) | `--control-border` | spinner + "מתחבר…" |
| live | `--brand` | hidden (sr-only text "מחובר, השינויים מתעדכנים אצל כולם") |
| reconnecting (after 2 s) | `--warn-ink` | `--warn-tint` bg, `--warn-ink` text, spinner + "מתחבר מחדש…" |
| offline | `--danger` | `--fill` bg, `i-offline` + "אין קליטה · מוצגת הרשימה השמורה" + "לנסות שוב" (stays until live) |
| recovered | `--brand` | `--accent-tint` bg, `--accent-tint-ink`, `i-check` + "מחובר שוב", 1600 ms |
| expired / no-access / deleted | — | hidden; blocking `alertModal` (08 §8.6), socket stops reconnecting |

Pill: solid `--surface-2` default, 36 px tall, `--r-pill`, `--shadow-2`, `top: calc(var(--nav-h) + 8px)`, centered; enter `opacity` + `translateY(-8px → 0)` 220 ms `--ease-out`, exit 160 ms; hidden while `html.sheet-open`. Spinner rotates 0.8 s; reduced motion: static ring at 60 % opacity. The state is mirrored to `html[data-conn]`.

Alerts (08 §8.6): **צריך להתחבר שוב** / **אין לך גישה לרשימה הזו** / **יצאת מהרשימה** / **{first} מחק/מחקה את הרשימה** (or **הרשימה נמחקה**), one button (**התחברות** / **לרשימה שלי**). The device that deleted the list sets `deletingListId` and shows no alert to itself.

### 6.9 Login and onboarding

**08 §1–§3 are normative, with these overrides:** tokens per §3.2 (CTA `--accent`/`--on-accent`; invite chip `--accent-tint`/`--accent-tint-ink`); `.ob` uses `min-height: 100dvh` and the safe areas; logo 72 px with `border-radius: 22.5%`; title `h1` "רשימת קניות" (step 2: "נעים להכיר"); phone field `type="tel" inputmode="tel" autocomplete="tel-national" dir="ltr"` aligned right; segmented **אתה | את** with no default (thumb `--surface-2` on a `--fill` track); 08's shake on validation errors is allowed (rare, user-initiated) and becomes a `--danger` ring under reduced motion. Phone normalization + the `972…` retry on 404 (08 §1.4). Join sequencing: merge resolves first, then the celebration; celebrate only on `isNewJoin` / `member_joined.wasNew`; `history.replaceState(null,'','/')` after any join.

### 6.10 Celebration, island, confetti

08 §5: join card for the joiner (`#celebrate`, `z-index: var(--z-celebrate)`, list stays interactive, auto-dismiss 3200 ms), **island** for everyone else (`#island`, top, solid `#1f2220` / dark `#2c302e`, `z-index: var(--z-island)`, 3000 ms, swipe up), single-canvas confetti (`z-index: var(--z-confetti)`, ≤ 200 particles, palette starts with `#1baf7a`), avatars by gender tokens (C16). **Reduced motion: no confetti at all;** cards fade only.

### 6.11 Live region, empty, loading, error states

- **One** polite region, present from load: `<div id="srLive" class="sr-only" role="status" aria-live="polite" aria-atomic="true"></div>`; `announce(t)` clears it then sets the text 60 ms later. Messages: own check "{name} בעגלה. נשארו {n}" (last: "{name} בעגלה. הכול בעגלה"); own uncheck "{name} שוב ברשימה, ב{aisle}"; batch departure (k ≥ 2) "{k} מוצרים עברו לעגלה"; add "הוספה ל{aisle}: {name}" / "נוספו {N} מוצרים". Remote checks are never announced.
- **Empty list** (no items): `i-cart` 28 px `--ink-2`, title **הרשימה ריקה**, sub **מה צריך לקנות? אפשר להקליד מוצר למטה או להדביק רשימה**, button **הוספת מוצר** (focuses `#abInput`).
- **All taken:** §6.4.5.
- **Loading:** before the first `init` with no cache: 3 skeleton sections (07 §5.6), static under reduced motion; header meta "טוען את הרשימה…".
- **Offline from cache:** list renders normally, conn pill `offline`, writes disabled per §6.3.6.
- **Image upload:** loading toast "מעלים תמונה…" → success "התמונה נשמרה" / error "התמונה לא נשמרה. {נסה/נסי} שוב כשתהיה קליטה".
- **Wake lock (P2):** while the list has remaining items, is visible and not in edit mode, `navigator.wakeLock?.request('screen')`; re-request on `visibilitychange`; release when everything is in the cart. No UI.

---
## 7. Motion spec (every animation)

Rules: only `transform`, `opacity` (plus `background-color`/`color`/`box-shadow` for state tints, `grid-template-rows` for collapse, `filter: blur(≤2px)` for crossfades). No `transition: all`, no `ease-in`. Frequent motion is interruptible: CSS **transitions** or **WAAPI**, never restart-from-zero `@keyframes` (allowed keyframes: spinners, skeleton pulse, the error shake, the one-shot login rise, `ab-swap`, `ab-fresh`). JS reads `REDUCED = matchMedia('(prefers-reduced-motion: reduce)')` once and on `change`, and checks it before every WAAPI call, confetti, flights, view transitions and smooth scrolls.

| # | What | Property | Duration · easing | Trigger | Interruption | Reduced motion |
|---|---|---|---|---|---|---|
| 1 | Button press (`.btn`, `.sbtn`, tiles, chips, pills) | `scale(.97)` (icon buttons `.94`, round add/step `.92`) + pressed tone | 100 ms `--ease-out` | `:active` (press, not release) | CSS transition retargets | tone only, no scale |
| 2 | Text button / sheet row press | opacity .45 / `--row-press` bg | 0 ms in, 150 ms `ease` out | `:active` | — | same |
| 3 | Item row press | `--row-press` bg; check `scale(.9)` | 100 ms `--ease-out`, starts 70 ms after pointerdown | pointerdown held, cancelled by > 8 px move / pointercancel | class removed → transition back | tint only |
| 4 | Check fill | `background-color`, ring | 180 ms `--ease-out` | commit (`click`) | retargets (double tap reverses smoothly) | 120 ms |
| 5 | Tick draw / undraw | `stroke-dashoffset` 1→0 / 0→1 | 200 ms `--ease-out`, delay 40 / 120 ms, no delay | commit | retargets | opacity 120 ms |
| 6 | Name greys + strike | `color`, `text-decoration-color` | 200 ms `ease` / 220 ms `--ease-out` | commit | retargets | 120 ms |
| 7 | Qty pill dims | opacity 1→.5 | 200 ms `ease` | commit | retargets | same |
| 8 | Remote caption "{first} לקחה" | opacity 0→1 | 160 ms `--ease-out` | remote flip | leaves with the row | same |
| 9 | Dwell | none (hold 900 / 350 / 1400 / last 350 ms) | — | commit | shared timer; postponed while a pointer is down or < 250 ms after scroll | **same** (safety) |
| 10 | Row leaves (ghost) | opacity 1→0, `scale(.98)` | 180 ms `--ease-out` | departure | fixed clone, finishes on its own | opacity only, 120 ms |
| 11 | Siblings close the gap (FLIP) | `translateY(Δ)` → none | 320 ms `--ease-drawer` | departure / any keyed reconcile | cancel, re-measure from the presentation value, restart | 0 ms (jump) |
| 12 | Row enters the cart | opacity 0→1, `translateY(-8px)`→0 | 240 ms `--ease-out`, delay 80 | departure, destination on screen | WAAPI cancel | opacity 150 ms |
| 13 | Row returns to its aisle | `translateY(+8px)`→0 + `--row-land` tint → `--surface` | 240 ms `--ease-out`; tint 1200 ms `--ease-out` | uncheck departure | tint transition retargets | opacity; **tint kept** |
| 14 | Flight category ↔ cart | translate + `scale(1.02)` + `--shadow-2` at 30 %, crossfade last 30 % | 320 ms `--ease-drawer`, stagger 24 ms (cap 5) | departure, both ends visible | `finish()` on re-flip or scroll | never |
| 15 | Count bump (aisle/cart header, pill) | `scale 1→1.12→1` (pill 1.08) | 220 ms (pill 260) `--ease-out` | count increases on departure | cancel + restart | none |
| 16 | Cart pill show / hide | opacity + `translateY(12px) scale(.96)` | in 220 ms, out 160 ms `--ease-out` | cart header crosses the band | `data-hidden` transition retargets | opacity 150 ms |
| 17 | Pill digit roll | old `translateY(0→-8px)`+fade, new `8px→0` | 160 ms `--ease-out` | count change | restart | text swap |
| 18 | Progress line | `scaleX(var(--p))` | 320 ms `--ease-out` | departure | retargets | instant |
| 19 | Rejected toggle | `translateX` 0,−4,4,−3,3,0 px (WAAPI) | 240 ms `--ease-out` | send failed / 5 s no echo | cancel | 400 ms `--danger` ring flash |
| 20 | Aisle collapse / expand | `grid-template-rows` 1fr↔0fr + opacity; chevron rotate | expand 300 ms `--ease-drawer`, collapse 220 ms `--ease-out`; opacity 200/140; chevron 220 ms | header tap | attribute flip reverses from current height | opacity 150 ms; rows + chevron instant |
| 21 | Peek line appears | opacity | 180 ms `--ease-out`, delay 60 | collapse | — | none |
| 22 | Section leaves / enters | `grid-template-rows`, `margin-block-end`, opacity | leave 260 ms `--ease-in-out`; enter 280 ms `--ease-drawer` | last item departs / first item arrives | remove the class → reverses | opacity 150 ms, then remove |
| 23 | Aisle head becomes stuck | bg `--bg` + hairline | 160 ms `--ease-out` | IntersectionObserver | — | same |
| 24 | Re-sort move | translate (FLIP) on-screen rows; moved rows `--row-land` fades | 320 ms `--ease-in-out`; tint 900 ms from 200 ms | `recategorize` result / its undo | WAAPI cancel | no move; tint kept |
| 25 | Fresh row (added) | `--row-land` bg fade; own name `translateY(-4px)`+opacity | 1400 ms `--ease-out`; 260 ms | new id in `state`, when visible | continues via negative delay | tint only |
| 26 | Nav material appears | `.nav-material` opacity | 220 ms `--ease-out` | content under the bar (IO) | retargets | same (opacity) |
| 27 | Compact title | opacity + `translateY(6px)`→0 | 220 ms `--ease-out` | large title under the bar (IO) | retargets | opacity 150 ms |
| 28 | Segmented thumb (theme, gender, share tabs) | `translateX` | 240 ms `--ease-drawer` | selection | retargets | instant |
| 29 | New member face | opacity + `scale(.9)`→1 | 260 ms `--ease-out` | `member_joined` | — | none |
| 30 | Connection pill | opacity + `translateY(-8px)`→0 | in 220 ms, out 160 ms `--ease-out` | state machine | retargets | opacity |
| 31 | Add bar rides the keyboard | `translate3d(0, -var(--kbd))` | 250 ms `--ease-drawer` when Δ > 40 px, else 0 | `visualViewport` | follows the next frame | 0 ms |
| 32 | Add/qty/chip buttons appear | `scale(.9)`+opacity → 1 | 200 ms `--ease-out` (`@starting-style`) | first character | — (disappear instantly) | opacity 120 ms |
| 33 | Suggestion / picker panel | opacity + `translateY(8px) scale(.98)`, origin bottom | in 200 ms, out 140 ms `--ease-out` | focus / blur / add | retargets; mode switches are instant | opacity 120 ms |
| 34 | Aisle chip label change | opacity .2→1 + blur 2 px→0 | 160 ms `ease`, ≤ once per 120 ms | classified aisle changes | — | none |
| 35 | Add receipt | in `translateY(6px)`+opacity; replace = blur crossfade; out | 200 / 160 / 140 ms `--ease-out` | add | replaced in place | opacity |
| 36 | Sheet open / close / drag | `translateY` via rAF spring; scrim opacity tied to progress | open ζ 1.0, response 0.36 s; close ζ 1.0, 0.28 s; release spring with v₀; snap-back ζ 0.82, 0.32 s | open/close/drag | grab mid-flight from `spring.value`; reverse keeps velocity | fade 180 ms in / 150 ms out; drag still 1:1 |
| 37 | Stacked parent push-back | `translateY(-8px) scale(.94)` × child progress | same spring as the child | child opens | tied to the child | dim only |
| 38 | Blocking nudge (merge, alerts) | `translateY` impulse to −14 px | spring ζ 0.5, 0.25 s | Esc / scrim / back | — | 300 ms `--danger` outline flash |
| 39 | Desktop dialog / popover | opacity + `scale(.96)`→1 (popover origin = trigger corner) | 220 / 160 ms in, 150 ms out `--ease-out` | open/close | CSS retargets | opacity |
| 40 | Share tabs panel swap | crossfade + blur 2 px | 180 ms `--ease-out` | tab | — | instant |
| 41 | "העתקת קישור" → "הועתק" | blur crossfade, fixed width | 160 ms | copy | — | text swap |
| 42 | QR viewfinder | scan line `translateY` loop (camera on only); corners `scale 1.04` on success | 1.8 s linear; spring ζ 0.7 | scanning / found | stops with the camera | no line, no scale |
| 43 | Toast | `translateY(100%+16px)`→0 + opacity; replace = blur crossfade | in 320 ms `--ease-drawer`, out 200 ms; replace 120 ms | show / hide | `data-open` retargets; swipe 1:1 | opacity 200 ms |
| 44 | Island (someone joined) | from the top `translateY` + opacity | in 320 ms `--ease-drawer`, out 200 ms | `member_joined.wasNew` | swipe up | opacity |
| 45 | Join card | opacity + `translateY(12px) scale(.96)`→1; avatars `scale(.85)`→1 stagger 50 ms | 320 ms `--ease-out`; avatars 360 ms `--ease-pop` | first join | tap closes | opacity 200 ms |
| 46 | Confetti | canvas physics, ≤ 200 particles, ~2 s | rAF | join card / finisher's done sheet | `visibilitychange` drops all | **none** |
| 47 | Done badge | circle `scale(.6)`→1; tick draw | 360 ms `--ease-pop`; 360 ms `--ease-out` from 140 ms | sheet settles | — | static |
| 48 | Login first paint / step 2 | `translateY(8px)`+opacity, stagger 40 ms; CTA FLIP | 320 / 280 ms `--ease-out`; FLIP 280 ms `--ease-in-out` | load / 404 | — | opacity 200 ms |
| 49 | Login → app | login `scale(.98)`+fade; app fade, 60 ms later | 220 / 240 ms `--ease-out` | auth success | — | opacity |
| 50 | Theme switch | View Transition cross-fade | 200 ms `ease` | segmented control | — | instant |
| 51 | Spinners | rotate | 0.7 s linear | busy | — | 1 s per turn |
| 52 | Skeleton | opacity 1↔.55 alternate | 1.2 s `ease-in-out` | loading with no cache | removed on state | static |
| 53 | Install nudge dismiss | opacity | 160 ms `--ease-out`, then `hidden` (layout shift not animated) | ✕ | — | same |
| 54 | Image viewer | FLIP from the thumb (spring ζ 1, 0.35 s) or `scale(.94)`→1; drag either way | spring | open / drag | velocity handoff | crossfade |
| 55 | Scroll to cart / row / top on all-done | `scrollIntoView` smooth | browser | pill tap, expand at bottom, "הצגה" | user scroll wins | `behavior:'auto'` |

**Not animated, on purpose:** suggestions per keystroke, panel mode switches, keyboard-initiated toggles beyond the check itself, the large title, edit-mode on/off layout, category counts on tap, sheets' content height changes, list switch.

**Haptics (C32):** `haptic(kind)` = `navigator.vibrate?.(pattern)` behind a feature check, fired in the click handler on the same frame as the visual: `check 10`, `uncheck 6`, `add 8`, `step 5` (qty hold-repeat), `sheetDismiss 8` (once per drag, crossing the threshold), `qr 8`, `error [30,40,30]` (rejected toggle only), `allDone [12,60,18]` (finisher only). Never for remote changes, loads, edit tools or navigation. iOS has no Vibration API; the optional hidden `switch` checkbox trick (02 §3.6) ships only after a real-iPhone test.

---

## 8. Information architecture: where everything lives now

### 8.1 Every SPEC §6 / §8 feature

| Feature (SPEC) | v2 place | v3 place | Taps from the list |
|---|---|---|---|
| New-user login: name, gender, phone (§6.1) | login card | phone first; name + **אתה \| את** only on 404 (§6.9) | — |
| Existing user "משתמש קיים? לחץ כאן" (§6.1) | modal | **removed**: step 1 of the same card | — |
| Token saved, welcome toast (§6.1) | toast | toast "ברוך שובך, {first}" / "ברוכה השבה, {first}" (skipped when a join celebration plays) | — |
| Logout (§6.1, §8 #3) | toolbar 🚪 | account sheet → **התנתקות** + confirm | 2 + confirm |
| Logo, title "רשימת קניות" (§6.2) | header | logo on login/icon/favicon; large title = list name | 0 |
| User chip with name | header | account avatar (initial); full name in the account sheet | 1 |
| Live dot "מחובר"/"מתחבר מחדש…" | header | meta-line dot + floating pill when not live (§6.8) | 0 |
| Theme toggle (`shop_theme`) | header 🌙 | account sheet → **מראה: אוטומטי · בהיר · כהה** | 2 |
| Progress "X/Y נלקחו" | header | "{done} מתוך {total} בעגלה" + 2 px line on the nav | 0 |
| Edit mode ✏️/✔️ | toolbar | nav **עריכה / סיום** | 1 |
| Share 🔗 (QR, link, copy, scan) (§6.6) | toolbar | ⋯ → **הזמנה לרשימה**; "הזמנה" pill on a solo list; people sheet → **הזמנת משתתפים** | 2 (1 solo) |
| Members 👥 (§6.7) | toolbar | facepile in the meta line; ⋯ → **משתתפים** | 1 |
| Add to home screen 📲 (§6.9) | toolbar + banner | account sheet → **הוספה למסך הבית**; one-line install nudge after first login | 2 |
| Add category ➕ | toolbar (`prompt`) | ⋯ → **מחלקה חדשה** (aisle chips + free text); edit mode "＋ מחלקה חדשה" row at the end of the list; add-bar picker → **מחלקה חדשה** | 2 |
| Paste list 📋 (edit only) (§6.4) | toolbar | add-bar paste icon (empty field); staples panel; multi-line paste; ⋯ → **הדבקת רשימה**. Any mode | 1 |
| Clear checked 🗑️ (edit only, §8 #4) | toolbar | ⋯ → **ניקוי העגלה** (any mode); cart header in edit mode; done sheet; in-list "הכול בעגלה" | 2 + confirm + undo |
| Reset 🔄 (edit only) | toolbar | ⋯ → **ריקון הרשימה** | 2 + confirm + undo |
| Category card with counter (§6.2) | card "done/total" | aisle section, sticky header, **remaining** count, collapsible, hidden when empty | 0 |
| Check circle → done + strike | 24 px circle only | whole row; dwell; moves to **בעגלה**; tap there to return | 1 |
| Qty `×N` | text | pill `×N` (`bdi`) | 0 |
| Image 🖼️ (§6.5) | inline emoji | 44 px thumbnail button → full-screen viewer | 1 |
| Smart add + qty + "מזוהה:" hint (edit only) | top card | bottom **add bar**, always; inline qty parsing; aisle chip; suggestions incl. supermarket products | 0 (focus) |
| Per-item qty field (edit) | inline | stepper on the second row line (edit mode) | edit + 1 |
| Per-item 📷 upload (edit, `/api/img`) | inline | camera tool on the second line | edit + 1 |
| Per-item ✕ delete (edit, undo) | inline | trash tool on the second line; undo toast | edit + 1 |
| Per-category add row (edit) | in every card | "＋ הוספה ל{מחלקה}" row → add bar with the aisle preset | edit + 1 |
| Empty list "הרשימה ריקה — הוסיפו מוצרים" | text | empty state + **הוספת מוצר** (focuses the add bar) | — |
| Auto-categorisation (§6.3) | client keywords, 5 categories | `ShopCategories.classify` on 24 aisles (client) + server `resolveCat`; aisle chip; picker; `shop_aisle_fix` | — |
| Join via `/l/<id>` + celebration (§6.6) | confetti overlay for all | join card for the joiner, island for others, merge first | — |
| Merge previous list (§6.6) | blocking modal | blocking merge sheet (own items only) | — |
| Leave list 🚪 (§6.7) | members modal | people sheet footer; ⋯ → **עזיבת הרשימה** | 2 + confirm |
| Delete list (owner, §8 #15) | members modal | people sheet footer; ⋯ → **מחיקת הרשימה** | 2 + confirm |
| Rename / delete category (§8 #15) | edit ✏️/🗑️ | edit mode: aisle header tools | edit + 1 |
| List finished: confetti, modal, WhatsApp (§6.8, §8 #17) | modal | done sheet (finisher / others) + in-list "הכול בעגלה" | — |
| Install modal + "להתקין עכשיו" (§6.9) | modal | install sheet (`#pwaInstallBtn` hero when `beforeinstallprompt`) + **כבר הוספתי** | — |
| List switcher (§8 #10) | header select | large title button; ⋯ → **הרשימות שלי** | 1 |
| Undo toast (§8 #4) / `undo_failed` | 6 s toast | 8 s undo toast; error toast | — |
| `member_left` toast (§8 #16) | toast | toast "{first} עזב/עזבה את הרשימה" | — |
| `kicked`, `list_deleted`, 4001, 4003 (§8) | toast/redirect | blocking alerts with one button | — |
| Offline cached view (§8 #11) | read-only | cached list + offline pill; **checks queue offline** (§6.3.6) | — |
| `theme-color` per theme (§8 #20) | JS | head script + `applyTheme()`, page-matched values | — |
| **New:** cart section, cart pill | — | §6.4 | 0 |
| **New:** re-sort into aisles | — | suggestion card; ⋯ → **סידור לפי מחלקות** | 1–2 |
| **New:** move an item to another aisle | — | right after adding: receipt **שינוי**; any time: edit mode → aisle tool on the item's second line → `aisleSheet` → `moveItem` (pins it, so re-sort leaves it alone) | 1 / edit + 2 |

### 8.2 Removed, renamed and new ids (delete the JS line in the same edit, or the script stops at load)

| Old id / element | Fate |
|---|---|
| `existingModal`, `existingBtn`, `existingCancel`, `existingConfirm`, `existingPhone` | **removed** with their handlers and the `existingBtn` listener (C14) |
| `genderM`, `genderF`, `bindGenderButtons()` | **removed**; radios `gM`/`gF` inside `.seg` (08 §1.2) |
| `themeToggle`, `themeIcon` + handler | **removed**; `#themeSeg` in the account sheet |
| `.toolbar` div | **removed**; its buttons keep their ids in new homes: `editBtn` (nav), `shareBtn`/`pasteBtn`/`addCatBtn` (⋯ tiles), `clearDoneBtn`/`resetBtn` (⋯ rows), `membersBtn` (facepile), `installBtn`/`logoutBtn` (account sheet) |
| `userName` | **kept**, now holds the initial inside the avatar; full name in `#accountName` |
| `listSwitch` | **kept**, is the large-title button; `renderListSwitch()` becomes `renderHeader()` |
| `live`, `liveText`, `progress` | **kept** in the meta line |
| `smartAdd`, `smartInput`, `smartQty`, `smartBtn`, `smartHint`, `smartAddItem()`, `detectCategory()` | **removed**; `#addBar`, `#abInput`, `#abChip`, `#abQty`, `#abAdd`, `#abPaste`, `#abPanel`, `#abReceipt`, `#abMsg` (05 §3.1); classification via `ShopCategories` |
| per-category `.add-row` builder in `render()` | **removed**; "＋ הוספה ל{מחלקה}" row |
| `scanStop` | **removed** (tab switch stops the camera) |
| `pasteCancel` | **removed** (✕/drag/Esc) |
| `shareClose`, `membersClose`, `listsClose`, `installClose`, `imgViewClose` | **kept** on `.sheet-x`; their `.onclick` lines deleted (controller closes) |
| `doneClose`, `promptOk/Cancel`, `confirmOk/Cancel`, `mergeApply/Discard`, `leaveListBtn`, `pasteApply`, `shareCopy`, `scanBtn`, `pwaInstallBtn` | **kept**, restyled `.sbtn` |
| `ibDone`, `ibClose`, `ibSteps`, `buildIbSteps()` | `ibDone` = "איך?" (opens install sheet); `ibClose` = dismiss; `ibSteps`/`buildIbSteps()` **removed** (one-line nudge) |
| `celebrateTitle`, `celebrateMsg` | **kept** on `.cel-title`, `.cel-msg` |
| `doneMsg`, `doneWaList` | **kept** on the done sheet's sub and actions container |
| **New** | `nav`, `accountBtn`, `moreBtn`, `navTitle`, `navTitleMain`, `navTitleSub`, `progressFill`, `heroSentinel`, `listTitle`, `invitePill`, `connPill`, `actionsSheet`, `accountSheet`, `menuMembers`, `menuLists`, `menuRegroup`, `menuLeave`, `accountName`, `accountPhone`, `themeSeg`, `installDone`, `addCatRow`, `cartPill`, `cartClear`, `ah-cart`, `srLive`, `island`, `alertModal`, `mergeErr` |

### 8.3 localStorage keys (all through the existing `store` try/catch wrapper)

Existing: `shop_token`, `shop_theme` (now also "absent = auto"), `shop_list`, `shop_cache`, `shop_install_done`. New: `shop_last_phone`, `shop_collapsed`, `shop_cart_open`, `shop_aisle_fix` (≤ 300), `shop_hist` (≤ 200), `shop_regroup_snooze`, `shop_outbox_<listId>`. Storage failure never breaks a flow.

---
## 9. Hebrew microcopy (master table)

Rules (08 §9): before login, plural or impersonal (הזינו, נסו, בחרו). After login, singular forms gendered by the viewer through `g(m,f)`; sentences about another person use **that** person's gender through `gOf(p,m,f)`. Item names can be feminine or plural, so **no verb agrees with `{name}`**: use nouns, colons or "·". Labels are nouns/infinitives (no gender). "מוצר/מוצרים", "מחלקה", "הכול". Number agreement: 1 → "מוצר אחד", otherwise digits. No emoji or ✓ inside strings. At most one exclamation mark per moment, none in errors. `{first}` = first name, `{names}` = `joinNames()`.

| Area | Key | Text (m / f where it differs) |
|---|---|---|
| **Header** | large title (1 list) | רשימת קניות |
| | meta | טוען את הרשימה… · אין עדיין מוצרים · {done} מתוך {total} בעגלה · הכול בעגלה · מצב עריכה |
| | compact sub | {done} מתוך {total} |
| | edit button | עריכה / סיום |
| | aria: ⋯ / account | פעולות לרשימה / החשבון שלי |
| | facepile aria | {n} משתתפים ברשימה (2: שני משתתפים ברשימה) |
| | solo pill | הזמנה |
| | install nudge | להוסיף את הרשימה למסך הבית? · איך? · aria ✕: לא עכשיו |
| **⋯ sheet** | tiles | הזמנה לרשימה · הדבקת רשימה · מחלקה חדשה |
| | rows | משתתפים · הרשימות שלי · סידור לפי מחלקות · ניקוי העגלה · ריקון הרשימה · עזיבת הרשימה / מחיקת הרשימה |
| | offline line | אין חיבור, אפשר רק לצפות |
| | close | סגירה |
| **Account sheet** | rows | מראה (אוטומטי · בהיר · כהה) · הוספה למסך הבית · התנתקות |
| **List** | aisle header aria | {שם}, מוצר אחד נותר · {שם}, {n} מוצרים נותרו · {שם}, אין מוצרים שנותרו |
| | peek tail | ועוד אחד · ועוד {k} |
| | edit: all taken / empty | כל המוצרים כאן כבר בעגלה · אין כאן מוצרים עדיין |
| | edit add rows | ＋ הוספה ל{מחלקה} · ＋ מחלקה חדשה |
| | aisle tools aria | שינוי שם המחלקה {שם} · מחיקת המחלקה {שם} |
| | empty list | הרשימה ריקה · מה צריך לקנות? אפשר להקליד מוצר למטה או להדביק רשימה · הוספת מוצר |
| **Row** | qty sr suffix | , כמות {qty} |
| | thumb / tools aria | צפייה בתמונה של {name} · כמות של {name} · הפחתת כמות · הוספת כמות · הוספת תמונה / החלפת תמונה · מחלקה: {שם}. העברה למחלקה אחרת · מחיקת {name} |
| | remote caption (toggler's gender) | {first} לקח / {first} לקחה · {first} החזיר / {first} החזירה |
| | queued (sr) | ממתין לחיבור |
| **Cart** | header / aria | בעגלה · בעגלה, מוצר אחד · בעגלה, {n} מוצרים |
| | pill aria | מוצר אחד בעגלה. מעבר לעגלה · בעגלה {n} מוצרים. מעבר לעגלה |
| | edit action | ניקוי העגלה |
| | all taken (me) | הכול בעגלה · אפשר לגשת לקופה · לעדכן בוואטסאפ · ניקוי העגלה |
| | all taken (other finished) | {first} סיים / סיימה את הרשימה. הזדמנות אחרונה להוסיף מוצר · הוספת מוצר · לשלוח ל{first} בוואטסאפ |
| **Add bar** | placeholder / aria | מה צריך לקנות? · הוספת מוצר לרשימה · הוספה · הוספת כמה מוצרים |
| | chip aria | מחלקה: {שם}. הקשה לשינוי |
| | picker | באיזו מחלקה? · נזכור את הבחירה בפעם הבאה · מחלקה חדשה · להסיר מהרשימה |
| | groups / badges / buttons | מוצרים מהסופר · מחפשים בסופר… · כבר ברשימה · בעגלה · ‎+1‎ · להחזיר |
| | staples | נפוצים אצלכם / נפוצים · הדבקת רשימה שלמה |
| | qty | כמות · פחות · יותר · יח׳ · ק״ג · גרם · ליטר · אריזות |
| | receipts | {name} · {emoji} {מחלקה} — שינוי · נוספו {N} מוצרים — הצגה · {name} כבר ברשימה · עכשיו ×{N} — ביטול · {name} כבר ברשימה — להוסיף בכל זאת · חזרה מהעגלה לרשימה: {name} — ביטול |
| | errors | צריך גם שם מוצר · אין חיבור כרגע. המוצר לא נוסף. · אין חיבור כרגע. אפשר להוסיף כשהחיבור יחזור. |
| **Paste sheet** | title / sub | הוספת כמה מוצרים · מדביקים רשימה מוואטסאפ או מהפתקים — מוצר בכל שורה או מופרדים בפסיק. כמות: ״3 חלב״. |
| | preview / cap | יתווספו {N} מוצרים ב-{M} מחלקות (יתווסף מוצר אחד · במחלקה אחת) · הרשימה תופיע כאן, מחולקת למחלקות · אפשר להוסיף עד 300 מוצרים בבת אחת |
| | CTA | הוספת {N} מוצרים · הוספת מוצר אחד · אין מה להוסיף |
| | discard confirm | לוותר על הטקסט? · מה שהודבק לא יישמר. · לוותר |
| **Re-sort** | card | אפשר לסדר את הרשימה לפי המחלקות בסופר · {n} מוצרים יעברו למחלקה המתאימה · מוצר אחד יעבור למחלקה המתאימה · נאחד את הקטגוריות הישנות למחלקות של הסופר · לסדר עכשיו · לא עכשיו |
| | states | מסדר… · הכול כבר מסודר לפי מחלקות · לא הצלחנו לסדר. כדאי לנסות שוב · צריך חיבור כדי לסדר |
| **Category sheets** | prompt titles | מחלקה חדשה · שינוי שם המחלקה · או שם משלכם · הוספה · שמירה |
| | errors / toasts | כבר יש מחלקה בשם הזה · המחלקה "{שם}" נוספה |
| **Confirms** (title · body · OK; Cancel = ביטול) | clear cart | לנקות את העגלה? · {n} המוצרים שבעגלה יימחקו מהרשימה אצל כל המשתתפים. אפשר לבטל מיד אחרי. · ניקוי |
| | reset | לרוקן את כל הרשימה? · כל המחלקות והמוצרים יימחקו אצל כל המשתתפים. אפשר לבטל מיד אחרי. · ריקון |
| | delete category | למחוק את "{שם}"? · המחלקה והמוצר שבה יימחקו מהרשימה אצל כל המשתתפים. / המחלקה ו-{n} המוצרים שבה יימחקו מהרשימה אצל כל המשתתפים. · מחיקה |
| | leave list | לעזוב את הרשימה? · הרשימה תיעלם אצלך. אפשר לחזור דרך קישור השיתוף. · עזיבה |
| | delete list | למחוק את הרשימה? · הרשימה וכל המוצרים יימחקו לצמיתות, גם אצל {n} המשתתפים האחרים. אי אפשר לבטל. · מחיקה |
| | logout | להתנתק מהמכשיר הזה? · אפשר להתחבר שוב בכל רגע עם מספר הטלפון. · התנתקות |
| | merge discard | למחוק את {N} המוצרים? · הרשימה הקודמת תימחק, ואי אפשר יהיה לשחזר אותה. · למחוק |
| **Toasts** | undo labels (server `undoable`) | item: "{name}" נמחק · cat: המחלקה נמחקה · clearDone: {n} מוצרים הוסרו מהעגלה (1: מוצר אחד הוסר מהעגלה) · reset: הרשימה רוקנה · recategorize: הרשימה סודרה לפי מחלקות — action **ביטול** |
| | undo result | בוטל · אי אפשר לבטל, מישהו שינה את הרשימה בינתיים |
| | row | {name} שוב ב{מחלקה} · {name} · עכשיו ב{מחלקה} · הסימון לא נשמר. כדאי לנסות שוב · חלק מהסימונים לא נשמרו |
| | system | הקישור הועתק · מעלים תמונה… · התמונה נשמרה · התמונה לא נשמרה. נסה / נסי שוב כשתהיה קליטה · אין קליטה, השינוי לא נשמר · {first} עזב / עזבה את הרשימה · יצאת מהרשימה · הרשימה הזו כבר אצלך · מצטרפים לרשימה… · לא הצלחנו להצטרף. בדוק / בדקי את הקליטה — לנסות שוב |
| | welcome | ברוך שובך, {first} / ברוכה השבה, {first} · נעים להכיר, {first}! הרשימה שלך מוכנה |
| **Connection** | pill | מתחבר… · מתחבר מחדש… · אין קליטה · מוצגת הרשימה השמורה · לנסות שוב · מחובר שוב |
| | sr / aria | מחובר, השינויים מתעדכנים אצל כולם · החיבור נפל, מתחבר מחדש · אין קליטה. מוצגת הגרסה האחרונה של הרשימה |
| | alerts | צריך להתחבר שוב · החיבור במכשיר הזה פג. הרשימות שלך שמורות ומחכות לך. · התחברות // אין לך גישה לרשימה הזו · ייתכן שהרשימה נמחקה או שיצאת ממנה. // יצאת מהרשימה · יצאת מהרשימה הזו ממכשיר אחר. // {first} מחק / מחקה את הרשימה · הרשימה והמוצרים שבה כבר לא זמינים. // הקישור לא פעיל · ייתכן שהרשימה נמחקה. אפשר לבקש קישור חדש ממי ששלח אותו. — button: לרשימה שלי |
| **Login** | step 1 | רשימת קניות · רשימה אחת לכל הבית, שמתעדכנת אצל כולם ברגע. · טלפון · המשך |
| | step 2 | נעים להכיר · עוד שני פרטים והרשימה מוכנה. · שם · השם שיופיע לשותפים · איך לפנות אליך? · אתה \| את · יצירת הרשימה |
| | invite mode | הוזמנת לרשימה משותפת · אחרי הכניסה הרשימה תופיע אצלך ותתעדכן אצל כולם. · עוד שני פרטים ונכנסים לרשימה. · הצטרפות לרשימה |
| | errors | הזינו מספר טלפון · המספר קצר מדי. בדקו שהוא מלא · איך קוראים לך? · בחרו איך לפנות אליכם · אין חיבור לאינטרנט. נסו שוב כשתהיה קליטה · משהו השתבש. נסו שוב |
| | footer | בלי סיסמה. מספר הטלפון מזהה אותך ברשימה ומאפשר לשותפים לשלוח לך וואטסאפ. |
| **Join / merge** | celebration | מזל טוב! · אתה עכשיו מסונכרן עם {names} / את עכשיו מסונכרנת עם {names} · כל שינוי ברשימה יופיע אצל כולם מיד. |
| | island (joiner's gender) | {first} הצטרף לרשימה / {first} הצטרפה לרשימה |
| | merge | מה לעשות עם הרשימה הקודמת? · הצטרפת לרשימה משותפת. ברשימה שלך היו {N} מוצרים. סמן / סמני מה להעביר אליה. · {n} מתוך {N} נבחרו · בחירת הכול / ניקוי הבחירה · מה כבר יש ברשימה המשותפת ({count}) · להעביר {n} מוצרים / להעביר מוצר אחד / להמשיך בלי להעביר · הרשימה הקודמת תימחק אחרי ההעברה. · לא להעביר כלום |
| | merge results | {n} מוצרים עברו לרשימה המשותפת · מוצר אחד עבר לרשימה המשותפת · הרשימה הקודמת נמחקה · לא הצלחנו להעביר את המוצרים. הרשימה הקודמת לא נמחקה. · מישהו הצטרף בינתיים לרשימה הקודמת שלך, אז היא נשארת כמו שהיא. |
| **Done sheet** | finisher | סיימת! הכול בעגלה · לעדכן את {names} שאתה בדרך לקופות? / …שאת בדרך לקופות? · קנייה טובה! · וואטסאפ ל{first} · לפנות את העגלה לפעם הבאה · סגירה |
| | others | {first} סיים / סיימה את הרשימה · הזדמנות אחרונה להוסיף משהו לפני הקופות. · הוספת מוצר · וואטסאפ ל{first} |
| | WA texts | finisher: סיימתי את הרשימה, בדרך לקופות. צריך עוד משהו? · others (viewer): רגע לפני הקופות, אני מוסיף / מוסיפה עוד משהו לרשימה |
| **Share** | sheet | שיתוף הרשימה · מי שיסרוק או יפתח את הקישור יצטרף לרשימה. · הקוד שלי · סריקת קוד · שליחת קישור · העתקת קישור · הועתק |
| | scan states | מבקשים גישה למצלמה… · כוונו את המצלמה אל קוד ה-QR · נמצא! מצטרפים לרשימה… · זה לא קוד של רשימת קניות · אין גישה למצלמה. אפשר לאשר אותה בהגדרות הדפדפן ולנסות שוב. · לנסות שוב · לא נמצאה מצלמה במכשיר הזה. · הסריקה לא נתמכת בדפדפן הזה. אפשר לפתוח את הקישור ששלחו לך. |
| **People / lists** | members | משתתפים · {N} אנשים ברשימה · רק אתה ברשימה / רק את ברשימה · הזמנת משתתפים · מנהל הרשימה / מנהלת הרשימה (owner's gender) · · זה אתה / · זו את (member's gender) |
| | lists | הרשימות שלי · {done} מתוך {total} בעגלה · {n} משתתפים (1: משתתף אחד) · שלי · לא הצלחנו לטעון את הרשימות · לנסות שוב |
| **Install** | sheet | הוספה למסך הבית · פותחים כמו אפליקציה, בלי דפדפן, וזה עובד גם בלי קליטה בסופר. · התקנה עכשיו · כבר הוספתי · האפליקציה כבר מותקנת · steps per 06 §8.10 (arrows as "←") |
| **SR announcements** | `announce()` | {name} בעגלה. נשארו {n} · {name} בעגלה. הכול בעגלה · {name} שוב ברשימה, ב{מחלקה} · {k} מוצרים עברו לעגלה · הוספה ל{מחלקה}: {name} · נוספו {N} מוצרים |

---

## 10. Accessibility and RTL (cross-cutting rules)

- **Semantics:** one `h1` per screen (login: "רשימת קניות"; app: the list title); `h2` for aisles, "בעגלה" and every sheet title. Rows are `<li>` in `<ul role="list">`; the row toggle is `<button role="checkbox" aria-checked>`; tools are siblings, never nested. Aisle and cart headers are `h2 > button[aria-expanded][aria-controls]`; collapsed bodies are `inert`.
- **Focus:** `:focus-visible { outline: 2.5px solid var(--focus); outline-offset: 2px }`; inside cards `outline-offset: -3px`. Never hidden under the nav or the add bar (`scroll-padding`, §4.3). Keyboard check → focus to the row now in the old slot, else the next aisle's first row, else `#ah-cart` (03 §5.4); uncheck in the cart → next cart row, else `#ah-cart`. Sheets: focus in on open, trapped, returned on close; destructive confirms focus **ביטול**. Remote changes never move focus, scroll or the keyboard (keyed reconcile + anchor compensation, 02 §6.3).
- **Targets:** every control ≥ 44×44 (use the 09 §5 `.hit::after` helper when the glyph is smaller); rows ≥ 56 px; ≥ 8 px between destructive and other controls.
- **Inputs:** ≥ 16 px computed (17 px designed); `type="text" inputmode="decimal"` for qty (no `type=number`); phone `type="tel" dir="ltr"` aligned right; visible labels on login fields.
- **Color never alone:** checked = fill + tick + strike (dwell) + position; connection = dot + text (sr text when live); gender = tint + name; destructive = red + verb.
- **Modes:** `prefers-reduced-motion` per the §7 column; `prefers-reduced-transparency` → nav solid; `prefers-contrast: more` → §3.1 block plus 1.5 px `--ink` outlines on cards, fields and buttons (09 §9.1) and unchecked item names at weight 500; `forced-colors: active` → 09 §9.2.
- **Text zoom:** sizes in `rem`; rows use `min-height`; at 200 % nothing clips and nothing scrolls horizontally at 320 px. The iOS Dynamic Type opt-in (09 §9.3) is **not** adopted this round (it changes `1rem` to 17 px on iOS and would need a full re-tune).
- **RTL:** logical properties everywhere, except safe-area paddings and the 50 %-centering helper (physical on purpose). `<bdi>` around user names, list and category names, browser names; `bdi dir="ltr"` around `×N`; counts `unicode-bidi: isolate`. Chevrons: collapse `rotate(90deg)` in RTL; "forward" chevrons point left (`.icon--dir`). Progress fills from the right. Install-step arrows "←" / "↓", never "→" or "◄".
- **Standalone PWA:** every sheet has a visible close or cancel; the offline pill is a reconnect button; `/l/<id>` ends on the list with no dead end.

---

## 11. Implementation checklist (ordered; the app must work after every step)

Run `BASE=http://localhost:<port> node tests/api.test.js` after **every** step; it must stay green (all changes here are client-side except step 0a). Use fake users only (`059XXXXXXX`).

0. **Prerequisites.**
   a. *(server agent)* Add `/js/categories.js` and `/js/category-data.js` to `STATIC` in `server/server.js` (§2.2). Without this nothing below can classify.
   b. `web/sw.js`: `CACHE = 'shop-v3'`; add both files to `SHELL` (§4.2).
   c. `<head>` per §4.1 (viewport, color-scheme, single `theme-color`, theme script before `<style>`); the two classifier `<script src>` tags **without `defer`** right before the inline app script; guard + `console.warn` when `ShopCategories` is missing.
1. **Foundations.** Paste the §3.1 token block and the aliases; spacing/radii/z/motion tokens; body/`.wrap`/safe-area baseline (§4.3) and the one `visualViewport` listener (§4.4); every input to 17 px; the icon sprite (§5); base `.btn`, `.icon-btn`, `.field`, `.check`, `.spinner`, `:focus-visible` (01 §8 with §3.2 overrides); `#srLive` + `announce()`. Update `applyTheme()` to the new `theme-color` values. *Check:* app looks restyled, nothing broken.
2. **Data and rendering (the core fix).** Normalizer (§2.3). Replace `render()`'s `innerHTML` rebuild with keyed reconcile of sections (07 §5.4) and rows (02 §6.1): `<li data-id>`, `.item-main` whole-row checkbox button, qty pill with `bdi`, thumb button. Optimistic toggle + `pending` (02 §6.2) + tap rules (§6.3.4). Sections sorted by `rank()`, remaining counts, hidden-when-done, sticky solid headers, collapse with `shop_collapsed`. *Check:* tapping a name toggles; two quick taps leave it checked; a remote change doesn't move focus.
3. **Cart and motion.** `holdIds`/shared departure timer, `flip()` with ghost/enter/land and scroll compensation (02 §3.3, §6.3) reordered per 03 §5.1; cart section (§6.4.1) with `cartOrder`; `afterDepart()` counts + progress line; flights (§6.4.3); cart pill; section leave/enter; all-done timing (`HOLD_LAST`, finisher captured at toggle) + in-list "הכול בעגלה". Reduced-motion branches.
4. **Sheet controller.** 06 §5–§7 `Sheet` + spring + drag; migrate **every** call site (06 §6.4); `askConfirm`/`askText` rewritten (06 §6.3) with the §9 copy; delete the removed ids' JS lines in the same edit (§8.2); `imgView`, `shareModal` (tabs, `stopScan` on every close), `listsModal`, `membersModal`, `promptModal`, `confirmModal`, `installModal`, `pasteModal` (still the old textarea until step 6).
5. **Header.** Nav, hero, meta line, facepile/invite pill, `actionsSheet` and `accountSheet` (§6.1), theme segmented control, install nudge, IntersectionObserver collapse, `--nav-h`; remove the toolbar, user chip, theme toggle and the 600 px banner.
6. **Add bar.** 05 with §6.5 overrides: bar, keyboard ride, focus keeping, suggestions (3 groups), aisle chip + picker + `shop_aisle_fix`, qty parsing + pill, duplicates, receipt with `moveItem`, fresh-row tint, staples, paste sheet with preview, offline states. Remove `#smartAdd`, `smartAddItem()`, `detectCategory()`, `parseQuantity()` (replaced), the per-category `.add-row`.
7. **Edit mode.** Two-line rows (stepper, aisle tool → `aisleSheet`, camera, trash), aisle header rename/delete, "＋ הוספה ל…" and "＋ מחלקה חדשה" rows, add-category chip picker, cart header "ניקוי העגלה", re-sort suggestion card + ⋯ row (`recategorize`, FLIP, undo).
8. **Onboarding and moments.** Phone-first login (+ `972` retry), join sequencing, merge sheet (08 §4 on 06), join card, island, canvas confetti, done sheet (§6.6.4).
9. **Feedback system.** Toast slot/priority/queue/swipe (§6.7); connection state machine, meta dot, conn pill, `html[data-conn]` (§6.8); blocking alerts; offline toggle outbox (§6.3.6); disabled-with-reason writes.
10. **Accessibility pass.** Headings, labels, focus rules (§10), forced-colors, contrast-more, reduced transparency; wake lock (P2).
11. **Verify.** Playwright at 390×844 and 320×640, light + dark, touch, with `emulate_media` for reduced motion / contrast / forced colors (09 §15 automatable list). Then the real-device list (§12.2). Remove nothing from `tests/`.

---

## 12. Acceptance

### 12.1 Cross-cutting (on top of each facet's own checklist: 01 §12, 02 §12, 03 §13.9, 04 §13, 05 §14.1, 06 §11, 07 §13, 08 §12, 09 §15)

1. At 390×844, 6 items, no nudge: the first aisle header starts ≤ 185 px from the top; every §8.1 action is reachable in ≤ 2 taps (+ confirm).
2. Tap anywhere on a row (including the name) toggles it; the thumbnail doesn't. Check 4 rows within 2 s: none moves until ~900 ms after the last tap, then all leave together; no wrong row is ever checked.
3. Two clicks 120 ms apart on one row: it ends **checked**, no other row changes (C6). A tap 600 ms later (still in the dwell) unchecks it in place with no movement.
4. Checked items appear in "בעגלה", newest first; tapping one returns it to its aisle with the green landing tint; the aisle reappears if it had collapsed away; the cart disappears when empty. Collapse state of the cart survives reload.
5. Categories render in supermarket walking order on a v1 `db.json` copy with legacy names (ירקות, מוצרי חלב, מקפיא, נלווים…); custom categories sit before "שונות". "חלב קוקוס" → שימורים, "שמנת לבישול" → מוצרי חלב וביצים, "שבבי שוקולד" → מוצרי אפייה, "טונה" → שימורים (classifier tests own the full list).
6. Add "קוטג׳" on a list with the legacy "מוצרי חלב" card: it lands in that card, no second dairy card. Receipt "שינוי" → another aisle moves the same item (`moveItem`), and "סידור לפי מחלקות" later leaves it there (pinned).
7. Airplane mode: check 3 items → they show checked with a dashed halo, no error; reconnect → they sync, halos disappear, other clients see them. Adding while offline is disabled with the inline reason.
8. No white text or white tick on `#1baf7a` or `#25d366` anywhere (computed-style scan); all text pairs ≥ 4.5:1, check ring and focus ring ≥ 3:1, both themes.
9. Only the nav bar uses `backdrop-filter` (computed-style scan with content scrolled).
10. Every sheet: opens with focus inside, closes by drag/Esc/back/scrim (except merge and alerts), returns focus; `await askConfirm()` resolves `false` after a drag-dismiss; the toast appears above the sheet footer.
11. `prefers-reduced-motion`: no transform animations running (`document.getAnimations()`), no confetti, dwell unchanged, tints kept.
12. Hebrew copy: no "פריט/פריטים", no "קטגוריה" in user-facing strings, "הכול" spelled with ו; gendered strings follow the right person in both genders.
13. `tests/api.test.js` passes against the server; a legacy page (`?session=` + `catIndex`) still toggles.
14. Re-check the 09 finding: one smart-add from the bar stores **one** item in `db.json` (not two).

### 12.2 Real device only (Chromium emulation can't show these)

iPhone Safari and installed PWA: no zoom on any input focus; no gray tap flash; the nav clears the notch and the status bar is legible in both themes; the add bar rides the keyboard without lag (else set the ride to 0 ms); focus stays in the add field across chip/qty/add taps; sheet drag and momentum feel right; the cart flight and FLIP don't stutter during momentum scroll. Android Chrome installed: back closes only the top sheet; the keyboard resizes the layout; no pull-to-refresh; haptics fire on check. Both: dark aisle at 50 % brightness and bright glare, one-handed with the right thumb.

---

## 13. Summary of requests to the server agent

| Priority | Request |
|---|---|
| **Blocking** | Serve `/js/categories.js` and `/js/category-data.js` from `STATIC`. |
| Recommended | **Keep aisle keys across renames:** `renameCat` should keep `c.key` unless the new name maps to a *different* taxonomy id; `recategorize` should keep a keyed category's current `name` instead of resetting it to the canonical one (only merge legacy aliases, i.e. names where `idForName(name) === key`). |
| Recommended | `state` broadcasts after `recategorize` and `undo`: add `op`, `by`, `byName`, `byGender` (enables the remote "X סידר/ה את הרשימה" toast and an exact FLIP trigger). |
| Optional | `name` in `undoable`; `by` (phone) in `list_deleted`; `{type:'undone'}` confirmation after a successful undo. |
| Not needed | `cat.aisle`, `regroup`, `moveItem`, `catKey`, `doneAt`, catalog search, `isNew` on auth: all exist or are unnecessary (§2.1). |

## 14. Deviations decided after QA (2026-12-04)

The QA pass (7 testers) found conflicts between this spec and real behaviour. The following overrides win over the sections they name:

- **Cart pill (§6.4.4):** sits at inline-end (left in RTL), away from the check column, and the list ends with a 64px reserve (`--pill-reserve`) so no row can stay under it. Hidden in edit mode.
- **Checked-row qty pill (§7 row 7):** changes colour (`--ink-2`, transparent fill, hairline) instead of fading to 0.5 opacity, which failed 4.5:1.
- **Toast while a sheet is open (§6.7):** the toast lifts above the sheet; when there is no room, non-error toasts are held (invisible, timer paused) until the sheet closes. An undo toast is dropped as soon as a newer `state` arrives.
- **Rename hint (§6.2.7):** removed. Renaming an aisle now keeps its taxonomy key on the server; renaming onto another aisle's name is refused (`aisle_exists`).
- **Category order (§13):** the server appends new categories; the client always sorts on render (`sortedCats`). Only "סדר לפי מחלקות" (`recategorize`) re-sorts the stored order, and it never touches custom aisles or items with `manual`/`pinned`.
- **Service worker:** page and app code race the network against a 2.5s timeout and fall back to cache, always as one version (`shop-v3.1`).
