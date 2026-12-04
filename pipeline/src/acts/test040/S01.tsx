import React, {useMemo} from 'react';
import {AbsoluteFill} from 'remotion';
import type {ActComponent} from '../types';
import {clamp} from '../../lib/anim';
import {palette as P} from '../../theme/palette';
import {Vignette} from '../../components/Vignette';
import {Character3D, Model, Particles, ShadowFloor, Stage3D, StudioLights, breathe, closeUp, dolly, orbit, sequence} from '../../engine3d';
import {A, AMBER, BoardWall, Counter, Dip, FadeEdges, ICE, TEAL, Term, spans} from './shared';

/**
 * 第 1 幕：顯示卡造反（角色冷開場）→ 核心數量的對比 → 推向 CPU 內部。
 */
const SX = 30; // 比較用的第二組場景（與機殼場景分開）

export const S01: ActComponent = ({frame, anchors: a, lines, durationInFrames: D}) => {
  const f = {
    challenge: A(a, 'challenge'), takeover: A(a, 'takeover'), boot: A(a, 'boot'), freeze: A(a, 'freeze'), ram: A(a, 'ram'), topic: A(a, 'topic'),
    many: A(a, 'many'), few: A(a, 'few'), numbers: A(a, 'numbers'), question: A(a, 'question'), inside: A(a, 'inside'),
  };
  const t = frame / 60;
  const gpuTalk = useMemo(() => spans(lines, 's01', [1, 2]), [lines]);
  const cpuTalk = useMemo(() => spans(lines, 's01', [3]), [lines]);
  const ramTalk = useMemo(() => spans(lines, 's01', [5]), [lines]);
  const CUT = f.topic - 24;
  const shot = useMemo(
    () =>
      breathe(
        sequence([
          // 低角度推進：小G 氣勢洶洶
          {at: 0, shot: dolly({from: 0, to: cpuTalk[0][0] - 20, from3: [0.3, 0.5, 5.6], to3: [1.0, 0.72, 3.5], target: [0.2, 0.62, 0], targetTo: [0.55, 0.62, 0], fov: [32, 30]})},
          // 小C：淡定回話
          {at: cpuTalk[0][0] - 30, blend: 34, shot: closeUp({from: cpuTalk[0][0] - 30, to: f.freeze - 30, target: [-1.0, 0.62, 0], r: 2.5, az: 0.28, el: 0.1, fov: 26})},
          // 小G：愣住
          {at: f.freeze - 40, blend: 30, shot: closeUp({from: f.freeze - 40, to: ramTalk[0][0] - 30, target: [1.0, 0.62, 0], r: 2.3, az: -0.3, el: 0.1, fov: 26})},
          // 小R：探頭
          {at: ramTalk[0][0] - 40, blend: 36, shot: closeUp({from: ramTalk[0][0] - 40, to: CUT, target: [2.5, 0.62, -0.5], r: 2.6, az: -0.45, el: 0.12, fov: 28})},
          // 第二組：顯示卡與 CPU 並排
          {at: CUT, cut: true, shot: orbit({from: CUT, to: f.question, target: [SX, 1.75, 0], r: [8.2, 7.4], az: [-0.22, 0.2], el: [0.22, 0.18], fov: 30})},
          // 推向 CPU 頂蓋
          {at: f.question - 30, blend: 70, shot: dolly({from: f.question - 30, to: D, from3: [SX + 1.3, 2.4, 4.2], to3: [SX + 1.75, 1.75, 0.95], target: [SX + 1.7, 1.3, 0], fov: [30, 26]})},
        ]),
        0.002,
        1,
      ),
    [a, D, lines],
  );
  const cam = shot(frame);
  const inCase = frame < CUT;
  return (
    <AbsoluteFill style={{background: P.ink}}>
      <Stage3D frame={frame} cam={cam} envIntensity={inCase ? 1.0 : 0.6} exposure={1.05} post={{bloom: {strength: 0.26, threshold: 1.25}, ao: {radius: 0.16}, dof: {aperture: inCase ? 0.5 : 0.18}}}>
        {inCase ? (
          <>
            <StudioLights target={[0.3, 0.5, 0]} radius={4} />
            <ShadowFloor />
            <BoardWall />
            <Character3D id="char_cpu" frame={frame} position={[-1.0, 0, 0]} yaw={0.5} seed={1} speaking={cpuTalk} look={[0.55, 0]} acts={[{at: 0, clip: 'idle'}, {at: cpuTalk[0][0] - 10, clip: 'talk'}, {at: cpuTalk[0][1], clip: 'idle'}]} moods={[{at: cpuTalk[0][0], mood: 'smile', amount: 0.7}]} />
            <Character3D
              id="char_gpu"
              frame={frame}
              position={[1.0, 0, 0]}
              yaw={-0.5}
              seed={2}
              enterAt={8}
              speaking={gpuTalk}
              look={[-0.55, 0]}
              acts={[{at: 0, clip: 'cheer'}, {at: gpuTalk[0][0] + 60, clip: 'talk'}, {at: gpuTalk[1][1], clip: 'idle'}, {at: f.freeze - 30, clip: 'think'}]}
              moods={[{at: 0, mood: 'smile'}, {at: f.freeze - 40, mood: 'o', amount: 0.9}]}
            />
            <Character3D id="char_ram" frame={frame} position={[2.5, 0, -0.5]} yaw={-0.75} seed={3} enterAt={ramTalk[0][0] - 50} speaking={ramTalk} look={[-0.6, 0]} acts={[{at: 0, clip: 'wave'}, {at: ramTalk[0][0] + 40, clip: 'talk'}]} moods={[{at: 0, mood: 'smile'}]} />
            <Particles time={t} count={200} mode="dust" box={[8, 3, 5]} position={[0, 1.5, 0]} color={AMBER} color2={ICE} size={0.012} opacity={0.4} gain={1.2} />
          </>
        ) : (
          <>
            <StudioLights target={[SX, 1.2, 0]} radius={5} keyIntensity={0.55} rim={1.2} />
            <ShadowFloor />
            <Model id="gpu_card" position={[SX - 1.9, 1.25, 0]} rotation={[0.95, 0.25 + 0.15 * Math.sin(t * 0.5), 0]} scale={2.8} clips={[{name: 'fan_spin', time: t * 1.5}]} />
            <Model id="cpu" position={[SX + 1.7, 1.25, 0]} rotation={[0.7 * (1 - clamp((frame - f.question + 30) / 80)), -0.2 * (1 - clamp((frame - f.question + 30) / 80)) + 0.12 * Math.sin(t * 0.45), 0]} scale={1.5} />
            <Particles time={t} count={160} mode="dust" box={[9, 3, 5]} position={[SX, 1.5, 0]} color={AMBER} color2={ICE} size={0.012} opacity={0.4} gain={1.2} />
          </>
        )}
      </Stage3D>
      <Vignette strength={0.5} />
      <Counter frame={frame} from={0} value={16384} start={f.many - 30} dur={60} x={150} y={130} label="高階顯示卡的運算核心（例）" color={TEAL} size={110} until={f.question - 20} />
      <Counter frame={frame} from={0} value={24} start={f.few - 30} dur={50} x={1770} y={130} align="right" label="桌上型 CPU 的核心數" color={AMBER} size={110} text="6 – 24" until={f.question - 20} />
      <Term frame={frame} at={f.question - 10} until={f.inside + 40} text="為什麼 GPU 取代不了 CPU？" y={130} size={72} />
      <Dip frame={frame} at={CUT} />
      <FadeEdges frame={frame} duration={D} />
    </AbsoluteFill>
  );
};
