/* =====================================================================
   רשימת קניות · v3 app script (vanilla, no build step)
   Spec: design/DESIGN.md. Loaded as a plain script after category-data.js + categories.js.
   Sections: core · theme · layout · state · api · Sheet · dialogs · toast · connection · render ·
             toggle · edit tools · add bar · paste · share · people/lists · done/celebration ·
             merge · install · login/boot
   Cart, dwell/departure FLIP, add-bar suggestions and the re-sort card: V9.
   ===================================================================== */
'use strict';

/* ================= core ================= */
const byId = (id) => document.getElementById(id);
const html = document.documentElement;
const store = {
  get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch (e) {} },
  del(k) { try { localStorage.removeItem(k); } catch (e) {} },
  json(k, def) { try { const v = JSON.parse(localStorage.getItem(k) || 'null'); return v == null ? def : v; } catch (e) { return def; } },
  setJson(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} },
};
function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])); }
function icon(id, cls) { return `<svg class="icon${cls ? ' ' + cls : ''}" aria-hidden="true"><use href="#${id}"/></svg>`; }
const CAT = window.ShopCategories || null;
if (!CAT) console.warn('ShopCategories missing: aisle classification disabled');

const REDUCED_MQ = window.matchMedia ? matchMedia('(prefers-reduced-motion: reduce)') : null;
let reduced = !!(REDUCED_MQ && REDUCED_MQ.matches);
if (REDUCED_MQ && REDUCED_MQ.addEventListener) REDUCED_MQ.addEventListener('change', e => { reduced = e.matches; });

const HAPTIC = { check: 10, uncheck: 6, add: 8, step: 5, sheetDismiss: 8, qr: 8, error: [30, 40, 30], allDone: [12, 60, 18] };
function haptic(kind) { try { if (navigator.vibrate) navigator.vibrate(HAPTIC[kind] || 0); } catch (e) {} }

let announceTimer = 0;
function announce(text) {
  const el = byId('srLive');
  el.textContent = '';
  clearTimeout(announceTimer);
  announceTimer = setTimeout(() => { el.textContent = text; }, 60);
}
document.addEventListener('touchstart', () => {}, { passive: true }); // :active on iOS

function firstName(n) { return String(n || '').trim().split(/\s+/)[0] || ''; }
function myGender() { return (currentUser && currentUser.gender) === 'f' ? 'f' : 'm'; }
function g(m, f) { return myGender() === 'f' ? f : m; }
function gOf(gender, m, f) { return gender === 'f' ? f : m; }
function joinNames(names) {
  const n = names.filter(Boolean);
  if (n.length <= 1) return n[0] || '';
  return n.slice(0, -1).join(', ') + ' ו' + n[n.length - 1];
}
function countItems(n) { return n === 1 ? 'מוצר אחד' : `${n} מוצרים`; }
function digits(s) { return String(s || '').replace(/\D/g, ''); }
function canonPhone(raw) {
  let d = String(raw || '').trim();
  const plus = d.startsWith('+');
  d = digits(d);
  if (plus && d.startsWith('972')) d = '0' + d.slice(3);
  else if (d.startsWith('00972')) d = '0' + d.slice(5);
  else if (d.startsWith('972') && d.length === 12) d = '0' + d.slice(3);
  return d;
}
function fmtPhone(p) { const d = digits(p); return /^05\d{8}$/.test(d) ? d.slice(0, 3) + '-' + d.slice(3) : d; }
function waNumber(num) { let d = digits(num); if (d.startsWith('0')) d = '972' + d.slice(1); return d; }
const sleep = (ms) => new Promise(r => setTimeout(r, ms));

/* ================= theme ================= */
const DARK_MQ = window.matchMedia ? matchMedia('(prefers-color-scheme: dark)') : null;
// Default is light. Dark only when chosen; 'auto' (follow the phone) only when chosen explicitly.
function themePref() { const t = store.get('shop_theme'); return t === 'dark' || t === 'auto' ? t : 'light'; }
function isDarkPref(p) { return p === 'dark' || (p === 'auto' && !!(DARK_MQ && DARK_MQ.matches)); }
let themeColorOverride = null;
function applyTheme(dark) {
  html.setAttribute('data-theme', dark ? 'dark' : 'light');
  syncThemeColor();
}
function syncThemeColor() {
  const dark = html.getAttribute('data-theme') === 'dark';
  byId('themeColor').setAttribute('content', themeColorOverride || (dark ? '#0e100f' : '#f2f3f0'));
}
function setThemePref(p) {
  if (p === 'light') store.del('shop_theme'); else store.set('shop_theme', p);
  const dark = isDarkPref(p);
  if ((html.getAttribute('data-theme') === 'dark') === dark) { syncThemeSeg(); return; }
  if (document.startViewTransition && !reduced) document.startViewTransition(() => applyTheme(dark));
  else applyTheme(dark);
  syncThemeSeg();
}
if (DARK_MQ && DARK_MQ.addEventListener) DARK_MQ.addEventListener('change', () => { if (themePref() === 'auto') applyTheme(isDarkPref('auto')); });
applyTheme(isDarkPref(themePref()));

/* segmented controls: thumb follows the checked option */
function syncSeg(seg) {
  const opts = [...seg.querySelectorAll('.seg-opt')];
  const i = opts.findIndex(o => { const inp = o.querySelector('input'); return inp ? inp.checked : o.getAttribute('aria-selected') === 'true'; });
  seg.style.setProperty('--n', opts.length);
  if (i < 0) { seg.setAttribute('data-none', ''); return; }
  seg.removeAttribute('data-none');
  seg.style.setProperty('--i', i);
}
function syncThemeSeg() {
  const seg = byId('themeSeg'), p = themePref();
  seg.querySelectorAll('input').forEach(inp => { inp.checked = inp.value === p; });
  syncSeg(seg);
}
byId('themeSeg').addEventListener('change', e => { if (e.target.name === 'theme') setThemePref(e.target.value); });
syncThemeSeg();

/* ================= layout variables (§3.3, §4.4) ================= */
const navEl = byId('nav'), addBar = byId('addBar');
function setVar(name, px) { html.style.setProperty(name, Math.round(px) + 'px'); }
if (window.ResizeObserver) {
  new ResizeObserver(() => setVar('--nav-h', navEl.offsetHeight || 44)).observe(navEl);
  new ResizeObserver(() => { if (!html.hasAttribute('data-kbd')) setVar('--addbar-h', addBar.hidden ? 0 : addBar.offsetHeight); }).observe(addBar);
}
function measureBars() {
  setVar('--nav-h', navEl.offsetHeight || 44);
  if (!html.hasAttribute('data-kbd')) setVar('--addbar-h', addBar.hidden ? 0 : addBar.offsetHeight);
}
const vv = window.visualViewport;
function syncKbd() {
  if (!vv) return;
  const k = Math.max(0, Math.round(innerHeight - vv.height - vv.offsetTop));
  html.style.setProperty('--kbd', (k > 40 ? k : 0) + 'px');
  html.toggleAttribute('data-kbd', k > 80);
  if (html.classList.contains('sheet-open')) { try { Sheet.relayout(); } catch (e) {} }
}
if (vv) { vv.addEventListener('resize', syncKbd); vv.addEventListener('scroll', syncKbd); }

/* nav material, compact title, stuck aisle heads: one rAF-throttled passive scroll handler */
let scrollRaf = 0;
function onScrollFrame() {
  scrollRaf = 0;
  const y = window.scrollY;
  const navH = navEl.offsetHeight;
  navEl.setAttribute('data-scrolled', y > 2 ? 'true' : 'false');
  const t = byId('listSwitch').getBoundingClientRect();
  navEl.setAttribute('data-compact', t.bottom < navH - 4 ? 'true' : 'false');
  document.querySelectorAll('#list > .aisle').forEach(sec => {
    const r = sec.getBoundingClientRect();
    sec.toggleAttribute('data-stuck', r.top < navH - 1 && r.bottom > navH + 52);
  });
  if (y < 8 && !html.hasAttribute('data-conn-pill') && connState !== 'live') syncConnRoom();
  syncCartPill();
}
window.addEventListener('scroll', () => { if (!scrollRaf) scrollRaf = requestAnimationFrame(onScrollFrame); }, { passive: true });

/* ================= state ================= */
let state = [];
let stateLoaded = false;
let editing = false;
let token = store.get('shop_token') || null;
let currentListId = null;
let currentListOwner = null;
let currentUser = null;
let myLists = [];               // [{id,title,isOwner,members,total,done}]
let listsLoaded = false;
let listMembers = [];           // [{phone,name,gender}]
let doneFired = false;
let lastToggler = null;
let deletingListId = null, leavingListId = null;
let lastDestructive = null;     // {label, name?, n?} for undo toast copy
let undoPendingAt = 0;
let suppressDoneUntil = 0;
function setCurrentList(id) { currentListId = id; if (id) store.set('shop_list', id); }

/* client normalizer (§2.3): keep doneAt, pinned, cat.key and every future field */
function normalizeState(raw) {
  return (raw || []).filter(Boolean).map(c => ({ ...c, items: (c.items || []).filter(Boolean).map(it => ({
    ...it, name: it.name || '', qty: it.qty == null ? '' : String(it.qty), done: !!it.done, img: it.img || '', doneAt: +it.doneAt || 0 })) }));
}

/* ================= api ================= */
async function api(path, opts) {
  opts = opts || {};
  const headers = Object.assign({}, opts.headers || {});
  if (token) headers['Authorization'] = 'Bearer ' + token;
  if (opts.body && !headers['Content-Type']) headers['Content-Type'] = 'application/json';
  // opts.timeoutMs: give up instead of hanging on a dead mobile connection (rejects like a network error)
  let to = 0;
  const fo = Object.assign({}, opts, { headers });
  delete fo.timeoutMs;
  if (opts.timeoutMs && typeof AbortController === 'function') { const ac = new AbortController(); fo.signal = ac.signal; to = setTimeout(() => ac.abort(), opts.timeoutMs); }
  let res;
  try { res = await fetch(path, fo); } finally { clearTimeout(to); }
  let data = {};
  try { data = await res.json(); } catch (e) {}
  data._status = res.status;
  return data;
}
function post(path, obj, o) { return api(path, Object.assign({ method: 'POST', body: JSON.stringify(obj || {}) }, o || {})); }

function saveCache() {
  try { store.set('shop_cache', JSON.stringify({ user: currentUser, listId: currentListId, owner: currentListOwner, state, members: listMembers, lists: myLists })); } catch (e) {}
}
function loadCache() { try { return JSON.parse(store.get('shop_cache') || 'null'); } catch (e) { return null; } }

/* ================= Sheet controller (06 §5–§7) ================= */
function Spring({ from, to, velocity = 0, damping = 1, response = 0.36, onUpdate, onRest }) {
  const k = Math.pow(2 * Math.PI / response, 2);
  const c = 4 * Math.PI * damping / response;
  let x = from, v = velocity, target = to, raf = 0, last = 0, stopped = false;
  function tick(t) {
    if (stopped) return;
    let dt = Math.min((t - last) / 1000, 1 / 30); last = t;
    while (dt > 0) { const h = Math.min(dt, 1 / 240); dt -= h; const a = -k * (x - target) - c * v; v += a * h; x += v * h; }
    if (Math.abs(v) < 8 && Math.abs(x - target) < 0.5) { x = target; v = 0; onUpdate(x); stopped = true; if (onRest) onRest(); return; }
    onUpdate(x);
    raf = requestAnimationFrame(tick);
  }
  last = performance.now(); raf = requestAnimationFrame(tick);
  return {
    get value() { return x; }, get velocity() { return v; }, get running() { return !stopped; },
    retarget(newTo, opts) { target = newTo; if (opts && opts.velocity != null) v = opts.velocity; if (stopped) { stopped = false; last = performance.now(); raf = requestAnimationFrame(tick); } },
    stop() { stopped = true; cancelAnimationFrame(raf); },
  };
}
const DESKTOP_MQ = window.matchMedia ? matchMedia('(min-width: 640px) and (hover: hover) and (pointer: fine)') : { matches: false };
const Sheet = (() => {
  const stack = [];
  let ignorePops = 0;
  let pendingBack = 0;
  const closing = new Map();   // id -> record still animating out   // a closed sheet's history entry, handed to the next sheet if one opens in the same task
  let drag = null;
  const desktop = () => DESKTOP_MQ.matches;
  const top = () => stack[stack.length - 1] || null;
  const clamp01 = (n) => Math.max(0, Math.min(1, n));
  const rubber = (o, d, c = 0.55) => (o * d * c) / (d + c * o);

  function bgEls() { return [byId('app'), byId('loginScreen'), byId('addBar'), byId('connPill'), byId('cartPill'), byId('celebrate')]; }
  function syncInert() {
    const t = top();
    bgEls().forEach(el => { if (el) el.inert = !!t; });
    stack.forEach(r => { r.el.inert = r !== t; });
  }
  /* the toast never covers (or catches taps meant for) sheet content: above the footer when there is one,
     above the whole sheet when there is room, otherwise non-error toasts wait until the sheet closes */
  function toastLift() {
    const t = top();
    let lift = 0, above = false, hold = false;
    if (t && !desktop()) {
      const variant = t.el.dataset.variant;
      const foot = t.el.querySelector('.sheet-foot');
      if (variant === 'viewer' || variant === 'alert') { /* centered / full-screen: bottom slot is free */ }
      else if (foot) lift = Math.max(0, foot.offsetHeight - 12);
      else {
        const kbd = parseFloat(html.style.getPropertyValue('--kbd')) || 0;
        const sh = t.sheet.offsetHeight;
        if (innerHeight - kbd - sh >= 84) { lift = sh; above = true; } else hold = true;
      }
    }
    html.style.setProperty('--toast-lift', lift + 'px');
    html.toggleAttribute('data-toast-above', above);
    try { Toast.hold(hold); } catch (e) {}   // Toast is defined below; toastLift only runs after load
  }
  function focusIn(r) {
    const f = r.opts.initialFocus;
    let el = null;
    if (f && typeof f === 'string') el = f === 'sheet' ? r.sheet : document.querySelector(f);
    else if (f && f.focus) el = f;
    (el || r.sheet).focus({ preventScroll: true });
  }
  function setY(r, y) {
    r.y = y;
    r.sheet.style.transform = `translate3d(0,${y}px,0)`;
    const p = r.h ? clamp01(1 - y / r.h) : 1;
    r.scrim.style.opacity = r.el.dataset.variant === 'blocking' || r.el.dataset.variant === 'alert' ? 1 : p;
    const idx = stack.indexOf(r);
    const parent = idx > 0 ? stack[idx - 1] : null;
    if (parent && !reduced && !desktop()) parent.sheet.style.transform = `translate3d(0,${-8 * p}px,0) scale(${1 - 0.06 * p})`;
  }
  function measure(r) { r.h = r.sheet.offsetHeight || innerHeight; }
  function run(r, to, opts, done) {
    if (r.spring) r.spring.stop();
    r.spring = Spring({ from: r.y, to, velocity: opts.velocity || 0, damping: opts.damping || 1, response: opts.response || 0.36,
      onUpdate: y => setY(r, y), onRest: () => { r.spring = null; if (done) done(); } });
  }
  function animateIn(r) {
    if (desktop()) {
      r.sheet.style.transform = ''; r.scrim.style.opacity = '';
      r.el.classList.remove('show'); void r.sheet.offsetHeight; r.el.classList.add('show');
      return;
    }
    measure(r);
    const variant = r.el.dataset.variant;
    if (reduced || variant === 'viewer' || variant === 'alert') {
      r.y = 0; r.sheet.style.transform = 'none';
      if (variant === 'viewer' && !reduced) {
        r.sheet.animate([{ opacity: 0, transform: 'scale(.94)' }, { opacity: 1, transform: 'none' }], { duration: 260, easing: 'cubic-bezier(0.23,1,0.32,1)' });
      } else if (variant === 'alert' && !reduced) {
        r.sheet.animate([{ opacity: 0, transform: 'scale(.96)' }, { opacity: 1, transform: 'none' }], { duration: 220, easing: 'cubic-bezier(0.23,1,0.32,1)' });
      } else r.sheet.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 180, easing: 'ease-out' });
      r.scrim.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 180, easing: 'ease-out' });
      r.scrim.style.opacity = 1;
      return;
    }
    const from = r.startY != null ? r.startY : r.h;   // reopened mid-close: continue from the presentation value
    r.y = from; setY(r, from);
    run(r, 0, { damping: 1, response: 0.36, velocity: r.startV || 0 });
  }
  function animateOut(r, done) {
    let finished = false;
    const fin = () => { if (finished) return; finished = true; done(); };
    if (desktop()) {
      r.sheet.addEventListener('transitionend', function te(e) { if (e.target === r.sheet && e.propertyName === 'opacity') { r.sheet.removeEventListener('transitionend', te); fin(); } });
      setTimeout(fin, 200);
      return;
    }
    const variant = r.el.dataset.variant;
    if (reduced || variant === 'viewer' || variant === 'alert') {
      if (r.spring) r.spring.stop();
      const a = r.sheet.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 150, easing: 'ease-out', fill: 'forwards' });
      r.scrim.animate([{ opacity: +getComputedStyle(r.scrim).opacity || 1 }, { opacity: 0 }], { duration: 150, easing: 'ease-out', fill: 'forwards' });
      a.onfinish = () => { r.sheet.getAnimations().forEach(x => x.cancel()); r.scrim.getAnimations().forEach(x => x.cancel()); fin(); };
      setTimeout(fin, 260);
      return;
    }
    measure(r);
    // interrupt from the presentation value, keeping the live velocity (no brick wall on reversal)
    const v0 = r.releaseV != null ? r.releaseV : (r.spring ? r.spring.velocity : 0);
    run(r, r.h, { velocity: v0, damping: 1, response: r.releaseV != null ? 0.30 : 0.28 }, fin);
    setTimeout(fin, 900);
  }

  function open(id, opts) {
    opts = opts || {};
    const el = byId(id);
    if (!el) return;
    const live = stack.find(s => s.id === id);
    if (live) { focusIn(live); return; }
    const r = { id, el, sheet: el.querySelector('.sheet'), scrim: el.querySelector('.sheet-scrim'), opts, y: 0, h: 0, spring: null,
      returnFocus: opts.returnFocus || document.activeElement, pushed: false, releaseV: null };
    const old = closing.get(id);
    if (old) { if (old.spring) { r.startY = old.y; r.startV = old.spring.velocity; old.spring.stop(); old.spring = null; } closing.delete(id); }
    const depth = stack.length;
    stack.push(r);
    el.style.zIndex = String(100 + 10 * Math.min(depth, 2));
    el.dataset.depth = depth;
    el.classList.remove('closing');
    el.hidden = false;
    el.classList.add('show');
    html.classList.add('sheet-open');
    syncInert();
    if (pendingBack) { clearTimeout(pendingBack); pendingBack = 0; r.pushed = true; }   // sheet → sheet: reuse the entry
    else { try { history.pushState({ sheet: id }, '', location.href); r.pushed = true; } catch (e) {} }
    focusIn(r);
    animateIn(r);
    toastLift();
    if (sizeObs) sizeObs.observe(r.sheet);
    scrollEdges(r);
    if (id === 'imgView') { themeColorOverride = '#000000'; syncThemeColor(); }
  }
  const sizeObs = window.ResizeObserver ? new ResizeObserver(() => { if (stack.length) toastLift(); }) : null;
  function isDismissible(r) { const d = r.opts.dismissible; return typeof d === 'function' ? !!d() : d !== false; }
  function close(id, reason) {
    reason = reason || 'programmatic';
    const r = stack.find(s => s.id === id);
    if (!r) return;
    if (['drag', 'escape', 'back', 'backdrop'].includes(reason) && (!isDismissible(r) || r.busy)) {
      if (reason === 'back') { try { history.pushState({ sheet: id }, '', location.href); r.pushed = true; } catch (e) {} }
      if (reason === 'drag') run(r, 0, { velocity: r.releaseV || 0, damping: 0.82, response: 0.32 });
      else nudge(id);
      r.releaseV = null;
      if (r.opts.onDismissBlocked) r.opts.onDismissBlocked(reason);
      return;
    }
    stack.splice(stack.indexOf(r), 1);
    closing.set(id, r);
    r.el.inert = true;
    r.el.classList.remove('show');
    r.el.classList.add('closing');
    if (!stack.length) html.classList.remove('sheet-open');
    syncInert();
    if (r.pushed && reason !== 'back' && reason !== 'navigate') {
      clearTimeout(pendingBack);
      pendingBack = setTimeout(() => { pendingBack = 0; ignorePops++; history.back(); }, 0);
    }
    const parent = top();
    animateOut(r, () => {
      if (closing.get(id) === r) closing.delete(id);
      if (stack.some(s => s.el === r.el)) return;   // reopened while closing
      r.el.hidden = true; r.el.classList.remove('closing'); r.el.inert = false;
      if (sizeObs) sizeObs.unobserve(r.sheet);
      r.sheet.style.transform = ''; r.scrim.style.opacity = ''; r.releaseV = null;
      if (parent && !stack.includes(r)) parent.sheet.style.transform = parent.y ? `translate3d(0,${parent.y}px,0)` : (desktop() ? '' : 'translate3d(0,0,0)');
    });
    if (id === 'imgView') { themeColorOverride = null; syncThemeColor(); }
    const rf = r.returnFocus;
    if (parent) focusIn(parent);
    if (rf && rf.isConnected && rf.focus && !rf.closest('[inert]') && (!parent || parent.el.contains(rf))) rf.focus({ preventScroll: true });
    toastLift();
    if (r.opts.onClose) { try { r.opts.onClose(reason); } catch (e) { console.error(e); } }
  }
  function closeAll(reason) { while (stack.length) close(top().id, reason || 'programmatic'); }
  function nudge(id) {
    const r = stack.find(s => s.id === id); if (!r) return;
    haptic('sheetDismiss');
    if (reduced || desktop()) {
      const t = r.el.querySelector('.sheet-foot') || r.sheet;
      t.animate([{ boxShadow: '0 0 0 2px var(--danger)' }, { boxShadow: '0 0 0 0 transparent' }], { duration: 300 });
      return;
    }
    if (r.spring) r.spring.stop();
    run(r, 0, { velocity: -900, damping: 0.5, response: 0.25 });
  }
  function setBusy(id, btn, busy) {
    const r = stack.find(s => s.id === id);
    const el = byId(id);
    if (r) r.busy = busy;
    el.querySelectorAll('.sbtn, .sheet-x').forEach(b => { if (b !== btn) b.disabled = busy; });
    if (btn) { btn.setAttribute('aria-busy', busy ? 'true' : 'false'); if (!busy) btn.removeAttribute('aria-busy'); }
  }
  function scrollEdges(r) {
    const body = r.el.querySelector('.sheet-body');
    if (!body) return;
    const upd = () => {
      r.sheet.toggleAttribute('data-scrolled-top', body.scrollTop > 2);
      r.sheet.toggleAttribute('data-scrolled-bottom', body.scrollHeight - body.scrollTop - body.clientHeight > 2);
    };
    if (!body._edges) { body._edges = true; body.addEventListener('scroll', upd, { passive: true }); }
    requestAnimationFrame(upd);
  }

  /* drag (mobile): from the header/grabber, or anywhere on the viewer */
  function onDown(e) {
    if (desktop() || !e.isPrimary || drag) return;
    const r = top();
    if (!r || !r.el.contains(e.target) || r.busy) return;
    const variant = r.el.dataset.variant;
    if (variant === 'alert') return;
    if (e.target.closest('input,textarea,select,video,[data-no-drag],button,a,label,.seg')) return;
    const inHead = !!e.target.closest('.sheet-head,.sheet-grabber') || variant === 'viewer';
    if (!inHead) return;
    drag = { r, id: e.pointerId, startY: e.clientY, startX: e.clientX, base: r.spring ? r.spring.value : r.y, active: false, hist: [{ y: e.clientY, t: e.timeStamp }], crossed: false };
  }
  function onMove(e) {
    if (!drag || e.pointerId !== drag.id) return;
    const r = drag.r;
    const dy = e.clientY - drag.startY, dx = e.clientX - drag.startX;
    if (!drag.active) {
      if (Math.abs(dy) < 8 && Math.abs(dx) < 8) return;
      if (Math.abs(dx) > Math.abs(dy)) { drag = null; return; }
      drag.active = true;
      try { r.sheet.setPointerCapture(e.pointerId); } catch (err) {}
      if (r.spring) { r.spring.stop(); r.spring = null; }
      drag.base = r.y; drag.startY = e.clientY;
      r.sheet.classList.add('dragging');
      measure(r);
    }
    const raw = drag.base + (e.clientY - drag.startY);
    let y = raw >= 0 ? raw : -rubber(-raw, r.h);
    const blocking = !isDismissible(r);
    if (blocking && raw > 0) y = rubber(raw, r.h);
    setY(r, y);
    drag.hist.push({ y: e.clientY, t: e.timeStamp });
    while (drag.hist.length > 2 && e.timeStamp - drag.hist[0].t > 100) drag.hist.shift();
    if (!blocking && !drag.crossed && y > r.h * 0.5) { drag.crossed = true; haptic('sheetDismiss'); }
  }
  function velocity(d) {
    const h = d.hist; if (h.length < 2) return 0;
    const a = h[0], b = h[h.length - 1]; const dt = b.t - a.t;
    return dt > 0 ? ((b.y - a.y) / dt) * 1000 : 0;
  }
  function onUp(e) {
    if (!drag || e.pointerId !== drag.id) return;
    const d = drag; drag = null;
    if (!d.active) return;
    const r = d.r;
    r.sheet.classList.remove('dragging');
    try { r.sheet.releasePointerCapture(e.pointerId); } catch (err) {}
    const v = e.type === 'pointercancel' ? 0 : velocity(d);
    const projected = r.y + v * 0.499;
    if (isDismissible(r) && (projected > r.h * 0.5 || v > 500) && r.y > 12 && v >= -50) { r.releaseV = v; close(r.id, 'drag'); return; }
    run(r, 0, { velocity: v, damping: 0.82, response: 0.32 });
  }
  document.addEventListener('pointerdown', onDown);
  document.addEventListener('pointermove', onMove);
  document.addEventListener('pointerup', onUp);
  document.addEventListener('pointercancel', onUp);

  document.addEventListener('click', e => {
    const t = top(); if (!t) return;
    if (e.target.classList && e.target.classList.contains('sheet-scrim') && t.el.contains(e.target)) close(t.id, 'backdrop');
    else if (t.el.dataset.variant === 'viewer' && e.target === t.sheet) close(t.id, 'backdrop');
    else { const c = e.target.closest && e.target.closest('[data-sheet-close]'); if (c && t.el.contains(c)) close(t.id, 'button'); }
  });
  document.addEventListener('keydown', e => {
    if (e.key !== 'Escape' || e.isComposing) return;
    const t = top();
    if (t) { e.preventDefault(); close(t.id, 'escape'); }
  });
  window.addEventListener('popstate', () => {
    if (ignorePops > 0) { ignorePops--; return; }
    const t = top();
    if (t) { t.pushed = false; close(t.id, 'back'); }
  });
  if (DESKTOP_MQ.addEventListener) DESKTOP_MQ.addEventListener('change', () => stack.forEach(r => { if (r.spring) r.spring.stop(); r.spring = null; r.y = 0; r.sheet.style.transform = DESKTOP_MQ.matches ? '' : 'translate3d(0,0,0)'; r.scrim.style.opacity = DESKTOP_MQ.matches ? '' : 1; }));

  window.addEventListener('resize', () => { if (stack.length) toastLift(); });
  return { open, close, closeAll, nudge, setBusy, relayout: toastLift, isOpen: id => stack.some(s => s.id === id), top: () => (top() ? top().id : null) };
})();

/* ================= dialogs (06 §6.3) ================= */
function stripEmoji(s) { return String(s || '').replace(/^\p{Extended_Pictographic}️?\s*/u, ''); }
function askConfirm(title, text, okLabel, o) {
  o = o || {};
  return new Promise(resolve => {
    let result = false;
    byId('confirmTitle').textContent = title;
    byId('confirmText').textContent = text || '';
    byId('confirmText').hidden = !text;
    const ok = byId('confirmOk');
    ok.textContent = stripEmoji(okLabel || 'אישור');
    ok.className = 'sbtn ' + ((o.tone || 'danger') === 'danger' ? 'sbtn-danger' : 'sbtn-primary');
    ok.onclick = () => { result = true; Sheet.close('confirmModal', 'button'); };
    byId('confirmCancel').onclick = () => Sheet.close('confirmModal', 'button');
    Sheet.open('confirmModal', { initialFocus: '#confirmCancel', onClose: () => resolve(result) });
  });
}
/* askText(title, initial, okLabel, {hint, chips:[{label,emoji,value}], chipsLabel, validate(v)->error|null}) */
function askText(title, initial, okLabel, o) {
  o = o || {};
  return new Promise(resolve => {
    let result = null;
    const inp = byId('promptInput'), okBtn = byId('promptOk'), err = byId('promptErr');
    byId('promptTitle').textContent = title;
    byId('promptHint').textContent = o.hint || ''; byId('promptHint').hidden = !o.hint;
    okBtn.textContent = stripEmoji(okLabel || 'שמירה');
    inp.value = initial || '';
    inp.removeAttribute('aria-invalid'); err.textContent = '';
    const chips = byId('promptChips');
    chips.innerHTML = '';
    chips.hidden = !(o.chips && o.chips.length);
    byId('promptLabel').hidden = chips.hidden;
    inp.setAttribute('aria-label', chips.hidden ? title : 'או שם משלכם');
    (o.chips || []).forEach(c => {
      const b = document.createElement('button');
      b.type = 'button'; b.className = 'chip-btn';
      b.innerHTML = `<span class="e" aria-hidden="true">${esc(c.emoji || '')}</span><span>${esc(c.label)}</span>`;
      b.onclick = () => submit(c.value);
      chips.appendChild(b);
    });
    const sync = () => { const v = inp.value.trim(); okBtn.disabled = !v || (initial != null && initial !== '' && v === initial); if (err.textContent) { err.textContent = ''; inp.removeAttribute('aria-invalid'); } };
    inp.oninput = sync; sync();
    let busy = false;
    const fail = (e) => { err.textContent = e; inp.setAttribute('aria-invalid', 'true'); haptic('error'); if (!reduced) inp.animate([{ transform: 'translateX(0)' }, { transform: 'translateX(-4px)' }, { transform: 'translateX(4px)' }, { transform: 'translateX(0)' }], { duration: 240 }); };
    async function submit(forced) {
      if (busy) return;
      const v = (forced != null ? forced : inp.value).trim();
      if (!v) return;
      const e = o.validate ? o.validate(v) : null;
      if (e) { fail(e); return; }
      if (o.commit) {
        busy = true; Sheet.setBusy('promptModal', okBtn, true);
        let r = null;
        try { r = await o.commit(v); } catch (x) { r = null; }
        busy = false; Sheet.setBusy('promptModal', okBtn, false);
        if (r) { fail(r); return; }
      }
      result = v; Sheet.close('promptModal', 'button');
    }
    okBtn.onclick = () => submit();
    inp.onkeydown = e => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); submit(); } };
    byId('promptCancel').onclick = () => Sheet.close('promptModal', 'button');
    Sheet.open('promptModal', { initialFocus: o.chips && o.chips.length ? 'sheet' : inp, onClose: () => resolve(result) });
    if (initial) inp.select();
  });
}

/* blocking one-button alert (08 §8.6) */
function showAlert(title, text, btnLabel, onOk) {
  byId('alertTitle').textContent = title;
  byId('alertText').textContent = text || '';
  const b = byId('alertOk');
  b.textContent = btnLabel;
  b.onclick = () => { if (onOk) onOk(); else Sheet.close('alertModal', 'programmatic'); };
  Sheet.closeAll('navigate');
  Sheet.open('alertModal', { dismissible: false, initialFocus: '#alertOk' });
}

/* ================= toast (§6.7) ================= */
const Toast = (() => {
  const el = byId('toast');
  const PRI = { error: 4, undo: 3, loading: 2, success: 1, info: 1 };
  const DUR = { info: 2400, success: 2400, error: 4500, undo: 8000, loading: 0 };
  let cur = null, timer = 0, remaining = 0, startedAt = 0, paused = 0, queue = [], hideTimer = 0, held = false;
  function build(t, swap) {
    el.textContent = '';
    el.setAttribute('role', t.kind === 'error' ? 'alert' : 'status');
    el.dataset.kind = t.kind;
    if (t.kind === 'success' || t.kind === 'error') el.insertAdjacentHTML('beforeend', icon(t.kind === 'error' ? 'i-x' : 'i-check', 'toast-ic'));
    if (t.kind === 'loading') el.insertAdjacentHTML('beforeend', '<span class="spinner" aria-hidden="true"></span>');
    const m = document.createElement('span'); m.className = 'toast-msg' + (swap && !reduced ? ' is-swap' : ''); m.textContent = t.msg; el.appendChild(m);
    if (t.action) {
      const b = document.createElement('button'); b.type = 'button'; b.className = 'toast-act'; b.textContent = t.action;
      b.onclick = () => { const fn = t.onAction; hide(); if (fn) fn(); };
      el.appendChild(b);
    }
  }
  function arm() {
    clearTimeout(timer);
    const d = cur.ms != null ? cur.ms : DUR[cur.kind];
    if (!d) return;
    remaining = d; startedAt = performance.now();
    if (!paused) timer = setTimeout(hide, remaining);
  }
  function show(msg, o) {
    o = o || {};
    const t = { msg, kind: o.kind || (o.action ? 'undo' : 'info'), action: o.action, onAction: o.onAction, ms: o.ms };
    // a loading toast has no timer: whatever comes next (its own "saved"/"failed") replaces it, or it never left
    if ((cur && cur.kind !== 'loading' && PRI[t.kind] < PRI[cur.kind]) || (held && t.kind !== 'error')) { queue.push(t); if (queue.length > 2) queue.shift(); return; }
    clearTimeout(hideTimer);
    const swap = !!cur;
    cur = t;
    build(t, swap);
    el.removeAttribute('data-closing');
    el.style.transform = '';
    if (!el.hasAttribute('data-open')) { void el.offsetHeight; el.setAttribute('data-open', ''); }
    arm();
  }
  function hide() {
    clearTimeout(timer);
    if (!cur) return;
    cur = null;
    el.removeAttribute('data-open');
    el.setAttribute('data-closing', '');
    el.style.transform = '';
    hideTimer = setTimeout(() => {
      if (cur) return;
      el.removeAttribute('data-closing'); el.textContent = '';
      if (queue.length && !held) show(queue[0].msg, queue.shift());
    }, 240);
  }
  function pause() { if (!cur || paused++) return; clearTimeout(timer); remaining -= performance.now() - startedAt; }
  function resume() { if (!paused || --paused) return; if (!cur) return; const d = cur.ms != null ? cur.ms : DUR[cur.kind]; if (!d) return; startedAt = performance.now(); timer = setTimeout(hide, Math.max(1200, remaining)); }
  /* a tall sheet with no room for the toast: park the current one (timer paused, invisible, untappable) */
  let heldPause = false;
  function hold(h) {
    h = !!h;
    if (h === held) return;
    held = h;
    if (held) {
      el.setAttribute('data-held', '');
      if (cur && cur.kind !== 'error' && !heldPause) { heldPause = true; pause(); }
    } else {
      el.removeAttribute('data-held');
      if (heldPause) { heldPause = false; resume(); }
      if (!cur && queue.length) { clearTimeout(hideTimer); const n = queue.shift(); show(n.msg, n); }
    }
  }
  el.addEventListener('pointerenter', pause); el.addEventListener('pointerleave', resume);
  el.addEventListener('focusin', pause); el.addEventListener('focusout', resume);
  document.addEventListener('visibilitychange', () => { if (document.hidden) pause(); else resume(); });
  /* swipe down to dismiss, 1:1 */
  let sw = null;
  el.addEventListener('pointerdown', e => { if (!cur || e.target.closest('button')) return; sw = { id: e.pointerId, y: e.clientY, t: e.timeStamp, dy: 0 }; try { el.setPointerCapture(e.pointerId); } catch (err) {} el.classList.add('is-dragging'); });
  el.addEventListener('pointermove', e => { if (!sw || e.pointerId !== sw.id) return; sw.dy = Math.max(0, e.clientY - sw.y); el.style.transform = `translateY(${sw.dy}px)`; });
  const end = e => { if (!sw || e.pointerId !== sw.id) return; const v = sw.dy / Math.max(1, e.timeStamp - sw.t); el.classList.remove('is-dragging'); const s = sw; sw = null; if (s.dy > 40 || v > 0.11) hide(); else el.style.transform = ''; };
  el.addEventListener('pointerup', end); el.addEventListener('pointercancel', end);
  /* the server's undo only works while the list is unchanged since the undoable write (its version check):
     after any later change the "ביטול" could only fail, so the undo toast leaves instead of lying */
  function listChanged() { if (cur && cur.kind === 'undo') hide(); }
  return { show, hide, hold, listChanged, get kind() { return cur && cur.kind; } };
})();
function toast(m, o) { Toast.show(m, o); }

/* ================= connection (§6.8) ================= */
let ws = null, reconnectTimer = 0, connGraceTimer = 0, recoverTimer = 0;
let wsReady = false;           // authenticated: got 'init' on this socket
let failCount = 0, everLive = false, problemShown = false, connStopped = false, cacheBoot = false;
let connState = 'connecting';  // connecting|live|recovered|reconnecting|offline|expired|no-access|deleted
function setConn(s) {
  connState = s;
  html.setAttribute('data-conn', s);
  renderConn();
  syncWriteAvailability();
}
function renderConn() {
  const pill = byId('connPill');
  const liveText = byId('liveText');
  const map = {
    connecting: { sr: 'מתחבר…', html: '<span class="spinner" aria-hidden="true"></span><span>מתחבר…</span>' },
    reconnecting: { sr: 'החיבור נפל, מתחבר מחדש', html: '<span class="spinner" aria-hidden="true"></span><span>מתחבר מחדש…</span>' },
    offline: { sr: 'אין קליטה. מוצגת הגרסה האחרונה של הרשימה', html: `${icon('i-offline')}<span>אין קליטה · מוצגת הרשימה השמורה</span><span class="act">לנסות שוב</span>` },
    recovered: { sr: 'מחובר שוב', html: `${icon('i-check')}<span>מחובר שוב</span>` },
    live: { sr: 'מחובר, השינויים מתעדכנים אצל כולם', html: '' },
  };
  const m = map[connState] || { sr: '', html: '' };
  liveText.textContent = m.sr;
  const show = ['reconnecting', 'offline', 'recovered'].includes(connState) || (connState === 'connecting' && problemShown);
  syncConnRoom();
  if (show) {
    pill.innerHTML = m.html;
    pill.dataset.state = connState;
    pill.setAttribute('aria-label', m.sr + (connState === 'offline' || connState === 'reconnecting' ? '. הקשה לניסיון חוזר' : ''));
    if (pill.hidden) { pill.hidden = false; void pill.offsetHeight; }
    pill.setAttribute('data-open', '');
  } else if (!pill.hidden) {
    pill.removeAttribute('data-open');
    clearTimeout(pill._t);
    pill._t = setTimeout(() => { if (!pill.hasAttribute('data-open')) pill.hidden = true; }, 200);
  }
}
/* the hero makes room for the pill (C13) only while the title is in view, so a scrolled list never jumps;
   'recovered' keeps room that exists but never adds it (the pill leaves 1.6 s later) */
function syncConnRoom() {
  const wants = ['reconnecting', 'offline'].includes(connState) || (connState === 'connecting' && problemShown);
  const has = html.hasAttribute('data-conn-pill');
  if (has) { if (!wants && connState !== 'recovered') html.removeAttribute('data-conn-pill'); return; }
  if (wants && window.scrollY < 8) html.setAttribute('data-conn-pill', '');
}
byId('connPill').addEventListener('click', () => { if (connState !== 'live' && connState !== 'recovered') connectNow(); });
function canWrite() { return wsReady && ws && ws.readyState === 1; }
function connectNow() { failCount = 0; clearTimeout(reconnectTimer); if (!ws || ws.readyState > 1) connect(); }
function connect() {
  if (connStopped || !token) return;
  clearTimeout(reconnectTimer);
  const proto = location.protocol === 'https:' ? 'wss' : 'ws';
  let sock;
  try { sock = new WebSocket(`${proto}://${location.host}/ws`); } catch (e) { onSocketDown(); return; }
  ws = sock; wsReady = false;
  clearTimeout(connGraceTimer);
  if (connState !== 'offline' && connState !== 'reconnecting') {
    connGraceTimer = setTimeout(() => { if (!wsReady && connState === 'connecting') { problemShown = true; renderConn(); } }, 1500);
  }
  sock.onopen = () => { sock.send(JSON.stringify({ type: 'auth', token, list: currentListId })); };
  sock.onmessage = (e) => { if (ws !== sock) return; let msg; try { msg = JSON.parse(e.data); } catch (err) { return; } onMessage(msg); };
  sock.onclose = (ev) => {
    if (ws !== sock) return;           // replaced by a newer socket (list switch)
    wsReady = false;
    requeuePending();
    if (ev.code === 4001) { stopConn('expired'); showExpired(); return; }
    if (ev.code === 4003) { stopConn('no-access'); store.del('shop_list'); showAlert('אין לך גישה לרשימה הזו', 'ייתכן שהרשימה נמחקה או שיצאת ממנה.', 'לרשימה שלי', () => { location.href = '/'; }); return; }
    onSocketDown();
  };
  sock.onerror = () => { try { sock.close(); } catch (e) {} };
}
function stopConn(s) { connStopped = true; clearTimeout(reconnectTimer); clearTimeout(connGraceTimer); setConn(s); }
function onSocketDown() {
  failCount++;
  clearTimeout(connGraceTimer);
  if (navigator.onLine === false || failCount >= 3 || cacheBoot) { problemShown = true; setConn('offline'); }
  else if (connState === 'live' || connState === 'recovered' || connState === 'connecting') {
    setConn(everLive ? 'reconnecting' : 'connecting');
    if (everLive) { problemShown = false; renderConn(); connGraceTimer = setTimeout(() => { if (!wsReady) { problemShown = true; renderConn(); } }, 2000); }
  }
  const delay = Math.min(10000, 1000 * Math.pow(1.6, Math.min(failCount, 6)));
  reconnectTimer = setTimeout(connect, failCount <= 1 ? 1200 : delay);
}
function onLive() {
  clearTimeout(connGraceTimer);
  const wasProblem = problemShown && (connState === 'offline' || connState === 'reconnecting' || connState === 'connecting');
  failCount = 0; everLive = true; cacheBoot = false; problemShown = false;
  if (wasProblem) {
    setConn('recovered');
    clearTimeout(recoverTimer);
    recoverTimer = setTimeout(() => { if (connState === 'recovered') setConn('live'); }, 1600);
  } else setConn('live');
}
window.addEventListener('online', () => { if (token && !connStopped) connectNow(); });
window.addEventListener('offline', () => { if (token && !connStopped && connState !== 'live') { problemShown = true; setConn('offline'); } });
/* send(): writes. Toggles go through sendToggle (outbox). */
function send(obj, o) {
  if (canWrite()) { ws.send(JSON.stringify(obj)); return true; }
  if (!(o && o.quiet)) toast('אין קליטה, השינוי לא נשמר', { kind: 'error' });
  return false;
}
function showExpired() {
  store.del('shop_token'); store.del('shop_cache'); token = null;
  showAlert('צריך להתחבר שוב', 'החיבור במכשיר הזה פג. הרשימות שלך שמורות ומחכות לך.', 'התחברות', () => { location.href = '/'; });
}
let writeOfflineTimer = 0;
function syncWriteAvailability() {
  const ok = canWrite() || connState === 'live' || connState === 'recovered';
  document.querySelectorAll('#actionsSheet [data-write]').forEach(b => { b.disabled = !ok; });
  byId('actionsOffline').hidden = ok;
  clearTimeout(writeOfflineTimer);
  if (ok) { byId('abAdd').removeAttribute('aria-disabled'); abSetMsg(''); return; }
  writeOfflineTimer = setTimeout(() => {
    if (canWrite()) return;
    byId('abAdd').setAttribute('aria-disabled', 'true');
    if (stateLoaded || cacheBoot) abSetMsg('אין חיבור כרגע. אפשר להוסיף כשהחיבור יחזור.', true);
  }, connState === 'offline' ? 0 : 2000);
}

/* ================= messages ================= */
const HOLD_REMOTE = 1400;
const DOUBLE_TAP_MS = 350;
const TAP_THROUGH_MS = 300;
const PENDING_SLOW_MS = 5000;   // no echo yet: the row shows "saving", it is NOT rolled back while the socket is open
const PENDING_STALL_MS = 20000; // socket open but still silent: reconnect, the outbox replays the toggle
const pending = new Map();      // itemId -> {done, sent, at, timer, slow}
const remoteBy = new Map();     // itemId -> {done, who, until}
const lastCommitAt = new Map(); // itemId -> ms (C6 double-tap guard)
const qtyDraft = new Map();     // itemId -> qty typed but not echoed yet
let tapThroughUntil = 0, movedIds = new Set();   // flip() fills these (C6 tap-through guard)
let remoteTimer = 0;

function onMessage(msg) {
  if (msg.listId && currentListId && msg.listId !== currentListId && msg.type !== 'init') return;
  switch (msg.type) {
    case 'init':
      wsReady = true;
      if (msg.listId) setCurrentList(msg.listId);
      onLive();
      refreshLists();
      applyState(msg, true);
      break;
    case 'state':
      applyState(msg, false);
      settleOps(null);
      Toast.listChanged();
      break;
    case 'error': {                  // {op, error, message}: a refused write (server contract)
      if (settleOps(msg)) break;     // a sheet that is waiting shows it inline
      if (msg.op === 'recategorize') { regroupBusy = false; regroupUntil = 0; clearTimeout(regroupTimer); renderRegroup(); }
      haptic('error');
      toast(msg.message || 'הפעולה לא בוצעה', { kind: 'error' });
      break;
    }
    case 'recategorized':
      regroupBusy = false; clearTimeout(regroupTimer);
      if (!msg.changed) {
        regroupUntil = 0;
        const s = store.json('shop_regroup_snooze', {}) || {};
        s[currentListId] = regroupInfo().n;                   // the server found nothing to move: stop suggesting
        store.setJson('shop_regroup_snooze', s);
        renderRegroup();
        toast('הכול כבר מסודר לפי מחלקות', { kind: 'success' });
      } else renderRegroup();
      break;
    case 'undoable': onUndoable(msg.label); break;
    case 'undo_failed': undoPendingAt = 0; toast('אי אפשר לבטל, מישהו שינה את הרשימה בינתיים', { kind: 'error' }); break;
    case 'list_deleted': {
      if (deletingListId && deletingListId === msg.listId) return;
      stopConn('deleted');
      store.del('shop_list'); store.del('shop_cache');
      const f = firstName(msg.byName);
      showAlert(f ? `${f} ${gOf(msg.byGender, 'מחק', 'מחקה')} את הרשימה` : 'הרשימה נמחקה', 'הרשימה והמוצרים שבה כבר לא זמינים.', 'לרשימה שלי', () => { location.href = '/'; });
      break;
    }
    case 'kicked':
      if (leavingListId && leavingListId === msg.listId) return;
      stopConn('no-access');
      store.del('shop_list'); store.del('shop_cache');
      showAlert('יצאת מהרשימה', 'יצאת מהרשימה הזו ממכשיר אחר.', 'לרשימה שלי', () => { location.href = '/'; });
      break;
    case 'member_joined': {
      const before = new Set((listMembers || []).map(m => m.phone));
      if (msg.members) listMembers = msg.members;
      const me = currentUser && currentUser.phone;
      if (msg.wasNew !== false && msg.joiner && msg.joiner !== me && !before.has(msg.joiner)) {
        newFacePhone = msg.joiner;
        showIsland(msg.joinerName, msg.joinerGender);
      }
      renderHeader();
      if (Sheet.isOpen('membersModal')) renderMembers();
      saveCache();
      break;
    }
    case 'member_left':
      if (msg.members) listMembers = msg.members;
      renderHeader();
      if (Sheet.isOpen('membersModal')) renderMembers();
      if (msg.name && msg.phone !== (currentUser && currentUser.phone)) toast(`${firstName(msg.name)} ${gOf(msg.gender, 'עזב', 'עזבה')} את הרשימה`);
      saveCache();
      break;
  }
}

/* a write a sheet waits on: resolves with the server's {error, message} or null once the next state arrives */
const opWaiters = [];
function sendAwait(obj, ms) {
  return new Promise(resolve => {
    if (!send(obj)) { resolve({ error: 'offline', message: 'אין קליטה, השינוי לא נשמר' }); return; }
    const w = { op: obj.type, resolve };
    w.timer = setTimeout(() => { const i = opWaiters.indexOf(w); if (i >= 0) opWaiters.splice(i, 1); resolve(null); }, ms || 6000);
    opWaiters.push(w);
  });
}
function settleOps(err) {
  if (err) {
    const i = opWaiters.findIndex(w => w.op === err.op);
    if (i < 0) return false;
    const w = opWaiters.splice(i, 1)[0];
    clearTimeout(w.timer); w.resolve({ error: err.error, message: err.message || 'הפעולה לא בוצעה' });
    return true;
  }
  opWaiters.splice(0).forEach(w => { clearTimeout(w.timer); w.resolve(null); });
  return true;
}

function onUndoable(label) {
  const ld = lastDestructive && lastDestructive.label === label ? lastDestructive : null;
  let text;
  if (label === 'item') text = ld && ld.name ? `נמחק מהרשימה: ${ld.name}` : 'המוצר נמחק';
  else if (label === 'cat') text = 'המחלקה נמחקה';
  else if (label === 'clearDone') text = ld && ld.n === 1 ? 'מוצר אחד הוסר מהעגלה' : ld && ld.n ? `${ld.n} מוצרים הוסרו מהעגלה` : 'העגלה נוקתה';
  else if (label === 'reset') text = 'הרשימה רוקנה';
  else if (label === 'recategorize') text = 'הרשימה סודרה לפי מחלקות';
  else if (label === 'linkProduct') text = ld && ld.unlink ? `ההתאמה בוטלה: ${ld.name}` : ld ? `התאמה נשמרה: ${ld.name} · ${ld.product}` : 'ההתאמה נשמרה';
  else text = 'בוצע';
  lastDestructive = null;
  if (label === 'recategorize') { regroupBusy = false; regroupUntil = 0; clearTimeout(regroupTimer); renderRegroup(); }
  toast(text, { action: 'ביטול', onAction: () => {
    if (send({ type: 'undo' })) { undoPendingAt = Date.now(); if (label === 'recategorize') regroupUntil = Date.now() + 4000; }
  } });
}

function itemIndex() {
  const m = new Map();
  state.forEach(c => c.items.forEach(it => m.set(it.id, it)));
  return m;
}
function isDone(it) { const p = pending.get(it.id); return p ? p.done : !!it.done; }

function applyState(msg, isInit) {
  const me = currentUser && currentUser.phone;
  const prev = new Map();             // itemId -> {done, doneAt, cat} from the previous state of this list
  if (!isInit) state.forEach(c => c.items.forEach(it => prev.set(it.id, { done: !!it.done, doneAt: +it.doneAt || 0, cat: c.id })));
  const wasPending = new Set(pending.keys());
  state = normalizeState(msg.state);
  stateLoaded = true;
  if (msg.owner) currentListOwner = msg.owner;
  if (msg.members) listMembers = msg.members;
  lastToggler = msg.toggler ? { phone: msg.toggler, name: msg.togglerName || '', gender: msg.togglerGender || 'm' } : null;
  const ids = itemIndex();
  pending.forEach((p, id) => {
    const it = ids.get(id);
    if (!it || (p.sent && it.done === p.done)) { clearTimeout(p.timer); pending.delete(id); }
  });
  pending.forEach((p, id) => { const it = ids.get(id); if (it && p.done && !it.doneAt) it.doneAt = p.at || Date.now(); });   // cart order until the echo
  qtyDraft.forEach((v, id) => {
    const it = ids.get(id), sent = qtySentAt.get(id);
    if (!it || it.qty === v || (sent && Date.now() - sent > 3000)) { qtyDraft.delete(id); qtySentAt.delete(id); }
  });
  let regroupAnim = false;
  const newIds = [];
  if (isInit) {
    clearHolds();
  } else {
    // remote flips dwell where they are (HOLD_REMOTE), decided BEFORE the render
    const until = Date.now() + HOLD_REMOTE;
    let flipped = 0, catMoves = 0;
    state.forEach(c => c.items.forEach(it => {
      const p0 = prev.get(it.id);
      if (!p0) { newIds.push(it.id); return; }
      if (p0.cat !== c.id) catMoves++;
      if (p0.done === it.done || wasPending.has(it.id) || pending.has(it.id)) return;
      flipped++;
      if (placed.has(it.id)) hold(it.id, HOLD_REMOTE, p0.done ? p0.doneAt : null);
      if (lastToggler && lastToggler.phone !== me) remoteBy.set(it.id, { done: it.done, who: lastToggler, until });
    }));
    if (remoteBy.size) {
      clearTimeout(remoteTimer);
      remoteTimer = setTimeout(() => { const now = Date.now(); remoteBy.forEach((v, k) => { if (v.until <= now) remoteBy.delete(k); }); render(); }, HOLD_REMOTE + 20);
    }
    if (flipped && msg.toggler && allDoneNow() && !doneFired && Date.now() >= suppressDoneUntil) pendingFinisher = { ...lastToggler };
    regroupAnim = regroupUntil > Date.now() || catMoves >= 3;
    if (regroupUntil > Date.now() && catMoves) { regroupUntil = 0; regroupBusy = false; clearTimeout(regroupTimer); }
  }
  if (undoPendingAt && !msg.toggler) { if (Date.now() - undoPendingAt < 5000) toast('בוטל', { kind: 'success' }); undoPendingAt = 0; }
  if (isInit) seedOutbox();
  syncDoneArm(isInit);
  render({ regroup: regroupAnim });
  if (newIds.length) markNewRows(newIds);
  if (isInit) flushOutbox();
  if (pendingFinisher && !holdIds.size) afterDepart(0, false);
  if (receipt && receipt.pf && !receipt.pf.id) resolveReceipt();
  saveCache();
  pricesOnState();
}
/* all-done bookkeeping (03 §8.1): re-arm when something is unchecked or added; a fresh load only arms */
function syncDoneArm(isInit) {
  if (!allDoneNow()) { doneFired = false; pendingFinisher = null; lastFinisher = null; clearTimeout(doneOpenTimer); return; }
  if (isInit && !pendingFinisher) doneFired = true;
}

/* ================= offline toggle outbox (§6.3.6) ================= */
function outboxKey() { return 'shop_outbox_' + currentListId; }
function outboxLoad() { const o = store.json(outboxKey(), null); return o && typeof o === 'object' ? o : {}; }
function outboxSet(id, done) { const o = outboxLoad(); delete o[id]; o[id] = done; store.setJson(outboxKey(), o); }
function seedOutbox() {
  const o = outboxLoad(), ids = itemIndex();
  Object.keys(o).forEach(id => { if (ids.has(id)) { const p = pending.get(id); if (p) clearTimeout(p.timer); pending.set(id, { done: !!o[id], sent: false, at: Date.now(), timer: 0 }); } });
}
function flushOutbox() {
  const o = outboxLoad(), ids = itemIndex();
  const keys = Object.keys(o);
  if (!keys.length) return;
  let missing = 0;
  suppressDoneUntil = Date.now() + 4000;
  keys.forEach(id => {
    if (!ids.has(id)) { missing++; pending.delete(id); return; }
    const done = !!o[id];
    ws.send(JSON.stringify({ type: 'toggle', itemId: id, done }));
    pending.set(id, { done, sent: true, at: Date.now(), timer: setTimeout(() => slowAck(id), PENDING_SLOW_MS) });
  });
  store.del(outboxKey());
  if (missing) toast('חלק מהסימונים לא נשמרו', { kind: 'error' });
  render();
}

/* ================= categories (§6.2.1) ================= */
function aisleOf(cat) {
  if (!CAT) return null;
  if (cat.key && CAT.byId(cat.key)) return cat.key;
  return CAT.idForName(cat.name);
}
function rank(cat) { const id = aisleOf(cat); return !id ? 50 : id === 'other' ? 99 : (CAT.byId(id).order || 50); }
function emojiOf(cat) { const id = aisleOf(cat); return id ? CAT.byId(id).emoji : '🏷️'; }
function keyForCat(cat) { return aisleOf(cat) || 'cat:' + cat.name; }
function keyName(key) {
  if (!key) return '';
  if (key.startsWith('cat:')) return key.slice(4);
  const own = state.find(c => aisleOf(c) === key);
  if (own) return own.name;
  const t = CAT && CAT.byId(key);
  return t ? t.name : '';
}
function keyEmoji(key) { if (!key || key.startsWith('cat:') || !CAT) return '🏷️'; const t = CAT.byId(key); return t ? t.emoji : '🏷️'; }
function sortedCats() { return state.map((c, i) => ({ c, i })).sort((a, b) => rank(a.c) - rank(b.c) || a.i - b.i).map(x => x.c); }
/* where a new item goes: key = taxonomy id or 'cat:<name>' */
function targetFor(key) {
  if (!key) return {};
  if (key.startsWith('cat:')) {
    const name = key.slice(4), hit = state.find(c => c.name === name);
    return hit ? { catId: hit.id, catName: name } : { catName: name };
  }
  if (!CAT) return {};
  return { catKey: CAT.byId(key) ? key : 'other' };
}
function findItem(id) {
  for (const c of state) { const it = c.items.find(i => i.id === id); if (it) return { item: it, cat: c }; }
  return null;
}
function counts() {
  let total = 0, done = 0;
  state.forEach(c => c.items.forEach(it => { total++; if (isDone(it)) done++; }));
  return { total, done };
}
function collapsedSet() { const all = store.json('shop_collapsed', {}); return new Set((all && all[currentListId]) || []); }
function saveCollapsed(set) { const all = store.json('shop_collapsed', {}) || {}; all[currentListId] = [...set]; store.setJson('shop_collapsed', all); }

/* ================= list model: dwell, departure and the cart (02 §3.3, 03, DESIGN §6.4) =================
   A checked row waits where it is (the dwell), batched with its neighbours, until the thumb rests; then every
   held row leaves in one FLIP pass. "placed" remembers which container each row is rendered in, so a held row
   keeps its place while its done state already changed. */
const HOLD_CHECK = 900, HOLD_UNCHECK = 350, HOLD_LAST = 350;
const FLY_MS = 320, FLY_STAGGER = 24, FLY_STAGGER_CAP = 5;
const listEl = byId('list');
const holdIds = new Set();            // rows held in their current container (dwell)
const holdKey = new Map();            // itemId -> doneAt a held cart row keeps sorting by while it dwells
const localHolds = new Set();         // held rows this device toggled (for the off-screen return toast)
const placed = new Map();             // itemId -> 'cart' | catId: where the row is rendered now
let departAt = 0, departTimer = 0, listPointerDown = false, lastScrollAt = 0;
let animateList = false;              // false until the first real paint after load / list switch
let renderInstant = false;            // edit-mode toggles etc.: layout changes, not events (no motion)
let pendingFinisher = null;           // who completed the list, captured at toggle time (03 §8.1)
let lastFinisher = null;              // the finish this session saw (for the in-list state's branch)
let doneOpenTimer = 0;
const liveFlights = new Set();

function boxFor(item, cat) {
  if (holdIds.has(item.id) && placed.has(item.id)) return placed.get(item.id) === 'cart' ? 'cart' : cat.id;
  return isDone(item) ? 'cart' : cat.id;
}
function rowItems(cat) { return cat.items.filter(it => boxFor(it, cat) === cat.id); }
function sectionVisible(cat) { return editing || rowItems(cat).length > 0; }
function cartEntries() {
  const out = [];
  sortedCats().forEach((c, ci) => c.items.forEach((it, ii) => {
    if (boxFor(it, c) === 'cart') out.push({ it, c, ci, ii, at: holdKey.has(it.id) ? holdKey.get(it.id) : (+it.doneAt || 0) });
  }));
  out.sort((a, b) => {
    if (a.at && b.at) return b.at - a.at;              // newest first
    if (a.at !== b.at) return a.at ? -1 : 1;            // stamped before legacy (no doneAt)
    return a.ci - b.ci || a.ii - b.ii;                  // legacy: aisle order, then stored order
  });
  return out;
}
function cartCount() { let n = 0; state.forEach(c => c.items.forEach(it => { if (boxFor(it, c) === 'cart') n++; })); return n; }
function allDoneNow() { let n = 0, d = 0; state.forEach(c => c.items.forEach(it => { n++; if (isDone(it)) d++; })); return n > 0 && n === d; }
function animNow() { return animateList && !renderInstant && stateLoaded; }

function hold(id, ms, sortAt) {
  holdIds.add(id);
  if (sortAt != null) holdKey.set(id, sortAt);
  departAt = Math.max(departAt, performance.now() + ms);
  clearTimeout(departTimer);
  departTimer = setTimeout(tryDepart, Math.max(0, departAt - performance.now()));
}
function tryDepart() {
  departTimer = 0;
  if (!holdIds.size) { departAt = 0; return; }
  if (listPointerDown || performance.now() - lastScrollAt < 250) { departTimer = setTimeout(tryDepart, 250); return; }
  departNow();
}
function departNow() {
  clearTimeout(departTimer); departTimer = 0; departAt = 0;
  if (!holdIds.size) return;
  const before = cartCount();
  const refocus = focusPlan();
  const local = new Set(localHolds);
  holdIds.clear(); holdKey.clear(); localHolds.clear();
  if (pendingFinisher && allDoneNow() && !doneFired) lastFinisher = pendingFinisher;
  const res = render({ departing: true, local });
  if (refocus) refocus();
  afterDepart(cartCount() - before, res && res.flewCart);
}
function clearHolds() { clearTimeout(departTimer); departTimer = 0; departAt = 0; holdIds.clear(); holdKey.clear(); localHolds.clear(); }
listEl.addEventListener('pointerdown', () => { listPointerDown = true; }, { passive: true });
['pointerup', 'pointercancel'].forEach(t => window.addEventListener(t, () => { listPointerDown = false; }, { passive: true }));
window.addEventListener('scroll', () => { lastScrollAt = performance.now(); finishFlights(); }, { passive: true });

/* keyboard focus across a move (03 §5.4): focus stays in the list, it doesn't follow the item to the bottom */
function focusPlan() {
  const ae = document.activeElement;
  if (!ae || !ae.classList || !ae.classList.contains('item-main')) return null;
  let fv = false; try { fv = ae.matches(':focus-visible'); } catch (e) {}
  if (!fv) return null;
  const li = ae.closest('li.item');
  if (!li || !holdIds.has(li.dataset.id)) return null;
  const inCart = el => !!el.closest('[data-box="cart"]');
  const fromCart = inCart(li);
  const rows = [...listEl.querySelectorAll('li.item[data-id]')];
  const after = rows.slice(rows.indexOf(li) + 1).filter(r => !holdIds.has(r.dataset.id) && inCart(r) === fromCart).map(r => r.dataset.id);
  return () => {
    if (li.isConnected && inCart(li) === fromCart) return;
    for (const id of after) { const r = rowEl(id); if (r && inCart(r) === fromCart) { r.querySelector('.item-main').focus({ preventScroll: true }); return; } }
    const h = byId('ah-cart'); if (h) h.focus({ preventScroll: true });
  };
}

/* counts, pill and the all-done moment run once per departure (03 §6.1, §8) */
function bump(node, peak) {
  if (reduced || !node || !node.isConnected) return;
  node.getAnimations().forEach(a => a.cancel());
  node.animate([{ transform: 'scale(1)' }, { transform: `scale(${peak})`, offset: 0.4 }, { transform: 'scale(1)' }],
    { duration: peak > 1.1 ? 220 : 260, easing: 'cubic-bezier(0.23, 1, 0.32, 1)' });
}
function cartArrival() {
  bump(cartSec && cartSec.querySelector('.cart-count'), 1.12);
  if (!cartPill.hidden && !cartPill.hasAttribute('data-hidden')) bump(cartPill, 1.08);
}
function afterDepart(delta, flewCart) {
  if (delta > 0 && !flewCart) cartArrival();
  if (delta >= 2) announce(`${delta} מוצרים עברו לעגלה`);
  syncCartPill();
  if (pendingFinisher && allDoneNow() && !doneFired) {
    doneFired = true;
    const f = pendingFinisher; pendingFinisher = null; lastFinisher = f;
    announce('הכול בעגלה');
    if (window.scrollY > 0) window.scrollTo({ top: 0, behavior: reduced ? 'auto' : 'smooth' });
    clearTimeout(doneOpenTimer);
    doneOpenTimer = setTimeout(() => { if (allDoneNow() && !Sheet.isOpen('doneModal')) openDone(f); }, 350);   // 320 ms move + 30
  }
}

/* ================= FLIP (02 §6.3 + 03 §5 flight + 07 §6.4 re-sort) ================= */
function finishFlights() { liveFlights.forEach(a => { try { a.finish(); } catch (e) {} }); }
function onScreen(r) { return r.bottom > 0 && r.top < innerHeight && r.height > 0; }
function visibleBand() {
  const top = navEl.getBoundingClientRect().bottom;
  const bottom = addBar.hidden ? innerHeight : abForm.getBoundingClientRect().top - 8;
  return { top, bottom };
}
function canFly(f, l, toCart, b) {
  if (reduced || editing) return false;
  if (toCart && cartSec && cartSec.hasAttribute('data-collapsed')) return false;
  const inside = r => r.top >= b.top - 1 && r.bottom <= b.bottom + 1;
  return inside(f) && inside(l) && Math.abs(l.top - f.top) <= 0.75 * innerHeight;
}
function isOwnAnim(a) {
  return !((window.CSSAnimation && a instanceof CSSAnimation) || (window.CSSTransition && a instanceof CSSTransition));
}
function flip(mutate, o) {
  o = o || {};
  if (!animNow() || appEl.hidden) { mutate(); return { flewCart: false }; }
  finishFlights();
  const rows = [...listEl.querySelectorAll('li.item[data-id]')];
  const first = new Map(), snap = new Map();
  for (const el of rows) {
    const r = el.getBoundingClientRect();
    first.set(el.dataset.id, { r, box: el.parentNode && el.parentNode.dataset.box, el });
    if (onScreen(r)) snap.set(el.dataset.id, el.cloneNode(true));
  }
  const live = new Set(); state.forEach(c => c.items.forEach(it => live.add(it.id)));
  const navB = navEl.getBoundingClientRect().bottom;
  const anchor = rows.find(el => { const r = first.get(el.dataset.id).r; return r.top >= navB && r.top < innerHeight && !holdIds.has(el.dataset.id) && live.has(el.dataset.id); });
  mutate();
  // keep what the user is looking at still (rows that left above the viewport would shift it)
  if (anchor && anchor.isConnected && first.get(anchor.dataset.id).box === (anchor.parentNode && anchor.parentNode.dataset.box)) {
    const d = anchor.getBoundingClientRect().top - first.get(anchor.dataset.id).r.top;
    if (Math.abs(d) > 1 && !o.regroup) window.scrollBy(0, d);
  }
  const now = listEl.querySelectorAll('li.item[data-id]');
  now.forEach(el => el.getAnimations().forEach(a => { if (isOwnAnim(a)) a.cancel(); }));
  const band = visibleBand();
  const departed = [];
  const crossers = [];
  let flewCart = false;
  const ease = o.regroup ? 'cubic-bezier(0.77, 0, 0.175, 1)' : 'cubic-bezier(0.32, 0.72, 0, 1)';
  now.forEach(el => {
    const id = el.dataset.id, f = first.get(id);
    if (!f) return;                                       // a new row: the fresh tint is its entrance
    const last = el.getBoundingClientRect();
    const box = el.parentNode.dataset.box;
    if (f.box !== box) { departed.push(f.r); crossers.push({ el, f, last, toCart: box === 'cart' }); return; }
    const dx = f.r.left - last.left, dy = f.r.top - last.top;
    if (Math.abs(dy) < 1 && Math.abs(dx) < 1) return;
    if (!onScreen(f.r) && !onScreen(last)) return;
    el.animate([{ transform: `translate(${dx}px, ${dy}px)` }, { transform: 'none' }], { duration: reduced ? 0 : 320, easing: ease });
  });
  // flights newest-checked first (they land at the top of the cart first)
  crossers.sort((a, b) => a.last.top - b.last.top);
  let k = 0;
  const returned = [];
  crossers.forEach(c => {
    if (!c.toCart && o.local && o.local.has(c.el.dataset.id) && (c.last.bottom <= band.top || c.last.top >= band.bottom)) {
      const hit = findItem(c.el.dataset.id);
      if (hit) returned.push(hit);
    }
    const src = snap.get(c.el.dataset.id);
    if (src && canFly(c.f.r, c.last, c.toCart, band)) {
      fly(src, c.f.r, c.last, c.el, k++, o);
      if (c.toCart) flewCart = true;
    } else {
      if (src) makeGhost(src, c.f.r);
      enter(c.el, c.last, o);
    }
  });
  // a row I sent back from the cart landed off-screen: don't scroll, say where it went (02 §3.4)
  if (returned.length === 1) toast(`"${returned[0].item.name}" חזר ל${returned[0].cat.name}`, { ms: 2000 });
  else if (returned.length > 1) toast(`${returned.length} מוצרים חזרו לרשימה`, { ms: 2000 });
  for (const [id, f] of first) {                         // rows that left the list (deleted, cleared)
    if (f.el.isConnected) continue;
    departed.push(f.r);
    if (snap.has(id)) makeGhost(snap.get(id), f.r);
  }
  // tap-through guard (C6): a row that slid into a vacated slot ignores commits for a moment
  if (departed.length) {
    movedIds = new Set();
    now.forEach(el => {
      const r = el.getBoundingClientRect();
      if (departed.some(d => r.top < d.bottom - 4 && r.bottom > d.top + 4)) movedIds.add(el.dataset.id);
    });
    tapThroughUntil = performance.now() + 320 + TAP_THROUGH_MS;
  }
  return { flewCart };
}
function fly(src, first, last, el, i, o) {
  const g = src.cloneNode(true);
  g.classList.add('ghost', 'is-flying'); g.removeAttribute('data-id'); g.setAttribute('aria-hidden', 'true');
  g.classList.remove('is-pressed');
  Object.assign(g.style, { position: 'fixed', top: first.top + 'px', left: first.left + 'px', width: first.width + 'px', height: first.height + 'px', margin: '0', pointerEvents: 'none', zIndex: 'var(--z-fly)' });
  document.body.appendChild(g);
  const dx = last.left - first.left, dy = last.top - first.top, delay = Math.min(i, FLY_STAGGER_CAP) * FLY_STAGGER;
  const shadow = getComputedStyle(html).getPropertyValue('--shadow-2').trim() || 'none';
  const lift = o.regroup ? 1.01 : 1.02;
  const a = g.animate([
    { transform: 'translate(0,0) scale(1)', boxShadow: 'none', opacity: 1 },
    { transform: `translate(${dx * 0.3}px,${dy * 0.3}px) scale(${lift})`, boxShadow: shadow, opacity: 1, offset: 0.3 },
    { transform: `translate(${dx * 0.97}px,${dy * 0.97}px) scale(1)`, boxShadow: 'none', opacity: 1, offset: 0.7 },
    { transform: `translate(${dx}px,${dy}px) scale(1)`, boxShadow: 'none', opacity: 0 }],
  { duration: FLY_MS, delay, easing: o.regroup ? 'cubic-bezier(0.77, 0, 0.175, 1)' : 'cubic-bezier(0.32, 0.72, 0, 1)', fill: 'both' });
  el.animate([{ opacity: 0 }, { opacity: 0, offset: 0.7 }, { opacity: 1 }], { duration: FLY_MS, delay, easing: 'linear', fill: 'backwards' });
  liveFlights.add(a);
  let ended = false;
  const done = () => {
    if (ended) return; ended = true;
    liveFlights.delete(a); g.remove();
    if (!el.isConnected) return;
    if (el.closest('[data-box="cart"]')) cartArrival(); else land(el, o.regroup);
  };
  a.finished.then(done, done);
}
function makeGhost(src, r) {
  const g = src.cloneNode(true);
  g.classList.add('ghost'); g.classList.remove('is-pressed'); g.removeAttribute('data-id'); g.setAttribute('aria-hidden', 'true');
  Object.assign(g.style, { position: 'fixed', top: r.top + 'px', left: r.left + 'px', width: r.width + 'px', height: r.height + 'px', margin: '0', pointerEvents: 'none', zIndex: 'var(--z-fly)' });
  document.body.appendChild(g);
  const a = g.animate(reduced ? [{ opacity: 1 }, { opacity: 0 }] : [{ opacity: 1, transform: 'scale(1)' }, { opacity: 0, transform: 'scale(0.98)' }],
    { duration: reduced ? 120 : 180, easing: 'cubic-bezier(0.23, 1, 0.32, 1)', fill: 'forwards' });
  a.finished.then(() => g.remove(), () => g.remove());
}
function enter(el, last, o) {
  const toCart = !!el.closest('[data-box="cart"]');
  if (!toCart) land(el, o && o.regroup);
  if (!onScreen(last)) return;
  const y = toCart ? -8 : 8;                             // into the cart from above; back to an aisle from below
  el.animate(reduced ? [{ opacity: 0 }, { opacity: 1 }] : [{ opacity: 0, transform: `translateY(${y}px)` }, { opacity: 1, transform: 'none' }],
    { duration: reduced ? 150 : 240, delay: reduced ? 0 : 80, easing: 'cubic-bezier(0.23, 1, 0.32, 1)', fill: 'backwards' });
}
function land(el, regroup) {                             // "it came back here" tint: --row-land fading out
  el.setAttribute('data-land', regroup ? 'regroup' : '');
  if (regroup) el.setAttribute('data-landed', 'regroup'); else el.removeAttribute('data-landed');
  requestAnimationFrame(() => requestAnimationFrame(() => el.removeAttribute('data-land')));
  clearTimeout(el._landT);
  if (regroup) el._landT = setTimeout(() => el.removeAttribute('data-landed'), 1200);   // 200 ms hold + 900 ms fade
}

/* ================= render ================= */
let cartSec = null;
function render(o) {
  o = o || {};
  const prevInstant = renderInstant;
  if (o.instant) renderInstant = true;
  let res = null;
  try {
    renderHeader();
    res = flip(() => { renderRegroup(); renderList(); }, o);
  } finally { renderInstant = prevInstant; }
  syncCartPill();
  return res;
}

function listTitle() {
  const cur = myLists.find(l => l.id === currentListId);
  return cur ? cur.title : 'רשימת קניות';
}
let newFacePhone = null;
function renderHeader() {
  const { total, done } = counts();
  const name = (currentUser && currentUser.name) || '';
  const initial = (name.trim()[0] || (currentUser && currentUser.phone ? '#' : '?'));
  byId('userName').textContent = initial;
  byId('accountAvatar').textContent = initial;
  byId('accountName').textContent = name || 'החשבון שלי';
  byId('accountPhone').textContent = currentUser && currentUser.phone ? fmtPhone(currentUser.phone) : '';
  const title = listTitle();
  byId('listTitle').textContent = title;
  byId('navTitleMain').textContent = title;
  byId('navTitleSub').textContent = total ? `${done} מתוך ${total}` : '';
  const sw = byId('listSwitch');
  const multi = myLists.length >= 2;
  sw.setAttribute('aria-disabled', multi ? 'false' : 'true');
  sw.setAttribute('aria-label', multi ? `${title}. מעבר בין הרשימות שלי` : title);
  document.title = title === 'רשימת קניות' ? 'רשימת קניות' : `${title} · רשימת קניות`;
  let text;
  if (editing) text = 'מצב עריכה';
  else if (!stateLoaded) text = 'טוען את הרשימה…';
  else if (!total) text = 'אין עדיין מוצרים';
  else if (done === total) text = 'הכול בעגלה';
  else text = `${done} מתוך ${total} בעגלה`;
  byId('progress').textContent = text;
  // the text follows the tap; the line follows the departure (03 §7)
  byId('progressFill').style.setProperty('--p', total ? cartCount() / total : 0);
  // facepile / invite pill
  const me = currentUser && currentUser.phone;
  const members = (listMembers || []).filter(m => m && m.phone);
  const others = members.filter(m => m.phone !== me);
  const pile = byId('membersBtn'), invite = byId('invitePill');
  if (others.length) {
    const shown = members.slice(0, 3);
    pile.innerHTML = shown.map(m => `<span class="face${m.phone === newFacePhone ? ' is-new' : ''}" data-g="${m.gender === 'f' ? 'f' : 'm'}">${esc((m.name || '?').trim()[0] || '?')}</span>`).join('') +
      (members.length > 3 ? `<span class="face face--more">+${members.length - 3}</span>` : '');
    pile.setAttribute('aria-label', members.length === 2 ? 'שני משתתפים ברשימה' : `${members.length} משתתפים ברשימה`);
    pile.hidden = false; invite.hidden = true;
  } else { pile.hidden = true; invite.hidden = !stateLoaded && !cacheBoot; }
  newFacePhone = null;
  // edit toggle
  const eb = byId('editBtn');
  eb.textContent = editing ? 'סיום' : 'עריכה';
  eb.setAttribute('aria-pressed', editing ? 'true' : 'false');
  byId('app').classList.toggle('is-editing', editing);
  // ⋯ sheet values
  byId('menuMembersCount').textContent = members.length ? String(members.length) : '';
  byId('menuLists').hidden = !multi;
  byId('clearDoneBtn').hidden = !done;
  byId('clearDoneCount').textContent = done ? String(done) : '';
  byId('resetBtn').hidden = !total;
  const iAmOwner = me && me === currentListOwner;
  byId('menuLeaveLabel').textContent = iAmOwner ? 'מחיקת הרשימה' : 'עזיבת הרשימה';
  byId('menuLeaveIcon').innerHTML = `<use href="#${iAmOwner ? 'i-trash' : 'i-logout'}"/>`;
  byId('menuLeaveIcon').classList.toggle('icon--dir', !iAmOwner);
  byId('menuLeave').hidden = !currentListOwner;
  byId('dangerGroup').hidden = !done && !total && !currentListOwner;
  renderPriceEntry();
}

function skeleton() {
  const row = '<div class="skel-row"><span class="skel-dot"></span><span class="skel-line" style="inline-size:55%"></span></div>';
  const sec = (n, w) => `<div class="skel-sec skel" aria-hidden="true"><div class="skel-head"><span class="skel-tile"></span><span class="skel-line" style="inline-size:${w}%"></span></div><div class="skel-card">${row.repeat(n)}</div></div>`;
  return sec(3, 30) + sec(2, 40) + sec(2, 25);
}

/* section enter / leave (07 §5.3): grid rows 0fr ↔ 1fr + opacity; a leaving section that gets an item back reverses */
function playEnter(el) {
  if (reduced) { el.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 150, easing: 'ease' }); return; }
  el.classList.add('is-entering');
  void el.offsetHeight;
  requestAnimationFrame(() => el.classList.remove('is-entering'));
}
function playLeave(el) {
  el.classList.add('is-leaving');
  clearTimeout(el._lt);
  el._lt = setTimeout(() => { if (el.classList.contains('is-leaving')) el.remove(); }, reduced ? 160 : 330);
}
function setCollapsed(sec, c) {
  sec.toggleAttribute('data-collapsed', !!c);
  sec.querySelector('.aisle-btn').setAttribute('aria-expanded', c ? 'false' : 'true');
  sec.querySelector('.aisle-body').inert = !!c;
}

function renderList() {
  const empty = byId('empty');
  if (!stateLoaded) {
    if (!listEl.querySelector('.skel-sec')) { listEl.innerHTML = skeleton(); cartSec = null; placed.clear(); }
    empty.hidden = true;
    return;
  }
  const { total } = counts();
  const anim = animNow();
  const pool = new Map(), claimed = new Set();
  listEl.querySelectorAll('li.item[data-id]').forEach(li => pool.set(li.dataset.id, li));
  const secs = new Map();
  [...listEl.children].forEach(el => { if (el.dataset && el.dataset.key) secs.set(el.dataset.key, el); else if (el.id !== 'addCatRow') el.remove(); });
  const collapsed = collapsedSet();
  let prev = null;
  const place = el => {
    let want = prev ? prev.nextSibling : listEl.firstChild;
    while (want && want !== el && want.classList && want.classList.contains('is-leaving')) want = want.nextSibling;
    if (want !== el) listEl.insertBefore(el, want);
    prev = el;
  };
  // in-list "הכול בעגלה" state (03 §8.3): every row has landed in the cart
  const showDone = total > 0 && !editing && state.every(c => c.items.every(it => boxFor(it, c) === 'cart'));
  let at = secs.get('done');
  if (showDone) {
    const isNew = !at || at.classList.contains('is-leaving');
    if (!at) at = buildAllTaken();
    at.classList.remove('is-leaving');
    patchAllTaken(at);
    place(at);
    if (isNew && anim) playEnter(at);
  } else if (at && !at.classList.contains('is-leaving')) { if (anim) playLeave(at); else at.remove(); }
  const seen = new Set();
  for (const cat of sortedCats()) {
    if (!sectionVisible(cat)) continue;
    const key = 'c:' + cat.id;
    let sec = secs.get(key);
    const isNew = !sec || sec.classList.contains('is-leaving');
    if (!sec) sec = buildSection(cat);
    sec.classList.remove('is-leaving');
    patchSection(sec, cat, collapsed.has(key), pool, claimed);
    place(sec);
    if (isNew && anim) playEnter(sec);
    seen.add(key);
  }
  secs.forEach((el, key) => {
    if (key === 'cart' || key === 'done' || seen.has(key) || el.classList.contains('is-leaving')) return;
    if (anim) playLeave(el); else el.remove();
  });
  // edit mode: "＋ מחלקה חדשה" after the last aisle (before the cart)
  let addRow = byId('addCatRow');
  if (editing) {
    if (!addRow) {
      addRow = document.createElement('button');
      addRow.type = 'button'; addRow.id = 'addCatRow'; addRow.className = 'add-cat-row';
      addRow.innerHTML = `${icon('i-cat-add')}<span>מחלקה חדשה</span>`;
      addRow.addEventListener('click', addCategoryFlow);
    }
    place(addRow);
  } else if (addRow) addRow.remove();
  renderCart(pool, claimed, anim);
  pool.forEach((li, id) => { if (!claimed.has(id)) li.remove(); });
  [...placed.keys()].forEach(id => { if (!claimed.has(id)) placed.delete(id); });
  empty.hidden = !(total === 0 && !editing);
  if (!animateList) requestAnimationFrame(() => requestAnimationFrame(() => { if (stateLoaded) animateList = true; }));
  requestAnimationFrame(onScrollFrame);
}

function buildSection(cat) {
  const sec = document.createElement('section');
  sec.className = 'aisle';
  sec.dataset.key = 'c:' + cat.id;
  sec.dataset.cat = cat.id;
  const bodyId = 'ab-' + cat.id;
  sec.innerHTML = `<div class="aisle-inner"><div class="aisle-head"><h2 class="aisle-h"><button class="aisle-btn" type="button" aria-expanded="true" aria-controls="${esc(bodyId)}"><span class="aisle-emoji" aria-hidden="true"></span><span class="aisle-text"><bdi class="aisle-name"></bdi><span class="aisle-peek" aria-hidden="true"></span></span><span class="aisle-count" aria-hidden="true"></span>${icon('i-chevron-down', 'aisle-chev')}</button></h2><div class="aisle-tools" hidden><button class="icon-btn" type="button" data-act="cat-rename">${icon('i-edit')}</button><button class="icon-btn danger" type="button" data-act="cat-del">${icon('i-trash')}</button></div></div><div class="aisle-body" id="${esc(bodyId)}"><div class="aisle-clip"><ul class="aisle-card items" role="list" data-box="${esc(cat.id)}"></ul></div></div></div>`;
  return sec;
}
function peekText(names) {
  return names.length > 3 ? `${names.slice(0, 3).join(' · ')} ${names.length - 3 === 1 ? 'ועוד אחד' : 'ועוד ' + (names.length - 3)}` : names.join(' · ');
}
function setText(el, txt) { if (el.textContent !== txt) el.textContent = txt; }
/* rows: one keyed reconcile per container; rows move between containers as nodes (focus and transitions survive) */
function fillBox(ul, entries, pool, claimed, inCart) {
  let prev = null;
  for (const { it, c } of entries) {
    let li = pool.get(it.id);
    if (!li) { li = document.createElement('li'); pool.set(it.id, li); }
    patchRow(li, it, c, inCart);
    claimed.add(it.id);
    placed.set(it.id, inCart ? 'cart' : c.id);
    const want = prev ? prev.nextSibling : ul.firstChild;
    if (want !== li) ul.insertBefore(li, want);
    prev = li;
  }
  let x = prev ? prev.nextSibling : ul.firstChild;
  while (x) { const nx = x.nextSibling; x.remove(); x = nx; }
}
function patchSection(sec, cat, isCollapsed, pool, claimed) {
  const remaining = cat.items.filter(it => !isDone(it));
  const n = remaining.length;
  setText(sec.querySelector('.aisle-emoji'), emojiOf(cat));
  setText(sec.querySelector('.aisle-name'), cat.name);
  setText(sec.querySelector('.aisle-count'), String(n));
  const btn = sec.querySelector('.aisle-btn');
  btn.setAttribute('aria-label', n === 1 ? `${cat.name}, מוצר אחד נותר` : n ? `${cat.name}, ${n} מוצרים נותרו` : `${cat.name}, אין מוצרים שנותרו`);
  setText(sec.querySelector('.aisle-peek'), peekText(remaining.map(i => i.name)));
  setCollapsed(sec, isCollapsed);
  sec.toggleAttribute('data-empty', cat.items.length === 0);
  const tools = sec.querySelector('.aisle-tools');
  tools.hidden = !editing;
  if (editing) {
    tools.children[0].setAttribute('aria-label', `שינוי שם המחלקה ${cat.name}`);
    tools.children[1].setAttribute('aria-label', `מחיקת המחלקה ${cat.name}`);
  }
  const ul = sec.querySelector('ul.aisle-card');
  const list = rowItems(cat);
  fillBox(ul, list.map(it => ({ it, c: cat })), pool, claimed, false);
  if (editing && list.length === 0) {
    if (!sec._note) { sec._note = document.createElement('li'); sec._note.className = 'aisle-note'; }
    sec._note.textContent = cat.items.length ? 'כל המוצרים כאן כבר בעגלה' : 'אין כאן מוצרים עדיין';
    ul.appendChild(sec._note);
  }
  if (editing) {
    if (!sec._addTo) { sec._addTo = document.createElement('li'); sec._addTo.className = 'add-to'; }
    const html2 = `<button class="add-to-btn" type="button" data-act="add-to">${icon('i-plus')}<span>הוספה ל${esc(cat.name)}</span></button>`;
    if (sec._addTo._h !== html2) { sec._addTo.innerHTML = html2; sec._addTo._h = html2; }
    ul.appendChild(sec._addTo);
  }
}

/* the "בעגלה" section (03 §3): a section like the aisles, always last, keyed "cart" */
function cartOpen() { return store.get('shop_cart_open') !== '0'; }
function buildCartSection() {
  const sec = document.createElement('section');
  sec.className = 'aisle aisle--cart';
  sec.dataset.key = 'cart';
  sec.setAttribute('aria-labelledby', 'ah-cart');
  sec.innerHTML = `<div class="aisle-inner"><div class="aisle-head"><h2 class="aisle-h"><button class="aisle-btn" id="ah-cart" type="button" aria-expanded="true" aria-controls="ab-cart"><span class="aisle-emoji cart-tile" aria-hidden="true">${icon('i-cart')}</span><span class="aisle-text"><bdi class="aisle-name">בעגלה</bdi><span class="aisle-peek" aria-hidden="true"></span></span><span class="aisle-count cart-count" aria-hidden="true"></span>${icon('i-chevron-down', 'aisle-chev')}</button></h2><div class="aisle-tools" hidden><button class="cart-clear" id="cartClear" type="button" data-act="cart-clear">${icon('i-trash')}<span>ניקוי העגלה</span></button></div></div><div class="aisle-body" id="ab-cart" role="region" aria-labelledby="ah-cart"><div class="aisle-clip"><ul class="aisle-card items" role="list" data-box="cart"></ul></div></div></div>`;
  return sec;
}
function renderCart(pool, claimed, anim) {
  const entries = cartEntries();
  const n = entries.length;
  if (!n) {
    if (cartSec && cartSec.isConnected && !cartSec.classList.contains('is-leaving')) { if (anim) playLeave(cartSec); else cartSec.remove(); }
    return;
  }
  const fresh = !cartSec;
  if (fresh) { cartSec = buildCartSection(); setCollapsed(cartSec, !cartOpen()); }
  const isNew = !cartSec.isConnected || cartSec.classList.contains('is-leaving');
  cartSec.classList.remove('is-leaving');
  if (listEl.lastElementChild !== cartSec) listEl.appendChild(cartSec);
  if (isNew && anim) playEnter(cartSec);
  setCollapsed(cartSec, !cartOpen());
  setText(cartSec.querySelector('.cart-count'), String(n));
  byId('ah-cart').setAttribute('aria-label', n === 1 ? 'בעגלה, מוצר אחד' : `בעגלה, ${n} מוצרים`);
  setText(cartSec.querySelector('.aisle-peek'), peekText(entries.map(e => e.it.name)));
  cartSec.querySelector('.aisle-tools').hidden = !editing;
  fillBox(cartSec.querySelector('ul[data-box="cart"]'), entries, pool, claimed, true);
}
function toggleCart() {
  if (holdIds.size) departNow();
  if (!cartSec) return;
  const open = !cartOpen();
  store.set('shop_cart_open', open ? '1' : '0');
  setCollapsed(cartSec, !open);
  syncCartPill();
  if (open) setTimeout(() => {
    if (!cartSec || !cartSec.isConnected) return;
    const b = cartSec.querySelector('.aisle-body').getBoundingClientRect();
    if (b.bottom > visibleBand().bottom) scrollToCart();
  }, reduced ? 0 : 300);
}
function scrollToCart() {
  if (!cartSec || !cartSec.isConnected) return;
  const top = cartSec.getBoundingClientRect().top + window.scrollY - (navEl.offsetHeight || 44) + 1;
  window.scrollTo({ top: Math.max(0, top), behavior: reduced ? 'auto' : 'smooth' });
}

/* in-list "הכול בעגלה" (03 §8.3) */
function buildAllTaken() {
  const el = document.createElement('div');
  el.className = 'all-taken';
  el.dataset.key = 'done';
  el.setAttribute('role', 'status');
  el.innerHTML = `<div class="at-inner"><div class="at-card">${icon('i-check', 'icon--lg at-ic')}<h2 class="at-title">הכול בעגלה</h2><p class="at-sub"></p><div class="at-actions"></div></div></div>`;
  el.addEventListener('click', e => {
    const b = e.target.closest('[data-at]');
    if (!b) return;
    const act = b.dataset.at;
    if (act === 'wa') openDone({ phone: currentUser && currentUser.phone, name: currentUser && currentUser.name, gender: myGender() }, { quiet: true });
    else if (act === 'clear') clearDoneFlow();
    else if (act === 'add') focusAddBar(null);
  });
  return el;
}
function patchAllTaken(el) {
  const me = currentUser && currentUser.phone;
  const f = lastFinisher;
  const other = !!(f && f.phone && f.phone !== me);
  const others = (listMembers || []).filter(m => m && m.phone && m.phone !== me);
  const sig = other ? 'o|' + f.phone + '|' + f.name + '|' + f.gender : 'm|' + others.length;
  if (el._sig === sig) return;
  el._sig = sig;
  const sub = el.querySelector('.at-sub'), acts = el.querySelector('.at-actions');
  if (other) {
    const first = firstName(f.name) || 'מישהו';
    sub.textContent = `${first} ${gOf(f.gender, 'סיים', 'סיימה')} את הרשימה. הזדמנות אחרונה להוסיף מוצר`;
    const text = `רגע לפני הקופות, ${g('אני מוסיף', 'אני מוסיפה')} עוד משהו לרשימה`;
    acts.innerHTML = `<button class="btn btn-primary" type="button" data-at="add">${icon('i-plus')}<span>הוספת מוצר</span></button>` +
      (/\d{6,}/.test(digits(f.phone)) ? `<a class="btn btn-wa" target="_blank" rel="noopener" href="${esc(waHref(f.phone, text))}">${icon('i-chat')}<span>לשלוח ל${esc(first)} בוואטסאפ</span></a>` : '');
  } else {
    sub.textContent = 'אפשר לגשת לקופה';
    acts.innerHTML = (others.length ? `<button class="btn btn-wa" type="button" data-at="wa">${icon('i-chat')}<span>לעדכן בוואטסאפ</span></button>` : '') +
      `<button class="btn" type="button" data-at="clear">${icon('i-trash')}<span>ניקוי העגלה</span></button>`;
  }
}

const QTY_LIMIT = 10;           // the server's LIMITS.qty
function isNumericQty(q) { return /^\d+([.,]\d+)?$/.test(String(q).trim()); }
/* ×N only for a plain number (LTR); "2 ק"ג" and words keep their own direction (dir=auto); 0 and below show nothing */
function qtyHtml(q) {
  q = String(q).trim();
  if (!q || /^[-−]?0*([.,]0*)?$/.test(q) || /^[-−]\s*\d/.test(q)) return '';
  const num = isNumericQty(q);
  const shown = num ? `<span class="qty-x" aria-hidden="true">×</span>${esc(q)}` : esc(q.length > QTY_LIMIT ? q.slice(0, QTY_LIMIT) + '…' : q);
  return `<span class="qty"><bdi dir="${num ? 'ltr' : 'auto'}">${shown}</bdi><span class="sr">, כמות ${esc(q)}</span></span>`;
}
function rowInner(item, cat, inCart) {
  const qv = qtyDraft.has(item.id) ? qtyDraft.get(item.id) : item.qty;
  const main = `<button type="button" class="item-main" role="checkbox" aria-checked="false"><span class="check" aria-hidden="true"><svg viewBox="0 0 24 24" class="tick"><path pathLength="1" d="M6.5 12.5l3.6 3.6 7.4-8.2"/></svg></span><span class="name">${esc(item.name)}</span>${editing ? '' : qtyHtml(item.qty)}${editing || inCart ? '' : rowPriceHtml(item)}</button>`;
  const thumb = item.img ? `<button type="button" class="thumb" data-act="view" aria-label="צפייה בתמונה של ${esc(item.name)}"><img src="${esc(item.img)}" alt="" width="36" height="36" loading="lazy" decoding="async">${icon('i-image')}</button>` : '';
  if (!editing) return main + thumb;
  if (inCart) return main + thumb + `<div class="item-tools"><span class="tools-spacer"></span><button type="button" class="tool del" data-act="del" aria-label="מחיקת ${esc(item.name)}">${icon('i-trash')}</button></div>`;
  const st = stepState(qv);
  const decDisabled = st.dec ? '' : ' disabled', incDisabled = st.inc ? '' : ' disabled';
  const qp = qtyParts(qv);
  const qkind = !String(qv).trim() || (qp && !qp.unit) ? '' : qp ? ' is-unit' : ' is-text';   // text: no ± (they can't change it), a wide field
  const aisleLabel = `מחלקה: ${cat.name}. העברה למחלקה אחרת`;
  const tools = `<div class="item-tools">
      <div class="stepper${qkind}" role="group" aria-label="כמות של ${esc(item.name)}">
        <button type="button" class="step" data-act="dec" aria-label="הפחתת כמות"${decDisabled}>${icon('i-minus')}</button>
        <input class="step-val" type="text" inputmode="${qkind ? 'text' : 'decimal'}" dir="${qkind ? 'auto' : 'ltr'}" enterkeyhint="done" value="${esc(qv)}" placeholder="1" aria-label="כמות" maxlength="10">
        <button type="button" class="step" data-act="inc" aria-label="הוספת כמות"${incDisabled}>${icon('i-plus')}</button>
      </div>
      <span class="tools-spacer"></span>
      <button type="button" class="tool" data-act="aisle" aria-label="${esc(aisleLabel)}"><span class="tool-emoji" aria-hidden="true">${esc(emojiOf(cat))}</span></button>
      ${pricesOn() ? `<button type="button" class="tool${item.barcode ? ' is-linked' : ''}" data-act="link" aria-label="${esc(item.barcode ? `מוצר בסופר: ${item.productName || ''}. שינוי` : `התאמה של ${item.name} למוצר בסופר`)}">${icon('i-tag')}</button>` : ''}
      <button type="button" class="tool" data-act="photo" aria-label="${item.img ? 'החלפת תמונה' : 'הוספת תמונה'}">${icon('i-camera')}</button>
      <input type="file" accept="image/*" class="photo-file" hidden tabindex="-1">
      <button type="button" class="tool del" data-act="del" aria-label="מחיקת ${esc(item.name)}">${icon('i-trash')}</button>
    </div>`;
  return main + thumb + tools;
}
function patchRow(li, item, cat, inCart) {
  const pp = !editing && !inCart ? priceFor(item) : null;
  const sig = [editing ? 1 : 0, inCart ? 1 : 0, item.name, item.qty, item.img, cat.id, editing ? emojiOf(cat) + cat.name : '',
    pricesOn() ? 1 : 0, item.barcode || '', item.productName || '', pp ? pp.p : ''].join('\u0001');
  const active = document.activeElement;
  const focusInside = li.contains(active);
  const typing = focusInside && active.classList && active.classList.contains('step-val');
  if (li._sig !== sig && !typing) {
    const hadMainFocus = focusInside && active.classList.contains('item-main');
    const keep = ['is-done', 'is-flash'].filter(c => li.classList.contains(c));
    li.className = 'item';
    keep.forEach(c => li.classList.add(c));
    li.dataset.id = item.id;
    li.innerHTML = rowInner(item, cat, inCart);
    li._sig = sig;
    const img = li.querySelector('.thumb img');
    if (img) img.onerror = () => img.parentElement.classList.add('is-broken');
    if (hadMainFocus) li.querySelector('.item-main').focus({ preventScroll: true });
  }
  li.dataset.cat = cat.id;
  li.classList.toggle('in-cart', !!inCart);
  li.classList.toggle('is-editing', editing);
  li.classList.toggle('has-thumb', !!item.img);
  const d = isDone(item);
  li.classList.toggle('is-done', d);
  const main = li.querySelector('.item-main');
  main.setAttribute('aria-checked', d ? 'true' : 'false');
  const p = pending.get(item.id);
  const queued = !!(p && !p.sent), saving = !!(p && p.sent && p.slow);
  li.toggleAttribute('data-queued', queued || saving);
  if (queued) main.setAttribute('aria-description', 'ממתין לחיבור');
  else if (saving) main.setAttribute('aria-description', 'שומר…');
  else main.removeAttribute('aria-description');
  // remote attribution caption
  const rb = remoteBy.get(item.id);
  let by = main.querySelector('.by');
  if (rb && rb.until > Date.now() && !inCart === !!rb.done) {
    const f = firstName(rb.who.name) || 'מישהו';
    const txt = rb.done ? `${f} ${gOf(rb.who.gender, 'לקח', 'לקחה')}` : `${f} ${gOf(rb.who.gender, 'החזיר', 'החזירה')}`;
    if (!by) { by = document.createElement('span'); by.className = 'by'; by.setAttribute('aria-hidden', 'true'); main.appendChild(by); }
    setText(by, txt);
  } else if (by) by.remove();
}

/* ================= list interactions ================= */
let pressTimer = 0, pressEl = null, pressStart = null;
listEl.addEventListener('pointerdown', e => {
  const main = e.target.closest('.item-main');
  if (!main || e.button > 0) return;
  pressEl = main; pressStart = { x: e.clientX, y: e.clientY };
  clearTimeout(pressTimer);
  pressTimer = setTimeout(() => { if (pressEl === main) main.classList.add('is-pressed'); }, 70);
});
listEl.addEventListener('pointermove', e => {
  if (!pressEl || !pressStart) return;
  if (Math.abs(e.clientX - pressStart.x) > 8 || Math.abs(e.clientY - pressStart.y) > 8) endPress();
}, { passive: true });
function endPress() { clearTimeout(pressTimer); if (pressEl) pressEl.classList.remove('is-pressed'); pressEl = null; pressStart = null; }
['pointerup', 'pointercancel', 'pointerleave'].forEach(t => listEl.addEventListener(t, () => setTimeout(endPress, 60)));
window.addEventListener('scroll', endPress, { passive: true });

listEl.addEventListener('click', e => {
  const btn = e.target.closest('button');
  if (!btn || !listEl.contains(btn)) return;
  const li = btn.closest('li.item');
  const sec = btn.closest('section.aisle');
  if (btn.classList.contains('item-main')) { onRowClick(li); return; }
  if (btn.classList.contains('aisle-btn')) { if (sec && sec.dataset.key === 'cart') toggleCart(); else if (sec) toggleCollapse(sec); return; }
  const act = btn.dataset.act;
  const hit = li ? findItem(li.dataset.id) : null;
  const cat = sec && sec.dataset.cat ? state.find(c => c.id === sec.dataset.cat) : null;
  switch (act) {
    case 'view': if (hit) openViewer(hit.item, btn); break;
    case 'dec': case 'inc': if (hit) stepQty(hit.item, li, act === 'inc' ? 1 : -1); break;
    case 'aisle': if (hit) moveItemFlow(hit.item, hit.cat); break;
    case 'photo': if (hit) { const f = li.querySelector('.photo-file'); f.onchange = () => uploadPhoto(hit.item, li, f.files[0]); f.value = ''; f.click(); } break;
    case 'del': if (hit) deleteItem(hit.item); break;
    case 'link': if (hit) openPicker(hit.item, btn); break;
    case 'cat-rename': if (cat) renameCatFlow(cat); break;
    case 'cat-del': if (cat) deleteCatFlow(cat); break;
    case 'add-to': if (cat) focusAddBar(keyForCat(cat)); break;
    case 'cart-clear': clearDoneFlow(); break;
  }
});
listEl.addEventListener('change', e => {
  if (!e.target.classList.contains('step-val')) return;
  const li = e.target.closest('li.item'); const hit = li && findItem(li.dataset.id);
  if (hit) commitQty(hit.item.id, e.target.value.trim().replace(',', '.'));
});
listEl.addEventListener('keydown', e => {
  if (e.key === 'Enter' && e.target.classList.contains('step-val')) { e.preventDefault(); e.target.blur(); }
});
listEl.addEventListener('input', e => { if (e.target.classList.contains('step-val')) syncStepper(e.target.closest('li.item')); });

function toggleCollapse(sec) {
  const key = sec.dataset.key;
  const set = collapsedSet();
  const willCollapse = !set.has(key);
  if (willCollapse) set.add(key); else set.delete(key);
  saveCollapsed(set);
  setCollapsed(sec, willCollapse);
}

function onRowClick(li) {
  if (!li) return;
  const id = li.dataset.id;
  const hit = findItem(id);
  if (!hit) return;
  const now = performance.now();
  if (lastCommitAt.has(id) && now - lastCommitAt.get(id) < DOUBLE_TAP_MS) return;   // accidental double tap (C6)
  if (now < tapThroughUntil && movedIds.has(id)) return;                   // a row slid under the finger
  lastCommitAt.set(id, now);
  const next = !isDone(hit.item);
  haptic(next ? 'check' : 'uncheck');
  setToggle(hit.item, next);
  const { total, done } = counts();
  if (next) announce(done === total ? `${hit.item.name} בעגלה. הכול בעגלה` : `${hit.item.name} בעגלה. נשארו ${total - done}`);
  else announce(`${hit.item.name} שוב ברשימה, ב${hit.cat.name}`);
}
/* optimistic toggle (02 §6.2): the hold is decided BEFORE the render, so the row never jumps and comes back */
function setToggle(item, done) {
  remoteBy.delete(item.id);
  const prevP = pending.get(item.id);
  if (prevP) clearTimeout(prevP.timer);
  const prevAt = +item.doneAt || 0;
  const li = rowEl(item.id);
  const inCart = !!(li && li.closest('[data-box="cart"]'));
  item.doneAt = done ? Date.now() : 0;
  const at = Date.now();
  if (canWrite()) {
    ws.send(JSON.stringify({ type: 'toggle', itemId: item.id, done }));
    pending.set(item.id, { done, sent: true, at, timer: setTimeout(() => slowAck(item.id), PENDING_SLOW_MS) });
  } else {
    outboxSet(item.id, done);
    pending.set(item.id, { done, sent: false, at, timer: 0 });
  }
  if (li) {
    if (holdIds.has(item.id) && done === inCart) { holdIds.delete(item.id); holdKey.delete(item.id); localHolds.delete(item.id); }   // reversed during its dwell: nothing moves
    else if (done !== inCart) { hold(item.id, done ? (allDoneNow() ? HOLD_LAST : HOLD_CHECK) : HOLD_UNCHECK, inCart ? prevAt : null); localHolds.add(item.id); }
  }
  if (!done) { doneFired = false; pendingFinisher = null; lastFinisher = null; clearTimeout(doneOpenTimer); }
  else if (allDoneNow() && !doneFired && Date.now() >= suppressDoneUntil) {
    pendingFinisher = { phone: currentUser && currentUser.phone, name: (currentUser && currentUser.name) || '', gender: myGender() };
  }
  render();
  if (!holdIds.size && pendingFinisher) afterDepart(0, false);
  saveCache();
}
function rowEl(id) { return listEl.querySelector(`li.item[data-id="${CSS.escape(id)}"]`); }
/* a slow ack is not a failure (C23): while the socket is open the toggle stays applied and the row shows
   "saving"; the echo reconciles it. Only a dropped socket moves it to the outbox (replayed on reconnect,
   where the server's 'init' state is the truth). A socket that stays silent for 20 s is recycled. */
function slowAck(id) {
  const p = pending.get(id);
  if (!p || !p.sent) return;
  if (!canWrite()) { requeuePending(); return; }
  if (Date.now() - p.at >= PENDING_STALL_MS) {
    requeuePending();
    try { if (ws) ws.close(); } catch (e) {}
    return;
  }
  if (!p.slow) { p.slow = true; render(); }
  p.timer = setTimeout(() => slowAck(id), PENDING_SLOW_MS);
}
function requeuePending() {
  let n = 0;
  pending.forEach((p, id) => {
    if (!p.sent) return;
    clearTimeout(p.timer);
    outboxSet(id, p.done);
    pending.set(id, { done: p.done, sent: false, at: p.at, timer: 0 });
    n++;
  });
  if (n && stateLoaded) render();
}

/* ================= cart pill (03 §6.2) ================= */
const cartPill = byId('cartPill');
let pillTimer = 0, pillN = -1;
function syncCartPill() {
  const n = cartSec && cartSec.isConnected && !cartSec.classList.contains('is-leaving') ? cartCount() : 0;
  let show = false;
  if (n && !appEl.hidden && stateLoaded && !editing) {
    const h = byId('ah-cart');
    show = !!h && h.getBoundingClientRect().top > visibleBand().bottom - 8;
  }
  if (show && (html.classList.contains('sheet-open') || document.activeElement === abInput || !abReceipt.hidden || html.hasAttribute('data-kbd'))) show = false;
  if (n && n !== pillN) {
    const el = cartPill.querySelector('.cart-pill-n');
    el.textContent = String(n);
    if (pillN > 0 && !reduced && !cartPill.hidden) el.animate([{ transform: 'translateY(8px)', opacity: 0 }, { transform: 'none', opacity: 1 }], { duration: 160, easing: 'cubic-bezier(0.23, 1, 0.32, 1)' });
    cartPill.setAttribute('aria-label', n === 1 ? 'מוצר אחד בעגלה. מעבר לעגלה' : `בעגלה ${n} מוצרים. מעבר לעגלה`);
    pillN = n;
  }
  if (show) {
    clearTimeout(pillTimer);
    if (cartPill.hidden) { cartPill.hidden = false; cartPill.setAttribute('data-hidden', ''); void cartPill.offsetHeight; }
    if (cartPill.hasAttribute('data-hidden')) cartPill.removeAttribute('data-hidden');
    html.style.setProperty('--toast-pill-lift', '60px');
  } else if (!cartPill.hidden && !cartPill.hasAttribute('data-hidden')) {
    cartPill.setAttribute('data-hidden', '');
    html.style.setProperty('--toast-pill-lift', '0px');
    clearTimeout(pillTimer);
    pillTimer = setTimeout(() => { if (cartPill.hasAttribute('data-hidden')) cartPill.hidden = true; }, 200);
  }
}
cartPill.addEventListener('click', e => {
  if (holdIds.size) departNow();
  if (!cartOpen()) { store.set('shop_cart_open', '1'); if (cartSec) setCollapsed(cartSec, false); }
  scrollToCart();
  if (e.detail === 0) { const h = byId('ah-cart'); if (h) h.focus({ preventScroll: true }); }
});
if (window.MutationObserver) new MutationObserver(() => syncCartPill()).observe(html, { attributes: true, attributeFilter: ['class', 'data-kbd'] });

/* ================= edit tools (§6.3.7, §6.2.7) ================= */
byId('editBtn').addEventListener('click', () => setEditing(!editing));
function setEditing(on) {
  if (holdIds.size) departNow();          // rows settle first; edit mode is layout, not an event
  editing = on;
  render({ instant: true });
}
document.addEventListener('keydown', e => {
  if (e.key === 'Escape' && !e.defaultPrevented && editing && !Sheet.top() && !e.isComposing && document.activeElement !== byId('abInput')) setEditing(false);
});

/* +/− only ever changes a number it understands (C22): empty, a plain number, or a number with a short unit
   ("2 ק"ג" → "3 ק"ג"). Words, fractions ("חצי", "1/2") and huge values keep their text; the buttons disable. */
const QTY_STEP_MAX = 999;
const qtyTimers = new Map();
function qtyParts(q) {
  q = String(q == null ? '' : q).trim();
  if (!q) return { n: 1, sep: '', unit: '', empty: true };
  const m = q.match(/^(\d{1,3}(?:[.,]\d{1,2})?)(\s*)(\D{1,6})?$/);
  if (!m) return null;
  const n = parseFloat(m[1].replace(',', '.'));
  if (!(n >= 0) || n > QTY_STEP_MAX || (n === 0 && m[3])) return null;
  return { n, sep: m[3] ? m[2] : '', unit: (m[3] || '').trim(), empty: false };
}
function qtyStepped(q, delta) {
  const p = qtyParts(q);
  if (!p) return null;
  const n = Math.round((p.n + delta) * 100) / 100;
  if (n > QTY_STEP_MAX) return null;
  let out;
  if (p.unit) { if (n <= 0) return null; out = String(n) + (p.sep || ' ') + p.unit; }
  else if (delta < 0 && n <= 1) out = n >= 1 ? '' : n > 0 ? String(n) : '';
  else out = String(n);
  if (out.length > QTY_LIMIT) return null;
  return out === String(q).trim() ? null : out;
}
function stepState(q) { const p = qtyParts(q); return { dec: !!p && !p.empty && qtyStepped(q, -1) !== null, inc: !!p && qtyStepped(q, 1) !== null }; }
function syncStepper(li) {
  const inp = li && li.querySelector('.step-val');
  if (!inp) return;
  const st = stepState(inp.value);
  li.querySelector('[data-act="dec"]').disabled = !st.dec;
  li.querySelector('[data-act="inc"]').disabled = !st.inc;
}
function stepQty(item, li, delta) {
  const inp = li.querySelector('.step-val');
  const out = qtyStepped(inp.value, delta);
  if (out === null) { syncStepper(li); return; }
  inp.value = out;
  syncStepper(li);
  haptic('step');
  qtyDraft.set(item.id, out);
  clearTimeout(qtyTimers.get(item.id));
  qtyTimers.set(item.id, setTimeout(() => commitQty(item.id, out), 500));
}
const qtySentAt = new Map();    // itemId -> when the last setQty went out (a draft the server never echoes back expires)
function commitQty(id, qty) {
  clearTimeout(qtyTimers.get(id));
  qty = String(qty == null ? '' : qty).trim().slice(0, QTY_LIMIT);   // exactly what the server stores, so the echo matches
  qtyDraft.set(id, qty);
  qtySentAt.set(id, Date.now());
  if (!send({ type: 'setQty', itemId: id, qty })) { qtyDraft.delete(id); qtySentAt.delete(id); render(); }
}
function deleteItem(item) {
  if (!canWrite()) { toast('אין קליטה, השינוי לא נשמר', { kind: 'error' }); return; }
  lastDestructive = { label: 'item', name: item.name };
  send({ type: 'deleteItem', itemId: item.id });
}
async function renameCatFlow(cat) {
  if (!canWrite()) { toast('אין קליטה, השינוי לא נשמר', { kind: 'error' }); return; }
  await askText('שינוי שם המחלקה', cat.name, 'שמירה', {
    validate: v => state.some(c => c !== cat && c.name === v) ? 'כבר יש מחלקה בשם הזה' : null,
    commit: async v => {
      if (v === cat.name) return null;
      const r = await sendAwait({ type: 'renameCat', catId: cat.id, name: v });
      return r ? r.message : null;
    },
  });
}
async function deleteCatFlow(cat) {
  const n = cat.items.length;
  const ok = n ? await askConfirm(`למחוק את "${cat.name}"?`, n === 1 ? 'המחלקה והמוצר שבה יימחקו מהרשימה אצל כל המשתתפים.' : `המחלקה ו-${n} המוצרים שבה יימחקו מהרשימה אצל כל המשתתפים.`, 'מחיקה') : true;
  if (!ok) return;
  lastDestructive = { label: 'cat' };
  send({ type: 'deleteCat', catId: cat.id });
}
async function addCategoryFlow() {
  if (!canWrite()) { toast('אין קליטה, השינוי לא נשמר', { kind: 'error' }); return; }
  const present = new Set(state.map(aisleOf).filter(Boolean));
  const chips = CAT ? CAT.CATEGORIES.filter(c => !present.has(c.id)).sort((a, b) => a.order - b.order).map(c => ({ label: c.name, emoji: c.emoji, value: c.name })) : [];
  let existing = null;
  const n = await askText('מחלקה חדשה', '', 'הוספה', {
    chips,
    validate: v => (state.some(c => c.name === v) ? 'כבר יש מחלקה בשם הזה' : null),
    commit: async v => {
      const k = CAT && CAT.idForName(v);
      if (k && present.has(k)) { existing = k; return null; }               // already on the list: go there
      const r = await sendAwait({ type: 'addCat', name: v });
      if (r && r.error === 'aisle_exists') { existing = k || null; return null; }
      return r ? r.message : null;
    },
  });
  if (!n) return;
  if (existing) { revealAisle(existing, n); return; }
  toast(`המחלקה "${n}" נוספה`, { kind: 'success' });
}
/* "that aisle is already here": open it, bring it into view and flash its header */
function revealAisle(key, typed) {
  const cat = state.find(c => aisleOf(c) === key) || state.find(c => c.name === typed);
  const sec = cat && listEl.querySelector(`section.aisle[data-cat="${CSS.escape(cat.id)}"]`);
  toast(cat ? `"${cat.name}" כבר ברשימה` : 'המחלקה הזאת כבר קיימת ברשימה');
  if (!sec) return;
  if (sec.hasAttribute('data-collapsed')) { const set = collapsedSet(); set.delete(sec.dataset.key); saveCollapsed(set); setCollapsed(sec, false); }
  sec.scrollIntoView({ block: 'start', behavior: reduced ? 'auto' : 'smooth' });
  const head = sec.querySelector('.aisle-btn');
  if (head && !reduced) head.animate([{ backgroundColor: 'var(--accent-tint)' }, { backgroundColor: 'transparent' }], { duration: 1200, delay: 250, easing: 'cubic-bezier(0.23,1,0.32,1)', fill: 'backwards' });
}
/* maps keyed by what people type: no prototype ("constructor", "toString" are product names here) */
function ownMap(v) { const m = Object.create(null); if (v && typeof v === 'object' && !Array.isArray(v)) Object.keys(v).forEach(k => { m[k] = v[k]; }); return m; }
function aisleFix() { return ownMap(store.json('shop_aisle_fix', null)); }
function validFixKey(k) { return typeof k === 'string' && (validAisle(k) || (k.startsWith('cat:') && k.length > 4)); }
function fixFor(name) { const f = aisleFix()[normName(name)]; return validFixKey(f) ? f : null; }
function normName(s) { return CAT ? CAT.normalize(s) : String(s || '').trim().toLowerCase(); }
function rememberAisle(name, key) {
  const m = aisleFix(); const k = normName(name); if (!k) return;
  delete m[k]; m[k] = key;
  const keys = Object.keys(m); if (keys.length > 300) keys.slice(0, keys.length - 300).forEach(x => delete m[x]);
  store.setJson('shop_aisle_fix', m);
}
async function moveItemFlow(item, cat) {
  if (!canWrite()) { toast('אין קליטה, השינוי לא נשמר', { kind: 'error' }); return; }
  const key = await pickAisle({ title: 'לאיזו מחלקה להעביר?', sub: item.name, current: keyForCat(cat) });
  moveItemTo(item, cat, key);
}
function moveItemTo(item, cat, key) {
  if (!key || key === keyForCat(cat)) return false;
  const t = targetFor(key);
  if (!t.catKey && !t.catId && !t.catName) return false;
  if (!send({ type: 'moveItem', itemId: item.id, ...t })) return false;
  rememberAisle(item.name, key);
  toast(`${item.name} · עכשיו ב${keyName(key)}`);
  return true;
}
/* aisle picker: resolves a key (taxonomy id or 'cat:<name>') or null */
function pickAisle(o) {
  return new Promise(resolve => {
    let result = null;
    byId('aisleSheet-title').textContent = o.title || 'באיזו מחלקה?';
    const sub = byId('aisleSheetSub'); sub.textContent = o.sub || ''; sub.hidden = !o.sub;
    const tiles = [];
    if (CAT) CAT.CATEGORIES.slice().sort((a, b) => a.order - b.order).forEach(c => tiles.push({ key: c.id, name: keyName(c.id) || c.name, emoji: c.emoji }));
    state.forEach(c => { if (!aisleOf(c)) tiles.push({ key: 'cat:' + c.name, name: c.name, emoji: '🏷️' }); });
    const grid = byId('aisleGrid');
    grid.innerHTML = tiles.map(t => `<button type="button" class="aisle-tile" role="radio" aria-checked="${t.key === o.current}" data-key="${esc(t.key)}"><span class="e" aria-hidden="true">${esc(t.emoji)}</span><span>${esc(t.name)}</span></button>`).join('') +
      (o.removable ? `<button type="button" class="aisle-tile is-remove" data-key="__remove__">${icon('i-trash')}<span>להסיר מהרשימה</span></button>` : '');
    grid.onclick = e => { const b = e.target.closest('.aisle-tile'); if (!b) return; result = b.dataset.key; grid.querySelectorAll('.aisle-tile').forEach(x => x.setAttribute('aria-checked', x === b ? 'true' : 'false')); setTimeout(() => Sheet.close('aisleSheet', 'button'), reduced ? 0 : 120); };
    const cur = grid.querySelector('[aria-checked="true"]');
    Sheet.open('aisleSheet', { initialFocus: cur || 'sheet', onClose: () => resolve(result) });
    if (cur) cur.scrollIntoView({ block: 'nearest' });
  });
}
function resizeImage(file) {
  return new Promise((resolve, reject) => {
    setTimeout(() => reject(new Error('image decode timeout')), 20000);
    const r = new FileReader();
    r.onerror = reject;
    r.onload = () => {
      const im = new Image();
      im.onerror = reject;
      im.onload = () => {
        const sc = Math.min(1, 400 / im.width, 400 / im.height), w = Math.round(im.width * sc), h = Math.round(im.height * sc);
        const cv = document.createElement('canvas'); cv.width = w; cv.height = h;
        cv.getContext('2d').drawImage(im, 0, 0, w, h);
        resolve(cv.toDataURL('image/jpeg', 0.6));
      };
      im.src = r.result;
    };
    r.readAsDataURL(file);
  });
}
async function uploadPhoto(item, li, file) {
  if (!file) return;
  const tool = li.querySelector('[data-act="photo"]');
  if (tool) tool.classList.add('is-loading');
  toast('מעלים תמונה…', { kind: 'loading' });
  try {
    const img = await resizeImage(file);
    const res = await post('/api/img', { listId: currentListId, itemId: item.id, img }, { timeoutMs: 30000 });
    if (res && res.ok) toast('התמונה נשמרה', { kind: 'success' });
    else { haptic('error'); toast(`התמונה לא נשמרה. ${g('נסה', 'נסי')} שוב כשתהיה קליטה`, { kind: 'error' }); }
  } catch (e) { haptic('error'); toast(`התמונה לא נשמרה. ${g('נסה', 'נסי')} שוב כשתהיה קליטה`, { kind: 'error' }); }
  const t2 = rowEl(item.id) && rowEl(item.id).querySelector('[data-act="photo"]');
  if (t2) t2.classList.remove('is-loading');
  if (tool) tool.classList.remove('is-loading');
}
function openViewer(item, trigger) {
  byId('imgViewImg').src = item.img;
  byId('imgViewImg').alt = item.name;
  byId('imgViewCap').textContent = item.name;
  Sheet.open('imgView', { returnFocus: trigger });
}

/* ================= add bar (§6.5): aisle chip, suggestions, duplicates, receipt, fresh row ================= */
const abInput = byId('abInput'), abChip = byId('abChip'), abForm = byId('abForm');
const abPanel = byId('abPanel'), abReceipt = byId('abReceipt');
let abManual = null, abSticky = false;
/* ---- free text → {name, qty}: shared by the add bar and the paste sheet (05 §9) ----
   The parser lives in categories.js (node-tested by tests/paste.test.js): quantity rules, splitting on
   commas / "ו", and cleanItemText, which drops message filler ("ואולי תביא כם כרעיים לפי מבצע" → "כרעיים").
   Without categories.js the text is taken as is. Function declarations, so they work from anywhere (hoisted). */
function parseApi() {
  if (CAT && CAT.parseLine) return CAT;
  const flat = s => String(s).trim().replace(/\s+/g, ' ');
  const segs = line => String(line).split(/;|,(?!\d)/).filter(s => s.trim());
  return {
    parseQuantity: s => ({ name: flat(s), qty: '' }),
    splitParts: line => segs(line).map(raw => ({ raw, qty: null, attached: false })),
    parsePart: p => ({ name: flat(p.raw), qty: '' }),
    parseLine: line => ({ items: segs(line).map(s => ({ name: flat(s), qty: '' })), skipped: 0 }),
  };
}
function parseQuantity(s) { return parseApi().parseQuantity(s); }
function splitParts(line) { return parseApi().splitParts(line); }
function parsePart(part) { return parseApi().parsePart(part); }
/* WhatsApp copy/export prefixes: "[12:01, 3.12.2026] ליאת: …", "3.12.2026, 12:01 - ליאת: …", "12:01 - ליאת: …" */
const CHAT_PREFIX = [
  /^\s*[‎‏]?\[[^\]\n]{1,40}\]\s*[^:\n]{1,40}:\s*/,
  /^\s*[‎‏]?\d{1,4}[./-]\d{1,2}[./-]\d{1,4},?\s+\d{1,2}:\d{2}(?::\d{2})?(?:\s*[AaPp]\.?\s?[Mm]\.?)?\s*[-–—]\s*[^:\n]{1,40}:\s*/,
  /^\s*[‎‏]?\d{1,2}:\d{2}(?::\d{2})?(?:\s*[AaPp]\.?\s?[Mm]\.?)?\s*[-–—]\s*[^:\n]{1,40}:\s*/,
];
const CHAT_SYSTEM = /^(?:<[^>]{0,60}>|(?:image|video|audio|sticker|GIF|document) omitted|ההודעה נמחקה|הודעה זו נמחקה|This message was deleted)$/i;
function isChatLine(t) { return CHAT_PREFIX.some(r => r.test(t)); }
function stripChat(line) { for (const r of CHAT_PREFIX) { if (r.test(line)) return line.replace(r, ''); } return line; }
/* invisible direction marks (RLM/LRM, embeddings, isolates, BOM) a copied chat line carries anywhere in it */
const BIDI_MARKS = /[\u200e\u200f\u202a-\u202e\u2066-\u2069\ufeff]/g;
function noMarks(t) { return String(t == null ? '' : t).replace(BIDI_MARKS, ''); }
function validAisle(k) { if (!k || !CAT || typeof k !== 'string') return false; const t = CAT.byId(k); return !!(t && t.id === k); }
/* chip resolution (05 §6.2): manual → remembered fix → active suggestion → classifier */
function abKey(name) {
  if (abManual) return abManual;
  const f = fixFor(name);
  if (f) return f;
  const s = suggIdx >= 0 ? sugg[suggIdx] : null;
  if (s && s.key) return s.key;
  if (!CAT || name.length < 2) return null;
  return CAT.classify(name).id;
}
function abSync() {
  const raw = abInput.value;
  byId('abPaste').hidden = raw.trim().length > 0;
  const { name } = parseQuantity(raw);
  const n = name.trim();
  if (!abManual && (!CAT || n.length < 2)) { abChip.hidden = true; return; }
  const key = abKey(n);
  if (!key) { abChip.hidden = true; return; }
  let low = false;
  const fromSugg = !abManual && suggIdx >= 0 && sugg[suggIdx] && sugg[suggIdx].key === key;
  if (!abManual && !fromSugg && !fixFor(n) && CAT) { const r = CAT.classify(n); low = r.confidence < 0.5 || r.id === 'other'; }
  const nm = keyName(key);
  setText(byId('abChipEmoji'), keyEmoji(key));
  setText(byId('abChipName'), nm);
  abChip.toggleAttribute('data-low', low);
  abChip.toggleAttribute('data-manual', !!abManual);
  abChip.setAttribute('aria-label', `מחלקה: ${nm}. הקשה לשינוי`);
  abChip.hidden = false;
}
function abSetMsg(text, persistent) {
  const m = byId('abMsg');
  m.textContent = text || '';
  m.hidden = !text;
  m.dataset.persistent = persistent ? '1' : '';
  requestAnimationFrame(measureBars);
}
function abError(text) {
  const f = byId('abForm');
  f.setAttribute('data-error', '');
  abSetMsg(text);
  if (!reduced) f.animate([{ transform: 'translateX(0)' }, { transform: 'translateX(-4px)' }, { transform: 'translateX(4px)' }, { transform: 'translateX(0)' }], { duration: 240 });
}
abInput.addEventListener('input', () => {
  byId('abForm').removeAttribute('data-error');
  if (byId('abMsg').dataset.persistent !== '1') abSetMsg('');
  suggIdx = -1; suggDismissed = false;
  abSync();
  abLengthHint();
  renderSuggest();
  fetchCatalog(parseQuantity(abInput.value).name.trim());
});
abInput.addEventListener('focus', () => { renderSuggest(); syncCartPill(); });
abInput.addEventListener('blur', () => {
  hideSuggest();
  if (!abInput.value.trim() && abSticky) { abManual = null; abSticky = false; abSync(); }
  setTimeout(syncCartPill, 0);
});
abInput.addEventListener('paste', e => {
  const t = e.clipboardData && e.clipboardData.getData('text');
  if (t && /\n/.test(t.trim())) { e.preventDefault(); openPaste(t); }
});
abInput.addEventListener('keydown', e => {
  if (e.isComposing || !panelOpen) return;
  if (e.key === 'ArrowUp') { e.preventDefault(); setSuggIdx(Math.min(sugg.length - 1, suggIdx + 1)); }       // visually upward = next by priority
  else if (e.key === 'ArrowDown') { e.preventDefault(); setSuggIdx(Math.max(-1, suggIdx - 1)); }
  else if (e.key === 'Enter' && suggIdx >= 0) { e.preventDefault(); pickSuggest(suggIdx); }
  else if (e.key === 'Escape') { e.preventDefault(); suggDismissed = true; hideSuggest(); }
});
abForm.addEventListener('submit', e => { e.preventDefault(); abSubmit(); });
['abAdd', 'abChip', 'abPaste'].forEach(id => byId(id).addEventListener('pointerdown', e => { if (document.activeElement === abInput && id === 'abAdd') e.preventDefault(); }));
byId('abPaste').addEventListener('click', () => openPaste(''));
abChip.addEventListener('click', async () => {
  const { name } = parseQuantity(abInput.value);
  const key = await pickAisle({ title: 'באיזו מחלקה?', sub: 'נזכור את הבחירה בפעם הבאה', current: abKey(name.trim()) });
  if (key) { abManual = key; abSync(); }
  abInput.focus({ preventScroll: true });
});
byId('emptyAdd').addEventListener('click', () => focusAddBar(null));
function focusAddBar(key) {
  if (key) { abManual = key; abSticky = true; }
  abSync();
  abInput.focus();
}
const NAME_MAX = 80;
function abSubmit() {
  const raw = abInput.value;
  if (isChatLine(raw)) { openPaste(raw); return; }                                        // a copied WhatsApp message
  const parts = splitParts(raw);
  if (parts.length >= 2) { openPaste(parts.map(p => p.raw.trim()).join('\n')); return; }   // quick multi-add (05 §9.1)
  const p = parts.length ? parsePart(parts[0]) : parseQuantity(raw);
  const { name, qty } = p.name ? p : parseQuantity(raw);                                  // nothing but filler ("תודה"): add what was typed
  if (name.trim().length > NAME_MAX) { abError(`השם ארוך מדי: עד ${NAME_MAX} תווים`); return; }
  commitAdd(name, qty);
}
/* past the limit: say so while typing instead of cutting the end off silently (C30) */
function abLengthHint() {
  const raw = abInput.value;
  if (isChatLine(raw) || splitParts(raw).length >= 2) return;
  const over = parseQuantity(raw).name.length - NAME_MAX;
  if (over > 0) abSetMsg(`השם ארוך מדי: עד ${NAME_MAX} תווים (${over} יותר מדי)`);
}
function clearAfterAdd() {
  abInput.value = '';
  if (!abSticky) abManual = null;
  suggIdx = -1;
  abSync();
  hideSuggest();
  abInput.focus({ preventScroll: true });
}
/* duplicates: an unchecked one gets +1, one in the cart comes back (05 §8.2–8.3) */
function findByNorm(n) {
  let open = null, inCart = null;
  state.forEach(c => c.items.forEach(it => { if ((normName(it.name) || it.name) !== n) return; if (!isDone(it)) { if (!open) open = { item: it, cat: c }; } else if (!inCart) inCart = { item: it, cat: c }; }));
  return open || inCart;
}
function commitAdd(name, qty, key, o) {
  o = o || {};
  name = noMarks(name || '').trim().slice(0, 80);
  qty = noMarks(qty || '').trim();
  if (!name) { abError('צריך גם שם מוצר'); return false; }
  if (!canWrite()) { abError('אין חיבור כרגע. המוצר לא נוסף.'); return false; }
  const n = normName(name) || name;
  let manual = !!o.manual;
  if (key === undefined) { manual = manual || !!abManual || !!fixFor(name); key = abKey(name); }
  else if (abManual && key === abManual) manual = true;
  if (!o.force) {
    const dup = findByNorm(n);
    if (dup) { handleDup(dup, name, qty, key, manual); return true; }
  }
  const t = targetFor(key);
  const msg = { type: 'addItem', name, qty, ...t };
  if (manual && (t.catKey || t.catId || t.catName)) msg.manual = true;   // the person chose this aisle: the server keeps it there
  if (o.product && o.product.barcode) { msg.barcode = o.product.barcode; msg.productName = String(o.product.productName || name).slice(0, 80); }   // a store-catalog pick is already linked
  if (!send(msg, { quiet: true })) { abError('אין חיבור כרגע. המוצר לא נוסף.'); return false; }
  if (abManual && !abSticky) rememberAisle(name, abManual);
  histAdd(name, key);
  const pf = { n, at: Date.now(), id: null, name };
  pendingFresh.push(pf);
  haptic('add');
  const aisle = keyName(key) || keyName(CAT ? CAT.classify(name).id : '') || 'הרשימה';
  announce(`הוספה ל${aisle}: ${name}`);
  showReceipt(`${name} · ${keyEmoji(key)} ${aisle}`, 'שינוי', () => receiptChange(pf), { pf });
  clearAfterAdd();
  return true;
}
function handleDup(hit, name, qty, key, manual) {
  const it = hit.item;
  if (isDone(it)) {
    setToggle(it, false);
    showReceipt(`${it.name} חזר מהעגלה לרשימה`, 'ביטול', () => { const h = findItem(it.id); if (h && !isDone(h.item)) setToggle(h.item, true); });
  } else {
    const old = String(it.qty || '').trim();
    if (!old || isNumericQty(old)) {
      const add = qty && isNumericQty(qty) ? parseFloat(qty.replace(',', '.')) : 1;
      const nv = String(Math.round(((old ? parseFloat(old.replace(',', '.')) : 1) + add) * 100) / 100);
      if (!send({ type: 'setQty', itemId: it.id, qty: nv })) return;
      showReceipt(`${it.name} כבר ברשימה · עכשיו ×${nv}`, 'ביטול', () => send({ type: 'setQty', itemId: it.id, qty: old }));
    } else {
      showReceipt(`${it.name} כבר ברשימה`, 'להוסיף בכל זאת', () => commitAdd(name, qty, key, { force: true, manual: !!manual }));
    }
    flashRow(it.id);
  }
  haptic('add');
  clearAfterAdd();
}

/* suggestions panel (§6.5.2): best match nearest the thumb, DOM in priority order, no motion per keystroke */
let sugg = [], suggIdx = -1, suggDismissed = false;
let catCtl = null, catTimer = 0, catSlowTimer = 0, catLoadingQ = '';
const catCache = new Map();
function histAll() { return ownMap(store.json('shop_hist', null)); }
function histAdd(name, key) {
  const h = histAll(), k = normName(name);
  if (!k) return;
  const e = h[k] && typeof h[k] === 'object' ? h[k] : {};
  delete h[k];
  h[k] = { name, key: key || null, n: (e.n || 0) + 1, t: Date.now() };
  const ks = Object.keys(h);
  if (ks.length > 400) ks.slice(0, ks.length - 400).forEach(x => delete h[x]);
  store.setJson('shop_hist', h);
}
function catGet(q) { const k = normName(q); if (!catCache.has(k)) return null; const v = catCache.get(k); catCache.delete(k); catCache.set(k, v); return v; }
function catPut(q, items) { const k = normName(q); catCache.delete(k); catCache.set(k, items); if (catCache.size > 50) catCache.delete(catCache.keys().next().value); }
function fetchCatalog(q) {
  clearTimeout(catTimer); clearTimeout(catSlowTimer);
  if (catCtl) { catCtl.abort(); catCtl = null; }
  if (catLoadingQ) { catLoadingQ = ''; renderSuggest(); }
  if (q.length < 2 || catGet(q) || !token || connState === 'offline' || navigator.onLine === false) return;
  catTimer = setTimeout(async () => {
    const ctl = new AbortController(); catCtl = ctl;
    catSlowTimer = setTimeout(() => { if (catCtl === ctl) { catLoadingQ = q; renderSuggest(); } }, 400);
    const to = setTimeout(() => ctl.abort(), 1200);
    try {
      const r = await api('/api/catalog/search?q=' + encodeURIComponent(q) + '&limit=8', { signal: ctl.signal });
      if (r && r._status === 200 && Array.isArray(r.items)) catPut(q, r.items.filter(i => i && !i.generic && i.name));
    } catch (e) { /* any failure: the group is simply absent */ }
    clearTimeout(to); clearTimeout(catSlowTimer);
    if (catCtl === ctl) { catCtl = null; catLoadingQ = ''; renderSuggest(); }
  }, 150);
}
function hlName(name, q) {
  const s = String(name);
  if (q && s.startsWith(q) && s.length > q.length) return `<span class="m">${esc(q)}</span>${esc(s.slice(q.length))}`;
  return esc(s);
}
let panelOpen = false, panelTimer = 0;
function showPanel() {
  clearTimeout(panelTimer);
  const fresh = abPanel.hidden;
  if (fresh) { abPanel.hidden = false; abPanel.scrollTop = abPanel.scrollHeight; void abPanel.offsetHeight; }
  abPanel.removeAttribute('data-leaving');
  abPanel.setAttribute('data-open', '');
  panelOpen = true;
}
function hidePanel() {
  panelOpen = false;
  if (abPanel.hidden) return;
  abPanel.removeAttribute('data-open');
  abPanel.setAttribute('data-leaving', '');
  clearTimeout(panelTimer);
  panelTimer = setTimeout(() => { if (!panelOpen) { abPanel.hidden = true; abPanel.removeAttribute('data-leaving'); abPanel.innerHTML = ''; } }, reduced ? 120 : 140);
}
function hideSuggest() {
  hidePanel();
  sugg = []; suggIdx = -1;
  abInput.setAttribute('aria-expanded', 'false');
  abInput.removeAttribute('aria-activedescendant');
  abReceipt.removeAttribute('data-suppressed');
}
function renderSuggest() {
  const q = parseQuantity(abInput.value).name.trim();
  if (!q || suggDismissed || document.activeElement !== abInput || !stateLoaded) { hideSuggest(); return; }
  const nq = normName(q);
  const out = [], seen = new Set();
  // 1. on this list (max 2)
  const onl = [];
  state.forEach(c => c.items.forEach(it => { const n = normName(it.name); if (n && (n === nq || n.startsWith(nq))) onl.push({ it, c, n }); }));
  onl.sort((a, b) => (a.n === nq ? 0 : 1) - (b.n === nq ? 0 : 1) || (isDone(a.it) ? 1 : 0) - (isDone(b.it) ? 1 : 0) || a.n.length - b.n.length);
  onl.slice(0, 2).forEach(o => { seen.add(o.n); out.push({ kind: isDone(o.it) ? 'oncart' : 'onlist', name: o.it.name, item: o.it, key: keyForCat(o.c), qty: o.it.qty, g: 0 }); });
  // 2. dictionary terms (max 5), boosted by what this device added before
  if (CAT) {
    const h = histAll();
    let terms = [];
    try { terms = CAT.suggest(q, 8) || []; } catch (e) { terms = []; }
    terms = terms.map((t, i) => { const n = normName(t.term); const e = h[n]; return { t, i, n, b: e && typeof e === 'object' ? (+e.n || 0) : 0 }; })
      .filter(x => x.n && x.n !== nq && !seen.has(x.n));
    terms.sort((a, b) => b.b - a.b || a.i - b.i);
    terms.slice(0, 5).forEach(x => { seen.add(x.n); out.push({ kind: 'term', name: x.t.term, key: validAisle(x.t.id) ? x.t.id : null, g: 1 }); });
  }
  // 3. supermarket products (max 4)
  const prods = q.length >= 2 ? catGet(q) : null;
  let np = 0;
  (prods || []).forEach(p => {
    if (np >= 4) return;
    const name = String(p.name).trim().slice(0, 80), n = normName(name);
    if (!n || seen.has(n) || n === nq) return;
    seen.add(n); np++;
    out.push({ kind: 'product', name, key: validAisle(p.cat) ? p.cat : (CAT ? CAT.classify(name).id : null), meta: p.brand || '', g: 2,
      barcode: typeof p.barcode === 'string' ? p.barcode : null });
  });
  const loading = catLoadingQ && catLoadingQ === q && !prods;
  sugg = out;
  if (suggIdx >= sugg.length) suggIdx = -1;
  if (!out.length && !loading) { hideSuggest(); return; }
  const row = (s, i) => {
    let meta = '', end = '';
    let metaHtml = '';
    if (s.kind === 'onlist') { metaHtml = s.qty ? (isNumericQty(s.qty) ? `<bdi dir="ltr">×${esc(s.qty)}</bdi>` : `<bdi dir="auto">${esc(s.qty)}</bdi>`) : ''; end = `<span class="ab-badge">כבר ברשימה</span><button type="button" class="ab-row-btn" data-sa="inc" tabindex="-1" aria-label="להוסיף עוד אחד"><bdi dir="ltr">+1</bdi></button>`; }
    else if (s.kind === 'oncart') { end = `<span class="ab-badge cart">בעגלה</span><button type="button" class="ab-row-btn" data-sa="back" tabindex="-1">להחזיר</button>`; }
    else if (s.kind === 'term') meta = s.key ? keyName(s.key) : '';
    else meta = s.meta;
    return `<div class="ab-row" role="option" id="abo-${i}" data-i="${i}" data-kind="${s.kind}" aria-selected="${i === suggIdx}"><span class="ab-row-aisle" aria-hidden="true">${esc(keyEmoji(s.key))}</span><span class="ab-row-main"><bdi class="ab-row-name">${hlName(s.name, q)}</bdi>${metaHtml || meta ? `<span class="ab-row-meta">${metaHtml || esc(meta)}</span>` : ''}</span>${end ? `<span class="ab-row-end">${end}</span>` : ''}</div>`;
  };
  const groups = [[], [], []];
  out.forEach((s, i) => groups[s.g].push(row(s, i)));
  let h = '';
  if (groups[0].length) h += `<div class="ab-group" role="group" aria-label="כבר ברשימה">${groups[0].join('')}</div>`;
  if (groups[1].length) h += `<div class="ab-group" role="group" aria-label="הצעות">${groups[1].join('')}</div>`;
  if (groups[2].length || loading) h += `<div class="ab-group" role="group" aria-label="מוצרים מהסופר">${groups[2].join('')}${loading ? '<div class="ab-row ab-row--loading" aria-hidden="true"><span class="spinner"></span><span>מחפשים בסופר…</span></div>' : ''}<div class="ab-group-head" aria-hidden="true">מוצרים מהסופר</div></div>`;
  abPanel.innerHTML = h;
  showPanel();
  abPanel.setAttribute('role', 'listbox');
  abPanel.setAttribute('aria-label', 'הצעות');
  abInput.setAttribute('aria-expanded', 'true');
  abReceipt.setAttribute('data-suppressed', '');
  if (suggIdx >= 0) abInput.setAttribute('aria-activedescendant', 'abo-' + suggIdx); else abInput.removeAttribute('aria-activedescendant');
}
function setSuggIdx(i) {
  suggIdx = i;
  abPanel.querySelectorAll('.ab-row[role="option"]').forEach(r => r.setAttribute('aria-selected', String(+r.dataset.i === i)));
  if (i >= 0) {
    abInput.setAttribute('aria-activedescendant', 'abo-' + i);
    const r = byId('abo-' + i); if (r) r.scrollIntoView({ block: 'nearest' });
  } else abInput.removeAttribute('aria-activedescendant');
  abSync();
}
abPanel.addEventListener('pointerdown', e => e.preventDefault());     // the keyboard never drops during multi-add
abPanel.addEventListener('click', e => {
  const r = e.target.closest('.ab-row[data-i]');
  if (!r) return;
  const a = e.target.closest('[data-sa]');
  pickSuggest(+r.dataset.i, a ? a.dataset.sa : null);
});
function pickSuggest(i, action) {
  const s = sugg[i];
  if (!s) return;
  const { qty } = parseQuantity(abInput.value);
  if (s.kind === 'onlist') {
    if (action === 'inc') { handleDup({ item: s.item }, s.name, '', s.key); return; }
    clearAfterAdd();
    flashRow(s.item.id, true);
    return;
  }
  if (s.kind === 'oncart') {
    if (!canWrite()) { abError('אין חיבור כרגע. המוצר לא נוסף.'); return; }
    handleDup({ item: s.item }, s.name, '', s.key);
    return;
  }
  commitAdd(s.name, qty, abManual || s.key, s.barcode ? { product: { barcode: s.barcode, productName: s.meta ? `${s.name} · ${s.meta}` : s.name } } : undefined);
}

/* receipt pill (§6.5.4): dark HUD above the bar at inline-start, 4 s, replaced in place */
let receipt = null, rcTimer = 0, rcHideTimer = 0;
function showReceipt(text, action, onAction, extra) {
  receipt = Object.assign({ onAction }, extra || {});
  const swap = !abReceipt.hidden && abReceipt.hasAttribute('data-open');
  abReceipt.innerHTML = `<span class="rc-msg${swap && !reduced ? ' is-swap' : ''}" role="status">${icon('i-check', 'rc-ic')}<span class="rc-text"></span></span>${action ? '<button type="button" class="rc-act"></button>' : ''}`;
  abReceipt.querySelector('.rc-text').textContent = text;
  if (action) abReceipt.querySelector('.rc-act').textContent = action;
  clearTimeout(rcHideTimer);
  if (abReceipt.hidden) { abReceipt.hidden = false; void abReceipt.offsetHeight; }
  abReceipt.setAttribute('data-open', '');
  armReceipt(4000);
  syncCartPill();
}
function armReceipt(ms) { clearTimeout(rcTimer); rcTimer = setTimeout(hideReceipt, ms); }
function hideReceipt() {
  clearTimeout(rcTimer);
  if (abReceipt.hidden) return;
  abReceipt.removeAttribute('data-open');
  clearTimeout(rcHideTimer);
  rcHideTimer = setTimeout(() => { if (!abReceipt.hasAttribute('data-open')) { abReceipt.hidden = true; abReceipt.innerHTML = ''; receipt = null; syncCartPill(); } }, reduced ? 0 : 140);
}
abReceipt.addEventListener('pointerdown', e => { e.preventDefault(); clearTimeout(rcTimer); });
abReceipt.addEventListener('pointerup', () => armReceipt(2500));
abReceipt.addEventListener('click', e => {
  if (!e.target.closest('.rc-act') || !receipt) return;
  const fn = receipt.onAction;
  hideReceipt();
  if (fn) fn();
});
document.addEventListener('visibilitychange', () => { if (document.hidden) clearTimeout(rcTimer); else if (receipt) armReceipt(2500); });
function resolveReceipt() {
  const pf = receipt && receipt.pf;
  if (!pf || pf.id) return;
  const hit = findByNorm(pf.n);
  if (hit) pf.id = hit.item.id;
}
async function receiptChange(pf) {
  const hit = pf.id ? findItem(pf.id) : findByNorm(pf.n);
  if (!hit) { toast('המוצר כבר לא ברשימה'); return; }
  const key = await pickAisle({ title: 'לאיזו מחלקה להעביר?', sub: hit.item.name, current: keyForCat(hit.cat), removable: true });
  if (!key) return;
  if (!canWrite()) { toast('אין קליטה, השינוי לא נשמר', { kind: 'error' }); return; }
  const now = findItem(hit.item.id);
  if (!now) return;
  if (key === '__remove__') { deleteItem(now.item); return; }
  moveItemTo(now.item, now.cat, key);
}

/* new-row landing (05 §10.3): my adds get the tint (and the name rises), others' adds get the tint;
   off-screen rows wait until they are seen. Never on init, list switch or reconnect. */
let pendingFresh = [];
let freshIO = null;
function markNewRows(ids) {
  const now = Date.now();
  pendingFresh = pendingFresh.filter(p => now - p.at < 5000);
  ids.forEach(id => {
    const hit = findItem(id);
    if (!hit) return;
    const n = normName(hit.item.name) || hit.item.name;
    const i = pendingFresh.findIndex(p => p.n === n && !p.id);
    let kind = 'remote';
    if (i >= 0) { pendingFresh[i].id = id; pendingFresh.splice(i, 1); kind = 'mine'; }
    if (isDone(hit.item)) return;
    const li = rowEl(id);
    if (li) queueFresh(li, kind);
  });
}
function rowInView(li) {
  const r = li.getBoundingClientRect(), b = visibleBand();
  return r.height > 0 && r.top >= b.top - 2 && r.bottom <= b.bottom + 2;
}
function queueFresh(li, kind) {
  if (rowInView(li)) { startFresh(li, kind); return; }
  li.setAttribute('data-fresh-pending', kind);
  if (!window.IntersectionObserver) return;
  if (!freshIO) {
    const bottom = Math.round((addBar.hidden ? 0 : addBar.offsetHeight) + (parseFloat(getComputedStyle(html).getPropertyValue('--kbd')) || 0));
    freshIO = new IntersectionObserver(entries => entries.forEach(en => {
      if (!en.isIntersecting) return;
      const k = en.target.getAttribute('data-fresh-pending');
      freshIO.unobserve(en.target);
      if (k && en.target.isConnected) startFresh(en.target, k);
    }), { threshold: 0.6, rootMargin: `0px 0px -${bottom}px 0px` });
  }
  freshIO.observe(li);
  setTimeout(() => { if (li.hasAttribute('data-fresh-pending')) { li.removeAttribute('data-fresh-pending'); if (freshIO) freshIO.unobserve(li); } }, 60000);
}
function startFresh(li, kind) {
  li.removeAttribute('data-fresh-pending');
  li.removeAttribute('data-fresh');
  void li.offsetWidth;
  li.setAttribute('data-fresh', kind);
  const end = e => { if (e.target !== li) return; li.removeAttribute('data-fresh'); li.removeEventListener('animationend', end); };
  li.addEventListener('animationend', end);
}
/* "it's here": flash an existing row; scroll to it only while the keyboard is closed */
function flashRow(id, reveal) {
  const li = rowEl(id);
  if (!li) return;
  const sec = li.closest('section.aisle');
  if (sec && sec.hasAttribute('data-collapsed')) {
    if (sec.dataset.key === 'cart') { store.set('shop_cart_open', '1'); setCollapsed(sec, false); }
    else { const set = collapsedSet(); set.delete(sec.dataset.key); saveCollapsed(set); setCollapsed(sec, false); }
  }
  if (reveal && !html.hasAttribute('data-kbd') && !rowInView(li)) li.scrollIntoView({ block: 'center', behavior: reduced ? 'auto' : 'smooth' });
  if (rowInView(li) || !html.hasAttribute('data-kbd')) startFresh(li, 'mine'); else queueFresh(li, 'mine');
}

/* ================= paste sheet (§6.5.5) ================= */
const pasteText = byId('pasteText');
let pasteParsed = [], pasteTimer = 0;
function parsePaste(text) {
  const out = [], seen = new Set();
  const existing = new Set();
  state.forEach(c => c.items.forEach(it => { if (!isDone(it)) existing.add(normName(it.name) || it.name); }));
  const fixes = aisleFix();
  let dup = 0, capped = false, skipped = 0, clipped = 0;
  String(text || '').split(/\r?\n/).forEach(rawLine => {
    if (!rawLine.trim()) return;
    const line = stripChat(noMarks(rawLine)).trim();                          // WhatsApp prefix first, so its comma never splits
    if (!line || CHAT_SYSTEM.test(line)) { skipped++; return; }
    const parsed = parseApi().parseLine(line);                                   // bullets, emoji, filler, chit-chat, qty (categories.js)
    skipped += parsed.skipped;
    parsed.items.forEach(({ name, qty }) => {
      if (name.length > NAME_MAX) { name = name.slice(0, NAME_MAX).trim(); clipped++; }
      const n = normName(name) || name;                                        // emoji names normalize to ''
      if (seen.has(n)) return;
      seen.add(n);
      if (existing.has(n)) { dup++; return; }
      if (out.length >= 300) { capped = true; return; }
      const f = fixes[n];
      const fix = validFixKey(f) ? f : null;
      const key = fix || (CAT ? CAT.classify(name).id : null);
      out.push({ name, qty, key, manual: !!fix });
    });
  });
  return { items: out, dup, capped, skipped, clipped };
}
function renderPastePreview() {
  const { items, dup, capped, skipped, clipped } = parsePaste(pasteText.value);
  pasteParsed = items;
  const pv = byId('pastePreview'), btn = byId('pasteApply');
  const N = items.length;
  if (!N) {
    pv.innerHTML = `<p class="paste-sum">${dup ? (dup === 1 ? 'המוצר כבר ברשימה' : 'כל המוצרים כבר ברשימה') : skipped ? (skipped === 1 ? 'לא נמצא מוצר בשורה' : `לא נמצאו מוצרים ב-${skipped} השורות`) : 'הרשימה תופיע כאן, מחולקת למחלקות'}</p>`;
    btn.disabled = true; byId('pasteCount').textContent = 'אין מה להוסיף';
    return;
  }
  const groups = new Map();
  items.forEach(it => { const k = it.key || 'none'; if (!groups.has(k)) groups.set(k, []); groups.get(k).push(it); });
  const ordered = [...groups.entries()].sort((a, b) => {
    const r = k => (k === 'none' ? 98 : k.startsWith('cat:') ? 50 : CAT && CAT.byId(k) ? (k === 'other' ? 99 : CAT.byId(k).order) : 98);
    return r(a[0]) - r(b[0]);
  });
  const M = ordered.length;
  const sum = (N === 1 ? 'יתווסף מוצר אחד' : `יתווספו ${N} מוצרים`) + (M === 1 ? ' במחלקה אחת' : ` ב-${M} מחלקות`);
  pv.innerHTML = `<p class="paste-sum">${sum}${dup ? ` · ${dup === 1 ? 'מוצר אחד כבר ברשימה' : dup + ' כבר ברשימה'}` : ''}</p>` +
    (capped ? '<p class="paste-sum">אפשר להוסיף עד 300 מוצרים בבת אחת</p>' : '') +
    (skipped ? `<p class="paste-sum">${skipped === 1 ? 'שורה אחת דולגה (לא נמצא בה מוצר)' : skipped + ' שורות דולגו (לא נמצא בהן מוצר)'}</p>` : '') +
    (clipped ? `<p class="paste-sum">${clipped === 1 ? 'שם אחד קוצר' : clipped + ' שמות קוצרו'} ל-${NAME_MAX} תווים</p>` : '') +
    ordered.map(([k, list]) => `<div class="pv-group"><div class="pv-head"><span class="e" aria-hidden="true">${esc(k === 'none' ? '🛒' : keyEmoji(k))}</span><span>${esc(k === 'none' ? 'לפי זיהוי השרת' : keyName(k))}</span><span class="mg-qty">(${list.length})</span></div><div class="pv-items">${list.map(i => esc(i.name) + (i.qty ? (isNumericQty(i.qty) ? ` <bdi dir="ltr">×${esc(i.qty)}</bdi>` : ` <bdi dir="auto">(${esc(i.qty)})</bdi>`) : '')).join(' · ')}</div></div>`).join('');
  btn.disabled = false;
  byId('pasteCount').textContent = N === 1 ? 'הוספת מוצר אחד' : `הוספת ${N} מוצרים`;
}
pasteText.addEventListener('input', () => { clearTimeout(pasteTimer); pasteTimer = setTimeout(renderPastePreview, 120); });
function openPaste(text) {
  if (!canWrite()) { toast('אין קליטה, השינוי לא נשמר', { kind: 'error' }); return; }
  hideSuggest();
  pasteText.value = text || '';
  renderPastePreview();
  Sheet.open('pasteModal', {
    initialFocus: pasteText,
    dismissible: () => !pasteText.value.trim(),
    onDismissBlocked: async () => {
      if (await askConfirm('לוותר על הטקסט?', 'מה שהודבק לא יישמר.', 'לוותר')) { pasteText.value = ''; Sheet.close('pasteModal', 'programmatic'); }
    },
  });
}
byId('pasteApply').addEventListener('click', () => {
  const items = pasteParsed.map(p => ({ name: p.name, qty: p.qty, ...(p.key ? (p.key.startsWith('cat:') ? { cat: p.key.slice(4) } : { catKey: p.key }) : {}), ...(p.manual && p.key ? { manual: true } : {}) }));
  if (!items.length) return;
  if (!send({ type: 'addPasted', items })) return;
  const now = Date.now();
  pasteParsed.forEach(p => { pendingFresh.push({ n: normName(p.name) || p.name, at: now, id: null, name: p.name }); histAdd(p.name, p.key); });
  const N = items.length;
  toast(N === 1 ? 'נוסף מוצר אחד' : `נוספו ${N} מוצרים`, { kind: 'success' });
  announce(`נוספו ${N} מוצרים`);
  pasteText.value = '';
  abInput.value = ''; abSync();
  Sheet.close('pasteModal', 'programmatic');
});

/* ================= "סידור לפי מחלקות" (§6.2.6) on the server's recategorize ================= */
let regroupUntil = 0, regroupBusy = false, regroupTimer = 0;
function regroupInfo() {
  let n = 0, legacy = false;
  if (!CAT) return { n, legacy };
  const keys = new Set();
  for (const c of state) {
    const key = c.key && validAisle(c.key) ? c.key : null;         // mirrors server recategorize(): custom categories are never touched
    if (!key) continue;
    if (keys.has(key)) legacy = true; else keys.add(key);           // two categories on one aisle get merged
    if (c.items.length && c.name !== CAT.byId(key).name && CAT.idForName(c.name) === key) legacy = true;
    for (const it of c.items) {
      if (it.pinned || it.manual) continue;
      let r = null; try { r = CAT.classify(it.name); } catch (e) { r = null; }
      if (r && r.id !== 'other' && CAT.byId(r.id) && r.confidence >= 0.25 && r.id !== key) n++;
    }
  }
  return { n, legacy };
}
function renderRegroup() {
  const slot = byId('regroupSlot');
  const { total } = counts();
  const info = stateLoaded && total ? regroupInfo() : { n: 0, legacy: false };
  byId('menuRegroup').hidden = !CAT || !stateLoaded || !total;
  setText(byId('menuRegroupCount'), info.n ? String(info.n) : '');
  const snooze = store.json('shop_regroup_snooze', {}) || {};
  const sn = snooze[currentListId];
  const show = regroupBusy || (stateLoaded && !!CAT && (info.n >= 3 || info.legacy) && !(typeof sn === 'number' && info.n <= sn));
  let card = slot.firstElementChild;
  if (!show) { if (card) card.remove(); return; }
  if (!card) {
    card = document.createElement('div');
    card.className = 'regroup-card';
    card.setAttribute('role', 'region');
    card.setAttribute('aria-label', 'הצעה לסידור הרשימה');
    card.innerHTML = `<span class="rg-icon" aria-hidden="true">${icon('i-sort')}</span><div class="rg-txt"><div class="rg-title">אפשר לסדר את הרשימה לפי המחלקות בסופר</div><div class="rg-sub"></div></div><div class="rg-actions"><button class="btn btn-primary rg-go" type="button"></button><button class="btn btn-plain rg-later" type="button">לא עכשיו</button></div>`;
    card.querySelector('.rg-go').addEventListener('click', doRegroup);
    card.querySelector('.rg-later').addEventListener('click', () => {
      const s = store.json('shop_regroup_snooze', {}) || {};
      s[currentListId] = regroupInfo().n;
      store.setJson('shop_regroup_snooze', s);
      render();
    });
    slot.appendChild(card);
  }
  if (!regroupBusy) setText(card.querySelector('.rg-sub'), info.n === 1 ? 'מוצר אחד יעבור למחלקה המתאימה' : info.n ? `${info.n} מוצרים יעברו למחלקה המתאימה` : 'נאחד את המחלקות הישנות לפי הסדר בסופר');
  const go = card.querySelector('.rg-go');
  setText(go, regroupBusy ? 'מסדר…' : 'לסדר עכשיו');
  go.disabled = regroupBusy;
  go.toggleAttribute('aria-busy', regroupBusy);
  card.toggleAttribute('data-offline', !canWrite());
}
function doRegroup() {
  if (!canWrite()) { toast('צריך חיבור כדי לסדר'); return; }
  if (regroupBusy) return;
  const info = regroupInfo();
  if (!info.n && !info.legacy) { toast('הכול כבר מסודר לפי מחלקות', { kind: 'success' }); renderRegroup(); return; }
  if (holdIds.size) departNow();
  if (!send({ type: 'recategorize' })) return;
  regroupBusy = true; regroupUntil = Date.now() + 4000;
  renderRegroup();
  clearTimeout(regroupTimer);
  regroupTimer = setTimeout(() => {
    if (!regroupBusy) return;
    regroupBusy = false; regroupUntil = 0;
    renderRegroup();
    toast('לא הצלחנו לסדר. כדאי לנסות שוב', { kind: 'error' });
  }, 4000);
}

/* ================= share + scan (06 §8.2) ================= */
const scanVideo = byId('scanVideo'), scanStatus = byId('scanStatus');
let scanStream = null, scanTimer = 0, copyTimer = 0;
function openShare(returnFocus) {
  if (!currentListId) { toast('הרשימה עוד לא נטענה'); return; }
  const u = `${location.origin}/l/${currentListId}`;
  byId('shareLink').textContent = u;
  byId('shareQr').src = `/l/${currentListId}/qr`;
  byId('shareSend').hidden = !navigator.share;
  byId('shareCopy').className = 'sbtn ' + (navigator.share ? 'sbtn-secondary' : 'sbtn-primary');
  selectShareTab('code', false);
  Sheet.open('shareModal', { onClose: stopScan, returnFocus });
}
function selectShareTab(which, animate) {
  const code = which === 'code';
  byId('shareTabCode').setAttribute('aria-selected', code ? 'true' : 'false');
  byId('scanBtn').setAttribute('aria-selected', code ? 'false' : 'true');
  byId('shareCodePanel').hidden = !code;
  byId('scanArea').hidden = code;
  syncSeg(byId('shareTabs'));
  const panel = code ? byId('shareCodePanel') : byId('scanArea');
  if (animate && !reduced) { panel.classList.remove('is-swap'); void panel.offsetWidth; panel.classList.add('is-swap'); }
  if (code) stopScan(); else startScan();
}
byId('shareTabCode').addEventListener('click', () => selectShareTab('code', true));
byId('scanBtn').addEventListener('click', () => selectShareTab('scan', true));
byId('scanRetry').addEventListener('click', startScan);
byId('shareSend').addEventListener('click', () => {
  const url = byId('shareLink').textContent;
  navigator.share({ title: 'רשימת קניות', text: 'הצטרפות לרשימת הקניות שלנו', url }).catch(() => {});
});
byId('shareCopy').addEventListener('click', () => {
  const t = byId('shareLink').textContent;
  const done = () => {
    const l = byId('shareCopyLabel'); l.textContent = 'הועתק';
    clearTimeout(copyTimer); copyTimer = setTimeout(() => { l.textContent = 'העתקת קישור'; }, 1600);
    toast('הקישור הועתק', { kind: 'success' });
  };
  if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(t).then(done).catch(() => fallbackCopy(t, done));
  else fallbackCopy(t, done);
});
function fallbackCopy(t, done) {
  const ta = document.createElement('textarea'); ta.value = t; ta.setAttribute('readonly', ''); ta.style.position = 'fixed'; ta.style.opacity = '0';
  document.body.appendChild(ta); ta.select();
  try { document.execCommand('copy'); done(); } catch (e) {}
  ta.remove();
}
function stopScan() {
  if (scanStream) { scanStream.getTracks().forEach(t => t.stop()); scanStream = null; }
  if (scanTimer) { clearInterval(scanTimer); scanTimer = 0; }
  scanVideo.srcObject = null;
}
function onScanned(raw) {
  const m = String(raw || '').match(/\/l\/([A-Za-z0-9_-]+)/);
  if (!m) { scanStatus.textContent = 'זה לא קוד של רשימת קניות'; return; }
  haptic('qr');
  scanStatus.textContent = 'נמצא! מצטרפים לרשימה…';
  stopScan();
  Sheet.closeAll('navigate');
  location.href = '/l/' + m[1];
}
async function startScan() {
  stopScan();
  byId('scanRetry').hidden = true;
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) { scanStatus.textContent = 'הסריקה לא נתמכת בדפדפן הזה. אפשר לפתוח את הקישור ששלחו לך.'; return; }
  scanStatus.textContent = 'מבקשים גישה למצלמה…';
  let stream;
  try { stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' } }); }
  catch (e) {
    if (e && e.name === 'NotFoundError') scanStatus.textContent = 'לא נמצאה מצלמה במכשיר הזה.';
    else { scanStatus.textContent = 'אין גישה למצלמה. אפשר לאשר אותה בהגדרות הדפדפן ולנסות שוב.'; byId('scanRetry').hidden = false; }
    return;
  }
  if (!Sheet.isOpen('shareModal') || byId('scanArea').hidden) { stream.getTracks().forEach(t => t.stop()); return; }
  scanStream = stream;
  scanVideo.srcObject = stream;
  await scanVideo.play().catch(() => {});
  scanStatus.textContent = 'כוונו את המצלמה אל קוד ה-QR';
  const Barcode = window.BarcodeDetector;
  if (!Barcode) {
    const cv = document.createElement('canvas');
    const cx = cv.getContext('2d', { willReadFrequently: true });
    scanTimer = setInterval(() => {
      if (scanVideo.readyState < 2 || !window.jsQR) return;
      const w = Math.round(scanVideo.videoWidth / 3 || 240), h = Math.round(scanVideo.videoHeight / 3 || 160);
      cv.width = w; cv.height = h;
      cx.drawImage(scanVideo, 0, 0, w, h);
      const code = window.jsQR(cx.getImageData(0, 0, w, h).data, w, h);
      if (code && code.data) onScanned(code.data);
    }, 200);
    return;
  }
  const detector = new Barcode({ formats: ['qr_code'] });
  scanTimer = setInterval(async () => {
    if (scanVideo.readyState < 2) return;
    try { const codes = await detector.detect(scanVideo); if (codes[0]) onScanned(codes[0].rawValue); } catch (e) {}
  }, 400);
}

/* ================= ⋯ and account sheets (§6.1) ================= */
byId('moreBtn').addEventListener('click', () => { syncWriteAvailability(); Sheet.open('actionsSheet'); });
byId('accountBtn').addEventListener('click', () => {
  syncThemeSeg();
  byId('installGroup').hidden = isStandalone();
  Sheet.open('accountSheet');
});
function fromSheet(id, fn) { return () => { Sheet.close(id, 'button'); fn(); }; }
const moreBtn = byId('moreBtn');
byId('shareBtn').addEventListener('click', fromSheet('actionsSheet', () => openShare(moreBtn)));
byId('pasteBtn').addEventListener('click', fromSheet('actionsSheet', () => openPaste('')));
byId('addCatBtn').addEventListener('click', fromSheet('actionsSheet', addCategoryFlow));
byId('menuMembers').addEventListener('click', fromSheet('actionsSheet', () => openMembers(moreBtn)));
byId('menuLists').addEventListener('click', fromSheet('actionsSheet', () => openLists(moreBtn)));
byId('menuRegroup').addEventListener('click', fromSheet('actionsSheet', doRegroup));
byId('clearDoneBtn').addEventListener('click', fromSheet('actionsSheet', clearDoneFlow));
byId('resetBtn').addEventListener('click', fromSheet('actionsSheet', resetFlow));
byId('menuLeave').addEventListener('click', fromSheet('actionsSheet', leaveOrDelete));
byId('installBtn').addEventListener('click', fromSheet('accountSheet', () => openInstall(byId('accountBtn'))));
byId('logoutBtn').addEventListener('click', fromSheet('accountSheet', async () => {
  if (await askConfirm('להתנתק מהמכשיר הזה?', 'אפשר להתחבר שוב בכל רגע עם מספר הטלפון.', 'התנתקות')) logout();
}));
byId('listSwitch').addEventListener('click', () => { if (myLists.length >= 2) openLists(); });
byId('invitePill').addEventListener('click', () => openShare());
byId('membersBtn').addEventListener('click', () => openMembers());

async function clearDoneFlow() {
  const { done: n } = counts();
  if (!n) return;
  const body = n === 1 ? 'המוצר שבעגלה יימחק מהרשימה אצל כל המשתתפים. אפשר לבטל מיד אחרי.' : `${n} המוצרים שבעגלה יימחקו מהרשימה אצל כל המשתתפים. אפשר לבטל מיד אחרי.`;
  if (!await askConfirm('לנקות את העגלה?', body, 'ניקוי')) return;
  lastDestructive = { label: 'clearDone', n };
  send({ type: 'clearDone' });
}
async function resetFlow() {
  if (!await askConfirm('לרוקן את כל הרשימה?', 'כל המחלקות והמוצרים יימחקו אצל כל המשתתפים. אפשר לבטל מיד אחרי.', 'ריקון')) return;
  lastDestructive = { label: 'reset' };
  send({ type: 'reset' });
}
async function logout() {
  try { await post('/api/logout', {}); } catch (e) {}
  ['shop_token', 'shop_cache', 'shop_list', 'shop_last_phone'].forEach(k => store.del(k));
  try { Object.keys(localStorage).filter(k => k.startsWith('shop_prices_')).forEach(k => store.del(k)); } catch (e) {}
  token = null; connStopped = true;
  if (ws) { ws.onclose = null; try { ws.close(); } catch (e) {} ws = null; }
  Sheet.closeAll('navigate');
  location.href = '/';
}

/* ================= people + lists ================= */
function faceHtml(m, cls) { return `<span class="face${cls ? ' ' + cls : ''}" data-g="${m.gender === 'f' ? 'f' : 'm'}">${esc(((m.name || '?').trim()[0]) || '?')}</span>`; }
async function openMembers(returnFocus) {
  renderMembers();
  Sheet.open('membersModal', { returnFocus });
  try {
    if (currentListId) {
      const r = await api('/api/members?list=' + encodeURIComponent(currentListId));
      if (r && r.members) listMembers = r.members;
      if (r && r.owner) currentListOwner = r.owner;
      if (Sheet.isOpen('membersModal')) renderMembers();
    }
  } catch (e) {}
}
function renderMembers() {
  const me = currentUser && currentUser.phone;
  const all = listMembers && listMembers.length ? listMembers : (me ? [{ phone: me, name: (currentUser && currentUser.name) || '', gender: myGender() }] : []);
  byId('membersSub').textContent = all.length <= 1 ? g('רק אתה ברשימה', 'רק את ברשימה') : `${all.length} אנשים ברשימה`;
  byId('membersList').innerHTML = all.map(m => {
    const isMe = m.phone === me, isOwner = m.phone === currentListOwner;
    const meta = [];
    if (isOwner) meta.push(`${icon('i-crown')}<span>${gOf(m.gender, 'מנהל הרשימה', 'מנהלת הרשימה')}</span>`);
    if (isMe) meta.push(`<span>${isOwner ? '· ' : ''}${gOf(m.gender, 'זה אתה', 'זו את')}</span>`);
    return `<div class="member"><span class="face" style="inline-size:40px;block-size:40px;font-size:1rem;box-shadow:none" data-g="${m.gender === 'f' ? 'f' : 'm'}" aria-hidden="true">${esc(((m.name || '?').trim()[0]) || '?')}</span><div class="member-text"><div class="member-name"><bdi>${esc(m.name || 'משתמש')}</bdi></div>${meta.length ? `<div class="member-meta">${meta.join('')}</div>` : ''}</div></div>`;
  }).join('');
  const iAmOwner = me && me === currentListOwner;
  const lb = byId('leaveListBtn');
  lb.textContent = iAmOwner ? 'מחיקת הרשימה' : 'עזיבת הרשימה';
  lb.hidden = !currentListOwner;
}
byId('membersInvite').addEventListener('click', () => openShare(byId('membersInvite')));
byId('leaveListBtn').addEventListener('click', leaveOrDelete);
function leaveOrDelete() { if (currentUser && currentUser.phone === currentListOwner) deleteCurrentList(); else leaveCurrentList(); }
async function leaveCurrentList() {
  const lid = currentListId;
  if (!lid) return;
  if (!await askConfirm('לעזוב את הרשימה?', 'הרשימה תיעלם אצלך. אפשר לחזור דרך קישור השיתוף.', 'עזיבה')) return;
  leavingListId = lid;
  let r = null;
  try { r = await post('/api/leave', { listId: lid }); } catch (e) {}
  if (r && r.ok) {
    Sheet.closeAll('navigate');
    toast('יצאת מהרשימה');
    store.del('shop_list'); store.del('shop_cache');
    setTimeout(() => { location.href = '/'; }, 900);
  } else { leavingListId = null; toast('לא הצלחנו לעזוב את הרשימה', { kind: 'error' }); }
}
async function deleteCurrentList() {
  const lid = currentListId;
  if (!lid) return;
  const others = (listMembers || []).filter(m => m.phone !== (currentUser && currentUser.phone)).length;
  const body = others ? `הרשימה וכל המוצרים יימחקו לצמיתות, גם אצל ${others === 1 ? 'משתתף אחד נוסף' : others + ' המשתתפים האחרים'}. אי אפשר לבטל.` : 'הרשימה וכל המוצרים יימחקו לצמיתות. אי אפשר לבטל.';
  if (!await askConfirm('למחוק את הרשימה?', body, 'מחיקה')) return;
  deletingListId = lid;
  let r = null;
  try { r = await post('/api/list/delete', { listId: lid }); } catch (e) {}
  if (r && r.ok) {
    Sheet.closeAll('navigate');
    store.del('shop_list'); store.del('shop_cache');
    toast('הרשימה נמחקה');
    setTimeout(() => { location.href = '/'; }, 900);
  } else { deletingListId = null; toast('לא הצלחנו למחוק את הרשימה', { kind: 'error' }); }
}

async function refreshLists() {
  try {
    const r = await api('/api/lists');
    if (r && Array.isArray(r.lists)) { myLists = r.lists; listsLoaded = true; }
  } catch (e) {}
  renderHeader();
  saveCache();
}
function renderLists(error) {
  const el = byId('listsList');
  if (!myLists.length) {
    el.innerHTML = error ? `<div class="srow no-icon"><span class="srow-label">לא הצלחנו לטעון את הרשימות</span><button class="btn btn-plain" type="button" id="listsRetry">לנסות שוב</button></div>` : '<div class="srow no-icon"><span class="spinner" aria-hidden="true"></span></div>';
    const rb = byId('listsRetry'); if (rb) rb.onclick = () => openLists();
    return;
  }
  el.innerHTML = myLists.map(l => {
    const cur = l.id === currentListId;
    const sub = `${l.done} מתוך ${l.total} בעגלה · ${l.members === 1 ? 'משתתף אחד' : l.members + ' משתתפים'}`;
    return `<button class="srow no-icon${cur ? ' is-current' : ''}" type="button" data-id="${esc(l.id)}" ${cur ? 'aria-current="true"' : ''}><span class="srow-label"><bdi>${esc(l.title)}</bdi><span class="srow-sub">${esc(sub)}</span></span>${l.isOwner ? '<span class="tag">שלי</span>' : ''}${cur ? icon('i-check', 'check-mark') : ''}</button>`;
  }).join('');
  el.querySelectorAll('.srow[data-id]').forEach(b => b.addEventListener('click', () => {
    const id = b.dataset.id;
    el.querySelectorAll('.srow').forEach(x => x.classList.toggle('is-current', x === b));
    setTimeout(() => { Sheet.close('listsModal', 'button'); switchList(id); }, reduced ? 0 : 140);
  }));
}
async function openLists(returnFocus) {
  renderLists(false);
  if (!Sheet.isOpen('listsModal')) Sheet.open('listsModal', { returnFocus });
  let ok = true;
  try { const r = await api('/api/lists'); if (r && Array.isArray(r.lists)) myLists = r.lists; else ok = false; } catch (e) { ok = false; }
  renderHeader();
  if (Sheet.isOpen('listsModal')) renderLists(!ok);
}
function switchList(id) {
  if (!id || id === currentListId) return;
  setCurrentList(id);
  if (/^\/l\//.test(location.pathname)) history.replaceState(null, '', '/');
  state = []; stateLoaded = false; listMembers = []; currentListOwner = null; doneFired = false; lastToggler = null;
  pending.forEach(p => clearTimeout(p.timer)); pending.clear(); remoteBy.clear(); qtyDraft.clear();
  clearHolds(); placed.clear(); finishFlights();
  pendingFinisher = null; lastFinisher = null; clearTimeout(doneOpenTimer);
  pendingFresh = []; regroupUntil = 0; regroupBusy = false; clearTimeout(regroupTimer);
  hideReceipt(); hideSuggest();
  animateList = false; cartSec = null;
  listEl.textContent = '';
  render();
  window.scrollTo(0, 0);
  if (ws) { const old = ws; ws = null; wsReady = false; old.onclose = null; try { old.close(); } catch (e) {} }
  connect();
}

/* ================= all done, celebration, island, confetti ================= */
function waHref(num, text) { const n = waNumber(num); return `https://wa.me/${n}?text=${encodeURIComponent(text)}`; }
function openDone(finisher, o) {
  o = o || {};
  const me = currentUser && currentUser.phone;
  const amFinisher = !!(me && finisher && finisher.phone === me);
  const others = (listMembers || []).filter(m => m && m.phone && m.phone !== me && /\d{6,}/.test(digits(m.phone)));
  const list = byId('doneWaList');
  const badge = byId('doneBadge');
  badge.classList.toggle('anim', !reduced);
  if (amFinisher) {
    byId('doneModal-title').textContent = 'סיימת! הכול בעגלה';
    const names = joinNames(others.map(o => firstName(o.name)).filter(Boolean));
    byId('doneMsg').textContent = others.length ? `לעדכן את ${names} ${g('שאתה', 'שאת')} בדרך לקופות?` : 'קנייה טובה!';
    const text = 'סיימתי את הרשימה, בדרך לקופות. צריך עוד משהו?';
    let h = others.length ? others.map(o => `<a class="sbtn sbtn-wa" target="_blank" rel="noopener" href="${esc(waHref(o.phone, text))}">${icon('i-chat')}<span>וואטסאפ ל${esc(firstName(o.name) || 'משתתף')}</span></a>`).join('')
      : ((listMembers || []).length > 1 ? `<a class="sbtn sbtn-wa" target="_blank" rel="noopener" href="https://wa.me/?text=${encodeURIComponent(text)}">${icon('i-chat')}<span>שליחה בוואטסאפ</span></a>` : '');
    h += '<button class="sbtn sbtn-plain" type="button" id="doneClear">לפנות את העגלה לפעם הבאה</button>';
    list.innerHTML = h;
    byId('doneClear').onclick = () => { Sheet.close('doneModal', 'button'); lastDestructive = { label: 'clearDone', n: counts().done }; send({ type: 'clearDone' }); };
  } else {
    const f = firstName(finisher && finisher.name) || 'מישהו';
    byId('doneModal-title').textContent = `${f} ${gOf(finisher && finisher.gender, 'סיים', 'סיימה')} את הרשימה`;
    byId('doneMsg').textContent = 'הזדמנות אחרונה להוסיף משהו לפני הקופות.';
    const text = `רגע לפני הקופות, ${g('אני מוסיף', 'אני מוסיפה')} עוד משהו לרשימה`;
    let h = '<button class="sbtn sbtn-primary" type="button" id="doneAdd">הוספת מוצר</button>';
    if (finisher && /\d{6,}/.test(digits(finisher.phone))) h += `<a class="sbtn sbtn-wa" target="_blank" rel="noopener" href="${esc(waHref(finisher.phone, text))}">${icon('i-chat')}<span>וואטסאפ ל${esc(f)}</span></a>`;
    list.innerHTML = h;
    byId('doneAdd').onclick = () => { Sheet.close('doneModal', 'button'); setTimeout(() => focusAddBar(null), 60); };
  }
  Sheet.open('doneModal', { initialFocus: 'sheet' });
  if (amFinisher && !o.quiet) {
    haptic('allDone');
    const r = badge.getBoundingClientRect();
    setTimeout(() => confetti({ x: r.left + r.width / 2, y: r.top + r.height / 2, count: 100 }), 320);
  }
}

function showJoinCard(members) {
  const me = currentUser && currentUser.phone;
  const others = (members || []).filter(m => m && m.phone !== me && m.name);
  const names = joinNames([...new Set(others.map(o => firstName(o.name)))]);
  byId('celebrateTitle').textContent = 'מזל טוב!';
  byId('celebrateMsg').textContent = `${g('אתה עכשיו מסונכרן עם', 'את עכשיו מסונכרנת עם')} ${names || 'הרשימה'}`;
  const faces = [{ name: currentUser && currentUser.name, gender: myGender() }, ...others.slice(0, 3)];
  byId('celFaces').innerHTML = faces.map(m => faceHtml(m)).join('');
  const cel = byId('celebrate');
  cel.removeAttribute('data-closing');
  cel.hidden = false; void cel.offsetHeight;
  cel.setAttribute('data-open', '');
  announce(byId('celebrateMsg').textContent);
  const r = byId('celCard').getBoundingClientRect();
  confetti({ x: r.left + r.width / 2, y: r.top + 30, count: 120 });
  clearTimeout(cel._t);
  cel._t = setTimeout(closeCelebrate, 3200);
}
function closeCelebrate() {
  const cel = byId('celebrate');
  if (cel.hidden) return;
  cel.removeAttribute('data-open'); cel.setAttribute('data-closing', '');
  clearTimeout(cel._t);
  setTimeout(() => { if (!cel.hasAttribute('data-open')) { cel.hidden = true; cel.removeAttribute('data-closing'); } }, 220);
}
byId('celCard').addEventListener('click', closeCelebrate);
function showIsland(name, gender) {
  const el = byId('island');
  const f = firstName(name) || 'מישהו';
  el.innerHTML = `${faceHtml({ name, gender })}<span>${esc(f)} ${gOf(gender, 'הצטרף לרשימה', 'הצטרפה לרשימה')}</span>`;
  el.removeAttribute('data-closing');
  el.hidden = false; void el.offsetHeight;
  el.setAttribute('data-open', '');
  clearTimeout(el._t);
  el._t = setTimeout(hideIsland, 3000);
}
function hideIsland() {
  const el = byId('island');
  el.removeAttribute('data-open'); el.setAttribute('data-closing', '');
  setTimeout(() => { if (!el.hasAttribute('data-open')) { el.hidden = true; el.removeAttribute('data-closing'); } }, 220);
}
byId('island').addEventListener('pointerdown', hideIsland);

let confettiStop = null;
function confetti(o) {
  if (reduced) return;
  if (confettiStop) confettiStop();
  const cv = document.createElement('canvas');
  cv.className = 'confetti-canvas';
  cv.setAttribute('aria-hidden', 'true');
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  const W = innerWidth, H = innerHeight;
  cv.width = W * dpr; cv.height = H * dpr;
  document.body.appendChild(cv);
  const cx = cv.getContext('2d'); cx.scale(dpr, dpr);
  const colors = ['#1baf7a', '#ffb100', '#2a78d6', '#e11d74', '#9b59b6', '#ff6b35', '#34d39a'];
  const n = Math.min(200, o.count || 100);
  const ox = o.x != null ? o.x : W / 2, oy = o.y != null ? o.y : H * 0.3;
  const ps = [];
  for (let i = 0; i < n; i++) {
    const a = -Math.PI / 2 + (Math.random() - 0.5) * Math.PI * 1.1;
    const sp = 380 + Math.random() * 520;
    ps.push({ x: ox, y: oy, vx: Math.cos(a) * sp, vy: Math.sin(a) * sp, w: 5 + Math.random() * 6, h: 8 + Math.random() * 8, r: Math.random() * 6.28, vr: (Math.random() - 0.5) * 12, c: colors[i % colors.length], round: Math.random() > 0.6 });
  }
  let last = performance.now(), t0 = last, raf = 0, stopped = false;
  function stop() { if (stopped) return; stopped = true; cancelAnimationFrame(raf); cv.remove(); confettiStop = null; document.removeEventListener('visibilitychange', stop); }
  function frame(t) {
    const dt = Math.min(0.033, (t - last) / 1000); last = t;
    const life = (t - t0) / 1000;
    cx.clearRect(0, 0, W, H);
    for (const p of ps) {
      p.vx *= 0.985; p.vy = p.vy * 0.985 + 900 * dt; p.x += p.vx * dt; p.y += p.vy * dt; p.r += p.vr * dt;
      cx.save(); cx.globalAlpha = Math.max(0, 1 - Math.max(0, life - 1.4) / 0.8);
      cx.translate(p.x, p.y); cx.rotate(p.r); cx.fillStyle = p.c;
      if (p.round) { cx.beginPath(); cx.arc(0, 0, p.w / 2, 0, 6.28); cx.fill(); } else cx.fillRect(-p.w / 2, -p.h / 2, p.w, p.h * Math.abs(Math.cos(p.r)));
      cx.restore();
    }
    if (life > 2.2) return stop();
    raf = requestAnimationFrame(frame);
  }
  document.addEventListener('visibilitychange', stop);
  raf = requestAnimationFrame(frame);
  confettiStop = stop;
}

/* ================= merge (08 §4 on the blocking sheet) ================= */
function openMerge(j) {
  return new Promise(resolve => {
    const own = j.ownItems || [], target = j.targetItems || [];
    const targetNames = new Set(target.map(t => normName(t.name)));
    const rows = own.map(it => ({ ...it, dup: targetNames.has(normName(it.name)) }));
    const sel = new Set(rows.map((r, i) => (r.dup ? -1 : i)).filter(i => i >= 0));
    const N = rows.length;
    byId('mergeSub').textContent = `הצטרפת לרשימה משותפת. ברשימה שלך היו ${N === 1 ? 'מוצר אחד' : N + ' מוצרים'}. ${g('סמן', 'סמני')} מה להעביר אליה.`;
    const listEl2 = byId('mergeList');
    listEl2.innerHTML = rows.map((r, i) => `<button type="button" class="mg-row" role="checkbox" aria-checked="${sel.has(i)}" data-i="${i}"><span class="mg-box" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M6.5 12.5l3.6 3.6 7.4-8.2"/></svg></span><span class="mg-label"><bdi>${esc(r.name)}</bdi>${r.qty ? ` <span class="mg-qty"><bdi dir="ltr">×${esc(r.qty)}</bdi></span>` : ''}${r.dup ? '<br><span class="mg-dup">כבר ברשימה</span>' : ''}</span></button>`).join('');
    const tgt = byId('mergeTarget');
    tgt.hidden = !target.length;
    byId('mergeTargetLabel').textContent = `מה כבר יש ברשימה המשותפת (${target.length})`;
    byId('mergeTargetList').innerHTML = target.map(t => `<li><bdi>${esc(t.name)}</bdi>${t.qty ? ` <bdi dir="ltr">×${esc(t.qty)}</bdi>` : ''}</li>`).join('');
    byId('mergeErr').hidden = true;
    const sync = () => {
      const n = sel.size;
      byId('mergeCount').textContent = `${n} מתוך ${N} נבחרו`;
      byId('mergeAll').textContent = n === N ? 'ניקוי הבחירה' : 'בחירת הכול';
      byId('mergeApplyLabel').textContent = n === 0 ? 'להמשיך בלי להעביר' : n === 1 ? 'להעביר מוצר אחד' : `להעביר ${n} מוצרים`;
      listEl2.querySelectorAll('.mg-row').forEach(b => b.setAttribute('aria-checked', sel.has(+b.dataset.i) ? 'true' : 'false'));
    };
    listEl2.onclick = e => { const b = e.target.closest('.mg-row'); if (!b) return; const i = +b.dataset.i; if (sel.has(i)) sel.delete(i); else sel.add(i); sync(); };
    byId('mergeAll').onclick = () => { if (sel.size === N) sel.clear(); else rows.forEach((r, i) => sel.add(i)); sync(); };
    sync();
    async function resolveMerge(items, btn) {
      byId('mergeErr').hidden = true;
      Sheet.setBusy('mergeModal', btn, true);
      let r = null;
      try { r = await post('/api/merge', { listId: currentListId, ownListId: j.ownListId, items: items.map(it => ({ name: it.name, cat: it.cat })) }); } catch (e) {}
      Sheet.setBusy('mergeModal', btn, false);
      if (r && r.ok) {
        Sheet.close('mergeModal', 'programmatic');
        const n = items.length;
        toast(n === 0 ? 'הרשימה הקודמת נמחקה' : n === 1 ? 'מוצר אחד עבר לרשימה המשותפת' : `${n} מוצרים עברו לרשימה המשותפת`, { kind: 'success' });
        refreshLists();
        resolve(true);
      } else if (r && r._status === 403) {
        Sheet.close('mergeModal', 'programmatic');
        toast('מישהו הצטרף בינתיים לרשימה הקודמת שלך, אז היא נשארת כמו שהיא.');
        resolve(false);
      } else {
        const er = byId('mergeErr'); er.textContent = 'לא הצלחנו להעביר את המוצרים. הרשימה הקודמת לא נמחקה.'; er.hidden = false;
      }
    }
    byId('mergeApply').onclick = () => resolveMerge(rows.filter((r, i) => sel.has(i)), byId('mergeApply'));
    byId('mergeDiscard').onclick = async () => {
      if (await askConfirm(N === 1 ? 'למחוק את המוצר?' : `למחוק את ${N} המוצרים?`, 'הרשימה הקודמת תימחק, ואי אפשר יהיה לשחזר אותה.', 'למחוק')) resolveMerge([], byId('mergeDiscard'));
    };
    Sheet.open('mergeModal', { dismissible: false, initialFocus: 'sheet' });
  });
}

/* ================= install (06 §8.10) + nudge ================= */
function isStandalone() { return !!((window.matchMedia && matchMedia('(display-mode: standalone)').matches) || navigator.standalone); }
function detectDevice() {
  const ua = navigator.userAgent || '';
  const iOS = /iPad|iPhone|iPod/.test(ua) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  const mac = /Macintosh|MacIntel/.test(ua) && !(navigator.maxTouchPoints > 1);
  const android = /Android/.test(ua);
  const win = /Windows/.test(ua);
  return iOS ? 'ios' : mac ? 'mac' : android ? 'android' : win ? 'windows' : 'other';
}
window.addEventListener('beforeinstallprompt', e => { e.preventDefault(); window.deferredPrompt = e; });
function buildInstallStep() {
  const el = byId('installStep');
  const os = detectDevice();
  const steps = s => `<ol class="install-steps">${s.map(x => `<li><span>${x}</span></li>`).join('')}</ol>`;
  if (isStandalone()) { el.innerHTML = '<p class="install-note">האפליקציה כבר מותקנת</p>'; return; }
  let h = '';
  if (window.deferredPrompt) h += '<button class="sbtn sbtn-primary" type="button" id="pwaInstallBtn">התקנה עכשיו</button><p class="install-note">אין כפתור? אפשר גם ידנית:</p>';
  if (os === 'ios') h += steps(['הקשה על כפתור השיתוף <b>(ריבוע עם חץ)</b> בסרגל של Safari', 'גלילה ובחירה ב<b>הוספה למסך הבית</b>', 'הקשה על <b>הוספה</b>']);
  else if (os === 'android') h += steps(['הקשה על תפריט הדפדפן <b>⋮</b>', 'בחירה ב<b>הוספה למסך הבית</b> או <b>התקנת אפליקציה</b>', 'הקשה על <b>הוספה</b>']);
  else if (os === 'mac') h += steps(['ב-Safari: <b>קובץ ← הוספה ל-Dock</b>', 'הקשה על <b>הוספה</b>']);
  else if (os === 'windows') h += steps(['ב-Edge או Chrome: <b>תפריט ← אפליקציות ← התקנת האתר כאפליקציה</b>', 'הקשה על <b>התקנה</b>']);
  else h += steps(['פתיחת תפריט הדפדפן', 'בחירה ב<b>הוספה למסך הבית</b> או <b>התקנת אפליקציה</b>']);
  el.innerHTML = h;
  const b = byId('pwaInstallBtn');
  if (b) b.onclick = async () => {
    const dp = window.deferredPrompt; if (!dp) return;
    dp.prompt();
    const c = await dp.userChoice; window.deferredPrompt = null;
    if (c && c.outcome === 'accepted') { markInstalled(); Sheet.close('installModal', 'programmatic'); toast('האפליקציה נוספה למסך הבית', { kind: 'success' }); }
  };
}
function openInstall(returnFocus) { buildInstallStep(); Sheet.open('installModal', { returnFocus }); }
function markInstalled() { store.set('shop_install_done', '1'); hideNudge(); }
byId('installDone').addEventListener('click', () => { markInstalled(); Sheet.close('installModal', 'button'); });
function maybeShowInstallBanner() {
  if (store.get('shop_install_done') === '1' || isStandalone()) return;
  byId('installBanner').hidden = false;
}
function hideNudge() {
  const b = byId('installBanner');
  if (b.hidden) return;
  b.classList.add('is-leaving');
  setTimeout(() => { b.hidden = true; b.classList.remove('is-leaving'); }, reduced ? 0 : 160);
}
byId('ibDone').addEventListener('click', () => openInstall(byId('ibDone')));
byId('ibClose').addEventListener('click', () => { store.set('shop_install_done', '1'); hideNudge(); });

/* ================= prices: "כמה עולה הסל?" (eifo-zol behind /api/prices) =================
   Hidden entirely unless /api/me (or /api/auth) says prices:true. The basket check prices every item per store:
   an item linked to a supermarket product (item.barcode) by that product, any other one by its text (the price
   API picks the matching product per store). The cheapest unit price per item is kept per device and list for
   12 h (shop_prices_<listId>) and shown under the item name. */
const NF2 = (() => { try { return new Intl.NumberFormat('he-IL', { minimumFractionDigits: 2, maximumFractionDigits: 2 }); } catch (e) { return { format: n => n.toFixed(2) }; } })();
const NF1 = (() => { try { return new Intl.NumberFormat('he-IL', { maximumFractionDigits: 1 }); } catch (e) { return { format: n => String(Math.round(n * 10) / 10) }; } })();
/* ₪ is prefixed by hand: he-IL currency output puts it after the number and adds bidi marks */
function ils(v) { const n = typeof v === 'number' ? v : parseFloat(v); return Number.isFinite(n) ? '₪' + NF2.format(n) : ''; }
function ilsHtml(v) { const s = ils(v); return s ? `<bdi dir="ltr">${esc(s)}</bdi>` : ''; }
function pricesOn() { return !!(currentUser && currentUser.prices); }
const PRICE_TTL = 12 * 3600 * 1000;
const RADII = [5, 10, 25];
const priceState = { prefs: null, chains: null, basket: null, basketList: null, status: 'idle', error: null, open: new Set(), linkSig: '' };
let pricePer = null, priceHead = null, pricePerList = null;

function priceKey(id) { return 'shop_prices_' + (id || currentListId); }
function syncPricePer() {
  pricePerList = currentListId;
  const c = store.json(priceKey(), null);
  const fresh = c && typeof c === 'object' && +c.at && Date.now() - c.at < PRICE_TTL;
  pricePer = fresh ? ownMap(c.per) : null;
  priceHead = fresh && c.head && typeof c.head === 'object' ? c.head : null;
}
function priceFor(item) {
  if (!pricesOn()) return null;
  if (pricePerList !== currentListId) syncPricePer();
  const e = pricePer && pricePer[item.id];
  if (!e || typeof e !== 'object' || !e.p) return null;
  // a link, an unlink or a rename since the check makes the price someone else's
  return (item.barcode ? e.bc === item.barcode : !e.bc && e.q === item.name) ? e : null;
}
function rowPriceHtml(item) {
  const e = priceFor(item);
  return e ? `<span class="row-price">מ-${ilsHtml(e.p)}<span class="sr">, המחיר הזול באזור</span></span>` : '';
}
function savePriceResult(r) {
  const per = {}, ids = itemIndex();
  Object.keys(r.perItem || {}).forEach(id => { const it = ids.get(id), e = r.perItem[id]; if (it && e && e.min_price) per[id] = it.barcode ? { p: e.min_price, c: e.chain_name || '', bc: it.barcode } : { p: e.min_price, c: e.chain_name || '', q: it.name }; });
  const s0 = r.stores && rankStores(r.stores)[0];
  // a partial top basket is shown by what the whole list would cost there (est), never as "הכי זול"
  const head = s0 ? { chain: s0.store.chain_name || '', name: s0.store.name || '', total: isFullBasket(s0) ? s0.total : (s0.est_total || s0.total), missing: missingCount(s0), partial: !isFullBasket(s0) } : null;
  store.setJson(priceKey(), { at: Date.now(), per, head });
  syncPricePer();
}
function linkSignature() { return state.map(c => c.items.map(it => it.id + ':' + (it.barcode || '') + ':' + it.qty + ':' + it.name).join(',')).join('|'); }

/* fetch wrapper: never throws; {_status:0, error:'offline'|'timeout'} without a network */
async function priceApi(path, opts) {
  if (navigator.onLine === false) return { _status: 0, error: 'offline' };
  const ctl = new AbortController();
  const t = setTimeout(() => ctl.abort(), 12000);
  try { return await api(path, Object.assign({ signal: ctl.signal }, opts || {})); }
  catch (e) { return { _status: 0, error: e && e.name === 'AbortError' ? 'timeout' : 'offline' }; }
  finally { clearTimeout(t); }
}
/* the server says the feature is off (503): hide it everywhere */
function pricesOff() {
  if (currentUser) currentUser.prices = false;
  ['pickSheet', 'locSheet', 'pricesSheet'].forEach(id => { if (Sheet.isOpen(id)) Sheet.close(id, 'programmatic'); });
  saveCache(); render();
  toast('השוואת המחירים לא זמינה כרגע');
}
function hasLoc(pr) { return !!pr && ((pr.lat != null && pr.lon != null) || !!pr.city); }
function isGeo(pr) { return !!pr && pr.lat != null && pr.lon != null; }
function locText(pr) {
  if (!hasLoc(pr)) return '';
  const r = `עד ${NF1.format(pr.radius_km)} ק״מ`;
  return isGeo(pr) ? `לפי המיקום שלך · ${r}` : `ב${pr.city} · ${r}`;
}
/* one position read: {lat, lon} or {error: 'denied'|'unavailable'|'timeout'}; never rejects. The browser's own
   timeout doesn't count the time a permission prompt is up, so a guard ends the wait regardless. */
function getPosition(o) {
  return new Promise(resolve => {
    if (!navigator.geolocation) { resolve({ error: 'unavailable' }); return; }
    let done = false;
    const fin = (v) => { if (!done) { done = true; clearTimeout(guard); resolve(v); } };
    const guard = setTimeout(() => fin({ error: 'timeout' }), o.timeout + (o.guard || 0));
    try {
      navigator.geolocation.getCurrentPosition(
        p => fin({ lat: Math.round(p.coords.latitude * 1000) / 1000, lon: Math.round(p.coords.longitude * 1000) / 1000 }),
        e => fin({ error: e && e.code === 1 ? 'denied' : e && e.code === 3 ? 'timeout' : 'unavailable' }),
        { enableHighAccuracy: false, timeout: o.timeout, maximumAge: o.maximumAge });
    } catch (e) { fin({ error: 'unavailable' }); }
  });
}
function kmBetween(a1, o1, a2, o2) {
  const R = 6371, r = Math.PI / 180, dA = (a2 - a1) * r, dO = (o2 - o1) * r;
  const h = Math.sin(dA / 2) ** 2 + Math.cos(a1 * r) * Math.cos(a2 * r) * Math.sin(dO / 2) ** 2;
  return 2 * R * Math.asin(Math.min(1, Math.sqrt(h)));
}
/* POST /api/prices/prefs: the saved prefs, or null (offline, refused, feature off) */
async function savePrefs(body) {
  const r = await priceApi('/api/prices/prefs', { method: 'POST', body: JSON.stringify(body) });
  if (r._status === 503) { pricesOff(); return null; }
  if (r._status !== 200 || !r.prefs) return null;
  priceState.prefs = r.prefs;
  return r.prefs;
}
const GEO_MSG = { denied: 'אין גישה למיקום. אפשר לבחור עיר, או לאשר מיקום בהגדרות הדפדפן.', unavailable: 'לא הצלחנו למצוא את המיקום. אפשר לבחור עיר.', timeout: 'לא הצלחנו למצוא את המיקום. אפשר לבחור עיר.' };
async function loadPrefs() {
  const r = await priceApi('/api/prices/prefs');
  if (r._status === 503) { pricesOff(); return null; }
  if (r._status === 200 && r.prefs) priceState.prefs = r.prefs;
  return r._status === 200 ? r.prefs : null;
}

/* ---- results sheet ---- */
async function openPrices(returnFocus) {
  if (!pricesOn()) return;
  if (!currentListId || !stateLoaded) { toast('הרשימה עוד לא נטענה'); return; }
  if (holdIds.size) departNow();
  if (priceState.basketList !== currentListId) { priceState.basket = null; priceState.open.clear(); }
  priceState.showAll = false; priceState.showFew = false;
  const firstUse = !priceState.prefs;
  if (firstUse) { priceState.status = 'loading'; priceState.error = null; }
  Sheet.open('pricesSheet', { returnFocus });
  if (firstUse) {
    renderPrices();
    await loadPrefs();
    if (!pricesOn() || !Sheet.isOpen('pricesSheet')) return;
  }
  const pr = priceState.prefs;
  if (pr && !hasLoc(pr)) { locateFirst(); return; }   // first use: the device's location, the city sheet only as a fallback
  if (isGeo(pr)) refreshPosition();                   // in parallel: the saved point answers now, a move > 1 km rechecks
  loadBasket();
}
/* first use: ask the device where we are (the browser's own prompt, with one line of context in the sheet) */
async function locateFirst() {
  priceState.status = 'locating'; priceState.error = null;
  renderPrices();
  const pos = await getPosition({ timeout: 8000, maximumAge: 5 * 60 * 1000, guard: 12000 });
  if (!Sheet.isOpen('pricesSheet') || priceState.status !== 'locating') return;   // closed, or the person chose a city
  if (pos.error) {
    priceState.status = 'no_location'; renderPrices();
    openLocation(byId('pricesSheet').querySelector('.sheet'), { reason: pos.error });
    return;
  }
  const saved = await savePrefs({ lat: pos.lat, lon: pos.lon, radius_km: 10 });
  if (!Sheet.isOpen('pricesSheet') || priceState.status !== 'locating') return;
  if (!saved) { priceState.status = 'error'; priceState.error = navigator.onLine === false ? 'offline' : 'upstream'; renderPrices(); return; }
  loadBasket({ noLocSheet: true });
}
/* GPS mode: a fresh position each time the basket opens. Silent: on failure the saved point stays;
   a move of more than ~1 km updates the prefs and rechecks the basket. */
let geoRefreshing = false;
async function refreshPosition() {
  if (geoRefreshing || !isGeo(priceState.prefs)) return;
  geoRefreshing = true;
  const pos = await getPosition({ timeout: 6000, maximumAge: 5 * 60 * 1000, guard: 3000 });
  geoRefreshing = false;
  const cur = priceState.prefs;
  if (pos.error || !isGeo(cur) || kmBetween(cur.lat, cur.lon, pos.lat, pos.lon) <= 1) return;
  const saved = await savePrefs({ lat: pos.lat, lon: pos.lon });
  if (saved && Sheet.isOpen('pricesSheet') && priceState.status !== 'locating') loadBasket({ quiet: true, noLocSheet: true });
}
let basketSeq = 0, basketTimer = 0;
async function loadBasket(o) {
  o = o || {};
  const seq = ++basketSeq, listId = currentListId;
  priceState.status = 'loading'; priceState.error = null;
  renderPrices();
  const t0 = performance.now();
  const r = await priceApi('/api/prices/basket', { method: 'POST', body: JSON.stringify({ listId }) });
  const dt = performance.now() - t0;
  if (dt < 350 && !o.quiet) await sleep(350 - dt);          // no flash of the skeleton on a fast answer
  if (seq !== basketSeq || listId !== currentListId) return;
  if (r._status === 200 && Array.isArray(r.stores)) {
    priceState.basket = r; priceState.basketList = listId; priceState.status = 'ok';
    if (r.prefs) priceState.prefs = r.prefs;
    priceState.linkSig = linkSignature();
    savePriceResult(r);
    render();
  } else if (r._status === 400 && r.error === 'no_location') {
    priceState.status = 'no_location';
    if (!o.noLocSheet && Sheet.isOpen('pricesSheet')) openLocation(byId('pricesSheet').querySelector('.sheet'));
  } else if (r._status === 503) { pricesOff(); return; }
  else { priceState.status = 'error'; priceState.error = r._status === 0 ? 'offline' : 'upstream'; }
  renderPrices();
  if (priceState.status === 'ok') {
    const s0 = rankStores(priceState.basket.stores)[0];
    announce(!s0 ? 'אין עדיין מחירים לסל' : isFullBasket(s0) ? `הכי זול: ${storeTitle(s0.store)}, ${ils(s0.total)}`
      : `הכי משתלם: ${storeTitle(s0.store)}${Number.isFinite(parseFloat(s0.est_total)) ? `, כ־${ils(s0.est_total)}` : ''}`);
  }
}
/* a list change while the results are open (a link, an undo, another member's add): recheck quietly */
function pricesOnState() {
  if (!Sheet.isOpen('pricesSheet') || priceState.status === 'loading' || priceState.basketList !== currentListId) return;
  const sig = linkSignature();
  if (sig === priceState.linkSig) return;
  priceState.linkSig = sig;
  clearTimeout(basketTimer);
  basketTimer = setTimeout(() => loadBasket({ quiet: true, noLocSheet: true }), 300);
}
function itemNamesFor(barcodes) {
  const want = new Set(barcodes || []), out = [];
  state.forEach(c => c.items.forEach(it => { if (it.barcode && want.has(it.barcode) && !out.includes(it.name)) out.push(it.name); }));
  return out;
}
/* the names of the list items a store is missing: the server lists their ids (missing_items); an older server
   only gives the barcodes */
function missingNames(s) {
  if (!Array.isArray(s.missing_items)) return itemNamesFor(s.missing);
  const ids = itemIndex(), out = [];
  s.missing_items.forEach(id => { const it = ids.get(id); if (it && !out.includes(it.name)) out.push(it.name); });
  return out;
}
/* list items (not barcodes) a store is missing: two items linked to one product are two missing items */
function missingCount(s) {
  if (Array.isArray(s.missing_items)) return s.missing_items.length;
  const n = itemNamesFor(s.missing).length; return n || (s.missing || []).length;
}
function storeTitle(st) { return [st.chain_name, st.name].filter(Boolean).join(' '); }
/* complete: the store has every item some store in range has (the server says so; an item found nowhere is not a
   gap). The server ranks by coverage, then by the estimated full total (est_total): its order is kept. An older
   server only sends upstream's order: complete baskets first by total, then partial ones by score. */
function isFullBasket(s) { return typeof s.complete === 'boolean' ? s.complete : !(Array.isArray(s.missing) && s.missing.length); }
function rankStores(stores) {
  if (stores.every(s => s.est_total !== undefined)) return stores.slice();
  const num = (v) => { const n = parseFloat(v); return Number.isFinite(n) ? n : Infinity; };
  return stores.slice().sort((a, b) => (isFullBasket(b) - isFullBasket(a))
    || (isFullBasket(a) ? num(a.total) - num(b.total) : num(a.score) - num(b.score))
    || num(a.store.distance_km) - num(b.store.distance_km));
}
/* found: a linked product some branch sells (it has a price), or a text item some branch matched */
function foundCount(b) { return b.linked.filter(id => b.perItem && b.perItem[id]).length + (Array.isArray(b.matched) ? b.matched.length : 0); }
const LOW_COVERAGE = 0.5;   // under half of the found items: listed apart, collapsed
/* a branch's distance means something only when its own address was located; a branch placed at its city's centre
   (geom_source 'city') shows the city alone */
function exactPlace(st) { return st.location_exact !== false && !(st.geom_source && st.geom_source !== 'address'); }
/* a product's pack size for a row ("500 גרם", "12 יח׳", "1.5 ליטר"); '' when the data can't be trusted */
function unitLabel(ut) {
  const t = String(ut || '').trim();
  if (/^(?:קילוגרם|קילו|ק["״]?ג|kg)$/i.test(t)) return 'ק״ג';
  if (/^(?:מיליליטר|מ["״]?ל|ml)$/i.test(t)) return 'מ״ל';
  if (/^(?:גרם|גר['׳]?|g|gr)$/i.test(t)) return 'גרם';
  if (/^(?:ליטר|l|lt)$/i.test(t)) return 'ליטר';
  return t;
}
function packSize(x) {
  const name = String(x.name_he || ''), uq = parseFloat(x.unit_qty), ut = String(x.unit_type || '').trim();
  const cnt = /(\d+)\s*(?:יח|יחידות)(?![א-ת])/.exec(name);
  if (/^(?:יח|יחיד)/.test(ut)) {                                   // "1 יחידות" under "ביצים 12 יח" says nothing
    if (cnt && +cnt[1] > 1) return `${cnt[1]} יח׳`;
    return Number.isFinite(uq) && uq > 1 && uq % 1 === 0 ? `${uq} יח׳` : '';
  }
  if (!Number.isFinite(uq) || uq <= 0 || !ut) return '';
  if (cnt || /(^|\s)(?:ביצים|ביצי)(?=\s|$)/.test(name)) return '';      // a counted pack stored as a weight
  return `${NF1.format(uq)} ${unitLabel(ut)}`;
}
const STORES_SHOWN = 6;   // the cheapest + the next 5; "הצגת עוד" for the rest (up to 10)
function prState(ic, title, sub, btn, act) {
  return `<div class="pr-state">${icon(ic)}<h3 class="state-title">${esc(title)}</h3>${sub ? `<p class="state-sub">${esc(sub)}</p>` : ''}${btn ? `<button class="btn btn-primary" type="button" data-pr="${act}">${esc(btn)}</button>` : ''}</div>`;
}
function renderPrices() {
  const body = byId('pricesBody');
  const pr = priceState.prefs;
  byId('pricesLocLine').hidden = !hasLoc(pr);
  setText(byId('pricesLoc'), locText(pr));
  body.setAttribute('aria-busy', priceState.status === 'loading' ? 'true' : 'false');
  const st = priceState.status;
  if (st === 'loading' && !(priceState.basket && priceState.basketList === currentListId)) {
    const row = '<div class="pr-skel-row"><span class="skel-dot" style="inline-size:24px;block-size:24px"></span><span class="skel-line" style="inline-size:50%"></span><span style="flex:1"></span><span class="skel-line" style="inline-size:56px"></span></div>';
    body.innerHTML = `<div class="skel" aria-hidden="true"><div class="pr-skel-head"></div><div class="pr-skel-rows">${row.repeat(4)}</div></div><p class="pr-loading-text"><span class="spinner" aria-hidden="true"></span>בודקים מחירים בסניפים…</p>`;
    return;
  }
  if (st === 'loading') return;                                 // a recheck: the last result stays until the new one
  if (st === 'locating') {
    body.innerHTML = `<div class="pr-state">${icon('i-locate')}<h3 class="state-title">מחפשים סניפים לידך…</h3><p class="state-sub">כדי להשוות מחירים בסניפים הקרובים, הדפדפן יבקש לשתף את המיקום.</p><button class="btn btn-plain" type="button" data-pr="loc">בחירת עיר במקום</button></div>`;
    return;
  }
  if (st === 'no_location') { body.innerHTML = prState('i-pin', 'איפה עושים קניות?', 'כדי להשוות מחירים צריך לדעת באיזה אזור לחפש.', 'בחירת מיקום', 'loc'); return; }
  if (st === 'error') {
    body.innerHTML = priceState.error === 'offline'
      ? prState('i-offline', 'אין קליטה כרגע', 'אפשר לבדוק מחירים כשתהיה קליטה.', 'לנסות שוב', 'retry')
      : prState('i-tag', 'לא הצלחנו להביא מחירים', 'שרת המחירים לא ענה. כדאי לנסות שוב בעוד רגע.', 'לנסות שוב', 'retry');
    return;
  }
  const b = priceState.basket;
  if (!b) { body.innerHTML = ''; return; }
  // linked: chosen products · matched: found by their text (an older server has no matched) · unlinked: found nowhere
  const priced = b.linked.length + (Array.isArray(b.matched) ? b.matched.length : 0);
  const total = priced + b.unlinked.length;
  if (!total) { body.innerHTML = prState('i-cart', 'הרשימה ריקה', 'מוסיפים מוצרים, ואז אפשר לבדוק כמה הם עולים.', '', ''); return; }
  let h = '';
  if (b.stores_in_range === 0) {
    // no branch at all within the radius: not a matching problem, so no per-item linking either
    const km = pr && Number.isFinite(+pr.radius_km) ? NF1.format(+pr.radius_km) : '';
    body.innerHTML = prState('i-pin', 'אין סניפים באזור הזה', `לא מצאנו סניפים${km ? ` עד ${km} ק״מ` : ' באזור'}. אפשר להגדיל את המרחק או לבחור עיר.`, 'שינוי מיקום', 'loc');
    return;
  }
  if (!priced) {
    // an older price API only returns branches that sell something: no match and no branch in range look the same
    h += prState('i-tag', 'לא מצאנו את המוצרים בסניפים באזור', 'אפשר לבחור לכל מוצר את המוצר המדויק בסופר, או להגדיל את המרחק.', 'שינוי מיקום', 'loc');
  } else if (!b.stores.length) {
    h += prState('i-pin', 'לא מצאנו סניפים עם המוצרים האלה', 'אפשר להגדיל את המרחק או לבחור אזור אחר.', 'שינוי מיקום', 'loc');
  } else {
    const ranked = rankStores(b.stores), itemsById = itemIndex();
    const foundN = foundCount(b);
    const s0 = ranked[0], miss0 = missingCount(s0), full0 = isFullBasket(s0), base = full0 ? parseFloat(s0.total) : NaN;
    const missText = (n) => (n === 1 ? 'חסר מוצר אחד' : `חסרים ${n}`);
    const est = (s) => { const n = parseFloat(s.est_total); return Number.isFinite(n) ? n : NaN; };
    // the headline describes the store it names: a complete basket is "הכי זול" with its total; a partial one is
    // "הכי משתלם" with what the whole list would cost (its items + the cheapest price elsewhere of the rest)
    if (full0) h += `<div class="pr-head" role="group" aria-label="התוצאה הזולה"><p class="pr-best">הכי זול: <bdi>${esc(storeTitle(s0.store))}</bdi> <span class="pr-sum">· ${ilsHtml(s0.total)}</span></p>`;
    else {
      const e0 = est(s0);
      h += `<div class="pr-head" role="group" aria-label="התוצאה המשתלמת"><p class="pr-best">הכי משתלם: <bdi>${esc(storeTitle(s0.store))}</bdi> <span class="pr-sum">· ${Number.isFinite(e0) ? `כ־${ilsHtml(e0)}` : ilsHtml(s0.total)}</span></p>`;
    }
    const have0 = Math.max(0, foundN - miss0);
    const sub0 = full0 ? `כל ${foundN} המוצרים שנמצאו באזור יש בסניף`
      : `<span class="pr-warn">סל חלקי · ${missText(miss0)}</span> · נמצאו בסניף ${have0} מתוך ${foundN} מוצרים${Number.isFinite(est(s0)) ? ` · כולל השלמה של ${miss0 === 1 ? 'מוצר אחד' : miss0 + ' מוצרים'} במחיר הזול באזור` : ''}`;
    h += `<p class="pr-sub">${sub0}</p></div>`;
    // branches with under half of the items are listed apart, collapsed: a drugstore is no basket option
    const low = (s) => typeof s.coverage === 'number' && s.coverage < LOW_COVERAGE && s !== s0;
    const main = ranked.filter(s => !low(s)), few = ranked.filter(low);
    const hiddenN = priceState.showAll ? 0 : Math.max(0, main.length - STORES_SHOWN);
    h += `<h3 class="sgroup-title" id="prStoresTitle">${main.length > 1 ? 'השוואה בין הסניפים' : 'הסניף שנמצא'}</h3>`;
    h += '<ul class="pr-stores" role="list" aria-labelledby="prStoresTitle">';
    const storeRow = (s, i) => {
      const id = 'ps-' + i, sid = String(s.store.id != null ? s.store.id : i);
      const open = priceState.open.has(sid);
      const missing = missingNames(s);
      const mcount = missingCount(s);
      const meta = [];
      if (s.store.distance_km != null && exactPlace(s.store)) meta.push(`${NF1.format(s.store.distance_km)} ק״מ`);
      if (s.store.channel === 'online') meta.push('באתר'); else if (s.store.city) meta.push(s.store.city);
      const metaHtml = esc(meta.join(' · ')) + (mcount ? `<span class="pr-partial"><span class="pr-warn nowrap">סל חלקי · ${missText(mcount)}</span>${missing.length ? ': ' + esc(missing.join(', ')) : ''}</span>` : '');
      // the gap to the cheapest complete basket; a partial basket's total isn't comparable, so it gets none
      let delta = '';
      if (i === 0 && Number.isFinite(base)) delta = '<span class="pr-delta is-best">הכי זול</span>';
      else if (!mcount && Number.isFinite(base)) {
        const d = Math.round((parseFloat(s.total) - base) * 100) / 100;
        delta = d > 0 ? `<span class="pr-delta"><bdi dir="ltr">+${esc(ils(d))}</bdi><span class="sr"> יותר</span></span>` : '<span class="pr-delta">אותו מחיר</span>';
      } else if (!mcount) {
        // a complete basket under a partial top one: marked as such, with its gap to the top one's estimate
        const e0 = est(s0), d = Number.isFinite(e0) ? Math.round((parseFloat(s.total) - e0) * 100) / 100 : NaN;
        delta = `<span class="pr-delta pr-full">סל מלא${d > 0 ? ` · <bdi dir="ltr">+${esc(ils(d))}</bdi><span class="sr"> יותר מהמשתלם</span>` : ''}</span>`;
      } else if (Number.isFinite(est(s))) delta = `<span class="pr-delta pr-est">כ־<bdi dir="ltr">${esc(ils(est(s)))}</bdi> עם השלמה</span>`;
      const lines = (s.lines || []).map(ln => {
        const promo = ln.promo_applied && typeof ln.promo_applied === 'object';
        const size = ln.is_weighted ? '' : packSize(ln);
        const sizeHtml = size ? `<span class="pr-size"> · <bdi>${esc(size)}</bdi></span>` : '';
        const promoHtml = promo ? `<span class="pr-promo">מבצע${ln.promo_applied.description ? ' · ' + esc(ln.promo_applied.description) : ''}</span>` : '';
        // found by the item's text: the list's words first, the store's product under them ("בערך" when the store
        // has no exact match); a tap picks the exact product, which then wins over the text
        let name = `<bdi>${esc(ln.name_he || '')}</bdi>${sizeHtml}${promoHtml}`;
        if (ln.match === 'exact' || ln.match === 'similar') {
          const its = (Array.isArray(ln.item_ids) ? ln.item_ids : []).map(x => itemsById.get(x)).filter(Boolean);
          const label = [...new Set(its.map(x => x.name))].join(', ') || ln.query || '';
          const head = its.length ? `<button class="pr-line-link" type="button" data-link="${esc(its[0].id)}" aria-label="${esc(label)}, בחירת המוצר המדויק"><bdi>${esc(label)}</bdi></button>` : `<bdi>${esc(label)}</bdi>`;
          name = `${head}<span class="pr-line-prod"><bdi>${esc(ln.name_he || '')}</bdi>${sizeHtml}${ln.match === 'similar' ? '<span class="pr-approx">בערך</span>' : ''}${promoHtml}</span>`;
        }
        // the sum must add up: with a promotion, the list price struck through next to the price paid per unit;
        // a weighed product's qty is in kg
        const q = parseFloat(ln.qty), lt = parseFloat(ln.line_total), up = parseFloat(ln.unit_price);
        const qtyTxt = ln.is_weighted ? `${NF2.format(q)} ק״ג` : String(ln.qty);
        let unitTxt = esc(ils(ln.unit_price));
        if (promo && q > 0 && Number.isFinite(lt) && Number.isFinite(up) && Math.abs(lt / q - up) >= 0.005) unitTxt = `<s>${esc(ils(up))}</s> ${esc(ils(lt / q))}`;
        return `<li class="pr-line"><span class="pr-line-name">${name}</span><span class="pr-line-calc"><bdi dir="ltr">${esc(qtyTxt)} × ${unitTxt}</bdi></span><span class="pr-line-total">${ilsHtml(ln.line_total)}</span></li>`;
      }).join('');
      return `<li class="pr-store${mcount ? ' is-partial' : ''}" data-sid="${esc(sid)}"${open ? ' data-open' : ''}${hiddenN && i >= STORES_SHOWN && i < main.length ? ' hidden' : ''}><button class="pr-store-btn" type="button" aria-expanded="${open}" aria-controls="${id}"><span class="pr-rank" aria-hidden="true">${i + 1}</span><span class="pr-store-main"><bdi class="pr-store-name">${esc(storeTitle(s.store))}</bdi><span class="pr-store-meta">${metaHtml}</span></span><span class="pr-store-end"><span class="pr-store-total">${ilsHtml(s.total)}</span>${delta}</span>${icon('i-chevron-down', 'chev')}</button><div class="pr-lines" id="${id}"${open ? '' : ' inert'}><div class="pr-lines-clip"><ul role="list">${lines || `<li class="pr-missing">אין בסניף הזה אף מוצר מהסל</li>`}</ul></div></div></li>`;
    };
    h += main.map((s, i) => storeRow(s, i)).join('') + '</ul>';
    if (hiddenN) h += `<button class="btn btn-plain pr-more" type="button" data-pr="more">הצגת עוד (${hiddenN})</button>`;
    if (few.length) {
      h += `<details class="pr-few"${priceState.showFew ? ' open' : ''}><summary class="sgroup-title">סניפים עם מעט מהמוצרים (${few.length})</summary>`;
      h += `<ul class="pr-stores" role="list">${few.map((s, i) => storeRow(s, main.length + i)).join('')}</ul></details>`;
    }
  }
  // list-wide: how many of the list's items some branch in the area has
  if (priced && b.stores.length && b.unlinked.length) h += `<p class="pr-hint pr-found">${foundCount(b)} מתוך ${total} מוצרים נמצאו בסופרים באזור</p>`;
  if (b.unlinked.length) {
    h += `<h3 class="sgroup-title" id="prUnlinkedTitle">מוצרים בלי התאמה (${b.unlinked.length})</h3><p class="pr-hint">הקשה על מוצר כדי לבחור אותו בסופר</p><div class="sgroup pr-unlinked" role="group" aria-labelledby="prUnlinkedTitle">`;
    b.unlinked.forEach(u => { h += `<button class="srow" type="button" data-link="${esc(u.itemId)}">${icon('i-search')}<span class="srow-label"><bdi>${esc(u.name)}</bdi></span><svg class="icon chev icon--dir" aria-hidden="true"><use href="#i-chevron-fwd"/></svg></button>`; });
    h += '</div>';
  }
  body.innerHTML = h;
}
byId('pricesBody').addEventListener('click', e => {
  const sb = e.target.closest('.pr-store-btn');
  if (sb) {
    const li = sb.closest('.pr-store'), sid = li.dataset.sid;
    const open = !li.hasAttribute('data-open');
    if (open) priceState.open.add(sid); else priceState.open.delete(sid);
    li.toggleAttribute('data-open', open);
    sb.setAttribute('aria-expanded', String(open));
    li.querySelector('.pr-lines').inert = !open;
    return;
  }
  const ln = e.target.closest('[data-link]');
  if (ln) { const hit = findItem(ln.dataset.link); if (hit) openPicker(hit.item, ln); else toast('המוצר כבר לא ברשימה'); return; }
  const a = e.target.closest('[data-pr]');
  if (a && a.dataset.pr === 'retry') loadBasket();
  else if (a && a.dataset.pr === 'loc') {
    if (priceState.status === 'locating') { priceState.status = 'no_location'; renderPrices(); }   // the pending position is ignored
    openLocation(priceState.status === 'no_location' ? byId('pricesSheet').querySelector('.sheet') : a);
  } else if (a && a.dataset.pr === 'more') {
    priceState.showAll = true;
    const first = byId('pricesBody').querySelector('.pr-store[hidden]');
    byId('pricesBody').querySelectorAll('.pr-store[hidden]').forEach(li => { li.hidden = false; });
    a.remove();
    if (first) first.querySelector('.pr-store-btn').focus({ preventScroll: true });
  }
});
// the few-items group stays as the user left it across a quiet recheck
byId('pricesBody').addEventListener('toggle', e => { if (e.target.matches && e.target.matches('.pr-few')) priceState.showFew = e.target.open; }, true);
byId('pricesLocBtn').addEventListener('click', () => openLocation(byId('pricesLocBtn')));
byId('menuPrices').addEventListener('click', fromSheet('actionsSheet', () => openPrices(moreBtn)));
byId('priceCta').addEventListener('click', () => openPrices(byId('priceCta')));
function renderPriceEntry() {
  const on = pricesOn() && stateLoaded;
  const { total } = counts();
  byId('pricesGroup').hidden = !on;
  if (on && pricePerList !== currentListId) syncPricePer();
  const head = on ? priceHead : null;
  setText(byId('menuPricesValue'), head && head.total ? ils(head.total) : '');
  const cta = byId('priceCta');
  cta.hidden = !on || !total || editing;
  if (!cta.hidden) {
    const sub = head && head.total ? `${head.partial ? 'הכי משתלם' : 'הכי זול'}: <bdi>${esc([head.chain, head.name].filter(Boolean).join(' '))}</bdi> <span class="nowrap">· ${head.partial ? 'כ־' : ''}${ilsHtml(head.total)}</span>` : 'השוואת מחירים בסניפים שלידך';
    const el = byId('priceCtaSub'); if (el._h !== sub) { el.innerHTML = sub; el._h = sub; }
  }
}

/* ---- location sheet ---- */
const loc = { lat: null, lon: null, city: null, radius: 10, clubs: new Set(), kind: null, citySeq: 0, cityCtl: null, cityTimer: 0, cities: [], cityIdx: -1 };
async function openLocation(returnFocus, o) {
  if (!pricesOn()) return;
  const pr = priceState.prefs || await loadPrefs() || { city: null, lat: null, lon: null, radius_km: 10, club_chains: [] };
  if (!pricesOn()) return;
  loc.lat = pr.lat; loc.lon = pr.lon; loc.city = pr.city; loc.radius = pr.radius_km || 10;
  loc.clubs = new Set(pr.club_chains || []);
  loc.kind = pr.lat != null && pr.lon != null ? 'geo' : pr.city ? 'city' : null;
  locCity.value = loc.kind === 'city' ? pr.city : '';
  byId('locGeoMsg').textContent = o && o.reason ? GEO_MSG[o.reason] || GEO_MSG.unavailable : ''; byId('locCityMsg').textContent = ''; byId('locSaveMsg').hidden = true;
  hideCities();
  renderLocation();
  Sheet.open('locSheet', { returnFocus, initialFocus: '#locGeo' });
  loadChains();
}
function renderLocation() {
  byId('locGeo').setAttribute('aria-pressed', String(loc.kind === 'geo'));
  byId('locCityCheck').toggleAttribute('hidden', loc.kind !== 'city');   // an <svg>: no .hidden property
  const radii = RADII.includes(loc.radius) ? RADII : [...RADII, loc.radius].sort((a, b) => a - b);
  byId('locRadius').innerHTML = radii.map(r => `<button class="chip-btn" type="button" role="radio" aria-checked="${r === loc.radius}" data-r="${r}"><bdi>${NF1.format(r)}</bdi> ק״מ</button>`).join('');
  byId('locSave').disabled = !loc.kind;
}
function renderClubs() {
  if (!priceState.chains) return;
  byId('locClubs').innerHTML = priceState.chains.length
    ? priceState.chains.map(c => `<button class="chip-btn" type="button" aria-pressed="${loc.clubs.has(c.id)}" data-c="${c.id}"><bdi>${esc(c.name_he)}</bdi></button>`).join('')
    : '<p class="field-help">לא נמצאו רשתות</p>';
}
async function loadChains() {
  if (priceState.chains) { renderClubs(); return; }
  byId('locClubs').innerHTML = '';
  const r = await priceApi('/api/prices/chains');
  if (r._status === 200 && Array.isArray(r.chains)) priceState.chains = r.chains;
  else if (r._status === 503) { pricesOff(); return; }
  else { byId('locClubs').innerHTML = '<p class="field-help">לא הצלחנו לטעון את הרשתות</p>'; return; }
  renderClubs();
}
byId('locRadius').addEventListener('click', e => { const b = e.target.closest('[data-r]'); if (!b) return; loc.radius = +b.dataset.r; renderLocation(); });
byId('locClubs').addEventListener('click', e => {
  const b = e.target.closest('[data-c]'); if (!b) return;
  const id = +b.dataset.c;
  if (loc.clubs.has(id)) loc.clubs.delete(id); else loc.clubs.add(id);
  b.setAttribute('aria-pressed', String(loc.clubs.has(id)));
});
byId('locGeo').addEventListener('click', () => {
  const btn = byId('locGeo'), msg = byId('locGeoMsg');
  msg.textContent = '';
  if (!navigator.geolocation) { msg.textContent = 'המכשיר לא נותן מיקום. אפשר לבחור עיר.'; return; }
  btn.setAttribute('aria-busy', 'true');
  navigator.geolocation.getCurrentPosition(p => {
    btn.removeAttribute('aria-busy');
    loc.lat = Math.round(p.coords.latitude * 1000) / 1000; loc.lon = Math.round(p.coords.longitude * 1000) / 1000;
    loc.kind = 'geo'; loc.city = null; locCity.value = ''; hideCities();
    renderLocation();
  }, err => {
    btn.removeAttribute('aria-busy');
    msg.textContent = err && err.code === 1 ? 'אין גישה למיקום. אפשר לאשר אותה בהגדרות הדפדפן, או לבחור עיר.' : 'לא הצלחנו למצוא את המיקום. אפשר לבחור עיר.';
  }, { enableHighAccuracy: false, timeout: 10000, maximumAge: 10 * 60 * 1000 });
});
const locCity = byId('locCity');
locCity.addEventListener('input', () => {
  const q = locCity.value.trim();
  if (loc.kind === 'city' && q !== loc.city) { loc.kind = null; loc.city = null; renderLocation(); }
  byId('locCityMsg').textContent = '';
  clearTimeout(loc.cityTimer);
  if (loc.cityCtl) { loc.cityCtl.abort(); loc.cityCtl = null; }
  if (q.length < 2) { hideCities(); return; }
  loc.cityTimer = setTimeout(() => fetchCities(q), 200);
});
locCity.addEventListener('keydown', e => {
  if (e.isComposing) return;
  const n = loc.cities.length;
  if (e.key === 'ArrowDown' && n) { e.preventDefault(); setCityIdx(Math.min(n - 1, loc.cityIdx + 1)); }
  else if (e.key === 'ArrowUp' && n) { e.preventDefault(); setCityIdx(Math.max(0, loc.cityIdx - 1)); }
  else if (e.key === 'Enter') { e.preventDefault(); if (n) pickCity(loc.cities[Math.max(0, loc.cityIdx)]); }
});
async function fetchCities(q) {
  const seq = ++loc.citySeq;
  const ctl = new AbortController(); loc.cityCtl = ctl;
  let r;
  try { r = await api('/api/prices/cities?q=' + encodeURIComponent(q), { signal: ctl.signal }); } catch (e) { r = { _status: e && e.name === 'AbortError' ? -1 : 0 }; }
  if (seq !== loc.citySeq || r._status === -1) return;
  loc.cityCtl = null;
  if (r._status === 503) { pricesOff(); return; }
  if (r._status !== 200 || !Array.isArray(r.cities)) { hideCities(); byId('locCityMsg').textContent = r._status === 0 ? 'אין קליטה כרגע' : 'לא הצלחנו לחפש ערים. כדאי לנסות שוב'; return; }
  loc.cities = r.cities.slice(0, 6); loc.cityIdx = -1;
  const box = byId('locCities');
  if (!loc.cities.length) { hideCities(); byId('locCityMsg').textContent = 'לא מצאנו עיר בשם הזה עם סניפים'; return; }
  box.innerHTML = loc.cities.map((c, i) => `<button class="srow no-icon" type="button" role="option" id="lc-${i}" aria-selected="false" data-i="${i}"><span class="srow-label"><bdi>${esc(c.name_he)}</bdi></span><span class="srow-value">${c.store_count === 1 ? 'סניף אחד' : `${c.store_count} סניפים`}</span></button>`).join('');
  box.hidden = false;
  locCity.setAttribute('aria-expanded', 'true');
}
function setCityIdx(i) {
  loc.cityIdx = i;
  byId('locCities').querySelectorAll('[role="option"]').forEach(b => b.setAttribute('aria-selected', String(+b.dataset.i === i)));
  locCity.setAttribute('aria-activedescendant', 'lc-' + i);
}
function hideCities() {
  loc.cities = []; loc.cityIdx = -1;
  const box = byId('locCities'); box.hidden = true; box.innerHTML = '';
  locCity.setAttribute('aria-expanded', 'false'); locCity.removeAttribute('aria-activedescendant');
}
function pickCity(c) {
  if (!c) return;
  loc.kind = 'city'; loc.city = c.name_he; loc.lat = null; loc.lon = null;
  locCity.value = c.name_he;
  hideCities();
  byId('locGeoMsg').textContent = '';
  renderLocation();
}
byId('locCities').addEventListener('pointerdown', e => e.preventDefault());   // the field keeps focus (and the keyboard)
byId('locCities').addEventListener('click', e => { const b = e.target.closest('[data-i]'); if (b) pickCity(loc.cities[+b.dataset.i]); });
byId('locSave').addEventListener('click', async () => {
  if (!loc.kind) return;
  const btn = byId('locSave'), msg = byId('locSaveMsg');
  msg.hidden = true;
  const body = { radius_km: loc.radius, club_chains: [...loc.clubs] };
  if (loc.kind === 'geo') { body.lat = loc.lat; body.lon = loc.lon; } else body.city = loc.city;
  Sheet.setBusy('locSheet', btn, true);
  const saved = await savePrefs(body);
  Sheet.setBusy('locSheet', btn, false);
  if (!pricesOn()) return;
  if (!saved) { msg.textContent = navigator.onLine === false ? 'אין קליטה, המיקום לא נשמר' : 'המיקום לא נשמר. כדאי לנסות שוב'; msg.hidden = false; return; }
  Sheet.close('locSheet', 'button');
  if (Sheet.isOpen('pricesSheet')) loadBasket({ noLocSheet: true });
});

/* ---- product picker ---- */
const pick = { item: null, seq: 0, ctl: null, timer: 0, items: [] };
function openPicker(item, returnFocus) {
  if (!pricesOn()) return;
  if (!canWrite()) { toast('אין קליטה, השינוי לא נשמר', { kind: 'error' }); return; }
  pick.item = item;
  byId('pickSub').textContent = item.name;
  byId('pickRememberSub').textContent = `בפעם הבאה ש"${item.name}" יתווסף לרשימה, ההתאמה תהיה אוטומטית`;
  byId('pickRemember').checked = true;
  const cur = byId('pickCurrent');
  cur.hidden = !item.barcode;
  cur.innerHTML = item.barcode ? `מותאם עכשיו: <b><bdi>${esc(item.productName || item.barcode)}</bdi></b>` : '';
  byId('pickFoot').hidden = !item.barcode;
  const inp = byId('pickInput');
  inp.value = (parseQuantity(item.name).name || item.name).split(/\s+/).filter(t => /[\p{L}\p{N}]/u.test(t)).join(' ');
  byId('pickResults').innerHTML = '';
  Sheet.open('pickSheet', { returnFocus, initialFocus: inp, onClose: () => { if (pick.ctl) pick.ctl.abort(); clearTimeout(pick.timer); pick.item = null; } });
  searchProducts(inp.value.trim());
}
function pickState(ic, title, sub, retry) {
  return `<div class="pr-state">${icon(ic)}<h3 class="state-title">${esc(title)}</h3>${sub ? `<p class="state-sub">${esc(sub)}</p>` : ''}${retry ? '<button class="btn" type="button" data-pk="retry">לנסות שוב</button>' : ''}</div>`;
}
async function searchProducts(q) {
  clearTimeout(pick.timer);
  if (pick.ctl) { pick.ctl.abort(); pick.ctl = null; }
  const box = byId('pickResults');
  const seq = ++pick.seq;
  if (q.length < 2) { box.innerHTML = pickState('i-search', 'מה לחפש?', 'כותבים לפחות שתי אותיות מהשם של המוצר.'); return; }
  const slow = setTimeout(() => { if (seq === pick.seq) box.innerHTML = '<p class="pr-loading-text"><span class="spinner" aria-hidden="true"></span>מחפשים בסופר…</p>'; }, 250);
  const ctl = new AbortController(); pick.ctl = ctl;
  let r;
  if (navigator.onLine === false) r = { _status: 0 };
  else { try { r = await api(`/api/prices/search?q=${encodeURIComponent(q)}&list=${encodeURIComponent(currentListId)}`, { signal: ctl.signal }); } catch (e) { r = { _status: e && e.name === 'AbortError' ? -1 : 0 }; } }
  clearTimeout(slow);
  if (seq !== pick.seq || r._status === -1) return;
  pick.ctl = null;
  if (r._status === 503) { pricesOff(); return; }
  if (r._status !== 200 || !Array.isArray(r.items)) {
    box.innerHTML = r._status === 0 ? pickState('i-offline', 'אין קליטה כרגע', 'אפשר לחפש כשתהיה קליטה.', true) : pickState('i-tag', 'החיפוש לא הצליח', 'שרת המחירים לא ענה. כדאי לנסות שוב.', true);
    return;
  }
  // nothing for every word ("דוריטוס סגול": no product says "סגול"): the same search with fewer words from the end,
  // up to two tries, said above the rows
  let shownQ = q;
  const toks = q.split(/\s+/).filter(Boolean);
  for (let k = toks.length - 1, tries = 0; !r.items.length && k >= 1 && tries < 2; k--, tries++) {
    const q2 = toks.slice(0, k).join(' ');
    if (q2.length < 2) break;
    let r2;
    try { r2 = await api(`/api/prices/search?q=${encodeURIComponent(q2)}&list=${encodeURIComponent(currentListId)}`, { signal: ctl.signal }); } catch (e) { r2 = null; }
    if (seq !== pick.seq) return;
    if (!r2 || r2._status !== 200 || !Array.isArray(r2.items)) break;
    if (r2.items.length) { r = r2; shownQ = q2; }
  }
  // products sold somewhere in the area first (by how many branches), then the rest; stable within each
  const sc = (x) => (x.min_price == null ? -1 : Number.isFinite(x.store_count) ? x.store_count : 0);
  pick.items = r.items.map((x, i) => [x, i]).sort((a, b) => (sc(a[0]) > 0) === (sc(b[0]) > 0) ? a[1] - b[1] : sc(b[0]) - sc(a[0])).map(a => a[0]);
  const curBc = pick.item && pick.item.barcode;
  // first row: no fixed product, each branch picks its own match for the item's text. A product sold by one chain
  // (fresh produce, a chain's own code) would leave the item missing everywhere else. Shown with no results too.
  const autoName = pick.item ? pick.item.name : '';
  const auto = `<button class="srow no-icon pk-row pk-auto" type="button" role="listitem" data-pk="auto"${!curBc ? ' aria-current="true"' : ''}><span class="srow-label">כל מוצר מתאים (התאמה אוטומטית)<span class="srow-sub">כל סניף יתמחר את המוצר הזול שמתאים ל<bdi>"${esc(autoName)}"</bdi></span></span>${!curBc ? icon('i-check', 'check-mark') : ''}</button>`;
  if (!r.items.length) {
    box.innerHTML = pickState('i-search', 'לא מצאנו מוצר כזה', 'אפשר לנסות שם אחר או שם של יצרן.') + (pick.item ? `<div class="sgroup" role="list">${auto}</div>` : '');
    return;
  }
  const fewer = shownQ !== q ? `<p class="pr-hint">אין מוצר עם כל המילים. מוצגות תוצאות ל<bdi>"${esc(shownQ)}"</bdi></p>` : '';
  box.innerHTML = fewer + '<div class="sgroup" role="list">' + auto + pick.items.map((x, i) => {
    const size = packSize(x);
    const n = Number.isFinite(x.store_count) ? x.store_count : 0;
    const where = String(x.barcode).startsWith('int:') && x.chain_name ? `רק ב${x.chain_name}` : '';
    const count = x.min_price == null || !n ? '' : n === 1 ? 'בסניף אחד באזור' : `ב-${n} סניפים באזור`;
    const sub = [where || x.manufacturer, size, count].filter(Boolean).join(' · ');
    // twin rows (same name, maker and size) are told apart by their barcode's last digits
    const hint = typeof x.barcode_hint === 'string' && /^\d{1,13}$/.test(x.barcode_hint)
      ? `<span class="pk-hint"><span aria-hidden="true">ברקוד <bdi dir="ltr">…${esc(x.barcode_hint)}</bdi></span><span class="sr">ברקוד שמסתיים ב-${esc(x.barcode_hint)}</span></span>` : '';
    const subHtml = [sub ? `<bdi>${esc(sub)}</bdi>` : '', hint].filter(Boolean).join('<span aria-hidden="true"> · </span>');
    const price = x.min_price == null ? '<span class="pk-price none">אין מחיר באזור</span>'
      : `<span class="pk-price"><bdi dir="ltr">${esc(ils(x.min_price))}${x.max_price && x.max_price !== x.min_price ? '–' + esc(ils(x.max_price)) : ''}</bdi></span>`;
    const current = curBc && x.barcode === curBc;
    return `<button class="srow no-icon pk-row" type="button" role="listitem" data-i="${i}"${current ? ' aria-current="true"' : ''}><span class="srow-label"><bdi>${esc(x.name_he)}</bdi>${subHtml ? `<span class="srow-sub">${subHtml}</span>` : ''}</span>${price}${current ? icon('i-check', 'check-mark') : ''}</button>`;
  }).join('') + '</div>';
}
byId('pickInput').addEventListener('input', e => { clearTimeout(pick.timer); const q = e.target.value.trim(); pick.timer = setTimeout(() => searchProducts(q), 250); });
byId('pickInput').addEventListener('keydown', e => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); searchProducts(e.target.value.trim()); } });
byId('pickResults').addEventListener('click', e => {
  if (e.target.closest('[data-pk="retry"]')) { searchProducts(byId('pickInput').value.trim()); return; }
  if (e.target.closest('[data-pk="auto"]')) {                       // automatic match: unlink, or nothing to change
    if (pick.item && pick.item.barcode) chooseProduct(null, e.target.closest('[data-pk="auto"]'));
    else Sheet.close('pickSheet', 'button');
    return;
  }
  const b = e.target.closest('.pk-row'); if (!b) return;
  const x = pick.items[+b.dataset.i]; if (x) chooseProduct(x, b);
});
byId('pickUnlink').addEventListener('click', () => chooseProduct(null, byId('pickUnlink')));
async function chooseProduct(x, btn) {
  const hit = pick.item && findItem(pick.item.id);
  if (!hit) { Sheet.close('pickSheet', 'programmatic'); toast('המוצר כבר לא ברשימה'); return; }
  const remember = byId('pickRemember').checked;
  const msg = { type: 'linkProduct', listId: currentListId, itemId: hit.item.id, barcode: x ? x.barcode : null, productName: x ? x.name_he : '', remember };
  lastDestructive = { label: 'linkProduct', name: hit.item.name, product: x ? x.name_he : '', unlink: !x };
  const rows = byId('pickResults').querySelectorAll('.pk-row');
  rows.forEach(r => { r.disabled = true; });
  const isBtn = btn && btn.classList.contains('sbtn');
  if (isBtn) Sheet.setBusy('pickSheet', btn, true);
  const r = await sendAwait(msg);
  if (isBtn) Sheet.setBusy('pickSheet', btn, false);
  rows.forEach(rw => { rw.disabled = false; });
  if (r && r.error) { lastDestructive = null; toast(r.message || 'ההתאמה לא נשמרה', { kind: 'error' }); return; }
  haptic('add');
  Sheet.close('pickSheet', 'button');
}

/* ================= login (08 §1, phone first) ================= */
const loginScreen = byId('loginScreen'), appEl = byId('app');
const obForm = byId('obForm'), phoneInput = byId('loginPhone'), nameInput = byId('loginName');
let obStep = 'phone', obCanon = '', obBusy = false, obTried = false;
function inviteMode() { return /^\/l\/[A-Za-z0-9_-]+/.test(location.pathname); }
function obCopy() {
  const inv = inviteMode();
  byId('obInvite').hidden = !inv;
  const reg = obStep === 'register';
  byId('obTitle').textContent = reg ? 'נעים להכיר' : 'רשימת קניות';
  byId('obSub').textContent = reg ? (inv ? 'עוד שני פרטים ונכנסים לרשימה.' : 'עוד שני פרטים והרשימה מוכנה.')
    : (inv ? 'אחרי הכניסה הרשימה תופיע אצלך ותתעדכן אצל כולם.' : 'רשימה אחת לכל הבית, שמתעדכנת אצל כולם ברגע.');
  byId('loginBtnLabel').textContent = reg ? (inv ? 'הצטרפות לרשימה' : 'יצירת הרשימה') : 'המשך';
}
function obSetStep(step) {
  obStep = step;
  obForm.dataset.step = step;
  byId('obStep2').hidden = step !== 'register';
  byId('obPhoneGroup').hidden = step === 'register';
  byId('obPhoneEcho').textContent = fmtPhone(obCanon);
  obCopy();
  if (step === 'register') { if (!reduced) byId('obStep2').animate([{ opacity: 0, transform: 'translateY(8px)' }, { opacity: 1, transform: 'none' }], { duration: 280, easing: 'cubic-bezier(0.23,1,0.32,1)' }); nameInput.focus(); }
  else phoneInput.focus();
}
function obMsg(id, text, groupId) {
  byId(id).textContent = text || '';
  const grp = groupId ? byId(groupId) : null;
  if (grp) {
    grp.toggleAttribute('data-invalid', !!text);
    if (text && !reduced) { grp.classList.remove('shake'); void grp.offsetWidth; grp.classList.add('shake'); }
  }
}
function obPhoneError() {
  const d = digits(phoneInput.value);
  if (!d) return 'הזינו מספר טלפון';
  if (d.length < 9) return 'המספר קצר מדי. בדקו שהוא מלא';
  return null;
}
phoneInput.addEventListener('blur', () => {
  if (obTried) obMsg('phoneMsg', obPhoneError(), 'obPhoneGroup');
  const c = canonPhone(phoneInput.value);
  if (/^05\d{8}$/.test(c)) phoneInput.value = fmtPhone(c);
});
phoneInput.addEventListener('input', () => { if (byId('phoneMsg').textContent) obMsg('phoneMsg', '', 'obPhoneGroup'); });
nameInput.addEventListener('input', () => obMsg('nameMsg', '', 'obNameGroup'));
byId('genderSeg').addEventListener('change', () => { syncSeg(byId('genderSeg')); obMsg('genderMsg', '', 'obGenderGroup'); });
byId('obChange').addEventListener('click', () => obSetStep('phone'));
function obSetBusy(b) {
  obBusy = b;
  const btn = byId('loginBtn');
  if (b) btn.setAttribute('aria-busy', 'true'); else btn.removeAttribute('aria-busy');
  phoneInput.readOnly = b; nameInput.readOnly = b;
}
async function authReq(body) {
  return post('/api/auth', Object.assign({ list: store.get('shop_list') || undefined }, body));
}
obForm.addEventListener('submit', async e => {
  e.preventDefault();
  if (obBusy) return;
  const t0 = performance.now();
  const minBusy = async () => { const d = performance.now() - t0; if (d < 300) await sleep(300 - d); };
  if (obStep === 'phone') {
    obTried = true;
    const err = obPhoneError();
    if (err) { obMsg('phoneMsg', err, 'obPhoneGroup'); phoneInput.focus(); return; }
    obMsg('phoneMsg', '', 'obPhoneGroup');
    const raw = digits(phoneInput.value);
    obCanon = canonPhone(phoneInput.value);
    const tries = [obCanon];
    if (obCanon.startsWith('0')) tries.push('972' + obCanon.slice(1));
    else if (raw !== obCanon) tries.push(raw);
    obSetBusy(true);
    try {
      for (const ph of tries) {
        const r = await authReq({ phone: ph });
        if (r && r.token) { await minBusy(); obSetBusy(false); return onAuthSuccess(r, false); }
        if (!r || r._status !== 404) { await minBusy(); obSetBusy(false); obMsg('phoneMsg', 'משהו השתבש. נסו שוב', 'obPhoneGroup'); return; }
      }
      await minBusy(); obSetBusy(false);
      obSetStep('register');
    } catch (err2) {
      obSetBusy(false);
      obMsg('phoneMsg', 'אין חיבור לאינטרנט. נסו שוב כשתהיה קליטה', 'obPhoneGroup');
    }
    return;
  }
  // register
  const name = nameInput.value.trim();
  const gSel = obForm.querySelector('input[name="gender"]:checked');
  let bad = false;
  if (!name) { obMsg('nameMsg', 'איך קוראים לך?', 'obNameGroup'); bad = true; }
  if (!gSel) { obMsg('genderMsg', 'בחרו איך לפנות אליכם', 'obGenderGroup'); bad = true; }
  if (bad) { (name ? byId('gM') : nameInput).focus(); return; }
  obSetBusy(true);
  try {
    const r = await authReq({ phone: obCanon, name, gender: gSel.value });
    await minBusy(); obSetBusy(false);
    if (r && r.token) return onAuthSuccess(r, true);
    obMsg('nameMsg', 'משהו השתבש. נסו שוב', 'obNameGroup');
  } catch (err3) {
    obSetBusy(false);
    obMsg('nameMsg', 'אין חיבור לאינטרנט. נסו שוב כשתהיה קליטה', 'obNameGroup');
  }
});
async function onAuthSuccess(r, isNew) {
  token = r.token;
  store.set('shop_token', token);
  store.set('shop_last_phone', r.phone);
  currentUser = r;
  connStopped = false;
  setCurrentList(r.listId);
  const j = await enterApp(true);
  maybeShowInstallBanner();
  const f = firstName(currentUser.name);
  if (f && !(j && j.isNewJoin)) setTimeout(() => toast(isNew ? `נעים להכיר, ${f}! הרשימה שלך מוכנה` : `${g('ברוך שובך', 'ברוכה השבה')}, ${f}`, { kind: 'success' }), 400);
}
function showLogin() {
  appEl.hidden = true; addBar.hidden = true;
  loginScreen.hidden = false;
  measureBars();
  obCopy();
  const last = store.get('shop_last_phone');
  if (last) { phoneInput.value = fmtPhone(last); byId('loginBtn').focus({ preventScroll: true }); }
}
function showApp(animate) {
  const wasLogin = !loginScreen.hidden;
  loginScreen.hidden = true;
  appEl.hidden = false;
  addBar.hidden = false;
  measureBars();
  if (wasLogin && animate && !reduced) appEl.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 240, delay: 60, easing: 'cubic-bezier(0.23,1,0.32,1)', fill: 'backwards' });
  requestAnimationFrame(() => { measureBars(); onScrollFrame(); });
}

/* ================= join (08 §3) ================= */
async function joinFromLink() {
  const pm = location.pathname.match(/^\/l\/([A-Za-z0-9_-]+)/);
  if (!pm) return null;
  history.replaceState(null, '', '/');
  let j = null;
  try { j = await post('/api/join', { listId: pm[1] }); }
  catch (e) {
    toast(`לא הצלחנו להצטרף. ${g('בדוק', 'בדקי')} את הקליטה`, { kind: 'error', action: 'לנסות שוב', onAction: () => { location.href = '/l/' + pm[1]; } });
    return null;
  }
  if (!j || !j.listId) return { dead: true };
  setCurrentList(j.listId);
  if (j.members) listMembers = j.members;
  return j;
}
async function enterApp(fromLogin) {
  const hadLink = inviteMode();
  const j = await joinFromLink();
  if (hadLink && j && !j.dead) { state = []; stateLoaded = false; }
  showApp(fromLogin);
  render();
  connect();
  if (j && j.dead) showAlert('הקישור לא פעיל', 'ייתכן שהרשימה נמחקה. אפשר לבקש קישור חדש ממי ששלח אותו.', 'לרשימה שלי', () => Sheet.close('alertModal', 'programmatic'));
  else if (j) {
    if (j.needsMerge) await openMerge(j);
    if (j.isNewJoin) setTimeout(() => showJoinCard(j.members || listMembers), 300);
    else toast('הרשימה הזו כבר אצלך');
  }
  return j;
}

/* ================= boot ================= */
html.setAttribute('data-conn', 'connecting');
(async function boot() {
  if (token) {
    let r = null, offline = false;
    const pref = store.get('shop_list');
    /* C21: a slow network must not leave the screen blank. The cached list paints now (read-only until
       'init'), /api/me and the socket reconcile it when they arrive. */
    const early = loadCache();
    let painted = false;
    if (early && early.user && early.listId && early.state && early.listId === pref && !inviteMode()) {
      currentUser = early.user; currentListId = early.listId; currentListOwner = early.owner || null;
      state = normalizeState(early.state); stateLoaded = true;
      listMembers = early.members || []; myLists = early.lists || [];
      showApp(false);
      render();
      painted = true;
    }
    const SLOW = {};
    const meP = api('/api/me' + (pref ? '?list=' + encodeURIComponent(pref) : ''));
    try {
      // with the cached list on screen, a stalled /api/me must not hold the app: after 7 s the socket goes ahead
      // on the cached identity (its 'init' is the truth). Without a cache there is nothing better than waiting.
      r = painted ? await Promise.race([meP, sleep(7000).then(() => SLOW)]) : await meP;
    } catch (e) { offline = true; }
    if (r === SLOW) {
      meP.catch(() => {});
      problemShown = true;
      setConn('connecting');
      connect();
      return;
    }
    if (r && !r.listId && (r._status >= 500 || !r._status)) offline = true;   // server or proxy trouble: same as no network
    if (r && r.listId) {
      currentUser = r;
      setCurrentList(r.listId);
      const cache = loadCache();
      if (cache && cache.listId === r.listId && !inviteMode()) {   // paint the last known list at once; 'init' replaces it
        state = normalizeState(cache.state); stateLoaded = !!cache.state;
        listMembers = cache.members || []; currentListOwner = cache.owner || null; myLists = cache.lists || [];
      } else if (painted) { state = []; stateLoaded = false; listMembers = []; currentListOwner = null; }
      await enterApp(false);
      return;
    }
    const cache = offline ? loadCache() : null;
    if (cache && cache.user) {
      cacheBoot = true; problemShown = true;
      currentUser = cache.user; currentListId = cache.listId; currentListOwner = cache.owner || null;
      state = normalizeState(cache.state); stateLoaded = true;
      listMembers = cache.members || []; myLists = cache.lists || [];
      showApp(false);
      setConn('offline');
      render();
      connect();
      return;
    }
    if (r && r._status === 401) { store.del('shop_token'); token = null; }
    if (painted) { state = []; stateLoaded = false; }
  }
  showLogin();
})();

/* ================= service worker ================= */
if ('serviceWorker' in navigator) {
  window.addEventListener('load', () => { navigator.serviceWorker.register('/sw.js').catch(() => {}); });
}
