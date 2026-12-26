"""Words for the site, written by Claude at build time: each territory's description and walk-through,
each chapter's spoken captions, and the world's introduction.

Every answer is cached under <work>/cache/claude/ by a hash of exactly what was sent, so a rebuild
spends nothing on what has not changed and a new chapter costs only its own calls. The key comes from
ANTHROPIC_API_KEY (or the SDK's other credential sources) and is never written anywhere.
"""

import base64
import hashlib
import io
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .config import World

MODEL = "claude-opus-5-6"

STYLE = """You write for a keepsake website about one family's Minecraft world, read by the family and
their friends. Warm, vivid and specific; never cute for its own sake, never salesy. American spelling.
No emojis. Use only names that appear in the material you are given (signs, pins, place names); never
invent a person, a pet or a backstory. When the material says little, describe what is visible in the
stills and what the place is for. Sign text is quoted exactly as written, spelling included. Speak of
the world's builders as "the builders" or by a name on a sign, and never mention scanning, data,
coordinates or files."""


def _image_block(path: str, max_side=1024) -> dict:
    from PIL import Image
    im = Image.open(path).convert("RGB")
    im.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=82)
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                         "data": base64.standard_b64encode(buf.getvalue()).decode()}}


def _key(world: World):
    """The Claude key: ANTHROPIC_API_KEY, else the Secret Manager secret world.json names
    ("claude": {"key_secret": "<project>/<secret>", "gcloud_configuration": "<name>"}), read into this
    process only and never printed; else None, and the SDK's own credentials apply."""
    k = os.environ.get("ANTHROPIC_API_KEY")
    if k:
        return k.strip()
    c = world.get("claude") or {}
    if not c.get("key_secret"):
        return None
    project, name = c["key_secret"].split("/", 1)
    r = subprocess.run(["gcloud", f"--configuration={c.get('gcloud_configuration', project)}", "secrets", "versions",
                        "access", "latest", f"--secret={name}", f"--project={project}"], capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("words: the Claude key could not be read from Secret Manager (set ANTHROPIC_API_KEY instead)")
    os.environ["ANTHROPIC_API_KEY"] = r.stdout.strip()  # once a run
    return os.environ["ANTHROPIC_API_KEY"]


class Writer:
    def __init__(self, world: World, dry_run=False):
        self.cache = world.work / "cache" / "claude"
        self.cache.mkdir(parents=True, exist_ok=True)
        self.dry_run = dry_run
        self.spent = {"calls": 0, "cached": 0, "input_tokens": 0, "output_tokens": 0}
        self._client = None
        self.world = world

    def client(self):
        if self._client is None:
            import anthropic
            self._client = anthropic.Anthropic(api_key=_key(self.world)) if _key(self.world) else anthropic.Anthropic()
        return self._client

    def ask(self, kind: str, prompt: str, images: list[str], schema: dict) -> dict | None:
        key_src = json.dumps({"model": MODEL, "style": STYLE, "prompt": prompt, "schema": schema,
                              "images": [hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in images]},
                             sort_keys=True)
        key = hashlib.sha256(key_src.encode()).hexdigest()[:32]
        f = self.cache / f"{kind}-{key}.json"
        if f.exists():
            self.spent["cached"] += 1
            return json.loads(f.read_text())
        if self.dry_run:
            return None
        content = [_image_block(p) for p in images] + [{"type": "text", "text": prompt}]
        for attempt in range(3):
            r = self.client().beta.messages.create(
                model=MODEL, max_tokens=16000, system=STYLE,
                betas=["server-side-fallback-2026-07-01"], fallbacks="default",
                output_config={"effort": "medium", "format": {"type": "json_schema", "schema": schema}},
                messages=[{"role": "user", "content": content}],
            )
            self.spent["calls"] += 1
            self.spent["input_tokens"] += r.usage.input_tokens
            self.spent["output_tokens"] += r.usage.output_tokens
            if r.stop_reason == "end_turn":
                text = next(b.text for b in reversed(r.content) if b.type == "text")
                data = json.loads(text)
                f.write_text(json.dumps(data, indent=1))
                return data
            print(f"  {kind}: stop {r.stop_reason}, retrying", file=sys.stderr)
        return None


def obj(props: dict, required=None) -> dict:
    return {"type": "object", "properties": props, "required": required or list(props), "additionalProperties": False}


S = {"type": "string"}
TERRITORY = obj({
    "name": S, "tagline": S, "kind": S, "description": S,
    "walkthrough": {"type": "array", "items": S},
    "facts": {"type": "array", "items": S},
})
CHAPTER = obj({
    "title": S, "logline": S,
    "captions": {"type": "array", "items": obj({"segment": {"type": "integer"}, "line": S})},
})
WORLD = obj({"headline": S, "intro": S, "hero_line": S, "flyby_intro": S, "closing": S})


def _pick(stills: list[str], n: int) -> list[str]:
    stills = [s for s in stills if s]
    if len(stills) <= n:
        return stills
    step = len(stills) / n
    return [stills[int(i * step)] for i in range(n)]


def territory_prompt(t: dict, chapters: dict) -> tuple[str, list[str]]:
    segs = []
    for ref in t["segments"]:
        s = chapters[ref["chapter"]]["segments"][ref["i"]]
        segs.append({"chapter": chapters[ref["chapter"]]["title"], "shot": s["kind"], "label": s["place"],
                     "seconds": round(s["t1"] - s["t0"], 1)})
    material = {
        "names_used_in_the_world": t["names"], "dimension": t["dimension"],
        "map_pins": [{"label": p["label"], "note": p["detail"]} for p in t["pins"]],
        "signs": [" | ".join(g["lines"]) for g in t["signs"][:60]],
        "builds": [{"most_used_blocks": b["top"], "blocks_placed": b["blocks"]} for b in t["builds"]],
        "film_shots": segs,
    }
    stills = _pick([chapters[r["chapter"]]["segments"][r["i"]]["still"] for r in t["segments"]], 4)
    name_rule = (f'- name: exactly "{t["name"]}", the family\'s own name for it; call it that throughout.'
                 if t.get("name") else "- name: what a visitor would call this territory, from the names the world uses (at most 6 words).")
    prompt = f"""The images are stills from the film of this place, in the order the camera sees them.

Material about the place:
{json.dumps(material, indent=1)}

Write its page:
{name_rule}
- tagline: one line under the name (at most 12 words).
- kind: one or two words for what it is (a home, a town, a nether passage, a garden...).
- description: two short paragraphs (90 to 150 words in all) on what is here and what it is like to be here.
- walkthrough: 4 to 7 lines a narrator speaks while the visitor moves through the place, in order, each
  one sentence of at most 25 words, present tense, second person ("you").
- facts: 3 to 5 short things to notice, each under 15 words (sign quotes welcome)."""
    return prompt, stills


def chapter_prompt(c: dict, called: list[dict] | None = None) -> tuple[str, list[str]]:
    segs = [{"segment": s["i"], "shot": s["kind"], "label": s["place"], "from_s": s["t0"], "to_s": s["t1"]}
            for s in c["segments"]]
    glances = [{"at_s": g["t0"], "looks_at": g["label"]} for g in c["glances"]]
    stills = _pick([s["still"] for s in c["segments"]], 6)
    what = (f'a side trip, a short first-person film off the main flight through the world, "{c["title"]}"'
            if c.get("side") else
            f'chapter {c["n"]} of a continuous first-person flight through the world, "{c["title"]}"')
    prompt = f"""This is {what},
{c['duration']:.0f} seconds long. The images are stills from it, in order. Its shots:
{json.dumps(segs, indent=1)}
The camera also glances aside at: {json.dumps(glances)}
{"The family's own names for places it passes, to use instead of any older name: " + json.dumps(called) + chr(10) if called else ""}
Write:
- title: the {"side trip" if c.get("side") else "chapter"}'s title for the site (keep the given one unless it can be clearer; at most 7 words).
- logline: one sentence on what {"this side trip shows" if c.get("side") else "this stretch of the journey is"}.
- captions: one spoken line per shot, keyed by its segment number, said while that shot plays. Each line
  must fit its shot: about 2.5 words per second of the shot, never more than 28 words, and a shot under
  3 seconds gets at most 6 words. Present tense. Lines should flow as one narration across the {"film" if c.get("side") else "chapter"}."""
    return prompt, stills


def world_prompt(cat: dict) -> tuple[str, list[str]]:
    terr = [{"name": t.get("name") or t.get("story", {}).get("name") or t["names"][0], "tagline": t.get("story", {}).get("tagline", "")}
            for t in cat["territories"]]
    chs = [{"n": c["n"], "title": c.get("story", {}).get("title") or c["title"], "logline": c.get("story", {}).get("logline", "")}
           for c in cat["chapters"]]
    stills = _pick([s["still"] for c in cat["chapters"] for s in c["segments"] if s["kind"] in ("exterior", "aerial")], 4)
    prompt = f"""The world is called "{cat['world']['title']}". Its territories:
{json.dumps(terr, indent=1)}
The film flies through it in these chapters:
{json.dumps(chs, indent=1)}

Write the site's framing words:
- headline: at most 8 words, for the top of the home page.
- intro: one paragraph (60 to 100 words) welcoming a visitor into the world.
- hero_line: one line (at most 14 words) shown over the highlight reel.
- flyby_intro: two sentences introducing the full flight through the world.
- closing: one or two sentences for the foot of the page, about keeping this world forever."""
    return prompt, stills


def narrate(world: World, cat: dict, dry_run=False, workers=6) -> dict:
    w = Writer(world, dry_run=dry_run)
    chapters = {c["n"]: c for c in cat["chapters"] + cat.get("sides", [])}
    jobs = []
    for t in cat["territories"]:
        p, imgs = territory_prompt(t, chapters)
        jobs.append(("territory", t, p, imgs, TERRITORY))
    # A place the family has named is called that in every film that passes it.
    called = {}
    for t in cat["territories"]:
        if t.get("name"):
            for ref in t["segments"]:
                called.setdefault(ref["chapter"], {})[t["name"]] = [n for n in t["names"] if n != t["name"]][:3]
    for c in cat["chapters"] + cat.get("sides", []):
        named = [{"name": k, "was": v} for k, v in sorted(called.get(c["n"], {}).items())]
        p, imgs = chapter_prompt(c, named)
        jobs.append(("chapter", c, p, imgs, CHAPTER))
    with ThreadPoolExecutor(workers) as ex:
        results = list(ex.map(lambda j: w.ask(j[0], j[2], j[3], j[4]), jobs))
    for (kind, target, *_), r in zip(jobs, results):
        if r:
            target["story"] = r
    p, imgs = world_prompt(cat)
    r = w.ask("world", p, imgs, WORLD)
    if r:
        cat["world"]["story"] = r
    print(f"claude: {w.spent['calls']} calls, {w.spent['cached']} from cache, "
          f"{w.spent['input_tokens']} in / {w.spent['output_tokens']} out tokens")
    return cat
