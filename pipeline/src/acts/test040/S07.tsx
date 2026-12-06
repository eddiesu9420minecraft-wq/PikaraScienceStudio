import React, {useMemo} from 'react';
import {AbsoluteFill} from 'remotion';
import type {ActComponent} from '../types';
import {clamp, progress} from '../../lib/anim';
import {palette as P} from '../../theme/palette';
import {fontStack} from '../../theme/fonts';
import {Vignette} from '../../components/Vignette';
import {Character3D, DataFlow, Labels3D, Particles, ShadowFloor, Stage3D, StudioLights, breathe, closeUp, dolly, manhattan, orbit, sequence, manifest, type OverlayCtx} from '../../engine3d';
import {A, AMBER, BoardWall, FadeEdges, TEAL, Term, VIOLET, boardToWorld, on, spans} from './shared';

/**
 * 第 7 幕：不是取代，是分工。主機板上三個元件各就各位、資料在彼此之間流動；三個角色和好收尾。
 */
export const S07: ActComponent = ({frame, anchors: a, lines, durationInFrames: D}) => {
  const f = {so: A(a, 'so'), diff: A(a, 'diff'), cpu: A(a, 'cpu'), gpu: A(a, 'gpu'), ram: A(a, 'ram'), giveup: A(a, 'giveup'), praise: A(a, 'praise'), me: A(a, 'me'), remember: A(a, 'remember'), forgot: A(a, 'forgot'), teamwork: A(a, 'teamwork'), bye: A(a, 'bye')};
  const t = frame / 60;
  const gpuTalk = useMemo(() => spans(lines, 's07', [6, 9]), [lines]);
  const cpuTalk = useMemo(() => spans(lines, 's07', [7]), [lines]);
  const ramTalk = useMemo(() => spans(lines, 's07', [8, 10]), [lines]);
  const mounts = (manifest.models.motherboard?.mounts ?? {}) as {cpu: number[]; dimm: number[][]; pcie: number[]};
  const wCpu = boardToWorld(mounts.cpu);
  const wRam = boardToWorld(mounts.dimm[1]);
  const wGpu = boardToWorld([mounts.pcie[0] + 0.1, mounts.pcie[1] + 0.06, mounts.pcie[2] + 0.06]);
  const CH = gpuTalk[0][0] - 70; // 角色登場
  const shot = useMemo(
    () =>
      breathe(
        sequence([
          // 主機板全景：緩慢大環繞
          {at: 0, shot: orbit({from: 0, to: f.gpu, target: [0, 3.4, -2.2], r: [10.5, 9.0], az: [-0.4, -0.05], el: [0.02, 0.08], fov: 30})},
          // 依標註順序靠近：顯示卡 → 記憶體
          {at: f.gpu - 20, blend: 60, shot: orbit({from: f.gpu - 20, to: CH, target: [0.5, 3.0, -2.2], r: [8.0, 7.0], az: [0.0, 0.4], el: [0.08, 0.14], fov: 30})},
          // 三個角色：中景，輪流特寫
          {at: CH, blend: 70, shot: dolly({from: CH, to: cpuTalk[0][0] - 20, from3: [0.6, 0.9, 5.2], to3: [0.9, 0.75, 3.6], target: [0.9, 0.62, 1.0], fov: 28})},
          {at: cpuTalk[0][0] - 24, blend: 30, shot: closeUp({from: cpuTalk[0][0] - 24, to: ramTalk[0][0] - 20, target: [-0.9, 0.62, 1.0], r: 2.5, az: 0.25, el: 0.1, fov: 26})},
          {at: ramTalk[0][0] - 24, blend: 30, shot: closeUp({from: ramTalk[0][0] - 24, to: gpuTalk[1][0] - 16, target: [2.3, 0.62, 0.8], r: 2.5, az: -0.3, el: 0.1, fov: 26})},
          {at: gpuTalk[1][0] - 20, blend: 28, shot: closeUp({from: gpuTalk[1][0] - 20, to: ramTalk[1][0] - 16, target: [0.9, 0.62, 1.0], r: 2.4, az: 0.15, el: 0.1, fov: 26})},
          {at: ramTalk[1][0] - 20, blend: 28, shot: closeUp({from: ramTalk[1][0] - 20, to: f.teamwork - 60, target: [2.3, 0.62, 0.8], r: 2.2, az: -0.2, el: 0.1, fov: 26})},
          // 升起拉遠收尾
          {at: f.teamwork - 60, blend: 80, shot: dolly({from: f.teamwork - 60, to: D, from3: [0.4, 1.1, 5.6], to3: [0.5, 2.6, 8.6], target: [0.7, 0.9, 0.6], targetTo: [0.5, 1.9, -0.6], fov: [28, 30]})},
        ]),
        0.002,
        7,
      ),
    [a, D, lines],
  );
  const cam = shot(frame);
  const y = 0.022;
  const paths = useMemo(
    () => [
      manhattan([[mounts.dimm[1][0], y, mounts.dimm[1][2] + 0.02], [mounts.dimm[1][0], y, mounts.cpu[2] - 0.13], [mounts.cpu[0] + 0.06, y, mounts.cpu[2] - 0.13], [mounts.cpu[0] + 0.06, y, mounts.cpu[2] - 0.05]]),
      manhattan([[mounts.cpu[0], y, mounts.cpu[2] + 0.1], [mounts.cpu[0], y, -0.04], [mounts.pcie[0], y, -0.04], [mounts.pcie[0], y, mounts.pcie[2] - 0.01]]),
      manhattan([[mounts.dimm[1][0], y, mounts.dimm[1][2] + 0.1], [mounts.dimm[1][0], y, 0.02], [mounts.pcie[0] + 0.12, y, 0.02], [mounts.pcie[0] + 0.12, y, mounts.pcie[2] - 0.01]]),
    ],
    [],
  );
  const overlay = (o: OverlayCtx) => (
    <Labels3D
      ctx={o}
      frame={frame}
      labels={[
        {at: [wCpu.x, wCpu.y, wCpu.z + 0.2], text: 'CPU', sub: '判斷、調度、各種雜事', from: f.cpu - 8, to: CH - 10, dx: -260, dy: -60, color: AMBER, size: 36},
        {at: [wGpu.x, wGpu.y, wGpu.z + 0.6], text: 'GPU', sub: '大量、重複、可同時進行的運算', from: f.gpu - 8, to: CH - 10, dx: -260, dy: 70, color: TEAL, size: 36},
        {at: [wRam.x, wRam.y + 0.9, wRam.z + 0.3], text: '記憶體', sub: '把資料準備好', from: f.ram - 8, to: CH - 10, dx: 230, dy: -50, color: VIOLET, size: 36},
      ]}
    />
  );
  const cheer = f.teamwork - 20;
  return (
    <AbsoluteFill style={{background: P.ink}}>
      <Stage3D frame={frame} cam={cam} envIntensity={0.95} exposure={1.05} post={{bloom: {strength: 0.3, threshold: 1.2}, ao: {radius: 0.16}, dof: {aperture: frame < CH ? 0.12 : 0.42}}} overlay={overlay}>
        <StudioLights target={[0, 2, -1]} radius={7} keyIntensity={1.15} rim={1.4} keyColor="#FFE2B8" />
        <ShadowFloor />
        <BoardWall seat={{cpu: true, ram: true, gpu: true}} gpuClipTime={t * 1.4}>
          <DataFlow time={t} paths={paths} colors={[VIOLET, AMBER, VIOLET]} width={0.0022} packetSize={0.009} speed={0.55} packets={4} head={progress(frame, f.so - 20, f.diff)} opacity={on(frame, f.so - 20, 30, 0)} gain={3.2} />
        </BoardWall>
        {frame > CH - 10 ? (
          <>
            <Character3D id="char_cpu" frame={frame} position={[-0.9, 0, 1.0]} yaw={0.45} seed={1} enterAt={CH} speaking={cpuTalk} look={[0.5, 0]} acts={[{at: 0, clip: 'idle'}, {at: cpuTalk[0][0] - 8, clip: 'talk'}, {at: cpuTalk[0][1] + 10, clip: 'idle'}, {at: cheer, clip: 'wave'}]} moods={[{at: 0, mood: 'smile', amount: 0.6}, {at: cpuTalk[0][0], mood: 'smile'}]} />
            <Character3D id="char_gpu" frame={frame} position={[0.9, 0, 1.0]} yaw={-0.2} seed={2} enterAt={CH + 10} speaking={gpuTalk} look={(fr) => (fr > ramTalk[0][0] ? [0.5, 0] : [-0.5, 0])} acts={[{at: 0, clip: 'idle'}, {at: gpuTalk[0][0] - 8, clip: 'talk'}, {at: gpuTalk[0][1] + 10, clip: 'idle'}, {at: gpuTalk[1][0] - 8, clip: 'talk'}, {at: gpuTalk[1][1] + 10, clip: 'idle'}, {at: cheer, clip: 'cheer'}]} moods={[{at: 0, mood: 'frown', amount: 0.5}, {at: cpuTalk[0][0] + 30, mood: 'smile'}]} />
            <Character3D id="char_ram" frame={frame} position={[2.3, 0, 0.8]} yaw={-0.55} seed={3} enterAt={CH + 20} speaking={ramTalk} look={[-0.5, 0]} acts={[{at: 0, clip: 'idle'}, {at: ramTalk[0][0] - 8, clip: 'wave'}, {at: ramTalk[0][1] + 10, clip: 'idle'}, {at: ramTalk[1][0] - 20, clip: 'think'}, {at: cheer, clip: 'wave'}]} moods={[{at: 0, mood: 'smile'}, {at: ramTalk[1][0] - 20, mood: 'o', amount: 0.7}, {at: cheer, mood: 'smile'}]} />
          </>
        ) : null}
        <Particles time={t} count={220} mode="dust" box={[10, 5, 6]} position={[0, 2.5, 0]} color={AMBER} color2={TEAL} size={0.014} opacity={0.45} gain={1.2} />
      </Stage3D>
      <Vignette strength={0.5} />
      <Term frame={frame} at={f.diff - 10} until={f.cpu - 30} text="專長根本不同" y={120} size={76} />
      <Term frame={frame} at={f.teamwork - 6} until={f.bye + 20} text="不是取代，是分工" y={120} size={92} />
      <div style={{position: 'absolute', left: 0, right: 0, top: 150, textAlign: 'center', fontFamily: fontStack, opacity: on(frame, f.bye + 30, 26, 0), transform: `translateY(${(1 - on(frame, f.bye + 30, 26, 0)) * 20}px)`}}>
        <div style={{fontSize: 96, fontWeight: 800, color: AMBER, letterSpacing: '0.08em', textShadow: `0 0 50px ${AMBER}55`}}>Pikara Science</div>
        <div style={{fontSize: 34, color: P.paper, marginTop: 14, letterSpacing: '0.3em', opacity: clamp((frame - f.bye - 50) / 20)}}>我們下次見</div>
      </div>
      <FadeEdges frame={frame} duration={D} fadeOut={30} />
    </AbsoluteFill>
  );
};
