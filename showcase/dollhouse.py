"""Dollhouses: each house of the world as a small voxel model, roof cut away in the browser, with the
film's route drawn through it.

A territory gets a dollhouse when it has a player build and a block dump covers it. Its box is the
build's footprint, at most `dollhouse.half` blocks (default 48) each way from the territory's anchor,
from a little below the anchor to the top of what stands there. Its blocks are greedy-meshed (faces
of one color merged into rectangles), so a house is a few thousand quads, and stored as gzipped
16-bit quads; colors come from a small table by block name.

world.json:
  "dumps": "<folder of block dumps>"   # the scanner's dumps: {origin, size, palette, blocks}
  "dollhouse": {"half": 48, "below": 12, "above": 48, "places": ["<id>", ...]}

"places" names places with no player build (a pin alone) that should still get one.

A dump's dimension is its own "dimension" field, else its folder's name (the_nether, the_end), else
a file name starting nether or end, else the overworld.

Output: <work>/dollhouse/index.json and <id>.vox.gz, which the site stage copies into data/.
"""

import gzip
import json
import re
import struct
from pathlib import Path

import numpy as np

from .config import World

# Kinds: 0 empty, 1 solid, 2 glass (see-through), 3 water.
EMPTY_WORDS = ("torch", "door", "rail", "sign", "button", "pressure_plate", "lever", "carpet", "banner", "redstone_wire",
               "tripwire", "vine", "ladder", "flower_pot", "candle", "skull", "head", "lantern", "chain", "scaffolding",
               "cobweb", "string", "item_frame", "painting", "end_rod", "lightning_rod", "repeater", "comparator",
               "structure_void", "barrier", "snow", "moss_carpet", "lily_pad", "sapling", "mushroom", "sugar_cane",
               "bamboo", "wheat", "carrots", "potatoes", "beetroots", "sweet_berry", "kelp", "seagrass", "coral_fan",
               "sea_pickle", "fire", "cocoa", "frogspawn", "glow_lichen", "sculk_vein", "pointed_dripstone", "hanging_roots",
               "spore_blossom", "big_dripleaf", "small_dripleaf", "azalea", "cave_vines", "twisting_vines", "weeping_vines",
               "nether_sprouts", "crimson_roots", "warped_roots", "pink_petals", "leaf_litter", "bush", "firefly")
EMPTY_EXACT = {"grass", "short_grass", "tall_grass", "fern", "large_fern", "dead_bush", "poppy", "dandelion", "allium",
               "azure_bluet", "oxeye_daisy", "cornflower", "lily_of_the_valley", "rose_bush", "peony", "lilac", "sunflower",
               "blue_orchid", "wither_rose", "torchflower", "pitcher_plant", "red_tulip", "orange_tulip", "white_tulip",
               "pink_tulip", "water_cauldron", "bubble_column", "light", "air", "cave_air", "void_air"}
GLASS_WORDS = ("glass", "ice", "honey_block", "slime_block")
WATER = {"water"}

# (word, color): the first word found in a block's name gives its color.
COLORS = [
    ("white_", 0xE9ECEC), ("light_gray_", 0x9D9D97), ("gray_", 0x474F52), ("black_", 0x1D1D21), ("brown_", 0x835432),
    ("red_", 0xB02E26), ("orange_", 0xF9801D), ("yellow_", 0xFED83D), ("lime_", 0x80C71F), ("green_", 0x5E7C16),
    ("cyan_", 0x169C9C), ("light_blue_", 0x3AB3DA), ("blue_", 0x3C44AA), ("purple_", 0x8932B8), ("magenta_", 0xC74EBD),
    ("pink_", 0xF38BAA),
    ("dark_oak", 0x4A3220), ("spruce", 0x6B4F2E), ("birch", 0xC8B77A), ("jungle", 0xA0734D), ("acacia", 0xAD5D32),
    ("mangrove", 0x763731), ("cherry", 0xE5B8B0), ("bamboo", 0xC2AF52), ("crimson", 0x6A344B), ("warped", 0x2B6963),
    ("oak", 0xA2834F),
    ("leaves", 0x4C7A2A), ("grass_block", 0x6A9A3C), ("moss", 0x5A7A2E), ("dirt", 0x86603F), ("mud", 0x3C3837),
    ("podzol", 0x5B3F1F), ("farmland", 0x6F4A2B), ("path", 0x947A41),
    ("sandstone", 0xD8CB97), ("red_sand", 0xBE6621), ("sand", 0xDBCFA3), ("gravel", 0x837E7B), ("clay", 0xA0A6B3),
    ("deepslate", 0x505053), ("cobblestone", 0x7F7F7F), ("mossy", 0x6E7A5C), ("stone_brick", 0x7A7A7A),
    ("smooth_stone", 0x9E9E9E), ("andesite", 0x888888), ("diorite", 0xBCBCBC), ("granite", 0x95675A),
    ("calcite", 0xDFE0DC), ("tuff", 0x6C6D66), ("basalt", 0x4F4F55), ("blackstone", 0x2B2629), ("obsidian", 0x15101E),
    ("netherrack", 0x6F3535), ("nether_brick", 0x2C1519), ("quartz", 0xEBE5DE), ("end_stone", 0xDDDFA5),
    ("purpur", 0xA97CA9), ("prismarine", 0x5DA59A), ("brick", 0x965C4A), ("terracotta", 0x985E43),
    ("concrete", 0x9A9A9A), ("wool", 0xDDDDDD), ("glowstone", 0xF7D07A), ("sea_lantern", 0xD6E6DD),
    ("shroomlight", 0xF09A4A), ("lava", 0xD86A1C), ("magma", 0x8E3F1A), ("pumpkin", 0xC67719), ("melon", 0x73A32A),
    ("hay", 0xB59A2A), ("bookshelf", 0x7A5A3A), ("crafting", 0x8B5E35), ("furnace", 0x6F6F6F), ("chest", 0xA0702E),
    ("barrel", 0x7C5A33), ("bed", 0xB02E26), ("door", 0x8D6B40), ("fence", 0x8D6B40), ("iron", 0xD8D8D8),
    ("gold", 0xF5DA2A), ("diamond", 0x62DBD5), ("emerald", 0x2ACB57), ("lapis", 0x264D9E), ("redstone", 0xA4190B),
    ("copper", 0xC0694E), ("amethyst", 0x8A64C4), ("coal", 0x2E2E2E), ("ore", 0x7F7F7F), ("glass", 0xC6E4F0),
    ("ice", 0x9CC0F5), ("water", 0x3F76E4), ("snow", 0xF4FCFC), ("cactus", 0x5A8A2E), ("log", 0x6B5030),
    ("wood", 0x6B5030), ("planks", 0xA2834F), ("stone", 0x7D7D7D),
]

AXES = ((1, 2), (0, 2), (0, 1))  # the two in-face axes for a face across x, y and z


FULL_ENDINGS = ("_block", "_planks", "_log", "_wood", "_leaves", "_mosaic", "_stem", "_bricks", "_hyphae")


def kind_of(name: str) -> int:
    n = name.split("[")[0].replace("minecraft:", "")
    if n in WATER:
        return 3
    if n in EMPTY_EXACT:
        return 0
    if any(w in n for w in EMPTY_WORDS) and not n.endswith(FULL_ENDINGS) and "glass" not in n and n != "sea_lantern":
        return 0
    if any(w in n for w in GLASS_WORDS) and n not in ("packed_ice", "blue_ice"):
        return 2
    return 1


def color_of(name: str) -> int:
    n = name.split("[")[0].replace("minecraft:", "")
    for w, c in COLORS:
        if w in n:
            return c
    h = sum(n.encode()) * 2654435761 & 0xFFFFFF
    g = 0x60 + (h & 0x3F)
    return g << 16 | g << 8 | g


def _dimension(p: Path, d: dict) -> str:
    if d.get("dimension"):
        return d["dimension"].replace("minecraft:", "")
    for part in p.parts[::-1]:
        if part in ("the_nether", "the_end", "overworld"):
            return part
    if p.name.startswith("nether"):
        return "the_nether"
    if p.name.startswith("end"):
        return "the_end"
    return "overworld"


class Dumps:
    """The headers of every dump, loaded in full only when a box needs one."""

    def __init__(self, folder: Path):
        self.items = []
        for p in sorted(folder.rglob("*.json")):
            try:
                text = p.read_text()
            except OSError:
                continue
            o = re.search(r'"origin"\s*:\s*\[([-\d,\s]+)\]', text)
            sz = re.search(r'"size"\s*:\s*\[([\d,\s]+)\]', text)
            if not (o and sz and '"blocks"' in text):
                continue
            dim = re.search(r'"dimension"\s*:\s*"([^"]+)"', text)
            self.items.append({"path": p, "origin": [int(x) for x in o.group(1).split(",")],
                               "size": [int(x) for x in sz.group(1).split(",")],
                               "dim": _dimension(p, {"dimension": dim.group(1)} if dim else {})})
        self._cache = {}

    def best(self, dim, lo, hi):
        """The dump covering most of the box [lo, hi) in that dimension, and the box clipped to it."""
        best, area = None, 0
        for it in self.items:
            if it["dim"] != dim:
                continue
            o, s = it["origin"], it["size"]
            a, b = np.maximum(lo, o), np.minimum(hi, np.add(o, s))
            if np.any(b <= a):
                continue
            v = int(np.prod(b - a))
            if v > area:
                best, area = (it, a, b), v
        return best

    def load(self, it):
        p = it["path"]
        if p not in self._cache:
            d = json.loads(p.read_text())
            o, s = d["origin"], d["size"]
            arr = np.asarray(d["blocks"], dtype=np.int32).reshape(s[1], s[2], s[0])  # [y][z][x]
            self._cache = {p: (o, arr, d["palette"])}
        return self._cache[p]


def greedy(kind: np.ndarray, color: np.ndarray):
    """Quads [dir, layer, u, v, w, h, color] for faces of solid (1), glass (2) and water (3) blocks.

    kind and color are [x][y][z]. A face shows where a block meets one of a kind that does not hide
    it: solid faces show against anything not solid, glass against empty or water, water against empty.
    """
    out = {1: [], 2: [], 3: []}
    shape = kind.shape
    for axis in range(3):
        ua, va = AXES[axis]
        k = np.moveaxis(kind, (axis, ua, va), (0, 1, 2))
        c = np.moveaxis(color, (axis, ua, va), (0, 1, 2))
        n = shape[axis]
        pad = np.zeros((1,) + k.shape[1:], dtype=k.dtype)
        for sign, d in ((1, axis * 2), (-1, axis * 2 + 1)):
            nb = np.concatenate([k[1:], pad]) if sign > 0 else np.concatenate([pad, k[:-1]])
            show = ((k == 1) & (nb != 1)) | ((k == 2) & ((nb == 0) | (nb == 3))) | ((k == 3) & (nb == 0))
            key = np.where(show, k.astype(np.int64) << 24 | c, -1)
            for layer in range(n):
                sl = key[layer]
                if not (sl >= 0).any():
                    continue
                done = np.zeros(sl.shape, dtype=bool)
                U, V = sl.shape
                for u in range(U):
                    row = sl[u]
                    v = 0
                    while v < V:
                        val = row[v]
                        if val < 0 or done[u, v]:
                            v += 1
                            continue
                        w = 1
                        while v + w < V and row[v + w] == val and not done[u, v + w]:
                            w += 1
                        hgt = 1
                        while u + hgt < U and np.all(sl[u + hgt, v:v + w] == val) and not done[u + hgt, v:v + w].any():
                            hgt += 1
                        done[u:u + hgt, v:v + w] = True
                        out[int(val >> 24)].append((d, layer, u, v, hgt, w, int(val & 0xFFFFFF)))
                        v += w
    return out


def route_in(world: World, cat: dict, chapters, lo, hi, step=4):
    """The film's route inside the box, per chapter: [[x, y, z, t], ...] relative to the box, t in
    seconds of the chapter's film, from the chapter's per-tick path.json when there is one."""
    by_n = {c["n"]: c for c in cat["chapters"]}
    routes = []
    for n in chapters:
        c = by_n.get(n)
        if not c:
            continue
        p = world.footage / c["folder"] / "path.json"
        if p.exists():
            ticks = json.loads(p.read_text())
            pts = [(q[0], q[1], q[2], i / 20) for i, q in enumerate(ticks)][::step]
        else:
            pts = [(q[0], q[1], q[2], q[3]) for q in c["path"]]
        inside = [(x, y, z, t) for x, y, z, t in pts
                  if lo[0] - 2 <= x <= hi[0] + 2 and lo[2] - 2 <= z <= hi[2] + 2 and lo[1] - 2 <= y <= hi[1] + 6]
        if len(inside) >= 2:
            routes.append({"chapter": n, "pts": [[round(x - lo[0], 2), round(y - lo[1], 2), round(z - lo[2], 2), round(t, 2)]
                                                for x, y, z, t in inside]})
    return routes


def build(world: World, cat: dict):
    folder = world._path("dumps")
    out = world.work / "dollhouse"
    if not folder or not folder.exists():
        print("dollhouse: world.json names no dumps folder; none made")
        return {}
    cfg = world.get("dollhouse") or {}
    half, below, above = cfg.get("half", 48), cfg.get("below", 12), cfg.get("above", 48)
    dumps = Dumps(folder)
    out.mkdir(parents=True, exist_ok=True)
    index = {}
    also = set(cfg.get("places", []))  # places with no player build that should get one when a dump covers them
    for t in cat["territories"]:
        if not t.get("builds") and t["id"] not in also:
            continue
        ax, ay, az = t["anchor"]
        fx0, fz0, fx1, fz1 = t["footprint"]
        lo = np.array([max(fx0, ax - half), ay - below, max(fz0, az - half)])
        hi = np.array([min(fx1, ax + half) + 1, ay + above, min(fz1, az + half) + 1])
        pick = dumps.best(t["dimension"], lo, hi)
        if not pick:
            continue
        it, lo0, hi0 = pick
        # The dump must hold most of the box's ground plan, or the house is not in it.
        if (hi0[0] - lo0[0]) * (hi0[2] - lo0[2]) < 0.5 * (hi[0] - lo[0]) * (hi[2] - lo[2]):
            continue
        lo, hi = lo0, hi0
        o, arr, pal = dumps.load(it)
        kinds = np.array([kind_of(p) for p in pal], dtype=np.int8)
        colors = np.array([color_of(p) for p in pal], dtype=np.int64)
        sub = arr[lo[1] - o[1]:hi[1] - o[1], lo[2] - o[2]:hi[2] - o[2], lo[0] - o[0]:hi[0] - o[0]]
        sub = np.transpose(sub, (2, 0, 1))  # [x][y][z]
        kind, color = kinds[sub], colors[sub]
        # Drop empty layers at the top, so the box ends at the roof.
        filled = np.where((kind != 0).any(axis=(0, 2)))[0]
        if not len(filled):
            continue
        top = int(filled.max()) + 1
        # Something must stand above the ground, or this box is open water or bare land.
        if int((kind[:, max(0, ay - int(lo[1]) - 3):] == 1).sum()) < 200:
            continue
        kind, color = kind[:, :top], color[:, :top]
        hi = np.array([hi[0], lo[1] + top, hi[2]])
        quads = greedy(kind, color)
        if sum(len(q) for q in quads.values()) == 0:
            continue
        palette = sorted({q[6] for g in quads.values() for q in g})
        pidx = {c: i for i, c in enumerate(palette)}
        buf = bytearray()
        counts = []
        for g in (1, 2, 3):
            counts.append(len(quads[g]))
            for d, layer, u, v, hh, ww, c in quads[g]:
                buf += struct.pack("<7H", d, layer, u, v, hh, ww, pidx[c])
        name = f"{t['id']}.vox.gz"
        (out / name).write_bytes(gzip.compress(bytes(buf), 9, mtime=0))
        chapters = sorted({s["chapter"] for s in t["segments"]})
        routes = route_in(world, cat, chapters, lo, hi)
        # The cut starts just above the camera's usual eye height inside (the ceiling of the floor it
        # walks), else two thirds up.
        ys = [p[1] for r in routes for p in r["pts"]]
        cut = min(int(top), int(round(float(np.median(ys)) + 1.5))) if ys else int(top * 0.66)
        index[t["id"]] = {"file": f"data/dollhouse/{name}", "origin": [int(x) for x in lo], "size": [int(x) for x in hi - lo],
                          "colors": [f"#{c:06x}" for c in palette], "counts": counts, "cut": cut, "routes": routes,
                          "bytes": (out / name).stat().st_size}
        print(f"dollhouse: {t['id']} {list(map(int, hi - lo))} {sum(counts)} quads, {index[t['id']]['bytes'] // 1024} KB")
    for p in out.glob("*.vox.gz"):
        if p.name.removesuffix(".vox.gz") not in index:
            p.unlink()
    (out / "index.json").write_text(json.dumps(index, separators=(",", ":")))
    return index
