#!/usr/bin/env python3
"""Word-level timings that sit on the voice: forced alignment, not whisper guesses.

Why this exists: whisper's word timestamps are a by-product of transcription,
not a measurement. They drift by up to 1.6 s and swallow pauses, and no
correction on top makes them real.

A forced aligner does the opposite job: it takes the CORRECT text and finds where
each word is spoken. Meta's MMS_FA (wav2vec2 CTC, 1100+ languages, 20 ms frames)
via torchaudio does this locally in a few seconds per clip. Nothing is uploaded.

  .venv/bin/python .claude/skills/metagon-video-edit/scripts/align_words.py \
      --audio clip.wav --text text.txt --out words.json [--lang de]

Output: {"words": [{"word": "Hello", "start": 1.2, "end": 1.5}, ...],
         "checks": {...}}   times in seconds, relative to the audio given.

The text is what the person actually says, corrected (brand names fixed, nothing
invented). Word order and count must match the speech; an extra or missing word
smears its neighbours, which is why the checks section exists.

Requires: ./setup.sh once (ffmpeg, torch, torchaudio, the MMS_FA weights in models/torch).
"""
import argparse, json, os, re, subprocess, sys, tempfile, unicodedata, wave

import numpy as np

KIT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../../.."))   # the metagon-video-kit folder
SR = 16000
HOP = 0.010            # energy frame for the audio checks / end refinement
DB_LO = -44.0          # below this the room is silent (quiet room: -50 between words, -25 on speech)
# Loud rooms and music sit at -36 to -42 dB between words, so a fixed -44 would count every pause as voice
# and pull word starts into the pause. The silence line follows the recording: its 10th-percentile
# frame level + 3 dB, never below -44 (quiet rooms unchanged) and never above -30.
FLOOR_MARGIN = 3.0
DB_LO_MAX = -30.0
START_PUSH_MAX = 0.25  # a start that sits in silence moves forward to the voice onset by at most this
END_TAIL_MAX = 0.35    # never extend a word's end by more than this
START_PULL_MAX = 0.20  # after a break, pull a word's start back to the voice onset by at most this

# MMS_FA only knows a-z and apostrophe. Fold everything else onto that.
_MAP = {"ä": "a", "ö": "o", "ü": "u", "ß": "ss", "æ": "ae", "ø": "o", "œ": "oe", "ð": "d", "þ": "th"}


def romanize(word):
    w = word.lower()
    w = "".join(_MAP.get(c, c) for c in w)
    w = unicodedata.normalize("NFKD", w)
    w = "".join(c for c in w if not unicodedata.combining(c))
    w = re.sub(r"[^a-z']", "", w)
    return w


def to_wav16k(src, dst):
    subprocess.run(["ffmpeg", "-v", "error", "-i", src, "-vn", "-ac", "1", "-ar", str(SR),
                    "-c:a", "pcm_s16le", dst, "-y"], check=True)


def read_wav(path):
    w = wave.open(path)
    assert w.getframerate() == SR and w.getnchannels() == 1, "expected 16 kHz mono"
    x = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32768.0
    return x


def energy_db(x):
    hop = int(SR * HOP)
    f = x[:len(x) // hop * hop].reshape(-1, hop)
    return 20 * np.log10(np.sqrt((f ** 2).mean(1) + 1e-12))


def align(x, words):
    import torch, torchaudio
    torch.hub.set_dir(os.path.join(KIT, "models", "torch"))
    bundle = torchaudio.pipelines.MMS_FA
    model = bundle.get_model(with_star=False).eval()
    tokenizer = bundle.get_tokenizer()
    aligner = bundle.get_aligner()
    roman = [romanize(w) for w in words]
    # a token with no letters (a lone dash, a number) cannot be aligned; give it
    # a placeholder so indices stay parallel, then time it from its neighbours
    keep = [i for i, r in enumerate(roman) if r]
    wav = torch.from_numpy(x).unsqueeze(0)
    with torch.inference_mode():
        emission, _ = model(wav)
        spans = aligner(emission[0], tokenizer([roman[i] for i in keep]))
    ratio = wav.size(1) / emission.size(1) / SR      # seconds per emission frame
    out = [None] * len(words)
    for i, sp in zip(keep, spans):
        out[i] = [sp[0].start * ratio, sp[-1].end * ratio]
    for i in range(len(words)):                       # placeholders
        if out[i] is None:
            prev_end = out[i - 1][1] if i > 0 and out[i - 1] else 0.0
            nxt = next((out[j][0] for j in range(i + 1, len(words)) if out[j]), prev_end + 0.2)
            out[i] = [prev_end, max(prev_end, nxt)]
    return out


def refine_ends(times, db):
    """CTC fires a token once the sound is unmistakable, so a raw start sits a
    few frames into the word and a raw end sits inside it. Two audio-true fixes:
    after a break, pull the start back to where the voice actually rises; and
    extend each end through the frames where the voice is still sounding, never
    into the next word and never more than END_TAIL_MAX."""
    n = len(times)
    for i in range(n):
        a = times[i][0]
        prev_end = times[i - 1][1] if i > 0 else 0.0
        if a - prev_end > 0.10:
            f = int(a / HOP)
            lo = max(prev_end, a - START_PULL_MAX)
            while (f - 1) * HOP >= lo and f - 1 >= 0 and db[f - 1] > DB_LO:
                f -= 1
            times[i][0] = f * HOP
        # a start that lands in silence (CTC fired early in a pause) moves forward to the voice onset
        a = times[i][0]
        f = int(a / HOP)
        if f < len(db) and db[f] <= DB_LO:
            stop = min(len(db), int((a + START_PUSH_MAX) / HOP), int((times[i][1] - 0.05) / HOP))
            g = next((k for k in range(f, stop) if db[k] > DB_LO), None)
            if g is not None:
                times[i][0] = g * HOP
    for i, (a, b) in enumerate(times):
        limit = times[i + 1][0] if i + 1 < n else b + END_TAIL_MAX
        limit = min(limit, b + END_TAIL_MAX)
        f = int(b / HOP)
        while (f + 1) * HOP <= limit and f < len(db) and db[f] > DB_LO:
            f += 1
        times[i][1] = round(max(b, f * HOP), 3)
        times[i][0] = round(a, 3)
    return times


def checks(times, raw, words, db):
    """Numbers a reviewer can refute. Silent-start words must be 0.
    `raw` is the alignment before the end/start refinement: its spans are tight,
    so speech that no word covers is still visible there."""
    voiced = db > DB_LO
    silent_start = []
    for i, (a, _) in enumerate(times):
        f = min(int(a / HOP), len(voiced) - 1)
        win = voiced[max(0, f - 3): f + 6]           # 90 ms around the onset
        if not win.any():
            silent_start.append({"i": i, "word": words[i], "start": a})
    # speech with no word on it: the text is missing a word there (a filler
    # "ja", a repeated word) and its neighbours have been stretched to cover it
    covered = np.zeros(len(voiced), bool)
    for a, b in raw:
        covered[int(a / HOP): int(b / HOP) + 1] = True
    orphan, run_start = [], None
    for f in range(len(voiced)):
        on = voiced[f] and not covered[f]
        if on and run_start is None:
            run_start = f
        elif not on and run_start is not None:
            if (f - run_start) * HOP >= 0.22:
                after = next((words[i] for i, (a, _) in enumerate(times) if a >= f * HOP), "(end)")
                orphan.append({"from": round(run_start * HOP, 2), "to": round(f * HOP, 2), "before_word": after})
            run_start = None
    durs = [b - a for a, b in times]
    gaps = [round(times[i + 1][0] - times[i][1], 3) for i in range(len(times) - 1)]
    return {
        "words": len(words),
        "words_starting_in_silence": silent_start,
        "speech_without_a_word": orphan,
        "duration_min": round(min(durs), 3), "duration_median": round(float(np.median(durs)), 3),
        "duration_max": round(max(durs), 3),
        "breaks_over_0.30s": sum(1 for g in gaps if g > 0.30),
        "monotonic": all(times[i][0] <= times[i + 1][0] for i in range(len(times) - 1)),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--audio", required=True, help="wav, mp4, mov, m4a: anything ffmpeg reads")
    ap.add_argument("--text", required=True, help="corrected transcript, plain text")
    ap.add_argument("--out", required=True)
    ap.add_argument("--lang", default="de", help="informational only, MMS_FA is language agnostic")
    a = ap.parse_args()

    text = open(a.text, encoding="utf-8").read()
    words = text.split()
    if not words:
        sys.exit("empty text")
    with tempfile.TemporaryDirectory() as tmp:
        wav = os.path.join(tmp, "a.wav")
        to_wav16k(a.audio, wav)
        x = read_wav(wav)
    db = energy_db(x)
    global DB_LO
    DB_LO = float(min(DB_LO_MAX, max(DB_LO, np.percentile(db, 10) + FLOOR_MARGIN)))
    raw = align(x, words)
    times = refine_ends([list(t) for t in raw], db)
    chk = checks(times, raw, words, db)
    chk["silence_line_db"] = round(DB_LO, 1)
    json.dump({"audio": os.path.abspath(a.audio), "lang": a.lang,
               "words": [{"word": w, "start": t[0], "end": t[1]} for w, t in zip(words, times)],
               "checks": chk},
              open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    bad = chk["words_starting_in_silence"]
    orphan = chk["speech_without_a_word"]
    print("%s: %d words, median %.2fs, %d breaks >0.30s, %d start in silence (silence line %.1f dB)"
          % (os.path.basename(a.out), chk["words"], chk["duration_median"], chk["breaks_over_0.30s"], len(bad), DB_LO))
    for b in bad[:8]:
        print("  SILENT START  %6.2fs  %s   <-- word in the text that is not said here?" % (b["start"], b["word"]))
    for o in orphan[:8]:
        print("  SPEECH, NO WORD  %6.2f-%6.2fs before '%s'   <-- a word missing from the text?"
              % (o["from"], o["to"], o["before_word"]))
    if orphan:
        print("  (a stretched syllable or a breath also trips this: cut that window and transcribe it alone before editing the text)")
    if bad:
        sys.exit(2)


if __name__ == "__main__":
    main()
