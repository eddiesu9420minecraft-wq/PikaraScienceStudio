import React, {useLayoutEffect, useMemo, useRef} from 'react';
import * as THREE from 'three';
import {AbsoluteFill} from 'remotion';
import {clamp, ease, lerp, progress} from '../../lib/anim';
import {palette as P} from '../../theme/palette';
import {fontStack} from '../../theme/fonts';
import {Model, manifest, styleOf, useStyle, MONO, type LoadedModel, type PartState} from '../../engine3d';
import type {ActLine} from '../types';

/**
 * test040《為什麼 GPU 無法完全取代 CPU？》各幕共用的元件。
 * v0.4.0 示範集：畫面依導演規劃 src/data/director/test040.json 製作。
 */
export const AMBER = P.amber;
export const ICE = P.ice;
// v0.4：紀錄片／電影感只用琥珀與冰藍當資訊色，其他顏色降低飽和（docs/ART_DIRECTION.md）；卡通版保留原本的糖果色。
// 顏色在模組載入時依這一集的 style 決定（決定性；同一集所有幕一致）。
const CARTOON = styleOf('test040') === 'cartoon';
export const TEAL = CARTOON ? '#39D6B8' : '#5E9AA6'; // 小G（GPU）的識別色
export const VIOLET = CARTOON ? '#8E8BFF' : '#7F84A6'; // 小R（RAM）的識別色

/** 錨點；不存在時丟出錯誤（避免畫面默默失去同步）。 */
export const A = (anchors: Record<string, number>, name: string) => {
  const v = anchors[name];
  if (v === undefined) throw new Error(`test040：找不到旁白錨點「${name}」`);
  return v;
};
/** 0–1：錨點前 lead 幀開始，dur 幀完成。 */
export const on = (frame: number, at: number, dur = 30, lead = 8) => ease.out(progress(frame, at - lead, at - lead + dur));
export const between = (frame: number, a: number, b: number, fade = 14) => clamp((frame - a) / fade) * (1 - clamp((frame - b) / fade));

/** 某幾句台詞的說話區間（角色嘴型用）。n 是這一幕的第幾句（1 起算）。 */
export const spans = (lines: ActLine[], sid: string, ns: number[], prefix = 't40'): [number, number][] =>
  ns.map((n) => {
    const l = lines.find((x) => x.id === `${prefix}-${sid}-${String(n).padStart(2, '0')}`);
    if (!l) throw new Error(`找不到台詞 ${prefix}-${sid}-${n}`);
    return [l.from, l.to] as [number, number];
  });

/** 依真實尺寸換算模型之間的相對比例：把 id 縮放到與 ref（縮放 refScale）相同的世界比例。 */
export const realScale = (id: string, ref: string, refScale: number) => {
  const m = manifest.models[id]?.realSizeMm;
  const r = manifest.models[ref]?.realSizeMm;
  if (!m || !r) return refScale;
  return (refScale * Math.max(...m)) / Math.max(...r);
};
export const sizeOf = (id: string): [number, number, number] => {
  const b = manifest.models[id]?.bounds;
  return b ? [b.max[0] - b.min[0], b.max[1] - b.min[1], b.max[2] - b.min[2]] : [1, 1, 1];
};

// ------------------------------------------------------------------ 2D 疊加元件
export const FadeEdges: React.FC<{frame: number; duration: number; fadeIn?: number; fadeOut?: number}> = ({frame, duration, fadeIn = 16, fadeOut = 14}) => {
  const o = Math.max(1 - clamp(frame / fadeIn), clamp((frame - (duration - fadeOut)) / fadeOut));
  return o > 0.001 ? <AbsoluteFill style={{background: P.ink, opacity: fadeIn === 0 && frame < duration - fadeOut ? 0 : o, pointerEvents: 'none'}} /> : null;
};

export const Schematic: React.FC<{show: number; x?: number; y?: number; text?: string}> = ({show, x = 1690, y = 84, text = '示意圖'}) =>
  show > 0.01 ? (
    <div style={{position: 'absolute', left: x, top: y, opacity: show * 0.85, fontFamily: fontStack, fontSize: 20, letterSpacing: '0.16em', color: P.mist, border: `1px solid ${P.line}`, padding: '5px 14px 5px 16px', borderRadius: 2, background: 'rgba(9,13,24,0.4)'}}>{text}</div>
  ) : null;

/** 大數字計數（跳動到目標值）。 */
export const Counter: React.FC<{frame: number; from: number; value: number; x: number; y: number; start: number; dur?: number; label: string; color?: string; size?: number; align?: 'left' | 'right' | 'center'; suffix?: string; text?: string; until?: number}> = ({
  frame,
  from,
  value,
  x,
  y,
  start,
  dur = 50,
  label,
  color = AMBER,
  size = 120,
  align = 'left',
  suffix = '',
  text,
  until,
}) => {
  const tech = useStyle().ui === 'tech';
  const k = ease.out(progress(frame, start, start + dur));
  const show = clamp((frame - start + 10) / 14) * (until === undefined ? 1 : 1 - clamp((frame - until) / 16));
  if (show <= 0) return null;
  const n = Math.round(lerp(from, value, k));
  return (
    <div style={{position: 'absolute', left: align === 'left' ? x : undefined, right: align === 'right' ? 1920 - x : undefined, top: y, width: align === 'center' ? 0 : undefined, opacity: show, transform: `translateY(${(1 - show) * 24}px)`, textAlign: align, fontFamily: fontStack, whiteSpace: 'nowrap', display: align === 'center' ? 'flex' : 'block', flexDirection: 'column', alignItems: 'center'}}>
      <div style={{fontSize: tech ? size * 0.82 : size, fontWeight: tech ? 300 : 800, fontFamily: tech ? MONO : undefined, color, lineHeight: 1, fontVariantNumeric: 'tabular-nums', letterSpacing: tech ? '-0.02em' : undefined, textShadow: tech ? 'none' : `0 0 40px ${color}55`}}>
        {text ?? n.toLocaleString('en-US')}
        <span style={{fontSize: size * 0.36, marginLeft: 10, fontWeight: 700}}>{suffix}</span>
      </div>
      <div style={{fontSize: tech ? 26 : 34, color: tech ? P.mist : P.paper, marginTop: 14, fontWeight: tech ? 400 : 500, letterSpacing: '0.06em', borderTop: tech ? `1px solid ${color}88` : undefined, paddingTop: tech ? 10 : 0}}>{label}</div>
    </div>
  );
};

/** 畫面上的關鍵詞（旁白念到時出現）：大字＋細底線，不加卡片。 */
const SoftTerm: React.FC<{frame: number; at: number; until?: number; text: string; sub?: string; x?: number; y?: number; color?: string; size?: number; align?: 'left' | 'center' | 'right'}> = ({frame, at, until, text, sub, x = 960, y = 150, color = AMBER, size = 76, align = 'center'}) => {
  const k = on(frame, at, 26, 6);
  const out = until === undefined ? 0 : ease.in(clamp((frame - until) / 14));
  const o = k * (1 - out);
  if (o <= 0.001) return null;
  const tx = align === 'center' ? '-50%' : align === 'right' ? '-100%' : '0';
  return (
    <div style={{position: 'absolute', left: x, top: y, transform: `translate(${tx}, ${(1 - k) * 26}px)`, opacity: o, fontFamily: fontStack, textAlign: align, whiteSpace: 'nowrap'}}>
      <div style={{fontSize: size, fontWeight: 800, color: P.paper, letterSpacing: '0.06em', textShadow: '0 4px 30px rgba(0,0,0,0.75)'}}>{text}</div>
      <div style={{height: 5, background: color, width: `${k * 100}%`, margin: align === 'center' ? '12px auto 0' : align === 'right' ? '12px 0 0 auto' : '12px 0 0', borderRadius: 3, boxShadow: `0 0 24px ${color}`}} />
      {sub ? <div style={{fontSize: size * 0.42, color: P.paper, opacity: 0.9, marginTop: 14, letterSpacing: '0.08em', fontWeight: 500, textShadow: '0 2px 16px rgba(0,0,0,0.95), 0 0 6px rgba(0,0,0,0.8)'}}>{sub}</div> : null}
    </div>
  );
};

/** 科技設計語言的字卡：等寬字型的小標（章節代號）＋細線＋中等字重的標題，不加光暈。 */
const TechTerm: typeof SoftTerm = ({frame, at, until, text, sub, x = 960, y = 150, color = AMBER, size = 76, align = 'center'}) => {
  const k = on(frame, at, 22, 6);
  const out = until === undefined ? 0 : ease.in(clamp((frame - until) / 14));
  const o = k * (1 - out);
  if (o <= 0.001) return null;
  const s = size * 0.72;
  const tx = align === 'center' ? '-50%' : align === 'right' ? '-100%' : '0';
  return (
    <div style={{position: 'absolute', left: x, top: y, transform: `translate(${tx}, ${(1 - k) * 12}px)`, opacity: o, fontFamily: fontStack, textAlign: align, whiteSpace: 'nowrap'}}>
      <div style={{display: 'flex', alignItems: 'center', gap: 14, justifyContent: align === 'center' ? 'center' : align === 'right' ? 'flex-end' : 'flex-start', marginBottom: 10}}>
        <div style={{width: 8, height: 8, background: color}} />
        <div style={{height: 1.5, width: 120 * k, background: color, opacity: 0.85}} />
      </div>
      <div style={{fontSize: s, fontWeight: 600, color: P.paper, letterSpacing: '0.02em', textShadow: '0 2px 18px rgba(0,0,0,0.6)'}}>{text}</div>
      {sub ? <div style={{fontSize: s * 0.4, color: P.mist, marginTop: 10, letterSpacing: '0.04em', fontWeight: 400}}>{sub}</div> : null}
    </div>
  );
};

/** 畫面上的關鍵詞（旁白念到時出現）。紀錄片風格用 TechTerm，卡通風格用原本的大字卡。 */
export const Term: typeof SoftTerm = (p) => (useStyle().ui === 'tech' ? <TechTerm {...p} /> : <SoftTerm {...p} />);

// ------------------------------------------------------------------ 3D 佈景
/**
 * 直立的主機板（直立式機殼裡主機板本來就是立著的），上面可選擇裝上 CPU、記憶體、顯示卡。
 * children 位於主機板的模型座標系（y 朝上、板面在 XZ 平面），可以直接沿著板面畫資料流。
 */
export const BoardWall: React.FC<{
  scale?: number;
  position?: [number, number, number];
  /** 板子後仰的角度（0 = 完全直立）。 */
  tilt?: number;
  seat?: {cpu?: boolean; ram?: boolean; gpu?: boolean};
  cpuParts?: Record<string, PartState>;
  gpuClipTime?: number;
  children?: React.ReactNode;
  lod?: number;
}> = ({scale = 7, position = [0, 0, -2.4], tilt = 0.12, seat = {}, cpuParts, gpuClipTime, children, lod = 0}) => {
  const mounts = (manifest.models.motherboard?.mounts ?? {}) as {cpu?: number[]; dimm?: number[][]; pcie?: number[]};
  const [, , d] = sizeOf('motherboard');
  // 模型平躺在 XZ 平面：繞 X 軸立起來，板面朝 +Z；再把底邊放到 y=0
  return (
    <group position={position}>
      <group rotation={[Math.PI / 2 - tilt, 0, 0]} scale={scale} position={[0, (d * scale) / 2, 0]}>
        <Model id="motherboard" lod={lod}>
          {seat.cpu && mounts.cpu ? <Model id="cpu" position={mounts.cpu as [number, number, number]} scale={realScale('cpu', 'motherboard', 1)} parts={cpuParts} /> : null}
          {seat.ram && mounts.dimm
            ? mounts.dimm.slice(0, 2).map((p, i) => <Model key={i} id="ram_dimm" position={p as [number, number, number]} rotation={[0, Math.PI / 2, 0]} scale={realScale('ram_dimm', 'motherboard', 1)} />)
            : null}
          {seat.gpu && mounts.pcie
            ? (() => {
                // 顯示卡插在 PCIe 插槽上：繞 X 轉 90°（卡面垂直於主機板、風扇朝機殼下方），金手指對準插槽
                const gs = realScale('gpu_card', 'motherboard', 1);
                const e = ((manifest.models.gpu_card?.mounts ?? {}) as {pcie_edge?: number[]}).pcie_edge ?? [0, 0, 0];
                const pos: [number, number, number] = [mounts.pcie[0] - gs * e[0], mounts.pcie[1] + gs * e[2], mounts.pcie[2] - gs * e[1]];
                return <Model id="gpu_card" position={pos} rotation={[Math.PI / 2, 0, 0]} scale={gs} clips={gpuClipTime !== undefined ? [{name: 'fan_spin', time: gpuClipTime}] : undefined} />;
              })()
            : null}
          {children}
        </Model>
      </group>
    </group>
  );
};

/** 把板子模型座標轉成世界座標（給攝影機與 2D 標註用）；與 BoardWall 的變換一致。 */
export const boardToWorld = (p: number[], scale = 7, position: [number, number, number] = [0, 0, -2.4], tilt = 0.12) => {
  const [, , d] = sizeOf('motherboard');
  const m = new THREE.Matrix4()
    .makeTranslation(position[0], position[1] + (d * scale) / 2, position[2])
    .multiply(new THREE.Matrix4().makeRotationX(Math.PI / 2 - tilt))
    .multiply(new THREE.Matrix4().makeScale(scale, scale, scale));
  return new THREE.Vector3(p[0], p[1], p[2]).applyMatrix4(m);
};

/** 指令／資料塊：卡通版是圓角發光方塊；紀錄片版是小倒角的深色金屬塊（像晶片封裝），不是玩具積木。 */
export const Block: React.FC<{position: [number, number, number] | THREE.Vector3; size?: [number, number, number]; color?: string; glow?: number; opacity?: number; scale?: number; rotation?: [number, number, number]}> = ({position, size = [0.16, 0.1, 0.16], color = AMBER, glow = 1.2, opacity = 1, scale = 1, rotation}) => {
  const tech = useStyle().ui === 'tech';
  const geo = useMemo(() => {
    const [w, h, d] = size;
    const r = Math.min(w, h, d) * (tech ? 0.06 : 0.22);
    const s = new THREE.Shape();
    const x = -w / 2;
    const y = -d / 2;
    s.moveTo(x + r, y);
    s.lineTo(x + w - r, y);
    s.quadraticCurveTo(x + w, y, x + w, y + r);
    s.lineTo(x + w, y + d - r);
    s.quadraticCurveTo(x + w, y + d, x + w - r, y + d);
    s.lineTo(x + r, y + d);
    s.quadraticCurveTo(x, y + d, x, y + d - r);
    s.lineTo(x, y + r);
    s.quadraticCurveTo(x, y, x + r, y);
    const g = new THREE.ExtrudeGeometry(s, {depth: h - r * 0.8, bevelEnabled: true, bevelThickness: r * 0.4, bevelSize: r * 0.4, bevelSegments: 3, curveSegments: 6});
    g.rotateX(-Math.PI / 2);
    g.translate(0, -h / 2 + r * 0.4, 0);
    return g;
  }, [size[0], size[1], size[2], tech]);
  useLayoutEffect(() => () => geo.dispose(), [geo]);
  const pos = Array.isArray(position) ? position : ([position.x, position.y, position.z] as [number, number, number]);
  const body = useMemo(() => (tech ? new THREE.Color(color).lerp(new THREE.Color('#1A2233'), 0.55) : new THREE.Color(color)), [color, tech]);
  if (opacity <= 0.002 || scale <= 0.002) return null;
  // 紀錄片風格：深色金屬外殼、只有邊緣與內部微微發光（像晶片上的訊號），不是糖果色的發光方塊
  return (
    <mesh geometry={geo} position={pos} rotation={rotation} scale={scale} castShadow receiveShadow>
      <meshStandardMaterial color={body} emissive={color} emissiveIntensity={tech ? glow * 0.45 : glow} roughness={tech ? 0.38 : 0.35} metalness={tech ? 0.75 : 0.2} transparent={opacity < 1} opacity={opacity} />
    </mesh>
  );
};

/** 取得模型某個零件的世界包圍盒（每幀更新到 ref）。 */
export const usePartBox = () => {
  const model = useRef<LoadedModel | null>(null);
  const onReady = useMemo(() => (m: LoadedModel) => void (model.current = m), []);
  const boxOf = (part: string) => {
    const o = model.current?.parts[part];
    return o ? new THREE.Box3().setFromObject(o) : null;
  };
  return {onReady, boxOf, model};
};

/** 硬切前後的短暫壓黑（換場景時讓切換不刺眼）。 */
export const Dip: React.FC<{frame: number; at: number; half?: number}> = ({frame, at, half = 9}) => {
  const o = clamp(1 - Math.abs(frame - at) / half);
  return o > 0.001 ? <AbsoluteFill style={{background: P.ink, opacity: o, pointerEvents: 'none'}} /> : null;
};
