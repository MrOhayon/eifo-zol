# 06 — Sheets & Dialogs

Designer 06 · Facet: every modal surface in `web/index.html`. It becomes a **bottom sheet** on touch phones and a **centered dialog** on desktop, built on one controller with one set of tokens and one physics model.

Sources: apple-design (fluid interfaces: springs, velocity handoff, momentum projection, rubber-banding, interruptibility, materials), emil-design-eng (easing, durations, asymmetric enter/exit, pointer capture, multi-touch guard), mobile-native (safe areas, input zoom, overscroll, keyboard, touch-action).

Constraints that apply: vanilla JS/CSS, no libraries, no CDN, works offline, RTL Hebrew, brand green `#1baf7a`, light and dark themes, gender-aware copy, and existing flows keep working (SPEC §6, §8).

---

## 0. TL;DR for the implementer

1. Keep every existing `<div class="modal" id="…">` element and id. Change their inner markup to the anatomy in §3, and replace each ad-hoc `classList.add/remove('show')` pair with `Sheet.open(id, opts)` / `Sheet.close(id, reason)` (§6). The full list of call sites to migrate is in §6.4.
2. The `.show` class stays as the "open" marker, because line ~606 reads `membersModal.classList.contains('show')`. Also expose `Sheet.isOpen(id)`.
3. No `<dialog>` element. A div-based layer uses `role="dialog" aria-modal="true"`, `inert` on everything underneath, a Tab-wrap fallback, and Esc and Android-back handling. This lets the toast (z 400) and confetti stay above sheets. With `<dialog>`'s top layer they would be hidden.
4. Physics: a hand-rolled rAF spring (§5.2, about 40 lines) drives every touch sheet. Desktop dialogs use CSS transitions only.
5. Mode switch is capability-based: `(min-width: 640px) and (hover: hover) and (pointer: fine)` gives a centered dialog. Everything else, including touch iPads, gets a sheet. No UA sniffing.
6. Fold in four functional fixes (§9): the camera stays on after closing share, merge can double-submit, inputs are under 16px and zoom on iOS, and `askText` focus inside `setTimeout` never raises the iOS keyboard.

---

## 1. Inventory: every overlay, its variant and its close semantics

`#celebrate` (the join celebration) is **not** a sheet. It stays a non-interactive overlay, and only its z-index changes (§2.4). Every other `.modal` gets a row below.

| id | Variant (mobile) | Desktop | Height | Drag-dismiss | Esc / Back | Backdrop tap | Resolves / on close |
|---|---|---|---|---|---|---|---|
| `existingModal` (existing-user login) | standard sheet | dialog 420px | fit | yes | yes | yes | nothing to resolve; clears the inline error |
| `shareModal` (share + QR + scan) | standard sheet with 2 segments | dialog 440px | fit | yes | yes | yes | **always calls `stopScan()`** on every close path |
| `pasteModal` | large sheet | dialog 560px | large (fixed) | yes, but only if the textarea is empty. Otherwise it rubber-bands and needs a confirm (§4.3) | yes, same rule | same rule | — |
| `imgView` | full-screen viewer | full-screen viewer | 100% | yes (up **or** down) | yes | tap on the black area | — |
| `doneModal` (list finished) | standard sheet | dialog 420px | fit | yes | yes | yes | — |
| `membersModal` | standard sheet | dialog 440px | fit, scrolls past max | yes | yes | yes | — |
| `listsModal` (list switcher) | standard sheet | dialog 440px | fit, scrolls past max | yes | yes | yes | — |
| `promptModal` (`askText`) | compact sheet above the keyboard | dialog 400px | fit | yes | yes | yes | **`null`** on drag, Esc, back, backdrop or Cancel |
| `confirmModal` (`askConfirm`) | action sheet (§4.6) | alert dialog 360px | fit | yes | yes | yes | **`false`** on drag, Esc, back, backdrop or Cancel |
| `installModal` | standard sheet | dialog 480px | fit | yes | yes | yes | — |
| `mergeModal` | large sheet, **blocking** | dialog 560px | large (fixed) | **no**: rubber-bands both ways and springs back | **no**: Esc does a "nudge"; back is re-pushed where the browser allows it (§6.2) | **no**: nudge | resolves only through its two buttons |

**Rule: a promise must always settle.** `askText` and `askConfirm` resolve exactly once, through the controller's `onClose(reason)` (§6.2). An `await askConfirm()` must never hang.

---

## 2. Tokens

Everything is namespaced `--sheet-*` and builds on the global tokens other designers own (`--surface`, `--bg`, `--ink`, `--muted`, `--border`, `--accent`, `--accent-dark`, and `--danger` if the global spec defines it; otherwise use the fallback below). **Dependency:** if the global token names change, only the right-hand side of these declarations changes.

```css
:root {
  /* surfaces */
  --sheet-bg: var(--surface);
  --sheet-bg-raised: var(--bg);                       /* grouped rows inside a sheet */
  --sheet-header-material: rgba(255,255,255,.82);   /* literal; see the color-mix note below */
  --sheet-scrim: rgba(10, 14, 12, 0.40);
  --sheet-scrim-stacked: rgba(10, 14, 12, 0.22);      /* extra scrim on top of an already-open sheet */
  --sheet-grabber: color-mix(in srgb, var(--ink) 22%, transparent);
  --sheet-hairline: color-mix(in srgb, var(--ink) 10%, transparent);
  --sheet-close-bg: color-mix(in srgb, var(--ink) 8%, transparent);
  --sheet-close-ink: color-mix(in srgb, var(--ink) 60%, transparent);
  --sheet-danger: var(--danger, #e5484d);
  --sheet-danger-bg: color-mix(in srgb, var(--sheet-danger) 10%, transparent);
  --sheet-shadow: 0 -1px 0 var(--sheet-hairline), 0 -12px 40px rgba(0,0,0,.14);
  --dialog-shadow: 0 0 0 1px var(--sheet-hairline), 0 24px 64px rgba(0,0,0,.22), 0 4px 12px rgba(0,0,0,.08);

  /* geometry */
  --sheet-radius: 22px;          /* top corners on mobile */
  --dialog-radius: 18px;
  --sheet-pad-x: 20px;
  --sheet-gap-top: 10px;         /* min gap between the sheet top and the safe-area top, so a "card" edge stays visible */
  --sheet-max-h: calc(100dvh - env(safe-area-inset-top, 0px) - var(--sheet-gap-top));
  --sheet-btn-h: 52px;           /* primary buttons inside sheets */
  --sheet-row-h: 56px;           /* list rows (members, lists) */
  --sheet-hit: 44px;             /* minimum hit target */

  /* motion (CSS-driven parts only; touch physics is in §5) */
  --ease-out-strong: cubic-bezier(0.23, 1, 0.32, 1);
  --ease-drawer: cubic-bezier(0.32, 0.72, 0, 1);
  --dur-press: 120ms;
  --dur-dialog-in: 220ms;
  --dur-dialog-out: 150ms;
  --dur-scrim-in: 260ms;
  --dur-scrim-out: 180ms;
  --dur-fade-reduced: 180ms;

  /* z scale (whole app) */
  --z-sheet-base: 100;           /* + 10 per stack depth: 100, 110, 120 */
  --z-celebrate: 300;
  --z-confetti: 350;
  --z-toast: 400;                /* toast must sit above any sheet (undo, "link copied") */
}
html[data-theme="dark"] {
  --sheet-scrim: rgba(0, 0, 0, 0.62);
  --sheet-scrim-stacked: rgba(0, 0, 0, 0.35);
  --sheet-bg: #232323;           /* literal: a hair lighter than --surface #1e1e1e, so it reads as raised. No color-mix on load-bearing fills (iOS < 16.2) */
  --sheet-header-material: rgba(35,35,35,.80);
  --sheet-grabber: rgba(255,255,255,.28);
  --sheet-hairline: rgba(255,255,255,.08);
  --sheet-close-bg: rgba(255,255,255,.10);
  --sheet-close-ink: rgba(255,255,255,.70);
  --sheet-shadow: 0 -1px 0 var(--sheet-hairline), 0 -12px 40px rgba(0,0,0,.5);
  --dialog-shadow: 0 0 0 1px var(--sheet-hairline), 0 24px 64px rgba(0,0,0,.6);
}
```

**`color-mix` rule:** iOS Safari before 16.2 doesn't support `color-mix()`, and a declaration that uses it becomes invalid at computed-value time, which makes the property transparent or unset. Use it **only** for decorative tints (grabber, hairlines, close-button fill, focus rings, danger tint, hover shades), where "transparent" is an acceptable degradation. Load-bearing fills (`--sheet-bg`, scrim, header material, button fills) are literal values or plain `var()` references.

**Toast and celebration (cross-facet requirement):** `.toast { z-index: var(--z-toast) }` (today it is 200, which is below sheets), `.celebrate { z-index: var(--z-celebrate) }`, `.confetti { z-index: var(--z-confetti) }`. When a sheet is open, the toast lifts above the sheet's footer: `.toast { bottom: calc(20px + env(safe-area-inset-bottom,0px) + var(--toast-lift, 0px)) }`. The controller sets `--toast-lift` on `<html>` to `0px` when no sheet is open. When the top sheet has a sticky footer, it sets it to the footer's **measured** `offsetHeight` (a stacked two-button footer is about 136px) minus the safe-area padding already in the toast's `bottom`, and re-measures on resize. That way the "הקישור הועתק" toast doesn't cover the copy button. The undo toast after a confirm closes appears at its normal position.

---

## 3. Anatomy (DOM)

Keep the outer element and its id. Replace the inner markup with:

```html
<div class="modal" id="shareModal" data-variant="sheet" data-size="fit" hidden>
  <div class="sheet-scrim" data-sheet-scrim></div>
  <section class="sheet" role="dialog" aria-modal="true" aria-labelledby="shareModal-title" tabindex="-1">
    <div class="sheet-grabber" aria-hidden="true"></div>            <!-- mobile only -->
    <header class="sheet-head" data-drag-handle>
      <h2 class="sheet-title" id="shareModal-title">שיתוף הרשימה</h2>
      <button class="sheet-x" type="button" data-sheet-close aria-label="סגירה">
        <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"/></svg>
      </button>
    </header>
    <div class="sheet-body" data-sheet-scroll>
      <!-- content -->
    </div>
    <footer class="sheet-foot">                                      <!-- optional, sticky -->
      <button class="sbtn sbtn-secondary" type="button">…</button>
      <button class="sbtn sbtn-primary" type="button">…</button>   <!-- primary is LAST in DOM -->
    </footer>
  </section>
</div>
```

- `data-variant`: `sheet` (default) | `action` (confirm) | `viewer` (image) | `blocking` (merge).
- `data-size`: `fit` (content height, capped at `--sheet-max-h`) | `large` (always `--sheet-max-h`). There are no medium detents. A detent that translates the sheet partly off-screen would hide the sticky footer, and in merge the footer holds the only exits. "Snap" here means a release always springs to the single rest position, using the release velocity.
- The `hidden` attribute is removed on open and restored after the exit animation ends. `.show` is added on open and removed when closing starts.
- Titles move from `<h3>` to `<h2>` with an id for `aria-labelledby`. **Emoji are removed from sheet titles.** Titles are plain words ("שיתוף הרשימה", not "🔗 שיתוף הרשימה"). An emoji in a title adds noise and is read aloud by screen readers. Emoji stay only where they carry meaning (👑 owner, 🎉 done).
- `.sheet-x` is shown on every sheet except `action` and `blocking`. It sits at the **inline-end** of the header, which is the left side in RTL, matching iOS's trailing close.

### 3.1 Id map: what happens to every id the script touches (read this before editing)

The script binds `.onclick` at load time with `document.getElementById(...)`. **If an id disappears and its JS line stays, a TypeError at load stops every line after it.** For each id, either keep it or delete its JS line in the same edit.

| Old id | New element / fate |
|---|---|
| `shareClose` | **kept** on the share sheet's `.sheet-x` (`<button class="sheet-x" id="shareClose" data-sheet-close>`). Its JS `.onclick` line is **deleted**, because the controller closes via `data-sheet-close` and `onClose: stopScan` |
| `membersClose`, `listsClose`, `installClose`, `imgViewClose` | **kept** on each sheet's `.sheet-x`. Their `.onclick` lines are deleted |
| `existingCancel`, `pasteCancel` | **removed** (✕, drag and Esc cancel). Delete their `.onclick` lines |
| `doneClose` | **kept** on the footer's secondary "סגירה" button, with `data-sheet-close`. Delete its `.onclick` line |
| `promptCancel`, `confirmCancel`, `promptOk`, `confirmOk` | **kept** (secondary/primary buttons). They are rebound in §6.3 |
| `scanBtn` | **kept** as the "סריקת קוד" tab (`role="tab"`). Its handler becomes "select scan tab → start camera" |
| `scanStop` | **removed**. Switching back to "הקוד שלי" stops the camera. Delete `scanStop.onclick=stopScan` and the `const scanStop` lookup |
| `scanArea` | **kept** as the scan tab's panel (`role="tabpanel"`). `stopScan()` hiding it is harmless, because the tab switch sets visibility |
| `shareCopy`, `mergeApply`, `mergeDiscard`, `leaveListBtn`, `existingConfirm`, `pasteApply` | **kept**, restyled as `.sbtn` |
| Content ids (all **kept**, same element role) | `shareQr`, `shareLink`, `scanVideo`, `scanStatus`, `mergeList`, `membersList`, `listsList`, `installStep`, `installBox`, `doneMsg`, `doneWaList`, `pasteText`, `promptInput`, `promptTitle`, `confirmTitle`, `confirmText`, `existingPhone`, `imgViewImg` |
| New ids | `<modalId>-title` on each `<h2>`, `shareTabCode` (tab 1) and `shareCodePanel` (its panel; the scan panel is the existing `scanArea`), `pasteCount`, `promptCount`, `mergeError` |

### 3.2 Old CSS: delete vs keep

- **Delete:** `.modal`, `.modal.show`, `.modal-actions`, `.modal-actions.center`, `.modal-box h3`, `.mode-legend`, `.mode-leg`, `.sw-*`, `.mtag-*`, and `.modal-box input/textarea` (replaced by `.sfield`). Replace `.merge-item`/`.list-row` with `.srow`.
- **Keep `.modal-box`, `.m-hint` and `.gender-dot`.** `#loginScreen` (≈line 184) uses `.modal-box` as its card. Restyling it is the login facet's job, not this one. Don't remove the class.

---

## 4. Visual spec

### 4.1 Layout CSS (mobile sheet = default)

```css
.modal[hidden] { display: none; }
.modal {
  position: fixed; inset: 0; z-index: var(--z-sheet-base);
  display: flex; align-items: flex-end; justify-content: center;
  /* the keyboard offset is written here by the controller (§7.1) */
  padding-bottom: var(--kb, 0px);
}
.sheet-scrim {
  position: absolute; inset: 0; background: var(--sheet-scrim);
  opacity: 0;                     /* driven by JS: progress 0..1 */
  -webkit-tap-highlight-color: transparent;
}
.sheet {
  position: relative; width: 100%; max-width: 640px;
  max-height: var(--sheet-max-h);
  display: flex; flex-direction: column;
  background: var(--sheet-bg); color: var(--ink);
  border-radius: var(--sheet-radius) var(--sheet-radius) 0 0;
  box-shadow: var(--sheet-shadow);
  transform: translate3d(0, 100%, 0);   /* JS takes over on open */
  will-change: transform;
  outline: none;
  /* NO overflow:hidden here, because it would clip ::after below. Rounded corners are kept by giving
     .sheet-head the same top radius (it is the top-most painted child) and the body/foot are square at the bottom edge. */
}
/* a solid extension below the sheet, so a spring overshoot or upward rubber-band never shows a gap at the bottom */
.sheet::after {
  content: ""; position: absolute; inset-inline: 0; top: 100%; height: 40vh;
  background: var(--sheet-bg);
}
.modal[data-size="large"] .sheet { height: var(--sheet-max-h); }

.sheet-grabber {
  position: absolute; top: 6px; inset-inline: 0; margin-inline: auto;
  width: 36px; height: 5px; border-radius: 3px; background: var(--sheet-grabber);
  pointer-events: none;
}
.sheet-head {
  position: sticky; top: 0; z-index: 2;
  display: flex; align-items: center; gap: 12px;
  min-height: 60px; padding: 18px var(--sheet-pad-x) 10px;
  border-radius: var(--sheet-radius) var(--sheet-radius) 0 0;
  background: var(--sheet-bg);
  touch-action: none;            /* the header is a pure drag surface */
  user-select: none; -webkit-user-select: none;
  cursor: grab;
}
.sheet-title {
  flex: 1; margin: 0;
  font-size: 20px; line-height: 1.2; font-weight: 700; letter-spacing: -0.01em;
  text-align: start;
}
.sheet-sub {   /* optional line under the title (used by merge, install, existing) */
  margin: 2px 0 0; font-size: 15px; line-height: 1.45; color: var(--muted); font-weight: 400;
}
.sheet-x {
  position: relative; flex: none;
  width: 30px; height: 30px; border-radius: 50%; border: 0; padding: 0;
  display: grid; place-items: center;
  background: var(--sheet-close-bg); color: var(--sheet-close-ink);
  cursor: pointer; touch-action: manipulation;
  transition: transform var(--dur-press) var(--ease-out-strong), background-color var(--dur-press) ease;
}
.sheet-x::before { content: ""; position: absolute; inset: -7px; }   /* 44px hit area */
.sheet-x:active { transform: scale(0.9); }

.sheet-body {
  flex: 1 1 auto; min-height: 0;
  overflow-y: auto; overscroll-behavior: contain;
  -webkit-overflow-scrolling: touch;
  padding: 2px var(--sheet-pad-x) 20px;
  touch-action: pan-y;
}
/* no footer: the body owns the bottom safe area */
.sheet-body:last-child { padding-bottom: calc(20px + env(safe-area-inset-bottom, 0px)); }

.sheet-foot {
  position: sticky; bottom: 0; z-index: 2;
  display: flex; flex-direction: column-reverse; gap: 8px;   /* primary (last in DOM) shows on TOP on mobile */
  padding: 12px var(--sheet-pad-x) calc(12px + env(safe-area-inset-bottom, 0px));
  background: var(--sheet-bg);
}
/* scroll-edge effects: a hairline and a material appear only when content actually scrolls under the header or footer */
.sheet[data-scrolled-top] .sheet-head {
  background: var(--sheet-header-material);
  -webkit-backdrop-filter: blur(16px) saturate(180%); backdrop-filter: blur(16px) saturate(180%);
  box-shadow: 0 1px 0 var(--sheet-hairline);
}
.sheet[data-scrolled-bottom] .sheet-foot { box-shadow: 0 -1px 0 var(--sheet-hairline); }
```

The controller sets `data-scrolled-top` when `body.scrollTop > 2`, and sets `data-scrolled-bottom` when `scrollHeight - scrollTop - clientHeight > 2`, using a passive scroll listener.

### 4.2 Buttons inside sheets (`.sbtn`)

These are sheet-local so they don't collide with the global `.btn`. If the global button spec ends up with identical values, alias them.

```css
.sbtn {
  appearance: none; border: 0; font: inherit;
  min-height: var(--sheet-btn-h); padding: 0 18px; border-radius: 14px;
  font-size: 17px; font-weight: 600; letter-spacing: -0.005em;
  display: inline-flex; align-items: center; justify-content: center; gap: 8px;
  width: 100%; cursor: pointer;
  touch-action: manipulation; user-select: none; -webkit-user-select: none;
  transition: transform var(--dur-press) var(--ease-out-strong), background-color 160ms ease, opacity 160ms ease;
}
.sbtn:active:not(:disabled) { transform: scale(0.97); }
.sbtn-primary   { background: var(--accent); color: #fff; }
.sbtn-primary:active:not(:disabled) { background: var(--accent-dark); }
.sbtn-secondary { background: var(--sheet-bg-raised); color: var(--ink); box-shadow: inset 0 0 0 1px var(--border); }
.sbtn-plain     { background: transparent; color: var(--accent-dark); min-height: 44px; font-weight: 600; }
html[data-theme="dark"] .sbtn-plain { color: var(--accent); }
.sbtn-danger    { background: var(--sheet-danger); color: #fff; }
.sbtn-danger-soft { background: var(--sheet-danger-bg); color: var(--sheet-danger); }
.sbtn-wa        { background: #25D366; color: #fff; text-decoration: none; }
.sbtn:disabled  { opacity: .45; cursor: default; }
.sbtn:focus-visible, .sheet-x:focus-visible, .srow:focus-visible {
  outline: 3px solid color-mix(in srgb, var(--accent) 55%, transparent); outline-offset: 2px;
}
.sbtn[aria-busy="true"] { color: transparent; pointer-events: none; position: relative; }
.sbtn[aria-busy="true"]::after {
  content: ""; position: absolute; width: 20px; height: 20px; border-radius: 50%;
  border: 2.5px solid rgba(255,255,255,.45); border-top-color: #fff;
  animation: sbtn-spin 700ms linear infinite;
}
.sbtn-secondary[aria-busy="true"]::after, .sbtn-danger-soft[aria-busy="true"]::after {
  border-color: color-mix(in srgb, var(--ink) 20%, transparent); border-top-color: var(--ink);
}
@keyframes sbtn-spin { to { transform: rotate(360deg); } }
@media (hover: hover) and (pointer: fine) {
  .sbtn-primary:hover:not(:disabled) { background: color-mix(in srgb, var(--accent) 88%, #000); }
  .sbtn-secondary:hover:not(:disabled) { background: color-mix(in srgb, var(--sheet-bg-raised) 92%, var(--ink)); }
  .sheet-x:hover { background: color-mix(in srgb, var(--ink) 13%, transparent); }
}
```

Button states:

| State | Look |
|---|---|
| default | as above |
| hover (fine pointer only) | 12% darker fill |
| active | `scale(.97)`, darker fill, 120ms ease-out, applied on press and not on release |
| focus-visible | 3px accent ring at 55% |
| disabled | opacity .45 and no press scale |
| loading | `aria-busy="true"`: label hidden, 20px spinner, the other footer button disabled |

### 4.3 Form fields inside sheets

```css
.sfield {
  width: 100%; min-height: 52px; padding: 0 16px;
  font: inherit; font-size: 17px;            /* ≥16px: prevents iOS zoom-on-focus */
  color: var(--ink); background: var(--sheet-bg-raised);
  border: 1px solid var(--border); border-radius: 14px;
  transition: border-color 160ms ease, box-shadow 160ms ease;
}
.sfield:focus { outline: none; border-color: var(--accent); box-shadow: 0 0 0 4px color-mix(in srgb, var(--accent) 22%, transparent); }
.sfield[aria-invalid="true"] { border-color: var(--sheet-danger); box-shadow: 0 0 0 4px var(--sheet-danger-bg); }
textarea.sfield { min-height: 0; height: 100%; padding: 14px 16px; line-height: 1.55; resize: none; }
.sfield-error { margin: 8px 2px 0; font-size: 14px; color: var(--sheet-danger); min-height: 1.4em; }
```

Phone inputs: `type="tel" inputmode="tel" autocomplete="tel" dir="ltr" style="text-align:right"` plus `enterkeyhint="go"`. The number is LTR, aligned to the RTL edge.

### 4.4 Desktop dialog

```css
@media (min-width: 640px) and (hover: hover) and (pointer: fine) {
  .modal { align-items: center; padding: 24px; }
  .sheet {
    max-width: var(--dialog-w, 440px);
    max-height: min(720px, calc(100dvh - 48px));
    border-radius: var(--dialog-radius);
    box-shadow: var(--dialog-shadow);
    transform: none; opacity: 0; scale: .96;
    transition: opacity var(--dur-dialog-in) var(--ease-out-strong), scale var(--dur-dialog-in) var(--ease-out-strong);
    will-change: auto;
  }
  .sheet { overflow: hidden; }   /* desktop: no under-extension needed, so clip children to the radius */
  .sheet::after, .sheet-grabber { display: none; }
  .sheet-head { cursor: default; touch-action: auto; padding-top: 20px; }
  .modal.show .sheet { opacity: 1; scale: 1; }
  .modal.closing .sheet { opacity: 0; scale: .98; transition-duration: var(--dur-dialog-out); transition-timing-function: ease-out; }
  .sheet-scrim { transition: opacity var(--dur-scrim-in) ease-out; }
  .modal.show .sheet-scrim { opacity: 1; }
  .modal.closing .sheet-scrim { opacity: 0; transition-duration: var(--dur-scrim-out); }
  .sheet-foot { flex-direction: row; justify-content: flex-end; padding-bottom: 16px; }
  .sheet-foot .sbtn { width: auto; min-width: 112px; min-height: 44px; font-size: 15px; border-radius: 12px; }
  .modal[data-size="large"] .sheet { height: min(720px, calc(100dvh - 48px)); }
}
```

- Use the individual `scale` property rather than `transform`, so the dialog's transform stays free.
- Exit is faster than enter (150ms vs 220ms): the user has already decided, so the system responds quickly.
- `transform-origin: center`. Modals are not anchored to a trigger.
- Desktop footer in RTL: `justify-content:flex-end` packs to the left, and because the primary is last in the DOM it lands at the far left. That is the trailing edge, where macOS puts the default button.
- Widths via `--dialog-w`: confirm 360px, prompt 400px, existing/done 420px, share/members/lists 440px, install 480px, paste/merge 560px.
- No drag on desktop. The controller doesn't bind pointer handlers when `matchMedia(DESKTOP_MQ).matches` (and it listens for changes).

### 4.5 Stacked sheets (confirm on top of members, prompt on top of members, and so on)

Stack depth tops out at 3 (z 100/110/120). When a child opens:

- **Mobile:** the parent `.sheet` is driven by the child's spring progress `p` (0 = child closed, 1 = child open). In the same rAF tick that writes the child, write the parent directly: `parent.style.transform = 'translate3d(0,' + (-8*p) + 'px,0) scale(' + (1 - 0.06*p) + ')'` with `transform-origin: 50% 0`. There is no CSS variable, per §5.2. The parent's `.sheet-scrim` stays. The child adds its own scrim at `--sheet-scrim-stacked`. When the child closes, the parent springs back to `scale(1)`. This is the iOS "pushed back" card.
- **Desktop:** the parent stays where it is and its content gets `filter: brightness(.96)`. The child's scrim is `--sheet-scrim-stacked`.
- Only the **top** sheet is interactive. Lower sheets get `inert`, and Esc or back closes only the top one.
- Reduced motion: no scale. The parent only dims, using opacity of an overlay.

### 4.6 Action-sheet variant (`confirmModal`)

On a phone, a destructive confirm is an **action sheet** in the thumb zone. It is not a centered alert.

```
┌───────────────────────────────┐
│            ▬▬▬                │  grabber
│   למחוק את הרשימה?             │  title 20/700, start-aligned
│   הרשימה וכל הפריטים שבה        │  text 15/1.45 muted
│   יימחקו גם אצל 2 משתתפים.     │
│                               │
│ ┌───────────────────────────┐ │
│ │        מחיקת הרשימה        │ │  .sbtn-danger (destructive) or .sbtn-primary (non-destructive)
│ └───────────────────────────┘ │
│ ┌───────────────────────────┐ │
│ │          ביטול            │ │  .sbtn-secondary — closest to the thumb, the safe choice
│ └───────────────────────────┘ │
└───────────────────────────────┘
```

- No `.sheet-x` and no sticky footer. The buttons live in `.sheet-body`, and `.sheet-foot` is not used.
- `askConfirm(title, text, okLabel, opts)` gets an optional 4th argument: `{ tone: 'danger' | 'primary' }`, with `'danger'` as the default to stay backward compatible.
- **The default focus is "ביטול".** Enter does not confirm a destructive action by accident.
- `okLabel` with no emoji: "מחיקה", "איפוס", "עזיבה". Callers should drop the leading emoji. The controller also strips a leading emoji plus space as a safety net: `label.replace(/^\p{Extended_Pictographic}️?\s*/u,'')`.
- Desktop: a 360px alert dialog with the buttons in a row (Cancel on the right, the action on the left), via the same `column-reverse` → `row` switch.

### 4.7 Full-screen viewer (`imgView`)

- `.modal[data-variant="viewer"]`: the scrim is `#000` at opacity 1 (scaled with drag progress). The `.sheet` has a transparent background, `max-height: 100dvh`, and no radius, grabber or shadow.
- `<img>`: `max-width: 100vw; max-height: calc(100dvh - 120px); object-fit: contain; border-radius: 12px;` centered.
- Close button: a 36px circle, `rgba(255,255,255,.16)` background and white ✕, fixed at `top: calc(12px + env(safe-area-inset-top))` and `inset-inline-end: 12px` (top-left in RTL).
- Caption under the image: the item name, in white at 70% opacity, 15px. The opener passes `{title: item.name}`.
- Open: if the trigger contains an `<img>` (a thumbnail, if facet 0X adds one), do a FLIP from the trigger rect, with the spring at damping 1 and response 0.35. Otherwise fade the scrim in and scale the image 0.94 → 1 with the same spring.
- Drag: vertical in **both** directions, tracked 1:1, with `scale = 1 - min(|dy|/1200, .15)` and `scrim opacity = 1 - min(|dy|/400, .8)`. Release dismisses if `|dy| > 120px` or `|v| > 0.5px/ms`. It exits in the drag direction with the same spring and handed-off velocity. Otherwise it springs back.
- A tap on the black area closes it. A tap on the image does nothing.

---

## 5. Motion

### 5.1 Decision table

| Interaction | How often | Animate? | Mechanism | Values |
|---|---|---|---|---|
| Sheet open (button tap) | occasional | yes | rAF spring, y: 100% → 0 | damping **1.0**, response **0.36s**. No overshoot, because nothing was thrown |
| Sheet close (button, Esc, back, backdrop) | occasional | yes | rAF spring to 100% | damping **1.0**, response **0.28s** (exit faster than enter) |
| Drag release → dismiss | — | yes | spring to the sheet height, **v₀ = release velocity** | damping 1.0, response 0.30s |
| Drag release → stay or snap | — | yes | spring back to rest, **v₀ = release velocity** | damping **0.82**, response **0.32s** (Apple drawer). A small bounce is earned, because the user threw it |
| Parent push-back (stacking) | rare | yes | same spring as the child | damping 1.0, response 0.36s |
| Scrim | follows the sheet | yes | `opacity = 1 - y/height`, written in the same rAF tick | — |
| Desktop dialog in / out | occasional | yes | CSS transition | 220ms / 150ms, `cubic-bezier(0.23,1,0.32,1)` in, `ease-out` out, scale .96 → 1 |
| Blocking nudge (merge, Esc or backdrop) | rare | yes | spring y: 0 → -14px → 0, i.e. impulse velocity -900px/s at target 0 | damping 0.5, response 0.25 |
| Segment switch (share: code ↔ scan) | rare | yes | cross-fade with a slight blur on the panel | 180ms `ease-out`, `filter: blur(2px)` mid-way |
| List row press | often | press only | `:active` background, 80ms | no scale on rows |
| Keyboard open or close | — | **no** | the offset is written directly from `visualViewport` | follows the OS |

### 5.2 Spring engine (paste into the controller)

Apple's parameterization: `stiffness = (2π / response)²` and `damping coeff = 4π·ζ / response`, with mass 1. Integrated with fixed 1/240s sub-steps (semi-implicit Euler) for stability at any frame rate. It is interruptible: `retarget()` keeps the **current position and velocity**.

```js
function Spring({ from, to, velocity = 0, damping = 1, response = 0.36, onUpdate, onRest }) {
  const k = Math.pow(2 * Math.PI / response, 2);
  const c = 4 * Math.PI * damping / response;
  let x = from, v = velocity, target = to, raf = 0, last = 0, stopped = false;
  function tick(t) {
    if (stopped) return;
    let dt = Math.min((t - last) / 1000, 1 / 30); last = t;
    while (dt > 0) {                       // fixed sub-steps
      const h = Math.min(dt, 1 / 240); dt -= h;
      const a = -k * (x - target) - c * v;
      v += a * h; x += v * h;
    }
    if (Math.abs(v) < 2 && Math.abs(x - target) < 0.4) { x = target; v = 0; onUpdate(x); stopped = true; onRest && onRest(); return; }
    onUpdate(x);
    raf = requestAnimationFrame(tick);
  }
  last = performance.now(); raf = requestAnimationFrame(tick);
  return {
    get value() { return x; }, get velocity() { return v; },
    retarget(newTo, opts = {}) { target = newTo; if (opts.velocity != null) v = opts.velocity; if (stopped) { stopped = false; last = performance.now(); raf = requestAnimationFrame(tick); } },
    stop() { stopped = true; cancelAnimationFrame(raf); },
  };
}
```

- Units: px and px/s. `onUpdate(y)` writes `sheet.style.transform = 'translate3d(0,'+y+'px,0)'` and `scrim.style.opacity = clamp(1 - y / sheetH, 0, 1)`. Write `transform` directly on the element and never through an inherited CSS variable (avoids style recalc on children).
- **Interruption:** if the user grabs a sheet mid-open or mid-close, `spring.stop()` and the drag continues from `spring.value`, which is the presentation value. If they press ✕ during the open animation, `retarget(sheetH)` reverses with the velocity carried through, so there's no brick wall.

### 5.3 Drag gesture (mobile sheets)

Pointer Events only (`pointerdown/move/up/cancel`) on `.sheet`.

1. **Start:** on `pointerdown`, if `e.isPrimary` is false or a drag is already active, ignore it (multi-touch guard). Record `startY`, `startSheetY = spring ? spring.value : currentY`, and a history of `{y, t}`.
2. **Who may drag:**
   - Header and grabber area: always.
   - Body: only when `body.scrollTop <= 0` **and** the first movement is downward. If the body is scrolled, let native scroll win.
   - Inside `input`, `textarea`, `select`, `video` or `[data-no-drag]`: never.
3. **Hysteresis:** do nothing until `|dy| > 8px`. If `|dx| > |dy|` at that moment, abandon the drag (horizontal intent). Otherwise call `setPointerCapture(e.pointerId)`, stop the running spring at its current value, add `.dragging` to the sheet (sets `user-select:none` and `cursor:grabbing`), and while dragging from the body set `body.style.overflowY = 'hidden'`.
4. **Track 1:1 with grab offset preserved:** `y = startSheetY + (e.clientY - startY)`.
   - Below the rest position (`y > rest`): follows the finger exactly.
   - Above the top (`y < topLimit`): rubber-band. `y = topLimit - rubber(topLimit - raw, sheetH)` with `rubber(o, d, c = 0.55) = (o * d * c) / (d + c * o)`.
   - Blocking sheets (merge): rubber-band in **both** directions around rest.
5. **Velocity:** take the slope of the last 80ms of samples in px/s. Positive means down.
6. **Release:**
   - Project: `projected = y + (v / 1000) * 0.998 / (1 - 0.998)`, so `≈ y + v * 0.499`. This is Apple's `project()` with the normal deceleration rate of 0.998.
   - **Dismiss** if the sheet is dismissible and (`projected > rest + sheetH * 0.5` **or** `v > 500`, positive) and `y > rest + 12`. Spring to `sheetH`, using the release velocity as v₀, then run `close(id, 'drag')`.
   - Otherwise spring back to `rest` with v₀, damping 0.82.
   - Use the **sign** of velocity, not the position, to break ties: a flick up from 60% down stays open.
7. **Cleanup:** remove `.dragging`, restore body overflow, and release the pointer.

`touch-action`: `.sheet-head` and `.sheet-grabber` use `none`. `.sheet-body` uses `pan-y`; the JS takes over only under the rules above. Use **no** `touchmove` preventDefault anywhere.

### 5.4 Haptics (Android only, silent on iOS)

`navigator.vibrate?.(8)` fires on exactly three causal events, on the same frame as the visual:
- a drag crosses the dismiss threshold (once per gesture, as the sheet starts to dim past 50%)
- a QR code is found
- the merge nudge

Nothing else.

### 5.5 Reduced motion (`prefers-reduced-motion: reduce`)

- Open and close: **no travel**. The sheet sits at `rest` and fades in with `opacity 0→1` over 180ms `ease-out`. The scrim fades too. Close fades out over 150ms.
- Drag still tracks 1:1, because it is user-driven. On release, a dismiss **fades out** from where the finger left it (150ms). A cancel snaps back over 150ms `ease-out` with no spring overshoot.
- Stacking: no parent scale, only a dim overlay.
- Merge nudge: replaced by a 2px red outline flash on the footer for 300ms.
- Viewer: no FLIP. Cross-fade only.
- Segment switch: instant swap, no blur.
- Detect it with `matchMedia('(prefers-reduced-motion: reduce)')` and listen for changes.

### 5.6 Reduced transparency and increased contrast

```css
@media (prefers-reduced-transparency: reduce) {
  .sheet[data-scrolled-top] .sheet-head { background: var(--sheet-bg); -webkit-backdrop-filter: none; backdrop-filter: none; }
  :root { --sheet-scrim: rgba(10,14,12,.55); }
  html[data-theme="dark"] { --sheet-scrim: rgba(0,0,0,.75); }
}
@media (prefers-contrast: more) {
  .sheet { box-shadow: 0 0 0 2px var(--ink); }
  .sbtn-secondary { box-shadow: inset 0 0 0 2px var(--ink); }
  .sfield { border-width: 2px; }
}
```

---

## 6. Controller API (`Sheet`)

One object in the main script, placed before any code that opens modals.

### 6.1 Surface

```js
const DESKTOP_MQ = '(min-width: 640px) and (hover: hover) and (pointer: fine)';
const Sheet = {
  open(id, opts) {},        // opts: { dismissible = true, onClose(reason), initialFocus: el|selector|'sheet',
                            //         returnFocus = document.activeElement, title,
                            //         onDismissBlocked(reason) }  — dismissible may be a boolean OR a function () => boolean
  close(id, reason) {},     // reason: 'button' | 'drag' | 'escape' | 'back' | 'backdrop' | 'programmatic' | 'navigate'
  closeAll(reason) {},      // used before location.href navigation (scan found, leave, delete)
  isOpen(id) {},            // boolean
  top() {},                 // id of the top-most sheet or null
  nudge(id) {},             // blocking feedback
  setBusy(id, btn, busy) {} // aria-busy on btn; disables every other .sbtn and .sheet-x in that sheet; pauses drag-dismiss
};
```

### 6.2 Behavior of `open`

1. If it is already open, focus it and return.
2. Remember `returnFocus`. Push the id onto `stack`. Set z-index `100 + 10*depth`. Remove `hidden` and add `.show`.
3. `inert` everything except the top sheet and the toast: `#app`, `#loginScreen`, `#installBanner` and every lower `.modal`. Fallback when `'inert' in HTMLElement.prototype` is false: set `aria-hidden="true"` on those, and run a keydown Tab-wrap inside the top sheet (first ↔ last focusable).
4. Add `.sheet-open` to `<html>`, with `html.sheet-open { overflow: hidden; }`. With `overscroll-behavior: contain` on the body, this stops scroll chaining.
5. History: `history.pushState({sheet: id}, '', location.href)`, the **same URL**, so `/l/<id>` routing is unaffected.
6. Focus, **synchronously inside the opening click handler** (iOS only raises the keyboard for a focus inside a user gesture):
   - prompt and existing-user: the input, with `focus({preventScroll:true})`
   - confirm: the Cancel button
   - everything else: the `.sheet` container (`tabindex=-1`), so no keyboard pops
7. Animate: mobile uses the spring from `sheetH` to `rest`. Desktop: remove `hidden`, **force a reflow** (`void sheet.offsetHeight`), and only then add `.show`. Doing both in the same frame skips the transition. Reduced motion fades.
8. Set `--toast-lift` (§2).

**`close(id, reason)`:**
1. If not dismissible and the reason is one of `drag`, `escape`, `back` or `backdrop`, call `nudge(id)` and return. (For `back`, first re-push the state.)
2. Pop from the stack, remove `.show`, and add `.closing`. Animate out. On rest (spring `onRest`; on desktop `transitionend` on `.sheet` for `opacity`, **plus a `setTimeout` fallback of duration + 50ms**, whichever comes first, guarded so it runs once), set `hidden` and remove `.closing`.
3. Un-inert the layer below. If the stack is now empty, remove `.sheet-open`.
4. If the reason is not `back` or `navigate`, call `history.back()` behind a one-shot `ignoreNextPop` flag, so the popstate handler doesn't close a second sheet.
5. Restore focus to `returnFocus` with `preventScroll:true`, if it is still in the DOM and not inert.
6. Call `opts.onClose(reason)`. **This is where `askText` resolves `null` and `askConfirm` resolves `false`** for any reason other than their explicit OK button. OK calls `close(id,'button')` after setting a local `result`, and `onClose` resolves `result`. That gives one settle path and no double resolve.

**Global listeners:**
- `keydown` Escape: `Sheet.close(Sheet.top(), 'escape')` if a sheet is open. Ignore it while an IME composition is active (`e.isComposing`).
- `popstate`: if `ignoreNextPop`, clear it and return. Otherwise, if a sheet is open, `close(top, 'back')`. This makes Android back (system button or gesture) close the sheet instead of leaving the app. iOS standalone has no back gesture, so this matters on Android and in desktop browsers.
- **Known limitation:** Chrome skips history entries pushed without user activation. Merge (and done) open from a server response rather than a tap, so for those, back may leave the page instead of being caught. For merge that is acceptable: the joiner's solo list stays untouched on the server and the merge prompt reappears on the next join. Don't build workarounds.
- Scrim `click`: `close(id, 'backdrop')`. Use `click`, not `pointerdown`, so a drag that ends over the scrim doesn't close it.
- Any `[data-sheet-close]`: `close(id, 'button')`.
- `matchMedia(DESKTOP_MQ)` change: snap an open sheet to its final state with no animation.

### 6.3 Re-implemented helpers

```js
function askConfirm(title, text, okLabel, o = {}) {
  return new Promise(resolve => {
    let result = false;
    $('#confirmTitle').textContent = title;
    $('#confirmText').textContent = text || '';
    const ok = $('#confirmOk');
    ok.textContent = stripEmoji(okLabel || 'אישור');
    ok.className = 'sbtn ' + ((o.tone || 'danger') === 'danger' ? 'sbtn-danger' : 'sbtn-primary');
    ok.onclick = () => { result = true; Sheet.close('confirmModal', 'button'); };
    $('#confirmCancel').onclick = () => Sheet.close('confirmModal', 'button');
    Sheet.open('confirmModal', { initialFocus: '#confirmCancel', onClose: () => resolve(result) });
  });
}
function askText(title, initial, okLabel) {
  return new Promise(resolve => {
    let result = null;
    const inp = $('#promptInput');
    $('#promptTitle').textContent = title;
    $('#promptOk').textContent = stripEmoji(okLabel || 'שמירה');
    inp.value = initial || '';
    const sync = () => { $('#promptOk').disabled = !inp.value.trim(); };
    inp.oninput = sync; sync();
    const submit = () => { const v = inp.value.trim(); if (!v) return; result = v; Sheet.close('promptModal', 'button'); };
    $('#promptOk').onclick = submit;
    inp.onkeydown = e => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); submit(); } };
    $('#promptCancel').onclick = () => Sheet.close('promptModal', 'button');
    Sheet.open('promptModal', { initialFocus: inp, onClose: () => resolve(result) });
    if (initial) inp.select();
  });
}
```

### 6.4 Call sites to migrate (all of them)

Grep for `classList.add('show')` and `classList.remove('show')` and for `e.target===<modal>` backdrop handlers. Every one is replaced, and the backdrop handlers are deleted because the controller owns the scrim.

| Where (approximate line) | Today | Becomes |
|---|---|---|
| 497–509 existing user | add/remove + backdrop | `Sheet.open('existingModal',{initialFocus:'#existingPhone'})`. On success `Sheet.close(...,'programmatic')` |
| 655–667 lists | add/remove + backdrop | `Sheet.open('listsModal')`. On a row tap: mark it current, wait 140ms, `Sheet.close(...,'button')`, then `switchList()` |
| 670–697 askText / askConfirm | ad hoc | §6.3 |
| 749 image badge | add | `Sheet.open('imgView',{title:item.name})` |
| 805–817 paste | add/remove + backdrop | `Sheet.open('pasteModal',{initialFocus:'#pasteText'})`. Apply → `close('programmatic')` |
| 821–902 share + scan | add/remove ×4 + backdrop ×2 | `Sheet.open('shareModal',{onClose: stopScan})`. Delete both backdrop listeners. Scan-found → `stopScan(); Sheet.closeAll('navigate'); location.href=…` |
| 905–907 image | remove + backdrop | controller |
| 968, 1002 done | add/remove | `Sheet.open('doneModal')` |
| 1051–1071 merge | add/remove + no-op backdrop | `Sheet.open('mergeModal',{dismissible:false})`. Resolve → `close('programmatic')` |
| 1156–1158 install | add/remove + backdrop | `Sheet.open('installModal')` |
| 1238, 1253 members after leave/delete | remove | `Sheet.closeAll('navigate')` before the redirect |
| 1272–1275 members | add/remove + backdrop | `Sheet.open('membersModal')` |
| 606 `membersModal.classList.contains('show')` | reads state | keep it (`.show` remains the marker) or change it to `Sheet.isOpen('membersModal')` |

---

## 7. Native-feel details

### 7.1 Keyboard (prompt, existing user, paste)

```js
const vv = window.visualViewport;
function syncKb() {
  if (!vv) return;
  const kb = Math.max(0, window.innerHeight - vv.height - vv.offsetTop);
  document.documentElement.style.setProperty('--kb', kb > 40 ? kb + 'px' : '0px');
}
vv && vv.addEventListener('resize', syncKb); vv && vv.addEventListener('scroll', syncKb);
```

- `.modal { padding-bottom: var(--kb) }`, so the sheet rides on top of the keyboard. While `--kb > 0`, the sheet's max height becomes `calc(100dvh - var(--kb) - env(safe-area-inset-top) - var(--sheet-gap-top))`, and the footer's bottom safe-area padding drops to 12px because the keyboard covers the home indicator: `html[data-kb] .sheet-foot { padding-bottom: 12px }`. Set `data-kb` together with `--kb`.
- The update is not animated. It follows the OS keyboard animation frame by frame.
- **Dependency (head, other facet):** viewport meta gains `interactive-widget=resizes-content` for Android Chrome. Never use `maximum-scale` or `user-scalable=no`.

### 7.2 Overscroll

- `.sheet-body { overscroll-behavior: contain }` keeps its own bounce but never scrolls the list behind it.
- `html.sheet-open { overflow: hidden }`.

### 7.3 Tap behavior

All sheet controls use `touch-action: manipulation`, `user-select: none` and `-webkit-touch-callout: none`. Content text (share link, member names, image caption) stays selectable. Press feedback happens on `:active`, which is on press and not on release.

### 7.4 Safe areas

Sheets reach to the physical bottom edge. Only the footer and the body (when there is no footer) pad by `env(safe-area-inset-bottom)`. The viewer's close button pads by `env(safe-area-inset-top)`. The sheet height is capped by `--sheet-max-h`, which subtracts the top inset.

### 7.5 Theme-color while a sheet is open

The status-bar color should not flash. Leave `theme-color` alone: the scrim darkens the page under a translucent status bar in standalone mode, which matches iOS. **Exception:** the image viewer sets `theme-color` to `#000000` while open and restores the previous value on close.

---

## 8. Per-sheet content spec and Hebrew microcopy

The gender helper, added once: `const gx = (m, f) => (currentUser && currentUser.gender === 'f') ? f : m;`. Before login (the existing-user sheet), use the plural/neutral form the app already uses ("הזינו").

### 8.1 Existing user (`existingModal`), sheet, fit, 420px desktop

- Title: **"כבר יש לכם חשבון?"** · Sub: "הזינו את מספר הטלפון שאיתו נרשמתם."
- Body: `input.sfield#existingPhone` type tel, placeholder **"050-0000000"**, and below it `.sfield-error`.
- Footer: primary **"כניסה"**. There is no secondary button (✕ and drag cover cancel).
- States:
  - Empty submit: the field gets `aria-invalid` and the error reads "צריך מספר טלפון כדי להיכנס".
  - Loading: the primary is busy.
  - 404: "לא מצאנו משתמש עם המספר הזה. אפשר להירשם במסך הקודם." Keep the sheet open and keep focus in the field.
  - Network error: "אין חיבור כרגע. נסו שוב בעוד רגע."
- The primary is disabled until there are 9 or more digits.

### 8.2 Share (`shareModal`), sheet, fit, 440px desktop

Title **"שיתוף הרשימה"** · Sub: "מי שיסרוק או יפתח את הקישור יצטרף לרשימה."

Segmented control under the header (`role="tablist"`, two `role="tab"` buttons, 36px tall, full width). The track is `var(--sheet-bg-raised)` and the thumb is `var(--sheet-bg)` with `box-shadow: 0 1px 3px rgba(0,0,0,.12)`. The thumb slides with `translate` over 220ms `var(--ease-out-strong)`. RTL: the first tab is on the right.

- Tab 1 **"הקוד שלי"** (default):
  - The QR sits on a **white card in both themes** (scanners need a light quiet zone): 220×220 image, 14px padding, radius 20px, `box-shadow: 0 0 0 1px var(--sheet-hairline)`, centered. While it loads, a 220px rounded skeleton shimmers. Reduced motion uses a static fill.
  - Link row: a pill (`--sheet-bg-raised`, radius 12px, 48px tall) with the URL `dir="ltr"`, ellipsized in the middle at 15px. A copy icon button (44px) sits at inline-end.
  - Buttons:
    - primary **"שליחת קישור"**: `navigator.share({title:'רשימת קניות', text:'הצטרפו לרשימת הקניות שלנו', url})`, shown only if `navigator.share` exists.
    - secondary **"העתקת קישור"**: on success the label swaps to **"הועתק ✓"** for 1.6s with a cross-fade and `blur(2px)` bridge, and the width stays fixed. The same toast as today also fires.
    - If `navigator.share` is missing, "העתקת קישור" becomes the primary.
- Tab 2 **"סריקת קוד"** joins someone else's list:
  - Selecting the tab starts the camera, and leaving the tab **stops it**.
  - Viewfinder: a 1:1 square, `width: min(100%, 300px)`, radius 20px, black background, `object-fit: cover`. Four 24px accent corner brackets (3px stroke, radius 6) are drawn with an inset SVG. A thin accent scan line runs `translateY` 0 → 100% over 1.8s linear infinite. Reduced motion: no scan line.
  - Status text under the viewfinder (15px, muted), `aria-live="polite"`:
    - requesting: "מבקשים גישה למצלמה…"
    - scanning: "כוונו את המצלמה אל קוד ה-QR"
    - found: the corners turn solid accent and scale 1 → 1.04 (spring, damping 0.7), there's a haptic, and the text reads "נמצא! מצטרפים לרשימה…". Then `Sheet.closeAll('navigate')` and navigate.
    - a QR that is not a list link: "זה לא קוד של רשימת קניות". Keep scanning.
    - permission denied: the icon is replaced by a camera-off glyph, with "אין גישה למצלמה. אפשר לאשר אותה בהגדרות הדפדפן ולנסות שוב." and a secondary button **"לנסות שוב"**.
    - no camera, or `NotFoundError`: "לא נמצאה מצלמה במכשיר הזה."
    - neither BarcodeDetector nor jsQR is available: "הסריקה לא נתמכת בדפדפן הזה. אפשר לפתוח את הקישור ששלחו לך."
  - **The camera stops on every close path** (✕, drag, Esc, back, backdrop, tab switch, `visibilitychange` to hidden). This is the controller's `onClose: stopScan` plus a tab-switch hook.

### 8.3 Paste (`pasteModal`), large sheet, 560px desktop

- Title **"הדבקת רשימה"** · Sub: "כל מוצר בשורה. אפשר לכתוב כמות: \"3 חלב\". נסדר הכול לפי מחלקות."
- The body is a flex column, and the textarea `.sfield` fills the remaining height. Placeholder: "3 חלב\nקוטג׳\nעגבניות\nנייר טואלט". It has `enterkeyhint="enter"` and `dir="auto"`.
- A live counter under it (14px muted, debounced 150ms): "זוהו 7 מוצרים". It reuses the same line-filter as `pasteApply`, extracted into `parsePasteLines(text)`. At 0 it reads "עוד לא זוהו מוצרים".
- Footer: primary **"הוספה לרשימה"** (disabled at 0; when N > 0 its label is "הוספת 7 מוצרים").
- Dismiss guard: if the textarea is non-empty, a drag, Esc, back or backdrop opens `askConfirm('לוותר על הטקסט?', 'מה שהדבקת לא יישמר.', 'לוותר', {tone:'danger'})` stacked on top. Implement this as `dismissible: () => !pasteText.value.trim()` plus `onDismissBlocked`. The controller accepts a function for `dismissible`. Instead of a nudge, blocked dismissals call `onDismissBlocked`.

### 8.4 Image viewer (`imgView`): see §4.7

The close button's aria-label is "סגירת התמונה". Alt text is `item.name`.

### 8.5 Done (`doneModal`), sheet, fit

- Top: 🎉 at 44px, centered, with a single pop-in when the sheet settles (scale 0.8 → 1, spring damping 0.6, response 0.4; reduced motion shows it static). Title, centered for this sheet only: **"מזל טוב!"**.
- Message (17px, centered, `--ink`): the existing logic and strings, unchanged ("סיימת את הקניות! להודיע ל…?" / "\"X\" סיים/סיימה את הרשימה…"). "סיימת" is spelled the same for both genders, so it needs no `gx`.
- WhatsApp buttons become `.sbtn.sbtn-wa`, full width and stacked with an 8px gap. Label: **"לשלוח ל<שם פרטי> בוואטסאפ"**. Use a WhatsApp glyph (inline SVG 20px) instead of 📲.
- Footer: secondary **"סגירה"**.
- The confetti (z 350) falls above the sheet and is pointer-transparent.

### 8.6 Members (`membersModal`), sheet, fit

- Title **"משתתפים"** · Sub: "N אנשים ברשימה" (singular when N=1: "רק את/ה ברשימה": `gx('רק אתה ברשימה','רק את ברשימה')`).
- Rows (`.srow`, 56px, hairline separators inset from the start edge by 68px, iOS-style):
  - Avatar: a 40px circle showing the first letter of the first name, 17px/600. Background tint is blue `rgba(74,144,217,.16)` with ink `#2f6fb5`, or pink `rgba(232,123,164,.16)` with ink `#c2477a`. Dark mode: tint .24, ink `#7fb2ea` / `#f09ac0`. Gender is carried by color and never by ♂/♀ glyphs.
  - Name: 17px/500.
  - Secondary line, 14px muted: "את/ה" (`זה אתה` / `זו את` by the member's own gender) and/or **"מנהל/ת הרשימה"**. For the owner use `m.gender==='f' ? 'מנהלת הרשימה' : 'מנהל הרשימה'`, with a small 👑 before it.
  - Order: the owner first, then "me", then the rest alphabetically.
- Body actions:
  - `.sbtn-secondary` **"הזמנת משתתפים"** with a person-plus icon. It closes members and opens share. That is a sequential replace, not a stack: `Sheet.close('membersModal','button')`, then on rest `Sheet.open('shareModal')`.
- Footer: `.sbtn-danger-soft`
  - non-owner: **"עזיבת הרשימה"**
  - owner: **"מחיקת הרשימה"**
  - Tapping it stacks the confirm action sheet over members (§4.5).
- Confirm copy (keep it, but without emoji):
  - leave: title "לעזוב את הרשימה?", text "הרשימה תיעלם אצלך. אפשר לחזור דרך קישור השיתוף." (written the same for both genders), ok **"עזיבה"**
  - delete: title "למחוק את הרשימה?", text "הרשימה וכל הפריטים יימחקו לצמיתות{, גם אצל N המשתתפים האחרים}. אי אפשר לבטל.", ok **"מחיקה"**
- Empty state: never happens, because "me" is always listed.

### 8.7 List switcher (`listsModal`), sheet, fit

- Title **"הרשימות שלי"**.
- Rows (`.srow`, 60px, `role="button"`, `tabindex=0`):
  - start: a 22px check glyph in accent on the current list; the others reserve the space
  - title: 17px/600, with 👑 if owned
  - meta: 14px muted, "3 מתוך 12 בעגלה · 2 משתתפים" (wording aligned with the "בעגלה" product decision; "משתתף" when 1)
  - end: a chevron `‹` (RTL forward) in muted
- Interaction: on tap, the row gets the `:active` fill and the check moves to it instantly. After 140ms the sheet closes (`'button'`) and then `switchList(id)` runs. Tapping the current row only closes.
- Loading (`refreshLists` in flight): the sheet opens immediately with 2 skeleton rows and fills in. Don't make the user wait to see the sheet.
- Error: "לא הצלחנו לטעון את הרשימות" plus a **"לנסות שוב"** plain button. If cached, keep showing the last-known `myLists`.

### 8.8 Text prompt (`promptModal`), compact sheet

- Title from the caller: "קטגוריה חדשה" / "שינוי שם הקטגוריה". Callers drop emoji from okLabel ("הוספה", "שמירה").
- `input.sfield#promptInput`, `maxlength=40`, `enterkeyhint="done"`, `autocomplete="off"`, `autocapitalize="off"`. With an initial value it is pre-selected.
- A counter appears only past 30 characters: "38/40" (13px muted, inline-end).
- Footer: secondary **"ביטול"** and primary (the caller's label), side by side on mobile too, because the keyboard is up and height is scarce. Override with `.sheet-foot.inline { flex-direction: row; } .sheet-foot.inline .sbtn { flex: 1; }`. In RTL the primary (last in DOM) lands on the left.
- The primary is disabled while the input is empty or whitespace only.

### 8.9 Confirm (`confirmModal`), action sheet: see §4.6

Current callers and their new arguments:

| Caller | title | text | ok | tone |
|---|---|---|---|---|
| reset | "לאפס את הרשימה?" | "כל המוצרים יימחקו מהרשימה. אפשר לבטל מיד אחרי." | "איפוס" | danger |
| clear done | "לנקות את מה שבעגלה?" | "N מוצרים שכבר לקחת יוסרו מהרשימה." | "ניקוי" | danger |
| delete category | "למחוק את \"<שם>\"?" | "הקטגוריה וכל המוצרים שבה יימחקו. אפשר לבטל מיד אחרי." | "מחיקה" | danger |
| leave / delete list | §8.6 | | | danger |
| paste discard | §8.3 | | "לוותר" | danger |

These titles reflect the undo that SPEC §8 #4 already provides, and they keep "אי אפשר לבטל" only for list deletion, which truly can't be undone. Facet owners for those buttons can override the strings. The visual treatment stays.

### 8.10 Install (`installModal`), sheet, fit, 480px desktop

- Title **"הוספה למסך הבית"** · Sub: "פותחים כמו אפליקציה, בלי דפדפן, וזה עובד גם בלי קליטה בסופר."
- If `deferredPrompt` exists: one hero primary **"התקנה עכשיו"**, plus a muted line under it, "או: תפריט ⋮ ← הוספה למסך הבית".
- Otherwise, numbered steps by OS (keep the existing `detectDevice` branches). Each step is a row: a 28px accent circle with the white number (15px/700), then the text at 16px/1.45, with an inline glyph for the browser control drawn as an SVG (iOS share square-with-arrow, Android ⋮), not emoji. Rows are separated by 14px with no boxes inside boxes. Use one `--sheet-bg-raised` rounded group (radius 16, padding 16).
  - iOS: 1 "לוחצים על כפתור השיתוף [icon] בסרגל של Safari" · 2 "גוללים ובוחרים **הוספה למסך הבית**" · 3 "לוחצים **הוספה** בפינה"
  - Android: 1 "פותחים את התפריט [⋮]" · 2 "בוחרים **הוספה למסך הבית**" · 3 "מאשרים ב-**הוספה**"
  - Mac (Safari): 1 "בתפריט **קובץ** בוחרים **הוספה ל-Dock**" · 2 "מאשרים ב-**הוספה**"
  - Windows (Edge or Chrome): 1 "בתפריט הדפדפן בוחרים **אפליקציות ← התקנת האתר כאפליקציה**" · 2 "מאשרים ב-**התקנה**"
  - Other: "בתפריט הדפדפן בוחרים **הוספה למסך הבית** או **התקנת אפליקציה**."
- Footer: secondary **"סגירה"**. After `userChoice.outcome==='accepted'`, toast "האפליקציה נוספה למסך הבית ✓" and close the sheet.
- In standalone display mode, the sheet shows only: "האפליקציה כבר מותקנת ✓".

### 8.11 Merge (`mergeModal`), blocking large sheet

- Opens as a large sheet. Drag rubber-bands in both directions and springs back to rest with the release velocity. No ✕.
- Title **"להביא איתך את הרשימה הקודמת?"** · Sub: "הצטרפת לרשימה משותפת. סמנו אילו מוצרים מהרשימה הקודמת שלך להעביר אליה. השאר יימחקו."
- Body, two grouped sections (section headers 13px/600 muted, sticky inside the body with the header material):
  1. **"מהרשימה שלך"**: checkbox rows (`.srow`, 52px) with a 24px rounded-square check (radius 7) that is accent when on, with a white check SVG. Checked by default.
     - If an own item's normalized name (trim, collapse spaces, strip ׳"') already exists in the target, the row starts **unchecked** with a 13px muted tag **"כבר ברשימה"**.
     - A section-header action at inline-end (plain button, 15px): "בחירת הכול" / "ניקוי הבחירה".
  2. **"כבר ברשימה המשותפת"**: read-only context rows (15px, muted, no checkbox, 44px), collapsed to the first 5 with **"עוד N"**. The server merges only the joiner's own items: `server/server.js` ≈356–362 looks up every submitted `{name,cat}` in `flatItems(ownList.items)` and skips anything not found. Selecting a target item therefore never had an effect, and target items get no selection affordance. Behavior change: `mergeState.selected` holds own items only, which is what the server uses anyway.
  - The pink/blue legend is removed. The section headers replace it.
- Footer (sticky):
  - primary **"העברת N מוצרים"** (live count). At N=0 the label becomes **"המשך בלי להעביר"** and it calls `resolveMerge([])`.
  - `.sbtn-plain` **"לוותר על הרשימה הקודמת"**. It calls `resolveMerge([])` directly, with no extra confirm, because the sub already says the rest will be deleted. This stays exactly equivalent to today's discard.
- Loading: the tapped button gets `aria-busy` and the other is disabled (`Sheet.setBusy`). **This fixes the double-submit.**
- Error: the sheet stays open. An inline banner at the top of the body (`--sheet-danger-bg`, radius 12, 15px) reads "המיזוג לא הצליח. בדקו את החיבור ונסו שוב." and both buttons re-enable. Remove the current `location.reload()` on error; reload only if the server says the list is gone (403/404): toast "הרשימה כבר לא קיימת", then reload.
- Esc, back and backdrop trigger `Sheet.nudge('mergeModal')` (§5.1).

---

## 9. Functional fixes folded into this facet

| # | Bug today | Fix |
|---|---|---|
| F1 | `shareClose` (≈line 829) and the first backdrop listener (≈830) close the share modal **without `stopScan()`**, so the camera keeps running and the indicator stays on | `onClose: stopScan` on the share sheet, plus a stop on tab switch and on `visibilitychange` hidden. Delete the duplicate backdrop listeners (≈830 and ≈902) |
| F2 | `mergeApply` / `mergeDiscard` can be double-tapped during the POST, sending two `/api/merge` requests | `Sheet.setBusy` disables both buttons and blocks dismissal until the response arrives |
| F3 | Inputs inside modals are 15px, so iOS zooms the page on focus and doesn't zoom back | `.sfield` is 17px (16px is the floor) |
| F4 | `askText` focuses inside `setTimeout(…,50)`, so iOS doesn't raise the keyboard (focus outside a user gesture) | focus synchronously during `Sheet.open` (§6.2 step 6) |
| F5 | `askText` / `askConfirm` overwrite `m.onclick` and buttons each call. Fine, but a backdrop tap during the 0ms re-open race can resolve the old promise twice | one settle path via `onClose` (§6.2) |
| F6 | No Esc anywhere, no focus return, and the background stays focusable (Tab escapes the modal) | controller: Esc, `inert`, focus return |
| F7 | Android back leaves the PWA while a modal is open | history entry per sheet (§6.2) |
| F8 | The toast is z 200, below the celebrate overlay (300) and below any future sheet layer above 200, and it sits on top of the sheet's footer buttons | z scale (§2): toast 400, plus `--toast-lift` above sticky footers |
| F9 | The members row ♂/♀ glyph conveys gender by symbol only | colored initial avatar (§8.6) |

---

## 10. RTL notes

- Use logical properties everywhere: `inset-inline-*`, `margin-inline-*`, `padding-inline`, `text-align: start`. No `left`/`right` except the symmetric `inset: 0`.
- `.sheet-x` sits at inline-end, which is visually **left**. The viewer close button is also top-left.
- Desktop footer: primary at the far **left**, cancel to its right. Mobile: primary on top, full width.
- The segmented control's first tab ("הקוד שלי") is on the **right**, and the thumb starts on the right: `translateX(0)` when tab 1 is selected and `translateX(-100%)` for tab 2 under `dir=rtl`, computed from `getComputedStyle(el).direction`.
- Chevrons point **left** (`‹`) for "forward" in the list switcher.
- URLs, phone numbers and the QR link are `dir="ltr"` inside RTL text, aligned with `text-align: right`.
- Drag is vertical only, so there's no RTL mirroring for gestures. The viewer is vertical as well.

---

## 11. Acceptance checklist

1. Every one of the 11 `.modal` ids opens through `Sheet.open` and closes through every path listed in §1 with the right resolve value. `await askConfirm()` resolves `false` after a drag-dismiss.
2. On a 390×844 touch viewport: a sheet follows the finger 1:1 from the header. From the body it does so only at scrollTop 0. A downward flick of ≥500px/s dismisses from any height. A slow drag to 40% springs back with a slight overshoot.
3. Grabbing a sheet mid-open stops it where it is, with no jump.
4. Merge cannot be dismissed by drag (it rubber-bands), Esc (nudge) or backdrop (nudge). Back is caught where the browser kept the history entry (see the §6.2 limitation). Its buttons can't double-submit.
5. The camera light goes off after closing share by ✕, drag, Esc, back or backdrop, and after switching to "הקוד שלי".
6. Prompt: the iOS keyboard opens immediately, the sheet sits above it, and the page doesn't zoom.
7. Android back closes only the top sheet. Confirm over members → back → members is still open.
8. The toast "הקישור הועתק" is visible above the share sheet's footer.
9. Desktop (fine pointer, ≥640px): centered dialog, scale .96→1 over 220ms, exit 150ms, no drag, Tab stays inside, focus returns to the trigger.
10. `prefers-reduced-motion`: no slide, no scale, fades only. Drag still works.
11. Dark mode: the scrim is deeper, the sheet is a hair lighter than the page, and the QR card stays white.
12. Axe check: each sheet has `role=dialog`, `aria-modal`, `aria-labelledby`, and focus-visible rings on every control.
