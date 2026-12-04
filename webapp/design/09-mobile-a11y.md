# 09: Mobile-native and accessibility spec

Designer 09 of 10. Facet: safe areas, viewport, touch, standalone PWA, focus, screen readers, headings, motion and contrast preferences, RTL, and touch targets.

Skills applied: apple-design (response on press, spatial consistency, reduced motion, reduced transparency, increased contrast, Dynamic Type), emil-design-eng (press feedback, transitions over keyframes, hover gating, reduced motion means gentler motion rather than none), mobile-native (tap highlight, `dvh`, 16px inputs, overscroll, safe areas, `theme-color` per scheme, never disable zoom).

Scope: this file defines platform-layer and accessibility **requirements** that apply whatever visual direction the other designers choose. Where I name a token (for example `--accent-ink`), the visual-system spec may use another name. The contrast ratio and size constraints are binding. The names are not.

Primary context: one hand on a phone, inside a supermarket, poor or harsh light, in a hurry, possibly with a trolley in the other hand. Every rule below either serves that user or serves a user of assistive technology. Often both.

---

## 0. What I measured (current v2, Chromium at 390×844, touch emulation)

Audit script: Playwright against a local server with a fake user. These are facts from the current `web/index.html`, not estimates.

| # | Finding | Measured | Severity |
|---|---|---|---|
| A1 | **List items cannot be reached by keyboard or screen reader.** `.item` and `.check` are `<div>`s (tabIndex -1). No item appears in the Tab sequence. | Tab order: share, members, install, logout, add category, `BODY`, banner button, edit, and so on. No item. | Critical |
| A2 | **Toggle hit area is only the 24×24 circle.** `onclick` is on `.check`, so tapping the product name does nothing. This is the most frequent action in the app. | 24×24 | Critical |
| A3 | `render()` sets `listEl.innerHTML=''` on every state message (own **or remote**). Focus is destroyed and scroll anchoring breaks, so content jumps under the thumb when someone else edits. | code, `render()` | Critical |
| A4 | Theme toggle is a `<span>` and the install-banner close is a `<div>`. Neither is focusable or announced. | 35×33, 30×34 | High |
| A5 | Inputs are 15px, which makes iOS Safari zoom on focus and stay zoomed. | all inputs 15px | High |
| A6 | Heading jump: `h1` in the header, then every modal and the login card use `h3`. The login screen has **no** `h1`. Prompt and confirm `h3`s are empty in the DOM until filled. | 1×h1, 11×h3 | Medium |
| A7 | Modals are `div.modal` toggled with a class. No `role=dialog`, no focus move, no focus trap, no Escape, and the background stays interactive and readable. | code | High |
| A8 | Targets under 44px: `.btn` 42 tall, category ✏️/🗑️ 34×30, 📷 32×28, edit-mode qty 58×26, ✕ delete 31×26, toast action 32 tall. | see list | High |
| A9 | The edit-mode photo input uses the `hidden` attribute, so keyboard and switch users cannot reach it. | code | Medium |
| A10 | Contrast: white on `#1baf7a` is **2.82:1** (primary buttons, checked circle). Done text `#9aa09b` on white is **2.67:1**. Brand green on `#f6f7f5` is **2.62:1**. | computed | High |
| A11 | Login screen uses `min-height:100vh`. The merge list (`52vh`) and image viewer (`60vh`) use `vh`. | code | Medium |
| A12 | Single `theme-color`, swapped by JS only after the body script runs, so a dark-theme user gets a light flash and a green status bar on cold start. | code | Medium |
| A13 | Toast is not a live region, and 2s is too short for anyone to reach the "ביטול" action. | code | High |
| A14 | RTL: install-step arrows are `→` and `◄`. In a right-to-left sequence of vertically stacked steps they point the wrong way. `.ib-close` uses physical `left:`. | screenshot | Low |
| A15 | Emoji inside button labels are read aloud ("pencil עריכה", "door יציאה"). | code | Medium |

Outside my facet, reported unverified: in my run, every smart-add was stored **twice** in `db.json` (`חלב`, `חלב`, …) with a single `onclick` binding. It may be an artifact of my script (Playwright click plus the login flow opening two sockets). The test team should confirm.

---

## 1. Document head

Replace the current viewport and theme metas with:

```html
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover, interactive-widget=resizes-content">
<meta name="color-scheme" content="light dark">
<meta name="theme-color" media="(prefers-color-scheme: light)" content="#f6f7f5" id="themeColorLight">
<meta name="theme-color" media="(prefers-color-scheme: dark)"  content="#000000" id="themeColorDark">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="default">
<meta name="apple-mobile-web-app-title" content="רשימת קניות">
<meta name="format-detection" content="telephone=no">
```

Rules:
- **Never** add `maximum-scale` or `user-scalable=no`. Pinch zoom must keep working. The zoom-on-focus problem is fixed by 16px inputs (§4).
- `theme-color` values must equal the computed color of the **top of the header** (the page background behind the status bar), **not** the brand green. The two values above are placeholders for whatever `--bg`/`--chrome` the visual spec settles on. Copy them from the light and dark tokens exactly.
- `interactive-widget=resizes-content` makes Android Chrome shrink the layout viewport when the keyboard opens, so `100dvh` and bottom-pinned UI clear the keyboard, matching iOS.
- `format-detection` stops iOS from turning quantities like "2" or long numbers into tel: links.

### 1.1 Theme before first paint (no flash in a dark aisle)

Apple warns against abrupt brightness jumps. Today the theme is applied at the end of `<body>`. Add a tiny **blocking inline script in `<head>`, before `<style>`**:

```html
<script>
(function(){
  var t=null; try{ t=localStorage.getItem('shop_theme'); }catch(e){}
  var dark = t ? t==='dark' : matchMedia('(prefers-color-scheme: dark)').matches;
  document.documentElement.setAttribute('data-theme', dark?'dark':'light');
})();
</script>
```

`applyTheme()` keeps its current role (icon, persistence) and also calls `syncThemeColor()`:

```js
function syncThemeColor(){
  // read the real header color so the status bar never drifts from the design tokens
  const c = getComputedStyle(document.documentElement).getPropertyValue('--chrome').trim()
         || getComputedStyle(document.body).backgroundColor;
  // a manual override must win over the OS scheme, so set BOTH metas
  document.querySelectorAll('meta[name="theme-color"]').forEach(m => m.setAttribute('content', c));
}
```

Theme switch transition: if `document.startViewTransition` exists **and** reduced motion is off, wrap the attribute flip in it. The default cross-fade is fine; cap it with `::view-transition-group(root){animation-duration:200ms}`. Otherwise switch instantly. Never transition `background-color` on `*`, because it is expensive and makes every row repaint.

### 1.2 Manifest

```json
"background_color": "#f6f7f5",
"theme_color": "#f6f7f5",
"display": "standalone",
"orientation": "portrait"
```

- `theme_color` uses the light header color for the same reason as above. The manifest cannot vary it by scheme, so the runtime `<meta>` wins once the page loads.
- Use `orientation: portrait` (not `portrait-primary`), so the app stays usable if a user rotates it. Landscape must still lay out correctly (§3.3). The manifest only hints.
- Keep `lang:"he"` and `dir:"rtl"`.

### 1.3 Status bar in iOS standalone (verify on device)

- `default` gives a light status bar with dark text. It is always legible and never overlaps content. In the dark theme it shows a light strip at the top. This is the safe choice and is specified above.
- `black-translucent` lets the app paint under the status bar (edge to edge, more native-looking), but the status text is **always white**, which is invisible on the light theme's `#f6f7f5`.
- **Decision:** ship `default`. Revisit `black-translucent` only if the visual spec gives the header a dark or green surface in both themes. Whichever is chosen, the header must pad by `env(safe-area-inset-top)` (§3), so both work. A tester must confirm on a real iPhone with the app installed. Emulation cannot show this.

---

## 2. Global platform baseline (CSS)

```css
html {
  -webkit-tap-highlight-color: transparent;   /* replaces the current rule on * */
  -webkit-text-size-adjust: 100%;
  text-size-adjust: 100%;
  touch-action: manipulation;                 /* no double-tap-zoom delay anywhere; pinch zoom still works */
  overscroll-behavior: none;                  /* no pull-to-refresh / page rubber-band; the app reconnects itself */
  background: var(--bg);                      /* overscroll + safe-area zones match the page */
  scroll-padding-top: calc(var(--header-h, 64px) + env(safe-area-inset-top, 0px) + 8px);
  scroll-padding-bottom: calc(var(--bottom-bar-h, 0px) + env(safe-area-inset-bottom, 0px) + 16px);
}
body { overscroll-behavior: none; min-height: 100dvh; }

/* controls are not selectable text; content stays selectable */
button, [role="button"], [role="checkbox"], [role="switch"], label, .chip, .toolbar, .cat-head, .cart-head {
  -webkit-user-select: none; user-select: none;
  -webkit-touch-callout: none;
}
img, svg { -webkit-touch-callout: none; }  /* no long-press save sheet on the logo or icons */
/* keep selectable: the share link, member names, error text, item names in the image viewer */
.share-link { -webkit-user-select: all; user-select: all; }

/* hover exists only for precise pointers. ALL :hover rules go inside this block */
@media (hover: hover) and (pointer: fine) {
  /* .btn:hover { … } */
}

/* inner scroll areas keep their own bounce but never scroll the page */
.sheet-body, dialog, .merge-list { overscroll-behavior: contain; }
```

Pull-to-refresh is disabled on purpose. In a store, an accidental pull while scrolling back to the top reloads the app and drops the socket. iOS standalone has no pull-to-refresh at all, so the app must recover on its own. The disconnected state therefore gets a visible "נסו שוב" button (§8.4).

### 2.1 Press feedback (every tappable element)

Feedback appears on **pointer-down**, through `:active`. Never on `click` only.

```css
:root {
  --ease-out: cubic-bezier(0.23, 1, 0.32, 1);
  --press-dur: 100ms;
}
.btn, .icon-btn {
  transition: transform var(--press-dur) var(--ease-out), background-color var(--press-dur) var(--ease-out);
}
.btn:active, .icon-btn:active { transform: scale(0.97); }

/* Large full-width surfaces do NOT scale (a 360px row shrinking reads as a wobble). They tint, like an iOS table row */
.item-toggle { transition: background-color 120ms var(--ease-out); }
.item-toggle:active { background-color: var(--press-tint); }   /* light: rgb(0 0 0 / .06); dark: rgb(255 255 255 / .08) */
```

`:active` only fires on iOS when a `touchstart` listener exists somewhere in the document. Add one passive listener once: `document.addEventListener('touchstart', () => {}, {passive: true});`

---

## 3. Viewport height, safe areas, keyboard

### 3.1 Heights
| Element | Today | Spec |
|---|---|---|
| `#loginScreen` | `min-height:100vh` | `min-height:100dvh` |
| `.merge-list` | `max-height:52vh` | `max-height:52dvh` |
| `#imgViewImg` | `max-height:60vh` | `max-height:70dvh` |
| any dialog/sheet | — | `max-height: calc(100dvh - env(safe-area-inset-top,0px) - 12px)` |
| confetti fall | `translateY(105vh)` | keep (`vh` is right for decoration that should leave the largest viewport) |

### 3.2 Safe areas
`viewport-fit=cover` is already set. Move the insets **off `body`** (where they shift everything, including fixed elements, inconsistently) **onto the elements that touch the edges**:

```css
body { padding: 0; }   /* remove the four env() paddings from body */

.app-header {               /* sticky top chrome */
  position: sticky; top: 0; z-index: 50;
  padding-top: env(safe-area-inset-top, 0px);
}
.wrap {                     /* main column */
  /* physical left/right on purpose: safe-area insets are physical, not logical */
  padding-left:  max(16px, env(safe-area-inset-left, 0px));
  padding-right: max(16px, env(safe-area-inset-right, 0px));
  padding-bottom: calc(var(--bottom-bar-h, 0px) + 24px + env(safe-area-inset-bottom, 0px));
}
.bottom-bar {               /* if the layout spec adds a bottom add-bar */
  position: fixed; inset-inline: 0; bottom: 0;
  padding-bottom: max(8px, env(safe-area-inset-bottom, 0px));
  padding-left:  max(12px, env(safe-area-inset-left, 0px));
  padding-right: max(12px, env(safe-area-inset-right, 0px));
}
.toast {
  bottom: calc(12px + var(--bottom-bar-h, 0px) + env(safe-area-inset-bottom, 0px));
}
dialog.sheet > form { padding-bottom: calc(20px + env(safe-area-inset-bottom, 0px)); }   /* see §7: never pad the <dialog> itself */
```

`--header-h` and `--bottom-bar-h` are set **once** from JS with a `ResizeObserver` on those two elements, written to `document.documentElement.style`. They change rarely, so recalculating inherited variables is acceptable.

### 3.3 Landscape and narrow widths
- Content must work at **320px** CSS width (iPhone SE with Display Zoom) and in landscape on a notched phone, where left and right insets are about 47px.
- Item names **wrap** (max 3 lines). They are never truncated with an ellipsis, because the full name is the whole point in a shop. Toolbar wraps or scrolls horizontally with `overscroll-behavior-x: contain`.
- At 200% text size (§9.3) nothing may overlap or be clipped. Rows grow taller.

### 3.4 Software keyboard
- Android: handled by `interactive-widget=resizes-content`.
- iOS: dialogs with a text field (prompt, existing user, paste, login) must not hide the field or the confirm button under the keyboard. Track the keyboard with `visualViewport`:

```js
if (window.visualViewport) {
  const vv = window.visualViewport;
  const onVV = () => {
    const kb = Math.max(0, window.innerHeight - vv.height - vv.offsetTop);
    document.documentElement.style.setProperty('--kb', kb + 'px');
  };
  vv.addEventListener('resize', onVV); vv.addEventListener('scroll', onVV);
}
```
```css
dialog.sheet { margin-bottom: var(--kb, 0px); max-height: calc(100dvh - var(--kb, 0px) - env(safe-area-inset-top,0px) - 12px); }
.bottom-bar { transform: translateY(calc(-1 * var(--kb, 0px))); }
```
On iOS, the `--kb` behavior must be verified on a device.

---

## 4. Inputs (zoom, keyboard type, autofill)

Rule: **every `input`, `textarea`, `select` has a computed `font-size` of at least 16px** (`1rem`, or more if §9.3 Dynamic Type is adopted). No exceptions, including the compact edit-mode qty field.

| Field | Markup |
|---|---|
| Login name | `<label for="loginName">שם</label><input id="loginName" type="text" autocomplete="name" autocapitalize="words" enterkeyhint="next" spellcheck="false">` |
| Login phone / existing phone | `<label>מספר טלפון</label><input type="tel" inputmode="tel" autocomplete="tel-national" dir="ltr" enterkeyhint="go">` plus `text-align: right` so the number sits on the RTL form edge while digits stay LTR |
| Smart add | `<label class="sr-only" for="smartInput">הוספת מוצר</label><input id="smartInput" type="text" enterkeyhint="enter" autocomplete="off" spellcheck="false" aria-describedby="smartHint">` |
| Any qty (smart, add-row, edit row) | `type="text" inputmode="decimal" autocomplete="off" dir="ltr"` with `pattern="[0-9]*[.,]?[0-9]*"`. **Not** `type=number`, which brings a wheel-scroll hazard, locale comma bugs and a useless spinner. The paste parser already turns `,` into `.`, so do the same on submit |
| Prompt (category name) | `type="text" maxlength="40" enterkeyhint="done" autocomplete="off"` |
| Paste textarea | `enterkeyhint="enter" autocomplete="off" spellcheck="false"`; `font-size` at least 16px |

- The placeholder is never the only label (it disappears while typing, and it is low-contrast in sunlight). The login fields get **visible** labels. The smart-add field may use an `sr-only` label because its context is obvious.
- `smartHint` ("מזוהה: ירקות") is linked with `aria-describedby`. It is **not** a live region, because announcing on every keystroke is noise.
- After adding an item, focus **stays** in the input with the value cleared, ready for the next item. This works today for smart add. Apply the same to the add-row inputs.

---

## 5. Touch targets

**Rule:** every interactive element has a **hit area of at least 44×44 CSS px**. The primary list toggle is at least **52px tall**, because it is used with a thumb, quickly, often while walking. Adjacent hit areas must not overlap, with at least 8px between the visual edges of destructive and non-destructive controls.

The visible glyph may be smaller than its hit area. Use this helper:

```css
.hit { position: relative; }
.hit::after {
  content: ""; position: absolute;
  /* physical left/top on purpose: centring with translate(-50%) must not flip in RTL */
  left: 50%; top: 50%;
  width: max(100%, 44px); height: max(100%, 44px);
  transform: translate(-50%, -50%);
}
```

| Control | Today | Spec (hit area / visual) |
|---|---|---|
| Item toggle (circle + name + qty) | 24×24 circle only | **whole row width × at least 52px**. Visual circle 26px, 2px border |
| `.btn` | 42 tall | min-height **44px** (primary actions in dialogs: 50px) |
| Theme toggle | 35×33 span | 44×44 `<button>` |
| Banner close ✕ | 30×34 div | 44×44 `<button>` |
| Category rename / delete | 34×30 | 44×44 each, 8px gap |
| Edit 📷 | 32×28 | 44×44 |
| Edit qty | 58×26 | 64×44 (font 16px) |
| Edit delete ✕ | 31×26 | 44×44, at the **inline-end** (far left in RTL), at least 8px from qty |
| Toast action "ביטול" | 32 tall | 44 tall, padding-inline 12px |
| Image badge 🖼️ (view mode) | inline emoji | separate 44×44 button at inline-end of the row |
| Gender choice | 36×36 | 44×44 |
| List row in switcher, members row | about 44 | at least 48 |
| Cart header (collapse) | new | full width × at least 48 |

**Thumb zone (RTL, one hand):** most people hold the phone in the right hand. In RTL the toggle circle sits at the inline-start, which is the **right** edge, inside the natural thumb arc. Keep it there. Destructive edit controls (✕) go at the inline-end (left), out of the thumb's sweep. If the layout spec adds a bottom add-bar, it belongs in the bottom 25% of the screen, not at the top.

### 5.1 Tap-through guard (new hazard from the cart move)

With the "בעגלה" decision, a checked row **leaves** its position and the row below slides up under the finger. A fast double tap, or two quick taps meant for one item, would then check the **wrong** item. Required behavior:

1. On toggle, the row shows its checked state **in place** for a dwell of **at least 350ms** (recommended 450ms) before it moves. The motion spec owns the move curve. This dwell is a hard floor.
1a. From the moment it is toggled until it settles in the cart, the row has `data-state="leaving"` and **ignores further toggles**. A second tap during the dwell does nothing, so a double tap cannot check and then immediately uncheck the item. A mistaken check is undone by tapping the item in the cart.
2. While a row is leaving and for **300ms** after layout settles, a toggle on the row that took its place is ignored. Guard the **commit** (`click`), not `pointerdown`, so the press tint still shows. Implement with a timestamp guard per item id, not with `pointer-events:none` on the list, which would also block scrolling feedback.
3. Several quick taps on **different** rows (rapid checking down the list) must all register. The guard only covers the row that slid into a just-vacated slot.
4. The same applies in the cart, where unchecking makes rows below slide up.

### 5.2 Haptics (optional, Android only)

`navigator.vibrate?.(8)` on a successful check, fired on the same frame as the visual state change (Apple's harmony rule). No vibration on uncheck, error or remote changes. iOS Safari has no web vibration API, so this does nothing there.

---

## 6. Semantics and DOM structure

### 6.1 Landmarks and heading hierarchy

One `h1` per screen. Modals are titled with `h2`. No level is skipped.

```
LOGIN SCREEN (#loginScreen = <main>)
  h1  רשימת קניות            (with the logo; the "👋 ברוכים הבאים" line becomes the h2 or a <p>)
  dialog "משתמש קיים"         h2

APP
  <header class="app-header">  (banner)
     h1  רשימת קניות            (or the current list title when the list switcher is shown)
  <main id="list-main">
     section.cat  aria-labelledby → h2  "ירקות"           (one per category, in aisle order)
     …
     section.cart aria-labelledby → h2  "בעגלה"
  dialogs: h2 each (share, paste, members, lists, prompt, confirm, install, merge, done, image viewer)
```

- The prompt and confirm titles are set **before** `showModal()`, so the heading is never empty while exposed.
- Emoji in headings are wrapped: `<h2><span aria-hidden="true">🔗</span> שיתוף הרשימה</h2>`.

### 6.2 The list item (the most important control in the app)

```html
<li class="item" data-id="i_8f2c" data-state="open">          <!-- data-state: open | done | leaving -->
  <button type="button" class="item-toggle" role="checkbox" aria-checked="false">
    <span class="check" aria-hidden="true"><svg viewBox="0 0 16 16">…✓ path…</svg></span>
    <span class="name">חלב 3%</span>
    <span class="qty" aria-hidden="true">×2</span>
    <span class="sr-only">, כמות 2</span>
  </button>
  <!-- view mode, only if item.img -->
  <button type="button" class="icon-btn item-photo" aria-label="צפייה בתמונה של חלב 3%">…</button>
  <!-- edit mode only: siblings, NEVER nested inside .item-toggle -->
  <label class="icon-btn item-img-pick">
    <span class="sr-only">הוספת תמונה לחלב 3%</span>
    <input type="file" accept="image/*" class="sr-only">     <!-- NOT the hidden attribute -->
  </label>
  <input class="item-qty" type="text" inputmode="decimal" aria-label="כמות של חלב 3%">
  <button type="button" class="icon-btn item-del" aria-label="מחיקת חלב 3%">…</button>
</li>
```

- A `<button role="checkbox">` gives one focus stop, Space and Enter both toggle, the screen reader says "חלב 3%, כמות 2, תיבת סימון, לא מסומן", and the accessible name contains the visible text, so voice control ("tap חלב") works (WCAG 2.5.3).
- Lists are `<ul role="list">`. Safari drops list semantics when `list-style:none` is set, so the explicit role restores "list, 7 items".
- Within the file picker label, a focused `input.sr-only` must still draw a ring on the label: `.item-img-pick:focus-within { outline: 3px solid var(--focus-ring); outline-offset: 2px; }`.
- When there is no quantity, the sr-only span is omitted.
- Offline (read-only cache): `aria-disabled="true"` (not `disabled`, so it stays focusable and explains itself). Tapping it shows the toast "אין חיבור כרגע, אי אפשר לסמן. ננסה להתחבר שוב."

### 6.3 Category header and the cart section

```html
<section class="cat" aria-labelledby="cat-h-veg" data-cat="produce_veg">
  <h2 class="cat-head" id="cat-h-veg">
    <span class="cat-emoji" aria-hidden="true">🥬</span>
    <span class="cat-name">ירקות</span>
    <span class="count" aria-hidden="true">3</span>
    <span class="sr-only">, נשארו 3</span>
  </h2>
  <!-- edit mode: tools are siblings of the h2, not inside it -->
  <div class="cat-tools" role="group" aria-label="פעולות על ירקות">
    <button class="icon-btn" aria-label="שינוי שם הקטגוריה ירקות">…</button>
    <button class="icon-btn" aria-label="מחיקת הקטגוריה ירקות">…</button>
  </div>
  <ul role="list" class="items">…</ul>
</section>

<section class="cart" aria-labelledby="cartTitle">
  <h2 class="cart-head">
    <button type="button" id="cartToggle" aria-expanded="true" aria-controls="cartList">
      <span id="cartTitle">בעגלה</span>
      <span class="count" aria-hidden="true">7</span>
      <span class="sr-only">, 7 מוצרים</span>         <!-- 1 → ", מוצר אחד" -->
      <svg class="chev" aria-hidden="true">…</svg>
    </button>
  </h2>
  <ul role="list" id="cartList" class="items">…</ul>   <!-- collapsed: hidden attribute, not just height:0 -->
</section>
```

- The `h2` wraps the toggle button (the disclosure pattern), so heading navigation still finds "בעגלה".
- Collapsed means `#cartList` gets `hidden` **after** the collapse animation ends (or immediately under reduced motion), so collapsed items leave the accessibility tree and the Tab order.
- Cart rows use the same `.item-toggle` with `aria-checked="true"`.

### 6.4 Header and toolbar

| Element | Markup / accessible name |
|---|---|
| Logo | `<img src="/logo.svg" alt="" width="40" height="40">` (decorative, next to the h1 text; today `alt="לוגו"` is noise) |
| List switcher | `<button aria-haspopup="dialog">` with visible list title. Name: "<title>, החלפת רשימה" |
| User chip | plain text, not a control. sr prefix: m → "מחובר בתור", f → "מחוברת בתור" |
| Connection status | `<span role="status" id="live">`. Text: "מסונכרן" / "מתחבר…" / "אין חיבור" (gender-neutral; the dot is decorative, `aria-hidden`) |
| Theme toggle | `<button type="button" class="icon-btn" aria-pressed="false|true" aria-label="מצב לילה">` |
| Progress | `<p id="progress">` visual text is the visual spec's call. sr text: "נלקחו 3 מתוך 12". Not live |
| Toolbar | `<div class="toolbar" role="group" aria-label="פעולות ברשימה">`. **Not** `role=toolbar`, which would require arrow-key roving focus |
| Edit | `aria-pressed` and visible text "עריכה" / "סיום". The name always contains the visible text |
| Share / Members / Install / Lists | `aria-haspopup="dialog"` |

**Emoji in labels:** every decorative emoji inside a button or heading is wrapped in `<span aria-hidden="true">`. An icon-only control gets an `aria-label` that **starts with** the visible tooltip or text, if there is one.

### 6.5 Login gender choice

Replace the two `gender-dot` buttons with a native radio group (free keyboard support, arrow keys, and correct announcements):

```html
<fieldset class="gender">
  <legend class="sr-only">מגדר</legend>
  <label class="gender-dot" data-g="m"><input type="radio" name="gender" value="m" checked class="sr-only"><svg aria-hidden="true">♂</svg><span class="sr-only">זכר</span></label>
  <label class="gender-dot" data-g="f"><input type="radio" name="gender" value="f" class="sr-only"><svg aria-hidden="true">♀</svg><span class="sr-only">נקבה</span></label>
</fieldset>
```
`.gender-dot:has(input:checked)` replaces `.on`, and `.gender-dot:has(input:focus-visible)` draws the ring. Hit area is 44×44. The selected state must not be conveyed by color alone: the checked dot is filled **and** has a 3px ring, which already differs in shape.

---

## 7. Dialogs

All `div.modal` become native `<dialog>` opened with `showModal()`. This gives, with no library: a focus trap, Escape to close, an inert and hidden-from-screen-readers background, the top layer, `::backdrop`, and on Android Chrome (CloseWatcher) the **system back gesture closes the dialog** instead of leaving the app.

```html
<dialog id="confirmModal" class="sheet" aria-labelledby="confirmTitle" aria-describedby="confirmText">
  <form method="dialog">
    <h2 id="confirmTitle"></h2>
    <p id="confirmText"></p>
    <div class="dialog-actions">
      <button value="cancel" class="btn" autofocus>ביטול</button>
      <button value="ok" class="btn btn-danger">מחיקה</button>
    </div>
  </form>
</dialog>
```

```css
dialog { border: 0; padding: 0; color: inherit; background: var(--surface); }
/* padding lives on the inner form, NEVER on <dialog>: a tap on dialog padding has e.target === dialog and would count as a backdrop tap */
dialog > form, dialog > .sheet-body { padding: 20px max(20px, env(safe-area-inset-right,0px)) calc(20px + env(safe-area-inset-bottom,0px)) max(20px, env(safe-area-inset-left,0px)); }
dialog::backdrop { background: rgb(0 0 0 / 0.40); }
html:has(dialog[open]) { overflow: hidden; }          /* scroll lock, iOS 16+ respects it on html */

/* phone: bottom sheet. wider screens: centred card */
dialog.sheet {
  width: 100%; max-width: 560px;
  margin: auto auto 0; border-radius: 20px 20px 0 0;
  max-height: calc(100dvh - var(--kb, 0px) - env(safe-area-inset-top, 0px) - 12px);
  overflow: auto; overscroll-behavior: contain;
}
@media (min-width: 600px) { dialog.sheet { margin: auto; border-radius: 20px; } }
```

Behavior requirements:

| Requirement | Detail |
|---|---|
| Initial focus | Text dialogs focus the first field. Destructive confirms (reset, delete list, delete category, clear cart) focus **ביטול**. Informational dialogs (share, members, install, done) focus the first action. Never focus the backdrop or the heading by default |
| Close | Escape, backdrop tap (a `click` where `e.target === dialog`, which is valid only because the dialog has zero padding and its content box is filled by the inner form), the visible "סגירה" button. Standalone iOS has no browser back, so **every dialog has a visible close** |
| Return focus | On `close`, focus returns to the element that opened it. If that element no longer exists (re-render), focus goes to the same `data-id`, or failing that the `h1` (`tabindex="-1"`) |
| Merge dialog (blocking) | `cancel` event: `e.preventDefault()`. Android may still force-close it on a second back press, so on `close` without a decision, call `showModal()` again. No backdrop close |
| Done / celebration | The done dialog is a real `<dialog>`. The confetti layer is `aria-hidden="true"`. The celebration text box (`#celebrate`) is `role="status"` so the message is announced once |
| Image viewer | `<img alt="תמונה של <name>">`, dialog `aria-label="תמונה של <name>"` |
| Scanner | `<video aria-label="תצוגת מצלמה לסריקת קוד QR">`. `#scanStatus` is `role="status"`. Closing the share dialog **must** stop the camera (today only the backdrop path calls `stopScan`. The `close` event handler must do it for all paths) |
| Nested | Prompt or confirm opened from within another dialog stacks on top (top layer handles it). Escape closes only the topmost |

---

## 8. Focus management and live feedback

### 8.1 Visible focus

```css
:focus-visible {
  outline: 3px solid var(--focus-ring);
  outline-offset: 2px;
}
/* rows live inside rounded, overflow:hidden cards, so an outer ring would be clipped. Draw it inside */
.item-toggle:focus-visible, .cart-head button:focus-visible { outline-offset: -3px; border-radius: 12px; }
:focus:not(:focus-visible) { outline: none; }
```
- `--focus-ring` must reach **at least 3:1** against every surface it sits on (WCAG 1.4.11). Light: `#0f7a54` (worst 4.76, on `#eef3ef`). Dark: `#3dd9a0` (worst 7.95, on `#2a2a2a`). Brand `#1baf7a` fails on light backgrounds (2.62 to 2.82), so it is not used for the ring there. A ring drawn around a green filled button sits on the page surface, not on the button, because of `outline-offset: 2px`.
- Focus must never be hidden under the sticky header or a bottom bar (WCAG 2.4.11). `scroll-padding` from §2 handles this.

### 8.2 Tab order
DOM order equals visual order, which in RTL means right to left, then top to bottom. Required sequence on the main screen:

1. list switcher (if shown), theme toggle
2. install banner (if shown): its primary button, then ✕
3. toolbar, most-used first: עריכה, שיתוף, משתתפים, then the rest
4. smart add (edit mode): product, qty, הוספה
5. categories in aisle order, each: (edit tools) then items, each item: toggle, photo/qty/delete, (edit add-row)
6. cart header, then cart items

No positive `tabindex` anywhere. `tabindex="-1"` only on the `h1` (focus fallback) and section headings that are programmatic focus targets.

### 8.3 Re-render must preserve focus and scroll position (fixes A3)

`render()` is called on remote updates too. Before rebuilding, capture:
```js
const ae = document.activeElement;
const focusKey = ae && ae.closest('[data-id]') ? { id: ae.closest('[data-id]').dataset.id, cls: ae.className } : null;
// scroll anchor: first item row whose top is below the header
const anchor = firstVisibleRow();            // { id, top: rect.top }
```
After rebuilding, restore focus to the same `data-id` plus control class, with `focus({preventScroll:true})`. Then restore the anchor: `scrollBy(0, newRect.top - anchor.top)`. The preferred implementation is a keyed DOM update (reuse `li[data-id]` nodes), which preserves both automatically and also lets the browser's native scroll anchoring work. Either way, the requirement is: **a remote change never moves focus, never moves the row under the user's thumb, and never closes the on-screen keyboard.**

Focus after the user's **own** actions:

| Action | Focus goes to |
|---|---|
| Check an item (keyboard/SR) | the next remaining item in the same category; if none, the first remaining item of the next category; if the list is now empty, the cart header button |
| Uncheck in the cart | the next cart item; if the cart is empty, the item just returned, in its category |
| Category collapses away (all checked) | per the "check" rule above, never to `body` |
| Delete item (edit) | next item in the category, else the category's add-row input |
| Add item | stays in the input |
| Close a dialog | its opener (§7) |
| Undo from the toast | the restored item |

For touch users focus is not drawn (`:focus-visible` does not match on touch), so these moves are invisible to them and harmless.

### 8.4 Announcements

Two persistent live regions, present in the DOM from load (a live region added at the same moment as its text is not announced):

```html
<div id="toast" class="toast" role="status" aria-live="polite" aria-atomic="true"></div>
<div id="sr-announce" class="sr-only" role="status" aria-live="polite" aria-atomic="true"></div>
```

```js
function announce(msg){ const el = document.getElementById('sr-announce'); el.textContent = ''; setTimeout(() => { el.textContent = msg; }, 60); }
```

Announce **only the user's own actions** plus rare, meaningful remote events. Checking 30 items must not produce 30 visual toasts, which is why `sr-announce` is separate from the visual toast.

| Event | Channel | Hebrew text (gender-neutral by construction) |
|---|---|---|
| I checked an item | `announce` | `חלב בעגלה. נשארו 11` (last one: `חלב בעגלה. הכול בעגלה!`) |
| I unchecked from the cart | `announce` | `חלב שוב ברשימה, בקטגוריה מוצרי חלב וביצים` |
| Cart collapsed / expanded | none (the button's `aria-expanded` already speaks) | |
| Item added | toast (existing) | `"חלב" נוסף · מוצרי חלב וביצים`. Fixes today's `ל-נלווים` hyphen. The middle dot separates without a preposition |
| Item / category deleted, reset, cart cleared | toast with action | `"חלב" נמחק` with button **ביטול** |
| Connection lost (after 3s debounce, to avoid flapping) | `#live` status | `אין חיבור. מנסים להתחבר מחדש…` plus a visible **נסו שוב** button |
| Connection restored | `#live` status | `מסונכרן` |
| Member joined / left | toast (existing, gendered per member) | `נועה הצטרפה לרשימה` / `יוסי עזב את הרשימה` |
| List completed by someone | done dialog (existing) | — |
| Other members' checks | **nothing** | (no announcement, no toast; the visual list updates in place without stealing focus) |

**Toast timing (WCAG 2.2.1):** plain toasts 3s. Toasts with an action **at least 6s**, and the timer **pauses** while the toast has focus or a pointer is pressed on it. Showing a toast never moves focus. The "ביטול" button sits last in DOM order and is reachable by Tab (or by the screen reader's swipe-to-next) for those 6s or longer. The toast must never cover the bottom bar or the last list row (`bottom` offset in §3.2, plus `.wrap` bottom padding at least toast height + 24px).

### 8.5 Loading, empty, error states (a11y side)

| State | Requirement |
|---|---|
| Loading (initial / reconnect) | The spinner is `aria-hidden`, next to a text "טוען…" or the status text. Buttons that submit (login, merge, paste) get `aria-busy="true"` and `aria-disabled="true"` while pending and keep their label |
| Empty list | `<p>` "הרשימה ריקה. מה צריך לקנות?" followed by a button "הוספת מוצר" that enters edit mode and focuses the smart input. Neutral, no gendered verb |
| Login error (unknown phone, 404) | Inline under the phone field: `<p id="phoneErr" class="field-error">המספר לא נמצא. בדקו אותו או הירשמו כמשתמשים חדשים.</p>`, `aria-invalid="true"`, `aria-describedby="phoneErr"`, focus back to the field. Not only a toast |
| Disabled controls | Prefer `aria-disabled` plus an explanation on tap. Native `disabled` only where there is nothing to explain |

---

## 9. Contrast, color and text size (binding ratios)

Computed with the WCAG 2.x formula against the **current** surfaces. Light: white `#ffffff` (cards), `#f6f7f5` (page), `#eef3ef` (category header). Dark: `#121212` (page), `#1e1e1e` (cards), `#2a2a2a` (category header). Each ratio below is the **worst** of those three unless a surface is named.

| Role | Light | Worst ratio | Dark | Worst ratio | Requirement |
|---|---|---|---|---|---|
| Brand `--accent` (logo, large decorative fills, tints) | `#1baf7a` | 2.62 (`#f6f7f5`) | `#2ec98f` | 7.83 (`#1e1e1e`) | In light mode, **never** used for normal-size text and never with a white label or ✓ on top |
| `--accent-ink`: green **text**, links, focus ring, selected-state text | `#0f7a54` | 4.76 (`#eef3ef`) | `#3dd9a0` | 7.95 (`#2a2a2a`) | at least 4.5:1 |
| Filled green with a label or ✓ (primary button, checked circle): **option A, keep brand fill** | fill `#1baf7a` + label/✓ `#0a2e20` | 5.24 | fill `#2ec98f` + label/✓ `#0a2e20` | 6.93 | at least 4.5:1 between label and fill. Keeps the exact brand green on the most visible surfaces |
| Same: **option B, darker fill, white label** | fill `#118059` + `#ffffff` | 4.93 | fill `#2ec98f` + `#0a2e20` | 6.93 | at least 4.5:1. White on any dark-theme green fails (2.13 on `#2ec98f`) |
| `--ink-2`: secondary text (counts, hints, meta) | `#636366` | 5.33 (`#eef3ef`) | `#98989f` | 5.01 (`#2a2a2a`) | at least 4.5:1. `#6e6e73` is only 4.52 on `#eef3ef`, too close to the floor |
| `--ink-done`: text of checked items in the cart (still interactive) | `#636366` + line-through | 5.33 | `#98989f` + line-through | 5.01 | at least 4.5:1. Today's `#9aa09b` is 2.67 on white and fails. Dimming may not go below this. `#8e8e93` fails on `#2a2a2a` (4.40) |
| `--control-border`: unchecked circle border, input borders | `#8a8a8e` | 3.20 (`#f6f7f5`) | `#8e8e93` | 4.40 (`#2a2a2a`) | at least 3:1 (WCAG 1.4.11). Hairline separators between rows are decorative and exempt |
| `--danger` (text/icon) | `#c8302f` | 4.99 (`#f6f7f5`) | `#ff6b6b` | 5.17 (`#2a2a2a`) | at least 4.5:1 |

Options A and B are equally compliant. The visual designer picks one, and the user's "keep brand green" request favors A. Both are allowed. What is not allowed is white text or a white ✓ on `#1baf7a` (2.82). The brand green stays in the logo, decorative surfaces and the whole dark theme. If the visual spec changes the surface colors, it reruns these ratios and keeps the floors.

**Never color alone:** checked is shown by the fill **plus** the ✓ glyph **plus** the line-through **plus** the position in the cart. The connection dot always comes with text. Merge-dialog own/target items keep their text tags ("מאתכם" / "ברשימה") as well as pink/blue.

### 9.1 `prefers-contrast: more`

```css
@media (prefers-contrast: more) {
  :root { --ink-2: var(--ink); --ink-done: var(--ink); --control-border: currentColor; --focus-ring-w: 4px; }
  .cat, .cart, dialog, .btn, input, textarea { border: 1.5px solid var(--ink); }
  .app-header, .bottom-bar, .toast { backdrop-filter: none; -webkit-backdrop-filter: none; background: var(--surface); }
  .item.done .name { text-decoration-thickness: 2px; }
}
```

### 9.2 `forced-colors: active` (Windows High Contrast)

```css
@media (forced-colors: active) {
  .check { border: 2px solid CanvasText; forced-color-adjust: none; background: Canvas; color: Canvas; }
  [aria-checked="true"] .check { background: Highlight; color: HighlightText; border-color: Highlight; }
  :focus-visible { outline: 3px solid Highlight; }
  .btn-primary { border: 2px solid ButtonText; }
  .live .dot { forced-color-adjust: auto; }
}
```
Today the checked state is background color only, which disappears in forced colors. The rules above keep it visible.

### 9.3 Text size and Dynamic Type

- Item names at least **17px** (iOS body). Secondary text at least 13px. Nothing interactive below 15px. These are minimums for a glance in poor light. The type spec may go larger.
- Size everything in `rem`/`em`, not px, so OS text size scales the layout (Apple: "scale layout with the text").
- iOS Dynamic Type opt-in, feature-detected so other platforms stay at 100%:
  ```css
  @supports (font: -apple-system-body) {
    html { font: -apple-system-body; }   /* 17px at the default setting, follows Settings → Display → Text Size */
    body { font-family: var(--font-ui); }
  }
  ```
  Tradeoff: `1rem` becomes 17px on iOS rather than 16px. The type spec must design in rem with that in mind. Inputs stay at least 16px either way.
  Caveat: `@supports` is also true in **macOS Safari**, where `-apple-system-body` may resolve below 16px. Verify there. If it does, scope the rule with `@media (pointer: coarse)` so only touch devices opt in.
- At 200% text: rows grow, toolbar wraps, no horizontal page scroll, nothing clipped (WCAG 1.4.4/1.4.10).

### 9.4 `prefers-reduced-transparency: reduce`
Translucent chrome (header, bottom bar, sheets, toast) becomes solid `var(--surface)` with no `backdrop-filter`.

---

## 10. Motion preferences

Reduced motion means **gentler motion, not none**. Opacity and color changes that explain state stay. Translation, scale, bounce and anything that moves across the screen goes. Read it once and listen for changes:

```js
const RM = matchMedia('(prefers-reduced-motion: reduce)');
let reduceMotion = RM.matches; RM.addEventListener('change', e => { reduceMotion = e.matches; });
```

| Animation | Default (owned by the motion spec) | Under `prefers-reduced-motion: reduce` |
|---|---|---|
| Press feedback (`scale(.97)` / tint) | 100ms | keep the tint, drop the scale |
| Check circle fill + ✓ | short fill | instant fill (color change only, at most 80ms opacity) |
| Dwell before the move (§5.1) | at least 350ms | **same dwell** (it is a safety rule, not decoration) |
| Item moves to the cart (FLIP) | translate + spring | fade out in place (150ms) then fade in at the cart (150ms), no translation. Rows below close the gap **instantly** |
| Category collapses away | height + opacity | instant removal |
| Cart collapse / expand + chevron | height/opacity, chevron rotate | instant. Chevron swaps instantly |
| Dialog / sheet enter, exit | slide up / scale | opacity 150ms only |
| Toast | slide + fade | opacity only |
| Theme switch | view-transition cross-fade 200ms | instant |
| Confetti | 120 falling pieces | **none**. The celebration text and done dialog still appear |
| Celebration overlay | fade | fade 150ms (kept, opacity) |
| Spinner | rotate | keep (small, essential progress indicator) but at most 1 rev/s |
| Smooth scrolling (`scrollIntoView`) | `behavior:'smooth'` | `behavior:'auto'` |

```css
@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after { scroll-behavior: auto !important; }
  .btn:active, .icon-btn:active { transform: none; }
  dialog[open], .toast { transition-property: opacity !important; transform: none !important; }
  .confetti { display: none !important; }
  ::view-transition-group(*), ::view-transition-old(*), ::view-transition-new(*) { animation: none !important; }
}
```
JS must also check `reduceMotion` before calling `burstConfetti()`, the FLIP routine and `startViewTransition`, because CSS alone cannot stop JS-driven `element.animate()`.

No looping or ambient motion anywhere (no pulsing dots, no shimmering skeletons over 5s). The connection dot does **not** pulse. Its state is a color change plus text.

---

## 11. RTL details

- Use logical properties for anything that follows text direction: `margin-inline-*`, `padding-inline-*`, `inset-inline-*`, `border-inline-*`, `text-align: start`. Exceptions, and they must be **physical** on purpose: safe-area paddings (physical insets) and the centering helper in §5 (`left:50%` + `translate(-50%)`).
- `.ib-close { inset-inline-end: 8px; inset-block-start: 8px; }` (today `left:10px`. The result is the same in RTL, but it is correct by construction).
- `<bdi>` around anything whose direction is unknown or Latin inside Hebrew: user names (could be English), list titles, browser names in the install steps (`<bdi>Safari</bdi>`, `<bdi>Edge</bdi>`), phone numbers. `.qty` and `.count` get `unicode-bidi: isolate`.
- Numbers: "0/12" stays LTR inside RTL by bidi rules. That is fine visually, but screen readers say "0 slash 12", hence the sr-only "נלקחו 0 מתוך 12".
- Tel and qty inputs: `dir="ltr"` for the value and `text-align:right` so the field lines up with the RTL form.

### 11.1 Icons: flip or not

| Flip in RTL (direction carries meaning) | Never flip |
|---|---|
| Back / forward chevrons, "next" arrows | ✓ checkmark |
| The list-switcher disclosure arrow, if it points sideways | Logo |
| Install-step arrows: steps flow right to left; when stacked vertically use **↓**, never `◄`/`→` | ✕ close, + add, 🗑️, 📷, 🔗, QR, camera |
| Inline "A → B" in Hebrew instructions becomes **"A ← B"** (e.g. `תפריט ← הוספה למסך הבית`) | Clock / time icons, media play |
| Undo / redo arrows | Share (iOS square-and-arrow-up), download |
| Progress-bar fill (grows from the right) | Emoji (they are pictures, never mirrored) |
| Swipe directions (§11.2) | Chevrons pointing up or down (cart collapse) |

Implementation: author directional SVGs already pointing the RTL way. If an LTR asset is reused, add `.flip-rtl { transform: scaleX(-1); }` under `[dir="rtl"]`.

### 11.2 Gestures (only if another spec adds swipe actions)
- In RTL the leading edge is the **right**. A leading swipe (reveal from the right, drag leftward) is the positive action (check). A trailing swipe (from the left) is the destructive one. This mirrors iOS Mail in Hebrew.
- Every swipe action needs a tap equivalent (WCAG 2.5.1). In this app, the toggle and the edit-mode ✕ already are.
- Gesture surfaces stay clear of the outer 20px on both edges so they never fight the system back gesture. Which edge that gesture uses in Hebrew iOS Safari must be verified on a device. Use `touch-action: pan-y` on horizontally swipeable rows.

---

## 12. Standalone PWA specifics

```css
@media (display-mode: standalone) {
  .install-banner, #installBtn { display: none; }     /* already installed */
}
```
- Detect in JS with `matchMedia('(display-mode: standalone)').matches || navigator.standalone === true` (iOS), which today's banner logic already partly does.
- There is no URL bar, no reload and (on iOS) no back button or pull-to-refresh. Therefore: every dialog has a visible close (§7), the disconnected state offers **נסו שוב** (calls `connect()`), and `/l/<id>` join flows must end on the list with no dead ends.
- External links (`wa.me`) open the WhatsApp app. Mark them `target="_blank" rel="noopener"` and give them the accessible name `שליחת הודעה ל<name> בוואטסאפ`.
- Splash / first paint: `background_color` matches `--bg` light. Dark-theme users see a brief light splash on Android, which is unavoidable with one manifest value. The head script (§1.1) makes the first **page** paint correct.
- **Screen wake lock (recommended, P2):** in a shop the screen dims mid-list. While the list has remaining items, the page is visible, and the user is not in edit mode, request `navigator.wakeLock.request('screen')`. Re-request on `visibilitychange`. Release when all items are checked. Feature-detect. No UI unless the product team wants a toggle ("להשאיר את המסך דלוק").

---

## 13. Microcopy (accessible names and new strings)

All infinitive or noun forms, so gender-neutral by construction. Where a string addresses the user with a verb, use the existing `user.gender` helper.

| Key | Hebrew |
|---|---|
| theme toggle | `מצב לילה` (with `aria-pressed`) |
| banner close | `סגירת ההודעה` |
| list switcher | `<title>, החלפת רשימה` |
| connection | `מסונכרן` · `מתחבר…` · `אין חיבור. מנסים להתחבר מחדש…` · button `נסו שוב` |
| user chip prefix (sr) | m `מחובר בתור` · f `מחוברת בתור` |
| smart-add label (sr) | `הוספת מוצר` |
| qty label | `כמות` · in a row `כמות של <name>` |
| item qty (sr suffix) | `, כמות <n>` |
| photo view | `צפייה בתמונה של <name>` |
| photo add / replace | `הוספת תמונה ל<name>` · `החלפת התמונה של <name>` |
| item delete | `מחיקת <name>` |
| category tools | `שינוי שם הקטגוריה <cat>` · `מחיקת הקטגוריה <cat>` · group `פעולות על <cat>` |
| add-row | input `מוצר חדש ב<cat>` · button `הוסף ל<cat>` (visible text "הוסף") |
| category count (sr) | `, נשארו <n>` |
| cart | `בעגלה` · sr count `, מוצר אחד` / `, <n> מוצרים` |
| progress (sr) | `נלקחו <done> מתוך <total>` |
| announce check | `<name> בעגלה. נשארו <n>` · last `<name> בעגלה. הכול בעגלה!` |
| announce uncheck | `<name> שוב ברשימה, בקטגוריה <cat>` |
| offline toggle tap | `אין חיבור כרגע, אי אפשר לסמן. ננסה להתחבר שוב.` |
| empty list | `הרשימה ריקה. מה צריך לקנות?` · button `הוספת מוצר` |
| login labels | `שם` · `מספר טלפון` · legend `מגדר` · `זכר` / `נקבה` |
| login phone not found | `המספר לא נמצא. בדקו אותו או הירשמו כמשתמשים חדשים.` |
| QR image alt | `קוד QR להצטרפות לרשימה` |
| scanner video | `תצוגת מצלמה לסריקת קוד QR` |
| image viewer | `תמונה של <name>` |
| WhatsApp button (name) | `שליחת הודעה ל<name> בוואטסאפ` |
| wake lock (if toggle) | `להשאיר את המסך דלוק` |

---

## 14. Utility class

```css
.sr-only {
  position: absolute !important; width: 1px; height: 1px; padding: 0; margin: -1px;
  overflow: hidden; clip: rect(0 0 0 0); clip-path: inset(50%); white-space: nowrap; border: 0;
}
```

---

## 15. Acceptance checklist (automatable with Playwright; script pattern in §0)

Run at 390×844 and 320×640, `is_mobile`, `has_touch`, both themes. Items marked **[device]** need a real phone.

1. Tab from the top reaches **every** item toggle, edit control, cart header and dialog control, and every focused element has a non-empty accessible name (`el.getAttribute('aria-label') || el.textContent.trim()`, ignoring `aria-hidden` content).
2. Every interactive element's hit area is at least 44×44, and item toggles are at least 52 tall. Measure it: if `getBoundingClientRect()` is at least 44 in both axes, it passes. Otherwise probe `document.elementFromPoint` at the four corners of a 44×44 square centred on the element (inset 1px) and require each hit to be the element or a descendant (`el.contains(hit)`). `getBoundingClientRect` cannot see a `::after`.
3. Every `input`/`textarea`/`select` has computed `font-size` at least 16px. The viewport meta has no `maximum-scale` or `user-scalable`.
4. Headings: exactly one visible `h1` per screen. No heading level is skipped in DOM order, including open dialogs (`h2`). No empty heading is exposed.
5. Open each dialog: `document.activeElement` is inside it. Escape closes it (except merge). Focus returns to the opener. Background elements are not focusable while open.
6. Focus an item toggle, then inject a remote `toggle` for another item through a second WebSocket client: `document.activeElement` still has the same `data-id`, and `window.scrollY`-relative position of the focused row changes by at most 1px.
7. Keyboard-check an item: `aria-checked` flips, focus lands per §8.3, and `#sr-announce` contains `בעגלה`.
8. Double-click (two clicks 120ms apart) on an item: that item ends up checked, and no other item changes state (dwell lock §5.1 1a plus tap-through guard §5.1 2).
9. `emulate_media(reduced_motion='reduce')`: checking an item creates no `.confetti` nodes on completion, and no running animations change `transform` (`document.getAnimations()`).
10. `emulate_media(forced_colors='active')`: a checked toggle's `.check` has a computed background different from an unchecked one.
11. Contrast: computed text colors of `.name`, `.count`, `.qty`, done items and `.btn-primary` versus their backgrounds are at least 4.5:1. The unchecked circle border and focus ring are at least 3:1.
12. Both `theme-color` metas equal the computed header background after toggling the theme each way.
13. Undo toast stays at least 6s, and stays while focused.
14. No horizontal scroll at 320px or at 200% text (`document.documentElement.scrollWidth <= innerWidth`).
15. **[device]** iPhone Safari and installed PWA: no zoom on input focus, no gray tap flash, the header clears the notch, the bottom bar and toast clear the home indicator, the keyboard doesn't cover dialog buttons, and the status bar is legible in both themes.
16. **[device]** Android Chrome installed: the back gesture closes an open dialog instead of leaving the app, the keyboard resizes the layout, and there is no pull-to-refresh.
17. **[device]** VoiceOver (iOS) and TalkBack: the rotor's "headings" list shows categories plus "בעגלה". An item reads as "<name>, כמות 2, תיבת סימון, לא מסומן". Checking announces "בעגלה".
