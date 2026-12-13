import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { RGBELoader } from 'three/addons/loaders/RGBELoader.js';
import { XRControllerModelFactory } from 'three/addons/webxr/XRControllerModelFactory.js';
import { computeBoundsTree, acceleratedRaycast } from 'three-mesh-bvh';

THREE.BufferGeometry.prototype.computeBoundsTree = computeBoundsTree;
THREE.Mesh.prototype.raycast = acceleratedRaycast;

const Q = new URLSearchParams(location.search);
const $ = (s) => document.querySelector(s);
const bar = $('#bar i'), lt = $('#lt');

// ------------------------------------------------------------------ renderer, rig
const renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: 'high-performance' });
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
renderer.setSize(innerWidth, innerHeight);
renderer.toneMapping = THREE.NoToneMapping;
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.xr.enabled = true;
renderer.xr.setReferenceSpaceType('local-floor');
renderer.xr.setFoveation(0.6);
document.body.prepend(renderer.domElement);

const scene = new THREE.Scene();
scene.background = new THREE.Color(0x0e0d0c);
const camera = new THREE.PerspectiveCamera(70, innerWidth / innerHeight, 0.05, 400);
const rig = new THREE.Group();
const VERSION = 1;
let fakeXR = false;                                  // test harness: behave as in VR with the camera as the tracked head
const inXR = () => renderer.xr.isPresenting || fakeXR;
rig.add(camera);
scene.add(rig);
camera.position.set(0, 1.6, 0);

// ------------------------------------------------------------------ loading
const files = { scene: 'scene.json' };
const progress = {};
function setProgress(key, frac) {
  progress[key] = frac;
  const v = Object.values(progress);
  const f = v.reduce((a, b) => a + b, 0) / Math.max(v.length, 1);
  bar.style.width = (f * 100).toFixed(1) + '%';
}
const onp = (key) => (e) => { if (e.total) setProgress(key, e.loaded / e.total); };

const S = await (await fetch(files.scene)).json();
if (S.title) { document.title = S.title; const h1 = document.querySelector('#top h1'); if (h1) h1.textContent = S.title; }
const texLoader = new THREE.TextureLoader();
const hdrLoader = new RGBELoader().setDataType(THREE.HalfFloatType);

function loadTex(url, srgb) {
  progress[url] = 0;
  return new Promise((res, rej) => texLoader.load(url, (t) => {
    t.flipY = false;
    t.colorSpace = srgb ? THREE.SRGBColorSpace : THREE.NoColorSpace;
    t.anisotropy = renderer.capabilities.getMaxAnisotropy();
    setProgress(url, 1);
    res(t);
  }, onp(url), rej));
}
function loadHDR(url, mips) {
  progress[url] = 0;
  return new Promise((res, rej) => hdrLoader.load(url, (t) => {
    t.flipY = false;
    t.colorSpace = THREE.NoColorSpace;
    t.magFilter = THREE.LinearFilter;
    t.minFilter = mips ? THREE.LinearMipmapLinearFilter : THREE.LinearFilter;
    t.generateMipmaps = !!mips;
    t.wrapS = mips ? THREE.RepeatWrapping : THREE.ClampToEdgeWrapping;
    t.wrapT = THREE.ClampToEdgeWrapping;
    t.needsUpdate = true;
    setProgress(url, 1);
    res(t);
  }, onp(url), rej));
}
progress.glb = 0;
const gltfP = new Promise((res, rej) => new GLTFLoader().load(S.glb || 'model.glb', res, onp('glb'), rej));
const lutP = fetch('lut.bin').then((r) => r.arrayBuffer());
const [gltf, albedo, backplate, lutBuf, ...rest] = await Promise.all([
  gltfP, loadTex(S.albedo, true), S.backplate ? loadTex(S.backplate, true) : Promise.resolve(null), lutP,
  ...S.lightmaps.map((u) => loadHDR(u, false)),
]);
const lightmaps = rest.slice(0, S.lightmaps.length);
const envs = [];
lt.textContent = 'تجهيز المشهد…';

const EVOFF = S.exposure_offset || 0;      // small global match to the Cycles stills
// ------------------------------------------------------------------ shared uniforms
const N = S.lut.N;
const lut = new THREE.Data3DTexture(new Uint8Array(lutBuf), N, N, N);
lut.format = THREE.RGBAFormat;
lut.type = THREE.UnsignedByteType;
lut.minFilter = lut.magFilter = THREE.LinearFilter;
lut.wrapS = lut.wrapT = lut.wrapR = THREE.ClampToEdgeWrapping;
lut.unpackAlignment = 1;
lut.needsUpdate = true;

const M = S.materials;
const md = new Float32Array(4 * 4 * M.length);
M.forEach((m, i) => {
  md.set([...m.alb, m.textured], (i * 4 + 0) * 4);
  md.set([...m.emit, m.opacity], (i * 4 + 1) * 4);
  md.set([...m.spec, m.rough], (i * 4 + 2) * 4);
  md.set([m.sheen, m.kind, 0, 0], (i * 4 + 3) * 4);
});
const matTex = new THREE.DataTexture(md, 4, M.length, THREE.RGBAFormat, THREE.FloatType);
matTex.needsUpdate = true;

const wbM = (k) => {
  let m = S.wb[String(k)];
  if (!m) {                                         // nearest measured temperature
    const ks = Object.keys(S.wb).map(Number);
    m = S.wb[String(ks.reduce((a, b) => (Math.abs(b - k) < Math.abs(a - k) ? b : a), ks[0]))];
  }
  return new THREE.Matrix3().set(...m[0], ...m[1], ...m[2]);
};
const G = {
  lut: { value: lut }, lutRange: { value: new THREE.Vector2(S.lut.evmin, S.lut.evmax) }, lutN: { value: N },
  wbMat: { value: wbM(S.zones[0].wb) }, exposureMul: { value: 1.0 }, matTex: { value: matTex },
  linearOut: { value: 0 }, envScale: { value: 1 },
};

const COMMON = /* glsl */`
precision highp float;
precision highp sampler3D;
uniform sampler3D lut; uniform vec2 lutRange; uniform float lutN;
uniform mat3 wbMat; uniform float exposureMul; uniform float linearOut; uniform float envScale;
vec3 srgbToLinear(vec3 c){ return mix(c / 12.92, pow((c + 0.055) / 1.055, vec3(2.4)), step(vec3(0.04045), c)); }
vec3 viewTransform(vec3 col){            // Blender: white balance -> exposure -> AgX Medium High Contrast
  if (linearOut > 0.5) return col / envScale; // reflection capture keeps scene-linear light
  vec3 c = wbMat * col * exposureMul;
  vec3 t = clamp((log2(max(c, vec3(1e-10)) / 0.18) - lutRange.x) / (lutRange.y - lutRange.x), 0.0, 1.0);
  return srgbToLinear(texture(lut, t * ((lutN - 1.0) / lutN) + 0.5 / lutN).rgb);
}`;

const STD_VERT = /* glsl */`
attribute float _mat;
uniform sampler2D matTex;
varying vec2 vUv0; varying vec2 vUv1; varying vec3 vN; varying vec3 vW;
flat varying vec4 vA; flat varying vec4 vE; flat varying vec4 vS; flat varying vec4 vX;
void main(){
  int m = int(_mat + 0.5);
  vA = texelFetch(matTex, ivec2(0, m), 0); vE = texelFetch(matTex, ivec2(1, m), 0);
  vS = texelFetch(matTex, ivec2(2, m), 0); vX = texelFetch(matTex, ivec2(3, m), 0);
  vUv0 = uv;
#ifdef USE_UV1
  vUv1 = uv1;
#else
  vUv1 = vec2(0.0);
#endif
  vec4 w = modelMatrix * vec4(position, 1.0);
  vW = w.xyz; vN = normalize(mat3(modelMatrix) * normal);
  gl_Position = projectionMatrix * viewMatrix * w;
}`;

const STD_FRAG = COMMON + /* glsl */`
uniform sampler2D albedoMap; uniform sampler2D lightMap; uniform float hasLightmap;
uniform samplerCube envMap; uniform float envLod; uniform float hasEnv;
uniform vec3 boxMin; uniform vec3 boxMax; uniform vec3 probePos;
varying vec2 vUv0; varying vec2 vUv1; varying vec3 vN; varying vec3 vW;
flat varying vec4 vA; flat varying vec4 vE; flat varying vec4 vS; flat varying vec4 vX;
const float PI = 3.141592653589793;
vec3 boxDir(vec3 R, vec3 P){
  if (any(lessThan(P, boxMin - 0.05)) || any(greaterThan(P, boxMax + 0.05))) return R;
  vec3 a = (boxMax - P) / R, b = (boxMin - P) / R;
  vec3 f = max(a, b);
  float t = min(min(f.x, f.y), f.z);
  return P + R * t - probePos;
}
void main(){
  vec3 N = normalize(vN);
  if (!gl_FrontFacing) N = -N;
  vec3 V = normalize(cameraPosition - vW);
  float NdV = clamp(dot(N, V), 0.0, 1.0);
  vec3 alb = vA.rgb;
  if (vA.a > 0.5) alb *= texture2D(albedoMap, vUv0).rgb;
  vec3 E = hasLightmap > 0.5 ? texture2D(lightMap, vUv1).rgb : vec3(0.0);
  vec3 col = alb * E + vE.rgb;
  col += E * vX.x * 0.18 * pow(1.0 - NdV, 4.0);                 // cloth sheen
  float alpha = vE.a;
  vec3 F0 = vS.rgb; float rough = vS.a;
  if (hasEnv > 0.5 && max(F0.r, max(F0.g, F0.b)) > 0.002) {
    vec3 R = reflect(-V, N);
    vec3 d = boxDir(R, vW);
    float lod = rough < 0.05 ? 0.0 : envLod * sqrt(rough);     // mirrors stay sharp
    vec3 env = textureLod(envMap, d, lod).rgb * envScale;
    vec3 F = F0 + (max(vec3(1.0 - rough), F0) - F0) * pow(1.0 - NdV, 5.0);
    col += env * F * (1.0 - 0.6 * rough);
    if (vX.y > 2.5) alpha = clamp(0.05 + F.g * 1.6, 0.0, 0.85);    // glass: mostly see-through, reflective at grazing angles
  }
  gl_FragColor = vec4(viewTransform(col), alpha);
  #include <colorspace_fragment>
}`;

const BP_FRAG = COMMON + /* glsl */`
uniform sampler2D map; uniform float strength; varying vec2 vUv0;
void main(){ gl_FragColor = vec4(viewTransform(texture2D(map, vUv0).rgb * strength), 1.0);
  #include <colorspace_fragment>
}`;
const BP_VERT = /* glsl */`varying vec2 vUv0; void main(){ vUv0 = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`;

// ------------------------------------------------------------------ materials per batch
const raycastTargets = [];
const collideTargets = [];
const stdMats = [];
let navMesh = null;
const zoneBoxes = S.zones.map((z) => new THREE.Box3(new THREE.Vector3(...z.min), new THREE.Vector3(...z.max)));
gltf.scene.traverse((o) => {
  if (!o.isMesh) return;
  const ex = o.userData || {};
  if (ex.kind === 'nav') {
    navMesh = o; o.visible = false; o.material = new THREE.MeshBasicMaterial();
    o.geometry.computeBoundsTree(); return;
  }
  if (ex.kind === 'backplate') {
    o.material = new THREE.ShaderMaterial({ vertexShader: BP_VERT, fragmentShader: BP_FRAG, side: THREE.DoubleSide,
      uniforms: { ...G, map: { value: backplate }, strength: { value: S.backplate_strength } }, toneMapped: false });
    o.frustumCulled = false; o.renderOrder = -1; return;
  }
  const z = ex.zone >= 0 ? ex.zone : 0;
  const zone = S.zones[z];
  const hasLM = ex.kind === 'std' && o.geometry.attributes.uv1 !== undefined;
  const mat = new THREE.ShaderMaterial({
    vertexShader: STD_VERT, fragmentShader: STD_FRAG, toneMapped: false,
    defines: hasLM ? { USE_UV1: '' } : {},
    uniforms: { ...G, albedoMap: { value: albedo }, lightMap: { value: lightmaps[Math.max(ex.lm, 0)] },
      hasLightmap: { value: hasLM ? 1 : 0 }, envMap: { value: null }, hasEnv: { value: 0 },
      envLod: { value: 5 },
      boxMin: { value: new THREE.Vector3(...zone.min) }, boxMax: { value: new THREE.Vector3(...zone.max) },
      probePos: { value: new THREE.Vector3(...zone.probe) } },
    transparent: ex.blend === 1, depthWrite: ex.blend !== 1, side: ex.blend === 1 ? THREE.DoubleSide : THREE.FrontSide,
  });
  o.material = mat;
  stdMats.push({ mat, zone: z, wantsEnv: ex.kind === 'std' });
  if (ex.blend === 1) o.renderOrder = 2;
  if (ex.kind === 'std' && ex.blend !== 1) { o.geometry.computeBoundsTree(); raycastTargets.push(o); collideTargets.push(o); }
  else if (ex.blend === 1) { o.geometry.computeBoundsTree(); collideTargets.push(o); }
});
scene.add(gltf.scene);

// ------------------------------------------------------------------ reflection probes, captured on the device from the baked scene
{
  const gl = renderer.getContext();
  const halfOK = renderer.extensions.has('EXT_color_buffer_float') || renderer.extensions.has('EXT_color_buffer_half_float');
  G.envScale.value = halfOK ? 1 : 8;
  G.linearOut.value = 1;
  const MIRRORS = new Set(['ensuite', 'guest_bath', 'master_lobby']);
  S.zones.forEach((z, i) => {
    const size = MIRRORS.has(z.name) ? 512 : 256;
    const rt = new THREE.WebGLCubeRenderTarget(size, { type: halfOK ? THREE.HalfFloatType : THREE.UnsignedByteType,
      generateMipmaps: true, minFilter: THREE.LinearMipmapLinearFilter, magFilter: THREE.LinearFilter });
    const cc = new THREE.CubeCamera(0.05, 200, rt);
    cc.position.set(...z.probe);
    scene.add(cc);
    cc.update(renderer, scene);
    scene.remove(cc);
    envs[i] = { tex: rt.texture, lod: Math.log2(size) };
  });
  G.linearOut.value = 0;
  for (const s of stdMats) {
    s.mat.uniforms.envMap.value = envs[s.zone].tex;
    s.mat.uniforms.envLod.value = envs[s.zone].lod - 1;
    s.mat.uniforms.hasEnv.value = s.wantsEnv ? 1 : 0;
  }
}
renderer.compile(scene, camera);

// ------------------------------------------------------------------ rooms, exposure adaptation
let evNow = S.zones[0].exposure, wbNow = wbM(S.zones[0].wb), zoneNow = -1;
const head = new THREE.Vector3();
function zoneAt(p) {
  for (let i = 0; i < zoneBoxes.length; i++) {
    const b = zoneBoxes[i];
    if (p.x >= b.min.x && p.x <= b.max.x && p.z >= b.min.z && p.z <= b.max.z) return i;
  }
  return zoneNow < 0 ? 0 : zoneNow;
}
function adapt(dt) {
  if (lockExposure) return;
  camera.getWorldPosition(head);
  const zi = zoneAt(head);
  if (zi !== zoneNow) { zoneNow = zi; $('#room').textContent = ''; }
  const z = S.zones[zi];
  const k = 1 - Math.exp(-dt / 0.6);
  evNow += (z.exposure - evNow) * k;
  const tgt = wbM(z.wb).elements;
  const e = wbNow.elements;
  for (let i = 0; i < 9; i++) e[i] += (tgt[i] - e[i]) * k;
  G.exposureMul.value = Math.pow(2, evNow + EVOFF);
  G.wbMat.value.copy(wbNow);
}

// ------------------------------------------------------------------ spots
const spotsEl = $('#spots');
let spotIdx = S.start;
function yawFor(deg) { const a = THREE.MathUtils.degToRad(deg); return Math.atan2(-Math.cos(a), Math.sin(a)); }
let yaw = 0, pitch = 0;
function goSpot(i) {
  spotIdx = (i + S.spots.length) % S.spots.length;
  const s = S.spots[spotIdx];
  if (inXR()) {
    const hq = new THREE.Quaternion(); camera.getWorldQuaternion(hq);
    const he = new THREE.Euler().setFromQuaternion(hq, 'YXZ');
    rig.rotation.y += yawFor(s.yaw) - he.y;
    rig.updateMatrixWorld(true);
    camera.getWorldPosition(head);
    rig.position.x += s.pos[0] - head.x; rig.position.z += s.pos[2] - head.z; rig.position.y = s.pos[1];
    showLabel(s.name);
  } else {
    rig.position.set(s.pos[0], s.pos[1], s.pos[2]); rig.rotation.set(0, 0, 0);
    yaw = yawFor(s.yaw); pitch = -0.05; camera.rotation.set(pitch, yaw, 0, 'YXZ');
  }
  vel.set(0, 0); turnVel = 0;
  [...spotsEl.children].forEach((b, j) => b.classList.toggle('on', j === spotIdx));
  $('#room').textContent = s.name;
}
S.spots.forEach((s, i) => {
  const b = document.createElement('button');
  b.textContent = s.name; b.onclick = () => goSpot(i);
  spotsEl.append(b);
});

// floating room name inside VR
const labelCanvas = document.createElement('canvas'); labelCanvas.width = 1024; labelCanvas.height = 160;
const labelTex = new THREE.CanvasTexture(labelCanvas); labelTex.colorSpace = THREE.SRGBColorSpace;
const label = new THREE.Mesh(new THREE.PlaneGeometry(0.9, 0.14), new THREE.MeshBasicMaterial({ map: labelTex, transparent: true, depthTest: false, toneMapped: false }));
label.renderOrder = 10; label.visible = false; scene.add(label);
let labelT = 0;
function showLabel(text) {
  const c = labelCanvas.getContext('2d');
  c.clearRect(0, 0, 1024, 160);
  c.fillStyle = 'rgba(14,13,12,0.72)'; c.beginPath(); c.roundRect(212, 20, 600, 120, 60); c.fill();
  c.fillStyle = '#f3efe8'; c.font = '600 64px "IBM Plex Sans Arabic", system-ui, sans-serif';
  c.textAlign = 'center'; c.textBaseline = 'middle'; c.direction = 'rtl'; c.fillText(text, 512, 84);
  labelTex.needsUpdate = true; label.visible = true; labelT = 2.5;
}

// ------------------------------------------------------------------ VR controllers: walk with the sticks, teleport with the trigger
// Left stick: walk (forward, back, sideways) in the direction you look. Right stick: forward/back walks too,
// left/right turns 30 degrees. Trigger: point at the floor and release to jump there. A/X next room, B/Y previous.
const UP = new THREE.Vector3(0, 1, 0), DOWN = new THREE.Vector3(0, -1, 0);
const WALK_SPEED = 1.6, STICK_DEAD = 0.18, BODY_R = 0.22, STEP_UP = 0.3;
const TURN_SPEED = THREE.MathUtils.degToRad(90);     // smooth turn at full stick, per second
let smoothTurn = true, turnVel = 0;
try { if (localStorage.getItem('apt-turn') === 'snap') smoothTurn = false; } catch (e) {}
const PROBE_H = [0.25, 0.6, 1.0, 1.45];             // obstacle probes above the floor: low furniture, tables, walls
const PROBE_A = [0, 0.45, -0.45];                    // straight ahead and to both sides, so corners are not clipped
const raycaster = new THREE.Raycaster(); raycaster.firstHitOnly = true;
const probeRay = new THREE.Raycaster(); probeRay.firstHitOnly = true;
const navRay = new THREE.Raycaster(); navRay.firstHitOnly = true;
const ring = new THREE.Mesh(new THREE.RingGeometry(0.16, 0.22, 40).rotateX(-Math.PI / 2),
  new THREE.MeshBasicMaterial({ color: 0xd9b27c, transparent: true, opacity: 0.9, depthTest: false, toneMapped: false }));
ring.renderOrder = 9; ring.visible = false; scene.add(ring);
function floorHit(origin, dir) {
  raycaster.set(origin, dir); raycaster.far = 30;
  const hits = raycaster.intersectObjects(raycastTargets, false);
  const nav = raycaster.intersectObject(navMesh, false);
  if (!nav.length) return null;
  if (hits.length && hits[0].distance < nav[0].distance - 0.04) return null;
  return nav[0].point;
}
const pO = new THREE.Vector3(), pD = new THREE.Vector3(), hitN = new THREE.Vector3(), tN = new THREE.Vector3();
function navY(x, z, near) {                         // walkable floor height under (x, z), or null
  pO.set(x, near + 0.6, z); navRay.set(pO, DOWN); navRay.far = 1.2;
  const h = navRay.intersectObject(navMesh, false);
  return h.length ? h[0].point.y : null;
}
function obstacle(x, z, floor, dx, dz, reach) {    // nearest obstacle distance along (dx, dz); fills hitN
  let best = Infinity;
  for (const h of PROBE_H) for (const a of PROBE_A) {
    const c = Math.cos(a), s = Math.sin(a);
    pD.set(dx * c - dz * s, 0, dx * s + dz * c);
    pO.set(x, floor + h, z);
    probeRay.set(pO, pD); probeRay.far = reach;
    const hit = probeRay.intersectObjects(collideTargets, false)[0];
    if (hit && hit.face) {
      const d = hit.distance * c;                    // distance measured along the walking direction
      if (d < best) {
        tN.copy(hit.face.normal).transformDirection(hit.object.matrixWorld); tN.y = 0;
        if (tN.lengthSq() < 1e-6) tN.set(-dx, 0, -dz);
        tN.normalize();
        if (tN.x * dx + tN.z * dz > 0) tN.negate();  // back faces: make the normal face the walker
        if (a !== 0 && tN.x * dx + tN.z * dz > -0.25) continue;   // a wall running alongside is not in the way
        best = d; hitN.copy(tN);
      }
    }
  }
  return best;
}
const vel = new THREE.Vector2();
const diag = { ix: 0, iy: 0, d: Infinity, go: 0, note: '' };
const fwdV = new THREE.Vector3(), headQ = new THREE.Quaternion();
// move the body by (mx, mz) in world space, stopping BODY_R short of obstacles and sliding along them
function moveBody(mx, mz) {
  camera.getWorldPosition(head);
  let floor = navY(head.x, head.z, rig.position.y);
  if (floor === null) floor = rig.position.y;
  for (let attempt = 0; attempt < 3; attempt++) {
    const l = Math.hypot(mx, mz);
    if (l < 1e-5) return;
    const dx = mx / l, dz = mz / l;
    const d = obstacle(head.x, head.z, floor, dx, dz, l + BODY_R + 0.05);
    let go = Math.min(l, Math.max(0, d - BODY_R));
    if (attempt === 0) { diag.d = d; diag.go = go; diag.note = go > 1e-5 ? 'ok' : 'blocked'; }
    if (go > 1e-5) {
      const ny = navY(head.x + dx * go, head.z + dz * go, floor);
      if (ny !== null && ny - floor < STEP_UP && floor - ny < 0.5) {
        rig.position.x += dx * go; rig.position.z += dz * go;
        head.x += dx * go; head.z += dz * go; floor = ny;
      } else {
        go = 0;                                      // no floor there: treat the edge like a wall
        if (attempt === 0) diag.note = 'no floor';
        hitN.set(-dx, 0, -dz);
        if (d === Infinity) {                        // open edge: slide along whichever axis still has floor
          const sx = navY(head.x + mx, head.z, floor), sz = navY(head.x, head.z + mz, floor);
          if (sx !== null && Math.abs(mx) > Math.abs(mz)) { mz = 0; continue; }
          if (sz !== null) { mx = 0; continue; }
          if (sx !== null) { mz = 0; continue; }
          return;
        }
      }
    }
    const rest = l - go;
    if (rest < 1e-4 || d === Infinity) break;
    // slide: keep only the part of the remaining move that runs along the obstacle
    let rx = dx * rest, rz = dz * rest;
    const into = rx * hitN.x + rz * hitN.z;
    if (into < 0) { rx -= into * hitN.x; rz -= into * hitN.z; }
    mx = rx; mz = rz;
  }
  const k = 1 - Math.exp(-1 / 6);
  rig.position.y += ((floor === null ? rig.position.y : floor) - rig.position.y) * k;
}
function walk(dt, ix, iy) {                          // ix: right (+), iy: forward (+), both -1..1
  camera.getWorldQuaternion(headQ);
  fwdV.set(0, 0, -1).applyQuaternion(headQ); fwdV.y = 0;
  if (fwdV.lengthSq() < 1e-6) fwdV.set(0, 0, -1);
  fwdV.normalize();
  const tx = (-fwdV.z * ix + fwdV.x * iy) * WALK_SPEED, tz = (fwdV.x * ix + fwdV.z * iy) * WALK_SPEED;
  const k = 1 - Math.exp(-dt / 0.12);              // ease in and out
  vel.x += (tx - vel.x) * k; vel.y += (tz - vel.y) * k;
  if (Math.hypot(vel.x, vel.y) < 0.01 && !ix && !iy) { vel.set(0, 0); return; }
  moveBody(vel.x * dt, vel.y * dt);
}
function stick(v) {                                   // dead zone and a gentle response curve
  const a = Math.abs(v);
  if (a < STICK_DEAD) return 0;
  return Math.sign(v) * Math.pow(Math.min(1, (a - STICK_DEAD) / (1 - STICK_DEAD)), 1.5);
}
function turnBy(ang) {
  if (inXR()) {
    camera.getWorldPosition(head);
    rig.position.sub(head).applyAxisAngle(UP, ang).add(head);
    rig.rotation.y += ang;
  } else { yaw += ang; camera.rotation.set(pitch, yaw, 0, 'YXZ'); }
}
function teleportTo(t) {                             // put the head (not the play-space centre) on the target
  camera.getWorldPosition(head);
  rig.position.x += t.x - head.x; rig.position.z += t.z - head.z; rig.position.y = t.y;
  vel.set(0, 0);
}
const ctrlFactory = new XRControllerModelFactory();
const controllers = [0, 1].map((i) => {
  const c = renderer.xr.getController(i);
  const line = new THREE.Line(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(), new THREE.Vector3(0, 0, -1)]),
    new THREE.LineBasicMaterial({ color: 0xd9b27c, toneMapped: false }));
  line.scale.z = 5; line.visible = false; c.add(line);
  c.userData = { aiming: false, line, target: null, turnReady: true, btn: [false, false], hand: i === 0 ? 'left' : 'right' };
  c.addEventListener('selectstart', () => { c.userData.aiming = true; line.visible = true; });
  c.addEventListener('selectend', () => {
    c.userData.aiming = false; line.visible = false; ring.visible = false;
    if (c.userData.target) teleportTo(c.userData.target);
  });
  c.addEventListener('connected', (e) => {
    c.userData.gamepad = e.data.gamepad;
    if (e.data.handedness === 'left' || e.data.handedness === 'right') c.userData.hand = e.data.handedness;
  });
  c.addEventListener('disconnected', () => { c.userData.gamepad = null; c.userData.aiming = false; line.visible = false; });
  rig.add(c);
  const grip = renderer.xr.getControllerGrip(i);
  grip.add(ctrlFactory.createControllerModel(grip));
  rig.add(grip);
  return c;
});
const tmpO = new THREE.Vector3(), tmpD = new THREE.Vector3(), tmpQ = new THREE.Quaternion();
// pads: [{hand, axes: [x, y], buttons: {a, b}}] read from the XR controllers, or simulated in tests
function readPads() {
  const out = [];
  for (const c of controllers) {
    const gp = c.userData.gamepad;
    if (!gp) continue;
    const ax = gp.axes.length >= 4 ? [gp.axes[2], gp.axes[3]] : [gp.axes[0] || 0, gp.axes[1] || 0];
    out.push({ c, hand: c.userData.hand, axes: ax,
      a: !!(gp.buttons[4] && gp.buttons[4].pressed), b: !!(gp.buttons[5] && gp.buttons[5].pressed),
      click: !!(gp.buttons[3] && gp.buttons[3].pressed), n: gp.axes.length, map: gp.mapping });
  }
  return out;
}
let simPads = null;                                    // test hook: simulated sticks outside VR
function updateControllers(dt) {
  for (const c of controllers) {
    const u = c.userData;
    if (!u.aiming) continue;
    c.getWorldPosition(tmpO); c.getWorldQuaternion(tmpQ);
    tmpD.set(0, 0, -1).applyQuaternion(tmpQ);
    const p = floorHit(tmpO, tmpD);
    u.target = p ? p.clone() : null;
    ring.visible = !!p; if (p) ring.position.copy(p).y += 0.01;
    u.line.scale.z = p ? tmpO.distanceTo(p) : 5;
    u.line.material.color.set(p ? 0xd9b27c : 0x8a8178);
  }
  const pads = simPads || readPads();
  let ix = 0, iy = 0, tr = 0;
  for (const p of pads) {
    const x = stick(p.axes[0]), y = -stick(p.axes[1]);
    const st = p.c ? p.c.userData : p;
    if (p.hand === 'left') { ix += x; iy += y; }
    else {
      iy += y;                                       // right stick forward/back walks as well
      if (smoothTurn) tr += x;
      else if (Math.abs(p.axes[0]) > 0.7 && st.turnReady !== false) { st.turnReady = false; turnBy(-Math.sign(p.axes[0]) * Math.PI / 6); }
      else if (Math.abs(p.axes[0]) < 0.3) st.turnReady = true;
    }
    const prev = st.btn || [false, false, false];
    if (p.a && !prev[0]) goSpot(spotIdx + 1);
    if (p.b && !prev[1]) goSpot(spotIdx - 1);
    if (p.click && !prev[2]) {
      if (p.hand === 'left') { dbg3d.visible = !dbg3d.visible; dbgT = 0; }      // left stick press: diagnostics
      else {                                                                      // right stick press: turning style
        smoothTurn = !smoothTurn; turnVel = 0; st.turnReady = true;
        try { localStorage.setItem('apt-turn', smoothTurn ? 'smooth' : 'snap'); } catch (e) {}
        showLabel(smoothTurn ? 'دوران سلس' : 'دوران بخطوات 30°');
      }
    }
    st.btn = [p.a, p.b, !!p.click];
  }
  const m = Math.hypot(ix, iy); if (m > 1) { ix /= m; iy /= m; }
  diag.ix = ix; diag.iy = iy;
  // smooth turn: angular speed follows the stick with a short ease, so starts and stops are soft
  const tgt = -Math.max(-1, Math.min(1, tr)) * TURN_SPEED;
  turnVel += (tgt - turnVel) * (1 - Math.exp(-dt / 0.12));
  if (Math.abs(turnVel) > 0.002) turnBy(turnVel * dt); else turnVel = 0;
  walk(dt, ix, iy);
  if (dbg3d.visible && (dbgT -= dt) <= 0) { dbgT = 0.2; drawDiag(pads); }
}

// diagnostics panel: what the controllers report and why a step was refused
const dbgCanvas = document.createElement('canvas'); dbgCanvas.width = 1024; dbgCanvas.height = 400;
const dbgTex = new THREE.CanvasTexture(dbgCanvas); dbgTex.colorSpace = THREE.SRGBColorSpace;
const dbg3d = new THREE.Mesh(new THREE.PlaneGeometry(0.8, 0.3125), new THREE.MeshBasicMaterial({ map: dbgTex, transparent: true, depthTest: false, toneMapped: false }));
dbg3d.renderOrder = 11; dbg3d.visible = false; scene.add(dbg3d);
let dbgT = 0;
function drawDiag(pads) {
  const c = dbgCanvas.getContext('2d');
  c.clearRect(0, 0, 1024, 400); c.fillStyle = 'rgba(0,0,0,0.8)'; c.fillRect(0, 0, 1024, 400);
  c.fillStyle = '#b8f28c'; c.font = '30px monospace'; c.textAlign = 'left'; c.textBaseline = 'alphabetic'; c.direction = 'ltr';
  camera.getWorldPosition(head);
  const f = (v) => (v >= 0 ? '+' : '') + v.toFixed(2);
  const lines = ['v' + VERSION + '  controllers: ' + pads.length + '  zone: ' + S.zones[zoneNow < 0 ? 0 : zoneNow].name + '  turn: ' + (smoothTurn ? 'smooth' : 'snap'),
    ...pads.map((p) => p.hand + '  stick ' + f(p.axes[0]) + ' ' + f(p.axes[1]) + '  A/X ' + (+p.a) + ' B/Y ' + (+p.b) + '  axes ' + p.n + ' ' + (p.map || '-')),
    'head ' + f(head.x) + ' ' + f(-head.z) + '  floor ' + f(rig.position.y),
    'input ' + f(diag.ix) + ' ' + f(diag.iy) + '  obstacle ' + (diag.d === Infinity ? 'none' : diag.d.toFixed(2)) + '  step ' + diag.go.toFixed(3) + '  ' + diag.note];
  lines.forEach((l, i) => c.fillText(l, 24, 56 + i * 64));
  dbgTex.needsUpdate = true;
}

// in-VR help card, shown for a few seconds after entering VR
const helpCanvas = document.createElement('canvas'); helpCanvas.width = 1024; helpCanvas.height = 300;
const helpTex = new THREE.CanvasTexture(helpCanvas); helpTex.colorSpace = THREE.SRGBColorSpace;
const help3d = new THREE.Mesh(new THREE.PlaneGeometry(0.9, 0.264), new THREE.MeshBasicMaterial({ map: helpTex, transparent: true, depthTest: false, toneMapped: false }));
help3d.renderOrder = 10; help3d.visible = false; scene.add(help3d);
let helpT = 0;
function showHelp() {
  const c = helpCanvas.getContext('2d');
  c.clearRect(0, 0, 1024, 300);
  c.fillStyle = 'rgba(14,13,12,0.8)'; c.beginPath(); c.roundRect(24, 12, 976, 276, 40); c.fill();
  c.fillStyle = '#f3efe8'; c.textAlign = 'center'; c.textBaseline = 'middle'; c.direction = 'rtl';
  c.font = '600 46px "IBM Plex Sans Arabic", system-ui, sans-serif';
  c.fillText('العصا اليسار: امشِ في الاتجاه اللي تشوفه', 512, 70);
  c.fillText('العصا اليمين: يمين ويسار للدوران السلس', 512, 140);
  c.font = '500 40px "IBM Plex Sans Arabic", system-ui, sans-serif'; c.fillStyle = '#d9b27c';
  c.fillText('الزناد: انتقال سريع  ·  A / X: الغرفة التالية', 512, 210);
  c.font = '400 28px "IBM Plex Sans Arabic", system-ui, sans-serif'; c.fillStyle = '#a59d92';
  c.fillText('نسخة ' + VERSION + '  ·  اضغط العصا اليمين للدوران بخطوات  ·  اليسار لفحص الكنترولر', 512, 262);
  helpTex.needsUpdate = true; help3d.visible = true; helpT = 9;
}

// ------------------------------------------------------------------ desktop / phone controls
const keys = {};
addEventListener('keydown', (e) => { keys[e.code] = true; });
addEventListener('keyup', (e) => { keys[e.code] = false; });
let drag = null;
renderer.domElement.addEventListener('pointerdown', (e) => { drag = { x: e.clientX, y: e.clientY, moved: 0 }; });
addEventListener('pointerup', (e) => {
  if (drag && drag.moved < 6 && e.pointerType !== 'mouse') teleportScreen(e);
  drag = null;
});
addEventListener('pointermove', (e) => {
  if (!drag || inXR()) return;
  const dx = e.clientX - drag.x, dy = e.clientY - drag.y; drag.moved += Math.abs(dx) + Math.abs(dy);
  drag.x = e.clientX; drag.y = e.clientY;
  yaw += dx * 0.004; pitch = THREE.MathUtils.clamp(pitch + dy * 0.004, -1.3, 1.3);
  camera.rotation.set(pitch, yaw, 0, 'YXZ');
});
renderer.domElement.addEventListener('dblclick', teleportScreen);
function teleportScreen(e) {
  const ndc = new THREE.Vector2((e.clientX / innerWidth) * 2 - 1, -(e.clientY / innerHeight) * 2 + 1);
  raycaster.setFromCamera(ndc, camera);
  const p = floorHit(raycaster.ray.origin.clone(), raycaster.ray.direction.clone());
  if (p) { rig.position.set(p.x, p.y, p.z); vel.set(0, 0); }
}
function desktopMove(dt) {
  const f = (keys.KeyW || keys.ArrowUp ? 1 : 0) - (keys.KeyS || keys.ArrowDown ? 1 : 0);
  const s = (keys.KeyD || keys.ArrowRight ? 1 : 0) - (keys.KeyA || keys.ArrowLeft ? 1 : 0);
  if (!f && !s) return;
  const v = new THREE.Vector3(s, 0, -f).normalize().multiplyScalar(1.4 * dt).applyAxisAngle(new THREE.Vector3(0, 1, 0), yaw);
  rig.position.add(v);
}

// ------------------------------------------------------------------ VR button
const vrBtn = $('#vr');
if (navigator.xr && await navigator.xr.isSessionSupported('immersive-vr').catch(() => false)) {
  vrBtn.disabled = false; vrBtn.textContent = 'ادخل الواقع الافتراضي';
  vrBtn.onclick = async () => {
    const session = await navigator.xr.requestSession('immersive-vr', { optionalFeatures: ['local-floor', 'bounded-floor', 'layers'] });
    await renderer.xr.setSession(session);
    rig.position.set(0, 0, 0); rig.rotation.set(0, 0, 0); camera.position.set(0, 0, 0); camera.rotation.set(0, 0, 0);
    setTimeout(() => { goSpot(spotIdx); showHelp(); }, 50);
    session.addEventListener('end', () => { camera.position.set(0, 1.6, 0); goSpot(spotIdx); });
  };
} else {
  let framed = true; try { framed = window.self !== window.top; } catch (e) {}
  vrBtn.textContent = framed ? 'معاينة فقط — الواقع الافتراضي من رابط النظارة' : 'افتح هذا الرابط في متصفح النظارة لدخول الواقع الافتراضي';
}

// ------------------------------------------------------------------ loop
addEventListener('resize', () => { camera.aspect = innerWidth / innerHeight; camera.updateProjectionMatrix(); renderer.setSize(innerWidth, innerHeight); });
const clock = new THREE.Clock();
if (Q.has('spot')) spotIdx = +Q.get('spot');
goSpot(spotIdx);
evNow = S.zones[zoneAt(rig.position)].exposure; wbNow = wbM(S.zones[zoneAt(rig.position)].wb);
$('#load').remove();
window.__ready = true;
window.__info = () => ({ calls: renderer.info.render.calls, triangles: renderer.info.render.triangles,
  textures: renderer.info.memory.textures, geometries: renderer.info.memory.geometries });
let lockExposure = false;
window.__setCam = (p, q, fov, ev, wb) => {
  rig.position.set(0, 0, 0); rig.rotation.set(0, 0, 0);
  camera.position.set(p[0], p[1], p[2]); camera.quaternion.set(q[0], q[1], q[2], q[3]);
  camera.fov = fov; camera.updateProjectionMatrix();
  const zi = zoneAt(camera.position); zoneNow = zi;
  evNow = ev !== undefined ? ev : S.zones[zi].exposure; wbNow = wbM(wb !== undefined ? wb : S.zones[zi].wb);
  lockExposure = ev !== undefined;
  G.exposureMul.value = Math.pow(2, evNow + EVOFF); G.wbMat.value.copy(wbNow);
};
window.__walk = (pads, secs, step = 1 / 72) => {
  simPads = pads.map((p) => ({ ...p, a: !!p.a, b: !!p.b }));
  for (let t = 0; t < secs; t += step) updateControllers(step);
  simPads = null;
  camera.getWorldPosition(head);
  return [head.x, rig.position.y, head.z];
};
window.__fakeXR = (on, local, yawDeg) => {          // local: head position in play space; yawDeg: head yaw (0 = -z)
  fakeXR = on;
  if (on) { camera.position.set(local[0], local[1], local[2]); camera.rotation.set(0, THREE.MathUtils.degToRad(yawDeg), 0, 'YXZ'); }
};
window.__teleport = (x, z) => { const p = navY(x, -z, rig.position.y); if (p !== null) teleportTo(new THREE.Vector3(x, p, -z)); return p !== null; };
window.__pose = () => { camera.getWorldPosition(head); camera.getWorldQuaternion(tmpQ);
  const e = new THREE.Euler().setFromQuaternion(tmpQ, 'YXZ'); return [head.x, -head.z, THREE.MathUtils.radToDeg(e.y)]; };
window.__look = (deg) => { yaw = yawFor(deg); pitch = 0; camera.rotation.set(0, yaw, 0, 'YXZ'); };
window.__head = () => { camera.getWorldPosition(head); return [head.x, rig.position.y, head.z]; };
window.__env = (on) => stdMats.forEach((s) => { s.mat.uniforms.hasEnv.value = on && s.wantsEnv ? 1 : 0; });
window.__goSpot = (i) => { goSpot(i); evNow = S.zones[zoneAt(rig.position)].exposure; wbNow = wbM(S.zones[zoneAt(rig.position)].wb); };
renderer.setAnimationLoop(() => {
  const dt = Math.min(clock.getDelta(), 0.1);
  if (inXR() || simPads) updateControllers(dt); else desktopMove(dt);
  adapt(dt);
  if (label.visible) {
    labelT -= dt; if (labelT <= 0) label.visible = false;
    camera.getWorldPosition(head); camera.getWorldQuaternion(tmpQ);
    label.position.copy(head).add(new THREE.Vector3(0, -0.25, -1.1).applyQuaternion(tmpQ));
    label.quaternion.copy(tmpQ);
  }
  if (dbg3d.visible) {
    camera.getWorldPosition(head); camera.getWorldQuaternion(tmpQ);
    dbg3d.position.copy(head).add(new THREE.Vector3(0, -0.32, -0.9).applyQuaternion(tmpQ));
    dbg3d.quaternion.copy(tmpQ);
  }
  if (help3d.visible) {
    helpT -= dt; if (helpT <= 0) help3d.visible = false;
    camera.getWorldPosition(head); camera.getWorldQuaternion(tmpQ);
    help3d.position.copy(head).add(new THREE.Vector3(0, 0.02, -1.0).applyQuaternion(tmpQ));
    help3d.quaternion.copy(tmpQ);
  }
  renderer.render(scene, camera);
});
