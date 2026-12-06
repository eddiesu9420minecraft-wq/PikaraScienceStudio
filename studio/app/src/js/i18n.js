// UI language (8 languages, BCP-47; registry: pipeline/scripts/languages.json, mirrored in ../i18n/languages.js and
// checked by scripts/check-i18n.mjs). Source strings are zh-TW and are the keys; every other language is a table in
// ../i18n/<code>.js. Missing entries fall back to en-US, then to the zh-TW source — and check-i18n reports them.
// The UI language is independent of each video's language (UI_DESIGN.md §8). Switching applies immediately.
import { LANGS, DEFAULT_LANG, normalizeLang } from '../i18n/languages.js';
import CN from '../i18n/zh-CN.js';
import EN from '../i18n/en-US.js';
import JA from '../i18n/ja-JP.js';
import KO from '../i18n/ko-KR.js';
import DE from '../i18n/de-DE.js';
import FR from '../i18n/fr-FR.js';
import ES from '../i18n/es-ES.js';

// zh-CN.js is generated (OpenCC) and exports the table itself; the others export { meta, strings }
const TABLES = {
  'zh-CN': CN,
  'en-US': EN.strings, 'ja-JP': JA.strings, 'ko-KR': KO.strings, 'de-DE': DE.strings, 'fr-FR': FR.strings, 'es-ES': ES.strings,
};
export const META = { 'en-US': EN.meta, 'ja-JP': JA.meta, 'ko-KR': KO.meta, 'de-DE': DE.meta, 'fr-FR': FR.meta, 'es-ES': ES.meta };

function stored() {
  try { return localStorage.getItem('ui.lang'); } catch { return null; }
}
let lang = normalizeLang(stored()) || DEFAULT_LANG;
const subs = new Set();

export { LANGS };
export function getLang() { return lang; }
export function setLang(l, persist = true) {
  lang = normalizeLang(l) || DEFAULT_LANG;
  if (persist) { try { localStorage.setItem('ui.lang', lang); } catch {} } // 截圖導覽不保存（WebView 設定檔與使用者的 Studio 共用）
  document.documentElement.lang = lang;
  applyStatic(document);
  subs.forEach((f) => f(lang));
}
export function onLang(f) { subs.add(f); return () => subs.delete(f); }

/** Is there a real translation of `s` for the current language (not a fallback)? */
export function hasTranslation(s, l = lang) { return l === 'zh-TW' || (TABLES[l] && s in TABLES[l]); }

// t('文字 {n}', {n: 3})
export function t(s, vars) {
  let out = s;
  if (lang !== 'zh-TW') {
    const tb = TABLES[lang];
    out = (tb && tb[s]) ?? (lang !== 'zh-CN' ? EN.strings[s] : undefined) ?? s;
  }
  if (vars) out = out.replace(/\{(\w+)\}/g, (m, k) => (k in vars ? String(vars[k]) : m));
  return out;
}

/** Locale-aware formatting for dates and numbers in the current UI language. */
export function fmtDate(ms, opts = { dateStyle: 'medium' }) {
  try { return new Intl.DateTimeFormat(lang, opts).format(new Date(ms)); } catch { return new Date(ms).toISOString().slice(0, 10); }
}
export function fmtNumber(n, opts) {
  try { return new Intl.NumberFormat(lang, opts).format(n); } catch { return String(n); }
}

// static markup: data-i18n (textContent), data-i18n-title, data-i18n-aria, data-i18n-ph
export function applyStatic(root) {
  root.querySelectorAll('[data-i18n]').forEach((el) => { el.textContent = t(el.dataset.i18n); });
  root.querySelectorAll('[data-i18n-title]').forEach((el) => { el.title = t(el.dataset.i18nTitle); });
  root.querySelectorAll('[data-i18n-aria]').forEach((el) => { el.setAttribute('aria-label', t(el.dataset.i18nAria)); });
  root.querySelectorAll('[data-i18n-ph]').forEach((el) => { el.placeholder = t(el.dataset.i18nPh); });
}

document.documentElement.lang = lang;
