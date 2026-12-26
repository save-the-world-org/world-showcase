// The explorer: the world rebuilt in the browser as a relief from its atlas (color and height),
// with every territory marked, the film's route drawn over it, and a guided tour that flies from
// territory to territory and narrates each.
import { fullscreenButton } from "./fullscreen.js";
import * as THREE from "three";
import { OrbitControls } from "../vendor/three/OrbitControls.js";
import { h, icon, pic, narrator, reducedMotion, atlasUV } from "./util.js";

const S = 8;        // blocks per scene unit
const EXAG = 2.6;   // vertical exaggeration, so hills read from above
const SEA = 62;

function loadImage(src) {
  return new Promise((ok, no) => { const i = new Image(); i.onload = () => ok(i); i.onerror = no; i.src = src; });
}

function pixels(img, w, h) {
  const c = document.createElement("canvas"); c.width = w; c.height = h;
  const g = c.getContext("2d", { willReadFrequently: true }); g.drawImage(img, 0, 0, w, h);
  return g.getImageData(0, 0, w, h).data;
}

function fallback(main, D, msg) {
  const list = h("div.flat2d", h("div.wrap",
    h("div.eyebrow", D.world.title), h("h1", "Explore"), msg ? h("p.muted", msg) : null,
    h("div.grid", { style: { marginTop: "1.5rem" } }, D.territories.map((t) => h("a.card", { href: `#/t/${t.id}` },
      h("div.body", h("div.kind", t.kind || t.dimension), h("h3", t.name), h("p", t.tagline)))))));
  main.replaceChildren(h("div.explorer", list));
  return () => {};
}

export function mountExplorer(main, D, opts = {}) {
  const A = D.atlas;
  let gl;
  try {
    const c = document.createElement("canvas");
    gl = c.getContext("webgl2") || c.getContext("webgl");
  } catch { gl = null; }
  if (!A || !gl) return fallback(main, D, !A ? "The atlas for this world has not been drawn yet." : "This browser cannot draw the 3D explorer, so here is every territory instead.");

  document.body.classList.add("immersive", "show-ui");
  const root = h("div.explorer");
  const canvas = h("canvas.gl", { "aria-label": `A 3D relief of ${D.world.title}, with its territories marked. Use the list of territories for a text version.`, role: "img" });
  const labels = h("div.labels");
  const card = h("div.hovercard", { "aria-hidden": "true" });
  const head = h("div.panel.head",
    h("div.eyebrow", "The explorer"), h("h1", D.world.title),
    h("p", "Drag to turn, scroll or pinch to zoom, right-drag to move. Pick a place, or let the tour carry you."),
    h("div.ctas",
      h("button.btn.small.primary", { onclick: () => startTour(0) }, icon("tour"), "Guided tour"),
      h("a.btn.small", { href: "#/fly" }, icon("fly"), "Fly through"),
      D.has_map ? h("a.btn.small", { href: "map/" }, icon("map"), "3D map") : null),
    h("div.legend", h("span", h("i"), "the film's route"), (D.sides || []).some((c) => c.path) ? h("span", h("i.side"), "side trips") : null, h("span", h("i.dash"), "through the nether")));
  root.append(canvas, labels, card, head, fullscreenButton(root));
  main.replaceChildren(root);

  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: "high-performance" });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x0b0908);
  scene.fog = new THREE.Fog(0x0b0908, 900, 2600);
  const camera = new THREE.PerspectiveCamera(42, 1, 1, 6000);
  const controls = new OrbitControls(camera, canvas);
  controls.enableDamping = true; controls.dampingFactor = 0.08;
  controls.maxPolarAngle = 1.36; controls.minDistance = 25; controls.maxDistance = 2200;
  controls.screenSpacePanning = false; controls.zoomSpeed = 0.9;

  const b = A.bounds;
  const W = (b.maxX - b.minX) / S, Dz = (b.maxZ - b.minZ) / S;
  const toScene = (x, z) => [(x - b.minX) / S - W / 2, (z - b.minZ) / S - Dz / 2];

  let heightAt = () => 0;
  let disposed = false, raf = 0;
  const disposables = [];
  const markers = [];
  let route = null, pulse = null, routePts = [];

  // Light.
  scene.add(new THREE.HemisphereLight(0xfff2dc, 0x1a1410, 1.15));
  const sun = new THREE.DirectionalLight(0xffe3b8, 1.25); sun.position.set(-600, 900, -500); scene.add(sun);

  Promise.all([loadImage(A.img), loadImage(A.height)]).then(([colorImg, hImg]) => {
    if (disposed) return;
    const hw = hImg.naturalWidth, hh = hImg.naturalHeight;
    const hp = pixels(hImg, hw, hh);
    const cp = pixels(colorImg, hw, hh);
    const raw = new Float32Array(hw * hh);
    const mask = document.createElement("canvas"); mask.width = hw; mask.height = hh;
    const mg = mask.getContext("2d"); const md = mg.createImageData(hw, hh);
    for (let i = 0; i < hw * hh; i++) {
      const r = cp[i * 4], g = cp[i * 4 + 1], bb = cp[i * 4 + 2];
      const uncharted = Math.abs(r - 14) < 9 && Math.abs(g - 22) < 9 && Math.abs(bb - 38) < 10;
      const blocks = uncharted ? SEA - 10 : A.hmin + (hp[i * 4] / 255) * (A.hmax - A.hmin);
      raw[i] = (blocks - SEA) * EXAG / S;
      const a = uncharted ? 0 : 255; md.data[i * 4] = md.data[i * 4 + 1] = md.data[i * 4 + 2] = a; md.data[i * 4 + 3] = 255;
    }
    mg.putImageData(md, 0, 0);
    heightAt = (x, z) => {   // scene x, z
      const u = (x + W / 2) / W, v = (z + Dz / 2) / Dz;
      const px = Math.min(hw - 1, Math.max(0, Math.round(u * (hw - 1)))), pz = Math.min(hh - 1, Math.max(0, Math.round(v * (hh - 1))));
      return raw[pz * hw + px];
    };
    const small = Math.min(screen.width, screen.height) < 700;
    const nx = small ? 180 : 360, nz = Math.round(nx * Dz / W);
    const pos = new Float32Array((nx + 1) * (nz + 1) * 3), uv = new Float32Array((nx + 1) * (nz + 1) * 2);
    let k = 0, q = 0;
    for (let j = 0; j <= nz; j++) for (let i = 0; i <= nx; i++) {
      const x = (i / nx) * W - W / 2, z = (j / nz) * Dz - Dz / 2;
      pos[k++] = x; pos[k++] = heightAt(x, z); pos[k++] = z;
      uv[q++] = i / nx; uv[q++] = 1 - j / nz;
    }
    const idx = [];
    for (let j = 0; j < nz; j++) for (let i = 0; i < nx; i++) {
      const a = j * (nx + 1) + i, c = a + nx + 1;
      idx.push(a, c, a + 1, a + 1, c, c + 1);
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
    geo.setAttribute("uv", new THREE.BufferAttribute(uv, 2));
    geo.setIndex(idx); geo.computeVertexNormals();
    const tex = new THREE.Texture(colorImg); tex.colorSpace = THREE.SRGBColorSpace; tex.anisotropy = renderer.capabilities.getMaxAnisotropy(); tex.needsUpdate = true;
    // Land the map has not drawn yet is left out, so the world reads as what was explored.
    const alpha = new THREE.CanvasTexture(mask);
    const mat = new THREE.MeshStandardMaterial({ map: tex, alphaMap: alpha, alphaTest: 0.5, roughness: 0.95, metalness: 0, side: THREE.DoubleSide });
    disposables.push(alpha);
    const land = new THREE.Mesh(geo, mat); scene.add(land);
    disposables.push(geo, mat, tex);
    // A floor under the world's edge.
    const floorG = new THREE.PlaneGeometry(W * 4, Dz * 4), floorM = new THREE.MeshBasicMaterial({ color: 0x0b0908 });
    const floor = new THREE.Mesh(floorG, floorM); floor.rotation.x = -Math.PI / 2; floor.position.y = -12; scene.add(floor);
    disposables.push(floorG, floorM);
    buildRoute();
    buildMarkers();
    frame0();
    if (opts.tour) startTour(0);
  }).catch((e) => { console.error(e); if (!disposed) fallback(main, D, "The atlas could not be loaded."); });

  // The route's line keeps the same width on screen at any zoom: each vertex is pushed sideways by
  // a width the frame loop sets from the camera's distance.
  const widthU = { value: 2 };
  function ribbon(points, dashed) {
    const pos = [], off = [], idx = [];
    let along = 0, vi = 0;
    for (let i = 0; i < points.length; i++) {
      const p = points[i], n = points[Math.min(i + 1, points.length - 1)], pr = points[Math.max(i - 1, 0)];
      const dx = n.x - pr.x, dz = n.z - pr.z, len = Math.hypot(dx, dz) || 1;
      const ox = -dz / len, oz = dx / len;
      if (i > 0) along += Math.hypot(p.x - points[i - 1].x, p.z - points[i - 1].z);
      pos.push(p.x, p.y, p.z, p.x, p.y, p.z);
      off.push(ox, oz, -ox, -oz);
      if (i > 0 && (!dashed || Math.floor(along / 5) % 2 === 0)) idx.push(vi - 2, vi, vi - 1, vi - 1, vi, vi + 1);
      vi += 2;
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
    g.setAttribute("offset", new THREE.Float32BufferAttribute(off, 2));
    g.setIndex(idx);
    return g;
  }
  function lineMaterial(color, opacity, scale) {
    return new THREE.ShaderMaterial({
      uniforms: { uWidth: widthU, uScale: { value: scale }, uColor: { value: new THREE.Color(color) }, uOpacity: { value: opacity } },
      vertexShader: "attribute vec2 offset; uniform float uWidth; uniform float uScale; void main() { vec3 p = position + vec3(offset.x, 0.0, offset.y) * uWidth * uScale; gl_Position = projectionMatrix * modelViewMatrix * vec4(p, 1.0); }",
      fragmentShader: "uniform vec3 uColor; uniform float uOpacity; void main() { gl_FragColor = vec4(uColor, uOpacity); }",
      transparent: true, depthWrite: false, depthTest: false, blending: THREE.AdditiveBlending, side: THREE.DoubleSide,
    });
  }

  function buildRoute() {
    const group = new THREE.Group();
    const runs = [];
    for (const c of D.film.chapters) {
      let run = null;
      for (const p of c.path) {
        const nether = !!p[4];
        const m = nether ? 8 : 1;
        const [x, z] = toScene(p[0] * m, p[2] * m);
        const y = nether ? Math.max(heightAt(x, z), 0) + 14 : heightAt(x, z) + 1.2;
        if (!run || run.nether !== nether) { run = { nether, pts: [] }; runs.push(run); }
        const last = run.pts[run.pts.length - 1];
        if (!last || Math.hypot(last.x - x, last.z - z) > 0.6) run.pts.push(new THREE.Vector3(x, y, z));
        routePts.push(new THREE.Vector3(x, y + 1, z));
      }
    }
    // The side trips, each its own thinner, cooler line, so the film's route still reads first.
    const sideRuns = [];
    for (const c of D.sides || []) {
      let run = null;
      for (const p of c.path || []) {
        const nether = !!p[4];
        const m = nether ? 8 : 1;
        const [x, z] = toScene(p[0] * m, p[2] * m);
        const y = nether ? Math.max(heightAt(x, z), 0) + 14 : heightAt(x, z) + 1.2;
        if (!run || run.nether !== nether) { run = { nether, pts: [] }; sideRuns.push(run); }
        const last = run.pts[run.pts.length - 1];
        if (!last || Math.hypot(last.x - x, last.z - z) > 0.6) run.pts.push(new THREE.Vector3(x, y, z));
      }
    }
    const side = lineMaterial(0x8fd8ff, 0.75, 0.7), sideGlow = lineMaterial(0x5ab8f0, 0.12, 2.4);
    disposables.push(side, sideGlow);
    for (const r of sideRuns) {
      if (r.pts.length < 2) continue;
      const g = ribbon(r.pts, r.nether);
      const a = new THREE.Mesh(g, side), b2 = new THREE.Mesh(g, sideGlow);
      a.renderOrder = 1; b2.renderOrder = 0; a.frustumCulled = b2.frustumCulled = false;
      group.add(a, b2);
      disposables.push(g);
    }
    const core = lineMaterial(0xffc56f, 0.9, 1), glow = lineMaterial(0xf2a24a, 0.18, 3.2), neth = lineMaterial(0xff7048, 0.85, 0.9);
    disposables.push(core, glow, neth);
    for (const r of runs) {
      if (r.pts.length < 2) continue;
      const g = ribbon(r.pts, r.nether);
      const a = new THREE.Mesh(g, r.nether ? neth : core), b2 = new THREE.Mesh(g, glow);
      a.renderOrder = 3; b2.renderOrder = 2; a.frustumCulled = b2.frustumCulled = false;
      group.add(a, b2);
      disposables.push(g);
    }
    scene.add(group); route = group;
    // A light that travels the route, the film in a minute.
    if (routePts.length > 1) {
      const c = document.createElement("canvas"); c.width = c.height = 64;
      const g = c.getContext("2d"); const gr = g.createRadialGradient(32, 32, 0, 32, 32, 32);
      gr.addColorStop(0, "rgba(255,240,200,1)"); gr.addColorStop(0.3, "rgba(255,190,100,.6)"); gr.addColorStop(1, "rgba(255,150,60,0)");
      g.fillStyle = gr; g.fillRect(0, 0, 64, 64);
      const t = new THREE.CanvasTexture(c);
      const m = new THREE.SpriteMaterial({ map: t, blending: THREE.AdditiveBlending, depthWrite: false, transparent: true });
      pulse = new THREE.Sprite(m); pulse.scale.set(22, 22, 1); pulse.material.depthTest = false; pulse.renderOrder = 4; scene.add(pulse);
      disposables.push(t, m);
    }
  }

  function buildMarkers() {
    D.territories.forEach((t, i) => {
      if (!t.map_xz) return;
      const [x, z] = toScene(t.map_xz[0], t.map_xz[1]);
      const nether = t.dimension !== "overworld";
      const y = Math.max(heightAt(x, z), 0) + (nether ? 14 : 2);
      const el = h(`button.marker${nether ? ".nether" : ""}`, { type: "button", "aria-label": `${t.name}${t.tagline ? ": " + t.tagline : ""}` },
        h("span.tag", t.name), h("span.stem"), h("span.dot"));
      el.addEventListener("click", () => focusOn(i, true));
      el.addEventListener("mouseenter", () => showCard(i, el));
      el.addEventListener("mouseleave", () => card.classList.remove("on"));
      el.addEventListener("focus", () => showCard(i, el));
      el.addEventListener("blur", () => card.classList.remove("on"));
      labels.append(el);
      markers.push({ t, i, el, pos: new THREE.Vector3(x, y, z) });
    });
  }

  function showCard(i, el) {
    const t = D.territories[i];
    const img = t.shots.find((s) => s.img)?.img;
    card.replaceChildren(img ? h("img", { src: pic(img, 480), alt: "" }) : "", h("div.b", h("h3", t.name), h("p", t.tagline || t.kind || "")));
    const r = el.getBoundingClientRect(), R = root.getBoundingClientRect();
    let left = r.left - R.left + r.width / 2 + 18, top = r.top - R.top - 40;
    if (left + 310 > R.width) left = r.left - R.left - 318;
    top = Math.max(70, Math.min(top, R.height - 280));
    card.style.left = `${left}px`; card.style.top = `${top}px`;
    card.classList.add("on");
  }

  // Camera moves.
  let tween = null;
  function flyTo(target, dist = 160, ms = 2400) {
    const fromT = controls.target.clone(), fromP = camera.position.clone();
    const dir = camera.position.clone().sub(controls.target); dir.y = 0;
    if (dir.length() < 1) dir.set(0, 0, 1);
    dir.normalize();
    const toP = target.clone().add(new THREE.Vector3(dir.x * dist * 0.8, dist * 0.75, dir.z * dist * 0.8));
    if (reducedMotion()) { controls.target.copy(target); camera.position.copy(toP); return Promise.resolve(); }
    return new Promise((done) => {
      const t0 = performance.now();
      tween = (now) => {
        const k = Math.min(1, (now - t0) / ms), e = k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2;
        const arc = Math.sin(Math.PI * k) * Math.min(400, fromP.distanceTo(toP) * 0.25);
        controls.target.lerpVectors(fromT, target, e);
        camera.position.lerpVectors(fromP, toP, e); camera.position.y += arc;
        if (k >= 1) { tween = null; done(); }
      };
    });
  }

  function frame0() {
    const pts = markers.filter((m) => m.t.dimension === "overworld").map((m) => m.pos);
    const box = new THREE.Box3().setFromPoints(pts.length ? pts : [new THREE.Vector3()]);
    const c = box.getCenter(new THREE.Vector3()), size = box.getSize(new THREE.Vector3());
    const d = Math.max(size.x, size.z, 300) * 0.9 * Math.sqrt(Math.max(1, 1.3 / camera.aspect));
    controls.target.copy(c);
    camera.position.set(c.x - d * 0.15, d * 0.85, c.z + d * 0.75);
    if (!reducedMotion()) { camera.position.multiplyScalar(1.35); flyTo(c, d * 1.05, 3200); }
  }

  // Focus on one territory, with its panel.
  let panel = null, tourOn = false, tourIdx = 0, tourPaused = false;
  function closePanel() { panel?.remove(); panel = null; markers.forEach((m) => m.el.classList.remove("active")); }
  function buildPanel(i, tour) {
    closePanel();
    const t = D.territories[i];
    const img = t.shots.find((s) => s.img && /exterior|aerial/.test(s.kind))?.img || t.shots.find((s) => s.img)?.img;
    const say = h("p.say", t.tagline || "");
    const step = h("span.step", tour ? `${i + 1} of ${D.territories.length}` : "");
    const playBtn = h("button.btn.small", { onclick: () => { tourPaused = !tourPaused; playBtn.lastChild.textContent = tourPaused ? "Resume" : "Pause"; if (tourPaused) narrator.stop(); else runTour(); } }, icon("pause"), "Pause");
    panel = h("div.panel.tour", { role: "region", "aria-label": `${t.name}` },
      img ? h("img", { src: pic(img, 480), alt: t.name }) : h("div"),
      h("div.b",
        h("div.eyebrow", t.kind || ""), h("h2", t.name), say,
        sidesHere(t),
        h("div.row",
          h("a.btn.small.primary", { href: `#/t/${t.id}` }, "Open this place"),
          tour ? h("button.btn.small", { onclick: () => go(i - 1), "aria-label": "Previous place" }, icon("prev")) : null,
          tour ? playBtn : h("button.btn.small", { onclick: () => narrate(i, say) }, icon("play"), "Read"),
          tour ? h("button.btn.small", { onclick: () => go(i + 1), "aria-label": "Next place" }, icon("next")) : null,
          h("button.btn.small", { onclick: () => { stopTour(); closePanel(); } }, tour ? "End tour" : "Close"),
          step)));
    root.append(panel);
    markers.find((m) => m.i === i)?.el.classList.add("active");
    return say;
  }
  function sidesHere(t) {
    const list = (t.sides || []).map((n) => (D.sides || []).find((c) => c.n === n && c.src)).filter(Boolean);
    if (!list.length) return null;
    return h("p.sides", h("span.muted", list.length > 1 ? "Side trips here: " : "Side trip here: "),
      ...list.flatMap((c, k) => [k ? ", " : "", h("a", { href: `#/side/${c.n}` }, c.title)]));
  }
  function narrate(i, sayEl) {
    const t = D.territories[i];
    const lines = [{ text: t.tagline, audio: t.tagline_audio || null },
      ...(t.walkthrough || []).slice(0, 3).map((text, k) => ({ text, audio: t.walk_audio?.[k] || null }))].filter((l) => l.text);
    return narrator.say(lines, (k) => { sayEl.textContent = lines[k].text; });
  }
  function focusOn(i, open) {
    stopTour();
    const m = markers.find((m) => m.i === i);
    if (!m) { location.hash = `#/t/${D.territories[i].id}`; return; }
    flyTo(m.pos, 240, 1800);
    if (open) buildPanel(i, false);
  }

  async function runTour() {
    const run = Symbol(); runTour.cur = run;
    while (tourOn && !tourPaused && runTour.cur === run && tourIdx < D.territories.length) {
      const i = tourIdx;
      const m = markers.find((m) => m.i === i);
      const say = buildPanel(i, true);
      if (m) await flyTo(m.pos, 260, 2600);
      if (!tourOn || tourPaused || runTour.cur !== run || tourIdx !== i) return;
      const done = await narrate(i, say);
      if (!done && (tourPaused || !tourOn)) return;
      await new Promise((r) => setTimeout(r, 900));
      if (runTour.cur === run && tourIdx === i) tourIdx++;
    }
    if (tourOn && tourIdx >= D.territories.length) {
      tourOn = false; head.hidden = false; closePanel();
      const m = markers.filter((m) => m.t.dimension === "overworld");
      if (m.length) frame0();
    }
  }
  function startTour(i) { head.hidden = true; tourOn = true; tourPaused = false; tourIdx = Math.max(0, i); narrator.stop(); runTour(); }
  function go(i) { if (i < 0 || i >= D.territories.length) return; tourIdx = i; tourPaused = false; narrator.stop(); runTour(); }
  function stopTour() { head.hidden = false; tourOn = false; runTour.cur = null; narrator.stop(); }

  // Rendering.
  const v = new THREE.Vector3();
  function resize() {
    const w = root.clientWidth, hgt = root.clientHeight;
    renderer.setSize(w, hgt, false); camera.aspect = w / hgt; camera.updateProjectionMatrix();
  }
  const ro = new ResizeObserver(resize); ro.observe(root); resize();
  const startT = performance.now();
  function tick(now) {
    if (disposed) return;
    raf = requestAnimationFrame(tick);
    if (tween) tween(now);
    controls.update();
    const camDist = camera.position.distanceTo(controls.target);
    widthU.value = Math.max(0.25, camDist * 0.0028);
    scene.fog.near = Math.max(900, camDist * 1.2); scene.fog.far = Math.max(2600, camDist * 3);
    if (pulse && routePts.length > 1) {
      const f = ((Math.max(0, now - startT) / 60000) % 1) * (routePts.length - 1);
      const a = routePts[Math.floor(f)], c = routePts[Math.min(routePts.length - 1, Math.floor(f) + 1)];
      pulse.position.lerpVectors(a, c, f % 1);
      pulse.visible = !reducedMotion();
      const ps = widthU.value * 9; pulse.scale.set(ps, ps, 1);
    }
    renderer.render(scene, camera);
    const w = root.clientWidth, hgt = root.clientHeight;
    const camD = camera.position.distanceTo(controls.target);
    // Labels steer clear of the title panel as well as of each other.
    const placed = [];
    const hr = head.getBoundingClientRect(), rr = root.getBoundingClientRect();
    if (hr.width) placed.push([hr.left - rr.left - 8, hr.top - rr.top - 8, hr.right - rr.left + 8, hr.bottom - rr.top + 8]);
    const order = markers.slice().sort((a, b) => (b.el.classList.contains("active") - a.el.classList.contains("active")) || (b.t.pins.length + b.t.shots.length / 4) - (a.t.pins.length + a.t.shots.length / 4));
    for (const m of order) {
      v.copy(m.pos).project(camera);
      const vis = v.z < 1 && v.x > -1.2 && v.x < 1.2 && v.y > -1.2 && v.y < 1.2;
      m.el.style.display = vis ? "" : "none";
      if (!vis) continue;
      m.el.style.transform = `translate(${(v.x * 0.5 + 0.5) * w}px, ${(-v.y * 0.5 + 0.5) * hgt}px) translate(-50%, -100%)`;
      const d = camera.position.distanceTo(m.pos);
      const sx = (v.x * 0.5 + 0.5) * w, sy = (-v.y * 0.5 + 0.5) * hgt;
      const tw = m.t.name.length * 7.4 + 26;
      // A label that would cover another climbs a taller stem, up to nine rungs, before it gives way to a dot.
      const active = m.el.classList.contains("active");
      let box = null, lift = 0;
      for (let k = 0; k < 10 && !box; k++) {
        const b = [sx - tw / 2, sy - 50 - k * 28, sx + tw / 2, sy - 24 - k * 28];
        if (active || !placed.some((p) => b[0] < p[2] && b[2] > p[0] && b[1] < p[3] && b[3] > p[1])) { box = b; lift = k * 28; }
      }
      const far = !active && (!box || d > Math.max(900, camD * 2));
      if (!far) placed.push(box);
      m.el.style.setProperty("--lift", `${far ? 0 : lift}px`);
      m.el.classList.toggle("far", far);
      m.el.style.zIndex = String(10000 - Math.round(d));
    }
  }
  raf = requestAnimationFrame(tick);

  const onKey = (e) => { if (e.key === "Escape") { stopTour(); closePanel(); } };
  document.addEventListener("keydown", onKey);

  return () => {
    disposed = true; cancelAnimationFrame(raf); stopTour(); ro.disconnect(); document.removeEventListener("keydown", onKey);
    controls.dispose(); disposables.forEach((d) => d.dispose?.()); renderer.dispose();
    document.body.classList.remove("immersive", "show-ui");
  };
}
