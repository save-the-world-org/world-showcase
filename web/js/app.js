// The site: one page, routed by the address's hash. Everything it shows comes from data/world.json.
import { worldFacts, placeFacts, posterSection } from "./extras.js";
import { fullscreenButton, installIdleHide } from "./fullscreen.js";
import { installMusic } from "./music.js";
import { h, icon, pic, coords, blockName, paragraphs, narrator, voiced, observeReveal, reducedMotion, bigScreen, toast } from "./util.js";

const main = document.getElementById("main");
let D = null;
let cleanup = null;
installIdleHide();

const story = () => D.world.story || {};
const chapterSrc = (c, prefer) => c?.src && (prefer === "720" ? c.src["720"] || c.src["1080"] : (bigScreen() ? c.src["1080"] : c.src["720"]) || c.src["720"] || c.src["1080"]);
const chapterBy = (n) => D.film.chapters.find((c) => c.n === n) || (D.sides || []).find((c) => c.n === n);
const terrImg = (t) => t.shots.find((s) => s.img && /exterior|aerial|place|orbit/.test(s.kind))?.img || t.shots.find((s) => s.img)?.img || null;

async function load() {
  const r = await fetch("data/world.json", { cache: "no-cache" });
  D = await r.json();
  document.title = D.world.title;
  document.getElementById("brand").textContent = D.world.title;
  const meta = document.querySelector('meta[name="description"]');
  if (story().hero_line) meta.content = story().hero_line;
  if (D.reels?.highlights) document.getElementById("nav-reel").hidden = false;
  if (D.has_map) document.getElementById("nav-map").hidden = false;
  installMusic(D.music, document.querySelector(".bar nav"));
  footer();
}

function footer() {
  const f = document.getElementById("foot");
  f.replaceChildren(
    story().closing ? h("p.closing", story().closing) : null,
    h("small", `${D.world.title}`, D.world.domain ? ` \u00b7 ${D.world.domain}` : "", " \u00b7 made by the world showcase factory, from the world itself."),
  );
}

function setNav(name) {
  document.querySelectorAll("[data-nav]").forEach((a) => (a.dataset.nav === name ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current")));
}

function heroMedia() {
  const wrap = h("div.media");
  const reel = D.reels?.hero;
  const c0 = D.film.chapters.find((c) => c.src);
  const poster = reel?.poster || pic(c0?.poster || D.film.chapters[0]?.poster, 1280);
  if (!reducedMotion() && (reel || c0)) {
    const v = h("video", { muted: true, playsinline: true, autoplay: true, loop: true, preload: "auto", poster, "aria-hidden": "true" });
    v.muted = true;
    v.src = reel ? (bigScreen() ? reel["1080"] : reel["720"]) || reel["720"] || reel["1080"] : chapterSrc(c0, "720");
    v.addEventListener("error", () => v.replaceWith(h("img.kb", { src: poster, alt: "" })));
    if (!reel) {
      // No reel yet: loop the first chapter's widest shot.
      const s = c0.segments.find((s) => /aerial|exterior/.test(s.kind)) || c0.segments[0];
      if (s) {
        v.loop = false;
        v.addEventListener("loadedmetadata", () => { v.currentTime = s.t0; });
        v.addEventListener("timeupdate", () => { if (v.currentTime > Math.max(s.t1, s.t0 + 6)) v.currentTime = s.t0; });
      }
    }
    wrap.append(v);
    v.play?.().catch(() => {});
  } else if (poster) wrap.append(h("img.kb", { src: poster, alt: "" }));
  return wrap;
}

function terrCard(t, i) {
  const img = terrImg(t);
  return h("a.card.reveal", { href: `#/t/${t.id}` },
    h("span.num", String(i + 1).padStart(2, "0")),
    img ? h("div.pic", h("img", { src: pic(img, 480), alt: t.name, loading: "lazy", decoding: "async" })) : h("div.pic.none", h("span", t.name[0] || "")),
    h("div.body", t.kind ? h("div.kind", t.kind) : null, h("h3", t.name), h("p", t.tagline)));
}

function sideCard(c) {
  return h("a.card.reveal", { href: `#/side/${c.n}` },
    c.poster ? h("div.pic", h("img", { src: pic(c.poster, 480), alt: c.title, loading: "lazy", decoding: "async" })) : h("div.pic.none", h("span", c.title[0] || "")),
    h("div.body", h("div.kind", `Side trip \u00b7 ${Math.round(c.duration)} s`), h("h3", c.title),
      h("p", c.logline || placesOf(c).map((t) => t.name).join(", "))));
}

const placesOf = (c) => D.territories.filter((t) => (t.sides || []).includes(c.n));

function sidesSection() {
  const sides = (D.sides || []).filter((c) => c.src);
  if (!sides.length) return null;
  return h("section.section.tight", h("div.wrap",
    h("div.reveal", h("div.eyebrow", "Side trips"), h("h2", "Off the main line"),
      h("p.muted", "Short films of the places the flight passes by.")),
    h("div.grid", sides.map(sideCard))));
}

function side(n) {
  setNav("");
  const c = (D.sides || []).find((x) => x.n === n);
  if (!c || !c.src) return notFound();
  const v = h("video", { controls: true, playsinline: true, autoplay: true, preload: "metadata", poster: c.poster ? pic(c.poster, 1280) : null });
  v.src = (bigScreen() ? c.src["1080"] : c.src["720"]) || c.src["720"] || c.src["1080"];
  // Captions over the film in time with it; spoken only where the build recorded them, off until asked.
  const caps = c.captions || [];
  const caption = h("div.caption-line", { "aria-live": "polite" });
  const frame = h("div.side-frame", { style: { position: "relative" } }, v, caption);
  let voiceOn = false, lastSeg = null;
  const hasVoice = caps.some((x) => x.audio);
  const voiceBtn = h("button.btn", { "aria-pressed": "false", hidden: !hasVoice,
    onclick: () => { voiceOn = !voiceOn; voiceBtn.setAttribute("aria-pressed", String(voiceOn)); v.muted = false; if (!voiceOn) narrator.stop(); lastSeg = null; } }, icon("speak"), "Narrate");
  const tick = () => {
    const seg = c.segments.find((s) => v.currentTime >= s.t0 && v.currentTime < s.t1);
    if (seg === lastSeg) return;
    lastSeg = seg;
    const cap = seg && caps.find((x) => x.segment === seg.i);
    caption.textContent = cap?.line || "";
    caption.classList.toggle("on", !!cap?.line);
    if (voiceOn && cap?.audio && !v.paused) narrator.say([{ text: cap.line, audio: cap.audio }]);
  };
  v.addEventListener("timeupdate", tick);
  v.addEventListener("seeked", () => { lastSeg = null; narrator.stop(); tick(); });
  v.addEventListener("pause", () => narrator.stop());
  const sec = h("section.reel", h("div.wrap", { style: { width: "100%" } },
    h("div.eyebrow", "Side trip"), h("h1", { style: { fontSize: "clamp(1.8rem,4vw,3rem)" } }, c.title),
    c.logline ? h("p.muted", { style: { maxWidth: "60ch", margin: "0 0 1rem" } }, c.logline) : null, frame,
    h("div.ctas", { style: { marginTop: "1.2rem" } },
      ...placesOf(c).map((t) => h("a.btn", { href: `#/t/${t.id}` }, t.name)),
      voiceBtn,
      h("button.btn", { onclick: () => fullscreenButton(frame).click() }, icon("full"), "Full screen"))));
  main.replaceChildren(sec);
  return () => { narrator.stop(); v.pause(); v.removeAttribute("src"); v.load(); };
}

function home() {
  setNav("");
  const s = story();
  const reel = D.reels?.highlights;
  const page = h("div",
    h("section.hero",
      heroMedia(),
      h("div.copy",
        h("div.eyebrow", D.world.domain || "A Minecraft world"),
        h("h1", s.headline || D.world.title),
        s.hero_line ? h("p.line", s.hero_line) : null,
        h("div.ctas",
          h("a.btn.primary", { href: "#/explore" }, icon("tour"), "Explore the world"),
          h("a.btn", { href: "#/fly" }, icon("fly"), "Fly through the whole world"),
          D.has_map ? h("a.btn", { href: "map/" }, icon("map"), "Open the 3D map") : null,
          reel ? h("a.btn", { href: "#/reel" }, icon("play"), "Watch the highlights") : null)),
      h("div.scroll-cue", { "aria-hidden": "true" }, "Scroll")),
    s.intro ? h("section.section.intro", h("div.wrap.narrow.reveal", h("div.eyebrow", "Welcome"), ...paragraphs(s.intro))) : null,
    h("section.section.tight", h("div.wrap",
      h("div.reveal", h("div.eyebrow", "The territories"), h("h2", `${D.territories.length} places to know`)),
      h("div.grid", D.territories.map(terrCard)))),
    sidesSection(),
    worldFacts(D),
    D.film.chapters.length ? h("section.section", h("div.wrap",
      h("div.split",
        h("div.reveal", h("div.eyebrow", "The flight"), h("h2", "One continuous journey"),
          s.flyby_intro ? h("p.muted", s.flyby_intro) : null,
          h("p.muted", `${D.film.chapters.length} chapters, ${Math.round(D.film.duration / 60)} minutes at normal speed, or a blur at warp speed.`),
          h("div.ctas", h("a.btn.primary", { href: "#/fly" }, icon("fly"), "Start the flight"), h("a.btn", { href: "#/fly/warp" }, "Go to warp speed"))),
        h("div.journey.reveal", D.film.chapters.map((c) => h("a.card", { href: `#/fly/${c.n}` },
          h("span.num", `Chapter ${c.n}`),
          c.poster ? h("div.pic", h("img", { src: pic(c.poster, 480), alt: c.title, loading: "lazy" })) : h("div.pic.none", h("span", String(c.n))),
          h("div.body", h("h3", c.title), h("p", c.logline))))))) ) : null,
    D.has_map ? h("section.section.tight", h("div.wrap.narrow.reveal",
      h("div.eyebrow", "Every block"), h("h2", "The 3D map"),
      h("p.muted", "The whole world, block for block, kept as it was. Fly anywhere, look inside anything, and it stays here even when the server is gone."),
      h("a.btn", { href: "map/" }, icon("map"), "Open the 3D map"))) : null,
    posterSection(D),
  );
  main.replaceChildren(page);
  observeReveal(main);
}

function territories() {
  setNav("territories");
  main.replaceChildren(h("section.section", { style: { paddingTop: "7rem" } }, h("div.wrap",
    h("div.eyebrow", D.world.title), h("h1", "The territories"),
    h("p.muted", { style: { maxWidth: "60ch" } }, "In the order the journey meets them. Each one has its story, its film, its signs and a walk-through you can listen to."),
    h("div.grid", { style: { marginTop: "2rem" } }, D.territories.map(terrCard)))));
  observeReveal(main);
}

function signBoard(g) {
  const lines = (g.lines || []).slice(0, 4);
  const glow = g.glowing ? ".glow" : "";
  return h(`div.sign${g.kind === "hanging_sign" ? ".hanging" : ""}${glow}`, { role: "img", "aria-label": `Sign: ${(g.lines || []).filter(Boolean).join(" / ")}` },
    lines.map((l) => h("span.ln", l)), h("span.where", g.at ? g.at.join(", ") : ""));
}

function lightbox(items, i) {
  const close = () => { box.remove(); document.removeEventListener("keydown", key); last?.focus(); };
  const last = document.activeElement;
  const img = h("img", { alt: "" }), cap = h("p");
  const show = (k) => { i = (k + items.length) % items.length; img.src = pic(items[i].img, 1280); img.alt = items[i].place || ""; cap.textContent = items[i].place || ""; };
  const key = (e) => { if (e.key === "Escape") close(); if (e.key === "ArrowRight") show(i + 1); if (e.key === "ArrowLeft") show(i - 1); };
  const box = h("div.lightbox", { role: "dialog", "aria-modal": "true", "aria-label": "Picture", onclick: (e) => { if (e.target === box) close(); } },
    h("div", img, cap),
    h("button.btn.small.x", { onclick: close }, "Close"),
    items.length > 1 ? h("button.btn.small.nav.prev", { onclick: () => show(i - 1), "aria-label": "Previous picture" }, icon("prev")) : null,
    items.length > 1 ? h("button.btn.small.nav.next", { onclick: () => show(i + 1), "aria-label": "Next picture" }, icon("next")) : null);
  document.body.append(box); show(i); document.addEventListener("keydown", key);
  box.querySelector(".x").focus();
}

function territory(id) {
  setNav("territories");
  const idx = D.territories.findIndex((t) => t.id === id);
  const t = D.territories[idx];
  if (!t) return notFound();
  const prev = D.territories[idx - 1], next = D.territories[idx + 1];
  const ch = t.clip && chapterBy(t.clip.chapter);
  const src = chapterSrc(ch);
  const media = h("div.media");
  let video = null;
  const still = terrImg(t);
  if (src) {
    video = h("video", { muted: true, playsinline: true, autoplay: !reducedMotion(), preload: "auto", poster: pic(still, 1280), "aria-label": `Film of ${t.name}` });
    video.muted = true;
    video.src = `${src}#t=${t.clip.t0}`;
    const loop = () => { if (video.currentTime >= t.clip.t1 - 0.05 || video.currentTime < t.clip.t0 - 0.5) video.currentTime = t.clip.t0; };
    video.addEventListener("timeupdate", loop);
    video.addEventListener("loadedmetadata", () => { video.currentTime = t.clip.t0; if (!reducedMotion()) video.play().catch(() => {}); });
    video.addEventListener("error", () => video.replaceWith(h("img", { src: pic(still, 1280), alt: t.name })));
    media.append(video);
    // The route map for this clip's chapter: the dot follows the clip, a click goes there.
    if (D.atlas) import("./routemap.js").then(async ({ loadRoute, routeMap }) => {
      const R = await loadRoute();
      if (!video.isConnected || !R.chapters[String(ch.n)]) return;
      const m = routeMap(D, R, { chapters: [ch.n], range: [ch.start + t.clip.t0, ch.start + t.clip.t1],
        onSeek: (ft) => { video.currentTime = ft - ch.start; video.play().catch(() => {}); } });
      m.el.classList.add("t-map");
      (media.closest(".t-hero") || media).append(m.el);
      const tick = () => { if (!video.isConnected) return; m.draw(ch.start + video.currentTime); requestAnimationFrame(tick); };
      tick();
    });
  } else if (still) media.append(h("img", { src: pic(still, 1280), alt: t.name }));
  else media.append(h("div", { style: { position: "absolute", inset: 0, background: "radial-gradient(circle at 40% 30%, #3b2f22, #0c0a09)" } }));

  const caption = h("div.caption-line", { "aria-live": "polite" });
  const walk = h("ol.walk", t.walkthrough.map((l) => h("li", l)));
  // Recorded narration when the build made it; otherwise the lines step through as captions.
  const walkLines = t.walkthrough.map((text, i) => ({ text, audio: t.walk_audio?.[i] || null }));
  const label = voiced(walkLines) ? "Narrate the walk-through" : "Play the walk-through";
  const narrBtn = h("button.btn", { "aria-pressed": "false" }, icon(voiced(walkLines) ? "speak" : "play"), label);
  const clipShots = t.shots.filter((s) => ch && s.chapter === ch.n);
  narrBtn.onclick = async () => {
    if (narrBtn.getAttribute("aria-pressed") === "true") { narrator.stop(); return; }
    narrBtn.setAttribute("aria-pressed", "true"); narrBtn.lastChild.textContent = "Stop";
    window.scrollTo({ top: 0, behavior: reducedMotion() ? "auto" : "smooth" });
    await narrator.say(walkLines, (i) => {
      caption.textContent = t.walkthrough[i]; caption.classList.add("on");
      walk.querySelectorAll("li").forEach((li, k) => li.classList.toggle("now", k === i));
      if (video && clipShots.length) {
        const s = clipShots[Math.min(clipShots.length - 1, Math.floor(i * clipShots.length / t.walkthrough.length))];
        if (s) { video.currentTime = s.t0; video.play().catch(() => {}); }
      }
    });
    caption.classList.remove("on"); walk.querySelectorAll("li").forEach((li) => li.classList.remove("now"));
    narrBtn.setAttribute("aria-pressed", "false"); narrBtn.lastChild.textContent = label;
  };
  const playBtn = video ? h("button.btn", { onclick: () => (video.paused ? video.play() : video.pause()) }, icon("play"), "Play or pause the film") : null;

  const gallery = t.shots.filter((s) => s.img);
  const seen = new Set();
  const uniq = gallery.filter((s) => !seen.has(s.img) && seen.add(s.img));
  const top = (t.builds[0]?.top || []).map(blockName);
  const page = h("div",
    h("section.t-hero", media, caption,
      h("div.copy",
        h("div.eyebrow", [t.kind, t.dimension !== "overworld" ? `in the ${t.dimension}` : null].filter(Boolean).join(" \u00b7 ") || "Territory"),
        h("h1", t.name), t.tagline ? h("p.tagline", t.tagline) : null,
        h("div.ctas", { style: { marginTop: "1.4rem" } },
          t.walkthrough.length ? narrBtn : null, playBtn,
          t.map_link && D.has_map ? h("a.btn", { href: t.map_link }, icon("map"), "Open in the 3D map") : null,
          ch && !ch.side ? h("a.btn", { href: `#/fly/${ch.n}/${Math.floor(t.clip.t0)}` }, icon("fly"), "Fly from here")  : null,
          t.dollhouse ? h("a.btn", { href: `#/house/${t.id}` }, icon("house"), "Dollhouse") : null,
          ...(t.sides || []).map((n) => chapterBy(n)).filter((c) => c?.src).map((c) => h("a.btn", { href: `#/side/${c.n}` }, icon("play"), c.title)),
          video ? h("button.btn", { onclick: (e) => fullscreenButton(e.currentTarget.closest(".t-hero")).click() }, icon("full"), "Full screen") : null))),
    h("section.section.tight", h("div.wrap.t-body",
      h("div.desc.reveal", ...paragraphs(t.description),
        t.walkthrough.length ? h("div", { style: { marginTop: "2rem" } }, h("h3", "The walk-through"), walk) : null),
      h("aside.reveal",
        t.facts.length ? h("div", h("h3", "Things to notice"), h("ul.facts", t.facts.map((f) => h("li", f)))) : null,
        h("div.meta",
          h("div", h("b", "Where: "), coords(t.anchor, t.dimension)),
          t.pins.length ? h("div", h("b", "Named here: "), t.pins.map((p) => p.label).join(", ")) : null,
          ch ? h("div", h("b", "In the film: "), `chapter ${ch.n}, ${ch.title}`) : null,
          top.length ? h("div", h("b", "Built mostly of:"), h("div.chips", top.slice(0, 6).map((b) => h("span.chip", b)))) : null)))),
    placeFacts(D, t),
    uniq.length ? h("section.section.tight", h("div.wrap",
      h("h2.reveal", "Pictures"),
      h("div.gallery", uniq.map((s, i) => h("button.reveal", { onclick: () => lightbox(uniq, i), "aria-label": `Enlarge: ${s.place}` },
        h("img", { src: pic(s.img, 480), alt: s.place, loading: "lazy", decoding: "async" }), h("span.cap", s.place)))))) : null,
    t.signs.length ? h("section.section.tight", h("div.wrap",
      h("h2.reveal", "The signs"), h("p.muted.reveal", "Exactly as they were written."),
      h("div.signs", t.signs.slice(0, 40).map(signBoard)),
      t.signs.length > 40 ? h("p.muted.signs-more", `And ${t.signs.length - 40} more.`) : null)) : null,
    h("section.section.tight", h("div.wrap.pager",
      prev ? h("a", { href: `#/t/${prev.id}` }, h("span", "Previous"), h("b", prev.name)) : h("span"),
      next ? h("a", { href: `#/t/${next.id}`, style: { textAlign: "right" } }, h("span", "Next"), h("b", next.name)) : h("a", { href: "#/explore", style: { textAlign: "right" } }, h("span", "Back to"), h("b", "the explorer")))),
  );
  main.replaceChildren(page);
  observeReveal(main);
  return () => { narrator.stop(); video?.pause(); video?.removeAttribute("src"); video?.load?.(); };
}

function reel() {
  setNav("reel");
  const r = D.reels?.highlights || D.reels?.hero;
  if (!r) return notFound("The highlights are still being made.");
  const v = h("video", { controls: true, playsinline: true, preload: "metadata", poster: r.poster || null });
  v.src = (bigScreen() ? r["1080"] : r["720"]) || r["720"] || r["1080"];
  main.replaceChildren(h("section.reel", h("div.wrap", { style: { width: "100%" } },
    h("div.eyebrow", D.world.title), h("h1", { style: { fontSize: "clamp(1.8rem,4vw,3rem)" } }, "The highlights"), v)));
  return () => { v.pause(); v.removeAttribute("src"); v.load(); };
}

function notFound(msg) {
  main.replaceChildren(h("section.section", { style: { paddingTop: "8rem" } }, h("div.wrap.narrow",
    h("h1", msg ? "Not yet" : "Nothing here"), h("p.muted", msg || "That place is not in this world."), h("a.btn", { href: "#/" }, "Back to the start"))));
}

async function route() {
  if (cleanup) { try { cleanup(); } catch (e) { console.error(e); } cleanup = null; }
  narrator.stop();
  document.body.classList.remove("immersive", "show-ui", "warp");
  const parts = (location.hash.replace(/^#\/?/, "") || "").split("/").filter(Boolean);
  const [view, ...rest] = parts;
  window.scrollTo(0, 0);
  const bar = document.getElementById("bar");
  bar.classList.toggle("solid", !!view && view !== "t");
  if (!view) cleanup = home();
  else if (view === "territories") cleanup = territories();
  else if (view === "t") cleanup = territory(decodeURIComponent(rest[0] || ""));
  else if (view === "reel") cleanup = reel();
  else if (view === "side") cleanup = side(Number(rest[0]));
  else if (view === "explore" || view === "tour") {
    setNav("explore");
    const m = await import("./explorer.js");
    cleanup = m.mountExplorer(main, D, { tour: view === "tour" });
  } else if (view === "trip") {
    setNav("trip");
    const m = await import("./trip.js");
    cleanup = await m.mountTrip(main, D, rest);
  } else if (view === "fly") {
    setNav("fly");
    const m = await import("./flyby.js");
    cleanup = m.mountFlyby(main, D, rest);
  } else if (view === "house") {
    setNav("territories");
    const m = await import("./dollhouse.js");
    cleanup = await m.mountDollhouse(main, D, decodeURIComponent(rest[0] || ""));
  } else notFound();
  main.focus({ preventScroll: true });
}

window.addEventListener("scroll", () => {
  const bar = document.getElementById("bar");
  const v = location.hash.replace(/^#\/?/, "").split("/")[0];
  if (!v || v === "t") bar.classList.toggle("solid", window.scrollY > 60);
}, { passive: true });

load().then(() => { window.addEventListener("hashchange", route); route(); })
  .catch((e) => { console.error(e); main.replaceChildren(h("section.section", h("div.wrap", h("h1", "This world could not be loaded"), h("p.muted", String(e))))); });
export { toast };
