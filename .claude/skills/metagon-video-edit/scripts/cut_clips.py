#!/usr/bin/env python3
"""Cut one clip out of a long recording and burn word-by-word subtitles on it.

Times come from the forced aligner (align_words.py), never from whisper. This
script refuses to run without them, because every attempt to time captions from
whisper's own timestamps has failed (see the skill).

  .venv/bin/python .claude/skills/metagon-video-edit/scripts/cut_clips.py --project RUNDIR --clip 3
  ... --project RUNDIR --clip 3 --audio        writes audio/NN.wav for the times in clips.json, nothing else
  ... --project RUNDIR --clip 3 --style clean --from 10.5 --to 20.5 --no-inserts

RUNDIR layout:
  project.json          source video, frame size, safe zone, style file, insert folder
  styles.json           named type styles
  clips.json            [{n, slug, start "M:SS.s", end "M:SS.s", crop_x}, ...]  crop_x 0 left .. 1 right, default 0.5
  text-NN.txt           what is said in clip NN, corrected
  audio/NN.wav          16 kHz mono cut of clip NN, made with --audio
  words/NN-fa.json      output of align_words.py for that audio and that text
  inserts-NN.json       [{file, crop_x, in, out, why}], optional; file is a path inside RUNDIR, crop_x as above
  out/                  renders land here
"""
import argparse, json, os, subprocess, sys, tempfile, wave
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../assets")


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    # "Failed initializing" is a word overlay that could not start: ffmpeg still exits 0 and
    # simply draws nothing for that word.
    if r.returncode or "Failed initializing" in (r.stderr or ""):
        sys.exit("FAILED: %s\n%s" % (" ".join(cmd[:8]), (r.stderr or "")[-1600:]))
    return r


def clock(s):
    """'H:MM:SS.s', 'M:SS.s' or plain seconds."""
    t = 0.0
    for part in str(s).split(":"):
        t = t * 60 + float(part.replace(",", "."))
    return t


def clip_sound(src, start, dur):
    return subprocess.run(["ffmpeg", "-v", "error", "-ss", "%.3f" % start, "-t", "%.3f" % dur, "-i", src,
                           "-ac", "1", "-ar", "16000", "-f", "s16le", "-"], capture_output=True).stdout


def source_info(src):
    """Length in seconds and the frame rate to deliver: 25 and 50 give 25, 30 and 60 give 30. Mixing them stutters."""
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=r_frame_rate:format=duration", "-of", "json", src], capture_output=True, text=True)
    if r.returncode:
        sys.exit("STOP: cannot read %s\n%s" % (src, r.stderr.strip()))
    j = json.loads(r.stdout)
    a, b = j["streams"][0]["r_frame_rate"].split("/")
    fps = float(a) / float(b)
    while fps > 31:
        fps /= 2
    return float(j["format"]["duration"]), (round(fps) if abs(fps - round(fps)) < 0.02 else round(fps, 3)) if fps > 22 else 30


class Look:
    """Type style plus the frame it has to stay inside."""

    def __init__(self, proj, style):
        self.W, self.H = proj["frame"]["w"], proj["frame"]["h"]
        s = proj["safe"]
        if not (0 <= s["left"] < s["right"] <= self.W and 0 <= s["top"] < s["bottom"] <= self.H):
            sys.exit("STOP: 'safe' in project.json does not fit inside 'frame' %dx%d" % (self.W, self.H))
        self.top, self.bottom, self.left, self.right = s["top"], s["bottom"], s["left"], s["right"]
        self.st = style
        self.font = os.path.join(ASSETS, style["font"])   # a full path also works: join keeps it
        self.line_space = style.get("line_space", 1.34)
        self.text_rgb = tuple(style.get("text_rgb", [255, 255, 255]))
        self.stroke_rgb = tuple(style.get("stroke_rgb", [0, 0, 0]))
        self.stroke_a = style.get("stroke_a", 190)
        self.stroke_w = style.get("stroke_w", 3)
        self.halo_a, self.halo_blur = style.get("halo_a", 165), style.get("halo_blur", 16)
        self.shadow_a = style.get("shadow_a", 155)
        self.shadow_blur, self.shadow_dy = style.get("shadow_blur", 6), style.get("shadow_dy", 6)
        self.pad = style.get("pad", 55)
        self.plate = style.get("plate")
        self.caps = style.get("caps", False)
        self.track = style.get("track", 0)
        self.size = style["size"]
        # "phrase": N shows up to N words at once on one plate, spoken words in text_rgb and
        # the rest in ghost_rgb. Absent = one word.
        self.phrase = style.get("phrase", 0)
        self.ghost_rgb = tuple(style.get("ghost_rgb", [150, 150, 150]))
        # names that must never be split across two boxes, e.g. "New York City"
        self.keep_together = [k.split() for k in style.get("keep_together", [])]
        # short words that should open the next box instead of dangling at the end of one
        self.carry = {w.lower() for w in style.get("carry", [])}
        # longest line in px before a phrase wraps; default = the full safe width minus padding
        self.max_line = style.get("max_line", self.right - self.left - 2 * 28)
        self._fc = {}

    def wrap(self, words):
        """Fewest lines (1-3) in which every line fits max_line, never breaking inside a
        keep_together name; among those, the one with the fewest one-word lines, then the
        fewest lines ending on a carry word, then the shortest longest line."""
        import itertools
        f = self._font(self.size)
        d = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
        w_ = lambda a, b: d.textlength(" ".join(words[a:b]), font=f)
        n_ = len(words)
        inside = set()
        for nm in self.keep_together:
            for s0 in range(n_ - len(nm) + 1):
                if [w.rstrip("?!") for w in words[s0:s0 + len(nm)]] == nm:
                    inside.update(range(s0 + 1, s0 + len(nm)))
        cuts_ok = [c for c in range(1, n_) if c not in inside]
        for k in (1, 2, 3):
            best = None
            for cuts in itertools.combinations(cuts_ok, k - 1):
                edges = (0,) + cuts + (n_,)
                spans = list(zip(edges, edges[1:]))
                widest = max(w_(a, b) for a, b in spans)
                if widest > self.max_line:
                    continue
                score = (sum(1 for a, b in spans if b - a == 1) if len(spans) > 1 else 0,
                         sum(1 for a, b in spans[:-1] if words[b - 1].lower() in self.carry), widest)
                if best is None or score < best[0]:
                    best = (score, edges)
            if best:
                e = best[1]
                return [list(range(a, b)) for a, b in zip(e, e[1:])]
        return [list(range(n_))]          # a single word wider than max_line: keep it whole

    def _font(self, size):
        if size not in self._fc:
            self._fc[size] = ImageFont.truetype(self.font, size)
        return self._fc[size]

    def _measure(self, d, word, f):
        if not self.track:
            bb = d.textbbox((0, 0), word, font=f)
            return bb[2] - bb[0], bb
        w = sum(d.textbbox((0, 0), c, font=f)[2] for c in word) + self.track * f.size * (len(word) - 1)
        return w, d.textbbox((0, 0), word, font=f)

    def _draw(self, d, x, y, word, f, **kw):
        if not self.track:
            d.text((x, y), word, font=f, **kw)
            return
        for c in word:
            d.text((x, y), c, font=f, **kw)
            x += d.textbbox((0, 0), c, font=f)[2] + self.track * f.size

    def word_png(self, word, path):
        """One word as a tight RGBA png. Returns (x, y). Asserts the safe zone."""
        if self.caps:
            word = word.upper()
        probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
        size = self.size
        while size > 40:
            f = self._font(size)
            tw, bb = self._measure(probe, word, f)
            if tw <= self.right - self.left:
                break
            size -= 3
        th = int(size * self.line_space)
        Wp, Hp = int(tw) + 2 * self.pad, th + 2 * self.pad

        txt = Image.new("RGBA", (Wp, Hp), (0, 0, 0, 0))
        d = ImageDraw.Draw(txt)
        self._draw(d, self.pad - bb[0], self.pad, word, f, fill=self.text_rgb + (255,),
                   stroke_width=self.stroke_w, stroke_fill=self.stroke_rgb + (self.stroke_a,),
                   anchor="la")
        alpha = txt.getchannel("A")

        def dark(a_scale, blur, dy):
            m = alpha.point(lambda a: int(a * a_scale / 255)).filter(ImageFilter.GaussianBlur(blur))
            layer = Image.merge("RGBA", (Image.new("L", (Wp, Hp), 0),) * 3 + (m,))
            sh = Image.new("RGBA", (Wp, Hp), (0, 0, 0, 0))
            sh.paste(layer, (0, dy))
            return sh

        if self.plate:
            base = Image.new("RGBA", (Wp, Hp), (0, 0, 0, 0))
            ImageDraw.Draw(base).rectangle(
                [self.pad - 26, self.pad - 14, self.pad + tw + 26, self.pad + th + 4],
                fill=tuple(self.plate))
            out = Image.alpha_composite(base, txt)
        else:
            off = Image.alpha_composite(dark(self.halo_a, self.halo_blur, 0),
                                        dark(self.shadow_a, self.shadow_blur, self.shadow_dy))
            out = Image.alpha_composite(off, txt)
        out.save(path)

        x, y = (self.W - Wp) // 2, self.bottom - th - self.pad
        ink = (x + self.pad, y + self.pad, x + self.pad + tw, y + self.pad + th)
        assert ink[0] >= self.left and ink[2] <= self.right, "'%s' leaves the safe zone" % word
        assert ink[1] >= self.top and ink[3] <= self.bottom, "'%s' leaves the safe zone" % word
        return x, y


    def phrase_png(self, key, path):
        """A whole phrase on one plate; words before index k are 'spoken'. Every state of
        one phrase has the same size, so the plate never jumps while the words light up.
        Wraps with wrap(): a new line once a line would pass max_line."""
        words, k = key
        f = self._font(self.size)
        d = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
        sp = d.textlength(" ", font=f)
        lines = self.wrap(list(words))
        th = int(self.size * 1.25)
        lw = [d.textlength(" ".join(words[j] for j in ln), font=f) for ln in lines]
        padx, pady = 28, 20
        Wp, Hp = int(max(lw)) + 2 * padx, th * len(lines) + 2 * pady
        r = self.st.get("radius", 0)       # rounded plate corners in px; 0 = square (default)
        img = Image.new("RGBA", (Wp, Hp), tuple(self.plate) if self.plate and not r else (0, 0, 0, 0))
        dr = ImageDraw.Draw(img)
        if self.plate and r:
            dr.rounded_rectangle([0, 0, Wp - 1, Hp - 1], radius=r, fill=tuple(self.plate))
        for li, ln in enumerate(lines):
            x = (Wp - lw[li]) / 2
            for j in ln:
                dr.text((x, pady + li * th + 2), words[j], font=f,
                        fill=(self.text_rgb if j < k else self.ghost_rgb) + (255,),
                        **({} if self.plate else {"stroke_width": self.stroke_w,
                                                  "stroke_fill": self.stroke_rgb + (self.stroke_a,)}))
                x += d.textlength(words[j], font=f) + sp
        if not self.plate:
            # no plate: soft halo and drop shadow under the words, as word_png does
            alpha = img.getchannel("A")
            def dark(a_scale, blur, dy):
                m = alpha.point(lambda a: int(a * a_scale / 255)).filter(ImageFilter.GaussianBlur(blur))
                sh = Image.new("RGBA", (Wp, Hp), (0, 0, 0, 0))
                sh.paste(Image.merge("RGBA", (Image.new("L", (Wp, Hp), 0),) * 3 + (m,)), (0, dy))
                return sh
            img = Image.alpha_composite(Image.alpha_composite(dark(self.halo_a, self.halo_blur, 0),
                                                              dark(self.shadow_a, self.shadow_blur, self.shadow_dy)), img)
        img.save(path)
        x, y = (self.W - Wp) // 2, self.bottom - Hp
        assert x >= self.left and x + Wp <= self.right, "phrase leaves the safe zone: %s" % " ".join(words)
        assert y >= self.top, "phrase leaves the safe zone: %s" % " ".join(words)
        return x, y


MIN_DUR, HOLD_GAP, TAIL = 0.13, 0.30, 0.16
EDGE_PUNCT = ",;:."


def shown_word(word):
    """Punctuation at the edge of a word is punctuation and is dropped. A dot
    INSIDE a word belongs to the word: node.js, 3.5."""
    return word.strip(EDGE_PUNCT)


def cues_from_alignment(proj_dir, n, words, dur):
    """Hold each word until the next starts. A break over HOLD_GAP clears the
    screen; the last word before it holds only TAIL into the break."""
    p = os.path.join(proj_dir, "words", "%02d-fa.json" % n)
    if not os.path.exists(p):
        sys.exit("no %s.\nRun align_words.py first: the times must come from the aligner,\n"
                 "never from whisper's own timestamps." % p)
    fa = json.load(open(p, encoding="utf-8"))["words"]
    if [w["word"] for w in fa] != words:
        sys.exit("%s was aligned from a different text than text-%02d.txt.\n"
                 "Re-run align_words.py before rendering." % (os.path.basename(p), n))
    out = []
    shown = [i for i, w in enumerate(fa) if shown_word(w["word"])]
    for k, i in enumerate(shown):
        w = fa[i]
        a, own_end = w["start"], w["end"]
        last = k + 1 == len(shown)
        nxt = dur if last else fa[shown[k + 1]]["start"]
        b = own_end + TAIL if last else (nxt if nxt - own_end <= HOLD_GAP + 1e-6
                                         else min(own_end + TAIL, nxt))
        # The MIN_DUR floor must never reach into the next word. Two words on
        # screen at once is the one thing this look does not allow, and before
        # this cap it happened on every word shorter than MIN_DUR.
        b = min(max(b, a + MIN_DUR), dur, nxt)
        out.append((round(a, 3), round(b, 3), shown_word(w["word"])))
    return out


CLAUSE_END = ",;:.?!"
FLASH = 0.20           # one-word look: shorter than this is unreadable on its own


def phrase_cues(proj_dir, n, cues, most, look=None, edges=()):
    """Group word cues into phrases of at most `most` words. A new phrase starts after a
    clause mark and after any pause that cleared the screen, so a phrase never goes blank
    halfway. Names in look.keep_together and a number with its next word ("50 people")
    are never split; a box breaks BEFORE a name that will not fit. Short look.carry words
    open the next box instead of dangling. A lone word folds into a neighbour unless a pause
    or a sentence end separates them."""
    fa = json.load(open(os.path.join(proj_dir, "words", "%02d-fa.json" % n), encoding="utf-8"))["words"]
    raw = [w["word"] for w in fa if shown_word(w["word"])]
    assert len(raw) == len(cues), "phrase grouping lost track of the words"
    words = [c[2] for c in cues]
    keep = look.keep_together if look else []
    carry = look.carry if look else set()

    bare = [w.rstrip("?!") for w in words]    # "City!" still matches the name "New York City"

    def name_at(i):        # length of a keep_together name starting at word i, else 0
        for k in keep:
            if bare[i:i + len(k)] == k:
                return len(k)
        return 0

    def glued(i):          # True when word i and word i+1 belong together
        return name_glued(i) or flash(i) or (i + 1 < len(words) and backflash(i + 1))

    def name_glued(i):     # a number and its next word, or two words of one keep_together name
        if i + 1 >= len(words):
            return False
        if words[i].isdigit():
            return True
        for k in keep:
            for j in range(len(k) - 1):
                if i - j >= 0 and bare[i - j:i - j + len(k)] == k:
                    return True
        return False

    def flash(i):          # one word per box: a word shorter than FLASH on screen rides with
        # the next one instead of flashing for two frames
        # never across a sentence end: that can be two speakers
        return (most == 1 and i + 1 < len(words) and raw[i][-1:] not in ".?!"
                and cues[i][1] - cues[i][0] < FLASH and cues[i][1] >= cues[i + 1][0] - 1e-6)

    def backflash(i):      # a short word that ENDS a sentence rides with the word before it
        # never with the next sentence
        return (most == 1 and i >= 1 and raw[i][-1:] in ".?!" and raw[i - 1][-1:] not in ".?!"
                and cues[i][1] - cues[i][0] < FLASH and cues[i - 1][1] >= cues[i][0] - 1e-6)

    def pause(i):          # a pause before word i clears the screen
        return cues[i - 1][1] < cues[i][0] - 1e-6

    def sentence_end(i):   # the word before i ends a sentence
        return raw[i - 1][-1:] in ".?!"

    def edge(i):           # a lift window starts or ends between word i-1 and word i
        return any(cues[i - 1][0] < e <= cues[i][0] for e in edges)

    def hard_break(i):
        return pause(i) or raw[i - 1][-1:] in CLAUSE_END or edge(i)

    groups, cur = [], []
    for i in range(len(cues)):
        if cur and (not glued(i - 1) or edge(i) or (not name_glued(i - 1) and flash(i - 1) and len(cur) >= 2 and not backflash(i))):
            nm = name_at(i)
            too_tall = look is not None and len(look.wrap([words[j] for j in cur] + words[i:i + max(1, nm)])) > 2
            if hard_break(i) or len(cur) >= most or (nm and len(cur) + nm > most) or too_tall:
                moved = []
                if not hard_break(i):          # carry trailing short words forward
                    while len(cur) > 1 and words[cur[-1]].lower() in carry and not glued(cur[-1] - 1):
                        moved.insert(0, cur.pop())
                groups.append(cur); cur = moved
        cur.append(i)
    groups.append(cur)

    def can_fold(first):   # nothing but a comma between two groups
        return not pause(first) and not sentence_end(first) and not edge(first)

    def fits(g):           # the merged box still needs at most two lines
        return look is None or len(look.wrap([words[j] for j in g])) <= 2

    merged = []
    if most == 1:          # one word per box (names stay whole): nothing to fold
        merged = groups
    for g in (groups if most > 1 else []):
        if merged and len(g) == 1 and can_fold(g[0]) and len(merged[-1]) <= most and fits(merged[-1] + g):
            merged[-1] = merged[-1] + g
        elif merged and len(g) == 1 and can_fold(g[0]) and len(merged[-1]) >= 3:
            # the lone word cannot join (two lines are full): hand it the previous box's last
            # word, or last name, instead
            prev = merged[-1]
            take = 1
            while take < len(prev) and glued(prev[-take - 1]):
                take += 1
            if len(prev) - take >= 2 and fits(prev[-take:] + g):
                merged[-1] = prev[:-take]
                merged.append(prev[-take:] + g)
            else:
                merged.append(g)
        else:
            merged.append(g)
    out_groups = []
    for g in merged:
        if most > 1 and out_groups and len(out_groups[-1]) == 1 and can_fold(g[0]) and len(g) <= most and fits(out_groups[-1] + g):
            out_groups[-1] = out_groups[-1] + g
        else:
            out_groups.append(g)

    out = []
    for g in out_groups:
        ws = tuple(cues[i][2] for i in g)
        for k, i in enumerate(g):
            a, b, _ = cues[i]
            out.append((a, b, (ws, k + 1)))
    assert len(out) == len(cues) and all(1 <= len(o[2][0]) <= most + 3 for o in out)
    assert [o[2][0][o[2][1] - 1] for o in out] == words, "a word moved or got lost while grouping"
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True)
    ap.add_argument("--clip", type=int, required=True)
    ap.add_argument("--style", default=None, help="overrides project.json")
    ap.add_argument("--from", dest="t0", type=float, default=0.0)
    ap.add_argument("--to", dest="t1", type=float, default=0.0)
    ap.add_argument("--no-inserts", action="store_true")
    ap.add_argument("--audio", action="store_true", help="only write audio/NN.wav")
    ap.add_argument("--suffix", default="")
    a = ap.parse_args()

    P = os.path.abspath(os.path.expanduser(a.project))
    proj = json.load(open(os.path.join(P, "project.json"), encoding="utf-8"))
    styles = json.load(open(os.path.join(P, proj.get("style_file", "styles.json")), encoding="utf-8"))
    look = Look(proj, styles[a.style or proj["style"]])
    src = None  # set per clip below: a clip may carry its own "source"
    inserts_dir = os.path.join(P, os.path.expanduser(proj.get("inserts_dir", "")))

    clip = [c for c in json.load(open(os.path.join(P, "clips.json"), encoding="utf-8"))
            if c["n"] == a.clip][0]
    src = os.path.join(P, os.path.expanduser(clip.get("source", proj.get("source", ""))))
    length, auto_fps = source_info(src)
    fps = proj.get("fps") or auto_fps
    if clock(clip["end"]) > length + 0.1 or clock(clip["end"]) <= clock(clip["start"]):
        sys.exit("STOP: clip %d ends at %s, the video is %.1f s long" % (a.clip, clip["end"], length))
    wav = os.path.join(P, "audio", "%02d.wav" % a.clip)
    sound = clip_sound(src, clock(clip["start"]), clock(clip["end"]) - clock(clip["start"]))
    if not sound:
        sys.exit("STOP: no sound in %s" % src)
    if a.audio:
        os.makedirs(os.path.dirname(wav), exist_ok=True)
        os.makedirs(os.path.join(P, "words"), exist_ok=True)
        with wave.open(wav, "wb") as f:
            f.setnchannels(1); f.setsampwidth(2); f.setframerate(16000); f.writeframes(sound)
        return print(wav)
    # Moved start or end, other source: old word times would be burned in and every check would still pass.
    if not os.path.exists(wav):
        sys.exit("STOP: no %s. Run with --audio first" % wav)
    with wave.open(wav, "rb") as f:
        if f.readframes(f.getnframes()) != sound:
            sys.exit("STOP: %s is not the sound of this clip any more (start, end or source changed).\n"
                     "Run again: --audio, the text, align_words.py." % os.path.basename(wav))
    fa = os.path.join(P, "words", "%02d-fa.json" % a.clip)
    if os.path.exists(fa) and os.path.getmtime(fa) < os.path.getmtime(wav):
        sys.exit("STOP: %s is older than the sound. Run align_words.py again" % os.path.basename(fa))
    words = open(os.path.join(P, "text-%02d.txt" % a.clip), encoding="utf-8").read().split()
    start, full = clock(clip["start"]), clock(clip["end"]) - clock(clip["start"])
    cues = cues_from_alignment(P, a.clip, words, full)
    lf = os.path.join(P, "lift-%02d.json" % a.clip)
    lifts = json.load(open(lf, encoding="utf-8")) if os.path.exists(lf) else []
    if look.phrase:
        d = ImageDraw.Draw(Image.new("RGBA", (10, 10)))       # a very long word makes the type of the whole clip smaller
        while look.size > 40 and max(d.textlength(c[2], font=look._font(look.size)) for c in cues) > look.max_line:
            look.size -= 2
        if max(d.textlength(c[2], font=look._font(look.size)) for c in cues) > look.max_line:
            sys.exit("STOP: one word is too long for a line. Use the style 'plate', or split the word in the text")
        # breaks-NN.json: [seconds] forces a new box at the first word at or after each time,
        # without moving anything.
        bf = os.path.join(P, "breaks-%02d.json" % a.clip)
        breaks = json.load(open(bf, encoding="utf-8")) if os.path.exists(bf) else []
        cues = phrase_cues(P, a.clip, cues, look.phrase, look,
                           edges=[e for L in lifts for e in (L["from"], L["to"])] + breaks)

    t0, t1 = a.t0, (a.t1 or full)
    dur = t1 - t0
    cues = [(max(0.0, x - t0), min(y - t0, dur), w) for x, y, w in cues if y > t0 and x < t1]
    kept = []              # a cue of 0.05 s or less is not drawn; the cue right before it holds on
    for c in cues:         # instead, so the screen never goes blank for a frame
        if c[1] - c[0] > 0.05 or not kept:
            kept.append(c)
        elif abs(kept[-1][1] - c[0]) < 1e-3:
            kept[-1] = (kept[-1][0], c[1], kept[-1][2])
    cues = kept

    ins = []
    f = os.path.join(P, "inserts-%02d.json" % a.clip)
    if not a.no_inserts and os.path.exists(f):
        ins = [dict(p, **{"in": p["in"] - t0, "out": p["out"] - t0})
               for p in json.load(open(f, encoding="utf-8")) if p["out"] > t0 and p["in"] < t1]

    outdir = os.path.join(P, "out")
    os.makedirs(outdir, exist_ok=True)
    out = os.path.join(outdir, "%02d-%s%s.mp4" % (clip["n"], clip["slug"], a.suffix))

    W, H = look.W, look.H

    def fill(cx):          # fill the frame, then cut the sides at cx (0 left .. 1 right): one fixed crop, no movement
        return ("scale=%d:%d:force_original_aspect_ratio=increase:flags=lanczos,crop=%d:%d:(iw-%d)*%.4f:(ih-%d)/2,setsar=1"
                % (W, H, W, H, W, cx, H))

    with tempfile.TemporaryDirectory() as tmp:
        ph = []
        for i, p in enumerate(ins):
            q = os.path.join(tmp, "i%d.jpg" % i)
            pic = os.path.join(inserts_dir, p["file"])
            if pic.lower().endswith((".heic", ".heif")):          # iPhone photo: ffmpeg reads only a tile of it
                run(["sips", "-s", "format", "png", pic, "--out", q + ".png"]); pic = q + ".png"
            run(["ffmpeg", "-v", "error", "-i", pic, "-vf", fill(float(p.get("crop_x", 0.5))), "-frames:v", "1", q, "-y"])
            ph.append(q)

        seen, items = {}, []
        for ca, cb, w in cues:
            if w not in seen:
                q = os.path.join(tmp, "w%03d.png" % len(seen))
                seen[w] = (q,) + (look.phrase_png(w, q) if look.phrase else look.word_png(w, q))
            p, x, y = seen[w]
            items.append((p, x, y, ca, cb))
        # lift-NN.json: [{from, to, bottom, why}] moves the box so its bottom sits at `bottom`.
        # Decided per PHRASE by where the phrase starts. The window edges also force a box
        # break in phrase_cues, so a box never changes position mid-phrase; a lifted state is
        # cut at `to` and not redrawn low.
        if lifts:
            keys = [c[2] for c in cues]
            lifted, phrase_start = [], None
            for j, (p, x, y, ca, cb) in enumerate(items):
                if phrase_start is None or not (look.phrase and keys[j][1] > 1):
                    phrase_start = ca
                L = next((L for L in lifts if L["from"] - t0 <= phrase_start < L["to"] - t0), None)
                if L is None or ca >= L["to"] - t0:
                    lifted.append((p, x, y, ca, cb)); continue
                y2 = y - (look.bottom - L["bottom"])
                assert y2 >= look.top, "lifted box leaves the safe zone"
                lifted.append((p, x, y2, ca, min(cb, L["to"] - t0)))
            items = lifted
        pngs = sorted({it[0] for it in items})
        pidx = {p: i for i, p in enumerate(pngs)}

        # Frame rate in the graph, not only as the output -r: on a 59.94 fps phone source "-r 30" alone
        # showed each picture 50 ms after its sound; fps=30 keeps offset 0.
        parts, prev, idx = ["[0:v]fps=%s,%s[v0]" % (fps, fill(float(clip.get("crop_x", 0.5))))], "v0", 1
        for p in ins:
            lbl = "p%d" % idx
            parts.append("[%s][%d:v]overlay=0:0:enable='between(t\\,%.2f\\,%.2f)'[%s]"
                         % (prev, idx, max(0, p["in"]), p["out"], lbl))
            prev = lbl; idx += 1
        base = idx
        for i, (p, x, y, ca, cb) in enumerate(items):
            lbl = "c%d" % i if i < len(items) - 1 else "vout"
            # Half-open [start, end): two words that abut are never both drawn, and no
            # frame falls between them. An inclusive between() leaves a gap: one blank frame.
            parts.append("[%s][%d:v]overlay=%d:%d:enable='gte(t\\,%.3f)*lt(t\\,%.3f)'[%s]"
                         % (prev, base + pidx[p], x, y, ca, cb, lbl))
            prev = lbl
        fg = os.path.join(tmp, "fg.txt")
        open(fg, "w").write(";".join(parts))

        cmd = ["ffmpeg", "-v", "error", "-ss", "%.3f" % (start + t0), "-t", "%.3f" % dur, "-i", src]
        for p in ph + pngs:
            cmd += ["-threads", "1", "-i", p]   # one decoder thread per image, not one per core
        # One filter thread: each overlay otherwise starts its own pixel-format converter threads,
        # and a long clip hits macOS's limit of threads per process and drops words silently.
        cmd += ["-filter_complex_threads", "1",
                "-/filter_complex", fg, "-map", "[vout]", "-map", "0:a",
                "-c:v", "libx264", "-crf", "19", "-preset", "medium",
                "-pix_fmt", "yuv420p", "-r", str(fps),
                "-af", "loudnorm=I=%s:TP=-1.5:LRA=11" % proj.get("lufs", -14),
                "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
                "-movflags", "+faststart", out, "-y"]
        run(cmd)
    print("%s  [%s] %d words, %d inserts, %s fps" % (os.path.basename(out), a.style or proj["style"],
                                                     len(cues), len(ins), fps))


main()
