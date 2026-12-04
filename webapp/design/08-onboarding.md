# 08 — Onboarding, joining, moments and system feedback

Designer 08. Facet: login and registration, existing-user entry, joining via a shared link, the merge dialog, the celebration and confetti, the all-done sheet with WhatsApp buttons, toasts with undo, and connection status (live, reconnecting, offline, expired).

Sources: `SPEC.md` §6.1, 6.6, 6.8, 6.10, §7, §8, `web/index.html` (v2), and `server/server.js` (`/api/auth`, `/api/join`, `/api/merge`, WS close codes, `undoable`, `kicked`, `list_deleted`). Skills applied: apple-design (response, springs, spatial consistency, materials, reduced motion and transparency, the eight principles), emil-design-eng (the animation decision framework, custom curves, durations under 300ms, transitions over keyframes, blur crossfade, Sonner principles), and mobile-native (16px inputs, `dvh`, safe areas, tap highlight, `touch-action`, hover gating).

> **Precedence.** If the shared foundations spec (tokens, type, sheet primitive) defines a token or primitive with the same job, use it and drop mine. Everything in §0 is what this facet assumes. Every name is namespaced (`--toast-*`, `--conn-*`, `--ob-*`, `--cel-*`) so nothing collides.

---

## Contents
0. [Assumed tokens, type and primitives](#0)
1. [Login and registration (phone-first)](#1)
2. [Existing user: merged into the same flow](#2)
3. [Joining via a shared link](#3)
4. [Merge sheet](#4)
5. [Celebration and confetti](#5)
6. [All-done sheet ("הכל בעגלה")](#6)
7. [Toasts with undo](#7)
8. [Connection status](#8)
9. [Gender, name and copy rules](#9)
10. [Functional bugs this spec fixes](#10)
11. [Needs dev or server (dependencies)](#11)
12. [Acceptance checklist](#12)

---

<a id="0"></a>
## 0. Assumed tokens, type and primitives

### 0.1 Color, with measured contrast

All ratios were computed with the WCAG 2.x formula, not estimated.

| Token | Light | Dark | Use | Contrast |
|---|---|---|---|---|
| `--brand` | `#1baf7a` | `#1baf7a` | Logo, decorative accents, confetti, avatar ring. **Never a text color or a fill behind white text.** | White on it is **2.82:1** (fails). |
| `--accent-ink` | `#0f7a55` | `#2ec98f` | Green text, links, focus rings, the live dot | `#0f7a55` on #fff is 5.34, on `#f6f7f5` 4.97. `#2ec98f` on `#1e1e1e` is 7.83. |
| `--cta-bg` | `#0f7a55` | `#2ec98f` | Primary button fill | — |
| `--cta-bg-pressed` | `#0b6446` | `#27b07d` | `:active` | — |
| `--cta-fg` | `#ffffff` | `#06281b` | Primary button label | 5.34 light, 7.44 dark |
| `--bg` | `#f6f7f5` | `#121212` | Page | — |
| `--surface` | `#ffffff` | `#1e1e1e` | Cards, sheets, inset groups | — |
| `--surface-2` | `#eef0ec` | `#2c2c2e` | Segmented track, quiet banners, read-only rows | — |
| `--ink` | `#1d1d1f` | `#f5f5f7` | Primary text | 15.66 on `--bg` |
| `--ink-2` | `#636366` | `#aeaeb2` | Secondary text | 5.99 on #fff, 5.22 on `--surface-2` (#eef0ec); 7.69 on `#1c1c1e`, 6.30 on `#2c2c2e`. (`#6e6e73` was rejected: 4.42 on `--surface-2`.) |
| `--ok-fg` | `#0b6446` | `#2ec98f` | Text on light-green tints ("recovered" pill, invite chip) | ≈6.4 on a 14% brand tint (light); 7.29 on a 14% tint over `#121212` (dark). `#0f7a55` was rejected: 4.35 on that tint. |
| `--separator` | `rgba(60,60,67,.18)` | `rgba(84,84,88,.6)` | Hairlines | — |
| `--danger` | `#d70015` | `#ff6961` | Destructive text and errors | 5.38 on #fff; 5.91 on `#1e1e1e` |
| `--warn-fg` / `--warn-bg` | `#8a5300` / `#fff4e0` | `#ffb340` / `rgba(255,179,64,.14)` | "Reconnecting" pill | 6.33 on #fff (≈5.9 on `#fff4e0`); 9.54 on `#1c1c1e` |
| `--wa-bg` / `--wa-fg` | `#075E54` / `#ffffff` | `#25D366` / `#06281b` | WhatsApp buttons | 7.67 light, 7.98 dark. (The old `#25D366` with white text was **1.98:1**.) |
| `--scrim` | `rgba(0,0,0,.32)` | `rgba(0,0,0,.55)` | Behind sheets and alerts | — |

**Decision:** `#1baf7a` stays the brand color (logo, check fills, confetti, decorative rings). Every *readable* green, meaning text, button labels, and button fills behind white text, uses `--accent-ink` / `--cta-bg`. This matters most in a supermarket, where light is poor and screens get glare.

### 0.2 Motion

```css
:root {
  --ease-out:     cubic-bezier(0.23, 1, 0.32, 1);   /* enter, press release, reveals */
  --ease-in-out:  cubic-bezier(0.77, 0, 0.175, 1);  /* on-screen moves (FLIP), thumb slide */
  --ease-drawer:  cubic-bezier(0.32, 0.72, 0, 1);   /* sheets, toasts, island: iOS-like, critically damped feel */
  --ease-pop:     cubic-bezier(0.34, 1.36, 0.64, 1);/* ONLY for celebration avatars (rare, delight) */

  --dur-press: 120ms;   /* :active feedback */
  --dur-fast:  160ms;   /* crossfades, label swaps */
  --dur-base:  240ms;   /* alerts, pills, small reveals */
  --dur-sheet: 380ms;   /* sheet / toast / island ENTER */
  --dur-exit:  220ms;   /* every EXIT is faster than its enter */
}
```

Rules: animate only `transform`, `opacity`, `clip-path` and `filter: blur(≤4px)`. Never use `transition: all`. Never use `ease-in`. Enter and exit along the same path. Every pressable element gets `:active { transform: scale(.97) }` with `var(--dur-press) var(--ease-out)`. Hover styles live only inside `@media (hover:hover) and (pointer:fine)`. The complete hover block for this facet:

```css
@media (hover: hover) and (pointer: fine) {
  .cta:hover            { background: var(--cta-bg-pressed); }
  .btn-wa:hover         { filter: brightness(.94); }
  .btn-secondary:hover  { background: color-mix(in srgb, var(--ink) 8%, var(--surface-2)); }
  .btn-text:hover       { color: var(--ink); }
  .ob-link:hover        { text-decoration: underline; text-underline-offset: 3px; }
  .seg label:hover      { background: color-mix(in srgb, var(--ink) 5%, transparent); }
  .mg-row:hover         { background: color-mix(in srgb, var(--ink) 4%, transparent); }
  .toast-act:hover      { background: rgba(255,255,255,.18); }
  .conn:hover .conn-pill{ background-color: color-mix(in srgb, var(--ink) 6%, transparent); }
  .mg-target summary:hover { text-decoration: underline; text-underline-offset: 3px; }
}
/* disabled (used by #mergeDiscard while merging, and any .btn-text/.btn-secondary) */
.btn-text:disabled, .btn-secondary:disabled { opacity: .4; pointer-events: none; }
```

Hover transitions reuse each element's existing `background-color` / `filter` transition. None animates transform.

### 0.3 Type

System stack, no web font, so the service worker cache does not change. iOS uses SF Hebrew automatically.

```css
:root { --font-ui: -apple-system, system-ui, "Segoe UI", Roboto, "Noto Sans Hebrew", Arial, sans-serif; }
body { font-family: var(--font-ui); }
```

Every `font:` shorthand in this spec ends in `var(--font-ui)`. `inherit` is **invalid** inside a shorthand, and the browser drops the whole declaration, which would bring back the ~13px UA input font and iOS focus-zoom. Buttons and inputs don't inherit fonts by default, so this matters.

| Role | Size / line-height | Weight | Tracking |
|---|---|---|---|
| Onboarding title | 30px / 36px | 700 | `-0.01em` (only ≥28px; Hebrew wants little negative tracking) |
| Sheet / alert title | 20px / 26px (alert: 17px / 22px) | 700 / 600 | 0 |
| Body | 16px / 24px | 400 | 0 |
| Field / row | 17px / 22px | 400 | 0 |
| Secondary / footnote | 13px / 18px | 400 | `0.005em` |
| Button | 17px / 22px | 600 | 0 |
| Toast | 15px / 20px | 500 | 0 |

All `input`, `select` and `textarea` elements are **≥16px**, which prevents iOS zoom on focus.

### 0.4 Global platform baseline (owned by the foundations facet, listed so it isn't missed)

- `<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover, interactive-widget=resizes-content">`
- Two `theme-color` metas, one per scheme. The JS toggle updates both. The value is the header color, not the brand green.
- `html { -webkit-tap-highlight-color: transparent; -webkit-text-size-adjust: 100%; }`
- `button, a, [role=button], .seg label { touch-action: manipulation; user-select: none; -webkit-user-select: none; }`

### 0.5 Z-index scale (this facet)

`header 10 · net-banner 20 · sheet-scrim 300 · sheet 310 · alert-scrim 400 · alert 410 · celebrate 450 · toast 500 · island 520 · confetti canvas 600`

### 0.6 Primitives this facet relies on

If the modals facet defines a shared `.sheet` / `.alert`, use it with the behaviors below. Otherwise implement these.

**Sheet (bottom).** `position:fixed; inset-inline:0; bottom:0; max-height:88dvh; border-radius:20px 20px 0 0; background:var(--surface); padding:8px 20px calc(16px + env(safe-area-inset-bottom,0px)); box-shadow:0 -8px 40px rgba(0,0,0,.12)`. Above 560px viewport width it becomes `max-width:520px; margin-inline:auto` with all four corners at 20px and `bottom:16px`. Grabber: 36×5px, `border-radius:3px`, `background:var(--separator)`, centered, margin `0 auto 12px`. Present it only on dismissible sheets.
- Enter: `transform: translateY(100%)` → `none`, `var(--dur-sheet) var(--ease-drawer)`. The scrim fades `opacity 0→1` over 300ms `ease`.
- Exit: `translateY(100%)` over `var(--dur-exit) var(--ease-drawer)`, with the scrim fading in step.
- Use CSS transitions toggled by `[data-open]`, not keyframes, so a reopen mid-close retargets from the current position.
- Drag to dismiss (dismissible sheets only): pointer capture on the grabber or header, 1:1 downward tracking, and rubber-band upward (`rubberband(overshoot, height, .55)`). On release, dismiss if `dy > 0.3·height` or `velocity > 0.11 px/ms`; otherwise snap back over 240ms `--ease-out`. Ignore extra touch points once a drag starts.
- **Non-dismissible sheets** (merge): no grabber. A scrim tap or Escape plays a "nudge" (`translateY(-6px)` and back, 2×120ms `--ease-out`). A downward drag follows with rubber-band resistance and always returns.
- Focus: on open, move focus to the sheet's title (`tabindex="-1"`), trap Tab inside, and set `inert` on `#app`. On close, return focus to the trigger.

**Alert (centered).** `width:min(320px, calc(100vw - 48px)); border-radius:20px; background:var(--surface); padding:20px 20px 12px; text-align:center`. Buttons are stacked, full width, 50px tall, with 8px gap.
- Enter: `opacity 0; transform: scale(1.04)` → `1 / none`, `var(--dur-base) var(--ease-out)`. Exit: opacity only, 160ms. The `transform-origin` stays at center, since modals are not anchored to a trigger.
- Blocking alerts (session expired, list gone) ignore scrim taps and Escape.

**Reduced motion** (both primitives): `@media (prefers-reduced-motion: reduce)` removes every translate and scale and keeps `opacity` transitions at 200ms `ease`. Drag-to-dismiss still works, because it is direct manipulation and not decorative, but the snap-back is instant.

**Reduced transparency:** any `backdrop-filter` surface becomes solid (`background: var(--surface)` or the toast's solid fallback, `backdrop-filter:none`).

---

<a id="1"></a>
## 1. Login and registration (phone-first)

### 1.1 Decision

**Phone first, then name only if needed.** Today the login screen asks for name, gender and phone. If the phone already exists, the name and gender are silently ignored (SPEC 6.1). A separate "משתמש קיים? לחץ כאן" modal asks for the phone alone. Both paths collapse into one:

1. The user enters their phone and taps **המשך**. The client sends `POST /api/auth {phone, list}` **without** a name.
2. On `200`, this is a returning user, who goes straight in. On `404 {error:'not_found'}`, this is a new user: the card reveals step 2 (name and form of address) in place, and the CTA becomes **יצירת הרשימה** (or **הצטרפות לרשימה** on an invite link). It then sends `POST /api/auth {phone, name, gender, list}`.

This needs no server change. It removes the existing-user modal and the silent override, and it means we never need `isNew`, which v2 does not return even though SPEC §4 lists it.

### 1.2 DOM

```html
<main id="loginScreen" class="ob" data-step="phone" data-invite="0" hidden>
  <div class="ob-inner">
    <header class="ob-hero">
      <img class="ob-logo" src="/logo.svg" width="72" height="72" alt="">
      <h1 class="ob-title" id="obTitle">רשימת קניות</h1>
      <p class="ob-sub" id="obSub">רשימה אחת לכל הבית, שמתעדכנת אצל כולם ברגע.</p>
    </header>

    <!-- only on /l/<id> before login -->
    <p class="ob-invite" id="obInvite" hidden>
      <svg class="ob-invite-ic" aria-hidden="true"><!-- 2-person glyph, 18px, currentColor --></svg>
      <span>הוזמנת לרשימה משותפת</span>
    </p>

    <form class="ob-form" id="obForm" novalidate>
      <!-- STEP 1 -->
      <div class="ob-group" id="obPhoneGroup">
        <label class="ob-row" for="loginPhone">
          <span class="ob-row-label">טלפון</span>
          <input id="loginPhone" name="phone" type="tel" inputmode="tel" autocomplete="tel-national"
                 dir="ltr" placeholder="05X-XXXXXXX" enterkeyhint="next" required
                 aria-describedby="phoneMsg">
        </label>
      </div>
      <p class="ob-msg" id="phoneMsg" aria-live="polite"></p>

      <!-- STEP 2 (revealed on 404 not_found) -->
      <div class="ob-step2" id="obStep2" hidden>
        <p class="ob-phone-summary"><span dir="ltr" id="obPhoneEcho"></span> · <button type="button" class="ob-link" id="obChangePhone">שינוי</button></p>
        <div class="ob-group">
          <label class="ob-row" for="loginName">
            <span class="ob-row-label">שם</span>
            <input id="loginName" name="name" type="text" autocomplete="name" maxlength="40"
                   placeholder="השם שיופיע לשותפים" enterkeyhint="done" aria-describedby="nameMsg">
          </label>
        </div>
        <p class="ob-msg" id="nameMsg" aria-live="polite"></p>

        <div class="ob-field-label" id="genderLbl">איך לפנות אליך?</div>
        <div class="seg" role="radiogroup" aria-labelledby="genderLbl" data-value="">
          <input type="radio" name="gender" id="gM" value="m" class="vh"><label for="gM">אתה</label>
          <input type="radio" name="gender" id="gF" value="f" class="vh"><label for="gF">את</label>
          <span class="seg-thumb" aria-hidden="true"></span>
        </div>
        <p class="ob-msg" id="genderMsg" aria-live="polite"></p>
      </div>

      <button class="cta" id="loginBtn" type="submit">
        <span class="cta-label" id="loginBtnLabel">המשך</span>
        <span class="cta-spin" aria-hidden="true"></span>
      </button>
    </form>

    <p class="ob-foot">בלי סיסמה. מספר הטלפון מזהה אותך ברשימה ומאפשר לשותפים לשלוח לך וואטסאפ.</p>
  </div>
</main>
```

The `.vh` class is the standard visually-hidden pattern. Remove `#existingModal`, `#existingBtn`, `#genderM` and `#genderF` entirely.

### 1.3 CSS

```css
.ob { min-height: 100dvh; display: flex; justify-content: center; background: var(--bg);
      padding: calc(env(safe-area-inset-top,0px) + 9dvh) 16px calc(env(safe-area-inset-bottom,0px) + 24px); }
.ob[hidden] { display: none; }
.ob-inner { width: 100%; max-width: 400px; display: flex; flex-direction: column; }
.ob-hero { text-align: center; margin-bottom: 28px; }
.ob-logo { display: block; margin: 0 auto 16px; border-radius: 18px;
           box-shadow: 0 8px 24px rgba(27,175,122,.28); }            /* brand glow, decorative */
.ob-title { font-size: 30px; line-height: 36px; font-weight: 700; letter-spacing: -0.01em; margin: 0; color: var(--ink); }
.ob-sub { font-size: 16px; line-height: 24px; color: var(--ink-2); margin: 8px auto 0; max-width: 30ch; }

.ob-invite { display: flex; align-items: center; justify-content: center; gap: 8px; margin: -12px auto 20px;
             padding: 8px 14px; border-radius: 999px; background: color-mix(in srgb, var(--brand) 12%, var(--surface));
             color: var(--ok-fg); font-size: 15px; font-weight: 600; }          /* 4.73+ light, 6.61 dark (measured) */
.ob-invite[hidden] { display: none; }

/* iOS inset-grouped fields */
.ob-group { background: var(--surface); border-radius: 14px; overflow: hidden;
            box-shadow: 0 0 0 .5px var(--separator); }
.ob-row { display: flex; align-items: center; min-height: 52px; padding-inline: 16px; gap: 12px; cursor: text; }
.ob-row + .ob-row { border-top: .5px solid var(--separator); margin-inline-start: 16px; padding-inline-start: 0; }
.ob-row-label { flex: 0 0 auto; min-width: 48px; font-size: 17px; color: var(--ink); }
.ob-row input { flex: 1; min-width: 0; border: 0; background: transparent; color: var(--ink);
                font: 400 17px/22px var(--font-ui); padding: 15px 0; outline: none; }
.ob-row input[dir="ltr"] { text-align: right; }          /* digits sit next to the Hebrew label */
.ob-row input::placeholder { color: var(--ink-2); opacity: .7; }
.ob-group:focus-within { box-shadow: 0 0 0 2px var(--accent-ink); }
.ob-group[data-invalid] { box-shadow: 0 0 0 2px var(--danger); }

.ob-msg { min-height: 18px; margin: 6px 4px 14px; font-size: 13px; line-height: 18px; color: var(--danger); }
.ob-msg:empty { visibility: hidden; }

.ob-field-label { font-size: 13px; color: var(--ink-2); margin: 4px 4px 8px; }
.ob-phone-summary { margin: 0 4px 10px; font-size: 15px; color: var(--ink-2); }
.ob-link { border: 0; background: none; padding: 6px 2px; color: var(--accent-ink); font: inherit; font-weight: 600; cursor: pointer; }

/* segmented control: אתה | את */
.seg { position: relative; display: grid; grid-template-columns: 1fr 1fr; height: 44px; padding: 3px;
       border-radius: 12px; background: var(--surface-2); }
.seg label { position: relative; z-index: 1; display: grid; place-items: center; border-radius: 9px;
             font-size: 16px; font-weight: 500; color: var(--ink); cursor: pointer;
             transition: transform var(--dur-press) var(--ease-out); }
.seg label:active { transform: scale(.97); }
.seg input:checked + label { font-weight: 600; }
.seg input:focus-visible + label { outline: 2px solid var(--accent-ink); outline-offset: -2px; }
.seg-thumb { position: absolute; inset-block: 3px; inset-inline-start: 3px; width: calc(50% - 3px);
             border-radius: 9px; background: var(--surface);
             box-shadow: 0 1px 3px rgba(0,0,0,.12), 0 0 0 .5px rgba(0,0,0,.04);
             opacity: 0; transform: translateX(0);
             transition: transform 260ms var(--ease-drawer), opacity var(--dur-fast) ease; }
.seg[data-value="m"] .seg-thumb { opacity: 1; transform: translateX(0); }          /* RTL: first option is on the right = inline-start */
.seg[data-value="f"] .seg-thumb { opacity: 1; transform: translateX(-100%); }      /* moves left in RTL */
html[data-theme="dark"] .seg-thumb { background: #636366; box-shadow: none; }
.seg[data-invalid] { box-shadow: 0 0 0 2px var(--danger); }

/* primary CTA */
.cta { position: relative; width: 100%; height: 54px; margin-top: 8px; border: 0; border-radius: 14px;
       background: var(--cta-bg); color: var(--cta-fg); font: 600 17px/22px var(--font-ui); cursor: pointer;
       transition: transform var(--dur-press) var(--ease-out), background-color var(--dur-press) ease; }
.cta:active { transform: scale(.97); background: var(--cta-bg-pressed); }
.cta:focus-visible { outline: 2px solid var(--accent-ink); outline-offset: 3px; }
.cta-label { transition: opacity var(--dur-fast) ease, filter var(--dur-fast) ease; }
.cta-spin { position: absolute; inset: 0; margin: auto; width: 20px; height: 20px; border-radius: 50%;
            border: 2.5px solid currentColor; border-inline-end-color: transparent; opacity: 0;
            animation: spin 700ms linear infinite; animation-play-state: paused; }
.cta[aria-busy="true"] { pointer-events: none; }
.cta[aria-busy="true"] .cta-label { opacity: 0; filter: blur(2px); }
.cta[aria-busy="true"] .cta-spin { opacity: 1; animation-play-state: running; }
.cta:disabled { background: var(--surface-2); color: var(--ink-2); }   /* not used in this flow; kept for completeness */
@keyframes spin { to { transform: rotate(360deg); } }

.ob-foot { margin: 20px 8px 0; font-size: 13px; line-height: 18px; color: var(--ink-2); text-align: center; }

/* step reveal */
.ob-step2 { animation: none; }   /* JS toggles the [hidden] attribute AND .ob[data-step] together */
.ob[data-step="register"] .ob-step2 { display: block; animation: ob-rise 280ms var(--ease-out) both; }
@keyframes ob-rise { from { opacity: 0; transform: translateY(8px); } }   /* one-shot reveal, never interrupted → keyframe OK */

/* error shake (field group only) */
@keyframes ob-shake { 20%{transform:translateX(6px)} 40%{transform:translateX(-5px)} 60%{transform:translateX(3px)} 80%{transform:translateX(-2px)} }
.ob-group.shake, .seg.shake { animation: ob-shake 280ms var(--ease-out); }

/* first paint (rare → allowed): hero then form, 40ms stagger */
.ob-hero, .ob-invite, .ob-form, .ob-foot { animation: ob-rise 320ms var(--ease-out) both; }
.ob-invite { animation-delay: 40ms; } .ob-form { animation-delay: 80ms; } .ob-foot { animation-delay: 120ms; }

@media (prefers-reduced-motion: reduce) {
  .ob-hero, .ob-invite, .ob-form, .ob-foot, .ob[data-step="register"] .ob-step2 { animation: ob-fade 200ms ease both; }
  .ob-group.shake, .seg.shake { animation: none; }
  .seg-thumb { transition: opacity 150ms ease; }
}
@keyframes ob-fade { from { opacity: 0; } }
```

### 1.4 Behavior and states

**Phone normalization (client, before sending).**
1. Strip everything except digits and a leading `+`.
2. `+972…`, `00972…` and `972…` (12 digits) become `0` + the rest. For example, `+972 50-123-4567` becomes `0501234567`.
3. On blur, display as `050-1234567`. Do not format while typing, so the caret never jumps.

**Validation** runs on submit, and on blur only after a first failed submit. It never fires while the user is typing.
- Empty: `הזינו מספר טלפון`
- Fewer than 9 digits: `המספר קצר מדי. בדקו שהוא מלא`
- 9 or more digits that don't match `05\d{8}` are **allowed**, because an existing account may use another format. Show no error.
- An error sets `data-invalid` on the group, plays one shake, writes the message into `#phoneMsg`, and moves focus back to the input. It does not vibrate.

**Backward-compatible lookup.** Existing users may have registered as `972…`, and the server key is digits only. In step 1, send the canonical `0…` form. If the reply is `404` and the canonical form starts with `0`, **always** retry once with the `972…` form (`'972' + digits.slice(1)`), whatever the user typed. Do the same in reverse: if the canonical form could not be made to start with `0`, retry with the raw digits as typed. Only after both lookups return 404 is the user treated as new and step 2 shown. This covers an account stored as `972501234567` whose owner now types `0501234567` (the common case), and the reverse. It prevents duplicate accounts without any server change. In step 2 the account is created with the canonical `0…` form.

| State | What the user sees |
|---|---|
| Default (step 1) | Hero, phone group, **המשך**. No autofocus on first paint, so the keyboard doesn't hide the intro. The exception is arriving from "session expired" (§8.6): the phone is prefilled and focus goes to the CTA. |
| Focus | 2px `--accent-ink` ring on the group. |
| Loading | `aria-busy="true"` on the CTA. The label blurs and fades out and the spinner fades in. The form inputs stay visible but are `readonly`. A minimum 300ms busy time avoids a flicker. |
| Returning user (200) | See §1.5. |
| New user (404) | `data-step="register"` and `#obStep2.hidden = false`, set in the same frame. Going back means `hidden = true` and `data-step="phone"`. Title and sub crossfade (see the table). Step 2 rises in. The phone row hides and is echoed as `050-1234567 · שינוי`. Focus moves to `#loginName`. The CTA label crossfades to **יצירת הרשימה**, or **הצטרפות לרשימה** in invite mode. The CTA's own vertical move is FLIP-animated (`transform`, 280ms `--ease-in-out`). |
| Register validation | Empty name: `איך קוראים לך?` under the name group. No gender selected: `בחרו איך לפנות אליכם` under the segment. **There is no default gender.** A wrong default produced wrong copy forever, so one tap is worth it. |
| "שינוי" | Back to step 1. Phone row shown and focused, step 2 hidden (opacity fade, 160ms). Typed name and gender are kept. |
| Network error | `#phoneMsg` (or `#nameMsg`) reads `אין חיבור לאינטרנט. נסו שוב כשתהיה קליטה`. CTA returns to idle. |
| 400 or other errors | `משהו השתבש. נסו שוב` |

**Microcopy, login screen.** This is all neutral: plural imperative and impersonal forms, because gender is unknown before auth.

| Key | Step 1 | Step 2 (new) | Invite mode |
|---|---|---|---|
| Title | רשימת קניות | נעים להכיר | step 1: רשימת קניות · step 2: נעים להכיר |
| Sub | רשימה אחת לכל הבית, שמתעדכנת אצל כולם ברגע. | עוד שני פרטים והרשימה מוכנה. | step 1: אחרי הכניסה הרשימה תופיע אצלך ותתעדכן אצל כולם. · step 2: עוד שני פרטים ונכנסים לרשימה. |
| CTA | המשך | יצירת הרשימה | step 2: הצטרפות לרשימה |
| Chip | — | — | הוזמנת לרשימה משותפת *(same spelling for m and f)* |
| Footer | בלי סיסמה. מספר הטלפון מזהה אותך ברשימה ומאפשר לשותפים לשלוח לך וואטסאפ. | same | same |

### 1.5 Success: login screen to app

1. Save `shop_token`, and save `shop_last_phone` (used only to prefill after an expired session, cleared on explicit logout).
2. If the path is `/l/<id>`, run the join flow (§3) **before** revealing the app. The app reveal and the join run in parallel, with no extra wait.
3. Transition: `#loginScreen` goes to `opacity 0; transform: scale(.98)` over 220ms `--ease-out`. `#app` goes from `opacity 0` to 1 over 240ms with a 60ms delay. Under reduced motion it is opacity only.
4. Welcome toast (`kind: 'success'`, 2400ms), shown 300ms after the reveal. Skip it if a join celebration is about to play, because the celebration *is* the welcome.

| Case | m | f |
|---|---|---|
| Returning (200 in step 1) | ברוך שובך, {first} | ברוכה השבה, {first} |
| New (registered in step 2) | נעים להכיר, {first}! הרשימה שלך מוכנה | same text (שלך / להכיר are gender-neutral in writing) |

---

<a id="2"></a>
## 2. Existing user: merged into the same flow

There is no separate entry, because §1's step 1 *is* the existing-user path. What used to be a confusing branch, "phone not found", is now simply the moment the app asks for a name. Remove the old error `לא מצאנו משתמש עם המספר הזה — הירשמו עם שם` too, since the flow now handles that case itself.

Edge cases:
- **Someone mistyped their phone** and lands on "נעים להכיר" by mistake. The echoed phone `050-1234567 · שינוי` sits right above the name field, so the wrong number is visible before they create anything.
- **Old bookmarks or clients** posting `{phone, name, gender}` still work, because the server is unchanged.

---

<a id="3"></a>
## 3. Joining via a shared link (`/l/<id>`)

### 3.1 Not logged in

The login screen gets `data-invite="1"` and shows the `#obInvite` chip plus the invite copy (§1.4). The inviter's name **cannot** appear before auth (`/api/members` needs a token), so the copy stays generic. See §11 for an optional preview endpoint. After auth, continue at §3.2.

### 3.2 Logged in (or right after auth): the join sequence

```
POST /api/join {listId}
 ├─ network error  → toast(error) "לא הצלחנו להצטרף. בדקו את הקליטה" + action "לנסות שוב" (retries) ; stay on own list
 ├─ 404            → Alert "הקישור לא פעיל" (§3.4) ; history.replaceState('/')
 ├─ ok, isNewJoin=false → switch to list ; toast(info) "הרשימה הזו כבר אצלך" ; NO celebration
 └─ ok, isNewJoin=true
      ├─ needsMerge → open Merge sheet (§4) ─ resolve ─┐
      └─ else ───────────────────────────────────────┴→ (300ms after any sheet has fully closed) Join celebration (§5.2)
```

- **Sequencing fix:** today the celebration fires 600ms after `maybeShowMerge`, at z-index 300, *on top of* the blocking merge modal. The celebration must now wait for the merge to resolve.
- **Celebrate only on a real first join.** The joiner celebrates when `isNewJoin === true`. Other members celebrate when `member_joined.wasNew === true && joiner !== me`. Today both fire whenever an existing member reopens the link.
- **Slow join:** if `/api/join` takes over 400ms, show a loading toast `מצטרפים לרשימה…` (`kind:'loading'`, spinner, no timeout), replaced by the result.
- After any join outcome, `history.replaceState(null,'','/')`, so a refresh doesn't re-join.

### 3.3 Microcopy

| Moment | m | f |
|---|---|---|
| Joining (loading toast) | מצטרפים לרשימה… | same |
| Already a member | הרשימה הזו כבר אצלך | same |
| Network error toast | לא הצלחנו להצטרף. בדוק את הקליטה | לא הצלחנו להצטרף. בדקי את הקליטה |
| Error action | לנסות שוב | same |

### 3.4 Alert: link not active (404)

| Part | Text |
|---|---|
| Title | הקישור לא פעיל |
| Body | ייתכן שהרשימה נמחקה. אפשר לבקש קישור חדש ממי ששלח אותו. |
| Button (primary, `--cta-bg`) | לרשימה שלי |

---

<a id="4"></a>
## 4. Merge sheet (the joiner had their own list with items)

### 4.1 What changes and why

| Before | After | Why |
|---|---|---|
| Own items (pink) and target items (blue) mixed in one checkable list | Only **own** items are checkable. Target items sit read-only behind a disclosure. | The server only merges items that exist in the own list (`/api/merge`), so checking a target item did nothing. |
| Pink and blue legend | Removed. Sections with headings do the work. | Color-only meaning, and the same pink and blue also meant gender on the login screen. |
| All own items pre-checked | All pre-checked **except** ones whose normalized name already exists in the target, which are unchecked and labeled `כבר ברשימה` | Avoids duplicate "חלב" rows after merging |
| `🗑️ למחוק בלי מיזוג` as an equal red button | A quiet text button `לא להעביר כלום` that opens a confirm alert | It irreversibly deletes the solo list, and the safe path should be the obvious one |
| On error, `location.reload()` | Inline error in the sheet, with a retry | Never lose context silently |
| Centered modal over the whole screen | Bottom sheet, non-dismissible | Thumb reach, and it's a decision, so it shouldn't disappear on a stray tap |

Normalization for duplicate detection: `trim`, collapse whitespace, strip `"'׳״`, lowercase.

### 4.2 DOM

```html
<div class="sheet-scrim" data-for="mergeSheet"></div>
<section class="sheet sheet--blocking" id="mergeSheet" role="dialog" aria-modal="true" aria-labelledby="mergeTitle" hidden>
  <h2 class="sheet-title" id="mergeTitle" tabindex="-1">מה לעשות עם הרשימה הקודמת?</h2>
  <p class="sheet-sub" id="mergeSub"><!-- gendered, see 4.4 --></p>

  <div class="mg-bar">
    <span class="mg-count" id="mergeCount" aria-live="polite">5 מתוך 7 נבחרו</span>
    <button type="button" class="ob-link" id="mergeAll">בחירת הכל</button>
  </div>

  <div class="mg-scroll">
    <!-- grouped by taxonomy order; one group per category present in ownItems -->
    <div class="mg-group" role="group" aria-labelledby="mg-h-dairy_eggs">
      <h3 class="mg-h" id="mg-h-dairy_eggs"><span aria-hidden="true">🥛</span> מוצרי חלב וביצים</h3>
      <label class="mg-row">
        <input type="checkbox" class="mg-cb" checked data-name="חלב" data-cat="מוצרי חלב">
        <span class="mg-box" aria-hidden="true"><svg viewBox="0 0 16 16"><path d="M3.5 8.5l3 3 6-7"/></svg></span>
        <span class="mg-name">חלב</span>
        <span class="mg-qty">×2</span>
      </label>
      <label class="mg-row is-dup">
        <input type="checkbox" class="mg-cb" data-name="קוטג'" data-cat="מוצרי חלב">
        <span class="mg-box" aria-hidden="true"><svg viewBox="0 0 16 16"><path d="M3.5 8.5l3 3 6-7"/></svg></span>
        <span class="mg-name">קוטג'</span>
        <span class="mg-tag">כבר ברשימה</span>
      </label>
    </div>

    <details class="mg-target">
      <summary>מה כבר יש ברשימה המשותפת <span class="mg-tcount">(12)</span></summary>
      <ul class="mg-tlist"><li>עגבניות <span class="mg-qty">×6</span></li> …</ul>
    </details>
  </div>

  <p class="sheet-error" id="mergeErr" role="alert" hidden></p>

  <footer class="sheet-foot">
    <button class="cta" id="mergeApply" type="button"><span class="cta-label">להעביר 5 מוצרים</span><span class="cta-spin" aria-hidden="true"></span></button>
    <p class="mg-note">הרשימה הקודמת תימחק אחרי ההעברה.</p>
    <button class="btn-text" id="mergeDiscard" type="button">לא להעביר כלום</button>
  </footer>
</section>
```

Grouping: map each own item's `cat` (a legacy or custom name string) to the taxonomy id using the fixed legacy map. Unknown custom names form their own group after the taxonomy groups and before `other`. **The payload stays exactly `{name, cat}` as received in `ownItems`.** Never send the mapped id, or the server match (`a.name===it.name && a.cat===it.cat`) fails.

### 4.3 CSS

```css
.sheet-title { font-size: 20px; line-height: 26px; font-weight: 700; margin: 4px 0 6px; color: var(--ink); outline: none; }
.sheet-sub { font-size: 15px; line-height: 21px; color: var(--ink-2); margin: 0 0 12px; }
.mg-bar { display: flex; align-items: center; justify-content: space-between; margin: 0 0 4px; }
.mg-count { font-size: 13px; color: var(--ink-2); font-variant-numeric: tabular-nums; }
.mg-scroll { overflow-y: auto; overscroll-behavior: contain; max-height: calc(88dvh - 260px); margin-inline: -20px; padding-inline: 20px; }
.mg-h { position: sticky; top: 0; z-index: 1; background: var(--surface); margin: 0; padding: 12px 0 6px;
        font-size: 13px; font-weight: 600; color: var(--ink-2); }
.mg-row { display: flex; align-items: center; gap: 12px; min-height: 48px; padding: 4px 0;
          border-bottom: .5px solid var(--separator); cursor: pointer; }
.mg-row:active .mg-box { transform: scale(.9); }
.mg-cb { position: absolute; opacity: 0; pointer-events: none; }
.mg-box { flex: 0 0 24px; height: 24px; border-radius: 7px; border: 2px solid var(--separator);
          display: grid; place-items: center; transition: transform var(--dur-press) var(--ease-out),
          background-color var(--dur-fast) ease, border-color var(--dur-fast) ease; }
.mg-box svg { width: 14px; height: 14px; fill: none; stroke: #fff; stroke-width: 2.4; stroke-linecap: round; stroke-linejoin: round;
              stroke-dasharray: 16; stroke-dashoffset: 16; transition: stroke-dashoffset 200ms var(--ease-out); }
.mg-cb:checked + .mg-box { background: var(--brand); border-color: var(--brand); }
.mg-cb:checked + .mg-box svg { stroke-dashoffset: 0; }
.mg-cb:focus-visible + .mg-box { outline: 2px solid var(--accent-ink); outline-offset: 2px; }
.mg-name { flex: 1; font-size: 17px; color: var(--ink); }
.mg-qty { font-size: 15px; color: var(--ink-2); font-variant-numeric: tabular-nums; }
.mg-tag { font-size: 12px; font-weight: 600; padding: 2px 8px; border-radius: 999px; background: var(--surface-2); color: var(--ink-2); }
.mg-target { margin: 12px 0 4px; }
.mg-target summary { list-style: none; cursor: pointer; min-height: 44px; display: flex; align-items: center; gap: 6px;
                     font-size: 15px; color: var(--accent-ink); font-weight: 600; }
.mg-target summary::-webkit-details-marker { display: none; }
.mg-target summary::before { content: "‹"; display: inline-block; transition: transform var(--dur-base) var(--ease-out); } /* RTL chevron */
.mg-target[open] summary::before { transform: rotate(-90deg); }
.mg-tlist { list-style: none; margin: 0; padding: 0 0 8px; }
.mg-tlist li { min-height: 40px; display: flex; align-items: center; gap: 8px; font-size: 15px; color: var(--ink-2);
               border-bottom: .5px solid var(--separator); }
.sheet-error { margin: 10px 0 0; padding: 10px 12px; border-radius: 12px; font-size: 14px; line-height: 20px;
               background: color-mix(in srgb, var(--danger) 10%, var(--surface)); color: var(--danger); }
.sheet-foot { padding-top: 12px; background: var(--surface); }
.mg-note { margin: 8px 0 0; font-size: 13px; color: var(--ink-2); text-align: center; }
.btn-text { display: block; margin: 4px auto 0; min-height: 44px; padding: 0 12px; border: 0; background: none;
            color: var(--ink-2); font: 500 15px/20px var(--font-ui); cursor: pointer; transition: transform var(--dur-press) var(--ease-out); }
.btn-text:active { transform: scale(.97); }
@media (prefers-reduced-motion: reduce) { .mg-box svg { transition: none; } }
```

### 4.4 States and microcopy

| State | Behavior |
|---|---|
| Open | The sheet enters (§0.6). Focus goes to the title. `#app` is inert. A scrim tap or Escape plays the nudge. |
| Selection changes | `#mergeCount` and the CTA label update live. When everything is selected, `#mergeAll` reads `ניקוי הבחירה`. |
| 0 selected | The CTA label becomes `להמשיך בלי להעביר`. Tapping it opens the discard confirm, because it deletes N items. `#mergeDiscard` hides, since it would be a duplicate. |
| Loading | CTA `aria-busy`, rows `pointer-events:none`, `#mergeDiscard` disabled. |
| Success | The sheet exits. Toast (success) per the table below. Then, 300ms after the sheet's `transitionend`, the join celebration (§5.2). |
| Error (network or 5xx) | `#mergeErr` shown. CTA label becomes `לנסות שוב`. The sheet stays open. |
| 403 `not your solo list` | Someone joined the old list meanwhile, so it is no longer solo. `#mergeErr` shows the 403 text. CTA becomes `הבנתי` and closes the sheet with no server call, then the celebration plays. |
| 404 `own list not found` | Already gone, for example resolved on another device. Close silently, then celebrate. |

Microcopy (`n` = selected count, `N` = own item count, `first` = the user's own first name):

| Key | m | f |
|---|---|---|
| Title | מה לעשות עם הרשימה הקודמת? | same |
| Sub | הצטרפת לרשימה משותפת. ברשימה שלך היו {N} מוצרים. סמן מה להעביר אליה. | הצטרפת לרשימה משותפת. ברשימה שלך היו {N} מוצרים. סמני מה להעביר אליה. |
| Count | {n} מתוך {N} נבחרו | same |
| Select all / none | בחירת הכל / ניקוי הבחירה | same |
| Duplicate tag | כבר ברשימה | same |
| Disclosure | מה כבר יש ברשימה המשותפת ({count}) | same |
| CTA | n=1: `להעביר מוצר אחד` · n>1: `להעביר {n} מוצרים` · n=0: `להמשיך בלי להעביר` | same |
| Note | הרשימה הקודמת תימחק אחרי ההעברה. | same |
| Discard | לא להעביר כלום | same |
| Confirm alert title | למחוק את {N} המוצרים? | same |
| Confirm alert body | הרשימה הקודמת תימחק, ואי אפשר יהיה לשחזר אותה. | same |
| Confirm buttons | `למחוק` (`--danger` text on `--surface-2`, 50px) · `ביטול` (bold, default focus) | same |
| Success toast | n>0: `{n} מוצרים עברו לרשימה המשותפת` (n=1: `מוצר אחד עבר לרשימה המשותפת`) · n=0: `הרשימה הקודמת נמחקה` | same |
| Error | לא הצלחנו להעביר את המוצרים. הרשימה הקודמת לא נמחקה. | same |
| 403 | מישהו הצטרף בינתיים לרשימה הקודמת שלך, אז היא נשארת כמו שהיא. | same |
| Empty own list (defensive) | Don't open the sheet. | — |

---

<a id="5"></a>
## 5. Celebration and confetti

### 5.1 When it plays (the frequency check)

| Moment | Who | Visual | Confetti | Haptic (Android, `navigator.vibrate?.()`) |
|---|---|---|---|---|
| I joined a list (`isNewJoin`) | Joiner | Center card (§5.2) | 80 pieces, cannon from the card | `12` |
| Someone else joined (`member_joined.wasNew`, `joiner !== me.phone`) | Everyone else who is online | Top island (§5.3) | 24 pieces from the island | none |
| Everything is in the cart, from a live toggle | Finisher | All-done sheet (§6) | 100 pieces from the check badge | `[10, 40, 14]` |
| Everything is in the cart | Other members | All-done sheet, "last call" variant | **None.** It's a nudge, not their win. | none |
| A rejoin, a page load, or a list already fully done on load | — | Nothing | — | — |

These moments are rare, so delight is allowed (emil, frequency table). Someone checking items in the aisle does **not** get a full-screen overlay when someone else joins. They get the island, which leaves the list visible and doesn't block it.

### 5.2 Join card (joiner)

```html
<div class="cel" id="celebrate" role="status" aria-live="polite" hidden>
  <div class="cel-card" id="celCard">
    <div class="cel-avatars" aria-hidden="true">
      <!-- others first (max 3), then "+N", then me (brand ring) -->
      <span class="av" style="--av-bg:#e3f1ff;--av-fg:#0b4f8a">ד</span>
      <span class="av av--me" style="--av-bg:#e7f7ef;--av-fg:#0b6446">י</span>
    </div>
    <p class="cel-title">מזל טוב!</p>
    <p class="cel-msg" id="celMsg">אתה עכשיו מסונכרן עם דנה</p>
    <p class="cel-sub">כל שינוי ברשימה יופיע אצל כולם מיד.</p>
  </div>
</div>
```

```css
.cel { position: fixed; inset: 0; z-index: 450; display: grid; place-items: start center;
       padding-top: calc(env(safe-area-inset-top,0px) + 24dvh); pointer-events: none; }
.cel[hidden] { display: none; }
.cel-card { pointer-events: auto; width: min(340px, calc(100vw - 48px)); padding: 24px 20px 20px; text-align: center;
            border-radius: 24px; background: var(--surface); box-shadow: 0 24px 64px rgba(0,0,0,.18), 0 0 0 .5px var(--separator);
            opacity: 0; transform: translateY(12px) scale(.96);
            transition: opacity 320ms var(--ease-out), transform 320ms var(--ease-out); }
.cel[data-open] .cel-card { opacity: 1; transform: none; }
.cel[data-closing] .cel-card { opacity: 0; transform: translateY(-6px); transition-duration: var(--dur-exit); }
.cel-avatars { display: flex; justify-content: center; margin-bottom: 14px; }
.av { width: 44px; height: 44px; border-radius: 50%; display: grid; place-items: center; font: 700 18px/1 var(--font-ui);
      background: var(--av-bg); color: var(--av-fg); box-shadow: 0 0 0 3px var(--surface);
      opacity: 0; transform: scale(.85); transition: opacity 240ms ease, transform 360ms var(--ease-pop); }
.av + .av { margin-inline-start: -10px; }
.av--me { box-shadow: 0 0 0 3px var(--surface), 0 0 0 5px var(--brand); }
.cel[data-open] .av { opacity: 1; transform: none; }
.cel[data-open] .av:nth-child(2) { transition-delay: 50ms; } .cel[data-open] .av:nth-child(3) { transition-delay: 100ms; }
.cel[data-open] .av:nth-child(4) { transition-delay: 150ms; } .cel[data-open] .av:nth-child(5) { transition-delay: 200ms; }
.cel-title { margin: 0; font-size: 15px; font-weight: 600; color: var(--accent-ink); }
.cel-msg { margin: 4px 0 0; font-size: 20px; line-height: 26px; font-weight: 700; color: var(--ink); }
.cel-sub { margin: 6px 0 0; font-size: 15px; line-height: 21px; color: var(--ink-2); }
@media (prefers-reduced-motion: reduce) {
  .cel-card, .av { transform: none !important; transition: opacity 200ms ease !important; transition-delay: 0s !important; }
}
```

Avatar colors are a deterministic hash of the phone across six soft tints. Light mode (bg / fg): `#e3f1ff/#0b4f8a`, `#e7f7ef/#0b6446`, `#fff1d6/#7a4a00`, `#fde7ef/#8a1f4a`, `#efe9ff/#4b2a9a`, `#e6f6f8/#0b5d68`. Dark mode: the same hues at `bg = fg-color @ 28% on #2c2c2e`, with fg `#f5f5f7`. The initial is the first letter of the first name. These are not gendered colors.

Timing: `data-open` is set on the next frame after unhiding. Confetti fires at +80ms from the card's center-bottom. Auto-dismiss at 3200ms, or on tap of the card. The close (`data-closing`) lasts 220ms, then the card is hidden. While the card is open, the list underneath stays fully interactive.

Copy (viewer = me, others = members without me, joined via the §9 `joinNames` helper):

| Key | m | f |
|---|---|---|
| Title | מזל טוב! | same |
| Msg | אתה עכשיו מסונכרן עם {names} | את עכשיו מסונכרנת עם {names} |
| Msg, no other names known | אתה עכשיו ברשימה המשותפת | את עכשיו ברשימה המשותפת |
| Sub | כל שינוי ברשימה יופיע אצל כולם מיד. | same |
| `aria-live` announcement | the Msg sentence | same |

### 5.3 Join island (others)

```html
<div class="island" id="island" role="status" aria-live="polite" hidden>
  <span class="av av--sm" style="--av-bg:…;--av-fg:…">ד</span>
  <span class="island-txt">דנה הצטרפה לרשימה</span>
</div>
```

```css
.island { position: fixed; z-index: 520; top: calc(env(safe-area-inset-top,0px) + 8px); inset-inline: 0; margin-inline: auto;
          width: max-content; max-width: calc(100vw - 32px); min-height: 44px; padding: 6px 16px 6px 8px; padding-inline: 8px 16px;
          display: flex; align-items: center; gap: 10px; border-radius: 999px;
          background: rgba(29,29,31,.9); color: #fff; -webkit-backdrop-filter: blur(20px) saturate(180%); backdrop-filter: blur(20px) saturate(180%);
          box-shadow: 0 8px 30px rgba(0,0,0,.2);
          transform: translateY(calc(-100% - 16px - env(safe-area-inset-top,0px))); opacity: 0;
          transition: transform var(--dur-sheet) var(--ease-drawer), opacity 200ms ease; touch-action: none; }
.island[data-open] { transform: none; opacity: 1; }
.island[data-closing] { transition-duration: var(--dur-exit), var(--dur-exit); }
.av--sm { width: 30px; height: 30px; font-size: 14px; box-shadow: none; opacity: 1; transform: none; }
.island-txt { font: 600 15px/20px var(--font-ui); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
html[data-theme="dark"] .island { background: rgba(58,58,60,.9); box-shadow: 0 8px 30px rgba(0,0,0,.5), 0 0 0 .5px rgba(255,255,255,.12); }
@media (prefers-reduced-transparency: reduce) { .island { background: #1d1d1f; backdrop-filter: none; -webkit-backdrop-filter: none; }
  html[data-theme="dark"] .island { background: #3a3a3c; } }
@media (prefers-reduced-motion: reduce) { .island { transform: none; transition: opacity 200ms ease; } }
```

**Open and close (same for `.cel`, `.island`, `.toast`):** to open, remove `hidden`, then set `data-open` on the next frame (`requestAnimationFrame` twice, or after a forced reflow). To close, **remove `data-open` and set `data-closing` together**, wait for `transitionend` on `transform` (or a 300ms fallback timer), then set `hidden` and remove `data-closing`. `data-closing` only shortens the duration; the element leaves because `data-open` is gone. Reopening during a close removes `data-closing` and sets `data-open`, and the transition retargets from the current position.

It enters from the top and leaves to the top (spatial consistency). It stays 3000ms, and the timer pauses while touched. A swipe up dismisses it (any upward `dy > 12px` or velocity `> 0.11`). Downward drag is rubber-banded. If two joins arrive within the window, the text is replaced with a 160ms blur crossfade and the timer restarts.

| Key | joiner m | joiner f |
|---|---|---|
| Island | {first} הצטרף לרשימה | {first} הצטרפה לרשימה |

### 5.4 Confetti engine (one `<canvas>`, transform-free by design)

The old implementation created 120–160 DOM nodes with CSS keyframes and `vw` values, and gave them `setTimeout` cleanups. It is replaced by a single canvas driven by `requestAnimationFrame`, created on demand and removed when idle.

```text
canvas: position fixed, inset 0, z-index 600, pointer-events none, aria-hidden="true"
size:   width = innerWidth * dpr, height = innerHeight * dpr, dpr = min(devicePixelRatio, 2)
burst(x, y, count, {spread = 100°, angle = -90°(up), speedMin = 520, speedMax = 900 px/s})
particle: { x, y, vx, vy, rot, vrot (±6 rad/s), flip phase (0..2π), vflip (8–14 rad/s),
            w 7–10px, h 4–6px (rect) | r 3–4px (circle, 30%), color, life 1.8–2.4 s, age 0 }
step(dt clamp ≤ 1/30 s):
   vy += 1500 * dt                 // gravity
   vx *= (1 - 1.8 * dt); vy *= (1 - 0.9 * dt)   // air drag
   x += vx*dt; y += vy*dt; rot += vrot*dt; flip += vflip*dt; age += dt
   alpha = age > 0.7*life ? 1 - (age-0.7*life)/(0.3*life) : 1
draw: ctx.setTransform(dpr,0,0,dpr,x*dpr,y*dpr); rotate(rot); scale(1, Math.cos(flip))  // 3D tumble illusion
stop: when all particles dead → cancel rAF, remove canvas
palette: #1baf7a #2ec98f #ffd60a #ff9f0a #ff375f #64d2ff #bf5af2
```

- Bursts can overlap, sharing one canvas and one loop. There is a hard cap of 200 live particles; the oldest are dropped first.
- `visibilitychange` to hidden: drop all particles. Nobody wants confetti replaying on return.
- **Reduced motion: no confetti at all.** The card, island or sheet still appears with an opacity fade, and the all-done check is drawn static.

---

<a id="6"></a>
## 6. All-done sheet ("הכל בעגלה")

### 6.1 Trigger

It opens when a **live toggle** (a `state` message that carries `toggler`) leaves zero remaining items with `total > 0`, meaning everything is in the "בעגלה" section. It never opens on `init`, on load, after `undo`, or on list switch. It re-arms when any item becomes unchecked or a new item is added. Keep the existing `doneFired` and `lastToggler` logic, and change the predicate to "remaining (not done) === 0".

It is a **dismissible bottom sheet** with a grabber, swipe down, scrim tap, Escape, or `סגירה`, all following §0.6. It replaces `#doneModal`.

### 6.2 DOM

```html
<section class="sheet" id="doneSheet" role="dialog" aria-modal="true" aria-labelledby="doneTitle" hidden>
  <div class="sheet-grabber" aria-hidden="true"></div>
  <div class="dn-badge" aria-hidden="true">
    <svg viewBox="0 0 64 64"><circle cx="32" cy="32" r="30"/><path d="M19 33l9 9 17-19"/></svg>
  </div>
  <h2 class="sheet-title dn-title" id="doneTitle" tabindex="-1">סיימת! הכל בעגלה</h2>
  <p class="sheet-sub dn-sub" id="doneSub">לעדכן את דנה שאתה בדרך לקופות?</p>

  <div class="dn-actions" id="doneActions">
    <!-- finisher: one per other member -->
    <a class="btn-wa" href="https://wa.me/9725XXXXXXXX?text=…" target="_blank" rel="noopener">
      <svg class="wa-ic" aria-hidden="true"><!-- WhatsApp glyph, inline path, 20px, currentColor --></svg>
      <span>וואטסאפ לדנה</span>
    </a>
    <!-- other-member variant: primary "להוסיף מוצר" button first, then one .btn-wa to the finisher -->
  </div>

  <button class="btn-text" id="doneClear" type="button" hidden>לפנות את העגלה לפעם הבאה</button>
  <button class="btn-secondary" id="doneClose" type="button">סגירה</button>
</section>
```

### 6.3 CSS

```css
.dn-badge { width: 64px; height: 64px; margin: 4px auto 12px; }
.dn-badge svg { width: 100%; height: 100%; }
.dn-badge circle { fill: var(--brand); transform-origin: center; transform: scale(.6); opacity: 0;
                   transition: transform 360ms var(--ease-pop), opacity 200ms ease; }
.dn-badge path { fill: none; stroke: #fff; stroke-width: 5; stroke-linecap: round; stroke-linejoin: round;
                 stroke-dasharray: 44; stroke-dashoffset: 44; transition: stroke-dashoffset 360ms var(--ease-out) 140ms; }
#doneSheet[data-open] .dn-badge circle { transform: none; opacity: 1; }
#doneSheet[data-open] .dn-badge path { stroke-dashoffset: 0; }
.dn-title, .dn-sub { text-align: center; }
.dn-actions { display: flex; flex-direction: column; gap: 10px; margin-top: 16px; }
.btn-wa { display: flex; align-items: center; justify-content: center; gap: 10px; height: 54px; border-radius: 14px;
          background: var(--wa-bg); color: var(--wa-fg); font: 600 17px/22px var(--font-ui); text-decoration: none;
          transition: transform var(--dur-press) var(--ease-out), filter var(--dur-press) ease; }
.btn-wa:active { transform: scale(.97); filter: brightness(.92); }
.btn-wa:focus-visible { outline: 2px solid var(--accent-ink); outline-offset: 3px; }
.wa-ic { width: 20px; height: 20px; flex: none; }
.btn-secondary { display: block; width: 100%; height: 50px; margin-top: 10px; border: 0; border-radius: 14px;
                 background: var(--surface-2); color: var(--ink); font: 600 17px/22px var(--font-ui); cursor: pointer;
                 transition: transform var(--dur-press) var(--ease-out); }
.btn-secondary:active { transform: scale(.97); }
@media (prefers-reduced-motion: reduce) {
  .dn-badge circle { transform: none; opacity: 1; transition: none; }
  .dn-badge path { stroke-dashoffset: 0; transition: none; }
}
```

Confetti fires from the badge's center (`getBoundingClientRect()`) at the moment the circle finishes popping (+200ms after `data-open`), and only for the finisher.

### 6.4 Variants and microcopy

`me` = the viewer. `fin` = `lastToggler` (phone, name, gender). `others` = members without me. `{names}` = `joinNames(others)` (§9).

**A. I'm the finisher** (`fin.phone === me.phone`):

| Key | m | f |
|---|---|---|
| Title | סיימת! הכל בעגלה | same (סיימת is spelled the same for m and f) |
| Sub (others exist) | לעדכן את {names} שאתה בדרך לקופות? | לעדכן את {names} שאת בדרך לקופות? |
| Sub (solo list) | קנייה טובה! | same |
| WA button, one per other member | וואטסאפ ל{first} | same |
| WA message text (`?text=`) | סיימתי את הרשימה, בדרך לקופות. צריך עוד משהו? | same (first person, gender-neutral) |
| Clear-cart button (`#doneClear`, finisher only) | לפנות את העגלה לפעם הבאה | same |
| Close | סגירה | same |

`#doneClear` sends `{type:'clearDone'}` **without** the confirm alert, because the tap is explicit and the server returns `undoable` with an 8s undo toast. The sheet closes first, and the toast shows after the sheet's exit.

**B. Someone else finished:**

| Key | fin m | fin f |
|---|---|---|
| Title | {fin.first} סיים את הרשימה | {fin.first} סיימה את הרשימה |
| Sub | הזדמנות אחרונה להוסיף משהו לפני הקופות. | same |
| Primary (`.cta`) | להוסיף מוצר | same |
| WA button | וואטסאפ ל{fin.first} | same |

| WA message text, by the **viewer's** gender | m | f |
|---|---|---|
| `?text=` | רגע לפני הקופות, אני מוסיף עוד משהו לרשימה | רגע לפני הקופות, אני מוסיפה עוד משהו לרשימה |

`להוסיף מוצר` closes the sheet, then calls the list facet's composer opener (`openAddComposer()`, a hook owned by the list/add facet). In variant B, there is no confetti and no `#doneClear`.

**WhatsApp links:** `https://wa.me/<972…>?text=<encodeURIComponent(text)>` using the existing `waNumber()`. Skip any member whose phone is missing or not numeric. If no valid numbers are left in variant A, render one button `שליחה בוואטסאפ` that links to `https://wa.me/?text=…`, so the user picks the contact.

---

<a id="7"></a>
## 7. Toasts with undo

### 7.1 Rules

- **One slot.** It is never a stack of cards, because the bottom of a one-hand phone screen is prime space. Priority is `error > undo > loading > success/info`. A lower-priority toast that arrives while a higher one is visible is **queued** (max 2; the oldest is dropped) and shown after. Equal or higher priority **replaces** the current toast in place. A new `undo` replaces an older `undo`, since the server keeps one snapshot anyway.
- **No toast on check or uncheck.** The "בעגלה" section is the undo for that action.
- **Queued while a sheet or alert is open.** Shown 200ms after it closes. Errors that belong to a sheet render inline in the sheet (§4.4).
- **Durations:** info and success 2400ms, error 4500ms, **undo 8000ms**, loading until replaced. Undo was 6000ms; the server allows 2 minutes, but only while nobody else has changed the list. 8s gives a shopper holding a basket time to glance back, and it's still short enough not to cover the list. The timer **pauses** while the page is hidden (`visibilitychange`), while a finger is on the toast, and while it has keyboard focus. It resumes with the remaining time.
- **Swipe down to dismiss.** 1:1 tracking with pointer capture. Dismiss if `dy > 40px` or velocity `> 0.11 px/ms`; otherwise snap back over 240ms `--ease-out`. Upward drag is rubber-banded.
- **Accessibility:** the container is `role="status" aria-live="polite" aria-atomic="true"`. Errors switch to `role="alert"`. The action is a real `<button>`. Never move focus to a toast.

### 7.2 DOM

```html
<div class="toast" id="toast" role="status" aria-live="polite" aria-atomic="true" data-kind="info" hidden>
  <span class="toast-ic" aria-hidden="true"><!-- per kind: check / ! / spinner / none --></span>
  <span class="toast-msg" id="toastMsg"></span>
  <button class="toast-act" id="toastAct" type="button" hidden>ביטול</button>
</div>
```

### 7.3 CSS

```css
.toast { position: fixed; z-index: 500; inset-inline: 16px; margin-inline: auto; max-width: 420px;
         bottom: calc(var(--bottom-bar-h, 0px) + 12px + env(safe-area-inset-bottom, 0px));
         min-height: 50px; padding: 12px 16px; padding-inline-end: 8px; border-radius: 16px;
         display: flex; align-items: center; gap: 10px;
         background: rgba(29,29,31,.88); color: #fff;
         -webkit-backdrop-filter: blur(20px) saturate(180%); backdrop-filter: blur(20px) saturate(180%);
         box-shadow: 0 10px 30px rgba(0,0,0,.18), 0 0 0 .5px rgba(255,255,255,.06);
         transform: translateY(calc(100% + 16px)); opacity: 0; touch-action: none;
         transition: transform var(--dur-sheet) var(--ease-drawer), opacity 300ms ease; }
.toast[data-open] { transform: none; opacity: 1; }
.toast[data-closing] { transition-duration: var(--dur-exit), var(--dur-exit); }
.toast[hidden] { display: none; }
html[data-theme="dark"] .toast { background: rgba(58,58,60,.88); box-shadow: 0 10px 30px rgba(0,0,0,.5), 0 0 0 .5px rgba(255,255,255,.12); }
.toast-msg { flex: 1; font: 500 15px/20px var(--font-ui); transition: opacity var(--dur-fast) ease, filter var(--dur-fast) ease; }
.toast[data-swapping] .toast-msg, .toast[data-swapping] .toast-ic { opacity: 0; filter: blur(2px); }  /* in-place replace */
.toast-ic { flex: none; width: 20px; height: 20px; display: grid; place-items: center; }
.toast-ic:empty { display: none; }
.toast[data-kind="success"] .toast-ic { color: #5fe3b0; }
.toast[data-kind="error"]   .toast-ic { color: #ff8a80; }       /* 7.45:1 on #1c1c1e */
.toast-act { flex: none; min-height: 44px; min-width: 64px; padding: 0 12px; border: 0; border-radius: 10px;
             background: rgba(255,255,255,.12); color: #5fe3b0; font: 700 15px/20px var(--font-ui); cursor: pointer;
             transition: transform var(--dur-press) var(--ease-out), background-color var(--dur-press) ease; }
.toast-act:active { transform: scale(.95); background: rgba(255,255,255,.2); }
.toast-act:focus-visible { outline: 2px solid #5fe3b0; outline-offset: 2px; }
.toast-ic .spin { width: 16px; height: 16px; border-radius: 50%; border: 2px solid rgba(255,255,255,.9);
                  border-inline-end-color: transparent; animation: spin 700ms linear infinite; }
@media (prefers-reduced-transparency: reduce) { .toast { background: #1d1d1f; backdrop-filter: none; -webkit-backdrop-filter: none; }
  html[data-theme="dark"] .toast { background: #3a3a3c; } }
@media (prefers-reduced-motion: reduce) { .toast { transform: none !important; transition: opacity 200ms ease; } }
```

Contrast: white on `#1d1d1f` is about 16.8:1, and `#5fe3b0` on `#3a3a3c` is 7.08:1. An in-place replace sets `data-swapping` for 120ms, swaps the text, removes the attribute, and the content fades back in, with no slide (emil, blur crossfade). `--bottom-bar-h` is set by whichever facet owns a bottom add bar or dock. Default is `0px`.

### 7.4 Undo flow

1. The client remembers the last destructive action it sent, for example `{label:'item', name:'חלב'}`, so the toast can name it. The server's `undoable` message carries only the label.
2. `undoable` arrives and shows `kind:'undo'` with an action `ביטול`.
3. When `ביטול` is tapped, send `{type:'undo'}`. The toast immediately swaps in place to `kind:'success'` `בוטל` (1600ms).
4. If `undo_failed` arrives, replace the toast with `kind:'error'` (4500ms).

### 7.5 Toast catalogue

Rule: before login, copy is plural or neutral. After login, imperatives are singular and gendered by `me.gender`.

| Event | kind | m | f |
|---|---|---|---|
| Item deleted (`undoable:item`) | undo | "{name}" נמחק | same |
| Category deleted (`cat`) | undo | הקטגוריה "{name}" נמחקה | same |
| Cart cleared (`clearDone`) | undo | n=1: מוצר אחד הוסר מהעגלה · n>1: {n} מוצרים הוסרו מהעגלה | same |
| List emptied (`reset`) | undo | הרשימה רוקנה | same |
| Undo tapped | success | בוטל | same |
| `undo_failed` | error | אי אפשר לבטל, מישהו שינה את הרשימה בינתיים | same |
| Link copied | success | הקישור הועתק | same |
| Image uploading | loading | מעלים תמונה… | same |
| Image saved | success | התמונה נשמרה | same |
| Image failed | error | התמונה לא נשמרה. נסה שוב כשתהיה קליטה | התמונה לא נשמרה. נסי שוב כשתהיה קליטה |
| Member left (`member_left`) | info | {first} עזב את הרשימה *(by the leaver's gender)* | {first} עזבה את הרשימה |
| I left a list | info | יצאת מהרשימה | same |
| Send with no connection (no outbox, §8.5 B) | error | אין קליטה, השינוי לא נשמר | same |
| Category name taken | error | כבר יש קטגוריה בשם הזה | same |
| Pasted N items | success | נוספו {n} מוצרים | same |

Remove the `✓` glyphs embedded in strings; the success icon carries that meaning now. Remove the quote marks around people's names. Keep them around item and category names.

---

<a id="8"></a>
## 8. Connection status

### 8.1 Principle

When everything works, show almost nothing: a 8px dot. Status grows only when something needs attention. Brief blips (the client reconnects every 2s) must never flicker the UI.

### 8.2 State machine (client)

| State | Enters when | Visible after | Pill | Banner |
|---|---|---|---|---|
| `connecting` | First `connect()` before `init` | 1500ms grace | `מתחבר…` (ink-2, spinner) | — |
| `live` | `init` received | immediately | dot only | — |
| `recovered` | `init` received after `reconnecting` or `offline` was **visible** | immediately, for 1600ms, then `live` | `מחובר שוב` (accent-ink, check) | banner exits |
| `reconnecting` | `onclose` (not 4001 or 4003) while `navigator.onLine` | 2000ms grace (one reconnect cycle) | `מתחבר מחדש…` (warn colors, spinner) | — |
| `offline` | `navigator.onLine === false`, **or** 3 consecutive failed reconnects (≈6s), **or** the cache-only boot path | immediately | `אין קליטה` (ink-2, no-signal glyph) | yes (§8.5) |
| `expired` | close code `4001` | immediately | — | Alert (§8.6) |
| `no-access` | close code `4003`, or `kicked` | immediately | — | Alert (§8.6) |
| `deleted` | `list_deleted` | immediately | — | Alert (§8.6) |

The state is mirrored to `document.documentElement.dataset.conn` for the list facet's read-only and pending styles. Listen to `online` and `offline` events: `online` triggers `connect()` immediately, without waiting for the timer.

### 8.3 DOM (header trailing slot; the header facet places it)

```html
<button class="conn" id="conn" type="button" data-state="connecting" aria-label="מתחבר">
  <span class="conn-pill">
    <span class="conn-glyph" aria-hidden="true"><span class="conn-dot"></span></span>
    <span class="conn-label" id="connLabel"></span>
  </span>
</button>
```

The `<button>` is the unclipped 44×44 hit target. The visible `.conn-pill` inside it is what gets clipped. `clip-path` also clips hit-testing, so it must never sit on the button.

### 8.4 CSS

```css
.conn { position: relative; width: 44px; height: 44px; padding: 0; border: 0; background: none; cursor: pointer; flex: none; }
.conn-pill { position: absolute; top: 6px; inset-inline-start: 6px; height: 32px; min-width: 32px;
             display: inline-flex; align-items: center; gap: 6px; padding-inline: 10px 12px; border-radius: 999px;
             background: transparent; color: var(--ink-2); font: 600 13px/1 var(--font-ui); white-space: nowrap;
             pointer-events: none;                                    /* collapsed: only the 44px button is tappable */
             clip-path: inset(0 0 0 calc(100% - 32px) round 999px);   /* RTL: keep the inline-start (right) 32px = the dot */
             transition: clip-path var(--dur-base) var(--ease-out), background-color var(--dur-base) ease, color var(--dur-base) ease; }
.conn[data-expanded] .conn-pill { clip-path: inset(0 round 999px); pointer-events: auto; }  /* taps on the pill bubble to the button */
.conn:active .conn-pill { transform: scale(.97); }
.conn:focus-visible { outline: none; }
.conn:focus-visible .conn-pill { box-shadow: 0 0 0 2px var(--accent-ink); }
.conn-glyph { width: 12px; height: 12px; display: grid; place-items: center; flex: none; }
.conn-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--ink-2); transition: background-color var(--dur-base) ease; }
.conn-label { transition: opacity var(--dur-fast) ease, filter var(--dur-fast) ease; }
.conn:not([data-expanded]) .conn-label { opacity: 0; filter: blur(2px); }

.conn[data-state="live"] .conn-dot, .conn[data-state="recovered"] .conn-dot { background: var(--accent-ink); }
.conn[data-state="recovered"] .conn-pill { background: color-mix(in srgb, var(--brand) 14%, var(--bg)); color: var(--ok-fg); }
.conn[data-state="recovered"] .conn-dot { background: var(--ok-fg); }
.conn[data-state="reconnecting"] .conn-pill { background: var(--warn-bg); color: var(--warn-fg); }
.conn[data-state="offline"] .conn-pill { background: var(--surface-2); color: var(--ink-2); }
.conn[data-state="connecting"] .conn-dot, .conn[data-state="reconnecting"] .conn-dot {
  width: 11px; height: 11px; background: transparent; border: 2px solid currentColor; border-inline-end-color: transparent;
  animation: spin 800ms linear infinite; }
@media (prefers-reduced-motion: reduce) {
  .conn-pill { transition: background-color 200ms ease, color 200ms ease; }
  .conn[data-state="connecting"] .conn-dot, .conn[data-state="reconnecting"] .conn-dot { animation: none; border-inline-end-color: currentColor; opacity: .6; }
}
```

The pill expands by un-clipping. It overflows the 44px button toward inline-end, which is leftwards in RTL, so it never reflows the header. The header facet must leave room for the expanded pill (about 120px) on that side, or let it overlay non-interactive header space. `data-expanded` is set for every state except `live`. There is no pulsing dot: a slow loop is a vestibular trigger and adds noise.

**Tap behavior:** in `live`, show the info toast `מחובר. כל שינוי מתעדכן אצל כולם`. In `reconnecting` or `offline`, call `connect()` immediately; the spinner shows even when offline, for 800ms, then the pill falls back to `offline` if there's still no network.

| `aria-label` per state | Text |
|---|---|
| live | מחובר, מתעדכן בזמן אמת |
| connecting | מתחבר |
| reconnecting | החיבור נפל, מתחבר מחדש |
| offline | אין קליטה. מוצגת הגרסה האחרונה של הרשימה |
| recovered | מחובר שוב |

### 8.5 Offline banner and read-only hooks

```html
<div class="net-banner" id="netBanner" role="status" hidden>
  <svg class="net-ic" aria-hidden="true"><!-- no-signal glyph 18px --></svg>
  <p class="net-txt" id="netTxt"></p>
  <button class="ob-link net-retry" id="netRetry" type="button">לנסות עכשיו</button>
</div>
```

```css
.net-banner { position: sticky; top: var(--header-h, 0px); z-index: 20; display: flex; align-items: center; gap: 10px;
              margin: 0 0 12px; padding: 10px 12px 10px 8px; padding-inline: 14px 8px; border-radius: 14px;
              background: var(--surface-2); color: var(--ink); font-size: 14px; line-height: 20px;
              opacity: 0; transform: translateY(-6px); transition: opacity var(--dur-base) var(--ease-out), transform var(--dur-base) var(--ease-out); }
.net-banner[data-open] { opacity: 1; transform: none; }
.net-banner[hidden] { display: none; }
.net-txt { flex: 1; margin: 0; }
.net-ic { width: 18px; height: 18px; flex: none; color: var(--ink-2); }
.net-banner.nudge { animation: net-nudge 300ms var(--ease-out); }
@keyframes net-nudge { 40% { background: color-mix(in srgb, var(--warn-fg) 14%, var(--surface-2)); } }
@media (prefers-reduced-motion: reduce) { .net-banner { transform: none; } }
```

It is calm and grey, not red. Losing signal in a supermarket is normal, not an error. It shows for `offline` only, never for a 2s `reconnecting` blip.

**Two implementation paths.** Dev picks one, and the copy differs:

| | **A. Outbox (recommended)**: toggles queue locally and flush on `init` | **B. No outbox**: current behavior |
|---|---|---|
| Banner text | אין קליטה כרגע. אפשר להמשיך לסמן, הכל יישמר כשהחיבור יחזור. | אין קליטה כרגע. רואים את הגרסה האחרונה של הרשימה, ושינויים יתאפשרו כשהחיבור יחזור. |
| Row hook | `.item[data-pending]`: check ring `border-style: dashed`, row `opacity: .72`, `aria-description="ממתין לחיבור"`. Owned by the list facet; this spec only names the hook. | `html[data-conn="offline"] .item .check { opacity: .5 }`. A tap does not toggle; it adds `.nudge` to the banner, with no toast spam. |
| On reconnect | Flush the queue in order, clear `data-pending` on the next `state`, and show the `recovered` pill. If 1 or more queued actions failed, show error toast `חלק מהשינויים לא נשמרו`. | `recovered` pill only. |

Gender note: both banner texts are impersonal on purpose, so no gender is needed.

### 8.6 Blocking alerts (replace timed redirects)

Today 4001, 4003, `kicked` and `list_deleted` show a toast (or nothing) and then `location.href='/'` after 900–1500ms. That's a jarring jump the user didn't ask for. Each now becomes an alert (§0.6) with one explicit button. There is no timer.

| Trigger | Title (m / f) | Body (m / f) | Button | Action |
|---|---|---|---|---|
| 4001 session expired | צריך להתחבר שוב | החיבור במכשיר הזה פג. הרשימות שלך שמורות ומחכות לך. | התחברות | Clear token and cache (keep `shop_last_phone`), go to `/`. The login screen opens with the phone prefilled and focus on the CTA. |
| 4003 not a member | אין לך גישה לרשימה הזו | ייתכן שהרשימה נמחקה או שיצאת ממנה. | לרשימה שלי | Delete `shop_list`, go to `/` |
| `kicked` with reason `left` | יצאת מהרשימה | יצאת מהרשימה הזו ממכשיר אחר. | לרשימה שלי | same |
| `list_deleted` by someone else | {first} מחק את הרשימה / {first} מחקה את הרשימה *(deleter's gender)* | הרשימה והמוצרים שבה כבר לא זמינים. | לרשימה שלי | Delete `shop_list` and `shop_cache`, go to `/` |
| `list_deleted`, `byName` missing | הרשימה נמחקה | same | לרשימה שלי | same |
| `list_deleted` arriving on **the device that deleted the list** | — | — | — | **No alert.** That device already shows its own success toast and navigates. Set a local `deletingListId` before `POST /api/list/delete` and ignore a matching `list_deleted`. |
| `list_deleted` by me on another device | מחקת את הרשימה | same | לרשימה שלי | Only possible if the server sends `by` (phone), see §11. Until then this case shows the generic `{first} מחק/מחקה` row, which names the user themselves. That is acceptable. |

When an alert is open, the connection pill is hidden (`data-state` set to `expired`, `no-access` or `deleted`) and the WebSocket does not reconnect.

---

<a id="9"></a>
## 9. Gender, name and copy rules

- **Before login:** use the plural imperative (הזינו, נסו, בחרו) or impersonal forms. Never "לחץ" or "לחצי".
- **After login:** use singular imperatives gendered by `me.gender` (נסה / נסי, בדוק / בדקי, סמן / סמני). A sentence *about* another person uses **that person's** gender (סיים/סיימה, הצטרף/הצטרפה, עזב/עזבה, מחק/מחקה).
- Helper signatures for the implementer:
  - `g(m, f)` returns by `currentUser.gender`, with `'m'` as the fallback for legacy users who have no gender.
  - `gOf(person, m, f)` returns by `person.gender`.
  - `first(name)` returns `String(name||'').trim().split(/\s+/)[0] || 'משתמש'`.
  - `joinNames(arr)` gives, for 1, `דנה`; for 2, `דנה ויוסי`; for 3, `דנה, יוסי ומיכל`; for more than 3, `דנה, יוסי ועוד {n-2}`. Use first names, deduplicated.
- **Tone:** warm, short, and concrete. There is one exclamation per moment at most, and none in errors. Never blame the user ("השתבש", not "טעית"). Errors say what happened *and* what to do next.
- **Numbers:** use the Hebrew singular for 1 (`מוצר אחד`), and digits otherwise. Apply `font-variant-numeric: tabular-nums` wherever counts change live.
- **Phone numbers:** always render in a `dir="ltr"` span so `050-1234567` doesn't flip.
- **Emoji:** remove them from buttons and titles in this facet (the old `🎉 🔓 🔀 ✔️ 🗑️ 📲`). Icons are inline SVGs with `currentColor`. Category emoji stay only as category markers in the merge sheet (§4.2), matching the taxonomy.

---

<a id="10"></a>
## 10. Functional bugs this spec fixes (implementer checklist)

| # | Bug in current `web/index.html` | Fix (section) |
|---|---|---|
| F1 | A new user whose phone exists has their name and gender silently ignored | Phone-first flow (§1.1) |
| F2 | `+972…` and `0…` create two separate accounts | Client normalization, plus a one-time `972` retry on 404 (§1.4) |
| F3 | Gender defaults to male, so copy is wrong forever if the user skips it | Required choice, no default (§1.4) |
| F4 | Gender dots are 36px (under 44px) and their meaning is color only | 44px segmented control with text labels (§1.3) |
| F5 | The login screen uses `100vh` | `100dvh` (§1.3) |
| F6 | The join celebration fires 600ms after the merge modal opens and renders **over** it | Merge resolves first, then celebrate (§3.2) |
| F7 | Joiner and other members celebrate even when an existing member reopens the link | Gate on `isNewJoin` and `wasNew` (§3.2) |
| F8 | A refresh on `/l/<id>` re-runs the join | `history.replaceState('/')` after the join (§3.2) |
| F9 | Merge lets the user "select" target items, which the server ignores | Read-only target disclosure (§4.1) |
| F10 | Merge failure calls `location.reload()` | Inline error and retry; handle 403 and 404 (§4.4) |
| F11 | White on `#25D366` (1.98:1) and white on `#1baf7a` (2.82:1) | `--wa-*` and `--cta-*` tokens (§0.1) |
| F12 | Undo toast lasts 6s and the timer doesn't pause when the tab is hidden | 8s, with pause on hidden, touch or focus (§7.1) |
| F13 | A new toast overwrites a visible undo toast | Priority queue (§7.1) |
| F14 | Toasts can sit under a future bottom bar | `--bottom-bar-h` offset (§7.3) |
| F15 | "Reconnecting" flickers on every 2s blip, and there's no offline state | State machine with grace periods (§8.2) |
| F16 | Without a network, `send()` drops the action with only a toast | Banner plus outbox (A) or explicit read-only (B) (§8.5) |
| F17 | `kicked` shows no message, and 4001, 4003 and `list_deleted` auto-redirect on a timer | Blocking alerts with a button (§8.6) |
| F18 | The confetti uses 120–160 DOM nodes with keyframes and runs even under reduced motion | Canvas engine, disabled under reduced motion (§5.4) |
| F19 | The all-done "others" WhatsApp message sends the finisher their own status line | A viewer-gendered "adding something" message (§6.4) |
| F20 | The celebration and done modal have no `aria-live` | `role="status" aria-live="polite"` (§5.2, §5.3) |

---

<a id="11"></a>
## 11. Needs dev or server (dependencies)

| Item | Needed for | Required? | Notes |
|---|---|---|---|
| `item.doneAt` on toggle | All-done trigger ordering ("בעגלה") | Already decided product-wide | No extra work for this facet |
| Client outbox for toggles | §8.5 path A | **Recommended** | Without it, ship path B copy |
| `undoable` includes `name` | Toast naming (§7.4) | Optional | Otherwise the client remembers its last destructive op |
| Server confirms a successful undo (`{type:'undone'}`) | Accurate "בוטל" | Optional | Today the client assumes success unless `undo_failed` arrives |
| `GET /api/invite/:id` returning `{exists, ownerFirst, ownerGender, members}` | Personal invite copy before login: "{first} הזמין/הזמינה אותך לרשימה" | Optional, **privacy tradeoff** (exposes the owner's first name to anyone holding the link) | Default: generic chip. Link holders can join anyway, so the exposure is small, but it's the owner's call. |
| Server-side phone canonicalization (`972…` to `0…`) | Merging duplicate accounts | **Not recommended now** | It would silently merge existing accounts. The client-side dual lookup (§1.4) covers it without migration. |
| `list_deleted` includes `by` (deleter phone) | The "מחקת את הרשימה" variant on another device of mine (§8.6) | Optional | Today only `byName` and `byGender` are sent |
| `isNew` from `/api/auth` | — | **Not needed** | The phone-first flow makes it unnecessary (SPEC §4 lists it, but v2 doesn't return it) |

---

<a id="12"></a>
## 12. Acceptance checklist

- [ ] A returning user enters only their phone and lands in the app in one tap. A new user sees step 2 on the same card with no modal.
- [ ] `+972-50-…`, `972 50…` and `050…` reach the same existing account.
- [ ] No gender is preselected. Every gendered string matches the viewer, or the subject person.
- [ ] Opening `/l/<id>` as an existing member shows `הרשימה הזו כבר אצלך` with no confetti. A first join with leftovers shows merge **then** the celebration.
- [ ] The merge sheet can't be dismissed by a stray tap. Target items aren't selectable. Duplicates start unchecked. Failure keeps the sheet open.
- [ ] The all-done sheet opens only from a live toggle. The finisher gets confetti and the others don't. WhatsApp buttons meet 7:1 or better in both themes.
- [ ] Undo toasts last 8s, pause when the app is backgrounded, survive an info toast arriving, swipe down to dismiss, and sit above `--bottom-bar-h` and the home indicator.
- [ ] Toggling airplane mode for 1s shows nothing. Keeping it on for 3s or more shows the `אין קליטה` pill and banner. Turning it off reconnects immediately and flashes `מחובר שוב`.
- [ ] 4001, 4003, `kicked` and `list_deleted` each show an alert with a button and never auto-redirect.
- [ ] `prefers-reduced-motion`: no confetti, no translate or scale anywhere in this facet, only opacity fades. `prefers-reduced-transparency`: toast and island are solid.
- [ ] Every interactive element is at least 44×44, has a visible `:focus-visible`, and responds on press (`:active`).
- [ ] Light and dark were both checked on a real phone, in bright light **and** at low brightness. Emulation doesn't count for tap delay, safe areas or the keyboard.
