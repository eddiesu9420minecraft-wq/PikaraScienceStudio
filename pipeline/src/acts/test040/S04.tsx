import React, {useLayoutEffect, useMemo, useRef} from 'react';
import * as THREE from 'three';
import {AbsoluteFill} from 'remotion';
import type {ActComponent} from '../types';
import {clamp, ease, lerp, progress, rng} from '../../lib/anim';
import {palette as P} from '../../theme/palette';
import {fontStack} from '../../theme/fonts';
import {Vignette} from '../../components/Vignette';
import {CellGrid, DataFlow, Particles, ShadowFloor, Stage3D, StudioLights, breathe, dolly, keys, orbit, sequence, useStyle, v3} from '../../engine3d';
import {A, AMBER, Counter, FadeEdges, ICE, Schematic, TEAL, Term, VIOLET, on} from './shared';

/**
 * 第 4 幕：GPU 的本事——同一道指令一次發給幾千個核心，各自處理不同的資料（高吞吐量）。
 * 全程 3D（核心格點、資料塊、像素牆皆為示意）；計數與關鍵詞以 2D 疊加。
 */
const COLS = 72;
const ROWS = 40;
const CELL = 0.05;
const GAP = 0.014;
const PITCH = CELL + GAP;
const GW = COLS * PITCH;
const GD = ROWS * PITCH;

const hash = (n: number) => {
  const s = Math.sin(n * 127.1 + 311.7) * 43758.5453;
  return s - Math.floor(s);
};

// 像素牆：一張程序化的「遊戲畫面」（夕陽、山、湖面）
const PW = 96;
const PH = 54;
const pixelColor = (u: number, v: number, out: THREE.Color) => {
  // v：0 = 底部，1 = 頂部
  const sun = Math.hypot((u - 0.66) * 1.78, v - 0.56);
  const sky = new THREE.Color().setRGB(lerp(1.0, 0.09, clamp((v - 0.42) * 1.9)), lerp(0.55, 0.12, clamp((v - 0.42) * 1.7)), lerp(0.2, 0.34, clamp((v - 0.4) * 1.6)));
  if (sun < 0.085) sky.setRGB(1.0, 0.86, 0.5);
  else if (sun < 0.2) sky.lerp(new THREE.Color(1.0, 0.7, 0.3), 1 - (sun - 0.085) / 0.115);
  const m1 = 0.44 + 0.1 * Math.sin(u * 7.0) + 0.05 * Math.sin(u * 17 + 1.3);
  const m2 = 0.36 + 0.07 * Math.sin(u * 5.2 + 2.1) + 0.04 * Math.sin(u * 23 + 0.4);
  if (v < m2) out.setRGB(0.05, 0.07, 0.14);
  else if (v < m1) out.setRGB(0.12, 0.11, 0.24);
  else out.copy(sky);
  if (v < 0.24) {
    // 湖面：上方畫面的鏡像，帶水平波紋
    const rv = 0.24 + (0.24 - v) * 1.4;
    const tmp = new THREE.Color();
    const rm1 = 0.44 + 0.1 * Math.sin(u * 7.0) + 0.05 * Math.sin(u * 17 + 1.3);
    if (rv < rm1) tmp.setRGB(0.07, 0.08, 0.17);
    else tmp.setRGB(lerp(0.9, 0.1, clamp((rv - 0.42) * 1.9)), lerp(0.45, 0.12, clamp((rv - 0.42) * 1.7)), lerp(0.2, 0.3, clamp((rv - 0.4) * 1.6)));
    out.copy(tmp).multiplyScalar(0.62 + 0.12 * Math.sin(v * 160));
  }
  return out;
};

const PixelWall: React.FC<{frame: number; start: number; end: number; position: [number, number, number]; width: number}> = ({frame, start, end, position, width}) => {
  const ref = useRef<THREE.InstancedMesh>(null);
  const px = width / PW;
  const geo = useMemo(() => new THREE.PlaneGeometry(px * 0.9, px * 0.9), [px]);
  const mat = useMemo(() => new THREE.MeshBasicMaterial({toneMapped: false}), []);
  const data = useMemo(() => {
    const cols: THREE.Color[] = [];
    const delay: number[] = [];
    const r = rng(404);
    for (let y = 0; y < PH; y++) for (let x = 0; x < PW; x++) {
      cols.push(pixelColor((x + 0.5) / PW, (y + 0.5) / PH, new THREE.Color()));
      delay.push(r());
    }
    return {cols, delay};
  }, []);
  useLayoutEffect(() => {
    const im = ref.current;
    if (!im) return;
    const d = new THREE.Object3D();
    const c = new THREE.Color();
    const span = end - start;
    for (let y = 0; y < PH; y++) {
      for (let x = 0; x < PW; x++) {
        const i = y * PW + x;
        // 所有像素幾乎同時開工，各自在不同時刻完成（平行）
        const t = clamp((frame - start - data.delay[i] * span * 0.7) / (span * 0.3));
        d.position.set((x - (PW - 1) / 2) * px, (y + 0.5) * px, 0);
        const k = ease.out(t);
        d.scale.setScalar(0.25 + 0.75 * k);
        d.updateMatrix();
        im.setMatrixAt(i, d.matrix);
        // 計算中：暗色格子上有一點冰藍；完成：顯示顏色（剛完成時偏亮）
        c.setRGB(0.03, 0.05, 0.09).lerp(data.cols[i], k).multiplyScalar(1 + 0.9 * Math.sin(Math.PI * clamp(t * 1.4)) * (t < 1 ? 1 : 0));
        if (t <= 0) c.setRGB(0.02 + 0.03 * hash(i + Math.floor(frame / 5)), 0.05, 0.09);
        im.setColorAt(i, c);
      }
    }
    im.instanceMatrix.needsUpdate = true;
    if (im.instanceColor) im.instanceColor.needsUpdate = true;
  }, [frame, start, end, px, data]);
  useLayoutEffect(() => () => (geo.dispose(), mat.dispose()), [geo, mat]);
  return (
    <group position={position}>
      <mesh position={[0, (PH * px) / 2, -0.02]}>
        <planeGeometry args={[width + 0.12, PH * px + 0.12]} />
        <meshStandardMaterial color="#0A0F1B" roughness={0.6} metalness={0.3} />
      </mesh>
      <instancedMesh ref={ref} args={[geo, mat, PW * PH]} frustumCulled={false} userData={{noDepth: true}} />
    </group>
  );
};

/** 每個核心上方落下一塊不同顏色的資料（同一道指令、不同的資料）。 */
const DataDrops: React.FC<{frame: number; start: number; hideAt: number}> = ({frame, start, hideAt}) => {
  const ref = useRef<THREE.InstancedMesh>(null);
  const geo = useMemo(() => new THREE.BoxGeometry(CELL * 0.62, CELL * 0.36, CELL * 0.62), []);
  const mat = useMemo(() => new THREE.MeshStandardMaterial({roughness: 0.4, metalness: 0.1, toneMapped: true}), []);
  const tech = useStyle().ui === 'tech';
  // 紀錄片風格：資料只用兩個資訊色（琥珀＝權重、冰藍＝資料）的深淺，不用糖果色
  const palette = useMemo(() => (tech ? [new THREE.Color(ICE), new THREE.Color(AMBER), new THREE.Color('#3F7FB0'), new THREE.Color('#B07A2E')] : [new THREE.Color(ICE), new THREE.Color(AMBER), new THREE.Color(TEAL), new THREE.Color(VIOLET), new THREE.Color('#F0F4FF')]), [tech]);
  useLayoutEffect(() => {
    const im = ref.current;
    if (!im) return;
    const d = new THREE.Object3D();
    const c = new THREE.Color();
    const gone = clamp((frame - hideAt) / 30);
    for (let y = 0; y < ROWS; y++) {
      for (let x = 0; x < COLS; x++) {
        const i = y * COLS + x;
        const h = hash(i * 1.37);
        const t = clamp((frame - start - h * 26) / 34);
        const fall = 1 - Math.pow(1 - t, 3);
        d.position.set((x - (COLS - 1) / 2) * PITCH, lerp(0.9 + h * 0.5, 0.034, fall) + gone * 0.02, (y - (ROWS - 1) / 2) * PITCH);
        d.scale.setScalar(t <= 0 ? 0.0001 : (1 - gone) * (0.6 + 0.4 * fall) + 0.0001);
        d.updateMatrix();
        im.setMatrixAt(i, d.matrix);
        im.setColorAt(i, c.copy(palette[Math.floor(hash(i * 7.77) * palette.length)]).multiplyScalar(tech ? 0.9 : 1.5));
      }
    }
    im.instanceMatrix.needsUpdate = true;
    if (im.instanceColor) im.instanceColor.needsUpdate = true;
  }, [frame, start, hideAt, palette]);
  useLayoutEffect(() => () => (geo.dispose(), mat.dispose()), [geo, mat]);
  return <instancedMesh ref={ref} args={[geo, mat, COLS * ROWS]} frustumCulled={false} castShadow />;
};

export const S04: ActComponent = ({frame, anchors: a, durationInFrames: D}) => {
  const f = {
    opposite: A(a, 'opposite'),
    noguess: A(a, 'noguess'),
    broadcast: A(a, 'broadcast'),
    thousands: A(a, 'thousands'),
    same: A(a, 'same'),
    pixels: A(a, 'pixels'),
    color: A(a, 'color'),
    algo: A(a, 'algo'),
    go: A(a, 'go'),
    volume: A(a, 'volume'),
    throughput: A(a, 'throughput'),
    ai: A(a, 'ai'),
    light: A(a, 'light'),
    video: A(a, 'video'),
  };
  const t = frame / 60;
  const wallZ = -GD / 2 - 0.55;
  const shot = useMemo(
    () =>
      breathe(
        sequence([
          // 從單一核心拉遠，露出一望無際的格點
          {at: 0, shot: dolly({from: 0, to: f.broadcast - 10, from3: [0.05, 0.16, 0.34], to3: [0.4, 1.5, 3.4], target: [0, 0.02, 0], targetTo: [0, 0, -0.2], fov: [34, 30]})},
          // 低角度掠過：看指令的波傳開
          {at: f.broadcast - 10, blend: 50, shot: orbit({from: f.broadcast - 10, to: f.pixels, target: [0, 0.05, -0.1], r: [3.6, 3.0], az: [0.12, -0.62], el: [0.4, 0.2], fov: 32})},
          // 升起：格點後方的像素牆
          {at: f.pixels - 20, blend: 60, shot: keys([
            {f: f.pixels - 20, pos: v3(-1.9, 0.75, 2.5), target: v3(0, 0.3, -0.4), fov: 32},
            {f: f.color + 20, pos: v3(-1.5, 1.7, 4.6), target: v3(-0.95, 1.05, wallZ), fov: 30},
            {f: f.go - 10, pos: v3(-0.6, 1.4, 4.3), target: v3(-0.8, 1.0, wallZ), fov: 30},
          ])},
          // 大遠景：全體開工
          {at: f.go - 10, blend: 50, shot: orbit({from: f.go - 10, to: D, target: [-0.3, 0.75, -0.9], r: [5.0, 6.2], az: [0.02, 0.4], el: [0.28, 0.4], fov: 32})},
        ]),
        0.0025,
        4,
      ),
    [a, D],
  );
  const cam = shot(frame);

  const cx = (COLS - 1) / 2;
  const cy = (ROWS - 1) / 2;
  const state = useMemo(
    () => (i: number, x: number, y: number) => {
      const d = Math.hypot((x - cx) / cx, ((y - cy) / cy) * (GD / GW));
      let s = 0.05 + 0.03 * Math.sin(t * 1.3 + i * 0.37);
      // 第 0 幀：只有中央一個核心亮著（上一幕「單一核心」的延續）
      if (frame < f.broadcast && Math.abs(x - Math.round(cx)) < 1 && Math.abs(y - Math.round(cy)) < 1) s = 0.9;
      for (const [start, hold] of [[f.broadcast, 0.3], [f.thousands, 0.42]] as [number, number][]) {
        const w = (frame - start) / 46; // 波前的位置（0 → 1.3）
        if (w > 0) {
          const pulse = Math.exp(-Math.pow((d - w) / 0.07, 2));
          s = Math.max(s, pulse, d < w ? hold : 0);
        }
      }
      // 計算像素時：隨機閃爍（各算各的）
      if (frame > f.pixels && frame < f.go) s = Math.max(s, 0.3 + 0.55 * hash(i + Math.floor(frame / 4) * 13.7) * clamp((frame - f.pixels) / 30));
      // 同時開工：全亮，之後保持高亮並快速脈動
      if (frame >= f.go - 4) {
        const k = clamp((frame - f.go + 4) / 10);
        s = Math.max(s, k * (0.78 + 0.22 * Math.sin(t * 9 + i * 1.7)) + (1 - clamp((frame - f.go) / 30)) * 0.3);
      }
      return s;
    },
    [frame, a],
  );

  const flows = useMemo<[number, number, number][][]>(() => {
    const out: [number, number, number][][] = [];
    const r = rng(77);
    for (let k = 0; k < 14; k++) {
      const x = (r() - 0.5) * GW * 0.9;
      const z = (r() - 0.5) * GD * 0.8;
      out.push([[0, 1.6, 0.2], [x * 0.3, 1.2, z * 0.3 + 0.1], [x, 0.5, z], [x, 0.06, z]]);
    }
    return out;
  }, []);
  const goFlash = clamp(1 - (frame - f.go) / 26) * (frame >= f.go ? 1 : 0);
  const bloom = 0.4 + 0.35 * goFlash;

  return (
    <AbsoluteFill style={{background: P.ink}}>
      <Stage3D frame={frame} cam={cam} envIntensity={0.9} exposure={1.1} post={{bloom: {strength: bloom, threshold: 1.05, radius: 0.6}, ao: {radius: 0.08, intensity: 1}, dof: {aperture: lerp(0.5, 0.12, clamp(frame / Math.max(1, f.broadcast)))}}}>
        <StudioLights target={[0, 0, 0]} radius={4} keyIntensity={1.5} rim={0.8} fill={0.3} keyColor="#CFE4FF" rimColor={TEAL} />
        <ShadowFloor y={-0.03} color="#070B14" reflect={false} />
        {/* 晶粒底板 */}
        <mesh position={[0, -0.016, 0]} receiveShadow>
          <boxGeometry args={[GW + 0.3, 0.03, GD + 0.3]} />
          <meshStandardMaterial color="#0E1626" roughness={0.62} metalness={0.3} />
        </mesh>
        <CellGrid cols={COLS} rows={ROWS} cell={CELL} gap={GAP} height={0.02} state={state} deps={frame} off="#141D30" on={TEAL} gain={2.4} lift={0.9} />
        {/* 指令來源：格點上方的一個發光體，broadcast 時向下送出指令 */}
        <mesh position={[0, 1.6, 0.2]} scale={on(frame, f.broadcast - 30, 30, 0) * (1 - clamp((frame - f.pixels) / 30))}>
          <octahedronGeometry args={[0.13, 0]} />
          <meshStandardMaterial color={AMBER} emissive={AMBER} emissiveIntensity={2.4 + Math.sin(t * 5) * 0.5} roughness={0.2} metalness={0.3} />
        </mesh>
        <DataFlow time={t} paths={flows} color={AMBER} width={0.004} speed={0.9} packets={2} packetSize={0.03} head={clamp((frame - f.broadcast + 6) / 26)} opacity={clamp((frame - f.broadcast + 6) / 10) * (1 - clamp((frame - f.same - 50) / 30))} gain={2.6} shape="sphere" />
        {frame > f.same - 40 && frame < f.go + 40 ? <DataDrops frame={frame} start={f.same - 30} hideAt={f.go - 10} /> : null}
        {frame > f.pixels - 60 ? <PixelWall frame={frame} start={f.pixels - 10} end={f.go + 20} position={[0, 0.12, wallZ]} width={GW * 0.92} /> : null}
        <Particles time={t} count={500} mode="rise" box={[GW, 1.8, GD]} position={[0, 0.9, 0]} color={TEAL} color2={AMBER} size={0.016} speed={0.35} opacity={clamp((frame - f.go) / 20) * 0.9} gain={2} />
        <Particles time={t} count={160} mode="dust" box={[6, 2.4, 5]} position={[0, 1.1, 0]} color={ICE} size={0.012} opacity={0.5} gain={1.2} />
      </Stage3D>
      <Vignette strength={0.5} />
      <Schematic show={clamp(frame / 20) * (1 - clamp((frame - (D - 30)) / 20))} />
      <Term frame={frame} at={f.broadcast} until={f.pixels - 20} text="一道指令 → 幾千個核心" sub="每個核心拿到不同的資料，做同樣的運算" y={130} color={TEAL} size={64} />
      <Counter frame={frame} from={0} value={8294400} start={f.pixels - 6} dur={f.color - f.pixels + 40} x={100} y={170} label="4K 畫面的像素數" color={ICE} size={96} until={f.go - 30} />
      <Term frame={frame} at={f.throughput} text="高吞吐量" sub="同樣的時間，完成最多的工作" y={120} color={TEAL} size={92} />
      <div style={{position: 'absolute', left: 0, right: 0, top: 790, display: 'flex', justifyContent: 'center', gap: 70, fontFamily: fontStack}}>
        {([['訓練 AI', f.ai, AMBER], ['計算光影', f.light, ICE], ['處理影片', f.video, TEAL]] as [string, number, string][]).map(([txt, at, col]) => {
          const k = on(frame, at, 22, 4);
          return (
            <div key={txt} style={{opacity: k, transform: `translateY(${(1 - k) * 20}px)`, fontSize: 40, fontWeight: 700, color: P.paper, borderBottom: `4px solid ${col}`, padding: '0 6px 8px', letterSpacing: '0.08em', textShadow: '0 2px 18px rgba(0,0,0,0.8)'}}>
              {txt}
            </div>
          );
        })}
      </div>
      <FadeEdges frame={frame} duration={D} fadeIn={10} />
    </AbsoluteFill>
  );
};
