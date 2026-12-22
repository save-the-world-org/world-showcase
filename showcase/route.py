"""The camera's route through each chapter, for maps that follow the film, and the chapters' editions.

Route: each finished chapter's path.json (one [x, y, z, yaw, pitch] per game tick, from the chapter's
start) is cut to a few points a second and written to the site's data/route.json, so a map can move a
dot with the film and seek the film to where a visitor clicks. Nether stretches carry a flag; the site
draws them on the overworld map at x8 and z8.

Editions: a chapter filmed again along the same path at another time of day keeps its take in
<chapter folder>/<edition>/raw.mov with offset.json beside it ({"offset_seconds": s}: the chapter's
first tick is at s in the take), and optionally crop.txt (an ffmpeg crop filter) and edition.json
({"label": "Evening"}). world.json may say the same: "editions": {"19/sunset": {"label": "Evening",
"crop": "crop=..."}}. The label defaults to the folder's name. Without a crop, the edition takes the
crop the master was cut with, found by matching the master's frame inside the day take; failing
that, the picture inside the take's black bars, cut to the master's size. Each edition is encoded to the
master's length from that tick, so a player can cross between editions at the same moment. An
edition joins only once its day chapter is finished (in the catalog).
"""

import json
import re
import subprocess
from pathlib import Path

from .config import World

RATE = 4  # route points a second


def _nether_at(segments):
    def at(t):
        for s in segments:
            if s["t0"] <= t < s["t1"]:
                return 1 if "nether" in (s.get("dimension") or "") else 0
        return 1 if segments and "nether" in (segments[-1].get("dimension") or "") else 0
    return at


def route_data(world: World, cat: dict) -> dict:
    chapters = {}
    for c in cat["chapters"]:
        pj = world.footage / c.get("folder", "") / "path.json"
        if not c.get("folder") or not pj.exists():
            continue
        frames = json.loads(pj.read_text())
        if not frames:
            continue
        # path.json holds one entry a game tick; the chapter's length says how many ticks a second.
        tps = max(1, round(len(frames) / c["duration"])) if c.get("duration") else 20
        step = max(1, round(tps / RATE))
        nether = _nether_at(c["segments"])
        pts = []
        for i in range(0, len(frames), step):
            f = frames[i]
            pts.append([round(f[0], 1), round(f[2], 1), nether(i / tps)])
        chapters[str(c["n"])] = {"rate": tps / step, "pts": pts}
    return {"rate": RATE, "chapters": chapters}


# ---- editions -------------------------------------------------------------------------------

def edition_conf(world: World, n: int, folder: Path | None, name: str | None = None) -> dict:
    """An edition's settings: edition.json beside its take, then world.json's "editions"."""
    name = name or folder.name
    conf = {}
    if folder is not None and (folder / "edition.json").exists():
        conf.update(json.loads((folder / "edition.json").read_text()))
    over = (world.get("editions") or {})
    for key in (f"{n}/{name}", f"{n:02d}/{name}"):
        conf.update(over.get(key) or {})
    conf.setdefault("label", name.replace("-", " ").title())
    return conf


def find_editions(world: World, cat: dict) -> list[dict]:
    """Every edition take with its offset: [{chapter, name, raw, offset, crop}]."""
    out = []
    for c in cat["chapters"]:
        d = world.footage / c.get("folder", "")
        if not c.get("folder") or not d.is_dir():
            continue
        for e in sorted(p for p in d.iterdir() if p.is_dir() and re.match(r"^[a-z][a-z0-9-]*$", p.name)):
            raw, off = e / "raw.mov", e / "offset.json"
            if e.name == "stills" or not (raw.exists() and off.exists()):
                continue
            conf = edition_conf(world, c["n"], e)
            crop = (e / "crop.txt").read_text().strip() if (e / "crop.txt").exists() else conf.get("crop")
            out.append({"chapter": c, "name": e.name, "raw": raw, "offset_file": off,
                        "offset": float(json.loads(off.read_text())["offset_seconds"]), "crop": crop})
    return out


def _detect_crop(raw: Path, at: float, res) -> str:
    """The picture inside the take's black bars, cut to the master's size (or aspect) at its center."""
    r = subprocess.run(["nice", "-n", "19", "ffmpeg", "-hide_banner", "-ss", f"{at:.2f}", "-t", "2", "-i", str(raw),
                        "-vf", "cropdetect=limit=24:round=2:reset=0", "-f", "null", "-"],
                       capture_output=True, text=True)
    found = re.findall(r"crop=(\d+):(\d+):(\d+):(\d+)", r.stderr)
    if not found:
        return ""
    w, h, x, y = map(int, found[-1])
    if res and w >= res[0] and h >= res[1]:
        return f"crop={res[0]}:{res[1]}:{x + (w - res[0]) // 2}:{y + (h - res[1]) // 2}"
    aspect = res[0] / res[1] if res else None
    if aspect:
        if w / h > aspect:
            nw = int(h * aspect) // 2 * 2
            x += (w - nw) // 2
            w = nw
        else:
            nh = int(w / aspect) // 2 * 2
            y += (h - nh) // 2
            h = nh
    return f"crop={w}:{h}:{x}:{y}"


def _gray(src: Path, at: float, crop: str = "") -> "np.ndarray":
    import numpy as np
    vf = (crop + "," if crop else "") + "format=gray"
    r = subprocess.run(["nice", "-n", "19", "ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{at:.3f}", "-i", str(src),
                        "-frames:v", "1", "-vf", vf, "-f", "rawvideo", "-"], capture_output=True)
    w, h = map(int, subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                                    "-of", "csv=p=0", str(src)], capture_output=True, text=True).stdout.strip().split(",")[:2])
    a = np.frombuffer(r.stdout, np.uint8)
    return a.reshape(-1, w)[:h].astype(np.float32) if a.size >= w * h else None


def _master_crop(world: World, c: dict) -> str:
    """Where the master sits in the day take: its frame found in the take's frame at the same moment.
    The edition is filmed in the same window, so it takes the same crop."""
    import numpy as np
    d = world.footage / c.get("folder", "")
    master, raw = d / "master.mp4", d / "raw.mov"
    m = re.search(r"([\d.]+)\s*s", (json.loads((d / "chapter.json").read_text()).get("files") or {}).get("raw", "")) \
        if (d / "chapter.json").exists() else None
    if not (master.exists() and raw.exists() and m):
        return ""
    at = 0.25   # the camera holds still at a chapter's first tick, so a frame or two of timing does not matter
    a, b = _gray(master, at), _gray(raw, float(m.group(1)) + at)
    if a is None or b is None or a.shape[0] > b.shape[0] or a.shape[1] > b.shape[1]:
        return ""
    k = 4
    sa, sb = a[::k, ::k], b[::k, ::k]
    best, by, bx = None, 0, 0
    for y in range(0, sb.shape[0] - sa.shape[0] + 1):
        for x in range(0, sb.shape[1] - sa.shape[1] + 1):
            e = np.abs(sb[y:y + sa.shape[0], x:x + sa.shape[1]] - sa).mean()
            if best is None or e < best:
                best, by, bx = e, y, x
    best = None
    for y in range(max(0, by * k - 2 * k), min(b.shape[0] - a.shape[0], by * k + 2 * k) + 1):
        for x in range(max(0, bx * k - 2 * k), min(b.shape[1] - a.shape[1], bx * k + 2 * k) + 1):
            e = np.abs(b[y:y + a.shape[0]:2, x:x + a.shape[1]:2] - a[::2, ::2]).mean()
            if best is None or e < best:
                best, fy, fx = e, y, x
    return f"crop={a.shape[1]}:{a.shape[0]}:{fx}:{fy}" if best is not None and best < 12 else ""


def edition_renditions(world: World, r, cat: dict, out: Path):
    from .media import OUT_FMT, TAGS, VT_1080, VT_720, scale
    for e in find_editions(world, cat):
        c = e["chapter"]
        nn = f"{c['n']:02d}"
        res = c.get("resolution")
        crop = e["crop"]
        if not crop:
            stamp = out / "film" / f"{nn}-{e['name']}.crop"
            if stamp.exists() and stamp.stat().st_mtime >= e["raw"].stat().st_mtime:
                crop = stamp.read_text().strip()
            else:
                r.wait_for_quiet()
                crop = _master_crop(world, c) or _detect_crop(e["raw"], e["offset"] + min(5.0, c["duration"] / 2), res)
                stamp.parent.mkdir(parents=True, exist_ok=True)
                stamp.write_text(crop)
        pre = (crop + ",") if crop else ""
        src = ["-ss", f"{e['offset']:.3f}", "-t", f"{c['duration']:.3f}", "-i", str(e["raw"])]
        inputs = [e["raw"], e["offset_file"]]
        r.run(out / "film" / f"{nn}-{e['name']}-1080.mp4",
              src + ["-vf", pre + scale(1920, 1080, 60) + "," + OUT_FMT] + VT_1080 + TAGS + ["-g", "120"],
              inputs, f"edition1080v1 {crop}")
        r.run(out / "film" / f"{nn}-{e['name']}-720.mp4",
              src + ["-vf", pre + scale(1280, 720, 30) + "," + OUT_FMT] + VT_720 + TAGS + ["-g", "60"],
              inputs, f"edition720v1 {crop}")


def editions_for(world: World, media: Path, c: dict) -> dict:
    """The editions encoded for a chapter: {name: {"1080": ..., "720": ..., "label": ...}}."""
    n = c["n"]
    nn = f"{n:02d}"
    found = {}
    for p in sorted((media / "film").glob(f"{nn}-*-1080.mp4")):
        name = p.name[len(nn) + 1:-len("-1080.mp4")]
        if not re.match(r"^[a-z][a-z0-9-]*$", name):
            continue
        r = {q: f"media/film/{nn}-{name}-{q}.mp4" for q in ("1080", "720") if (media / "film" / f"{nn}-{name}-{q}.mp4").exists()}
        if r:
            folder = world.footage / c.get("folder", "") / name
            found[name] = r | {"label": edition_conf(world, n, folder if folder.is_dir() else None, name)["label"]}
    return found
