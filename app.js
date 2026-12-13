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
rig.add(camera);
scene.add(rig);
camera.position.set(0, 1.6, 0);

// ------------------------------------------------------------------ loading
const files = { scene: 'scene.json', glb: 'apartment.glb' };
const progress = {};
function setProgress(key, frac) {
  progress[key] = frac;
  const v = Object.values(progress);
  const f = v.reduce((a, b) => a + b, 0) / Math.max(v.length, 1);
  bar.style.width = (f * 100).toFixed(1) + '%';
}
const onp = (key) => (e) => { if (e.total) setProgress(key, e.loaded / e.total); };

const S = await (await fetch(files.scene)).json();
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
const gltfP = new Promise((res, rej) => new GLTFLoader().load(files.glb, res, onp('glb'), rej));
const lutP = fetch('lut_agx_mhc.bin').then((r) => r.arrayBuffer());
const [gltf, albedo, backplate, lutBuf, ...rest] = await Promise.all([
  gltfP, loadTex(S.albedo, true), loadTex('backplate.jpg', true), lutP,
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

const wbM = (k) => { const m = S.wb[String(k)]; return new THREE.Matrix3().set(...m[0], ...m[1], ...m[2]); };
const G = {
  lut: { value: lut }, lutRange: { value: new THREE.Vector2(S.lut.evmin, S.lut.evmax) }, lutN: { value: N },
  wbMat: { value: wbM(4250) }, exposureMul: { value: 1.0 }, matTex: { value: matTex },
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
  if (ex.kind === 'std' && ex.blend !== 1) { o.geometry.computeBoundsTree(); raycastTargets.push(o); }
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
  const cam = renderer.xr.isPresenting ? renderer.xr.getCamera() : camera;
  cam.getWorldPosition(head);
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
  if (renderer.xr.isPresenting) {
    const xrCam = renderer.xr.getCamera();
    xrCam.getWorldPosition(head);
    const hq = new THREE.Quaternion(); xrCam.getWorldQuaternion(hq);
    const he = new THREE.Euler().setFromQuaternion(hq, 'YXZ');
    rig.rotation.y += yawFor(s.yaw) - he.y;
    rig.updateMatrixWorld(true);
    xrCam.getWorldPosition(head);
    rig.position.x += s.pos[0] - head.x; rig.position.z += s.pos[2] - head.z; rig.position.y = s.pos[1];
    showLabel(s.name);
  } else {
    rig.position.set(s.pos[0], s.pos[1], s.pos[2]); rig.rotation.set(0, 0, 0);
    yaw = yawFor(s.yaw); pitch = -0.05; camera.rotation.set(pitch, yaw, 0, 'YXZ');
  }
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

// ------------------------------------------------------------------ teleport (VR)
const raycaster = new THREE.Raycaster(); raycaster.firstHitOnly = true;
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
const ctrlFactory = new XRControllerModelFactory();
const controllers = [0, 1].map((i) => {
  const c = renderer.xr.getController(i);
  const line = new THREE.Line(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(), new THREE.Vector3(0, 0, -1)]),
    new THREE.LineBasicMaterial({ color: 0xd9b27c, toneMapped: false }));
  line.scale.z = 5; line.visible = false; c.add(line);
  c.userData = { aiming: false, line, target: null, turnReady: true, btn: [false, false] };
  c.addEventListener('selectstart', () => { c.userData.aiming = true; line.visible = true; });
  c.addEventListener('selectend', () => {
    c.userData.aiming = false; line.visible = false; ring.visible = false;
    const t = c.userData.target;
    if (t) {
      const xrCam = renderer.xr.getCamera(); xrCam.getWorldPosition(head);
      rig.position.x += t.x - head.x; rig.position.z += t.z - head.z; rig.position.y = t.y;
    }
  });
  c.addEventListener('connected', (e) => { c.userData.gamepad = e.data.gamepad; });
  rig.add(c);
  const grip = renderer.xr.getControllerGrip(i);
  grip.add(ctrlFactory.createControllerModel(grip));
  rig.add(grip);
  return c;
});
const tmpO = new THREE.Vector3(), tmpD = new THREE.Vector3(), tmpQ = new THREE.Quaternion();
function updateControllers() {
  for (const c of controllers) {
    const u = c.userData;
    if (u.aiming) {
      c.getWorldPosition(tmpO); c.getWorldQuaternion(tmpQ);
      tmpD.set(0, 0, -1).applyQuaternion(tmpQ);
      const p = floorHit(tmpO, tmpD);
      u.target = p ? p.clone() : null;
      ring.visible = !!p; if (p) ring.position.copy(p).y += 0.01;
      u.line.scale.z = p ? tmpO.distanceTo(p) : 5;
      u.line.material.color.set(p ? 0xd9b27c : 0x8a8178);
    }
    const gp = u.gamepad;
    if (!gp) continue;
    const ax = gp.axes.length > 2 ? gp.axes[2] : 0;
    if (Math.abs(ax) > 0.7 && u.turnReady) {
      u.turnReady = false;
      const xrCam = renderer.xr.getCamera(); xrCam.getWorldPosition(head);
      const ang = -Math.sign(ax) * Math.PI / 6;
      rig.position.sub(head).applyAxisAngle(new THREE.Vector3(0, 1, 0), ang).add(head);
      rig.rotation.y += ang;
    } else if (Math.abs(ax) < 0.3) u.turnReady = true;
    const a = gp.buttons[4] && gp.buttons[4].pressed, b = gp.buttons[5] && gp.buttons[5].pressed;
    if (a && !u.btn[0]) goSpot(spotIdx + 1);
    if (b && !u.btn[1]) goSpot(spotIdx - 1);
    u.btn = [a, b];
  }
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
  if (!drag || renderer.xr.isPresenting) return;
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
  if (p) rig.position.set(p.x, p.y, p.z);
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
    setTimeout(() => goSpot(spotIdx), 50);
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
window.__env = (on) => stdMats.forEach((s) => { s.mat.uniforms.hasEnv.value = on && s.wantsEnv ? 1 : 0; });
window.__goSpot = (i) => { goSpot(i); evNow = S.zones[zoneAt(rig.position)].exposure; wbNow = wbM(S.zones[zoneAt(rig.position)].wb); };
renderer.setAnimationLoop(() => {
  const dt = Math.min(clock.getDelta(), 0.1);
  if (renderer.xr.isPresenting) updateControllers(); else desktopMove(dt);
  adapt(dt);
  if (label.visible) {
    labelT -= dt; if (labelT <= 0) label.visible = false;
    const xrCam = renderer.xr.getCamera(); xrCam.getWorldPosition(head); xrCam.getWorldQuaternion(tmpQ);
    label.position.copy(head).add(new THREE.Vector3(0, -0.25, -1.1).applyQuaternion(tmpQ));
    label.quaternion.copy(tmpQ);
  }
  renderer.render(scene, camera);
});
