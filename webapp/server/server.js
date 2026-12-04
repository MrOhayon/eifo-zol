const http = require('http');
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const { WebSocketServer } = require('ws');

// ---------- config (defaults = production paths) ----------
const PORT = +process.env.PORT || 3003;
const WEB_DIR = process.env.WEB_DIR || '/var/www/shopping';
const DATA_DIR = process.env.DATA_DIR || '/opt/shopping-server';
const HTML_FILE = path.join(WEB_DIR, 'index.html');
const DB_FILE = path.join(DATA_DIR, 'db.json');
const DB_BACKUP_V1 = path.join(DATA_DIR, 'db.json.pre-v2');
const IMG_DIR = path.join(DATA_DIR, 'uploads');

const SESSION_TTL_MS = 180 * 24 * 3600 * 1000;   // sliding: 180 days since last use
const UNDO_WINDOW_MS = 2 * 60 * 1000;            // undo allowed for 2 minutes, and only if nothing changed since
const MAX_IMG_BYTES = 600 * 1024;                // new uploads
const MAX_LEGACY_IMG_BYTES = 8 * 1024 * 1024;    // base64 images found in a v1 db during migration
const LIMITS = { item: 80, qty: 10, cat: 40, name: 40, product: 80 };
// a supermarket barcode (GTIN 4–14 digits) or an eifo-zol internal code ("int:<chain code>:<item code>")
const BARCODE_RE = /^(?:\d{4,14}|int:\d{6,14}:[\w-]{1,20})$/;
const PRODUCT_MAP_MAX = 2000;                    // remembered name → product links per list

// ---------- supermarket-aisle classifier (shared with the browser) ----------
// Optional: without it the server behaves like v2 (no keys, no auto-classification).
// Looked up next to the served page first (production: WEB_DIR/js), then in the repo layout.
let CAT = null;
for (const f of [path.join(WEB_DIR, 'js', 'categories.js'), path.join(__dirname, '..', 'web', 'js', 'categories.js')]) {
  try { if (fs.existsSync(f)) { CAT = require(f); break; } } catch (e) { console.error('categories.js load error', e.message); }
}
if (!CAT) console.warn('categories.js not found — aisle classification disabled');
const RECAT_MIN_CONF = 0.25;   // recategorize moves an item only on a reasonably confident match

// ---------- input helpers (every value that comes from a client goes through these) ----------
// Client ids are used as keys into plain-object maps, so '__proto__', 'constructor', 'toString'… must never
// resolve to anything: lookups go through own-property checks, and the maps themselves have no prototype.
const hasOwn = (o, k) => typeof k === 'string' && Object.prototype.hasOwnProperty.call(o, k);
const nullMap = (o) => Object.assign(Object.create(null), o && typeof o === 'object' && !Array.isArray(o) ? o : {});
const isPlainObj = (v) => !!v && typeof v === 'object' && !Array.isArray(v);
// only strings (and finite numbers, e.g. a numeric qty) are text; objects/arrays/booleans are ''
function str(v) { return typeof v === 'string' ? v : (typeof v === 'number' && Number.isFinite(v) ? String(v) : ''); }
function clip(s, n) { return str(s).trim().slice(0, n); }
// a dash / colon / bullet at either end of an item name is a separator left over from "עגבניות – 1 ק"ג" (same rule
// as trimSeps in web/js/categories.js); inner hyphens stay ("קוקה-קולה")
const ITEM_SEP_EDGES = /^[\s\-‐-―−:|·•*]+|[\s\-‐-―−:|·•*,;]+$/g;
function itemName(s, n) { return clip(str(s).replace(ITEM_SEP_EDGES, ''), n); }
function normPhone(p) { return str(p).replace(/\D/g, ''); }
const isIdx = (v) => Number.isSafeInteger(v) && v >= 0 && v < 1e6;

// ---------- database ----------
// Shape is backward-compatible with the previous server.js:
//   sessions stays {token: phone}; session timestamps live in sessionMeta.
//   cats/items gain an `id` field, which the old code ignores.
// The four maps are prototype-less objects in memory; JSON.stringify writes them exactly like plain objects.
let db = { users: nullMap(), lists: nullMap(), sessions: nullMap(), sessionMeta: nullMap() };

function saveDb() {
  const tmp = DB_FILE + '.tmp';
  try {
    fs.writeFileSync(tmp, JSON.stringify(db, null, 2));
    fs.renameSync(tmp, DB_FILE);               // atomic replace
  } catch (e) { console.error('db save error', e.message); }
}

function loadDb() {
  if (fs.existsSync(DB_FILE)) {
    // a corrupt file must NOT be overwritten with an empty db — fail loudly instead
    db = JSON.parse(fs.readFileSync(DB_FILE, 'utf8'));
  }
  db.users = nullMap(db.users);
  db.lists = nullMap(db.lists);
  db.sessions = nullMap(db.sessions);
  db.sessionMeta = nullMap(db.sessionMeta);
  if (!db.schema || db.schema < 2) {
    if (fs.existsSync(DB_FILE) && !fs.existsSync(DB_BACKUP_V1)) fs.copyFileSync(DB_FILE, DB_BACKUP_V1);
    db.schema = 2;
  }
  migrate();
  saveDb();
}

function newHex(bytes) { return crypto.randomBytes(bytes).toString('hex'); }
function newItemId() { return newHex(5); }

function migrate() {
  const now = Date.now();
  if (!fs.existsSync(IMG_DIR)) fs.mkdirSync(IMG_DIR, { recursive: true });
  for (const [lid, L] of Object.entries(db.lists)) if (!isPlainObj(L)) delete db.lists[lid];
  // stable ids for categories and items; base64 images → files; junk rows (non-objects, no name) dropped
  for (const L of Object.values(db.lists)) {
    L.members = Array.isArray(L.members) ? L.members.filter(p => typeof p === 'string') : [L.owner];
    L.items = Array.isArray(L.items) ? L.items.filter(isPlainObj) : [];
    if (L.productMap != null) L.productMap = cleanProductMap(L.productMap);
    for (const c of L.items) {
      if (typeof c.id !== 'string' || !c.id) c.id = newItemId();
      c.name = str(c.name);
      // aisle key from the category name (legacy names included); names and items are never touched
      if (CAT) {
        if (c.key && !validKey(c.key)) delete c.key;
        if (!c.key) { const k = keyForName(c.name); if (k) c.key = k; }
      }
      const before = Array.isArray(c.items) ? c.items.length : 0;
      c.items = Array.isArray(c.items) ? c.items.filter(it => isPlainObj(it) && typeof it.name === 'string' && it.name.trim()) : [];
      if (c.items.length !== before) console.warn(`migrate: dropped ${before - c.items.length} junk row(s) in list ${L.id} / "${c.name}"`);
      for (const it of c.items) {
        if (typeof it.id !== 'string' || !it.id) it.id = newItemId();
        { const t = itemName(it.name, 1e4); if (t && t !== it.name) it.name = t; }   // "עגבניות –" from older pastes
        if (it.barcode != null && !validBarcode(it.barcode)) { delete it.barcode; delete it.productName; }
        if (typeof it.img === 'string' && it.img.startsWith('data:image/')) {
          const f = writeImage(it.img, MAX_LEGACY_IMG_BYTES);
          if (!f) console.warn(`migrate: image of item ${it.id} "${it.name}" in list ${L.id} could not be converted (type/size); the original is kept in ${DB_BACKUP_V1}`);
          it.img = f ? '/img/' + f : '';
        }
      }
    }
  }
  // drop references to lists that no longer exist; keep members ↔ memberLists consistent
  for (const [ph, u] of Object.entries(db.users)) {
    if (!isPlainObj(u)) { delete db.users[ph]; continue; }
    u.lists = (Array.isArray(u.lists) ? u.lists : []).filter(id => getList(id) && getList(id).owner === u.phone);
    u.memberLists = (Array.isArray(u.memberLists) ? u.memberLists : []).filter(id => getList(id) && getList(id).members.includes(u.phone));
  }
  for (const L of Object.values(db.lists)) {
    L.members = L.members.filter(p => getUser(p));
  }
  // session timestamps; expire stale ones
  for (const t of Object.keys(db.sessions)) {
    if (!isPlainObj(db.sessionMeta[t])) db.sessionMeta[t] = { seen: now };
    if (now - db.sessionMeta[t].seen > SESSION_TTL_MS) { delete db.sessions[t]; delete db.sessionMeta[t]; }
  }
  for (const t of Object.keys(db.sessionMeta)) if (!hasOwn(db.sessions, t)) delete db.sessionMeta[t];
}

// ---------- images (files, not base64 in db) ----------
const IMG_EXT = { jpeg: 'jpg', png: 'png', webp: 'webp', gif: 'gif' };
const IMG_TYPE = { jpg: 'image/jpeg', png: 'image/png', webp: 'image/webp', gif: 'image/gif' };
function writeImage(dataUrl, maxBytes) {
  if (typeof dataUrl !== 'string') return null;
  const m = /^data:image\/(jpeg|png|webp|gif);base64,([A-Za-z0-9+/=]+)$/.exec(dataUrl);
  if (!m) return null;
  const buf = Buffer.from(m[2], 'base64');
  if (!buf.length || buf.length > (maxBytes || MAX_IMG_BYTES)) return null;
  const file = newHex(16) + '.' + IMG_EXT[m[1]];
  fs.writeFileSync(path.join(IMG_DIR, file), buf);
  return file;
}
// delete image files nobody references (lists or a live undo snapshot); keep fresh files for a while
function gcImages() {
  try {
    const used = new Set();
    const collect = (cats) => (cats || []).forEach(c => (c.items || []).forEach(it => { if (it && typeof it.img === 'string' && it.img) used.add(path.basename(it.img)); }));
    Object.values(db.lists).forEach(L => collect(L.items));
    Object.values(undoSnaps).forEach(s => collect(s.items));
    const cutoff = Date.now() - 15 * 60 * 1000;
    for (const f of fs.readdirSync(IMG_DIR)) {
      if (used.has(f)) continue;
      const p = path.join(IMG_DIR, f);
      if (fs.statSync(p).mtimeMs < cutoff) fs.unlinkSync(p);
    }
  } catch (e) { console.error('gc error', e.message); }
}

// ---------- helpers ----------
function newListId() { while (true) { const id = newHex(8); if (!getList(id)) return id; } } // 64-bit; old 8-hex ids stay valid
function newToken() { return newHex(16); }
// the only way to resolve a list / user from an id (client input or not)
function getList(id) { return hasOwn(db.lists, id) && isPlainObj(db.lists[id]) ? db.lists[id] : null; }
function getUser(phone) { return hasOwn(db.users, phone) && isPlainObj(db.users[phone]) ? db.users[phone] : null; }

function createList(ownerPhone) {
  const id = newListId();
  db.lists[id] = { id, owner: ownerPhone, members: [ownerPhone], items: [] };
  return id;
}
function memberView(p) { const u = getUser(p); return { phone: p, name: u ? u.name : '', gender: u ? (u.gender || 'm') : 'm' }; }
function membersOf(L) { return L.members.map(memberView); }
function firstName(s) { return str(s).split(' ')[0]; }

function userListIds(user) {
  const ids = [...(user.lists || []), ...(user.memberLists || [])];
  return ids.filter((id, i) => ids.indexOf(id) === i && getList(id) && getList(id).members.includes(user.phone));
}
// the list to open: the preferred one if the user is a member, else first owned, else first member, else a new one
function listFor(user, preferred) {
  const pref = getList(preferred);
  if (pref && pref.members.includes(user.phone)) return pref.id;
  const own = (user.lists || []).filter(id => getList(id) && getList(id).owner === user.phone);
  if (own.length) return own[0];
  const member = (user.memberLists || []).filter(id => getList(id) && getList(id).members.includes(user.phone));
  if (member.length) return member[0];
  const id = createList(user.phone);
  user.lists = user.lists || [];
  user.lists.push(id);
  saveDb();
  return id;
}
function listSummary(L, phone) {
  const all = L.items.flatMap(c => c.items);
  const owner = getUser(L.owner);
  return {
    id: L.id, isOwner: L.owner === phone, ownerName: owner ? owner.name : '',
    title: L.owner === phone ? 'הרשימה שלי' : `הרשימה של ${firstName(owner && owner.name) || 'חבר'}`,
    members: L.members.length, total: all.length, done: all.filter(i => i.done).length
  };
}
function flatItems(cats, src) {
  const out = [];
  (cats || []).forEach(c => (c.items || []).forEach(it => out.push({ src: src || 0, cat: c.name, name: it.name, qty: it.qty || '' })));
  return out;
}
// item by id (current clients) or by catIndex/itemIndex (legacy ?session= pages). Indexes must be in-range
// integers and the hit a real item object — never Array.prototype, 'length', etc.
function findItem(L, msg) {
  if (msg.itemId != null) {
    if (typeof msg.itemId !== 'string' || !msg.itemId) return null;
    for (const c of L.items) { const i = c.items.findIndex(it => it.id === msg.itemId); if (i >= 0) return { cat: c, idx: i, item: c.items[i] }; }
    return null;
  }
  const ci = msg.catIndex, ii = msg.itemIndex;
  if (!isIdx(ci) || !isIdx(ii) || ci >= L.items.length) return null;
  const c = L.items[ci];
  if (!isPlainObj(c) || !Array.isArray(c.items) || ii >= c.items.length) return null;
  const it = c.items[ii];
  return isPlainObj(it) ? { cat: c, idx: ii, item: it } : null;
}
function catAtIndex(L, i) { return isIdx(i) && i < L.items.length && isPlainObj(L.items[i]) ? L.items[i] : null; }
function findCat(L, msg) {
  if (msg.catId != null) return typeof msg.catId === 'string' && msg.catId ? (L.items.find(c => c.id === msg.catId) || null) : null;
  return catAtIndex(L, msg.catIndex);
}
// ---------- aisle categories ----------
function validKey(k) { return !!(CAT && typeof k === 'string' && k.length <= 32 && CAT.byId(k)); }
function keyForName(name) { try { return CAT && typeof name === 'string' ? CAT.idForName(name) : null; } catch (e) { return null; } }
function classifyKey(text) {
  if (!CAT) return null;
  try { const r = CAT.classify(str(text)); return validKey(r.id) ? r.id : 'other'; } catch (e) { return 'other'; }
}
// aisle walking order: taxonomy order, custom categories 50, "other" last (99)
function catRank(c) {
  if (c.key && validKey(c.key)) return c.key === 'other' ? 99 : CAT.byId(c.key).order;
  if (!CAT) return 50;
  try { return CAT.sortKey(c.name); } catch (e) { return 50; }
}
function sortCats(L) { if (CAT) L.items.sort((a, b) => catRank(a) - catRank(b)); } // stable, in place
// New categories are APPENDED, never sorted into place (as in v2). Legacy pages (?session=, opened before v3)
// address items by catIndex/itemIndex and keep sending ops computed against the state they last rendered;
// re-sorting on every new aisle shifted existing categories under them, so an in-flight toggle/delete hit
// another member's item. Appending never moves an existing category. Current clients sort by aisle on render
// (app.js sortedCats: rank, then server order), so they are unaffected. Only the explicit 'recategorize'
// still re-sorts — a deliberate whole-list operation; a legacy op racing it can still miss (rare, accepted).
function insertCat(L, c) { L.items.push(c); return c; }
function catForKey(L, key) {
  return L.items.find(x => x.key === key) || insertCat(L, { id: newItemId(), name: CAT.byId(key).name, key, items: [] });
}
function catByName(L, name) {
  const n = clip(name, LIMITS.cat);
  if (!n) return CAT ? catForKey(L, 'other') : (L.items.find(x => x.name === 'נלווים') || insertCat(L, { id: newItemId(), name: 'נלווים', items: [] }));
  const exact = L.items.find(x => x.name === n);
  if (exact) return exact;
  const key = keyForName(n);
  if (key) return L.items.find(x => x.key === key) || insertCat(L, { id: newItemId(), name: n, key, items: [] });
  return insertCat(L, { id: newItemId(), name: n, items: [] });
}
// where an incoming item goes: catKey (authoritative) > catId > catIndex (legacy) > catName > server-side classification
function resolveCat(L, msg, itemName) {
  if (validKey(msg.catKey)) return catForKey(L, msg.catKey);
  const byId = typeof msg.catId === 'string' && msg.catId ? L.items.find(c => c.id === msg.catId) : null;
  if (byId) return byId;
  const byIdx = catAtIndex(L, msg.catIndex); // legacy
  if (byIdx) return byIdx;
  const name = msg.catName != null ? msg.catName : msg.cat;
  if (clip(name, LIMITS.cat)) return catByName(L, name);
  const k = classifyKey(itemName);
  return k ? catForKey(L, k) : catByName(L, '');
}
// Re-sort items into their aisles (DESIGN §6.2.6). Returns the new category array; L is NOT modified.
//  - custom categories (no valid key) and their items are never touched;
//  - items the user placed explicitly (item.manual from the add-bar chip, item.pinned/manual from moveItem) stay;
//  - categories sharing a key (legacy aliases such as מוצרי חלב + מוצרי חלב וביצים) are merged;
//  - a keyed category keeps its current name, unless that name is just a legacy alias of the aisle
//    (idForName(name) === key), which becomes the canonical aisle name; a user's own name for an aisle stays.
function recategorize(L) {
  const buckets = new Map(); // bucket key → { cat, keepEmpty }
  const aliasOnly = (c) => keyForName(c.name) === c.key;
  const bucketFor = (c) => {
    const bk = c.key && validKey(c.key) ? 'k:' + c.key : 'c:' + c.id;
    let b = buckets.get(bk);
    if (!b) {
      const name = bk[0] === 'k' && aliasOnly(c) ? CAT.byId(c.key).name : c.name;
      b = { cat: Object.assign({}, c, { name, items: [] }), keepEmpty: false };
      buckets.set(bk, b);
    }
    return b;
  };
  const aisle = (key) => {
    let b = buckets.get('k:' + key);
    if (!b) { b = { cat: { id: newItemId(), name: CAT.byId(key).name, key, items: [] }, keepEmpty: false }; buckets.set('k:' + key, b); }
    return b;
  };
  for (const c of L.items) { const b = bucketFor(c); if (!c.items.length) b.keepEmpty = true; }
  let moved = 0;
  for (const c of L.items) {
    const own = bucketFor(c);
    const custom = !(c.key && validKey(c.key));
    for (const it of c.items) {
      let target = own;
      if (!custom && !it.pinned && !it.manual) {
        let r = null; try { r = CAT.classify(str(it.name)); } catch (e) { r = null; }
        if (r && r.id !== 'other' && r.id !== c.key && validKey(r.id) && r.confidence >= RECAT_MIN_CONF) target = aisle(r.id);
      }
      if (target !== own) moved++;
      target.cat.items.push(it);
    }
  }
  const out = [...buckets.values()].filter(b => b.cat.items.length || b.keepEmpty).map(b => b.cat);
  out.sort((a, b) => catRank(a) - catRank(b));
  return { items: out, moved };
}
function pushItem(cat, name, qty, manual) {
  const n = itemName(name, LIMITS.item);
  if (!n) return null;
  const it = { id: newItemId(), name: n, qty: clip(qty, LIMITS.qty) };
  if (manual === true) it.manual = true;   // aisle picked explicitly by the user → recategorize leaves it alone
  cat.items.push(it);
  return it;
}

// ---------- product links (an item ↔ a supermarket product, for the price comparison) ----------
// item.barcode / item.productName are optional; old servers and clients ignore them.
// list.productMap remembers "this family's חלב is that product": normalized item name → {barcode, productName}.
// It is prototype-less in memory (keys are what people type: "constructor" is a fine product name).
function validBarcode(b) { return typeof b === 'string' && BARCODE_RE.test(b); }
function mapKey(name) { return normText(name).slice(0, 120); }
function cleanProductMap(m) {
  const out = Object.create(null);
  if (!isPlainObj(m)) return out;
  for (const k of Object.keys(m)) {
    const v = m[k];
    if (k && k.length <= 120 && isPlainObj(v) && validBarcode(v.barcode)) out[k] = { barcode: v.barcode, productName: clip(v.productName, LIMITS.product) };
  }
  return out;
}
function productMapOf(L) {
  if (!L.productMap || Object.getPrototypeOf(L.productMap) !== null) L.productMap = cleanProductMap(L.productMap);
  return L.productMap;
}
function rememberProduct(L, name, barcode, productName) {
  const k = mapKey(name);
  if (!k) return;
  const pm = productMapOf(L);
  delete pm[k];                             // re-insert: the most recent link is the newest key
  if (barcode) pm[k] = { barcode, productName: clip(productName, LIMITS.product) };
  const keys = Object.keys(pm);
  if (keys.length > PRODUCT_MAP_MAX) keys.slice(0, keys.length - PRODUCT_MAP_MAX).forEach(x => delete pm[x]);
}
function setProduct(it, barcode, productName) {
  if (barcode) { it.barcode = barcode; it.productName = clip(productName, LIMITS.product) || it.name; }
  else { delete it.barcode; delete it.productName; }
}
// a new item: the product the client picked (a catalog suggestion), else what this list remembers for the name
function linkNewItem(L, it, src) {
  if (validBarcode(src.barcode)) { setProduct(it, src.barcode, src.productName); return; }
  if (!L.productMap) return;
  const k = mapKey(it.name), pm = productMapOf(L);
  if (k && hasOwn(pm, k)) setProduct(it, pm[k].barcode, pm[k].productName);
}

// ---------- product catalog search (autocomplete) ----------
// catalog.json (built from the supermarket price feeds) is optional: without it only the generic
// dictionary terms are suggested. Accepted shapes: [product] | {items:[product]} | {products:[product]},
// product = { name|title|n, brand|manufacturer|b?, cat|catKey|category|c? (taxonomy id or Hebrew category name),
//             popularity|pop|count|p? } — the generated file (classify-catalog.js) uses the short keys n/b/c/p.
// Loading is asynchronous and chunked so a (re)load never stalls the event loop: searches keep using the
// previous index until the new one is complete, then all fields are swapped at once.
let catalog = { file: null, sig: '', products: [], words: [], ids: null };
const catalogState = { checkedAt: 0, loading: null };
function catalogPath() {
  if (process.env.CATALOG_FILE) return process.env.CATALOG_FILE;
  const inData = path.join(DATA_DIR, 'catalog.json');
  return fs.existsSync(inData) ? inData : path.join(__dirname, 'data', 'catalog.json');
}
function normText(s) {
  if (CAT) { try { return CAT.normalize(str(s)); } catch (e) { /* fall through */ } }
  return str(s).toLowerCase().replace(/[֑-ׇ]/g, '').replace(/['"`׳״]/g, '').replace(/[^\p{L}\p{N}\s]/gu, ' ').replace(/\s+/g, ' ').trim();
}
const tick = () => new Promise(r => setImmediate(r));
const firstOf = (p, keys) => { for (const k of keys) { const v = p[k]; if (v != null && v !== '') return v; } return undefined; };
async function buildCatalog(file) {
  const text = await fs.promises.readFile(file, 'utf8');
  await tick();
  let raw = JSON.parse(text);
  raw = Array.isArray(raw) ? raw : (isPlainObj(raw) && (Array.isArray(raw.items) ? raw.items : Array.isArray(raw.products) ? raw.products : null)) || [];
  const seen = new Set(), products = [], byWord = new Map();
  let slice = Date.now();
  for (let i = 0; i < raw.length; i++) {
    if ((i & 255) === 0 && Date.now() - slice > 12) { await tick(); slice = Date.now(); }
    const p = raw[i];
    if (!isPlainObj(p)) continue;
    const name = clip(firstOf(p, ['name', 'title', 'n']), 120);
    if (!name) continue;
    const brand = clip(firstOf(p, ['brand', 'manufacturer', 'b']), 60);
    const n = normText(name), nb = normText(brand);
    const dk = name.toLowerCase() + '|' + brand.toLowerCase();   // exact duplicates only: '3%' vs '1%' are different products
    if (!n || seen.has(dk)) continue;
    seen.add(dk);
    const rawCat = str(firstOf(p, ['cat', 'catKey', 'category', 'c']));
    const cat = validKey(rawCat) ? rawCat : (keyForName(rawCat) || classifyKey(name) || 'other');
    const pop = Number(firstOf(p, ['popularity', 'pop', 'count', 'p'])) || 0;
    const code = str(firstOf(p, ['code', 'barcode']));
    const idx = products.length;
    const w = [...new Set((n + ' ' + nb).split(' ').filter(Boolean))];
    products.push({ name, brand, cat, n, w, pop, code: validBarcode(code) ? code : '' });
    for (const x of w) { let a = byWord.get(x); if (!a) byWord.set(x, a = []); a.push(idx); }
  }
  await tick();
  const uniq = [...byWord.keys()].sort();   // code-unit order, same as the < used by lowerBound
  await tick();
  let total = 0; for (const a of byWord.values()) total += a.length;
  const words = new Array(total), ids = new Int32Array(total);
  let k = 0;
  for (const wd of uniq) for (const idx of byWord.get(wd)) { words[k] = wd; ids[k] = idx; k++; }
  return { products, words, ids };
}
// checks the file signature at most once a second; starts an async reload when it changed. Never throws.
function refreshCatalog() {
  if (catalogState.loading) return catalogState.loading;
  const now = Date.now();
  if (now - catalogState.checkedAt < 1000) return Promise.resolve(catalog);
  catalogState.checkedAt = now;
  catalogState.loading = (async () => {
    const file = catalogPath();
    let st = null; try { st = await fs.promises.stat(file); } catch (e) { st = null; }
    const sig = st ? `${file}|${st.size}|${st.mtimeMs}` : '';
    if (sig === catalog.sig) return catalog;
    if (!st) { catalog = { file: null, sig: '', products: [], words: [], ids: null }; return catalog; }
    const t0 = Date.now();
    try {
      const built = await buildCatalog(file);
      catalog = Object.assign({ file, sig }, built);   // one atomic swap
      console.log(`catalog: ${built.products.length} products from ${file} in ${Date.now() - t0}ms`);
    } catch (e) {
      // keep serving the previous index; a half-written file gets a new size/mtime and is retried then
      console.error('catalog load error', e.message);
      catalog = Object.assign({}, catalog, { sig });
    }
    return catalog;
  })().catch(e => { console.error('catalog refresh error', e && e.message); return catalog; })
    .finally(() => { catalogState.loading = null; });
  return catalogState.loading;
}
function lowerBound(arr, s) { let lo = 0, hi = arr.length; while (lo < hi) { const mid = (lo + hi) >> 1; if (arr[mid] < s) lo = mid + 1; else hi = mid; } return lo; }
function catView(id) { const c = CAT && CAT.byId(id); return c ? { cat: c.id, catName: c.name, emoji: c.emoji } : { cat: 'other', catName: 'שונות', emoji: '🛒' }; }
function searchProducts(C, nq, limit) {
  if (!C.ids || !nq) return [];
  const toks = nq.split(' ').filter(Boolean);
  if (!toks.length) return [];
  // candidates from the query word with the narrowest prefix range; every word must prefix-match a product word
  let best = null;
  for (const t of toks) {
    const lo = lowerBound(C.words, t), hi = lowerBound(C.words, t + '￿');
    if (!best || hi - lo < best.hi - best.lo) best = { lo, hi };
    if (hi === lo) return [];
  }
  const cand = new Set();
  for (let i = best.lo; i < best.hi; i++) cand.add(C.ids[i]);
  const scored = [];
  for (const idx of cand) {
    const p = C.products[idx];
    if (!toks.every(t => p.w.some(w => w.startsWith(t)))) continue;
    let s = 0;
    if (p.n === nq) s += 1000;
    else if (p.n.startsWith(nq)) s += 500;
    else if (p.n.split(' ')[0].startsWith(toks[0])) s += 200;
    s += Math.log1p(Math.max(0, p.pop)) * 25 - p.n.length * 0.5;
    scored.push({ p, s });
  }
  scored.sort((a, b) => b.s - a.s);
  // barcode: the client sends it with addItem, so a picked product is already linked for the price comparison
  return scored.slice(0, limit).map(({ p }) => Object.assign({ name: p.name, brand: p.brand }, p.code ? { barcode: p.code } : {}, catView(p.cat)));
}
async function catalogSearch(q, limit) {
  const nq = normText(q);
  if (!nq) return [];
  // only the very first load is awaited (nothing to serve yet); later reloads run in the background
  const pending = refreshCatalog();
  if (!catalog.ids && catalogState.loading) await pending;
  const C = catalog;
  let generic = [];
  if (CAT) { try { generic = CAT.suggest(q, limit) || []; } catch (e) { generic = []; } }
  generic = generic.map(g => Object.assign({ name: g.term, brand: '', generic: true }, catView(g.id)));
  const products = nq.length >= 2 ? searchProducts(C, nq, limit) : [];
  // generic terms first; when there are products keep room for them
  const nGeneric = products.length ? Math.min(generic.length, Math.max(Math.ceil(limit / 2), limit - products.length)) : generic.length;
  const out = [], seen = new Set();
  const push = (x) => { const k = x.name.toLowerCase() + '|' + x.brand.toLowerCase(); if (out.length < limit && !seen.has(k)) { seen.add(k); out.push(x); } };
  generic.slice(0, nGeneric).forEach(push);
  products.forEach(push);
  generic.slice(nGeneric).forEach(push);
  return out;
}

// ---------- prices: a thin proxy to the eifo-zol price API ----------
// Base URL: env EIFOZOL_URL, else DATA_DIR/config.json {"eifozolUrl": "..."} (re-read when the file changes,
// so production needs no unit change and no restart). Unset or invalid → the feature is off (/api/me prices:false).
const PRICES_TIMEOUT_MS = Math.max(50, +process.env.EIFOZOL_TIMEOUT_MS || 8000);
const CONFIG_FILE = path.join(DATA_DIR, 'config.json');
const CHANNELS = ['store', 'online'];
const pricesCfg = { checkedAt: 0, sig: null, url: null };
function cleanBase(u) {
  const s = str(u).trim().replace(/\/+$/, '');
  return /^https?:\/\/[^\s/?#]+(\/[^\s?#]*)?$/i.test(s) ? s : null;
}
function pricesBase() {
  if (process.env.EIFOZOL_URL) return cleanBase(process.env.EIFOZOL_URL);
  const now = Date.now();
  if (now - pricesCfg.checkedAt < 5000) return pricesCfg.url;
  pricesCfg.checkedAt = now;
  let st = null; try { st = fs.statSync(CONFIG_FILE); } catch (e) { st = null; }
  const sig = st ? `${st.size}|${st.mtimeMs}` : '';
  if (sig === pricesCfg.sig) return pricesCfg.url;
  pricesCfg.sig = sig; pricesCfg.url = null;
  if (st) {
    try { const j = JSON.parse(fs.readFileSync(CONFIG_FILE, 'utf8')); if (isPlainObj(j)) pricesCfg.url = cleanBase(j.eifozolUrl); }
    catch (e) { console.error('config.json error (prices off)', e.message); }
  }
  return pricesCfg.url;
}
// The feature is ON only while the price server is configured AND healthy with data: GET /v1/health answers
// status "ok" with a non-null last_ingest_at. An install writes config.json before the first price files reach
// eifo-zol; until then (and while it is down or erroring) the family sees no price feature at all.
// The result is cached (positive or negative) for EIFOZOL_HEALTH_TTL_MS (default 3 min) and refreshed in the
// background: at startup, on a timer and when a read finds it stale. /api/me and /api/auth never wait for it.
const HEALTH_TTL_MS = Math.max(100, +process.env.EIFOZOL_HEALTH_TTL_MS || 180 * 1000);
const priceHealth = { base: null, ok: false, at: 0, checking: null };
function pricesReady() {
  const base = pricesBase();
  if (!base) return false;
  if (priceHealth.base !== base) { priceHealth.base = base; priceHealth.ok = false; priceHealth.at = 0; }   // new/changed URL: unknown = off
  if (Date.now() - priceHealth.at >= HEALTH_TTL_MS) checkHealth(base);   // not awaited
  return priceHealth.ok;
}
function checkHealth(base) {
  if (priceHealth.checking) return priceHealth.checking;
  priceHealth.checking = (async () => {
    let ok = false;
    try {
      const r = await fetch(base + '/v1/health', { headers: { Accept: 'application/json' }, signal: AbortSignal.timeout(Math.min(PRICES_TIMEOUT_MS, 5000)) });
      if (r.ok) {
        const j = await r.json();
        ok = isPlainObj(j) && j.status === 'ok' && j.last_ingest_at != null && j.last_ingest_at !== '';
      } else { try { await r.arrayBuffer(); } catch (e) { /* drained */ } }
    } catch (e) { ok = false; }                                      // unreachable, timeout, bad JSON: off
    if (priceHealth.base === base) {
      if (ok !== priceHealth.ok) console.log(`prices ${ok ? 'on' : 'off'}: eifo-zol health ${ok ? 'ok with data' : 'not ready'}`);
      priceHealth.ok = ok; priceHealth.at = Date.now();
    }
  })().catch(() => {}).finally(() => { priceHealth.checking = null; });
  return priceHealth.checking;
}

// small TTL caches (successful upstream answers only)
function ttlCache(ttl, max) {
  const m = new Map();
  return {
    get(k) { const e = m.get(k); if (!e) return undefined; if (Date.now() - e.at > ttl) { m.delete(k); return undefined; } return e.v; },
    set(k, v) { m.delete(k); m.set(k, { v, at: Date.now() }); if (m.size > max) m.delete(m.keys().next().value); },
  };
}
const priceCache = { search: ttlCache(600e3, 300), cities: ttlCache(600e3, 200), chains: ttlCache(600e3, 4), basket: ttlCache(120e3, 200) };
class UpstreamError extends Error {}
async function upstream(pathAndQuery, body) {
  const base = pricesBase();
  if (!base) throw new UpstreamError('prices off');
  let res;
  try {
    res = await fetch(base + pathAndQuery, {
      method: body ? 'POST' : 'GET',
      headers: body ? { 'Content-Type': 'application/json', Accept: 'application/json' } : { Accept: 'application/json' },
      body: body ? JSON.stringify(body) : undefined,
      signal: AbortSignal.timeout(PRICES_TIMEOUT_MS),          // covers the body too
    });
  } catch (e) { throw new UpstreamError(`network (${e && e.name})`); }
  if (!res.ok) { try { await res.arrayBuffer(); } catch (e) { /* drained */ } throw new UpstreamError('status ' + res.status); }
  try { return await res.json(); } catch (e) { throw new UpstreamError(`bad body (${e && e.name})`); }
}
// prices are decimal strings ("12.50"); anything else is dropped
function priceStr(v) { const s = typeof v === 'number' && Number.isFinite(v) ? v.toFixed(2) : str(v); return /^\d{1,7}(\.\d{1,4})?$/.test(s) ? s : null; }
const intOr = (v, d) => (Number.isSafeInteger(v) ? v : d);

// per-user location preferences: users[phone].pricePrefs (validated on write, re-checked on read)
function prefsOf(user) {
  const p = user && isPlainObj(user.pricePrefs) ? user.pricePrefs : {};
  const num = (v, lo, hi) => (typeof v === 'number' && Number.isFinite(v) && v >= lo && v <= hi ? v : null);
  let lat = num(p.lat, -90, 90), lon = num(p.lon, -180, 180);
  if (lat == null || lon == null) lat = lon = null;
  const city = typeof p.city === 'string' && p.city.trim() && p.city.length <= 60 ? p.city.trim() : null;
  const radius = num(p.radius_km, 1, 50);
  const ch = Array.isArray(p.channels) ? CHANNELS.filter(c => p.channels.includes(c)) : [];
  const club = Array.isArray(p.club_chains) ? [...new Set(p.club_chains.filter(x => Number.isSafeInteger(x) && x > 0 && x <= 1e6))].slice(0, 50) : [];
  return { city, lat, lon, radius_km: radius == null ? 10 : radius, channels: ch.length ? ch : ['store'], club_chains: club };
}
function hasLocation(pr) { return (pr.lat != null && pr.lon != null) || !!pr.city; }
// a POST body → new prefs, or {error: '<field>'}. Fields that are absent keep their current value.
function mergePrefs(body, cur) {
  const out = Object.assign({}, cur);
  const has = (k) => hasOwn(body, k);
  let setCity = false, setPoint = false;
  if (has('city')) {
    const v = body.city;
    if (v === null || v === '') out.city = null;
    else if (typeof v === 'string' && v.trim() && v.trim().length <= 60) { out.city = v.trim(); setCity = true; }
    else return { error: 'city' };
  }
  if (has('lat') || has('lon')) {
    const a = body.lat, b = body.lon;
    if (a === null && b === null) { out.lat = null; out.lon = null; }
    else if (typeof a === 'number' && typeof b === 'number' && Number.isFinite(a) && Number.isFinite(b) && Math.abs(a) <= 90 && Math.abs(b) <= 180) {
      out.lat = Math.round(a * 1000) / 1000; out.lon = Math.round(b * 1000) / 1000; setPoint = true;   // ~100 m: enough, and kinder
    } else return { error: 'lat' };
  }
  // one location source at a time: upstream lets lat/lon win, so a stale point would silently override a chosen city
  if (setCity && !setPoint) { out.lat = null; out.lon = null; }
  if (setPoint && !setCity) out.city = null;
  if (has('radius_km')) {
    const v = body.radius_km;
    if (typeof v !== 'number' || !Number.isFinite(v) || v < 1 || v > 50) return { error: 'radius_km' };
    out.radius_km = Math.round(v * 10) / 10;
  }
  if (has('channels')) {
    const v = body.channels;
    if (!Array.isArray(v) || !v.length || v.length > 10 || !v.every(c => typeof c === 'string' && CHANNELS.includes(c))) return { error: 'channels' };
    out.channels = CHANNELS.filter(c => v.includes(c));
  }
  if (has('club_chains')) {
    const v = body.club_chains;
    if (!Array.isArray(v) || v.length > 50 || !v.every(x => Number.isSafeInteger(x) && x > 0 && x <= 1e6)) return { error: 'club_chains' };
    out.club_chains = [...new Set(v)];
  }
  return { prefs: out };
}
function locParams(pr, withLocation) {
  const q = new URLSearchParams();
  if (withLocation) {
    if (pr.lat != null && pr.lon != null) { q.set('lat', String(pr.lat)); q.set('lon', String(pr.lon)); }
    else if (pr.city) q.set('city', pr.city);
    q.set('radius_km', String(pr.radius_km));
  }
  q.set('channels', pr.channels.join(','));
  return q;
}
// the free-text qty of a list item → a basket quantity: its leading number (decimals too), 0.1..99, default 1.
// Grams count in kg, like "1 ק"ג" (weighed goods are priced per kg): "500 גרם" → 0.5, not 500 → 99.
function basketQty(q) {
  const m = /^\s*(\d+(?:[.,]\d+)?)(?:\s*(גרם|גר['׳]?|ג['׳]|grams?|gr?)(?=$|[\s.,;)]))?/i.exec(str(q));
  let n = m ? parseFloat(m[1].replace(',', '.')) : 1;
  if (m && m[2]) n /= 1000;
  return Math.min(99, Math.max(0.1, Number.isFinite(n) ? n : 1));
}
const fmtQty = (n) => String(Math.round(n * 100) / 100);
// A list item's text → the free-text query for the price API ("2 עגבניות 🍅" → "עגבניות", "חלב (של תנובה)" →
// "חלב"); '' when no word is left. Not normText: the API matches whole words of the product name literally, so
// "צ'יפס", "חלב 3%" and "1.5" must keep their ' % and . marks.
const QUERY_MAX = 80;
function searchQuery(name) {
  let s = str(name).replace(/\s+/g, ' ').trim();
  if (CAT) {
    try {
      if (typeof CAT.cleanItemText === 'function') { const c = CAT.cleanItemText(s); if (c) s = c; }
      if (typeof CAT.parseQuantity === 'function') { const n = CAT.parseQuantity(s).name; if (n) s = n; }
    } catch (e) { /* the raw text below */ }
  }
  const words = (t) => t
    .replace(/[֑-ׇ]/g, '')                              // niqqud and cantillation marks
    .replace(/[^\p{L}\p{N}%'"׳״.\-\s]/gu, ' ')                    // emoji, bullets, punctuation
    .replace(/(^|\s)[-'"׳״.]+/g, '$1').replace(/[-'"׳״.]+(?=\s|$)/g, '')   // stray marks at word edges
    .split(/\s+/).filter(Boolean);
  const letters = (w) => w.join('').replace(/[^\p{L}]/gu, '').length;
  let toks = words(s.replace(/\([^)]*\)|\[[^\]]*\]/g, ' '));        // a note in brackets is no part of the product
  if (letters(toks) < 2) toks = words(s);
  if (letters(toks) < 2) return '';
  let q = '';
  // lengths in code points, as the API counts them ("𝐀" is two UTF-16 units but one character: a 422)
  const len = (t) => Array.from(t).length;
  for (const w of toks) { const n = q ? q + ' ' + w : w; if (len(n) > QUERY_MAX) break; q = n; }
  return len(q) >= 2 ? q : '';
}

async function handlePrices(req, res, url, p, body, user, phone) {
  if (!pricesReady()) return json(res, 503, { error: 'prices_unavailable' });
  try {
    if (p === '/api/prices/prefs') {
      if (req.method === 'GET') return json(res, 200, { prefs: prefsOf(user) });
      if (req.method !== 'POST') return json(res, 405, { error: 'method' });
      const r = mergePrefs(body, prefsOf(user));
      if (r.error) return json(res, 400, { error: 'bad_prefs', field: r.error });
      user.pricePrefs = r.prefs;
      saveDb();
      return json(res, 200, { prefs: prefsOf(user) });
    }
    if (p === '/api/prices/cities' && req.method === 'GET') {
      const q = clip(url.searchParams.get('q'), 40);
      const key = q;
      let cities = priceCache.cities.get(key);
      if (!cities) {
        const j = await upstream('/v1/cities?' + new URLSearchParams({ q, limit: '10' }).toString());
        if (!Array.isArray(j)) throw new UpstreamError('cities shape');
        cities = j.filter(isPlainObj).filter(c => str(c.name_he)).slice(0, 10).map(c => ({
          code: intOr(c.code, null), name_he: clip(c.name_he, 60),
          lat: typeof c.lat === 'number' ? c.lat : null, lon: typeof c.lon === 'number' ? c.lon : null, store_count: intOr(c.store_count, 0),
        }));
        priceCache.cities.set(key, cities);
      }
      return json(res, 200, { cities });
    }
    if (p === '/api/prices/chains' && req.method === 'GET') {
      let chains = priceCache.chains.get('all');
      if (!chains) {
        const j = await upstream('/v1/chains');
        if (!Array.isArray(j)) throw new UpstreamError('chains shape');
        chains = j.filter(c => isPlainObj(c) && Number.isSafeInteger(c.id) && str(c.name_he))
          .map(c => ({ id: c.id, name_he: clip(c.name_he, 60), store_count: intOr(c.store_count, 0) }));
        priceCache.chains.set('all', chains);
      }
      return json(res, 200, { chains });
    }
    if (p === '/api/prices/search' && req.method === 'GET') {
      const listId = url.searchParams.get('list');
      if (listId != null) {
        const L = getList(listId);
        if (!L) return json(res, 404, { error: 'list not found' });
        if (!L.members.includes(phone)) return json(res, 403, { error: 'not a member' });
      }
      const q = clip(url.searchParams.get('q'), 60);
      if (!q) return json(res, 200, { items: [] });
      const limit = Math.max(1, Math.min(30, parseInt(url.searchParams.get('limit'), 10) || 20));
      const pr = prefsOf(user);
      const params = locParams(pr, hasLocation(pr));
      params.set('q', q); params.set('limit', String(limit));
      const key = params.toString();
      let items = priceCache.search.get(key);
      if (!items) {
        const j = await upstream('/v1/search?' + key);
        if (!isPlainObj(j) || !Array.isArray(j.items)) throw new UpstreamError('search shape');
        items = j.items.filter(x => isPlainObj(x) && validBarcode(x.barcode)).slice(0, limit).map(x => ({
          barcode: x.barcode, name_he: clip(x.name_he, 120), manufacturer: clip(x.manufacturer, 80),
          unit_qty: x.unit_qty == null ? null : clip(x.unit_qty, 20), unit_type: x.unit_type == null ? null : clip(x.unit_type, 20),
          min_price: priceStr(x.min_price), max_price: priceStr(x.max_price), store_count: intOr(x.store_count, 0),
        }));
        priceCache.search.set(key, items);
      }
      return json(res, 200, { items });
    }
    if (p === '/api/prices/basket' && req.method === 'POST') {
      const L = getList(body.listId);
      if (!L) return json(res, 404, { error: 'list not found' });
      if (!L.members.includes(phone)) return json(res, 403, { error: 'not a member' });
      const pr = prefsOf(user);
      if (!hasLocation(pr)) return json(res, 400, { error: 'no_location' });
      // Every item is priced (the cart too, as before): an item linked to a product by its barcode, any other
      // one by its text ({q}: the API picks the matching product per store). Duplicates merge (qty summed).
      // linked: barcode items · matched: text items found in some store · unlinked: the rest (found nowhere,
      // no searchable words, or over the API's 200-item cap).
      const linked = [], textItems = [], qtyBy = new Map(), idsBy = new Map(), qQty = new Map(), qIds = new Map();
      const push = (m, k, id) => (m.get(k) || m.set(k, []).get(k)).push(id);
      const atCap = () => qtyBy.size + qQty.size >= 200;                   // upstream's per-request cap
      for (const c of L.items) for (const it of c.items) {
        if (validBarcode(it.barcode)) {
          linked.push(it.id);
          if (!qtyBy.has(it.barcode) && atCap()) continue;
          qtyBy.set(it.barcode, Math.min(99, (qtyBy.get(it.barcode) || 0) + basketQty(it.qty)));
          push(idsBy, it.barcode, it.id);
        } else {
          const q = searchQuery(it.name);
          textItems.push({ it, q });
          if (!q || (!qQty.has(q) && atCap())) continue;
          qQty.set(q, Math.min(99, (qQty.get(q) || 0) + basketQty(it.qty)));
          push(qIds, q, it.id);
        }
      }
      const perItem = Object.create(null);
      const unlinkedOf = (found) => textItems.filter(x => !(x.q && qIds.has(x.q) && found.has(x.q))).map(x => ({ itemId: x.it.id, name: x.it.name }));
      if (!qtyBy.size && !qQty.size) return json(res, 200, { stores: [], items_count: 0, linked, matched: [], unlinked: unlinkedOf(new Set()), perItem, prefs: pr });
      const ub = { items: [...[...qtyBy].map(([barcode, q]) => ({ barcode, qty: fmtQty(q) })), ...[...qQty].map(([q, n]) => ({ q, qty: fmtQty(n) }))] };
      if (pr.lat != null && pr.lon != null) { ub.lat = pr.lat; ub.lon = pr.lon; } else ub.city = pr.city;
      Object.assign(ub, { radius_km: pr.radius_km, channels: pr.channels, club_chains: pr.club_chains });
      const key = JSON.stringify(ub);
      let up = priceCache.basket.get(key);
      if (!up) {
        let j;
        try { j = await upstream('/v1/basket', ub); } catch (e) {
          // An API older than free-text items rejects every {q} item, and with it the whole body (422): price the
          // linked items alone, the text items are then found nowhere (unlinked), instead of failing the basket.
          if (!(e instanceof UpstreamError) || e.message !== 'status 422' || !qQty.size) throw e;
          j = qtyBy.size ? await upstream('/v1/basket', Object.assign({}, ub, { items: ub.items.filter(x => x.barcode) })) : { stores: [], items_count: 0 };
        }
        if (!isPlainObj(j) || !Array.isArray(j.stores)) throw new UpstreamError('basket shape');
        up = { stores: j.stores.filter(s => isPlainObj(s) && isPlainObj(s.store)), items_count: intOr(j.items_count, qtyBy.size + qQty.size) };
        priceCache.basket.set(key, up);
      }
      // A line answers a text item when it carries its query (its barcode is then the product the store matched,
      // which may also be a linked item's product: the two are kept apart); otherwise a linked barcode.
      const lineIds = (ln) => (typeof ln.query === 'string' && ln.query ? qIds.get(ln.query) : idsBy.get(ln.barcode)) || null;
      const lineKey = (ln) => (typeof ln.query === 'string' && ln.query ? 'q:' + ln.query : 'b:' + ln.barcode);
      // cheapest unit price per item over every store upstream returned (not only the top 10); text items are
      // "matched" when any store has them
      const best = new Map(), found = new Set();
      for (const s of up.stores) for (const ln of (Array.isArray(s.lines) ? s.lines : [])) {
        if (!isPlainObj(ln) || !lineIds(ln)) continue;
        if (typeof ln.query === 'string' && ln.query) found.add(ln.query);
        const price = priceStr(ln.unit_price), n = price == null ? NaN : parseFloat(price);
        if (!Number.isFinite(n)) continue;
        const k = lineKey(ln), cur = best.get(k);
        if (!cur || n < cur.n) best.set(k, { n, ids: lineIds(ln), min_price: price, chain_name: str(s.store.chain_name) });
      }
      best.forEach(b => b.ids.forEach(id => { perItem[id] = { min_price: b.min_price, chain_name: b.chain_name }; }));
      const matched = textItems.filter(x => x.q && found.has(x.q) && qIds.has(x.q)).map(x => x.it.id);
      const unlinked = unlinkedOf(found);
      // per store, which list items each line answers and which list items it is missing (upstream's own
      // `missing` holds barcodes and queries); copies, the cached answer is shared between lists
      const forClient = (s) => {
        const missing = Array.isArray(s.missing) ? s.missing : [];
        return Object.assign({}, s, {
          lines: (Array.isArray(s.lines) ? s.lines : []).filter(isPlainObj).map(ln => Object.assign({}, ln, { item_ids: lineIds(ln) || [] })),
          missing_items: [].concat(...missing.map(m => (typeof m === 'string' && (qIds.get(m) || idsBy.get(m))) || [])),
        });
      };
      // a branch that has none of the linked items is not a basket option (it would show ₪0.00)
      const offered = up.stores.filter(s => isPlainObj(s) && Number(s.available_count) > 0);
      // Upstream orders by score (total + penalty × missing), so a branch missing items can rank above a complete
      // basket that costs more than its partial total. Totals are only comparable between complete baskets:
      // complete ones first by total, then partial ones by score; ties go to the nearer branch. Done before the
      // top-10 cut, so a complete basket is never dropped in favour of a partial one.
      const full = (s) => !(Array.isArray(s.missing) && s.missing.length);
      const num = (v) => { const n = parseFloat(v); return Number.isFinite(n) ? n : Infinity; };
      const dist = (s) => num(s.store.distance_km);
      offered.sort((a, b) => (full(b) - full(a))
        || (full(a) ? num(a.total) - num(b.total) : num(a.score) - num(b.score))
        || dist(a) - dist(b));
      return json(res, 200, { stores: offered.slice(0, 10).map(forClient), items_count: up.items_count, linked, matched, unlinked, perItem, prefs: pr });
    }
    return json(res, 404, { error: 'not found' });
  } catch (e) {
    if (!(e instanceof UpstreamError)) console.error('[prices-error]', p, e && e.stack || e);
    else console.warn('prices upstream:', p, e.message);
    return json(res, 502, { error: 'prices_upstream' });
  }
}

// ---------- sessions ----------
function getToken(req, body) {
  const h = req.headers.authorization || '';
  if (h.startsWith('Bearer ')) return h.slice(7).trim();
  return body && typeof body.token === 'string' ? body.token : null;
}
function sessionPhone(token) {
  if (typeof token !== 'string' || !token || token.length > 128 || !hasOwn(db.sessions, token)) return null;
  const meta = isPlainObj(db.sessionMeta[token]) ? db.sessionMeta[token] : (db.sessionMeta[token] = { seen: Date.now() });
  if (Date.now() - meta.seen > SESSION_TTL_MS) { delete db.sessions[token]; delete db.sessionMeta[token]; saveDb(); return null; }
  if (Date.now() - meta.seen > 3600 * 1000) { meta.seen = Date.now(); saveDb(); } // refresh at most hourly
  return typeof db.sessions[token] === 'string' ? db.sessions[token] : null;
}

// ---------- undo (single level, per list, in memory) ----------
const undoSnaps = Object.create(null); // listId → { items, version, at, by }
const versions = Object.create(null);  // listId → change counter
function bump(lid) { versions[lid] = (versions[lid] || 0) + 1; }
function snapshot(lid, by, label) {
  bump(lid);
  const L = getList(lid);
  undoSnaps[lid] = { items: JSON.parse(JSON.stringify(L.items)), productMap: L.productMap ? JSON.parse(JSON.stringify(L.productMap)) : null,
    at: Date.now(), by, label, version: null };
}
function sealSnapshot(lid) { if (undoSnaps[lid]) undoSnaps[lid].version = versions[lid]; }

// ---------- HTTP helpers ----------
function json(res, code, obj) {
  res.writeHead(code, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' });
  res.end(JSON.stringify(obj));
}
// always resolves to a plain object ({} for a missing, oversized, broken or non-object body)
function readBody(req, limit) {
  return new Promise((resolve) => {
    let d = '', dead = false, done = false;
    const finish = (v) => { if (!done) { done = true; resolve(v); } };
    req.on('data', c => { if (dead) return; d += c; if (d.length > (limit || 1e6)) { dead = true; req.destroy(); finish({}); } });
    req.on('end', () => { if (dead) return finish({}); try { const v = JSON.parse(d || '{}'); finish(isPlainObj(v) ? v : {}); } catch { finish({}); } });
    req.on('error', () => finish({}));
    req.on('close', () => finish({}));
  });
}
function sendFile(res, file, type, cache) {
  fs.readFile(file, (err, data) => {
    try {
      if (err) { res.writeHead(404); res.end('not found'); return; }
      res.writeHead(200, { 'Content-Type': type, 'Cache-Control': cache });
      res.end(data);
    } catch (e) { console.error('sendFile error', e.message); }
  });
}
const STATIC = {
  '/logo.svg': ['logo.svg', 'image/svg+xml'],
  '/favicon.svg': ['logo.svg', 'image/svg+xml'],
  '/favicon.ico': ['logo.svg', 'image/svg+xml'],
  '/js/jsqr.js': ['js/jsqr.js', 'application/javascript'],
  '/manifest.webmanifest': ['manifest.webmanifest', 'application/manifest+json'],
  '/icon-192.png': ['icon-192.png', 'image/png'],
  '/icon-512.png': ['icon-512.png', 'image/png'],
  '/icon-maskable-512.png': ['icon-maskable-512.png', 'image/png'],
  '/apple-touch-icon.png': ['apple-touch-icon.png', 'image/png'],
};
const ASSET_TYPES = { js: 'application/javascript; charset=utf-8', css: 'text/css; charset=utf-8', woff2: 'font/woff2', woff: 'font/woff', ttf: 'font/ttf', json: 'application/json' };
// request target → URL, or null when it can't be parsed ('//', '//x/..' …): never throws
function parseReqUrl(raw) {
  const t = typeof raw === 'string' ? raw : '/';
  try { return new URL('http://localhost' + (t.startsWith('/') ? t : '/' + t)); } catch (e) { return null; }
}
function publicOrigin(req) {
  const proto = String(req.headers['x-forwarded-proto'] || '').split(',')[0].trim() || 'http';
  return `${proto === 'https' ? 'https' : 'http'}://${req.headers.host}`;
}

// ---------- HTTP server ----------
const server = http.createServer((req, res) => {
  handleHttp(req, res).catch(e => {
    console.error('[http-handler-error]', req.method, String(req.url).slice(0, 200), e && e.stack || e);
    try { if (!res.headersSent) json(res, 500, { error: 'server_error' }); else res.destroy(); } catch (e2) { /* socket gone */ }
  });
});

async function handleHttp(req, res) {
  const url = parseReqUrl(req.url);
  if (!url) { res.writeHead(400); res.end('Bad request'); return; }
  const p = url.pathname;

  if (hasOwn(STATIC, p)) { const [f, t] = STATIC[p]; return sendFile(res, path.join(WEB_DIR, f), t, 'public, max-age=3600'); }
  if (p === '/sw.js') return sendFile(res, path.join(WEB_DIR, 'sw.js'), 'application/javascript', 'no-cache');
  const assetM = p.match(/^\/(js|css|fonts)\/([A-Za-z0-9][A-Za-z0-9._-]*\.(js|css|woff2|woff|ttf|json))$/);
  if (assetM) return sendFile(res, path.join(WEB_DIR, assetM[1], assetM[2]), ASSET_TYPES[assetM[3]],
    assetM[1] === 'fonts' ? 'public, max-age=604800' : 'no-cache');

  const imgM = p.match(/^\/img\/([a-f0-9]{32}\.(jpg|png|webp|gif))$/);
  if (imgM) return sendFile(res, path.join(IMG_DIR, imgM[1]), IMG_TYPE[imgM[2]], 'public, max-age=31536000, immutable');

  if (p === '/' || p === '/index.html' || /^\/l\/[A-Za-z0-9_-]+$/.test(p)) {
    return sendFile(res, HTML_FILE, 'text/html; charset=utf-8', 'no-cache');
  }

  const qrMatch = p.match(/^\/l\/([A-Za-z0-9_-]{1,64})\/qr$/);
  if (qrMatch) {
    const qr = require('qrcode');
    qr.toBuffer(`${publicOrigin(req)}/l/${qrMatch[1]}`, { margin: 1, width: 300 })
      .then(buf => { res.writeHead(200, { 'Content-Type': 'image/png' }); res.end(buf); })
      .catch(() => { try { json(res, 500, { error: 'qr' }); } catch (e) { /* gone */ } });
    return;
  }

  if (!p.startsWith('/api/')) { res.writeHead(404); res.end('Not found'); return; }

  const body = req.method === 'POST' ? await readBody(req, p === '/api/img' ? 1.2e6 : 2e5) : {};

  // ---- login (no token needed) ----
  if (p === '/api/auth' && req.method === 'POST') {
    const phone = normPhone(body.phone);
    if (!phone || phone.length > 20) return json(res, 400, { error: 'phone required' });
    let user = getUser(phone);
    const name = clip(body.name, LIMITS.name);
    if (!user) {
      // "existing user" flow sends no name → don't invent an account
      if (!name) return json(res, 404, { error: 'not_found' });
      user = { phone, name, gender: body.gender === 'f' ? 'f' : 'm', lists: [], memberLists: [] };
      db.users[phone] = user;
    }
    const token = newToken();
    db.sessions[token] = user.phone;
    db.sessionMeta[token] = { seen: Date.now() };
    saveDb();
    const curList = listFor(user, body.list);
    return json(res, 200, { token, phone: user.phone, name: user.name, gender: user.gender || 'm', listId: curList, lists: user.lists || [], prices: pricesReady() });
  }

  const token = getToken(req, body);
  const phone = sessionPhone(token);
  if (!phone) return json(res, 401, { error: 'unauthorized' });
  const user = getUser(phone);
  if (!user) return json(res, 403, { error: 'no user' });

  if (p === '/api/logout' && req.method === 'POST') {
    delete db.sessions[token]; delete db.sessionMeta[token]; saveDb();
    return json(res, 200, { ok: true });
  }

  if (p === '/api/me' && req.method === 'GET') {
    const curList = listFor(user, url.searchParams.get('list'));
    return json(res, 200, { phone, name: user.name, gender: user.gender || 'm', listId: curList, lists: user.lists || [], prices: pricesReady() });
  }

  // price comparison (proxy to eifo-zol): 503 when not configured, 502 when the price server fails
  if (p.startsWith('/api/prices/')) return handlePrices(req, res, url, p, body, user, phone);

  // autocomplete: generic dictionary terms first, then catalog products
  if (p === '/api/catalog/search' && req.method === 'GET') {
    const q = clip(url.searchParams.get('q'), 60);
    const limit = Math.max(1, Math.min(20, parseInt(url.searchParams.get('limit'), 10) || 8));
    let items = [];
    try { items = await catalogSearch(q, limit); } catch (e) { console.error('catalog search error', e.message); }
    return json(res, 200, { items });
  }

  if (p === '/api/lists' && req.method === 'GET') {
    return json(res, 200, { lists: userListIds(user).map(id => listSummary(getList(id), phone)) });
  }

  if (p === '/api/join' && req.method === 'POST') {
    const list = getList(body.listId);
    if (!list) return json(res, 404, { error: 'list not found' });
    const wasMember = list.members.includes(phone);
    if (!wasMember) list.members.push(phone);
    user.memberLists = user.memberLists || [];
    if (list.owner !== phone && !user.memberLists.includes(list.id)) user.memberLists.push(list.id);
    // the joiner's own *solo* lists (nobody else in them) get resolved; shared lists are never touched
    let needsMerge = false, ownItems = [], ownListId = null;
    if (!wasMember) {
      const solo = (user.lists || []).map(id => getList(id))
        .filter(l => l && l.owner === phone && l.id !== list.id && l.members.length === 1);
      const withItems = solo.find(l => flatItems(l.items).length > 0) || null;
      for (const l of solo) {
        if (l === withItems) continue;
        if (flatItems(l.items).length === 0) { delete db.lists[l.id]; user.lists = user.lists.filter(id => id !== l.id); }
      }
      if (withItems) { needsMerge = true; ownItems = flatItems(withItems.items, 1); ownListId = withItems.id; }
    }
    saveDb();
    const allMembers = membersOf(list);
    broadcast(list.id, { type: 'member_joined', listId: list.id, members: allMembers, joiner: phone, joinerName: user.name, joinerGender: user.gender || 'm', wasNew: !wasMember });
    return json(res, 200, {
      ok: true, listId: list.id, isNewJoin: !wasMember, ownName: user.name, ownGender: user.gender || 'm',
      members: allMembers, needsMerge, ownListId, ownItems, targetItems: flatItems(list.items, 0)
    });
  }

  // merge/discard the joiner's own leftover solo list into the shared list, then delete it
  if (p === '/api/merge' && req.method === 'POST') {
    const list = getList(body.listId);
    if (!list) return json(res, 404, { error: 'list not found' });
    if (!list.members.includes(phone)) return json(res, 403, { error: 'not a member' });
    const ownList = getList(body.ownListId);
    if (!ownList || ownList.id === list.id) return json(res, 404, { error: 'own list not found' });
    if (ownList.owner !== phone || ownList.members.some(m => m !== phone)) return json(res, 403, { error: 'not your solo list' });
    // only items that really exist in the own list can be merged
    const available = flatItems(ownList.items, 1);
    const items = Array.isArray(body.items) ? body.items.slice(0, 1000) : [];
    for (const it of items) {
      if (!isPlainObj(it) || typeof it.name !== 'string' || !it.name) continue;
      const src = available.find(a => a.name === it.name && a.cat === it.cat);
      if (!src) continue;
      pushItem(catByName(list, src.cat), src.name, src.qty);
    }
    delete db.lists[ownList.id];
    user.lists = (user.lists || []).filter(id => id !== ownList.id);
    bump(list.id);
    saveDb();
    broadcast(list.id, { type: 'state', listId: list.id, state: list.items });
    return json(res, 200, { ok: true, listId: list.id });
  }

  if (p === '/api/members' && req.method === 'GET') {
    const listId = url.searchParams.get('list');
    const list = getList(listId);
    if (!list) return json(res, 404, { error: 'list not found' });
    if (!list.members.includes(phone)) return json(res, 403, { error: 'not a member' });
    return json(res, 200, { listId, owner: list.owner, members: membersOf(list) });
  }

  if (p === '/api/leave' && req.method === 'POST') {
    const list = getList(body.listId);
    if (!list) return json(res, 404, { error: 'list not found' });
    if (!list.members.includes(phone)) return json(res, 403, { error: 'not a member' });
    if (list.owner === phone) return json(res, 403, { error: 'owner_cannot_leave' });
    list.members = list.members.filter(m => m !== phone);
    user.memberLists = (user.memberLists || []).filter(id => id !== list.id);
    saveDb();
    broadcast(list.id, { type: 'member_left', listId: list.id, phone, name: user.name, gender: user.gender || 'm', members: membersOf(list) });
    kick(list.id, phone, 'left');
    return json(res, 200, { ok: true });
  }

  // owner deletes the whole list
  if (p === '/api/list/delete' && req.method === 'POST') {
    const list = getList(body.listId);
    if (!list) return json(res, 404, { error: 'list not found' });
    if (list.owner !== phone) return json(res, 403, { error: 'owner only' });
    for (const m of list.members) {
      const u = getUser(m); if (!u) continue;
      u.lists = (u.lists || []).filter(id => id !== list.id);
      u.memberLists = (u.memberLists || []).filter(id => id !== list.id);
    }
    delete db.lists[list.id];
    delete undoSnaps[list.id];
    saveDb();
    broadcast(list.id, { type: 'list_deleted', listId: list.id, byName: user.name, byGender: user.gender || 'm' });
    return json(res, 200, { ok: true });
  }

  // item image upload (stored as a file, item keeps only its URL)
  if (p === '/api/img' && req.method === 'POST') {
    const L = getList(body.listId);
    if (!L) return json(res, 404, { error: 'list not found' });
    if (!L.members.includes(phone)) return json(res, 403, { error: 'not a member' });
    if (typeof body.itemId !== 'string') return json(res, 400, { error: 'bad itemId' });
    const hit = findItem(L, { itemId: body.itemId });
    if (!hit) return json(res, 404, { error: 'item not found' });
    let img = '';
    if (body.img) {
      const f = writeImage(body.img);
      if (!f) return json(res, 400, { error: 'bad image' });
      img = '/img/' + f;
    }
    hit.item.img = img;
    bump(L.id);
    saveDb();
    broadcast(L.id, { type: 'state', listId: L.id, state: L.items });
    return json(res, 200, { ok: true, img });
  }

  res.writeHead(404); res.end('Not found');
}

// ---------- WebSocket ----------
const wss = new WebSocketServer({ server, maxPayload: 256 * 1024 });
wss.on('error', e => console.error('wss error', e && e.message));

function safeSend(ws, data) {
  try { if (ws.readyState === 1) ws.send(typeof data === 'string' ? data : JSON.stringify(data)); } catch (e) { /* socket going away */ }
}
function clientsForList(listId) {
  const out = [];
  for (const c of wss.clients) if (c.readyState === 1 && c.listId === listId) out.push(c);
  return out;
}
function broadcast(listId, msg) {
  const data = JSON.stringify(msg);
  for (const c of clientsForList(listId)) safeSend(c, data);
}
function kick(listId, phone, reason) {
  for (const c of clientsForList(listId)) if (c.phone === phone) safeSend(c, { type: 'kicked', listId, reason });
}

function bindSocket(ws, token, reqList) {
  const phone = sessionPhone(token);
  if (!phone) { ws.close(4001, 'unauthorized'); return; }
  const user = getUser(phone);
  if (!user) { ws.close(4001, 'unauthorized'); return; }
  const list = getList(reqList);
  if (list && !list.members.includes(phone)) { ws.close(4003, 'not member'); return; }
  const listId = list ? list.id : listFor(user);
  ws.listId = listId; ws.phone = phone;
  const L = getList(listId);
  safeSend(ws, { type: 'init', listId, owner: L.owner, state: L.items, user: { phone, name: user.name }, members: membersOf(L) });
}

// Type check for every client field a WS op may carry. Returns the name of the first bad field, or null.
// Absent (undefined/null) fields are fine; ops decide what they require.
const MSG_STR = { itemId: 64, catId: 64, catKey: 64, name: 2000, catName: 2000, cat: 2000, img: 1e6, token: 256, list: 64, listId: 64, barcode: 40, productName: 400 };
function badField(m) {
  for (const k in MSG_STR) if (m[k] != null && (typeof m[k] !== 'string' || m[k].length > MSG_STR[k])) return k;
  if (m.qty != null && !(typeof m.qty === 'string' && m.qty.length <= 200) && !(typeof m.qty === 'number' && Number.isFinite(m.qty))) return 'qty';
  if (m.catIndex != null && !isIdx(m.catIndex)) return 'catIndex';
  if (m.itemIndex != null && !isIdx(m.itemIndex)) return 'itemIndex';
  if (m.done != null && typeof m.done !== 'boolean' && m.done !== 0 && m.done !== 1) return 'done';
  if (m.manual != null && typeof m.manual !== 'boolean') return 'manual';
  if (m.remember != null && typeof m.remember !== 'boolean') return 'remember';
  if (m.barcode != null && !validBarcode(m.barcode)) return 'barcode';
  if (m.items != null && !Array.isArray(m.items)) return 'items';
  return null;
}
const ERR_TEXT = {
  bad_input: 'הבקשה לא תקינה',
  not_found: 'הפריט לא נמצא. אולי מישהו שינה את הרשימה בינתיים',
  cat_not_found: 'המחלקה לא נמצאה',
  name_taken: 'כבר יש מחלקה בשם הזה',
  aisle_exists: 'המחלקה הזאת כבר קיימת ברשימה',
  empty_name: 'צריך לכתוב שם',
};

wss.on('connection', (ws, req) => {
  ws.on('error', () => { try { ws.terminate(); } catch (e) { /* already gone */ } });   // before anything else
  ws.on('close', () => clearTimeout(ws.authTimer));
  try {
    const url = parseReqUrl(req.url);
    if (!url) { ws.close(1008, 'bad url'); return; }
    // legacy pages (opened before this version) authenticate via query string
    const legacyToken = url.searchParams.get('session');
    if (legacyToken) { ws.legacy = true; bindSocket(ws, legacyToken, url.searchParams.get('list')); }
    // 4008 = timeout → client just reconnects (4001 is reserved for a truly invalid token, which logs out)
    else ws.authTimer = setTimeout(() => { if (!ws.listId) ws.close(4008, 'auth timeout'); }, 10000);
  } catch (e) {
    console.error('[ws-connect-error]', e && e.stack || e);
    try { ws.terminate(); } catch (e2) { /* gone */ }
    return;
  }
  ws.on('message', (raw) => {
    let msg;
    try { msg = JSON.parse(raw); } catch { return; }
    if (!isPlainObj(msg) || typeof msg.type !== 'string') return;
    try { handleWsMessage(ws, msg); } catch (e) {
      console.error('[ws-handler-error]', msg.type, e && e.stack || e);
    }
  });
});

function handleWsMessage(ws, msg) {
  const reject = (error) => {
    // legacy pages don't know this message type; current clients ignore unknown types too
    if (!ws.legacy) safeSend(ws, { type: 'error', listId: ws.listId || null, op: msg.type, error, message: ERR_TEXT[error] || ERR_TEXT.bad_input });
  };
  const bad = badField(msg);

  if (msg.type === 'auth') {
    if (ws.listId) return;
    clearTimeout(ws.authTimer);
    if (bad === 'token' || typeof msg.token !== 'string') { ws.close(4001, 'unauthorized'); return; }
    return bindSocket(ws, msg.token, bad === 'list' ? null : msg.list);
  }
  if (!ws.listId) return;

  const lid = ws.listId;
  const L = getList(lid);
  if (!L || !L.members.includes(ws.phone)) return;
  if (bad) return reject('bad_input');
  const state = L.items;
  const changed = () => { bump(lid); saveDb(); broadcast(lid, { type: 'state', listId: lid, state }); };
  const undoable = (label) => { sealSnapshot(lid); safeSend(ws, { type: 'undoable', listId: lid, label }); };

  switch (msg.type) {
    case 'toggle': {
      const hit = findItem(L, msg);
      if (!hit) return reject('not_found');
      const wasDone = !!hit.item.done;
      hit.item.done = !!msg.done;
      if (hit.item.done) { if (!wasDone || !hit.item.doneAt) hit.item.doneAt = Date.now(); } // orders the cart
      else delete hit.item.doneAt;
      bump(lid); saveDb();
      const tu = getUser(ws.phone);
      broadcast(lid, { type: 'state', listId: lid, state, toggler: ws.phone, togglerName: tu ? tu.name : '', togglerGender: tu ? (tu.gender || 'm') : 'm' });
      break;
    }
    case 'addItem': {
      if (!itemName(msg.name, LIMITS.item)) return reject('empty_name');
      const it = pushItem(resolveCat(L, msg, msg.name), msg.name, msg.qty, msg.manual);
      if (it) { linkNewItem(L, it, msg); changed(); }
      break;
    }
    case 'addPasted': {
      if (!Array.isArray(msg.items)) return reject('bad_input');
      let n = 0, skipped = 0;
      for (const it of msg.items.slice(0, 300)) {
        if (!isPlainObj(it) || badField(it) || !itemName(it.name, LIMITS.item)) { skipped++; continue; }
        const where = { catKey: it.catKey, catName: it.cat != null ? it.cat : it.catName };
        const added = pushItem(resolveCat(L, where, it.name), it.name, it.qty, it.manual);
        if (added) { linkNewItem(L, added, it); n++; }
      }
      if (n) changed();
      if (skipped) reject('bad_input');
      break;
    }
    case 'deleteItem': {
      const hit = findItem(L, msg);
      if (!hit) return reject('not_found');
      snapshot(lid, ws.phone, 'item');
      hit.cat.items.splice(hit.idx, 1);
      changed(); undoable('item');
      break;
    }
    case 'setQty': {
      const hit = findItem(L, msg);
      if (!hit) return reject('not_found');
      hit.item.qty = clip(msg.qty, LIMITS.qty);
      changed();
      break;
    }
    case 'setImg': {
      // legacy clients only (new clients upload via /api/img)
      const hit = findItem(L, msg);
      if (!hit) return reject('not_found');
      const f = msg.img ? writeImage(msg.img) : null;
      hit.item.img = f ? '/img/' + f : '';
      changed();
      break;
    }
    case 'addCat': {
      const n = clip(msg.name, LIMITS.cat);
      if (!n) return reject('empty_name');
      if (state.some(c => c.name === n)) return reject('name_taken');
      const key = keyForName(n);
      if (key && state.some(c => c.key === key)) return reject('aisle_exists');      // that aisle already exists
      insertCat(L, key ? { id: newItemId(), name: n, key, items: [] } : { id: newItemId(), name: n, items: [] });
      changed();
      break;
    }
    case 'renameCat': {
      // A taxonomy aisle keeps its key under a user's own name ("ירקות מהשוק" is still produce_veg), so adds
      // and recategorize keep finding it. The key changes only when the new name is (an alias of) a different
      // aisle; a custom category becomes that aisle. Two categories never share a key: such a rename is refused.
      const c = findCat(L, msg); const n = clip(msg.name, LIMITS.cat);
      if (!c) return reject('cat_not_found');
      if (!n) return reject('empty_name');
      if (state.some(x => x !== c && x.name === n)) return reject('name_taken');
      let key = c.key && validKey(c.key) ? c.key : null;
      if (CAT) {
        const named = keyForName(n);
        if (named && validKey(named)) key = named;
        // refuse only when the category would GAIN a key another one holds; a migrated list may already carry
        // legacy duplicates (מוצרי חלב + מוצרי חלב וביצים) — those stay renameable until recategorize merges them
        if (key && key !== c.key && state.some(x => x !== c && x.key === key)) return reject('aisle_exists');
      }
      c.name = n;
      if (key) c.key = key; else delete c.key;
      changed();
      break;
    }
    case 'deleteCat': {
      const c = findCat(L, msg);
      if (!c) return reject('cat_not_found');
      snapshot(lid, ws.phone, 'cat');
      state.splice(state.indexOf(c), 1);
      changed(); undoable('cat');
      break;
    }
    case 'clearDone': {
      if (!state.some(c => c.items.some(i => i.done))) break;
      snapshot(lid, ws.phone, 'clearDone');
      state.forEach(c => { c.items = c.items.filter(i => !i.done); });
      changed(); undoable('clearDone');
      break;
    }
    case 'reset': {
      snapshot(lid, ws.phone, 'reset');
      L.items = [];
      bump(lid); saveDb(); broadcast(lid, { type: 'state', listId: lid, state: L.items });
      undoable('reset');
      break;
    }
    case 'undo': {
      const s = undoSnaps[lid];
      const ok = s && s.by === ws.phone && s.version === versions[lid] && Date.now() - s.at < UNDO_WINDOW_MS;
      if (!ok) { safeSend(ws, { type: 'undo_failed', listId: lid }); break; }
      L.items = s.items;
      if (s.productMap) L.productMap = cleanProductMap(s.productMap); else delete L.productMap;
      delete undoSnaps[lid];
      bump(lid); saveDb(); broadcast(lid, { type: 'state', listId: lid, state: L.items });
      break;
    }
    case 'recategorize': {
      if (!CAT) break;
      const r = recategorize(L);
      // compared with the list in aisle order: server order alone is not a change (clients sort on render)
      const asSorted = L.items.slice().sort((a, b) => catRank(a) - catRank(b));
      if (JSON.stringify(r.items) === JSON.stringify(asSorted)) {
        // nothing to move/merge/rename: no snapshot, no version bump (another member's pending undo stays
        // valid), no broadcast, order left alone. The sender alone gets the unchanged state (ends its pending
        // spinner) and an explicit ack.
        safeSend(ws, { type: 'state', listId: lid, state: L.items });
        safeSend(ws, { type: 'recategorized', listId: lid, moved: 0, changed: false });
        break;
      }
      snapshot(lid, ws.phone, 'recategorize');
      L.items.splice(0, L.items.length, ...r.items);
      changed(); undoable('recategorize');
      safeSend(ws, { type: 'recategorized', listId: lid, moved: r.moved, changed: true });
      break;
    }
    case 'moveItem': {
      const hit = findItem(L, msg);
      if (!hit) return reject('not_found');
      let to = null;
      if (validKey(msg.catKey)) to = catForKey(L, msg.catKey);
      else if (msg.catId) to = L.items.find(c => c.id === msg.catId) || null;
      else if (clip(msg.catName, LIMITS.cat)) to = catByName(L, msg.catName);
      if (!to) return reject('cat_not_found');
      if (to !== hit.cat) {
        const i = hit.cat.items.indexOf(hit.item);
        if (i < 0) return reject('not_found');   // never delete what can't be re-inserted
        hit.cat.items.splice(i, 1);
        to.items.push(hit.item);
      }
      hit.item.pinned = true;   // a manual choice survives 'recategorize' (pinned: read by current clients)
      hit.item.manual = true;
      changed();
      break;
    }
    case 'linkProduct': {
      // {itemId, barcode|null, productName, remember}: link an item to a supermarket product (or unlink it);
      // remember=true also teaches the list's productMap, so the next "חלב" added here is linked by itself
      if (msg.listId != null && msg.listId !== lid) return reject('bad_input');
      if (typeof msg.itemId !== 'string' || !msg.itemId) return reject('bad_input');
      const hit = findItem(L, { itemId: msg.itemId });
      if (!hit) return reject('not_found');
      const barcode = msg.barcode || null;
      snapshot(lid, ws.phone, 'linkProduct');
      setProduct(hit.item, barcode, msg.productName);
      if (msg.remember === true) rememberProduct(L, hit.item.name, barcode, hit.item.productName);
      changed(); undoable('linkProduct');
      break;
    }
    // 'setState' (overwrite the whole list) was removed on purpose
    default: break;
  }
}

loadDb();   // throws on a corrupt db.json: startup must fail loudly, so the safety net below comes after it
gcImages();
// last resort only: every handler above has its own try/catch. These log loudly instead of letting a missed
// edge case take every list down; a hit here is a bug to fix.
process.on('uncaughtException', (e) => console.error('[uncaught-exception]', e && e.stack || e));
process.on('unhandledRejection', (e) => console.error('[unhandled-rejection]', e && e.stack || e));
setInterval(gcImages, 3600 * 1000).unref();
server.on('error', (e) => {
  console.error('server error', e && e.message);
  if (e && e.syscall === 'listen') process.exit(1);   // e.g. EADDRINUSE: don't linger without a socket
});
server.listen(PORT, () => {
  console.log(`Shopping server (users+lists v3) listening on :${PORT}`);
  // warm the index off the first request, then watch the file for refreshes (async, never blocks)
  setTimeout(() => { refreshCatalog(); setInterval(refreshCatalog, 2000).unref(); }, 300);
  // price feature health: first check now, then whenever the cached answer expires (also picks up config.json)
  pricesReady();
  setInterval(pricesReady, Math.min(HEALTH_TTL_MS, 60 * 1000)).unref();
});
