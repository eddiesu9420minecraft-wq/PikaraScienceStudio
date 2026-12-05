import React, {useMemo} from 'react';
import * as THREE from 'three';
import {AbsoluteFill} from 'remotion';
import type {ActComponent} from '../types';
import {clamp, ease, lerp, progress} from '../../lib/anim';
import {palette as P} from '../../theme/palette';
import {fontStack} from '../../theme/fonts';
import {Vignette} from '../../components/Vignette';
import {CellGrid, DataFlow, GlowDisc, Labels3D, MONO, Model, Particles, ShadowFloor, Stage3D, StudioLights, breathe, dolly, keys, manhattan, orbit, sequence, v3, type OverlayCtx} from '../../engine3d';
import {A, AMBER, Block, FadeEdges, ICE, Schematic, TEAL, Term, VIOLET, between, on} from './shared';

/**
 * 第 3 幕：CPU 的本事——分支預測、亂序執行、緊鄰的快取，全都為了讓「一件事」盡快做完（低延遲）。
 * 開頭從真實的 CPU 晶粒推進去，接到核心內部的示意世界（指令沿著軌道前進）。
 */
const W0 = v3(0, -40, 0); // 示意世界的原點（與開頭的 CPU 模型分開，硬切時不會互相看到）
const w = (x: number, y: number, z: number): [number, number, number] => [W0.x + x, W0.y + y, W0.z + z];
const wv = (x: number, y: number, z: number) => v3(W0.x + x, W0.y + y, W0.z + z);

// 主軌道：直線到岔路口（x = 1），之後走上方岔路（預測的那一條）
const FORK_X = 1;
const route = (() => {
  const p = new THREE.CurvePath<THREE.Vector3>();
  p.add(new THREE.LineCurve3(v3(-5, 0, 0), v3(FORK_X, 0, 0)));
  p.add(new THREE.CatmullRomCurve3([v3(FORK_X, 0, 0), v3(FORK_X + 0.5, 0, -0.12), v3(FORK_X + 1.0, 0, -0.5), v3(FORK_X + 1.5, 0, -0.62)], false, 'centripetal'));
  p.add(new THREE.LineCurve3(v3(FORK_X + 1.5, 0, -0.62), v3(7, 0, -0.62)));
  return p;
})();
const ROUTE_LEN = route.getLength();
const lower = (() => {
  const p = new THREE.CurvePath<THREE.Vector3>();
  p.add(new THREE.CatmullRomCurve3([v3(FORK_X, 0, 0), v3(FORK_X + 0.5, 0, 0.12), v3(FORK_X + 1.0, 0, 0.5), v3(FORK_X + 1.5, 0, 0.62)], false, 'centripetal'));
  p.add(new THREE.LineCurve3(v3(FORK_X + 1.5, 0, 0.62), v3(7, 0, 0.62)));
  return p;
})();
const N_BLOCKS = 15;
const SPACING = ROUTE_LEN / N_BLOCKS;
// v0.4：資訊色只用琥珀與冰藍；等待中的指令用低飽和的灰紫
const KIND_COLORS = [AMBER, ICE, AMBER, ICE, AMBER, ICE, VIOLET];

const Rail: React.FC<{curve: THREE.Curve<THREE.Vector3>; glow: number; color?: string}> = ({curve, glow, color = AMBER}) => {
  const geo = useMemo(() => new THREE.TubeGeometry(curve, 120, 0.018, 8, false), [curve]);
  return (
    <>
      {[-0.11, 0.11].map((off) => (
        <mesh key={off} geometry={geo} position={[0, 0.005, off]}>
          <meshStandardMaterial color="#27324A" emissive={color} emissiveIntensity={glow} roughness={0.35} metalness={0.8} />
        </mesh>
      ))}
    </>
  );
};

const hop = (a: THREE.Vector3, b: THREE.Vector3, t: number, h = 0.45) => {
  const k = ease.inOut(clamp(t));
  return a.clone().lerp(b, k).setY(lerp(a.y, b.y, k) + Math.sin(Math.PI * k) * h);
};

export const S03: ActComponent = ({frame, anchors: a, durationInFrames: D}) => {
  const f = {
    adapt: A(a, 'adapt'), branch: A(a, 'branch'), depend: A(a, 'depend'), predict: A(a, 'predict'), bp: A(a, 'bp'), hit: A(a, 'hit'),
    ahead: A(a, 'ahead'), shuffle: A(a, 'shuffle'), ooo: A(a, 'ooo'), cache: A(a, 'cache'), grab: A(a, 'grab'), goal: A(a, 'goal'), one: A(a, 'one'), latency: A(a, 'latency'),
  };
  const t = frame / 60;
  const CUT = Math.max(40, f.adapt + 18); // 從 CPU 模型硬切到示意世界

  // 指令流的累計位移：在岔路口等結果時幾乎停住（depend → predict），預測之後恢復全速
  const travel = useMemo(() => {
    const arr = new Float32Array(D + 2);
    let s = 0;
    for (let i = 0; i <= D; i++) {
      const stall = between(i, f.depend - 4, f.predict + 2, 16);
      arr[i] = s;
      s += (1.55 / 60) * (1 - 0.94 * stall);
    }
    return arr;
  }, [a, D]);
  const base = travel[Math.min(D, Math.max(0, Math.round(frame)))];

  const shot = useMemo(
    () =>
      breathe(
        sequence([
          // 從晶粒上方直直推進去
          {at: 0, shot: dolly({from: 0, to: CUT, from3: [0.5, 2.3, 1.6], to3: [0.0, 0.42, 0.06], target: [0, 0.3, 0], fov: [30, 22], ease: ease.in})},
          // 示意世界：沿著軌道前進，看指令一條接一條
          {at: CUT, cut: true, shot: keys([
            {f: CUT, pos: wv(-4.2, 0.55, 1.5), target: wv(-2.6, 0.1, 0), fov: 34},
            {f: f.branch, pos: wv(-1.6, 0.85, 1.9), target: wv(0.4, 0.05, -0.1), fov: 32},
            {f: f.depend + 20, pos: wv(-0.1, 0.8, 1.7), target: wv(FORK_X + 0.1, 0.05, 0), fov: 30},
          ])},
          // 岔路口特寫：預測箭頭
          {at: f.predict - 20, blend: 46, shot: orbit({from: f.predict - 20, to: f.ahead, target: wv(FORK_X + 0.5, 0.12, -0.1), r: [2.0, 2.5], az: [0.5, -0.25], el: [0.55, 0.42], fov: 30})},
          // 亂序執行區
          {at: f.ahead - 46, blend: 60, shot: orbit({from: f.ahead - 46, to: f.cache, target: wv(3.3, 0.1, 2.1), r: [4.3, 3.8], az: [0.5, -0.12], el: [0.86, 0.76], fov: 30})},
          // 快取架
          {at: f.cache - 40, blend: 60, shot: orbit({from: f.cache - 40, to: f.goal, target: wv(-1.2, 0.4, -1.0), r: [4.4, 3.8], az: [0.7, 0.22], el: [0.34, 0.28], fov: 30})},
          // 全景
          {at: f.goal - 30, blend: 70, shot: orbit({from: f.goal - 30, to: D, target: wv(0.8, 0, 0.5), r: [6.2, 7.2], az: [0.28, 0.5], el: [0.6, 0.66], fov: 30})},
        ]),
        0.002,
        3,
      ),
    [a, D],
  );
  const cam = shot(frame);
  const inWorld = frame >= CUT;

  // ---- 指令方塊 ----
  const blocks = [];
  if (inWorld) {
    for (let i = 0; i < N_BLOCKS; i++) {
      const s = (((base - i * SPACING) % ROUTE_LEN) + ROUTE_LEN) % ROUTE_LEN;
      const u = s / ROUTE_LEN;
      const p = route.getPointAt(u);
      const edge = Math.min(1, u * 14, (1 - u) * 14);
      blocks.push(<Block key={i} position={w(p.x, 0.1, p.z)} color={KIND_COLORS[i % KIND_COLORS.length]} glow={0.45} scale={Math.max(0.001, edge)} size={[0.26, 0.12, 0.17]} />);
    }
  }
  // 「上一步的結果」：比指令晚到岔路口（在 hit 才抵達）
  const resX = lerp(-1.8, FORK_X, ease.inOut(progress(frame, f.depend - 20, f.hit)));
  const hitPulse = clamp(1 - (frame - f.hit) / 30) * (frame >= f.hit ? 1 : 0);
  const forkGlow = on(frame, f.branch, 24);
  const predicted = on(frame, f.predict, 20, 2);

  // ---- 亂序執行：5 條指令，2 號在等資料 ----
  const Q = (k: number) => wv(2.3 + k * 0.5, 0.1, 3.0);
  const E = (j: number) => wv(2.7 + j * 0.62, 0.1, 2.15);
  const R = (k: number) => wv(2.3 + k * 0.5, 0.1, 1.3);
  const t0 = f.ahead - 44;
  const g = f.shuffle - f.ahead; // ahead → shuffle 的長度
  const o1 = f.ooo;
  // 每條指令的行程：[進入執行槽的時間, 用哪個槽, 提交（回到原順序）的時間]
  const plan: [number, number, number][] = [
    [f.ahead - 14, 0, o1 - 6], // 1：照順序先做
    [f.shuffle + Math.round(g * 0.25), 0, o1 + 8], // 2：資料晚到，等到 1 離開才做
    [f.ahead + 2, 1, o1 + 22], // 3：提前做
    [f.ahead + 14, 2, o1 + 36], // 4：提前做
    [f.shuffle + Math.round(g * 0.55), 1, o1 + 50], // 5
  ];
  const ooo = plan.map(([tin, slot, tout], k) => {
    const appear = clamp((frame - t0 - k * 5) / 14);
    let p = Q(k);
    let glow = 0.5;
    if (frame >= tin) {
      p = hop(Q(k), E(slot), (frame - tin) / 20);
      glow = 0.5 + 1.6 * clamp((frame - tin - 16) / 12);
    }
    if (frame >= tout) {
      p = hop(E(slot), R(k), (frame - tout) / 22, 0.3);
      glow = 1.2;
    }
    const waiting = k === 1 && frame < plan[1][0];
    return {p, glow, appear, waiting, k};
  });
  const dataOrb = hop(wv(5.2, 0.9, 3.9), Q(1).clone().setY(0.32), (frame - (f.ahead - 10)) / Math.max(1, plan[1][0] - 6 - (f.ahead - 10)), 0.2);

  // ---- 快取 ----
  const shelfState = useMemo(() => (i: number, x: number, y: number) => 0.3 + 0.28 * Math.sin(t * 1.7 + x * 0.9 + y * 1.3) + (frame > f.grab - 6 && frame < f.grab + 26 && x === 9 && y === 3 ? 0.8 : 0), [frame, a]);
  const grabT = (frame - f.grab + 4) / 16;
  const grabPos = hop(wv(-1.46, 0.62, -1.45), wv(-0.6, 0.2, 0), grabT, 0.25);
  const nearPath = useMemo(() => [manhattan([w(-1.4, 0.03, -1.35), w(-1.4, 0.03, -0.5), w(-0.6, 0.03, -0.5), w(-0.6, 0.03, -0.12)])], []);
  const farPath = useMemo(() => [manhattan([w(-6.5, 0.03, -5.2), w(-6.5, 0.03, -2.6), w(-3.4, 0.03, -2.6), w(-3.4, 0.03, -0.5), w(-0.9, 0.03, -0.5)])], []);

  // ---- 收尾：一件事從頭跑到尾 ----
  const runU = ease.inOut(progress(frame, f.one - 10, f.latency - 4));
  const runP = route.getPointAt(clamp(0.06 + runU * 0.9));
  const timer = progress(frame, f.one - 10, f.latency - 4);

  const overlay = (o: OverlayCtx) => (
    <>
      <Labels3D
        ctx={o}
        frame={frame}
        labels={[
          {at: w(-0.6, 0.75, 0), text: '核心', from: CUT + 30, to: f.predict - 30, dx: -120, dy: -90, size: 30},
          {at: w(FORK_X + 0.2, 0.55, 0), text: '如果…就…否則…', sub: '條件分支', from: f.branch - 4, to: f.predict - 6, dx: 150, dy: -110, color: ICE, size: 30},
          {at: w(resX, 0.72, 0), text: '上一步的結果', sub: '還在算', from: f.depend - 6, to: f.hit - 4, dx: -150, dy: -80, color: VIOLET, size: 28},
          {at: w(2.8, 0.45, 3.0), text: '等待資料', from: f.ahead - 16, to: plan[1][0] - 10, dx: -170, dy: -70, color: VIOLET, size: 28},
          {at: w(3.3, 0.5, 1.3), text: '依原順序交出結果', from: o1 + 4, to: f.cache - 30, dx: 190, dy: -80, color: TEAL, size: 28},
          {at: w(-1.4, 1.15, -1.5), text: '快取', sub: '就在核心旁邊', from: f.cache - 6, to: f.goal - 20, dx: -150, dy: -70, size: 34},
          {at: w(-6.4, 0.5, -5.2), text: '記憶體', sub: '遠得多', from: f.cache + 30, to: f.goal - 20, dx: 150, dy: -70, color: ICE, size: 30},
        ]}
      />
      {/* 亂序執行區的編號 */}
      {ooo.map((b) => {
        const s = o.project(b.p.clone().setY(b.p.y + 0.2));
        const show = b.appear * between(frame, t0, f.cache - 20, 14);
        return show > 0.01 && s.visible ? (
          <div key={b.k} style={{position: 'absolute', left: s.x - 22, top: s.y - 44, width: 44, textAlign: 'center', fontFamily: fontStack, fontSize: 34, fontWeight: 800, color: b.waiting ? VIOLET : P.paper, opacity: show, textShadow: '0 2px 12px rgba(0,0,0,0.9)'}}>{b.k + 1}</div>
        ) : null;
      })}
      {/* 猜對了 */}
      {(() => {
        const s = o.project(w(FORK_X + 0.2, 0.7, -0.2));
        const k = on(frame, f.hit, 18, 2) * (1 - clamp((frame - f.hit - 70) / 16));
        return k > 0.01 ? (
          <div style={{position: 'absolute', left: 1120, top: 430, opacity: k, fontFamily: fontStack, fontSize: 30, fontWeight: 500, color: P.paper, whiteSpace: 'nowrap', borderLeft: `3px solid ${TEAL}`, padding: '4px 14px', background: 'rgba(5,9,16,0.55)'}}><span style={{fontFamily: MONO, color: TEAL, fontSize: 20, letterSpacing: '0.12em', marginRight: 12}}>HIT</span>猜對了，不用停</div>
        ) : null;
      })()}
    </>
  );

  return (
    <AbsoluteFill style={{background: P.ink}}>
      <Stage3D
        frame={frame}
        cam={cam}
        envIntensity={inWorld ? 0.7 : 1.2}
        exposure={1.12}
        post={{bloom: {strength: 0.5 + 0.15 * hitPulse, threshold: 1.0, radius: 0.6}, ao: {radius: 0.1}, dof: {aperture: inWorld ? 0.22 : 0.5}}}
        overlay={overlay}
      >
        {/* A：真實的 CPU（頂蓋已移開），鏡頭推進晶粒 */}
        {!inWorld ? (
          <>
            <StudioLights target={[0, 0.2, 0]} radius={2.5} />
            <ShadowFloor />
            <Model id="cpu" scale={2.2} explode={1} explodeScale={0.0} parts={{ihs: {visible: false}, tim: {visible: false}, die: {glow: {color: AMBER, intensity: 0.5 * clamp(frame / 30)}}}} />
          </>
        ) : null}
        {/* B：核心內部（示意） */}
        {inWorld ? (
          <>
            <StudioLights target={w(0.5, 0, 0.5)} radius={7} keyIntensity={1.5} rim={2.2} fill={0.35} keyColor="#D6E4FF" rimColor={AMBER} />
            <ShadowFloor y={W0.y - 0.04} color="#080C16" />
            <mesh position={w(1, -0.025, 0.6)} receiveShadow>
              <boxGeometry args={[14, 0.04, 9]} />
              <meshStandardMaterial color="#0D1524" roughness={0.38} metalness={0.65} />
            </mesh>
            <group position={[W0.x, W0.y, W0.z]}>
              <Rail curve={route} glow={0.35 + 0.5 * predicted} />
              <Rail curve={lower} glow={0.08 + 0.3 * forkGlow * (1 - predicted)} color={ICE} />
              {/* 核心閘門 */}
              <mesh position={[-0.6, 0.3, 0]} rotation={[0, Math.PI / 2, 0]} castShadow>
                <torusGeometry args={[0.34, 0.035, 12, 48]} />
                <meshStandardMaterial color="#2B3550" emissive={AMBER} emissiveIntensity={1.3 + 0.4 * Math.sin(t * 4)} roughness={0.3} metalness={0.8} />
              </mesh>
              {/* 岔路口的判斷節點 */}
              <mesh position={[FORK_X, 0.34, 0]} rotation={[0, t * 0.8, 0]} scale={0.6 + 0.4 * forkGlow} castShadow>
                <octahedronGeometry args={[0.12, 0]} />
                <meshStandardMaterial color={ICE} emissive={ICE} emissiveIntensity={0.6 + 1.6 * forkGlow + 1.0 * hitPulse} roughness={0.2} metalness={0.4} />
              </mesh>
              {/* 預測箭頭：指向上方岔路 */}
              <group position={[FORK_X + 0.55, 0.34, -0.16]} rotation={[0, lerp(-0.9, 0.42, predicted), 0]} scale={predicted}>
                <mesh rotation={[0, 0, -Math.PI / 2]}>
                  <coneGeometry args={[0.1, 0.26, 4]} />
                  <meshStandardMaterial color={AMBER} emissive={AMBER} emissiveIntensity={2.6} roughness={0.3} />
                </mesh>
                <mesh position={[-0.2, 0, 0]}>
                  <boxGeometry args={[0.24, 0.05, 0.05]} />
                  <meshStandardMaterial color={AMBER} emissive={AMBER} emissiveIntensity={2.6} roughness={0.3} />
                </mesh>
              </group>
              {/* 上一步的結果（晚到） */}
              <mesh position={[resX, 0.5, 0]} scale={between(frame, f.depend - 20, f.hit + 4, 10)}>
                <sphereGeometry args={[0.07, 20, 16]} />
                <meshStandardMaterial color={VIOLET} emissive={VIOLET} emissiveIntensity={2.2} roughness={0.3} />
              </mesh>
            </group>
            {blocks}
            <GlowDisc position={w(FORK_X, 0.02, 0)} rotation={[-Math.PI / 2, 0, 0]} radius={0.5 + 1.4 * (1 - hitPulse)} color={TEAL} intensity={0.45 * hitPulse} />
            {/* 亂序執行區 */}
            {frame > t0 - 10 ? (
              <>
                {[0, 1, 2].map((j) => (
                  <mesh key={j} position={[E(j).x, W0.y + 0.012, E(j).z]} receiveShadow>
                    <boxGeometry args={[0.44, 0.024, 0.34]} />
                    <meshStandardMaterial color="#1A2540" emissive={AMBER} emissiveIntensity={0.06} roughness={0.4} metalness={0.6} />
                  </mesh>
                ))}
                {ooo.map((b) => (
                  <Block key={b.k} position={b.p} color={b.waiting ? VIOLET : b.k % 2 ? ICE : AMBER} glow={b.waiting ? 0.25 : b.glow} scale={Math.max(0.001, b.appear)} size={[0.3, 0.14, 0.2]} />
                ))}
                <mesh position={[dataOrb.x, dataOrb.y, dataOrb.z]} scale={between(frame, f.ahead - 10, plan[1][0] - 4, 8)}>
                  <sphereGeometry args={[0.06, 16, 12]} />
                  <meshStandardMaterial color={VIOLET} emissive={VIOLET} emissiveIntensity={2.4} />
                </mesh>
              </>
            ) : null}
            {/* 快取架（就在核心旁邊）與遠處的記憶體 */}
            <CellGrid cols={20} rows={7} cell={0.09} gap={0.03} height={0.07} position={w(-1.4, 0.62, -1.5)} rotation={[Math.PI / 2, 0, 0]} state={shelfState} deps={frame} off="#1B2740" on={AMBER} gain={3.2} />
            <mesh position={w(-1.4, 0.62, -1.56)} castShadow receiveShadow>
              <boxGeometry args={[2.56, 1.0, 0.05]} />
              <meshStandardMaterial color="#101827" roughness={0.45} metalness={0.7} />
            </mesh>
            <DataFlow time={t} paths={nearPath} color={AMBER} speed={1.5} packets={3} head={on(frame, f.cache, 26)} opacity={on(frame, f.cache - 10, 20)} width={0.007} />
            <DataFlow time={t} paths={farPath} color={ICE} speed={0.16} packets={1} head={on(frame, f.cache + 20, 60)} opacity={0.75 * on(frame, f.cache + 10, 20)} width={0.006} />
            <mesh position={w(-6.5, 0.4, -5.2)} castShadow>
              <boxGeometry args={[1.6, 0.8, 0.5]} />
              <meshStandardMaterial color="#141D32" emissive={ICE} emissiveIntensity={0.25} roughness={0.4} metalness={0.6} />
            </mesh>
            <Block position={grabPos} color={AMBER} glow={2.2} scale={grabT > 0 && grabT < 1.4 ? 1 - clamp((grabT - 1) / 0.4) : 0} size={[0.16, 0.12, 0.16]} />
            {/* 收尾：一件事 */}
            <Block position={w(runP.x, 0.26, runP.z)} color="#FFFFFF" glow={3} scale={between(frame, f.one - 14, f.latency + 30, 10) * 1.25} size={[0.3, 0.16, 0.2]} />
            <Particles time={t} count={220} mode="dust" box={[10, 2.2, 8]} position={w(1, 1.1, 0.5)} color={AMBER} color2={ICE} size={0.013} opacity={0.55} gain={1.3} />
          </>
        ) : null}
      </Stage3D>
      <Vignette strength={0.5} />
      {/* 硬切瞬間的短暫亮場（鏡頭穿進晶粒） */}
      <AbsoluteFill style={{background: '#FFE9BE', opacity: 0.85 * clamp(1 - Math.abs(frame - CUT) / 7), pointerEvents: 'none'}} />
      <Schematic show={clamp((frame - CUT) / 20) * (1 - clamp((frame - (D - 30)) / 20))} />
      <Term frame={frame} at={f.bp} until={f.ahead - 36} text="分支預測" sub="先猜一條路走，猜對就完全不用等" y={120} size={84} />
      <Term frame={frame} at={f.ooo} until={f.cache - 26} text="亂序執行" sub="不互相影響的指令，可以提前做" x={110} y={150} align="left" size={84} color={ICE} />
      {/* 計時條：一件事多快做完 */}
      {frame > f.one - 20 ? (
        <div style={{position: 'absolute', left: 460, top: 760, width: 1000, opacity: on(frame, f.one - 12, 16, 0), fontFamily: fontStack}}>
          <div style={{display: 'flex', justifyContent: 'space-between', fontSize: 30, color: P.mist, letterSpacing: '0.08em', marginBottom: 12}}>
            <span>一件事：開始</span>
            <span style={{color: timer >= 1 ? TEAL : P.mist, fontWeight: 700}}>{timer >= 1 ? '完成' : '處理中'}</span>
          </div>
          <div style={{height: 10, background: P.line, borderRadius: 5, overflow: 'hidden'}}>
            <div style={{height: '100%', width: `${timer * 100}%`, background: `linear-gradient(90deg, ${AMBER}, ${TEAL})`, boxShadow: `0 0 20px ${AMBER}`}} />
          </div>
        </div>
      ) : null}
      <Term frame={frame} at={f.latency} text="低延遲" sub="一件事，越快做完越好" y={110} size={96} color={TEAL} />
      <FadeEdges frame={frame} duration={D} fadeIn={12} />
    </AbsoluteFill>
  );
};
