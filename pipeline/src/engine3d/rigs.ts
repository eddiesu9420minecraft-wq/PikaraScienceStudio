import * as THREE from 'three';
import {clamp, ease, lerp, wobble, type EaseFn} from '../lib/anim';
import {makeRig, type CamKey} from '../lib/camera3d';
import type {CamState} from './Stage3D';

/**
 * 電影運鏡：把常用的鏡頭語言（環繞、推進、拉遠、跟隨、特寫、搖臂）寫成「鏡頭段落」，
 * 再由 sequence() 串成一條連續的攝影機軌道（段落之間平滑銜接，不會每到一個關鍵點就停頓）。
 * 全部是 frame 的純函式。
 */
export const v3 = (x: number, y: number, z: number) => new THREE.Vector3(x, y, z);
type V = THREE.Vector3 | [number, number, number];
const V3 = (p: V) => (Array.isArray(p) ? new THREE.Vector3(p[0], p[1], p[2]) : p.clone());

export type Shot = (f: number) => CamState;

/** 球座標：az 方位角（弧度，0 = +Z 方向看向目標）、el 仰角、r 距離。 */
export const polar = (target: V, r: number, az: number, el: number) => {
  const t = V3(target);
  return v3(t.x + r * Math.sin(az) * Math.cos(el), t.y + r * Math.sin(el), t.z + r * Math.cos(az) * Math.cos(el));
};

type Span = {from: number; to: number; ease?: EaseFn};
const u = (f: number, s: Span) => (s.ease ?? ease.camera)(clamp((f - s.from) / Math.max(1e-6, s.to - s.from)));

/** 環繞：繞著目標從 az0 轉到 az1，可同時改變距離、仰角與視角。 */
export const orbit = (o: Span & {target: V; r: number | [number, number]; az: [number, number]; el?: number | [number, number]; fov?: number | [number, number]}): Shot => (f) => {
  const t = u(f, o);
  const pick = (x: number | [number, number] | undefined, d: number) => (x === undefined ? d : Array.isArray(x) ? lerp(x[0], x[1], t) : x);
  const target = V3(o.target);
  return {pos: polar(target, pick(o.r, 3), lerp(o.az[0], o.az[1], t), pick(o.el, 0.35)), target, fov: pick(o.fov, 30)};
};

/** 推進／拉遠：沿著「起點 → 終點」移動，注視點也可以移動（推向細節）。 */
export const dolly = (o: Span & {from3: V; to3: V; target: V; targetTo?: V; fov?: number | [number, number]}): Shot => (f) => {
  const t = u(f, o);
  const fov = Array.isArray(o.fov) ? lerp(o.fov[0], o.fov[1], t) : o.fov ?? 30;
  return {pos: V3(o.from3).lerp(V3(o.to3), t), target: V3(o.target).lerp(V3(o.targetTo ?? o.target), t), fov};
};

/** 特寫：從某個方向貼近目標，帶一點緩慢的漂移（不是完全靜止的畫面）。 */
export const closeUp = (o: Span & {target: V; r: number; az: number; el: number; drift?: number; fov?: number}): Shot => (f) => {
  const t = u(f, {...o, ease: ease.linear});
  const d = o.drift ?? 0.12;
  const target = V3(o.target);
  return {pos: polar(target, o.r * (1 - 0.06 * t), o.az + d * (t - 0.5), o.el + d * 0.3 * (t - 0.5)), target, fov: o.fov ?? 24};
};

/** 跟隨：攝影機與移動中的主體保持固定的相對位置（offset），注視點略微超前（lead）。 */
export const follow = (o: Span & {path: (f: number) => THREE.Vector3; offset: V; lead?: number; fov?: number}): Shot => (f) => {
  const p = o.path(f);
  const ahead = o.path(f + (o.lead ?? 8));
  return {pos: p.clone().add(V3(o.offset)), target: p.clone().lerp(ahead, 0.5), fov: o.fov ?? 30};
};

/** 自訂關鍵影格軌道（Catmull-Rom＋速度平滑）。 */
export const keys = (k: CamKey[], smooth = 14): Shot => {
  const rig = makeRig(k, smooth);
  return (f) => rig(f);
};

const mix = (a: CamState, b: CamState, t: number): CamState => ({
  pos: a.pos.clone().lerp(b.pos, t),
  target: a.target.clone().lerp(b.target, t),
  fov: lerp(a.fov, b.fov, t),
  roll: lerp(a.roll ?? 0, b.roll ?? 0, t),
});

/**
 * 串接鏡頭：每段從 at 幀開始；blend 是與上一段的銜接幀數（平滑過渡，等於一個連續的長鏡頭）。
 * cut: true 表示硬切（換場景時用）。
 */
export const sequence = (shots: {at: number; shot: Shot; blend?: number; cut?: boolean}[]): Shot => (f) => {
  let i = 0;
  for (let k = 0; k < shots.length; k++) if (f >= shots[k].at) i = k;
  const cur = shots[i];
  const s = cur.shot(f);
  if (i === 0 || cur.cut) return s;
  const b = blendFrames(shots[i - 1].shot, cur.shot, cur.at, cur.blend ?? 40);
  if (f >= cur.at + b) return s;
  const t = ease.inOut(clamp((f - cur.at) / b));
  return mix(shots[i - 1].shot(f), s, t);
};

/**
 * 兩個鏡頭之間的銜接要多長，才不會在 30 fps 成品裡看起來像「跳了一下」：
 * ease.inOut 的最快速度約為平均速度的 2 倍，所以以「每一幀最多移動到注視距離的 1.2%、注視點最多移動 1%」來推算
 * 最短的銜接長度（60 fps 時間軸），取它與指定值的較大者，上限 150 幀（2.5 秒）。
 * 位置差異很大、又希望是硬切時，用 cut: true。
 */
const blendFrames = (a: Shot, b: Shot, at: number, wanted: number) => {
  const x = a(at);
  const y = b(at);
  const dist = Math.max(0.05, (x.pos.distanceTo(x.target) + y.pos.distanceTo(y.target)) / 2);
  const move = Math.max(x.pos.distanceTo(y.pos) / (dist * 0.012), x.target.distanceTo(y.target) / (dist * 0.01), Math.abs(x.fov - y.fov) / 0.25);
  return Math.min(150, Math.max(wanted, Math.ceil(move * 2)));
};

/**
 * 手持感微動（極輕微、低頻，讓靜止鏡頭有呼吸感）。amount 以世界單位計；確定性（多個不同週期的正弦）。
 */
export const breathe = (shot: Shot, amount = 0.004, seed = 0): Shot => (f) => {
  const s = shot(f);
  const dx = wobble(f, 173, seed * 0.37) + 0.5 * wobble(f, 71, seed * 0.11 + 0.3);
  const dy = wobble(f, 211, seed * 0.53 + 0.2) + 0.5 * wobble(f, 89, seed * 0.19 + 0.7);
  const dist = s.pos.distanceTo(s.target);
  const right = new THREE.Vector3().subVectors(s.target, s.pos).cross(new THREE.Vector3(0, 1, 0)).normalize();
  const pos = s.pos.clone().addScaledVector(right, dx * amount * dist).add(new THREE.Vector3(0, dy * amount * dist, 0));
  return {...s, pos};
};

/** 檢查用：取樣一段鏡頭，回傳每幀的攝影機速度與加速度峰值（QA 用來偵測鏡頭跳動）。 */
export const sampleShot = (shot: Shot, from: number, to: number, step = 1) => {
  let prev: CamState | null = null;
  let prevV = 0;
  let maxV = 0;
  let maxA = 0;
  for (let f = from; f <= to; f += step) {
    const s = shot(f);
    if (prev) {
      const d = s.pos.distanceTo(prev.pos) / Math.max(1e-6, s.pos.distanceTo(s.target));
      maxV = Math.max(maxV, d);
      maxA = Math.max(maxA, Math.abs(d - prevV));
      prevV = d;
    }
    prev = s;
  }
  return {maxV, maxA};
};
