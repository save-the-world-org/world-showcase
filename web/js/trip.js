// Plan a trip: pick where to start and where to end, and the site plays every stretch of the film
// between them, chapter after chapter (each chapter's last frame is the next one's first), at the
// speed you choose. #/trip shows the planner; #/trip/<from>/<to>/<speed> plays the trip.
import { h, icon, fmtTime } from "./util.js";

const SPEEDS = [[1, "Normal"], [2, "2x"], [4, "4x"], [8, "8x"], [16, "16x Warp"], [32, "32x Warp"]];

// Each territory's stretches in film time, merged where its beats follow one another.
function stretches(D, t) {
  const by = new Map(D.film.chapters.map((c) => [c.n, c]));
  const out = [];
  for (const s of [...t.shots].sort((a, b) => a.chapter - b.chapter || a.t0 - b.t0)) {
    const c = by.get(s.chapter);
    if (!c?.src) continue;
    const a = c.start + s.t0, b = c.start + s.t1;
    const last = out[out.length - 1];
    if (last && a - last[1] < 0.6) last[1] = Math.max(last[1], b);
    else out.push([a, b]);
  }
  return out;
}

// planTrip: the shortest stretch of film that leaves the start place and reaches the end place,
// from the first beat that covers the start to the last beat of that visit to the end.
export function planTrip(D, from, to) {
  const A = stretches(D, from), B = stretches(D, to);
  if (from === to) return A[0] || null;
  let best = null;
  for (const a of A) for (const b of B) {
    if (b[1] <= a[0]) continue;
    const r = [a[0], Math.max(a[1], b[1])];
    if (!best || r[1] - r[0] < best[1] - best[0]) best = r;
  }
  return best;
}

export async function mountTrip(main, D, args) {
  const places = D.territories.filter((t) => stretches(D, t).length);
  const byId = (id) => places.find((t) => t.id === decodeURIComponent(id || ""));
  if (args[0] && args[1]) {
    const from = byId(args[0]), to = byId(args[1]);
    const range = from && to && planTrip(D, from, to);
    if (range) {
      const m = await import("./flyby.js");
      return m.mountFlyby(main, D, [], { range, speed: Number(args[2]) || 1, title: `${from.name} to ${to.name}` });
    }
  }
  return planner(main, D, places, byId(args[0]), byId(args[1]), Number(args[2]) || 1);
}

function planner(main, D, places, from0, to0, speed0) {
  const opt = (t, sel) => h("option", { value: t.id, selected: sel === t || null }, t.name);
  const fromSel = h("select", { id: "trip-from" }, places.map((t) => opt(t, from0 || places[0])));
  const toSel = h("select", { id: "trip-to" }, places.map((t) => opt(t, to0 || places[places.length - 1])));
  const speedSel = h("div.speeds", { role: "group", "aria-label": "Speed" }, SPEEDS.map(([f, label]) =>
    h(`button${f >= 16 ? ".warpb" : ""}`, { type: "button", "aria-pressed": String(f === speed0), onclick: (e) => {
      speed = f; speedSel.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b === e.currentTarget))); update();
    } }, label)));
  let speed = speed0;
  const info = h("p.trip-info", { "aria-live": "polite" });
  const go = h("button.btn.primary", { type: "button" }, icon("fly"), "Take the trip");
  const swap = h("button.btn", { type: "button", hidden: true }, "Go the other way");
  const pick = (sel) => places.find((t) => t.id === sel.value);
  function update() {
    const a = pick(fromSel), b = pick(toSel);
    const r = planTrip(D, a, b);
    go.disabled = !r;
    swap.hidden = !!r || !planTrip(D, b, a);
    if (r) {
      const secs = (r[1] - r[0]) / speed;
      const chs = D.film.chapters.filter((c) => c.start + c.duration > r[0] && c.start < r[1]);
      info.textContent = `${fmtTime(secs)} at ${speed === 1 ? "normal speed" : `${speed}x`}, through ${chs.length === 1 ? "one chapter" : `${chs.length} chapters`}: ${chs.map((c) => c.title).join(", then ")}.`;
    } else info.textContent = "The film never travels that way. Try the other direction, or another pair of places.";
  }
  fromSel.onchange = toSel.onchange = update;
  swap.onclick = () => { const v = fromSel.value; fromSel.value = toSel.value; toSel.value = v; update(); };
  go.onclick = () => { location.hash = `#/trip/${encodeURIComponent(fromSel.value)}/${encodeURIComponent(toSel.value)}/${speed}`; };
  main.replaceChildren(h("section.section.trip", { style: { paddingTop: "7rem" } }, h("div.wrap.narrow",
    h("div.eyebrow", D.world.title), h("h1", "Plan a trip"),
    h("p.muted", "Pick where to start and where to end. The film plays every stretch between the two, chapter after chapter, at the speed you choose."),
    h("div.trip-form",
      h("label", { for: "trip-from" }, "From"), fromSel,
      h("label", { for: "trip-to" }, "To"), toSel,
      h("span.label", "Speed"), speedSel),
    info, h("div.ctas", go, swap))));
  update();
  return () => {};
}
