"""The reels: a short hero for the top of the home page and a longer highlights cut, both edited by
rule from the chapters' beats.

1. Score every shot in every chapter: what kind of shot it is (aerials, exteriors and portals score
   highest), whether it belongs to a named territory, and whether it is long enough to cut from.
2. Pick the best shots, a few per territory and per chapter so the reel travels the whole world, and
   put them back in the film's order.
3. Cut each from its chapter's master at full quality, graded (contrast, color, a soft vignette,
   sharpening), at 1080p60, with the place's name as a lower third.
4. Join them with dissolves, open on the world's title and end on its card.

No music: music ships only after the owner has heard it, so a draft track, when one is made, sits
beside the reels as <name>-music-draft.* and is never muxed in by this module.
"""

import json
import math
from pathlib import Path

from .config import World
from .media import OUT_FMT, TAGS, X264_720, X264_1080, Runner, scale

KIND_SCORE = {"aerial": 3.2, "orbit": 3.2, "exterior": 2.6, "portal": 2.6, "approach": 2.0, "place": 2.0,
              "ride": 1.8, "room": 1.5, "interior": 1.3, "doorway": 0.9, "walk": 0.6}
GRADE = ("eq=contrast=1.06:saturation=1.14:gamma=0.98,"
         "unsharp=5:5:0.35:5:5:0.0,"
         "vignette=angle=PI/7")
FONT_DIR = Path(__file__).resolve().parent.parent / "web" / "fonts"
XF = 0.6  # dissolve, seconds


def _font(name, size, weight="Regular"):
    from PIL import ImageFont
    f = ImageFont.truetype(str(FONT_DIR / name), size)
    try:
        f.set_variation_by_name(weight)
    except Exception:
        pass
    return f


def lower_third(text: str, sub: str, path: Path):
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (1920, 1080), (0, 0, 0, 0))
    grad = Image.new("L", (1, 260))
    for y in range(260):
        grad.putpixel((0, y), int(150 * (y / 259) ** 1.6))
    shade = Image.new("RGBA", (1920, 260), (0, 0, 0, 255))
    shade.putalpha(grad.resize((1920, 260)))
    im.alpha_composite(shade, (0, 820))
    d = ImageDraw.Draw(im)
    d.text((96, 930), text, font=_font("Fraunces.ttf", 62, "SemiBold"), fill=(255, 248, 236, 255), anchor="ls")
    if sub:
        d.text((99, 978), sub.upper(), font=_font("Inter.ttf", 22, "Medium"), fill=(255, 214, 150, 235), anchor="ls")
    im.save(path)


def title_card(title: str, line: str, path: Path, solid=False):
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (1920, 1080), (8, 10, 16, 255) if solid else (0, 0, 0, 0))
    if not solid:
        shade = Image.new("RGBA", (1920, 1080), (0, 0, 0, 90))
        im.alpha_composite(shade)
    d = ImageDraw.Draw(im)
    d.text((960, 520), title, font=_font("Fraunces.ttf", 148, "SemiBold"), fill=(255, 248, 236, 255), anchor="ms")
    if line:
        d.text((960, 600), line, font=_font("Inter.ttf", 34, "Regular"), fill=(255, 226, 180, 240), anchor="ms")
    im.save(path)


def pick_shots(cat: dict, target_s: float, shot_s: float, per_territory: int):
    names = {t["id"]: (t.get("story", {}).get("name") or t["names"][0]) for t in cat["territories"]}
    cands = []
    for c in cat["chapters"]:
        for s in c["segments"]:
            length = s["t1"] - s["t0"]
            if length < 1.8:
                continue
            score = KIND_SCORE.get(s["kind"], 1.0) + (0.8 if s.get("territory") else 0) + min(length, 8) / 16
            cands.append({"chapter": c, "seg": s, "score": score})
    n = max(4, int(target_s / (shot_s - XF)))
    per_chapter = max(2, math.ceil(n / max(1, len(cat["chapters"]))) + 1)
    chosen, by_t, by_c = [], {}, {}
    for cand in sorted(cands, key=lambda x: -x["score"]):
        if len(chosen) >= n:
            break
        s, c = cand["seg"], cand["chapter"]
        t = s.get("territory") or f"ch{c['n']}"
        if by_t.get(t, 0) >= per_territory or by_c.get(c["n"], 0) >= per_chapter:
            continue
        if any(o["chapter"]["n"] == c["n"] and abs(o["seg"]["i"] - s["i"]) < 2 for o in chosen):
            continue
        chosen.append(cand)
        by_t[t] = by_t.get(t, 0) + 1
        by_c[c["n"]] = by_c.get(c["n"], 0) + 1
    chosen.sort(key=lambda x: (x["chapter"]["n"], x["seg"]["i"]))
    shots, last_label = [], None
    for cand in chosen:
        s, c = cand["seg"], cand["chapter"]
        length = min(shot_s, s["t1"] - s["t0"])
        frac = 0.45 if s["kind"] == "ride" else 0.5
        start = s["t0"] + max(0.0, (s["t1"] - s["t0"]) * frac - length / 2)
        start = min(start, s["t1"] - length)
        label = names.get(s.get("territory")) or s["place"]
        # The first shot carries the title card, so its place is named on the next change of place.
        show = label != last_label and bool(shots)
        if shots or not show:
            last_label = label
        sub = c.get("story", {}).get("title") or c["title"]
        if sub.casefold() == label.casefold():
            sub = ""
        shots.append({"master": c["master"], "start": round(start, 3), "dur": round(length, 3),
                      "label": label if show else "", "sub": sub if show else "",
                      "chapter": c["n"], "segment": s["i"]})
    return shots


def render_reel(world: World, cat: dict, r: Runner, out: Path, name: str, target_s: float, shot_s: float, per_territory: int):
    shots = pick_shots(cat, target_s, shot_s, per_territory)
    if not shots:
        return
    work = out / f"{name}-parts"
    work.mkdir(parents=True, exist_ok=True)
    story = cat["world"].get("story", {})
    (work / "edit.json").write_text(json.dumps(shots, indent=1))
    parts = []
    for k, sh in enumerate(shots):
        lt = work / f"lt-{k:02d}.png"
        if sh["label"]:
            lower_third(sh["label"], sh["sub"], lt)
        part = work / f"shot-{k:02d}.mp4"
        src = Path(sh["master"])
        vf = scale(1920, 1080, 60) + "," + GRADE
        args = ["-hwaccel", "videotoolbox", "-ss", str(sh["start"]), "-t", str(sh["dur"]), "-i", str(src)]
        if sh["label"]:
            fade_out = max(0.8, sh["dur"] - 0.9)
            args += ["-loop", "1", "-t", str(sh["dur"]), "-i", str(lt),
                     "-filter_complex",
                     f"[0:v]{vf}[v];[1:v]format=rgba,fade=t=in:st=0.35:d=0.5:alpha=1,fade=t=out:st={fade_out}:d=0.5:alpha=1[o];"
                     f"[v][o]overlay=0:0:shortest=1,{OUT_FMT}[out]", "-map", "[out]"]
        else:
            args += ["-vf", vf + "," + OUT_FMT]
        r.run(part, args + ["-c:v", "libx264", "-preset", "fast", "-crf", "12", "-threads", "6"] + TAGS,
              [src], json.dumps(sh) + "v2")
        parts.append(part)
    title = work / "title.png"
    title_card(cat["world"]["title"], story.get("hero_line", "") if name == "hero" else story.get("headline", ""), title)
    end = work / "end.png"
    title_card(cat["world"]["title"], cat["world"].get("domain") or "", end, solid=True)
    # Assemble: dissolves between shots, the title over the opening, the end card last.
    inputs, chains = [], []
    for p in parts:
        inputs += ["-i", str(p)]
    inputs += ["-loop", "1", "-t", "4.5", "-i", str(title), "-loop", "1", "-t", "4", "-i", str(end)]
    nt, ne = len(parts), len(parts) + 1
    for k in range(len(parts)):
        chains.append(f"[{k}:v]settb=AVTB,fps=60,format=yuv420p,setsar=1[p{k}]")
    chains.append(f"[{nt}:v]format=rgba,fade=t=in:st=0.6:d=0.8:alpha=1,fade=t=out:st=3.4:d=0.9:alpha=1[title]")
    chains.append(f"[p0][title]overlay=0:0:eof_action=pass,format=yuv420p,fade=t=in:st=0:d=0.8[s0]")
    chains.append(f"[{ne}:v]settb=AVTB,fps=60,format=yuv420p,setsar=1[end]")
    offset, prev = 0.0, "s0"
    durs = [s["dur"] for s in shots]
    for k in range(1, len(parts) + 1):
        offset += durs[k - 1] - XF
        src = f"p{k}" if k < len(parts) else "end"
        label = f"x{k}"
        chains.append(f"[{prev}][{src}]xfade=transition={'fadeblack' if k == len(parts) else 'dissolve'}:duration={XF}:offset={offset:.3f}[{label}]")
        prev = label
    total = offset + 4.0
    chains.append(f"[{prev}]fade=t=out:st={total - 1.0:.3f}:d=1.0,{OUT_FMT}[final]")
    graph = ";".join(chains)
    full = out / f"{name}-1080.mp4"
    r.run(full, inputs + ["-filter_complex", graph, "-map", "[final]", "-r", "60"] + X264_1080 + TAGS + ["-g", "120"],
          parts + [title, end], graph + "v2")
    r.run(out / f"{name}-720.mp4", ["-i", str(full), "-vf", scale(1280, 720, 30) + "," + OUT_FMT] + X264_720 + TAGS,
          [full], "720v1")
    r.run(out / f"{name}-poster.jpg", ["-ss", "2.2", "-i", str(full), "-frames:v", "1", "-q:v", "3"], [full], "posterv1")
    print(f"  {name}: {len(shots)} shots, {total:.0f} s")


def reels(world: World, cat: dict, r: Runner, out: Path):
    h = world.get("reels", {})
    render_reel(world, cat, r, out, "hero", h.get("hero_seconds", 70), 3.6, 2)
    render_reel(world, cat, r, out, "highlights", h.get("highlights_seconds", 180), 5.5, 4)
