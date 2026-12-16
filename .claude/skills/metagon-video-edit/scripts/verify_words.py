#!/usr/bin/env python3
"""Independent check of a words.json: never grade your own sync.

Cuts the audio at the aligned times and lets whisper transcribe each piece on
its own, with no context. Two levels:

  phrases  : every run of words between breaks over 0.30 s. A right cut comes
             back as those words. A word from the NEIGHBOURING phrase in the
             result means the break is in the wrong place.
  windows  : 2-word windows inside long phrases. Whisper is unreliable on a
             half-second snippet (it invents words), so only one thing counts:
             does the result contain the word BEFORE or AFTER the window? That
             is a boundary leak. Anything else it makes up is noise.

  .venv/bin/python .claude/skills/metagon-video-edit/scripts/verify_words.py clip.wav words.json [de|en]
"""
import json, os, re, subprocess, sys, tempfile

wav, wj = sys.argv[1], sys.argv[2]
KIT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../../.."))   # the metagon-video-kit folder
MODEL = os.path.join(KIT, "models", "ggml-large-v3-turbo.bin")
LANG = sys.argv[3] if len(sys.argv) > 3 else "de"
ws = json.load(open(wj, encoding="utf-8"))["words"]


def norm(t):
    return re.sub(r"[^a-zäöüß ]", "", t.lower()).split()


def whisper(a, b, tmp):
    p = os.path.join(tmp, "s.wav")
    subprocess.run(["ffmpeg", "-v", "error", "-ss", "%.3f" % max(0, a), "-t", "%.3f" % (b - a), "-i", wav,
                    "-af", "apad=pad_dur=0.4,adelay=300|300", p, "-y"], check=True)
    r = subprocess.run(["whisper-cli", "-m", MODEL, "-f", p, "-l", LANG, "-np", "-nt"],
                       capture_output=True, text=True)
    return norm(r.stdout)


phr, cur = [], [0]
for i in range(1, len(ws)):
    if ws[i]["start"] - ws[i - 1]["end"] > 0.30:
        phr.append(cur); cur = []
    cur.append(i)
phr.append(cur)


def leaked(got, exp, i0, i1):
    """words next to the window that turned up in the result"""
    nb = set()
    if i0 > 0: nb |= set(norm(ws[i0 - 1]["word"]))
    if i1 + 1 < len(ws): nb |= set(norm(ws[i1 + 1]["word"]))
    return sorted((set(got) & nb) - set(exp))


exact = leaks = tot = 0
with tempfile.TemporaryDirectory() as tmp:
    print("== phrases, cut at the aligned breaks")
    for idx in phr:
        exp = norm(" ".join(ws[i]["word"] for i in idx))
        a, b = ws[idx[0]]["start"], ws[idx[-1]]["end"]
        got = whisper(a - 0.03, b + 0.03, tmp)
        lk = leaked(got, exp, idx[0], idx[-1]); tot += 1
        exact += got == exp; leaks += bool(lk)
        tag = "LEAK " if lk else ("OK   " if got == exp else "ok~  ")
        print("%s%6.2f-%6.2f  %s" % (tag, a, b, " ".join(exp)) + ("" if got == exp else "\n       whisper: " + " ".join(got)))
    print("== 2-word windows inside long phrases")
    for idx in phr:
        if len(idx) < 6:
            continue
        for k in (2, len(idx) // 2, len(idx) - 3):
            i, j = idx[k], idx[k + 1]
            exp = norm(ws[i]["word"] + " " + ws[j]["word"])
            a, b = ws[i]["start"], ws[j]["end"]
            got = whisper(a - 0.02, b + 0.02, tmp)
            lk = leaked(got, exp, i, j); tot += 1
            exact += got == exp; leaks += bool(lk)
            tag = "LEAK " if lk else ("OK   " if got == exp else "ok~  ")
            print("%s%6.2f-%6.2f  %s" % (tag, a, b, " ".join(exp)) + ("" if got == exp else "   whisper: " + " ".join(got)))
print("RESULT: %d pieces, %d exact, %d with a neighbour word leaking in (this is the number that matters, want 0)"
      % (tot, exact, leaks))
sys.exit(1 if leaks else 0)
