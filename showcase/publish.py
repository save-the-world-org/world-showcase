"""Put the large files where the server can fetch them, and write the list it fetches from.

The store is a GitHub release named `media` on the world's site repository: public, durable, free,
and a keepsake in its own right (every film, reel and the map are downloadable from it). Assets are
named by content (<name>-<first 10 of sha256>.<ext>), so a changed file is a new asset and an unchanged
one is never uploaded twice. The map goes up as its snapshot tar, in parts under GitHub's 2 GB limit.

media.json, written into the site repository, lists every file with its URL and SHA-256; the server
builds it in and keeps its volume in step. Assets that neither this list nor the one before it name
are deleted, so the release holds the live site and the one before it.
"""

import hashlib
import json
import os
import subprocess
from pathlib import Path

from .config import World

PART = 1_900_000_000
RELEASE = "media"
LIMIT = 990  # GitHub takes at most 1000 assets a release; the rest spill into media-2, media-3, ...


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 22), b""):
            h.update(chunk)
    return h.hexdigest()


def gh(*args, check=True, capture=True):
    env = {k: v for k, v in os.environ.items() if k != "GITHUB_TOKEN"}
    return subprocess.run(["gh", *args], check=check, capture_output=capture, text=True, env=env)


def cached_sha(p: Path, cache: dict) -> str:
    key = f"{p}:{p.stat().st_size}:{int(p.stat().st_mtime)}"
    if key not in cache:
        cache[key] = sha256(p)
    return cache[key]


def publish(world: World, dry_run=False):
    repo = world.get("site_repo")  # owner/name
    repo_dir = world._path("repo")
    if not repo or not repo_dir:
        raise SystemExit("publish: world.json needs site_repo (owner/name) and repo (its local clone)")
    media = world.work / "media"
    shas_file = world.work / "cache" / "sha256.json"
    shas_file.parent.mkdir(parents=True, exist_ok=True)
    shas = json.loads(shas_file.read_text()) if shas_file.exists() else {}

    uploads, files = [], []
    for p in sorted(media.rglob("*")):
        if not p.is_file() or p.suffix not in (".mp4", ".jpg", ".m4a", ".mjpeg", ".pdf", ".png") or ".part" in p.name or "-parts" in str(p.parent):
            continue
        rel = p.relative_to(media).as_posix()
        s = cached_sha(p, shas)
        asset = f"{rel.replace('/', '-').rsplit('.', 1)[0]}-{s[:10]}{p.suffix}"
        files.append({"path": f"media/{rel}", "asset": asset, "sha256": s, "size": p.stat().st_size})
        uploads.append((p, asset))

    archives = []
    snap = world.map_snapshot
    if snap and snap.exists():
        s = cached_sha(snap, shas)
        parts_dir = world.work / "cache" / "map-parts"
        parts_dir.mkdir(parents=True, exist_ok=True)
        size, names = snap.stat().st_size, []
        for k in range(0, (size + PART - 1) // PART):
            name = f"map-{s[:10]}.tar.{k + 1}"
            names.append(name)
            dst = parts_dir / name
            if not dst.exists():
                with open(snap, "rb") as f, open(dst, "wb") as out:
                    f.seek(k * PART)
                    left = min(PART, size - k * PART)
                    while left:
                        b = f.read(min(1 << 22, left))
                        out.write(b)
                        left -= len(b)
            uploads.append((dst, name))
        archives.append({"path": "map", "parts": names, "sha256": s, "size": size, "strip": 1})
    shas_file.write_text(json.dumps(shas))

    if dry_run:
        for p, a in uploads:
            print(f"  would upload {a}")
        return
    if gh("release", "view", RELEASE, "--repo", repo, check=False).returncode != 0:
        gh("release", "create", RELEASE, "--repo", repo, "--title", "Media",
           "--notes", "The site's films, reels and map, fetched by its server. Named by content; see media.json.")
    # Every media release (media, media-2, ...) and the assets each holds.
    tags = [RELEASE]
    while gh("release", "view", f"{RELEASE}-{len(tags) + 1}", "--repo", repo, check=False).returncode == 0:
        tags.append(f"{RELEASE}-{len(tags) + 1}")
    held = {t: {a["name"] for a in json.loads(gh("release", "view", t, "--repo", repo, "--json", "assets").stdout)["assets"]}
            for t in tags}
    where = {a: t for t in tags for a in held[t]}
    todo = [(p, a) for p, a in uploads if a not in where]

    def room():
        for t in tags:
            if len(held[t]) < LIMIT:
                return t
        t = f"{RELEASE}-{len(tags) + 1}"
        gh("release", "create", t, "--repo", repo, "--title", f"Media {len(tags) + 1}",
           "--notes", f"More of the site's media, past the {LIMIT} assets {RELEASE} holds. Named by content; see media.json.")
        tags.append(t)
        held[t] = set()
        return t

    for k, (p, a) in enumerate(todo):
        t = room()
        print(f"  uploading {a} to {t} ({p.stat().st_size / 1e6:.0f} MB, {k + 1} of {len(todo)})", flush=True)
        tmp = p.with_name(a) if p.name != a else p
        if tmp != p:
            if tmp.exists():
                tmp.unlink()
            os.link(p, tmp)
        try:
            gh("release", "upload", t, str(tmp), "--repo", repo, capture=False)
        finally:
            if tmp != p:
                tmp.unlink()
        held[t].add(a)
        where[a] = t

    url = lambda a: f"https://github.com/{repo}/releases/download/{where[a]}/{a}"
    files = [{"path": f["path"], "url": url(f["asset"]), "sha256": f["sha256"], "size": f["size"]} for f in files]
    archives = [a | {"parts": [url(n) for n in a["parts"]]} for a in archives]
    manifest = repo_dir / "media.json"
    previous = json.loads(manifest.read_text()) if manifest.exists() else {"files": [], "archives": []}
    new = {"files": files, "archives": archives}
    manifest.write_text(json.dumps(new, indent=1))
    keep = {u.rsplit("/", 1)[1] for m in (previous, new) for u in
            [f["url"] for f in m["files"]] + [p for a in m["archives"] for p in a["parts"]]}
    for t in tags:
        for a in sorted(held[t] - keep):
            print(f"  deleting old asset {a} from {t}")
            gh("release", "delete-asset", t, a, "--repo", repo, "--yes")
    print(f"publish: {len(files)} files and {len(archives)} archive(s) listed in {manifest}; {len(todo)} uploaded")
