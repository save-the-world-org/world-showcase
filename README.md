# world-showcase

A factory for Minecraft world showcase sites. A world goes in; a static map, a catalog of its
territories, their stories, films and a site come out. The site is a keepsake: it works with the game
server gone, and every film and the map are downloadable from the site repository's release.

Each world's site lives in a repository of its own, its instance: the site, its server, its
`world.json` (where the footage, scan and map are, the voice, the admin to report to) and the
`media.json` that lists its films and map. This repository holds the factory only; nothing in it
names a particular world. `worlds/example.json` shows every setting.

```
world in                          the factory (python -m showcase)                    site out
------------------------------    ---------------------------------------------------  ----------------------------
footage/NN-slug/chapter.json  ->  catalog   chapters, places, signs, builds, portals   site/index.html + app
           master.mp4, stills/    words     Claude writes each territory's page,        site/data/world.json
scan: builds, signs, portals      |          walk-through and the film's captions        site/img, site/atlas
map pins (places, signs)          media     chapter films, 4x and 16x speed, reels      media.json -> release assets
BlueMap's rendered web map        map       the 3D map kept static, the atlas + relief  main.go: the server
                                  dollhouse each house greedy-meshed, roof cut away       site/data/dollhouse
                                  site      assembled from web/ and the data
                                  publish   media to the release, media.json listed
```

## The world's admin is the hub

Everything done to a world starts from its server's admin page (the minecraft-server Product's admin):
hosting, backup and restore, the map, and the showcase site. The admin's Showcase section queues a
build or a publish and shows its progress; this factory's worker (`python -m showcase watch`) takes
the job, runs it and reports each step back. A build fetches the map snapshot and the pins from the
admin, rebuilds everything that changed, uploads the media and opens a pull request on the site
repository; publish merges it, and Infrared builds and releases the site.

The work runs outside the game server on purpose: it needs the footage (filmed with the Minecraft
client), ffmpeg, a Claude key and minutes of CPU that the game's own pod must keep for the game.

## Inputs

A world is one JSON file (the site repository's `world.json`; see `worlds/example.json`):

| Key | What |
|---|---|
| `id`, `title`, `domain`, `public_url` | Names and where the site lives. |
| `footage` | A folder of chapters `NN-slug/`, each finished once `chapter.json` and `master.mp4` are both there: a timeline of segments (`seconds`, `kind`, `place`, `at`, `dimension`), glances, `path.json` (the camera, one pose a frame) and `stills/NN-*.jpg`, one a segment. Chapters join end to start into one film. Folders still being filmed are skipped until finished, so a rebuild picks new chapters up as they land. |
| `scan` | The world scanner's `builds.json`, `signs.json`, `portals.json`. |
| `pins` | The map's pins: sets of `{label, detail, x, y, z}`; the set `places` names the territories. |
| `map_snapshot` | A tar of BlueMap's rendered web map (the admin's `/admin/showcase/map.tar`). |
| `map_from_admin`, `admin` | Fetch the map and pins from the admin before a build, and report progress there (`admin.url`, `admin.token_file`). |
| `site_repo`, `repo` | The site's repository and its local clone. |
| `busy_if_running` | A process pattern; heavy work waits while it runs (a camera take being filmed). |
| `reels` | `hero_seconds`, `highlights_seconds`. |
| `music` | An audio file the site loops as background music, from the visitor's first click, with an on/off button in the bar; quieter under the narrator. Use only music the world's owner has the right to publish. |
| `names` | Names the family has changed since signs were written, `{"Old": "New"}`: every sign, pin and shot label reads the new way, and so does what Claude is asked to write about. |
| `places.rename` | `{"<place id>": "Name"}`: the name a place is known by on the site, in its words and in its narration. |

Nothing in the factory knows any particular world: names, words and places come from the inputs.

## What it makes

- **Territories.** Named pins and the scanner's player builds seed territories; the film's stops join
  the nearest; passing stretches fold into their neighbor. Each gets a page: Claude
  (`claude-opus-5-6`) writes its name, tagline, description, a spoken walk-through and things to
  notice from the pins, the signs, the build's blocks and up to four stills. Each chapter gets one
  spoken caption a shot. Answers are cached by a hash of exactly what was sent
  (`<work>/cache/claude/`), so a rebuild spends only on what changed: a first run of a few chapters and a dozen or so
  territories takes a few dozen calls, on the order of a dollar.
- **Narration.** With `"voice": {"name": "<Gemini voice>"}` in world.json, the `voice` stage records
  every tagline, walk-through line and caption once with Gemini's text-to-speech (or Cloud
  Text-to-Speech's Chirp 3 HD voices, `"provider": "google-cloud"`, billed to a named project), cached by its words,
  voice and model (`<work>/cache/voice/`), and the site plays those files when a visitor turns
  narration on. Without a voice the lines show as captions and nothing is spoken: the browser's own
  voices are never used. Choose a voice by ear first: `python -m showcase.voice <world.json>
  <territory id> <folder>` writes one walk-through in a few warm storytelling voices.
- **By the numbers.** Rails laid by hand (rail lines that carry a powered rail, which generated
  mineshafts never do), the ice highway the film rides in the nether, chests, torches, glass and the
  distance the film travels, for the world and for each place, counted from the scanner's block
  dumps (`<scan>/dumps/`) and cached in `<work>/facts.json`.
- **Wallpapers.** Each chapter's frames at full resolution (the masters' crop, free of HUD rows and
  bars), one a second, packed end to end in one file with an index; the player saves the nearest
  frame with one ranged request.
- **The poster.** The whole rendered map at one block a pixel, lit as relief, with the film's route
  and every place named, at 24 by 36 and 18 by 24 inches, 300 dpi, as PDF and PNG (`poster` stage).
  Download only: printing is the owner's to order.
- **The route.** Each chapter's path.json (a point a game tick) becomes the site's `data/route.json`,
  four points a second: maps in the flyby, a trip and each territory's clip move a dot with the film,
  and a click on the map goes to the nearest moment the camera passed there. Nether stretches show
  dashed at their overworld place (x8, z8).
- **Trips.** `#/trip` picks a start place and an end place; the site plays every stretch of film
  between them, from the first beat at the start to the last beat of that visit to the end, across
  chapters in order, at any speed up to warp.
- **Editions.** A chapter filmed again along the same path at another time of day goes in
  `<chapter folder>/<edition>/raw.mov` with `offset.json` (the chapter's first tick in the take), and
  optionally `crop.txt` and `edition.json` (`{"label": "Evening"}`; world.json's
  `"editions": {"19/sunset": {"label": "Evening"}}` says the same). The `editions` media job encodes it
  to the master's length from that tick (cropped to the master's size), and the flyby crossfades
  between editions at the same moment. An edition joins once its day chapter is finished.
- **The film.** Each chapter at 1080p60 and 720p30, and the whole film at 4x and 16x with frames
  blended into motion blur; the site plays 1x to 32x ("warp") and keeps your place across speeds.
- **The reels.** A hero (about 70 s) and highlights (about 3 min), edited by rule: shots scored by kind
  (aerials, exteriors, portals first) and by territory, spread across the world, cut from the masters,
  graded, with lower thirds, dissolves and title cards. No music: music ships only once the owner has
  heard it, so a draft is kept beside the reels as `<name>-music-draft.*` and never muxed in.
- **Dollhouses.** Each territory with a player build that a block dump covers gets a 3D model of its
  house, at most 97 blocks across: blocks greedy-meshed into a few thousand quads of flat colors
  (20 to 70 KB gzipped), the roof cut away by a slider, the film's route through it as a glowing line,
  and the house's clip beside it moving a marker along the route. Needs world.json `"dumps"`: the
  scanner's block dumps (`scan dump <world> overworld x0 y0 z0 x1 y1 z1 out.json`).
- **The map.** BlueMap's rendered map, kept static and served at `/map/`, and an atlas drawn from its
  low-resolution tiles (color lit by a hillshade, with a height image) for the site's own 3D explorer.
- **Video format.** H.264 in MP4, yuv420p, tv range, BT.709, faststart: QuickTime and every browser.

## A world's own say over its places

The grouping into places is automatic; `world.json` can correct it. `places.add` makes a place of its own
around a point (the film's stops within its radius move to it), `places.merge` folds places into one,
`places.claim` gives every stop of a film (a side trip, say) to one place, `places.rename` names one, and `places.drop` turns one back into film. A place with fewer stills than
`min_shots` (default 8) gets more, cut from its stretch of the film. Chapter titles are shown in headline
case whatever the footage calls them.

## Running it

```sh
python3 -m venv ~/WorldShowcase/.venv && ~/WorldShowcase/.venv/bin/pip install anthropic pillow numpy
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
cd world-showcase
~/WorldShowcase/.venv/bin/python -m showcase build ../<instance>/world.json    # everything, in order
~/WorldShowcase/.venv/bin/python -m showcase watch ../<instance>/world.json    # take jobs from the admin
```

Stages run alone too: `catalog`, `words`, `voice`, `media` (`--only img,film,editions,hero,speed,wallpaper`), `map`, `poster`, `dollhouse`, `site`,
`publish`. `--dry-run` spends nothing. Every stage is re-runnable and redoes only what changed.
Encodes wait while a take is being filmed, run under `nice -n 19`, and go through a binary named
`ffmpeg`.

When new chapters land: run `build` (or press Build in the admin), check the pull request it opens
on the site repository, and merge it (or press Publish). Infrared releases the site.

## The server

`server/` is the site's server, stamped into each site repository: one Go binary that serves the
site from itself and `/media/` and `/map/` from its volume, fetching what `media.json` lists (each
file's URL and SHA-256) in the background on start. Requests for BlueMap's gzipped map files get
`Content-Encoding: gzip`. `cd server && go test ./...` (with a `site/` and `media.json` beside it).

## Hosting

Each site is a Product on Infrared: its instance repository is built by kpack (a Go service) and
released to one public zone with a small volume for the 3D map. Films, reels, wallpapers, voice and
the poster are assets of the instance repository's `media` release, named by content, so git holds
only the site itself; the server passes them through with the visitor's range, and the edge caches
them. When the instance repository is private, the zone holds a read-only token for it as the secret
variable `MEDIA_TOKEN`, and the server fetches the release's assets through GitHub's API with it.

## Roadmap

- Scenarios: spend AI tokens to create scenarios in your world (builds, quests and events), from the
  same admin, beside the showcase.
- A cloud worker, so a build needs no workstation once the footage is in storage.
- Narration audio rendered at build time, beside the browser's own voice.
- Voxel models of each territory from the scanner's block dumps.
- Music for the reels, once the owner has heard and approved a track.
