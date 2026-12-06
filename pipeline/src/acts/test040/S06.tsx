import React, {useMemo} from 'react';
import * as THREE from 'three';
import {AbsoluteFill} from 'remotion';
import type {ActComponent} from '../types';
import {clamp, progress} from '../../lib/anim';
import {palette as P} from '../../theme/palette';
import {fontStack} from '../../theme/fonts';
import {Vignette} from '../../components/Vignette';
import {CellGrid, DataFlow, Model, Particles, ShadowFloor, Stage3D, StudioLights, breathe, dolly, orbit, sequence} from '../../engine3d';
import {A, AMBER, Dip, FadeEdges, ICE, TEAL, Term, between, on} from './shared';

/**
 * 第 6 幕：GPU 原本不是用來運算的——1980 年代畫面幾乎由 CPU 繪製；1999 年 GeForce 256 首次以 GPU 為名；
 * 2006 年 CUDA 讓 GPU 做通用運算；負責指揮的一直是 CPU。
 */
const RS = 2.6; // 復古電腦的縮放
// 螢幕在模型座標的範圍（manifest／GLB：screen 零件）
const SCR = {x: 0.2057, y0: 0.3795, y1: 0.6903, z: 0.0977};
const SX = 30;
const YEARS: [string, string][] = [['1980 年代', 'CPU 自己畫畫面'], ['1999', '第一次叫做 GPU'], ['2006', 'CUDA：通用運算']];

export const S06: ActComponent = ({frame, anchors: a, durationInFrames: D}) => {
  const f = {origin: A(a, 'origin'), eighties: A(a, 'eighties'), draw: A(a, 'draw'), y1999: A(a, 'y1999'), geforce: A(a, 'geforce'), name: A(a, 'name'), game: A(a, 'game'), cuda: A(a, 'cuda'), sci: A(a, 'sci'), ai: A(a, 'ai'), command: A(a, 'command')};
  const t = frame / 60;
  const CUT = f.cuda - 30;
  const retro = frame < CUT;
  const shot = useMemo(
    () =>
      breathe(
        sequence([
          {at: 0, shot: dolly({from: 0, to: f.y1999 - 20, from3: [2.8, 2.3, 5.6], to3: [0.9, 1.75, 3.3], target: [0, 1.2, 0.2], targetTo: [0, 1.38, 0.2], fov: [32, 28]})},
          {at: f.y1999 - 20, blend: 60, shot: orbit({from: f.y1999 - 20, to: CUT, target: [0, 1.38, 0.2], r: [3.2, 2.7], az: [0.28, -0.3], el: [0.12, 0.08], fov: 28})},
          {at: CUT, cut: true, shot: orbit({from: CUT, to: D, target: [SX + 0.9, 1.35, 0], r: [7.6, 6.6], az: [-0.3, 0.25], el: [0.3, 0.24], fov: 30})},
        ]),
        0.002,
        6,
      ),
    [a, D],
  );
  const cam = shot(frame);

  // CRT：一行一行畫出畫面（CPU 自己畫）；1999 之後換成旋轉的 3D 線框
  const COLS = 44;
  const ROWS = 30;
  const drawn = progress(frame, f.eighties - 20, f.y1999 - 40) * ROWS;
  const crtOn = on(frame, f.origin - 10, 30, 0);
  const pattern = useMemo(
    () => (i: number, x: number, y: number) => {
      // y = 0 在上方；已經畫到的列才亮。圖案：標題列、幾行「文字」、一張長條圖
      if (y > drawn) return 0;
      const head = y < 3 ? 1 : 0;
      const text = y >= 5 && y < 14 && y % 2 === 1 && x > 2 && x < 6 + ((y * 7) % 26) ? 0.75 : 0;
      const bar = y >= 16 && x % 6 >= 1 && x % 6 <= 3 && ROWS - 2 - y <= 3 + ((Math.floor(x / 6) * 5) % 9) && y < ROWS - 1 ? 0.9 : 0;
      const cursor = Math.abs(y - Math.floor(drawn)) < 1 ? 0.5 : 0;
      return Math.max(head, text, bar, cursor) * crtOn;
    },
    [drawn, crtOn],
  );
  const sw = RS * SCR.x * 2 * 0.86;
  const sh = RS * (SCR.y1 - SCR.y0) * 0.82;
  const cell = sw / COLS;
  const wire = useMemo(() => new THREE.EdgesGeometry(new THREE.IcosahedronGeometry(1, 1)), []);
  const wireMat = useMemo(() => new THREE.LineBasicMaterial({color: new THREE.Color(AMBER).multiplyScalar(2.2), toneMapped: false}), []);
  const wireShow = between(frame, f.y1999 - 10, CUT, 20);

  const flows = useMemo<[number, number, number][][]>(() => [-0.5, 0, 0.5].map((z) => [[SX - 7, 1.5 + z * 0.5, z * 2.4], [SX - 4, 1.6 + z * 0.3, z * 1.2], [SX - 1.2, 1.35, z * 0.5]]), []);
  const cmd = useMemo<[number, number, number][][]>(() => [[[SX + 3.6, 1.5, 0.6], [SX + 2.4, 2.2, 0.4], [SX + 0.9, 1.6, 0.1]]], []);
  const year = frame < f.y1999 - 30 ? 0 : frame < f.cuda - 30 ? 1 : 2;

  return (
    <AbsoluteFill style={{background: P.ink}}>
      <Stage3D frame={frame} cam={cam} envIntensity={retro ? 0.55 : 0.7} exposure={1.05} post={{bloom: {strength: retro ? 0.55 : 0.3, threshold: 1.1}, ao: {radius: 0.16}, dof: {aperture: retro ? 0.35 : 0.15}}}>
        {retro ? (
          <>
            <StudioLights target={[0, 1, 0]} radius={4} keyIntensity={1.15} rim={0.6} fill={0.25} keyColor="#FFD9A8" rimColor="#9FD0FF" />
            <ShadowFloor color="#0B0907" />
            <Model id="retro_pc" scale={RS} />
            {/* CRT 的光：螢幕前的一盞小燈 */}
            <pointLight position={[0, RS * 0.53, RS * 0.5]} color="#7CFFB0" intensity={1.2 * crtOn * (1 - wireShow) + 1.0 * wireShow} distance={3.5} />
            <group position={[0, RS * (SCR.y0 + SCR.y1) * 0.5, RS * SCR.z + 0.012]}>
              {wireShow < 0.99 ? (
                <CellGrid cols={COLS} rows={ROWS} cell={cell * 0.86} gap={cell * 0.14} height={0.004} rotation={[Math.PI / 2, 0, 0]} position={[0, (sh - ROWS * (sh / ROWS)) / 2, 0]} state={(i, x, y) => pattern(i, x, y) * (1 - wireShow)} deps={frame} off="#06120B" on="#63FFA1" gain={2.6} />
              ) : null}
              {wireShow > 0.01 ? (
                <lineSegments geometry={wire} material={wireMat} rotation={[t * 0.7, t * 1.1, 0]} scale={sh * 0.36 * wireShow} position={[0, 0, 0.02]} userData={{noDepth: true}} />
              ) : null}
            </group>
            <Particles time={t} count={140} mode="dust" box={[6, 3, 5]} position={[0, 1.6, 1]} color="#FFD9A8" size={0.012} opacity={0.4} gain={1.1} />
          </>
        ) : (
          <>
            <StudioLights target={[SX, 1.2, 0]} radius={5} keyIntensity={0.6} rim={1.3} />
            <ShadowFloor />
            <Model id="gpu_card" position={[SX, 1.3, 0]} rotation={[0.85, 0.2, 0]} scale={3.0} clips={[{name: 'fan_spin', time: t * 1.5}]} />
            <Model id="cpu" position={[SX + 3.8, 1.4, 0.6]} rotation={[0.7, -0.3, 0]} scale={1.3} parts={{ihs: {glow: {color: AMBER, intensity: 0.25 * on(frame, f.command, 30)}}}} />
            <DataFlow time={t} paths={flows} colors={[ICE, TEAL, ICE]} width={0.012} packetSize={0.06} speed={0.55} packets={4} head={progress(frame, f.sci - 50, f.sci + 10)} opacity={on(frame, f.sci - 50, 20, 0)} gain={2.4} />
            <DataFlow time={t} paths={cmd} color={AMBER} width={0.012} packetSize={0.05} speed={0.8} packets={3} head={progress(frame, f.command - 30, f.command + 20)} opacity={on(frame, f.command - 30, 20, 0)} gain={2.6} shape="sphere" />
            <Particles time={t} count={160} mode="dust" box={[10, 3, 5]} position={[SX, 1.5, 0]} color={AMBER} color2={ICE} size={0.012} opacity={0.4} gain={1.2} />
          </>
        )}
      </Stage3D>
      <Vignette strength={0.55} />
      {/* 年代時間軸 */}
      <div style={{position: 'absolute', left: 120, top: 92, display: 'flex', gap: 56, fontFamily: fontStack, opacity: clamp((frame - 30) / 20)}}>
        {YEARS.map(([y, sub], i) => {
          const act = i === year;
          const seen = i <= year;
          return (
            <div key={y} style={{opacity: seen ? 1 : 0.32, transform: `translateY(${act ? 0 : 6}px)`}}>
              <div style={{fontSize: act ? 60 : 40, fontWeight: 800, color: act ? AMBER : P.paper, lineHeight: 1.1, textShadow: '0 2px 20px rgba(0,0,0,0.9)'}}>{y}</div>
              <div style={{height: 4, background: act ? AMBER : P.line, margin: '10px 0', width: act ? '100%' : '60%'}} />
              <div style={{fontSize: 26, color: seen ? P.paper : P.mist, letterSpacing: '0.06em', textShadow: '0 2px 14px rgba(0,0,0,0.9)'}}>{sub}</div>
            </div>
          );
        })}
      </div>
      <Term frame={frame} at={f.game - 10} until={CUT - 10} text="唯一的任務：畫 3D 畫面" x={1800} y={760} align="right" size={52} />
      <div style={{position: 'absolute', right: 130, top: 300, textAlign: 'right', fontFamily: fontStack, opacity: on(frame, f.sci, 20, 4) * (1 - clamp((frame - f.command + 30) / 20)), fontSize: 44, fontWeight: 700, color: P.paper, lineHeight: 1.6, textShadow: '0 2px 18px rgba(0,0,0,0.9)'}}>
        <div style={{borderBottom: `4px solid ${ICE}`, display: 'inline-block', padding: '0 4px 6px'}}>科學運算</div>
        <br />
        <div style={{borderBottom: `4px solid ${TEAL}`, display: 'inline-block', padding: '0 4px 6px', opacity: on(frame, f.ai, 20, 4)}}>訓練 AI</div>
      </div>
      <Term frame={frame} at={f.command} text="負責指揮的，一直是 CPU" x={1800} y={300} align="right" size={60} />
      <Dip frame={frame} at={CUT} />
      <FadeEdges frame={frame} duration={D} />
    </AbsoluteFill>
  );
};
