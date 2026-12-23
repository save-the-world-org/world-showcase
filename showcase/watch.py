"""The worker: takes showcase jobs from the world server's admin and runs them.

The admin (the world server's Showcase section) is where a person asks for a build or a publish and
watches it. The work runs here, where the footage, ffmpeg and the Claude key are:

  build    fetch the map snapshot and pins from the admin, then catalog, words, media, map, site,
           upload the media and open a pull request on the site repository with the new site
  publish  merge that pull request; Infrared builds and releases the site

Run it with: python -m showcase watch <world.json>   (it polls every minute; Ctrl-C stops it)
"""

import json
import os
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

from .config import World
from .report import USER_AGENT
from .publish import gh


def _admin(world: World, rep, method: str, path: str, body=None, raw=False):
    a = world.get("admin") or {}
    tok = rep._token()
    if not (a.get("url") and tok):
        raise SystemExit("watch: world.json needs admin.url and admin.token_file")
    req = urllib.request.Request(a["url"].rstrip("/") + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else (b"" if method == "POST" else None),
                                 headers={"Authorization": f"Bearer {tok}", "Accept": "application/json",
                                          "Content-Type": "application/json", "User-Agent": USER_AGENT})
    resp = urllib.request.urlopen(req, timeout=60 if not raw else 3600)
    if raw:
        return resp
    if resp.status == 204:
        return None
    return json.loads(resp.read() or b"null")


def fetch_inputs(world: World, rep):
    """The map snapshot and the pins, straight from the server, when the world asks for that."""
    if not world.get("map_from_admin"):
        return
    snap = world.map_snapshot
    tmp = snap.with_suffix(".part")
    rep.progress(0, "Taking the map from the server")
    with _admin(world, rep, "GET", "/admin/showcase/map.tar", raw=True) as r, open(tmp, "wb") as out:
        while chunk := r.read(1 << 22):
            out.write(chunk)
    tmp.replace(snap)
    pins = _admin(world, rep, "GET", "/admin/showcase/pins.json")
    if pins and world.pins:
        world.pins.write_text(json.dumps(pins))


def git(repo: Path, *args, check=True):
    return subprocess.run(["git", "-C", str(repo), *args], check=check, capture_output=True, text=True)


def open_pr(world: World) -> str:
    """Commit the rebuilt site on a branch of the site repository and open a pull request."""
    repo, name = world._path("repo"), world.get("site_repo")
    branch = "showcase/build-" + time.strftime("%Y%m%d-%H%M")
    git(repo, "fetch", "-q", "origin")
    git(repo, "checkout", "-q", "-B", branch, "origin/main")
    git(repo, "add", "--", "site", "media.json", "main.go", "main_test.go", "go.mod", "world.json")
    if not git(repo, "status", "--porcelain", "--", "site", "media.json", "main.go", "go.mod").stdout.strip():
        return ""
    git(repo, "commit", "-q", "-m", "feat: rebuild the showcase site")
    git(repo, "push", "-q", "-u", "origin", branch)
    r = gh("pr", "create", "--repo", name, "--head", branch, "--title", "feat: rebuild the showcase site",
           "--body", "The world showcase factory rebuilt the site from the latest footage, scan and map. Publish it from the admin's Showcase section, or merge here.")
    return r.stdout.strip().splitlines()[-1]


def merge_pr(world: World) -> str:
    name = world.get("site_repo")
    prs = json.loads(gh("pr", "list", "--repo", name, "--state", "open", "--json", "number,headRefName,url").stdout)
    prs = [p for p in prs if p["headRefName"].startswith("showcase/build-")]
    if not prs:
        raise RuntimeError("no built site waiting to publish")
    p = sorted(prs, key=lambda p: p["number"])[-1]
    gh("pr", "merge", str(p["number"]), "--repo", name, "--rebase", "--delete-branch")
    return p["url"]


def watch(world: World, build, rep, every=60):
    print("watch: waiting for jobs from the admin")
    while True:
        try:
            job = _admin(world, rep, "POST", "/admin/showcase/next")
        except (urllib.error.URLError, TimeoutError) as e:
            print(f"watch: admin not reachable ({type(e).__name__}); trying again")
            job = None
        if not job:
            time.sleep(every)
            continue
        rep.state.update(job=job["id"], state="running", steps=[], result={})
        os.environ["SHOWCASE_JOB"] = job["id"]
        try:
            if job["kind"] == "build":
                rep.step("inputs", "Taking the map and pins from the server")
                fetch_inputs(world, rep)
                build()
                rep.step("review", "Opening the pull request with the new site")
                pr = open_pr(world)
                rep.done({"pr": pr} if pr else None)
            elif job["kind"] == "publish":
                rep.step("publish", "Merging the new site; Infrared releases it")
                pr = merge_pr(world)
                rep.done({"pr": pr})
            else:
                rep.fail(f"unknown job kind {job['kind']}")
        except Exception as e:
            rep.fail(str(e))
        rep.state.update(state="running", step="", percent=0)
