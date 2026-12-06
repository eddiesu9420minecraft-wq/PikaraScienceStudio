import React, {useLayoutEffect, useMemo} from 'react';
import * as THREE from 'three';
import {clamp} from '../../lib/anim';
import {CellGrid} from '../../engine3d';
import {AMBER, ICE, TEAL} from './shared';

/**
 * 晶粒佈局示意圖（3D，貼在晶粒表面上方）。比例與區塊是示意，不代表特定產品。
 * 佔地：x ∈ [-w/2, w/2]、z ∈ [-d/2, d/2]，厚度很薄；用 scale 控制出現。
 */
const Plate: React.FC<{x: number; z: number; w: number; d: number; h?: number; color: string; glow: number; base?: string}> = ({x, z, w, d, h = 0.012, color, glow, base = '#16223A'}) => (
  <mesh position={[x, h / 2, z]} castShadow receiveShadow>
    <boxGeometry args={[w, h, d]} />
    <meshStandardMaterial color={base} emissive={color} emissiveIntensity={glow} roughness={0.4} metalness={0.5} />
  </mesh>
);

/** 細格線貼圖（核心內部的單元感）：畫一次，所有核心共用。 */
const useGridTexture = (cells: number, line: string, bg: string) =>
  useMemo(() => {
    const c = document.createElement('canvas');
    c.width = c.height = 256;
    const g = c.getContext('2d')!;
    g.fillStyle = bg;
    g.fillRect(0, 0, 256, 256);
    g.strokeStyle = line;
    g.lineWidth = 2;
    const s = 256 / cells;
    for (let i = 0; i <= cells; i++) {
      g.beginPath();
      g.moveTo(i * s, 0);
      g.lineTo(i * s, 256);
      g.moveTo(0, i * s);
      g.lineTo(256, i * s);
      g.stroke();
    }
    // 幾個較亮的功能區塊
    g.fillStyle = line;
    g.globalAlpha = 0.35;
    g.fillRect(s * 1, s * 1, s * 3, s * 2);
    g.fillRect(s * 5, s * 4, s * 2, s * 3);
    g.fillRect(s * 1, s * 5, s * 2, s * 2);
    const t = new THREE.CanvasTexture(c);
    t.colorSpace = THREE.SRGBColorSpace;
    t.anisotropy = 8;
    return t;
  }, [cells, line, bg]);

/** CPU：少數幾個又大又複雜的核心＋一大片快取。cores：0–1 核心亮起；cache：0–1 快取亮起。 */
export const CpuFloorplan: React.FC<{w: number; d: number; frame: number; cores: number; cache: number; show: number; position?: [number, number, number]}> = ({w, d, frame, cores, cache, show, position = [0, 0, 0]}) => {
  const tex = useGridTexture(8, '#FFC766', '#2A1F0C');
  useLayoutEffect(() => () => tex.dispose(), [tex]);
  if (show <= 0.002) return null;
  // 佈局（以 z 為長邊）：上方 62% 是 2×4 個核心，中間 26% 是快取，底部 12% 是其他電路
  const coreD = d * 0.6;
  const cw = (w * 0.94) / 2;
  const cd = (coreD * 0.96) / 4;
  const z0 = -d / 2 + d * 0.02;
  const items = [];
  for (let r = 0; r < 4; r++) {
    for (let c = 0; c < 2; c++) {
      const i = r * 2 + c;
      const k = clamp(cores * 9 - i); // 依序亮起
      const pulse = 0.5 + 0.5 * Math.sin(frame / 14 + i * 0.9);
      items.push(
        <mesh key={i} position={[(c - 0.5) * cw * 1.03, 0.01, z0 + (r + 0.5) * cd * 1.03]} castShadow>
          <boxGeometry args={[cw * 0.94, 0.02, cd * 0.92]} />
          <meshStandardMaterial map={tex} emissiveMap={tex} emissive={'#FFFFFF'} emissiveIntensity={0.2 + k * (0.7 + 0.35 * pulse)} roughness={0.45} metalness={0.3} />
        </mesh>,
      );
    }
  }
  const cz = z0 + coreD + d * 0.13;
  return (
    <group position={position} scale={[1, Math.max(0.001, show), 1]}>
      <Plate x={0} z={0} w={w} d={d} h={0.004} color={AMBER} glow={0.05} base="#0E1524" />
      {items}
      {/* 快取：一大片規則的儲存陣列 */}
      <CellGrid cols={22} rows={9} cell={(w * 0.94) / 22 - 0.004} gap={0.004} height={0.012} position={[0, 0.008, cz]} state={(i, x, y) => 0.12 + cache * (0.5 + 0.4 * Math.sin(frame / 9 + x * 0.7 + y * 1.1))} deps={frame} off="#15233F" on={ICE} gain={1.9} />
      <Plate x={0} z={d / 2 - d * 0.05} w={w * 0.94} d={d * 0.07} color={TEAL} glow={0.25} />
    </group>
  );
};

/** GPU：大量又小又簡單的核心。wave：0–1 一波一波亮起。 */
export const GpuFloorplan: React.FC<{size: number; frame: number; wave: number; show: number; position?: [number, number, number]; cols?: number}> = ({size, frame, wave, show, position = [0, 0, 0], cols = 44}) => {
  if (show <= 0.002) return null;
  const pitch = (size * 0.96) / cols;
  const c = (cols - 1) / 2;
  return (
    <group position={position} scale={[1, Math.max(0.001, show), 1]}>
      <Plate x={0} z={0} w={size} d={size} h={0.004} color={TEAL} glow={0.05} base="#0E1524" />
      <CellGrid
        cols={cols}
        rows={cols}
        cell={pitch * 0.74}
        gap={pitch * 0.26}
        height={0.012}
        position={[0, 0.008, 0]}
        deps={frame}
        off="#12203A"
        on={TEAL}
        gain={1.9}
        state={(i, x, y) => {
          const dist = Math.hypot(x - c, y - c) / c;
          const ring = Math.exp(-Math.pow((dist - ((frame / 38) % 1.6)) / 0.16, 2));
          return 0.1 + wave * (0.3 + 0.7 * ring);
        }}
      />
    </group>
  );
};
