const ROOT = require('path').resolve(__dirname, '..');
const WS = require(ROOT + '/server/node_modules/ws');
const { PNG } = require(ROOT + '/server/node_modules/pngjs');
const B = process.env.BASE || 'http://localhost:3013';
let pass = 0, fail = 0;
const ok = (c, m) => { if (c) { pass++; console.log('  ✓', m); } else { fail++; console.log('  ✗', m); } };
async function call(path, { method = 'GET', body, token, headers = {} } = {}) {
  const h = { ...headers }; if (token) h.Authorization = 'Bearer ' + token; if (body) h['Content-Type'] = 'application/json';
  const r = await fetch(B + path, { method, headers: h, body: body ? JSON.stringify(body) : undefined });
  let j = null; const ct = r.headers.get('content-type') || '';
  if (ct.includes('json')) j = await r.json(); else j = Buffer.from(await r.arrayBuffer());
  return { s: r.status, j };
}
function sock(token, list, legacy, base) {
  const b = base || B;
  return new Promise((res, rej) => {
    const ws = new WS(legacy ? b.replace('http','ws') + `/?session=${token}&list=${list}` : b.replace('http','ws') + '/ws');
    ws.msgs = []; ws.waiters = [];
    ws.on('message', d => { const m = JSON.parse(d); ws.msgs.push(m); ws.waiters = ws.waiters.filter(w => !(w.f(m) && (w.r(m), true))); if (m.type === 'init') res(ws); });
    ws.on('close', (c) => rej(new Error('closed ' + c)));
    ws.on('open', () => { if (!legacy) ws.send(JSON.stringify({ type: 'auth', token, list })); });
  });
}
const wait = (ws, f, ms = 1500) => new Promise((r) => { const hit = ws.msgs.slice().reverse().find(f); ws.waiters.push({ f, r }); setTimeout(() => r(null), ms); });
const next = (ws, type) => { ws.msgs = []; return wait(ws, m => m.type === type); };
const items = st => st.flatMap(c => c.items);
const sleep = ms => new Promise(r => setTimeout(r, ms));
const RUN = String(Date.now() % 100000).padStart(5,'0'); const P = n => '05' + RUN + String(n).padStart(3, '0');

(async () => {
  console.log('#13 unknown phone, no name');
  let r = await call('/api/auth', { method: 'POST', body: { phone: P(1) } });
  ok(r.s === 404 && r.j.error === 'not_found', 'returns 404 not_found');
  r = await call('/api/auth', { method: 'POST', body: { phone: P(1) } });
  ok(r.s === 404, 'still not created');

  const A = (await call('/api/auth', { method: 'POST', body: { phone: P(1), name: 'אלף טסט', gender: 'm' } })).j;
  const Bu = (await call('/api/auth', { method: 'POST', body: { phone: P(2), name: 'בית טסט', gender: 'f' } })).j;
  const C = (await call('/api/auth', { method: 'POST', body: { phone: P(3), name: 'גימל טסט', gender: 'm' } })).j;
  const D = (await call('/api/auth', { method: 'POST', body: { phone: P(4), name: 'דלת טסט', gender: 'm' } })).j;
  ok(A.listId && A.listId.length === 16, 'new list id is 16 hex (#5): ' + A.listId);

  console.log('#3 token not accepted via query');
  r = await call('/api/me?token=' + A.token); ok(r.s === 401, '/api/me?token= → 401');
  r = await call('/api/me', { token: A.token }); ok(r.s === 200 && r.j.listId === A.listId, 'Authorization header works');

  // A fills the list
  const wa = await sock(A.token, A.listId);
  let st = next(wa, 'state'); wa.send(JSON.stringify({ type: 'addPasted', items: [{ cat: 'ירקות', name: 'מלפפון', qty: '3' }, { cat: 'ירקות', name: 'עגבניה' }, { cat: 'פירות', name: 'בננה' }] }));
  let m = await st; ok(m && items(m.state).length === 3 && items(m.state).every(i => i.id), 'addPasted adds 3 items with ids (#19)');

  console.log('#6 joining keeps a shared owned list');
  // C joins B's list → B's list now shared
  r = await call('/api/join', { method: 'POST', token: C.token, body: { listId: Bu.listId } });
  ok(r.j.ok, 'C joined B list');
  const cListGone = (await call('/api/me', { token: C.token })).j; // C's empty solo list should be deleted
  ok(cListGone.listId === Bu.listId, "C's empty solo list removed, C lands on B list");
  r = await call('/api/join', { method: 'POST', token: Bu.token, body: { listId: A.listId } });
  ok(r.j.ok && !r.j.needsMerge, 'B joined A list, no merge prompt');
  r = await call('/api/members?list=' + Bu.listId, { token: C.token });
  ok(r.s === 200 && r.j.members.length === 2, "B's shared list survived with both members");
  r = await call('/api/lists', { token: Bu.token });
  ok(r.j.lists.length === 2, 'B now has 2 lists (/api/lists) (#10)');
  r = await call('/api/me?list=' + A.listId, { token: Bu.token });
  ok(r.j.listId === A.listId, 'preferred list honored by /api/me (#10)');

  console.log('#2 merge cannot delete foreign lists');
  const wd = await sock(D.token, D.listId);
  st = next(wd, 'state'); wd.send(JSON.stringify({ type: 'addItem', catName: 'נלווים', name: 'סוכר' })); await st;
  r = await call('/api/merge', { method: 'POST', token: A.token, body: { listId: A.listId, ownListId: D.listId, items: [] } });
  ok(r.s === 403, 'A merging D list → 403');
  r = await call('/api/merge', { method: 'POST', token: Bu.token, body: { listId: A.listId, ownListId: Bu.listId, items: [] } });
  ok(r.s === 403, 'B cannot merge-delete its shared list → 403');
  r = await call('/api/members?list=' + D.listId, { token: D.token }); ok(r.s === 200, 'D list still exists');
  // D joins A legitimately → merge prompt; merge 1 item
  r = await call('/api/join', { method: 'POST', token: D.token, body: { listId: A.listId } });
  ok(r.j.needsMerge && r.j.ownListId === D.listId, 'D gets merge prompt for solo list');
  st = next(wa, 'state');
  r = await call('/api/merge', { method: 'POST', token: D.token, body: { listId: A.listId, ownListId: D.listId, items: [{ name: 'סוכר', cat: 'נלווים' }, { name: 'מזויף', cat: 'נלווים' }] } });
  m = await st;
  ok(r.j.ok && items(m.state).some(i => i.name === 'סוכר') && !items(m.state).some(i => i.name === 'מזויף'), 'merge adds only real own items');

  console.log('#7 concurrent ops target ids, not positions');
  const wb = await sock(Bu.token, A.listId);
  const init = wb.msgs.find(x => x.type === 'init');
  const veg = init.state.find(c => c.name === 'ירקות'); const [i1, i2] = veg.items;
  wa.send(JSON.stringify({ type: 'deleteItem', itemId: i1.id }));
  st = next(wb, 'state'); await sleep(50);
  wb.send(JSON.stringify({ type: 'toggle', itemId: i2.id, done: true })); // B still holds stale indexes
  await sleep(300);
  m = wb.msgs.filter(x => x.type === 'state').pop();
  const after = items(m.state);
  ok(!after.find(i => i.id === i1.id) && after.find(i => i.id === i2.id).done === true, 'B toggled the right item after A deleted its neighbor');
  ok(m.toggler === P(2) && m.togglerGender === 'f', 'toggle carries toggler gender (#17)');

  console.log('#4 reset + undo');
  const before = items(m.state).length;
  st = next(wa, 'undoable'); wa.send(JSON.stringify({ type: 'reset' })); ok(!!(await st), 'reset → undoable sent to actor');
  st = next(wa, 'state'); wa.send(JSON.stringify({ type: 'undo' })); m = await st;
  ok(m && items(m.state).length === before, 'undo restored ' + before + ' items');
  st = next(wa, 'undoable'); wa.send(JSON.stringify({ type: 'reset' })); await st;
  st = next(wa, 'state'); wb.send(JSON.stringify({ type: 'addItem', catName: 'נלווים', name: 'לחם' })); await st;
  st = next(wa, 'undo_failed'); wa.send(JSON.stringify({ type: 'undo' })); ok(!!(await st), 'undo refused after a later change');
  st = next(wa, 'state'); wa.send(JSON.stringify({ type: 'addPasted', items: [{ cat: 'ירקות', name: 'גזר' }] })); await st;
  st = next(wa, 'undoable'); wa.send(JSON.stringify({ type: 'clearDone' })); // nothing done → no-op
  ok(!(await st), 'clearDone with nothing done is a no-op');
  wb.send(JSON.stringify({ type: 'toggle', itemId: (await (async()=>{const s=wb.msgs.filter(x=>x.type==='state').pop();return items(s.state)[0];})()).id, done: true }));
  await sleep(200);
  st = next(wb, 'undo_failed'); wb.send(JSON.stringify({ type: 'reset' })); await sleep(200); wa.send(JSON.stringify({ type: 'undo' }));
  st = next(wa, 'undo_failed'); ok(!!(await st), "A can't undo B's reset");
  st = next(wb, 'state'); wb.send(JSON.stringify({ type: 'undo' })); m = await st; ok(m && items(m.state).length > 0, 'B can undo own reset');

  console.log('#19 setState removed');
  wb.send(JSON.stringify({ type: 'setState', state: [] })); await sleep(300);
  r = await sock(A.token, A.listId); ok(items(r.msgs[0].state).length > 0, 'setState ignored'); r.close();

  console.log('#15 categories');
  let cats = wb.msgs.filter(x => x.type === 'state').pop().state;
  st = next(wa, 'state'); wb.send(JSON.stringify({ type: 'renameCat', catId: cats[0].id, name: 'ירקות טריים' })); m = await st;
  ok(m.state[0].name === 'ירקות טריים', 'renameCat');
  st = next(wb, 'undoable'); wb.send(JSON.stringify({ type: 'deleteCat', catId: cats[0].id })); ok(!!(await st), 'deleteCat → undoable');
  st = next(wb, 'state'); wb.send(JSON.stringify({ type: 'undo' })); m = await st; ok(m.state.some(c => c.id === cats[0].id), 'deleteCat undone');

  console.log('#9 images as files');
  const tiny = 'data:image/jpeg;base64,' + Buffer.from([0xff,0xd8,0xff,0xd9]).toString('base64');
  const it0 = items(m.state)[0];
  r = await call('/api/img', { method: 'POST', token: Bu.token, body: { listId: A.listId, itemId: it0.id, img: tiny } });
  ok(r.j.ok && /^\/img\/[a-f0-9]{32}\.jpg$/.test(r.j.img), 'upload → ' + r.j.img);
  const imgRes = await fetch(B + r.j.img); ok(imgRes.status === 200 && imgRes.headers.get('content-type') === 'image/jpeg', 'image served');
  r = await call('/api/img', { method: 'POST', token: C.token, body: { listId: A.listId, itemId: it0.id, img: tiny } });
  ok(r.s === 403, 'non-member upload → 403');

  console.log('legacy client (old page still open)');
  const wl = await sock(A.token, A.listId, true);
  const ls = wl.msgs[0].state; const ci = ls.findIndex(c => c.items.length);
  st = next(wa, 'state'); wl.send(JSON.stringify({ type: 'toggle', catIndex: ci, itemIndex: 0, done: true })); m = await st;
  ok(m && m.state[ci].items[0].done === true, 'legacy ?session= auth + index toggle still work'); wl.close();

  console.log('#16 leave broadcasts members');
  st = next(wa, 'member_left');
  r = await call('/api/leave', { method: 'POST', token: D.token, body: { listId: A.listId } });
  m = await st; ok(r.j.ok && m && Array.isArray(m.members) && !m.members.some(x => x.phone === P(4)), 'member_left carries updated members');
  r = await call('/api/leave', { method: 'POST', token: A.token, body: { listId: A.listId } }); ok(r.s === 403, 'owner cannot leave');

  console.log('#12 QR is https behind proxy');
  r = await call('/l/' + A.listId + '/qr', { headers: { 'X-Forwarded-Proto': 'https' } });
  const png = PNG.sync.read(r.j);
  const jq = require(ROOT + '/web/js/jsqr.js');
  const code = (typeof jq === 'function' ? jq : jq.default)(new Uint8ClampedArray(png.data), png.width, png.height);
  ok(code && code.data.startsWith('https://') && code.data.endsWith('/l/' + A.listId), 'QR decodes to ' + (code && code.data));

  console.log('#15 delete list');
  r = await call('/api/list/delete', { method: 'POST', token: Bu.token, body: { listId: A.listId } }); ok(r.s === 403, 'non-owner delete → 403');
  st = next(wb, 'list_deleted');
  r = await call('/api/list/delete', { method: 'POST', token: A.token, body: { listId: A.listId } });
  ok(r.j.ok && !!(await st), 'owner delete → list_deleted broadcast');
  r = await call('/api/lists', { token: Bu.token }); ok(r.j.lists.every(l => l.id !== A.listId), "B's refs cleaned");

  console.log('#3 logout revokes token');
  await call('/api/logout', { method: 'POST', token: C.token });
  r = await call('/api/me', { token: C.token }); ok(r.s === 401, 'token dead after logout');
  try { await sock(C.token); ok(false, 'ws should reject'); } catch (e) { ok(/4001/.test(e.message), 'ws rejects revoked token (4001)'); }

  // ================= v3: supermarket-aisle categories =================
  const CAT = require(ROOT + '/web/js/categories.js');
  const hasDict = !!(CAT.stats && CAT.stats.terms > 0);
  const E = (await call('/api/auth', { method: 'POST', body: { phone: P(5), name: 'הא טסט', gender: 'f' } })).j;
  const we = await sock(E.token, E.listId);
  const send = (ws, msg) => { const s = next(ws, 'state'); ws.send(JSON.stringify(msg)); return s; };
  const catOf = (st, name) => st.find(c => c.items.some(i => i.name === name));
  const itemOf = (st, name) => items(st).find(i => i.name === name);
  const rank = c => c.key ? (c.key === 'other' ? 99 : CAT.byId(c.key).order) : 50;
  const aisleSorted = st => st.every((c, i) => i === 0 || rank(st[i - 1]) <= rank(c));
  // what current clients render (app.js sortedCats): aisle rank, then server order
  const clientView = st => st.map((c, i) => ({ c, i })).sort((a, b) => rank(a.c) - rank(b.c) || a.i - b.i).map(x => x.c);

  console.log('v3 catKey is authoritative');
  m = await send(we, { type: 'addItem', name: 'טונה', catKey: 'fish' });
  let c = catOf(m.state, 'טונה'); ok(c && c.key === 'fish' && c.name === 'דגים', 'catKey creates the taxonomy category (דגים)');
  m = await send(we, { type: 'addItem', name: 'מלח', catName: 'ירקות', catKey: 'sauces_spices' });
  c = catOf(m.state, 'מלח'); ok(c && c.key === 'sauces_spices' && c.name === 'שמנים, רטבים ותבלינים', 'catKey beats catName');
  m = await send(we, { type: 'addItem', name: 'קוטג', catKey: 'no_such_aisle' });
  c = catOf(m.state, 'קוטג'); ok(c && c.key === CAT.classify('קוטג').id, 'unknown catKey → server classification (' + (c && c.key) + ')');

  console.log('v3 category keys + aisle order');
  m = await send(we, { type: 'addItem', name: 'גלידה', catName: 'מקפיא' });
  c = catOf(m.state, 'גלידה'); ok(c && c.key === 'frozen' && c.name === 'מקפיא', 'legacy name keeps its name, gets key frozen');
  m = await send(we, { type: 'addItem', name: 'מגבונים', catName: 'נלווים' });
  c = catOf(m.state, 'מגבונים'); ok(c && c.key === 'other', 'legacy נלווים → key other');
  m = await send(we, { type: 'addCat', name: 'למסיבה' });
  c = m.state.find(x => x.name === 'למסיבה'); ok(c && !c.key, 'custom category has no key');
  ok(m.state[m.state.length - 1].name === 'למסיבה', 'new category is appended on the server, existing order untouched (#6)');
  ok(clientView(m.state).slice(-1)[0].key === 'other', 'client view: sorted by aisle, custom before other: ' + clientView(m.state).map(x => x.name).join(' | '));
  m = await send(we, { type: 'addItem', name: 'פיתות', catKey: 'bakery' });
  ok(m.state[m.state.length - 1].key === 'bakery' && clientView(m.state).findIndex(x => x.key === 'bakery') < clientView(m.state).findIndex(x => x.key === 'fish'), 'new aisle appended on the server, in walking order on render');
  let s2 = next(we, 'state'); we.send(JSON.stringify({ type: 'addCat', name: 'קפואים' }));
  ok(!(await s2), 'addCat of an aisle that already exists (by key) is a no-op');
  m = await send(we, { type: 'addItem', name: 'שלגון', catName: 'קפואים' });
  ok(catOf(m.state, 'שלגון').name === 'מקפיא', 'catName of the taxonomy aisle reuses the legacy-named category with the same key');

  console.log('v3 server-side classification');
  for (const name of ['חלב', 'עגבניות', 'במבה', 'נייר טואלט', 'xyzקסם']) {
    m = await send(we, { type: 'addItem', name });
    const want = CAT.classify(name).id; c = catOf(m.state, name);
    ok(c && c.key === want && (want === 'other' || c.name === CAT.byId(want).name), `"${name}" → ${want} (${c && c.name})`);
  }
  if (hasDict) {
    ok(catOf(m.state, 'חלב').key === 'dairy_eggs' && catOf(m.state, 'עגבניות').key === 'produce_veg' && catOf(m.state, 'נייר טואלט').key === 'paper_disposable', 'dictionary: חלב/עגבניות/נייר טואלט land in the right aisles');
  } else console.log('  (dictionary not built — aisle-specific assertions skipped)');
  const idsBeforePaste = m.state.map(x => x.id);
  m = await send(we, { type: 'addPasted', items: [{ name: 'תפוחים' }, { name: 'גזר', cat: 'ירקות' }, { name: 'אורז', catKey: 'dry_goods' }] });
  ok(catOf(m.state, 'תפוחים').key === CAT.classify('תפוחים').id && catOf(m.state, 'גזר').key === 'produce_veg' && catOf(m.state, 'אורז').key === 'dry_goods', 'addPasted: classify / cat name / catKey');
  ok(idsBeforePaste.every((id, i) => m.state[i].id === id), 'existing categories keep their positions after addPasted (#6)');

  console.log('v3 doneAt');
  const t0 = Date.now();
  m = await send(we, { type: 'toggle', itemId: itemOf(m.state, 'מלח').id, done: true });
  let it = itemOf(m.state, 'מלח'); ok(it.done === true && typeof it.doneAt === 'number' && it.doneAt >= t0 - 5000, 'toggle done sets doneAt');
  const firstAt = it.doneAt; await sleep(20);
  m = await send(we, { type: 'toggle', itemId: it.id, done: true });
  ok(itemOf(m.state, 'מלח').doneAt === firstAt, 'repeated done keeps the original doneAt');
  m = await send(we, { type: 'toggle', itemId: it.id, done: false });
  it = itemOf(m.state, 'מלח'); ok(it.done === false && !('doneAt' in it), 'undone removes doneAt');
  m = await send(we, { type: 'toggle', itemId: itemOf(m.state, 'פיתות').id, done: true });

  console.log('v3 recategorize + undo');
  m = await send(we, { type: 'addItem', name: 'יוגורט', catKey: 'dairy_eggs' });
  m = await send(we, { type: 'addCat', name: 'זמני' });
  const tmpCat = m.state.find(x => x.name === 'זמני');
  let se = next(we, 'error'); s2 = next(we, 'state');
  we.send(JSON.stringify({ type: 'renameCat', catId: tmpCat.id, name: 'מוצרי חלב' }));
  let e = await se;
  ok(e && e.error === 'aisle_exists' && typeof e.message === 'string' && !(await s2), '#4 renaming a custom category to an existing aisle\'s alias is refused (no two categories share a key)');
  m = await send(we, { type: 'renameCat', catId: tmpCat.id, name: 'תינוקות' });
  c = m.state.find(x => x.id === tmpCat.id); ok(c && c.key === 'baby', 'custom category renamed to a missing aisle\'s name becomes that aisle');
  m = await send(we, { type: 'addItem', name: 'חסה', catName: 'למסיבה' });
  m = await send(we, { type: 'addItem', name: 'בלון קסם', catName: 'למסיבה' });
  const keysOf = st => st.filter(x => x.key).map(x => x.key);
  ok(keysOf(m.state).length === new Set(keysOf(m.state)).size, 'keys are unique before recategorize');
  const beforeRecat = JSON.stringify(m.state), countBefore = items(m.state).length;
  s2 = next(we, 'undoable'); let s3 = wait(we, x => x.type === 'state');
  we.send(JSON.stringify({ type: 'recategorize' }));
  const u = await s2; m = await s3;
  ok(u && u.label === 'recategorize', 'recategorize → undoable(recategorize)');
  ok(items(m.state).length === countBefore, 'no item lost or duplicated (' + countBefore + ')');
  ok(keysOf(m.state).length === new Set(keysOf(m.state)).size, 'keys still unique');
  ok(m.state.filter(x => x.key).every(x => x.name === CAT.byId(x.key).name || CAT.idForName(x.name) !== x.key), 'legacy alias names canonicalized, own names kept');
  ok(m.state.some(x => x.key === 'frozen' && x.name === 'קפואים') && !m.state.some(x => x.name === 'מקפיא'), 'legacy alias מקפיא → קפואים');
  ok(aisleSorted(m.state), 'sorted by aisle after recategorize');
  ok(catOf(m.state, 'חסה').name === 'למסיבה' && catOf(m.state, 'בלון קסם').name === 'למסיבה', '#5 items of a custom category are never moved (חסה stays in למסיבה)');
  it = itemOf(m.state, 'פיתות'); ok(it.done === true && typeof it.doneAt === 'number', 'done/doneAt survive recategorize');
  s3 = next(we, 'state'); we.send(JSON.stringify({ type: 'undo' })); m = await s3;
  ok(m && JSON.stringify(m.state) === beforeRecat, 'undo restores the exact pre-recategorize list');

  console.log('v3 moveItem');
  const magic = itemOf(m.state, 'בלון קסם');
  m = await send(we, { type: 'moveItem', itemId: magic.id, catKey: 'home' });
  c = catOf(m.state, 'בלון קסם'); ok(c && c.key === 'home' && c.name === 'לבית ולמטבח', 'moveItem catKey creates the aisle');
  ok(itemOf(m.state, 'בלון קסם').id === magic.id && itemOf(m.state, 'בלון קסם').pinned === true && itemOf(m.state, 'בלון קסם').manual === true, 'item keeps its id and is pinned + manual');
  m = await send(we, { type: 'moveItem', itemId: magic.id, catName: 'קישוטים' });
  c = catOf(m.state, 'בלון קסם'); ok(c && c.name === 'קישוטים' && !c.key && items(m.state).filter(i => i.id === magic.id).length === 1, 'moveItem catName creates a custom category');
  s3 = next(we, 'state'); we.send(JSON.stringify({ type: 'moveItem', itemId: 'nope', catKey: 'home' })); ok(!(await s3), 'moveItem with an unknown item is a no-op');
  m = await send(we, { type: 'recategorize' });
  ok(catOf(m.state, 'בלון קסם').name === 'קישוטים', 'recategorize leaves a manually moved item alone');

  console.log('v3 catalog search');
  r = await call('/api/catalog/search?q=' + encodeURIComponent('חלב')); ok(r.s === 401, 'search requires auth');
  r = await call('/api/catalog/search?q=' + encodeURIComponent('ח'), { token: E.token });
  ok(r.s === 200 && Array.isArray(r.j.items) && r.j.items.every(x => x.generic && x.brand === ''), '1-char query → generic terms only');
  r = await call('/api/catalog/search?q=', { token: E.token }); ok(r.s === 200 && r.j.items.length === 0, 'empty query → empty');
  const CF = process.env.CATALOG_FILE;
  const fs = require('fs'), path = require('path');
  // the test rewrites CATALOG_FILE: never let it be the shipped catalog (owned by the catalog builder)
  if (CF && path.resolve(CF).toLowerCase() === path.resolve(__dirname, '..', 'server', 'data', 'catalog.json').toLowerCase()) {
    console.error('CATALOG_FILE must be a scratch copy, not server/data/catalog.json'); process.exit(2);
  }
  let shippedShape = null; try { shippedShape = CF && JSON.parse(fs.readFileSync(CF, 'utf8')); } catch (err) { shippedShape = null; }
  if (shippedShape && Array.isArray(shippedShape.items) && shippedShape.items.length > 1000 && shippedShape.items[0].n) {
    console.log('#1/#3/#9 real catalog (short keys n/b/c/p) is loaded');
    let prods = [];
    for (let i = 0; i < 40 && !prods.length; i++) {   // the server may still be building the index
      r = await call('/api/catalog/search?q=' + encodeURIComponent('חלב') + '&limit=8', { token: E.token });
      prods = (r.j.items || []).filter(x => !x.generic); if (!prods.length) await sleep(250);
    }
    ok(prods.length > 0 && prods.every(x => x.name && typeof x.brand === 'string' && x.cat), 'search "חלב" returns supermarket products (' + prods.slice(0, 3).map(x => x.name + '/' + x.brand).join(', ') + ')');
    r = await call('/api/catalog/search?q=' + encodeURIComponent('במבה') + '&limit=8', { token: E.token });
    ok(r.j.items.some(x => !x.generic && x.brand), 'search "במבה" returns branded products');
    console.log('#7 catalog reload does not block the event loop');
    const t = new Date(); fs.utimesSync(CF, t, t);   // same content, new mtime → full reload of ~30k products
    await sleep(1100);                               // past the 1 s stat throttle; the search below starts the reload
    call('/api/catalog/search?q=' + encodeURIComponent('חלב'), { token: E.token });
    const lat = []; const until = Date.now() + 2500;
    while (Date.now() < until) { const t1 = Date.now(); await call('/api/me', { token: E.token }); lat.push(Date.now() - t1); await sleep(15); }
    const worst = Math.max(...lat);
    ok(worst < 250, 'worst /api/me latency during the reload: ' + worst + 'ms (' + lat.length + ' requests)');
    r = await call('/api/catalog/search?q=' + encodeURIComponent('חלב') + '&limit=8', { token: E.token });
    ok(r.j.items.some(x => !x.generic), 'products still served during/after the reload');
  } else console.log('  (CATALOG_FILE is not a copy of the real catalog — real-catalog assertions skipped)');
  if (CF) {
    fs.writeFileSync(CF, JSON.stringify({ products: [
      { name: 'שוקולד חלב פרה', brand: 'עלית', cat: 'snacks_sweets', popularity: 990 },
      { name: 'חלב טרי 3% 1 ליטר', brand: 'תנובה', cat: 'dairy_eggs', popularity: 500 },
      { name: 'חלב טרי 1% 1 ליטר', brand: 'טרה', cat: 'מוצרי חלב', popularity: 300 },
      { name: 'חלבה וניל', brand: 'אחווה', popularity: 5 },
      { name: 'קטשופ', brand: 'אסם', cat: 'sauces_spices', pop: 50 },
      { n: 'נוגט קרם לוז', b: 'שטראוס', c: 'breakfast_spreads', p: 40 },
      { title: 'נוגטין פריך', manufacturer: 'מאסטר שף', category: 'snacks_sweets', count: 2 },
      { name: { toString: 1 } }, { n: ['x'] }, 'junk', 7,
      { name: '' }, null
    ] }));
    // reload is async: poll until the new index is live
    for (let i = 0; i < 40; i++) {
      r = await call('/api/catalog/search?q=' + encodeURIComponent('קטשופ'), { token: E.token });
      if (r.j.items.some(x => x.name === 'קטשופ' && !x.generic)) break; await sleep(150);
    }
    r = await call('/api/catalog/search?q=' + encodeURIComponent('נוגט') + '&limit=8', { token: E.token });
    const nug = r.j.items.filter(x => !x.generic);
    ok(nug.some(x => x.name === 'נוגט קרם לוז' && x.brand === 'שטראוס' && x.cat === 'breakfast_spreads') && nug.some(x => x.name === 'נוגטין פריך' && x.brand === 'מאסטר שף' && x.cat === 'snacks_sweets'), 'short keys n/b/c/p and title/manufacturer/category are both read');
    const tq = Date.now();
    r = await call('/api/catalog/search?q=' + encodeURIComponent('חלב') + '&limit=8', { token: E.token });
    const dt = Date.now() - tq, its = r.j.items, prods = its.filter(x => !x.generic);
    ok(r.s === 200 && prods.length === 4, 'catalog products found (' + prods.map(x => x.name).join(', ') + ')');
    ok(its.findIndex(x => !x.generic) >= its.filter(x => x.generic).length, 'generic terms come before products');
    ok(prods[0].name.startsWith('חלב טרי 3%') && prods[0].cat === 'dairy_eggs' && prods[0].catName === 'מוצרי חלב וביצים' && prods[0].emoji === '🥛' && prods[0].brand === 'תנובה', 'prefix match + popularity ranks first, with cat/catName/emoji');
    ok(prods.find(x => x.brand === 'טרה').cat === 'dairy_eggs', 'Hebrew category name in catalog → key');
    ok(prods.findIndex(x => x.name === 'שוקולד חלב פרה') > prods.findIndex(x => x.brand === 'טרה'), 'name-prefix match beats a more popular mid-name match');
    r = await call('/api/catalog/search?q=' + encodeURIComponent('אסם') + '&limit=3', { token: E.token });
    ok(r.j.items.some(x => x.name === 'קטשופ' && x.cat === 'sauces_spices'), 'brand search');
    r = await call('/api/catalog/search?q=' + encodeURIComponent('חלב טר') + '&limit=2', { token: E.token });
    ok(r.j.items.length <= 2 && r.j.items.some(x => x.name.startsWith('חלב טרי')), 'multi-word prefix query + limit');
    r = await call('/api/catalog/search?q=' + encodeURIComponent('זזזזז'), { token: E.token }); ok(r.j.items.length === 0, 'no match → empty');
    ok(dt < 200, 'search responds fast (' + dt + 'ms round trip)');
  } else console.log('  (CATALOG_FILE not set — catalog product assertions skipped)');

  console.log('v3 legacy client on the v3 server');
  const wl3 = await sock(E.token, E.listId, true);
  const ls3 = wl3.msgs[0].state;
  m = await send(wl3, { type: 'addItem', catName: 'נלווים', name: 'סוללות' });
  ok(catOf(m.state, 'סוללות') && catOf(m.state, 'סוללות').key === 'other', 'legacy addItem with נלווים lands in the other aisle');
  const lci = m.state.findIndex(x => x.items.some(i => !i.done)), lit = m.state[lci].items.findIndex(i => !i.done);
  m = await send(wl3, { type: 'toggle', catIndex: lci, itemIndex: lit, done: true });
  ok(m.state[lci].items[lit].done === true && typeof m.state[lci].items[lit].doneAt === 'number', 'legacy index toggle works and stamps doneAt');
  m = await send(wl3, { type: 'addItem', catIndex: lci, name: 'פריט ישן' });
  ok(m.state[lci].items.some(i => i.name === 'פריט ישן'), 'legacy addItem by catIndex');
  m = await send(wl3, { type: 'addPasted', items: [{ cat: 'מוצרי חלב', name: 'לבן' }] });
  ok(catOf(m.state, 'לבן').key === 'dairy_eggs' && ls3.length > 0, 'legacy addPasted with old category name → same aisle');
  wl3.close(); we.close();

  // ================= QA regressions (server findings 1–15) =================
  const net = require('net'), httpMod = require('http');
  const WSB = B.replace('http', 'ws'), BU = new URL(B);
  const alive = async () => { try { const x = await fetch(B + '/'); return x.status === 200; } catch (err) { return false; } };
  const rawWs = (url) => new Promise((res) => {
    const w = new WS(url); w.msgs = [];
    w.on('message', d => { try { w.msgs.push(JSON.parse(d)); } catch (err) { /* */ } });
    w.on('error', () => {}); w.on('close', (code) => { w.closedWith = code; });
    w.on('open', () => res(w)); setTimeout(() => res(w), 1500);
  });
  const rawHttp = (method, p, body) => new Promise((res) => {
    const rq = httpMod.request({ host: BU.hostname, port: BU.port, method, path: p, headers: body != null ? { 'Content-Type': 'application/json' } : {} }, (rs) => { rs.resume(); rs.on('end', () => res(rs.statusCode)); });
    rq.on('error', () => res(0)); if (body != null) rq.write(body); rq.end();
  });

  console.log('#12 malformed frames before auth never crash the server');
  let w0 = await rawWs(WSB + '/ws');
  w0.send('x'.repeat(300 * 1024)); await sleep(300);
  ok(await alive() && w0.closedWith === 1009, 'oversized pre-auth frame → that socket closed (1009), server alive');
  w0 = await rawWs(WSB + '/ws');
  w0.send(Buffer.from([0xc3, 0x28]), { binary: false }); await sleep(300);
  ok(await alive() && w0.closedWith === 1007, 'invalid UTF-8 text frame pre-auth → closed (1007), server alive');
  await new Promise((res) => {
    const so = net.connect(+BU.port, BU.hostname, () => {
      so.write('GET /ws HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\nSec-WebSocket-Version: 13\r\n\r\n');
      setTimeout(() => { so.write(Buffer.from([0x81, 0x02, 0x68, 0x69])); setTimeout(() => { so.destroy(); res(); }, 300); }, 150);
    });
    so.on('error', () => res());
  });
  ok(await alive(), 'unmasked client frame pre-auth → server alive');
  w0 = await rawWs(WSB + '/?session=' + 'x'.repeat(5000)); await sleep(200);
  ok(await alive() && w0.closedWith === 4001, 'huge legacy session token → 4001, server alive');
  ok([await rawHttp('GET', '//'), await rawHttp('GET', '//x/..'), await rawHttp('GET', '/api/me?list=%')].every(c => c >= 200) && await alive(), 'odd request paths answered, server alive');
  w0 = await rawWs(WSB + '//'); await sleep(200); ok(await alive(), 'odd WS upgrade path, server alive');

  console.log('#13 prototype-named ids (lists, invites, tokens)');
  const F = (await call('/api/auth', { method: 'POST', body: { phone: P(10), name: 'וו טסט', gender: 'm' } })).j;
  for (const bad of ['__proto__', 'constructor', 'toString', 'hasOwnProperty', 'valueOf']) {
    const got = [];
    r = await call('/api/auth', { method: 'POST', body: { phone: P(10), list: bad } }); got.push(r.s === 200 && r.j.listId === F.listId);
    r = await call('/api/me?list=' + bad, { token: F.token }); got.push(r.s === 200 && r.j.listId === F.listId);
    r = await call('/api/join', { method: 'POST', token: F.token, body: { listId: bad } }); got.push(r.s === 404);
    r = await call('/api/members?list=' + bad, { token: F.token }); got.push(r.s === 404);
    r = await call('/api/leave', { method: 'POST', token: F.token, body: { listId: bad } }); got.push(r.s === 404);
    r = await call('/api/list/delete', { method: 'POST', token: F.token, body: { listId: bad } }); got.push(r.s === 404);
    r = await call('/api/img', { method: 'POST', token: F.token, body: { listId: bad, itemId: 'x' } }); got.push(r.s === 404);
    r = await call('/api/merge', { method: 'POST', token: F.token, body: { listId: F.listId, ownListId: bad } }); got.push(r.s === 404);
    r = await call('/api/merge', { method: 'POST', token: F.token, body: { listId: bad, ownListId: F.listId } }); got.push(r.s === 404);
    r = await call('/api/me', { token: bad }); got.push(r.s === 401);
    const wsb = await sock(F.token, bad); got.push(wsb.msgs[0].listId === F.listId); wsb.close();
    const wleg = await rawWs(WSB + '/?session=' + bad); await sleep(150); got.push(wleg.closedWith === 4001);
    let wrej = null; try { await sock(bad, F.listId); } catch (err) { wrej = err.message; } got.push(/4001/.test(wrej || ''));
    r = await fetch(B + '/l/' + bad); got.push(r.status === 200);
    got.push(await alive());
    ok(got.every(Boolean), `"${bad}" as list id / invite / token: safe 404/401/own list everywhere [${got.map(g => g ? 1 : 0).join('')}]`);
  }

  console.log('#14 object-valued fields');
  const BAD = { toString: 1 };
  r = await call('/api/auth', { method: 'POST', body: { phone: BAD } }); ok(r.s === 400, 'POST /api/auth {phone:{toString:1}} → 400');
  r = await call('/api/auth', { method: 'POST', body: { phone: P(10), name: BAD, list: BAD, gender: BAD } }); ok(r.s === 200 && r.j.listId === F.listId, 'existing user with object name/list → normal login');
  r = await call('/api/auth', { method: 'POST', body: { phone: P(11), name: BAD } }); ok(r.s === 404, 'new user with object name → not created');
  ok([await rawHttp('POST', '/api/auth', 'null'), await rawHttp('POST', '/api/auth', '[1,2]'), await rawHttp('POST', '/api/auth', '"x"'), await rawHttp('POST', '/api/join', 'null')].every(c => c === 400 || c === 401), 'non-object JSON bodies → 400/401');
  r = await call('/api/join', { method: 'POST', token: F.token, body: { listId: BAD } }); ok(r.s === 404, '/api/join {listId:object} → 404');
  r = await call('/api/merge', { method: 'POST', token: F.token, body: { listId: BAD, ownListId: BAD } }); ok(r.s === 404, '/api/merge object ids → 404');
  r = await call('/api/img', { method: 'POST', token: F.token, body: { listId: F.listId, itemId: BAD } }); ok(r.s === 400, '/api/img {itemId:object} → 400');
  r = await call('/api/img', { method: 'POST', token: F.token, body: { listId: F.listId, itemId: [] } }); ok(r.s === 400, '/api/img {itemId:[]} → 400');
  let wrej = null; try { const x = new WS(WSB + '/ws'); await new Promise((res, rej) => { x.on('open', () => x.send(JSON.stringify({ type: 'auth', token: BAD }))); x.on('close', c => rej(new Error('closed ' + c))); x.on('error', () => {}); }); } catch (err) { wrej = err.message; }
  ok(/4001/.test(wrej || '') && await alive(), 'WS auth {token:object} → 4001, server alive');
  const wf = await sock(F.token, BAD); ok(wf.msgs[0].listId === F.listId, 'WS auth {list:object} → own list');
  const wo = await sock(F.token, F.listId);   // observer on the same list
  m = await send(wf, { type: 'addPasted', items: [{ name: 'חלב', catKey: 'dairy_eggs' }, { name: 'גבינה', catKey: 'dairy_eggs' }, { name: 'יוגורט', catKey: 'dairy_eggs' }, { name: 'עגבניה', catKey: 'produce_veg' }, { name: 'מלפפון', catKey: 'produce_veg' }] });
  const seeded = JSON.stringify(m.state);
  await sleep(100); wo.msgs = [];
  const someId = items(m.state)[0].id, someCat = m.state[0].id;
  const badOps = [
    { type: 'addItem', name: BAD }, { type: 'addItem', name: 'x', catName: BAD }, { type: 'addItem', name: 'x', cat: [] },
    { type: 'addItem', name: 'x', catKey: BAD }, { type: 'addItem', name: 'x', manual: 'yes' }, { type: 'addItem', name: 'x', qty: BAD },
    { type: 'setQty', itemId: someId, qty: BAD }, { type: 'setQty', itemId: BAD, qty: '2' }, { type: 'addPasted', items: [{ name: BAD }] },
    { type: 'addPasted', items: BAD }, { type: 'addPasted', items: [{ name: 'x', manual: 1 }] }, { type: 'addCat', name: BAD },
    { type: 'renameCat', catId: BAD, name: 'x' }, { type: 'renameCat', catId: someCat, name: BAD }, { type: 'moveItem', itemId: BAD, catKey: 'home' },
    { type: 'toggle', itemId: {}, done: true }, { type: 'toggle', itemId: someId, done: 'yes' }, { type: 'deleteCat', catId: [] },
    { type: 'setImg', itemId: someId, img: BAD },
  ];
  let allErr = true;
  for (const op of badOps) {
    se = next(wf, 'error'); s2 = wait(wf, x => x.type === 'state', 400);
    wf.send(JSON.stringify(op)); e = await se;
    if (!(e && e.error === 'bad_input' && e.op === op.type) || await s2) { allErr = false; console.log('    bad op not rejected:', JSON.stringify(op), JSON.stringify(e)); }
  }
  ok(allErr, `${badOps.length} object/array/wrong-type payloads → {type:'error', error:'bad_input'} to the sender, no state change`);
  wf.send(JSON.stringify({ type: BAD })); wf.send(JSON.stringify({ type: 'nope' })); wf.send('[1]'); wf.send('null'); await sleep(200);
  ok(await alive(), 'unknown/object op types ignored');

  console.log('#2/#15 legacy catIndex/itemIndex are strictly checked');
  const idxOps = [
    { type: 'setQty', catIndex: '__proto__', itemIndex: 0, qty: '2' }, { type: 'deleteItem', catIndex: 'constructor', itemIndex: 0 },
    { type: 'toggle', catIndex: '__proto__', itemIndex: 'length', done: true }, { type: 'toggle', catIndex: 'length', itemIndex: 0, done: true },
    { type: 'toggle', catIndex: 0, itemIndex: '__proto__', done: true }, { type: 'moveItem', catIndex: 0, itemIndex: '__proto__', catKey: 'meat' },
    { type: 'deleteItem', catIndex: 0, itemIndex: '__proto__' }, { type: 'toggle', catIndex: -1, itemIndex: 0, done: true },
    { type: 'toggle', catIndex: 0.5, itemIndex: 0, done: true }, { type: 'toggle', catIndex: '0', itemIndex: '0', done: true },
    { type: 'deleteItem', catIndex: 0, itemIndex: 1e300 }, { type: 'addItem', catIndex: '__proto__', name: 'x' },
  ];
  allErr = true;
  for (const op of idxOps) {
    se = next(wf, 'error'); s2 = wait(wf, x => x.type === 'state', 400);
    wf.send(JSON.stringify(op)); e = await se;
    if (!(e && e.error === 'bad_input') || await s2) { allErr = false; console.log('    index op not rejected:', JSON.stringify(op), JSON.stringify(e)); }
  }
  ok(allErr, `${idxOps.length} non-integer/negative/prototype indexes → bad_input, no change`);
  for (const op of [{ type: 'toggle', catIndex: 999, itemIndex: 0, done: true }, { type: 'deleteItem', catIndex: 0, itemIndex: 999 }, { type: 'moveItem', catIndex: 0, itemIndex: 999, catKey: 'meat' }]) {
    se = next(wf, 'error'); wf.send(JSON.stringify(op)); e = await se;
    ok(e && e.error === 'not_found', 'out-of-range index → not_found: ' + JSON.stringify(op));
  }
  se = next(wf, 'error'); s2 = wait(wf, x => x.type === 'state', 400);
  wf.send(JSON.stringify({ type: 'moveItem', itemId: someId, catId: 'no-such-cat' })); e = await se;
  ok(e && e.error === 'cat_not_found' && !(await s2), 'moveItem to an unknown catId → cat_not_found (not a silent no-op)');
  // the same hostile payloads from a legacy page: no reply (old page can't handle it), no crash, no change
  const wlx = await sock(F.token, F.listId, true);
  for (const op of idxOps) wlx.send(JSON.stringify(op));
  wlx.send(JSON.stringify({ type: 'addItem', name: BAD })); await sleep(400);
  ok(await alive() && !wlx.msgs.some(x => x.type === 'error'), 'legacy socket: hostile ops ignored silently');
  r = await sock(F.token, F.listId);
  ok(JSON.stringify(r.msgs[0].state) === seeded, 'list unchanged after every rejected op (no lost item, no [] junk row)');
  ok(items(r.msgs[0].state).every(i => i && !Array.isArray(i) && typeof i.id === 'string'), 'no junk rows');
  r.close(); wlx.close();
  ok(!wo.msgs.some(x => x.type === 'error') && !wo.msgs.some(x => x.type === 'state'), 'errors went to the sender only; the observer saw nothing');
  m = await send(wf, { type: 'toggle', catIndex: 0, itemIndex: 0, done: true });
  ok(m.state[0].items[0].done === true, 'a valid legacy index op still works');
  m = await send(wf, { type: 'toggle', catIndex: 0, itemIndex: 0, done: false });

  console.log('#6 a legacy page\'s in-flight index op is not shifted by a new aisle');
  const wl6 = await sock(F.token, F.listId, true);
  const lview = wl6.msgs[0].state, target00 = lview[0].items[0], target10 = lview[1].items[0];
  s2 = wait(wf, x => x.type === 'state' && x.toggler);
  wf.send(JSON.stringify({ type: 'addItem', catKey: 'bakery', name: 'לחם' }));
  wl6.send(JSON.stringify({ type: 'toggle', catIndex: 0, itemIndex: 0, done: true }));   // computed from its (now stale) view
  m = await s2;
  ok(m && itemOf(m.state, target00.name).done === true && !itemOf(m.state, 'לחם').done, 'toggle [0][0] hit ' + target00.name + ', not the new לחם');
  s2 = wait(wf, x => x.type === 'undoable');
  wf.send(JSON.stringify({ type: 'addItem', catKey: 'meat', name: 'שניצל' }));
  wl6.send(JSON.stringify({ type: 'deleteItem', catIndex: 1, itemIndex: 0 }));
  await sleep(400); m = wf.msgs.filter(x => x.type === 'state').pop() || (await sock(F.token, F.listId)).msgs[0];
  r = await sock(F.token, F.listId); const st6 = r.msgs[0].state; r.close();
  ok(!items(st6).some(i => i.id === target10.id) && itemOf(st6, 'שניצל') && itemOf(st6, 'לחם'), 'delete [1][0] removed ' + target10.name + ', the new items survive');
  wl6.close();
  m = await send(wf, { type: 'toggle', itemId: target00.id, done: false });

  console.log('#4 renameCat keeps aisle keys');
  const vegF = m.state.find(x => x.key === 'produce_veg');
  m = await send(wf, { type: 'renameCat', catId: vegF.id, name: 'ירקות מהשוק' });
  ok(m.state.find(x => x.id === vegF.id).key === 'produce_veg', 'renamed taxonomy aisle keeps its key');
  m = await send(wf, { type: 'addItem', name: 'פלפל', catKey: 'produce_veg' });
  m = await send(wf, { type: 'addItem', name: 'כרובית' });
  ok(catOf(m.state, 'פלפל').id === vegF.id && catOf(m.state, 'כרובית').id === vegF.id && m.state.filter(x => x.key === 'produce_veg').length === 1, 'adds by catKey and by classification land in the renamed aisle; no duplicate ירקות');
  m = await send(wf, { type: 'addItem', name: 'עגבניות', catName: 'ירקות' });
  ok(catOf(m.state, 'עגבניות').id === vegF.id, 'catName of the canonical aisle name finds the renamed aisle');
  const dairyF = m.state.find(x => x.key === 'dairy_eggs');
  m = await send(wf, { type: 'renameCat', catId: dairyF.id, name: 'חלבי של הבית' });
  m = await send(wf, { type: 'addItem', name: 'ביצים' });
  ok(catOf(m.state, 'ביצים').id === dairyF.id && m.state.filter(x => x.key === 'dairy_eggs').length === 1, 'no duplicate dairy aisle after renaming it');
  se = next(wf, 'error'); wf.send(JSON.stringify({ type: 'renameCat', catId: vegF.id, name: 'מוצרי חלב' })); e = await se;
  ok(e && e.error === 'aisle_exists', 'renaming an aisle to another existing aisle\'s alias → refused');
  m = await send(wf, { type: 'addCat', name: 'מיוחדים' });
  const custom2 = m.state.find(x => x.name === 'מיוחדים');
  se = next(wf, 'error'); wf.send(JSON.stringify({ type: 'renameCat', catId: custom2.id, name: 'מוצרי חלב' })); e = await se;
  ok(e && e.error === 'aisle_exists', 'renaming a custom category to an existing aisle\'s alias → refused (#4 case 3)');
  se = next(wf, 'error'); wf.send(JSON.stringify({ type: 'renameCat', catId: custom2.id, name: 'חלבי של הבית' })); e = await se;
  ok(e && e.error === 'name_taken', 'duplicate name → name_taken');
  m = await send(wf, { type: 'renameCat', catId: custom2.id, name: 'מיוחדים 2' });
  ok(!m.state.find(x => x.id === custom2.id).key, 'custom category renamed to a free name stays custom');

  console.log('#5/#10 recategorize: custom categories and manual choices are never touched');
  m = await send(wf, { type: 'addCat', name: 'לפיקניק' });
  const picnic = m.state.find(x => x.name === 'לפיקניק');
  m = await send(wf, { type: 'addItem', catId: picnic.id, name: 'מלפפון חמוץ' });
  m = await send(wf, { type: 'addItem', name: 'מטליות', catKey: 'home', manual: true });
  ok(itemOf(m.state, 'מטליות').manual === true, 'addItem manual:true stores item.manual');
  m = await send(wf, { type: 'addItem', name: 'ספוג', catKey: 'home' });
  ok(!('manual' in itemOf(m.state, 'ספוג')), 'addItem without manual stores no flag');
  m = await send(wf, { type: 'addPasted', items: [{ name: 'אבקת כביסה', catKey: 'home', manual: true }, { name: 'חלב עמיד', catKey: 'home' }] });
  ok(itemOf(m.state, 'אבקת כביסה').manual === true && !itemOf(m.state, 'חלב עמיד').manual, 'addPasted honours per-item manual');
  const nBefore = items(m.state).length;
  s2 = next(wf, 'undoable'); s3 = wait(wf, x => x.type === 'state'); const ack = wait(wf, x => x.type === 'recategorized');
  wf.send(JSON.stringify({ type: 'recategorize' }));
  ok(!!(await s2), 'recategorize with something to move → undoable'); m = await s3; const a1 = await ack;
  ok(a1 && a1.changed === true && a1.moved >= 2, 'recategorized ack (moved ' + (a1 && a1.moved) + ')');
  ok(items(m.state).length === nBefore, 'no item lost');
  ok(m.state.some(x => x.id === picnic.id) && catOf(m.state, 'מלפפון חמוץ').id === picnic.id, '#5 custom category and its item survive');
  ok(catOf(m.state, 'מטליות').key === 'home' && catOf(m.state, 'אבקת כביסה').key === 'home', '#10 items added with manual:true stay in the aisle the user picked');
  ok(catOf(m.state, 'ספוג').key === CAT.classify('ספוג').id && catOf(m.state, 'חלב עמיד').key === 'dairy_eggs', 'non-manual items do move');
  ok(m.state.find(x => x.id === vegF.id).name === 'ירקות מהשוק' && m.state.find(x => x.key === 'dairy_eggs').name === 'חלבי של הבית', '#4 recategorize keeps the user\'s own aisle names');
  ok(m.state.filter(x => x.key === 'produce_veg').length === 1 && catOf(m.state, 'כרובית').id === vegF.id, '#4 renamed aisle not deleted or duplicated by recategorize');

  console.log('#8 a recategorize that changes nothing does not cancel another member\'s undo');
  const G = (await call('/api/auth', { method: 'POST', body: { phone: P(12), name: 'זין טסט', gender: 'f' } })).j;
  await call('/api/join', { method: 'POST', token: G.token, body: { listId: F.listId } });
  const wg = await sock(G.token, F.listId);
  const eggId = itemOf(wg.msgs[0].state, 'ביצים').id;
  s2 = next(wg, 'undoable'); wg.send(JSON.stringify({ type: 'deleteItem', itemId: eggId })); ok(!!(await s2), 'G deleted ביצים → undoable');
  await sleep(150); wg.msgs = []; wo.msgs = [];
  const ack2 = wait(wf, x => x.type === 'recategorized'); s2 = wait(wf, x => x.type === 'undoable', 600);
  wf.send(JSON.stringify({ type: 'recategorize' }));
  const a2 = await ack2;
  ok(a2 && a2.changed === false && a2.moved === 0 && !(await s2), 'no-op recategorize → ack changed:false, no undoable');
  ok(!wg.msgs.some(x => x.type === 'state') && !wo.msgs.some(x => x.type === 'state'), 'no broadcast to the other members');
  s2 = next(wg, 'state'); wg.send(JSON.stringify({ type: 'undo' })); m = await s2;
  ok(m && itemOf(m.state, 'ביצים'), 'G\'s undo still works after the no-op recategorize');
  [wf, wo, wg].forEach(w => w.close());

  console.log('v3 static assets');
  r = await fetch(B + '/js/categories.js'); ok(r.status === 200 && /javascript/.test(r.headers.get('content-type')), '/js/categories.js served');
  r = await fetch(B + '/js/..%2fserver.js'); ok(r.status === 404, 'no path traversal in /js/');

  console.log('#11/#2 migration of a v1 db (separate server instance on a temp data dir)');
  {
    const os = require('os'), { spawn } = require('child_process');
    const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'shop-mig-'));
    const png1mb = 'data:image/png;base64,' + Buffer.alloc(1024 * 1024, 7).toString('base64');
    const gif = 'data:image/gif;base64,' + Buffer.from('GIF89a\x01\x00\x01\x00\x00\x00\x00;').toString('base64');
    const tok = 'ab'.repeat(16), ph = '0500000001';
    fs.writeFileSync(path.join(tmp, 'db.json'), JSON.stringify({
      users: { [ph]: { phone: ph, name: 'ותיק', lists: ['l1'], memberLists: [] } }, sessions: { [tok]: ph },
      lists: { l1: { id: 'l1', owner: ph, members: [ph], items: [
        { name: 'מוצרי חלב', items: [{ name: 'חלב' }, [], null, 'junk', { name: 'יוגורט', img: gif }] },
        { name: 'מוצרי חלב וביצים', items: [{ name: 'גבינה' }] },
        { name: 'ירקות', items: [{ name: 'אפונה', img: png1mb }] },
        [], null, 'x'] } } }));
    const port2 = 41000 + Math.floor(Math.random() * 8000), B2 = `http://${BU.hostname}:${port2}`;
    const child = spawn(process.execPath, [path.join(__dirname, '..', 'server', 'server.js')], {
      env: Object.assign({}, process.env, { PORT: String(port2), DATA_DIR: tmp, WEB_DIR: path.join(__dirname, '..', 'web'), CATALOG_FILE: path.join(tmp, 'none.json') }),
      stdio: ['ignore', 'pipe', 'pipe'] });
    const killChild = () => { try { child.kill(); } catch (err) { /* */ } };
    process.on('exit', killChild);
    let log = ''; child.stdout.on('data', d => log += d); child.stderr.on('data', d => log += d);
    for (let i = 0; i < 50 && !/listening/.test(log); i++) await sleep(100);
    if (!/listening/.test(log)) console.log('    migration server did not start: ' + log);
    try {
      const mdb = JSON.parse(fs.readFileSync(path.join(tmp, 'db.json'), 'utf8'));
      const cats = mdb.lists.l1.items;
      ok(cats.length === 3 && cats.every(c => c && !Array.isArray(c) && typeof c === 'object'), 'junk categories dropped (' + cats.length + ' left)');
      ok(cats[0].items.map(i => i.name).join(',') === 'חלב,יוגורט', 'junk item rows ([], null, strings) dropped, real items kept');
      const yog = cats[0].items[1], pea = cats[2].items[0];
      ok(/^\/img\/[a-f0-9]{32}\.gif$/.test(yog.img), 'legacy GIF image kept: ' + yog.img);
      ok(/^\/img\/[a-f0-9]{32}\.png$/.test(pea.img), 'legacy 1 MB PNG kept: ' + pea.img);
      const gr = await fetch(B2 + yog.img); ok(gr.status === 200 && gr.headers.get('content-type') === 'image/gif', 'GIF served as image/gif');
      const wm = await sock(tok, 'l1', false, B2);
      const dupId = wm.msgs[0].state.find(c => c.name === 'מוצרי חלב וביצים').id;
      const sr = next(wm, 'state'); wm.send(JSON.stringify({ type: 'renameCat', catId: dupId, name: 'חלב ועוד' }));
      const mr = await sr;
      ok(mr && mr.state.find(c => c.id === dupId).name === 'חלב ועוד' && mr.state.find(c => c.id === dupId).key === 'dairy_eggs', 'a legacy duplicate-key category can still be renamed (keeps its key, no aisle_exists lock-out)');
      const sm = next(wm, 'state'); wm.send(JSON.stringify({ type: 'recategorize' })); const mm = await sm;
      const dairyCats = mm && mm.state.filter(c => c.key === 'dairy_eggs');
      ok(dairyCats && dairyCats.length === 1 && dairyCats[0].name === 'מוצרי חלב וביצים' && dairyCats[0].items.map(i => i.name).sort().join(',') === ['חלב', 'יוגורט', 'גבינה'].sort().join(','), 'legacy alias categories merged by recategorize into the canonical aisle');
      wm.close();
      ok(!/\[(ws-handler-error|http-handler-error|uncaught-exception|unhandled-rejection|ws-connect-error)\]/.test(log), 'migration server logged no handler errors');
    } finally { killChild(); await sleep(200); try { fs.rmSync(tmp, { recursive: true, force: true }); } catch (err) { /* */ } }
  }

  // ================= prices: proxy to eifo-zol (child servers against an in-process fake price API) =================
  console.log('prices: eifo-zol proxy, product links');
  {
    const os = require('os'), { spawn } = require('child_process');
    const B1 = '7290000000001', B2 = '7290000000002', B3 = '7290000000003', INT = 'int:7290058140886:123';
    const STORES = Array.from({ length: 12 }, (_, i) => ({ id: 100 + i, chain_id: i < 6 ? 2 : 4, chain_name: i === 11 ? 'זול-11' : (i < 6 ? 'רמי לוי' : 'שופרסל'),
      store_code: String(i), name: 'סניף ' + i, city: 'ירושלים', address: 'רחוב ' + i, channel: 'store', lat: 31.78, lon: 35.22, distance_km: +(i * 0.7).toFixed(2) }));
    const BASEP = { [B1]: 6.2, [B2]: 4.5, [B3]: 2, [INT]: 9.9 };
    const priceAt = (bc, i) => (bc === B2 && i === 11 ? 1.1 : bc === B2 && i === 0 ? null : BASEP[bc] == null ? null : BASEP[bc] * (1 + i * 0.05));
    // free-text items the fake API knows: per store index → the product it would sell, or null (missing there)
    const QMATCH = {
      'לחם': (i) => (i < 6 ? { barcode: 'int:7290058140886:777', name: 'לחם אחיד פרוס', price: 7 + i * 0.1, match: 'exact' }
        : { barcode: 'int:7290027600007:888', name: 'לחם כפרי', price: 8 + i * 0.1, match: 'similar' }),
      'חלב': (i) => (i === 3 ? { barcode: B2, name: 'חלב 1% 1 ליטר', price: 5.5, match: 'similar' } : null),
      'חלב טרי': (i) => ({ barcode: B1, name: 'חלב 3% 1 ליטר', price: 0.5 + i * 0.01, match: i === 0 ? 'exact' : 'similar' }),   // B1 is also a linked product
      // the quantities / ranking fixture: a drugstore (store 11) sells only ביסלי, store 2 lacks שמנת מתוקה
      'ביסלי': (i) => ({ barcode: 'int:7290058140886:901', name: 'ביסלי גריל 70 גרם', price: i === 11 ? 1 : 4.5, match: 'exact' }),
      'פסטה': (i) => (i === 11 ? null : { barcode: 'int:7290058140886:902', name: 'פסטה 500 גרם', price: 5 + i * 0.2, match: 'exact' }),
      'שמנת מתוקה': (i) => (i === 11 || i === 2 ? null : { barcode: 'int:7290058140886:903', name: 'שמנת מתוקה 250 מ"ל', price: 6.9, match: 'exact' }),
      'טונה': (i) => (i === 11 ? null : { barcode: 'int:7290058140886:904', name: 'טונה בשמן', price: 20 + i, match: 'exact' }),
      'ביצים L 12': (i) => (i === 11 ? null : { barcode: 'int:7290058140886:905', name: 'ביצים L 12 יח', price: 14.5, match: 'exact' }),
      'לחם פרוס': (i) => (i === 11 ? null : { barcode: 'int:7290058140886:906', name: 'לחם אחיד פרוס 750 גרם', price: 8.3, match: 'exact' }),
      'מלפפונים': (i) => (i === 11 ? null : { barcode: 'int:7290058140886:907', name: 'מלפפון', price: 5.9, match: 'similar' }),
      "קוטג' 5%": (i) => (i === 11 ? null : { barcode: 'int:7290058140886:908', name: "קוטג' 5% 250 גרם", price: 6.6, match: 'exact' }),
      'נייר טואלט 32 גלילים': (i) => (i === 11 ? null : { barcode: 'int:7290058140886:909', name: 'נייר טואלט 32 גלילים', price: 33.9, match: 'similar' }),
      'מטליות': (i) => (i === 11 ? null : { barcode: 'int:7290058140886:910', name: 'מטליות לחות 50', price: 9.9, match: 'exact' }),
      'קפה': (i) => (i === 11 ? null : { barcode: 'int:7290058140886:911', name: 'קפה טורקי 100 גרם', price: 10.9, match: 'exact' }),
      // a weighed product (per kg): grams → kg, pieces → 0.2 kg each; store 3 lacks it
      'פלפל אדום': (i) => (i === 3 ? null : { barcode: 'int:7290058140886:912', name: 'פלפל אדום', price: 6, match: 'exact', weighted: true }),
    };
    const fake = { mode: 'ok', health: 'ok', reqs: [], units: false, inRange: null, noBranches: false };
    const fakeSrv = httpMod.createServer((rq, rs) => {
      let d = ''; rq.on('data', c => { d += c; });
      rq.on('end', () => {
        const u = new URL(rq.url, 'http://x');
        let jb = null; try { jb = d ? JSON.parse(d) : null; } catch (err) { jb = 'unparsable'; }
        fake.reqs.push({ method: rq.method, path: u.pathname, q: Object.fromEntries(u.searchParams), body: jb });
        const send = (o) => { rs.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' }); rs.end(JSON.stringify(o)); };
        if (u.pathname === '/v1/health') {                                   // independent of fake.mode
          fake.healthHits = (fake.healthHits || 0) + 1;
          if (fake.health === 'hang') return;
          if (fake.health === 'down') { rs.writeHead(503); rs.end('{"detail":"db down"}'); return; }
          if (fake.health === 'badjson') { rs.writeHead(200, { 'Content-Type': 'application/json' }); rs.end('{"status":'); return; }
          return send({ status: fake.health === 'degraded' ? 'degraded' : 'ok', db: true, last_ingest_at: fake.health === 'empty' ? null : '2026-11-29T23:51:53Z' });
        }
        if (fake.mode === 'hang') return;                                    // never answers
        if (fake.mode === '500') { rs.writeHead(500); rs.end('boom'); return; }
        if (fake.mode === 'badjson') { rs.writeHead(200, { 'Content-Type': 'application/json' }); rs.end('{"stores": ['); return; }
        if (fake.mode === 'shape') return send({ nope: 1 });
        if (fake.mode === 'noq' && u.pathname === '/v1/basket' && jb && Array.isArray(jb.items) && jb.items.some(x => x.q != null)) {
          rs.writeHead(422, { 'Content-Type': 'application/json' }); rs.end('{"detail":[{"msg":"Field required","loc":["body","items",0,"barcode"]}]}'); return;   // an API older than {q}
        }
        if (u.pathname === '/v1/stores') return send(fake.noBranches ? [] : [STORES[0]]);   // the stores in range (limit 1)
        if (fake.mode === 'empty' && u.pathname === '/v1/basket') return send({ stores: [], items_count: jb.items.length });   // an older API: no stores_in_range
        if (fake.mode === 'many' && u.pathname === '/v1/basket') {
          // the API's top 20 stores: none has 'לק 413'; asked for it alone, two other stores have it
          const rare = (x) => x.q === 'לק 413';
          if (jb.items.every(rare)) return send({ items_count: jb.items.length, stores: [900, 901].map((id, k) => ({ store: Object.assign({}, STORES[0], { id, chain_name: 'פארם-' + k }), total: (12.9 + k).toFixed(2),
            available_count: 1, missing: [], penalty: '25.00', score: (12.9 + k).toFixed(2), lines: [{ barcode: '7290000000099', name_he: 'לק', qty: '1', unit_price: (12.9 + k).toFixed(2), line_total: (12.9 + k).toFixed(2), promo_applied: null, query: 'לק 413', match: 'exact' }] })) });
          const stores = Array.from({ length: 20 }, (_, i) => {
            const lines = jb.items.filter(x => !rare(x)).map(x => ({ barcode: '72900000001' + String(i).padStart(2, '0'), name_he: 'מוצר', qty: x.qty, unit_price: (5 + i).toFixed(2), line_total: (5 + i).toFixed(2), promo_applied: null, query: x.q, match: 'exact' }));
            const total = lines.reduce((a, l) => a + parseFloat(l.line_total), 0).toFixed(2);
            return { store: Object.assign({}, STORES[0], { id: 300 + i, distance_km: i }), total, available_count: lines.length, missing: jb.items.filter(rare).map(x => x.q), penalty: '25.00', score: total, lines };
          });
          return send({ items_count: jb.items.length, stores });
        }
        if (fake.mode === 'mixed' && u.pathname === '/v1/basket') {
          // upstream order (score), shuffled on purpose: partial baskets with low totals, ties on total, an empty branch
          const S = (id, total, missing, score, dist, avail) => ({ store: Object.assign({}, STORES[0], { id, name: 'סניף ' + id, distance_km: dist }),
            total, available_count: avail == null ? 2 : avail, missing, penalty: '25.00', score, lines: [] });
          const s202 = S(202, '28.00', [], '28.00', 3);
          s202.lines = [B1, B2, B3].map((b, k) => ({ barcode: b, name_he: 'מוצר ' + b, qty: '1', unit_price: ['10.00', '8.00', '10.00'][k], line_total: ['10.00', '8.00', '10.00'][k], promo_applied: null }));
          return send({ items_count: 3, stores: [S(201, '5.00', [B1], '30.00', 2), s202, S(203, '22.50', [], '22.50', 4),
            S(204, '3.00', [B1, B2], '53.00', 1), S(205, '0.00', [B1, B2, B3], '75.00', 0.1, 0), S(206, '9.00', [B2], '34.00', 5), S(207, '22.50', [], '22.50', 1)] });
        }
        if (u.pathname === '/v1/openapi.json') {                          // an API that takes a basket item's unit
          if (!fake.units) { rs.writeHead(404); rs.end('{"detail":"Not Found"}'); return; }
          return send({ openapi: '3.1.0', components: { schemas: { BasketItemIn: { properties: { barcode: {}, q: {}, qty: {}, unit: { anyOf: [{ enum: ['g', 'kg', 'ml', 'l', 'unit'], type: 'string' }, { type: 'null' }] } } } } } });
        }
        if (u.pathname === '/v1/chains') return send([{ id: 2, slug: 'RAMI_LEVY', chain_code: '7290058140886', name_he: 'רמי לוי', store_count: 9 }, { id: 4, slug: 'SHUFERSAL', name_he: 'שופרסל', store_count: 40 }, { id: 'x', name_he: 'שבור' }]);
        if (u.pathname === '/v1/cities') return send([{ code: 3000, name_he: 'ירושלים', lat: 31.78, lon: 35.22, store_count: 51 }, { code: 831, name_he: 'ירוחם', lat: 30.98, lon: 34.92, store_count: 1 }]);
        if (u.pathname === '/v1/search' && fake.twins) return send({ total: 4, items: [   // rows that read alike, a cut name
          { barcode: '7290017617695', name_he: 'סטארקיסט פילה טונה', manufacturer: 'תאי', unit_qty: '120', unit_type: 'גרם', min_price: '12.50', max_price: '14.90', store_count: 8, barcode_hint: '7695' },
          { barcode: '7290017617701', name_he: 'סטארקיסט פילה טונה', manufacturer: 'תאי', unit_qty: '120', unit_type: 'גרם', min_price: '12.50', max_price: '14.90', store_count: 8, barcode_hint: '<b>1</b>' },
          { barcode: '7290116519722', name_he: 'גרביי אלגנט לגבר 40-', manufacturer: null, unit_qty: '1', unit_type: 'יחידות', min_price: '10.00', max_price: '20.00', store_count: 5 },
          { barcode: '7290000000004', name_he: 'תפוגן סטיק ציפס 8*1.', manufacturer: null, unit_qty: '1', unit_type: 'יחידות', min_price: '9.90', max_price: '9.90', store_count: 2, barcode_hint: 12 }] });
        if (u.pathname === '/v1/search') return send({ total: 3, items: [
          { barcode: B1, name_he: 'חלב 3% 1 ליטר', manufacturer: 'תנובה', item_type: 1, chain_id: null, unit_qty: '1', unit_type: 'ליטר', min_price: '6.20', max_price: '7.10', store_count: 3 },
          { barcode: 'bad!', name_he: 'שבור', min_price: '1.00' },
          { barcode: INT, name_he: 'עגבניות שרי', manufacturer: '', item_type: 0, chain_id: 2, unit_qty: null, unit_type: null, min_price: null, max_price: null, store_count: 0 }] });
        if (u.pathname === '/v1/basket' && rq.method === 'POST') {
          const stores = STORES.map((st, i) => {
            const lines = [], missing = []; let total = 0;
            for (const it of jb.items) {
              if (it.q != null) {                                            // free text: the store's own product, or missing
                const m = QMATCH[it.q] && QMATCH[it.q](i);
                if (!m) { missing.push(it.q); continue; }
                const n = !m.weighted ? parseFloat(it.qty) : it.unit === 'g' ? parseFloat(it.qty) / 1000 : it.unit === 'unit' ? parseFloat(it.qty) * 0.2 : parseFloat(it.qty);
                const lt = m.price * n; total += lt;
                lines.push(Object.assign({ barcode: m.barcode, name_he: m.name, qty: m.weighted ? String(n) : it.qty, unit_price: m.price.toFixed(2), line_total: lt.toFixed(2), promo_applied: null, query: it.q, match: m.match }, m.weighted ? { is_weighted: true } : {}));
                continue;
              }
              const up = priceAt(it.barcode, i);
              if (up == null) { missing.push(it.barcode); continue; }
              const lt = up * parseFloat(it.qty); total += lt;
              lines.push({ barcode: it.barcode, name_he: 'מוצר ' + it.barcode, qty: it.qty, unit_price: up.toFixed(2), line_total: lt.toFixed(2),
                promo_applied: it.barcode === B1 && i === 1 ? { id: 5, description: '2 ב-10', min_qty: '2', discounted_price: '5.00', club_only: false } : null });
            }
            return { store: st, total: total.toFixed(2), available_count: lines.length, missing, penalty: '25.00', score: (total + 25 * missing.length).toFixed(2), lines };
          }).sort((a, b) => a.score - b.score);
          return send(Object.assign({ stores, items_count: jb.items.length }, fake.inRange != null ? { stores_in_range: fake.inRange } : {}));
        }
        rs.writeHead(404); rs.end('{"detail":"not found"}');
      });
    });
    await new Promise(r => fakeSrv.listen(0, '127.0.0.1', r));
    const FAKE = `http://127.0.0.1:${fakeSrv.address().port}`;
    const kids = [];
    const spawnShop = async (extraEnv, setup) => {
      const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'shop-prices-'));
      if (setup) setup(dir);
      const port = 41000 + Math.floor(Math.random() * 8000), base = `http://${BU.hostname}:${port}`;
      const env = Object.assign({}, process.env, { PORT: String(port), DATA_DIR: dir, WEB_DIR: path.join(__dirname, '..', 'web'), CATALOG_FILE: path.join(dir, 'catalog.json') }, extraEnv);
      if (!extraEnv.EIFOZOL_URL) delete env.EIFOZOL_URL;
      const child = spawn(process.execPath, [path.join(__dirname, '..', 'server', 'server.js')], { env, stdio: ['ignore', 'pipe', 'pipe'] });
      const k = { dir, base, child, log: '' };
      child.stdout.on('data', x => { k.log += x; }); child.stderr.on('data', x => { k.log += x; });
      kids.push(k);
      for (let i = 0; i < 60 && !/listening/.test(k.log); i++) await sleep(100);
      if (!/listening/.test(k.log)) console.log('    child server did not start: ' + k.log);
      await sleep(250);                                                       // its first price-health check (async)
      return k;
    };
    const killKids = () => kids.forEach(k => { try { k.child.kill(); } catch (err) { /* */ } });
    process.on('exit', killKids);
    async function fetchAt(base, p, { method = 'GET', body, token: tk, raw } = {}) {
      const h = {}; if (tk) h.Authorization = 'Bearer ' + tk; if (body != null || raw != null) h['Content-Type'] = 'application/json';
      const r = await fetch(base + p, { method, headers: h, body: raw != null ? raw : body != null ? JSON.stringify(body) : undefined });
      let j = null; try { j = await r.json(); } catch (err) { j = null; }
      return { s: r.status, j };
    }
    const enc = encodeURIComponent;
    try {
      // ---- feature off: no EIFOZOL_URL, no config.json ----
      const off = await spawnShop({});
      let rr = await fetchAt(off.base, '/api/auth', { method: 'POST', body: { phone: P(40), name: 'מחיר כבוי', gender: 'm' } });
      const offTok = rr.j && rr.j.token;
      ok(rr.s === 200 && rr.j.prices === false, 'prices off: /api/auth says prices:false');
      rr = await fetchAt(off.base, '/api/me', { token: offTok }); ok(rr.s === 200 && rr.j.prices === false, 'prices off: /api/me says prices:false');
      const offRes = [await fetchAt(off.base, '/api/prices/search?q=' + enc('חלב'), { token: offTok }), await fetchAt(off.base, '/api/prices/prefs', { token: offTok }),
        await fetchAt(off.base, '/api/prices/basket', { method: 'POST', token: offTok, body: { listId: rr.j.listId } }), await fetchAt(off.base, '/api/prices/chains', { token: offTok })];
      ok(offRes.every(x => x.s === 503 && x.j.error === 'prices_unavailable'), 'prices off: every /api/prices/* → 503 prices_unavailable');
      rr = await fetchAt(off.base, '/api/prices/chains'); ok(rr.s === 401, 'prices endpoints still require auth');

      // ---- env EIFOZOL_URL ----
      const envK = await spawnShop({ EIFOZOL_URL: FAKE + '/' });
      rr = await fetchAt(envK.base, '/api/auth', { method: 'POST', body: { phone: P(41), name: 'סביבה', gender: 'f' } });
      ok(rr.j.prices === true, 'EIFOZOL_URL set → prices:true');
      rr = await fetchAt(envK.base, '/api/prices/chains', { token: rr.j.token });
      ok(rr.s === 200 && rr.j.chains.length === 2 && rr.j.chains[0].id === 2 && rr.j.chains[0].name_he === 'רמי לוי' && fake.reqs.some(x => x.path === '/v1/chains'), 'chains proxied (trailing slash trimmed, malformed chain dropped)');

      // ---- DATA_DIR/config.json (no env), short upstream timeout ----
      const K = await spawnShop({ EIFOZOL_TIMEOUT_MS: '700' }, (dir) => {
        fs.writeFileSync(path.join(dir, 'config.json'), JSON.stringify({ eifozolUrl: FAKE }));
        fs.writeFileSync(path.join(dir, 'catalog.json'), JSON.stringify({ items: [
          { n: 'חלב טרי 3% 1 ליטר', b: 'תנובה', c: 'dairy_eggs', p: 9, code: B1 }, { n: 'חלב טרי 1% 1 ליטר', b: 'טרה', c: 'dairy_eggs', p: 5, code: 'x' }] }));
      });
      const kc = (p, o) => fetchAt(K.base, p, o);
      const U = (await kc('/api/auth', { method: 'POST', body: { phone: P(42), name: 'אמא טסט', gender: 'f' } })).j;
      const U2 = (await kc('/api/auth', { method: 'POST', body: { phone: P(43), name: 'אבא טסט', gender: 'm' } })).j;
      ok(U.prices === true && (await kc('/api/me', { token: U.token })).j.prices === true, 'config.json eifozolUrl → prices:true');

      console.log('prices: location prefs');
      rr = await kc('/api/prices/prefs', { token: U.token });
      ok(rr.s === 200 && JSON.stringify(rr.j.prefs) === JSON.stringify({ city: null, lat: null, lon: null, radius_km: 10, channels: ['store'], club_chains: [] }), 'default prefs');
      const badPrefs = [{ radius_km: 0 }, { radius_km: 51 }, { radius_km: '10' }, { channels: ['x'] }, { channels: [] }, { channels: 'store' }, { club_chains: [1.5] }, { club_chains: ['1'] },
        { club_chains: [0] }, { lat: 31.7 }, { lat: 91, lon: 35 }, { lat: '31', lon: '35' }, { city: { toString: 1 } }, { city: 'א'.repeat(61) }, { lat: null, lon: 35 }];
      const badRes = []; for (const b of badPrefs) badRes.push(await kc('/api/prices/prefs', { method: 'POST', token: U.token, body: b }));
      ok(badRes.every(x => x.s === 400 && x.j.error === 'bad_prefs'), `${badPrefs.length} invalid prefs → 400 bad_prefs [${badRes.map(x => x.s).join(',')}]`);
      ok((await kc('/api/prices/prefs', { token: U.token })).j.prefs.radius_km === 10, 'rejected prefs changed nothing');
      rr = await kc('/api/prices/prefs', { method: 'POST', token: U.token, raw: '{"__proto__":{"radius_km":3,"polluted":1},"constructor":{"x":1},"radius_km":20}' });
      ok(rr.s === 200 && rr.j.prefs.radius_km === 20 && ({}).polluted === undefined && !('polluted' in rr.j.prefs), '__proto__/constructor keys in a prefs body are ignored');
      rr = await kc('/api/prices/prefs', { method: 'POST', token: U.token, body: { lat: 31.7812345, lon: 35.2234567, radius_km: 25, channels: ['store', 'online', 'store'], club_chains: [2, 2, 4] } });
      ok(rr.s === 200 && rr.j.prefs.lat === 31.781 && rr.j.prefs.lon === 35.223 && rr.j.prefs.radius_km === 25 && rr.j.prefs.channels.join() === 'store,online' && rr.j.prefs.club_chains.join() === '2,4', 'valid prefs saved (lat/lon rounded, channels/club deduped)');
      rr = await kc('/api/prices/prefs', { method: 'POST', token: U.token, body: { city: 'ירושלים' } });
      ok(rr.j.prefs.city === 'ירושלים' && rr.j.prefs.lat === null && rr.j.prefs.lon === null, 'choosing a city clears the point');
      rr = await kc('/api/prices/prefs', { method: 'POST', token: U.token, body: { lat: 31.78, lon: 35.22 } });
      ok(rr.j.prefs.city === null && rr.j.prefs.lat === 31.78 && rr.j.prefs.radius_km === 25, 'choosing a point clears the city, keeps the radius');
      const dbK = JSON.parse(fs.readFileSync(path.join(K.dir, 'db.json'), 'utf8'));
      ok(dbK.users[P(42)].pricePrefs && dbK.users[P(42)].pricePrefs.lat === 31.78, 'prefs persisted in db.json users[phone].pricePrefs');

      console.log('prices: search / cities proxy');
      fake.reqs = [];
      rr = await kc('/api/prices/search?q=' + enc('חלב') + '&list=' + U.listId, { token: U.token });
      const sq = fake.reqs.find(x => x.path === '/v1/search');
      ok(rr.s === 200 && rr.j.items.length === 2 && Object.keys(rr.j.items[0]).join() === 'barcode,name_he,manufacturer,unit_qty,unit_type,min_price,max_price,store_count,chain_id', 'search → {items:[barcode,name_he,manufacturer,unit_qty,unit_type,min_price,max_price,store_count,chain_id]}, bad barcode dropped');
      ok(rr.j.items[0].chain_id === null && rr.j.items[1].chain_id === 2 && rr.j.items[1].chain_name === 'רמי לוי' && !('chain_name' in rr.j.items[0]), 'a chain-only product (int:) carries its chain id and name; a global one none');
      ok(rr.j.items[0].min_price === '6.20' && rr.j.items[1].barcode === INT && rr.j.items[1].min_price === null, 'price strings kept, null min_price kept');
      ok(sq && sq.q.q === 'חלב' && sq.q.lat === '31.78' && sq.q.lon === '35.22' && sq.q.radius_km === '25' && sq.q.channels === 'store,online' && !sq.q.city, 'upstream search got the Hebrew q and the user\'s location prefs');
      fake.reqs = [];
      await kc('/api/prices/search?q=' + enc('חלב'), { token: U.token });
      ok(!fake.reqs.length, 'repeated search served from cache');
      rr = await kc('/api/prices/search?q=', { token: U.token }); ok(rr.s === 200 && rr.j.items.length === 0, 'empty search → empty');
      rr = await kc('/api/prices/search?q=' + enc('חלב') + '&list=' + U2.listId, { token: U.token }); ok(rr.s === 403, 'search with a foreign list → 403');
      rr = await kc('/api/prices/search?q=' + enc('חלב') + '&list=nope', { token: U.token }); ok(rr.s === 404, 'search with an unknown list → 404');
      rr = await kc('/api/prices/search?q=' + enc('במבה'), { token: U2.token });
      const sq2 = fake.reqs.filter(x => x.path === '/v1/search').pop();
      ok(rr.s === 200 && sq2 && !sq2.q.lat && !sq2.q.city && sq2.q.channels === 'store', 'search without location prefs: no location sent, default channels');
      rr = await kc('/api/prices/search?q=' + enc('חלב 3% – 1 ליטר\u200f') + '&list=' + U.listId, { token: U.token });
      const sq3 = fake.reqs.filter(x => x.path === '/v1/search').pop();
      ok(rr.s === 200 && sq3 && sq3.q.q === 'חלב 3% 1 ליטר', 'search: a token with no letter or digit ("–") and direction marks are not sent [' + (sq3 && sq3.q.q) + ']');
      fake.twins = true;
      rr = await kc('/api/prices/search?q=' + enc('סטארקיסט פילה טונה') + '&list=' + U.listId, { token: U.token });
      fake.twins = false;
      {
        const it = (rr.j && rr.j.items) || [];
        ok(rr.s === 200 && it.length === 4 && it[0].barcode_hint === '7695' && !('barcode_hint' in it[1]) && !('barcode_hint' in it[2]) && !('barcode_hint' in it[3]),
          'search: a twin row\'s barcode_hint (its last digits) passes through; a malformed hint (markup, a number) and a row without one carry no key');
        ok(it[2] && it[2].name_he === 'גרביי אלגנט לגבר…' && it[3] && it[3].name_he === 'תפוגן סטיק ציפס…',
          'search: a name cut at 20 characters inside a size ("40-", "8*1.") ends at the cut with "…" [' + it.slice(2).map(x => x.name_he).join(' | ') + ']');
      }
      rr = await kc('/api/prices/cities?q=' + enc('יר'), { token: U.token });
      ok(rr.s === 200 && rr.j.cities[0].name_he === 'ירושלים' && rr.j.cities[0].lat === 31.78 && fake.reqs.some(x => x.path === '/v1/cities' && x.q.q === 'יר'), 'cities proxied');

      console.log('prices: basket, linking, remembered products');
      rr = await kc('/api/prices/basket', { method: 'POST', token: U2.token, body: { listId: U2.listId } });
      ok(rr.s === 400 && rr.j.error === 'no_location', 'basket without location → 400 no_location');
      rr = await kc('/api/prices/basket', { method: 'POST', token: U2.token, body: { listId: U.listId } });
      ok(rr.s === 403, 'basket of a list I am not in → 403');
      const wu = await sock(U.token, U.listId, false, K.base);
      const ksend = (w, msg, type) => { const s = next(w, type || 'state'); w.send(JSON.stringify(msg)); return s; };
      m = await ksend(wu, { type: 'addPasted', items: [{ name: 'חלב', qty: '2' }, { name: 'עגבניות', qty: '1,5 ק"ג' }, { name: 'במבה' }, { name: 'xyz', qty: '0' }, { name: 'מים', qty: '150' }, { name: 'לחם' }] });
      const idOf = (st, n) => itemOf(st, n).id;
      fake.reqs = [];
      rr = await kc('/api/prices/basket', { method: 'POST', token: U.token, body: { listId: U.listId } });
      {
        // nothing linked: every item goes upstream as free text {q, qty}
        const tb = (fake.reqs.find(x => x.path === '/v1/basket') || {}).body, tj = rr.j;
        const sent = tb ? tb.items.map(x => (x.barcode ? 'b:' + x.barcode : x.q + '=' + x.qty)).sort().join(',') : '';
        ok(rr.s === 200 && sent === ['חלב=2', 'עגבניות=1.5', 'במבה=1', 'xyz=0.1', 'מים=99', 'לחם=1'].sort().join(), 'nothing linked: every item priced by its text {q, qty} [' + sent + ']');
        ok(tj.linked.length === 0 && tj.matched.slice().sort().join() === [idOf(m.state, 'חלב'), idOf(m.state, 'לחם')].sort().join() && tj.unlinked.map(x => x.name).sort().join() === ['עגבניות', 'במבה', 'xyz', 'מים'].sort().join() && tj.items_count === 6 && !('branches' in tj),
          'text items: matched = found in some store (all upstream stores), unlinked = found nowhere [' + (tj.unlinked || []).map(x => x.name).join() + ']');
        ok(tj.perItem[idOf(m.state, 'לחם')].min_price === '7.00' && tj.perItem[idOf(m.state, 'חלב')].min_price === '5.50' && tj.perItem[idOf(m.state, 'חלב')].chain_name === 'רמי לוי' && !(idOf(m.state, 'מים') in tj.perItem), 'perItem for text items, keyed by item id');
        const s6 = tj.stores.find(s => s.store.id === 106), s3 = tj.stores.find(s => s.store.id === 103), s0 = tj.stores.find(s => s.store.id === 100);
        const breadLine = (s) => s && s.lines.find(l => l.query === 'לחם');
        ok(breadLine(s0) && breadLine(s0).match === 'exact' && breadLine(s6).match === 'similar' && breadLine(s6).name_he === 'לחם כפרי' && breadLine(s6).item_ids.join() === idOf(m.state, 'לחם'),
          'each store says which product it matched for an item (exact / similar) and which list item the line answers');
        ok(s3 && s3.missing_items.length === 0 && s3.complete === true && s0.missing_items.join() === idOf(m.state, 'חלב') && s0.missing.join() === 'חלב' && s0.complete === false,
          'missing / missing_items: only items some store has (חלב at store 3); items found nowhere are no store\'s gap');
        ok(tj.stores[0].store.id === 103 && tj.found_count === 2 && s0.coverage === 0.5 && s0.est_total === (parseFloat(s0.total) + 11).toFixed(2) && s3.est_total === s3.total,
          'the one complete store ranks first; est_total = total + the cheapest price elsewhere of each gap; coverage of the found items [' + tj.stores.map(s => s.store.id).join() + ']');
      }
      let un = next(wu, 'undoable');
      m = await ksend(wu, { type: 'linkProduct', listId: U.listId, itemId: idOf(m.state, 'חלב'), barcode: B1, productName: 'חלב 3% 1 ליטר', remember: true });
      let u2 = await un;
      ok(itemOf(m.state, 'חלב').barcode === B1 && itemOf(m.state, 'חלב').productName === 'חלב 3% 1 ליטר' && u2 && u2.label === 'linkProduct', 'linkProduct sets barcode/productName, broadcasts state, undoable(linkProduct)');
      m = await ksend(wu, { type: 'linkProduct', itemId: idOf(m.state, 'עגבניות'), barcode: INT, productName: 'עגבניות שרי', remember: false });
      m = await ksend(wu, { type: 'linkProduct', itemId: idOf(m.state, 'במבה'), barcode: B1, productName: 'חלב 3% 1 ליטר', remember: false });
      m = await ksend(wu, { type: 'linkProduct', itemId: idOf(m.state, 'xyz'), barcode: B2, productName: 'מוצר 2' });
      m = await ksend(wu, { type: 'linkProduct', itemId: idOf(m.state, 'מים'), barcode: B3, productName: 'מים 1.5' });
      fake.reqs = [];
      rr = await kc('/api/prices/basket', { method: 'POST', token: U.token, body: { listId: U.listId } });
      const ubody = (fake.reqs.find(x => x.path === '/v1/basket') || {}).body;
      const qOf = bc => ((ubody && ubody.items.find(x => x.barcode === bc)) || {}).qty;
      ok(ubody && ubody.items.length === 5 && ubody.items.filter(x => x.q).map(x => x.q).join() === 'לחם' && qOf(B1) === '3' && qOf(INT) === '1.5' && qOf(B2) === '0.1' && qOf(B3) === '99', 'upstream basket: duplicate barcodes merged (2+1), "1,5 ק"ג"→1.5, 0→0.1, 150→99 [' + (ubody && ubody.items.map(x => x.qty).join(',')) + ']');
      ok(ubody && ubody.lat === 31.78 && ubody.lon === 35.22 && ubody.radius_km === 25 && ubody.channels.join() === 'store,online' && ubody.club_chains.join() === '2,4' && !('city' in ubody), 'upstream basket carries location, radius, channels, club chains');
      const bj = rr.j;
      ok(rr.s === 200 && bj.stores.length === 10 && bj.items_count === 5 && bj.stores[0].store.chain_name && Array.isArray(bj.stores[0].lines) && typeof bj.stores[0].total === 'string', 'basket → top 10 stores in upstream shape');
      ok(bj.linked.length === 5 && bj.matched.join() === idOf(m.state, 'לחם') && bj.unlinked.length === 0, 'linked (by barcode) / matched (by text) item ids; a linked item is never sent as text');
      const b0 = bj.stores[0], b0Milk = b0 && b0.lines.find(l => l.barcode === B1);
      ok(b0Milk && b0Milk.item_ids.sort().join() === [idOf(m.state, 'חלב'), idOf(m.state, 'במבה')].sort().join() && !('match' in b0Milk) && !('query' in b0Milk) && Array.isArray(b0.missing_items) && !b0.missing_items.length,
        'barcode lines: item_ids of every item linked to the product, no match/query; a complete store misses no item');
      const pi = bj.perItem;
      ok(pi[idOf(m.state, 'חלב')].min_price === '6.20' && pi[idOf(m.state, 'במבה')].min_price === '6.20' && pi[idOf(m.state, 'חלב')].chain_name === 'רמי לוי', 'perItem: cheapest unit price + chain per item (shared barcode)');
      ok(pi[idOf(m.state, 'xyz')].min_price === '1.10' && pi[idOf(m.state, 'xyz')].chain_name === 'זול-11' && !bj.stores.some(s => s.store.chain_name === 'זול-11'), 'perItem looks at every upstream store, not only the top 10');
      ok(bj.prefs && bj.prefs.radius_km === 25 && pi[idOf(m.state, 'לחם')].min_price === '7.00', 'basket echoes prefs; a text item has its perItem too');
      fake.reqs = [];
      await kc('/api/prices/basket', { method: 'POST', token: U.token, body: { listId: U.listId } });
      ok(!fake.reqs.length, 'same basket within 2 minutes → cache');
      fake.mode = 'mixed';
      await kc('/api/prices/prefs', { method: 'POST', token: U.token, body: { radius_km: 7 } });   // a new request, not the cached basket
      rr = await kc('/api/prices/basket', { method: 'POST', token: U.token, body: { listId: U.listId } });
      fake.mode = 'ok';
      const order = (rr.j.stores || []).map(s => s.store.id).join(',');
      ok(rr.s === 200 && order === '207,203,202,201,206,204', 'complete baskets first by total (tie: nearer), then partial ones by score; empty branch dropped [' + order + ']');
      const s204 = (rr.j.stores || []).find(s => s.store.id === 204);
      ok(s204 && s204.missing_items.sort().join() === [idOf(m.state, 'חלב'), idOf(m.state, 'במבה'), idOf(m.state, 'xyz')].sort().join(), 'missing_items: every list item linked to a missing barcode');
      await kc('/api/prices/prefs', { method: 'POST', token: U.token, body: { radius_km: 25 } });

      console.log('prices: free-text items next to linked ones');
      m = await ksend(wu, { type: 'addPasted', items: [{ name: '🥛 חלב  טרי (גדול)', qty: '2' }, { name: 'חלב טרי' }, { name: 'א' }, { name: '• קשקבל!!' }] });
      fake.reqs = [];
      rr = await kc('/api/prices/basket', { method: 'POST', token: U.token, body: { listId: U.listId } });
      {
        const tb = (fake.reqs.find(x => x.path === '/v1/basket') || {}).body, tj = rr.j;
        const qs = tb ? tb.items.filter(x => x.q != null).map(x => x.q + '=' + x.qty).sort().join(',') : '';
        ok(rr.s === 200 && tb.items.length === 7 && qs === ['לחם=1', 'חלב טרי=3', 'קשקבל=1'].sort().join(), 'text queries cleaned (emoji, bracket note, bullet, punctuation, double space), duplicates merged, a name without words not sent [' + qs + ']');
        const fresh = items(m.state).filter(i => i.name.includes('טרי')).map(i => i.id);
        const lone = items(m.state).find(i => i.name === 'א'), cheese = items(m.state).find(i => i.name === 'קשקבל!!');
        ok(fresh.length === 2 && fresh.every(id => tj.matched.includes(id)) && tj.unlinked.map(x => x.itemId).sort().join() === [lone.id, cheese.id].sort().join(), 'matched / unlinked (a name with no searchable words, a query found nowhere)');
        ok(tj.perItem[idOf(m.state, 'חלב')].min_price === '6.20' && fresh.every(id => tj.perItem[id].min_price === '0.50'), 'a text line whose product is also a linked barcode prices only the text items (and the linked item keeps its own price)');
        const s0 = tj.stores.find(s => s.store.id === 101) || tj.stores[0];
        const qLine = s0.lines.find(l => l.query === 'חלב טרי'), bLine = s0.lines.find(l => l.barcode === B1 && !l.query);
        ok(qLine && bLine && qLine.barcode === B1 && qLine.item_ids.sort().join() === fresh.sort().join() && !bLine.item_ids.some(id => fresh.includes(id)) && !s0.missing_items.includes(cheese.id) && !s0.missing_items.includes(lone.id),
          'same product by text and by barcode: separate lines, each with its own items');
      }
      {
        // an API without free-text items: 422 on {q} → the linked items alone, the text items unlinked (no 502)
        await kc('/api/prices/prefs', { method: 'POST', token: U.token, body: { radius_km: 26 } });   // a fresh cache key
        fake.mode = 'noq'; fake.reqs = [];
        rr = await kc('/api/prices/basket', { method: 'POST', token: U.token, body: { listId: U.listId } });
        fake.mode = 'ok';
        const sent = fake.reqs.filter(x => x.path === '/v1/basket').map(x => x.body.items.some(i => i.q != null) ? 'q' : 'b').join();
        const tj = rr.j || {};
        ok(rr.s === 200 && sent === 'q,b' && Array.isArray(tj.stores) && tj.stores.length > 0 && Array.isArray(tj.matched) && !tj.matched.length
          && tj.unlinked.some(x => x.name === 'חלב טרי') && tj.perItem[idOf(m.state, 'חלב')].min_price === '6.20', 'older price API (422 on {q}): retried with the linked items only [' + sent + ']');
        await kc('/api/prices/prefs', { method: 'POST', token: U.token, body: { radius_km: 25 } });
      }

      console.log('prices: quantities, list headers, ranking by coverage');
      {
        const U3 = (await kc('/api/auth', { method: 'POST', body: { phone: P(47), name: 'כמויות', gender: 'f' } })).j;
        await kc('/api/prices/prefs', { method: 'POST', token: U3.token, body: { lat: 31.78, lon: 35.22, radius_km: 15 } });
        const w3 = await sock(U3.token, U3.listId, false, K.base);
        // as an older client sends them: the header line as an item, a name that still holds its size and an RLM
        const m3 = await ksend(w3, { type: 'addPasted', items: [{ name: 'רשימת קניות לסופר' }, { name: 'ביסלי', qty: '80 גרם' }, { name: 'פסטה', qty: '500 גרם' },
          { name: 'שמנת מתוקה', qty: '250 מ"ל' }, { name: 'טונה', qty: '2 קופסאות' }, { name: 'ביצים L', qty: '12' }, { name: 'לחם פרוס – 750 גרם\u200f' },
          { name: 'מלפפונים', qty: '1/2 ק"ג' }, { name: "קוטג' 5%" }, { name: 'גלילי נייר טואלט', qty: '32' }, { name: 'מטליות', qty: '10 יח' }, { name: 'קפה', qty: '100ג' }, { name: '*בשר*' }] });
        const bread = items(m3.state).find(i => i.name.startsWith('לחם פרוס'));
        ok(items(m3.state).some(i => i.name === '*בשר*') && !items(m3.state).some(i => i.name === 'בשר'), 'a chat-bold title from an older client ("*בשר*") is stored with its marks, so it stays a title (not the product "בשר")');
        ok(bread && bread.name === 'לחם פרוס – 750 גרם', 'addPasted strips direction marks from a name (the trailing separator rule then works) [' + (bread && JSON.stringify(bread.name)) + ']');
        fake.reqs = [];
        rr = await kc('/api/prices/basket', { method: 'POST', token: U3.token, body: { listId: U3.listId } });
        const tb = (fake.reqs.find(x => x.path === '/v1/basket') || {}).body, tj = rr.j || {};
        const sent = tb ? tb.items.map(x => x.q + '=' + x.qty + (x.unit ? ':' + x.unit : '')).sort().join(',') : '';
        const want = ['ביסלי=1', 'פסטה=1', 'שמנת מתוקה=1', 'טונה=2', 'ביצים L 12=1', 'לחם פרוס=1', 'מלפפונים=0.5', "קוטג' 5%=1", 'נייר טואלט 32 גלילים=1', 'מטליות=1', 'קפה=1'].sort().join();
        ok(rr.s === 200 && sent === want, 'older API: a pack size is one pack (80 g, 500 g, 250 ml, 100ג, 750 g in the name), a weighed aisle takes kg (1/2 ק"ג → 0.5), a carton count goes into the query, 32 rolls / 10 wipes are one pack (the roll count as a size the API reads: "32 גלילים"), a geresh stays, the header is not sent [' + sent + ']');
        ok(tj.unlinked && tj.unlinked.length === 0 && tj.stores.length === 10 && tj.stores.every(s => (s.store.id === 102 ? s.complete === false && s.missing.join() === 'שמנת מתוקה' : s.complete === true && !s.missing.length)),
          'a stored header is neither priced nor listed as unlinked (nothing to link it to), and no gap of any store; the stores that have every found item are complete');
        const ids = (tj.stores || []).map(s => s.store.id);
        const s102 = (tj.stores || []).find(s => s.store.id === 102);
        ok(ids[0] === 100 && !ids.includes(111) && s102 && s102.coverage > 0.9 && parseFloat(s102.est_total) > parseFloat(s102.total) && tj.stores.every((s, k) => !k || parseFloat(s.est_total) >= parseFloat(tj.stores[k - 1].est_total)),
          'ranking: by estimated full total among stores with ~all items (10 of 11 counts, its gap filled at the cheapest price elsewhere); a 1-of-11 drugstore with the lowest total is not in the top 10 [' + ids.join() + ']');
        fake.inRange = 0;
        await kc('/api/prices/prefs', { method: 'POST', token: U3.token, body: { radius_km: 16 } });
        rr = await kc('/api/prices/basket', { method: 'POST', token: U3.token, body: { listId: U3.listId } });
        fake.inRange = null;
        ok(rr.s === 200 && rr.j.stores_in_range === 0, 'stores_in_range passes through (0: no branch in range at all)');
        // an older API (no stores_in_range) with no store selling anything: the stores list says whether any branch is in range
        fake.mode = 'empty'; fake.noBranches = true; fake.reqs = [];
        await kc('/api/prices/prefs', { method: 'POST', token: U3.token, body: { radius_km: 17 } });
        rr = await kc('/api/prices/basket', { method: 'POST', token: U3.token, body: { listId: U3.listId } });
        const stq = fake.reqs.find(x => x.path === '/v1/stores');
        ok(rr.s === 200 && rr.j.stores_in_range === 0 && stq && stq.q.limit === '1' && stq.q.radius_km === '17' && stq.q.lat === '31.78',
          'no store sells anything and the stores list in range is empty → stores_in_range 0 ("אין סניפים באזור הזה")');
        fake.noBranches = false;
        await kc('/api/prices/prefs', { method: 'POST', token: U3.token, body: { radius_km: 18 } });
        rr = await kc('/api/prices/basket', { method: 'POST', token: U3.token, body: { listId: U3.listId } });
        ok(rr.s === 200 && !('stores_in_range' in rr.j) && rr.j.stores.length === 0, 'branches in range but no product found → no stores_in_range (the "not found" state)');
        // the API's top 20 stores lack an item that other stores in range sell: one more call for that item alone
        fake.mode = 'many';
        const m3b = await ksend(w3, { type: 'addPasted', items: [{ name: 'לק 413' }] });
        const lak = items(m3b.state).find(i => i.name === 'לק 413');
        await kc('/api/prices/prefs', { method: 'POST', token: U3.token, body: { radius_km: 19 } });
        fake.reqs = [];
        rr = await kc('/api/prices/basket', { method: 'POST', token: U3.token, body: { listId: U3.listId } });
        const calls = fake.reqs.filter(x => x.path === '/v1/basket');
        const tjm = rr.j || {}, st0 = (tjm.stores || [])[0] || {};
        ok(rr.s === 200 && calls.length === 2 && calls[1].body.items.length === 1 && calls[1].body.items[0].q === 'לק 413' && calls[1].body.radius_km === 19,
          'an item none of the top 20 stores has: asked once more, alone [' + calls.map(c => c.body.items.length).join() + ']');
        ok(lak && tjm.matched.includes(lak.id) && !tjm.unlinked.some(x => x.itemId === lak.id) && tjm.perItem[lak.id] && tjm.perItem[lak.id].min_price === '12.90' && tjm.perItem[lak.id].chain_name === 'פארם-0',
          'that item is found in the area (matched, its cheapest price), not "מוצרים בלי התאמה"');
        ok(st0.missing_items && st0.missing_items.includes(lak.id) && st0.complete === false && parseFloat(st0.est_total) === Math.round((parseFloat(st0.total) + 12.9) * 100) / 100
          && !(tjm.stores || []).some(s => s.store.id >= 900), 'each store shows it as a gap filled at the cheapest price elsewhere; the probe\'s stores are no basket option');
        fake.reqs = [];
        await kc('/api/prices/basket', { method: 'POST', token: U3.token, body: { listId: U3.listId } });
        ok(!fake.reqs.length, 'the probe is cached with the basket');
        fake.mode = 'ok';
        w3.close();
      }
      {
        // an API that takes `unit`: amounts and piece counts go as they are, explicit packs as a pack count
        fake.units = true;
        const KU = await spawnShop({ EIFOZOL_URL: FAKE });
        const kuc = (p, o) => fetchAt(KU.base, p, o);
        const U4 = (await kuc('/api/auth', { method: 'POST', body: { phone: P(48), name: 'יחידות', gender: 'm' } })).j;
        await kuc('/api/prices/prefs', { method: 'POST', token: U4.token, body: { lat: 31.78, lon: 35.22 } });
        const w4 = await sock(U4.token, U4.listId, false, KU.base);
        await ksend(w4, { type: 'addPasted', items: [{ name: 'ביסלי', qty: '80 גרם' }, { name: 'שמנת מתוקה', qty: '1.5 ליטר' }, { name: 'טונה', qty: '2 קופסאות' },
          { name: 'פסטה', qty: '3' }, { name: 'ביצים L', qty: '12' }, { name: 'מלפפונים', qty: 'חצי ק"ג' }, { name: 'לחם פרוס', qty: '100ג' },
          { name: 'סטייקים', qty: '2' }, { name: 'טיטולים', qty: '2' }, { name: 'ביצים', qty: '2' }, { name: 'שישיות מים', qty: '2' }, { name: 'שישית מירינדה', qty: '2' },
          { name: 'סודה', qty: '3 שישיות' }, { name: 'נייר טואלט', qty: '32 גלילים' }, { name: 'גלילי נייר מגבת' }, { name: 'לסופר: גבינת שמנת' }, { name: '_קוטג׳ 3%_' }, { name: 'מארז טונה', qty: '3' }, { name: 'רביעיית יוגורט' },
          { name: '6 בקבוקי מים מינרלים 1.5 ליטר' }, { name: 'מיץ תפוזים', qty: '2 בקבוקי' }] });
        fake.reqs = [];
        rr = await kuc('/api/prices/basket', { method: 'POST', token: U4.token, body: { listId: U4.listId } });
        fake.units = false;
        const tb = (fake.reqs.find(x => x.path === '/v1/basket') || {}).body;
        const sent = tb ? tb.items.map(x => x.q + '=' + x.qty + (x.unit ? ':' + x.unit : '')).sort().join(',') : '';
        const want = ['ביסלי=80:g', 'שמנת מתוקה=1500:ml', 'טונה=2', 'פסטה=3', 'ביצים L 12=1', 'מלפפונים=500:g', 'לחם פרוס=100:g', 'סטייקים=2:unit', 'טיטולים=2', 'ביצים=2',
          'שישיות מים=2:unit', 'שישית מירינדה=2:unit', 'שישיות סודה=3:unit', 'נייר טואלט 32 גלילים=1', 'נייר מגבת=1', 'גבינת שמנת=1', "קוטג' 3%=1",
          'מארז טונה=3:unit', 'רביעיית יוגורט=1:unit', 'מים מינרלים 1.5 ליטר=6', 'מיץ תפוזים=2'].sort().join();
        ok(rr.s === 200 && sent === want, 'unit-aware API (its OpenAPI lists BasketItemIn.unit): {qty: amount, unit: g|ml}; a plain count as pieces only for weighed aisles (2 steaks), else no unit (2 packs of diapers, 2 cartons of eggs); a count next to a pack word the API knows goes as unit "unit", which it reads as packs (3 six-packs, never pieces of one; a pack word in the qty moves into the query); a roll count is a size; a stored list title / chat marks / Hebrew geresh are cleaned from q; "בקבוקי" before a drink is a count of bottles, not part of q [' + sent + ']');
        w4.close();
        // duplicates of one item in different units ("פלפל אדום 3" pieces + "פלפל אדום 1 ק"ג"): two items of the same
        // query, never 4 kg; an item with no qty joins a duplicate counted in pieces as one more piece
        fake.units = true;
        const U5 = (await kuc('/api/auth', { method: 'POST', body: { phone: P(49), name: 'כפולים', gender: 'f' } })).j;
        await kuc('/api/prices/prefs', { method: 'POST', token: U5.token, body: { lat: 31.78, lon: 35.22 } });
        const w5 = await sock(U5.token, U5.listId, false, KU.base);
        const m5 = await ksend(w5, { type: 'addPasted', items: [{ name: 'פלפל אדום', qty: '3' }, { name: 'פלפל אדום', qty: '1 ק"ג' }, { name: 'סטייקים' }, { name: 'סטייקים', qty: '2' },
          { name: 'במבה', qty: '2' }, { name: 'במבה', qty: '80 גרם' }, { name: 'קולה', qty: '2' }, { name: 'קולה' }] });
        fake.reqs = [];
        rr = await kuc('/api/prices/basket', { method: 'POST', token: U5.token, body: { listId: U5.listId } });
        fake.units = false;
        const tb5 = (fake.reqs.find(x => x.path === '/v1/basket') || {}).body;
        const sent5 = tb5 ? tb5.items.map(x => x.q + '=' + x.qty + (x.unit ? ':' + x.unit : '')).sort().join(',') : '';
        ok(rr.s === 200 && sent5 === ['פלפל אדום=3:unit', 'פלפל אדום=1000:g', 'סטייקים=3:unit', 'במבה=2', 'במבה=80:g', 'קולה=3'].sort().join(),
          'duplicates in different units go as separate items of one query (3 peppers + 1 kg, 2 packs + 80 g); a duplicate with no qty is one more piece or pack [' + sent5 + ']');
        const peppers = items(m5.state).filter(i => i.name === 'פלפל אדום').map(i => i.id).sort().join();
        const st5 = (rr.j && rr.j.stores) || [];
        const pl5 = st5.map(s => s.lines.filter(ln => ln.query === 'פלפל אדום'));
        ok(st5.length && st5.every((s, k) => s.store.id === 103 ? !pl5[k].length && s.missing.filter(x => x === 'פלפל אדום').length === 1 : pl5[k].length === 1 && pl5[k][0].qty === '1.6' && pl5[k][0].line_total === '9.60' && pl5[k][0].item_ids.slice().sort().join() === peppers),
          'each store shows one line for both: 0.6 kg + 1 kg = 1.6 kg at ₪9.60, answering both list items; a store without it lists it as missing once');
        ok(rr.j && rr.j.matched && peppers.split(',').every(id => rr.j.matched.includes(id) && rr.j.perItem[id] && rr.j.perItem[id].min_price === '6.00'), 'both pepper items matched, with their price per kg');
        w5.close();
      }

      console.log('prices: linkProduct validation');
      const okId = idOf(m.state, 'לחם');
      const badLinks = [{ itemId: okId, barcode: 'abc' }, { itemId: okId, barcode: '' }, { itemId: okId, barcode: 7290000000001 }, { itemId: okId, barcode: '123' },
        { itemId: okId, barcode: 'int:1:x' }, { itemId: okId, barcode: B1, remember: 'yes' }, { itemId: okId, barcode: B1, productName: { toString: 1 } },
        { itemId: okId, barcode: B1, listId: U2.listId }, { itemId: { x: 1 }, barcode: B1 }, { barcode: B1 }, { itemId: okId, barcode: '1'.repeat(15) }];
      let allBad = true;
      for (const op of badLinks) {
        const se2 = next(wu, 'error'), st2 = wait(wu, x => x.type === 'state', 300);
        wu.send(JSON.stringify(Object.assign({ type: 'linkProduct' }, op)));
        const e2 = await se2;
        if (!(e2 && e2.error === 'bad_input' && e2.op === 'linkProduct') || await st2) { allBad = false; console.log('    not rejected:', JSON.stringify(op), JSON.stringify(e2)); }
      }
      ok(allBad, `${badLinks.length} malformed linkProduct ops → bad_input, no change`);
      let se3 = next(wu, 'error'); wu.send(JSON.stringify({ type: 'linkProduct', itemId: '__proto__', barcode: B1 })); let e3 = await se3;
      ok(e3 && e3.error === 'not_found', 'linkProduct on an unknown/prototype item id → not_found');
      se3 = next(wu, 'error'); wu.send(JSON.stringify({ type: 'addItem', name: 'x', barcode: 'nope' })); e3 = await se3;
      ok(e3 && e3.error === 'bad_input', 'addItem with a malformed barcode → bad_input');

      console.log('prices: remembered products (productMap)');
      rr = await kc('/api/join', { method: 'POST', token: U2.token, body: { listId: U.listId } }); ok(rr.j && rr.j.ok, 'second member joins');
      const wu2 = await sock(U2.token, U.listId, false, K.base);
      m = await ksend(wu2, { type: 'addItem', name: 'חלב', qty: '1' });
      const milks = items(m.state).filter(i => i.name === 'חלב');
      ok(milks.length === 2 && milks.every(i => i.barcode === B1 && i.productName === 'חלב 3% 1 ליטר'), 'another member adds "חלב" → auto-linked from the list\'s memory');
      m = await ksend(wu2, { type: 'addPasted', items: [{ name: 'חלב' }, { name: 'עגבניות' }] });
      ok(items(m.state).filter(i => i.name === 'חלב').every(i => i.barcode === B1) && items(m.state).filter(i => i.name === 'עגבניות').some(i => !i.barcode), 'addPasted auto-links remembered names only (remember:false was not remembered)');
      const dbM = JSON.parse(fs.readFileSync(path.join(K.dir, 'db.json'), 'utf8'));
      const CATn = require(ROOT + '/web/js/categories.js');
      ok(dbM.lists[U.listId].productMap && dbM.lists[U.listId].productMap[CATn.normalize('חלב')].barcode === B1 && Object.keys(dbM.lists[U.listId].productMap).length === 1, 'productMap persisted as a plain object keyed by the normalized name');
      // remember + undo restores the memory too
      const tomato = items(m.state).find(i => i.name === 'עגבניות' && !i.barcode);
      m = await ksend(wu2, { type: 'linkProduct', itemId: tomato.id, barcode: INT, productName: 'עגבניות שרי', remember: true });
      m = await ksend(wu2, { type: 'undo' });
      ok(!items(m.state).find(i => i.id === tomato.id).barcode, 'undo of linkProduct unlinks the item');
      m = await ksend(wu2, { type: 'addItem', name: 'עגבניות' });
      ok(items(m.state).filter(i => i.name === 'עגבניות').slice(-1)[0].barcode === undefined, 'undo of linkProduct also forgets what remember taught');
      // forgetting: barcode null + remember
      const milk1 = items(m.state).find(i => i.name === 'חלב');
      m = await ksend(wu2, { type: 'linkProduct', itemId: milk1.id, barcode: null, remember: true });
      ok(!('barcode' in items(m.state).find(i => i.id === milk1.id)) && !('productName' in items(m.state).find(i => i.id === milk1.id)), 'linkProduct barcode:null clears the item');
      m = await ksend(wu2, { type: 'addItem', name: 'חלב' });
      ok(!items(m.state).slice(-1)[0].barcode && items(m.state).filter(i => i.name === 'חלב').slice(-1)[0].barcode === undefined, 'barcode:null + remember forgets the name');
      // prototype-named products
      m = await ksend(wu2, { type: 'addItem', name: 'constructor' });
      m = await ksend(wu2, { type: 'linkProduct', itemId: itemOf(m.state, 'constructor').id, barcode: B2, productName: '__proto__', remember: true });
      m = await ksend(wu2, { type: 'addItem', name: '__proto__' });
      m = await ksend(wu2, { type: 'addItem', name: 'constructor' });
      ok(items(m.state).filter(i => i.name === 'constructor').every(i => i.barcode === B2) && !itemOf(m.state, '__proto__').barcode && ({}).barcode === undefined, 'item names "constructor"/"__proto__" are plain productMap keys');
      rr = await kc('/api/prices/basket', { method: 'POST', token: U.token, body: { listId: '__proto__' } }); const p1 = rr.s;
      rr = await kc('/api/prices/basket', { method: 'POST', token: U.token, body: { listId: { toString: 1 } } }); const p2 = rr.s;
      rr = await kc('/api/prices/search?q=x&list=constructor', { token: U.token }); const p3 = rr.s;
      ok(p1 === 404 && p2 === 404 && p3 === 404, `prototype/object list ids on price endpoints → 404 [${p1},${p2},${p3}]`);

      console.log('prices: store-catalog suggestion carries its barcode');
      let cat = null;
      for (let i = 0; i < 30 && !(cat && cat.length); i++) { rr = await kc('/api/catalog/search?q=' + enc('חלב טרי') + '&limit=8', { token: U.token }); cat = (rr.j.items || []).filter(x => !x.generic); if (!cat.length) await sleep(150); }
      const withCode = cat.find(x => x.brand === 'תנובה'), noCode = cat.find(x => x.brand === 'טרה');
      ok(withCode && withCode.barcode === B1 && noCode && !('barcode' in noCode), 'catalog search returns a product\'s barcode (and none for a malformed code)');
      m = await ksend(wu, { type: 'addItem', name: withCode.name, barcode: withCode.barcode, productName: withCode.name + ' · ' + withCode.brand, catKey: withCode.cat });
      const added = itemOf(m.state, withCode.name);
      ok(added.barcode === B1 && added.productName === withCode.name + ' · ' + withCode.brand, 'addItem with a catalog barcode stores the link');

      console.log('prices: upstream failures never crash the server');
      const meOk = async () => (await kc('/api/me', { token: U.token })).s === 200;
      fake.mode = '500'; rr = await kc('/api/prices/search?q=' + enc('שוקו'), { token: U.token });
      ok(rr.s === 502 && rr.j.error === 'prices_upstream' && await meOk(), 'upstream 500 → 502 prices_upstream');
      fake.mode = 'badjson'; rr = await kc('/api/prices/cities?q=' + enc('חי'), { token: U.token });
      ok(rr.s === 502 && rr.j.error === 'prices_upstream' && await meOk(), 'upstream broken JSON → 502');
      fake.mode = 'shape'; rr = await kc('/api/prices/basket', { method: 'POST', token: U2.token, body: { listId: U.listId } });
      const shapeS = rr.s;
      await kc('/api/prices/prefs', { method: 'POST', token: U2.token, body: { city: 'ירושלים' } });
      rr = await kc('/api/prices/basket', { method: 'POST', token: U2.token, body: { listId: U.listId } });
      ok(shapeS === 400 && rr.s === 502 && rr.j.error === 'prices_upstream', 'upstream wrong shape → 502');
      fake.mode = 'hang'; const th = Date.now();
      rr = await kc('/api/prices/search?q=' + enc('קפה'), { token: U.token });
      ok(rr.s === 502 && rr.j.error === 'prices_upstream' && Date.now() - th < 4000 && await meOk(), 'upstream timeout → 502 after ' + (Date.now() - th) + 'ms, server alive');
      fake.mode = 'ok';
      rr = await kc('/api/prices/search?q=' + enc('שוקו'), { token: U.token }); ok(rr.s === 200, 'failures are not cached: the next call works');
      wu.close(); wu2.close();

      console.log('prices: on only while eifo-zol is healthy and has data (/v1/health)');
      fake.health = 'empty';
      const H = await spawnShop({ EIFOZOL_URL: FAKE, EIFOZOL_HEALTH_TTL_MS: '300', EIFOZOL_TIMEOUT_MS: '400' });
      const hc = (p, o) => fetchAt(H.base, p, o);
      const HU = (await hc('/api/auth', { method: 'POST', body: { phone: P(44), name: 'בריאות', gender: 'm' } })).j;
      const pricesNow = async () => (await hc('/api/me', { token: HU.token })).j.prices;
      const until = async (want) => { for (let i = 0; i < 40; i++) { if (await pricesNow() === want) return true; await sleep(100); } return false; };
      ok(HU.prices === false && await pricesNow() === false, 'health ok but last_ingest_at null (empty price db) → prices:false');
      rr = await hc('/api/prices/chains', { token: HU.token }); ok(rr.s === 503 && rr.j.error === 'prices_unavailable', 'empty price db → /api/prices/* 503');
      fake.health = 'ok';
      ok(await until(true), 'first ingest → prices:true by itself, no restart');
      rr = await hc('/api/prices/chains', { token: HU.token }); ok(rr.s === 200, '…and the endpoints answer');
      fake.health = 'down';
      ok(await until(false), 'health 503 → prices:false');
      fake.health = 'ok'; await until(true);
      fake.health = 'degraded'; ok(await until(false), 'health status other than "ok" → off');
      fake.health = 'ok'; await until(true);
      fake.health = 'badjson'; ok(await until(false), 'health with a broken body → off');
      fake.health = 'ok'; await until(true);
      fake.health = 'hang';
      await sleep(400);                                                       // the check is now pending on a hung upstream
      const th2 = Date.now(); const meH = await hc('/api/me', { token: HU.token }); const aH = await hc('/api/auth', { method: 'POST', body: { phone: P(44) } });
      ok(meH.s === 200 && aH.s === 200 && Date.now() - th2 < 500, '/api/me and /api/auth never wait for the health check (' + (Date.now() - th2) + 'ms)');
      ok(await until(false), 'unreachable health (timeout) → off');
      try { fakeSrv.closeAllConnections(); } catch (err) { /* */ }
      try { H.child.kill(); } catch (err) { /* */ }                          // its 300 ms timer would add hits
      await sleep(300);
      fake.health = 'ok';
      const hitsBefore = fake.healthHits;
      const H2 = await spawnShop({ EIFOZOL_URL: FAKE });                       // default TTL (3 min): cached, no request per call
      const H2U = (await fetchAt(H2.base, '/api/auth', { method: 'POST', body: { phone: P(45), name: 'מטמון', gender: 'f' } })).j;
      for (let i = 0; i < 5; i++) await fetchAt(H2.base, '/api/me', { token: H2U.token });
      ok(H2U.prices === true && fake.healthHits - hitsBefore === 1, 'health result cached: one check for startup + 6 calls (' + (fake.healthHits - hitsBefore) + ')');
      await sleep(150);
      const allLogs = kids.map(k => k.log).join('\n');
      ok(!/\[(ws-handler-error|http-handler-error|uncaught-exception|unhandled-rejection|prices-error)\]/.test(allLogs), 'child servers logged no handler errors');
    } finally {
      killKids(); try { fakeSrv.closeAllConnections(); } catch (err) { /* */ } fakeSrv.close(); await sleep(200);
      kids.forEach(k => { try { fs.rmSync(k.dir, { recursive: true, force: true }); } catch (err) { /* */ } });
    }
  }

  [wa, wb, wd].forEach(w => w.close());
  console.log(`\n${pass} passed, ${fail} failed`); process.exit(fail ? 1 : 0);
})().catch(e => { console.error(e); process.exit(2); });
