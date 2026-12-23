// Full screen, the same way in every view: a button that puts a view's root in full screen, and, while
// anything is full screen, every control fades out after a few seconds with no mouse, touch or key, the
// cursor with them, and comes back with the next one. Controls stay while the pointer is on one or a menu
// is open. Media (video, canvas, iframe, large images) and narration captions stay.
import { h, icon } from "./util.js";

const IDLE_MS = 2500;
const MEDIA = "video, canvas, iframe, img.wide, .caption-line";
let timer = 0;
let pointerOn = null;

export function fullscreenButton(root, cls = "button.btn.small.fs-btn") {
  const b = h(cls, { "aria-label": "Full screen", title: "Full screen (f)" }, icon("full"));
  b.onclick = () => (document.fullscreenElement ? document.exitFullscreen() : root.requestFullscreen?.().catch(() => {}));
  return b;
}

// The topmost parts of the full-screen element that hold no media: the controls, labels and overlays.
function markHud(fs) {
  fs.querySelectorAll(".fs-hud").forEach((e) => e.classList.remove("fs-hud"));
  const walk = (el) => {
    for (const c of el.children) {
      if (c.matches(MEDIA)) continue;
      if (c.querySelector(MEDIA)) walk(c);
      else c.classList.add("fs-hud");
    }
  };
  walk(fs);
}

function busy() {
  if (pointerOn?.closest?.("button, a, input, select, textarea, label, [role=slider], [role=menu], .fs-hud")) return true;
  return !!document.querySelector("details[open], [aria-expanded=true], select:focus, [role=menu]:not([hidden])");
}

function show() {
  const fs = document.fullscreenElement;
  clearTimeout(timer);
  document.querySelectorAll(".fs-idle").forEach((e) => e.classList.remove("fs-idle"));
  if (!fs) return;
  timer = setTimeout(function hide() {
    const f = document.fullscreenElement;
    if (!f) return;
    if (busy()) { timer = setTimeout(hide, IDLE_MS); return; }
    markHud(f);
    f.classList.add("fs-idle");
  }, IDLE_MS);
}

export function installIdleHide() {
  if (installIdleHide.done) return;
  installIdleHide.done = true;
  document.addEventListener("fullscreenchange", () => {
    document.querySelectorAll(".fs-hud").forEach((e) => e.classList.remove("fs-hud"));
    show();
  });
  for (const ev of ["mousemove", "pointerdown", "touchstart", "keydown", "wheel"]) {
    document.addEventListener(ev, (e) => { if (ev === "mousemove" || ev === "pointerdown") pointerOn = e.target; if (document.fullscreenElement) show(); }, { passive: true, capture: true });
  }
  document.addEventListener("pointerleave", () => { pointerOn = null; }, true);
}
