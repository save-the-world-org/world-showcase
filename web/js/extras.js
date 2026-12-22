// Big numbers (the world's and each place's), the poster downloads and the wallpaper button.
import { h, icon, reducedMotion, toast } from "./util.js";

const fmt = (n) => Math.round(n).toLocaleString("en-US");

// count-up: the number climbs to its value once it scrolls into view.
function countUp(el, value) {
  if (reducedMotion() || !("IntersectionObserver" in window)) { el.textContent = fmt(value); return; }
  el.textContent = "0";
  const io = new IntersectionObserver((es) => {
    if (!es.some((e) => e.isIntersecting)) return;
    io.disconnect();
    const t0 = performance.now(), dur = 1600 + Math.min(1200, Math.log10(value + 1) * 250);
    const step = (now) => {
      const p = Math.min(1, (now - t0) / dur), e = 1 - Math.pow(1 - p, 4);
      el.textContent = fmt(value * e);
      if (p < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }, { rootMargin: "0px 0px -10% 0px" });
  io.observe(el);
}

function bigNumbers(rows, cls = "") {
  return h(`div.bignums${cls}`, rows.map((f) => {
    const n = h("b", "0");
    countUp(n, f.value);
    return h("div.bignum.reveal", n, f.unit ? h("small", f.unit) : null, h("span", f.label));
  }));
}

// The world's numbers, for the home page.
export function worldFacts(D) {
  const rows = D.facts?.world || [];
  if (!rows.length) return null;
  return h("section.section.tight", h("div.wrap",
    h("div.reveal", h("div.eyebrow", "By the numbers"), h("h2", "What went into this world")),
    bigNumbers(rows)));
}

// One place's numbers, for its page.
export function placeFacts(D, t) {
  const rows = D.facts?.places?.[t.id] || [];
  if (!rows.length) return null;
  return h("section.section.tight", h("div.wrap", h("h2.reveal", "By the numbers"), bigNumbers(rows, ".small")));
}

// The poster: the whole map with its places, print-ready, in two sizes.
export function posterSection(D) {
  const p = D.poster;
  if (!p?.sizes?.length) return null;
  return h("section.section.tight", h("div.wrap.split.poster-sec",
    h("div.reveal", h("div.eyebrow", "Keep it on the wall"), h("h2", "The world poster"),
      h("p.muted", "The whole map with every place named, ready to print at 300 dpi. Take the file to any print shop."),
      h("div.dl", p.sizes.map((s) => h("div.dlrow", h("b", s.label),
        s.pdf ? h("a.btn.small", { href: s.pdf, download: "" }, "PDF") : null,
        s.png ? h("a.btn.small", { href: s.png, download: "" }, "PNG") : null)))),
    p.preview ? h("a.poster-pic.reveal", { href: p.sizes[0].png || p.sizes[0].pdf, download: "" }, h("img", { src: p.preview, alt: "The world poster", loading: "lazy" })) : null));
}

// Wallpaper: the nearest full-resolution frame to a chapter's time, cut from the chapter's frame pack
// with one ranged request (the pack is JPEGs end to end, its index in the site's data).
export async function saveWallpaper(D, chapterN, seconds) {
  const c = D.film.chapters.find((x) => x.n === chapterN);
  const w = c?.wallpaper;
  if (!w) { toast("Wallpapers for this chapter are not ready yet"); return; }
  const k = Math.max(0, Math.min(w.index.length - 1, Math.round(seconds / w.every)));
  const [start, len] = w.index[k];
  try {
    const r = await fetch(w.src, { headers: { Range: `bytes=${start}-${start + len - 1}` } });
    if (!r.ok) throw new Error(String(r.status));
    const blob = new Blob([await r.arrayBuffer()], { type: "image/jpeg" });
    const a = h("a", { href: URL.createObjectURL(blob), download: `${D.world.id}-chapter-${String(c.n).padStart(2, "0")}-${String(Math.round(k * w.every)).padStart(4, "0")}s.jpg` });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 10000);
  } catch (e) { toast("The wallpaper could not be fetched"); }
}

export function wallpaperButton(D, where) {
  if (!D.film.chapters.some((c) => c.wallpaper)) return null;
  return h("button.btn.small", { title: "Save this frame as a wallpaper", onclick: () => { const [n, t] = where(); if (n) saveWallpaper(D, n, t); } }, icon("down"), "Wallpaper");
}
