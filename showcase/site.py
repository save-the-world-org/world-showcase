"""Assemble a world's site: the web template, the world's data, its pictures and its atlas.

The result is a directory of static files (the world's `site_out`). Video and the 3D map are not in it:
they are listed in media.json, which the server fetches into its volume and serves under /media/ and
/map/, so the git repository stays small.
"""

import json
import shutil
import subprocess
from pathlib import Path

from .config import World
from .facts import facts
from .route import editions_for, route_data

TEMPLATE = Path(__file__).resolve().parent.parent / "web"
SERVER = Path(__file__).resolve().parent.parent / "server"


SMALL = {"a", "an", "and", "as", "at", "but", "by", "for", "in", "nor", "of", "on", "or", "the", "to", "up", "via"}


def title_case(t: str) -> str:
    """Headline case, the same for every chapter: small words lower case except first and after a colon;
    words that already carry a capital (Lily's, Mini-Golf) or a symbol keep theirs."""
    out, start = [], True
    for w in t.split(" "):
        parts = w.split("-")
        new = []
        for k, p in enumerate(parts):
            core = p.lower().strip("\"'(")
            if not p or any(ch.isupper() for ch in p[1:]) or not p[0].isalpha():
                new.append(p)
            elif core in SMALL and not start and k == 0:
                new.append(p.lower())
            else:
                new.append(p[0].upper() + p[1:])
        out.append("-".join(new))
        start = w.endswith(":")
    return " ".join(out)


def bluemap_link(at, dimension="overworld", distance=180):
    if dimension != "overworld" or not at:
        return None
    x, y, z = at
    return f"map/#world:{x}:{y}:{z}:{distance}:0.4:0.9:0:0:perspective"


def poster_data(media: Path):
    from .poster import SIZES
    sizes = []
    for key, label, *_ in SIZES:
        files = {k: f"media/poster/poster-{key}.{k}" for k in ("pdf", "png") if (media / "poster" / f"poster-{key}.{k}").exists()}
        if files:
            sizes.append({"key": key, "label": label} | files)
    prev = media / "poster" / "poster-preview.jpg"
    return {"sizes": sizes, "preview": "media/poster/poster-preview.jpg" if prev.exists() else None} if sizes else None


def web_data(world: World, cat: dict, media: Path, img: Path) -> dict:
    def have(rel):
        return (media / rel).exists()

    def renditions(stem):
        r = {q: f"media/{stem}-{q}.mp4" for q in ("1080", "720") if have(f"{stem}-{q}.mp4")}
        return r or None

    # Recorded narration, where the voice stage made it: a line without a file is shown, not spoken.
    from .voice import _cache_name, MODEL
    v = world.get("voice") or {}

    def audio(text):
        if not (v.get("name") and text):
            return None
        model = f"google-cloud:{float(v.get('rate', 1.0))}" if v.get("provider") == "google-cloud" else v.get("model", MODEL)
        rel = f"voice/{_cache_name(text, v['name'], model)}.m4a"
        return f"media/{rel}" if have(rel) else None

    def wallpaper(nn):
        idx = media / "film" / f"{nn}-frames-index.json"
        if not (have(f"film/{nn}-frames.mjpeg") and idx.exists()):
            return None
        return json.loads(idx.read_text()) | {"src": f"media/film/{nn}-frames.mjpeg"}

    chapters, sides = [], []
    shot_img = {}
    for c in cat["chapters"] + cat.get("sides", []):
        nn = f"{c['n']:02d}"
        segs = []
        for s in c["segments"]:
            pic = f"img/{nn}-{s['i']:02d}" if (img / f"{nn}-{s['i']:02d}-480.jpg").exists() else None
            shot_img[(c["n"], s["i"])] = pic
            segs.append({k: s.get(k) for k in ("i", "t0", "t1", "kind", "place", "at", "dimension", "territory")} | {"img": pic})
        story = c.get("story", {})
        if c.get("side"):
            sides.append({
                "n": c["n"], "slug": c["slug"], "title": title_case(story.get("title") or c["title"]), "duration": c["duration"],
                "logline": story.get("logline", ""),
                "captions": [cap | {"audio": audio(cap.get("line"))} for cap in story.get("captions", [])],
                "src": renditions(f"film/{nn}"), "segments": segs, "path": c["path"], "side": True,
                "poster": next((s["img"] for s in segs if s["img"]), None),
            })
            continue
        chapters.append({
            "n": c["n"], "slug": c["slug"], "title": title_case(story.get("title") or c["title"]), "logline": story.get("logline", ""),
            "captions": [cap | {"audio": audio(cap.get("line"))} for cap in story.get("captions", [])], "start": c["start"], "duration": c["duration"],
            "src": renditions(f"film/{nn}"), "wallpaper": wallpaper(nn), "editions": editions_for(world, media, c), "segments": segs, "glances": c["glances"], "path": c["path"],
            "poster": next((s["img"] for s in segs if s["img"] and s["kind"] in ("exterior", "aerial")), segs[0]["img"] if segs else None),
        })
    terrs = []
    by_n = {c["n"]: c for c in cat["chapters"] + cat.get("sides", [])}
    side_ns = {c["n"] for c in cat.get("sides", [])}
    ex = world.work / "img" / "extra.json"
    extra = json.loads(ex.read_text()) if ex.exists() else {}
    for t in cat["territories"]:
        story = t.get("story", {})
        shots = []
        for ref in t["segments"]:
            s = by_n[ref["chapter"]]["segments"][ref["i"]]
            shots.append({"chapter": ref["chapter"], "i": ref["i"], "t0": s["t0"], "t1": s["t1"], "kind": s["kind"],
                          "place": s["place"], "img": shot_img.get((ref["chapter"], ref["i"]))})
        for x in extra.get(t["id"], []):
            shots.append({"chapter": x["chapter"], "i": None, "t0": x["t"], "t1": x["t"], "kind": "still", "place": None, "img": x["img"]})
        clip = None
        if shots:
            # The film's own stretch when the place has one, else its side trip.
            ch = next((x["chapter"] for x in shots if x["chapter"] not in side_ns), shots[0]["chapter"])
            same = [s for s in shots if s["chapter"] == ch and s["i"] is not None] or [shots[0]]
            clip = {"chapter": ch, "t0": same[0]["t0"], "t1": same[-1]["t1"]}
        terrs.append({
            "id": t["id"], "name": t.get("name") or story.get("name") or t["names"][0], "tagline": story.get("tagline", ""),
            "kind": story.get("kind", ""), "description": story.get("description", ""),
            "walkthrough": story.get("walkthrough", []), "facts": story.get("facts", []),
            "tagline_audio": audio(story.get("tagline")), "walk_audio": [audio(l) for l in story.get("walkthrough", [])],
            "dimension": t["dimension"], "anchor": t["anchor"], "map_xz": t["map_xz"], "footprint": t["footprint"],
            "pins": t["pins"], "signs": t["signs"], "builds": t["builds"], "shots": shots, "clip": clip,
            "map_link": bluemap_link(t["anchor"], t["dimension"]),
            "sides": sorted({x["chapter"] for x in shots if x["chapter"] in side_ns}),
        })
    atlas = None
    aj = world.work / "atlas" / "atlas.json"
    if aj.exists():
        atlas = json.loads(aj.read_text())
    reels = {k: renditions(k) for k in ("hero", "highlights")}
    for k in reels:
        if reels[k] and (media / f"{k}-poster.jpg").exists():
            reels[k]["poster"] = f"media/{k}-poster.jpg"
    return {
        "world": cat["world"],
        "film": {"duration": cat["film"]["duration"], "chapters": chapters,
                 "speeds": {f: renditions(f"film/x{f}") for f in ("4", "16") if renditions(f"film/x{f}")}},
        "reels": reels,
        "sides": sides,
        "territories": terrs,
        "atlas": atlas,
        "portals": cat["portals"],
        "signs": cat["signs"],
        "has_map": (world.work / "map" / "index.html").exists(),
        "facts": facts(world, cat),
        "poster": poster_data(media),
        "music": "media/music/music.m4a" if have("music/music.m4a") else None,
    }


def music_track(world: World, media: Path):
    """The world's background music (the key `music`: an audio file), as a loudness-matched AAC file the
    site loops. Made again only when the source changes."""
    src = world._path("music")
    if not src:
        return
    if not src.is_file():
        print(f"site: music: {src} is not there; the site plays none")
        return
    out = media / "music" / "music.m4a"
    if out.exists() and out.stat().st_mtime >= src.stat().st_mtime:
        return
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".part.m4a")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-vn", "-af", "loudnorm=I=-20:TP=-2:LRA=11",
                    "-ar", "44100", "-ac", "2", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(tmp)], check=True)
    tmp.replace(out)
    print(f"site: music: {out} from {src.name}")


def build_site(world: World, cat: dict):
    out = world.site_out
    out.mkdir(parents=True, exist_ok=True)
    for p in TEMPLATE.rglob("*"):
        if p.is_file() and p.suffix != ".ttf":  # the TTFs are for the reels' titles; the site has woff2
            dst = out / p.relative_to(TEMPLATE)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dst)
    # Pictures that change rarely and are small enough for git.
    img = world.work / "img"
    if img.exists():
        (out / "img").mkdir(exist_ok=True)
        for p in img.glob("*.jpg"):
            dst = out / "img" / p.name
            if not dst.exists() or dst.stat().st_size != p.stat().st_size:
                shutil.copy2(p, dst)
    atlas = world.work / "atlas"
    if atlas.exists():
        shutil.copytree(atlas, out / "atlas", dirs_exist_ok=True)
    # Dollhouses, where the dollhouse stage made them.
    houses = world.work / "dollhouse"
    if (houses / "index.json").exists():
        shutil.rmtree(out / "data" / "dollhouse", ignore_errors=True)
        shutil.copytree(houses, out / "data" / "dollhouse")
    music_track(world, world.work / "media")
    data = web_data(world, cat, world.work / "media", img)
    if (houses / "index.json").exists():
        index = json.loads((houses / "index.json").read_text())
        for t in data["territories"]:
            if t["id"] in index:
                t["dollhouse"] = True
    (out / "data").mkdir(exist_ok=True)
    (out / "data" / "world.json").write_text(json.dumps(data, separators=(",", ":")))
    (out / "data" / "route.json").write_text(json.dumps(route_data(world, cat), separators=(",", ":")))
    repo = world._path("repo")
    if repo:
        # The server that serves the site, stamped into the site's repository beside it.
        for name in ("main.go", "main_test.go", "go.mod"):
            shutil.copy2(SERVER / name, repo / name)
        if not (repo / "media.json").exists():
            (repo / "media.json").write_text('{"files": [], "archives": []}\n')
    print(f"site: {out} ({len(data['territories'])} territories, {len(data['film']['chapters'])} chapters)")
