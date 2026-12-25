// Background music, when the world has a track: it loops across every view (the site is one page), starts
// with the visitor's first click, tap or key (browsers allow no sound before one), and has an on/off button
// in the bar. The choice is remembered, and so is where the track was, so a reload carries on. It goes
// quiet while the narrator speaks.
import { h, narrator } from "./util.js";

const KEY = "music";
const POS = "music-at";
const LOUD = 0.35;
const QUIET = 0.06;
const paths = {
  on: "M12 3v10.6A4 4 0 1 0 14 17V7h4V3z",
  off: "M4.3 3 3 4.3l9 9v.3A4 4 0 1 0 14 17v-1.7l5.7 5.7 1.3-1.3zM14 7h4V3h-6v5.2l2 2z",
};

function glyph(name) {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("aria-hidden", "true");
  const p = document.createElementNS("http://www.w3.org/2000/svg", "path");
  p.setAttribute("d", paths[name]); s.append(p);
  return s;
}

export function installMusic(src, nav) {
  if (!src || !nav || installMusic.done) return;
  installMusic.done = true;
  const a = h("audio", { id: "music", src, loop: true, preload: "none", hidden: true });
  a.loop = true;
  document.body.append(a);
  a.volume = LOUD;
  let on = localStorage.getItem(KEY) !== "off";
  const at = Number(sessionStorage.getItem(POS));
  if (at > 0) a.addEventListener("loadedmetadata", () => { if (at < a.duration) a.currentTime = at; }, { once: true });

  const b = h("button.music-btn", { type: "button" });
  const paint = () => {
    b.replaceChildren(glyph(on ? "on" : "off"));
    b.setAttribute("aria-pressed", String(on));
    b.setAttribute("aria-label", on ? "Music on: turn it off" : "Music off: turn it on");
    b.title = on ? "Music: on" : "Music: off";
  };
  const play = () => { if (on) a.play().catch(() => {}); };
  b.onclick = (e) => {
    e.stopPropagation();
    on = !on;
    localStorage.setItem(KEY, on ? "on" : "off");
    if (on) { started = true; play(); } else a.pause();
    paint();
  };
  paint();
  nav.append(b);

  // The first gesture anywhere starts it, once.
  let started = false;
  const first = () => {
    if (started) return;
    started = true;
    for (const ev of ["pointerdown", "keydown", "touchend"]) document.removeEventListener(ev, first, true);
    play();
  };
  for (const ev of ["pointerdown", "keydown", "touchend"]) document.addEventListener(ev, first, true);
  play(); // a returning visitor's browser may already allow it

  // Quiet under the narrator, back up after.
  setInterval(() => {
    const speaking = narrator.audio && !narrator.audio.paused;
    const want = speaking ? QUIET : LOUD;
    if (Math.abs(a.volume - want) > 0.005) a.volume += Math.sign(want - a.volume) * Math.min(0.04, Math.abs(want - a.volume));
  }, 80);
  const save = () => { if (!a.paused || a.currentTime) sessionStorage.setItem(POS, String(a.currentTime)); };
  window.addEventListener("pagehide", save);
  document.addEventListener("visibilitychange", save);
}
