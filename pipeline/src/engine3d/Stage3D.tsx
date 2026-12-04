import React, {createContext, useContext, useLayoutEffect, useMemo, useRef, useState} from 'react';
import * as THREE from 'three';
import {useFrame, useThree} from '@react-three/fiber';
import {ThreeCanvas} from '@remotion/three';
import {continueRender, delayRender, staticFile} from 'remotion';
import {RoomEnvironment} from 'three/examples/jsm/environments/RoomEnvironment.js';
import {RGBELoader} from 'three/examples/jsm/loaders/RGBELoader.js';
import {EffectComposer} from 'three/examples/jsm/postprocessing/EffectComposer.js';
import {RenderPass} from 'three/examples/jsm/postprocessing/RenderPass.js';
import {GTAOPass} from 'three/examples/jsm/postprocessing/GTAOPass.js';
import {UnrealBloomPass} from 'three/examples/jsm/postprocessing/UnrealBloomPass.js';
import {BokehPass} from 'three/examples/jsm/postprocessing/BokehPass.js';
import {OutputPass} from 'three/examples/jsm/postprocessing/OutputPass.js';
import {SimplexNoise} from 'three/examples/jsm/math/SimplexNoise.js';
import {rng} from '../lib/anim';
import {buildCamera, project} from '../lib/camera3d';

/**
 * 3D 引擎 2.0 的舞台：<ThreeCanvas> ＋ HDRI 環境 ＋ 陰影 ＋ 後製（環境光遮蔽、景深、Bloom、ACES 色調映射）。
 *
 * 逐幀確定性：
 *  - 畫面只由 props（frame、cam、子元件的 frame）決定；後製不使用經過時間。
 *  - GTAO 的降噪雜訊貼圖原本用 Math.random 產生（不同分頁會不同 → 多分頁渲染時相鄰幀閃爍），這裡換成固定種子。
 *  - HDRI、GLB 載入期間以 delayRender 擋住該幀，載入完成才出圖。
 *
 * 2D 疊加：overlay(project) 會在同一台攝影機下把世界座標投影成 1920×1080 像素，供 SVG／HTML 標註使用，
 * 所以 3D 物件與 2D 標籤、圖表可以在同一個鏡頭裡無縫疊合與切換。
 */
export type CamState = {pos: THREE.Vector3; target: THREE.Vector3; fov: number; roll?: number};

export type PostOptions = {
  /** Bloom：strength 0 關閉。threshold 以線性 HDR 亮度計，只讓發光體與高光溢出，避免整片霓虹。 */
  bloom?: {strength?: number; radius?: number; threshold?: number} | false;
  /** 環境光遮蔽（GTAO）：radius 以世界單位計。 */
  ao?: {radius?: number; intensity?: number; thickness?: number} | false;
  /** 景深：focus 預設為攝影機到注視點的距離；aperture 越大越淺。 */
  dof?: {focus?: number; aperture?: number; maxBlur?: number} | false;
};

export type StageProps = {
  frame: number;
  cam: CamState;
  width?: number;
  height?: number;
  /** HDRI 名稱（public/assets/hdri/<name>.hdr）；'room' = 內建 RoomEnvironment（不需檔案）。 */
  env?: string;
  envIntensity?: number;
  /** 以 HDRI 當背景（模糊）；預設用純色背景。 */
  envBackground?: boolean;
  background?: string | null;
  exposure?: number;
  post?: PostOptions;
  shadows?: boolean;
  near?: number;
  far?: number;
  /** 2D 疊加層（SVG／HTML），與 3D 共用攝影機。 */
  overlay?: (ctx: OverlayCtx) => React.ReactNode;
  style?: React.CSSProperties;
  children?: React.ReactNode;
};

export type OverlayCtx = {
  project: (p: THREE.Vector3 | [number, number, number]) => {x: number; y: number; visible: boolean; depth: number};
  camera: THREE.PerspectiveCamera;
  width: number;
  height: number;
};

type StageCtx = {frame: number; width: number; height: number};
const Ctx = createContext<StageCtx>({frame: 0, width: 1920, height: 1080});
export const useStage = () => useContext(Ctx);

const DEFAULT_POST: Required<{[K in keyof PostOptions]: Exclude<PostOptions[K], false | undefined>}> = {
  bloom: {strength: 0.42, radius: 0.55, threshold: 1.0},
  ao: {radius: 0.12, intensity: 1.0, thickness: 1.0},
  dof: {aperture: 0.0, maxBlur: 0.008},
};

const applyCam = (camera: THREE.PerspectiveCamera, s: CamState, near: number, far: number, aspect: number) => {
  camera.fov = s.fov;
  camera.near = near;
  camera.far = far;
  camera.aspect = aspect;
  camera.position.copy(s.pos);
  camera.up.set(0, 1, 0);
  camera.lookAt(s.target);
  if (s.roll) camera.rotateZ(s.roll);
  camera.updateProjectionMatrix();
  camera.updateMatrixWorld(true);
};

export const Stage3D: React.FC<StageProps> = ({
  frame,
  cam,
  width = 1920,
  height = 1080,
  env = 'studio_dark_gold',
  envIntensity = 1,
  envBackground = false,
  background = '#090D18',
  exposure = 1.15,
  post,
  shadows = true,
  near = 0.01,
  far = 200,
  overlay,
  style,
  children,
}) => {
  const ctx = useMemo(() => ({frame, width, height}), [frame, width, height]);
  const overlayNode = useMemo(() => {
    if (!overlay) return null;
    const camera = buildCamera({pos: cam.pos, target: cam.target, fov: cam.fov}, width / height);
    if (cam.roll) {
      camera.rotateZ(cam.roll);
      camera.updateMatrixWorld(true);
    }
    const proj: OverlayCtx['project'] = (p) => {
      const v = Array.isArray(p) ? new THREE.Vector3(p[0], p[1], p[2]) : p;
      const r = project(camera, v, width, height);
      return {...r, depth: v.distanceTo(camera.position)};
    };
    return overlay({project: proj, camera, width, height});
  }, [overlay, cam, width, height]);
  return (
    <div style={{position: 'absolute', inset: 0, width, height, ...style}}>
      <ThreeCanvas
        width={width}
        height={height}
        shadows={shadows}
        // antialias 交給後製的多重取樣渲染目標；preserveDrawingBuffer 讓截圖／逐幀擷取穩定
        gl={{antialias: false, powerPreference: 'high-performance', preserveDrawingBuffer: true, stencil: false}}
        camera={{fov: cam.fov, near, far, position: [cam.pos.x, cam.pos.y, cam.pos.z]}}
        style={{position: 'absolute', inset: 0}}
      >
        <Ctx.Provider value={ctx}>
          <Renderer exposure={exposure} background={background} shadows={shadows} />
          <Environment name={env} intensity={envIntensity} asBackground={envBackground} />
          <CameraDriver cam={cam} near={near} far={far} aspect={width / height} />
          {children}
          <Post frame={frame} cam={cam} options={post} width={width} height={height} />
        </Ctx.Provider>
      </ThreeCanvas>
      {overlayNode ? <div style={{position: 'absolute', inset: 0, pointerEvents: 'none'}}>{overlayNode}</div> : null}
    </div>
  );
};

const Renderer: React.FC<{exposure: number; background: string | null; shadows: boolean}> = ({exposure, background, shadows}) => {
  const {gl, scene} = useThree();
  useLayoutEffect(() => {
    gl.toneMapping = THREE.ACESFilmicToneMapping; // 由 OutputPass 在最後一步套用
    gl.toneMappingExposure = exposure;
    gl.outputColorSpace = THREE.SRGBColorSpace;
    gl.shadowMap.enabled = shadows;
    gl.shadowMap.type = THREE.PCFSoftShadowMap;
    gl.localClippingEnabled = true; // 剖面展示
    gl.setPixelRatio(1);
    if (!scene.userData.envAsBackground) scene.background = background ? new THREE.Color(background) : null;
  }, [gl, scene, exposure, background, shadows]);
  return null;
};

// ---- HDRI：模組層快取（同一個分頁內所有舞台共用一份 equirect 資料；PMREM 依 renderer 產生）----
const hdrCache = new Map<string, Promise<THREE.DataTexture | null>>();
const loadHdr = (name: string) => {
  let p = hdrCache.get(name);
  if (!p) {
    p = new Promise<THREE.DataTexture | null>((res) => {
      new RGBELoader().load(
        staticFile(`assets/hdri/${name}.hdr`),
        (t) => {
          t.mapping = THREE.EquirectangularReflectionMapping;
          res(t);
        },
        undefined,
        () => {
          console.warn(`[engine3d] 找不到 HDRI：assets/hdri/${name}.hdr，改用內建 RoomEnvironment`);
          res(null);
        },
      );
    });
    hdrCache.set(name, p);
  }
  return p;
};

const Environment: React.FC<{name: string; intensity: number; asBackground: boolean}> = ({name, intensity, asBackground}) => {
  const {gl, scene, advance} = useThree();
  const [handle] = useState(() => delayRender(`engine3d: 環境光 ${name}`));
  useLayoutEffect(() => {
    let alive = true;
    let rt: THREE.WebGLRenderTarget | null = null;
    const pmrem = new THREE.PMREMGenerator(gl);
    const finish = (tex: THREE.DataTexture | null) => {
      if (!alive) return;
      rt = tex ? pmrem.fromEquirectangular(tex) : pmrem.fromScene(new RoomEnvironment(), 0.04);
      scene.environment = rt.texture;
      scene.environmentIntensity = intensity;
      if (asBackground) {
        scene.background = rt.texture;
        scene.backgroundBlurriness = 0.6;
        scene.backgroundIntensity = 0.5;
        scene.userData.envAsBackground = true;
      }
      advance(performance.now()); // frameloop 是 never：環境光就緒後要自己重畫這一幀
      continueRender(handle);
    };
    if (name === 'room') finish(null);
    else loadHdr(name).then(finish);
    return () => {
      alive = false;
      scene.environment = null;
      rt?.dispose();
      pmrem.dispose();
      continueRender(handle);
    };
  }, [gl, scene, name, asBackground, handle, advance]);
  useLayoutEffect(() => {
    scene.environmentIntensity = intensity;
  }, [scene, intensity]);
  return null;
};

const CameraDriver: React.FC<{cam: CamState; near: number; far: number; aspect: number}> = ({cam, near, far, aspect}) => {
  const camera = useThree((s) => s.camera) as THREE.PerspectiveCamera;
  useLayoutEffect(() => {
    applyCam(camera, cam, near, far, aspect);
  }, [camera, cam, near, far, aspect]);
  return null;
};

/** 景深：深度圖不含標記 userData.noDepth 的物件（粒子、光暈平面），避免它們在失焦計算中變成實心方塊。 */
class StableBokehPass extends BokehPass {
  render(renderer: THREE.WebGLRenderer, writeBuffer: THREE.WebGLRenderTarget, readBuffer: THREE.WebGLRenderTarget, deltaTime: number, maskActive: boolean) {
    const hidden: THREE.Object3D[] = [];
    (this as unknown as {scene: THREE.Scene}).scene.traverse((o) => {
      if (o.userData.noDepth && o.visible) {
        o.visible = false;
        hidden.push(o);
      }
    });
    super.render(renderer, writeBuffer, readBuffer, deltaTime, maskActive);
    for (const o of hidden) o.visible = true;
  }
}

const seededPdNoise = (size = 64) => {
  const r = rng(20260402);
  const simplex = new SimplexNoise({random: r});
  const data = new Uint8Array(size * size * 4);
  for (let i = 0; i < size; i++) {
    for (let j = 0; j < size; j++) {
      const k = (i * size + j) * 4;
      data[k] = (simplex.noise(i, j) * 0.5 + 0.5) * 255;
      data[k + 1] = (simplex.noise(i + size, j) * 0.5 + 0.5) * 255;
      data[k + 2] = (simplex.noise(i, j + size) * 0.5 + 0.5) * 255;
      data[k + 3] = (simplex.noise(i + size, j + size) * 0.5 + 0.5) * 255;
    }
  }
  const t = new THREE.DataTexture(data, size, size, THREE.RGBAFormat, THREE.UnsignedByteType);
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.needsUpdate = true;
  return t;
};

type Chain = {composer: EffectComposer; gtao: GTAOPass | null; bokeh: StableBokehPass | null; bloom: UnrealBloomPass | null; noise: THREE.Texture | null};

const Post: React.FC<{frame: number; cam: CamState; options?: PostOptions; width: number; height: number}> = ({frame, cam, options, width, height}) => {
  const {gl, scene, camera} = useThree();
  const o = options ?? {};
  const useAo = o.ao !== false;
  const useBloom = o.bloom !== false && (o.bloom?.strength ?? DEFAULT_POST.bloom.strength!) > 0;
  const useDof = !!o.dof && (o.dof.aperture ?? 0) > 0;
  const chain = useRef<Chain | null>(null);

  // 建立後製鏈（開關改變才重建；參數每幀更新）
  useLayoutEffect(() => {
    const target = new THREE.WebGLRenderTarget(width, height, {type: THREE.HalfFloatType, samples: 4, colorSpace: THREE.LinearSRGBColorSpace});
    const composer = new EffectComposer(gl, target);
    composer.setPixelRatio(1);
    composer.setSize(width, height);
    composer.addPass(new RenderPass(scene, camera));
    let gtao: GTAOPass | null = null;
    let noise: THREE.Texture | null = null;
    if (useAo) {
      gtao = new GTAOPass(scene, camera, width, height);
      noise = seededPdNoise();
      const g = gtao as unknown as {pdNoiseTexture: THREE.Texture; pdMaterial: THREE.ShaderMaterial};
      g.pdNoiseTexture.dispose();
      g.pdNoiseTexture = noise;
      g.pdMaterial.uniforms.tNoise.value = noise;
      composer.addPass(gtao);
    }
    let bokeh: StableBokehPass | null = null;
    if (useDof) {
      bokeh = new StableBokehPass(scene, camera, {focus: 1, aperture: 0.001, maxblur: 0.008});
      composer.addPass(bokeh);
    }
    let bloom: UnrealBloomPass | null = null;
    if (useBloom) {
      bloom = new UnrealBloomPass(new THREE.Vector2(width, height), 0.4, 0.5, 1.0);
      composer.addPass(bloom);
    }
    composer.addPass(new OutputPass());
    chain.current = {composer, gtao, bokeh, bloom, noise};
    return () => {
      chain.current = null;
      gtao?.dispose();
      bokeh?.dispose();
      bloom?.dispose();
      noise?.dispose();
      composer.dispose();
      target.dispose();
    };
  }, [gl, scene, camera, width, height, useAo, useBloom, useDof]);

  // 參數（可逐幀動畫：例如推進特寫時加深景深）
  useLayoutEffect(() => {
    const c = chain.current;
    if (!c) return;
    if (c.gtao) {
      const a = {...DEFAULT_POST.ao, ...(o.ao || {})};
      c.gtao.updateGtaoMaterial({radius: a.radius, thickness: a.thickness, distanceExponent: 1, scale: 1, samples: 16, screenSpaceRadius: false});
      c.gtao.updatePdMaterial({lumaPhi: 10, depthPhi: 2, normalPhi: 3, radius: 4, radiusExponent: 1, rings: 2, samples: 16});
      c.gtao.blendIntensity = a.intensity!;
    }
    if (c.bokeh) {
      const d = {...DEFAULT_POST.dof, ...(o.dof || {})};
      const u = (c.bokeh as unknown as {uniforms: Record<string, {value: number}>}).uniforms;
      u.focus.value = d.focus ?? cam.pos.distanceTo(cam.target);
      u.aperture.value = d.aperture! * 0.0001 * 50; // 讓 0–1 的數值落在實用範圍
      u.maxblur.value = d.maxBlur!;
      u.aspect.value = width / height;
    }
    if (c.bloom) {
      const b = {...DEFAULT_POST.bloom, ...(o.bloom || {})};
      c.bloom.strength = b.strength!;
      c.bloom.radius = b.radius!;
      c.bloom.threshold = b.threshold!;
    }
  });

  // 接管 R3F 的渲染（priority > 0）：ThreeCanvas 每幀呼叫 advance() 時由後製鏈出圖
  useFrame(() => {
    void frame;
    chain.current?.composer.render(1 / 60);
  }, 1);
  return null;
};

// ---- 燈光預設：主光（暖、帶陰影）＋輪廓光（冷）＋補光；位置以注視點為中心 ----
export const StudioLights: React.FC<{
  target?: [number, number, number];
  radius?: number;
  keyIntensity?: number;
  rim?: number;
  fill?: number;
  keyColor?: string;
  rimColor?: string;
  shadowSize?: number;
}> = ({target = [0, 0, 0], radius = 3, keyIntensity: keyI = 2.6, rim = 3.2, fill = 0.5, keyColor = '#FFE9C8', rimColor = '#7FC8FF', shadowSize = 2048}) => {
  const ref = useRef<THREE.DirectionalLight>(null);
  const [tx, ty, tz] = target;
  useLayoutEffect(() => {
    const l = ref.current;
    if (!l) return;
    l.target.position.set(tx, ty, tz);
    l.target.updateMatrixWorld();
    const c = l.shadow.camera;
    c.left = c.bottom = -radius;
    c.right = c.top = radius;
    c.near = 0.1;
    c.far = radius * 8;
    c.updateProjectionMatrix();
    l.shadow.bias = -0.0002;
    l.shadow.normalBias = 0.012;
    l.shadow.radius = 5;
  }, [tx, ty, tz, radius]);
  return (
    <>
      <directionalLight ref={ref} castShadow color={keyColor} intensity={keyI} position={[tx + radius * 0.9, ty + radius * 1.6, tz + radius * 1.1]} shadow-mapSize={[shadowSize, shadowSize]} />
      <directionalLight color={rimColor} intensity={rim} position={[tx - radius * 1.4, ty + radius * 0.9, tz - radius * 1.6]} />
      <directionalLight color="#BFD0FF" intensity={fill} position={[tx - radius * 0.6, ty + radius * 0.3, tz + radius * 1.8]} />
      <hemisphereLight args={['#33415F', '#07090F', 0.35]} />
    </>
  );
};

/** 接陰影的地面（只顯示陰影與微弱反射，不搶主體）。 */
export const ShadowFloor: React.FC<{y?: number; size?: number; color?: string; opacity?: number; reflect?: boolean}> = ({y = 0, size = 40, color = '#0B101C', opacity = 1, reflect = false}) => (
  <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, y, 0]} receiveShadow>
    <planeGeometry args={[size, size]} />
    <meshStandardMaterial color={color} roughness={reflect ? 0.42 : 0.95} metalness={reflect ? 0.35 : 0} transparent={opacity < 1} opacity={opacity} envMapIntensity={0.6} />
  </mesh>
);
