import React, {useMemo} from 'react';
import {clamp, ease, lerp} from '../lib/anim';
import {Model, type ClipPlay, type PartState} from './Model';
import {useStyle} from './style';

/** 紀錄片／電影感風格：角色以對應的真實硬體模型呈現（不畫眼睛、嘴巴與四肢）。 */
const PERSONA: Record<string, {model: string; color: string; scale: number; tilt: number}> = {
  char_cpu: {model: 'cpu', color: '#FFB547', scale: 0.62, tilt: 1.05},
  char_gpu: {model: 'gpu_card', color: '#39D6B8', scale: 1.05, tilt: 1.15},
  char_ram: {model: 'ram_dimm', color: '#8E8BFF', scale: 0.9, tilt: 0.0},
};

/**
 * 擬人化 3D 角色（char_cpu／char_gpu／char_ram…）：骨架動畫片段＋表情 Morph Target＋視線＋自動眨眼＋說話嘴型。
 * 全部由 frame 決定：
 *  - acts：動作時間表（從第幾幀開始播哪個片段），片段之間以權重交叉淡化
 *  - speaking：這個角色說話的區間（通常直接傳入旁白該句的 from/to），嘴型依音節節奏開合
 *  - moods：表情時間表（smile／frown／o／neutral）
 */
export type CharAct = {at: number; clip: string; /** 與上一個動作的交叉淡化幀數 */ fade?: number; /** 播放速度倍率 */ speed?: number; loop?: boolean};
export type CharMood = {at: number; mood: 'neutral' | 'smile' | 'frown' | 'o'; fade?: number; amount?: number};

const hash = (n: number) => {
  const s = Math.sin(n * 127.1 + 311.7) * 43758.5453;
  return s - Math.floor(s);
};

/** 說話嘴型：每秒約 4.6 個音節，每個音節的開口大小不同（確定性雜湊），句首句尾收合。 */
export const mouthOpen = (frame: number, fps: number, spans: [number, number][], seed = 0) => {
  for (const [a, b] of spans) {
    if (frame < a || frame > b) continue;
    const s = ((frame - a) / fps) * 4.6;
    const k = Math.floor(s);
    const amp = 0.35 + 0.65 * hash(k + seed * 17);
    const edge = Math.min(1, (frame - a) / 4, (b - frame) / 5);
    return Math.max(0, Math.pow(Math.sin(Math.PI * (s - k)), 0.8) * amp * edge);
  }
  return 0;
};

/** 自動眨眼：每 2.4–4.6 秒一次，約 9 幀（60fps）。回傳 0–1。 */
export const blinkAt = (frame: number, fps: number, seed = 0) => {
  const t = frame / fps;
  const period = 3.4;
  const k = Math.floor(t / period);
  const start = k * period + 0.4 + hash(k + seed * 31) * (period - 1.2);
  const u = (t - start) / 0.15;
  return u > 0 && u < 1 ? Math.sin(Math.PI * u) : 0;
};

export const Character3D: React.FC<{
  id: string;
  frame: number;
  fps?: number;
  position?: [number, number, number];
  /** 朝向（繞 Y 軸，弧度；0 = 面向 +Z）。 */
  yaw?: number;
  scale?: number;
  acts?: CharAct[];
  moods?: CharMood[];
  speaking?: [number, number][];
  /** 視線偏移（-1…1，x 右、y 上）。可用函式逐幀指定（看向另一個角色）。 */
  look?: [number, number] | ((frame: number) => [number, number]);
  /** 進場：從這一幀開始以彈跳縮放出現；之前不可見。 */
  enterAt?: number;
  /** 退場：這一幀開始縮小消失。 */
  exitAt?: number;
  /** 額外的零件狀態（例如讓 GPU 角色肚子上的風扇轉動）。 */
  parts?: Record<string, PartState>;
  seed?: number;
  lod?: number;
  /** 眼睛與嘴巴所在的節點名稱（預設符合內建角色）。 */
  nodes?: {mouth?: string; eyes?: string[]; pupils?: string[]};
  pupilRange?: number;
}> = ({id, frame, fps = 60, position = [0, 0, 0], yaw = 0, scale = 1, acts = [{at: 0, clip: 'idle'}], moods = [], speaking = [], look = [0, 0], enterAt, exitAt, parts, seed = 0, lod = 0, nodes, pupilRange = 0.012}) => {
  const style = useStyle();
  const mouthNode = nodes?.mouth ?? 'mouth';
  const eyeNodes = nodes?.eyes ?? ['eye_L', 'eye_R'];
  const pupilNodes = nodes?.pupils ?? ['pupil_L', 'pupil_R'];

  // 動作：目前與上一個片段交叉淡化
  const clips = useMemo<ClipPlay[]>(() => {
    const sorted = [...acts].sort((a, b) => a.at - b.at);
    let i = 0;
    for (let k = 0; k < sorted.length; k++) if (frame >= sorted[k].at) i = k;
    const cur = sorted[i];
    const t = (a: CharAct) => (Math.max(0, frame - a.at) / fps) * (a.speed ?? 1);
    const fade = cur.fade ?? 18;
    const w = i === 0 ? 1 : ease.inOut(clamp((frame - cur.at) / fade));
    const out: ClipPlay[] = [{name: cur.clip, time: t(cur), weight: w, loop: cur.loop ?? !['wave', 'cheer'].includes(cur.clip)}];
    if (i > 0 && w < 1) {
      const prev = sorted[i - 1];
      if (prev.clip !== cur.clip) out.push({name: prev.clip, time: t(prev), weight: 1 - w, loop: prev.loop ?? !['wave', 'cheer'].includes(prev.clip)});
      else out[0].weight = 1;
    }
    return out;
  }, [acts, frame, fps]);

  // 表情
  const mood = useMemo(() => {
    const w = {smile: 0, frown: 0, o: 0};
    const sorted = [...moods].sort((a, b) => a.at - b.at);
    let prev: CharMood | null = null;
    for (const m of sorted) {
      if (frame < m.at) break;
      const k = ease.out(clamp((frame - m.at) / (m.fade ?? 12)));
      for (const key of Object.keys(w) as (keyof typeof w)[]) {
        const from = prev && prev.mood === key ? prev.amount ?? 1 : 0;
        const to = m.mood === key ? m.amount ?? 1 : 0;
        w[key] = lerp(prev ? w[key] : from, to, k);
      }
      prev = m;
    }
    return w;
  }, [moods, frame]);

  const open = mouthOpen(frame, fps, speaking, seed);
  const blink = blinkAt(frame, fps, seed);
  const lk = typeof look === 'function' ? look(frame) : look;

  // 進退場縮放（帶回彈）
  let s = scale;
  let visible = true;
  if (enterAt !== undefined) {
    if (frame < enterAt) visible = false;
    const u = clamp((frame - enterAt) / 26);
    s *= u >= 1 ? 1 : 1 + 0.14 * Math.sin(u * Math.PI) - Math.pow(1 - u, 3);
  }
  if (exitAt !== undefined && frame >= exitAt) {
    const u = clamp((frame - exitAt) / 16);
    s *= 1 - ease.in(u);
    if (u >= 1) visible = false;
  }

  const partState = useMemo(() => {
    const p: Record<string, PartState> = {...(parts ?? {})};
    for (const n of pupilNodes) p[n] = {...(p[n] ?? {}), offset: [lk[0] * pupilRange, lk[1] * pupilRange * 0.7, 0]};
    return p;
  }, [parts, lk[0], lk[1], pupilRange, pupilNodes.join(',')]);

  const morphs = useMemo(() => {
    const m: Record<string, Record<string, number>> = {
      [mouthNode]: {open: clamp(open * 0.9 + mood.o * 0.25), smile: mood.smile * (1 - open * 0.4), frown: mood.frown, o: mood.o},
    };
    for (const e of eyeNodes) m[e] = {blink};
    return m;
  }, [mouthNode, eyeNodes.join(','), open, blink, mood.smile, mood.frown, mood.o]);

  const persona = style.characters === 'persona' ? PERSONA[id] : undefined;
  if (persona) {
    return <PersonaHardware frame={frame} fps={fps} persona={persona} position={position} yaw={yaw} scale={Math.max(0.0001, s)} visible={visible} talk={open} acts={acts} />;
  }
  return <Model id={id} lod={lod} position={position} rotation={[0, yaw, 0]} scale={Math.max(0.0001, s)} visible={visible} clips={clips} morphs={morphs} parts={partState} />;
};

/**
 * 「會說話的硬體」：真實的硬體模型懸浮在原本角色的位置，緩慢轉動；說話時底下的細光環隨音節擴散（像聲紋），
 * 情緒動作（cheer、wave）只表現成一點點傾斜與高度變化——幽默留在台詞裡，畫面維持成熟的質感。
 */
const PersonaHardware: React.FC<{frame: number; fps: number; persona: {model: string; color: string; scale: number; tilt: number}; position: [number, number, number]; yaw: number; scale: number; visible: boolean; talk: number; acts: CharAct[]}> = ({
  frame,
  fps,
  persona,
  position,
  yaw,
  scale,
  visible,
  talk,
  acts,
}) => {
  const t = frame / fps;
  const cur = [...acts].sort((a, b) => a.at - b.at).filter((a) => frame >= a.at).pop()?.clip ?? 'idle';
  const lively = cur === 'cheer' || cur === 'wave' ? 1 : cur === 'think' ? -0.5 : 0;
  const bob = 0.02 * Math.sin(t * 1.7) + 0.03 * lively * Math.max(0, Math.sin(t * 6));
  const lean = 0.06 * Math.sin(t * 0.9) + 0.08 * lively * Math.sin(t * 3);
  const ring = 0.55 + 0.45 * talk;
  return (
    <group position={position} rotation={[0, yaw, 0]} scale={scale} visible={visible}>
      <group position={[0, 0.55 + bob, 0]} rotation={[persona.tilt, t * 0.25, lean]}>
        <group position={[0, 0, 0]} scale={persona.scale}>
          <Model id={persona.model} position={[0, -0.05, 0]} lod={1} />
        </group>
      </group>
      {/* 聲紋光環：只有說話時亮 */}
      {[0, 1, 2].map((k) => {
        const ph = (t * 1.6 + k / 3) % 1;
        const a = talk > 0.02 ? (1 - ph) * 0.9 * Math.min(1, talk * 3) : 0;
        return (
          <mesh key={k} rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.012 + k * 0.001, 0]} scale={(0.42 + ph * 0.35) * ring} userData={{noDepth: true}} visible={a > 0.01}>
            <ringGeometry args={[0.96, 1, 96]} />
            <meshBasicMaterial color={persona.color} transparent opacity={a} toneMapped={false} depthWrite={false} />
          </mesh>
        );
      })}
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.01, 0]} userData={{noDepth: true}}>
        <ringGeometry args={[0.4, 0.405, 96]} />
        <meshBasicMaterial color={persona.color} transparent opacity={0.35} toneMapped={false} depthWrite={false} />
      </mesh>
    </group>
  );
};
