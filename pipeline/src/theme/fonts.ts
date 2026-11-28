import {continueRender, delayRender, staticFile} from 'remotion';

// 中文字型：Noto Sans TC（SIL OFL 1.1），隨專案打包於 public/fonts，渲染不依賴網路。
// Noto Sans TC also covers Latin (English, German, French, Spanish accents) and kana; it has no Hangul and draws kanji
// in Traditional-Chinese forms. Optional faces, used per glyph when their files are in public/fonts (SIL OFL 1.1):
//   NotoSansKR-VF.ttf → Hangul;  NotoSansJP-VF.ttf → kanji missing from TC (e.g. 数).
// Without them Korean falls back to a system font (Malgun Gothic / Apple SD Gothic Neo), which
// scripts/check_glyphs.py reports before rendering. Japanese kanji keep TC forms until a JP-first stack is added.
export const FONT_FAMILY = 'PikaraSans';
export const fontStack = `${FONT_FAMILY}, PikaraSansKR, PikaraSansJP, "Noto Sans TC", "Microsoft JhengHei", "Malgun Gothic", "Apple SD Gothic Neo", sans-serif`;

const OPTIONAL: Array<[string, string]> = [
  ['PikaraSansKR', 'fonts/NotoSansKR-VF.ttf'],
  ['PikaraSansJP', 'fonts/NotoSansJP-VF.ttf'],
];

let loaded = false;
export const ensureFonts = () => {
  if (loaded || typeof document === 'undefined') return;
  loaded = true;
  const handle = delayRender('Loading Noto Sans TC');
  const add = (f: FontFace) => (document.fonts as unknown as {add: (f: FontFace) => void}).add(f);
  const main = new FontFace(FONT_FAMILY, `url(${staticFile('fonts/NotoSansTC-VF.ttf')}) format('truetype')`, {weight: '100 900'})
    .load()
    .then(add)
    .catch((err) => console.error('Font load failed', err));
  // optional faces: a missing file is normal (not bundled), not an error
  const extra = OPTIONAL.map(([name, file]) =>
    new FontFace(name, `url(${staticFile(file)}) format('truetype')`, {weight: '100 900'})
      .load()
      .then(add)
      .catch(() => undefined),
  );
  Promise.all([main, ...extra]).then(() => continueRender(handle));
};

export const type = {
  display: {fontFamily: fontStack, fontWeight: 800, letterSpacing: '0.02em'},
  title: {fontFamily: fontStack, fontWeight: 700, letterSpacing: '0.04em'},
  label: {fontFamily: fontStack, fontWeight: 500, letterSpacing: '0.08em'},
  mono: {fontFamily: '"Cascadia Mono", "Consolas", monospace', fontWeight: 500},
} as const;
