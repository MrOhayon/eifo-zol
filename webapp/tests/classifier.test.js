// Unit tests for web/js/categories.js (classifier engine) and catalog/build-dictionary.js.
// Uses a small inline fixture dictionary — does not depend on the real (big) dictionary.
// Run: node tests/classifier.test.js
'use strict';
const path = require('path');
const fs = require('fs');
const os = require('os');
const vm = require('vm');
const { execFileSync } = require('child_process');

const ROOT = path.join(__dirname, '..');
const ENGINE_FILE = path.join(ROOT, 'web', 'js', 'categories.js');
const Default = require(ENGINE_FILE);

let pass = 0, fail = 0;
const ok = (c, m) => { if (c) { pass++; console.log('  ✓', m); } else { fail++; console.log('  ✗', m); } };
const eq = (a, b, m) => ok(a === b, `${m}${a === b ? '' : `  (got ${JSON.stringify(a)}, want ${JSON.stringify(b)})`}`);

const FIXTURE = {
  group: 'fixture',
  categories: {
    produce_veg: { terms: ['עגבניה', 'עגבניות', 'מלפפון', 'בצל', 'שום', 'תפוח אדמה', 'תפוחי אדמה', 'תפו"א', 'תירס', 'קלח תירס', 'אפונה', 'שעועית ירוקה'] },
    produce_fruit: { terms: ['תפוח', 'תפוחים', 'תפוז', 'תפוזים', 'בננה', 'תמר'] },
    dried_nuts: { terms: ['תמרים', 'שקדים', 'צימוקים'] },
    bakery: { terms: ['לחם', 'לחמניות', 'פיתות'] },
    deli_salads: { terms: ['חומוס', 'סלט חצילים'] },
    dairy_eggs: { terms: ['חלב', 'קוטג\'', 'גבינה צהובה', 'שמנת לבישול', 'ביצים', 'יוגורט חלבון', 'משקה חלבון'], brands: ['תנובה'] },
    meat: { terms: ['חזה עוף', 'בשר טחון', 'עוף'] },
    fish: { terms: ['סלמון'] },
    frozen: { terms: ['פיצה קפואה', 'בצק עלים'] },
    dry_goods: { terms: ['פסטה', 'אורז', 'חומוס יבש', 'גרגרי חומוס'] },
    canned: { terms: ['טונה', 'תירס שימורים', 'חלב קוקוס', 'רסק עגבניות'] },
    baking: { terms: ['קמח', 'פירורי לחם', 'שוקולד לאפייה', 'שבבי שוקולד', 'נייר אפייה בכלל לא פה'] },
    sauces_spices: { terms: ['מלח', 'רוטב', 'שמן זית', 'טחינה גולמית', 'פלפל שחור'] },
    breakfast_spreads: { terms: ['חמאת בוטנים', 'קורנפלקס'] },
    snacks_sweets: { terms: ['שוקולד', 'חטיף', 'עוגיות'], brands: ['במבה', 'ביסלי', 'חלב'] /* "חלב" brand clash: term must win */ },
    coffee_tea: { terms: ['קפה', 'תה'] },
    drinks: { terms: ['מיץ', 'מים', 'קולה'] },
    cleaning: { terms: ['אקונומיקה', 'לח' /* synthetic: makes sure מלח is NOT prefix-stripped to לח */] },
    paper_disposable: { terms: ['נייר טואלט', 'נייר אפייה', 'נייר כסף'] },
    hygiene: { terms: ['שמפו', 'אבקת חלבון'] },
    home: { terms: ['שקית', 'שקיות', 'תבנית'] },
    pets: { terms: ['אוכל לחתולים'] }
  }
};
const C = Default.create(FIXTURE);
const cls = t => C.classify(t).id;

console.log('# API surface');
for (const k of ['CATEGORIES', 'normalize', 'classify', 'byId', 'idForName', 'sortKey', 'suggest', 'create']) ok(k in Default, `exports ${k}`);
eq(Default.CATEGORIES.length, 24, '24 categories');
ok(Default.CATEGORIES.every((c, i) => c.order === i + 1 && c.id && c.name && c.emoji), 'categories ordered 1..24 with id/name/emoji');
eq(Default.CATEGORIES[23].id, 'other', 'last is other');
eq(C.byId('canned').name, 'שימורים', 'byId canned');
eq(C.byId('nope'), null, 'byId unknown → null');
eq(C.byId(null), null, 'byId null → null');

console.log('# normalize');
eq(C.normalize('חָלָב'), 'חלב', 'strips niqqud');
eq(C.normalize('קוטג׳'), C.normalize("קוטג'"), 'geresh ׳ == \'');
eq(C.normalize('קוטג’'), 'קוטג', 'curly apostrophe removed');
eq(C.normalize('תפו"א'), 'תפוא', 'gershayim " removed');
eq(C.normalize('תפו״א'), 'תפוא', 'gershayim ״ removed');
eq(C.normalize("תפו''א"), 'תפוא', "double apostrophe '' removed");
eq(C.normalize('תפו“א'), 'תפוא', 'curly double quote removed');
eq(C.normalize('שמן'), 'שמנ', 'final letters unified (ן→נ)');
eq(C.normalize('ךםןףץ'), 'כמנפצ', 'all final letters');
eq(C.normalize('3 ק"ג עגבניות'), 'עגבניות', 'quantity 3 ק"ג');
eq(C.normalize('3 ק״ג עגבניות'), 'עגבניות', 'quantity 3 ק״ג');
eq(C.normalize('עגבניות 3 קג'), 'עגבניות', 'quantity at end');
eq(C.normalize('1 ליטר חלב'), 'חלב', '1 ליטר');
eq(C.normalize('1.5 ליטר מים'), 'מימ', '1.5 ליטר');
eq(C.normalize('חלב x2'), 'חלב', 'x2');
eq(C.normalize('חלב X2'), 'חלב', 'X2');
eq(C.normalize('2x חלב'), 'חלב', '2x');
eq(C.normalize('טונה ×3'), 'טונה', '×3');
eq(C.normalize('טונה * 4'), 'טונה', '* 4');
eq(C.normalize('חלב 3%'), 'חלב', '3%');
eq(C.normalize('יוגורט 1.5% שומן'), 'יוגורט שומנ', '1.5%');
eq(C.normalize('גבינה 5 אחוז'), 'גבינה', '5 אחוז');
eq(C.normalize('500 גרם גבינה צהובה'), 'גבינה צהובה', '500 גרם');
eq(C.normalize('500גרם גבינה'), 'גבינה', '500גרם glued');
eq(C.normalize('שמן זית 750 מ"ל'), 'שמנ זית', '750 מ"ל');
eq(C.normalize("4 יח' יוגורט"), 'יוגורט', "4 יח'");
eq(C.normalize('2 חבילות פסטה'), 'פסטה', '2 חבילות');
eq(C.normalize('חצי קילו בשר טחון'), 'בשר טחונ', 'חצי קילו');
eq(C.normalize('קילו עגבניות'), 'עגבניות', 'lone קילו');
eq(C.normalize('2 לחמים'), 'לחמימ', 'number not eating a following ל-word');
eq(C.normalize('ל 2'), 'ל', 'lone ל kept (only stripped next to a number)');
eq(C.normalize('חציל'), 'חציל', 'חציל is not חצי + ל');
eq(C.normalize('חציל לבן'), 'חציל לבנ', 'חציל לבן kept');
eq(C.normalize('חצי עוף'), 'חצי עופ', 'number word without unit kept');
eq(C.normalize('שני ליטר חלב'), 'חלב', 'number word + unit stripped');
eq(C.normalize('שתי חבילות פסטה'), 'פסטה', 'שתי חבילות stripped');
eq(C.normalize('גבינה 9% 250 גר\''), 'גבינה', 'percent + grams');
eq(C.normalize('🥛 חלב 🐄'), 'חלב', 'emoji stripped');
eq(C.normalize('‏גבינה‏ ‫צהובה‬'), 'גבינה צהובה', 'bidi marks stripped');
eq(C.normalize('  חלב   ,  ביצים!! '), 'חלב ביצימ', 'punctuation + spaces collapsed');
eq(C.normalize('חד-פעמי'), 'חד פעמי', 'hyphen → space');
eq(C.normalize('חד־פעמי'), 'חד פעמי', 'maqaf → space');
eq(C.normalize('Coca Cola'), 'coca cola', 'latin lowercased');
eq(C.normalize('7UP'), '7up', 'alnum brand kept');
eq(C.normalize(null), '', 'null → ""');
eq(C.normalize(undefined), '', 'undefined → ""');
eq(C.normalize(42), '', 'number → "" (bare number)');
eq(C.normalize({}), 'object object', 'object does not throw');
eq(C.normalize(''), '', 'empty');

console.log('# classify basics');
let r = C.classify('חלב');
eq(r.id, 'dairy_eggs', 'חלב → dairy (term beats brand clash)');
eq(r.confidence, 1, 'exact full-text → confidence 1');
eq(r.matched, 'חלב', 'matched term reported');
eq(r.name, 'מוצרי חלב וביצים', 'name filled');
eq(r.emoji, '🥛', 'emoji filled');
r = C.classify('משהו לא קיים בכלל');
eq(r.id, 'other', 'unknown → other');
eq(r.confidence, 0, 'unknown confidence 0');
eq(r.matched, null, 'unknown matched null');
for (const bad of [null, undefined, '', 0, 12, {}, [], () => 1, Symbol.iterator]) {
  let x; try { x = C.classify(bad); } catch (e) { x = null; }
  ok(x && x.id === 'other' && x.confidence === 0, `classify(${typeof bad === 'symbol' ? 'symbol' : JSON.stringify(bad)}) → other, no throw`);
}
ok(C.classify('א'.repeat(20000)).id === 'other', 'very long input does not throw');
const r1 = C.classify('חלב'); r1.id = 'hacked'; eq(C.classify('חלב').id, 'dairy_eggs', 'result objects are copies (cache safe)');

console.log('# specificity');
eq(cls('תפוח אדמה'), 'produce_veg', 'תפוח אדמה → veg');
eq(cls('תפוח'), 'produce_fruit', 'תפוח → fruit');
eq(cls('2 קג תפוחי אדמה'), 'produce_veg', 'תפוחי אדמה with quantity → veg');
eq(cls('תפו״א'), 'produce_veg', 'תפו״א → veg');
eq(cls('פירורי לחם'), 'baking', 'פירורי לחם → baking (beats לחם)');
eq(cls('לחם'), 'bakery', 'לחם → bakery');
eq(cls('חלב קוקוס'), 'canned', 'חלב קוקוס → canned (phrase beats חלב)');
eq(cls('שוקולד לאפייה'), 'baking', 'שוקולד לאפייה → baking');
eq(cls('שוקולד'), 'snacks_sweets', 'שוקולד → snacks');
eq(cls('תירס שימורים'), 'canned', 'תירס שימורים → canned');
eq(cls('קלח תירס'), 'produce_veg', 'קלח תירס → veg');
eq(cls('חומוס'), 'deli_salads', 'חומוס → deli');
eq(cls('חומוס יבש'), 'dry_goods', 'חומוס יבש → dry goods');
eq(cls('נייר אפייה'), 'paper_disposable', 'נייר אפייה → paper');
eq(cls('שמנת לבישול'), 'dairy_eggs', 'שמנת לבישול → dairy');
eq(cls('אבקת חלבון'), 'hygiene', 'אבקת חלבון → hygiene');
eq(cls('משקה חלבון'), 'dairy_eggs', 'משקה חלבון → dairy');

console.log('# head-noun tie (earliest token wins between equal single-word matches)');
eq(cls('רוטב עגבניות'), 'sauces_spices', 'רוטב עגבניות → sauces (not veg)');
eq(cls('מיץ תפוזים'), 'drinks', 'מיץ תפוזים → drinks (not fruit)');
eq(cls('עוגיות שוקולד'), 'snacks_sweets', 'עוגיות שוקולד → snacks');
eq(cls('קמח תירס'), 'baking', 'קמח תירס → baking');
eq(cls('רסק עגבניות'), 'canned', 'רסק עגבניות → canned (phrase)');

console.log('# prefixes');
eq(cls('והחלב'), 'dairy_eggs', 'והחלב');
eq(cls('ובמבה'), 'snacks_sweets', 'ובמבה (brand with prefix)');
eq(cls('לטונה'), 'canned', 'לטונה');
eq(cls('ושלחם'), 'bakery', 'ושלחם (3 prefix letters)');
eq(cls('וחלב קוקוס'), 'canned', 'prefix on first word of phrase');
eq(cls('מלח'), 'sauces_spices', 'מלח is not stripped to לח');
eq(cls('בצל'), 'produce_veg', 'בצל matches as itself');
eq(cls('שום'), 'produce_veg', 'שום matches as itself');
eq(cls('הקוטג׳'), 'dairy_eggs', 'הקוטג׳');

console.log('# spelling variants / plurals / typos');
eq(cls('קוטג'), 'dairy_eggs', 'קוטג without geresh');
eq(cls('קוטגי'), 'dairy_eggs', 'קוטגי (typo/extra letter)');
eq(cls('בננות'), 'produce_fruit', 'בננות (plural not in dict) → morph');
eq(cls('מלפפונים'), 'produce_veg', 'מלפפונים → morph');
eq(cls('מלפפן'), 'produce_veg', 'מלפפן (missing ו) → loose');
eq(cls('עגבנייה'), 'produce_veg', 'עגבנייה (double י) → loose');
eq(cls('שוקולאד'), 'snacks_sweets', 'שוקולאד → typo');
eq(cls('קורנפלקסס'), 'breakfast_spreads', 'קורנפלקסס → typo');
const partial = C.classify('מלפ');
eq(partial.id, 'produce_veg', 'unfinished word מלפ → veg');
ok(partial.confidence > 0 && partial.confidence < 0.6, 'unfinished word has low confidence: ' + partial.confidence);
ok(C.classify('מלפפן').confidence < C.classify('מלפפון').confidence, 'loose match has lower confidence than exact');
ok(C.classify('והחלב').confidence < 1, 'prefix-stripped match < 1');

console.log('# quantities / noise around items');
eq(cls('3 ק"ג עגבניות'), 'produce_veg', '3 ק"ג עגבניות');
eq(cls('חלב x2'), 'dairy_eggs', 'חלב x2');
eq(cls('חלב 3%'), 'dairy_eggs', 'חלב 3%');
eq(cls('1.5 ליטר מים'), 'drinks', '1.5 ליטר מים');
eq(cls('🍌 בננה'), 'produce_fruit', 'emoji + בננה');
eq(cls('‏טונה‏'), 'canned', 'RLM marks + טונה');
eq(cls('טונה בשמן'), 'canned', 'טונה בשמן (extra words)');
r = C.classify('טונה בשמן');
ok(r.confidence > 0 && r.confidence < 1, 'partial coverage confidence in (0,1): ' + r.confidence);

console.log('# containers & modifiers');
eq(cls('שקית חלב'), 'dairy_eggs', 'שקית חלב → dairy (container word ignored)');
eq(cls('תבנית ביצים'), 'dairy_eggs', 'תבנית ביצים → dairy');
eq(cls('שקיות'), 'home', 'שקיות alone → home');
eq(cls('אפונה קפואה'), 'frozen', 'אפונה קפואה → frozen (modifier)');
eq(cls('חזה עוף קפוא'), 'frozen', 'חזה עוף קפוא → frozen');
eq(cls('פיצה קפואה'), 'frozen', 'פיצה קפואה → frozen (phrase)');
eq(cls('אפונה בקופסה'), 'canned', 'אפונה בקופסה → canned');
eq(cls('תמר'), 'produce_fruit', 'תמר → fruit');
eq(cls('תמרים'), 'dried_nuts', 'תמרים → dried');
eq(cls('תפוח מיובש'), 'dried_nuts', 'תפוח מיובש → dried (modifier)');
eq(cls('שקדים לאפייה'), 'baking', 'שקדים לאפייה → baking (modifier)');
eq(cls('נייר טואלט קפוא'), 'paper_disposable', 'frozen modifier does not move non-food');
eq(cls('קפוא'), 'frozen', 'modifier alone → frozen');
eq(cls('שימורי אפרסק'), 'canned', 'שימורי X → canned');
eq(cls('מלפפונים חמוצים'), 'canned', 'pickled veg → canned');
eq(cls('אבקת שום'), 'sauces_spices', 'אבקת שום → spices');
eq(cls('אבקת חלבון'), 'hygiene', 'אבקת חלבון phrase not affected by אבקת modifier');

console.log('# weak matching stays conservative');
{
  const W = Default.create({ categories: {
    baby: { terms: ['פטמה', 'מוצצים'] }, dried_nuts: { terms: ['אגוז'] }, produce_veg: { terms: ['גמבה', 'כרישה'] },
    paper_disposable: { terms: ['לפחים', 'כוסיות'] }, home: { terms: ['קולפן'] }, breakfast_spreads: { terms: ['ריבה'] },
    snacks_sweets: { terms: ['כוסיית'] }
  } });
  eq(W.classify('פסטה').id, 'other', '4-letter near-miss (פסטה/פטמה) is not fuzzy-matched');
  eq(W.classify('אורז').id, 'other', 'אורז/אגוז not fuzzy-matched');
  eq(W.classify('במבה').id, 'other', 'במבה/גמבה not fuzzy-matched');
  eq(W.classify('פרחים').id, 'other', 'distance-2 (פרחים/לפחים) rejected');
  eq(W.classify('קופון').id, 'other', 'distance-2 (קופון/קולפן) rejected');
  eq(W.classify('חמוצים').id, 'other', 'distance-2 (חמוצים/מוצצים) rejected');
  eq(W.classify('כרישת').id, 'produce_veg', 'construct form (כרישת → כרישה) via morph');
  eq(W.classify('ריבת תות').id, 'breakfast_spreads', 'ריבת → ריבה');
  eq(W.classify('כוסיאת').id, 'other', 'ambiguous typo (כוסיות / כוסיית in 2 aisles) → other');
}

console.log('# idForName / sortKey');
eq(C.idForName('ירקות'), 'produce_veg', 'ירקות');
eq(C.idForName('פירות'), 'produce_fruit', 'פירות');
eq(C.idForName('מוצרי חלב'), 'dairy_eggs', 'legacy מוצרי חלב');
eq(C.idForName('משקאות חלבון'), 'dairy_eggs', 'legacy משקאות חלבון');
eq(C.idForName('מקפיא'), 'frozen', 'legacy מקפיא');
eq(C.idForName('חומרי ניקוי'), 'cleaning', 'legacy חומרי ניקוי');
eq(C.idForName('נלווים'), 'other', 'legacy נלווים');
eq(C.idForName('שונות'), 'other', 'שונות');
eq(C.idForName('פסטה, אורז וקטניות'), 'dry_goods', 'name with comma');
eq(C.idForName('פסטה אורז וקטניות'), 'dry_goods', 'name without comma');
eq(C.idForName('נייר וחד-פעמי'), 'paper_disposable', 'name with hyphen');
eq(C.idForName(' ירקות '), 'produce_veg', 'padded name');
eq(C.idForName('canned'), 'canned', 'id accepted');
eq(C.idForName('דברים של סבתא'), null, 'custom → null');
eq(C.idForName(''), null, 'empty → null');
eq(C.idForName(null), null, 'null → null');
eq(C.sortKey('ירקות'), 1, 'sortKey ירקות 1');
eq(C.sortKey('חיות מחמד'), 23, 'sortKey pets 23');
eq(C.sortKey('מקפיא'), 9, 'sortKey legacy מקפיא 9');
eq(C.sortKey('דברים של סבתא'), 50, 'sortKey custom 50');
eq(C.sortKey('שונות'), 99, 'sortKey other 99');
eq(C.sortKey('נלווים'), 99, 'sortKey legacy other 99');
eq(C.sortKey(''), 99, 'sortKey empty 99');
eq(C.sortKey(undefined), 99, 'sortKey undefined 99');
const names = ['נלווים', 'משהו מותאם', 'חומרי ניקוי', 'ירקות', 'מוצרי חלב', 'פירות'];
eq(names.slice().sort((a, b) => C.sortKey(a) - C.sortKey(b)).join('|'), 'ירקות|פירות|מוצרי חלב|חומרי ניקוי|משהו מותאם|נלווים', 'sorting legacy list by aisle');

console.log('# suggest');
let s = C.suggest('תפו');
ok(Array.isArray(s) && s.length > 0, 'suggest returns array');
eq(s[0].term, 'תפוח', 'shortest first (תפוח / תפוז same length: dictionary order breaks tie)');
ok(s.every(x => x.term && x.id), 'items have term + id');
ok(s.some(x => x.term === 'תפוח אדמה' && x.id === 'produce_veg'), 'multi-word term included');
ok(!C.suggest('במ').some(x => x.term === 'במבה'), 'brands not suggested');
eq(C.suggest('תפו', 2).length, 2, 'limit respected');
eq(C.suggest('').length, 0, 'empty prefix → []');
eq(C.suggest(null).length, 0, 'null prefix → []');
eq(C.suggest('זזזז').length, 0, 'no match → []');
s = C.suggest('שמ');
ok(s.some(x => x.term === 'שמן זית'), 'final-letter-insensitive prefix (שמ → שמן זית)');
s = C.suggest('שמן');
ok(s.some(x => x.term === 'שמן זית'), 'typed final letter still matches (שמן → שמן זית)');
eq(C.suggest('חלב')[0].term, 'חלב', 'exact match first');

console.log('# empty / malformed data');
for (const [label, d] of [['null', null], ['{}', {}], ['bad shapes', { terms: 'x', brands: 5, categories: 7 }], ['unknown ids', { terms: { nope: ['חלב'] } }], ['array', [FIXTURE, null, 3]]]) {
  let E; try { E = Default.create(d); } catch (e) { E = null; }
  ok(E && typeof E.classify === 'function', `create(${label}) works`);
  if (label !== 'array') ok(E && E.classify('חלב').id === 'other' && E.suggest('ח').length === 0, `create(${label}) → everything other`);
  else ok(E && E.classify('חלב').id === 'dairy_eggs', 'create([files]) merges dictionary files');
}
const flat = Default.create({ terms: { dairy_eggs: ['חלב'] }, brands: { snacks_sweets: ['במבה'] } });
eq(flat.classify('במבה').id, 'snacks_sweets', 'generated-data shape {terms, brands} accepted');

console.log('# UMD in a browser-like context');
{
  const src = fs.readFileSync(ENGINE_FILE, 'utf8');
  const win = { ShopCategoryData: { terms: { canned: ['טונה'] } } };
  win.window = win; win.self = win;
  vm.createContext(win);
  vm.runInContext(src, win);
  ok(win.ShopCategories && typeof win.ShopCategories.classify === 'function', 'window.ShopCategories defined');
  eq(win.ShopCategories && win.ShopCategories.classify('טונה').id, 'canned', 'uses window.ShopCategoryData');
  const bare = {}; bare.window = bare; vm.createContext(bare);
  vm.runInContext(src, bare);
  eq(bare.ShopCategories && bare.ShopCategories.classify('טונה').id, 'other', 'works with no category-data loaded');
}

console.log('# aisle rules (flavour, audience, storage brands, prepared food)');
{
  const R = Default.create({
    categories: {
      produce_veg: { terms: ['חציל', 'פטריות', 'פלפל', 'שעועית ירוקה', 'עשבי תיבול'] },
      produce_fruit: { terms: ['תפוח', 'תפוח עץ', 'תות', 'אבטיח'] },
      dried_nuts: { terms: ['גרעינים', 'צימוקים'] },
      bakery: { terms: ['עוגה'] },
      deli_salads: { terms: ['סלט', 'חומוס'] },
      dairy_eggs: { terms: ['יוגורט', 'חלב'], brands: ['יטבתה'] },
      meat: { terms: ['שניצל', 'עוף', 'חזה הודו', 'פילה עוף'] },
      fish: { terms: ['טונה'] },
      frozen: { terms: ['גלידה'], brands: ['סנפרוסט'] },
      dry_goods: { terms: ['שעועית לבנה', 'פסטה', 'אטריות'], brands: ['סוגת'] },
      canned: { terms: ['תירס'], brands: ['ויליגר'] },
      sauces_spices: { terms: ['מלח', 'רוטב'] },
      snacks_sweets: { terms: ['חטיף'] },
      drinks: { terms: ['משקה', 'מוגז', 'קולה'] },
      baby: { terms: ['מחית'], brands: ['מטרנה'] },
      cleaning: { terms: ['מרכך'] },
      hygiene: { terms: ['שמפו', 'קרם'] },
      pets: { terms: ['חתול'], brands: ['פרמיו'] }
    }
  });
  const r = t => R.classify(t).id;
  eq(r('מוגז בטעם אבטיח'), 'drinks', 'flavour clause: מוגז בטעם אבטיח → drinks');
  eq(r('יוגורט עם תות'), 'dairy_eggs', 'flavour clause: יוגורט עם תות → dairy');
  eq(r('מקלות בטעם תפוח עץ'), 'other', 'only a fruit flavour matched → other, not fruit');
  eq(r('גלידה בטעם עוגה'), 'frozen', 'גלידה בטעם עוגה → frozen');
  eq(r('פילה עוף לחתול'), 'pets', 'audience word לחתול → pets');
  eq(r('פרמיו פילה עוף'), 'pets', 'pets brand outside the match → pets');
  eq(r('מחית לתינוק'), 'baby', 'baby audience');
  eq(r('תפוח מטרנה'), 'baby', 'baby brand → baby');
  eq(r('מרכך לשיער'), 'hygiene', 'מרכך לשיער → hygiene (not fabric softener)');
  eq(r('מרכך'), 'cleaning', 'bare מרכך stays cleaning');
  eq(r('שעועית ירוקה סנפרוסט'), 'frozen', 'frozen brand moves produce to frozen');
  eq(r('פטריות חתוכות ויליגר'), 'canned', 'canned brand moves produce to canned');
  eq(r('חומוס ויליגר'), 'deli_salads', 'canned brand does not move deli hummus');
  eq(r('חומוס 500 גרם סוגת'), 'dry_goods', 'dry-goods brand turns hummus into dry chickpeas');
  eq(r('משקה יטבתה וניל'), 'dairy_eggs', 'dairy brand turns a משקה into dairy');
  eq(r('שעועית לבנה ברוטב עגבניות'), 'canned', 'legumes in sauce → canned');
  eq(r('אטריות עם רוטב גבינה'), 'dry_goods', 'a sauce in the flavour part does not make it canned');
  eq(r('חציל במיונז'), 'deli_salads', 'prepared vegetable → deli');
  eq(r('חזה הודו מעושן'), 'deli_salads', 'smoked turkey breast → deli cold cuts');
  eq(r('שניצל צמחוני'), 'frozen', 'plant-based schnitzel → frozen');
  eq(r('בזיליקום קצוץ וקפוא'), 'frozen', 'frozen word alone (no base match) → frozen');
  eq(r('פלפל קצוץ וקפוא'), 'frozen', 'וקפוא (with ו) still moves to frozen');
  eq(r('תפוח סחוט'), 'drinks', 'squeezed fruit → drinks');
  eq(r('עוגת שוקולד'), 'bakery', 'construct עוגת → עוגה');
  eq(r('גרעיני חמניה עם מלח'), 'dried_nuts', 'construct plural גרעיני + flavour מלח → nuts');
  eq(r('מארז חטיף'), 'snacks_sweets', 'container word is ignored');
  eq(r('מאגדת יוגורט'), 'dairy_eggs', 'מאגדת is a container, not a prefixed word');
  eq(R.normalize('חתוכות400'), 'חתוכות', 'glued number is split and stripped');
  eq(R.normalize('375דגני'), 'דגני', 'number glued before a word');
  eq(R.normalize('תחבושותDM'), 'תחבושות dm', 'Hebrew glued to Latin is split');
  eq(r('בקבוק נירוסטה'), 'home', 'material word alone → home');
  eq(r('כוס קולה זכוכית'), 'home', 'material word זכוכית → home');
  eq(r('שמפו שמן קוקוס'), 'hygiene', 'head noun wins over later phrase');
  eq(r('משהו בלה בלה מלפפ'), 'other', 'no weak (typo/prefix) guesses on long inputs');
}

console.log('# QA fixes (2026-12): purpose words, typo fallback, packaging, head cues, weight / volume / count, brand field');
{
  const Q = Default.create({
    categories: {
      produce_veg: { terms: ['גזר', 'שעועית ירוקה', 'פטריות', 'פטרוזיליה', 'שום'] },
      produce_fruit: { terms: ['בננות', 'תפוחים', 'מנגו'] },
      dried_nuts: { terms: ['צימוקים', 'גרעינים'] },
      dairy_eggs: { terms: ['חלב', 'לבן'], brands: ['יטבתה'] },
      meat: { terms: ['הודו פפריקה', 'שניצל'] },
      deli_salads: { brands: ['יחיעם'] },
      frozen: { brands: ['פורינה מוקפא לא בשימוש', 'ארדו'] },
      sauces_spices: { terms: ['שמן זית', 'ספריי שמן'] },
      snacks_sweets: { terms: ['סוכריות', 'חטיפים', 'שוקולד'] },
      drinks: { terms: ['ספרייט', 'משקה', 'יין'], brands: ['coca cola'] },
      cleaning: { terms: ['מרכך', 'מרכך כביסה'] },
      hygiene: { terms: ['שמפו'], brands: ['סרקל'] },
      home: { terms: ['סכין', 'כוסות'] },
      pets: { brands: ['פורינה'] },
      paper_disposable: { terms: ['שקיות'] }
    }
  });
  const q = (t, o) => Q.classify(t, o).id;
  eq(q('בננות לעוגה'), 'produce_fruit', 'purpose word לעוגה never moves fresh fruit');
  eq(q('גזר לעוגה'), 'produce_veg', 'purpose word לעוגה never moves fresh vegetables');
  eq(q('סוכריות בטעם שוקולד לקישוט'), 'baking', 'לקישוט after a flavour clause still moves sweets to baking');
  eq(q('ספריי'), 'other', 'a known word is never fuzzed / extended into another word (ספריי ≠ ספרייט)');
  eq(q('ספריט'), 'drinks', 'a real typo still matches (ספריט → ספרייט)');
  eq(q('שמן זית בבקבוק זכוכית'), 'sauces_spices', 'material after a container word is packaging, not housewares');
  eq(q('כוסות זכוכית'), 'home', 'control: glass cups stay housewares');
  eq(q('מרכך סרקל'), 'hygiene', 'head cue: מרכך + hair-care brand → conditioner');
  eq(q('סרקל מרכך'), 'hygiene', 'head cue works with the brand first');
  eq(q('מרכך לשיער צבוע'), 'hygiene', 'head cue: hair words');
  eq(q('מרכך'), 'cleaning', 'bare מרכך stays fabric softener');
  eq(q('מרכך כביסה סרקל'), 'cleaning', 'laundry phrase wins over the hair cue');
  eq(q('שעועית ירוקה 800 גרם'), 'frozen', '400 g+ bag of green beans → frozen');
  eq(q('שעועית ירוקה 200 גרם'), 'produce_veg', 'a light pack stays fresh');
  eq(q('שעועית ירוקה'), 'produce_veg', 'no weight → fresh');
  eq(q('מנגו 1 ליטר'), 'drinks', 'fruit by the litre is juice');
  eq(q('סכין 100 יח'), 'paper_disposable', '100 knives to a pack are disposables');
  eq(q('סכין'), 'home', 'one knife is housewares');
  eq(q('יין לבן'), 'drinks', 'colour word לבן never beats another match');
  eq(q('לבן'), 'dairy_eggs', 'bare לבן is still leben');
  eq(q('Coca-Cola'), 'drinks', 'Latin letters classify');
  eq(q('🍌'), 'produce_fruit', 'emoji alone classifies');
  eq(q('🥛'), 'dairy_eggs', 'emoji results are not cached under the empty key');
  eq(q('חלב 🥛'), 'dairy_eggs', 'words first, emoji only as a fallback');
  eq(q('צימוקים בציפוי שוקולד'), 'snacks_sweets', 'chocolate-coated dried fruit → sweets');
  // manufacturer field
  eq(q('הודו פפריקה', { brand: 'מעדני יחיעם' }), 'deli_salads', 'brand field: cold-cuts maker turns meat into deli');
  eq(q('שניצל', { brand: 'נסטלה פורינה' }), 'pets', 'brand field: pets maker');
  eq(q('שעועית ירוקה', { brand: 'DEJORDIN/ארדו' }), 'frozen', 'brand field: frozen-vegetable maker');
  eq(q('מרכך', { brand: 'פישר מעבדות פרמצבטיות' }), 'hygiene', 'brand field: hair-care maker turns מרכך into conditioner');
  eq(q('פטרוזיליה 25 גרם', { brand: 'א.ל ייצור ושיווק תבלינים' }), 'sauces_spices', 'brand field: spice maker → dried herbs');
  eq(q('שום קלוף 170 גרם', { brand: 'תבליני יוחאי ביטון' }), 'produce_veg', 'brand field: fresh cue keeps peeled garlic fresh');
  eq(q('משקה', { brand: 'מחלבת יטבתה' }), 'dairy_eggs', 'brand field: dairy maker turns משקה into dairy');
  eq(q('חלב', { brand: 'whatever' }), 'dairy_eggs', 'unknown manufacturer changes nothing');
  eq(q('שקיות', { brand: '' }), 'paper_disposable', 'empty brand is ignored');
}

console.log('# classify-catalog.js classifyProduct');
{
  const { classifyProduct } = require(path.join(ROOT, 'catalog', 'classify-catalog.js'));
  const P = Default.create({ categories: {
    baby: { brands: ['האגיס'] }, canned: { terms: ['פול'] }, dry_goods: { terms: ['אטריות'] }, hygiene: { terms: ['מקלונים'] },
    cleaning: { terms: ['נוזל'] }, home: { terms: ['גלילים'] } } });
  eq(classifyProduct(P, { name: 'האגיס פול אפס בנים', names: ['פול אפס בנים לילה 18'] }).id, 'baby', 'the chosen name wins over a confident truncated variant');
  eq(classifyProduct(P, { name: 'אטריות מקלונים', names: ['מקלונים 340 גר'] }).id, 'dry_goods', 'variant only consulted when the name is weak');
  eq(classifyProduct(P, { name: 'משהו', names: ['נוזל משהו'] }).id, 'cleaning', 'variant used when the name gives other');
  eq(classifyProduct(P, { name: 'מ.כביסה בייבי', brand: 'גליל כימיקלים' }).id, 'other', 'name+brand fallback rejects inflected guesses (גליל ≠ גלילים)');
}

console.log('# performance');
{
  // synthetic big dictionary (~12k terms) to approximate the real one
  const letters = 'אבגדהוזחטיכלמנסעפצקרשת';
  let seed = 7; // mulberry32
  const rnd = n => { seed = (seed + 0x6D2B79F5) | 0; let t = Math.imul(seed ^ (seed >>> 15), 1 | seed); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return (((t ^ (t >>> 14)) >>> 0) % n); };
  const word = () => { let w = ''; const L = 3 + rnd(5); for (let i = 0; i < L; i++) w += letters[rnd(letters.length)]; return w; };
  const big = { terms: {} };
  for (const c of Default.CATEGORIES) big.terms[c.id] = Array.from({ length: 500 }, () => rnd(4) ? word() : word() + ' ' + word());
  let t0 = Date.now();
  const E = Default.create(big);
  const buildMs = Date.now() - t0;
  // Hard floors are loose (machines may be loaded); PERF_STRICT=1 enforces the 30k/sec target.
  const STRICT = process.env.PERF_STRICT === '1';
  ok(buildMs < (STRICT ? 1500 : 5000), `index build for ${E.stats.phrases} phrases: ${buildMs}ms`);
  const inputs = Array.from({ length: 30000 }, (_, i) => (i % 3 === 0 ? '2 ק"ג ' : '') + word() + (i % 2 ? ' ' + word() : '') + ' ' + i);
  t0 = Date.now();
  for (const x of inputs) E.classify(x);
  const ms = Date.now() - t0;
  const rate = Math.round(30000 / (ms / 1000));
  ok(rate >= (STRICT ? 30000 : 10000), `30k uncached worst-case lookups in ${ms}ms (${rate}/sec; target 30000${STRICT ? '' : ', floor 10000'})`);
  t0 = Date.now();
  for (let i = 0; i < 30000; i++) C.classify(['חלב', 'עגבניות', 'פירורי לחם', 'והחלב'][i % 4]);
  const cms = Date.now() - t0;
  ok(cms < (STRICT ? 300 : 1500), `30k cached lookups in ${cms}ms`);
}

console.log('# build-dictionary.js');
{
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'shopcat-'));
  const dict = path.join(tmp, 'dict'); fs.mkdirSync(dict);
  fs.writeFileSync(path.join(dict, 'a.json'), JSON.stringify({ group: 'a', categories: { dairy_eggs: { terms: ['חלב', 'קוטג\'', 'קוטג׳'], brands: ['תנובה'] }, nope: { terms: ['x'] } } }));
  fs.writeFileSync(path.join(dict, 'b.json'), JSON.stringify({ group: 'b', categories: { snacks_sweets: { terms: ['חלב', 'במבה'], brands: ['ביסלי'] }, canned: { terms: ['טונה'] } } }));
  fs.writeFileSync(path.join(dict, 'broken.json'), '{ "group": "broken", ');
  fs.writeFileSync(path.join(dict, 'overrides.json'), JSON.stringify({ group: 'overrides', categories: { canned: { terms: ['במבה'] } } }));
  const out = path.join(tmp, 'category-data.js');
  let stdout = '', code = 0;
  try { stdout = execFileSync(process.execPath, [path.join(ROOT, 'catalog', 'build-dictionary.js'), '--in', dict, '--out', out], { encoding: 'utf8' }); }
  catch (e) { code = e.status; stdout = String(e.stdout); }
  eq(code, 0, 'build exits 0 even with a broken file');
  ok(/broken\.json/.test(stdout), 'broken file reported');
  ok(/nope/.test(stdout), 'unknown category id reported');
  ok(/CONFLICTS: 2/.test(stdout), 'conflicts counted (חלב, במבה)');
  ok(/"חלב"\s+KEEP dairy_eggs/.test(stdout), 'first file wins conflict');
  ok(/"במבה"\s+KEEP canned \(overrides\.json\)/.test(stdout), 'overrides.json wins conflict');
  const data = require(out);
  eq(data.terms.dairy_eggs.length, 2, 'same-category duplicates (קוטג\'/קוטג׳) merged');
  ok(!data.terms.snacks_sweets || !data.terms.snacks_sweets.includes('חלב'), 'conflict loser dropped');
  eq(Default.create(data).classify('ביסלי').id, 'snacks_sweets', 'generated data classifies');
  ok(fs.readFileSync(out, 'utf8').startsWith('/* GENERATED'), 'generated header present');
  // empty dir
  const empty = path.join(tmp, 'empty'); fs.mkdirSync(empty);
  const out2 = path.join(tmp, 'empty-data.js');
  execFileSync(process.execPath, [path.join(ROOT, 'catalog', 'build-dictionary.js'), '--in', empty, '--out', out2, '--quiet']);
  eq(Default.create(require(out2)).classify('חלב').id, 'other', 'empty dictionary dir → valid empty data');
  fs.rmSync(tmp, { recursive: true, force: true });
}

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
