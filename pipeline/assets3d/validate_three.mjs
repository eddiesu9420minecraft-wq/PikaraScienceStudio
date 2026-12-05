// Loads every GLB listed in public/assets/models/manifest.json with three.js GLTFLoader (Node, minimal DOM shims)
// and verifies that parts / extras, animation clips and morph targets survive the export.
//   node assets3d/validate_three.mjs
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const modelsDir = path.resolve(here, '..', 'public', 'assets', 'models');

// --- shims: GLTFLoader only needs an <img> that "loads" and object URLs
class FakeImage {
  constructor() { this.listeners = {}; this.width = 4; this.height = 4; }
  addEventListener(t, fn) { (this.listeners[t] ||= []).push(fn); }
  removeEventListener() {}
  set src(v) { this._src = v; setTimeout(() => (this.listeners.load || []).forEach((f) => f({})), 0); }
  get src() { return this._src; }
}
globalThis.self = globalThis;
globalThis.document = {createElementNS: () => new FakeImage()};
if (!URL.createObjectURL) URL.createObjectURL = () => 'blob:fake';
URL.createObjectURL = () => 'blob:fake';
URL.revokeObjectURL = () => {};

const THREE = await import('three');
const {GLTFLoader} = await import('three/examples/jsm/loaders/GLTFLoader.js');

const manifest = JSON.parse(fs.readFileSync(path.join(modelsDir, 'manifest.json'), 'utf8'));
let failed = 0;
const load = (file) =>
  new Promise((resolve, reject) => {
    const buf = fs.readFileSync(path.join(modelsDir, file));
    new GLTFLoader().parse(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength), '', resolve, reject);
  });

for (const [id, e] of Object.entries(manifest.models)) {
  for (const file of [e.file, ...(e.lods || []).map((l) => l.file)]) {
    const problems = [];
    let gltf;
    try {
      gltf = await load(file);
    } catch (err) {
      console.log(`FAIL ${file}: ${err.message}`);
      failed++;
      continue;
    }
    const scene = gltf.scene;
    for (const p of e.parts) {
      const o = scene.getObjectByName(p.name);
      if (!o) { problems.push(`missing node ${p.name}`); continue; }
      if (e.category !== 'character') {
        const ex = o.userData.explode;
        if (!Array.isArray(ex) || ex.length !== 3) problems.push(`${p.name}: no userData.explode`);
        if (o.userData.order !== p.order) problems.push(`${p.name}: userData.order ${o.userData.order} != ${p.order}`);
        if (!!o.userData.micro !== !!p.micro) problems.push(`${p.name}: micro flag mismatch`);
        if (o.parent !== scene) problems.push(`${p.name}: not a top-level node`);
      }
    }
    // rest-pose orientation of the gaze nodes (checked before any clip is applied)
    const restQuat = {};
    scene.updateMatrixWorld(true);
    for (const n of ['pupil_L', 'pupil_R']) {
      const o = scene.getObjectByName(n);
      if (o) { restQuat[n] = new THREE.Quaternion(); o.getWorldQuaternion(restQuat[n]); }
    }
    const clips = gltf.animations.map((a) => a.name);
    for (const c of e.animations) {
      const clip = gltf.animations.find((a) => a.name === c);
      if (!clip) { problems.push(`missing clip ${c}`); continue; }
      if (!(clip.duration > 0)) problems.push(`clip ${c} has zero duration`);
      const mixer = new THREE.AnimationMixer(scene);
      mixer.clipAction(clip).play();
      mixer.setTime(clip.duration * 0.5);
      scene.updateMatrixWorld(true);
    }
    for (const [node, names] of Object.entries(e.morphs || {})) {
      const o = scene.getObjectByName(node);
      const meshes = [];
      o?.traverse((m) => { if (m.isMesh && m.morphTargetDictionary) meshes.push(m); });
      if (!meshes.length) { problems.push(`${node}: no morph mesh`); continue; }
      for (const n of names) if (!meshes.every((m) => n in m.morphTargetDictionary)) problems.push(`${node}: morph ${n} missing`);
    }
    let tris = 0, skinned = 0;
    scene.traverse((m) => {
      if (m.isMesh) {
        const g = m.geometry;
        tris += (g.index ? g.index.count : g.attributes.position.count) / 3;
        if (m.isSkinnedMesh) skinned++;
        if (!g.attributes.normal) problems.push(`${m.name}: no normals`);
      }
    });
    if (e.category === 'character') {
      if (!skinned) problems.push('no SkinnedMesh');
      for (const n of ['pupil_L', 'pupil_R', 'eye_L', 'eye_R', 'mouth']) {
        const o = scene.getObjectByName(n);
        if (!o) { problems.push(`missing ${n}`); continue; }
        if (n.startsWith('pupil')) {
          const q = restQuat[n];
          if (Math.abs(q.w) < 0.999) problems.push(`${n}: world rotation not identity (${q.toArray().map((v) => v.toFixed(3))})`);
        }
      }
    }
    const status = problems.length ? 'FAIL' : 'ok  ';
    if (problems.length) failed++;
    console.log(`${status} ${file.padEnd(22)} tris=${String(Math.round(tris)).padStart(6)} clips=[${clips.join(',')}] skinned=${skinned}` +
      (problems.length ? `\n     ${problems.join('\n     ')}` : ''));
  }
}
process.exit(failed ? 1 : 0);
