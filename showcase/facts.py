"""Fun facts: big numbers for the world and for each place, counted from the scanner's block dumps, its
rail lines and the film's own route.

Inputs (world.json):
  "scan": a folder with rail-lines.json and dumps/ (block dumps: {"origin", "size", "palette",
          "blocks"}, a dump named nether* or carrying "dim": "the_nether" is the nether's; dumps may
          overlap: every block is counted once)

Counted:
  - rails: blocks of rail in lines that carry a powered rail (generated mineshafts never do), so
    the number is the builders' track, not the caves'
  - the ice highway: the distance the film rides over ice in the nether
  - chests, torches and glass, in the world and inside each place's footprint
  - the distance the film covers, in blocks (the nether's counted as traveled there)

The result is cached in <work>/facts.json against the inputs' sizes and times.
"""

import json
import math
import re
from pathlib import Path

import numpy as np

from .config import World

KINDS = {
    "chests": re.compile(r"^(chest|trapped_chest|barrel)$"),
    "torches": re.compile(r"^(torch|wall_torch|soul_torch|soul_wall_torch|redstone_torch|redstone_wall_torch|lantern|soul_lantern)$"),
    "glass": re.compile(r"(^|_)glass(_pane)?$"),
    "ice": re.compile(r"^(ice|packed_ice|blue_ice)$"),
}


def _load_dump(path: Path):
    """origin, size, palette (short names) and blocks as a numpy array, without a Python list of millions."""
    raw = path.read_text()
    head = {}
    for key in ("origin", "size"):
        m = re.search(rf'"{key}"\s*:\s*\[([^\]]*)\]', raw)
        head[key] = [int(v) for v in m.group(1).split(",")]
    at = raw.index("[", raw.index('"palette"'))
    pal = [p.split("[")[0].replace("minecraft:", "") for p in json.JSONDecoder().raw_decode(raw, at)[0]]
    m = re.search(r'"dim"\s*:\s*"([^"]+)"', raw[:2000] + raw[-2000:])
    dim = m.group(1) if m else ("the_nether" if path.name.startswith("nether") else "overworld")
    a = raw.index("[", raw.index('"blocks"')) + 1
    b = raw.index("]", a)
    blocks = np.fromstring(raw[a:b], dtype=np.int32, sep=",") if b > a else np.zeros(0, np.int32)
    del raw
    return head["origin"], head["size"], pal, blocks, dim


def _dumps(scan: Path):
    d = scan / "dumps"
    return sorted(p for p in d.rglob("*.json")) if d.exists() else []


def _positions(scan: Path):
    """{(dim, kind): set of (x, y, z)} over every dump, each block once."""
    found = {}
    for p in _dumps(scan):
        try:
            o, sz, pal, blocks, dim = _load_dump(p)
        except Exception:
            continue
        for kind, rx in KINDS.items():
            ids = [i for i, n in enumerate(pal) if rx.search(n)]
            if not ids:
                continue
            idx = np.nonzero(np.isin(blocks, ids))[0]
            if not len(idx):
                continue
            X = idx % sz[0] + o[0]
            Z = (idx // sz[0]) % sz[2] + o[2]
            Y = idx // (sz[0] * sz[2]) + o[1]
            found.setdefault((dim, kind), set()).update(zip(X.tolist(), Y.tolist(), Z.tolist()))
    return found


def _rails(scan: Path) -> int:
    p = scan / "rail-lines.json"
    if not p.exists():
        return 0
    return sum(l.get("n", 0) for l in json.loads(p.read_text()) if l.get("powered", 0) > 0)


def _film(cat: dict, ice: set):
    total = nether = on_ice = 0.0
    for c in cat["chapters"]:
        pts = c.get("path") or []
        for a, b in zip(pts, pts[1:]):
            d = math.dist(a[:3], b[:3])
            if d > 64:  # a cut or a portal, not travel
                continue
            total += d
            if b[4]:
                nether += d
                x, y, z = (math.floor(v) for v in b[:3])
                if any((x, yy, z) in ice for yy in range(y - 3, y + 1)):
                    on_ice += d
    return total, nether, on_ice


def facts(world: World, cat: dict) -> dict:
    scan = world.scan
    if not scan:
        return {}
    inputs = [scan / "rail-lines.json", *_dumps(scan)]
    stamp = [[str(p), p.stat().st_size, int(p.stat().st_mtime)] for p in inputs if p.exists()]
    stamp.append(["chapters", [c["n"] for c in cat["chapters"]]])
    stamp.append(["places", [[t["id"], t["footprint"]] for t in cat["territories"]]])
    cache = world.work / "facts.json"
    if cache.exists():
        old = json.loads(cache.read_text())
        if old.get("stamp") == stamp:
            return old["facts"]
    pos = _positions(scan)
    over = lambda k: pos.get(("overworld", k), set())  # noqa: E731
    allk = lambda k: set().union(*(v for (d, kk), v in pos.items() if kk == k)) if any(kk == k for (_, kk) in pos) else set()  # noqa: E731
    total, nether, on_ice = _film(cat, pos.get(("the_nether", "ice"), set()))
    world_facts = [
        {"key": "rails", "value": _rails(scan), "unit": "blocks of track", "label": "Rails laid by hand"},
        {"key": "ice", "value": round(on_ice), "unit": "blocks", "label": "Ice highway ridden in the nether"},
        {"key": "chests", "value": len(allk("chests")), "unit": "", "label": "Chests"},
        {"key": "torches", "value": len(allk("torches")), "unit": "", "label": "Torches and lanterns"},
        {"key": "glass", "value": len(allk("glass")), "unit": "blocks", "label": "Glass"},
        {"key": "film", "value": round(total), "unit": "blocks", "label": "Distance the film travels"},
    ]
    world_facts = [f for f in world_facts if f["value"]]
    places = {}
    for t in cat["territories"]:
        x0, z0, x1, z1 = t["footprint"]
        dim = "the_nether" if t.get("dimension") == "nether" else "overworld"
        row = []
        for k, label in (("chests", "Chests"), ("torches", "Torches"), ("glass", "Glass blocks")):
            n = sum(1 for (x, y, z) in pos.get((dim, k), ()) if x0 <= x <= x1 and z0 <= z <= z1)
            if n:
                row.append({"key": k, "value": n, "label": label})
        if row:
            places[t["id"]] = row
    out = {"world": world_facts, "places": places, "film_nether_blocks": round(nether)}
    cache.write_text(json.dumps({"stamp": stamp, "facts": out}, indent=1))
    return out
