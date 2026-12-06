import React, {useLayoutEffect, useMemo} from 'react';
import * as THREE from 'three';
import {clamp, ease, type EaseFn} from '../lib/anim';
import {useModel, type LoadedModel} from './assets';

/**
 * 高品質模型（GLB）元件：零件動畫、爆炸拆解、剖面、動畫片段、Morph Target、LOD。
 * 所有狀態都是 props 的純函式（由 frame 算出），不使用經過時間。
 */
export type PartState = {
  /** 額外位移（模型單位，加在原位＋爆炸位移之上）。 */
  offset?: [number, number, number];
  /** 額外旋轉（弧度，加在原始旋轉之上）。 */
  rotate?: [number, number, number];
  scale?: number;
  visible?: boolean;
  /** 0–1；需要 <Model cloneMaterials>。 */
  opacity?: number;
  /** 發光顏色與強度（強調某個零件）；需要 cloneMaterials。 */
  glow?: {color: string; intensity: number};
  /** 這個零件自己的爆炸量（覆蓋整體 explode）。 */
  explode?: number;
};

export type ClipPlay = {name: string; /** 秒 */ time: number; weight?: number; loop?: boolean};

export type ModelProps = {
  id: string;
  lod?: number;
  position?: [number, number, number];
  rotation?: [number, number, number];
  scale?: number | [number, number, number];
  /** 整體爆炸量 0–1（依 manifest／GLB extras 的 explode 向量與 order 依序展開）。 */
  explode?: number;
  /** 爆炸距離倍率。 */
  explodeScale?: number;
  /** 依拆解順序錯開：0 = 同時，1 = 一個接一個。 */
  explodeStagger?: number;
  explodeEase?: EaseFn;
  parts?: Record<string, PartState>;
  /** 動畫片段（可多個，以 weight 混合）。 */
  clips?: ClipPlay[];
  /** Morph Target：{節點名稱: {目標名稱: 0–1}} */
  morphs?: Record<string, Record<string, number>>;
  /** 剖面：世界座標平面（normal·p + constant = 0），法線指向保留的一側。需要 cloneMaterials。 */
  clip?: {normal: [number, number, number]; constant: number} | null;
  cloneMaterials?: boolean;
  /** 整體透明度（需要 cloneMaterials）。 */
  opacity?: number;
  envMapIntensity?: number;
  visible?: boolean;
  /** 隱藏標記為 micro 的零件（微觀結構，預設隱藏，特寫時才顯示）。 */
  showMicro?: boolean;
  onReady?: (m: LoadedModel) => void;
  children?: React.ReactNode;
};

type Extras = {explode?: number[]; order?: number; micro?: boolean | number};

const setOpacity = (root: THREE.Object3D, o: number) => {
  root.traverse((n) => {
    const m = n as THREE.Mesh;
    if (!m.isMesh) return;
    for (const mat of Array.isArray(m.material) ? m.material : [m.material]) {
      const base = (mat.userData.baseOpacity ??= mat.opacity) as number;
      const baseT = (mat.userData.baseTransparent ??= mat.transparent) as boolean;
      mat.opacity = base * o;
      mat.transparent = baseT || o < 0.999;
      mat.depthWrite = o > 0.6;
    }
  });
};

const setGlow = (root: THREE.Object3D, glow: PartState['glow'] | undefined) => {
  root.traverse((n) => {
    const m = n as THREE.Mesh;
    if (!m.isMesh) return;
    for (const mat of Array.isArray(m.material) ? m.material : [m.material]) {
      const s = mat as THREE.MeshStandardMaterial;
      if (!s.emissive) continue;
      const u = s.userData as {baseEmissive?: THREE.Color; baseEmissiveIntensity?: number};
      u.baseEmissive ??= s.emissive.clone();
      u.baseEmissiveIntensity ??= s.emissiveIntensity;
      if (glow && glow.intensity > 0) {
        s.emissive.set(glow.color);
        s.emissiveIntensity = glow.intensity;
      } else {
        s.emissive.copy(u.baseEmissive);
        s.emissiveIntensity = u.baseEmissiveIntensity;
      }
    }
  });
};

export const Model: React.FC<ModelProps> = ({
  id,
  lod = 0,
  position,
  rotation,
  scale,
  explode = 0,
  explodeScale = 1,
  explodeStagger = 0.55,
  explodeEase = ease.inOut,
  parts,
  clips,
  morphs,
  clip = null,
  cloneMaterials,
  opacity,
  envMapIntensity,
  visible = true,
  showMicro = false,
  onReady,
  children,
}) => {
  const needOwnMaterials = cloneMaterials ?? (clip !== null || opacity !== undefined || Object.values(parts ?? {}).some((p) => p.opacity !== undefined || p.glow));
  const m = useModel(id, {lod, cloneMaterials: needOwnMaterials});
  const plane = useMemo(() => new THREE.Plane(), []);
  const actions = useMemo(() => new Map<string, THREE.AnimationAction>(), [m]);
  // 零件的原始旋轉／縮放（位置在 m.rest）
  const restRS = useMemo(() => {
    const r: Record<string, {q: THREE.Quaternion; s: THREE.Vector3}> = {};
    if (m) for (const [k, o] of Object.entries(m.parts)) r[k] = {q: o.quaternion.clone(), s: o.scale.clone()};
    return r;
  }, [m]);
  // 有爆炸向量的零件（manifest 優先，否則讀 GLB extras）
  const explodable = useMemo(() => {
    if (!m) return [] as {name: string; v: THREE.Vector3; order: number; micro: boolean}[];
    const list: {name: string; v: THREE.Vector3; order: number; micro: boolean}[] = [];
    const fromManifest = new Map((m.info.parts ?? []).map((p) => [p.name, p]));
    for (const [name, o] of Object.entries(m.parts)) {
      const ex = (o.userData ?? {}) as Extras;
      const mp = fromManifest.get(name);
      const v = mp?.explode ?? ex.explode;
      const micro = !!(mp?.micro ?? ex.micro);
      if (v || micro) list.push({name, v: new THREE.Vector3(...((v ?? [0, 0, 0]) as [number, number, number])), order: mp?.order ?? ex.order ?? 0, micro});
    }
    return list.sort((a, b) => a.order - b.order);
  }, [m]);

  useLayoutEffect(() => {
    if (m && onReady) onReady(m);
  }, [m, onReady]);

  useLayoutEffect(() => {
    if (!m) return;
    const n = Math.max(1, explodable.filter((p) => !p.micro).length);
    const q = new THREE.Quaternion();
    const e = new THREE.Euler();
    // 1) 動畫片段（先算，零件狀態再疊上去）
    if (clips?.length || actions.size) {
      const want = new Map((clips ?? []).map((c) => [c.name, c]));
      for (const [name, c] of want) {
        if (!actions.has(name)) {
          const clipObj = m.clips[name];
          if (!clipObj) throw new Error(`[engine3d] 模型 ${id} 沒有動畫片段「${name}」（有：${Object.keys(m.clips).join('、') || '無'}）`);
          const a = m.mixer.clipAction(clipObj);
          a.play();
          actions.set(name, a);
        }
        const a = actions.get(name)!;
        const d = a.getClip().duration || 1;
        a.enabled = true;
        a.setEffectiveWeight(c.weight ?? 1);
        a.setLoop(c.loop === false ? THREE.LoopOnce : THREE.LoopRepeat, Infinity);
        a.clampWhenFinished = true;
        a.time = c.loop === false ? clamp(c.time, 0, d) : ((c.time % d) + d) % d;
      }
      for (const [name, a] of actions) if (!want.has(name)) a.setEffectiveWeight(0);
      m.mixer.update(0); // 只套用目前的 time，不前進（確定性）
    }
    // 2) 爆炸＋零件狀態
    const done = new Set<string>();
    let idx = 0;
    for (const p of explodable) {
      const o = m.parts[p.name];
      const st = parts?.[p.name];
      const raw = st?.explode ?? explode;
      const k = p.micro ? 0 : idx++;
      // 依拆解順序錯開：每個零件佔用 [k·s, k·s + 1−s·(n−1)/n] 這一段
      const span = 1 - explodeStagger * ((n - 1) / n);
      const t = explodeEase(clamp((raw - (explodeStagger * k) / n) / Math.max(1e-4, span)));
      o.position.copy(m.rest[p.name]).addScaledVector(p.v, t * explodeScale);
      if (p.micro) o.visible = showMicro && st?.visible !== false;
      done.add(p.name);
    }
    for (const [name, st] of Object.entries(parts ?? {})) {
      const o = m.parts[name];
      if (!o) throw new Error(`[engine3d] 模型 ${id} 沒有零件「${name}」（有：${Object.keys(m.parts).slice(0, 40).join('、')}）`);
      if (!done.has(name)) o.position.copy(m.rest[name]);
      if (st.offset) o.position.add(new THREE.Vector3(...st.offset));
      const r = restRS[name];
      if (st.rotate) o.quaternion.copy(r.q).multiply(q.setFromEuler(e.set(st.rotate[0], st.rotate[1], st.rotate[2])));
      else if (!clips?.length) o.quaternion.copy(r.q);
      o.scale.copy(r.s).multiplyScalar(st.scale ?? 1);
      if (st.visible !== undefined && !(explodable.find((x) => x.name === name)?.micro && !showMicro)) o.visible = st.visible;
      if (needOwnMaterials) {
        if (st.opacity !== undefined) setOpacity(o, st.opacity * (opacity ?? 1));
        setGlow(o, st.glow);
      }
    }
    // 3) 整體透明度、剖面、環境反射
    if (needOwnMaterials) {
      if (opacity !== undefined) {
        // 有自己 opacity 的零件已在上面處理（已乘上整體透明度），其餘套用整體透明度
        const skip = new Set(Object.entries(parts ?? {}).filter(([, s]) => s.opacity !== undefined).map(([k]) => k));
        if (!skip.size) setOpacity(m.root, opacity);
        else {
          m.root.traverse((n2) => {
            const mesh = n2 as THREE.Mesh;
            if (!mesh.isMesh) return;
            let p: THREE.Object3D | null = mesh;
            while (p && p !== m.root) {
              if (skip.has(p.name)) return;
              p = p.parent;
            }
            setOpacity(mesh, opacity);
          });
        }
      }
      const planes = clip ? [plane.set(new THREE.Vector3(...clip.normal).normalize(), clip.constant)] : [];
      for (const mat of m.materials) {
        mat.clippingPlanes = planes;
        mat.clipShadows = true;
        if (clip) mat.side = THREE.DoubleSide;
        if (envMapIntensity !== undefined) (mat as THREE.MeshStandardMaterial).envMapIntensity = envMapIntensity;
      }
    }
    // 4) Morph Target
    if (morphs) {
      for (const [node, targets] of Object.entries(morphs)) {
        const meshes = m.morphMeshes[node];
        if (!meshes) throw new Error(`[engine3d] 模型 ${id} 的節點「${node}」沒有 Morph Target（有：${Object.keys(m.morphMeshes).join('、') || '無'}）`);
        for (const mesh of meshes) {
          for (const [t, w] of Object.entries(targets)) {
            const i = mesh.morphTargetDictionary![t];
            if (i !== undefined) mesh.morphTargetInfluences![i] = w;
          }
        }
      }
    }
  });

  // 卸載時停止動畫並釋放自己的材質（幾何與貼圖由快取管理）
  useLayoutEffect(
    () => () => {
      if (!m) return;
      m.mixer.stopAllAction();
      m.mixer.uncacheRoot(m.root);
      for (const mat of m.materials) mat.dispose();
    },
    [m],
  );

  if (!m) return null;
  const s = scale === undefined ? 1 : scale;
  return (
    <group position={position} rotation={rotation} scale={s} visible={visible}>
      <primitive object={m.root} />
      {children}
    </group>
  );
};

/**
 * 大量複製同一個模型（例如成千上萬個 GPU 運算核心）：每個零件的幾何合併為 InstancedMesh，一次繪製。
 * transforms(i) 回傳第 i 個實例的位置／旋轉／縮放（可依 frame 動畫）。建議搭配 lod=1。
 */
export const ModelInstances: React.FC<{
  id: string;
  count: number;
  lod?: number;
  transform: (i: number, out: THREE.Object3D) => void;
  /** 每個實例的顏色（乘在材質顏色上）。 */
  color?: (i: number, out: THREE.Color) => void;
  castShadow?: boolean;
  /** 變更時重新計算矩陣（通常傳 frame）。 */
  deps?: unknown;
}> = ({id, count, lod = 1, transform, color, castShadow = true, deps}) => {
  const m = useModel(id, {lod});
  const built = useMemo(() => {
    if (!m) return null;
    m.root.updateMatrixWorld(true);
    const group = new THREE.Group();
    const items: {inst: THREE.InstancedMesh; local: THREE.Matrix4}[] = [];
    m.root.traverse((o) => {
      const mesh = o as THREE.Mesh;
      if (!mesh.isMesh) return;
      const inst = new THREE.InstancedMesh(mesh.geometry, mesh.material, count);
      inst.castShadow = castShadow;
      inst.receiveShadow = true;
      inst.frustumCulled = false;
      items.push({inst, local: mesh.matrixWorld.clone()});
      group.add(inst);
    });
    return {group, items};
  }, [m, count, castShadow]);
  useLayoutEffect(() => {
    if (!built) return;
    const dummy = new THREE.Object3D();
    const mat = new THREE.Matrix4();
    const col = new THREE.Color();
    for (let i = 0; i < count; i++) {
      dummy.position.set(0, 0, 0);
      dummy.rotation.set(0, 0, 0);
      dummy.scale.set(1, 1, 1);
      transform(i, dummy);
      dummy.updateMatrix();
      for (const it of built.items) {
        mat.multiplyMatrices(dummy.matrix, it.local);
        it.inst.setMatrixAt(i, mat);
        if (color) {
          col.set(1, 1, 1);
          color(i, col);
          it.inst.setColorAt(i, col);
        }
      }
    }
    for (const it of built.items) {
      it.inst.instanceMatrix.needsUpdate = true;
      if (it.inst.instanceColor) it.inst.instanceColor.needsUpdate = true;
    }
  }, [built, count, transform, color, deps]);
  useLayoutEffect(() => () => built?.items.forEach((it) => it.inst.dispose()), [built]);
  return built ? <primitive object={built.group} /> : null;
};

/**
 * 依攝影機距離自動切換 LOD（遠處用低面數）。切換點用遲滯區間避免邊界抖動；
 * 判斷只依賴 props（距離），所以同一幀永遠選到同一級。
 */
export const lodFor = (distance: number, size = 1, threshold = 9) => (distance / Math.max(1e-6, size) > threshold ? 1 : 0);
