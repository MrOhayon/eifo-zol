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
];

console.log(`parseLine: corpus (${CORPUS.length} unique lines) + ${EXTRA.length} guards`);
for (const [input, want] of CORPUS.concat(EXTRA)) {
  const got = C.parseLine(input).items.map(i => [i.name, i.qty]);
  ok(same(got, want), `parseLine(${JSON.stringify(input)}) → ${JSON.stringify(got)}, want ${JSON.stringify(want)}`);
}

console.log('cleanItemText: single items');
for (const [input, want] of CORPUS.concat(EXTRA)) {
  // a line that is one part (no comma / ו split) must clean to text whose quantity parse is the item
  if (C.splitParts(input).length > 1 || /,|^- /.test(input)) continue;      // list bullets are parseLine's job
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

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
