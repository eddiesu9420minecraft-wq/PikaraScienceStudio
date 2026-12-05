import React from 'react';
import {AbsoluteFill} from 'remotion';
import {clamp, ease, lerp, progress} from '../../lib/anim';
import {palette as P} from '../../theme/palette';
import {fontStack} from '../../theme/fonts';
import {AMBER, ICE, TEAL, on} from './shared';
import {MONO, useStyle} from '../../engine3d';

/**
 * 阿姆達爾定律（2D 圖表）：程式有 10% 無法平行時，核心再多，整體最多只能快 10 倍。
 *   加速 = 1 / (0.1 + 0.9 / N)
 * 每一列是「用 N 個核心執行同一個程式需要的時間」：琥珀色是只能循序的 10%（長度不變），冰藍色是可以平行的 90%（除以 N）。
 */
const ROWS: {n: number | null; label: string}[] = [
  {n: 1, label: '1 個核心'},
  {n: 2, label: '2 個核心'},
  {n: 4, label: '4 個核心'},
  {n: 16, label: '16 個核心'},
  {n: 1024, label: '1,024 個核心'},
  {n: null, label: '無限多個核心'},
];
const SERIAL = 0.1;
const speedup = (n: number | null) => 1 / (SERIAL + (n === null ? 0 : (1 - SERIAL) / n));

export const AmdahlChart: React.FC<{frame: number; at: {amdahl: number; ten: number; more: number; tenx: number; bottleneck: number}; end: number}> = ({frame, at, end}) => {
  const tech = useStyle().ui === 'tech';
  const show = clamp((frame - (at.amdahl - 34)) / 22);
  if (show <= 0) return null;
  const X0 = 520;
  const W = 1000;
  const Y0 = 318;
  const RH = 84;
  // 各列出現的時間：第 1 列在「百分之十」，之後的列平均分布到「十倍」
  const rowAt = (i: number) => (i === 0 ? at.ten - 30 : lerp(at.ten + 60, at.tenx - 50, (i - 1) / (ROWS.length - 2)));
  const hi = on(frame, at.tenx, 24, 4);
  const bn = on(frame, at.bottleneck, 24, 4);
  return (
    <AbsoluteFill style={{background: `radial-gradient(ellipse 90% 80% at 50% 45%, ${P.night} 0%, ${P.ink} 75%)`, opacity: show, fontFamily: fontStack}}>
      <div style={{position: 'absolute', left: 150, top: 96, opacity: on(frame, at.amdahl, 24, 10)}}>
        <div style={{fontSize: tech ? 56 : 70, fontWeight: tech ? 600 : 800, color: P.paper, letterSpacing: '0.04em'}}>阿姆達爾定律</div>
        <div style={{fontSize: tech ? 22 : 30, color: P.mist, marginTop: 8, letterSpacing: '0.18em', fontFamily: tech ? MONO : undefined}}>{tech ? "AMDAHL'S LAW · S = 1 / ((1 − p) + p / N)" : "Amdahl's Law"}</div>
        <div style={{height: 5, width: 420 * on(frame, at.amdahl, 30, 0), background: AMBER, marginTop: 16, borderRadius: 3}} />
      </div>
      {/* 圖例 */}
      <div style={{position: 'absolute', left: X0, top: Y0 - 74, display: 'flex', gap: 44, fontSize: 28, color: P.paper, opacity: on(frame, at.ten - 30, 20, 0)}}>
        <span><span style={{display: 'inline-block', width: 22, height: 22, background: AMBER, borderRadius: 4, marginRight: 12, verticalAlign: -3}} />只能一步一步來（10%）</span>
        <span><span style={{display: 'inline-block', width: 22, height: 22, background: ICE, borderRadius: 4, marginRight: 12, verticalAlign: -3}} />可以平行（90%）</span>
      </div>
      {ROWS.map((r, i) => {
        const t0 = rowAt(i);
        const k = ease.out(progress(frame, t0, t0 + 26));
        if (k <= 0) return null;
        // 平行部分由「1 個核心的長度」縮短到「N 個核心的長度」
        const shrink = ease.inOut(progress(frame, t0 + 10, t0 + 46));
        const par = lerp(W * (1 - SERIAL), r.n === null ? 0 : (W * (1 - SERIAL)) / r.n, i === 0 ? 1 : shrink);
        const sp = speedup(r.n);
        const y = Y0 + i * RH;
        const last = r.n === null;
        return (
          <div key={i} style={{position: 'absolute', left: 0, top: y, width: 1920, height: RH, opacity: k, transform: `translateX(${(1 - k) * -30}px)`}}>
            <div style={{position: 'absolute', left: 150, width: X0 - 180, top: 10, textAlign: 'right', fontSize: tech ? 28 : 32, fontWeight: tech ? 400 : 600, color: last ? AMBER : P.paper, fontVariantNumeric: 'tabular-nums'}}>{r.label}</div>
            <div style={{position: 'absolute', left: X0, top: 8, height: tech ? 30 : 44, width: W * SERIAL, background: AMBER, borderRadius: tech ? 0 : '6px 0 0 6px', boxShadow: bn > 0 ? `0 0 ${30 * bn}px ${AMBER}` : undefined}} />
            <div style={{position: 'absolute', left: X0 + W * SERIAL, top: 8, height: tech ? 30 : 44, width: Math.max(0, par), background: tech ? '#3F8FC8' : ICE, borderRadius: tech ? 0 : '0 6px 6px 0', opacity: 0.92}} />
            <div style={{position: 'absolute', left: X0 + W * SERIAL + Math.max(0, par) + 26, top: 6, fontSize: tech ? 30 : 38, fontWeight: tech ? 400 : 800, fontFamily: tech ? MONO : undefined, color: last ? AMBER : TEAL, fontVariantNumeric: 'tabular-nums', opacity: clamp((frame - t0 - 30) / 14)}}>
              {tech ? `${sp >= 9.995 ? '10.0' : sp.toFixed(1)}×` : `快 ${sp >= 9.995 ? '10' : sp.toFixed(1)} 倍`}
            </div>
          </div>
        );
      })}
      {/* 上限：10 倍 */}
      {hi > 0 ? (
        <div style={{position: 'absolute', right: 130, top: 110, textAlign: 'right', opacity: hi, transform: `scale(${0.9 + 0.1 * hi})`, transformOrigin: '100% 0%'}}>
          <div style={{fontSize: 34, color: P.mist, letterSpacing: '0.1em'}}>核心再多，最多只能快</div>
          <div style={{fontSize: tech ? 128 : 150, fontWeight: tech ? 300 : 800, fontFamily: tech ? MONO : undefined, color: AMBER, lineHeight: 1.05, textShadow: tech ? 'none' : `0 0 50px ${AMBER}66`}}>{tech ? '10×' : '10 倍'}</div>
        </div>
      ) : null}
      {/* 瓶頸：指向不會縮短的那一段 */}
      {bn > 0 ? (
        <svg width={1920} height={1080} style={{position: 'absolute', inset: 0, opacity: bn}}>
          <rect x={X0 - 8} y={Y0 - 6} width={W * SERIAL + 16} height={ROWS.length * RH - 12} rx={10} fill="none" stroke={AMBER} strokeWidth={3} strokeDasharray="12 8" />
          <polyline points={`${X0 + W * SERIAL * 0.5},${Y0 + ROWS.length * RH + 4} ${X0 + W * SERIAL * 0.5},${Y0 + ROWS.length * RH + 34} ${X0 + 150},${Y0 + ROWS.length * RH + 34}`} fill="none" stroke={AMBER} strokeWidth={3} />
          <text x={X0 + 164} y={Y0 + ROWS.length * RH + 46} fontFamily={fontStack} fontSize={34} fontWeight={700} fill={P.paper}>
            瓶頸：這一段不會變短
          </text>
        </svg>
      ) : null}
      <AbsoluteFill style={{background: P.ink, opacity: clamp((frame - (end - 14)) / 14), pointerEvents: 'none'}} />
    </AbsoluteFill>
  );
};
