import {useEffect, useLayoutEffect, useMemo, useRef, useState} from 'react';
import {useThree} from '@react-three/fiber';
import * as THREE from 'three';
import {continueRender, delayRender, staticFile} from 'remotion';
import {GLTFLoader, type GLTF} from 'three/examples/jsm/loaders/GLTFLoader.js';
import {clone as cloneSkinned} from 'three/examples/jsm/utils/SkeletonUtils.js';
import manifestJson from '../../public/assets/models/manifest.json';

/**
 * 3D 資產管理：
 *  - 模型清單 public/assets/models/manifest.json（來源、授權、零件、LOD、動畫、Morph Target）
 *  - GLB 載入快取（同一個檔案在一個分頁內只解析一次；幾何與貼圖由所有實例共用）
 *  - 參考計數與釋放（沒有場景使用、且快取超過上限時 dispose 幾何／材質／貼圖，避免 VRAM 累積）
 *  - 載入期間以 delayRender 擋住該幀（逐幀確定性：不會出現「模型還沒載入」的畫面）
 */
export type PartInfo = {name: string; label_zh?: string; label_en?: string; explode?: [number, number, number]; order?: number; micro?: boolean};
export type License = {type: string; spdx?: string; author?: string; source?: string; url?: string; acquired?: string; proof?: string};
export type ModelInfo = {
  file: string;
  lods?: {level: number; file: string; tris?: number}[];
  title_zh?: string;
  category?: string;
  tris?: number;
  bounds?: {min: number[]; max: number[]};
  realSizeMm?: number[];
  parts?: PartInfo[];
  animations?: string[];
  morphs?: Record<string, string[]>;
  mounts?: Record<string, unknown>;
  license: License;
};
type Manifest = {version: number; models: Record<string, ModelInfo>; hdri?: Record<string, {file: string; license: License}>};
export const manifest = manifestJson as unknown as Manifest;

export const modelInfo = (id: string): ModelInfo => {
  const m = manifest.models[id];
  if (!m) throw new Error(`[engine3d] 模型清單中沒有「${id}」（public/assets/models/manifest.json）`);
  return m;
};

type Entry = {url: string; promise: Promise<GLTF>; gltf: GLTF | null; refs: number; lastUsed: number; bytes: number};
const cache = new Map<string, Entry>();
let tick = 0;
/** 沒有人使用的模型最多保留幾個（下一幕通常會再用到同一批模型）。 */
const MAX_IDLE = 4;

const disposeGltf = (g: GLTF) => {
  const seen = new Set<unknown>();
  g.scene.traverse((o) => {
    const m = o as THREE.Mesh;
    if (m.geometry && !seen.has(m.geometry)) {
      seen.add(m.geometry);
      m.geometry.dispose();
    }
    for (const mat of m.material ? (Array.isArray(m.material) ? m.material : [m.material]) : []) {
      if (seen.has(mat)) continue;
      seen.add(mat);
      for (const v of Object.values(mat)) {
        if (v && (v as THREE.Texture).isTexture && !seen.has(v)) {
          seen.add(v);
          (v as THREE.Texture).dispose();
        }
      }
      mat.dispose();
    }
  });
};

const evict = () => {
  const idle = [...cache.values()].filter((e) => e.refs === 0 && e.gltf).sort((a, b) => a.lastUsed - b.lastUsed);
  while (idle.length > MAX_IDLE) {
    const e = idle.shift()!;
    disposeGltf(e.gltf!);
    cache.delete(e.url);
  }
};

const prepare = (g: GLTF) => {
  g.scene.traverse((o) => {
    const m = o as THREE.Mesh;
    if (!m.isMesh) return;
    m.castShadow = true;
    m.receiveShadow = true;
    for (const mat of Array.isArray(m.material) ? m.material : [m.material]) {
      const s = mat as THREE.MeshStandardMaterial;
      // 貼圖的各向異性過濾：斜看 PCB 走線、拉絲金屬時不糊
      for (const t of [s.map, s.normalMap, s.roughnessMap, s.metalnessMap, s.aoMap, s.emissiveMap]) if (t) t.anisotropy = 8;
    }
  });
  return g;
};

const load = (url: string): Entry => {
  let e = cache.get(url);
  if (!e) {
    const entry: Entry = {url, promise: null as unknown as Promise<GLTF>, gltf: null, refs: 0, lastUsed: 0, bytes: 0};
    entry.promise = new Promise<GLTF>((res, rej) => {
      new GLTFLoader().load(
        url,
        (g) => {
          entry.gltf = prepare(g);
          res(g);
        },
        undefined,
        (err) => rej(new Error(`[engine3d] 模型載入失敗：${url}（${(err as Error)?.message ?? err}）`)),
      );
    });
    cache.set(url, entry);
    e = entry;
  }
  return e;
};

export const modelUrl = (id: string, lod = 0) => {
  const info = modelInfo(id);
  const file = lod > 0 ? info.lods?.find((l) => l.level === lod)?.file ?? info.file : info.file;
  return staticFile(`assets/models/${file}`);
};

export type LoadedModel = {
  /** 這個實例自己的節點樹（幾何與貼圖與快取共用；cloneMaterials 時材質是自己的，可以單獨改透明度／剖面）。 */
  root: THREE.Object3D;
  parts: Record<string, THREE.Object3D>;
  /** 零件的原始位置（爆炸圖以此為基準）。 */
  rest: Record<string, THREE.Vector3>;
  info: ModelInfo;
  clips: Record<string, THREE.AnimationClip>;
  mixer: THREE.AnimationMixer;
  materials: THREE.Material[];
  /** name → 具有 Morph Target 的 Mesh 清單（一個節點可能含多個 primitive）。 */
  morphMeshes: Record<string, THREE.Mesh[]>;
};

/**
 * 載入模型並回傳這個元件專用的實例；尚未載入完成時回傳 null（該幀被 delayRender 擋住）。
 * lod：0 = 完整模型；1 = 低面數（遠景、大量複製時使用）。
 */
export const useModel = (id: string, opts: {lod?: number; cloneMaterials?: boolean} = {}): LoadedModel | null => {
  const {lod = 0, cloneMaterials = false} = opts;
  const url = modelUrl(id, lod);
  // 記住「這份資料屬於哪個檔案」：同一個元件實例可能被 React 沿用去顯示另一個模型（id 或 lod 改變），
  // 在新模型載入完成之前不能把上一個模型的資料當成新的來用。
  const [loaded, setLoaded] = useState<{url: string; gltf: GLTF} | null>(() => {
    const g = cache.get(url)?.gltf;
    return g ? {url, gltf: g} : null;
  });
  const gltf = loaded && loaded.url === url ? loaded.gltf : null;
  const advance = useThree((s) => s.advance);
  // 這一幀要等到「模型已經掛進場景、而且畫布重新畫過」才放行：
  // 只在載入完成時 continueRender 不夠——React 還沒把模型掛上去，而且 ThreeCanvas 只在換幀時重畫。
  const pending = useRef<number | null>(null);
  const release = () => {
    if (pending.current !== null) {
      continueRender(pending.current);
      pending.current = null;
    }
  };
  useLayoutEffect(() => {
    const e = load(url);
    e.refs++;
    e.lastUsed = ++tick;
    let alive = true;
    if (e.gltf) {
      // 已在快取裡，但這個元件上一幀顯示的是別的模型：這一幀同樣要等「新模型掛上去並重畫」才放行
      if (!loaded || loaded.url !== url) pending.current = delayRender(`engine3d: 切換模型 ${id}`, {timeoutInMilliseconds: 120000});
      setLoaded({url, gltf: e.gltf});
    }
    else {
      pending.current = delayRender(`engine3d: 載入模型 ${id}`, {timeoutInMilliseconds: 120000});
      e.promise.then(
        (g) => {
          if (alive) setLoaded({url, gltf: g});
          else release();
        },
        (err) => {
          release();
          throw err;
        },
      );
    }
    return () => {
      alive = false;
      release();
      e.refs--;
      e.lastUsed = ++tick;
      evict();
    };
  }, [url, id]);
  useEffect(() => {
    if (!gltf || pending.current === null) return;
    advance(performance.now()); // 模型的 layout effect（零件狀態）已套用，重畫這一幀
    release();
  }, [gltf, advance]);

  return useMemo(() => {
    if (!gltf) return null;
    const info = modelInfo(id);
    const root = cloneSkinned(gltf.scene);
    const materials: THREE.Material[] = [];
    if (cloneMaterials) {
      const map = new Map<THREE.Material, THREE.Material>();
      root.traverse((o) => {
        const m = o as THREE.Mesh;
        if (!m.isMesh) return;
        const conv = (x: THREE.Material) => {
          let c = map.get(x);
          if (!c) {
            c = x.clone();
            map.set(x, c);
            materials.push(c);
          }
          return c;
        };
        m.material = Array.isArray(m.material) ? m.material.map(conv) : conv(m.material);
      });
    }
    const parts: Record<string, THREE.Object3D> = {};
    const rest: Record<string, THREE.Vector3> = {};
    const morphMeshes: Record<string, THREE.Mesh[]> = {};
    root.traverse((o) => {
      if (o.name && !parts[o.name]) {
        parts[o.name] = o;
        rest[o.name] = o.position.clone();
      }
      const m = o as THREE.Mesh;
      if (m.isMesh && m.morphTargetDictionary) {
        // GLTFLoader 會把多 primitive 的 mesh 拆成 <name>_1、<name>_2：往上找具名節點
        const names = new Set<string>([m.name, m.parent?.name ?? '']);
        for (const n of names) if (n) (morphMeshes[n] ??= []).push(m);
      }
    });
    const clips: Record<string, THREE.AnimationClip> = {};
    for (const c of gltf.animations) clips[c.name] = c;
    return {root, parts, rest, info, clips, mixer: new THREE.AnimationMixer(root), materials, morphMeshes};
  }, [gltf, id, cloneMaterials]);
};

/** 目前快取狀態（診斷用）。 */
export const assetCacheStats = () => ({models: cache.size, inUse: [...cache.values()].filter((e) => e.refs > 0).length});
