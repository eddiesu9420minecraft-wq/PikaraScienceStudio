import React, {useMemo} from 'react';
import {AbsoluteFill} from 'remotion';
import type {ActComponent} from '../types';
import {clamp} from '../../lib/anim';
import {palette as P} from '../../theme/palette';
import {Vignette} from '../../components/Vignette';
import {Character3D, Model, Particles, ShadowFloor, Stage3D, StudioLights, breathe, closeUp, dolly, orbit, sequence} from '../../engine3d';
import {A, AMBER, BoardWall, Counter, Dip, FadeEdges, ICE, TEAL, Term, spans} from './shared';

/**
 * 第 1 幕（v0.4 開場）：核心數的反差 → 開機的從來不是顯示卡 → GPU／CPU 以會說話的硬體各吐槽一句 → 本集問題 → 推向 CPU 內部。
 * 鏡頭硬切兩次（導演規劃 s01：challenge −0.4 s、so −0.33 s），其餘由 rigs.sequence 依距離銜接。
 */
const SX = 30; // 硬體並排的場景（與主機板上方的角色場景分開）

export const S01: ActComponent = ({frame, anchors: a, lines, durationInFrames: D}) => {
  const f = {
    many: A(a, 'many'), few: A(a, 'few'), numbers: A(a, 'numbers'), boot: A(a, 'boot'),
    challenge: A(a, 'challenge'), takeover: A(a, 'takeover'), freeze: A(a, 'freeze'), so: A(a, 'so'), question: A(a, 'question'), inside: A(a, 'inside'),
  };
  const t = frame / 60;
  const gpuTalk = useMemo(() => spans(lines, 's01', [5]), [lines]);
  const cpuTalk = useMemo(() => spans(lines, 's01', [6]), [lines]);
  const CUT_A = f.challenge - 24; // → 角色
  const CUT_B = f.so - 20; // → 推向 CPU
  const shot = useMemo(
    () =>
      breathe(
        sequence([
          // 顯示卡與處理器並排，緩慢環繞
          {at: 0, shot: orbit({from: 0, to: f.boot - 20, target: [SX, 1.5, 0], r: [8.6, 7.6], az: [-0.28, 0.12], el: [0.24, 0.18], fov: 30})},
          // 「開機」：推向處理器
          {at: f.boot - 30, blend: 60, shot: dolly({from: f.boot - 30, to: CUT_A, from3: [SX + 1.2, 2.3, 5.4], to3: [SX + 1.6, 2.0, 3.6], target: [SX + 1.5, 1.3, 0], fov: [30, 28]})},
          // 主機板上方：顯示卡嗆聲
          {at: CUT_A, cut: true, shot: closeUp({from: CUT_A, to: cpuTalk[0][0] - 20, target: [1.0, 0.62, 0], r: 2.5, az: -0.3, el: 0.12, fov: 27})},
          // 處理器淡定回話
          {at: cpuTalk[0][0] - 30, blend: 40, shot: closeUp({from: cpuTalk[0][0] - 30, to: CUT_B, target: [-1.0, 0.62, 0], r: 2.5, az: 0.28, el: 0.1, fov: 26})},
          // 本集問題 → 推向 CPU 頂蓋
          {at: CUT_B, cut: true, shot: dolly({from: CUT_B, to: D, from3: [SX + 1.0, 2.6, 4.8], to3: [SX + 1.75, 1.75, 0.95], target: [SX + 1.7, 1.3, 0], fov: [30, 26]})},
        ]),
        0.002,
        1,
      ),
    [a, D, lines],
  );
  const cam = shot(frame);
  const persona = frame >= CUT_A && frame < CUT_B;
  const settle = clamp((frame - CUT_B) / 80); // CPU 轉正，正面對鏡頭
  const bootGlow = clamp((frame - f.boot + 6) / 24) * (1 - clamp((frame - CUT_A + 30) / 30));
  return (
    <AbsoluteFill style={{background: P.ink}}>
      <Stage3D frame={frame} cam={cam} envIntensity={persona ? 1.0 : 0.6} exposure={1.05} post={{bloom: {strength: 0.24, threshold: 1.25}, ao: {radius: 0.16}, dof: {aperture: persona ? 0.5 : 0.18}}}>
        {persona ? (
          <>
            <StudioLights target={[0.3, 0.5, 0]} radius={4} />
            <ShadowFloor />
            <BoardWall />
            <Character3D id="char_gpu" frame={frame} position={[1.0, 0, 0]} yaw={-0.5} seed={2} enterAt={CUT_A + 4} speaking={gpuTalk} look={[-0.55, 0]} acts={[{at: 0, clip: 'idle'}, {at: gpuTalk[0][0], clip: 'talk'}, {at: gpuTalk[0][1], clip: 'idle'}]} />
            <Character3D id="char_cpu" frame={frame} position={[-1.0, 0, 0]} yaw={0.5} seed={1} speaking={cpuTalk} look={[0.55, 0]} acts={[{at: 0, clip: 'idle'}, {at: cpuTalk[0][0] - 10, clip: 'talk'}, {at: cpuTalk[0][1], clip: 'idle'}]} />
            <Particles time={t} count={200} mode="dust" box={[8, 3, 5]} position={[0, 1.5, 0]} color={AMBER} color2={ICE} size={0.012} opacity={0.4} gain={1.2} />
          </>
        ) : (
          <>
            <StudioLights target={[SX, 1.2, 0]} radius={5} keyIntensity={0.55} rim={1.2} />
            <ShadowFloor />
            <Model id="gpu_card" position={[SX - 1.9, 1.25, 0]} rotation={[0.95, 0.25 + 0.15 * Math.sin(t * 0.5), 0]} scale={2.8} clips={[{name: 'fan_spin', time: t * 1.5}]} />
            <Model id="cpu" position={[SX + 1.7, 1.25, 0]} rotation={[0.7 * (1 - settle), -0.2 * (1 - settle) + 0.12 * Math.sin(t * 0.45), 0]} scale={1.5} parts={{ihs: {glow: {color: AMBER, intensity: 0.12 * bootGlow}}}} />
            <Particles time={t} count={160} mode="dust" box={[9, 3, 5]} position={[SX, 1.5, 0]} color={AMBER} color2={ICE} size={0.012} opacity={0.4} gain={1.2} />
          </>
        )}
      </Stage3D>
      <Vignette strength={0.5} />
      <Counter frame={frame} from={0} value={16384} start={f.many - 30} dur={60} x={150} y={130} label="高階顯示卡的運算核心（例：RTX 4090）" color={TEAL} size={110} until={f.boot - 20} />
      <Counter frame={frame} from={0} value={24} start={f.few - 30} dur={50} x={1770} y={130} align="right" label="桌上型 CPU 的核心數" color={AMBER} size={110} text="6 – 24" until={f.boot - 20} />
      <Term frame={frame} at={f.numbers - 6} until={f.boot - 20} text="16,384 ÷ 24 ≈ 680×" y={380} size={56} color={ICE} />
      <Term frame={frame} at={f.boot - 4} until={CUT_A - 10} text="開機 → 作業系統 → 每一個決定" sub="都由 CPU 負責" y={130} size={60} />
      <Term frame={frame} at={f.question - 10} until={f.inside + 40} text="為什麼 GPU 取代不了 CPU？" y={130} size={72} />
      <Dip frame={frame} at={CUT_A} />
      <Dip frame={frame} at={CUT_B} />
      <FadeEdges frame={frame} duration={D} />
    </AbsoluteFill>
  );
};
