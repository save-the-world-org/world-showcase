"""The world's map, kept static: BlueMap's rendered web map unpacked for serving at /map/, and an
atlas for the site's own explorer, drawn from BlueMap's low-resolution tiles.

BlueMap's low-resolution tiles (tiles/1/x<X>/z<Z>.png) are 501 x 1002 PNGs covering 500 x 500
blocks: the top half is the color seen from above, the bottom half the height (green * 256 + blue)
and light (red). The atlas is the color, lit by a hillshade from those heights, at a few blocks a
pixel, with a height image beside it for the explorer's relief.
"""

import json
import shutil
import subprocess
from pathlib import Path

from .config import World

BLOCKS_PER_PX = 4


def lowres_tiles(tiles: Path) -> dict:
    """BlueMap's low-resolution tiles by (x, z): it splits a number of more than one digit into a folder
    a digit (x10 z-12 is x1/0/z-1/2.png), so a plain x<X>/z<Z>.png finds only -9 to 9."""
    out = {}
    if not tiles.exists():
        return out
    for p in tiles.rglob("*.png"):
        parts = list(p.relative_to(tiles).with_suffix("").parts)
        zi = next((i for i, q in enumerate(parts) if q.startswith("z")), None)
        if not parts or not parts[0].startswith("x") or zi is None:
            continue
        try:
            x = int(parts[0][1:] + "".join(parts[1:zi]))
            z = int(parts[zi][1:] + "".join(parts[zi + 1:]))
        except ValueError:
            continue
        out[(x, z)] = p
    return out


def unpack(world: World) -> Path | None:
    dst = world.work / "map"
    snap = world.map_snapshot
    if not snap or not snap.exists():
        return dst if (dst / "index.html").exists() else None
    stamp = dst / ".snapshot"
    sig = f"{snap.stat().st_size}:{int(snap.stat().st_mtime)}"
    if stamp.exists() and stamp.read_text() == sig:
        return dst
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True)
    subprocess.run(["nice", "-n", "19", "tar", "-xf", str(snap), "-C", str(dst), "--strip-components", "1"], check=True)
    stamp.write_text(sig)
    return dst


def atlas(world: World, cat: dict, mapdir: Path):
    import numpy as np
    from PIL import Image

    tiles = mapdir / "maps" / "world" / "tiles" / "1"
    if not tiles.exists():
        return
    b = cat["bounds"]
    tile = 500
    s = BLOCKS_PER_PX
    x0, z0 = int(b["minX"] // tile * tile), int(b["minZ"] // tile * tile)
    x1, z1 = int(-(-b["maxX"] // tile) * tile), int(-(-b["maxZ"] // tile) * tile)
    W, H = (x1 - x0) // s, (z1 - z0) // s
    color = np.zeros((H, W, 3), np.float32)
    color[:] = (14, 22, 38)  # uncharted
    height = np.full((H, W), np.nan, np.float32)
    rendered = []
    have = lowres_tiles(tiles)
    for tx in range(x0 // tile, x1 // tile):
        for tz in range(z0 // tile, z1 // tile):
            p = have.get((tx, tz))
            if p is None:
                continue
            im = np.asarray(Image.open(p).convert("RGBA"), np.float32)
            top, meta = im[:tile, :tile], im[tile + 1:tile + 1 + tile, :tile]
            a = top[..., 3:4] / 255.0
            rgb = top[..., :3] * a + np.array([16, 40, 92], np.float32) * (1 - a)
            hgt = meta[..., 1] * 256 + meta[..., 2]
            hgt = np.where(hgt > 32767, hgt - 65536, hgt)
            empty = (top[..., 3] == 0)
            hgt = np.where(empty, np.nan, hgt)
            # Down to the atlas's scale.
            n = tile // s
            rgb = rgb.reshape(n, s, n, s, 3).mean(axis=(1, 3))
            with np.errstate(all="ignore"):
                hs = np.nanmean(hgt.reshape(n, s, n, s), axis=(1, 3))
            emp = empty.reshape(n, s, n, s).all(axis=(1, 3))
            px, pz = (tx * tile - x0) // s, (tz * tile - z0) // s
            region = color[pz:pz + n, px:px + n]
            region[~emp] = rgb[~emp]
            height[pz:pz + n, px:px + n] = hs
            rendered.append([tx * tile, tz * tile, tx * tile + tile, tz * tile + tile])
    # Hillshade from the northwest, the way relief maps are lit.
    h = np.nan_to_num(height, nan=62.0)
    gy, gx = np.gradient(h)
    gx, gy = gx / s, gy / s
    az, alt = np.radians(315), np.radians(45)
    slope = np.arctan(np.hypot(gx, gy) * 1.6)
    aspect = np.arctan2(-gx, gy)
    shade = np.sin(alt) * np.cos(slope) + np.cos(alt) * np.sin(slope) * np.cos(az - aspect)
    shade = np.clip(0.55 + 0.6 * shade, 0.35, 1.25)[..., None]
    known = ~np.isnan(height)
    out = np.where(known[..., None], color * shade, color)
    out = np.clip(out, 0, 255).astype(np.uint8)
    d = world.work / "atlas"
    d.mkdir(exist_ok=True)
    Image.fromarray(out).save(d / "atlas.jpg", "JPEG", quality=84, optimize=True, progressive=True)
    hmin, hmax = float(np.nanmin(height)) if known.any() else 0, float(np.nanmax(height)) if known.any() else 1
    hn = np.where(known, (np.nan_to_num(height, nan=hmin) - hmin) / max(1, hmax - hmin) * 255, 0).astype(np.uint8)
    Image.fromarray(hn).save(d / "height.png", optimize=True)
    meta = {"img": "atlas/atlas.jpg", "height": "atlas/height.png", "bounds": {"minX": x0, "minZ": z0, "maxX": x1, "maxZ": z1},
            "blocksPerPx": s, "width": W, "heightPx": H, "hmin": hmin, "hmax": hmax, "rendered": rendered}
    (d / "atlas.json").write_text(json.dumps(meta))
    print(f"atlas: {W} x {H} px, {len(rendered)} tiles of map")


def build_map(world: World, cat: dict):
    m = unpack(world)
    if not m:
        print("map: no snapshot; the site goes without the 3D map")
        return
    atlas(world, cat, m)
