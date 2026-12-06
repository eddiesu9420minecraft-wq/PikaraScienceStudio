import React, {useMemo} from 'react';
import {AbsoluteFill} from 'remotion';
import type {ActComponent} from '../types';
import {clamp, ease, progress} from '../../lib/anim';
import {palette as P} from '../../theme/palette';
import {Vignette} from '../../components/Vignette';
import {Labels3D, Model, Particles, ShadowFloor, Stage3D, StudioLights, breathe, dolly, orbit, sequence, type Label3D, type OverlayCtx} from '../../engine3d';
import {A, AMBER, FadeEdges, ICE, Schematic, TEAL, on} from './shared';
import {CpuFloorplan, GpuFloorplan} from './Floorplans';

/**
 * 第 2 幕：把 CPU 與顯示卡拆開（真實模型的爆炸拆解＋標註），再放大兩顆晶粒比較佈局（示意）。
 */
const CS = 2.4; // CPU 模型縮放
const CY = 1.3; // CPU 懸浮高度
const GS = 3.4; // 顯示卡模型縮放
const GX = 9;
const GY = 1.2;
const GE = 1.8; // 顯示卡爆炸距離倍率
const p01 = (f: number, a: number, b: number) => ease.inOut(progress(f, a, b));

export const S02: ActComponent = ({frame, anchors: a, durationInFrames: D}) => {
  const f = {
    open: A(a, 'open'), ihs: A(a, 'ihs'), die: A(a, 'die'), substrate: A(a, 'substrate'), pads: A(a, 'pads'), zoom: A(a, 'zoom'), bigcore: A(a, 'bigcore'), cache: A(a, 'cache'),
    gpuopen: A(a, 'gpuopen'), fan: A(a, 'fan'), pcb: A(a, 'pcb'), gpudie: A(a, 'gpudie'), vram: A(a, 'vram'), vrm: A(a, 'vrm'), gzoom: A(a, 'gzoom'), smallcore: A(a, 'smallcore'), expert: A(a, 'expert'), army: A(a, 'army'),
  };
  const t = frame / 60;
  const WHIP = f.gpuopen - 26;
  const onGpu = frame >= WHIP + 14;

  // ---- CPU 拆解量 ----
  const eI = p01(frame, f.open - 10, f.ihs - 10); // 頂蓋
  const eT = p01(frame, f.open + 30, f.ihs + 20); // 導熱材料
  const eD = p01(frame, f.ihs + 30, f.die); // 晶粒
  const eP = p01(frame, f.substrate + 40, f.pads); // 接點
  const lidGone = clamp((frame - (f.zoom - 50)) / 40); // 放大晶粒時移開頂蓋與導熱材料
  const dieTop = CY + CS * (0.0567 + 0.244 * eD);
  const fpShow = ease.out(clamp((frame - (f.zoom + 10)) / 40));

  // ---- 顯示卡拆解量 ----
  const gTop = p01(frame, f.gpuopen - 6, f.fan + 60);
  const gHs = p01(frame, f.fan + 40, f.pcb - 10);
  const gSide = p01(frame, f.pcb - 50, f.pcb + 30);
  const coolerGone = clamp((frame - (f.gzoom - 50)) / 40);
  const gDieTop = GY + GS * 0.0277;
  const gFp = ease.out(clamp((frame - (f.gzoom + 10)) / 40));
  const cmp = ease.out(clamp((frame - (f.expert - 30)) / 40));

  const shot = useMemo(
    () =>
      breathe(
        sequence([
          {at: 0, shot: orbit({from: 0, to: f.substrate, target: [0, CY + 0.5, 0], r: [4.6, 4.0], az: [-0.75, 0.3], el: [0.44, 0.3], fov: 30})},
          // 繞到下方看背面的接點
          {at: f.substrate - 10, blend: 60, shot: orbit({from: f.substrate - 10, to: f.zoom - 40, target: [0, CY + 0.25, 0], r: [4.0, 3.5], az: [0.3, 1.0], el: [0.3, -0.36], fov: 30})},
          // 推進晶粒（近乎俯視）
          {at: f.zoom - 40, blend: 70, shot: dolly({from: f.zoom - 40, to: f.gpuopen - 30, from3: [0.9, CY + 2.6, 2.2], to3: [0.22, CY + 2.75, 0.95], target: [0, CY + 0.72, 0.02], fov: [30, 27]})},
          // 甩鏡到顯示卡
          {at: WHIP, blend: 34, shot: orbit({from: WHIP, to: f.gzoom - 40, target: [GX, GY + 1.1, 0], r: [6.4, 5.4], az: [0.85, -0.45], el: [0.3, 0.52], fov: 30})},
          // 推進 GPU 晶粒
          {at: f.gzoom - 40, blend: 70, shot: dolly({from: f.gzoom - 40, to: f.expert - 30, from3: [GX + 0.8, GY + 2.4, 1.8], to3: [GX + 0.16, GY + 1.75, 0.7], target: [GX, gDieTop, -0.05], fov: [30, 27]})},
          // 拉開：兩種晶粒並排
          {at: f.expert - 30, blend: 60, shot: dolly({from: f.expert - 30, to: D, from3: [GX - 0.35, GY + 2.3, 1.2], to3: [GX - 0.4, GY + 2.7, 1.5], target: [GX - 0.42, gDieTop + 0.05, 0], fov: 28})},
        ]),
        0.002,
        2,
      ),
    [a, D],
  );
  const cam = shot(frame);

  const cpuLabels: Label3D[] = [
    {at: [0.5, CY + CS * (0.1 + 0.556 * eI), 0], text: '金屬頂蓋', sub: 'IHS：幫忙散熱', from: f.ihs - 6, to: f.zoom - 60, dx: 190, dy: -70},
    {at: [0.2, dieTop, 0.2], text: '矽晶粒', sub: '真正在運算的地方', from: f.die - 6, to: f.zoom - 50, dx: 210, dy: -40, color: AMBER},
    {at: [CS * 0.46, CY + CS * 0.03, CS * 0.3], text: '基板', from: f.substrate - 6, to: f.zoom - 60, dx: 170, dy: 50, color: TEAL},
    {at: [-CS * 0.3, CY + CS * (0.011 - 0.2 * eP), CS * 0.25], text: '上千個接點', sub: '連到主機板', from: f.pads - 6, to: f.zoom - 60, dx: -220, dy: -110, color: ICE},
    {at: [-0.14, dieTop + 0.03, -0.25], text: '核心', sub: '少，但又大又複雜', from: f.bigcore - 6, to: WHIP - 10, dx: -230, dy: -60, color: AMBER},
    {at: [0.1, dieTop + 0.03, 0.2], text: '快取記憶體', sub: '佔了很大的面積', from: f.cache - 6, to: WHIP - 10, dx: 240, dy: 30, color: ICE},
  ];
  const gy = (local: number, e: number, v: number) => GY + GS * (local + e * v * GE);
  const gpuLabels: Label3D[] = [
    {at: [GX - GS * 0.21, gy(0.15, gTop, 0.4), 0], text: '風扇', from: f.fan - 6, to: f.gzoom - 60, dx: -180, dy: -60},
    {at: [GX + GS * 0.3, gy(0.09, gHs, 0.163), GS * 0.1], text: '散熱器', sub: '鰭片與熱導管', from: f.fan + 50, to: f.gzoom - 60, dx: 200, dy: -50, color: TEAL},
    {at: [GX + GS * 0.42, GY + GS * 0.02, GS * 0.15], text: '電路板', from: f.pcb - 6, to: f.gzoom - 60, dx: 170, dy: 70, color: TEAL},
    {at: [GX, GY + GS * 0.035, -GS * 0.016], text: 'GPU 晶片', from: f.gpudie - 6, to: f.gzoom - 50, dx: -40, dy: -150, color: AMBER},
    {at: [GX + GS * 0.14, GY + GS * 0.03, GS * 0.11], text: '顯示記憶體', sub: '圍在晶片四周', from: f.vram - 6, to: f.gzoom - 60, dx: 230, dy: 20, color: ICE},
    {at: [GX - GS * 0.3, GY + GS * 0.045, -GS * 0.05], text: '供電元件', from: f.vrm - 6, to: f.gzoom - 60, dx: -220, dy: 40, color: ICE},
    {at: [GX + 0.12, gDieTop + 0.03, 0.1], text: '核心非常多', sub: '每一個都很小、很簡單', from: f.smallcore - 10, to: f.expert - 34, dx: 250, dy: -40, color: TEAL},
    {at: [GX - 0.86, gDieTop + 0.12, -0.3], text: '少數的全能高手', sub: 'CPU', from: f.expert - 6, dx: -170, dy: -90, color: AMBER, size: 34},
    {at: [GX + 0.1, gDieTop + 0.05, -0.27], text: '上萬人的大隊', sub: 'GPU', from: f.army - 6, dx: 210, dy: -90, color: TEAL, size: 34},
  ];
  const overlay = (o: OverlayCtx) => <Labels3D ctx={o} frame={frame} labels={onGpu ? gpuLabels : cpuLabels} />;
  const hl = (at: number) => on(frame, at, 20, 4) * (1 - clamp((frame - at - 110) / 30));

  return (
    <AbsoluteFill style={{background: P.ink}}>
      <Stage3D frame={frame} cam={cam} envIntensity={1.0} exposure={1.0} post={{bloom: {strength: 0.24, threshold: 1.25}, ao: {radius: 0.14}, dof: {aperture: 0.2}}} overlay={overlay}>
        <StudioLights target={onGpu ? [GX, GY, 0] : [0, CY, 0]} radius={4.5} keyIntensity={onGpu ? 0.85 : 1.35} rim={1.5} fill={0.35} />
        <ShadowFloor color="#05070D" />
        {/* CPU */}
        {frame < WHIP + 40 ? (
          <>
            <Model
              id="cpu"
              position={[0, CY, 0]}
              scale={CS}
              explodeStagger={0}
              cloneMaterials
              parts={{
                ihs: {explode: eI, opacity: 1 - lidGone, visible: lidGone < 0.99},
                tim: {explode: eT, opacity: 1 - lidGone, visible: lidGone < 0.99},
                die: {explode: eD, glow: {color: AMBER, intensity: 0.1 * hl(f.die)}},
                die_layers: {explode: eD},
                pads: {explode: eP, glow: {color: ICE, intensity: 0.2 * hl(f.pads)}},
              }}
            />
            <CpuFloorplan w={CS * 0.271 * 0.96} d={CS * 0.393 * 0.96} frame={frame} show={fpShow} cores={clamp((frame - (f.bigcore - 40)) / 70)} cache={on(frame, f.cache, 40, 20)} position={[0, dieTop + 0.004, 0]} />
          </>
        ) : null}
        {/* 顯示卡 */}
        {frame > WHIP - 10 ? (
          <>
            <Model
              id="gpu_card"
              position={[GX, GY, 0]}
              scale={GS}
              explodeStagger={0}
              explodeScale={GE}
              cloneMaterials
              clips={[{name: 'fan_spin', time: t * 1.6 * (1 - 0.7 * gTop) + gTop * 3}]}
              parts={{
                shroud: {explode: gTop, opacity: 1 - coolerGone, visible: coolerGone < 0.99},
                fan_L: {explode: gTop, opacity: 1 - coolerGone, visible: coolerGone < 0.99},
                fan_R: {explode: gTop, opacity: 1 - coolerGone, visible: coolerGone < 0.99},
                heatsink: {explode: gHs, opacity: 1 - coolerGone, visible: coolerGone < 0.99},
                backplate: {explode: gSide},
                bracket: {explode: gSide},
                power_conn: {explode: gSide},
                gpu_die: {explode: 0, glow: {color: AMBER, intensity: 0.2 * hl(f.gpudie)}},
                vram: {explode: 0, glow: {color: ICE, intensity: 0.25 * hl(f.vram)}},
                vrm: {explode: 0, glow: {color: ICE, intensity: 0.2 * hl(f.vrm)}},
                pcb: {explode: 0},
              }}
            />
            <GpuFloorplan size={GS * 0.163 * 0.96} frame={frame} show={gFp} wave={clamp((frame - (f.smallcore - 60)) / 60)} position={[GX - GS * 0.002, gDieTop + 0.004, -GS * 0.016]} />
            <CpuFloorplan w={0.5} d={0.72} frame={frame} show={cmp} cores={0.75} cache={0.45} position={[GX - 0.86, gDieTop + 0.08, -0.02]} />
          </>
        ) : null}
        <Particles time={t} count={180} mode="dust" box={[16, 3, 6]} position={[4.5, 1.6, 0]} color={AMBER} color2={ICE} size={0.012} opacity={0.45} gain={1.2} />
      </Stage3D>
      <Vignette strength={0.5} />
      <Schematic show={Math.max(fpShow * (1 - clamp((frame - WHIP) / 12)), gFp)} text="晶粒佈局為示意圖" x={1560} />
      <FadeEdges frame={frame} duration={D} fadeIn={12} />
    </AbsoluteFill>
  );
};
