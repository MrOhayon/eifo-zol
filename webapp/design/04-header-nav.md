# 04 · Header and navigation IA

Designer 04 · facet: header, navigation, where every list/account action lives.
Skills applied: apple-design (large title, translucent material, scroll-edge, sheets, wayfinding, reduced motion/transparency), emil-design-eng (frequency-based motion decisions, custom curves, press feedback, origin-aware popovers, transitions over keyframes), mobile-native (safe areas, 44px targets, hover gating, tap highlight, theme-color per scheme).

---

## 0. The problem, measured

Screenshot of v2 at 390×844 (iPhone 14 size), logged in, 6 items, normal mode:

- Logo + title + user chip + live dot + theme toggle + "0/6 נלקחו" take **~140px**.
- The 6 toolbar buttons wrap into **2 rows (~100px)**; in edit mode **3 rows (~150px)** plus the smart-add card.
- With the one-time install banner, the **first list item starts at ~650px of an 844px screen**. In a supermarket the user sees 1–2 items above the fold.
- Every button is the same weight: "יציאה" sits next to "שיתוף" at the same size as "עריכה". There is no hierarchy, no grouping, and emoji icons render differently per OS.

Goal: **the header chrome ends ≤ 140px** below the safe area in the normal state (v2: ~600px with the banner, ~250px without), and the chrome shrinks to a 44px bar once the user scrolls. Every one of the existing actions keeps a home, at most two taps away.

---

## 1. IA decisions (the map)

Mental model, stated once and applied everywhere: **right side = me, left side = this list** (RTL: the start edge is the right).

```
┌───────────────────────────────────────────────┐  ← safe-area top (status bar), nav bar paints under it
│ (ד)                                   עריכה  ⋯ │  nav bar 44px: account · [compact title] · edit · more
├───────────────────────────────────────────────┤
│ רשימת קניות ⌄                                 │  large title 34px (list switcher when ≥2 lists)
│ ● 4 מתוך 12 בעגלה                 (ד)(י)(מ) +2 │  meta line: live dot · progress · people facepile
│▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔                           │  (progress line lives on the nav bar's bottom edge)
│  ירקות 🥬 ...                                  │  ← list starts here, ~132px below the safe area
```

After scrolling past the large title, the nav bar collapses into:

```
│ (ד)          רשימת קניות               עריכה  ⋯ │
│               4 מתוך 12                         │  (two-line compact title, centered)
│▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔                              │  2px progress line along the bar's bottom edge
```

### Where every existing control goes

| Today (v2) | Element id today | New home | Taps from the list | Why |
|---|---|---|---|---|
| ✏️ עריכה / ✔️ סיום | `editBtn` | Nav bar, text button "עריכה" / "סיום" (left side, next to ⋯) | 1 | Used several times per session; iOS convention (Reminders, Mail) |
| 🔗 שיתוף | `shareBtn` | ⋯ sheet, first tile "הזמנה"; **also** the "הזמנה" pill that replaces the facepile on a solo list; **also** first button inside the people sheet | 2 (1 on a solo list) | Sharing is how the app grows; surface it most when nobody else is on the list yet |
| 👥 משתתפים | `membersBtn` | Facepile in the meta line (opens people sheet); also a row in the ⋯ sheet | 1 | Shows *who* is on the list at a glance, which the old button never did |
| 📲 למסך הבית | `installBtn` | Account sheet row (hidden when running standalone) | 2 | Personal/device setting, used once |
| 🚪 יציאה | `logoutBtn` | Account sheet, last row, red, with confirm | 2 + confirm | Rare and harmful by accident in a store; should not sit next to "שיתוף" |
| ➕ קטגוריה | `addCatBtn` | ⋯ sheet tile "קטגוריה חדשה"; also an "קטגוריה חדשה +" row at the end of the list in edit mode (owned by the list/edit spec; id `addCatRow`) | 2 | Rare |
| 📋 הדבקת רשימה (edit mode only) | `pasteBtn` | ⋯ sheet tile "הדבקת רשימה", **available outside edit mode too** | 2 | Pasting is adding, not editing; hiding it behind a mode made it undiscoverable |
| 🗑️ נקה מסומנים (edit mode only) | `clearDoneBtn` | ⋯ sheet, destructive group, "מחיקת הפריטים שבעגלה" with count; visible whenever done > 0 | 2 + confirm + undo | Fits the new "בעגלה" section model |
| 🔄 איפוס (edit mode only) | `resetBtn` | ⋯ sheet, destructive group, "ריקון הרשימה" | 2 + confirm + undo | Rare, destructive, keep it one level deep |
| 🚪 עזיבה / 🗑️ מחיקת הרשימה | `leaveListBtn` (members modal) | Stays at the bottom of the people sheet; also a row in the ⋯ destructive group (`menuLeave`) | 2–3 + confirm | Apple Reminders puts "Delete List" in the list's ⋯ menu; keep the old home too |
| User chip "דנה בדיקה" | `userName` | Account button: 32px circle with the first letter, opens account sheet; full name shown inside the sheet | 1 | A name chip costs 120px of the most valuable row and tells the user nothing new |
| Live dot "מחובר" | `live`, `liveText` | Meta line, before the progress text. Connected = dot only (text is screen-reader only). Problems = dot + words + floating status pill | 0 | Apple: show status when it matters; silence when all is well |
| 🌙 theme toggle | `themeToggle` | Account sheet, segmented control "אוטומטי · בהיר · כהה" | 2 | A daily-irrelevant setting does not earn a top-row slot. Adds "אוטומטי", which v2 could not return to once toggled |
| 🗂️ list switcher (≥2 lists) | `listSwitch` | The large title itself becomes the button ("הרשימה של יעל ⌄"); also a "הרשימות שלי" row in the ⋯ sheet | 1 | Title = where am I; tapping it = where else can I go (wayfinding) |
| "X/Y נלקחו" | `progress` | Meta line text "X מתוך Y בעגלה" + a 2px progress line on the nav bar's bottom edge that stays visible while scrolled | 0 | Glanceable progress while walking the aisles |
| Logo 40px | — | Removed from the in-app header. The logo stays on the login screen, the app icon, the manifest and the favicon | — | iOS apps don't repeat their icon in their own nav bar; the brand is carried by the green accent |
| Install banner (once after login, ~600px tall) | `installBanner` | Compact one-line card above the list: "להוסיף את הרשימה למסך הבית?" [איך?] [✕] | — | Same function, 72px instead of ~600px; "איך?" opens the existing install modal |

Nothing is deleted. All existing ids stay on the element that does the same job, so existing handlers keep working; the few new ids are listed in §4.

---

## 2. Tokens

These are the header/sheet tokens. If the color/type foundation spec defines a token with the same meaning, that one wins; the values here are the fallbacks and are already tuned to the v2 palette (`--bg #f6f7f5 / #121212`, `--surface #fff / #1e1e1e`).

```css
:root {
  /* geometry */
  --nav-h: 44px;                 /* iOS nav bar height, excluding safe area */
  --hit: 44px;                   /* minimum touch target */
  --gutter: 16px;
  --radius-sheet: 14px;          /* sheet top corners */
  --radius-group: 12px;          /* inset grouped rows */

  /* motion */
  --ease-out: cubic-bezier(0.23, 1, 0.32, 1);      /* enter, press release, fades */
  --ease-in-out: cubic-bezier(0.77, 0, 0.175, 1);  /* on-screen moves */
  --ease-drawer: cubic-bezier(0.32, 0.72, 0, 1);   /* sheets (iOS-like) */
  --dur-press: 100ms;
  --dur-fast: 160ms;
  --dur-ui: 220ms;
  --dur-sheet-in: 380ms;
  --dur-sheet-out: 240ms;

  /* materials (light) */
  --material-bar: rgba(246, 247, 245, 0.72);   /* --bg at 72% */
  --material-sheet: rgba(255, 255, 255, 0.86);
  --material-blur: saturate(180%) blur(20px);
  --hairline: rgba(0, 0, 0, 0.12);
  --fill-press: rgba(0, 0, 0, 0.06);           /* row highlight on press */
  --fill-quiet: rgba(118, 118, 128, 0.12);     /* segmented control track, icon button bg */
  --scrim: rgba(0, 0, 0, 0.32);

  /* text on surfaces */
  --accent-ink: #0e7c55;          /* brand green darkened for TEXT on light bg: 4.8:1 on #f6f7f5 (AA) */
  --danger-ink: #d92d20;
  --warn: #c27c0e;                /* reconnecting dot */
}
html[data-theme="dark"] {
  --material-bar: rgba(18, 18, 18, 0.72);
  --material-sheet: rgba(36, 36, 36, 0.86);
  --hairline: rgba(255, 255, 255, 0.14);
  --fill-press: rgba(255, 255, 255, 0.08);
  --fill-quiet: rgba(118, 118, 128, 0.24);
  --scrim: rgba(0, 0, 0, 0.5);
  --accent-ink: #2ec98f;          /* 8.8:1 on #121212 */
  --danger-ink: #ff6b5e;
  --warn: #f0b429;
}
```

Why `--accent-ink`: brand `#1baf7a` on the light background is only 2.6:1, so as *text* ("עריכה", "סיום", "איך?", "הזמנה") it fails WCAG even for large text. Brand green stays for fills (progress line, check circles, primary buttons, account avatar); text uses `--accent-ink`. The brand hex is unchanged.

Type (system stack unless the typography spec ships a self-hosted Hebrew face; then use `var(--font-ui)`):

| Role | Size / line-height | Weight | Tracking |
|---|---|---|---|
| Large title | 32px / 38px (`clamp(28px, 8.2vw, 34px)`) | 800 | -0.01em |
| Compact title (collapsed bar) | 16px / 20px | 650 (600 fallback) | -0.005em |
| Compact subtitle | 11.5px / 14px | 500 | +0.01em |
| Meta line | 14px / 20px | 500 | 0 |
| Nav text button | 17px / 22px | 500 ("סיום": 650) | 0 |
| Sheet title | 13px / 18px, muted | 600 | +0.02em |
| Sheet row label | 17px / 22px | 400 | 0 |
| Tile label | 13px / 16px | 500 | 0 |

`font-variant-numeric: tabular-nums` on every count so "9 מתוך 12" → "10 מתוך 12" does not shift the line.

---

## 3. Baseline platform fixes (head + global)

Apply with this facet because they decide how the header meets the notch and the status bar.

```html
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover, interactive-widget=resizes-content">
<meta name="theme-color" id="themeColor" content="#f6f7f5">
<meta name="color-scheme" content="light dark">
<meta name="apple-mobile-web-app-status-bar-style" content="default">
```

- **theme-color** now matches the top of the page (the nav bar sits on `--bg`), not the brand green: `#f6f7f5` in light, `#121212` in dark. `applyTheme()` sets it from the *resolved* theme (see §7.4). The installed PWA's status bar then blends into the bar the way a native app's does.
- Move the top safe-area inset off `body` and onto the nav bar (so the material paints under the notch). `body` keeps left/right/bottom insets. `#loginScreen` gets its own `padding-top: calc(20px + env(safe-area-inset-top, 0px))`.
- `html { -webkit-text-size-adjust: 100%; overscroll-behavior-y: none; }` and keep `-webkit-tap-highlight-color: transparent`.
- All nav/sheet controls: `touch-action: manipulation; user-select: none; -webkit-user-select: none; -webkit-touch-callout: none;`
- Every `:hover` rule in this spec sits inside `@media (hover: hover) and (pointer: fine)`.
- Scroll stays on the document (not an inner container): the iOS URL bar collapses naturally and IntersectionObserver works against the viewport.

---

## 4. DOM

`#app` stops being `.wrap` itself; it becomes the shell holding a full-bleed nav bar and the centered content. Existing code only toggles `app.style.display`, so this is safe.

```html
<!-- icon sprite: first child of <body>; all chrome icons are line icons, 24 viewBox, 1.75 stroke -->
<svg width="0" height="0" style="position:absolute" aria-hidden="true">
  <defs>
    <symbol id="i-more" viewBox="0 0 24 24"><circle cx="5" cy="12" r="1.7" fill="currentColor"/><circle cx="12" cy="12" r="1.7" fill="currentColor"/><circle cx="19" cy="12" r="1.7" fill="currentColor"/></symbol>
    <symbol id="i-chev-down" viewBox="0 0 24 24"><path d="M6 9.5l6 6 6-6" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></symbol>
    <symbol id="i-chev-fwd" viewBox="0 0 24 24"><path d="M14.5 6l-6 6 6 6" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></symbol><!-- RTL "forward" points left -->
    <symbol id="i-invite" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round"><circle cx="9.5" cy="8" r="3.5"/><path d="M3 20c.8-3.4 3.3-5.5 6.5-5.5s5.7 2.1 6.5 5.5"/><path d="M19 7.5v6M16 10.5h6"/></g></symbol>
    <symbol id="i-people" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round"><circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c.8-3.4 3.3-5.5 6.5-5.5s5.7 2.1 6.5 5.5"/><path d="M15.5 4.6a3.5 3.5 0 0 1 0 6.8"/><path d="M18 14.9c1.8.8 3 2.6 3.5 5.1"/></g></symbol>
    <symbol id="i-paste" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><rect x="5.5" y="4" width="13" height="17" rx="2.5"/><rect x="9" y="2.5" width="6" height="3.5" rx="1.2"/><path d="M9 11h6M9 15h4"/></g></symbol>
    <symbol id="i-cat-add" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><rect x="3.5" y="3.5" width="7" height="7" rx="1.8"/><rect x="13.5" y="3.5" width="7" height="7" rx="1.8"/><rect x="3.5" y="13.5" width="7" height="7" rx="1.8"/><path d="M17 14v6M14 17h6"/></g></symbol>
    <symbol id="i-lists" viewBox="0 0 24 24"><path d="M4 6.5h16M4 12h16M4 17.5h10" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round"/></symbol>
    <symbol id="i-home-add" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round"><rect x="6" y="2.5" width="12" height="19" rx="3"/><path d="M12 9v6M9 12h6"/></g></symbol>
    <symbol id="i-logout" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M10 4H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h4"/><path d="M15 8l4 4-4 4M19 12H9"/></g></symbol>
    <symbol id="i-cart-x" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M3 4h2.4l2.1 10.5h10.2l2-7.5H6.3"/><circle cx="9.5" cy="19" r="1.4"/><circle cx="16.5" cy="19" r="1.4"/></g></symbol>
    <symbol id="i-empty" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M4.5 12a7.5 7.5 0 1 0 2.2-5.3"/><path d="M4.5 4.5v4h4"/></g></symbol>
    <symbol id="i-trash" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M4 7h16M9.5 7V4.5h5V7M6.5 7l1 13h9l1-13"/></g></symbol>
    <symbol id="i-door" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M14 3.5H6.5v17H14"/><path d="M14 3.5l4.5 1.5v14L14 20.5z"/><circle cx="15.6" cy="12" r=".6" fill="currentColor"/></g></symbol>
    <symbol id="i-check" viewBox="0 0 24 24"><path d="M5 12.5l4.5 4.5L19 7.5" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></symbol>
    <symbol id="i-close" viewBox="0 0 24 24"><path d="M6.5 6.5l11 11M17.5 6.5l-11 11" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></symbol>
  </defs>
</svg>

<div id="app" class="app" style="display:none">

  <!-- ===== nav bar (sticky, full-bleed) ===== -->
  <header class="nav" id="nav" data-scrolled="false" data-collapsed="false">
    <div class="nav-material" aria-hidden="true"></div>
    <div class="nav-inner">
      <!-- start edge (right in RTL): me -->
      <button type="button" class="nav-avatar" id="accountBtn" aria-haspopup="dialog" aria-controls="accountSheet" aria-label="החשבון שלי">
        <span class="avatar" id="userName" aria-hidden="true">ד</span>
      </button>

      <!-- center: compact title, visible only when collapsed -->
      <div class="nav-title" id="navTitle" aria-hidden="true">
        <span class="nav-title-main" id="navTitleMain">רשימת קניות</span>
        <span class="nav-title-sub" id="navTitleSub">4 מתוך 12</span>
      </div>

      <!-- end edge (left in RTL): this list -->
      <div class="nav-actions">
        <button type="button" class="nav-text" id="editBtn" aria-pressed="false">עריכה</button>
        <button type="button" class="nav-icon" id="moreBtn" aria-haspopup="dialog" aria-controls="actionsSheet" aria-label="פעולות לרשימה">
          <svg class="i" aria-hidden="true"><use href="#i-more"/></svg>
        </button>
      </div>
    </div>
    <!-- progress line on the bar's bottom edge; replaces the hairline -->
    <div class="nav-progress" aria-hidden="true"><div class="nav-progress-fill" id="progressFill"></div></div>
  </header>

  <!-- floating connection pill (does not push content) -->
  <div class="conn-pill" id="connPill" role="status" aria-live="polite" hidden>
    <span class="conn-pill-dot" aria-hidden="true"></span><span id="connPillText"></span>
  </div>

  <main class="wrap" id="main">

    <!-- ===== large title ===== -->
    <section class="hero" aria-labelledby="listTitle">
      <h1 class="hero-title">
        <!-- a <button> only when ≥2 lists; otherwise aria-disabled and no chevron -->
        <button type="button" class="title-btn" id="listSwitch" aria-haspopup="dialog" aria-controls="listsModal" aria-disabled="true">
          <span id="listTitle">רשימת קניות</span>
          <svg class="i title-chev" aria-hidden="true"><use href="#i-chev-down"/></svg>
        </button>
      </h1>
      <!-- sentinel: when the title's bottom edge passes under the nav bar, the bar collapses -->
      <div class="hero-sentinel" id="heroSentinel" aria-hidden="true"></div>
      <div class="hero-meta">
        <span class="live" id="live" data-state="connecting">
          <span class="dot" aria-hidden="true"></span>
          <span id="liveText" class="live-text">מתחבר…</span>
        </span>
        <span class="progress" id="progress" aria-live="polite">טוען את הרשימה…</span>

        <!-- people: facepile when ≥2 members, "הזמנה" pill on a solo list -->
        <button type="button" class="facepile" id="membersBtn" aria-haspopup="dialog" aria-controls="membersModal" aria-label="3 משתתפים ברשימה">
          <!-- rendered: up to 3 .face + optional .face-more -->
        </button>
        <button type="button" class="invite-pill" id="invitePill" hidden aria-haspopup="dialog" aria-controls="shareModal">
          <svg class="i" aria-hidden="true"><use href="#i-invite"/></svg><span>הזמנה</span>
        </button>
      </div>
    </section>

    <!-- compact install nudge (replaces the 600px banner, same ids) -->
    <div class="install-nudge" id="installBanner" hidden>
      <svg class="i" aria-hidden="true"><use href="#i-home-add"/></svg>
      <span class="install-nudge-text">להוסיף את הרשימה למסך הבית?</span>
      <button type="button" class="nudge-how" id="ibDone">איך?</button>
      <button type="button" class="nudge-x" id="ibClose" aria-label="לא עכשיו"><svg class="i" aria-hidden="true"><use href="#i-close"/></svg></button>
    </div>

    <!-- composer / smart-add, list, cart section, empty state: owned by their own specs -->
    <div class="smart-add" id="smartAdd">…</div>
    <div id="list"></div>
    <div class="empty" id="empty" hidden>…</div>
  </main>
</div>
```

Notes on ids:
- `#userName` now holds the **initial**, not the full name. `render()` sets `userName.textContent = firstGrapheme(name)`; the full name goes into the account sheet (`#accountName`). If there is no name, show the last 2 digits of the phone.
- `#ibDone` changes meaning from "already added" to "how?" (opens the install modal). The "already added / don't show again" job moves to `#ibClose` (✕) and to the install modal's own "כבר הוספתי" button (`#installDone`, new). Both set `shop_install_done`.
- `#themeToggle` and `#themeIcon` are removed; the theme lives in the account sheet (§6.3). Remove their handlers.
- `#listSwitch` is always present now; when fewer than 2 lists it carries `aria-disabled="true"` and does nothing on click.

---

## 5. CSS — nav bar, hero, meta, nudge, pill

```css
/* ---------- shell ---------- */
.app { min-height: 100dvh; }
.wrap { max-width: 640px; margin: 0 auto; padding: 0 var(--gutter) calc(120px + env(safe-area-inset-bottom, 0px)); }

/* ---------- nav bar ---------- */
.nav {
  position: sticky; top: 0; z-index: 50;
  padding-top: env(safe-area-inset-top, 0px);
}
.nav-material {
  position: absolute; inset: 0;
  background: var(--material-bar);
  -webkit-backdrop-filter: var(--material-blur);
  backdrop-filter: var(--material-blur);
  opacity: 0;                                  /* transparent at scroll top (iOS large-title behavior) */
  transition: opacity var(--dur-ui) var(--ease-out);
}
.nav[data-scrolled="true"] .nav-material { opacity: 1; }

.nav-inner {
  position: relative;                           /* above the material */
  max-width: 640px; margin: 0 auto;
  height: var(--nav-h);
  padding: 0 calc(var(--gutter) - 6px);         /* 10px: icon hit-areas extend to the 16px gutter visually */
  display: flex; align-items: center; justify-content: space-between; gap: 8px;
}
.nav-actions { display: flex; align-items: center; gap: 2px; }

/* compact title: absolutely centered so the side controls never push it off-center */
.nav-title {
  position: absolute; inset-inline: 96px; top: 0; height: var(--nav-h);
  display: flex; flex-direction: column; align-items: center; justify-content: center;
  text-align: center; pointer-events: none;
  opacity: 0; transform: translateY(6px);
  transition: opacity var(--dur-ui) var(--ease-out), transform var(--dur-ui) var(--ease-out);
}
.nav[data-collapsed="true"] .nav-title { opacity: 1; transform: none; }
.nav-title-main { font-size: 16px; line-height: 20px; font-weight: 650; letter-spacing: -0.005em; color: var(--ink);
  max-width: 100%; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.nav-title-sub  { font-size: 11.5px; line-height: 14px; font-weight: 500; color: var(--muted); font-variant-numeric: tabular-nums; }

/* progress line (bottom edge of the bar). Track only visible once scrolled. */
.nav-progress {
  position: absolute; inset-inline: 0; bottom: -1px; height: 2px;
  background: var(--hairline);
  opacity: 0; transition: opacity var(--dur-ui) var(--ease-out);
}
.nav[data-scrolled="true"] .nav-progress { opacity: 1; }
.nav-progress-fill {
  height: 100%; width: 100%;
  background: var(--accent);
  transform-origin: right center;               /* RTL: fills from the start (right) edge */
  transform: scaleX(var(--p, 0));
  transition: transform 320ms var(--ease-out);
}
/* when a list is complete the line stays full and green; no pulse, no extra effect (the celebration spec owns the moment) */

/* ---------- nav controls ---------- */
.nav-icon, .nav-avatar, .nav-text {
  -webkit-appearance: none; appearance: none; border: 0; background: transparent; color: inherit; font: inherit;
  min-width: var(--hit); height: var(--hit); padding: 0;
  display: inline-flex; align-items: center; justify-content: center;
  border-radius: 999px; cursor: pointer;
  touch-action: manipulation; user-select: none; -webkit-user-select: none; -webkit-touch-callout: none;
  transition: transform var(--dur-press) var(--ease-out), opacity var(--dur-press) var(--ease-out), background-color var(--dur-fast) ease;
}
.nav-icon .i { width: 22px; height: 22px; color: var(--accent-ink); }
.nav-icon::before {                               /* 32px visible chip inside a 44px target */
  content: ""; position: absolute; width: 32px; height: 32px; border-radius: 50%;
  background: var(--fill-quiet); z-index: -1;
}
.nav-icon { position: relative; isolation: isolate; }
.nav-icon:active { transform: scale(0.92); }

.nav-text { padding: 0 8px; font-size: 17px; line-height: 22px; font-weight: 500; color: var(--accent-ink); }
.nav-text[aria-pressed="true"] { font-weight: 650; }   /* "סיום" */
.nav-text:active { opacity: 0.45; transition-duration: 0ms; }   /* iOS text buttons dim on press, instantly */

.avatar {
  width: 32px; height: 32px; border-radius: 50%;
  display: inline-flex; align-items: center; justify-content: center;
  background: var(--accent); color: #fff;
  font-size: 15px; font-weight: 700; line-height: 1;
}
.nav-avatar:active { transform: scale(0.92); }

@media (hover: hover) and (pointer: fine) {
  .nav-icon:hover::before { background: var(--fill-press); }
  .nav-text:hover { opacity: 0.75; }
}
.nav-icon:focus-visible, .nav-avatar:focus-visible, .nav-text:focus-visible,
.title-btn:focus-visible, .facepile:focus-visible, .invite-pill:focus-visible {
  outline: 2px solid var(--accent); outline-offset: 2px;
}
.nav-icon:disabled, .nav-text:disabled { opacity: 0.35; pointer-events: none; }

/* ---------- hero (large title) ---------- */
.hero { padding: 2px 0 12px; position: relative; }
.hero-title { margin: 0; }
.title-btn {
  -webkit-appearance: none; appearance: none; border: 0; background: none; padding: 0; margin: 0;
  font: inherit; color: var(--ink); text-align: start; cursor: pointer;
  display: inline-flex; align-items: center; gap: 4px; max-width: 100%;
  font-size: clamp(28px, 8.2vw, 34px); line-height: 1.15; font-weight: 800; letter-spacing: -0.01em;
  min-height: var(--hit);
  touch-action: manipulation; user-select: none; -webkit-user-select: none;
  transition: opacity var(--dur-press) var(--ease-out);
}
#listTitle { overflow: hidden; display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; }  /* long names: 2 lines max */
.title-chev { width: 22px; height: 22px; color: var(--muted); flex-shrink: 0; margin-top: 4px; }
.title-btn[aria-disabled="true"] { cursor: default; }
.title-btn[aria-disabled="true"] .title-chev { display: none; }
.title-btn:not([aria-disabled="true"]):active { opacity: 0.55; transition-duration: 0ms; }

.hero-meta {
  display: flex; align-items: center; gap: 8px;
  min-height: 32px; margin-top: 2px;
  font-size: 14px; line-height: 20px; font-weight: 500; color: var(--muted);
}
.progress { font-variant-numeric: tabular-nums; flex: 1; min-width: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.hero-sentinel { height: 1px; margin-top: -1px; pointer-events: none; }  /* sits exactly under the title's last line, adds no height */

/* live indicator */
.live { display: inline-flex; align-items: center; gap: 6px; flex-shrink: 0; }
.live .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--muted); transition: background-color 300ms ease; }
.live[data-state="on"] .dot { background: var(--accent); }
.live[data-state="retry"] .dot { background: var(--warn); animation: livePulse 1.2s ease-in-out infinite; }
.live[data-state="offline"] .dot { background: var(--danger-ink); }
.live[data-state="on"] .live-text,
.live[data-state="connecting"] .live-text { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; } /* sr-only */
.live[data-state="retry"] .live-text { color: var(--warn); }
.live[data-state="offline"] .live-text { color: var(--danger-ink); }
@keyframes livePulse { 50% { opacity: 0.35; } }

/* facepile */
.facepile {
  -webkit-appearance: none; appearance: none; border: 0; background: none; padding: 0 2px; font: inherit; cursor: pointer;
  display: inline-flex; align-items: center; flex-direction: row;   /* RTL: first face is rightmost */
  min-height: var(--hit); flex-shrink: 0;
  touch-action: manipulation; user-select: none; -webkit-user-select: none;
  transition: transform var(--dur-press) var(--ease-out);
}
.facepile:active { transform: scale(0.95); }
.face, .face-more {
  width: 28px; height: 28px; border-radius: 50%;
  display: inline-flex; align-items: center; justify-content: center;
  font-size: 12.5px; font-weight: 700; line-height: 1;
  box-shadow: 0 0 0 2px var(--bg);           /* ring separates overlapping faces */
}
.face + .face, .face + .face-more { margin-inline-start: -8px; }
.face[data-g="m"] { background: #dbe8f8; color: #2a5f9e; }
.face[data-g="f"] { background: #fbe1ec; color: #a8436c; }
html[data-theme="dark"] .face[data-g="m"] { background: #22344a; color: #9cc4f2; }
html[data-theme="dark"] .face[data-g="f"] { background: #47263a; color: #f2a9c6; }
.face-more { background: var(--fill-quiet); color: var(--muted); font-size: 11.5px; }
.face.is-new { animation: faceIn 260ms var(--ease-out) both; }   /* member joined live */
@keyframes faceIn { from { opacity: 0; transform: scale(0.9); } }

.invite-pill {
  -webkit-appearance: none; appearance: none; border: 0; font: inherit; cursor: pointer;
  display: inline-flex; align-items: center; gap: 6px; flex-shrink: 0;
  height: 32px; padding: 0 12px; border-radius: 999px;
  background: color-mix(in srgb, var(--accent) 14%, transparent); color: var(--accent-ink);
  font-size: 14px; font-weight: 600;
  touch-action: manipulation; user-select: none; -webkit-user-select: none;
  transition: transform var(--dur-press) var(--ease-out);
  position: relative;
}
.invite-pill::after { content: ""; position: absolute; inset: -6px 0; }  /* 44px hit height */
.invite-pill .i { width: 18px; height: 18px; }
.invite-pill:active { transform: scale(0.96); }

/* ---------- install nudge ---------- */
.install-nudge {
  display: flex; align-items: center; gap: 10px;
  min-height: 56px; margin: 0 0 12px;
  padding-block: 6px; padding-inline: 14px 4px;     /* start (right) 14px, end (left) 4px so the ✕ hit-area reaches the edge */
  background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius-group);
  font-size: 15px; line-height: 20px;
}
.install-nudge[hidden] { display: none; }
.install-nudge > .i { width: 22px; height: 22px; color: var(--accent-ink); flex-shrink: 0; }
.install-nudge-text { flex: 1; min-width: 0; }
.nudge-how { border: 0; background: none; font: inherit; font-weight: 600; color: var(--accent-ink); min-height: var(--hit); padding: 0 8px; cursor: pointer; }
.nudge-how:active { opacity: 0.45; }
.nudge-x { border: 0; background: none; color: var(--muted); width: var(--hit); height: var(--hit); display: inline-flex; align-items: center; justify-content: center; cursor: pointer; border-radius: 50%; }
.nudge-x .i { width: 18px; height: 18px; }
.nudge-x:active { background: var(--fill-press); }

/* ---------- connection pill (floats under the bar) ---------- */
.conn-pill {
  position: fixed; z-index: 60;
  top: calc(env(safe-area-inset-top, 0px) + var(--nav-h) + 8px);
  left: 50%; transform: translate(-50%, 0);
  display: inline-flex; align-items: center; gap: 8px;
  max-width: calc(100vw - 32px);
  padding: 8px 14px; border-radius: 999px;
  background: var(--material-sheet); -webkit-backdrop-filter: var(--material-blur); backdrop-filter: var(--material-blur);
  box-shadow: 0 4px 16px rgba(0,0,0,.12), 0 0 0 0.5px var(--hairline);
  font-size: 14px; line-height: 18px; font-weight: 500; color: var(--ink);
  transition: opacity var(--dur-ui) var(--ease-out), transform var(--dur-ui) var(--ease-out);
  @starting-style { opacity: 0; transform: translate(-50%, -8px); }
}
.conn-pill[hidden] { display: none; }
.conn-pill-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--danger-ink); flex-shrink: 0; }
.conn-pill[data-state="retry"] .conn-pill-dot { background: var(--warn); }

/* ---------- edit mode tint ---------- */
.app.is-editing .hero-meta .progress { color: var(--accent-ink); }   /* the meta text becomes the mode hint (§7.6) */
```

The `.nav-material` blur is on its own layer and only its `opacity` animates; `backdrop-filter` itself never animates (cost). The large title is never animated: it scrolls with the page 1:1 under the finger, which is the behavior users expect from iOS; only the compact title fades in.

---

## 6. Sheets (actions, account, people, lists)

All four use one sheet component. If the modals/sheets spec defines `.sheet`, use it and only take the *content* below. The fallback component:

```html
<div class="sheet-layer" id="actionsSheet" hidden>
  <div class="sheet-scrim" data-close></div>
  <div class="sheet" role="dialog" aria-modal="true" aria-labelledby="actionsTitle" tabindex="-1">
    <div class="sheet-grabber" aria-hidden="true"></div>
    <h2 class="sheet-title" id="actionsTitle">…</h2>
    … content …
    <button type="button" class="sheet-cancel" data-close>סגירה</button>
  </div>
</div>
```

```css
.sheet-layer { position: fixed; inset: 0; z-index: 100; }
.sheet-layer[hidden] { display: none; }
.sheet-scrim { position: absolute; inset: 0; background: var(--scrim); opacity: 0; transition: opacity var(--dur-sheet-out) ease; }
.sheet {
  position: absolute; inset-inline: 0; bottom: 0; margin: 0 auto; max-width: 640px;
  max-height: calc(100dvh - env(safe-area-inset-top, 0px) - 24px); overflow-y: auto; overscroll-behavior: contain;
  padding: 6px var(--gutter) calc(12px + env(safe-area-inset-bottom, 0px));
  background: var(--bg);
  border-radius: var(--radius-sheet) var(--radius-sheet) 0 0;
  box-shadow: 0 -8px 40px rgba(0,0,0,.18);
  transform: translateY(100%);
  transition: transform var(--dur-sheet-out) var(--ease-drawer);
  outline: none;
}
.sheet-layer.open .sheet-scrim { opacity: 1; transition-duration: var(--dur-sheet-in); }
.sheet-layer.open .sheet { transform: translateY(0); transition-duration: var(--dur-sheet-in); }
.sheet.dragging { transition: none; }

.sheet-grabber { width: 36px; height: 5px; border-radius: 3px; background: var(--hairline); margin: 0 auto 10px; touch-action: none; }
.sheet-title { margin: 4px 4px 10px; font-size: 13px; line-height: 18px; font-weight: 600; letter-spacing: .02em; color: var(--muted); text-align: center; }

/* tiles: 3 primary actions */
.tiles { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin-bottom: 12px; }
.tile {
  -webkit-appearance: none; appearance: none; border: 0; font: inherit; cursor: pointer;
  display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 6px;
  min-height: 76px; padding: 10px 6px; border-radius: var(--radius-group);
  background: var(--surface); color: var(--ink);
  font-size: 13px; line-height: 16px; font-weight: 500; text-align: center;
  touch-action: manipulation; user-select: none; -webkit-user-select: none;
  transition: transform var(--dur-press) var(--ease-out), background-color var(--dur-fast) ease;
}
.tile .i { width: 26px; height: 26px; color: var(--accent-ink); }
.tile:active { transform: scale(0.96); background: color-mix(in srgb, var(--surface) 92%, var(--ink)); }

/* inset grouped rows */
.group { background: var(--surface); border-radius: var(--radius-group); overflow: hidden; margin-bottom: 12px; }
.row {
  -webkit-appearance: none; appearance: none; border: 0; background: none; font: inherit; color: var(--ink); cursor: pointer;
  width: 100%; min-height: 50px; padding: 0 14px;
  display: flex; align-items: center; gap: 12px; text-align: start;
  font-size: 17px; line-height: 22px;
  position: relative;
  touch-action: manipulation; user-select: none; -webkit-user-select: none;
  transition: background-color 150ms ease;
}
.row + .row::before { content: ""; position: absolute; top: 0; inset-inline: 50px 0; height: 0.5px; background: var(--hairline); } /* inset separator, starts after the icon */
.row:active { background: var(--fill-press); transition-duration: 0ms; }  /* highlight lands on touch-down */
.row > .i { width: 22px; height: 22px; color: var(--accent-ink); flex-shrink: 0; }
.row-label { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.row-value { color: var(--muted); font-variant-numeric: tabular-nums; font-size: 16px; }
.row-chev { width: 16px; height: 16px; color: var(--muted); opacity: .7; flex-shrink: 0; }
.row.danger, .row.danger > .i { color: var(--danger-ink); }
.row[hidden] { display: none; }
.row:disabled { opacity: .4; pointer-events: none; }
@media (hover: hover) and (pointer: fine) { .row:hover { background: var(--fill-press); } }

.sheet-cancel {
  -webkit-appearance: none; appearance: none; border: 0; font: inherit; cursor: pointer;
  width: 100%; min-height: 52px; border-radius: var(--radius-group);
  background: var(--surface); color: var(--accent-ink); font-size: 17px; font-weight: 650;
  transition: transform var(--dur-press) var(--ease-out);
}
.sheet-cancel:active { transform: scale(0.98); }

/* segmented control (theme) */
.seg { display: grid; grid-template-columns: repeat(3, 1fr); padding: 2px; border-radius: 9px; background: var(--fill-quiet); position: relative; min-width: 210px; }
.seg button {
  -webkit-appearance: none; appearance: none; border: 0; background: none; font: inherit; cursor: pointer;
  height: 32px; border-radius: 7px; font-size: 13.5px; font-weight: 500; color: var(--ink); position: relative; z-index: 1;
  touch-action: manipulation; user-select: none; -webkit-user-select: none;
}
.seg button[aria-checked="true"] { font-weight: 650; }
.seg-thumb {
  position: absolute; top: 2px; bottom: 2px; width: calc((100% - 4px) / 3); inset-inline-start: 2px;
  border-radius: 7px; background: var(--surface); box-shadow: 0 2px 6px rgba(0,0,0,.12), 0 0 0 .5px rgba(0,0,0,.04);
  transform: translateX(calc(var(--i, 0) * -100%));   /* RTL: index 0 is rightmost, moves left */
  transition: transform 240ms var(--ease-drawer);
}

/* desktop / precise pointer: actions + account become anchored popovers */
@media (min-width: 768px) and (hover: hover) and (pointer: fine) {
  .sheet-layer[data-anchor] .sheet-scrim { background: transparent; }
  .sheet-layer[data-anchor] .sheet {
    position: fixed; bottom: auto; inset-inline: auto; width: 300px; max-height: 70vh;
    top: var(--pop-top); left: var(--pop-left);
    border-radius: 14px; box-shadow: 0 12px 40px rgba(0,0,0,.18), 0 0 0 .5px var(--hairline);
    transform-origin: var(--pop-origin, top left);
    transform: scale(0.96); opacity: 0;
    transition: transform var(--dur-fast) var(--ease-out), opacity var(--dur-fast) var(--ease-out);
  }
  .sheet-layer[data-anchor].open .sheet { transform: none; opacity: 1; }
  .sheet-layer[data-anchor] .sheet-grabber, .sheet-layer[data-anchor] .sheet-cancel { display: none; }
}
```

### 6.1 Sheet behavior

- **Open:** remove `hidden`, read `sheet.offsetHeight` (force style flush), add `.open`; set `inert` on `#app`; focus the sheet's first control (not the scrim). Remember the trigger.
- **Close:** remove `.open`; on the sheet's `transitionend` for `transform` (or after 260ms as a fallback), set `hidden`; remove `inert`; return focus to the trigger. Because both directions are CSS transitions, tapping ⋯ twice quickly reverses mid-flight from the current position (interruptible), never jumps.
- **Close triggers:** tap on scrim, any `[data-close]`, Escape, browser Back (push a `history.state = {sheet:id}` entry on open; `popstate` closes — so Android Back and the iOS swipe-back gesture close the sheet instead of leaving the app), and drag-down.
- **Drag-to-dismiss** (pointer events on `.sheet-grabber` and on the sheet when `sheet.scrollTop === 0`):
  - `setPointerCapture`; ignore extra pointers once dragging; start tracking after 8px of vertical movement.
  - Add `.dragging`; set `sheet.style.transform = translateY(${dy}px)` directly (not via a CSS variable). Upward drag rubber-bands: `dy = -rubber(-raw, sheetHeight)` with `rubber(x,d)= (x*d*0.55)/(d+0.55*x)`.
  - Release: velocity = distance / ms over the last ~80ms of moves. Dismiss if `dy > 0.3 * sheetHeight` **or** `velocity > 0.11 px/ms` downward. Otherwise snap back. Remove `.dragging`, clear the inline transform, and let the CSS transition finish (from the current position).
- **Selecting a row** closes the sheet first and then runs the action on the next frame (`requestAnimationFrame`) — so an action that opens another modal (confirm, paste, share) never stacks two layers. Exception: the theme segmented control applies immediately and keeps the sheet open.
- **Desktop popover:** set `data-anchor` on the layer; compute `--pop-top = rect.bottom + 6px`; in RTL the ⋯ button is on the left, so `--pop-left = rect.left`, `--pop-origin = top left`; the account button is on the right, so `--pop-left = rect.right - 300px`, `--pop-origin = top right`. Popovers scale from their trigger; mobile sheets come from the bottom (modal, not anchored).

### 6.2 Actions sheet "⋯" (`#actionsSheet`) — this list

```html
<h2 class="sheet-title" id="actionsTitle">הרשימה של יעל</h2>   <!-- current list title; "רשימת קניות" if only one list -->

<div class="tiles">
  <button type="button" class="tile" id="shareBtn"><svg class="i"><use href="#i-invite"/></svg><span>הזמנה לרשימה</span></button>
  <button type="button" class="tile" id="pasteBtn"><svg class="i"><use href="#i-paste"/></svg><span>הדבקת רשימה</span></button>
  <button type="button" class="tile" id="addCatBtn"><svg class="i"><use href="#i-cat-add"/></svg><span>קטגוריה חדשה</span></button>
</div>

<div class="group">
  <button type="button" class="row" id="menuMembers">
    <svg class="i"><use href="#i-people"/></svg><span class="row-label">משתתפים</span>
    <span class="row-value" id="menuMembersCount">3</span><svg class="row-chev"><use href="#i-chev-fwd"/></svg>
  </button>
  <button type="button" class="row" id="menuLists" hidden>
    <svg class="i"><use href="#i-lists"/></svg><span class="row-label">הרשימות שלי</span>
    <span class="row-value" id="menuListsCount">2</span><svg class="row-chev"><use href="#i-chev-fwd"/></svg>
  </button>
</div>

<div class="group">
  <button type="button" class="row danger" id="clearDoneBtn" hidden>
    <svg class="i"><use href="#i-cart-x"/></svg><span class="row-label">מחיקת הפריטים שבעגלה</span><span class="row-value" id="clearDoneCount">5</span>
  </button>
  <button type="button" class="row danger" id="resetBtn">
    <svg class="i"><use href="#i-empty"/></svg><span class="row-label">ריקון הרשימה</span>
  </button>
  <button type="button" class="row danger" id="menuLeave">
    <svg class="i"><use href="#i-door"/></svg><span class="row-label">עזיבת הרשימה</span>   <!-- owner: i-trash + "מחיקת הרשימה" -->
  </button>
</div>

<button type="button" class="sheet-cancel" data-close>סגירה</button>
```

Visibility rules (computed in `render()` and when the sheet opens):

| Row | Shown when | Disabled when |
|---|---|---|
| הזמנה לרשימה | always | `currentListId` unknown (still loading) |
| הדבקת רשימה, קטגוריה חדשה | always | offline (`live` state ≠ on) |
| משתתפים | always; value = member count | — |
| הרשימות שלי | `myLists.length ≥ 2` | — |
| מחיקת הפריטים שבעגלה | `done > 0` (any mode, not only edit) | offline |
| ריקון הרשימה | `total > 0` | offline |
| עזיבת / מחיקת הרשימה | `currentListOwner` known. Owner → "מחיקת הרשימה" + `i-trash`; member → "עזיבת הרשימה" + `i-door` | offline |

Offline-disabled rows show the row at 40% and the sheet title gets a second muted line: "אין חיבור, אפשר רק לצפות" so the user knows *why*.

Handlers: `shareBtn`, `pasteBtn`, `addCatBtn`, `clearDoneBtn`, `resetBtn` keep their existing handlers (wrapped in "close sheet, then run"). `menuMembers` → same function as `membersBtn`. `menuLists` → same as `listSwitch`. `menuLeave` → same as `leaveListBtn`.

### 6.3 Account sheet (`#accountSheet`) — me

```html
<div class="account-head">
  <span class="avatar avatar-lg" aria-hidden="true">ד</span>       <!-- 56px, 24px letter -->
  <div>
    <div class="account-name" id="accountName">דנה בדיקה</div>       <!-- 20px / 700 -->
    <div class="account-phone" id="accountPhone" dir="ltr">059-123-4567</div>   <!-- 14px muted; dir=ltr keeps digit order -->
  </div>
</div>

<div class="group">
  <div class="row row-static">
    <span class="row-label">מראה</span>
    <div class="seg" role="radiogroup" aria-label="מראה" id="themeSeg">
      <span class="seg-thumb" aria-hidden="true"></span>
      <button type="button" role="radio" data-theme-val="auto"  aria-checked="true">אוטומטי</button>
      <button type="button" role="radio" data-theme-val="light" aria-checked="false">בהיר</button>
      <button type="button" role="radio" data-theme-val="dark"  aria-checked="false">כהה</button>
    </div>
  </div>
  <button type="button" class="row" id="installBtn">
    <svg class="i"><use href="#i-home-add"/></svg><span class="row-label">הוספה למסך הבית</span><svg class="row-chev"><use href="#i-chev-fwd"/></svg>
  </button>
</div>

<div class="group">
  <button type="button" class="row danger" id="logoutBtn">
    <svg class="i"><use href="#i-logout"/></svg><span class="row-label">התנתקות</span>
  </button>
</div>
<button type="button" class="sheet-cancel" data-close>סגירה</button>
```

```css
.account-head { display: flex; align-items: center; gap: 14px; padding: 6px 4px 16px; }
.avatar-lg { width: 56px; height: 56px; font-size: 24px; }
.account-name { font-size: 20px; line-height: 25px; font-weight: 700; color: var(--ink); }
.account-phone { font-size: 14px; color: var(--muted); text-align: end; font-variant-numeric: tabular-nums; }
.row-static { cursor: default; } .row-static:active { background: none; }
```

- `installBtn` hidden when `matchMedia('(display-mode: standalone)').matches` or `navigator.standalone`.
- `logoutBtn` now confirms first (askConfirm), then runs the existing logout handler unchanged.
- Theme segmented control: see §7.4.

### 6.4 People sheet (restyled `#membersModal`)

Keeps the id and `renderMembers()` logic; only the chrome changes to the sheet component.

```
משתתפים ברשימה                                  ← sheet title
┌ [הזמנה לרשימה]  (full-width primary button, i-invite, opens share) ┐
┌ (ד) דנה בדיקה · זו את                        👑 ┐   ← group of rows, 56px each:
│ (י) יוסי כהן                                    │     28px face (gender colors), name 17px,
│ (מ) מיכל לוי                                    │     "· זה אתה/זו את" 14px muted, crown = 13px muted "בעלים"
└────────────────────────────────────────────────┘
┌ 🚪 עזיבת הרשימה  /  🗑️ מחיקת הרשימה (danger row) ┐   ← existing #leaveListBtn
[סגירה]
```

Replace the ♂/♀ glyphs and 👑 emoji with the gender-colored initial face and a text label "בעלים" / "בעלת הרשימה" (by owner gender) in muted 13px. The invite button id is `peopleInvite` and calls the share handler.

### 6.5 Lists sheet (restyled `#listsModal`)

Same component; each list is a `.row` (64px, two lines): title 17px, meta 13px muted "4/12 · 3 משתתפים". Current list has `i-check` in `--accent-ink` at the end instead of bold green text. `👑` becomes a muted "שלי" tag after the title.

---

## 7. Behavior

### 7.1 Scroll states (no scroll listeners)

```js
const nav = document.getElementById('nav');
const navH = () => nav.getBoundingClientRect().height;   // includes safe-area top
// 1) material appears as soon as any content is under the bar
const topSentinel = document.createElement('div');
topSentinel.style.cssText = 'position:absolute;top:0;height:1px;width:1px';
document.getElementById('main').prepend(topSentinel);
let ioTop, ioHero;
function observeNav() {
  ioTop && ioTop.disconnect(); ioHero && ioHero.disconnect();
  const m = `-${Math.round(navH())}px 0px 0px 0px`;
  ioTop = new IntersectionObserver(([e]) => { nav.dataset.scrolled = String(!e.isIntersecting); }, { rootMargin: m });
  ioTop.observe(topSentinel);
  // 2) compact title appears once the large title is under the bar
  ioHero = new IntersectionObserver(([e]) => { nav.dataset.collapsed = String(!e.isIntersecting && e.boundingClientRect.top < navH()); }, { rootMargin: m });
  ioHero.observe(document.getElementById('heroSentinel'));
}
observeNav();
addEventListener('resize', observeNav, { passive: true });   // safe-area / rotation changes nav height
```

`aria-hidden` on `#navTitle` stays true (the h1 is the accessible heading); screen readers are unaffected by the collapse.

### 7.2 Header data (called from `render()`)

```js
function renderHeader(total, done) {
  const cur = myLists.find(l => l.id === currentListId);
  const multi = myLists.length >= 2 && !!cur;
  const title = multi ? cur.title : 'רשימת קניות';
  listTitle.textContent = title; navTitleMain.textContent = title; actionsTitle.textContent = title;
  listSwitch.setAttribute('aria-disabled', String(!multi));
  menuLists.hidden = !multi; menuListsCount.textContent = myLists.length;

  progress.textContent = !loaded ? 'טוען את הרשימה…'
    : total === 0 ? 'אין עדיין מוצרים'
    : done === total ? 'הכול בעגלה'
    : `${done} מתוך ${total} בעגלה`;
  navTitleSub.textContent = total ? `${done} מתוך ${total}` : '';
  progressFill.style.setProperty('--p', total ? (done / total).toFixed(4) : 0);
  // edit mode replaces the meta text (see 7.6)

  // avatar
  userName.textContent = firstLetter(currentUser);    // Array.from(name.trim())[0] || phone.slice(-2)
  // people
  renderFacepile();
  // actions sheet rows
  clearDoneBtn.hidden = !(done > 0); clearDoneCount.textContent = done;
  resetBtn.hidden = !(total > 0);
}
```

`renderListSwitch()` becomes a call to `renderHeader()` (same inputs). The old `b.style.display` logic is removed. Set `loaded = true` on the first `init`/`state` message or when the offline cache is shown.

**Facepile** (`renderFacepile`): members = `listMembers` (fallback: me). If `members.length <= 1` → hide `#membersBtn`, show `#invitePill`. Else show up to 3 faces in this order: me first, then owner, then others; if more than 3, the third slot is `.face-more` "+N" where N = members − 2. Face content = first letter of the first name, `data-g` = gender. `aria-label`: `${n} משתתפים ברשימה` (n=2: "שני משתתפים ברשימה"). On `member_joined`, re-render and add `.is-new` to the new face only.

### 7.3 Connection state → `#live[data-state]` and `#connPill`

| State | When | Dot | Meta text | Pill |
|---|---|---|---|---|
| `connecting` | page load until first `init` | gray | sr-only "מתחבר…" | none for the first 1500ms; then same as `retry` |
| `on` | `init` received | green | sr-only "מחובר, השינויים מתעדכנים אצל כולם" | hidden |
| `retry` | socket closed, reconnect scheduled | amber, slow pulse | "מתחבר מחדש…" | after 3s in this state: "מתחבר מחדש…" |
| `offline` | `navigator.onLine === false`, or ≥3 failed reconnects, or app opened from cache | red | "אין חיבור" | "אין חיבור · מוצגת הרשימה השמורה" (stays until `on`) |
| `expired` (4001) | session revoked | red | "נותקת" | existing toast + redirect, no pill |

On return to `on` after `retry`/`offline`: pill text switches to "מחובר שוב ✓" (dot green) for 1500ms, then hides. Replace the three `liveText.textContent = …` / `live.classList` lines in `connect()` with `setConn(state)`; keep the `.on` class as an alias so any other code checking it still works.

### 7.4 Theme (three-state)

- Storage stays `shop_theme`: `'light' | 'dark'` as before; **new** `'auto'` = remove the key. Old clients reading `'light'/'dark'` are unaffected.
- `resolved = saved === 'dark' || (!saved && matchMedia('(prefers-color-scheme: dark)').matches)`. Listen to the media query's `change` event while in auto.
- `applyTheme(resolved)` sets `html[data-theme]` and `themeColor.content = resolved ? '#121212' : '#f6f7f5'` (read from the computed `--bg` if the color spec changes it).
- Segmented thumb: `themeSeg.style.setProperty('--i', idx)` where idx 0=auto, 1=light, 2=dark.
- Switching light↔dark eases the brightness jump (Apple: avoid abrupt brightness changes): if `document.startViewTransition` exists and reduced motion is off, wrap `applyTheme` in it with `::view-transition-old(root), ::view-transition-new(root) { animation-duration: 250ms; animation-timing-function: ease; }`. Otherwise switch instantly.

### 7.5 Install nudge

- Shows under the same conditions as the old banner (`shouldShowInstallBanner()` unchanged: once after login, not standalone, not `shop_install_done`).
- `#ibDone` "איך?" → `buildInstallStep(); open installModal` (does not dismiss).
- `#ibClose` ✕ → `dismissInstallBanner()` (sets `shop_install_done`).
- Install modal gets a "כבר הוספתי" button (`#installDone`) → `dismissInstallBanner()` + close.
- Exit: the nudge fades out (`opacity` 160ms ease-out) and then `hidden`; the list moving up by 68px is not animated (one-time, user-initiated, and animating height would shift every row).

### 7.6 Edit mode in the header

- `editBtn.textContent = editing ? 'סיום' : 'עריכה'`; `aria-pressed = editing`; `.app.is-editing` toggled. Remove the old emoji labels.
- While editing, the meta progress text reads **"מצב עריכה"** in `--accent-ink`, and the live dot stays. The progress line on the bar is unchanged.
- The ⋯ sheet works the same in both modes (no mode-only actions any more).
- Escape key while editing and no sheet open = "סיום".

### 7.7 Keyboard and focus

- Order: account → edit → ⋯ → title (if switchable) → facepile/invite → list.
- `Escape` closes the topmost sheet; focus returns to its trigger.
- Sheets: focus trap inside `.sheet` while open (`inert` on `#app` does most of it).
- Shortcuts: none (do not add animated keyboard shortcuts).

---

## 8. State table

| Element | Default | Pressed (touch-down) | Hover (fine pointer only) | Focus-visible | Disabled | Loading | Empty | Error / offline |
|---|---|---|---|---|---|---|---|---|
| Nav bar | transparent, no line | — | — | — | — | title "רשימת קניות", meta "טוען את הרשימה…" | meta "אין עדיין מוצרים", progress line track only | material unchanged; pill below |
| Account button | green circle, white letter | scale .92, 100ms | — | 2px accent ring, 2px offset | — | letter "·" until user known | — | unchanged (account works offline: theme and logout local) |
| עריכה / סיום | accent-ink 17px | opacity .45, instant | opacity .75 | ring | 35% when no list loaded | disabled | enabled (edit mode lets you add categories) | enabled; per-item writes show the existing "אין חיבור" toast |
| ⋯ | 32px quiet chip, accent icon | scale .92 | chip darker | ring | — | enabled (sheet rows disable individually) | — | enabled; rows that write are disabled with reason |
| Large title | 32–34px / 800 | opacity .55 (only when switchable) | — | ring | not a button (<2 lists) | — | — | — |
| Facepile | ≤3 faces + "+N" | scale .95 | — | ring | — | hidden until members known | replaced by "הזמנה" pill | still opens (cached members) |
| הזמנה pill | tinted green pill | scale .96 | — | ring | — | hidden | — | disabled 40% with offline |
| Sheet row | surface | fill-press bg, instant | fill-press bg | ring inside (`outline-offset:-2px`) | 40%, no events | — | — | 40% + sheet subtitle "אין חיבור, אפשר רק לצפות" |
| Tile | surface | scale .96 + 8% ink | — | ring | 40% | — | — | 40% (share stays enabled if `currentListId` known: the link works without a socket) |

---

## 9. Motion summary

Frequency check first (Emil): the nav bar collapse happens many times per session, so it is a short fade, never a slide of the bar itself. Sheets open a few times per session: standard drawer motion. Nothing in the header animates on keyboard actions.

| What | Property | Duration | Easing | Notes |
|---|---|---|---|---|
| Button press (icon, avatar, facepile, tile) | transform scale .92–.96 | 100ms | `--ease-out` | on `:active` = touch-down |
| Text-button / row press | opacity .45 / background | 0ms in, 150ms out | ease | iOS behavior: instant highlight, soft release |
| Bar material appears | opacity of `.nav-material` | 220ms | `--ease-out` | backdrop-filter never animates |
| Compact title in/out | opacity + translateY(6px→0) | 220ms | `--ease-out` | interruptible transition |
| Progress line | transform scaleX | 320ms | `--ease-out` | origin right (RTL) |
| Sheet in | translateY(100%→0) + scrim opacity | 380ms | `--ease-drawer` | |
| Sheet out | same, reversed | 240ms | `--ease-drawer` | exit faster than enter |
| Sheet drag | inline transform 1:1 | — | — | velocity ≥0.11px/ms dismisses; rubber-band upward |
| Desktop popover | scale .96→1 + opacity | 160ms | `--ease-out` | `transform-origin` = trigger corner |
| Segmented thumb | translateX | 240ms | `--ease-drawer` | |
| Conn pill | opacity + translateY(-8px→0) | 220ms | `--ease-out` | `@starting-style` |
| New member face | opacity + scale .9→1 | 260ms | `--ease-out` | only the new face |
| Live dot retry | opacity 1↔.35 | 1.2s loop | ease-in-out | 8px element only |
| Theme switch | view-transition cross-fade | 250ms | ease | optional, progressive |

### Reduced motion, transparency, contrast

```css
@media (prefers-reduced-motion: reduce) {
  .nav-title { transform: none; transition: opacity 150ms ease; }
  .sheet, .sheet-layer.open .sheet { transition: opacity 200ms ease; transform: none; }
  .sheet-layer:not(.open) .sheet { opacity: 0; }
  .sheet-layer.open .sheet { opacity: 1; }
  .nav-progress-fill { transition: none; }
  .live[data-state="retry"] .dot { animation: none; }
  .face.is-new { animation: none; }
  .conn-pill { @starting-style { transform: translate(-50%, 0); } }
  .nav-icon:active, .nav-avatar:active, .facepile:active, .tile:active, .invite-pill:active, .sheet-cancel:active { transform: none; opacity: .6; }
  ::view-transition-old(root), ::view-transition-new(root) { animation: none; }
}
@media (prefers-reduced-transparency: reduce) {
  .nav-material { background: var(--bg); -webkit-backdrop-filter: none; backdrop-filter: none; }
  .conn-pill { background: var(--surface); -webkit-backdrop-filter: none; backdrop-filter: none; }
}
@media (prefers-contrast: more) {
  .nav[data-scrolled="true"] .nav-material { background: var(--bg); }
  .nav-progress { background: var(--muted); }
  .row + .row::before { background: var(--muted); }
  .nav-icon::before, .seg { box-shadow: inset 0 0 0 1px var(--muted); }
}
```

Drag-to-dismiss stays available under reduced motion (it is direct manipulation, not decoration); only the settle becomes an opacity fade.

---

## 10. RTL notes

- Use logical properties only (`inset-inline`, `margin-inline-start`, `padding-inline`, `text-align: start/end`). No `left/right` except the computed desktop popover position and the centered pill.
- Start edge (right) = account; end edge (left) = edit + ⋯. In RTL flex, DOM order = visual right→left, so the markup order in §4 is already correct.
- Directional icons: the row chevron `#i-chev-fwd` already points left (forward in RTL). The logout and door icons are not mirrored (they depict objects).
- Progress fills from the right: `transform-origin: right center`.
- Segmented control: index 0 ("אוטומטי") is rightmost; the thumb moves with `translateX(calc(var(--i) * -100%))`.
- Phone numbers: `dir="ltr"` inside the RTL row so "059-123-4567" reads correctly; numbers in Hebrew sentences ("4 מתוך 12") need no isolation.
- Facepile overlaps with `margin-inline-start: -8px`, so the first face (me) is rightmost and on top of reading order.
- The large title aligns to the right edge of the 16px gutter; the compact title is centered.

---

## 11. Microcopy (Hebrew)

Gender variants: `m` / `f` by `currentUser.gender` (the viewer) unless noted.

| Key | Text |
|---|---|
| Large title (1 list) | רשימת קניות |
| Large title (≥2 lists) | server `title` ("הרשימה שלי" / "הרשימה של יעל") |
| Meta: loading | טוען את הרשימה… |
| Meta: empty | אין עדיין מוצרים |
| Meta: progress | 4 מתוך 12 בעגלה |
| Meta: complete | הכול בעגלה |
| Meta: edit mode | מצב עריכה |
| Compact subtitle | 4 מתוך 12 |
| Edit button | עריכה / סיום |
| ⋯ aria-label | פעולות לרשימה |
| Account aria-label | החשבון שלי |
| Facepile aria-label | ‎{n} משתתפים ברשימה (n=2: שני משתתפים ברשימה) |
| Solo pill | הזמנה |
| Tiles | הזמנה לרשימה · הדבקת רשימה · קטגוריה חדשה |
| Rows | משתתפים · הרשימות שלי · מחיקת הפריטים שבעגלה · ריקון הרשימה · עזיבת הרשימה / מחיקת הרשימה |
| Sheet cancel | סגירה |
| Offline subtitle in ⋯ sheet | אין חיבור, אפשר רק לצפות |
| Account rows | מראה (אוטומטי · בהיר · כהה) · הוספה למסך הבית · התנתקות |
| Owner label (people sheet) | בעלים (owner m) / בעלת הרשימה (owner f) |
| You label | · זה אתה (m) / · זו את (f) |
| Live sr-only | מחובר, השינויים מתעדכנים אצל כולם |
| Retry | מתחבר מחדש… |
| Offline pill | אין חיבור · מוצגת הרשימה השמורה |
| Back online | מחובר שוב ✓ |
| Install nudge | להוסיף את הרשימה למסך הבית? · איך? · (✕ aria: לא עכשיו) |
| Install modal extra button | כבר הוספתי |
| Confirm logout: title | להתנתק מהמכשיר הזה? |
| Confirm logout: body | m: אפשר להתחבר שוב בכל רגע עם מספר הפלאפון שלך. / f: same text (neutral) |
| Confirm logout: OK | התנתקות |
| Confirm clear cart: title | למחוק את {n} הפריטים שבעגלה? (n=1: למחוק את הפריט שבעגלה?) |
| Confirm clear cart: body | הם יימחקו מהרשימה אצל כל המשתתפים. אפשר לבטל מיד אחרי. |
| Confirm clear cart: OK | מחיקה |
| Confirm reset: title | לרוקן את כל הרשימה? |
| Confirm reset: body | כל הקטגוריות והמוצרים יימחקו אצל כל המשתתפים. אפשר לבטל מיד אחרי. |
| Confirm reset: OK | ריקון |
| Undo toast labels (server `undoable`) | reset → הרשימה רוקנה · clearDone → הפריטים שבעגלה נמחקו (keep cat/item labels) |
| Long-title fallback | none; 2-line clamp on the large title, ellipsis in the compact title |

No exclamation marks in chrome; the celebration spec owns the excitement. No emoji in nav, sheets, or rows (icons are SVG); category emoji in the list are a different spec.

---

## 12. Edge cases checked against the layout

| Case | Behavior |
|---|---|
| List title "הרשימה של אביגיל-רחל בן-שושן" (≥30 chars) | large title wraps to 2 lines max with ellipsis; compact title ellipsis; ⋯ sheet title wraps |
| 40 members | facepile = 2 faces + "+38"; people sheet scrolls inside the sheet (`overscroll-behavior: contain`) |
| Name is a single emoji or Latin | `firstLetter` uses `Array.from` so emoji/surrogates are not split; Latin letters uppercase |
| User with no name (legacy phone-only) | avatar shows last 2 phone digits at 13px |
| 0 items | meta "אין עדיין מוצרים"; progress track hidden at top, track only when scrolled; clear/reset rows hidden |
| All items done | meta "הכול בעגלה", line full; ⋯ shows "מחיקת הפריטים שבעגלה {n}" |
| 999/1000 | tabular numbers; meta line ellipsizes before the facepile, never pushes it off-screen |
| Landscape phone (height 390) | collapse still works; sheets cap at `100dvh - 24px` and scroll |
| iPad / desktop ≥768 with mouse | 640px column, nav inner 640 centered, ⋯ and account open as anchored popovers |
| Opened offline from cache | state `offline`, pill visible, write rows disabled with reason, share tile still shows the link/QR if the QR image is cached (otherwise the share modal shows the link only) |
| Text size 200% (iOS Larger Text / browser zoom) | nav height stays 44px but texts may wrap: `.nav-title` hides itself when its scrollHeight exceeds 44px; large title clamps at 2 lines; rows grow (min-height, not height) |

---

## 13. Implementation checklist (for the developer)

1. Add the sprite, tokens (§2), meta tags (§3); move the top safe-area inset from `body` to `.nav` and `#loginScreen`.
2. Replace the `<header>`, `.toolbar`, and `#installBanner` markup with §4; wrap the rest of `#app` content in `<main class="wrap" id="main">`.
3. Add CSS §5 + §6 + §9; delete the old `.toolbar`, `.user-chip`, `.theme-toggle`, `.list-switch`, `.install-banner*` rules and the old `header`/`h1` rules.
4. Build `openSheet(id, trigger)` / `closeSheet()` once (§6.1); move `listsModal` and `membersModal` onto it (ids unchanged).
5. `render()`: call `renderHeader(total, done)`; delete the `clearDoneBtn/pasteBtn/resetBtn.style.display` lines and the emoji `editBtn.textContent`.
6. `connect()`: replace live/liveText writes with `setConn(state)` (§7.3).
7. Theme: three-state segmented control (§7.4); delete the `themeToggle` handler; theme-color = page background.
8. Logout: confirm first. Install: "איך?" / ✕ / "כבר הוספתי" (§7.5).
9. IntersectionObserver collapse (§7.1).
10. Verify on a real phone: notch/Dynamic Island padding, status bar color in both themes (browser and installed PWA), sheet drag on iOS Safari, no tap highlight, no sticky hover, title collapse while flicking fast. Chrome emulation does not reproduce these.

Acceptance: at 390×844 with 6 items, normal mode, no nudge, the header chrome (safe area 47 + bar 44 + hero ≈ 92) ends ≤ 185px from the viewport top, so the first list row starts there unless the composer spec places the add field above the list (recommended: bottom-anchored composer in the thumb zone; if it sits on top, its height is added on top of this budget); every action in the §1 table is reachable in ≤ 2 taps; Lighthouse/axe show no contrast failures on header text; `tests/api.test.js` untouched and passing (this facet is client-only).
