import React, {useMemo} from 'react';
import {AbsoluteFill, useCurrentFrame} from 'remotion';
import {CellGrid, DataFlow, GlowDisc, Labels3D, Particles, ShadowFloor, Stage3D, StudioLights, breathe, orbit} from '../engine3d';
import {ensureFonts} from '../theme/fonts';

ensureFonts();

/**
 * 3D 引擎 2.0 自我檢查畫面（不需要任何模型檔）：後製鏈、陰影、粒子、資料流、發光格點、2D 疊加。
 * 用途：
 *   node scripts/stills.mjs 0,45,90 Engine3DProbe          → 目視檢查
 *   node scripts/verify_engine3d.mjs                        → 同一幀渲染兩次必須逐位元相同（確定性）
 */
export const Engine3DProbe: React.FC<{post?: boolean}> = ({post = true}) => {
  const frame = useCurrentFrame();
  const t = frame / 60;
  const shot = useMemo(() => breathe(orbit({from: 0, to: 180, target: [0, 0.35, 0], r: [3.4, 2.6], az: [-0.7, 0.5], el: [0.42, 0.3], fov: 30})), []);
  const cam = shot(frame);
  const paths = useMemo<[number, number, number][][]>(
    () => [
      [[-1.4, 0.06, 0.9], [-0.7, 0.06, 0.9], [-0.7, 0.06, 0.2], [0, 0.06, 0.2]],
      [[1.4, 0.06, -0.9], [0.7, 0.06, -0.9], [0.7, 0.06, -0.1], [0, 0.06, -0.1]],
    ],
    [],
  );
  const state = useMemo(() => (i: number, x: number, y: number) => 0.5 + 0.5 * Math.sin(t * 3 + x * 0.6 + y * 0.9), [t]);
  return (
    <AbsoluteFill style={{background: '#090D18'}}>
      <Stage3D
        frame={frame}
        cam={cam}
        env="studio_dark_gold"
        post={post ? {bloom: {strength: 0.5}, ao: {radius: 0.2}, dof: {aperture: 0.6}} : {bloom: false, ao: false, dof: false}}
        overlay={(o) => <Labels3D ctx={o} frame={frame} labels={[{at: [0, 0.75, 0], text: '3D 引擎 2.0', sub: 'AO・景深・Bloom・ACES', from: 10}]} />}
      >
        <StudioLights target={[0, 0.3, 0]} radius={3} />
        <ShadowFloor />
        <mesh position={[0, 0.38, 0]} castShadow receiveShadow rotation={[0, t * 0.6, 0]}>
          <torusKnotGeometry args={[0.26, 0.09, 220, 32]} />
          <meshStandardMaterial color="#D9A441" metalness={1} roughness={0.22} />
        </mesh>
        <mesh position={[-0.9, 0.2, -0.5]} castShadow receiveShadow>
          <boxGeometry args={[0.4, 0.4, 0.4]} />
          <meshStandardMaterial color="#2B3242" metalness={0.6} roughness={0.4} />
        </mesh>
        <CellGrid cols={14} rows={8} position={[0.95, 0.01, 0.75]} state={state} deps={frame} lift={1} />
        <DataFlow time={t} paths={paths} head={Math.min(1, frame / 50)} />
        <Particles time={t} count={300} box={[4, 1.6, 4]} position={[0, 0.8, 0]} />
        <GlowDisc position={[0, 0.5, -1.2]} radius={1.3} intensity={0.35} />
      </Stage3D>
    </AbsoluteFill>
  );
};
