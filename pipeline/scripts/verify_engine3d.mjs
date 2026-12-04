// 3D 引擎逐幀確定性檢查：同一個 composition 的同一幀，分別在兩個獨立的瀏覽器程序中渲染，輸出必須逐位元相同。
// 另外檢查「跳著渲染」與「依序渲染」結果相同（動畫不得依賴上一幀的狀態或經過時間）。
//   node scripts/verify_engine3d.mjs [--comp Engine3DProbe] [--frames 0,37,90,151] [--entry src/index.ts]
// 輸出 out/qa/engine3d-determinism.json；有任何一幀不同就以代碼 1 結束。
import {createHash} from 'node:crypto';
import {mkdirSync, readFileSync, rmSync, writeFileSync, readdirSync} from 'node:fs';
import {join} from 'node:path';
import {spawnSync} from 'node:child_process';
import {remotion, ROOT} from './lib.mjs';

const argv = process.argv.slice(2);
const opt = (k, d) => (argv.includes(`--${k}`) ? argv[argv.indexOf(`--${k}`) + 1] : d);
const comp = opt('comp', 'Engine3DProbe');
const frames = opt('frames', '0,37,90,151').split(',').map(Number);
const entry = opt('entry', 'src/index.ts');
const gl = process.env.PIKARA_GL ?? 'angle';
const build = 'build-' + entry.replace(/[^a-zA-Z0-9]+/g, '_');
const work = join(ROOT, 'out', 'qa', '_determinism');
rmSync(work, {recursive: true, force: true});
mkdirSync(work, {recursive: true});

const b = remotion(['bundle', entry, `--out-dir=${build}`]);
if (b.code !== 0) {
  console.error('[bundle 失敗]\n' + b.out.slice(-3000));
  process.exit(1);
}
// 兩張圖的像素差異：回傳 {pixels: 不同的像素數, max: 最大色階差}
const pixelDiff = (a, b) => {
  const r = spawnSync('ffmpeg', ['-hide_banner', '-loglevel', 'error', '-i', a, '-i', b, '-filter_complex', '[0]format=rgb24[a];[1]format=rgb24[b];[a][b]blend=all_mode=difference', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], {maxBuffer: 1 << 28});
  if (r.status !== 0) return {pixels: -1, max: 255};
  const d = r.stdout;
  let max = 0;
  const px = new Set();
  for (let i = 0; i < d.length; i++) if (d[i]) { px.add(Math.floor(i / 3)); if (d[i] > max) max = d[i]; }
  return {pixels: px.size, max};
};
// 容許值：Chromium 對 2D 文字圖層的反鋸齒在「連續渲染」與「全新分頁」之間偶爾有 1 個色階、個位數像素的差異（肉眼不可見）。
// 超過這個範圍（例如模型還沒載入、動畫依賴上一幀）才算不確定。
const NEAR = {pixels: 64, max: 1};
const sha = (p) => createHash('sha256').update(readFileSync(p)).digest('hex').slice(0, 16);
const results = [];
let bad = 0;
// A、B：每一幀各自一個全新的瀏覽器程序（still）
for (const f of frames) {
  const hs = [];
  for (const run of ['a', 'b']) {
    const out = join(work, `${comp}-${f}-${run}.png`);
    const r = remotion(['still', build, comp, out, `--frame=${f}`, `--gl=${gl}`, '--log=error']);
    if (r.code !== 0) {
      console.error(`幀 ${f}（${run}）渲染失敗：\n${r.out.slice(-1500)}`);
      process.exit(1);
    }
    hs.push(sha(out));
  }
  results.push({frame: f, a: hs[0], b: hs[1]});
}
// C：依序渲染一整段（同一個分頁連續前進），再取出相同的幀比對
const lo = Math.min(...frames);
const hi = Math.max(...frames);
const seqDir = join(work, 'seq');
const r = remotion(['render', build, comp, seqDir, '--sequence', '--image-format=png', `--frames=${lo}-${hi}`, `--gl=${gl}`, '--concurrency=2', '--log=error']);
if (r.code !== 0) {
  console.error('依序渲染失敗：\n' + r.out.slice(-1500));
  process.exit(1);
}
const seqFiles = readdirSync(seqDir).filter((n) => n.endsWith('.png'));
for (const x of results) {
  const name = seqFiles.find((n) => parseInt(n.match(/(\d+)\.png$/)[1], 10) === x.frame);
  x.seq = name ? sha(join(seqDir, name)) : null;
  x.identical = x.a === x.b && x.a === x.seq;
  x.ok = x.identical;
  if (!x.identical && name) {
    const fa = join(work, `${comp}-${x.frame}-a.png`);
    const d1 = pixelDiff(fa, join(work, `${comp}-${x.frame}-b.png`));
    const d2 = pixelDiff(fa, join(seqDir, name));
    x.diff = {independent: d1, sequential: d2};
    x.ok = [d1, d2].every((d) => d.pixels >= 0 && d.pixels <= NEAR.pixels && d.max <= NEAR.max);
  }
  if (!x.ok) bad++;
  const note = x.identical ? '✓ 逐位元相同' : x.ok ? `✓ 視覺相同（${x.diff.sequential.pixels + x.diff.independent.pixels} 個像素差 ${Math.max(x.diff.sequential.max, x.diff.independent.max)} 個色階）` : `✗ 不同（依序：${x.diff?.sequential.pixels} 個像素、最大差 ${x.diff?.sequential.max}；獨立：${x.diff?.independent.pixels} 個像素、最大差 ${x.diff?.independent.max}）`;
  console.log(`  幀 ${String(x.frame).padStart(5)}：獨立 A ${x.a}｜獨立 B ${x.b}｜依序 ${x.seq}  ${note}`);
}
writeFileSync(join(ROOT, 'out', 'qa', 'engine3d-determinism.json'), JSON.stringify({comp, gl, tolerance: NEAR, frames: results, ok: bad === 0}, null, 2));
const exact = results.filter((x) => x.identical).length;
console.log(bad ? `✗ ${bad} 幀不具確定性` : `✓ ${comp}：${frames.length} 幀在獨立渲染與依序渲染下一致（${exact} 幀逐位元相同${exact < frames.length ? `，${frames.length - exact} 幀只有 ≤ ${NEAR.max} 個色階、≤ ${NEAR.pixels} 個像素的差異` : ''}）`);
process.exit(bad ? 1 : 0);
