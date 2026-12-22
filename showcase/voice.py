"""Narration recorded at build time: each line the site may speak becomes a short audio file, made once
with Gemini's text-to-speech and cached by its words, voice and model, like the words themselves.

world.json:
  "voice": {"name": "Sulafat", "model": "gemini-3.8-flash-tts"}   # no "voice": the site has no speech

The key is read from the GEMINI_API_KEY environment variable, or from Google Secret Manager
(voice.key_secret, default darkshift-preprod/gemini-api-key, through gcloud's configuration
voice.gcloud_configuration), into this process only. It is never printed.

Gemini answers either raw 16-bit PCM or a whole WAV file; a WAV's own data chunk is taken, never the
file as samples (that plays its header as a click and its trailing chunk as static), and every clip's
edges are checked for silence before it is kept.
"""

import base64
import hashlib
import json
import os
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.request
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .config import World

MODEL = "gemini-3.8-flash-tts"
FALLBACK = {"gemini-3.8-flash-tts": "gemini-3.8-flash-lite-tts", "gemini-3.8-flash-lite-tts": "gemini-2.5-flash-preview-tts"}
# Warm storytelling voices among Gemini's prebuilt ones, offered as samples for the world's owner to choose.
CANDIDATES = ["Sulafat", "Algieba", "Vindemiatrix"]


def _key(world: World) -> str:
    k = os.environ.get("GEMINI_API_KEY")
    if k:
        return k.strip()
    v = world.get("voice") or {}
    secret = v.get("key_secret", "darkshift-preprod/gemini-api-key")
    project, name = secret.split("/", 1)
    cmd = ["gcloud", f"--configuration={v.get('gcloud_configuration', project)}", "secrets", "versions", "access",
           "latest", f"--secret={name}", f"--project={project}"]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("voice: the Gemini key could not be read from Secret Manager (set GEMINI_API_KEY instead)")
    return r.stdout.strip()


def _pcm(raw: bytes, mime: str):
    """The 16-bit mono samples and their rate, from raw PCM or from a WAV's own chunks."""
    if raw[:4] == b"RIFF":
        rate, pos, data = 24000, 12, None
        while pos + 8 <= len(raw):
            cid, size = raw[pos:pos + 4], struct.unpack("<I", raw[pos + 4:pos + 8])[0]
            body = raw[pos + 8:pos + 8 + size]
            if cid == b"fmt ":
                rate = struct.unpack("<I", body[4:8])[0]
            elif cid == b"data":
                data = body
                break
            pos += 8 + size + (size & 1)
        if data is None:
            raise ValueError("a WAV with no data chunk")
        return data, rate
    rate = 24000
    for part in (mime or "").split(";"):
        if part.strip().startswith("rate="):
            rate = int(part.strip()[5:])
    return raw, rate


def _edges_quiet(pcm: bytes, rate: int) -> bool:
    n = max(1, int(rate * 0.003))
    samples = struct.unpack(f"<{len(pcm) // 2}h", pcm[: len(pcm) // 2 * 2])
    if len(samples) < 4 * n:
        return False
    return max(abs(s) for s in samples[:n] + samples[-n:]) < 1000


def _fade(pcm: bytes, rate: int, ms=8) -> bytes:
    """A few milliseconds of fade at each end, so a clip never starts or stops on a step."""
    s = list(struct.unpack(f"<{len(pcm) // 2}h", pcm[: len(pcm) // 2 * 2]))
    n = min(len(s) // 2, int(rate * ms / 1000))
    for i in range(n):
        g = i / n
        s[i] = int(s[i] * g)
        s[-1 - i] = int(s[-1 - i] * g)
    return struct.pack(f"<{len(s)}h", *s)


def speak(key: str, text: str, voice: str, model: str = MODEL):
    """The line spoken, as (pcm, rate, model used)."""
    last = None
    for attempt in range(6):
        body = {"contents": [{"parts": [{"text": text}]}],
                "generationConfig": {"responseModalities": ["AUDIO"],
                                     "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}}}
        req = urllib.request.Request(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                                     data=json.dumps(body).encode(), method="POST",
                                     headers={"x-goog-api-key": key, "content-type": "application/json",
                                              "User-Agent": "world-showcase"})
        try:
            res = json.loads(urllib.request.urlopen(req, timeout=120).read())
        except urllib.error.HTTPError as e:
            last = f"{e.code}"
            if e.code == 429:
                if "PerDay" in e.read().decode(errors="replace") and model in FALLBACK:
                    model = FALLBACK[model]
                    continue
                time.sleep(20 * (attempt + 1))
                continue
            if e.code >= 500:
                time.sleep(5)
                continue
            raise RuntimeError(f"Gemini speech answered {e.code}")
        parts = (res.get("candidates") or [{}])[0].get("content", {}).get("parts", [])
        part = next((p for p in parts if "inlineData" in p), None)
        if not part:
            last = (res.get("candidates") or [{}])[0].get("finishReason", "no audio")
            continue
        pcm, rate = _pcm(base64.b64decode(part["inlineData"]["data"]), part["inlineData"].get("mimeType", ""))
        pcm = _fade(pcm, rate)
        if not _edges_quiet(pcm, rate):
            last = "noise at a clip's edge"
            continue
        return pcm, rate, model
    raise RuntimeError(f"Gemini speech gave no clean audio ({last})")


def write_wav(path: Path, pcm: bytes, rate: int):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part.wav")
    with wave.open(str(tmp), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    tmp.rename(path)


def _cache_name(text: str, voice: str, model: str) -> str:
    return hashlib.sha256(json.dumps([model, voice, text]).encode()).hexdigest()[:20]


def lines(cat: dict):
    """Every line the site may speak: each territory's tagline and walk-through, each chapter's captions."""
    for t in cat["territories"]:
        st = t.get("story") or {}
        if st.get("tagline"):
            yield st["tagline"]
        yield from st.get("walkthrough") or []
    for c in cat["chapters"]:
        for cap in (c.get("story") or {}).get("captions") or []:
            if cap.get("line"):
                yield cap["line"]


def record(world: World, cat: dict, rep=None) -> dict:
    """Records every line not yet recorded; returns {text: path under media/}. Needs ffmpeg for AAC."""
    v = world.get("voice") or {}
    if not v.get("name"):
        return {}
    voice, model = v["name"], v.get("model", MODEL)
    cache = world.work / "cache" / "voice"
    out = world.work / "media" / "voice"
    out.mkdir(parents=True, exist_ok=True)
    todo, done = [], {}
    for text in dict.fromkeys(lines(cat)):
        name = _cache_name(text, voice, model)
        m4a = out / f"{name}.m4a"
        done[text] = f"media/voice/{name}.m4a"
        if not m4a.exists():
            todo.append((text, name, m4a))
    if not todo:
        return done
    key = _key(world)

    def one(item):
        text, name, m4a = item
        wav = cache / f"{name}.wav"
        if not wav.exists():
            pcm, rate, _ = speak(key, text, voice, model)
            write_wav(wav, pcm, rate)
        return wav, m4a

    from .media import Runner
    runner = Runner(world)
    with ThreadPoolExecutor(4) as pool:
        for k, (wav, m4a) in enumerate(pool.map(one, todo)):
            runner.wait_for_quiet(settle=5)
            tmp = m4a.with_suffix(".part.m4a")
            subprocess.run(["nice", "-n", "19", "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(wav),
                            "-c:a", "aac", "-b:a", "96k", "-ac", "1", "-movflags", "+faststart", str(tmp)], check=True)
            tmp.rename(m4a)
            if rep:
                rep.progress(100 * (k + 1) / len(todo), f"{k + 1} of {len(todo)} lines recorded")
    return done


def samples(world: World, cat: dict, territory: str, out: Path, voices=CANDIDATES, model=MODEL):
    """One territory's walk-through in each candidate voice, as WAVs to listen to before choosing."""
    t = next(t for t in cat["territories"] if t["id"] == territory)
    text = " ".join((t.get("story") or {}).get("walkthrough") or [])
    key = _key(world)
    out.mkdir(parents=True, exist_ok=True)
    made = []
    for voice in voices:
        pcm, rate, used = speak(key, text, voice, model)
        p = out / f"{territory}-{voice.lower()}.wav"
        write_wav(p, pcm, rate)
        made.append((p, len(pcm) / 2 / rate, used))
    return text, made


if __name__ == "__main__":
    w = World.load(sys.argv[1]) if hasattr(World, "load") else World(sys.argv[1])
    cat = json.loads((w.work / "catalog.json").read_text())
    text, made = samples(w, cat, sys.argv[2], Path(sys.argv[3]))
    print(text)
    for p, secs, used in made:
        print(f"{p}  {secs:.1f} s  {used}")
