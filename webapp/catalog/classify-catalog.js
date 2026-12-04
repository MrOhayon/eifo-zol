#!/usr/bin/env node
/*
 * classify-catalog.js — turns catalog/out/products.jsonl (from extract.py) into
 * server/data/catalog.json, classifying every product with the app's own classifier
 * (web/js/categories.js), so the catalog and the shopping list use the same aisles.
 *
 *   node catalog/classify-catalog.js [--in catalog/out/products.jsonl]
 *                                    [--out server/data/catalog.json]
 *                                    [--classifier web/js/categories.js]
 *                                    [--min-popularity 1] [--quiet]
 *
 * Output (compact JSON, no indentation):
 *   { "version": 1, "builtAt": "<ISO>", "count": N,
 *     "items": [ { "n": name, "b": brand?, "c": categoryId, "p": #chains, "code": barcode? } ] }
 * "b" is omitted when the manufacturer is unknown; "code" is omitted for chain-internal
 * codes (no global barcode). Items are sorted by p (descending), then by store count,
 * then by name.
 *
 * Side reports (for the people who maintain catalog/dictionary/*.json):
 *   catalog/out/classify-report.json  per-category counts, confidence histogram
 *   catalog/out/unclassified.txt      products that fell to "other", most popular first
 */
'use strict';
const fs = require('fs');
const path = require('path');
const readline = require('readline');

const ROOT = path.join(__dirname, '..');
const args = process.argv.slice(2);
function arg(name, def) {
  const i = args.indexOf(name);
  return i >= 0 && args[i + 1] ? args[i + 1] : def;
}
const IN_FILE = path.resolve(arg('--in', path.join(__dirname, 'out', 'products.jsonl')));
const OUT_FILE = path.resolve(arg('--out', path.join(ROOT, 'server', 'data', 'catalog.json')));
const CLASSIFIER = path.resolve(arg('--classifier', path.join(ROOT, 'web', 'js', 'categories.js')));
const REPORT_DIR = path.resolve(arg('--report-dir', path.join(__dirname, 'out')));
const MIN_POPULARITY = Math.max(1, parseInt(arg('--min-popularity', '1'), 10) || 1);
const QUIET = args.includes('--quiet');
const log = (...a) => { if (!QUIET) console.log(...a); };

function fail(message) {
  console.error(`error: ${message}`);
  process.exit(1);
}

function loadClassifier(file) {
  if (!fs.existsSync(file)) fail(`classifier not found: ${file}`);
  let mod;
  try {
    mod = require(file);
  } catch (e) {
    fail(`cannot load classifier ${file}: ${e && e.message ? e.message.split('\n')[0] : e}`);
  }
  if (!mod || typeof mod.classify !== 'function') fail(`${file} does not export classify()`);
  return mod;
}

function safeClassify(classifier, text, brand) {
  if (!text) return null;
  try {
    // the manufacturer goes in as a separate field: the classifier only lets the brands of the storage /
    // audience aisles (פורינה, סנפרוסט, ARDO ...) and hair-care / spice makers move the item
    const r = brand ? classifier.classify(text, { brand }) : classifier.classify(text);
    if (!r || typeof r.id !== 'string') return null;
    return r;
  } catch (_) {
    return null; // the contract says classify never throws; be defensive anyway
  }
}

const MIN_MAIN_CONFIDENCE = 0.5;

function containsPhrase(classifier, text, phrase) {
  if (typeof classifier.normalize !== 'function') return true;
  const t = ` ${classifier.normalize(text)} `;
  const p = classifier.normalize(phrase);
  return !!p && t.includes(` ${p} `);
}

/**
 * Best category for one product.
 * 1. The chosen name (already the fullest published form), with the manufacturer field.
 * 2. Only when that is "other" or a weak guess: the other published name variants (a truncated name
 *    may lose the deciding word); the most confident one wins, ties keep the earlier candidate.
 * 3. Still nothing: name + manufacturer as one text.
 */
function classifyProduct(classifier, rec) {
  const brand = rec.brand || null;
  const main = safeClassify(classifier, rec.name, brand);
  if (main && main.id !== 'other' && (main.confidence || 0) >= MIN_MAIN_CONFIDENCE) return main;
  let best = main && main.id !== 'other' ? main : null;
  for (const t of Array.isArray(rec.names) ? rec.names : []) {
    if (t === rec.name) continue;
    const r = safeClassify(classifier, t, brand);
    if (r && r.id !== 'other' && (!best || (r.confidence || 0) > (best.confidence || 0))) best = r;
  }
  if (!best && brand) {
    // last resort: name + manufacturer as one text, accepted only on an exact dictionary phrase (no inflected
    // or loosened guesses: "גליל כימיקלים" must not read as גלילים, "הנמל" as נמלים)
    const text = `${rec.name} ${brand}`;
    const r = safeClassify(classifier, text);
    if (r && r.id !== 'other' && r.matched && containsPhrase(classifier, text, r.matched)) best = r;
  }
  return best || { id: 'other', confidence: 0, matched: null };
}

async function readJsonl(file) {
  if (!fs.existsSync(file)) fail(`input not found: ${file} (run extract.py first)`);
  const out = [];
  const rl = readline.createInterface({ input: fs.createReadStream(file, { encoding: 'utf8' }), crlfDelay: Infinity });
  let lineNo = 0;
  for await (const line of rl) {
    lineNo++;
    if (!line.trim()) continue;
    try {
      const rec = JSON.parse(line);
      if (rec && typeof rec.name === 'string' && rec.name.trim()) out.push(rec);
    } catch (_) {
      console.error(`warning: ${path.basename(file)}:${lineNo}: bad JSON, skipped`);
    }
  }
  return out;
}

function writeAtomic(file, text) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const tmp = `${file}.tmp`;
  fs.writeFileSync(tmp, text, 'utf8');
  fs.renameSync(tmp, file);
}

async function main() {
  const classifier = loadClassifier(CLASSIFIER);
  const records = await readJsonl(IN_FILE);

  const items = [];
  const perCategory = {};
  const confidence = { '0': 0, '<0.5': 0, '<0.8': 0, '>=0.8': 0 };
  const unclassified = [];
  for (const rec of records) {
    const p = Number.isFinite(rec.popularity) ? rec.popularity : (Array.isArray(rec.chains) ? rec.chains.length : 1);
    if (p < MIN_POPULARITY) continue;
    const r = classifyProduct(classifier, rec);
    const item = { n: rec.name.trim() };
    if (rec.brand) item.b = rec.brand;
    item.c = r.id;
    item.p = p;
    if (rec.barcode) item.code = String(rec.barcode);
    items.push({ item, stores: rec.stores || 0 });
    perCategory[r.id] = (perCategory[r.id] || 0) + 1;
    const conf = r.confidence || 0;
    confidence[conf === 0 ? '0' : conf < 0.5 ? '<0.5' : conf < 0.8 ? '<0.8' : '>=0.8']++;
    if (r.id === 'other') unclassified.push({ p, name: item.n, brand: rec.brand || '' });
  }

  items.sort((a, b) => b.item.p - a.item.p || b.stores - a.stores || (a.item.n < b.item.n ? -1 : a.item.n > b.item.n ? 1 : 0));
  const catalog = {
    version: 1,
    builtAt: new Date().toISOString(),
    count: items.length,
    items: items.map(x => x.item),
  };
  writeAtomic(OUT_FILE, JSON.stringify(catalog));

  const byCategory = Object.entries(perCategory).sort((a, b) => b[1] - a[1]);
  fs.mkdirSync(REPORT_DIR, { recursive: true });
  fs.writeFileSync(
    path.join(REPORT_DIR, 'classify-report.json'),
    JSON.stringify({ builtAt: catalog.builtAt, input: IN_FILE, output: OUT_FILE, count: items.length, byCategory: Object.fromEntries(byCategory), confidence }, null, 2),
    'utf8'
  );
  unclassified.sort((a, b) => b.p - a.p || (a.name < b.name ? -1 : 1));
  fs.writeFileSync(
    path.join(REPORT_DIR, 'unclassified.txt'),
    unclassified.map(u => `${u.p}\t${u.name}${u.brand ? `\t(${u.brand})` : ''}`).join('\n') + '\n',
    'utf8'
  );

  const other = perCategory.other || 0;
  log(`classified ${items.length} products -> ${OUT_FILE} (${(fs.statSync(OUT_FILE).size / 1024).toFixed(0)} KB)`);
  log(`other: ${other} (${items.length ? ((100 * other) / items.length).toFixed(1) : 0}%), confidence: ${JSON.stringify(confidence)}`);
  for (const [id, n] of byCategory) log(`  ${id.padEnd(18)} ${n}`);
}

if (require.main === module) {
  main().catch(e => fail(e && e.stack ? e.stack : String(e)));
}

module.exports = { classifyProduct };
