// Small helpers shared by every view.

export const reducedMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
export const bigScreen = () => Math.max(screen.width, screen.height) * (window.devicePixelRatio || 1) >= 1700 && !navigator.connection?.saveData;

// h("div.card", {href: "#"}, child, ...): a tiny element builder.
export function h(tag, attrs, ...kids) {
  const [name, ...cls] = tag.split(".");
  const e = document.createElement(name || "div");
  if (cls.length) e.className = cls.join(" ");
  if (attrs && (typeof attrs !== "object" || attrs instanceof Node || Array.isArray(attrs))) { kids.unshift(attrs); attrs = null; }
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (k === "html") e.innerHTML = v;
    else if (k === "style" && typeof v === "object") Object.assign(e.style, v);
    else e.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids.flat(Infinity)) if (k != null && k !== false) e.append(k instanceof Node ? k : document.createTextNode(String(k)));
  return e;
}

export const icon = (name) => {
  const paths = {
    play: "M8 5v14l11-7z", pause: "M6 5h4v14H6zm8 0h4v14h-4z", map: "M15 5.1 9 3 3 5v16l6-2.1 6 2.1 6-2V3zM15 19l-6-2.1V5l6 2.1z",
    speak: "M3 10v4h4l5 4V6L7 10zm13.5 2A4.5 4.5 0 0 0 14 8v8a4.5 4.5 0 0 0 2.5-4zM14 3.2v2.1a7 7 0 0 1 0 13.4v2.1a9 9 0 0 0 0-17.6z",
    stop: "M6 6h12v12H6z", next: "M6 18l8.5-6L6 6zm9-12h2v12h-2z", prev: "M6 6h2v12H6zm3.5 6 8.5 6V6z", fly: "M2 16l8-2 4-11 3 1-2 9 7-1 1 3-8 3-11 1z",
    full: "M5 5h5v2H7v3H5zm9 0h5v5h-2V7h-3zM5 14h2v3h3v2H5zm12 3v-3h2v5h-5v-2z", tour: "M12 2a7 7 0 0 0-7 7c0 5 7 13 7 13s7-8 7-13a7 7 0 0 0-7-7zm0 9.5A2.5 2.5 0 1 1 12 6.5a2.5 2.5 0 0 1 0 5z",
    cc: "M19 4H5a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6a2 2 0 0 0-2-2zm-8 7H9.5v-.5h-2v3h2V13H11v1a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1v-4a1 1 0 0 1 1-1h3a1 1 0 0 1 1 1zm7 0h-1.5v-.5h-2v3h2V13H18v1a1 1 0 0 1-1 1h-3a1 1 0 0 1-1-1v-4a1 1 0 0 1 1-1h3a1 1 0 0 1 1 1z",
  };
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("aria-hidden", "true");
  const p = document.createElementNS("http://www.w3.org/2000/svg", "path");
  p.setAttribute("d", paths[name] || ""); s.append(p);
  return s;
};

export const pic = (base, w = 480) => (base ? `${base}-${w}.jpg` : null);
export const fmtTime = (s) => {
  s = Math.max(0, Math.floor(s || 0));
  const m = Math.floor(s / 60), r = s % 60;
  return m >= 60 ? `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}:${String(r).padStart(2, "0")}` : `${m}:${String(r).padStart(2, "0")}`;
};
export const coords = (at, dim) => at ? `${at[0]}, ${at[1]}, ${at[2]}${dim && dim !== "overworld" ? ` in the ${dim}` : ""}` : "";
export const blockName = (s) => {
  const [name, n] = String(s).split(" ");
  const nice = name.replace(/^minecraft:/, "").replace(/_/g, " ");
  return n ? `${nice} (${Number(n).toLocaleString("en-US")})` : nice;
};
export const paragraphs = (text) => String(text || "").split(/\n\s*\n/).filter(Boolean).map((p) => h("p", p));

let toastT;
export function toast(msg) {
  const t = document.getElementById("toast");
  t.textContent = msg; t.classList.add("on");
  clearTimeout(toastT); toastT = setTimeout(() => t.classList.remove("on"), 2600);
}

// Where a point sits on the overworld atlas, 0..1 in each direction.
export function atlasUV(atlas, x, z, nether) {
  const b = atlas.bounds, m = nether ? 8 : 1;
  return [(x * m - b.minX) / (b.maxX - b.minX), (z * m - b.minZ) / (b.maxZ - b.minZ)];
}

// The narrator: the browser's own speech, one line at a time, with a callback per line.
export const narrator = {
  get ok() { return "speechSynthesis" in window; },
  voice: null,
  pick() {
    if (!this.ok || this.voice) return this.voice;
    const vs = speechSynthesis.getVoices().filter((v) => v.lang?.startsWith("en"));
    const pref = [/Samantha|Ava|Allison|Serena|Daniel|Karen|Moira/i, /Google US English|Google UK English Female/i, /Natural|Neural|Premium|Enhanced/i];
    for (const re of pref) { const v = vs.find((v) => re.test(v.name)); if (v) return (this.voice = v); }
    return (this.voice = vs.find((v) => v.lang === "en-US") || vs[0] || null);
  },
  stop() { if (this.ok) speechSynthesis.cancel(); this._run = null; },
  // Speaks lines in order; onLine(i) before each; resolves when done or stopped.
  say(lines, onLine) {
    this.stop();
    const run = {};
    this._run = run;
    return new Promise((resolve) => {
      let i = 0;
      const next = () => {
        if (this._run !== run) return resolve(false);
        if (i >= lines.length) { this._run = null; return resolve(true); }
        onLine?.(i);
        const line = lines[i++];
        if (!this.ok) { setTimeout(next, Math.max(2200, line.split(" ").length * 380)); return; }
        const u = new SpeechSynthesisUtterance(line);
        const v = this.pick(); if (v) u.voice = v;
        u.rate = 0.98; u.pitch = 1;
        let done = false;
        const fin = () => { if (!done) { done = true; setTimeout(next, 350); } };
        u.onend = fin; u.onerror = fin;
        speechSynthesis.speak(u);
        // Some browsers drop onend; never hang the tour on it.
        setTimeout(fin, Math.max(4500, line.split(" ").length * 700 + 1500));
      };
      next();
    });
  },
};
if ("speechSynthesis" in window) speechSynthesis.onvoiceschanged = () => { narrator.voice = null; };

export function observeReveal(root) {
  if (reducedMotion() || !("IntersectionObserver" in window)) { root.querySelectorAll(".reveal").forEach((e) => e.classList.add("in")); return; }
  const io = new IntersectionObserver((es) => es.forEach((e) => { if (e.isIntersecting) { e.target.classList.add("in"); io.unobserve(e.target); } }), { rootMargin: "0px 0px -8% 0px" });
  root.querySelectorAll(".reveal").forEach((e) => io.observe(e));
}
