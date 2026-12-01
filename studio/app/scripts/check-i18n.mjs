// Translation completeness check (CI). Keys = every CJK string literal in src/js/**/*.js and src/index.html (the same
// rule as src/i18n/gen_cn.py); the zh-TW source text is the key.
//
//   node scripts/check-i18n.mjs                 report coverage per language; fail on errors (below)
//   node scripts/check-i18n.mjs --keys out.json write the key list (for translators)
//   node scripts/check-i18n.mjs --strict        also fail when any language misses any key
//
// Always fails on: languages.js ≠ pipeline/scripts/languages.json; a translation whose {placeholders} differ from the
// key; a missing translation of a REQUIRED key
// (Home screen + app shell: these must be complete in all 8 languages). Machine-drafted tables must say so in meta.
import { readFileSync, readdirSync, statSync, writeFileSync } from 'node:fs';
import { join, relative, sep } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const APP = join(fileURLToPath(new URL('.', import.meta.url)), '..');
const SRC = join(APP, 'src');
const ROOT = join(APP, '..', '..');
const CJK = /[㐀-鿿]/;
const REQUIRED_FILES = ['js/screens/home.js', 'js/main.js', 'index.html'];

const files = [];
const walk = (d) => readdirSync(d).forEach((n) => { const p = join(d, n); statSync(p).isDirectory() ? walk(p) : files.push(p); });
walk(join(SRC, 'js'));
files.push(join(SRC, 'index.html'));

const keys = new Set();
const required = new Set();
for (const f of files.filter((f) => f.endsWith('.js') || f.endsWith('.html'))) {
  const text = readFileSync(f, 'utf8').replace(/^\s*\/\/.*$/gm, '');
  const rel = relative(SRC, f).split(sep).join('/');
  for (const m of text.matchAll(/'((?:[^'\\\n]|\\.)*)'|"((?:[^"\\\n]|\\.)*)"/g)) {
    const s = m[1] ?? m[2];
    if (CJK.test(s)) {
      keys.add(s);
      if (REQUIRED_FILES.includes(rel)) required.add(s);
    }
  }
}

const fails = [];
const ph = (s) => [...String(s).matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort().join(',');

// registry
const reg = JSON.parse(readFileSync(join(ROOT, 'pipeline', 'scripts', 'languages.json'), 'utf8'));
const { LANGS, DEFAULT_LANG } = await import(pathToFileURL(join(SRC, 'i18n', 'languages.js')).href);
const a = reg.languages.map((l) => `${l.code}:${l.native}`).join('|');
const b = LANGS.map((l) => `${l.code}:${l.native}`).join('|');
if (a !== b) fails.push(`src/i18n/languages.js differs from pipeline/scripts/languages.json (${b} vs ${a})`);
if (reg.default !== DEFAULT_LANG) fails.push(`default language ${DEFAULT_LANG} ≠ registry ${reg.default}`);

const report = [];
for (const l of reg.languages) {
  if (l.code === 'zh-TW') { report.push({ code: l.code, total: keys.size, translated: keys.size, status: 'source' }); continue; }
  const mod = await import(pathToFileURL(join(SRC, 'i18n', `${l.code}.js`)).href);
  const table = l.code === 'zh-CN' ? mod.default : mod.default.strings;
  const meta = l.code === 'zh-CN' ? { status: 'generated' } : mod.default.meta;
  if (l.code !== 'zh-CN' && !['draft', 'reviewed'].includes(meta?.status)) fails.push(`${l.code}: meta.status must be "draft" or "reviewed"`);
  if (meta?.status === 'reviewed' && !meta.reviewer) fails.push(`${l.code}: "reviewed" needs meta.reviewer`);
  if (l.code !== 'zh-CN' && meta?.status !== l.uiStrings && !(meta?.status === 'draft' && l.uiStrings === 'draft')) fails.push(`${l.code}: meta.status ${meta?.status} ≠ registry uiStrings ${l.uiStrings}`);
  let translated = 0;
  const missing = [];
  for (const k of keys) {
    // zh-CN only lists strings that OpenCC changes; an absent key there means "same text"
    const has = l.code === 'zh-CN' ? true : Object.prototype.hasOwnProperty.call(table, k);
    if (has) translated++; else missing.push(k);
    const v = table[k];
    if (v != null && ph(v) !== ph(k)) fails.push(`${l.code}: placeholders differ for "${k}" → "${v}"`);
  }
  for (const k of required) if (l.code !== 'zh-CN' && !Object.prototype.hasOwnProperty.call(table, k)) fails.push(`${l.code}: missing required (Home / shell) string "${k}"`);
  report.push({ code: l.code, total: keys.size, translated, status: meta?.status ?? l.uiStrings, missing });
}

// zh-CN.js freshness: CI regenerates it with src/i18n/gen_cn.py and fails on any diff (needs OpenCC).

const ki = process.argv.indexOf('--keys');
if (ki > 0) writeFileSync(process.argv[ki + 1], JSON.stringify([...keys].sort(), null, 0));

console.log(`UI strings: ${keys.size} (Home / shell required: ${required.size})`);
for (const r of report) {
  const pct = ((100 * r.translated) / r.total).toFixed(1);
  console.log(`  ${r.code.padEnd(6)} ${String(r.translated).padStart(5)}/${r.total}  ${pct.padStart(5)}%  ${r.status}${r.missing && r.missing.length ? `  (missing ${r.missing.length}, e.g. "${r.missing[0]}")` : ''}`);
}
if (process.argv.includes('--strict')) for (const r of report) if (r.missing && r.missing.length) fails.push(`${r.code}: ${r.missing.length} strings not translated`);
for (const f of fails.slice(0, 40)) console.log('  ✗ ' + f);
if (fails.length) { console.log(`\ni18n check FAILED (${fails.length})`); process.exit(1); }
console.log('\ni18n check passed');
