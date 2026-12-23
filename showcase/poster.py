"""The world poster: the whole rendered map, lit as relief, with the film's route and every place pinned
and named, print-ready at 300 dpi as PDF and PNG, in the site's colors and type.

Drawn from BlueMap's low-resolution tiles at one block a pixel (the same tiles as the atlas). Sizes
are SIZES; a preview JPEG goes beside them for the site.
"""

import json
import math
from pathlib import Path

from .config import World

SIZES = [("24x36", "24 by 36 inches", 24, 36), ("18x24", "18 by 24 inches", 18, 24)]
DPI = 300
BG = (12, 10, 9)
TEXT = (245, 239, 230)
MUTED = (179, 170, 160)
GOLD = (242, 180, 90)
NETHER = (208, 88, 60)
FONTS = Path(__file__).resolve().parent.parent / "web" / "fonts"


def _font(name, size, weight=None):
    from PIL import ImageFont
    f = ImageFont.truetype(str(FONTS / name), size)
    if weight:
        try:
            f.set_variation_by_name(weight)
        except Exception:
            pass
    return f


def relief(mapdir: Path, bounds: dict | None = None, margin: int = 1500):
    """The rendered map at one block a pixel, hillshaded, uncharted ground in the background color:
    (RGB uint8 array, x0, z0)."""
    import numpy as np
    from PIL import Image

    tiles = mapdir / "maps" / "world" / "tiles" / "1"
    tile = 500
    from .worldmap import lowres_tiles
    have = [(x, z, p) for (x, z), p in lowres_tiles(tiles).items()]
    if bounds:  # the world's places and route, with room around them, not every tile ever drawn
        have = [(x, z, p) for x, z, p in have
                if (x + 1) * tile > bounds["minX"] - margin and x * tile < bounds["maxX"] + margin
                and (z + 1) * tile > bounds["minZ"] - margin and z * tile < bounds["maxZ"] + margin]
    if not have:
        return None
    tx0, tx1 = min(t[0] for t in have), max(t[0] for t in have) + 1
    tz0, tz1 = min(t[1] for t in have), max(t[1] for t in have) + 1
    W, H = (tx1 - tx0) * tile, (tz1 - tz0) * tile
    color = np.zeros((H, W, 3), np.uint8)
    color[:] = BG
    height = np.full((H, W), np.nan, np.float32)
    for tx, tz, p in have:
        im = np.asarray(Image.open(p).convert("RGBA"))
        top, meta = im[:tile, :tile], im[tile + 1:tile + 1 + tile, :tile].astype(np.int32)
        a = top[..., 3:4].astype(np.float32) / 255.0
        rgb = top[..., :3] * a + np.array([16, 40, 92], np.float32) * (1 - a)
        hgt = (meta[..., 1] * 256 + meta[..., 2]).astype(np.float32)
        hgt = np.where(hgt > 32767, hgt - 65536, hgt)
        empty = top[..., 3] == 0
        y, x = (tz - tz0) * tile, (tx - tx0) * tile
        region = color[y:y + tile, x:x + tile]
        region[~empty] = rgb[~empty].astype(np.uint8)
        height[y:y + tile, x:x + tile] = np.where(empty, np.nan, hgt)
    known = ~np.isnan(height)
    h = np.nan_to_num(height, nan=62.0)
    gy, gx = np.gradient(h)
    del h
    az, alt = np.radians(315), np.radians(45)
    slope = np.arctan(np.hypot(gx, gy) * 1.2)
    aspect = np.arctan2(-gx, gy)
    del gx, gy
    shade = np.sin(alt) * np.cos(slope) + np.cos(alt) * np.sin(slope) * np.cos(az - aspect)
    del slope, aspect
    shade = np.clip(0.6 + 0.55 * shade, 0.38, 1.22).astype(np.float32)
    for y in range(0, H, 1000):  # in bands, to keep memory down
        c = color[y:y + 1000].astype(np.float32)
        k = known[y:y + 1000]
        c[k] *= shade[y:y + 1000][k][:, None]
        color[y:y + 1000] = np.clip(c, 0, 255).astype(np.uint8)
    # Trim to what was drawn.
    rows, cols = np.nonzero(known.any(axis=1))[0], np.nonzero(known.any(axis=0))[0]
    r0, r1, c0, c1 = rows[0], rows[-1] + 1, cols[0], cols[-1] + 1
    return color[r0:r1, c0:c1], tx0 * tile + c0, tz0 * tile + r0


def _places(cat: dict):
    out = []
    for t in cat["territories"]:
        x, z = t["map_xz"]
        nether = t.get("dimension") == "nether"
        name = (t.get("story") or {}).get("name") or t["names"][0]
        out.append((x * 8 if nether else x, z * 8 if nether else z, name, nether))
    return out


def _route(cat: dict):
    lines = []
    for c in cat["chapters"]:
        cur, nether = [], None
        for p in c.get("path") or []:
            n = bool(p[4])
            if nether is not None and n != nether and cur:
                lines.append((cur, nether))
                cur = []
            nether = n
            cur.append((p[0] * 8 if n else p[0], p[2] * 8 if n else p[2]))
        if cur:
            lines.append((cur, nether))
    return lines


def draw(world: World, cat: dict, img, x0: int, z0: int, key: str, w_in: float, h_in: float, out: Path):
    from PIL import Image, ImageDraw, ImageFilter

    W, H = int(w_in * DPI), int(h_in * DPI)
    page = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(page)
    m = int(0.9 * DPI)  # margins
    title_h = int(H * 0.13)
    foot_h = int(H * 0.06)
    box = (m, m + title_h, W - m, H - m - foot_h)
    bw, bh = box[2] - box[0], box[3] - box[1]
    mh, mw = img.shape[0], img.shape[1]
    scale = min(bw / mw, bh / mh)
    sw, sh = int(mw * scale), int(mh * scale)
    ox, oy = box[0] + (bw - sw) // 2, box[1] + (bh - sh) // 2
    pic = Image.fromarray(img)
    pic = pic.resize((sw, sh), Image.LANCZOS if scale < 1 else Image.NEAREST)
    page.paste(pic, (ox, oy))
    del pic

    def at(x, z):
        return ox + (x - x0) * scale, oy + (z - z0) * scale

    # The film's route, a soft glow under a fine line.
    glow = Image.new("L", (W, H), 0)
    gd = ImageDraw.Draw(glow)
    lw = max(3, int(DPI * 0.022))
    for pts, nether in _route(cat):
        xy = [at(x, z) for x, z in pts]
        if len(xy) > 1:
            gd.line(xy, fill=255, width=lw * 4)
    glow = glow.filter(ImageFilter.GaussianBlur(lw * 2))
    page.paste(Image.new("RGB", (W, H), GOLD), (0, 0), glow.point(lambda v: int(v * 0.45)))
    d = ImageDraw.Draw(page)
    for pts, nether in _route(cat):
        xy = [at(x, z) for x, z in pts]
        if len(xy) > 1:
            d.line(xy, fill=NETHER if nether else GOLD, width=lw)

    # Places: a pin and a label, placed where it collides with no other.
    fs = int(DPI * 0.24 * (w_in / 24) ** 0.5)
    f_name = _font("Fraunces.ttf", fs, "SemiBold")
    r = int(DPI * 0.05)
    taken = [(at(x, z)[0] - r * 2, at(x, z)[1] - r * 2, at(x, z)[0] + r * 2, at(x, z)[1] + r * 2) for x, z, *_ in _places(cat)]
    places = sorted(_places(cat), key=lambda p: (p[1], p[0]))
    for x, z, name, nether in places:
        px, py = at(x, z)
        if not (box[0] <= px <= box[2] and box[1] <= py <= box[3]):
            continue
        d.ellipse((px - r * 1.8, py - r * 1.8, px + r * 1.8, py + r * 1.8), fill=(0, 0, 0))
        d.ellipse((px - r, py - r, px + r, py + r), fill=NETHER if nether else GOLD, outline=TEXT, width=max(2, r // 3))
        tw = d.textlength(name, font=f_name)
        pad = r * 1.6

        def rect_for(cx, cy, anchor):
            bx0 = cx if anchor[0] == "l" else cx - tw if anchor[0] == "r" else cx - tw / 2
            by0 = cy - fs / 2 if anchor[1] == "m" else cy - fs if anchor[1] == "b" else cy
            return (bx0 - 10, by0 - 10, bx0 + tw + 10, by0 + fs + 10)

        def free(rc):
            return not any(not (rc[2] < o[0] or rc[0] > o[2] or rc[3] < o[1] or rc[1] > o[3]) for o in taken)

        # Beside the pin first; then out in rings, joined to the pin by a fine leader.
        cands = [(px + pad, py, "lm", 0), (px - pad, py, "rm", 0), (px, py - pad, "mb", 0), (px, py + pad, "mt", 0)]
        for ring in range(1, 7):
            dist = pad + ring * fs * 1.25
            for ang in (0, 180, 300, 60, 240, 120, 330, 30, 210, 150, 270, 90):
                ex, ey = px + dist * math.cos(math.radians(ang)), py - dist * math.sin(math.radians(ang))
                anchor = "lm" if math.cos(math.radians(ang)) > 0.3 else "rm" if math.cos(math.radians(ang)) < -0.3 else ("mb" if ey < py else "mt")
                cands.append((ex, ey, anchor, ring))
        cx, cy, anchor, ring = cands[0]
        for c in cands:
            if free(rect_for(*c[:3])):
                cx, cy, anchor, ring = c
                break
        rect = rect_for(cx, cy, anchor)
        taken.append(rect)
        if ring:
            d.line([(px, py), (cx, cy)], fill=TEXT, width=max(2, r // 3))
        d.text((cx, cy), name, font=f_name, fill=TEXT, anchor=anchor, stroke_width=max(3, fs // 9), stroke_fill=BG)

    # Title, line and footer.
    story = cat["world"].get("story") or {}
    title = cat["world"].get("title") or world.title
    f_title = _font("Fraunces.ttf", int(title_h * 0.52), "SemiBold")
    f_line = _font("Fraunces.ttf", int(title_h * 0.14), "Light")
    f_small = _font("Inter.ttf", int(DPI * 0.11), "Medium")
    d.text((W / 2, m + title_h * 0.45), title, font=f_title, fill=TEXT, anchor="ms")
    if story.get("hero_line"):
        d.text((W / 2, m + title_h * 0.78), story["hero_line"], font=f_line, fill=MUTED, anchor="ms")
    fy = H - m - foot_h * 0.35
    legend = "The gold line is the film's route; red runs through the nether, drawn where it leads."
    d.text((m, fy), legend, font=f_small, fill=MUTED, anchor="lm")
    if cat["world"].get("domain"):
        d.text((W - m, fy), cat["world"]["domain"], font=f_small, fill=GOLD, anchor="rm")
    out.mkdir(parents=True, exist_ok=True)
    png, pdf = out / f"poster-{key}.png", out / f"poster-{key}.pdf"
    page.save(png.with_suffix(".part.png"), "PNG", dpi=(DPI, DPI), optimize=False)
    png.with_suffix(".part.png").rename(png)
    page.save(pdf.with_suffix(".part.pdf"), "PDF", resolution=DPI, quality=92)
    pdf.with_suffix(".part.pdf").rename(pdf)
    return page


def posters(world: World, cat: dict, mapdir: Path, rep=None):
    out = world.work / "media" / "poster"
    sig_file = out / "poster.json"
    tiles = mapdir / "maps" / "world" / "tiles" / "1"
    sig = {"v": 4, "tiles": sum(1 for _ in tiles.rglob("*.png")) if tiles.exists() else 0,
           "places": [p[2] for p in _places(cat)], "chapters": [c["n"] for c in cat["chapters"]],
           "title": cat["world"].get("title"), "line": (cat["world"].get("story") or {}).get("hero_line")}
    if sig_file.exists() and json.loads(sig_file.read_text()) == sig and all((out / f"poster-{k}.pdf").exists() for k, *_ in SIZES):
        return
    from .media import Runner
    Runner(world).wait_for_quiet()
    r = relief(mapdir, cat.get("bounds"))
    if r is None:
        return
    img, x0, z0 = r
    first = None
    for key, _, w_in, h_in in SIZES:
        if rep:
            rep.progress(0, f"poster {key}")
        page = draw(world, cat, img, x0, z0, key, w_in, h_in, out)
        if first is None:
            first = page.copy()
            first.thumbnail((900, 1350))
        del page
    first.save(out / "poster-preview.jpg", "JPEG", quality=84, optimize=True, progressive=True)
    sig_file.write_text(json.dumps(sig))
    print(f"poster: {', '.join(k for k, *_ in SIZES)} in {out}")
