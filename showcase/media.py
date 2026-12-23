"""Video and pictures for the site, from the chapters' masters.

Every video is H.264 in MP4, yuv420p, tv range, BT.709, with the index at the front (faststart), so
it plays in QuickTime and every browser. Each comes in 1080p and 720p.

- film/NN-{1080,720}.mp4   each chapter, for normal speed and for a territory's clip
- film/NN-<edition>-*      a chapter filmed again at another time of day, aligned to the master
- film/x4-*, film/x16-*    the whole film sped up, with frames blended into motion blur
- hero-*, highlights-*     the reels the hero module cuts from the chapters' beats
- img/                     stills and posters, resized for the web

Heavy work waits while a take is being filmed (the world's busy_if_running process pattern), runs
under nice 19, and goes through a binary named ffmpeg. Each output records what it was made from, so a
rerun redoes only what changed.
"""

import hashlib
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from .config import World

VT_1080 = ["-c:v", "libx264", "-preset", "medium", "-crf", "20", "-maxrate", "16M", "-bufsize", "32M",
           "-profile:v", "high", "-threads", "6"]
VT_720 = ["-c:v", "libx264", "-preset", "medium", "-crf", "22", "-maxrate", "6M", "-bufsize", "12M",
          "-profile:v", "high", "-threads", "6"]
X264_1080 = ["-c:v", "libx264", "-preset", "slow", "-crf", "18", "-profile:v", "high", "-tune", "film"]
X264_720 = ["-c:v", "libx264", "-preset", "slow", "-crf", "21", "-profile:v", "high", "-tune", "film"]
TAGS = ["-pix_fmt", "yuv420p", "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709",
        "-color_trc", "bt709", "-movflags", "+faststart", "-an"]
OUT_FMT = "setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv,format=yuv420p"


def ffmpeg_bin():
    """An executable called ffmpeg: the take script pauses every process by that name during takes."""
    return os.environ.get("SHOWCASE_FFMPEG", "ffmpeg")


class Runner:
    def __init__(self, world: World, dry_run=False, progress=None):
        self.world = world
        self.dry_run = dry_run
        self.progress = progress or (lambda *a, **k: None)
        self.busy = world.get("busy_if_running")
        self.busy_file = world._path("busy_if_file") if world.get("busy_if_file") else None

    def busy_now(self) -> bool:
        if self.busy_file and self.busy_file.exists():
            return True
        return bool(self.busy) and subprocess.run(["pgrep", "-f", self.busy], capture_output=True).returncode == 0

    def wait_for_quiet(self, settle=45):
        """Wait until no take is being filmed, and has not been for `settle` seconds."""
        said, quiet_since = False, None
        while True:
            if self.busy_now():
                quiet_since = None
                if not said:
                    print("  waiting: a take is being filmed", flush=True)
                    said = True
            else:
                quiet_since = quiet_since or time.time()
                if time.time() - quiet_since >= settle:
                    return
            time.sleep(5)

    def run(self, out: Path, args: list, inputs: list[Path], recipe: str) -> bool:
        """Make `out` unless it exists from the same inputs and recipe."""
        stamp = out.with_suffix(out.suffix + ".json")
        sig = {"recipe": hashlib.sha256(recipe.encode()).hexdigest()[:16],
               "inputs": [[str(p), p.stat().st_size, int(p.stat().st_mtime)] for p in inputs]}
        if out.exists() and stamp.exists() and json.loads(stamp.read_text()) == sig:
            return False
        if self.dry_run:
            print(f"  would make {out.name}")
            return False
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(out.stem + ".part" + out.suffix)
        self.wait_for_quiet()
        cmd = ["nice", "-n", "19", ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y"] + args + [str(tmp)]
        t = time.time()
        print(f"  making {out.relative_to(out.parents[1])}", flush=True)
        # A take that starts mid-encode pauses it (SIGSTOP) until the take is over.
        proc = subprocess.Popen(cmd)
        paused = False
        while proc.poll() is None:
            busy = self.busy_now()
            if busy and not paused:
                proc.send_signal(signal.SIGSTOP)
                paused = True
            elif not busy and paused:
                proc.send_signal(signal.SIGCONT)
                paused = False
            time.sleep(1)
        r = proc
        if r.returncode != 0:
            tmp.unlink(missing_ok=True)
            raise RuntimeError(f"ffmpeg failed making {out.name}")
        tmp.replace(out)
        stamp.write_text(json.dumps(sig))
        print(f"    done in {time.time() - t:.0f} s, {out.stat().st_size / 1e6:.0f} MB", flush=True)
        return True


def scale(w, h, fps):
    return f"scale={w}:{h}:flags=lanczos:out_color_matrix=bt709:out_range=tv,fps={fps},setsar=1"


def chapter_renditions(r: Runner, cat: dict, out: Path):
    for c in cat["chapters"] + cat.get("sides", []):
        src = Path(c["master"])
        nn = f"{c['n']:02d}"
        dec = ["-hwaccel", "videotoolbox", "-i", str(src)]
        r.run(out / "film" / f"{nn}-1080.mp4", dec + ["-vf", scale(1920, 1080, 60) + "," + OUT_FMT] + VT_1080 + TAGS + ["-g", "120"],
              [src], "1080v3")
        r.run(out / "film" / f"{nn}-720.mp4", dec + ["-vf", scale(1280, 720, 30) + "," + OUT_FMT] + VT_720 + TAGS + ["-g", "60"],
              [src], "720v3")


def speed_versions(r: Runner, cat: dict, out: Path):
    """The whole film at 4x and 16x: frames picked and blended so motion streaks the way speed should."""
    parts = [out / "film" / f"{c['n']:02d}-1080.mp4" for c in cat["chapters"]]
    if not parts or not all(p.exists() for p in parts):
        return
    lst = out / "film" / "concat.txt"
    lst.write_text("".join(f"file '{p.name}'\n" for p in parts))
    for factor, blend in ((4, 4), (16, 8)):
        vf = (f"tmix=frames={blend}:weights='{' '.join(['1'] * blend)}',"
              f"select='not(mod(n\\,{factor}))',setpts=N/(60*TB),fps=60")
        r.run(out / "film" / f"x{factor}-1080.mp4",
              ["-f", "concat", "-safe", "0", "-i", str(lst), "-vf", vf + "," + OUT_FMT] + VT_1080 + TAGS + ["-g", "120"],
              parts, f"speed{factor}v1")
        r.run(out / "film" / f"x{factor}-720.mp4",
              ["-i", str(out / "film" / f"x{factor}-1080.mp4"), "-vf", scale(1280, 720, 30) + "," + OUT_FMT] + VT_720 + TAGS,
              [out / "film" / f"x{factor}-1080.mp4"], f"speed{factor}-720v1")


def pictures(world: World, cat: dict, img: Path):
    """Stills for the web: 1280 and 480 wide JPEGs, named by chapter and shot."""
    from PIL import Image
    img.mkdir(parents=True, exist_ok=True)
    for c in cat["chapters"] + cat.get("sides", []):
        for s in c["segments"]:
            if not s["still"]:
                continue
            base = f"{c['n']:02d}-{s['i']:02d}"
            for w, q in ((1280, 80), (480, 74)):
                dst = img / f"{base}-{w}.jpg"
                if dst.exists() and dst.stat().st_mtime >= Path(s["still"]).stat().st_mtime:
                    continue
                im = Image.open(s["still"]).convert("RGB")
                im.thumbnail((w, w))
                im.save(dst, "JPEG", quality=q, optimize=True, progressive=True)


MIN_SHOTS = 8  # a place with fewer stills than this gets more, cut from its stretch of film


def extra_stills(world: World, cat: dict, img: Path):
    """More stills for thin places: frames spread over the film's stretches at the place, between the
    shots it already has, written as img/NN-xTTTTT-{1280,480}.jpg and listed in img/extra.json."""
    import subprocess
    from PIL import Image
    by_n = {c["n"]: c for c in cat["chapters"] + cat.get("sides", [])}
    listing = {}
    for t in cat["territories"]:
        segs = [(r["chapter"], by_n[r["chapter"]]["segments"][r["i"]]) for r in t["segments"] if r["chapter"] in by_n]
        have = sum(1 for _, sg in segs if sg.get("still"))
        least = world.get("min_shots", MIN_SHOTS)
        if not segs or have >= least:
            continue
        spans = [(n, sg["t0"], sg["t1"]) for n, sg in segs if sg["t1"] - sg["t0"] > 0.5]
        total = sum(b - a for _, a, b in spans)
        if total <= 0:
            continue
        want = least - have
        step = total / (want + 1)
        times, acc, k = [], 0.0, 1
        for n, a, b in spans:
            while k <= want and acc + (b - a) >= k * step:
                times.append((n, round(a + k * step - acc, 1)))
                k += 1
            acc += b - a
        rows = []
        for n, tt in times:
            base = f"{n:02d}-x{int(tt * 10):05d}"
            big = img / f"{base}-1280.jpg"
            if not big.exists():
                tmp = img / f"{base}-full.jpg"
                subprocess.run(["nice", "-n", "19", "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", str(tt),
                                "-i", by_n[n]["master"], "-frames:v", "1", "-q:v", "2", str(tmp)], check=False)
                if not tmp.exists():
                    continue
                im = Image.open(tmp).convert("RGB")
                for w, q in ((1280, 80), (480, 74)):
                    c = im.copy()
                    c.thumbnail((w, w))
                    c.save(img / f"{base}-{w}.jpg", "JPEG", quality=q, optimize=True, progressive=True)
                tmp.unlink()
            rows.append({"chapter": n, "t": tt, "img": f"img/{base}"})
        if rows:
            listing[t["id"]] = rows
    (img / "extra.json").write_text(json.dumps(listing, indent=1))


WALLPAPER_EVERY = 1.0  # seconds between full-resolution frames


def wallpapers(r: Runner, cat: dict, out: Path):
    """Each chapter's frames at full resolution, one a second, as one file of JPEGs end to end, with
    an index of where each starts: the site cuts one out with a single ranged request. The masters
    are already cropped of the HUD rows and black bars, the same crop as the stills."""
    for c in cat["chapters"]:
        src = Path(c["master"])
        nn = f"{c['n']:02d}"
        pack = out / "film" / f"{nn}-frames.mjpeg"
        made = r.run(pack, ["-hwaccel", "videotoolbox", "-i", str(src), "-vf", f"fps=1/{WALLPAPER_EVERY},format=yuvj420p",
                            "-c:v", "mjpeg", "-q:v", "2", "-f", "mjpeg"], [src], "frames-v1")
        index = pack.with_name(f"{nn}-frames-index.json")
        if pack.exists() and (made or not index.exists()):
            data = pack.read_bytes()
            starts, i = [], data.find(b"\xff\xd8\xff")
            while i >= 0:
                starts.append(i)
                i = data.find(b"\xff\xd8\xff", i + 3)
            spans = [[a, b - a] for a, b in zip(starts, starts[1:] + [len(data)])]
            index.write_text(json.dumps({"every": WALLPAPER_EVERY, "index": spans}))


def media(world: World, cat: dict, dry_run=False, only=None, progress=None):
    out = world.work / "media"
    r = Runner(world, dry_run=dry_run, progress=progress)
    want = lambda name: not only or any(name.startswith(o) for o in only)
    if want("img"):
        pictures(world, cat, world.work / "img")
        extra_stills(world, cat, world.work / "img")
    if want("film"):
        chapter_renditions(r, cat, out)
    if want("editions"):
        from .route import edition_renditions
        edition_renditions(world, r, cat, out)
    if want("hero"):
        from .hero import reels
        reels(world, cat, r, out)
    if want("speed"):
        speed_versions(r, cat, out)
    if want("wallpaper"):
        wallpapers(r, cat, out)
