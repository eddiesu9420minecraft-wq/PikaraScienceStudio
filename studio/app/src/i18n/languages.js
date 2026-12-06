// UI copy of the language registry (pipeline/scripts/languages.json). scripts/check-i18n.mjs fails when the two
// disagree, so the frontend can know the languages before the backend is ready (splash, first paint).
export const DEFAULT_LANG = 'zh-TW';
export const LANGS = [
  { code: 'zh-TW', native: '繁體中文', english: 'Chinese (Traditional, Taiwan)', aliases: ['zh-hant', 'zh-hk', 'zh_tw'] },
  { code: 'zh-CN', native: '简体中文', english: 'Chinese (Simplified)', aliases: ['zh-hans', 'zh-sg', 'zh_cn', 'zh'] },
  { code: 'en-US', native: 'English', english: 'English (US)', aliases: ['en', 'en-gb', 'en_us'] },
  { code: 'ja-JP', native: '日本語', english: 'Japanese', aliases: ['ja', 'ja_jp'] },
  { code: 'ko-KR', native: '한국어', english: 'Korean', aliases: ['ko', 'ko_kr'] },
  { code: 'de-DE', native: 'Deutsch', english: 'German', aliases: ['de', 'de_de'] },
  { code: 'fr-FR', native: 'Français', english: 'French', aliases: ['fr', 'fr_fr'] },
  { code: 'es-ES', native: 'Español', english: 'Spanish', aliases: ['es', 'es_es', 'es-mx'] },
];

export function normalizeLang(code) {
  if (!code) return null;
  const c = String(code).trim().replace('_', '-').toLowerCase();
  const l = LANGS.find((x) => x.code.toLowerCase() === c || x.aliases.includes(c));
  return l ? l.code : null;
}
