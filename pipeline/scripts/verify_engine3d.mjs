// 3D 引擎逐幀確定性檢查：同一個 composition 的同一幀，分別在兩個獨立的瀏覽器程序中渲染，輸出必須逐位元相同。
// 另外檢查「跳著渲染」與「依序渲染」結果相同（動畫不得依賴上一幀的狀態或經過時間）。
//   node scripts/verify_engine3d.mjs [--comp Engine3DProbe] [--frames 0,37,90,151] [--entry src/index.ts]
// 輸出 out/qa/engine3d-determinism.json；有任何一幀不同就以代碼 1 結束。
import {createHash} from 'node:crypto';
import {mkdirSync, readFileSync, rmSync, writeFileSync, readdirSync} from 'node:fs';
import {join} from 'node:path';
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
  x.ok = x.a === x.b && x.a === x.seq;
  if (!x.ok) bad++;
  console.log(`  幀 ${String(x.frame).padStart(5)}：獨立 A ${x.a}｜獨立 B ${x.b}｜依序 ${x.seq}  ${x.ok ? '✓ 相同' : '✗ 不同'}`);
}
writeFileSync(join(ROOT, 'out', 'qa', 'engine3d-determinism.json'), JSON.stringify({comp, gl, frames: results, ok: bad === 0}, null, 2));
console.log(bad ? `✗ ${bad} 幀不具確定性` : `✓ ${comp}：${frames.length} 幀在獨立渲染與依序渲染下逐位元相同`);
process.exit(bad ? 1 : 0);
