// vibe-herdr background art: palette-driven three.js scenes rendered once in headless Chromium.
// The page fetches params.json, renders a single frame at full resolution and POSTs it back.
import * as THREE from 'three';
import { RoundedBoxGeometry } from './vendor/RoundedBoxGeometry.js';

const send = (path, body) => fetch(path, { method: 'POST', body });
const shaderErrors = [];

// ───────────────────────────── colour helpers ─────────────────────────────
const s2l = c => (c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4));
// Inverse of the ACES curve used in the final pass, so palette colours land exactly on screen.
const invAces = y => {
  y = Math.min(Math.max(y, 0), 0.97);
  const a = 2.51 - 2.43 * y, b = 0.03 - 0.59 * y, c = -0.14 * y;
  return (-b + Math.sqrt(Math.max(b * b - 4 * a * c, 0))) / (2 * a);
};
const hx = {
  rgb(hex) { const n = parseInt(hex.slice(1), 16); return [(n >> 16 & 255) / 255, (n >> 8 & 255) / 255, (n & 255) / 255]; },
  hex(r, g, b) { const c = v => Math.max(0, Math.min(255, Math.round(v * 255))).toString(16).padStart(2, '0'); return '#' + c(r) + c(g) + c(b); },
  mix(a, b, t) { const A = hx.rgb(a), B = hx.rgb(b); return hx.hex(A[0] + (B[0] - A[0]) * t, A[1] + (B[1] - A[1]) * t, A[2] + (B[2] - A[2]) * t); },
  lum(hex) { const [r, g, b] = hx.rgb(hex).map(s2l); return 0.2126 * r + 0.7152 * g + 0.0722 * b; },
};
const smooth = (a, b, x) => { const t = Math.min(1, Math.max(0, (x - a) / (b - a))); return t * t * (3 - 2 * t); };

function mulberry32(a) {
  return () => { a |= 0; a = a + 0x6D2B79F5 | 0; let t = Math.imul(a ^ a >>> 15, 1 | a); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; };
}
function hashStr(s) { let h = 2166136261; for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); } return h >>> 0; }

function makeNoise(rnd) {
  const p = new Uint8Array(512), perm = [...Array(256).keys()];
  for (let i = 255; i > 0; i--) { const j = Math.floor(rnd() * (i + 1)); [perm[i], perm[j]] = [perm[j], perm[i]]; }
  for (let i = 0; i < 512; i++) p[i] = perm[i & 255];
  const G = [[1, 1], [-1, 1], [1, -1], [-1, -1], [1, 0], [-1, 0], [0, 1], [0, -1]];
  const fade = t => t * t * t * (t * (t * 6 - 15) + 10);
  const g = (ix, iy, dx, dy) => { const h = G[p[p[ix] + iy] & 7]; return h[0] * dx + h[1] * dy; };
  const n2 = (x, y) => {
    const X = Math.floor(x), Y = Math.floor(y), xf = x - X, yf = y - Y, xi = X & 255, yi = Y & 255;
    const u = fade(xf), v = fade(yf);
    const a = g(xi, yi, xf, yf), b = g(xi + 1, yi, xf - 1, yf), c = g(xi, yi + 1, xf, yf - 1), d = g(xi + 1, yi + 1, xf - 1, yf - 1);
    const top = a + (b - a) * u;
    return (top + ((c + (d - c) * u) - top) * v) * 1.4;
  };
  const fbm = (x, y, oct = 4) => { let s = 0, a = 0.5, f = 1; for (let i = 0; i < oct; i++) { s += a * n2(x * f + i * 17.3, y * f - i * 9.1); f *= 2.03; a *= 0.5; } return s; };
  return { n2, fbm };
}

// ───────────────────────────── GLSL shared ─────────────────────────────
const GLSL = `
vec3 s2l(vec3 c){ return mix(c/12.92, pow((c+0.055)/1.055, vec3(2.4)), step(vec3(0.04045), c)); }
vec3 l2s(vec3 c){ c = clamp(c, 0., 1.); return mix(c*12.92, 1.055*pow(c, vec3(1./2.4))-0.055, step(vec3(0.0031308), c)); }
vec3 aces(vec3 x){ return clamp((x*(2.51*x+0.03))/(x*(2.43*x+0.59)+0.14), 0., 1.); }
vec3 invAces(vec3 y){ y = clamp(y, 0., 0.97); vec3 a = 2.51-2.43*y; vec3 b = 0.03-0.59*y; vec3 c = -0.14*y; return (-b + sqrt(max(b*b-4.*a*c, 0.)))/(2.*a); }
vec3 toScene(vec3 srgb){ return invAces(s2l(clamp(srgb, 0., 1.))); }
float hash21(vec2 p){ vec3 p3 = fract(vec3(p.xyx) * .1031); p3 += dot(p3, p3.yzx + 33.33); return fract((p3.x + p3.y) * p3.z); }
vec2 hash22(vec2 p){ vec3 p3 = fract(vec3(p.xyx) * vec3(.1031, .1030, .0973)); p3 += dot(p3, p3.yzx+33.33); return fract((p3.xx+p3.yz)*p3.zy); }
float vnoise(vec2 p){ vec2 i=floor(p), f=fract(p); vec2 u=f*f*f*(f*(f*6.-15.)+10.);
  return mix(mix(hash21(i), hash21(i+vec2(1,0)), u.x), mix(hash21(i+vec2(0,1)), hash21(i+vec2(1,1)), u.x), u.y); }
float fbm(vec2 p){ float s=0., a=.5; mat2 m=mat2(1.6,1.2,-1.2,1.6); for(int i=0;i<5;i++){ s+=a*vnoise(p); p=m*p+7.3; a*=.5; } return s; }
float fbm3(vec2 p){ float s=0., a=.5; mat2 m=mat2(1.6,1.2,-1.2,1.6); for(int i=0;i<3;i++){ s+=a*vnoise(p); p=m*p+3.1; a*=.5; } return s/.875; }
`;

// ───────────────────────────── scene kit ─────────────────────────────
function makeKit(P, renderer, W, H) {
  const rnd = mulberry32(hashStr(`${P.scene}:${P.seed | 0}`));
  const pal = P.colors, isLight = P.mode === 'light', side = P.side === 'right' ? 1 : -1;
  const scene = new THREE.Scene();
  const k = {
    P, renderer, W, H, aspect: W / H, px: H / 2400, scene, pal, isLight, side, rnd,
    noise: makeNoise(rnd),
    seedF: (hashStr(`${P.scene}:${P.seed | 0}`) % 9973) / 97,
    range: (a, b) => a + (b - a) * rnd(),
    pick: arr => arr[Math.floor(rnd() * arr.length)],
    hues: [pal.accent, pal.blue, pal.mauve, pal.teal, pal.peach],
    // lit albedo (linear working space)
    L: hex => new THREE.Color(hex),
    // unlit / emissive colour that reaches the screen as exactly `hex` (times gain)
    E: (hex, gain = 1) => { const [r, g, b] = hx.rgb(hex).map(s2l); return new THREE.Color().setRGB(invAces(r) * gain, invAces(g) * gain, invAces(b) * gain); },
    // sRGB triplet for shader uniforms
    V: hex => new THREE.Vector3(...hx.rgb(hex)),
    lift: isLight ? hx.mix(pal.bg, '#ffffff', 0.55) : hx.mix(pal.bg, pal.text, 0.2),
    fogHex: hx.mix(pal.from, pal.to, 0.5),
  };
  k.fogColor = (hex = k.fogHex) => k.E(hex);
  k.persp = (fov, pos, look, near = 0.1, far = 400) => {
    const c = new THREE.PerspectiveCamera(fov, k.aspect, near, far);
    c.position.set(...pos); c.lookAt(...look); c.updateMatrixWorld(); return c;
  };
  k.ortho = (halfH, pos, look, near = 0.1, far = 400) => {
    const c = new THREE.OrthographicCamera(-halfH * k.aspect, halfH * k.aspect, halfH, -halfH, near, far);
    c.position.set(...pos); c.lookAt(...look); c.updateMatrixWorld(); return c;
  };
  k.backdrop = (body, uniforms = {}) => {
    const mat = new THREE.ShaderMaterial({
      uniforms: { uAspect: { value: k.aspect }, uSeed: { value: k.seedF }, uRes: { value: new THREE.Vector2(W, H) }, uPx: { value: k.px }, ...uniforms },
      vertexShader: 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = vec4(position.xy, 0.9999, 1.0); }',
      fragmentShader: `uniform float uAspect, uSeed, uPx; uniform vec2 uRes; varying vec2 vUv;\n${GLSL}\n${body}`,
      depthTest: false, depthWrite: false, fog: false,
    });
    const mesh = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), mat);
    mesh.frustumCulled = false; mesh.renderOrder = -10000; scene.add(mesh); return mesh;
  };
  // Theme gradient (CSS angle convention) plus up to four soft colour glows.
  k.gradientBackdrop = ({ from = pal.from, to = pal.to, angle = P.angle ?? 160, glows = [] } = {}) => {
    const gl4 = [], glc = [];
    for (let i = 0; i < 4; i++) {
      const g = glows[i];
      gl4.push(g ? new THREE.Vector4(g.x, g.y, g.r, g.s) : new THREE.Vector4(0, 0, 1, 0));
      glc.push(k.V(g ? g.col : '#000000'));
    }
    return k.backdrop(`
      uniform vec3 uFrom, uTo; uniform float uAngle; uniform vec4 uGlow[4]; uniform vec3 uGlowCol[4];
      void main(){
        vec2 dir = vec2(sin(uAngle), cos(uAngle));
        float t = clamp(0.5 + dot(vUv - 0.5, dir) / (abs(dir.x) + abs(dir.y)), 0., 1.);
        vec3 col = mix(uFrom, uTo, smoothstep(0., 1., t));
        for (int i = 0; i < 4; i++) {
          vec2 d = (vUv - uGlow[i].xy) * vec2(uAspect, 1.);
          float f = 1. - smoothstep(0., uGlow[i].z, length(d));
          col = mix(col, uGlowCol[i], f * f * uGlow[i].w);
        }
        gl_FragColor = vec4(toScene(col), 1.);
      }`, {
      uFrom: { value: k.V(from) }, uTo: { value: k.V(to) }, uAngle: { value: THREE.MathUtils.degToRad(angle) },
      uGlow: { value: gl4 }, uGlowCol: { value: glc },
    });
  };
  // Palette-tinted softbox room, prefiltered for PBR reflections.
  k.env = (strength = 1) => {
    const s = new THREE.Scene();
    const wall = isLight ? hx.mix(pal.bg, '#ffffff', 0.4) : hx.mix(pal.dim, pal.bg, 0.5);
    s.add(new THREE.Mesh(new THREE.BoxGeometry(40, 40, 40), new THREE.MeshBasicMaterial({ color: new THREE.Color(wall).multiplyScalar(isLight ? 1.1 : 0.55), side: THREE.BackSide })));
    const panel = (hex, gain, pos, size) => {
      const m = new THREE.Mesh(new THREE.PlaneGeometry(size[0], size[1]), new THREE.MeshBasicMaterial({ color: new THREE.Color(hex).multiplyScalar(gain * strength), side: THREE.DoubleSide }));
      m.position.set(...pos); m.lookAt(0, 0, 0); s.add(m);
    };
    panel(isLight ? '#ffffff' : hx.mix(pal.text, '#ffffff', 0.5), isLight ? 5 : 7, [-4, 15, 8], [18, 10]);
    panel(pal.accent, isLight ? 2.2 : 5, [-17, 2, 4], [10, 20]);
    panel(pal.blue, isLight ? 2 : 4.5, [17, -1, -3], [10, 20]);
    panel(pal.mauve, isLight ? 1.2 : 2.5, [0, -16, 2], [22, 16]);
    panel(pal.teal, isLight ? 1 : 2, [3, 4, -18], [24, 8]);
    const pm = new THREE.PMREMGenerator(renderer);
    const tex = pm.fromScene(s, 0.035).texture; pm.dispose(); return tex;
  };
  // Key + hemisphere + two palette rim lights. Returns the key light.
  k.studio = ({ key = 2, hemi = 0.5, env = 0.8, rims = 1, shadow = false, keyPos = [-6, 9, 10], shadowSize = 16, target = [0, 0, 0] } = {}) => {
    scene.environment = k.env(); scene.environmentIntensity = env;
    scene.add(new THREE.HemisphereLight(new THREE.Color(isLight ? '#ffffff' : hx.mix(pal.text, pal.blue, 0.4)), new THREE.Color(isLight ? pal.bg : pal.dim), hemi));
    const d = new THREE.DirectionalLight(new THREE.Color(isLight ? '#fffaf2' : hx.mix('#ffffff', pal.text, 0.5)), key);
    d.position.set(...keyPos); d.target.position.set(...target); scene.add(d); scene.add(d.target);
    if (shadow) {
      d.castShadow = true; d.shadow.mapSize.set(4096, 4096);
      const c = d.shadow.camera; c.left = -shadowSize; c.right = shadowSize; c.top = shadowSize; c.bottom = -shadowSize; c.near = 0.5; c.far = 90;
      d.shadow.bias = -0.0004; d.shadow.normalBias = 0.03; d.shadow.radius = 6; d.shadow.blurSamples = 20;
    }
    if (rims > 0) {
      const r1 = new THREE.PointLight(new THREE.Color(pal.accent), 260 * rims, 0, 2); r1.position.set(side * 10, 3, 5); scene.add(r1);
      const r2 = new THREE.PointLight(new THREE.Color(pal.blue), 200 * rims, 0, 2); r2.position.set(-side * 9, -5, 7); scene.add(r2);
    }
    return d;
  };
  return k;
}

// ───────────────────────────── 3D scenes ─────────────────────────────
function orbs(k) {
  const { scene, pal, isLight, side } = k;
  const camera = k.persp(30, [0, 0, 16], [0, 0, 0]);
  k.gradientBackdrop({ glows: [
    { x: side < 0 ? 0.14 : 0.86, y: 0.3, r: 0.85, col: pal.accent, s: isLight ? 0.12 : 0.2 },
    { x: side < 0 ? 0.84 : 0.16, y: 0.82, r: 0.75, col: pal.blue, s: isLight ? 0.1 : 0.16 },
  ] });
  k.studio({ key: isLight ? 2.4 : 1.7, hemi: isLight ? 0.9 : 0.35, env: isLight ? 1.0 : 0.8 });
  scene.fog = new THREE.Fog(k.fogColor(), 15, 34);
  const geo = new THREE.SphereGeometry(1, 128, 96);
  const hh = Math.tan(THREE.MathUtils.degToRad(15)) * 16, hw = hh * k.aspect;
  const kinds = ['glass', 'satin', 'satin', 'metal', 'glass', 'satin'];
  const placed = [];
  [2.3, 1.65, 1.3, 1.08, 0.92, 0.8, 0.68, 0.58, 0.5, 0.43, 0.37, 0.32, 0.28, 0.25, 0.22, 0.2, 0.18, 0.16, 0.14, 0.13].forEach((r, i) => {
    for (let t = 0; t < 90; t++) {
      const z = i === 0 ? k.range(-1, 1.5) : k.range(-9, 3), f = 16 / (16 - z), sr = r * f;
      let sx = k.range(-hw, hw), sy = k.range(-hh, hh);
      if (i === 0) { sx = side * hw * k.range(0.66, 0.82); sy = hh * k.range(-0.5, 0.05); }
      if (i === 1) { sx = -side * hw * k.range(0.45, 0.85); sy = hh * k.range(0.3, 0.72); }
      if (i === 2) { sx = side * hw * k.range(0.5, 0.95); sy = hh * k.range(0.5, 0.9); }
      if (!placed.every(p => Math.hypot(p.x - sx, p.y - sy) > (p.r + sr) * 0.96)) continue;
      placed.push({ x: sx, y: sy, r: sr });
      const hue = k.hues[(i + (k.P.seed | 0)) % k.hues.length], kind = kinds[i % kinds.length];
      let mat;
      if (kind === 'glass') {
        mat = new THREE.MeshPhysicalMaterial({ color: 0xffffff, roughness: 0.05, metalness: 0, transmission: 1, thickness: r * 2.2, ior: 1.38,
          attenuationColor: k.L(hx.mix(hue, isLight ? '#ffffff' : pal.text, 0.3)), attenuationDistance: r * 8, specularIntensity: 1, dispersion: 1.5 });
      } else if (kind === 'metal') {
        mat = new THREE.MeshPhysicalMaterial({ color: k.L(hx.mix(hue, '#ffffff', 0.45)), roughness: 0.22, metalness: 1 });
      } else {
        mat = new THREE.MeshPhysicalMaterial({ color: k.L(hx.mix(hue, k.lift, isLight ? 0.55 : 0.3)), roughness: 0.42, metalness: 0, clearcoat: 0.8, clearcoatRoughness: 0.3,
          sheen: 0.6, sheenColor: k.L(hx.mix(hue, '#ffffff', 0.4)), sheenRoughness: 0.5 });
      }
      const m = new THREE.Mesh(geo, mat); m.position.set(sx / f, sy / f, z); m.scale.setScalar(r); scene.add(m);
      break;
    }
  });
  return { camera, bloom: isLight ? 0.05 : 0.22, calm: isLight ? 0.1 : 0.06, vig: 0.32 };
}

function crystals(k) {
  const { scene, pal, isLight, side } = k;
  const camera = k.persp(30, [0, 0, 16], [0, 0, 0]);
  k.gradientBackdrop({ glows: [
    { x: side < 0 ? 0.2 : 0.8, y: 0.6, r: 0.9, col: pal.mauve, s: isLight ? 0.1 : 0.2 },
    { x: side < 0 ? 0.8 : 0.2, y: 0.2, r: 0.8, col: pal.teal, s: isLight ? 0.08 : 0.14 },
  ] });
  k.studio({ key: isLight ? 2.6 : 2.0, hemi: isLight ? 0.9 : 0.3, env: isLight ? 1.1 : 1.0, rims: 1.3 });
  scene.fog = new THREE.Fog(k.fogColor(), 15, 34);
  const geos = [new THREE.OctahedronGeometry(1, 0), new THREE.IcosahedronGeometry(1, 0), new THREE.DodecahedronGeometry(1, 0), new THREE.TetrahedronGeometry(1.2, 0)];
  const hh = Math.tan(THREE.MathUtils.degToRad(15)) * 16, hw = hh * k.aspect, placed = [];
  const sizes = [2.5, 2.0, 1.6, 1.35, 1.15, 1.0, 0.88, 0.78, 0.7, 0.62, 0.55, 0.5, 0.45, 0.4, 0.36, 0.32, 0.29, 0.26, 0.24, 0.22, 0.2, 0.18, 0.16, 0.15, 0.14, 0.13];
  sizes.forEach((r, i) => {
    for (let t = 0; t < 90; t++) {
      const z = i === 0 ? k.range(-1, 1) : k.range(-9, 3), f = 16 / (16 - z), sr = r * f * 1.45;
      let sx = k.range(-hw, hw), sy = k.range(-hh, hh);
      if (i === 0) { sx = side * hw * k.range(0.62, 0.8); sy = hh * k.range(-0.35, 0.25); }
      if (i === 1) { sx = -side * hw * k.range(0.5, 0.85); sy = hh * k.range(-0.7, -0.2); }
      if (!placed.every(p => Math.hypot(p.x - sx, p.y - sy) > (p.r + sr) * 0.9)) continue;
      placed.push({ x: sx, y: sy, r: sr });
      const hue = k.hues[(i + (k.P.seed | 0)) % k.hues.length];
      const gem = i % 4 !== 3;
      const mat = gem
        ? new THREE.MeshPhysicalMaterial({ color: k.L(hx.mix(hue, '#ffffff', 0.55)), flatShading: true, roughness: 0.06, metalness: 0, transmission: 0.92, thickness: r * 2.4, ior: 1.75,
          attenuationColor: k.L(hue), attenuationDistance: r * 2.6, iridescence: 0.7, iridescenceIOR: 1.35, clearcoat: 1, clearcoatRoughness: 0.05, dispersion: 4 })
        : new THREE.MeshPhysicalMaterial({ color: k.L(hx.mix(hue, k.lift, 0.45)), flatShading: true, roughness: 0.28, metalness: 0.85 });
      const m = new THREE.Mesh(geos[i % geos.length], mat);
      m.position.set(sx / f, sy / f, z);
      m.scale.set(r * k.range(0.55, 0.85), r * k.range(1.15, 1.9), r * k.range(0.55, 0.85));
      m.rotation.set(k.range(-0.7, 0.7), k.range(0, 6.28), k.range(-0.9, 0.9)); scene.add(m);
      break;
    }
  });
  return { camera, bloom: isLight ? 0.05 : 0.25, calm: isLight ? 0.1 : 0.05, vig: 0.34 };
}

function knot(k) {
  const { scene, pal, isLight, side } = k;
  const camera = k.persp(30, [0, 0, 16], [0, 0, 0]);
  k.gradientBackdrop({ glows: [
    { x: side < 0 ? 0.22 : 0.78, y: 0.5, r: 0.95, col: hx.mix(pal.accent, pal.from, 0.3), s: isLight ? 0.1 : 0.22 },
    { x: side < 0 ? 0.9 : 0.1, y: 0.9, r: 0.7, col: pal.blue, s: isLight ? 0.06 : 0.12 },
  ] });
  const key = k.studio({ key: isLight ? 2.6 : 2.2, hemi: isLight ? 0.85 : 0.25, env: isLight ? 0.9 : 0.7, rims: 1.4, shadow: true, keyPos: [-side * 7, 10, 12], shadowSize: 14, target: [side * 3, 0, 0] });
  key.shadow.radius = 10;
  const pq = k.pick([[2, 3], [3, 2], [2, 5], [3, 4], [1, 3]]);
  const body = new THREE.Mesh(
    new THREE.TorusKnotGeometry(2.7, pq[0] === 1 ? 1.15 : 0.82, 720, 96, pq[0], pq[1]),
    new THREE.MeshPhysicalMaterial({ color: k.L(hx.mix(pal.accent, k.lift, isLight ? 0.5 : 0.28)), roughness: 0.5, metalness: 0, clearcoat: 0.45, clearcoatRoughness: 0.35,
      sheen: 0.8, sheenColor: k.L(hx.mix(pal.accent, '#ffffff', 0.5)), sheenRoughness: 0.4 }));
  body.position.set(side * 4.3, k.range(-0.5, 0.5), -0.5);
  body.rotation.set(k.range(-0.6, 0.6), k.range(0, 6.28), k.range(-0.5, 0.5));
  body.castShadow = true; body.receiveShadow = true; scene.add(body);
  const sg = new THREE.SphereGeometry(1, 96, 64);
  const dots = [[-side * 4.6, 2.4, -1, 0.75, pal.blue], [-side * 2.2, -2.7, 1, 0.42, pal.mauve], [-side * 6.2, -1.2, -3, 0.5, pal.teal], [side * 0.6, 3.1, -2, 0.3, pal.peach]];
  dots.forEach(([x, y, z, r, hue], i) => {
    const m = new THREE.Mesh(sg, i % 2 ? new THREE.MeshPhysicalMaterial({ color: k.L(hx.mix(hue, '#ffffff', 0.4)), roughness: 0.2, metalness: 1 })
      : new THREE.MeshPhysicalMaterial({ color: k.L(hx.mix(hue, k.lift, 0.35)), roughness: 0.45, clearcoat: 0.6 }));
    m.position.set(x + k.range(-0.6, 0.6), y + k.range(-0.5, 0.5), z); m.scale.setScalar(r); scene.add(m);
  });
  const wall = new THREE.Mesh(new THREE.PlaneGeometry(90, 60), new THREE.ShadowMaterial({ opacity: isLight ? 0.16 : 0.42 }));
  wall.position.z = -4.5; wall.receiveShadow = true; scene.add(wall);
  return { camera, bloom: isLight ? 0.04 : 0.16, calm: isLight ? 0.1 : 0.05, vig: 0.34, softShadows: true };
}

function ribbonGeometry(curve, segs, cross, widthFn, twistFn, bend) {
  const pos = [], uv = [], idx = [];
  let N = new THREE.Vector3(0, 0.3, 1).normalize();
  for (let i = 0; i <= segs; i++) {
    const u = i / segs, p = curve.getPointAt(u), t = curve.getTangentAt(u).normalize();
    N = N.clone().sub(t.clone().multiplyScalar(N.dot(t))).normalize();
    const B = new THREE.Vector3().crossVectors(t, N).normalize();
    const a = twistFn(u);
    const across = N.clone().multiplyScalar(Math.cos(a)).add(B.clone().multiplyScalar(Math.sin(a)));
    const up = new THREE.Vector3().crossVectors(t, across).normalize();
    const w = widthFn(u) / 2;
    for (let j = 0; j <= cross; j++) {
      const s = (j / cross) * 2 - 1, lift = bend * w * (s * s - 0.33);
      pos.push(p.x + across.x * w * s + up.x * lift, p.y + across.y * w * s + up.y * lift, p.z + across.z * w * s + up.z * lift);
      uv.push(u, j / cross);
    }
    if (i < segs) for (let j = 0; j < cross; j++) {
      const a0 = i * (cross + 1) + j, b0 = a0 + cross + 1;
      idx.push(a0, b0, a0 + 1, a0 + 1, b0, b0 + 1);
    }
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  g.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2));
  g.setIndex(idx); g.computeVertexNormals(); return g;
}

function ribbons(k) {
  const { scene, pal, isLight, side } = k;
  const camera = k.persp(30, [0, 0, 16], [0, 0, 0]);
  k.gradientBackdrop({ glows: [
    { x: side < 0 ? 0.1 : 0.9, y: 0.75, r: 0.9, col: pal.accent, s: isLight ? 0.1 : 0.18 },
    { x: side < 0 ? 0.9 : 0.1, y: 0.25, r: 0.8, col: pal.mauve, s: isLight ? 0.08 : 0.14 },
  ] });
  k.studio({ key: isLight ? 2.4 : 2.0, hemi: isLight ? 0.9 : 0.3, env: 1.0, rims: 1.2, keyPos: [-5, 12, 9] });
  scene.fog = new THREE.Fog(k.fogColor(), 17, 36);
  const n = 7, tilt = k.range(0.18, 0.42) * (k.rnd() < 0.5 ? 1 : -1);
  for (let i = 0; i < n; i++) {
    const y0 = (i / (n - 1) - 0.5) * 9.5 + k.range(-0.5, 0.5), z0 = k.range(-6, 1.5), ph = k.range(0, 6.28), amp = k.range(0.5, 1.4), fr = k.range(0.16, 0.3);
    const pts = [];
    for (let j = 0; j <= 14; j++) {
      const x = -15 + j * (30 / 14);
      pts.push(new THREE.Vector3(x, y0 + Math.sin(x * fr + ph) * amp + x * tilt, z0 + Math.cos(x * fr * 0.8 + ph * 1.7) * 1.3));
    }
    const curve = new THREE.CatmullRomCurve3(pts);
    const w0 = k.range(0.9, 2.1), tw0 = k.range(0, 6.28), twN = k.range(1.2, 2.6) * (k.rnd() < 0.5 ? 1 : -1);
    const geo = ribbonGeometry(curve, 700, 14, u => w0 * (0.75 + 0.25 * Math.sin(u * 9 + ph)), u => tw0 + u * Math.PI * twN + Math.sin(u * 13 + ph) * 0.35, 0.35);
    const hue = k.hues[(i + (k.P.seed | 0)) % k.hues.length];
    const mat = new THREE.MeshPhysicalMaterial({ color: k.L(hx.mix(hue, k.lift, isLight ? 0.45 : 0.22)), side: THREE.DoubleSide, roughness: 0.34, metalness: isLight ? 0.1 : 0.45,
      clearcoat: 0.5, clearcoatRoughness: 0.25, sheen: 1, sheenColor: k.L(hx.mix(hue, '#ffffff', 0.5)), sheenRoughness: 0.35 });
    scene.add(new THREE.Mesh(geo, mat));
  }
  return { camera, bloom: isLight ? 0.04 : 0.18, calm: isLight ? 0.12 : 0.06, vig: 0.34 };
}

function blocks(k) {
  const { scene, pal, isLight } = k;
  const az = THREE.MathUtils.degToRad(k.range(28, 44) * (k.rnd() < 0.5 ? 1 : -1)), el = THREE.MathUtils.degToRad(52);
  const camera = k.ortho(8.6, [Math.sin(az) * Math.cos(el) * 60, Math.sin(el) * 60, Math.cos(az) * Math.cos(el) * 60], [0, 0, 0]);
  k.gradientBackdrop();
  const key = k.studio({ key: isLight ? 2.9 : 2.4, hemi: isLight ? 1.0 : 0.4, env: isLight ? 0.6 : 0.5, rims: 0, shadow: true, keyPos: [-14, 26, 8], shadowSize: 30 });
  key.shadow.radius = 5;
  const p1 = new THREE.PointLight(new THREE.Color(pal.accent), isLight ? 220 : 520, 0, 2); p1.position.set(k.side * 16, 9, 6); scene.add(p1);
  const p2 = new THREE.PointLight(new THREE.Color(pal.blue), isLight ? 160 : 380, 0, 2); p2.position.set(-k.side * 14, 8, -12); scene.add(p2);
  const N = 60, pitch = 1.14, tall = 12;
  const geo = new RoundedBoxGeometry(1, tall, 1, 5, 0.085);
  const base = hx.mix(pal.bg, isLight ? '#ffffff' : pal.text, isLight ? 0.6 : 0.1);
  const mat = new THREE.MeshPhysicalMaterial({ color: 0xffffff, roughness: isLight ? 0.55 : 0.42, metalness: 0, clearcoat: isLight ? 0.2 : 0.5, clearcoatRoughness: 0.4 });
  const inst = new THREE.InstancedMesh(geo, mat, N * N);
  const M = new THREE.Matrix4(), col = new THREE.Color();
  let i = 0;
  for (let a = 0; a < N; a++) for (let b = 0; b < N; b++) {
    const x = (a - N / 2) * pitch, z = (b - N / 2) * pitch;
    const n = k.noise.fbm(x * 0.07, z * 0.07, 3) * 0.5 + 0.5;
    const h = Math.round((Math.pow(Math.max(n, 0), 1.6) * 3.8 + k.rnd() * 0.22) / 0.3) * 0.3;
    M.makeTranslation(x, h - tall / 2, z); inst.setMatrixAt(i, M);
    const r = k.rnd();
    const hex = r < 0.022 ? hx.mix(pal.accent, base, 0.2) : r < 0.036 ? hx.mix(pal.blue, base, 0.4) : r < 0.048 ? hx.mix(pal.mauve, base, 0.45)
      : hx.mix(base, isLight ? pal.border : pal.dim, k.rnd() * 0.25);
    col.set(hex); inst.setColorAt(i, col); i++;
  }
  inst.castShadow = true; inst.receiveShadow = true; inst.instanceMatrix.needsUpdate = true; inst.instanceColor.needsUpdate = true; scene.add(inst);
  return { camera, bloom: isLight ? 0.03 : 0.1, calm: isLight ? 0.16 : 0.1, vig: 0.4, softShadows: true };
}

function hex(k) {
  const { scene, pal, isLight } = k;
  const camera = k.persp(26, [k.range(-5, 5), 30, 21], [0, 0, 0.5]);
  k.gradientBackdrop();
  const key = k.studio({ key: isLight ? 2.8 : 2.2, hemi: isLight ? 1.0 : 0.3, env: isLight ? 0.6 : 0.7, rims: 0, shadow: true, keyPos: [-12, 22, 10], shadowSize: 30 });
  key.shadow.radius = 5;
  const p1 = new THREE.PointLight(new THREE.Color(pal.accent), isLight ? 90 : 230, 0, 2); p1.position.set(k.side * 14, 7, 4); scene.add(p1);
  const p2 = new THREE.PointLight(new THREE.Color(pal.blue), isLight ? 70 : 170, 0, 2); p2.position.set(-k.side * 12, 6, -8); scene.add(p2);
  scene.fog = new THREE.Fog(k.fogColor(), 34, 62);
  const R = 0.82, tall = 12, cols = 44, rows = 40;
  const geo = new THREE.CylinderGeometry(R * 0.95, R * 0.95, tall, 6, 1);
  const base = hx.mix(pal.bg, isLight ? '#ffffff' : pal.text, isLight ? 0.55 : 0.09);
  const mat = new THREE.MeshPhysicalMaterial({ color: 0xffffff, flatShading: true, roughness: isLight ? 0.5 : 0.36, metalness: isLight ? 0 : 0.35, clearcoat: 0.4, clearcoatRoughness: 0.4 });
  const glow = new THREE.MeshStandardMaterial({ color: k.L(pal.accent), emissive: k.E(pal.accent, isLight ? 0.5 : 1.0), flatShading: true, roughness: 0.4 });
  const inst = new THREE.InstancedMesh(geo, mat, cols * rows), lit = new THREE.InstancedMesh(geo, glow, 40);
  const M = new THREE.Matrix4(), col = new THREE.Color(); let i = 0, j = 0;
  for (let c = 0; c < cols; c++) for (let r = 0; r < rows; r++) {
    const x = (c - cols / 2) * 1.5 * R, z = (r - rows / 2 + (c & 1) * 0.5) * Math.sqrt(3) * R;
    const n = k.noise.fbm(x * 0.06, z * 0.06, 3) * 0.5 + 0.5;
    const h = Math.round((Math.pow(Math.max(n, 0), 1.7) * 3.4 + k.rnd() * 0.35) / 0.25) * 0.25;
    M.makeTranslation(x, h - tall / 2, z);
    if (k.rnd() < 0.008 && j < 40) { lit.setMatrixAt(j++, M); M.makeTranslation(x, -50, z); }
    inst.setMatrixAt(i, M);
    const q = k.rnd();
    col.set(q < 0.03 ? hx.mix(pal.accent, base, 0.45) : q < 0.05 ? hx.mix(pal.blue, base, 0.55) : hx.mix(base, isLight ? pal.border : pal.dim, k.rnd() * 0.3));
    inst.setColorAt(i, col); i++;
  }
  lit.count = j;
  for (const m of [inst, lit]) { m.castShadow = true; m.receiveShadow = true; m.instanceMatrix.needsUpdate = true; scene.add(m); }
  inst.instanceColor.needsUpdate = true;
  return { camera, bloom: isLight ? 0.04 : 0.18, calm: isLight ? 0.16 : 0.08, vig: 0.42, softShadows: true };
}

function terrainMesh(k, w, d, sx, sz, heightFn, zOff = 0) {
  const g = new THREE.PlaneGeometry(w, d, sx, sz); g.rotateX(-Math.PI / 2);
  const p = g.attributes.position;
  for (let i = 0; i < p.count; i++) p.setY(i, heightFn(p.getX(i), p.getZ(i) + zOff));
  g.computeVertexNormals(); return g;
}

function dunes(k, opt = {}) {
  const { scene, pal, isLight, side } = k;
  const camera = k.persp(36, [0, 4.8, 17], [0, 1.2, -12]);
  const sunX = side < 0 ? 0.24 : 0.76, horizon = 0.5 + 0.5 * new THREE.Vector3(0, 0, -1e5).project(camera).y;
  const sky = isLight ? hx.mix(pal.from, '#ffffff', 0.3) : pal.to;
  const haze = isLight ? hx.mix(pal.to, pal.peach, 0.25) : hx.mix(pal.from, pal.accent, 0.3);
  k.backdrop(`
    uniform vec3 uSky, uHaze, uSun; uniform vec2 uSunPos; uniform float uDisc, uLight;
    void main(){
      float t = smoothstep(${horizon.toFixed(3)} - 0.04, 1.0, vUv.y);
      vec3 col = mix(uHaze, uSky, pow(t, 0.7));
      vec2 d = (vUv - uSunPos) * vec2(uAspect, 1.);
      float r = length(d);
      col = mix(col, uSun, (1. - smoothstep(0., 0.75, r)) * (1. - smoothstep(0., 0.75, r)) * (0.35 + 0.2 * uLight));
      col = mix(col, uSun, (1. - smoothstep(uDisc, uDisc + 0.006, r)) * 0.85);
      gl_FragColor = vec4(toScene(col), 1.);
    }`, { uSky: { value: k.V(sky) }, uHaze: { value: k.V(haze) }, uSun: { value: k.V(isLight ? hx.mix(pal.yellow, '#ffffff', 0.86) : hx.mix(pal.accent, pal.yellow, 0.35)) },
    uSunPos: { value: new THREE.Vector2(sunX, horizon + 0.075) }, uDisc: { value: opt.pixel ? 0.085 : 0.05 }, uLight: { value: isLight ? 1 : 0 } });
  scene.fog = new THREE.Fog(k.fogColor(haze), 16, 70);
  scene.add(new THREE.HemisphereLight(new THREE.Color(isLight ? '#ffffff' : hx.mix(pal.blue, pal.text, 0.3)), new THREE.Color(isLight ? pal.bg : pal.bg), isLight ? 1.7 : 0.75));
  const sun = new THREE.DirectionalLight(new THREE.Color(isLight ? '#fff3e0' : hx.mix(pal.accent, '#ffffff', 0.45)), isLight ? 2.4 : 3.0);
  sun.position.set(side * 44, 11, -14); sun.target.position.set(0, 0, 0); scene.add(sun); scene.add(sun.target);
  sun.castShadow = true; sun.shadow.mapSize.set(4096, 4096);
  const sc = sun.shadow.camera; sc.left = -60; sc.right = 60; sc.top = 50; sc.bottom = -50; sc.near = 1; sc.far = 180;
  sun.shadow.bias = -0.0006; sun.shadow.normalBias = 0.12; sun.shadow.radius = 7; sun.shadow.blurSamples = 20;
  const N = k.noise, o = k.range(0, 50);
  const softAbs = v => Math.sqrt(v * v + 0.012);
  const height = (x, z) => {
    const wx = x + N.fbm(x * 0.02 + o, z * 0.02, 2) * 15, wz = z + N.fbm(x * 0.02 + 40, z * 0.02 + o, 2) * 11;
    const r1 = 1 - softAbs(N.n2(wx * 0.034 + o, wz * 0.052 + 3.1)), r2 = 1 - softAbs(N.n2(wx * 0.075 + 11, wz * 0.11 + o));
    let h = Math.pow(r1, 2.4) * 5.2 + Math.pow(r2, 3) * 1.1 + N.fbm(x * 0.015 + 9, z * 0.015 + o, 2) * 2.4;
    const dist = 17 - z;
    h *= 0.3 + 0.7 * smooth(1, 20, dist);
    h *= 1 + smooth(34, 84, dist) * 1.1;
    return h - 1.4;
  };
  const sand = isLight ? hx.mix(pal.bg, pal.peach, 0.22) : hx.mix(hx.mix(pal.bg, pal.accent, 0.22), pal.text, 0.14);
  const mesh = new THREE.Mesh(terrainMesh(k, 170, 110, opt.pixel ? 170 : 720, opt.pixel ? 110 : 470, height, -30),
    new THREE.MeshStandardMaterial({ color: k.L(sand), roughness: 1, metalness: 0, flatShading: !!opt.pixel }));
  mesh.position.z = -30; mesh.castShadow = true; mesh.receiveShadow = true; scene.add(mesh);
  return { camera, bloom: isLight ? 0.05 : 0.22, calm: isLight ? 0.1 : 0.05, vig: 0.3, softShadows: true };
}

function topo(k) {
  const { scene, pal, isLight } = k;
  const camera = k.persp(26, [k.range(-3, 3), 30, 15], [0, 0, 1]);
  k.gradientBackdrop();
  const N = k.noise, o = k.range(0, 60);
  const height = (x, z) => N.fbm(x * 0.045 + o, z * 0.045 - o, 4) * 4.2 + N.n2(x * 0.014 + 5, z * 0.014 + o) * 3.2;
  const geo = terrainMesh(k, 110, 80, 440, 320, height);
  const hA = new Float32Array(geo.attributes.position.count);
  for (let i = 0; i < hA.length; i++) hA[i] = geo.attributes.position.getY(i);
  geo.setAttribute('aH', new THREE.BufferAttribute(hA, 1));
  const baseA = isLight ? hx.mix(pal.to, pal.border, 0.25) : pal.dim, baseB = isLight ? hx.mix(pal.from, '#ffffff', 0.35) : hx.mix(pal.bg, pal.text, 0.07);
  const mat = new THREE.ShaderMaterial({
    uniforms: { uA: { value: k.V(baseA) }, uB: { value: k.V(baseB) }, uLine: { value: k.V(isLight ? hx.mix(pal.border, pal.text, 0.35) : hx.mix(pal.border, pal.text, 0.2)) },
      uMajor: { value: k.V(pal.accent) }, uFog: { value: k.V(k.fogHex) }, uLw: { value: 1.5 * k.px + 0.35 }, uDensity: { value: 2.6 } },
    vertexShader: 'attribute float aH; varying float vH; varying vec3 vW; varying vec3 vN; void main(){ vH = aH; vN = normal; vec4 w = modelMatrix * vec4(position, 1.); vW = w.xyz; gl_Position = projectionMatrix * viewMatrix * w; }',
    fragmentShader: `uniform vec3 uA, uB, uLine, uMajor, uFog; uniform float uLw, uDensity; varying float vH; varying vec3 vW; varying vec3 vN;\n${GLSL}
      void main(){
        float h = vH * uDensity, w = fwidth(h), d = abs(fract(h - 0.5) - 0.5);
        float line = (1. - smoothstep(w * (uLw - 0.5), w * (uLw + 0.5), d)) * (1. - smoothstep(0.22, 0.5, w));
        float h5 = h / 5., w5 = fwidth(h5), d5 = abs(fract(h5 - 0.5) - 0.5);
        float major = (1. - smoothstep(w5 * (uLw * 1.7 - 0.5), w5 * (uLw * 1.7 + 0.5), d5)) * (1. - smoothstep(0.22, 0.5, w5));
        float shade = 0.5 + 0.5 * dot(normalize(vN), normalize(vec3(-0.55, 0.62, 0.4)));
        vec3 col = mix(uA, uB, smoothstep(0.25, 0.95, shade));
        col = mix(col, uLine, line * 0.6); col = mix(col, uMajor, major * 0.9);
        col = mix(col, uFog, smoothstep(30., 60., length(vW - cameraPosition)) * 0.85);
        gl_FragColor = vec4(toScene(col), 1.);
      }`,
  });
  scene.add(new THREE.Mesh(geo, mat));
  return { camera, bloom: isLight ? 0.0 : 0.12, calm: isLight ? 0.12 : 0.05, vig: 0.42 };
}

function gridWorld(k, { mono = false } = {}) {
  const { scene, pal, isLight, side } = k;
  const camera = k.persp(50, [0, 1.9, 12], [0, 1.9, -100]);
  const lineA = mono ? pal.accent : pal.blue, lineB = pal.accent;
  const groundHex = mono ? pal.dim : (isLight ? hx.mix(pal.to, pal.border, 0.2) : pal.dim);
  const glowHex = mono ? hx.mix(pal.dim, pal.accent, 0.16) : (isLight ? hx.mix(pal.from, pal.peach, 0.5) : hx.mix(pal.from, pal.accent, 0.45));
  const skyTop = mono ? pal.dim : (isLight ? pal.from : pal.to);
  const sunPos = new THREE.Vector2(mono ? 0.5 : (side < 0 ? 0.38 : 0.62), 0.655);
  k.backdrop(`
    uniform vec3 uTop, uGlow, uSunA, uSunB, uStar; uniform vec2 uSunPos; uniform float uSun, uStars;
    void main(){
      float hz = 0.5;
      float t = smoothstep(hz, 1.0, vUv.y);
      vec3 col = mix(uGlow, uTop, pow(t, 0.55));
      vec2 g = floor(gl_FragCoord.xy / (9. * uPx)); vec2 f = fract(gl_FragCoord.xy / (9. * uPx)) - 0.5;
      float st = step(0.985, hash21(g + uSeed)) * (1. - smoothstep(0.12, 0.3, length(f + (hash22(g) - 0.5) * 0.5)));
      col = mix(col, uStar, st * uStars * smoothstep(hz + 0.08, 0.95, vUv.y) * (0.4 + 0.6 * hash21(g * 1.7)));
      vec2 d = (vUv - uSunPos) * vec2(uAspect, 1.); float r = length(d), R = 0.19;
      float band = (vUv.y - (uSunPos.y - R)) / (2. * R);
      float gapHalf = max(0., 0.42 * (0.6 - band) / 0.6), stripe = abs(fract(band * 10.) - 0.5), aa = fwidth(band * 10.) * 0.75;
      float cut = (1. - smoothstep(gapHalf - aa, gapHalf + aa, stripe)) * step(0.004, gapHalf);
      float inSun = (1. - smoothstep(R - 0.0015, R + 0.0015, r)) * (1. - cut);
      vec3 sunc = mix(uSunB, uSunA, smoothstep(0.05, 0.9, band));
      float disc = 1. - smoothstep(R - 0.0015, R + 0.0015, r);
      col = mix(col, uSunB, (1. - smoothstep(R, R * 1.9, r)) * 0.16 * uSun);
      col = mix(col, mix(uTop, uGlow, 0.25), disc * uSun);
      col = mix(col, sunc, inSun * uSun);
      gl_FragColor = vec4(toScene(col) * (1. + inSun * uSun * 0.12), 1.);
    }`, { uTop: { value: k.V(skyTop) }, uGlow: { value: k.V(glowHex) }, uSunA: { value: k.V(pal.yellow) }, uSunB: { value: k.V(pal.accent) }, uStar: { value: k.V(pal.text) },
    uSunPos: { value: sunPos }, uSun: { value: mono ? 0 : 1 }, uStars: { value: isLight ? 0 : (mono ? 0.5 : 0.9) } });
  const N = k.noise, o = k.range(0, 40);
  const height = (x, z) => {
    const ax = Math.abs(x), m = smooth(9, 44, ax);
    const ridge = 1 - Math.abs(N.n2(x * 0.045 + o, z * 0.045));
    return m * (ridge * ridge * 11 + N.fbm(x * 0.09, z * 0.09 + o, 3) * 3.5 + 2.2) * (0.55 + 0.45 * smooth(-10, -70, z));
  };
  const geo = terrainMesh(k, 300, 300, 150, 150, height, -138);
  const mat = new THREE.ShaderMaterial({
    uniforms: { uGround: { value: k.V(groundHex) }, uLA: { value: k.V(lineA) }, uLB: { value: k.V(lineB) }, uFog: { value: k.V(glowHex) }, uLw: { value: 1.3 * k.px + 0.4 }, uGain: { value: isLight ? 0.0 : (mono ? 0.9 : 1.1) }, uMix: { value: isLight ? 0.75 : 1.0 } },
    vertexShader: 'varying vec3 vW; void main(){ vec4 w = modelMatrix * vec4(position, 1.); vW = w.xyz; gl_Position = projectionMatrix * viewMatrix * w; }',
    fragmentShader: `uniform vec3 uGround, uLA, uLB, uFog; uniform float uLw, uGain, uMix; varying vec3 vW;\n${GLSL}
      void main(){
        vec2 g = vW.xz / 2.0, w = fwidth(g), d = abs(fract(g - 0.5) - 0.5);
        vec2 l = (1. - smoothstep(w * (uLw - 0.5), w * (uLw + 0.5), d)) * (1. - smoothstep(0.25, 0.6, w));
        float line = max(l.x, l.y);
        float dist = length(vW - cameraPosition), fog = smoothstep(20., 135., dist);
        vec3 lc = mix(uLA, uLB, smoothstep(10., 90., dist));
        vec3 col = mix(uGround, lc, line * uMix * (1. - fog * 0.55));
        col = mix(col, uFog, fog * fog);
        gl_FragColor = vec4(toScene(col) * (1. + line * uGain * (1. - fog)), 1.);
      }`,
  });
  const mesh = new THREE.Mesh(geo, mat); mesh.position.z = -138; scene.add(mesh);
  return { camera, bloom: isLight ? 0.04 : (mono ? 0.4 : 0.2), calm: isLight ? 0.1 : 0.03, vig: 0.36 };
}
const synthgrid = k => gridWorld(k);

function starfield(k) {
  const { scene, pal, isLight, side } = k;
  const camera = k.persp(30, [0, 0, 16], [0, 0, 0]);
  k.backdrop(`
    uniform vec3 uFrom, uTo, uN1, uN2, uN3, uStar, uTint; uniform float uStars, uNeb;
    float layer(vec2 fc, float cell, float prob, float rad){
      vec2 g = floor(fc / cell), f = fract(fc / cell);
      vec2 o = 0.15 + 0.7 * hash22(g + uSeed);
      float on = step(1. - prob, hash21(g * 1.3 + uSeed * 2.));
      float sz = rad * (0.5 + hash21(g + 9.1));
      return on * (1. - smoothstep(sz * 0.4, sz, length(f - o) * cell)) * (0.35 + 0.65 * hash21(g + 3.3));
    }
    void main(){
      vec2 p = vUv * vec2(uAspect, 1.);
      vec3 col = mix(uFrom, uTo, smoothstep(0., 1., vUv.y * 0.7 + vUv.x * 0.3));
      vec2 q = p * 1.3 + uSeed; q += 0.5 * vec2(fbm(q * 1.2), fbm(q * 1.2 + 4.7));
      float n1 = smoothstep(0.42, 0.85, fbm(q)), n2 = smoothstep(0.45, 0.9, fbm(q * 0.8 + 11.)), n3 = smoothstep(0.5, 0.92, fbm(q * 1.6 + 23.));
      col = mix(col, uN1, n1 * 0.3 * uNeb); col = mix(col, uN2, n2 * 0.26 * uNeb); col = mix(col, uN3, n3 * 0.2 * uNeb);
      vec2 fc = gl_FragCoord.xy / uPx;
      float s = layer(fc, 22., 0.22, 1.5) * 0.55 + layer(fc + 91., 58., 0.3, 2.4) * 0.85 + layer(fc + 37., 190., 0.42, 4.2);
      float big = layer(fc + 37., 190., 0.42, 4.2);
      vec3 sc = mix(uStar, uTint, hash21(floor(fc / 58.)) * 0.6);
      col = mix(col, sc, clamp(s, 0., 1.) * uStars);
      gl_FragColor = vec4(toScene(col) * (1. + big * 2.5 * uStars), 1.);
    }`, { uFrom: { value: k.V(pal.from) }, uTo: { value: k.V(pal.to) }, uN1: { value: k.V(pal.mauve) }, uN2: { value: k.V(pal.blue) }, uN3: { value: k.V(pal.accent) },
    uStar: { value: k.V(isLight ? pal.border : hx.mix(pal.text, '#ffffff', 0.5)) }, uTint: { value: k.V(pal.blue) }, uStars: { value: isLight ? 0.35 : 0.95 }, uNeb: { value: isLight ? 0.5 : 1 } });
  // Planet in the sidebar-side corner: crescent lit from the centre of the frame.
  const R = k.range(4.6, 5.8), pos = new THREE.Vector3(side * k.range(7.0, 8.2), -k.range(4.2, 5.4), -4);
  const lightDir = new THREE.Vector3(-side * 0.75, 0.6, 0.28).normalize();
  const cA = isLight ? hx.mix(pal.bg, pal.accent, 0.3) : hx.mix(pal.bg, pal.accent, 0.55), cB = isLight ? hx.mix(pal.bg, pal.mauve, 0.2) : hx.mix(pal.dim, pal.mauve, 0.45);
  const planet = new THREE.Mesh(new THREE.SphereGeometry(R, 200, 140), new THREE.ShaderMaterial({
    uniforms: { uA: { value: k.V(cA) }, uB: { value: k.V(cB) }, uRim: { value: k.V(pal.accent) }, uL: { value: lightDir }, uSeed: { value: k.seedF }, uDay: { value: isLight ? 1 : 0 } },
    vertexShader: 'varying vec3 vN; varying vec3 vP; varying vec3 vV; void main(){ vN = normalize(mat3(modelMatrix) * normal); vP = position; vec4 w = modelMatrix * vec4(position, 1.); vV = normalize(cameraPosition - w.xyz); gl_Position = projectionMatrix * viewMatrix * w; }',
    fragmentShader: `uniform vec3 uA, uB, uRim, uL; uniform float uSeed, uDay; varying vec3 vN; varying vec3 vP; varying vec3 vV;\n${GLSL}
      void main(){
        vec3 n = normalize(vN);
        float bands = fbm(vec2(vP.y * 0.9 + fbm(vP.xz * 0.35 + uSeed) * 1.6, vP.x * 0.12 + uSeed));
        vec3 alb = s2l(mix(uB, uA, smoothstep(0.3, 0.7, bands)));
        float ndl = dot(n, uL), lit = smoothstep(-0.12, 0.55, ndl);
        vec3 col = alb * (mix(0.02, 0.5, uDay) + lit * mix(1.7, 1.0, uDay));
        float fres = pow(1. - max(dot(n, normalize(vV)), 0.), 3.2);
        col += s2l(uRim) * fres * (0.2 + 1.5 * smoothstep(-0.25, 0.5, ndl)) * mix(1., 0.35, uDay);
        gl_FragColor = vec4(col, 1.);
      }` }));
  planet.position.copy(pos); scene.add(planet);
  const halo = new THREE.Mesh(new THREE.SphereGeometry(R * 1.09, 128, 96), new THREE.ShaderMaterial({
    uniforms: { uRim: { value: k.V(pal.accent) }, uL: { value: lightDir }, uGain: { value: isLight ? 0.25 : 0.9 } },
    vertexShader: 'varying vec3 vN; varying vec3 vV; void main(){ vN = normalize(mat3(modelMatrix) * normal); vec4 w = modelMatrix * vec4(position, 1.); vV = normalize(cameraPosition - w.xyz); gl_Position = projectionMatrix * viewMatrix * w; }',
    fragmentShader: `uniform vec3 uRim, uL; uniform float uGain; varying vec3 vN; varying vec3 vV;\n${GLSL}
      void main(){ vec3 n = normalize(vN); float a = pow(max(dot(-n, normalize(vV)), 0.), 2.6) * smoothstep(-0.5, 0.5, dot(n, uL)); gl_FragColor = vec4(s2l(uRim) * a * uGain, 1.); }`,
    side: THREE.BackSide, blending: THREE.AdditiveBlending, transparent: true, depthWrite: false }));
  halo.position.copy(pos); scene.add(halo);
  if (k.rnd() < 0.6) {
    const ring = new THREE.Mesh(new THREE.RingGeometry(R * 1.35, R * 2.05, 256, 1), new THREE.ShaderMaterial({
      uniforms: { uC: { value: k.V(hx.mix(pal.accent, pal.text, 0.35)) }, uIn: { value: R * 1.35 }, uOut: { value: R * 2.05 }, uGain: { value: isLight ? 0.3 : 0.55 } },
      vertexShader: 'varying vec2 vP; void main(){ vP = position.xy; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.); }',
      fragmentShader: `uniform vec3 uC; uniform float uIn, uOut, uGain; varying vec2 vP;\n${GLSL}
        void main(){ float t = (length(vP) - uIn) / (uOut - uIn); float a = smoothstep(0., 0.06, t) * (1. - smoothstep(0.9, 1., t)) * (0.35 + 0.65 * vnoise(vec2(t * 46., 1.))) * (0.5 + 0.5 * vnoise(vec2(t * 11., 7.)));
          gl_FragColor = vec4(s2l(uC) * a * uGain, 1.); }`,
      side: THREE.DoubleSide, blending: THREE.AdditiveBlending, transparent: true, depthWrite: false }));
    ring.position.copy(pos); ring.rotation.set(-1.32 + k.range(-0.12, 0.12), side * k.range(0.15, 0.4), 0); scene.add(ring);
  }
  const moon = new THREE.Mesh(new THREE.SphereGeometry(k.range(0.45, 0.8), 96, 64), new THREE.MeshStandardMaterial({ color: k.L(hx.mix(pal.bg, pal.text, isLight ? 0.2 : 0.45)), roughness: 1 }));
  moon.position.set(-side * k.range(4.5, 7), k.range(2.6, 4.2), -6); scene.add(moon);
  const dl = new THREE.DirectionalLight(0xffffff, isLight ? 2.2 : 3.2); dl.position.copy(new THREE.Vector3(-side * 0.55, 0.45, 0.7).multiplyScalar(30).add(moon.position)); dl.target = moon; scene.add(dl);
  scene.add(new THREE.AmbientLight(0xffffff, isLight ? 1.2 : 0.03));
  return { camera, bloom: isLight ? 0.05 : 0.5, calm: isLight ? 0.12 : 0.02, vig: 0.3 };
}

// Flying through space: stars streak past the camera from a vanishing point.
function warp(k) {
  const { scene, pal, isLight } = k;
  const camera = k.persp(60, [0, 0, 0], [0, 0, -1], 0.01, 400);
  k.backdrop(`
    uniform vec3 uFrom, uTo, uN1, uN2, uCore, uStar; uniform float uNeb, uStars;
    void main(){
      vec2 p = (vUv - 0.5) * vec2(uAspect, 1.);
      float r = length(p);
      vec3 col = mix(uTo, uFrom, smoothstep(0.0, 0.95, r));
      vec2 q = p * 1.6 + uSeed; q += 0.45 * vec2(fbm(q * 1.1), fbm(q * 1.1 + 5.2));
      col = mix(col, uN1, smoothstep(0.45, 0.9, fbm(q)) * 0.22 * uNeb);
      col = mix(col, uN2, smoothstep(0.5, 0.92, fbm(q * 0.7 + 17.)) * 0.18 * uNeb);
      col = mix(col, uCore, (1. - smoothstep(0., 0.5, r)) * (1. - smoothstep(0., 0.5, r)) * 0.13 * uNeb);
      vec2 g = floor(gl_FragCoord.xy / (13. * uPx)), f = fract(gl_FragCoord.xy / (13. * uPx)) - 0.5;
      float st = step(0.93, hash21(g + uSeed)) * (1. - smoothstep(0.05, 0.16, length(f + (hash22(g) - 0.5) * 0.6)));
      col = mix(col, uStar, st * uStars * (0.25 + 0.5 * hash21(g * 1.9)));
      gl_FragColor = vec4(toScene(col), 1.);
    }`, { uFrom: { value: k.V(pal.from) }, uTo: { value: k.V(isLight ? pal.to : hx.mix(pal.dim, pal.to, 0.5)) }, uN1: { value: k.V(pal.mauve) }, uN2: { value: k.V(pal.blue) },
    uCore: { value: k.V(pal.accent) }, uStar: { value: k.V(isLight ? pal.border : pal.text) }, uNeb: { value: isLight ? 0.6 : 1 }, uStars: { value: isLight ? 0.3 : 0.7 } });

  const D = 60, COUNT = 3400;
  const geo = new THREE.PlaneGeometry(1, 1);
  const aStar = new Float32Array(COUNT * 4), aTint = new Float32Array(COUNT * 4);
  const tints = [pal.text, pal.text, pal.text, pal.blue, pal.accent, pal.teal, pal.peach, pal.mauve].map(h => (isLight ? hx.mix(h, pal.bg, 0.35) : hx.mix(h, '#ffffff', 0.35)));
  for (let i = 0; i < COUNT; i++) {
    // Uniform over a disc, pushed off the axis so nothing flies straight into the lens.
    const a = k.range(0, Math.PI * 2), rad = 1.2 + Math.sqrt(k.rnd()) * 30;
    const [r, g, b] = hx.rgb(k.pick(tints)), bright = 0.35 + 0.65 * k.rnd() ** 2, size = 0.6 + 1.6 * k.rnd() ** 3;
    aStar.set([Math.cos(a) * rad, Math.sin(a) * rad, k.range(0, D), size], i * 4);
    aTint.set([r, g, b, bright], i * 4);
  }
  geo.setAttribute('aStar', new THREE.InstancedBufferAttribute(aStar, 4));
  geo.setAttribute('aTint', new THREE.InstancedBufferAttribute(aTint, 4));
  const mat = new THREE.ShaderMaterial({
    uniforms: { uD: { value: D }, uLen: { value: 7.5 }, uF: { value: 1 / Math.tan(THREE.MathUtils.degToRad(30)) },
      uAspect: { value: k.aspect }, uRes: { value: new THREE.Vector2(k.W, k.H) }, uPx: { value: k.px }, uGain: { value: isLight ? 0.9 : 4.2 } },
    vertexShader: `attribute vec4 aStar, aTint; uniform float uD, uLen, uF, uAspect, uPx, uGain; uniform vec2 uRes; varying vec2 vUv; varying vec4 vCol;
      void main(){
        float d = aStar.z + 0.35;                                     // distance ahead of the camera
        vec2 head = aStar.xy / d * uF, tail = aStar.xy / (d + uLen * (0.35 + d * 0.06)) * uF;   // NDC, y up
        vec2 hp = head * vec2(uRes.y, uRes.y) * 0.5, tp = tail * vec2(uRes.y, uRes.y) * 0.5;      // pixels from centre
        vec2 dir = hp - tp; float len = max(length(dir), 0.001); dir /= len;
        float w = clamp(aStar.w * 15.0 / d, 1.5, 9.0) * uPx;
        vec2 pos = mix(hp + dir * w, tp - dir * w, uv.y) + vec2(-dir.y, dir.x) * (uv.x - 0.5) * 2.0 * w;
        vUv = uv; 
        float fade = (1. - smoothstep(uD * 0.55, uD, d)) * smoothstep(0.35, 1.6, d);
        vCol = vec4(aTint.rgb, aTint.a * fade * uGain * clamp(2.2 * w / max(len * 0.12 + w, 0.001), 0.25, 1.0));
        gl_Position = vec4(pos / (uRes * 0.5), 0., 1.);
      }`,
    fragmentShader: `varying vec2 vUv; varying vec4 vCol;\n${GLSL}
      void main(){
        float across = clamp(1. - abs(vUv.x - 0.5) * 2., 0., 1.), along = clamp(vUv.y, 0., 1.);
        float a = pow(across, 1.6) * (1. - smoothstep(0.0, 1.0, along)) * (0.35 + 0.65 * (1. - smoothstep(0.0, 0.25, along)));
        ${isLight ? 'gl_FragColor = vec4(toScene(vCol.rgb), clamp(a * vCol.a, 0., 1.));' : 'gl_FragColor = vec4(s2l(vCol.rgb) * a * vCol.a, 1.);'}
      }`,
    transparent: true, depthTest: false, depthWrite: false, blending: isLight ? THREE.NormalBlending : THREE.AdditiveBlending });
  const stars = new THREE.InstancedMesh(geo, mat, COUNT); stars.frustumCulled = false; scene.add(stars);
  return { camera, bloom: isLight ? 0.03 : 0.42, calm: isLight ? 0.1 : 0.02, vig: 0.34 };
}

// ───────────────────────────── atmospheres ─────────────────────────────
function mesh(k) {
  const { pal, isLight } = k;
  const camera = k.persp(30, [0, 0, 16], [0, 0, 0]);
  const c = [pal.accent, pal.blue, pal.mauve, pal.teal].sort(() => k.rnd() - 0.5);
  k.backdrop(`
    uniform vec3 uFrom, uTo, uC1, uC2, uC3, uHi; uniform float uAmt, uFold;
    float field(vec2 p){ vec2 q = p * 0.75 + uSeed; q += 0.55 * vec2(fbm3(q * 0.9 + 1.7), fbm3(q * 0.9 + 8.3)); return fbm3(q); }
    void main(){
      vec2 p = vUv * vec2(uAspect, 1.);
      vec3 col = mix(uFrom, uTo, smoothstep(0., 1., vUv.y * 0.6 + vUv.x * 0.4));
      float a = field(p), b = field(p * 0.8 + 13.), c = field(p * 1.15 + 29.);
      col = mix(col, uC1, smoothstep(0.38, 0.78, a) * uAmt);
      col = mix(col, uC2, smoothstep(0.42, 0.82, b) * uAmt * 0.85);
      col = mix(col, uC3, smoothstep(0.46, 0.86, c) * uAmt * 0.7);
      float e = 0.012; vec2 gr = vec2(field(p + vec2(e, 0.)) - field(p - vec2(e, 0.)), field(p + vec2(0., e)) - field(p - vec2(0., e))) / (2. * e);
      float fold = dot(normalize(vec3(-gr * 0.55, 1.)), normalize(vec3(-0.5, 0.6, 0.62)));
      col = mix(col, uHi, clamp((fold - 0.62) * 1.6, -1., 1.) * uFold);
      gl_FragColor = vec4(toScene(col), 1.);
    }`, { uFrom: { value: k.V(pal.from) }, uTo: { value: k.V(pal.to) }, uC1: { value: k.V(c[0]) }, uC2: { value: k.V(c[1]) }, uC3: { value: k.V(c[2]) },
    uHi: { value: k.V(isLight ? '#ffffff' : pal.text) }, uAmt: { value: isLight ? 0.32 : 0.55 }, uFold: { value: isLight ? 0.24 : 0.16 } });
  return { camera, bloom: 0, calm: isLight ? 0.08 : 0.04, vig: 0.3 };
}

function aurora(k) {
  const { scene, pal, isLight } = k;
  const camera = k.persp(34, [0, 2.4, 18], [0, 4.2, -10]);
  const sky = isLight ? hx.mix(pal.from, '#ffffff', 0.25) : pal.to, haze = isLight ? pal.to : hx.mix(pal.from, pal.teal, 0.12);
  k.backdrop(`
    uniform vec3 uSky, uHaze, uA, uB, uStar; uniform float uGain, uStars;
    float curtain(vec2 p, float y0, float ph, float fr){
      float edge = y0 + 0.07 * sin(p.x * fr + ph + uSeed) + 0.05 * (fbm3(vec2(p.x * 1.6 + ph, uSeed)) - 0.5);
      float d = p.y - edge;
      float rays = 0.45 + 0.55 * fbm(vec2(p.x * 26. + ph * 3., d * 1.2 + uSeed));
      return smoothstep(-0.012, 0.03, d) * exp(-max(d, 0.) * 5.2) * rays;
    }
    void main(){
      vec2 p = vUv * vec2(uAspect, 1.);
      vec3 col = mix(uHaze, uSky, smoothstep(0.2, 1., vUv.y));
      vec2 g = floor(gl_FragCoord.xy / (11. * uPx)), f = fract(gl_FragCoord.xy / (11. * uPx)) - 0.5;
      float st = step(0.978, hash21(g + uSeed)) * (1. - smoothstep(0.1, 0.26, length(f + (hash22(g) - 0.5) * 0.5)));
      col = mix(col, uStar, st * uStars * (0.4 + 0.6 * hash21(g * 2.1)));
      float c1 = curtain(p, 0.5, 0.0, 2.6), c2 = curtain(p, 0.62, 2.1, 1.9), c3 = curtain(p, 0.4, 4.4, 3.3);
      col = mix(col, uA, clamp(c1 * 0.75 + c3 * 0.4, 0., 1.) * uGain);
      col = mix(col, uB, clamp(c2 * 0.6, 0., 1.) * uGain);
      gl_FragColor = vec4(toScene(col) * (1. + (c1 + c2 * 0.7) * uGain * 0.5), 1.);
    }`, { uSky: { value: k.V(sky) }, uHaze: { value: k.V(haze) }, uA: { value: k.V(pal.teal) }, uB: { value: k.V(pal.accent) }, uStar: { value: k.V(pal.text) },
    uGain: { value: isLight ? 0.4 : 0.8 }, uStars: { value: isLight ? 0 : 0.8 } });
  scene.fog = new THREE.Fog(k.fogColor(haze), 16, 78);
  scene.add(new THREE.HemisphereLight(new THREE.Color(isLight ? '#ffffff' : pal.teal), new THREE.Color(pal.dim), isLight ? 1.6 : 0.5));
  const dl = new THREE.DirectionalLight(new THREE.Color(isLight ? '#ffffff' : hx.mix(pal.teal, pal.text, 0.4)), isLight ? 1.6 : 1.1); dl.position.set(-8, 14, -30); scene.add(dl);
  const N = k.noise;
  [[-22, 1.0, 0.0], [-40, 1.7, 21.0], [-64, 2.6, 47.0]].forEach(([z, amp, o], i) => {
    const height = (x, zz) => { const r = 1 - Math.abs(N.n2(x * 0.035 + o, zz * 0.05 + o)); return (r * r * 6.5 + N.fbm(x * 0.09 + o, zz * 0.09, 3) * 2.2) * amp * smooth(8, -8, zz) - 0.5; };
    const base = isLight ? hx.mix(pal.bg, pal.border, 0.35 + i * 0.12) : hx.mix(pal.dim, pal.bg, 0.6 - i * 0.2);
    const m = new THREE.Mesh(terrainMesh(k, 220, 22, 120, 14, height), new THREE.MeshStandardMaterial({ color: k.L(base), flatShading: true, roughness: 1 }));
    m.position.z = z; scene.add(m);
  });
  return { camera, bloom: isLight ? 0.04 : 0.45, calm: isLight ? 0.12 : 0.03, vig: 0.32 };
}

function rain(k) {
  const { scene, pal, isLight, side } = k;
  const camera = k.persp(34, [0, 0, 16], [0, 0, 0]);
  k.gradientBackdrop({ glows: [
    { x: side < 0 ? 0.3 : 0.7, y: 0.3, r: 1.0, col: hx.mix(pal.accent, pal.from, 0.45), s: isLight ? 0.08 : 0.2 },
    { x: side < 0 ? 0.8 : 0.2, y: 0.42, r: 0.7, col: pal.blue, s: isLight ? 0.06 : 0.14 },
  ] });
  const blending = isLight ? THREE.NormalBlending : THREE.AdditiveBlending;
  const out = isLight ? 'gl_FragColor = vec4(toScene(vCol.rgb), a * vCol.a);' : 'gl_FragColor = vec4(s2l(vCol.rgb) * a * vCol.a, 1.);';
  const mk = (count, shape) => {
    const g = new THREE.PlaneGeometry(1, 1), col = new Float32Array(count * 4);
    g.setAttribute('aCol', new THREE.InstancedBufferAttribute(col, 4));
    const m = new THREE.InstancedMesh(g, new THREE.ShaderMaterial({
      vertexShader: 'attribute vec4 aCol; varying vec4 vCol; varying vec2 vUv; void main(){ vCol = aCol; vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * instanceMatrix * vec4(position, 1.); }',
      fragmentShader: `varying vec4 vCol; varying vec2 vUv;\n${GLSL}\nvoid main(){ ${shape} ${out} }`, transparent: true, depthWrite: false, depthTest: false, blending }), count);
    m.frustumCulled = false; scene.add(m); return { m, col };
  };
  const soft = h => hx.mix(h, isLight ? pal.bg : pal.text, 0.25);
  const cols = [pal.accent, pal.accent, pal.accent, pal.blue, pal.blue, pal.peach, pal.teal].map(soft);
  const M = new THREE.Matrix4(), q = new THREE.Quaternion(), s = new THREE.Vector3(), p = new THREE.Vector3();
  // Out-of-focus city lights: soft discs with a faint brighter rim, densest in a low band.
  const B = 84, bokeh = mk(B, 'float r = length(vUv - 0.5) * 2.; float a = (1. - smoothstep(0.62, 1.0, r)) * (0.75 + 0.25 * smoothstep(0.3, 0.8, r));');
  for (let i = 0; i < B; i++) {
    const far = i < 22, z = far ? k.range(-30, -16) : k.range(-14, -1), f = (16 - z) / 16;
    const r = (far ? k.range(2.6, 5.2) : k.range(0.5, 1.9)) * (0.7 + 0.3 * f);
    const band = (k.rnd() + k.rnd() + k.rnd()) / 3 * 2 - 1;
    p.set(k.range(-10.5, 10.5) * f, (band * 4.4 - 1.1) * f, z); s.set(r, r, 1); M.compose(p, q, s); bokeh.m.setMatrixAt(i, M);
    const [cr, cg, cb] = hx.rgb(k.pick(cols)); bokeh.col.set([cr, cg, cb, (far ? k.range(0.03, 0.06) : k.range(0.04, 0.13)) * (isLight ? 1.3 : 1)], i * 4);
  }
  const S = 340, streaks = mk(S, 'float a = (1. - smoothstep(0.08, 0.5, abs(vUv.x - 0.5))) * smoothstep(0., 0.3, vUv.y) * (1. - smoothstep(0.4, 1., vUv.y));');
  q.setFromEuler(new THREE.Euler(0, 0, 0.17));
  for (let i = 0; i < S; i++) {
    const z = k.range(-10, 6), f = (16 - z) / 16;
    p.set(k.range(-10.5, 10.5) * f, k.range(-5.6, 5.6) * f, z); s.set(k.range(0.01, 0.024), k.range(0.5, 2.0), 1); M.compose(p, q, s); streaks.m.setMatrixAt(i, M);
    const [cr, cg, cb] = hx.rgb(i % 6 === 0 ? pal.accent : i % 4 === 0 ? pal.blue : (isLight ? pal.border : pal.text)); streaks.col.set([cr, cg, cb, k.range(0.07, 0.24)], i * 4);
  }
  return { camera, bloom: isLight ? 0.03 : 0.3, calm: isLight ? 0.1 : 0.03, vig: 0.36 };
}

function paper(k) {
  const { scene, pal, isLight, side } = k;
  const camera = k.ortho(5, [0, 0, 20], [0, 0, 0]);
  k.gradientBackdrop();
  scene.add(new THREE.HemisphereLight(0xffffff, new THREE.Color(isLight ? pal.bg : pal.bg), isLight ? 1.35 : 1.25));
  const d = new THREE.DirectionalLight(0xffffff, isLight ? 1.5 : 1.3);
  d.position.set(-7, 10, 16); scene.add(d); d.castShadow = true; d.shadow.mapSize.set(4096, 4096);
  const c = d.shadow.camera; c.left = -12; c.right = 12; c.top = 9; c.bottom = -9; c.near = 1; c.far = 60;
  d.shadow.bias = -0.0005; d.shadow.radius = 9; d.shadow.blurSamples = 24;
  const layers = 7, N = k.noise, cx = -side * k.range(1.5, 3.5), cy = k.range(-0.8, 0.8), o = k.range(0, 30);
  const deep = isLight ? hx.mix(pal.to, pal.accent, 0.5) : hx.mix(pal.bg, pal.accent, 0.36);
  for (let i = 0; i < layers; i++) {
    const t = i / (layers - 1);
    const shape = new THREE.Shape();
    shape.moveTo(-14, -9); shape.lineTo(14, -9); shape.lineTo(14, 9); shape.lineTo(-14, 9); shape.closePath();
    if (i < layers - 1) {
      const R = 5.9 * (1 - t) ** 1.25 + 0.75, pts = [];
      for (let a = 0; a < 260; a++) {
        const th = (a / 260) * Math.PI * 2;
        const r = R * (1 + 0.2 * N.fbm(Math.cos(th) * 1.15 + o + i * 0.55, Math.sin(th) * 1.15 + i * 0.4, 3));
        pts.push(new THREE.Vector2(cx * (1 - t * 0.35) + Math.cos(th) * r * 1.62, cy + Math.sin(th) * r));
      }
      shape.holes.push(new THREE.Path(pts));
    }
    const tint = hx.mix(isLight ? pal.from : hx.mix(pal.bg, pal.text, 0.05), deep, t ** 1.3);
    const m = new THREE.Mesh(new THREE.ShapeGeometry(shape), new THREE.MeshStandardMaterial({ color: k.L(tint), roughness: 1, metalness: 0, side: THREE.DoubleSide }));
    m.position.z = -i * 0.5; m.castShadow = true; m.receiveShadow = true; scene.add(m);
  }
  return { camera, bloom: 0, calm: isLight ? 0.14 : 0.08, vig: 0.26, grain: 0.02, softShadows: true };
}

// ───────────────────────────── intentional pixel art ─────────────────────────────
function scanlines(k) {
  const o = gridWorld(k, { mono: true });
  return { ...o, pixel: 10, scan: 0.42, vig: 0.55, bloom: k.isLight ? 0.1 : 0.7 };
}
function pixels(k) {
  const { pal, isLight } = k;
  const o = dunes(k, { pixel: true });
  const ramp = isLight
    ? [hx.mix(pal.border, pal.text, 0.25), pal.border, hx.mix(pal.border, pal.bg, 0.55), pal.bg, hx.mix(pal.bg, '#ffffff', 0.6)]
    : [pal.dim, pal.bg, hx.mix(pal.bg, pal.accent, 0.35), hx.mix(pal.accent, pal.bg, 0.25), pal.accent, hx.mix(pal.yellow, pal.text, 0.3)];
  return { ...o, pixel: 12, palette: ramp.sort((a, b) => hx.lum(a) - hx.lum(b)), bloom: 0, calm: 0, vig: 0, grain: 0 };
}

const SCENES = { orbs, crystals, knot, ribbons, blocks, hex, dunes, topo, synthgrid, starfield, warp, mesh, aurora, rain, paper, scanlines, pixels };

// ───────────────────────────── post pipeline ─────────────────────────────
const FS_VERT = 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = vec4(position.xy, 0., 1.); }';
function makePost(renderer) {
  const cam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1), sc = new THREE.Scene(), quad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), null);
  quad.frustumCulled = false; sc.add(quad);
  const pass = (mat, target) => { quad.material = mat; renderer.setRenderTarget(target); renderer.render(sc, cam); };
  const bright = new THREE.ShaderMaterial({ uniforms: { tex: { value: null }, uT: { value: 0.75 } }, vertexShader: FS_VERT, depthTest: false,
    fragmentShader: 'uniform sampler2D tex; uniform float uT; varying vec2 vUv; void main(){ vec3 c = min(texture2D(tex, vUv).rgb, vec3(24.)); float l = max(c.r, max(c.g, c.b)); gl_FragColor = vec4(c * smoothstep(uT, uT + 0.9, l), 1.); }' });
  const blur = new THREE.ShaderMaterial({ uniforms: { tex: { value: null }, uDir: { value: new THREE.Vector2() } }, vertexShader: FS_VERT, depthTest: false,
    fragmentShader: `uniform sampler2D tex; uniform vec2 uDir; varying vec2 vUv;
      void main(){ vec3 c = texture2D(tex, vUv).rgb * 0.227027;
        c += (texture2D(tex, vUv + uDir * 1.3846).rgb + texture2D(tex, vUv - uDir * 1.3846).rgb) * 0.316216;
        c += (texture2D(tex, vUv + uDir * 3.2308).rgb + texture2D(tex, vUv - uDir * 3.2308).rgb) * 0.070270;
        gl_FragColor = vec4(c, 1.); }` });
  const final = new THREE.ShaderMaterial({
    uniforms: { tScene: { value: null }, tB0: { value: null }, tB1: { value: null }, tB2: { value: null }, tB3: { value: null }, tB4: { value: null },
      uBloom: { value: 0 }, uBase: { value: new THREE.Vector3() }, uCalm: { value: 0 }, uVigCol: { value: new THREE.Vector3() }, uVig: { value: 0 }, uGrain: { value: 0 },
      uLight: { value: 0 }, uRes: { value: new THREE.Vector2() }, uPix: { value: 0 }, uScan: { value: 0 }, uPalN: { value: 0 },
      uPal: { value: Array.from({ length: 6 }, () => new THREE.Vector3()) }, uPalL: { value: new Float32Array(6) } },
    vertexShader: FS_VERT, depthTest: false,
    fragmentShader: `uniform sampler2D tScene, tB0, tB1, tB2, tB3, tB4; uniform float uBloom, uCalm, uVig, uGrain, uLight, uPix, uScan, uPalN; uniform vec3 uBase, uVigCol; uniform vec2 uRes;
      uniform vec3 uPal[6]; uniform float uPalL[6]; varying vec2 vUv;\n${GLSL}
      float bayer(vec2 c){ int x = int(mod(c.x, 4.)), y = int(mod(c.y, 4.)); int i = x + y * 4;
        float m[16] = float[16](0., 8., 2., 10., 12., 4., 14., 6., 3., 11., 1., 9., 15., 7., 13., 5.); return (m[i] + 0.5) / 16.; }
      void main(){
        vec2 fc = gl_FragCoord.xy, uv = fc / uRes, cell = fc;
        if (uPix > 0.5) { cell = floor(fc / uPix); uv = (cell + 0.5) * uPix / uRes; }
        vec3 hdr = texture2D(tScene, uv).rgb;
        hdr += uBloom * (texture2D(tB0, uv).rgb * 0.5 + texture2D(tB1, uv).rgb * 0.7 + texture2D(tB2, uv).rgb * 0.9 + texture2D(tB3, uv).rgb * 1.1 + texture2D(tB4, uv).rgb * 1.3);
        vec3 col = l2s(aces(hdr));
        col = mix(col, uBase, uCalm);
        vec2 q = (uv - 0.5) * vec2(1.12, 1.0);
        col = mix(col, uVigCol, smoothstep(0.42, 1.05, length(q) * 1.45) * uVig);
        float lum = dot(col, vec3(0.2126, 0.7152, 0.0722));
        if (uLight < 0.5) col *= 1. - 0.3 * smoothstep(0.6, 1.0, lum); else col = mix(col, vec3(1.), 0.5 * (1. - smoothstep(0.0, 0.42, lum)));
        if (uPalN > 1.5) {
          float l = dot(col, vec3(0.2126, 0.7152, 0.0722)), th = bayer(cell); vec3 outc = uPal[0];
          for (int i = 0; i < 5; i++) { if (float(i) < uPalN - 1.5 && l >= uPalL[i]) { float t = clamp((l - uPalL[i]) / max(uPalL[i + 1] - uPalL[i], 1e-4), 0., 1.); outc = t > th ? uPal[i + 1] : uPal[i]; } }
          col = outc;
        }
        if (uScan > 0.) {
          float fy = fract(fc.y / uPix), fx = fract(fc.x / uPix);
          col *= 1. - uScan * (0.5 - 0.5 * cos(fy * 6.28318));
          col *= 1. - uScan * 0.35 * smoothstep(0.78, 1.0, fx);
        }
        col += (hash21(fc + 17.) - 0.5) * uGrain;
        gl_FragColor = vec4(col, 1.);
      }` });
  return { pass, bright, blur, final };
}

function renderOne(renderer, post, P, W, H) {
  const k = makeKit(P, renderer, W, H);
  const fn = SCENES[P.scene];
  if (!fn) throw new Error(`unknown scene: ${P.scene}`);
  const o = fn(k);
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = o.softShadows ? THREE.VSMShadowMap : THREE.PCFSoftShadowMap;
  renderer.shadowMap.needsUpdate = true;
  const pix = o.pixel ? Math.max(2, Math.round(o.pixel * k.px)) : 0;
  const sw = pix ? Math.ceil(W / pix) : W, sh = pix ? Math.ceil(H / pix) : H;
  const samples = sw * sh > 9500000 ? 2 : 4;
  const sceneRT = new THREE.WebGLRenderTarget(sw, sh, { type: THREE.HalfFloatType, samples, depthBuffer: true,
    minFilter: pix ? THREE.NearestFilter : THREE.LinearFilter, magFilter: pix ? THREE.NearestFilter : THREE.LinearFilter });
  renderer.setRenderTarget(sceneRT); renderer.setClearColor(0x000000, 1); renderer.clear();
  renderer.render(k.scene, o.camera);
  // bloom chain
  const levels = [];
  let src = sceneRT.texture, lw = Math.max(2, sw >> 1), lh = Math.max(2, sh >> 1);
  const bloomOn = (o.bloom || 0) > 0.001;
  for (let i = 0; i < 5; i++) {
    const a = new THREE.WebGLRenderTarget(lw, lh, { type: THREE.HalfFloatType, depthBuffer: false }), b = new THREE.WebGLRenderTarget(lw, lh, { type: THREE.HalfFloatType, depthBuffer: false });
    if (bloomOn) {
      if (i === 0) { post.bright.uniforms.tex.value = src; post.pass(post.bright, b); src = b.texture; }
      post.blur.uniforms.tex.value = src; post.blur.uniforms.uDir.value.set(1 / lw, 0); post.pass(post.blur, a);
      post.blur.uniforms.tex.value = a.texture; post.blur.uniforms.uDir.value.set(0, 1 / lh); post.pass(post.blur, b);
      src = b.texture;
    }
    levels.push(a, b); lw = Math.max(2, lw >> 1); lh = Math.max(2, lh >> 1);
  }
  const u = post.final.uniforms;
  u.tScene.value = sceneRT.texture;
  ['tB0', 'tB1', 'tB2', 'tB3', 'tB4'].forEach((n, i) => { u[n].value = levels[i * 2 + 1].texture; });
  u.uBloom.value = bloomOn ? o.bloom : 0;
  u.uBase.value.copy(k.V(hx.mix(k.pal.bg, k.pal.dim, 0.35))); u.uCalm.value = o.calm ?? 0.05;
  u.uVigCol.value.copy(k.V(k.isLight ? hx.mix(k.pal.to, k.pal.border, 0.25) : k.pal.dim)); u.uVig.value = o.vig ?? 0.3;
  u.uGrain.value = o.grain ?? 0.008; u.uLight.value = k.isLight ? 1 : 0; u.uRes.value.set(W, H);
  u.uPix.value = pix; u.uScan.value = o.scan || 0;
  const palN = o.palette ? Math.min(6, o.palette.length) : 0; u.uPalN.value = palN;
  for (let i = 0; i < 6; i++) {
    const hex = o.palette ? o.palette[Math.min(i, palN - 1)] : '#000000', [r, g, b] = hx.rgb(hex);
    u.uPal.value[i].copy(k.V(hex)); u.uPalL.value[i] = i < palN ? 0.2126 * r + 0.7152 * g + 0.0722 * b : 9;
  }
  post.pass(post.final, null);
  sceneRT.dispose(); levels.forEach(t => t.dispose());
  k.scene.traverse(obj => { if (obj.geometry) obj.geometry.dispose(); if (obj.material) (Array.isArray(obj.material) ? obj.material : [obj.material]).forEach(m => m.dispose()); });
  if (k.scene.environment) k.scene.environment.dispose();
}

async function main() {
  const P = await (await fetch('params.json')).json();
  const canvas = document.getElementById('gl');
  const tiles = Array.isArray(P.tiles) ? P.tiles : null;
  const W = tiles ? P.tileW : P.width, H = tiles ? P.tileH : P.height;
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: false, alpha: false, preserveDrawingBuffer: true, powerPreference: 'high-performance' });
  renderer.setPixelRatio(1); renderer.setSize(W, H, false);
  renderer.toneMapping = THREE.NoToneMapping; renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.debug.onShaderError = (gl, program, vs, fs) => {
    shaderErrors.push((gl.getShaderInfoLog(fs) || '') + (gl.getShaderInfoLog(vs) || '') + (gl.getProgramInfoLog(program) || ''));
  };
  const post = makePost(renderer);
  let out = canvas;
  if (tiles) {
    // Contact sheet. With a gutter/caption it becomes a labelled gallery; a tile carrying `ui`
    // gets a simulated Herdr window drawn over its art (see window.js).
    const cols = P.cols || 4, rows = Math.ceil(tiles.length / cols), gut = P.gutter || 0, cap = P.caption || 0;
    out = document.createElement('canvas');
    out.width = cols * W + (cols + 1) * gut; out.height = rows * (H + cap) + (rows + 1) * gut;
    const ctx = out.getContext('2d');
    if (gut || cap) { ctx.fillStyle = P.sheetBg || '#111318'; ctx.fillRect(0, 0, out.width, out.height); }
    const drawWindow = tiles.some(t => t.ui) ? (await import('./window.js')).drawWindow : null;
    const sans = '-apple-system, "Segoe UI", Helvetica, Arial, sans-serif';
    tiles.forEach((t, i) => {
      const x = gut + (i % cols) * (W + gut), y = gut + Math.floor(i / cols) * (H + cap + gut);
      ctx.save();
      if (t.ui) { ctx.beginPath(); ctx.roundRect(x, y, W, H, W * 0.0085); ctx.clip(); }
      if (t.scene) { renderOne(renderer, post, { ...P, ...t }, W, H); ctx.drawImage(canvas, x, y); }
      if (t.ui) drawWindow(ctx, x, y, W, H, t.ui);
      ctx.restore();
      if (!cap) return;
      // Caption strip under the tile: name, detail, palette chips on the right
      const mid = y + H + cap / 2, chips = t.swatches || [], chip = Math.round(cap * 0.42), gap = Math.round(chip * 0.22);
      ctx.textBaseline = 'middle'; ctx.textAlign = 'left';
      ctx.font = `600 ${Math.round(cap * 0.36)}px ${sans}`; ctx.fillStyle = '#f2f3f5'; ctx.fillText(t.label || '', x + 2, mid);
      const lw = ctx.measureText(t.label || '').width;
      ctx.font = `400 ${Math.round(cap * 0.3)}px ${sans}`; ctx.fillStyle = '#9aa0ab'; ctx.fillText(t.detail || '', x + lw + cap * 0.3, mid);
      chips.forEach((hex, j) => { ctx.fillStyle = hex; ctx.fillRect(x + W - (chips.length - j) * (chip + gap) + gap, mid - chip / 2, chip, chip); });
    });
  } else {
    renderOne(renderer, post, P, W, H);
  }
  if (shaderErrors.length) throw new Error('shader error: ' + shaderErrors[0].slice(0, 1500));
  const gl = renderer.getContext();
  if (gl.isContextLost()) throw new Error('WebGL context lost');
  const blob = await new Promise(r => out.toBlob(r, P.format || 'image/jpeg', P.quality || 0.92));
  if (!blob) throw new Error('canvas encode failed');
  await send('result', blob);
}

main().catch(e => send('error', String((e && e.stack) || e)));
