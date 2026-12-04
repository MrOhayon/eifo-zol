#!/usr/bin/env node
/*
 * build-dictionary.js — merges catalog/dictionary/*.json into web/js/category-data.js.
 *
 *   node catalog/build-dictionary.js [--in <dir>] [--out <file>] [--quiet] [--all-conflicts]
 *
 * Dictionary file format (catalog/dictionary/<group>.json):
 *   { "group": "<group>", "categories": { "<categoryId>": { "terms": [...], "brands": [...] } } }
 *
 * Rules
 *  - Files are read in sorted file-name order. A file named overrides.json (or group "overrides")
 *    is applied FIRST, so its entries win every conflict.
 *  - Terms are deduplicated by their normalized form (same normalize() the classifier uses).
 *  - The same normalized term in two different categories is a conflict: it is reported, and the
 *    first occurrence wins (generic terms beat brands; then file order; then category order).
 *  - Unknown category ids, bad JSON, non-string entries are reported and skipped.
 *  - Always exits 0 (a broken dictionary file must never break the build of the rest).
 */
'use strict';
const fs = require('fs');
const path = require('path');

const ROOT = path.join(__dirname, '..');
const args = process.argv.slice(2);
function arg(name, def) {
  const i = args.indexOf(name);
  return i >= 0 && args[i + 1] ? path.resolve(args[i + 1]) : def;
}
const IN_DIR = arg('--in', path.join(__dirname, 'dictionary'));
const OUT_FILE = arg('--out', path.join(ROOT, 'web', 'js', 'category-data.js'));
const QUIET = args.includes('--quiet');
const ALL_CONFLICTS = args.includes('--all-conflicts');

// Load the engine WITHOUT its (possibly stale/broken) generated data: only normalize + taxonomy are needed.
const engine = require(path.join(ROOT, 'web', 'js', 'categories.js')).create(null);
const { normalize, CATEGORIES } = engine;
const VALID = new Set(CATEGORIES.map(c => c.id));
const ORDER = Object.fromEntries(CATEGORIES.map(c => [c.id, c.order]));

const log = (...a) => { if (!QUIET) console.log(...a); };
const problems = { badFiles: [], unknownIds: [], badEntries: 0, emptyAfterNormalize: [] };

function listFiles() {
  let files = [];
  try {
    files = fs.readdirSync(IN_DIR).filter(f => f.toLowerCase().endsWith('.json')).sort();
  } catch (e) {
    log(`! dictionary dir not found: ${IN_DIR} — writing empty data`);
    return [];
  }
  // overrides first so they win
  const ov = files.filter(f => /^_?overrides\.json$/i.test(f));
  return ov.concat(files.filter(f => !ov.includes(f)));
}

function readFile(f) {
  const full = path.join(IN_DIR, f);
  try {
    const raw = fs.readFileSync(full, 'utf8').replace(/^﻿/, '');
    const j = JSON.parse(raw);
    if (!j || typeof j !== 'object' || !j.categories || typeof j.categories !== 'object') {
      problems.badFiles.push(`${f}: missing "categories" object`);
      return null;
    }
    return j;
  } catch (e) {
    problems.badFiles.push(`${f}: ${e.message.split('\n')[0]}`);
    return null;
  }
}

// ---------------------------------------------------------------- collect
const records = []; // {n, display, id, kind, file, rank}
const files = listFiles();
for (const f of files) {
  const j = readFile(f);
  if (!j) continue;
  const group = typeof j.group === 'string' ? j.group : path.basename(f, '.json');
  const isOverride = group === 'overrides' || /^_?overrides\.json$/i.test(f);
  // stable category order inside a file: taxonomy order
  const ids = Object.keys(j.categories).sort((a, b) => (ORDER[a] || 999) - (ORDER[b] || 999));
  for (const id of ids) {
    if (!VALID.has(id)) { problems.unknownIds.push(`${f}: "${id}"`); continue; }
    const c = j.categories[id] || {};
    for (const kind of ['terms', 'brands']) {
      const list = c[kind];
      if (list === undefined) continue;
      if (!Array.isArray(list)) { problems.badFiles.push(`${f}: ${id}.${kind} is not an array`); continue; }
      list.forEach((t, rank) => {
        if (typeof t !== 'string' || !t.trim()) { problems.badEntries++; return; }
        const n = normalize(t);
        if (!n) { problems.emptyAfterNormalize.push(`${f}: ${id}: "${t}"`); return; }
        records.push({ n, display: t.trim(), id, kind, file: f, group, rank, override: isOverride });
      });
    }
  }
}

// priority: overrides, then terms before brands, then file order (already), then category order
const prio = r => (r.override ? 0 : 1) * 10 + (r.kind === 'terms' ? 0 : 1);
const indexed = records.map((r, i) => ({ r, i }));
indexed.sort((a, b) => (prio(a.r) - prio(b.r)) || (a.i - b.i));

const winner = new Map();     // n → record
const conflicts = new Map();  // n → [records in other categories]
let dupSame = 0;
for (const { r } of indexed) {
  const w = winner.get(r.n);
  if (!w) { winner.set(r.n, r); continue; }
  if (w.id === r.id) { dupSame++; continue; }
  if (!conflicts.has(r.n)) conflicts.set(r.n, []);
  const list = conflicts.get(r.n);
  if (!list.some(x => x.id === r.id && x.file === r.file)) list.push(r);
}

// ---------------------------------------------------------------- emit
const out = { terms: {}, brands: {} };
for (const c of CATEGORIES) { out.terms[c.id] = []; out.brands[c.id] = []; }
// keep the original in-file order (rank = commonness) → winners in record order
const winners = records.filter(r => winner.get(r.n) === r);
for (const r of winners) out[r.kind][r.id].push(r.display);
for (const k of ['terms', 'brands']) for (const id of Object.keys(out[k])) if (!out[k][id].length) delete out[k][id];

const counts = CATEGORIES.map(c => ({
  id: c.id, terms: (out.terms[c.id] || []).length, brands: (out.brands[c.id] || []).length
}));
const total = winners.length;

const data = {
  version: 1,
  generated: new Date().toISOString(),
  sources: files,
  count: total,
  terms: out.terms,
  brands: out.brands
};
const body = '/* GENERATED by `node catalog/build-dictionary.js` from catalog/dictionary/*.json — DO NOT EDIT BY HAND. */\n' +
  '(function (root) {\n' +
  '  var DATA = ' + JSON.stringify(data) + ';\n' +
  "  if (typeof module === 'object' && module.exports) module.exports = DATA;\n" +
  '  else root.ShopCategoryData = DATA;\n' +
  "})(typeof globalThis !== 'undefined' ? globalThis : (typeof self !== 'undefined' ? self : this));\n";

try {
  fs.mkdirSync(path.dirname(OUT_FILE), { recursive: true });
  const tmp = OUT_FILE + '.' + process.pid + '.tmp';
  fs.writeFileSync(tmp, body, 'utf8');
  fs.renameSync(tmp, OUT_FILE);
} catch (e) {
  console.log(`! could not write ${OUT_FILE}: ${e.message}`);
}

// ---------------------------------------------------------------- report
log(`dictionary: ${IN_DIR}`);
log(`files: ${files.length ? files.join(', ') : '(none)'}`);
log(`entries read: ${records.length}, unique written: ${total}, same-category duplicates dropped: ${dupSame}`);
log('per category (terms / brands):');
for (const c of counts) {
  const name = CATEGORIES.find(x => x.id === c.id).name;
  log(`  ${c.id.padEnd(18)} ${String(c.terms).padStart(5)} / ${String(c.brands).padStart(4)}  ${name}`);
}
if (problems.badFiles.length) { log(`\n! bad files / fields (${problems.badFiles.length}):`); problems.badFiles.forEach(p => log('  ' + p)); }
if (problems.unknownIds.length) { log(`\n! unknown category ids (${problems.unknownIds.length}):`); problems.unknownIds.forEach(p => log('  ' + p)); }
if (problems.badEntries) log(`\n! non-string / empty entries skipped: ${problems.badEntries}`);
if (problems.emptyAfterNormalize.length) { log(`\n! entries that normalize to nothing (${problems.emptyAfterNormalize.length}):`); problems.emptyAfterNormalize.forEach(p => log('  ' + p)); }
if (conflicts.size) {
  log(`\nCONFLICTS: ${conflicts.size} normalized terms appear in more than one category (first wins):`);
  const shown = ALL_CONFLICTS ? [...conflicts] : [...conflicts].slice(0, 400);
  for (const [n, losers] of shown) {
    const w = winner.get(n);
    const lose = losers.map(r => `${r.id} (${r.file}${r.kind === 'brands' ? ', brand' : ''}: "${r.display}")`).join(', ');
    log(`  "${w.display}"  KEEP ${w.id} (${w.file}${w.kind === 'brands' ? ', brand' : ''})  DROP ${lose}`);
  }
  if (!ALL_CONFLICTS && conflicts.size > shown.length) log(`  ... ${conflicts.size - shown.length} more (use --all-conflicts)`);
} else {
  log('\nconflicts: none');
}
log(`\nwrote ${OUT_FILE}`);
process.exitCode = 0;
