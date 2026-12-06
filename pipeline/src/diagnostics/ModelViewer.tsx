import React, {useMemo} from 'react';
import {AbsoluteFill, getInputProps, useCurrentFrame} from 'remotion';
import {Labels3D, Model, ShadowFloor, Stage3D, StudioLights, manifest, orbit, type Label3D} from '../engine3d';
import {ease, clamp} from '../lib/anim';
import {ensureFonts} from '../theme/fonts';

ensureFonts();

/**
 * 模型檢視（資產庫預覽／目視檢查用）：轉盤＋爆炸拆解＋零件標註。
 *   node scripts/stills.mjs 0,90,170 ModelViewer --props='{"id":"cpu"}'
 * 0–60 幀：組裝狀態轉盤；60–150：爆炸展開；150–240：展開狀態繼續環繞。
 * input props：id（模型）、clip（動畫片段名稱）、lod、labels（是否顯示零件標註）、env
 */
export const ModelViewer: React.FC<{id?: string; clip?: string; lod?: number; labels?: boolean; env?: string}> = (p) => {
  const frame = useCurrentFrame();
  const inp = getInputProps() as {id?: string; clip?: string; lod?: number; labels?: boolean; env?: string};
  const id = inp.id ?? p.id ?? Object.keys(manifest.models)[0];
  const clip = inp.clip ?? p.clip;
  const info = manifest.models[id];
  const size = info?.bounds ? [0, 1, 2].map((i) => info.bounds!.max[i] - info.bounds!.min[i]) : [1, 1, 1];
  const h = size[1];
  const r = Math.max(size[0], size[2], h) * 2.6;
  const explode = ease.inOut(clamp((frame - 60) / 90));
  const shot = useMemo(() => orbit({from: 0, to: 240, target: [0, h * 0.5, 0], r, az: [-0.75, 0.95], el: [0.5, 0.38], fov: 30, ease: ease.linear}), [h, r]);
  const cam0 = shot(frame);
  // 爆炸時把注視點與距離跟著拉開
  const cam = {...cam0, target: cam0.target.clone().setY(h * 0.5 + explode * 0.25), pos: cam0.pos.clone().multiplyScalar(1 + explode * 0.45).setY(cam0.pos.y + explode * 0.45)};
  const labels: Label3D[] = ((inp.labels ?? p.labels ?? true) ? info?.parts ?? [] : [])
    .filter((q) => !q.micro && q.explode)
    .map((q, i) => ({at: [q.explode![0] * 1, h * 0.5 + q.explode![1], q.explode![2]] as [number, number, number], text: q.label_zh ?? q.name, from: 150 + i * 6, dx: i % 2 ? -170 : 170, dy: -30, size: 26}));
  return (
    <AbsoluteFill style={{background: '#090D18'}}>
      <Stage3D frame={frame} cam={cam} env={inp.env ?? p.env ?? 'studio_dark_gold'} post={{bloom: {strength: 0.3}, ao: {radius: 0.12}, dof: false}} overlay={(o) => <Labels3D ctx={o} frame={frame} labels={labels} />}>
        <StudioLights target={[0, h * 0.5, 0]} radius={Math.max(2, r)} />
        <ShadowFloor />
        <Model id={id} lod={inp.lod ?? p.lod ?? 0} explode={explode} clips={clip ? [{name: clip, time: frame / 60}] : undefined} />
      </Stage3D>
    </AbsoluteFill>
  );
};
