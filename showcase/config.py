"""A world's configuration: what goes in, where the work happens, and what comes out.

A world is described by one JSON file (see worlds/example.json). Paths may start with ~ and are
read relative to the file's own directory when they are not absolute.
"""

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", re.sub(r"['\u2019]", "", text.lower())).strip("-")
    return s or "x"


@dataclass
class World:
    path: Path
    raw: dict = field(default_factory=dict)

    @classmethod
    def load(cls, path: str) -> "World":
        p = Path(path).expanduser().resolve()
        return cls(path=p, raw=json.loads(p.read_text()))

    def _path(self, key: str, default: str | None = None) -> Path | None:
        v = self.raw.get(key, default)
        if v is None:
            return None
        p = Path(os.path.expanduser(v))
        return p if p.is_absolute() else (self.path.parent / p).resolve()

    @property
    def id(self) -> str:
        return self.raw["id"]

    @property
    def title(self) -> str:
        return self.raw["title"]

    @property
    def footage(self) -> Path:
        return self._path("footage")

    @property
    def scan(self) -> Path | None:
        return self._path("scan")

    @property
    def pins(self) -> Path | None:
        return self._path("pins")

    @property
    def map_snapshot(self) -> Path | None:
        return self._path("map_snapshot")

    @property
    def work(self) -> Path:
        w = self._path("work", f"~/WorldShowcase/{self.id}")
        w.mkdir(parents=True, exist_ok=True)
        return w

    @property
    def site_out(self) -> Path:
        if self.raw.get("site_out"):
            return self._path("site_out")
        repo = self._path("repo")
        return repo / "site" if repo else self._path("site_out", "site")

    def get(self, key, default=None):
        return self.raw.get(key, default)
