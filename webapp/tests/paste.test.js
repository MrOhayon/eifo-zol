// Tests for the free-text → items parser in web/js/categories.js (add bar + paste sheet):
// cleanItemText (message filler around an item), parseQuantity, splitParts / parsePart / parseLine.
// Run: node tests/paste.test.js
'use strict';
const path = require('path');
const C = require(path.join(__dirname, '..', 'web', 'js', 'categories.js'));

let pass = 0, fail = 0;
const ok = (c, m) => { if (c) { pass++; } else { fail++; console.log('  ✗', m); } };
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

// The corpus (tests/paste-corpus.json: real family messages + quantity rules): input line → the items it
// must give ({name, qty}; qty '' when there is none). EXTRA: guards for words that look like filler or "ו".
const seenInput = new Set();
const CORPUS = require('./paste-corpus.json')
  .filter(c => !seenInput.has(c.input) && seenInput.add(c.input))
  .map(c => [c.input, c.expected.map(e => [e.name, e.qty])]);
const EXTRA = [
  // guards: words that look like filler or "ו" but belong to the product
  ['נרות לשבת', [['נרות לשבת', '']]],
  ['חלה לשבת', [['חלה לשבת', '']]],
  ['עוגיות וופל', [['עוגיות וופל', '']]],
  ['גלידה וניל', [['גלידה וניל', '']]],
  ['יוגורט בטעם תות ובננה', [['יוגורט בטעם תות ובננה', '']]],
  ['ויסקי', [['ויסקי', '']]],
  ['קנה סוכר', [['קנה סוכר', '']]],
  ['🍌🍌🍌', [['🍌', '3']]],
  ['🍌', [['🍌', '']]],
  ['- חלב', [['חלב', '']]],
  ['לסופר:', []],
  // adversarial: filler after the item, conditions and chit-chat before a request
  ['חלב אולי', [['חלב', '']]],
  ['חלב דחוף', [['חלב', '']]],
  ['קצת יותר חלב', [['חלב', '']]],
  ['גבינה אם יש מבצע אם לא אז לא', [['גבינה', '']]],
  ['אם אתה כבר שם תביא חלב', [['חלב', '']]],
  ['כשאתה בסופר תביא לחם', [['לחם', '']]],
  ['ואם יש גם במבה', [['במבה', '']]],
  // typos and stretched letters
  ['תבאי חלב', [['חלב', '']]],
  ['תביה לחם', [['לחם', '']]],
  ['כמא עגבניות', [['עגבניות', '']]],
  ['בבקשהה תביא ביצים', [['ביצים', '']]],
  ['אוליי גם במבה', [['במבה', '']]],
  // a leading ו / the article ה (only when the dictionary knows the word without it)
  ['ועגבניות', [['עגבניות', '']]],
  ['ופרגיות 2', [['פרגיות', '2']]],
  ['ובשר טחון 2 ק"ג', [['בשר טחון', '2 ק"ג']]],
  ['חלב, וגבינה, ולחם', [['חלב', ''], ['גבינה', ''], ['לחם', '']]],
  ['ואל תשכח את החלב', [['חלב', '']]],
  ['נגמר החלב', [['חלב', '']]],
  ['אל תשכחי את הביצים', [['ביצים', '']]],
  ['ויסקי', [['ויסקי', '']]],
  ['וודקה', [['וודקה', '']]],
  ['הרינג', [['הרינג', '']]],
  ['הל', [['הל', '']]],
  // "גם" and "ו" glued to a count as split points
  ['תביא חלב גם לחם', [['חלב', ''], ['לחם', '']]],
  ['גם חלב גם לחם', [['חלב', ''], ['לחם', '']]],
  ['במבה גם ביסלי', [['במבה', ''], ['ביסלי', '']]],
  ['אה ותביא גם חלב', [['חלב', '']]],
  ['2 חלב ו3 לחם', [['חלב', '2'], ['לחם', '3']]],
  // no item: questions, acks, negated requests
  ['יש משהו נוסף?', []],
  ['קיבלתי', []],
  ['אין צורך', []],
  ['לא צריך חלב', []],
  ['כבר קניתי חלב', []],
  // weak chit-chat words inside a product name
  ["ג'ל פה", [["ג'ל פה", '']]],
  ['קרם לילה', [['קרם לילה', '']]],
  ['לילה טוב', []],
  // Hebrew number words at the start
  ['תביא שתי חלב', [['חלב', '2']]],
  ['שני ביצים', [['ביצים', '2']]],
  ['שש בש', [['שש בש', '']]],
  // a number that is part of the name
  ['אומגה 3', [['אומגה 3', '']]],
  ['חיתולים מידה 4', [['חיתולים מידה 4', '']]],
  ["פסטה מס' 8", [["פסטה מס' 8", '']]],
  ['קפה 3 ב 1', [['קפה 3 ב 1', '']]],
  ['שמפו 2 ב 1', [['שמפו 2 ב 1', '']]],
  ['קרם הגנה SPF 15', [['קרם הגנה SPF 15', '']]],
  ['ויטמין B 12', [['ויטמין B 12', '']]],
  ['ביצים L 2', [['ביצים L', '2']]],
  ['פפסי MAX 2', [['פפסי MAX', '2']]],
  ['ליי', [['ליי', '']]],
  ['2 ליי', [['ליי', '2']]],
  ['7 אפ', [['7 אפ', '']]],
  ['2 Xixo', [['Xixo', '2']]],
  ['שמן, 1 ליטר', [['שמן 1 ליטר', '']]],
  // invisible direction marks from a copied chat line (live report 2026-12-04: names ending in " –")
  ['בשר טחון –‏', [['בשר טחון', '']]],
  ['‏בשר טחון –', [['בשר טחון', '']]],
  ['עגבניות – 1 ק"ג‏', [['עגבניות', '1 ק"ג']]],
  ['ביצים L – 2‏', [['ביצים L', '2']]],
  ['פרגיות x2‏', [['פרגיות', '2']]],
  ['אבוקדו – 500 גרם‏', [['אבוקדו', '500 גרם']]],
  ['‏רשימת קניות לסופר', []],
  // a size after an explicit dash is the amount; without one it stays in the name (above)
  ['חלב 3% – 1 ליטר', [['חלב 3%', '1 ליטר']]],
  // half a kilo, a fraction, a unit word without a number
  ['חצי ק"ג גבינה צהובה', [['גבינה צהובה', '0.5 ק"ג']]],
  ['1/2 ק"ג עגבניות', [['עגבניות', '0.5 ק"ג']]],
  ['½ ק"ג עגבניות', [['עגבניות', '0.5 ק"ג']]],
  ['חצי קילו גבינה', [['גבינה', '0.5 ק"ג']]],
  ['קילו עגבניות', [['עגבניות', '1 ק"ג']]],
  ['עגבניות חצי קילו', [['עגבניות', '0.5 ק"ג']]],
  ['פרגיות – 2 מגשים', [['פרגיות', '2 מגשים']]],
  ['גבינה חצי קשה', [['גבינה חצי קשה', '']]],
  // list numbering is no count
  ['1- עגבניות', [['עגבניות', '']]],
  ['1– עגבניות', [['עגבניות', '']]],
  ['א. עגבניות', [['עגבניות', '']]],
  ['2 . לחם', [['לחם', '']]],
  // a bracketed note: the amount inside it, or the amount before it
  ["קוטג' (2)", [["קוטג'", '2']]],
  ['טונה (4 פחיות)', [['טונה', '4 פחיות']]],
  ['טונה x4 (בשמן)', [['טונה (בשמן)', '4']]],
  ['עגבניות – 1 ק"ג (שרי)', [['עגבניות (שרי)', '1 ק"ג']]],
  // an egg carton's size is part of the product (one carton of 12); a small count is cartons
  ['ביצים L – 12', [['ביצים L 12', '']]],
  ['12 ביצים L', [['ביצים L 12', '']]],
  ['ביצים L x12', [['ביצים L 12', '']]],
  ['ביצים 30', [['ביצים 30', '']]],
  ['ביצים (12)', [['ביצים 12', '']]],
  // what one pack holds is no count of packs
  ['32 גלילי נייר טואלט', [['32 גלילי נייר טואלט', '']]],
  ['נייר טואלט 32 גלילים', [['נייר טואלט 32 גלילים', '']]],
];

console.log(`parseLine: corpus (${CORPUS.length} unique lines) + ${EXTRA.length} guards`);
for (const [input, want] of CORPUS.concat(EXTRA)) {
  const got = C.parseLine(input).items.map(i => [i.name, i.qty]);
  ok(same(got, want), `parseLine(${JSON.stringify(input)}) → ${JSON.stringify(got)}, want ${JSON.stringify(want)}`);
}

console.log('cleanItemText: single items');
for (const [input, want] of CORPUS.concat(EXTRA)) {
  // a line that is one part (no comma / ו split) must clean to text whose quantity parse is the item
  if (C.splitParts(input).length > 1 || /,|^- |^\d{1,3}\s?[-–—.)]\s|^[א-י][.)]\s/.test(input)) continue;   // list bullets / numbering are parseLine's job
  const clean = C.cleanItemText(input);
  if (!want.length) { ok(clean === '' || !C.parseLine(input).items.length, `cleanItemText(${JSON.stringify(input)}) → ${JSON.stringify(clean)}, want ''`); continue; }
  if (want.length !== 1 || /^\p{Extended_Pictographic}/u.test(input)) continue;
  const r = C.parseQuantity(clean);
  ok(same([r.name, r.qty], want[0]), `cleanItemText(${JSON.stringify(input)}) → ${JSON.stringify(clean)} → ${JSON.stringify([r.name, r.qty])}, want ${JSON.stringify(want[0])}`);
}

console.log('cleanItemText: edge cases');
const eq = (a, b, m) => ok(a === b, `${m}: got ${JSON.stringify(a)}, want ${JSON.stringify(b)}`);
eq(C.cleanItemText(''), '', 'empty');
eq(C.cleanItemText(null), '', 'null');
eq(C.cleanItemText('   '), '', 'blank');
eq(C.cleanItemText('תודה!'), '', 'thanks only');
eq(C.cleanItemText('אולי גם'), '', 'hedges only');
eq(C.cleanItemText('עוד 2'), 'עוד 2', 'under 2 letters left → input unchanged');
eq(C.cleanItemText('תביא חלב'), 'חלב', 'request word');
eq(C.cleanItemText('  ואולי   תביא  כם   כרעיים '), 'כרעיים', 'extra spaces');
eq(C.cleanItemText('חלב?'), 'חלב', 'question mark');
eq(C.cleanItemText('יש לנו חלב?'), 'חלב', '"יש לנו" + question');
// filler around food emoji: the emoji are the item (parseLine only; cleanItemText drops emoji from text)
ok(same(C.parseLine('תביא 🍅🍅🍅').items.map(i => [i.name, i.qty]), [['🍅', '3']]), 'parseLine("תביא 🍅🍅🍅") → 🍅 ×3');
ok(same(C.parseLine('תודה ❤️').items, []), 'parseLine("תודה ❤️") → no item');

console.log('parseQuantity: unchanged rules');
const pq = (s, name, qty) => { const r = C.parseQuantity(s); ok(r.name === name && r.qty === qty, `parseQuantity(${JSON.stringify(s)}) → ${JSON.stringify(r)}`); };
pq('2 עגבניות', 'עגבניות', '2');
pq('חלב x3', 'חלב', '3');
pq('3x חלב', 'חלב', '3');
pq('חלב ×2', 'חלב', '2');
pq('בשר טחון 2 ק"ג', 'בשר טחון', '2 ק"ג');
pq('500 גרם גבינה', 'גבינה', '500 גרם');
pq('קולה 1.5', 'קולה 1.5', '');
pq('1.5 ליטר חלב', '1.5 ליטר חלב', '');
pq('שמנת 38', 'שמנת 38', '');
pq('פיתות 20', 'פיתות', '20');
pq('פיתות 21', 'פיתות 21', '');
pq('', '', '');

console.log('splitParts: attach a count to the item before it');
// a dash / colon between name and amount is a separator, not part of the name (live report, 2026-12-04)
pq('עגבניות – 1 ק"ג', 'עגבניות', '1 ק"ג');
pq('אבוקדו – 500 גרם', 'אבוקדו', '500 גרם');
pq('לחם פרוס - 750 גרם', 'לחם פרוס', '750 גרם');
pq('חלב: 2', 'חלב', '2');
pq('1 ק"ג — בצל', 'בצל', '1 ק"ג');
pq('תפוחי אדמה –', 'תפוחי אדמה', '');
pq('קוקה-קולה 1.5', 'קוקה-קולה 1.5', '');
const sp = C.splitParts('טונה, 4 קופסאות, חלב');
ok(sp.length === 2 && sp[0].attached && sp[0].qty === '4 קופסאות' && sp[1].raw.trim() === 'חלב', `splitParts → ${JSON.stringify(sp)}`);
const sp2 = C.splitParts('צריך עגבניות ומלפפונים');
ok(sp2.length === 2 && sp2[1].raw === 'מלפפונים', `splitParts ו → ${JSON.stringify(sp2)}`);
ok(C.splitParts('קולה 1,5').length === 1, 'a decimal comma does not split');

console.log('isHeaderLine: titles vs items');
for (const t of ['רשימת קניות לסופר', '*לסופר:*', '**ירקות**', '-----', 'מוצרי חלב']) ok(C.isHeaderLine(t), `isHeaderLine(${JSON.stringify(t)})`);
for (const t of ['ירקות', 'חלב', 'נרות לשבת', 'קניה', 'במבה x2']) ok(!C.isHeaderLine(t), `!isHeaderLine(${JSON.stringify(t)})`);
// a title with a date or a day; a bare aisle word wrapped in chat bold
for (const t of ['רשימת קניות 4.12', 'קניות 4/12', 'קניות ליום שישי', 'רשימת קניות - שבוע הבא', 'קניות לשבת 4.12.26', 'רשימת קניות (4.12)', 'קניות יום ו׳', '*בשר*', '_ירקות_'])
  ok(C.isHeaderLine(t), `isHeaderLine(${JSON.stringify(t)})`);
for (const t of ['*חלב*', 'שישית מים', 'יין לשבת']) ok(!C.isHeaderLine(t), `!isHeaderLine(${JSON.stringify(t)})`);
// more ways to date a title: a day letter with no geresh, a date range, a month, the weekend, a holiday, a bracketed
// day, a date first, a closing dot; a line of a day or a date alone
for (const t of ['קניות יום ה', 'קניות לשבוע 13.12-19.12', 'רשימת קניות 4 בדצמבר', 'קניות לסופ"ש', 'רשימת קניות לפסח', 'קניות לראש השנה',
  'קניות (יום חמישי)', '04/12/2026 רשימת קניות', 'רשימת קניות 4.12.', 'קניות שבוע 49', 'רשימת קניות מעודכנת', 'יום שישי', '*יום שישי*', '4.12'])
  ok(C.isHeaderLine(t), `isHeaderLine(${JSON.stringify(t)})`);
for (const t of ['חלה לשבת', 'מצות לפסח', 'סופגניות לחנוכה', 'שוק עוף', 'ראש כרוב', 'שישיה מים', 'שלישיית משחת שיניים', 'לקנות חלב', 'שני קילו עגבניות', 'מרס', 'במבה 2'])
  ok(!C.isHeaderLine(t), `!isHeaderLine(${JSON.stringify(t)})`);

console.log('parseLine: titles before a colon, chat formatting, pack words');
const pl = (line, want) => { const got = C.parseLine(line).items.map(i => i.name + (i.qty ? '|' + i.qty : '')); ok(same(got, want), `parseLine(${JSON.stringify(line)}) → ${JSON.stringify(got)}, want ${JSON.stringify(want)}`); };
pl('לסופר: חלב, לחם', ['חלב', 'לחם']);
pl('ירקות: עגבניות, מלפפונים', ['עגבניות', 'מלפפונים']);
pl("מוצרי חלב: קוטג׳, גבינה", ["קוטג׳", 'גבינה']);
pl('*לסופר:* חלב', ['חלב']);
pl('רשימת קניות 4.12: במבה', ['במבה']);
pl('חלב: 2', ['חלב|2']);
pl('עוף: 2 ק"ג', ['עוף|2 ק"ג']);
eq(C.stripHeaderPrefix('בשר: טחון'), 'בשר: טחון', 'stripHeaderPrefix: "בשר:" stays part of the product (a bare "טחון" is not one)');
// a day or a holiday before a colon heads the items after it
pl('שישי: חלה, יין', ['חלה', 'יין']);
pl('יום שישי: חלה', ['חלה']);
pl('לשבת: 2 חלות', ['חלות|2']);
pl('קניות ליום ה: במבה', ['במבה']);
pl('*חלב*', ['חלב']);
pl('_חלב_', ['חלב']);
pl('~לחם~', ['לחם']);
pl('_חלב 3%_ x2', ['חלב 3%|2']);
pl('קולה 6*1.5', ['קולה 6*1.5']);
pl('חלב x2', ['חלב|2']);
pl('חלב 3%', ['חלב 3%']);
pl('2 שישיות מים', ['שישיות מים|2']);
pl('שישית מירינדה x2', ['שישית מירינדה|2']);
pl('מים 2 שישיות', ['שישיות מים|2']);
pl('מים – 3 שישיות', ['שישיות מים|3']);
eq(C.stripHeaderPrefix('לסופר: חלב'), 'חלב', 'stripHeaderPrefix: a stored "title: item"');
eq(C.stripHeaderPrefix('חלב: 2'), 'חלב: 2', 'stripHeaderPrefix: an item before a colon stays');
eq(C.unwrapChatMarks('_חלב_ ו~לחם~'), 'חלב ו~לחם~', 'unwrapChatMarks: only a pair at word edges');
// the add bar parses one part with no parseLine: chat marks go there too
for (const [t, want] of [['_לחם_', 'לחם|'], ['~קולה~', 'קולה|'], ['*שישית מירינדה* x2', 'שישית מירינדה|2']]) {
  const r = C.parsePart({ raw: t, qty: null, attached: false });
  eq(r.name + '|' + r.qty, want, `parsePart(${JSON.stringify(t)})`);
}

console.log('parseLine: an item word before a colon, dash titles, numbered titles');
// a kept aisle word ("בשר") before another aisle's item: the item alone; before a cut of its own: one name
pl('בשר: עוף', ['עוף']);
pl('בשר: 2 ק"ג עוף', ['עוף|2 ק"ג']);
pl('בשר: טחון', ['בשר טחון']);
pl('עוף: חזה', ['עוף חזה']);
pl('בשר: בשר טחון', ['בשר טחון']);
eq(C.stripHeaderPrefix('בשר: עוף'), 'עוף', 'stripHeaderPrefix: "בשר: עוף" (stored by an older client) is the chicken');
// a product word before a colon starts the name; a pack word alone after it names the pack
pl('שמן: זית', ['שמן זית']);
pl('גבינה: צהובה', ['גבינה צהובה']);
pl('מים: שישייה', ['שישיית מים']);
pl('מים: 2 שישיות', ['שישיות מים|2']);
// …but only a product word: a person or a remark before a colon is left as typed
pl('אמא: חלב', ['אמא: חלב']);
pl('חשוב: חלב', ['חשוב: חלב']);
// a title before a spaced dash, as before a colon
pl('לסופר - חלב, לחם', ['חלב', 'לחם']);
pl('יום שישי - חלה', ['חלה']);
pl('ירקות – עגבניות, מלפפון', ['עגבניות', 'מלפפון']);
eq(C.stripHeaderPrefix('לסופר - חלב'), 'חלב', 'stripHeaderPrefix: a stored "title - item"');
// …never an item's own dash
pl('קולה - 2', ['קולה|2']);
pl('חלב - 3%', ['חלב - 3%']);
pl('גבינה - צהובה', ['גבינה - צהובה']);
pl('בשר - טחון', ['בשר - טחון']);
pl('קוקה - קולה', ['קוקה - קולה']);
eq(C.stripHeaderPrefix('חלב - 3%'), 'חלב - 3%', 'stripHeaderPrefix: an item with a dash stays');
// a numbered list title
for (const t of ['רשימת קניות #2', "קניות מס' 3", 'רשימה מספר 2']) ok(C.isHeaderLine(t), `isHeaderLine(${JSON.stringify(t)})`);
for (const t of ['סוללות #2', 'מס הכנסה']) ok(!C.isHeaderLine(t), `!isHeaderLine(${JSON.stringify(t)})`);

console.log('parseQuantity: "בקבוקי" before a drink is the container');
pq('6 בקבוקי מים מינרלים 1.5 ליטר', 'מים מינרלים 1.5 ליטר', '6 בקבוקים');
pq('שישה בקבוקי מים', 'מים', '6 בקבוקים');
pq('3 בקבוקי מי עדן', 'מי עדן', '3 בקבוקים');
pq('2 בקבוקי יין', 'יין', '2 בקבוקים');
pq('בקבוקי מים 6', 'מים', '6');
pq('בקבוקי קולה', 'קולה', '');
// …but bottles that are the product stay, and so does a single "בקבוק" (a hot-water bottle is a product)
pq('2 בקבוקי תינוק', 'בקבוקי תינוק', '2');
pq('בקבוקי תינוק', 'בקבוקי תינוק', '');
pq('בקבוק מים חמים', 'בקבוק מים חמים', '');
pq('2 בקבוקי מים חמים', 'בקבוקי מים חמים', '2');
pl('- 2 בקבוקי קולה', ['קולה|2 בקבוקים']);

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
