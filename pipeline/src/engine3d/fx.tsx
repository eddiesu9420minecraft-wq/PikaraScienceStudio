import React, {useLayoutEffect, useMemo, useRef} from 'react';
import * as THREE from 'three';
import {rng} from '../lib/anim';

/**
 * 粒子系統與資料流（全部由 time = frame / fps 驅動，著色器內沒有任何隨機或時鐘）。
 * 這些物件都標記 userData.noDepth：不參與景深的深度圖。
 */
const hex = (c: string) => new THREE.Color(c);

// ------------------------------------------------------------------ 粒子
export type ParticleMode = 'dust' | 'rise' | 'burst' | 'swirl';

const P_VERT = /* glsl */ `
  attribute vec4 aSeed;   // xyz: 0–1 亂數, w: 相位
  uniform float uTime; uniform float uSize; uniform float uSpeed; uniform vec3 uBox; uniform int uMode; uniform float uPx;
  varying float vAlpha; varying float vSeed;
  void main() {
    vec3 p;
    float life = fract(aSeed.w + uTime * uSpeed * (0.5 + aSeed.x));
    if (uMode == 0) {            // dust：緩慢漂浮
      p = (aSeed.xyz - 0.5) * uBox;
      p += 0.06 * uBox * vec3(sin(uTime * 0.31 + aSeed.w * 40.0), sin(uTime * 0.23 + aSeed.x * 31.0), cos(uTime * 0.27 + aSeed.y * 23.0));
      vAlpha = 0.35 + 0.65 * (0.5 + 0.5 * sin(uTime * (0.6 + aSeed.z) + aSeed.w * 50.0));
    } else if (uMode == 1) {     // rise：由下往上（熱、電荷）
      p = vec3((aSeed.x - 0.5) * uBox.x, (life - 0.5) * uBox.y, (aSeed.z - 0.5) * uBox.z);
      p.x += 0.03 * uBox.x * sin(life * 9.0 + aSeed.w * 30.0);
      vAlpha = sin(3.14159 * life);
    } else if (uMode == 2) {     // burst：從中心爆開一次（uTime 0→1）
      vec3 dir = normalize(aSeed.xyz - 0.5);
      float t = clamp(uTime * (0.6 + 0.8 * aSeed.w), 0.0, 1.0);
      p = dir * uBox * (1.0 - pow(1.0 - t, 3.0)) * (0.4 + 0.6 * aSeed.x);
      vAlpha = (1.0 - t) * step(0.0001, uTime);
    } else {                     // swirl：繞 Y 軸旋轉
      float a = aSeed.w * 6.28318 + uTime * uSpeed * (0.4 + aSeed.x);
      float r = (0.25 + 0.75 * aSeed.y) * uBox.x * 0.5;
      p = vec3(cos(a) * r, (aSeed.z - 0.5) * uBox.y, sin(a) * r);
      vAlpha = 0.5 + 0.5 * sin(a * 2.0 + aSeed.x * 9.0);
    }
    vSeed = aSeed.y;
    vec4 mv = modelViewMatrix * vec4(p, 1.0);
    gl_Position = projectionMatrix * mv;
    gl_PointSize = uSize * uPx * (0.5 + aSeed.z) / max(0.05, -mv.z);
  }`;
const P_FRAG = /* glsl */ `
  uniform vec3 uColor; uniform vec3 uColor2; uniform float uOpacity; uniform float uGain;
  varying float vAlpha; varying float vSeed;
  void main() {
    vec2 d = gl_PointCoord - 0.5;
    float a = smoothstep(0.5, 0.0, length(d));
    gl_FragColor = vec4(mix(uColor, uColor2, vSeed) * uGain, a * a * vAlpha * uOpacity);
  }`;

export const Particles: React.FC<{
  /** 秒（frame / fps）；burst 模式傳 0–1 的進度。 */
  time: number;
  count?: number;
  mode?: ParticleMode;
  box?: [number, number, number];
  position?: [number, number, number];
  color?: string;
  color2?: string;
  size?: number;
  speed?: number;
  opacity?: number;
  /** > 1 會進入 Bloom（HDR 亮度）。 */
  gain?: number;
  seed?: number;
}> = ({time, count = 400, mode = 'dust', box = [4, 2, 4], position, color = '#FFB547', color2, size = 0.02, speed = 0.2, opacity = 1, gain = 1.6, seed = 7}) => {
  const geo = useMemo(() => {
    const r = rng(seed);
    const a = new Float32Array(count * 4);
    for (let i = 0; i < a.length; i++) a[i] = r();
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(new Float32Array(count * 3), 3));
    g.setAttribute('aSeed', new THREE.BufferAttribute(a, 4));
    g.boundingSphere = new THREE.Sphere(new THREE.Vector3(), 1e6);
    return g;
  }, [count, seed]);
  const mat = useMemo(
    () =>
      new THREE.ShaderMaterial({
        vertexShader: P_VERT,
        fragmentShader: P_FRAG,
        transparent: true,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
        uniforms: {uTime: {value: 0}, uSize: {value: size}, uSpeed: {value: speed}, uBox: {value: new THREE.Vector3()}, uMode: {value: 0}, uPx: {value: 1080}, uColor: {value: new THREE.Color()}, uColor2: {value: new THREE.Color()}, uOpacity: {value: 1}, uGain: {value: 1}},
      }),
    [],
  );
  useLayoutEffect(() => {
    const u = mat.uniforms;
    u.uTime.value = time;
    u.uSize.value = size;
    u.uSpeed.value = speed;
    u.uBox.value.set(box[0], box[1], box[2]);
    u.uMode.value = {dust: 0, rise: 1, burst: 2, swirl: 3}[mode];
    u.uColor.value.set(color);
    u.uColor2.value.set(color2 ?? color);
    u.uOpacity.value = opacity;
    u.uGain.value = gain;
  });
  useLayoutEffect(() => () => (geo.dispose(), mat.dispose()), [geo, mat]);
  return <points geometry={geo} material={mat} position={position} userData={{noDepth: true}} frustumCulled={false} renderOrder={5} />;
};

// ------------------------------------------------------------------ 資料流
export type FlowPath = THREE.Curve<THREE.Vector3> | [number, number, number][];
const toCurve = (p: FlowPath, tension = 0.35) => (Array.isArray(p) ? new THREE.CatmullRomCurve3(p.map((q) => new THREE.Vector3(q[0], q[1], q[2])), false, 'catmullrom', tension) : p);

/** 直角走線（PCB 走線風格）：只沿軸向轉折的折線。 */
export const manhattan = (points: [number, number, number][]) => {
  const path = new THREE.CurvePath<THREE.Vector3>();
  for (let i = 0; i < points.length - 1; i++) path.add(new THREE.LineCurve3(new THREE.Vector3(...points[i]), new THREE.Vector3(...points[i + 1])));
  return path;
};

const TRAIL_FRAG = /* glsl */ `
  uniform vec3 uColor; uniform float uTime; uniform float uSpeed; uniform float uDash; uniform float uGain; uniform float uOpacity; uniform float uBase; uniform float uHead;
  varying vec2 vUv;
  void main() {
    // 沿著路徑移動的脈衝：鋸齒波（前緣亮、拖尾漸暗）
    float s = fract(vUv.x * uDash - uTime * uSpeed);
    float pulse = pow(s, 5.0);
    // 整條線的顯現進度（uHead：0→1 由起點畫到終點）
    float shown = smoothstep(uHead, uHead - 0.02, vUv.x);
    float a = (uBase + pulse) * shown * uOpacity;
    gl_FragColor = vec4(uColor * (uBase * 0.7 + pulse * uGain), a);
  }`;
const TRAIL_VERT = /* glsl */ `varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }`;

/**
 * 資料流：一條或多條路徑上的發光走線＋沿線移動的資料封包。
 *  - head：線條畫出的進度 0–1（配合旁白「資料送過去」的那一刻）
 *  - packets：每條線上的封包數；封包位置 = fract(time × speed + 相位)
 */
export const DataFlow: React.FC<{
  time: number;
  paths: FlowPath[];
  color?: string;
  /** 每條路徑各自的顏色（覆蓋 color）。 */
  colors?: string[];
  width?: number;
  speed?: number;
  packets?: number;
  packetSize?: number;
  head?: number;
  dash?: number;
  opacity?: number;
  gain?: number;
  /** 封包形狀：box = 資料塊、sphere = 訊號點。 */
  shape?: 'box' | 'sphere';
  /** true = 封包只走一次（time×speed 0→1），不循環。 */
  once?: boolean;
  seed?: number;
}> = ({time, paths, color = '#5CC8FF', colors, width = 0.006, speed = 0.35, packets = 3, packetSize = 0.022, head = 1, dash = 6, opacity = 1, gain = 3, shape = 'box', once = false, seed = 3}) => {
  const curves = useMemo(() => paths.map((p) => toCurve(p)), [paths]);
  const tubes = useMemo(() => curves.map((c) => new THREE.TubeGeometry(c, Math.max(24, Math.round(c.getLength() * 60)), width, 6, false)), [curves, width]);
  const mats = useMemo(
    () =>
      curves.map(
        () =>
          new THREE.ShaderMaterial({
            vertexShader: TRAIL_VERT,
            fragmentShader: TRAIL_FRAG,
            transparent: true,
            depthWrite: false,
            blending: THREE.AdditiveBlending,
            uniforms: {uColor: {value: new THREE.Color()}, uTime: {value: 0}, uSpeed: {value: 1}, uDash: {value: 6}, uGain: {value: 3}, uOpacity: {value: 1}, uBase: {value: 0.25}, uHead: {value: 1}},
          }),
      ),
    [curves],
  );
  const inst = useRef<THREE.InstancedMesh>(null);
  const phases = useMemo(() => {
    const r = rng(seed);
    return curves.map(() => Array.from({length: packets}, (_, k) => (k + r() * 0.6) / packets));
  }, [curves, packets, seed]);
  const pGeo = useMemo(() => (shape === 'box' ? new THREE.BoxGeometry(packetSize * 1.6, packetSize, packetSize) : new THREE.SphereGeometry(packetSize * 0.6, 12, 10)), [shape, packetSize]);
  const pMat = useMemo(() => new THREE.MeshBasicMaterial({transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, toneMapped: false}), []);
  useLayoutEffect(() => {
    mats.forEach((m, i) => {
      const u = m.uniforms;
      u.uColor.value.set(colors?.[i] ?? color);
      u.uTime.value = time;
      u.uSpeed.value = speed * dash;
      u.uDash.value = dash;
      u.uGain.value = gain;
      u.uOpacity.value = opacity;
      u.uHead.value = head <= 0 ? -1 : head >= 1 ? 2 : head;
    });
    const im = inst.current;
    if (!im) return;
    const d = new THREE.Object3D();
    const c = new THREE.Color();
    const tan = new THREE.Vector3();
    let n = 0;
    curves.forEach((curve, i) => {
      for (let k = 0; k < packets; k++) {
        const raw = time * speed + phases[i][k];
        const t = once ? raw : raw - Math.floor(raw);
        const vis = t >= 0 && t <= Math.min(1, head) && head > 0;
        curve.getPointAt(Math.min(1, Math.max(0, t)), d.position);
        curve.getTangentAt(Math.min(1, Math.max(0, t)), tan);
        d.quaternion.setFromUnitVectors(new THREE.Vector3(1, 0, 0), tan.normalize());
        // 頭尾淡入淡出（用縮放表現，避免突然出現）
        const edge = Math.min(1, Math.min(t, 1 - t) * 12);
        d.scale.setScalar(vis ? Math.max(0.0001, edge) : 0.0001);
        d.updateMatrix();
        im.setMatrixAt(n, d.matrix);
        im.setColorAt(n, c.set(colors?.[i] ?? color).multiplyScalar(gain * opacity));
        n++;
      }
    });
    im.count = n;
    im.instanceMatrix.needsUpdate = true;
    if (im.instanceColor) im.instanceColor.needsUpdate = true;
  });
  useLayoutEffect(() => () => (tubes.forEach((t) => t.dispose()), mats.forEach((m) => m.dispose())), [tubes, mats]);
  useLayoutEffect(() => () => (pGeo.dispose(), pMat.dispose()), [pGeo, pMat]);
  return (
    <group userData={{noDepth: true}}>
      {tubes.map((g, i) => (
        <mesh key={i} geometry={g} material={mats[i]} userData={{noDepth: true}} renderOrder={4} frustumCulled={false} />
      ))}
      {packets > 0 ? <instancedMesh ref={inst} args={[pGeo, pMat, curves.length * packets]} userData={{noDepth: true}} renderOrder={6} frustumCulled={false} /> : null}
    </group>
  );
};

// ------------------------------------------------------------------ 發光格點（微觀運算：電晶體陣列的開關）
/**
 * 一整片會亮滅的小方塊（InstancedMesh）：用來表現「上億個電晶體在切換」「數千個核心同時運算」。
 * state(i, x, y) 回傳 0–1 的亮度（依 frame 計算）；顏色在 off 與 on 之間插值，on 的亮度可超過 1 觸發 Bloom。
 */
export const CellGrid: React.FC<{
  cols: number;
  rows: number;
  cell?: number;
  gap?: number;
  height?: number;
  position?: [number, number, number];
  rotation?: [number, number, number];
  off?: string;
  on?: string;
  gain?: number;
  state: (i: number, x: number, y: number) => number;
  /** 亮起時抬高的比例（0 = 不動）。 */
  lift?: number;
  deps?: unknown;
}> = ({cols, rows, cell = 0.04, gap = 0.012, height = 0.012, position, rotation, off = '#1A2337', on = '#FFB547', gain = 2.6, state, lift = 0, deps}) => {
  const ref = useRef<THREE.InstancedMesh>(null);
  const geo = useMemo(() => new THREE.BoxGeometry(cell, height, cell), [cell, height]);
  const mat = useMemo(() => new THREE.MeshStandardMaterial({roughness: 0.55, metalness: 0.25, toneMapped: true}), []);
  const cOff = useMemo(() => hex(off), [off]);
  const cOn = useMemo(() => hex(on), [on]);
  useLayoutEffect(() => {
    const im = ref.current;
    if (!im) return;
    const d = new THREE.Object3D();
    const c = new THREE.Color();
    const pitch = cell + gap;
    for (let y = 0; y < rows; y++) {
      for (let x = 0; x < cols; x++) {
        const i = y * cols + x;
        const s = Math.min(1, Math.max(0, state(i, x, y)));
        d.position.set((x - (cols - 1) / 2) * pitch, s * lift * height, (y - (rows - 1) / 2) * pitch);
        d.updateMatrix();
        im.setMatrixAt(i, d.matrix);
        im.setColorAt(i, c.copy(cOff).lerp(cOn, s).multiplyScalar(1 + s * (gain - 1)));
      }
    }
    im.instanceMatrix.needsUpdate = true;
    if (im.instanceColor) im.instanceColor.needsUpdate = true;
  }, [cols, rows, cell, gap, height, lift, state, cOff, cOn, gain, deps]);
  useLayoutEffect(() => () => (geo.dispose(), mat.dispose()), [geo, mat]);
  return <instancedMesh ref={ref} args={[geo, mat, cols * rows]} position={position} rotation={rotation} castShadow receiveShadow frustumCulled={false} />;
};

/** 柔和的光暈平面（放在主體後方做輪廓分離；不進景深深度圖）。 */
export const GlowDisc: React.FC<{position?: [number, number, number]; rotation?: [number, number, number]; radius?: number; color?: string; intensity?: number}> = ({position, rotation, radius = 1, color = '#FFB547', intensity = 0.6}) => {
  const mat = useMemo(
    () =>
      new THREE.ShaderMaterial({
        transparent: true,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
        uniforms: {uColor: {value: new THREE.Color()}, uI: {value: 1}},
        vertexShader: TRAIL_VERT,
        fragmentShader: `uniform vec3 uColor; uniform float uI; varying vec2 vUv; void main(){ float d = length(vUv - 0.5) * 2.0; float a = pow(max(0.0, 1.0 - d), 2.4); gl_FragColor = vec4(uColor * uI, a * uI); }`,
      }),
    [],
  );
  useLayoutEffect(() => {
    mat.uniforms.uColor.value.set(color);
    mat.uniforms.uI.value = intensity;
  });
  useLayoutEffect(() => () => mat.dispose(), [mat]);
  return (
    <mesh position={position} rotation={rotation} material={mat} userData={{noDepth: true}} renderOrder={1}>
      <planeGeometry args={[radius * 2, radius * 2]} />
    </mesh>
  );
};
