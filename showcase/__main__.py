"""python -m showcase <stage> <world.json> [flags]

Stages, each re-runnable, each picking up where the last run left off:
  catalog   read footage, scan and pins into <work>/catalog.json
  words     write descriptions, walk-throughs and captions with Claude (cached)
  voice     record the narration with Gemini speech, when world.json names a voice (cached)
  media     encode chapter renditions, speed versions, the hero reel and stills (waits out takes)
  map       unpack the map snapshot, build the atlas and the territory models
  poster    the printable world poster, PDF and PNG at 300 dpi
  dollhouse mesh each house's blocks for its dollhouse view, roof cut away (needs world.json "dumps")
  site      assemble the site into the world's site directory
  publish   upload media to the release store and write the media manifest
  build     all of the above in order
"""

import argparse
import json
import sys

from . import report
from .config import World


def main(argv=None):
    ap = argparse.ArgumentParser(prog="showcase", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage", choices=["catalog", "words", "voice", "media", "map", "poster", "dollhouse", "site", "publish", "build", "watch"])
    ap.add_argument("world")
    ap.add_argument("--dry-run", action="store_true", help="spend nothing: no Claude calls, no encodes, no uploads")
    ap.add_argument("--only", help="media: only these jobs (comma-separated name prefixes)")
    a = ap.parse_args(argv)
    world = World.load(a.world)
    cat_path = world.work / "catalog.json"
    rep = report.Reporter(world)

    def catalog():
        from .ingest import ingest
        rep.step("catalog", "Reading the footage, the scan and the pins")
        cat = ingest(world)
        cat_path.write_text(json.dumps(cat, indent=1))
        print(f"catalog: {len(cat['chapters'])} chapters, {cat['film']['duration']:.0f} s of film, "
              f"{len(cat['territories'])} territories")
        return cat

    def load():
        return json.loads(cat_path.read_text()) if cat_path.exists() else catalog()

    def words():
        from .narrate import narrate
        rep.step("words", "Writing each territory's story with Claude")
        cat = narrate(world, load(), dry_run=a.dry_run)
        cat_path.write_text(json.dumps(cat, indent=1))

    def media():
        from .media import media as run
        rep.step("media", "Encoding the film, its speeds and the highlight reel")
        run(world, load(), dry_run=a.dry_run, only=a.only.split(",") if a.only else None, progress=rep.progress)

    def voice():
        from .voice import record
        if not world.get("voice"):
            return
        rep.step("voice", "Recording the narration")
        record(world, load(), rep)

    def mapstage():
        from .worldmap import build_map
        rep.step("map", "Unpacking the map and building the atlas")
        build_map(world, load())

    def poster():
        from .poster import posters
        rep.step("poster", "Drawing the world poster")
        posters(world, load(), world.work / "map", rep)

    def dollhouse():
        from .dollhouse import build as run
        rep.step("dollhouse", "Meshing each house for its dollhouse view")
        run(world, load())

    def site():
        from .site import build_site
        rep.step("site", "Assembling the site")
        build_site(world, load())

    def publish():
        from .publish import publish as run
        rep.step("publish", "Uploading the media")
        run(world, dry_run=a.dry_run)

    stages = {"catalog": catalog, "words": words, "voice": voice, "media": media, "map": mapstage, "poster": poster, "dollhouse": dollhouse, "site": site, "publish": publish}
    try:
        if a.stage == "build":
            for s in ("catalog", "words", "voice", "media", "map", "poster", "dollhouse", "site", "publish"):
                stages[s]()
        elif a.stage == "watch":
            from .watch import watch
            watch(world, lambda: [stages[s]() for s in ("catalog", "words", "voice", "media", "map", "poster", "dollhouse", "site", "publish")], rep)
        else:
            stages[a.stage]()
        rep.done()
    except Exception as e:
        rep.fail(str(e))
        raise


if __name__ == "__main__":
    sys.exit(main())
