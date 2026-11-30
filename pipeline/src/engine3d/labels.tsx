import React from 'react';
import {clamp, ease} from '../lib/anim';
import {palette as P} from '../theme/palette';
import {fontStack} from '../theme/fonts';
import type {OverlayCtx} from './Stage3D';

/**
 * 3D 上的 2D 標註（與 3D 共用攝影機投影）：細引線＋小字，不加卡片底框（見 docs/STYLE.md）。
 * 放在 <Stage3D overlay={(o) => <Labels3D ctx={o} … />}> 裡。
 */
export type Label3D = {
  /** 世界座標 */
  at: [number, number, number];
  text: string;
  sub?: string;
  /** 文字相對於標註點的位移（像素）。 */
  dx?: number;
  dy?: number;
  /** 出現／消失的幀（本幕本地影格）。 */
  from: number;
  to?: number;
  color?: string;
  size?: number;
};

export const Labels3D: React.FC<{ctx: OverlayCtx; frame: number; labels: Label3D[]}> = ({ctx, frame, labels}) => (
  <svg width={ctx.width} height={ctx.height} viewBox={`0 0 ${ctx.width} ${ctx.height}`} style={{position: 'absolute', inset: 0}}>
    {labels.map((l, i) => {
      const p = ctx.project(l.at);
      const inT = ease.out(clamp((frame - l.from) / 18));
      const outT = l.to === undefined ? 0 : ease.in(clamp((frame - l.to) / 12));
      const a = inT * (1 - outT);
      if (a <= 0.001 || !p.visible) return null;
      const dx = l.dx ?? 150;
      const dy = l.dy ?? -90;
      const col = l.color ?? P.amber;
      const size = l.size ?? 30;
      const ex = p.x + dx * inT;
      const ey = p.y + dy * inT;
      const right = dx >= 0;
      const tw = Math.max(l.text.length * size, (l.sub?.length ?? 0) * size * 0.66) + 8;
      return (
        <g key={i} opacity={a}>
          <circle cx={p.x} cy={p.y} r={5} fill={col} />
          <circle cx={p.x} cy={p.y} r={11 + 4 * (1 - inT)} fill="none" stroke={col} strokeWidth={1.5} opacity={0.5} />
          <polyline points={`${p.x},${p.y} ${ex},${ey} ${ex + (right ? tw : -tw) * inT},${ey}`} fill="none" stroke={col} strokeWidth={2} strokeLinejoin="round" />
          <text x={right ? ex + 6 : ex - 6} y={ey - 12} fontFamily={fontStack} fontSize={size} fontWeight={700} fill={P.paper} textAnchor={right ? 'start' : 'end'} style={{paintOrder: 'stroke', stroke: P.ink, strokeWidth: 6}}>
            {l.text}
          </text>
          {l.sub ? (
            <text x={right ? ex + 6 : ex - 6} y={ey + size * 0.66 + 10} fontFamily={fontStack} fontSize={size * 0.66} fill={P.mist} textAnchor={right ? 'start' : 'end'} style={{paintOrder: 'stroke', stroke: P.ink, strokeWidth: 5}}>
              {l.sub}
            </text>
          ) : null}
        </g>
      );
    })}
  </svg>
);

/** 對話氣泡：跟著角色頭頂的世界座標（文字用字幕以外的短句，例如角色的台詞重點）。 */
export const SpeechBubble: React.FC<{ctx: OverlayCtx; frame: number; at: [number, number, number]; text: string; from: number; to: number; color?: string; side?: 'left' | 'right'}> = ({ctx, frame, at, text, from, to, color = P.amber, side = 'right'}) => {
  const p = ctx.project(at);
  const a = ease.out(clamp((frame - from) / 14)) * (1 - ease.in(clamp((frame - to) / 10)));
  if (a <= 0.001 || !p.visible) return null;
  const size = 34;
  const w = text.length * size + 56;
  const h = 78;
  const x = side === 'right' ? p.x + 30 : p.x - 30 - w;
  const y = p.y - h - 34;
  const sc = 0.86 + 0.14 * a;
  return (
    <div style={{position: 'absolute', left: x, top: y, width: w, height: h, opacity: a, transform: `scale(${sc})`, transformOrigin: side === 'right' ? '0% 100%' : '100% 100%'}}>
      <svg width={w} height={h + 30} style={{position: 'absolute', left: 0, top: 0, overflow: 'visible'}}>
        <path
          d={`M18,0 H${w - 18} a18,18 0 0 1 18,18 V${h - 18} a18,18 0 0 1 -18,18 H${side === 'right' ? 64 : w - 30} L${side === 'right' ? 14 : w - 14},${h + 26} L${side === 'right' ? 30 : w - 64},${h} H18 a18,18 0 0 1 -18,-18 V18 a18,18 0 0 1 18,-18 Z`}
          fill={P.night}
          stroke={color}
          strokeWidth={2.5}
          opacity={0.96}
        />
      </svg>
      <div style={{position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', fontFamily: fontStack, fontSize: size, fontWeight: 700, color: P.paper, whiteSpace: 'nowrap'}}>{text}</div>
    </div>
  );
};
