// The route map: the world's atlas with the camera's route on it, a dot that follows the film, and a
// click that seeks the film to the nearest moment the camera passed there. Nether stretches are drawn
// dashed at their overworld place (x8, z8). Used by the flyby, a trip and a territory's clip.
import { h, icon, atlasUV } from "./util.js";

let routeP = null;
// loadRoute fetches data/route.json once: {rate, chapters: {n: {rate, pts: [[x, z, nether], ...]}}}.
export function loadRoute() {
  routeP ||= fetch("data/route.json").then((r) => (r.ok ? r.json() : { chapters: {} })).catch(() => ({ chapters: {} }));
  return routeP;
}

const SIZE = 900;

// opts: {chapters: [n...] (default: every chapter with a film), range: [t0, t1] film time, onSeek(t), label}
export function routeMap(D, R, opts = {}) {
  const canvas = h("canvas.routemap-canvas", { width: SIZE, height: SIZE, role: "img", "aria-label": opts.label || "Where the camera is on the world's map. Click to go there." });
  const bigBtn = h("button.routemap-big", { type: "button", "aria-label": "Enlarge the map", title: "Enlarge the map" }, icon("full"));
  const el = h("div.routemap", canvas, bigBtn);
  bigBtn.onclick = (e) => { e.stopPropagation(); el.classList.toggle("big"); draw(lastT); bigBtn.setAttribute("aria-label", el.classList.contains("big") ? "Shrink the map" : "Enlarge the map"); };
  if (!D.atlas) { el.hidden = true; return { el, draw() {}, setRange() {} }; }

  const wanted = new Set((opts.chapters || D.film.chapters.filter((c) => c.src).map((c) => c.n)).map(String));
  const chs = D.film.chapters.filter((c) => wanted.has(String(c.n)) && R.chapters[String(c.n)]);
  let range = opts.range || null;
  // Only the places the film reaches here are named, and they set the map's extent with the route.
  const places = D.territories.filter((t) => t.map_xz && t.shots.some((s) => wanted.has(String(s.chapter))));
  let base = null, labeled = null, tx = null;
  const g = canvas.getContext("2d");

  // Points in canvas space with their film time, for drawing and for picking.
  let pts = [];
  const img = new Image();
  img.onload = () => {
    const uv = [];
    for (const c of chs) for (const p of R.chapters[String(c.n)].pts) uv.push(atlasUV(D.atlas, p[0], p[1], p[2]));
    for (const t of places) uv.push(atlasUV(D.atlas, t.map_xz[0], t.map_xz[1], false));
    if (!uv.length) { el.hidden = true; return; }
    const u0 = Math.min(...uv.map((p) => p[0])), u1 = Math.max(...uv.map((p) => p[0])), v0 = Math.min(...uv.map((p) => p[1])), v1 = Math.max(...uv.map((p) => p[1]));
    const iw = img.naturalWidth, ih = img.naturalHeight;
    // At least a sixth of the atlas, so a short route still shows its surroundings.
    const span = Math.max((u1 - u0) * iw * 1.15 + 24, (v1 - v0) * ih * 1.15 + 24, Math.min(iw, ih) / 4);
    const sx = ((u0 + u1) / 2) * iw - span / 2, sy = ((v0 + v1) / 2) * ih - span / 2;
    tx = (u, v) => [((u * iw - sx) / span) * SIZE, ((v * ih - sy) / span) * SIZE];
    pts = [];
    for (const c of chs) {
      const r = R.chapters[String(c.n)];
      r.pts.forEach((p, i) => { const [x, y] = tx(...atlasUV(D.atlas, p[0], p[1], p[2])); pts.push({ x, y, n: p[2], t: c.start + i / r.rate, c }); });
    }
    const off = document.createElement("canvas"); off.width = off.height = SIZE;
    const o = off.getContext("2d");
    o.fillStyle = "#0e0c0b"; o.fillRect(0, 0, SIZE, SIZE);
    o.drawImage(img, sx, sy, span, span, 0, 0, SIZE, SIZE);
    o.fillStyle = "rgba(10,8,6,.3)"; o.fillRect(0, 0, SIZE, SIZE);
    o.lineJoin = o.lineCap = "round";
    const inR = (t) => !range || (t >= range[0] && t <= range[1]);
    for (let i = 1; i < pts.length; i++) {
      const a = pts[i - 1], b = pts[i];
      if (a.c !== b.c || a.n !== b.n) continue;
      const on = inR(b.t);
      o.beginPath(); o.moveTo(a.x, a.y); o.lineTo(b.x, b.y);
      o.setLineDash(b.n ? [8, 8] : []);
      o.strokeStyle = b.n ? (on ? "rgba(255,112,72,.9)" : "rgba(255,112,72,.25)") : (on ? "rgba(255,197,111,.95)" : "rgba(255,197,111,.25)");
      o.lineWidth = on ? (b.n ? 3 : 4) : 2.5; o.stroke();
    }
    o.setLineDash([]);
    for (const t of places) {
      const [x, y] = tx(...atlasUV(D.atlas, t.map_xz[0], t.map_xz[1], false));
      o.beginPath(); o.arc(x, y, 9, 0, Math.PI * 2); o.fillStyle = "#fff"; o.fill();
      o.lineWidth = 3; o.strokeStyle = "rgba(10,8,6,.85)"; o.stroke();
    }
    const lab = document.createElement("canvas"); lab.width = lab.height = SIZE;
    const l = lab.getContext("2d");
    l.drawImage(off, 0, 0);
    l.font = "600 20px Inter, system-ui, sans-serif"; l.textAlign = "center"; l.lineJoin = "round";
    const boxes = [];
    for (const t of places) {
      const [x, y] = tx(...atlasUV(D.atlas, t.map_xz[0], t.map_xz[1], false));
      const w = l.measureText(t.name).width, box = [x - w / 2 - 4, y - 38, x + w / 2 + 4, y - 10];
      if (boxes.some((b) => box[0] < b[2] && box[2] > b[0] && box[1] < b[3] && box[3] > b[1])) continue;   // no label over another
      boxes.push(box);
      l.lineWidth = 5; l.strokeStyle = "rgba(10,8,6,.9)"; l.strokeText(t.name, x, y - 16);
      l.fillStyle = "rgba(255,244,226,.95)"; l.fillText(t.name, x, y - 16);
    }
    base = off; labeled = lab;
    draw(lastT);
  };
  img.src = D.atlas.img;

  let lastT = range ? range[0] : 0;
  function posAt(t) {
    const c = chs.find((c) => t >= c.start && t < c.start + c.duration) || null;
    if (!c) return null;
    const r = R.chapters[String(c.n)];
    const f = (t - c.start) * r.rate;
    const k = Math.min(r.pts.length - 1, Math.floor(f)), k2 = Math.min(r.pts.length - 1, k + 1), w = f - k;
    const a = r.pts[k], b = r.pts[k2];
    if (a[2] !== b[2]) return tx(...atlasUV(D.atlas, a[0], a[1], a[2]));
    return tx(...atlasUV(D.atlas, a[0] + (b[0] - a[0]) * w, a[1] + (b[1] - a[1]) * w, a[2]));
  }
  function draw(t) {
    lastT = t;
    if (!base) return;
    g.drawImage(el.classList.contains("big") ? labeled : base, 0, 0);
    const p = posAt(t);
    if (!p) return;
    const [x, y] = p;
    const glow = g.createRadialGradient(x, y, 0, x, y, 30);
    glow.addColorStop(0, "rgba(255,240,200,.95)"); glow.addColorStop(1, "rgba(255,180,90,0)");
    g.fillStyle = glow; g.beginPath(); g.arc(x, y, 30, 0, Math.PI * 2); g.fill();
    g.fillStyle = "#fff"; g.beginPath(); g.arc(x, y, 7.5, 0, Math.PI * 2); g.fill();
  }
  // nearest: the film time of the route point closest to a canvas point, within the range.
  function nearest(x, y) {
    let best = null, bd = Infinity;
    for (const p of pts) {
      if (range && (p.t < range[0] || p.t > range[1])) continue;
      const d = (p.x - x) ** 2 + (p.y - y) ** 2;
      if (d < bd) { bd = d; best = p; }
    }
    return best;
  }
  canvas.addEventListener("click", (e) => {
    if (!opts.onSeek || !pts.length) return;
    const r = canvas.getBoundingClientRect();
    const p = nearest(((e.clientX - r.left) / r.width) * SIZE, ((e.clientY - r.top) / r.height) * SIZE);
    if (p) opts.onSeek(p.t);
  });
  if (opts.onSeek) canvas.style.cursor = "crosshair";
  return {
    el, draw,
    nearestTime: (x, y) => nearest(x, y)?.t,
    setRange(r) { range = r; if (img.complete && img.naturalWidth) img.onload(); },
  };
}
