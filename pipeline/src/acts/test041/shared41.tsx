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

/**
 * test041：v0.4 美術方向測試（documentary）。60 秒的開場：
 *   s01 兩千倍的差距：GPU 晶粒微距 → 拉出整張卡 → 橫移到 CPU → 兩者並列，CPU 發出指揮訊號
 *   s02 CPU 不是在堆核心：頂蓋升起、推進晶粒佈局（示意），標註核心、快取、分支預測；GPU 以硬體角色吐槽一句
 *   s03 一個想，一個算：一道指令廣播到上萬個核心 → 拉遠到主機板，CPU 與 GPU 各就各位
 */
export const GS = 3.4; // 顯示卡縮放
export const GY = 1.0;
export const GX = 0;
export const CX = 5.2; // CPU 位置
export const CS = 2.0;
export const CY = 1.0;
export const gDieTop = GY + GS * 0.0277;
export const gDie: [number, number, number] = [GX - GS * 0.002, gDieTop + 0.004, -GS * 0.016];

export const HudTag: React.FC<{frame: number; at: number; until?: number; x: number; y: number; kicker: string; text: string; color?: string}> = ({frame, at, until, x, y, kicker, text, color = AMBER}) => {
  const k = on(frame, at, 18, 4) * (until === undefined ? 1 : 1 - clamp((frame - until) / 12));
  if (k <= 0.001) return null;
  return (
    <div style={{position: 'absolute', left: x, top: y, opacity: k, transform: `translateX(${(1 - k) * -14}px)`, fontFamily: fontStack, borderLeft: `2px solid ${color}`, padding: '4px 14px', background: 'rgba(5,9,16,0.5)'}}>
      <div style={{fontFamily: MONO, fontSize: 18, letterSpacing: '0.16em', color}}>{kicker}</div>
      <div style={{fontSize: 30, fontWeight: 500, color: P.paper, marginTop: 4}}>{text}</div>
    </div>
  );
};

