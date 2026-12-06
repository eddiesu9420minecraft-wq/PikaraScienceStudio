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

// ------------------------------------------------------------------ s02
export const T41S02: ActComponent = ({frame, anchors: a, lines, durationInFrames: D}) => {
  const f = {die: A(a, 'die'), notcores: A(a, 'notcores'), cache: A(a, 'cache'), predict: A(a, 'predict'), branch: A(a, 'branch'), depend: A(a, 'depend'), quip: A(a, 'quip')};
  const t = frame / 60;
  const gpuTalk = useMemo(() => spans(lines, 's02', [4], 't41'), [lines]);
  const QS = gpuTalk[0][0] - 50; // GPU 角色出現
  const eI = ease.inOut(progress(frame, 0, f.die - 10));
  const gone = clamp((frame - f.die + 20) / 30);
  const dieTop = CY + CS * 0.0567;
  const fp = ease.out(clamp((frame - f.die) / 40));
  const W = CS * 0.271 * 0.96;
  const shot = useMemo(
    () =>
      breathe(
        sequence([
          {at: 0, shot: orbit({from: 0, to: f.die, target: [0, CY + 0.35, 0], r: [4.2, 3.6], az: [-0.6, -0.1], el: [0.42, 0.55], fov: 30})},
          // 推近晶粒 → 沿著標註橫移（核心 → 快取 → 分支預測）→ 程式片段出現時稍微拉開；不在同一個鏡位停 20 多秒
          {at: f.die - 20, blend: 70, shot: dolly({from: f.die - 20, to: f.cache, from3: [0.4, CY + 2.4, 1.6], to3: [-0.35, CY + 1.8, 0.8], target: [-W * 0.12, dieTop, 0.0], fov: [30, 27]})},
          {at: f.cache, blend: 60, shot: dolly({from: f.cache, to: f.branch, from3: [-0.35, CY + 1.8, 0.8], to3: [0.45, CY + 1.65, 0.7], target: [W * 0.1, dieTop, 0.02], fov: [27, 25]})},
          {at: f.branch, blend: 60, shot: dolly({from: f.branch, to: QS, from3: [0.45, CY + 1.65, 0.7], to3: [0.75, CY + 2.1, 1.35], target: [0.2, dieTop, 0.0], fov: [25, 28]})},
          {at: QS, blend: 70, shot: closeUp({from: QS, to: D, target: [1.1, CY + 0.25, -0.1], r: 4.4, az: 0.3, el: 0.3, fov: 30})},
        ]),
        0.0015,
        12,
      ),
    [a, D, lines],
  );
  const cam = shot(frame);
  const Dd = CS * 0.393 * 0.96;
  const labels = (o: OverlayCtx) => (
    <Labels3D
      ctx={o}
      frame={frame}
      labels={[
        {at: [-W * 0.25, dieTop + 0.03, -Dd * 0.2], text: '核心 ×8', sub: '每一個都又大又複雜', from: f.notcores - 6, to: QS - 10, dx: -230, dy: -60, color: AMBER},
        {at: [0, dieTop + 0.03, Dd * 0.2], text: 'L3 快取', sub: '佔了很大的面積', from: f.cache - 6, to: QS - 10, dx: 240, dy: 30, color: ICE},
        {at: [W * 0.25, dieTop + 0.03, -Dd * 0.3], text: '分支預測', sub: '先猜下一步要走哪條路', from: f.predict - 6, to: QS - 10, dx: 230, dy: -90, color: AMBER},
      ] as Label3D[]}
    />
  );
  const code = between(frame, f.branch - 6, QS - 4, 12);
  return (
    <AbsoluteFill style={{background: P.ink}}>
      <Stage3D frame={frame} cam={cam} envIntensity={0.9} post={{bloom: {strength: 0.28, threshold: 1.2}, ao: {radius: 0.12}, dof: {aperture: 0.25}}} overlay={labels}>
        <StudioLights target={[0, CY, 0]} radius={4} keyIntensity={1.0} rim={1.3} />
        <ShadowFloor />
        <Model id="cpu" position={[0, CY, 0]} scale={CS} explodeStagger={0} cloneMaterials parts={{ihs: {explode: eI, opacity: 1 - gone, visible: gone < 0.99}, tim: {explode: eI * 0.8, opacity: 1 - gone, visible: gone < 0.99}}} />
        <CpuFloorplan w={W} d={Dd} frame={frame} show={fp} cores={clamp((frame - (f.notcores - 30)) / 50)} cache={on(frame, f.cache, 40, 20)} position={[0, dieTop + 0.004, 0]} />
        <Character3D id="char_gpu" frame={frame} position={[2.1, 0.35, -0.3]} yaw={-0.7} scale={0.85} enterAt={QS} speaking={gpuTalk} acts={[{at: 0, clip: 'idle'}]} seed={2} />
        <Particles time={t} count={120} mode="dust" box={[8, 3, 5]} position={[0, 1.6, 0]} color={AMBER} color2={ICE} size={0.012} opacity={0.35} gain={1.1} />
      </Stage3D>
      <Vignette strength={0.45} />
      <Schematic show={fp * (1 - clamp((frame - QS) / 20))} text="晶粒佈局為示意圖" x={1560} />
      {/* 一般程式的樣子：充滿條件分支 */}
      {code > 0.01 ? (
        <div style={{position: 'absolute', left: 120, top: 640, opacity: code, fontFamily: MONO, fontSize: 26, lineHeight: 1.55, color: P.mist, borderLeft: `2px solid ${AMBER}`, padding: '10px 18px', background: 'rgba(5,9,16,0.6)'}}>
          <div><span style={{color: AMBER}}>if</span> (hp &lt; 30) {'{'}</div>
          <div style={{paddingLeft: 28}}>retreat();</div>
          <div>{'}'} <span style={{color: AMBER}}>else if</span> (enemy.near) {'{'}</div>
          <div style={{paddingLeft: 28}}>attack(<span style={{color: ICE}}>enemy</span>);</div>
          <div>{'}'}</div>
        </div>
      ) : null}
      <HudTag frame={frame} at={gpuTalk[0][0] - 10} until={D - 16} x={1300} y={150} kicker="GPU" text="「交給我會排隊排到天亮」" color={ICE} />
      <FadeEdges frame={frame} duration={D} fadeIn={14} />
    </AbsoluteFill>
  );
};

