"""Progress, written to <work>/status.json and, when the world names its server's admin, reported
there so the admin's Showcase section shows the build as it runs.

world.json:
  "admin": {"url": "https://<server address>", "token_file": "~/path/to/admin-token"}

The token is read from its file into the request header and never printed.
"""

import json
import os
import time
import urllib.request
from pathlib import Path

from .config import World

# The edge in front of the server refuses Python's default user agent.
USER_AGENT = "world-showcase"


class Reporter:
    def __init__(self, world: World):
        self.world = world
        self.file = world.work / "status.json"
        self.state = {"world": world.id, "state": "running", "step": "", "detail": "", "percent": 0,
                      "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "steps": [], "job": os.environ.get("SHOWCASE_JOB", "")}
        self._last = 0.0

    def _token(self):
        a = self.world.get("admin") or {}
        f = a.get("token_file")
        if not f:
            return None
        p = Path(os.path.expanduser(f))
        return p.read_text().strip() if p.exists() else None

    def _send(self, force=False):
        self.state["updated"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        # The admin takes a step of up to 64 characters, a detail of up to 400 and 50 steps.
        self.state["step"] = self.state.get("step", "")[:64]
        self.state["detail"] = self.state.get("detail", "")[:400]
        self.state["steps"] = self.state.get("steps", [])[-50:]
        self.file.write_text(json.dumps(self.state, indent=1))
        now = time.time()
        if not force and now - self._last < 5:
            return
        self._last = now
        a = self.world.get("admin") or {}
        tok = self._token()
        if not (a.get("url") and tok):
            return
        req = urllib.request.Request(a["url"].rstrip("/") + "/admin/showcase/status", method="POST",
                                     data=json.dumps(self.state).encode(),
                                     headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json",
                                              "Accept": "application/json", "User-Agent": USER_AGENT})
        try:
            urllib.request.urlopen(req, timeout=10).read()
        except Exception as e:  # the build goes on without the admin
            print(f"report: admin did not take the status ({type(e).__name__})")

    def step(self, name, detail):
        self.state.update(step=name, detail=detail, percent=0)
        self.state["steps"].append({"step": name, "at": time.strftime("%H:%M:%S")})
        print(f"== {name}: {detail}")
        self._send(force=True)

    def progress(self, percent, detail=None):
        self.state["percent"] = round(percent, 1)
        if detail:
            self.state["detail"] = detail
        self._send()

    def done(self, result=None):
        self.state.update(state="done", percent=100)
        if result:
            self.state["result"] = result
        site = self.world.get("public_url")
        if site:
            self.state.setdefault("result", {})["url"] = site
        self._send(force=True)

    def fail(self, why):
        self.state.update(state="failed", detail=why[:300])
        self._send(force=True)
