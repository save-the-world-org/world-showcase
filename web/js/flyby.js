// The flyby: every chapter played back to back as one film, at speeds from normal to warp.
// Normal and double speed play the chapter files in turn; faster speeds switch to the film's
// sped-up versions (made with blended frames) where they exist, keeping the place in the journey.
import { h, icon, fmtTime, narrator, reducedMotion, bigScreen, toast } from "./util.js";
import { wallpaperButton } from "./extras.js";
import { loadRoute, routeMap } from "./routemap.js";

const SPEEDS = [1, 2, 4, 8, 16, 32];
const MAX_RATE = 4;

// opts.range: [t0, t1] in film time, for a trip: play only that stretch, then stop.
export function mountFlyby(main, D, args, opts = {}) {
  const chapters = D.film.chapters.filter((c) => c.src);
  if (!chapters.length) {
    main.replaceChildren(h("div.fly", h("div.notice", h("div",
      h("h2", "The film is still being made"), h("p", "Each chapter appears here as soon as it is finished."),
      h("a.btn", { href: "#/" }, "Back to the start")))));
    return () => {};
  }
  const total = D.film.duration;
  const range = opts.range || null;
  const lo = range ? range[0] : 0, hi = range ? range[1] : total;
  const q = bigScreen() ? "1080" : "720";
  const srcOf = (r) => r && (r[q] || r["720"] || r["1080"]);
  // Editions: a chapter filmed again at another time of day, frame for frame along the same path.
  const editionNames = [...new Set(chapters.flatMap((c) => Object.keys(c.editions || {})))];
  let edition = null;   // null: the chapter as first filmed
  const editionLabel = (e) => chapters.find((c) => c.editions?.[e]?.label)?.editions[e].label || e[0].toUpperCase() + e.slice(1);
  const chapterSrc = (c) => srcOf((edition && c.editions?.[edition]) || c.src);
  const files = D.film.speeds || {};

  document.body.classList.add("immersive", "show-ui");
  const vids = [0, 1].map(() => {
    const v = h("video", { muted: true, playsinline: true, preload: "auto", "aria-label": `The flight through ${D.world.title}` });
    v.muted = true; v.disablePictureInPicture = true;
    return v;
  });
  const stage = h("div.stage", vids);
  const warpCanvas = h("canvas.warp", { "aria-hidden": "true" });
  const caption = h("div.caption-line", { "aria-live": "off" });
  const speedo = h("div.speedo", { "aria-hidden": "true" });
  const chTitle = h("div.chapter-title");
  const fill = h("div.fill"), knob = h("div.knob");
  const track = h("div.track", fill);
  const span = hi - lo;
  const scrub = h("div.scrub", { role: "slider", tabindex: "0", "aria-label": range ? "Position in the trip" : "Position in the film", "aria-valuemin": "0", "aria-valuemax": String(Math.round(span)) },
    track, ...D.film.chapters.filter((c) => c.start > lo && c.start < hi).map((c) => h("div.tick", { style: { left: `${((c.start - lo) / span) * 100}%` } })), knob);
  const time = h("span.time", "0:00");
  const playBtn = h("button.btn.small", { "aria-label": "Pause" }, icon("pause"));
  const speedBtns = SPEEDS.map((f) => h(`button${f >= 16 ? ".warpb" : ""}`, { type: "button", "aria-pressed": "false", onclick: () => setSpeed(f) }, f >= 16 ? `${f}x Warp` : `${f}x`));
  const ccBtn = h("button.btn.small", { "aria-pressed": "true", "aria-label": "Captions" }, icon("cc"), "Captions");
  // Spoken captions only where the build recorded them; off until the visitor turns them on.
  const hasVoice = chapters.some((c) => c.captions.some((x) => x.audio));
  const voiceBtn = h("button.btn.small", { "aria-pressed": "false", hidden: !hasVoice }, icon("speak"), "Narrate");
  const fullBtn = h("button.btn.small", { "aria-label": "Full screen" }, icon("full"));
  const edBtns = editionNames.length ? [null, ...editionNames].map((e) => h("button", { type: "button", "aria-pressed": String(e === null), onclick: () => setEdition(e) }, e === null ? "Day" : editionLabel(e))) : [];
  const edGroup = edBtns.length ? h("div.speeds.editions", { role: "group", "aria-label": "Time of day" }, edBtns) : null;
  const ui = h("div.ui", scrub, h("div.row", playBtn, time, h("div.speeds", { role: "group", "aria-label": "Speed" }, speedBtns), edGroup, ccBtn, voiceBtn, wallpaperButton(D, () => { const t = filmTimeNow(), k = chapterAt(t); return [chapters[k]?.n, t - (chapters[k]?.start || 0)]; }), fullBtn,
    h("a.btn.small", { href: range ? "#/trip" : "#/explore", style: { marginLeft: "auto" } }, range ? "Plan another trip" : "Leave the flight")));
  const inTrip = (c) => !range || (c.start + c.duration > lo && c.start < hi);
  const list = h("div.chlist", D.film.chapters.filter(inTrip).map((c) => h("button", { type: "button", disabled: !c.src, onclick: () => seek(Math.max(lo, c.start) + 0.01, true) }, h("span", String(c.n).padStart(2, "0")), c.title)));
  const mapSlot = h("div.mapslot");
  const side = h("div.side", mapSlot, list);
  const endCard = h("div.notice.trip-end", { hidden: true }, h("div",
    h("h2", opts.title ? `You have arrived: ${opts.title.split(" to ").pop()}` : "The end of the trip"),
    h("p", "Every stretch of the film between the two places, played in order."),
    h("div.ctas", h("button.btn", { type: "button", onclick: () => { endCard.hidden = true; playing = true; seek(lo + 0.01, true); playBtn.replaceChildren(icon("pause")); } }, icon("play"), "Play it again"),
      h("a.btn", { href: "#/trip" }, "Plan another trip"))));
  const root = h("div.fly", stage, warpCanvas, h("div.vignette"), caption, speedo, chTitle, side, ui, endCard);
  main.replaceChildren(root);

  // State.
  let speed = 1, mode = null;   // mode: {file: null|"4"|"16", factor, rate}
  let active = 0, chIdx = 0;    // base mode: which video and which chapter (index into chapters)
  let playing = true, disposed = false, raf = 0;
  let lastSeg = null, lastCh = null, captionsOn = true, voiceOn = false;
  const filmTimeNow = () => {
    const v = vids[active];
    if (!mode || !mode.file) return chapters[chIdx].start + (v.currentTime || 0);
    return (v.currentTime || 0) * Number(mode.file);
  };

  function plan(f) {
    if (f >= 16 && files["16"]) return { file: "16", factor: f, rate: f / 16 };
    if (f >= 4 && files["4"]) return { file: "4", factor: Math.min(f, 4 * MAX_RATE), rate: Math.min(f / 4, MAX_RATE) };
    return { file: null, factor: Math.min(f, MAX_RATE), rate: Math.min(f, MAX_RATE) };
  }
  function chapterAt(t) {
    let k = chapters.findIndex((c) => t >= c.start && t < c.start + c.duration);
    if (k < 0) k = chapters.findIndex((c) => c.start >= t);   // a gap: the next finished chapter
    return k < 0 ? chapters.length - 1 : k;
  }
  function load(v, src, at, then) {
    const go = () => { try { v.currentTime = at; } catch {} v.playbackRate = mode.rate; then?.(); };
    if (v.getAttribute("src") !== src) { v.src = src; v.addEventListener("loadedmetadata", go, { once: true }); v.load(); }
    else go();
  }
  function show(k) { vids.forEach((v, i) => v.classList.toggle("live", i === k)); active = k; }
  function preloadNext() {
    const other = vids[1 - active];
    const n = chapters[chIdx + 1];
    if (mode.file || !n) { other.removeAttribute("src"); other.load(); return; }
    const src = chapterSrc(n);
    if (other.getAttribute("src") !== src) { other.src = src; other.preload = "auto"; other.load(); }
  }
  function seek(t, fromUser) {
    t = Math.max(lo, Math.min(hi - 0.05, t));
    const v = vids[active];
    if (mode.file) {
      const at = t / Number(mode.file);
      if (v.duration && at > v.duration - 0.3) { setMode(plan(Math.min(speed, 2)), t); return; }
      v.currentTime = at;
    } else {
      const k = chapterAt(t);
      const c = chapters[k];
      chIdx = k;
      const at = t - c.start;
      load(v, chapterSrc(c), at > 0 && at < c.duration - 0.2 ? at : 0, () => { if (playing) v.play().catch(() => {}); });
      preloadNext();
    }
    if (fromUser) { lastSeg = null; narrator.stop(); }
  }
  function setMode(m, t) {
    mode = m;
    const v = vids[active];
    if (m.file) {
      const src = srcOf(files[m.file]);
      load(v, src, t / Number(m.file), () => {
        if (v.duration && t / Number(m.file) > v.duration - 0.3) { setMode(plan(Math.min(speed, 2)), t); return; }
        if (playing) v.play().catch(() => {});
      });
      preloadNext();
    } else seek(t);
  }
  function setSpeed(f) {
    const t = filmTimeNow();
    speed = f;
    const m = plan(f);
    speedBtns.forEach((b, i) => b.setAttribute("aria-pressed", String(SPEEDS[i] === f)));
    const sameFile = mode && m.file === mode.file;
    if (sameFile && mode) { mode = m; vids[active].playbackRate = m.rate; } else setMode(m, t);
    document.body.classList.toggle("warp", f >= 16 && !reducedMotion());
    speedo.textContent = f >= 16 ? `Warp ${f}x` : `${f}x`;
    if (m.factor < f) toast(`Playing at ${m.factor}x until the fast version of the film is ready`);
    speedo.classList.add("on"); clearTimeout(setSpeed.t); setSpeed.t = setTimeout(() => speedo.classList.remove("on"), 1300);
    if (m.factor > 2) { caption.classList.remove("on"); narrator.stop(); }
  }
  function togglePlay() {
    playing = !playing;
    if (playing && range && filmTimeNow() >= hi - 0.1) { endCard.hidden = true; seek(lo + 0.01, true); }
    const v = vids[active];
    if (playing) v.play().catch(() => {}); else { v.pause(); narrator.stop(); }
    playBtn.replaceChildren(icon(playing ? "pause" : "play")); playBtn.setAttribute("aria-label", playing ? "Pause" : "Play");
    poke();
  }

  // The chapter files hand over to each other at their ends.
  vids.forEach((v, i) => v.addEventListener("ended", () => {
    if (i !== active) return;
    if (mode.file) { playing = false; playBtn.replaceChildren(icon("play")); return; }
    if (chIdx + 1 >= chapters.length) { playing = false; playBtn.replaceChildren(icon("play")); return; }
    chIdx++;
    const next = vids[1 - active];
    const src = chapterSrc(chapters[chIdx]);
    const start = () => { next.playbackRate = mode.rate; next.currentTime = 0; next.play().catch(() => {}); show(1 - active); v.pause(); preloadNext(); };
    if (next.getAttribute("src") === src && next.readyState >= 2) start();
    else { next.src = src; next.addEventListener("loadeddata", start, { once: true }); next.load(); }
  }));

  // Controls.
  playBtn.onclick = togglePlay;
  ccBtn.onclick = () => { captionsOn = !captionsOn; ccBtn.setAttribute("aria-pressed", String(captionsOn)); if (!captionsOn) caption.classList.remove("on"); };
  voiceBtn.onclick = () => { voiceOn = !voiceOn; voiceBtn.setAttribute("aria-pressed", String(voiceOn)); if (!voiceOn) narrator.stop(); lastSeg = null; };
  fullBtn.onclick = () => (document.fullscreenElement ? document.exitFullscreen() : root.requestFullscreen?.().catch(() => {}));
  const scrubTo = (e) => { const r = track.getBoundingClientRect(); seek(lo + ((e.clientX - r.left) / r.width) * span, true); };
  scrub.addEventListener("pointerdown", (e) => { scrub.setPointerCapture(e.pointerId); scrubTo(e); const mv = (ev) => scrubTo(ev); scrub.addEventListener("pointermove", mv); scrub.addEventListener("pointerup", () => scrub.removeEventListener("pointermove", mv), { once: true }); });
  const onKey = (e) => {
    if (e.target.closest?.("input, textarea")) return;
    const k = e.key;
    if (k === " " || k === "k") { e.preventDefault(); togglePlay(); }
    else if (k === "ArrowRight") { seek(filmTimeNow() + 10 * Math.max(1, mode.factor), true); poke(); }
    else if (k === "ArrowLeft") { seek(filmTimeNow() - 10 * Math.max(1, mode.factor), true); poke(); }
    else if (k === "ArrowUp") { e.preventDefault(); setSpeed(SPEEDS[Math.min(SPEEDS.length - 1, SPEEDS.indexOf(speed) + 1)]); poke(); }
    else if (k === "ArrowDown") { e.preventDefault(); setSpeed(SPEEDS[Math.max(0, SPEEDS.indexOf(speed) - 1)]); poke(); }
    else if (/^[1-6]$/.test(k)) { setSpeed(SPEEDS[Number(k) - 1]); poke(); }
    else if (k === "f") fullBtn.click();
    else if (k === "c") ccBtn.click();
    else if (k === "n" && hasVoice) voiceBtn.click();
  };
  document.addEventListener("keydown", onKey);
  let hideT;
  function poke() { document.body.classList.add("show-ui"); clearTimeout(hideT); hideT = setTimeout(() => { if (playing && !root.contains(document.activeElement?.closest?.(".ui, .side") || null)) document.body.classList.remove("show-ui"); }, 3200); }
  root.addEventListener("pointermove", poke); root.addEventListener("touchstart", poke, { passive: true });
  stage.addEventListener("click", togglePlay);

  // The route map: a dot follows the film; a click goes to the nearest moment the camera passed there.
  let map = null;
  loadRoute().then((R) => {
    if (disposed || !D.atlas) return;
    map = routeMap(D, R, { range, onSeek: (t) => { seek(t, true); poke(); } });
    mapSlot.append(map.el);
  });
  const drawMini = (t) => map?.draw(t);

  // Editions: the other video takes the same moment in the chosen edition and fades in over this one.
  function setEdition(e) {
    if (e === edition) return;
    edition = e;
    edBtns.forEach((b, i) => b.setAttribute("aria-pressed", String([null, ...editionNames][i] === e)));
    if (mode.file) { toast("Times of day play at normal and double speed"); return; }
    const c = chapters[chIdx];
    const cur = vids[active], nxt = vids[1 - active];
    const src = chapterSrc(c);
    if (cur.getAttribute("src") === src) return;
    if (!(c.editions?.[e] || e === null)) toast("This chapter has not been filmed at that time of day yet");
    if (cur.duration && cur.currentTime > cur.duration - 1.5) return;   // the next chapter picks it up
    nxt.classList.remove("live");
    nxt.src = src; nxt.playbackRate = mode.rate; nxt.load();
    let synced = false;
    nxt.addEventListener("loadedmetadata", () => { nxt.currentTime = cur.currentTime + (playing ? 0.25 : 0); }, { once: true });
    const onSeeked = () => {
      if (!synced && playing && Math.abs(nxt.currentTime - cur.currentTime) > 0.08) { synced = true; nxt.currentTime = cur.currentTime + 0.15; return; }
      nxt.removeEventListener("seeked", onSeeked);
      const go = () => {
        stage.classList.add("xfade");
        nxt.classList.add("live", "over");
        active = 1 - active;
        setTimeout(() => { cur.classList.remove("live"); nxt.classList.remove("over"); stage.classList.remove("xfade"); cur.pause(); preloadNext(); }, 1300);
      };
      if (playing) nxt.play().then(go).catch(go); else go();
    };
    nxt.addEventListener("seeked", onSeeked);
  }

  // Warp: streaks rushing out from the center.
  const wg = warpCanvas.getContext("2d");
  const stars = Array.from({ length: 420 }, () => ({ a: Math.random() * Math.PI * 2, r: Math.random(), s: 0.4 + Math.random() }));
  function drawWarp(dt) {
    const on = document.body.classList.contains("warp");
    if (!on) return;
    const w = warpCanvas.width = warpCanvas.clientWidth * Math.min(2, devicePixelRatio || 1), hh = warpCanvas.height = warpCanvas.clientHeight * Math.min(2, devicePixelRatio || 1);
    const cx = w / 2, cy = hh / 2, R = Math.hypot(cx, cy);
    const k = (speed >= 32 ? 2.2 : 1.3) * (playing ? 1 : 0.05);
    wg.clearRect(0, 0, w, hh);
    wg.lineCap = "round";
    for (const s of stars) {
      const r0 = s.r;
      s.r += dt * 0.00055 * k * s.s * (0.25 + s.r * 2.2);
      if (s.r > 1.05) { s.r = Math.random() * 0.15; s.a = Math.random() * Math.PI * 2; continue; }
      const x0 = cx + Math.cos(s.a) * r0 * R, y0 = cy + Math.sin(s.a) * r0 * R;
      const x1 = cx + Math.cos(s.a) * s.r * R * 1.03, y1 = cy + Math.sin(s.a) * s.r * R * 1.03;
      wg.strokeStyle = `rgba(255,${200 + Math.round(55 * s.s)},${150 + Math.round(90 * s.r)},${Math.min(0.85, s.r * 1.2)})`;
      wg.lineWidth = 0.6 + s.r * 2.6;
      wg.beginPath(); wg.moveTo(x0, y0); wg.lineTo(x1, y1); wg.stroke();
    }
  }

  // Each frame: progress, captions, chapter titles, minimap, warp.
  let lastNow = performance.now();
  function frame(now) {
    if (disposed) return;
    raf = requestAnimationFrame(frame);
    const dt = Math.min(64, now - lastNow); lastNow = now;
    const t = filmTimeNow();
    if (range && playing && t >= hi - 0.05) {
      playing = false; vids[active].pause(); playBtn.replaceChildren(icon("play")); endCard.hidden = false;
    }
    const pct = Math.max(0, Math.min(100, ((t - lo) / span) * 100));
    fill.style.width = `${pct}%`; knob.style.left = `${pct}%`;
    scrub.setAttribute("aria-valuenow", String(Math.round(t - lo))); scrub.setAttribute("aria-valuetext", fmtTime(t - lo));
    time.textContent = `${fmtTime(Math.max(0, t - lo))} / ${fmtTime(span)}`;
    const c = D.film.chapters.find((c) => t >= c.start && t < c.start + c.duration);
    if (c && c !== lastCh) {
      lastCh = c;
      chTitle.replaceChildren(h("div.n", `Chapter ${c.n} of ${D.film.chapters.length}`), h("h2", c.title), c.logline ? h("p", c.logline) : null);
      list.querySelectorAll("button").forEach((b, i) => b.classList.toggle("on", D.film.chapters[i] === c));
      poke();
    }
    if (c && mode.factor <= 2) {
      const lt = t - c.start;
      const seg = c.segments.find((s) => lt >= s.t0 && lt < s.t1);
      if (seg && seg !== lastSeg) {
        lastSeg = seg;
        const line = c.captions.find((x) => x.segment === seg.i)?.line || "";
        caption.textContent = line;
        caption.classList.toggle("on", captionsOn && !!line);
        const audio = c.captions.find((x) => x.segment === seg.i)?.audio;
        if (voiceOn && audio && playing && mode.factor === 1) narrator.say([{ text: line, audio }]);
      }
    } else if (lastSeg) { lastSeg = null; caption.classList.remove("on"); }
    drawMini(t);
    drawWarp(dt);
  }

  // Start where the address says.
  let startT = lo, startSpeed = Number(opts.speed) || 1;
  if (range) startT = lo + 0.01;
  else if (args[0] === "warp") startSpeed = 16;
  else if (args[0]) {
    const c = D.film.chapters.find((c) => String(c.n) === args[0]);
    if (c) startT = c.start + (Number(args[1]) || 0) + 0.01;
  }
  speed = startSpeed;
  mode = plan(speed);
  speedBtns.forEach((b, i) => b.setAttribute("aria-pressed", String(SPEEDS[i] === speed)));
  show(0);
  setMode(mode, startT);
  if (startSpeed >= 16) setSpeed(startSpeed);
  raf = requestAnimationFrame(frame);
  poke();

  return () => {
    disposed = true; cancelAnimationFrame(raf); clearTimeout(hideT); narrator.stop();
    document.removeEventListener("keydown", onKey);
    vids.forEach((v) => { v.pause(); v.removeAttribute("src"); v.load(); });
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    document.body.classList.remove("immersive", "show-ui", "warp");
  };
}
