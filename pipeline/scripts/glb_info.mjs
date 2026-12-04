// GLB 結構摘要（不需要瀏覽器或 three.js）：節點、零件包圍盒、材質、貼圖、動畫、Morph Target。
//   node scripts/glb_info.mjs public/assets/models/cpu.glb [--json]
// 包圍盒以 POSITION accessor 的 min/max 八個角點套用節點階層變換計算（旋轉過的零件會略為偏大）。
import {readFileSync} from 'node:fs';

const file = process.argv[2];
if (!file) {
  console.error('用法：node scripts/glb_info.mjs <檔案.glb> [--json]');
  process.exit(2);
}
const buf = readFileSync(file);
if (buf.readUInt32LE(0) !== 0x46546c67) {
  console.error('不是 GLB 檔');
  process.exit(1);
}
const jsonLen = buf.readUInt32LE(12);
const g = JSON.parse(buf.slice(20, 20 + jsonLen).toString('utf8'));

const mul = (a, b) => {
  const o = new Array(16).fill(0);
  for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) for (let k = 0; k < 4; k++) o[c * 4 + r] += a[k * 4 + r] * b[c * 4 + k];
  return o;
};
const trs = (n) => {
  if (n.matrix) return n.matrix;
  const [x, y, z, w] = n.rotation ?? [0, 0, 0, 1];
  const [sx, sy, sz] = n.scale ?? [1, 1, 1];
  const [tx, ty, tz] = n.translation ?? [0, 0, 0];
  return [
    (1 - 2 * (y * y + z * z)) * sx, 2 * (x * y + z * w) * sx, 2 * (x * z - y * w) * sx, 0,
    2 * (x * y - z * w) * sy, (1 - 2 * (x * x + z * z)) * sy, 2 * (y * z + x * w) * sy, 0,
    2 * (x * z + y * w) * sz, 2 * (y * z - x * w) * sz, (1 - 2 * (x * x + y * y)) * sz, 0,
    tx, ty, tz, 1,
  ];
};
const apply = (m, p) => [m[0] * p[0] + m[4] * p[1] + m[8] * p[2] + m[12], m[1] * p[0] + m[5] * p[1] + m[9] * p[2] + m[13], m[2] * p[0] + m[6] * p[1] + m[10] * p[2] + m[14]];
const I = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1];
const box = () => ({min: [Infinity, Infinity, Infinity], max: [-Infinity, -Infinity, -Infinity]});
const grow = (b, p) => {
  for (let i = 0; i < 3; i++) {
    b.min[i] = Math.min(b.min[i], p[i]);
    b.max[i] = Math.max(b.max[i], p[i]);
  }
};
let tris = 0;
const walk = (idx, parent, b) => {
  const n = g.nodes[idx];
  const m = mul(parent, trs(n));
  if (n.mesh !== undefined) {
    for (const p of g.meshes[n.mesh].primitives) {
      const a = g.accessors[p.attributes.POSITION];
      if (!a?.min) continue;
      for (const x of [a.min[0], a.max[0]]) for (const y of [a.min[1], a.max[1]]) for (const z of [a.min[2], a.max[2]]) grow(b, apply(m, [x, y, z]));
      tris += (p.indices !== undefined ? g.accessors[p.indices].count : a.count) / 3;
    }
  }
  for (const c of n.children ?? []) walk(c, m, b);
};
const total = box();
const parts = [];
for (const i of g.scenes[g.scene ?? 0].nodes) {
  const b = box();
  const before = tris;
  walk(i, I, b);
  grow(total, b.min);
  grow(total, b.max);
  const r = (v) => v.map((x) => +x.toFixed(4));
  parts.push({name: g.nodes[i].name, min: r(b.min), max: r(b.max), tris: Math.round(tris - before), extras: g.nodes[i].extras ?? null});
}
const morphs = {};
for (const n of g.nodes) {
  if (n.mesh === undefined) continue;
  const names = g.meshes[n.mesh].extras?.targetNames;
  if (names?.length) morphs[n.name] = names;
}
const info = {
  file,
  bytes: buf.length,
  bounds: {min: total.min.map((x) => +x.toFixed(4)), max: total.max.map((x) => +x.toFixed(4))},
  tris: Math.round(tris),
  nodes: g.nodes.length,
  meshes: (g.meshes ?? []).length,
  materials: (g.materials ?? []).map((m) => m.name),
  textures: (g.textures ?? []).length,
  images: (g.images ?? []).length,
  animations: (g.animations ?? []).map((a) => a.name),
  skins: (g.skins ?? []).length,
  morphs,
  parts,
};
if (process.argv.includes('--json')) console.log(JSON.stringify(info));
else {
  console.log(`${file}：${(info.bytes / 1048576).toFixed(1)} MB，${info.tris} 三角形，${info.nodes} 節點，${info.materials.length} 材質，${info.textures} 貼圖，動畫 ${info.animations.join('、') || '無'}`);
  console.log(`  包圍盒 ${JSON.stringify(info.bounds.min)} → ${JSON.stringify(info.bounds.max)}`);
  for (const p of parts) console.log(`  ${String(p.name).padEnd(18)} ${JSON.stringify(p.min)} → ${JSON.stringify(p.max)}  ${p.tris} tris  ${p.extras?.explode ? 'explode ' + JSON.stringify(p.extras.explode.map((x) => +x.toFixed(3))) : ''}`);
  if (Object.keys(morphs).length) console.log('  Morph：' + JSON.stringify(morphs));
}
