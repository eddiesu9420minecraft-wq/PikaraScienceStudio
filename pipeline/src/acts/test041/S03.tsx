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

// ------------------------------------------------------------------ s03
const COLS = 64;
const ROWS = 36;
export const T41S03: ActComponent = ({frame, anchors: a, durationInFrames: D}) => {
  const f = {same: A(a, 'same'), data: A(a, 'data'), pixels: A(a, 'pixels'), matrix: A(a, 'matrix'), not: A(a, 'not'), think: A(a, 'think'), compute: A(a, 'compute')};
  const t = frame / 60;
  const BOARD = f.not - 40; // 切到主機板
  const onBoard = frame >= BOARD;
  const mounts = (manifest.models.motherboard?.mounts ?? {}) as {cpu: number[]; pcie: number[]};
  const wCpu = boardToWorld(mounts.cpu, 7, [0, -40, -2.4]);
  const wGpu = boardToWorld([mounts.pcie[0] + 0.1, mounts.pcie[1] + 0.06, mounts.pcie[2] + 0.06], 7, [0, -40, -2.4]);
  const shot = useMemo(
    () =>
      breathe(
        sequence([
          {at: 0, shot: dolly({from: 0, to: BOARD, from3: [0.3, 0.9, 2.2], to3: [1.4, 2.4, 4.6], target: [0, 0, -0.1], fov: [30, 32]})},
          {at: BOARD, cut: true, shot: dolly({from: BOARD, to: D, from3: [0.6, -40 + 3.0, 8.4], to3: [0.2, -40 + 3.4, 9.6], target: [0, -40 + 3.1, -2.2], fov: 30})},
        ]),
        0.0015,
        13,
      ),
    [a, D],
  );
  const cam = shot(frame);
  const cx = (COLS - 1) / 2;
  const cy = (ROWS - 1) / 2;
  const state = useMemo(
    () => (i: number, x: number, y: number) => {
      const d = Math.hypot((x - cx) / cx, ((y - cy) / cy) * 0.56);
      const w = (frame - f.same) / 50;
      let s = 0.06;
      if (w > 0) s = Math.max(s, Math.exp(-Math.pow((d - w) / 0.08, 2)), d < w ? 0.35 + 0.25 * Math.sin(t * 6 + i * 0.7) : 0);
      return s;
    },
    [frame, a],
  );
  const flows = useMemo<[number, number, number][][]>(() => [-0.9, -0.3, 0.3, 0.9].map((x) => [[0, 1.5, 0.2], [x * 0.6, 0.9, 0.2], [x * 1.4, 0.06, x * 0.3]]), []);
  const labels = (o: OverlayCtx) =>
    onBoard ? (
      <Labels3D
        ctx={o}
        frame={frame}
        labels={[
          {at: [wCpu.x, wCpu.y, wCpu.z + 0.2], text: 'CPU：負責想', sub: '判斷、調度、處理例外', from: f.think - 6, dx: -260, dy: -80, color: AMBER, size: 34},
          {at: [wGpu.x, wGpu.y, wGpu.z + 0.6], text: 'GPU：負責算', sub: '大量、重複、可同時進行', from: f.compute - 6, dx: 260, dy: 60, color: ICE, size: 34},
        ]}
      />
    ) : null;
  return (
    <AbsoluteFill style={{background: P.ink}}>
      <Stage3D frame={frame} cam={cam} envIntensity={0.8} post={{bloom: {strength: 0.32, threshold: 1.15}, ao: {radius: 0.1}, dof: {aperture: onBoard ? 0.12 : 0.3}}} overlay={labels}>
        {!onBoard ? (
          <>
            <StudioLights target={[0, 0, 0]} radius={4} keyIntensity={0.9} rim={0.9} keyColor="#CFE4FF" />
            <ShadowFloor y={-0.03} />
            <mesh position={[0, -0.016, 0]} receiveShadow>
              <boxGeometry args={[COLS * 0.064 + 0.3, 0.03, ROWS * 0.064 + 0.3]} />
              <meshStandardMaterial color="#0E1626" roughness={0.62} metalness={0.3} />
            </mesh>
            <CellGrid cols={COLS} rows={ROWS} cell={0.05} gap={0.014} height={0.02} state={state} deps={frame} off="#141D30" on={ICE} gain={1.9} lift={0.6} />
            <mesh position={[0, 1.5, 0.2]} scale={on(frame, f.same - 30, 30, 0)}>
              <octahedronGeometry args={[0.1, 0]} />
              <meshStandardMaterial color={AMBER} emissive={AMBER} emissiveIntensity={1.6} roughness={0.25} metalness={0.4} />
            </mesh>
            <DataFlow time={t} paths={flows} color={AMBER} width={0.004} speed={0.8} packets={2} packetSize={0.03} head={clamp((frame - f.same + 6) / 26)} opacity={clamp((frame - f.same + 6) / 10)} gain={2.2} shape="sphere" />
          </>
        ) : (
          <>
            <StudioLights target={[0, -40 + 3, -2]} radius={7} keyIntensity={1.0} rim={1.3} />
            <ShadowFloor y={-40} />
            <BoardWall position={[0, -40, -2.4]} seat={{cpu: true, ram: true, gpu: true}} gpuClipTime={t * 1.4} />
          </>
        )}
      </Stage3D>
      <Vignette strength={0.45} />
      <Schematic show={between(frame, 10, BOARD - 6, 14)} />
      <HudTag frame={frame} at={f.same} until={f.pixels - 10} x={120} y={130} kicker="SIMT · 1 INSTRUCTION → N DATA" text="同一道指令，上萬份資料" color={ICE} />
      <div style={{position: 'absolute', left: 120, top: 130, display: 'flex', gap: 18, opacity: between(frame, f.pixels - 6, BOARD - 6, 12)}}>
        {(['PIXELS', 'MATRIX', 'AI'] as const).map((w, i) => (
          <div key={w} style={{fontFamily: MONO, fontSize: 24, letterSpacing: '0.16em', color: P.paper, border: `1px solid ${ICE}`, padding: '8px 16px', opacity: on(frame, f.pixels + i * 14, 14, 0), background: 'rgba(5,9,16,0.5)'}}>
            {w}
          </div>
        ))}
      </div>
      <Term frame={frame} at={f.not} until={f.think - 30} text="不是誰取代誰" x={960} y={120} size={76} />
      <FadeEdges frame={frame} duration={D} fadeIn={14} fadeOut={30} />
    </AbsoluteFill>
  );
};
