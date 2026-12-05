import React, {useMemo} from 'react';
import {AbsoluteFill} from 'remotion';
import type {ActComponent} from '../types';
import {clamp, ease, lerp, progress} from '../../lib/anim';
import {palette as P} from '../../theme/palette';
import {fontStack} from '../../theme/fonts';
import {Vignette} from '../../components/Vignette';
import {CellGrid, Character3D, DataFlow, Labels3D, MONO, Model, Particles, ShadowFloor, Stage3D, StudioLights, breathe, closeUp, dolly, keys, manifest, orbit, sequence, v3, type Label3D, type OverlayCtx} from '../../engine3d';
import {A, AMBER, BoardWall, Counter, FadeEdges, ICE, Schematic, Term, between, boardToWorld, on, spans} from '../test040/shared';
import {CpuFloorplan, GpuFloorplan} from '../test040/Floorplans';

import {GS, GY, GX, CX, CS, CY, gDie, HudTag} from './shared41';

// ------------------------------------------------------------------ s01
export const T41S01: ActComponent = ({frame, anchors: a, durationInFrames: D}) => {
  const f = {gpu: A(a, 'gpu'), many: A(a, 'many'), cpu: A(a, 'cpu'), eight: A(a, 'eight'), gap: A(a, 'gap'), boot: A(a, 'boot'), decide: A(a, 'decide'), why: A(a, 'why')};
  const t = frame / 60;
  const shot = useMemo(
    () =>
      breathe(
        sequence([
          // 微距：GPU 晶粒上的核心格點 → 拉出整張卡
          {at: 0, shot: keys([
            {f: 0, pos: v3(gDie[0] + 0.16, gDie[1] + 0.22, gDie[2] + 0.3), target: v3(gDie[0], gDie[1], gDie[2]), fov: 26},
            {f: f.many - 10, pos: v3(GX + 0.9, GY + 1.6, 2.6), target: v3(GX, GY + 0.1, 0), fov: 30},
            {f: f.cpu - 30, pos: v3(GX + 1.4, GY + 2.2, 3.9), target: v3(GX + 0.3, GY + 0.15, 0), fov: 30},
          ])},
          // 橫移到 CPU
          {at: f.cpu - 30, blend: 60, shot: dolly({from: f.cpu - 30, to: f.gap, from3: [CX - 1.2, CY + 1.7, 3.2], to3: [CX - 0.3, CY + 1.4, 2.6], target: [CX, CY + 0.1, 0], fov: 28})},
          // 兩者並列（差距、指揮）
          {at: f.gap - 10, blend: 70, shot: orbit({from: f.gap - 10, to: D, target: [(GX + CX) / 2, GY + 0.2, 0], r: [10.4, 9.6], az: [0.22, -0.08], el: [0.4, 0.34], fov: 30})},
        ]),
        0.0015,
        11,
      ),
    [a, D],
  );
  const cam = shot(frame);
  const cmd = useMemo<[number, number, number][][]>(() => [[[CX - 0.6, CY + 0.25, 0.1], [CX - 2.0, CY + 1.1, 0.3], [GX + 1.6, GY + 0.9, 0.2], [GX + 0.5, GY + 0.25, 0]]], []);
  const labels = (o: OverlayCtx) => (
    <Labels3D
      ctx={o}
      frame={frame}
      labels={[
        {at: [GX - 1.2, GY + 0.1, 0.4], text: 'GPU', sub: '大量、簡單的運算核心', from: f.gap + 10, dx: -150, dy: -110, color: ICE},
        {at: [CX, CY + 0.15, 0.3], text: 'CPU', sub: '少數、複雜的核心', from: f.gap + 16, dx: 160, dy: -110, color: AMBER},
      ]}
    />
  );
  return (
    <AbsoluteFill style={{background: P.ink}}>
      <Stage3D frame={frame} cam={cam} envIntensity={0.9} post={{bloom: {strength: 0.3, threshold: 1.2}, ao: {radius: 0.12}, dof: {aperture: lerp(0.9, 0.2, clamp(frame / Math.max(1, f.many)))}}} overlay={labels}>
        <StudioLights target={[(GX + CX) / 2, GY, 0]} radius={5} keyIntensity={1.0} rim={1.3} />
        <ShadowFloor />
        <Model id="gpu_card" position={[GX, GY, 0]} scale={GS} cloneMaterials parts={{shroud: {visible: false}, fan_L: {visible: false}, fan_R: {visible: false}, heatsink: {visible: false}, backplate: {visible: false}}} />
        <GpuFloorplan size={GS * 0.163 * 0.96} frame={frame} show={1} wave={0.35 + 0.65 * clamp((frame - f.many + 30) / 60)} position={gDie} />
        <Model id="cpu" position={[CX, CY, 0]} scale={CS} />
        <DataFlow time={t} paths={cmd} color={AMBER} width={0.01} packetSize={0.05} speed={0.6} packets={3} head={progress(frame, f.decide - 30, f.decide + 20)} opacity={on(frame, f.decide - 30, 20, 0)} gain={2.4} shape="sphere" />
        <Particles time={t} count={160} mode="dust" box={[12, 3, 6]} position={[(GX + CX) / 2, 1.6, 0]} color={AMBER} color2={ICE} size={0.012} opacity={0.35} gain={1.1} />
      </Stage3D>
      <Vignette strength={0.45} />
      <Schematic show={clamp(frame / 20) * (1 - clamp((frame - f.many + 20) / 20))} text="晶粒佈局為示意圖" x={1560} />
      <Counter frame={frame} from={0} value={16384} start={f.many - 24} dur={50} x={120} y={120} label="高階顯示卡的 CUDA 核心（RTX 4090）" color={ICE} size={110} until={f.boot - 20} />
      <Counter frame={frame} from={0} value={8} start={f.eight - 14} dur={24} x={1800} y={120} align="right" label="常見桌上型 CPU 的核心數" color={AMBER} size={110} until={f.boot - 20} />
      <Term frame={frame} at={f.gap} until={f.boot - 20} text="16,384 ÷ 8 ≈ 2,048" x={960} y={430} size={84} />
      <HudTag frame={frame} at={f.boot} until={D - 20} x={120} y={130} kicker="BOOT · OS · SCHEDULER" text="指揮的，始終是 CPU" />
      <Term frame={frame} at={f.why} text="為什麼？" x={960} y={820} size={80} />
      <FadeEdges frame={frame} duration={D} fadeIn={20} />
    </AbsoluteFill>
  );
};

