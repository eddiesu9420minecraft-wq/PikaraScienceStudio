import React, {useMemo} from 'react';
import {AbsoluteFill} from 'remotion';
import type {ActComponent} from '../types';
import {clamp, ease, progress} from '../../lib/anim';
import {palette as P} from '../../theme/palette';
import {fontStack} from '../../theme/fonts';
import {Vignette} from '../../components/Vignette';
import {CellGrid, Character3D, DataFlow, Labels3D, Particles, ShadowFloor, Stage3D, StudioLights, breathe, closeUp, dolly, manhattan, orbit, sequence, manifest, type OverlayCtx} from '../../engine3d';
import {A, AMBER, BoardWall, Dip, FadeEdges, ICE, Schematic, TEAL, Term, VIOLET, between, boardToWorld, on, spans} from './shared';
import {AmdahlChart} from './Amdahl';

/**
 * 第 5 幕：如果真的讓 GPU 當家——開機（循序）、充滿判斷的程式（一整組核心輪流等待）、
 * 資料與指揮（記憶體 → 顯示記憶體，由 CPU 指揮）、阿姆達爾定律（2D 圖表）。
 */
const GXW = -30; // 「一整組核心」示意場景的位置
const STEPS = ['按下電源', '自我檢測', '初始化記憶體', '找到開機磁碟', '載入作業系統', '進入桌面'];

export const S05: ActComponent = ({frame, anchors: a, lines, durationInFrames: D}) => {
  const f = {
    what: A(a, 'what'), boot: A(a, 'boot'), power: A(a, 'power'), init: A(a, 'init'), serial: A(a, 'serial'), idle: A(a, 'idle'), queue: A(a, 'queue'),
    branchy: A(a, 'branchy'), group: A(a, 'group'), split: A(a, 'split'), left: A(a, 'left'), right: A(a, 'right'), half: A(a, 'half'), wait: A(a, 'wait'), swap: A(a, 'swap'), waste: A(a, 'waste'),
    data: A(a, 'data'), ram: A(a, 'ram'), copy: A(a, 'copy'), driver: A(a, 'driver'), os: A(a, 'os'),
    amdahl: A(a, 'amdahl'), ten: A(a, 'ten'), more: A(a, 'more'), tenx: A(a, 'tenx'), bottleneck: A(a, 'bottleneck'),
  };
  const t = frame / 60;
  const gpuTalk = useMemo(() => spans(lines, 's05', [5]), [lines]);
  const cpuTalk = useMemo(() => spans(lines, 's05', [6]), [lines]);
  const ramTalk = useMemo(() => spans(lines, 's05', [13]), [lines]);
  const C1 = f.branchy - 40; // 切到核心組示意
  const C2 = f.data - 40; // 切回機殼
  const scene = frame < C1 ? 'case' : frame < C2 ? 'cores' : 'board';
  const mounts = (manifest.models.motherboard?.mounts ?? {}) as {cpu: number[]; dimm: number[][]; pcie: number[]};
  const wCpu = boardToWorld(mounts.cpu);
  const wRam = boardToWorld(mounts.dimm[1]);
  const wGpu = boardToWorld([mounts.pcie[0] + 0.1, mounts.pcie[1] + 0.06, mounts.pcie[2] + 0.06]);

  const shot = useMemo(
    () =>
      breathe(
        sequence([
          // 小G 當家：由下往上升
          {at: 0, shot: dolly({from: 0, to: f.boot - 30, from3: [0.4, 0.35, 4.6], to3: [0.2, 1.0, 4.0], target: [0, 0.6, 0.2], fov: 30})},
          // 開機：沿著主機板橫移（上方疊步驟）
          {at: f.boot - 30, blend: 50, shot: dolly({from: f.boot - 30, to: gpuTalk[0][0] - 30, from3: [-1.6, 1.5, 4.4], to3: [1.4, 1.7, 4.2], target: [-0.6, 1.3, 0], targetTo: [0.6, 1.4, 0], fov: 30})},
          {at: gpuTalk[0][0] - 30, blend: 34, shot: closeUp({from: gpuTalk[0][0] - 30, to: cpuTalk[0][0] - 20, target: [0, 0.62, 0.3], r: 2.4, az: 0.2, el: 0.1, fov: 26})},
          {at: cpuTalk[0][0] - 24, blend: 30, shot: closeUp({from: cpuTalk[0][0] - 24, to: C1, target: [-1.7, 0.62, 0.1], r: 2.4, az: 0.35, el: 0.1, fov: 26})},
          // 一整組核心
          {at: C1, cut: true, shot: orbit({from: C1, to: f.swap, target: [GXW, 0.1, 0], r: [4.2, 3.7], az: [-0.5, 0.05], el: [0.55, 0.6], fov: 30})},
          // 交換等待：壓低、靠近變暗的那一半
          {at: f.swap - 10, blend: 60, shot: orbit({from: f.swap - 10, to: C2, target: [GXW + 0.3, 0.1, -0.1], r: [3.3, 3.0], az: [0.15, 0.6], el: [0.42, 0.5], fov: 28})},
          // 主機板全景 → 跟著資料從記憶體走到顯示卡 → 推向 CPU（驅動程式與作業系統）
          {at: C2, cut: true, shot: orbit({from: C2, to: f.copy, target: [wRam.x * 0.3, 3.3, -2.2], r: [9.2, 8.2], az: [0.42, 0.12], el: [0.06, 0.1], fov: 30})},
          {at: f.copy - 20, blend: 70, shot: dolly({from: f.copy - 20, to: f.driver - 10, from3: [wRam.x + 0.6, wRam.y + 0.4, wRam.z + 5.6], to3: [wGpu.x + 0.4, wGpu.y + 0.5, wGpu.z + 5.0], target: [wRam.x, wRam.y, wRam.z], targetTo: [wGpu.x, wGpu.y, wGpu.z], fov: 30})},
          {at: f.driver - 10, blend: 70, shot: dolly({from: f.driver - 10, to: f.amdahl, from3: [wGpu.x + 0.4, wGpu.y + 0.9, wGpu.z + 5.4], to3: [wCpu.x + 0.5, wCpu.y + 0.3, wCpu.z + 4.4], target: [wGpu.x, wGpu.y, wGpu.z], targetTo: [wCpu.x, wCpu.y, wCpu.z], fov: [30, 28]})},
        ]),
        0.002,
        5,
      ),
    [a, D, lines],
  );
  const cam = shot(frame);

  // ---- 開機步驟（2D）----
  const stepAt = (i: number) => f.power + ((f.serial - f.power) * i) / (STEPS.length - 1);
  const bootShow = between(frame, f.boot - 20, gpuTalk[0][0] - 30, 16);

  // ---- 一整組核心：左半走一條路、右半走另一條 ----
  const sync = 0.3 + 0.25 * Math.sin(t * 4); // 一起行動
  const sp = on(frame, f.split, 20, 4);
  const hf = on(frame, f.half, 24, 6);
  const sw = on(frame, f.swap, 24, 6);
  const ws = on(frame, f.waste, 30, 0);
  const leftOn = (1 - sp) * sync + sp * (0.5 + 0.5 * hf * (1 - sw) - 0.42 * sw + ws * 0.2 * sw);
  const rightOn = (1 - sp) * sync + sp * (0.5 - 0.42 * hf * (1 - sw) + 0.5 * sw - ws * 0.2 * sw);
  const lState = useMemo(() => (i: number) => clamp(leftOn + 0.06 * Math.sin(t * 7 + i)), [leftOn, t]);
  const rState = useMemo(() => (i: number) => clamp(rightOn + 0.06 * Math.sin(t * 7 + i * 1.3)), [rightOn, t]);

  // ---- 資料流（主機板模型座標）----
  const y = 0.022;
  const dataPath = useMemo(() => [manhattan([[mounts.dimm[1][0], y, mounts.dimm[1][2] + 0.1], [mounts.dimm[1][0], y, 0.02], [mounts.pcie[0] + 0.12, y, 0.02], [mounts.pcie[0] + 0.12, y, mounts.pcie[2] - 0.01]])], []);
  const cmdPath = useMemo(() => [manhattan([[mounts.cpu[0], y, mounts.cpu[2] + 0.1], [mounts.cpu[0], y, -0.04], [mounts.pcie[0], y, -0.04], [mounts.pcie[0], y, mounts.pcie[2] - 0.01]])], []);

  const overlay = (o: OverlayCtx) =>
    scene === 'cores' ? (
      <Labels3D
        ctx={o}
        frame={frame}
        labels={[
          {at: [GXW, 0.25, -0.9], text: '一整組核心', sub: '同一時間只能執行同一道指令', from: f.group - 6, to: f.split - 10, dx: 0, dy: -150, color: TEAL, size: 32},
          {at: [GXW - 0.9, 0.2, 0.6], text: '要走左邊', from: f.left - 6, to: C2 - 20, dx: -170, dy: -90, color: AMBER, size: 30},
          {at: [GXW + 0.9, 0.2, 0.6], text: '要走右邊', from: f.right - 6, to: C2 - 20, dx: 170, dy: -90, color: ICE, size: 30},
          {at: [GXW + 0.9, 0.2, -0.4], text: '原地等待', from: f.wait - 6, to: f.swap - 6, dx: 190, dy: -30, color: VIOLET, size: 30},
          {at: [GXW - 0.9, 0.2, -0.4], text: '換它等待', from: f.swap + 10, to: C2 - 20, dx: -190, dy: -30, color: VIOLET, size: 30},
        ]}
      />
    ) : scene === 'board' ? (
      <Labels3D
        ctx={o}
        frame={frame}
        labels={[
          {at: [wRam.x, wRam.y + 0.9, wRam.z + 0.3], text: '記憶體', sub: '資料在這裡', from: f.ram - 6, to: f.amdahl - 40, dx: 200, dy: -60, color: VIOLET, size: 32},
          {at: [wGpu.x, wGpu.y, wGpu.z + 0.6], text: '顯示記憶體', sub: '運算前要先搬過來', from: f.copy - 6, to: f.amdahl - 40, dx: -230, dy: 60, color: TEAL, size: 32},
          {at: [wCpu.x, wCpu.y, wCpu.z + 0.2], text: 'CPU', sub: '驅動程式與作業系統在這裡執行', from: f.driver - 6, to: f.amdahl - 40, dx: -250, dy: -70, color: AMBER, size: 32},
        ]}
      />
    ) : null;

  return (
    <AbsoluteFill style={{background: P.ink}}>
      {frame < f.amdahl + 10 ? (
        <Stage3D frame={frame} cam={cam} envIntensity={scene === 'cores' ? 0.8 : 0.9} exposure={1.02} post={{bloom: {strength: 0.3, threshold: 1.2}, ao: {radius: 0.16}, dof: {aperture: scene === 'case' ? 0.45 : 0.15}}} overlay={overlay}>
          {scene === 'case' ? (
            <>
              <StudioLights target={[0, 0.5, 0]} radius={4} keyIntensity={1.25} />
              <ShadowFloor />
              <BoardWall />
              <Character3D id="char_gpu" frame={frame} position={[0, 0, 0.3]} yaw={0.1} seed={2} speaking={gpuTalk} look={[-0.4, 0]} acts={[{at: 0, clip: 'cheer'}, {at: f.what + 60, clip: 'idle'}, {at: gpuTalk[0][0] - 20, clip: 'think'}, {at: gpuTalk[0][0] + 40, clip: 'talk'}]} moods={[{at: 0, mood: 'smile'}, {at: f.serial, mood: 'o', amount: 0.6}, {at: cpuTalk[0][1], mood: 'frown'}]} />
              <Character3D id="char_cpu" frame={frame} position={[-1.7, 0, 0.1]} yaw={0.55} seed={1} speaking={cpuTalk} look={[0.5, 0]} acts={[{at: 0, clip: 'idle'}, {at: cpuTalk[0][0] - 8, clip: 'talk'}, {at: cpuTalk[0][1] + 10, clip: 'idle'}]} moods={[{at: cpuTalk[0][0], mood: 'smile', amount: 0.8}]} />
              <Character3D id="char_ram" frame={frame} position={[1.8, 0, -0.2]} yaw={-0.6} seed={3} look={[-0.5, 0]} acts={[{at: 0, clip: 'idle'}]} moods={[{at: 0, mood: 'smile', amount: 0.5}]} />
            </>
          ) : scene === 'cores' ? (
            <>
              <StudioLights target={[GXW, 0, 0]} radius={4} keyIntensity={1.1} rim={1.0} keyColor="#D6E4FF" />
              <ShadowFloor y={-0.05} />
              <mesh position={[GXW, -0.02, 0]} receiveShadow>
                <boxGeometry args={[4.4, 0.04, 2.6]} />
                <meshStandardMaterial color="#0E1626" roughness={0.6} metalness={0.3} />
              </mesh>
              <CellGrid cols={8} rows={8} cell={0.17} gap={0.05} height={0.05} position={[GXW - 0.95, 0.025, 0]} state={lState} deps={frame} off="#17223A" on={AMBER} gain={2.2} lift={0.8} />
              <CellGrid cols={8} rows={8} cell={0.17} gap={0.05} height={0.05} position={[GXW + 0.95, 0.025, 0]} state={rState} deps={frame} off="#17223A" on={ICE} gain={2.2} lift={0.8} />
              <Particles time={t} count={160} mode="dust" box={[6, 2, 4]} position={[GXW, 1, 0]} color={AMBER} color2={ICE} size={0.012} opacity={0.45} gain={1.2} />
            </>
          ) : (
            <>
              <StudioLights target={[0, 3, -2]} radius={7} keyIntensity={1.0} rim={1.3} />
              <ShadowFloor />
              <BoardWall seat={{cpu: true, ram: true, gpu: true}} gpuClipTime={t * 1.4}>
                <DataFlow time={t} paths={dataPath} color={VIOLET} width={0.0022} packetSize={0.009} speed={0.5} packets={4} head={progress(frame, f.copy - 40, f.copy + 30)} opacity={on(frame, f.copy - 40, 20, 0)} gain={3.2} />
                <DataFlow time={t} paths={cmdPath} color={AMBER} width={0.0022} packetSize={0.008} speed={0.8} packets={3} head={progress(frame, f.driver - 30, f.driver + 30)} opacity={on(frame, f.driver - 30, 20, 0)} gain={3.2} shape="sphere" />
              </BoardWall>
              <Character3D id="char_ram" frame={frame} position={[2.4, 0, 0.9]} yaw={-0.45} scale={1.15} seed={3} enterAt={ramTalk[0][0] - 50} exitAt={f.copy + 60} speaking={ramTalk} acts={[{at: 0, clip: 'wave'}, {at: ramTalk[0][0] + 40, clip: 'talk'}, {at: ramTalk[0][1] + 10, clip: 'idle'}]} moods={[{at: 0, mood: 'smile'}]} />
            </>
          )}
        </Stage3D>
      ) : null}
      <Vignette strength={0.5} />
      <Schematic show={scene === 'cores' ? between(frame, C1 + 10, C2 - 20, 14) : 0} />
      <Term frame={frame} at={f.what - 20} until={f.boot - 40} text="如果讓 GPU 當家？" y={120} size={80} color={TEAL} />
      {/* 第一關：開機步驟只能一個接一個 */}
      {bootShow > 0.01 ? (
        <div style={{position: 'absolute', left: 0, right: 0, top: 96, opacity: bootShow, fontFamily: fontStack}}>
          <div style={{textAlign: 'center', fontSize: 44, fontWeight: 800, color: P.paper, letterSpacing: '0.1em', textShadow: '0 2px 20px rgba(0,0,0,0.9)'}}>第一關：開機</div>
          <div style={{display: 'flex', justifyContent: 'center', alignItems: 'center', marginTop: 34}}>
            {STEPS.map((s, i) => {
              const k = ease.out(progress(frame, stepAt(i) - 12, stepAt(i) + 12));
              return (
                <React.Fragment key={s}>
                  {i > 0 ? <div style={{width: 46, height: 4, background: k > 0.5 ? AMBER : P.line, margin: '0 6px'}} /> : null}
                  <div style={{padding: '14px 20px', fontSize: 28, fontWeight: 700, color: k > 0.5 ? P.ink : P.mist, background: k > 0.5 ? AMBER : 'rgba(15,22,38,0.85)', border: `2px solid ${k > 0.5 ? AMBER : P.line}`, borderRadius: 8, transform: `scale(${1 + 0.08 * Math.sin(Math.PI * k)})`, whiteSpace: 'nowrap'}}>{s}</div>
                </React.Fragment>
              );
            })}
          </div>
          <div style={{textAlign: 'center', marginTop: 26, fontSize: 32, color: P.paper, opacity: on(frame, f.serial, 20, 0), textShadow: '0 2px 16px rgba(0,0,0,0.9)'}}>每一步都要等上一步的結果——無法平行</div>
        </div>
      ) : null}
      <Term frame={frame} at={f.branchy - 10} until={f.group - 20} text="第二關：充滿判斷的程式" y={120} size={64} color={ICE} />
      <Term frame={frame} at={f.waste} until={C2 - 16} text="判斷越多，浪費越多" y={120} size={72} color={VIOLET} />
      <Term frame={frame} at={f.data - 6} until={f.ram + 60} text="第三關：資料在哪裡？" y={120} size={64} color={VIOLET} />
      <Dip frame={frame} at={C1} />
      <Dip frame={frame} at={C2} />
      <AmdahlChart frame={frame} at={f} end={D} />
      <FadeEdges frame={frame} duration={D} fadeOut={0} />
    </AbsoluteFill>
  );
};
