// The dollhouse: a house's blocks as a small 3D model, roof cut away, with the film's route through
// it and a marker that follows the camera as its clip plays. The model comes from the dollhouse stage:
// greedy-meshed quads, 7 unsigned 16-bit numbers each [dir, layer, u, v, h, w, color], gzipped.
import { fullscreenButton } from "./fullscreen.js";
import * as THREE from "three";
import { OrbitControls } from "../vendor/three/OrbitControls.js";
import { h, icon, bigScreen, reducedMotion } from "./util.js";

const AXES = [[1, 2], [0, 2], [0, 1]];
// Light baked per face: tops brightest, sides by direction, bottoms darkest.
const SHADE = [0.82, 0.74, 1.0, 0.5, 0.66, 0.9];

let indexP = null;
const index = () => (indexP ||= fetch("data/dollhouse/index.json").then((r) => (r.ok ? r.json() : {})).catch(() => ({})));

async function quads(file) {
  const r = await fetch(file);
  if (!r.ok) throw new Error(`${file}: ${r.status}`);
  let buf;
  if ("DecompressionStream" in window) buf = await new Response(r.body.pipeThrough(new DecompressionStream("gzip"))).arrayBuffer();
  else throw new Error("This browser cannot unpack the model.");
  return new Uint16Array(buf);
}

function meshOf(q, from, count, colors, size, opts) {
  const pos = new Float32Array(count * 12), col = new Float32Array(count * 12), idx = new Uint32Array(count * 6);
  const c3 = colors.map((hex) => new THREE.Color(hex));
  const ox = size[0] / 2, oz = size[2] / 2;
  for (let n = 0; n < count; n++) {
    const o = (from + n) * 7;
    const d = q[o], layer = q[o + 1], u = q[o + 2], v = q[o + 3], hh = q[o + 4], w = q[o + 5], ci = q[o + 6];
    const axis = d >> 1, plus = (d & 1) === 0, [ua, va] = AXES[axis];
    const at = layer + (plus ? 1 : 0);
    const corners = [[u, v], [u + hh, v], [u + hh, v + w], [u, v + w]];
    const color = c3[ci] || c3[0], s = SHADE[d];
    for (let k = 0; k < 4; k++) {
      const p = [0, 0, 0];
      p[axis] = at; p[ua] = corners[k][0]; p[va] = corners[k][1];
      const b = (n * 4 + k) * 3;
      pos[b] = p[0] - ox; pos[b + 1] = p[1]; pos[b + 2] = p[2] - oz;
      col[b] = color.r * s; col[b + 1] = color.g * s; col[b + 2] = color.b * s;
    }
    const i = n * 6, v0 = n * 4;
    idx.set([v0, v0 + 1, v0 + 2, v0, v0 + 2, v0 + 3], i);
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  geo.setAttribute("color", new THREE.BufferAttribute(col, 3));
  geo.setIndex(new THREE.BufferAttribute(idx, 1));
  const mat = new THREE.MeshBasicMaterial({ vertexColors: true, side: THREE.DoubleSide, ...opts });
  return new THREE.Mesh(geo, mat);
}

// Splits a route where the camera left the box, so a run never jumps across the house.
function runs(pts) {
  const out = [];
  let cur = [];
  for (let i = 0; i < pts.length; i++) {
    if (cur.length && pts[i][3] - pts[i - 1][3] > 1.2) { if (cur.length > 1) out.push(cur); cur = []; }
    cur.push(pts[i]);
  }
  if (cur.length > 1) out.push(cur);
  return out;
}

export async function hasDollhouse(id) { return !!(await index())[id]; }

export async function mountDollhouse(main, D, id) {
  const t = D.territories.find((x) => x.id === id);
  const info = (await index())[id];
  if (!t || !info) {
    main.replaceChildren(h("section.section", { style: { paddingTop: "8rem" } }, h("div.wrap.narrow",
      h("h1", "No dollhouse here"), h("p.muted", "This place has no house model yet."), h("a.btn", { href: "#/" }, "Back to the start"))));
    return () => {};
  }
  let gl = null;
  try { const c = document.createElement("canvas"); gl = c.getContext("webgl2") || c.getContext("webgl"); } catch { gl = null; }

  document.body.classList.add("immersive", "show-ui");
  const root = h("div.explorer.dollhouse");
  const canvas = h("canvas.gl", { role: "img", "aria-label": `A 3D model of ${t.name} with its roof cut away, and the film's route through it.` });
  const cut = h("input", { type: "range", min: 1, max: info.size[1], step: 1, value: info.cut, "aria-label": "Roof height" });
  const head = h("div.panel.head",
    h("div.eyebrow", "Dollhouse"), h("h1", t.name),
    h("p", "Drag to turn, scroll or pinch to zoom. Lower the roof to look inside; the glowing line is the film's route."),
    h("label.cut", h("span", "Roof"), cut),
    h("div.ctas", h("a.btn.small", { href: `#/t/${t.id}` }, "Back to the page")));
  root.append(canvas, head, fullscreenButton(root));
  main.replaceChildren(root);
  if (!gl) { head.append(h("p.muted", "This browser cannot draw the 3D model.")); return () => {}; }

  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.localClippingEnabled = true;
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(40, 1, 0.5, 2000);
  const controls = new OrbitControls(camera, canvas);
  controls.enableDamping = true; controls.dampingFactor = 0.08; controls.maxPolarAngle = 1.5;
  const [sx, sy, sz] = info.size;
  const span = Math.max(sx, sz);
  controls.target.set(0, info.cut * 0.55, 0);
  camera.position.set(span * 0.85, span * 0.95, span * 0.95);
  controls.minDistance = 8; controls.maxDistance = span * 4;

  const plane = new THREE.Plane(new THREE.Vector3(0, -1, 0), info.cut);
  const disposables = [];
  let disposed = false, raf = 0;

  // A base under the model.
  const baseG = new THREE.BoxGeometry(sx + 2, 0.6, sz + 2), baseM = new THREE.MeshBasicMaterial({ color: 0x1a1512 });
  const base = new THREE.Mesh(baseG, baseM); base.position.y = -0.3; scene.add(base); disposables.push(baseG, baseM);

  const q = await quads(info.file).catch((e) => { console.error(e); return null; });
  if (disposed) return () => {};
  if (!q) { head.append(h("p.muted", "The model could not be loaded.")); }
  else {
    const [ns, ng, nw] = info.counts;
    const solid = meshOf(q, 0, ns, info.colors, info.size, { clippingPlanes: [plane] });
    const glass = meshOf(q, ns, ng, info.colors, info.size, { clippingPlanes: [plane], transparent: true, opacity: 0.32, depthWrite: false });
    const water = meshOf(q, ns + ng, nw, info.colors, info.size, { clippingPlanes: [plane], transparent: true, opacity: 0.5, depthWrite: false });
    for (const m of [solid, water, glass]) { scene.add(m); disposables.push(m.geometry, m.material); }
  }

  // The film's route: a bright core in a soft glow, not clipped by the roof, and seen through walls
  // (faintly) so the whole way through the house reads at once.
  const toScene = (p) => new THREE.Vector3(p[0] - sx / 2, p[1] - 0.6, p[2] - sz / 2);
  const glowM = new THREE.MeshBasicMaterial({ color: 0xf2b45a, transparent: true, opacity: 0.35, blending: THREE.AdditiveBlending, depthWrite: false, depthTest: false });
  const coreM = new THREE.MeshBasicMaterial({ color: 0xffe0a8, transparent: true, opacity: 0.95, depthTest: false });
  disposables.push(glowM, coreM);
  for (const r of info.routes) {
    for (const run of runs(r.pts)) {
      // A camera that holds still repeats its point; a curve through repeated points has no direction.
      const pts = [];
      for (const p of run.map(toScene)) if (!pts.length || pts[pts.length - 1].distanceTo(p) > 0.15) pts.push(p);
      if (pts.length < 2) continue;
      const curve = new THREE.CatmullRomCurve3(pts);
      const segs = Math.min(600, pts.length * 2);
      const core = new THREE.TubeGeometry(curve, segs, 0.2, 6, false), glow = new THREE.TubeGeometry(curve, segs, 0.8, 8, false);
      const g = new THREE.Mesh(glow, glowM), c = new THREE.Mesh(core, coreM);
      g.renderOrder = 5; c.renderOrder = 6;
      scene.add(g, c);
      disposables.push(core, glow);
    }
  }
  const markG = new THREE.SphereGeometry(0.7, 20, 14), markM = new THREE.MeshBasicMaterial({ color: 0xffffff });
  const haloG = new THREE.SphereGeometry(1.6, 20, 14), haloM = new THREE.MeshBasicMaterial({ color: 0xf2b45a, transparent: true, opacity: 0.35, blending: THREE.AdditiveBlending, depthWrite: false });
  markM.depthTest = false; haloM.depthTest = false;
  const marker = new THREE.Group(); marker.add(new THREE.Mesh(markG, markM), new THREE.Mesh(haloG, haloM)); marker.visible = false;
  marker.renderOrder = 7; marker.children.forEach((m) => (m.renderOrder = 7));
  scene.add(marker); disposables.push(markG, markM, haloG, haloM);

  // The house's clip: the stretch of the film inside the box, looped; scrubbing moves the marker.
  const route = info.routes.find((r) => t.clip && r.chapter === t.clip.chapter) || info.routes[0];
  const ch = route && D.film.chapters.find((c) => c.n === route.chapter);
  let video = null;
  if (ch?.src) {
    const t0 = route.pts[0][3], t1 = route.pts[route.pts.length - 1][3];
    video = h("video", { muted: true, playsinline: true, controls: true, preload: "metadata", "aria-label": `The film inside ${t.name}` });
    video.src = (bigScreen() ? ch.src["1080"] : ch.src["720"]) || ch.src["720"] || ch.src["1080"];
    video.addEventListener("loadedmetadata", () => { video.currentTime = t0; if (!reducedMotion()) video.play().catch(() => {}); }, { once: true });
    video.addEventListener("timeupdate", () => { if (video.currentTime > t1 + 0.5 && !video.seeking && !video.paused) video.currentTime = t0; });
    root.append(h("div.panel.dh-video", video, h("div.dh-cap", `Chapter ${ch.n}: ${ch.title}`)));
  }
  function markerAt(time) {
    if (!route) return;
    const p = route.pts;
    if (time < p[0][3] - 0.3 || time > p[p.length - 1][3] + 0.3) { marker.visible = false; return; }
    let lo = 0, hi = p.length - 1;
    while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (p[mid][3] <= time) lo = mid; else hi = mid; }
    const a = p[lo], b = p[hi];
    if (b[3] - a[3] > 1.2) { marker.visible = false; return; }
    const f = b[3] > a[3] ? Math.min(1, Math.max(0, (time - a[3]) / (b[3] - a[3]))) : 0;
    marker.position.copy(toScene(a).lerp(toScene(b), f));
    marker.visible = true;
  }

  cut.addEventListener("input", () => { plane.constant = +cut.value; });

  function resize() {
    const w = canvas.clientWidth, hh = canvas.clientHeight;
    renderer.setSize(w, hh, false); camera.aspect = w / hh; camera.updateProjectionMatrix();
  }
  const ro = new ResizeObserver(resize); ro.observe(canvas); resize();
  function frame() {
    if (disposed) return;
    raf = requestAnimationFrame(frame);
    if (video) markerAt(video.currentTime);
    const s = 1 + 0.15 * Math.sin(performance.now() / 260);
    marker.children[1].scale.setScalar(s);
    controls.update();
    renderer.render(scene, camera);
  }
  frame();

  return () => {
    disposed = true; cancelAnimationFrame(raf); ro.disconnect(); controls.dispose();
    if (video) { video.pause(); video.removeAttribute("src"); video.load(); }
    scene.traverse((o) => { if (o.isMesh) { o.geometry.dispose?.(); } });
    for (const d of disposables) d.dispose?.();
    renderer.dispose();
  };
}
