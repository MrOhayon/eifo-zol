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
// invisible direction marks (RLM/LRM, embeddings, isolates, BOM) that a copied chat line carries: they would keep
// a trailing " –" on the name (an old client sends the name as pasted)
const BIDI_MARKS = /[\u200e\u200f\u202a-\u202e\u2066-\u2069\ufeff]/g;
function noMarks(s) { return str(s).replace(BIDI_MARKS, ''); }
function itemName(s, n) {
  const raw = noMarks(s), t = raw.replace(ITEM_SEP_EDGES, '');
  // a chat-bold title an older client sends as an item ("*בשר*") keeps its marks: stripped, it would be the
  // product "בשר" (priced as meat); with them the price lookup knows it for a title
  if (t.trim() && raw.trim() !== t.trim() && headerLine(raw) && !headerLine(t)) return clip(raw, n);
  return clip(t, n);
}
function headerLine(s) { try { return !!(CAT && typeof CAT.isHeaderLine === 'function' && CAT.isHeaderLine(s)); } catch (e) { return false; } }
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
  const it = { id: newItemId(), name: n, qty: clip(noMarks(qty), LIMITS.qty) };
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
// Does the price API take a basket item's `unit` ("g" | "ml" | "unit": qty is then an amount or a count of
// pieces, and the API picks the packs per store)? Read from its OpenAPI schema, cached; an older API ignores unknown
// fields and would multiply a price by 750 for "750 גרם", so without it the proxy sends its own pack count.
const apiCaps = { base: null, units: false, at: 0, ttl: 0, checking: null };
async function apiUnits() {
  const base = pricesBase();
  if (!base) return false;
  if (apiCaps.base === base && Date.now() - apiCaps.at < apiCaps.ttl) return apiCaps.units;
  if (apiCaps.checking) return apiCaps.checking;
  apiCaps.checking = (async () => {
    let units = false, ok = false;
    try {
      const j = await upstream('/v1/openapi.json');
      const schemas = isPlainObj(j) && isPlainObj(j.components) && isPlainObj(j.components.schemas) ? j.components.schemas : {};
      units = Object.values(schemas).some(sc => {
        const pr = isPlainObj(sc) && isPlainObj(sc.properties) ? sc.properties : null;
        if (!pr || !pr.q || !pr.barcode || !pr.qty || !isPlainObj(pr.unit)) return false;
        const vals = JSON.stringify(pr.unit);                         // an enum (maybe inside anyOf) must list ours
        return !/"enum"/.test(vals) || ['"g"', '"ml"', '"unit"'].every(v => vals.includes(v));
      });
      ok = true;
    } catch (e) { units = false; }
    Object.assign(apiCaps, { base, units, at: Date.now(), ttl: ok ? 600e3 : 60e3 });
    return units;
  })().finally(() => { apiCaps.checking = null; });
  return apiCaps.checking;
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
// ---- list-item quantity → basket quantity ----
// The qty text of a list item says one of: a count of packs ("2", "3 חבילות", "x2"), a weight ("1 ק"ג", "500 גרם",
// "חצי קילו"), a volume ("250 מ"ל", "1.5 ליטר"), or what one pack holds ("32 גלילים"). parseAmount sorts it:
// {count} | {g} | {ml} | {contents} | {} (nothing usable → one pack).
const FRACTION_WORDS = [['שלושת רבעי', 0.75], ['חצי', 0.5], ['רבע', 0.25]];
const VULGAR = { '½': 0.5, '¼': 0.25, '¾': 0.75 };
const U_END = String.raw`(?=$|[\s.,;:)\]/-])`;
const QTY_UNITS = [
  ['kg', new RegExp(String.raw`^(?:ק["״׳']?ג|קילו(?:גרם|גרמים)?|kgs?|kilos?)${U_END}`, 'i')],
  ['g', new RegExp(String.raw`^(?:גרם|גרמים|גר['׳]?|ג["'׳״]?|grams?|gr?)${U_END}`, 'i')],
  ['ml', new RegExp(String.raw`^(?:מ["״׳']?ל|מיליליטר|ml|סמ["״]?ק|cc)${U_END}`, 'i')],
  ['l', new RegExp(String.raw`^(?:ליטרים|ליטר|ליט['׳]|ל['׳]|ltr|lt|l)${U_END}`, 'i')],
  // what one pack holds: never a number of packs
  ['contents', new RegExp(String.raw`^(?:גלילים|גלילי|גליל|ג['׳]ל|דפים|דף|כביסות|כביסה|מטליות|ממחטות|טבליות|קפסולות)${U_END}`, 'i')],
  // a count word: a count of packs, but a big "N יח'" is what one pack holds ("מטליות 10 יח'")
  ['unit', new RegExp(String.raw`^(?:יח['׳]?|יחידות|יחידה|יחי|pcs?)${U_END}`, 'i')],
  ['pack', new RegExp(String.raw`^(?:חבילות|חבילה|חב['׳]|מארזים|מארז|קופס(?:אות|ה|א|ת)|פחיות|פחית|בקבוקים|בקבוקי|בקבוק|שקיות|שקית|מגשים|מגש|צנצנות|צנצנת|זוגות|זוג|packs?)${U_END}`, 'i')],
  // a pack of N ("2 שישיות"): a count of packs, and the pack word belongs in the query
  ['multipack', new RegExp(String.raw`^(?:${'שישי(?:יה|ה|ת|ית|ות|יות)|רביעי(?:יה|ה|ת|ית|ות|יות)|שלישי(?:יה|ה|ת|ית|ות|יות)'})${U_END}`)],
];
// The pack words the price API knows (basket_match PACK_WORDS + "מארז"): a name holding one names a pack of N, so a
// count next to it counts packs ("2 שישיות מים", "שישית מירינדה x2"). Whole words only: "ליום שישי" is no pack.
const PACK_WORD_RE = /(^|\s)(?:שישי(?:יה|ה|ת|ית|ות|יות)|רביעי(?:יה|ה|ת|ית|ות|יות)|שלישי(?:יה|ה|ת|ית|ות|יות)|מארז|מארזי|מארזים)(?=$|[\s.,)])/;
// The query words the unit-aware API itself reads as a pack (basket_match PACK_WORDS + GENERIC_PACK_WORDS, whole
// tokens). For a query holding one, {qty: N, unit: "unit"} is N packs there ("3 שישיות מים" is 18 bottles); with no
// unit it may read N as pieces of the pack (3 → one six-pack).
const API_PACK_WORDS = new Set(['שישיה', 'שישייה', 'שישית', 'שישיית', 'שישיות', 'שישייות', 'רביעיה', 'רביעייה', 'רביעית', 'רביעיית',
  'רביעיות', 'רביעייות', 'שלישיה', 'שלישייה', 'שלישית', 'שלישיית', 'שלישיות', 'שלישייות', 'מארז', 'מארזי']);
const namesPack = (q) => str(q).split(' ').some(t => API_PACK_WORDS.has(t));
const UNIT_CONTENTS_MIN = 10;      // "10 יח'" and up is a pack's contents, "2 יח'" is two packs
function parseAmount(text) {
  let s = noMarks(text).replace(/\s+/g, ' ').trim().replace(/^[xX×*]\s*/, '').replace(/\s*[xX×*]$/, '');
  let n = null, m;
  if ((m = /^(\d+)\s*\/\s*(\d+)/.exec(s)) && +m[2] > 0) n = +m[1] / +m[2];
  else if ((m = /^(\d+(?:[.,]\d+)?)?\s*([½¼¾])/.exec(s))) n = (m[1] ? parseFloat(m[1].replace(',', '.')) : 0) + VULGAR[m[2]];
  else if ((m = /^\d+(?:[.,]\d+)?/.exec(s))) n = parseFloat(m[0].replace(',', '.'));
  else for (const [w, v] of FRACTION_WORDS) if (s === w || s.startsWith(w + ' ')) { n = v; m = [w]; break; }
  let rest = (m && n != null ? s.slice(m[0].length) : s).replace(/^\s*[-–]?\s*/, '');
  // "1 וחצי ק"ג", "2 וחצי"
  if (n != null && n % 1 === 0 && /^וחצי(?=$|\s)/.test(rest)) { n += 0.5; rest = rest.slice(4).trim(); }
  if (n != null && !(Number.isFinite(n) && n > 0)) return n === 0 ? { count: 0 } : {};
  let unit = null;
  for (const [u, re] of QTY_UNITS) if (re.test(rest)) { unit = u; break; }
  if (n == null) n = unit && unit !== 'contents' ? 1 : null;             // "קילו", "ליטר": one of the unit
  if (n == null) return {};
  if (!rest) return { count: n };
  switch (unit) {
    case 'kg': return { g: n * 1000 };
    case 'g': return { g: n };
    case 'l': return { ml: n * 1000 };
    case 'ml': return { ml: n };
    case 'contents': return { contents: n, rolls: /^גליל/.test(rest) };
    case 'unit': return n >= UNIT_CONTENTS_MIN ? { contents: n } : { count: n };
    case 'pack': return { count: n, packs: true };
    case 'multipack': return { count: n, packs: true, packWord: rest.split(' ')[0].replace(/[.,;:)\]/-]+$/, '') };
    default: return {};                                                // a number with a word we don't know: one pack
  }
}
// Aisles whose goods are mostly weighed at the counter and priced per kg: there a weight is the basket qty in kg.
// Anywhere else a weight or volume is the size of one pack ("לחם 750 גרם" is one loaf, not 0.75 of one).
const WEIGHED_AISLES = new Set(['produce_veg', 'produce_fruit', 'meat', 'fish']);
// a count next to eggs is the carton size ("ביצים L 12", "12 ביצים"): one carton of that size
const EGG_RE = /(^|[\s(])(?:ה?ביצים|ה?ביצי|ביצה)(?=$|[\s.,)])/;
const EGG_PACKS = new Set([6, 10, 12, 18, 20, 24, 30]);
// a name that already says what one pack holds ("גלילי נייר טואלט", "32 גלילים")
const CONTENTS_NAME_RE = /(^|\s)(?:גלילים|גלילי|גליל|דפים|כביסות)(?=$|[\s.,)])/;
// → { qty, amount, amount_unit ('g' | 'ml'), pieces, size }
//  qty: the number of packs for an API that multiplies the unit price by qty (today's /v1/basket): a weight is kg
//    for weighed aisles and one pack elsewhere, a volume one pack;
//  amount + amount_unit: the asked weight / volume, sent as {qty: amount, unit} to an API that takes `unit`
//    (it picks per store: kg for a weighed product, enough whole packs for a packed one);
//  pieces: a plain count of goods sold by weight ("סטייקים 2", "3 יח'" in the meat or produce aisle), sent with
//    unit "unit" to such an API (2 steaks, not 2 kg). Anywhere else a plain count goes with no unit: the API then
//    reads a big count as pieces of a multi-pack ("יוגורט 8" → one 8-pack) and a small one as packs ("טיטולים 2" is
//    two packs of diapers, never 2 diapers out of one pack; "ביצים 2" is two cartons);
//  size: a carton size that goes into the query ("ביצים L 12"), with qty 1;
//  packWord: a pack word from the qty ("מים" × "2 שישיות") that goes into the query, the qty then counts packs.
function basketQty(q, name, aisle) {
  const a = parseAmount(q), nm = str(name);
  const clampCount = (n) => Math.min(99, Math.max(0.1, n));
  if (a.count != null) {
    if (EGG_RE.test(nm) && EGG_PACKS.has(a.count)) return { qty: 1, size: a.count };
    if (CONTENTS_NAME_RE.test(nm) && a.count >= UNIT_CONTENTS_MIN) return /גליל/.test(nm) ? { qty: 1, rolls: a.count } : { qty: 1 };
    if (a.packWord && !PACK_WORD_RE.test(nm)) return { qty: clampCount(a.count), packWord: a.packWord };
    if (a.packs || PACK_WORD_RE.test(nm) || !WEIGHED_AISLES.has(aisle)) return { qty: clampCount(a.count) };
    return { qty: clampCount(a.count), pieces: true };
  }
  if (a.g != null) {
    const g = Math.min(10000, Math.round(a.g * 100) / 100);
    return { qty: WEIGHED_AISLES.has(aisle) ? Math.min(99, Math.max(0.05, g / 1000)) : 1, amount: g, amount_unit: 'g' };
  }
  if (a.ml != null) return { qty: 1, amount: Math.min(10000, Math.round(a.ml * 100) / 100), amount_unit: 'ml' };
  if (a.contents != null && EGG_RE.test(nm) && EGG_PACKS.has(a.contents)) return { qty: 1, size: a.contents };
  if (a.contents != null && a.rolls) return { qty: 1, rolls: a.contents };
  return { qty: 1 };
}
const fmtQty = (n) => String(Math.round(n * 100) / 100);
// A list item's text → the free-text query for the price API ("2 עגבניות 🍅" → "עגבניות", "חלב (של תנובה)" →
// "חלב"); '' when no word is left. Not normText: the API matches whole words of the product name literally, so
// "צ'יפס", "חלב 3%" and "1.5" must keep their ' % and . marks.
const QUERY_MAX = 80;
// a unit word left alone in the name (the parser found no number for it: "קילו עגבניות", "פרגיות מגשים") says
// nothing about the product, and the API would match it literally ("חיתולים עד 6 קילו")
const LONE_UNIT_WORDS = new Set(['קילו', 'קילוגרם', 'ק"ג', 'קג', 'ק״ג', 'גרם', 'גר', 'ליטר', 'מגש', 'מגשים', 'חבילה', 'חבילות', 'יח', "יח'", 'יח׳', 'יחידות']);
const LIST_NUMBER_RE = /^\s*(?:\d{1,3}\s?[-–—.)]|[א-י][.)])\s+(?=\S)/;
function searchParts(name) {
  let s = noMarks(name).replace(/\s+/g, ' ').trim().replace(LIST_NUMBER_RE, '');
  let qty = '';
  if (CAT) {
    try {
      if (typeof CAT.isHeaderLine === 'function' && CAT.isHeaderLine(s)) return { q: '', qty: '', header: true };
      // an item saved with its list's title ("לסופר: חלב") or chat formatting ("_חלב_")
      if (typeof CAT.stripHeaderPrefix === 'function') s = CAT.stripHeaderPrefix(s);
      if (typeof CAT.unwrapChatMarks === 'function') s = CAT.unwrapChatMarks(s);
      if (typeof CAT.cleanItemText === 'function') { const c = CAT.cleanItemText(s); if (c) s = c; }
      if (typeof CAT.parseQuantity === 'function') { const r = CAT.parseQuantity(s); if (r.name) { s = r.name; qty = r.qty || ''; } }
    } catch (e) { /* the raw text below */ }
  }
  // "32 גלילי נייר טואלט": the API reads a pack's roll count from "32 גלילים", not from the construct form; with no
  // number, "גלילי נייר טואלט" is the toilet paper itself (the word alone matches a paper-towel roll)
  s = s.replace(/(\d)\s*גלילי(?=\s|$)/g, '$1 גלילים').replace(/^(?:גלילי|גליל)\s+(?=נייר(?:\s|$))/, '');
  const words = (t) => t
    .replace(/[֑-ׇ]/g, '')                              // niqqud and cantillation marks
    // the Hebrew geresh / gershayim as the ASCII marks product names use ("קוטג׳" → "קוטג'"; the basket API
    // matched "קוטג׳" nowhere)
    .replace(/׳/g, "'").replace(/״/g, '"')
    .replace(/[^\p{L}\p{N}%'"׳״.\-\s]/gu, ' ')                    // emoji, bullets, punctuation
    .replace(/(^|\s)[-'"׳״.]+/g, '$1').replace(/[-"״.]+(?=\s|$)/g, '')   // stray marks at word edges…
    .replace(/(?<![א-ת])['׳]+(?=\s|$)/g, '')                     // …but a geresh ends a Hebrew word ("קוטג'", "צ'יפס")
    .split(/\s+/).filter(Boolean);
  const letters = (w) => w.join('').replace(/[^\p{L}]/gu, '').length;
  const strip = (w) => { const k = w.filter((t, i) => !(LONE_UNIT_WORDS.has(t) && !/\d/.test(w[i - 1] || ''))); return letters(k) >= 2 ? k : w; };
  let toks = strip(words(s.replace(/\([^)]*\)|\[[^\]]*\]/g, ' ')));   // a note in brackets is no part of the product
  if (letters(toks) < 2) toks = words(s);
  if (letters(toks) < 2) return { q: '', qty };
  let q = '';
  // lengths in code points, as the API counts them ("𝐀" is two UTF-16 units but one character: a 422)
  const len = (t) => Array.from(t).length;
  for (const w of toks) { const n = q ? q + ' ' + w : w; if (len(n) > QUERY_MAX) break; q = n; }
  return { q: len(q) >= 2 ? q : '', qty };
}
function searchQuery(name) { return searchParts(name).q; }
// a barcode's last digits, as /v1/search sends them on twin rows ("7695")
const BARCODE_HINT_RE = /^[0-9]{1,13}$/;
// A product name the chain cut at 20 characters in the middle of a size ("גרביי אלגנט לגבר 40-", "תפוגן סטיק ציפס
// 8*1."): the dangling number says nothing true (40-46? 1.5?), so the shown name ends where the cut began, as the
// API marks its other cuts ("…"). Only a name of exactly that width: "קולה 1.5" or "מס. 4." elsewhere stay.
const CUT_WIDTH = 20;
const CUT_SIZE_TAIL_RE = /^(.*[\p{L}].*?)\s+\d+(?:[*xX×]\d+)?[-.]$/u;
function tidyName(name) {
  const s = str(name);
  if (Array.from(s).length !== CUT_WIDTH) return name;
  const m = CUT_SIZE_TAIL_RE.exec(s);
  return m && m[1].replace(/[^\p{L}]/gu, '').length >= 2 ? m[1].replace(/[\s\-.,*]+$/, '') + '…' : name;
}

async function chainList() {
  let chains = priceCache.chains.get('all');
  if (!chains) {
    const j = await upstream('/v1/chains');
    if (!Array.isArray(j)) throw new UpstreamError('chains shape');
    chains = j.filter(c => isPlainObj(c) && Number.isSafeInteger(c.id) && str(c.name_he))
      .map(c => ({ id: c.id, name_he: clip(c.name_he, 60), store_count: intOr(c.store_count, 0) }));
    priceCache.chains.set('all', chains);
  }
  return chains;
}
// The price API returns its best UPSTREAM_STORES stores only (coverage first). Two follow-up questions it can't
// answer in that one call, asked only when they matter and never failing the basket:
//  - an item none of those stores has may still be sold in range (a drugstore item, sold only by stores that lack
//    most of the list): one more basket call with just those items says where, and at what price. Its lines feed
//    found / perItem / the gap fill-in of each store, never the store list itself.
//  - no store sells anything: is there no branch in range at all ("אין סניפים באזור הזה"), or no product found?
//    An API that sends stores_in_range says so itself; for an older one the stores list is asked.
const UPSTREAM_STORES = 20;
// One list item asked in two units (pieces and a weight of the same "פלפל אדום") goes upstream as two items of one
// query, and each store answers with two lines of the same product: shown as one line, its amounts summed (0.6 +
// 1 kg), and the store's `missing` without repeats. The store's total already holds both.
function joinSlotLines(s) {
  if (!Array.isArray(s.lines)) return s;
  const lines = [], at = new Map();
  for (const ln of s.lines) {
    if (!isPlainObj(ln)) { lines.push(ln); continue; }
    const k = (typeof ln.query === 'string' && ln.query ? 'q:' + ln.query : 'b:') + '|' + ln.barcode;
    const prev = at.get(k);
    const q1 = prev ? parseFloat(prev.qty) : NaN, t1 = prev ? parseFloat(prev.line_total) : NaN;
    const q2 = parseFloat(ln.qty), t2 = parseFloat(ln.line_total);
    if (prev && !!prev.is_weighted === !!ln.is_weighted && [q1, q2, t1, t2].every(Number.isFinite)) {
      Object.assign(prev, { qty: String(Math.round((q1 + q2) * 1000) / 1000), line_total: (t1 + t2).toFixed(2) });
      if (!prev.promo_applied && ln.promo_applied) prev.promo_applied = ln.promo_applied;
      continue;
    }
    const c = Object.assign({}, ln);
    at.set(k, c); lines.push(c);
  }
  const missing = Array.isArray(s.missing) ? [...new Set(s.missing)] : s.missing;
  return Object.assign({}, s, { lines, missing });
}
async function probeBasket(up, ub, pr, textless) {
  const answered = new Set();
  for (const s of up.stores) for (const ln of (Array.isArray(s.lines) ? s.lines : [])) {
    if (!isPlainObj(ln)) continue;
    answered.add(typeof ln.query === 'string' && ln.query ? 'q:' + ln.query : 'b:' + ln.barcode);
  }
  const keyOf = (x) => (x.q != null ? 'q:' + x.q : 'b:' + x.barcode);
  const unfound = ub.items.filter(x => !answered.has(keyOf(x)) && !(textless && x.q != null));
  if (up.stores.length >= UPSTREAM_STORES && unfound.length && unfound.length < ub.items.length) {
    try {
      const j = await upstream('/v1/basket', Object.assign({}, ub, { items: unfound }));
      const want = new Set(unfound.map(keyOf));
      if (isPlainObj(j) && Array.isArray(j.stores)) {
        up.extra = j.stores.filter(s => isPlainObj(s) && isPlainObj(s.store)).map(joinSlotLines).map(s => ({
          store: { chain_name: str(s.store.chain_name) },
          lines: (Array.isArray(s.lines) ? s.lines : []).filter(ln => isPlainObj(ln) && want.has(typeof ln.query === 'string' && ln.query ? 'q:' + ln.query : 'b:' + ln.barcode)),
        })).filter(s => s.lines.length);
      }
    } catch (e) { /* the first answer alone */ }
  }
  if (!Number.isSafeInteger(up.stores_in_range) && !up.stores.some(s => Number(s.available_count) > 0)) {
    try {
      const q = locParams(pr, true); q.set('limit', '1');
      const j = await upstream('/v1/stores?' + q.toString());
      if (Array.isArray(j) && !j.length) up.stores_in_range = 0;
    } catch (e) { /* unknown: the sheet says no product was found */ }
  }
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
      return json(res, 200, { chains: await chainList() });
    }
    if (p === '/api/prices/search' && req.method === 'GET') {
      const listId = url.searchParams.get('list');
      if (listId != null) {
        const L = getList(listId);
        if (!L) return json(res, 404, { error: 'list not found' });
        if (!L.members.includes(phone)) return json(res, 403, { error: 'not a member' });
      }
      // a token with no letter or digit ("–" from "חלב 3% – 1 ליטר", "•") matches no product name: drop it
      const q = clip(noMarks(url.searchParams.get('q')).split(/\s+/).filter(t => /[\p{L}\p{N}]/u.test(t)).join(' '), 60);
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
        items = j.items.filter(x => isPlainObj(x) && validBarcode(x.barcode)).slice(0, limit).map(x => Object.assign({
          barcode: x.barcode, name_he: tidyName(clip(x.name_he, 120)), manufacturer: clip(x.manufacturer, 80),
          unit_qty: x.unit_qty == null ? null : clip(x.unit_qty, 20), unit_type: x.unit_type == null ? null : clip(x.unit_type, 20),
          min_price: priceStr(x.min_price), max_price: priceStr(x.max_price), store_count: intOr(x.store_count, 0),
          // a chain's own code (int:…) is sold only in that chain: the picker says which
          chain_id: Number.isSafeInteger(x.chain_id) ? x.chain_id : null,
        // rows that read alike (same name, maker and size) carry the last digits of their barcode: the picker shows
        // them so twins can be told apart; left out of the row otherwise (the shape older clients know)
        }, typeof x.barcode_hint === 'string' && BARCODE_HINT_RE.test(x.barcode_hint) ? { barcode_hint: x.barcode_hint } : {}));
        // the chain's name on a chain-only row (best effort: no names is no error)
        if (items.some(x => x.chain_id != null)) {
          let names = null;
          try { names = new Map((await chainList()).map(c => [c.id, c.name_he])); } catch (e) { /* ids only */ }
          if (names) items.forEach(x => { if (x.chain_id != null && names.has(x.chain_id)) x.chain_name = names.get(x.chain_id); });
        }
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
      // qtyBy / qQty: barcode / query → its slots, one per unit the API is asked in (see add)
      const linked = [], textItems = [], qtyBy = new Map(), idsBy = new Map(), qQty = new Map(), qIds = new Map();
      const push = (m, k, id) => (m.get(k) || m.set(k, []).get(k)).push(id);
      let slots = 0;
      const atCap = () => slots >= 200;                                     // upstream's per-request cap
      const units = L.items.some(c => c.items.length) ? await apiUnits() : false;
      // the unit an item goes upstream in ('' : none, the API's own reading of the count)
      const upUnit = (q, b) => {
        if (!units) return '';
        if (b.amount != null && b.amount > 0) return b.amount_unit;
        // a count of a pack the query names ("שישיות מים" × 3): packs, whatever the product's pack size
        return b.pieces || (q != null && namesPack(q)) ? 'unit' : '';
      };
      // Duplicates merge as the API merges them: in the same unit they sum their qty (and their asked amount); in
      // different units ("פלפל אדום 3" pieces + "פלפל אדום 1 ק"ג") they stay two items of the same query, which
      // the API prices each in its own unit (0.6 kg + 1 kg, never 4 kg). An item with no qty of its own is one
      // more piece of a duplicate counted in pieces ("סטייקים" + "סטייקים 2" = 3 steaks).
      const sumInto = (cur, b) => {
        cur.qty = Math.min(99, cur.qty + b.qty);
        if (cur.amount != null && b.amount != null && cur.amount_unit === b.amount_unit) cur.amount = Math.min(10000, cur.amount + b.amount);
        else { delete cur.amount; delete cur.amount_unit; }
        if (!(cur.pieces && b.pieces)) delete cur.pieces;
        cur.bare = !!(cur.bare && b.bare);
      };
      const add = (m, k, b, q) => {
        const byUnit = m.get(k) || m.set(k, new Map()).get(k);
        let u = upUnit(q, b);
        const pieces = byUnit.get('unit'), plain = byUnit.get('');
        if (u === '' && b.bare && pieces && pieces.pieces) { u = 'unit'; b = Object.assign({}, b, { pieces: true }); }
        else if (u === 'unit' && b.pieces && plain && plain.bare) { byUnit.delete(''); slots--; b = Object.assign({}, b, { qty: b.qty + plain.qty }); }
        const cur = byUnit.get(u) || (atCap() && byUnit.values().next().value);   // at the cap: into the item's first slot
        if (cur) { sumInto(cur, b); return; }
        byUnit.set(u, Object.assign({}, b)); slots++;
      };
      const aisleOf = (c, name) => (c.key && validKey(c.key) ? c.key : classifyKey(name));
      for (const c of L.items) for (const it of c.items) {
        if (validBarcode(it.barcode)) {
          linked.push(it.id);
          if (!qtyBy.has(it.barcode) && atCap()) continue;
          add(qtyBy, it.barcode, Object.assign(basketQty(it.qty, it.name, aisleOf(c, it.name)), { bare: !str(it.qty).trim() }));
          push(idsBy, it.barcode, it.id);
        } else {
          // the item's own qty, else one the name still holds (an item saved before the parser split it off:
          // "חלב 3% – 1 ליטר", "פרגיות x2")
          const sp = searchParts(it.name);
          // a list title saved as an item ("רשימת קניות 4.12", "*ירקות*") is no product: never priced, nor listed
          // under "מוצרים בלי התאמה" (nothing to link it to)
          if (sp.header) continue;
          const bq = basketQty(str(it.qty).trim() ? it.qty : sp.qty, it.name, aisleOf(c, it.name));
          let q = sp.q;
          // the carton size goes into the query ("ביצים L 12" finds the 12-pack), not into the qty
          if (q && bq.size && !q.split(' ').includes(String(bq.size)) && Array.from(q).length + String(bq.size).length < QUERY_MAX) q += ' ' + bq.size;
          // so does a pack word from the qty ("מים" × "2 שישיות" → "שישיות מים" × 2): the API then prices six-packs
          // and a roll count ("נייר טואלט" × "32 גלילים" → "נייר טואלט 32 גלילים"): one pack of that size
          if (q && bq.rolls && !/\d/.test(q) && Array.from(q).length + 12 < QUERY_MAX) q += ` ${bq.rolls} גלילים`;
          if (q && bq.packWord && !PACK_WORD_RE.test(q) && Array.from(q).length + bq.packWord.length < QUERY_MAX) q = bq.packWord + ' ' + q;
          textItems.push({ it, q });
          if (!q || (!qQty.has(q) && atCap())) continue;
          add(qQty, q, Object.assign(bq, { bare: !str(it.qty).trim() && !sp.qty }), q);
          push(qIds, q, it.id);
        }
      }
      const perItem = Object.create(null);
      const unlinkedOf = (found) => textItems.filter(x => !(x.q && qIds.has(x.q) && found.has(x.q))).map(x => ({ itemId: x.it.id, name: x.it.name }));
      if (!qtyBy.size && !qQty.size) return json(res, 200, { stores: [], items_count: 0, linked, matched: [], unlinked: unlinkedOf(new Set()), perItem, prefs: pr });
      const upItem = (head, b) => {
        const u = upUnit(head.q, b);
        return Object.assign(head, { qty: fmtQty(u === 'g' || u === 'ml' ? b.amount : b.qty) }, u ? { unit: u } : {});
      };
      const slotItems = (m, head) => [].concat(...[...m].map(([k, byUnit]) => [...byUnit.values()].map(b => upItem(head(k), b))));
      const ub = { items: [...slotItems(qtyBy, barcode => ({ barcode })), ...slotItems(qQty, q => ({ q }))] };
      if (pr.lat != null && pr.lon != null) { ub.lat = pr.lat; ub.lon = pr.lon; } else ub.city = pr.city;
      Object.assign(ub, { radius_km: pr.radius_km, channels: pr.channels, club_chains: pr.club_chains });
      const key = JSON.stringify(ub);
      let up = priceCache.basket.get(key);
      if (!up) {
        let j, textless = false;
        try { j = await upstream('/v1/basket', ub); } catch (e) {
          // An API older than free-text items rejects every {q} item, and with it the whole body (422): price the
          // linked items alone, the text items are then found nowhere (unlinked), instead of failing the basket.
          if (!(e instanceof UpstreamError) || e.message !== 'status 422' || !qQty.size) throw e;
          textless = true;
          j = qtyBy.size ? await upstream('/v1/basket', Object.assign({}, ub, { items: ub.items.filter(x => x.barcode) })) : { stores: [], items_count: 0 };
        }
        if (!isPlainObj(j) || !Array.isArray(j.stores)) throw new UpstreamError('basket shape');
        up = { stores: j.stores.filter(s => isPlainObj(s) && isPlainObj(s.store)).map(joinSlotLines), items_count: intOr(j.items_count, qtyBy.size + qQty.size), extra: [] };
        // an API that says how many branches are in range (0: no branch at all, not "no product found")
        if (Number.isSafeInteger(j.stores_in_range) && j.stores_in_range >= 0) up.stores_in_range = j.stores_in_range;
        await probeBasket(up, ub, pr, textless);
        priceCache.basket.set(key, up);
      }
      // A line answers a text item when it carries its query (its barcode is then the product the store matched,
      // which may also be a linked item's product: the two are kept apart); otherwise a linked barcode.
      const lineIds = (ln) => (typeof ln.query === 'string' && ln.query ? qIds.get(ln.query) : idsBy.get(ln.barcode)) || null;
      const lineKey = (ln) => (typeof ln.query === 'string' && ln.query ? 'q:' + ln.query : 'b:' + ln.barcode);
      // cheapest unit price (perItem) and cheapest line total (the fill-in for a store that lacks the item) per
      // item over every store upstream returned (not only the top 10); an item is "found" when any store has it
      const best = new Map(), found = new Set(), foundKeys = new Set();
      // (plus the probe's stores: the items none of the returned stores has, priced at the stores that do)
      for (const s of up.stores.concat(up.extra || [])) for (const ln of (Array.isArray(s.lines) ? s.lines : [])) {
        if (!isPlainObj(ln) || !lineIds(ln)) continue;
        if (typeof ln.query === 'string' && ln.query) found.add(ln.query);
        const k = lineKey(ln);
        foundKeys.add(k);
        const price = priceStr(ln.unit_price), n = price == null ? NaN : parseFloat(price);
        const lt = parseFloat(priceStr(ln.line_total));
        const cur = best.get(k);
        if (!cur) best.set(k, { n: Infinity, lt: Infinity, ids: lineIds(ln), min_price: null, chain_name: '' });
        const b = best.get(k);
        if (Number.isFinite(n) && n < b.n) Object.assign(b, { n, min_price: price, chain_name: str(s.store.chain_name) });
        if (Number.isFinite(lt) && lt < b.lt) b.lt = lt;
      }
      best.forEach(b => { if (b.min_price != null) b.ids.forEach(id => { perItem[id] = { min_price: b.min_price, chain_name: b.chain_name }; }); });
      const matched = textItems.filter(x => x.q && found.has(x.q) && qIds.has(x.q)).map(x => x.it.id);
      const unlinked = unlinkedOf(found);
      // A store's real gaps: upstream's `missing` (barcodes and queries) without the items no store in range has
      // (a pasted header, a product nobody sells here). Those can't tell the stores apart, and they would make
      // every basket partial. They stay listed in `unlinked`.
      const gapKey = (m) => (qQty.has(m) ? 'q:' + m : 'b:' + m);
      const gaps = (s) => (Array.isArray(s.missing) ? s.missing : []).filter(m => typeof m === 'string' && foundKeys.has(gapKey(m)));
      const findable = foundKeys.size;
      const num = (v) => { const n = parseFloat(v); return Number.isFinite(n) ? n : Infinity; };
      const dist = (s) => num(s.store.distance_km);
      // Ranking: what the whole list would cost. Coverage first (share of the findable items the store has):
      // stores with ~all of them by their estimated full total (their total + the cheapest price elsewhere of each
      // item they lack), the rest by coverage, then estimate. A drugstore with 5 of 30 items never heads the list
      // because its partial total is low. Done before the top-10 cut.
      const TIER = 0.9;
      const rank = new Map();
      for (const s of up.stores) {
        if (!isPlainObj(s)) continue;
        const g = gaps(s);
        let est = num(s.total);
        for (const m of g) { const b = best.get(gapKey(m)); est += b && Number.isFinite(b.lt) ? b.lt : 0; }
        const cov = findable ? Math.max(0, findable - g.length) / findable : 0;
        rank.set(s, { g, est, cov, tier: g.length && cov < TIER ? 1 : 0 });
      }
      const R = (s) => rank.get(s);
      // per store, which list items each line answers and which list items it is missing; copies, the cached
      // answer is shared between lists. `missing` is the real gaps, so an older app's partial flag agrees.
      const forClient = (s) => {
        const r = R(s);
        return Object.assign({}, s, {
          lines: (Array.isArray(s.lines) ? s.lines : []).filter(isPlainObj).map(ln => Object.assign({}, ln, { item_ids: lineIds(ln) || [] }, typeof ln.name_he === 'string' ? { name_he: tidyName(ln.name_he) } : {})),
          missing: r.g,
          missing_items: [].concat(...r.g.map(m => qIds.get(m) || idsBy.get(m) || [])),
          complete: !r.g.length,
          coverage: Math.round(r.cov * 1000) / 1000,
          est_total: Number.isFinite(r.est) ? r.est.toFixed(2) : null,
          filled_count: r.g.length,
        });
      };
      // a branch that has none of the items is not a basket option (it would show ₪0.00)
      const offered = up.stores.filter(s => isPlainObj(s) && Number(s.available_count) > 0);
      offered.sort((a, b) => (R(a).tier - R(b).tier)
        || (R(a).tier ? R(b).cov - R(a).cov : 0)
        || R(a).est - R(b).est
        || (R(b).g.length ? 0 : 1) - (R(a).g.length ? 0 : 1)
        || dist(a) - dist(b));
      const out = { stores: offered.slice(0, 10).map(forClient), items_count: up.items_count, found_count: findable, linked, matched, unlinked, perItem, prefs: pr };
      if (Number.isSafeInteger(up.stores_in_range)) out.stores_in_range = up.stores_in_range;
      return json(res, 200, out);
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
