#!/usr/bin/env python3
"""Is this video ready for the platform? Right shape, no bars, the spoken words shown as subtitles.

    .venv/bin/python .claude/skills/metagon-video-edit/scripts/check_post_video.py FILE --for instagram,facebook

Run this on every file before it is posted.
Prints one plain line per problem, exits 1 when the video is
not ready and 2 when it cannot be read. Everything runs on this Mac: Apple Vision reads the picture,
whisper-cli listens to the sound, nothing is uploaded.
"""
import argparse
import functools
import json
import os
import re
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image

KIT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../../.."))   # the metagon-video-kit folder
SHAPES = {"instagram": ["9:16"], "facebook": ["9:16"], "tiktok": ["9:16"],
          "linkedin": ["4:5"], "x": ["4:5"], "youtube": ["9:16", "16:9"]}
ALIASES = {"twitter": "x"}
RATIO = {"9:16": 9 / 16, "4:5": 4 / 5, "16:9": 16 / 9}
# Where subtitles may sit, as a share of the height from the top. 9:16 ends at 80 %: Meta covers the bottom 20 %.
BAND = {"9:16": (0.45, 0.80), "4:5": (0.45, 0.95)}
CENTRED = 0.04  # subtitles sit in the middle of the frame
# A subtitle is a word that is heard AND shown: in at least COVER of the frames where someone speaks, a centred
# word in the band must be one of the spoken words. Titles, screens, tickers and end cards are not spoken.
# Someone speaks in a frame when align_words.py times a word there, so music and pauses ask for no subtitle.
# LIMIT: a video with no speech needs no subtitles and passes.
# Subtitled clips score 0.80 to 1.0. Fewer than ENOUGH moments: not judged. ENOUGH missed in a row: a stretch without
# subtitles (a good clip misses single moments only).
# LIMIT: a hole shorter than about 3 checked moments can pass; more FRAMES shrinks it, at about 0.2 s per frame.
FRAMES, COVER, ENOUGH = 36, 0.75, 3
# Bars: rows or columns of one flat colour, any colour, at an edge, in 3 of 4 frames.
# LIMIT: a strong dark vignette reads as bars; look at it, then post it knowingly.
FLAT, BARS_SHARE = 16, 0.75
HERE = os.path.dirname(os.path.abspath(__file__))
# Over music whisper invents a sign-off ("Thanks for watching!") or a bare sound label ("Music."): that is not speech.
# LIMIT: a real speaker whose whole stretch is one of these lines goes unchecked; the rest of the clip is still checked.
SIGN_OFF = re.compile(r"^\W*(?:(?:we'll |i'll )?see you (?:next time|soon|in the next (?:one|video))|thanks? (?:you )?for watching|thank you(?: very much)?|you|bye(?: bye)?|tschüss|danke(?: fürs zuschauen)?|music(?: playing)?|musik|instrumental|applause|applaus|silence|stille)\W*$", re.I)
READER = os.path.join(HERE, ".read_text")
WHISPER = os.path.join(KIT, "models", "ggml-large-v3-turbo.bin")
ALIGN = sys.executable


class Unreadable(Exception):
    pass


def run(cmd, **kw):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=600, **kw)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, FileNotFoundError) as e:
        raise Unreadable(f"cannot read the video ({str(e)[:80]})")


def probe(src):
    """Size as people see it (pixel shape and phone rotation applied), length in seconds, and if it has sound."""
    j = json.loads(run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height,sample_aspect_ratio,"
                        "duration:stream_tags=rotate:stream_side_data=rotation:format=duration",
                        "-print_format", "json", src]).stdout)
    streams = j.get("streams") or []
    s = next((x for x in streams if x.get("codec_type") == "video" and "width" in x), None)
    if not s:
        raise Unreadable("no picture in this file")
    w, h = s["width"], s["height"]
    num, _, den = str(s.get("sample_aspect_ratio", "1:1")).partition(":")
    if num.isdigit() and den.isdigit() and int(num) and int(den):
        w = w * int(num) / int(den)
    turns = [d.get("rotation", 0) for d in s.get("side_data_list", [])] + [s.get("tags", {}).get("rotate", 0)]
    if any(abs(int(float(t))) % 180 == 90 for t in turns):
        w, h = h, w
    dur = float(j.get("format", {}).get("duration") or s.get("duration") or 0)
    if dur <= 0:
        raise Unreadable("the video has no length")
    return round(w), round(h), dur, any(x.get("codec_type") == "audio" for x in streams)


def edge_run(flags):
    return next((i for i, f in enumerate(flags) if not f), len(flags))


def bars(pngs):
    """Share of the picture left after flat-coloured rows and columns at the edges are taken away."""
    a = np.stack([np.asarray(Image.open(p).convert("L").resize((270, 480)), dtype=np.int16) for p in pngs])
    rows = ((a.max(2) - a.min(2)) <= FLAT).mean(0) >= BARS_SHARE
    cols = ((a.max(1) - a.min(1)) <= FLAT).mean(0) >= BARS_SHARE
    return 1 - (edge_run(cols) + edge_run(cols[::-1])) / 270, 1 - (edge_run(rows) + edge_run(rows[::-1])) / 480


def spoken(src, tmp, lang="auto"):
    """(start, end, words) for each spoken word: whisper hears the words, align_words.py finds when each one is said,
    and words are all the words of its whisper stretch. Whisper's own stretch times run on through music and pauses,
    so word-by-word subtitles would look missing in every pause."""
    wav, out = os.path.join(tmp, "sound.wav"), os.path.join(tmp, "said")
    run(["ffmpeg", "-v", "error", "-i", src, "-vn", "-ac", "1", "-ar", "16000", wav, "-y"])
    run(["whisper-cli", "-m", WHISPER, "-f", wav, "-l", lang, "-np", "-oj", "-of", out])
    with open(out + ".json", encoding="utf-8") as f:
        # whisper writes sound tags like "*music*", "[Musik]" or "(applause)" for music-only audio: not speech
        parts = [re.sub(r"\*[^*]*\*|\[[^\]]*\]|\([^)]*\)", " ", p["text"]) for p in json.load(f)["transcription"]]
        parts = [t for t in parts if re.search(r"[a-zäöüß]{3,}", t.lower()) and not SIGN_OFF.match(t)]
    said = [(w, set(re.findall(r"[a-zäöüß]{3,}", p.lower()))) for p in parts for w in p.split()]
    if not said:
        return []
    with open(out + ".txt", "w", encoding="utf-8") as f:
        f.write(" ".join(w for w, _ in said))
    try:  # exit 2 means a word starts in silence; the times are written all the same
        r = subprocess.run([ALIGN, os.path.join(HERE, "align_words.py"), "--audio", wav, "--text", out + ".txt",
                            "--out", out + ".words.json"], capture_output=True, text=True, timeout=600)
        why = (r.stderr.strip().splitlines() or ["no reason given"])[-1]
    except (OSError, subprocess.TimeoutExpired) as e:
        why = str(e)
    if not os.path.exists(out + ".words.json"):
        raise Unreadable(f"cannot time the spoken words with align_words.py ({why[-80:]})")
    with open(out + ".words.json", encoding="utf-8") as f:
        timed = json.load(f)["words"]
    # A moment on a short word ("so", "25", "it's") is not judged: only words of 3 letters or more are compared.
    return [(t["start"], t["end"], ws) for t, (w, ws) in zip(timed, said) if re.search(r"[a-zäöüß]{3,}", w.lower())]


@functools.lru_cache(maxsize=None)
def look(src, lang="auto"):
    """Shape, how much picture is left inside any bars, and how many speaking frames show the spoken words."""
    w, h, dur, sound = probe(src)
    shape = min(RATIO, key=lambda s: abs(w / h - RATIO[s]))
    if abs(w / h - RATIO[shape]) > 0.02:
        shape = None
    if not os.path.exists(READER) or os.path.getmtime(READER) < os.path.getmtime(os.path.join(HERE, "read_text.swift")):
        subprocess.run(["swiftc", "-O", "-o", READER, os.path.join(HERE, "read_text.swift")], check=True)
    with tempfile.TemporaryDirectory() as tmp:
        run(["ffmpeg", "-v", "error", "-i", src, "-vf", f"fps={FRAMES}/{dur:.3f}", os.path.join(tmp, "%02d.png"), "-y"])
        pngs = sorted(os.path.join(tmp, f) for f in os.listdir(tmp) if f.endswith(".png"))[:FRAMES]
        keep_w, keep_h = bars(pngs)
        read = run([READER, *pngs]).stdout
        speech = spoken(src, tmp, lang) if sound and shape != "16:9" else []  # a normal YouTube video carries a caption file
    top, bottom = BAND.get(shape, (0.45, 0.95))
    shown = {p: set() for p in pngs}
    for line in read.splitlines():
        p, text, conf, x, y = line.split("\t")
        if float(conf) >= 0.5 and abs(float(x) - 0.5) <= CENTRED and top <= float(y) <= bottom:
            shown[p] |= {t for t in re.findall(r"[a-zäöüß]{3,}", text.lower())}
    talking = heard = gap = longest = 0
    for k, p in enumerate(pngs):
        t = (k + 0.5) * dur / FRAMES  # ffmpeg's fps filter takes the frame from the middle of each slot
        words = set().union(*[ws for a, b, ws in speech if a <= t <= b])
        if words:
            talking += 1
            heard += bool(shown[p] & words)
            gap = 0 if shown[p] & words else gap + 1
            longest = max(longest, gap)
    return (w, h), shape, (keep_w, keep_h), talking, heard, bool(speech), longest, sound


def problems(src, platform, lang="auto"):
    platform = ALIASES.get(platform.strip().lower(), platform.strip().lower())
    if platform not in SHAPES:
        raise Unreadable(f"unknown platform '{platform}', use one of: {', '.join(SHAPES)}")
    (w, h), shape, (keep_w, keep_h), talking, heard, said, longest, sound = look(src, lang)
    found = []
    if not sound:
        found.append("the video has no sound track")
    if min(w, h) < 1080:
        found.append(f"video is only {w}x{h}, needs at least 1080 on the short side")
    if shape not in SHAPES[platform]:
        found.append(f"{platform}: video is {w}x{h}, needs {' or '.join(SHAPES[platform])}")
    if keep_w < 0.96 or keep_h < 0.96:
        found.append(f"bars at the edges: the picture fills only {round(w * keep_w)}x{round(h * keep_h)}")
    if said and talking < ENOUGH:  # words heard, but too few checked frames land on them to judge
        found.append(f"subtitles not checked: only {talking} checked moments fall on a spoken word, look at it")
    elif talking and heard < COVER * talking:
        found.append(f"subtitles missing: the spoken words show in only {heard} of {talking} speaking moments")
    elif longest >= ENOUGH:
        found.append(f"subtitles missing: {longest} speaking moments in a row show none of the spoken words")
    return found


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("src", nargs="?")
    ap.add_argument("--for", dest="platforms", default="instagram")
    ap.add_argument("--lang", default="auto", help="spoken language, when an accent makes whisper guess wrong")
    a = ap.parse_args()
    platforms = [p for p in a.platforms.split(",") if p.strip()]
    if not a.src or not platforms:  # checking nothing must never print ready
        print("say which file and which platforms: check_post_video.py FILE --for instagram,facebook")
        sys.exit(2)
    try:
        bad = [p for plat in platforms for p in problems(a.src, plat, a.lang)]
    except Unreadable as e:
        print(e)
        sys.exit(2)
    print("\n".join(dict.fromkeys(bad)) or "ready")
    sys.exit(1 if bad else 0)
