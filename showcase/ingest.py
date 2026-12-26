"""Read a world's inputs into one catalog: chapters of footage, places, signs, builds, portals and
the territories they group into.

Inputs (all optional but the footage):
- footage/NN-slug/chapter.json, master.mp4, stills/, path.json: one finished chapter each. A chapter
  counts once chapter.json and master.mp4 are both there; a folder with only raw footage is skipped
  until it is finished, so a rebuild picks new chapters up as they land.
- scan/builds.json, signs.json, portals.json: from the world scanner.
- pins.json: the server's map pins, sets of {label, detail, x, y, z}.

The catalog is plain data. Nothing here knows any particular world.
"""

import json
import math
import re
from pathlib import Path

from .config import World, slug

STATIC_KINDS = {"room", "exterior", "place", "aerial", "interior", "approach", "orbit", "portal"}


def tc(s: str) -> float:
    h, m, rest = s.split(":")
    return int(h) * 3600 + int(m) * 60 + float(rest)


def read_chapters(footage: Path, side: bool = False) -> list[dict]:
    """The film's chapters (NN-slug folders), or with side, its side trips (side-NN-slug folders): short
    films off the main route, numbered from 101, that give places their clips and stills but are not
    part of the flight through the world."""
    chapters = []
    pat = r"^side-\d+-" if side else r"^\d+-"
    for d in sorted(p for p in footage.iterdir() if p.is_dir() and re.match(pat, p.name)):
        cj, master = d / "chapter.json", d / "master.mp4"
        if not (cj.exists() and master.exists()):
            continue
        c = json.loads(cj.read_text())
        stills = sorted((d / "stills").glob("*.jpg")) if (d / "stills").exists() else []
        segs = []
        for i, s in enumerate(c.get("segments", [])):
            t0, t1 = s["seconds"] if "seconds" in s else (tc(s["in"]), tc(s["out"]))
            still = next((p for p in stills if p.name.startswith(f"{i:02d}-")), None)
            segs.append({
                "i": i, "t0": round(t0, 3), "t1": round(t1, 3), "kind": s.get("kind", ""),
                "place": s.get("place", ""), "at": s.get("at"),
                "dimension": s.get("dimension", "overworld"),
                "still": str(still) if still else None,
            })
        glances = [{"t0": g["seconds"][0], "t1": g["seconds"][1], "label": g.get("looks_at", ""), "at": g.get("at")}
                   for g in c.get("glances", []) if "seconds" in g]
        path = []
        pj = d / "path.json"
        if pj.exists():
            frames = json.loads(pj.read_text())
            # One entry a game tick: the chapter's length says how many a second.
            fps = max(1, round(len(frames) / tc(c["length"]))) if frames else 20
            step = max(1, fps // 2)
            def dim_at(t):
                for s in segs:
                    if s["t0"] <= t < s["t1"]:
                        return 1 if norm_dim(s["dimension"]) == "nether" else 0
                return 1 if segs and norm_dim(segs[-1]["dimension"]) == "nether" else 0
            path = [[round(f[0], 1), round(f[1], 1), round(f[2], 1), round(i / fps, 2), dim_at(i / fps)]
                    for i, f in enumerate(frames) if i % step == 0]
        chapters.append({
            "n": c.get("chapter", int(d.name.split("-")[1]) + 100 if side else int(d.name.split("-")[0])), "folder": d.name,
            "slug": slug(d.name.split("-", 2 if side else 1)[-1]), "side": side,
            "title": c.get("title", d.name), "duration": round(tc(c["length"]), 3), "fps": c.get("fps", 60),
            "resolution": c.get("resolution"), "starts_at": c.get("starts_at"), "ends_at": c.get("ends_at"),
            "segments": segs, "glances": glances, "path": path, "master": str(master),
        })
    t = 0.0
    for c in chapters:
        c["start"] = 0.0 if side else round(t, 3)
        t += c["duration"]
    return chapters


def load_json(p: Path | None, default):
    return json.loads(p.read_text()) if p and p.exists() else default


def overworld_xz(at, dimension):
    """Where a point sits on the overworld map (nether distances are one eighth)."""
    if at is None:
        return None
    x, z = at[0], at[-1]
    if dimension in ("nether", "the_nether"):
        return [x * 8, z * 8]
    return [x, z]


def dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def norm_dim(d: str) -> str:
    return {"the_nether": "nether", "the_end": "end"}.get(d or "overworld", d or "overworld")


def build_territories(chapters, pins, builds, signs, radius=80):
    """Group places into territories.

    Seeds, strongest first: named map pins, then the scanner's player builds (generated villages
    left out), then the places the film stops at. A seed joins a territory when it falls inside the
    territory's build footprint or within `radius` blocks of its anchor; otherwise it starts one.
    """
    terrs = []

    def find(dim, xz):
        for t in terrs:
            if t["dimension"] != dim:
                continue
            b = t.get("footprint")
            if b and b[0] - 16 <= xz[0] <= b[2] + 16 and b[1] - 16 <= xz[1] <= b[3] + 16:
                return t
            r = radius if dim == "overworld" else radius / 2
            if dist(t["anchor"], xz) <= r:
                return t
        return None

    def new(dim, xz, y):
        t = {"dimension": dim, "anchor": xz, "y": y, "pins": [], "builds": [], "segments": [], "signs": [],
             "footprint": None, "names": []}
        terrs.append(t)
        return t

    player_builds = [b for b in builds if "(generated)" not in b.get("suggestedName", "")]
    for b in player_builds:
        xz = [b["center"][0], b["center"][2]]
        t = find("overworld", xz) or new("overworld", xz, b["center"][1])
        t["builds"].append(b)
        fp = [b["min"][0], b["min"][1], b["max"][0], b["max"][1]]
        t["footprint"] = fp if not t["footprint"] else [min(t["footprint"][0], fp[0]), min(t["footprint"][1], fp[1]),
                                                        max(t["footprint"][2], fp[2]), max(t["footprint"][3], fp[3])]
    for p in pins:
        dim = norm_dim(p.get("dimension", "overworld"))
        xz = [p["x"], p["z"]]
        t = find(dim, xz)
        if not t:
            t = new(dim, xz, p.get("y", 64))
        t["pins"].append(p)
        t["names"].insert(len(t["pins"]) - 1, p["label"])
    for c in chapters:
        for s in c["segments"]:
            if not s["at"]:
                continue
            dim = norm_dim(s["dimension"])
            xz = [s["at"][0], s["at"][2]]
            t = find(dim, xz)
            if not t and s["kind"] in STATIC_KINDS:
                t = new(dim, xz, s["at"][1])
            if t:
                t["segments"].append({"chapter": c["n"], "i": s["i"]})
                s["territory"] = id(t)
                if s["place"]:
                    t["names"].append(s["place"])
    for g in signs:
        dim = norm_dim(g.get("dimension", "overworld"))
        t = find(dim, [g["x"], g["z"]])
        if t:
            t["signs"].append(g)
    # Keep territories something is known about: a pin, a player build, or a stop in the film.
    seg_len = {(c["n"], s["i"]): s["t1"] - s["t0"] for c in chapters for s in c["segments"]}
    terrs = [t for t in terrs if t["pins"] or t["builds"] or len(t["segments"]) >= 2
             or any(seg_len[(s["chapter"], s["i"])] >= 12 for s in t["segments"])]

    # A stretch the film passes that has no pin or build of its own belongs to the named
    # territory beside it, when there is one close by.
    named = [t for t in terrs if t["pins"] or t["builds"]]
    keep = []
    for t in terrs:
        if t in named:
            keep.append(t)
            continue
        near = min((n for n in named if n["dimension"] == t["dimension"]),
                   key=lambda n: dist(n["anchor"], t["anchor"]), default=None)
        if near and dist(near["anchor"], t["anchor"]) <= 4 * radius:
            near["segments"] += t["segments"]
            near["signs"] += t["signs"]
            near["names"] += t["names"]
            for c in chapters:
                for s in c["segments"]:
                    if s.get("territory") == id(t):
                        s["territory"] = id(near)
        else:
            keep.append(t)
    terrs = keep
    for t in terrs:
        t["segments"].sort(key=lambda r: (r["chapter"], r["i"]))

    def first_seen(t):
        if t["segments"]:
            s = t["segments"][0]
            return (0, s["chapter"], s["i"])
        return (1, 0, 0)

    terrs.sort(key=first_seen)
    used, out = set(), []
    by_obj = {}
    for t in terrs:
        base = t["names"][0] if t["names"] else (t["builds"][0]["suggestedName"] if t["builds"] else "place")
        base = re.sub(r"^the\s+", "", base.split(":")[0], flags=re.I)
        tid = slug(base)
        n = 2
        while tid in used:
            tid = f"{slug(base)}-{n}"
            n += 1
        used.add(tid)
        by_obj[id(t)] = tid
        xs = [p["x"] for p in t["pins"]] + [t["anchor"][0]]
        zs = [p["z"] for p in t["pins"]] + [t["anchor"][1]]
        fp = t["footprint"] or [min(xs) - 24, min(zs) - 24, max(xs) + 24, max(zs) + 24]
        names = list(dict.fromkeys(t["names"]))
        out.append({
            "id": tid, "dimension": t["dimension"], "anchor": [t["anchor"][0], t["y"], t["anchor"][1]],
            "map_xz": overworld_xz([t["anchor"][0], t["anchor"][1]], t["dimension"]),
            "footprint": fp, "names": names,
            "pins": [{"label": p["label"], "detail": p.get("detail", ""), "at": [p["x"], p.get("y", 64), p["z"]]} for p in t["pins"]],
            "builds": [{"rank": b["rank"], "name": b.get("suggestedName"), "center": b["center"], "blocks": b.get("playerBlocks"),
                        "top": b.get("topBlocks", [])[:8]} for b in t["builds"]],
            "signs": [{"lines": g.get("lines", []), "at": [g["x"], g["y"], g["z"]], "kind": g.get("kind", "sign")} for g in t["signs"]],
            "segments": t["segments"],
        })
    for c in chapters:
        for s in c["segments"]:
            if "territory" in s:
                s["territory"] = by_obj.get(s["territory"])
    return out


def shape_places(territories: list, chapters: list, signs: list, rules: dict) -> list:
    """A world's own say over its places (world.json "places"), after the automatic grouping:

      "add":    [{"name", "at": [x, y, z], "dimension", "radius"}]  a place of its own around a point: the
                film's stops within radius (default 40) move to it from wherever they were.
      "merge":  {"<id>": {"name": "...", "from": ["<id>", ...]}}  places folded into one, which keeps its
                id or, when it is new, takes the first's footprint and a new name.
      "claim":  {"<id>": [chapter or side-trip numbers]}  every stop of those films goes to that place.
      "rename": {"<id>": "Name"}  the name the place is known by.
      "drop":   ["<id>"]  places that are not places: their stops go back to the film alone.
    """
    if not rules:
        return territories
    by = {t["id"]: t for t in territories}
    seg_owner = {}
    for t in territories:
        for r in t["segments"]:
            seg_owner[(r["chapter"], r["i"])] = t["id"]

    def set_owner(key, tid):
        old = seg_owner.get(key)
        if old and old in by:
            by[old]["segments"] = [r for r in by[old]["segments"] if (r["chapter"], r["i"]) != key]
        seg_owner[key] = tid
        if tid:
            by[tid]["segments"].append({"chapter": key[0], "i": key[1]})

    for a in rules.get("add", []):
        dim = norm_dim(a.get("dimension", "overworld"))
        x, y, z = a["at"]
        tid = slug(re.sub(r"^the\s+", "", a["name"], flags=re.I))
        rad = a.get("radius", 40)
        t = {"id": tid, "dimension": dim, "anchor": [x, y, z], "map_xz": overworld_xz([x, z], dim),
             "footprint": [x - rad, z - rad, x + rad, z + rad], "names": [a["name"]],
             "pins": [{"label": a["name"], "detail": a.get("detail", ""), "at": [x, y, z]}], "builds": [],
             "signs": [{"lines": g.get("lines", []), "at": [g["x"], g["y"], g["z"]], "kind": g.get("kind", "sign")}
                       for g in signs if norm_dim(g.get("dimension", "overworld")) == dim and dist([g["x"], g["z"]], [x, z]) <= rad],
             "segments": []}
        territories.append(t)
        by[tid] = t
        for c in chapters:
            for sg in c["segments"]:
                if sg["at"] and norm_dim(sg["dimension"]) == dim and dist([sg["at"][0], sg["at"][2]], [x, z]) <= rad:
                    set_owner((c["n"], sg["i"]), tid)

    for tid, m in (rules.get("merge") or {}).items():
        srcs = [by[i] for i in m.get("from", []) if i in by and i != tid]
        if tid not in by:
            if not srcs:
                continue
            first = srcs.pop(0)
            t = dict(first, id=tid, segments=list(first["segments"]))
            territories[territories.index(first)] = t
            by.pop(first["id"]); by[tid] = t
            for r in t["segments"]:
                seg_owner[(r["chapter"], r["i"])] = tid
        t = by[tid]
        for o in srcs:
            for k in ("pins", "builds", "signs", "names"):
                t[k] = t[k] + o[k]
            for r in list(o["segments"]):
                set_owner((r["chapter"], r["i"]), tid)
            if o["dimension"] == t["dimension"]:
                fp, of = t["footprint"], o["footprint"]
                t["footprint"] = [min(fp[0], of[0]), min(fp[1], of[1]), max(fp[2], of[2]), max(fp[3], of[3])]
            territories.remove(o)
            by.pop(o["id"])
        if m.get("name"):
            t["names"] = [m["name"]] + [n for n in t["names"] if n != m["name"]]

    for tid, ns in (rules.get("claim") or {}).items():
        if tid in by:
            for c in chapters:
                if c["n"] in ns:
                    for sg in c["segments"]:
                        set_owner((c["n"], sg["i"]), tid)

    for tid, name in (rules.get("rename") or {}).items():
        if tid in by:
            by[tid]["names"] = [name] + [n for n in by[tid]["names"] if n != name]
            by[tid]["name"] = name

    for tid in rules.get("drop", []):
        if tid in by:
            for r in list(by[tid]["segments"]):
                set_owner((r["chapter"], r["i"]), None)
            territories.remove(by.pop(tid))

    for c in chapters:
        for sg in c["segments"]:
            key = (c["n"], sg["i"])
            if key in seg_owner:
                sg["territory"] = seg_owner[key]
                if not seg_owner[key]:
                    sg.pop("territory")
    for t in territories:
        t["segments"] = sorted({(r["chapter"], r["i"]): r for r in t["segments"]}.values(), key=lambda r: (r["chapter"], r["i"]))
        t["names"] = list(dict.fromkeys(t["names"]))
    territories.sort(key=lambda t: (0, t["segments"][0]["chapter"], t["segments"][0]["i"]) if t["segments"] else (1, 0, 0))
    return territories


def respell(v, swaps: dict):
    """Every string inside v, with each old name in swaps replaced by its new one."""
    if isinstance(v, str):
        for old, new in swaps.items():
            v = re.sub(rf"\b{re.escape(old)}\b", new, v)
        return v
    if isinstance(v, list):
        return [respell(x, swaps) for x in v]
    if isinstance(v, dict):
        return {k: respell(x, swaps) for k, x in v.items()}
    return v


def ingest(world: World) -> dict:
    chapters = read_chapters(world.footage)
    sides = read_chapters(world.footage, side=True)
    pin_sets = load_json(world.pins, [])
    places = next((s["pins"] for s in pin_sets if s.get("id") == "places"), [])
    sign_pins = next((s["pins"] for s in pin_sets if s.get("id") == "signs"), [])
    scan = world.scan
    builds = load_json(scan / "builds.json" if scan else None, [])
    signs = load_json(scan / "signs.json" if scan else None, [])
    portals_raw = load_json(scan / "portals.json" if scan else None, [])
    # A name the family has changed since a sign was written ("names": {"Old": "New"}) reads the new way
    # everywhere the site shows it, and in what Claude is told, so the words follow.
    swaps = world.get("names") or {}
    if swaps:
        chapters, sides, signs, sign_pins, places, builds = (respell(x, swaps) for x in (chapters, sides, signs, sign_pins, places, builds))
    territories = build_territories(chapters + sides, places, builds, signs)
    territories = shape_places(territories, chapters + sides, signs, world.get("places") or {})

    # Portals: one point per portal (the scanner lists every portal block).
    portals = []
    for p in portals_raw:
        dim = norm_dim(p.get("dim", "overworld"))
        if not any(q["dimension"] == dim and abs(q["at"][0] - p["x"]) <= 3 and abs(q["at"][2] - p["z"]) <= 3 for q in portals):
            portals.append({"dimension": dim, "at": [p["x"], p["y"], p["z"]], "kind": p.get("kind", "")})

    xs, zs = [], []
    for t in territories:
        if t["map_xz"]:
            xs.append(t["map_xz"][0]); zs.append(t["map_xz"][1])
    for c in chapters:
        for f in c["path"]:
            m = 8 if f[4] else 1
            xs.append(f[0] * m); zs.append(f[2] * m)
    bounds = {"minX": min(xs) - 200, "maxX": max(xs) + 200, "minZ": min(zs) - 200, "maxZ": max(zs) + 200} if xs else None

    return {
        "world": {"id": world.id, "title": world.title, "domain": world.get("domain"), "tagline": world.get("tagline", "")},
        "chapters": chapters,
        "sides": sides,
        "film": {"duration": round(sum(c["duration"] for c in chapters), 3)},
        "territories": territories,
        "signs": [{"lines": g.get("lines", []), "at": [g["x"], g["y"], g["z"]], "dimension": norm_dim(g.get("dimension")),
                   "kind": g.get("kind", "sign")} for g in signs] or
                 [{"lines": p.get("detail", p["label"]).split("\n"), "at": [p["x"], p.get("y", 64), p["z"]], "dimension": "overworld", "kind": "sign"} for p in sign_pins],
        "portals": portals,
        "bounds": bounds,
    }
