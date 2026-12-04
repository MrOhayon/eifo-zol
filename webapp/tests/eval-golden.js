// Golden-set evaluation for the category classifier.
// Runs classify() over every tests/golden/*.json file: [{ text, expected: id | [ids], note }]
// and prints accuracy per file, per expected category, and every miss.
//
//   node tests/eval-golden.js            human-readable report
//   node tests/eval-golden.js --json     machine-readable JSON on stdout
//   node tests/eval-golden.js --dir <d>  use another golden directory
//   node tests/eval-golden.js --data <category-data.js>   classify with another generated data file
//
// Always exits 0 (it is a report, not a gate).
'use strict';
const fs = require('fs');
const path = require('path');

const args = process.argv.slice(2);
const JSON_OUT = args.includes('--json');
function arg(name, def) { const i = args.indexOf(name); return i >= 0 && args[i + 1] ? path.resolve(args[i + 1]) : def; }
const DIR = arg('--dir', path.join(__dirname, 'golden'));
const DATA = arg('--data', null);

const Engine = require(path.join(__dirname, '..', 'web', 'js', 'categories.js'));
let C = Engine;
if (DATA) {
  try { C = Engine.create(require(DATA)); } catch (e) { console.error(`! could not load --data ${DATA}: ${e.message}`); }
}
const VALID = new Set(Engine.CATEGORIES.map(c => c.id));

const report = {
  dir: DIR,
  dictionary: C.stats || null,
  total: 0, correct: 0, accuracy: null,
  files: [], categories: {}, misses: [], invalid: []
};

let files = [];
try { files = fs.readdirSync(DIR).filter(f => f.toLowerCase().endsWith('.json')).sort(); }
catch (e) { files = []; }

for (const f of files) {
  let rows;
  try {
    rows = JSON.parse(fs.readFileSync(path.join(DIR, f), 'utf8').replace(/^﻿/, ''));
    if (!Array.isArray(rows)) throw new Error('not an array');
  } catch (e) {
    report.invalid.push({ file: f, error: e.message.split('\n')[0] });
    continue;
  }
  const fr = { file: f, total: 0, correct: 0, accuracy: null };
  rows.forEach((row, idx) => {
    if (!row || typeof row.text !== 'string') { report.invalid.push({ file: f, index: idx, error: 'missing text' }); return; }
    const expected = (Array.isArray(row.expected) ? row.expected : [row.expected]).filter(x => typeof x === 'string');
    if (!expected.length) { report.invalid.push({ file: f, index: idx, text: row.text, error: 'missing expected' }); return; }
    const bad = expected.filter(x => !VALID.has(x));
    if (bad.length) report.invalid.push({ file: f, index: idx, text: row.text, error: 'unknown expected id: ' + bad.join(',') });
    const r = C.classify(row.text);
    const hit = expected.includes(r.id);
    const cat = expected[0];
    const cs = report.categories[cat] || (report.categories[cat] = { total: 0, correct: 0, accuracy: null, confusedWith: {} });
    cs.total++; fr.total++; report.total++;
    if (hit) { cs.correct++; fr.correct++; report.correct++; }
    else {
      cs.confusedWith[r.id] = (cs.confusedWith[r.id] || 0) + 1;
      report.misses.push({ file: f, text: row.text, expected: expected.length === 1 ? expected[0] : expected, got: r.id, matched: r.matched, confidence: r.confidence, note: row.note || '' });
    }
  });
  fr.accuracy = fr.total ? fr.correct / fr.total : null;
  report.files.push(fr);
}
report.accuracy = report.total ? report.correct / report.total : null;
for (const k of Object.keys(report.categories)) {
  const c = report.categories[k]; c.accuracy = c.total ? c.correct / c.total : null;
}

if (JSON_OUT) {
  process.stdout.write(JSON.stringify(report, null, 2) + '\n');
  process.exit(0);
}

const pct = x => x === null ? '  n/a' : (x * 100).toFixed(1).padStart(5) + '%';
const order = Object.fromEntries(Engine.CATEGORIES.map(c => [c.id, c.order]));
const name = id => (Engine.byId(id) || { name: '?' }).name;

if (!files.length) {
  console.log(`no golden files in ${DIR} — nothing to evaluate`);
  process.exit(0);
}
console.log(`golden dir: ${DIR}`);
if (C.stats) console.log(`dictionary: ${C.stats.terms} terms, ${C.stats.phrases} phrases (incl. brands)`);
console.log('\nper file:');
for (const f of report.files) console.log(`  ${pct(f.accuracy)}  ${String(f.correct).padStart(5)}/${String(f.total).padEnd(5)} ${f.file}`);
console.log('\nper category (by expected):');
for (const id of Object.keys(report.categories).sort((a, b) => (order[a] || 999) - (order[b] || 999))) {
  const c = report.categories[id];
  const conf = Object.entries(c.confusedWith).sort((a, b) => b[1] - a[1]).map(([k, v]) => `${k}×${v}`).join(' ');
  console.log(`  ${pct(c.accuracy)}  ${String(c.correct).padStart(5)}/${String(c.total).padEnd(5)} ${id.padEnd(18)} ${name(id)}${conf ? '   → ' + conf : ''}`);
}
if (report.misses.length) {
  console.log(`\nmisses (${report.misses.length}):`);
  for (const m of report.misses) {
    const exp = Array.isArray(m.expected) ? m.expected.join('|') : m.expected;
    console.log(`  [${m.file}] "${m.text}"  expected ${exp}  got ${m.got}${m.matched ? ` (matched "${m.matched}", ${m.confidence})` : ' (no match)'}${m.note ? '  — ' + m.note : ''}`);
  }
}
if (report.invalid.length) {
  console.log(`\ninvalid rows/files (${report.invalid.length}):`);
  for (const v of report.invalid) console.log(`  ${v.file}${v.index !== undefined ? '#' + v.index : ''}${v.text ? ` "${v.text}"` : ''}: ${v.error}`);
}
console.log(`\nTOTAL ${pct(report.accuracy)}  ${report.correct}/${report.total}`);
process.exit(0);
