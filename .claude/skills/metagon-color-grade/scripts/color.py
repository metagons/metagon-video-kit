#!/usr/bin/env python3
"""Colour grading for camera footage: measure, match, preview, grade, check. Everything runs on this Mac.

  color.py measure CLIP [CLIP ...] [--sheet out.jpg]      numbers per shot, one picture of all clips side by side
  color.py white   CLIP@SEC:X,Y,W,H                       white balance from something that is really white or grey
  color.py match   GRADED_REF@SEC:X,Y,W,H CLIP@SEC:X,Y,W,H   same object, same colour: settings for CLIP
  color.py preview CLIP sheet.jpg [settings]              before | after picture and numbers, nothing rendered
  color.py grade   CLIP OUT.mp4   [settings]              renders, then runs check
  color.py check   CLIP OUT.mp4                           before | after picture and numbers of a finished file

settings:  --look natural   --set ev=-0.05 --set gR=0.95   --shots shots.json
shots.json (only for an already cut video with different light): [{"from": 12.0, "to": 18.4, "set": {"gB": 1.05}}]
X,Y,W,H are pixels of the upright picture. GRADED_REF may be a finished video or a photo.
Settings: gR/gB red and blue gain, ev brightness in stops, bp black point, con contrast, sat colour,
hk/ha where and how strongly highlights are held back (faces not shiny), hue skin tint, sharp sharpening.
"""
import argparse, json, os, subprocess, sys, tempfile
import numpy as np
from PIL import Image, ImageDraw
from scipy.optimize import least_squares

HERE = os.path.dirname(os.path.abspath(__file__))
FACES = os.path.join(HERE, "../../metagon-video-edit/scripts/.face_track")   # Apple Vision, built by setup.sh
LUMA = np.array([0.2126, 0.7152, 0.0722])
# ffmpeg's fast default conversion darkens every frame and roughly doubles pure black
ACC = ":flags=bicubic+accurate_rnd+full_chroma_int+full_chroma_inp"
NORMAL = dict(gR=(.8, 1.25), gB=(.8, 1.25), ev=(-.15, .1), bp=(-.01, .02), con=(.1, .28), sat=(-.1, .1), hue=(-3, 3), sharp=(0, .35))
FACE_UP, SHINE, BLACK_UP, CAST_UP, JUMP = 2.0, 80.0, 1.5, 1.5, 1.5           # limits used by report()


# ---------- the look: one function, used for previews and baked into the LUT for the render
def lin(c): return np.where(c > 0.04045, ((np.clip(c, 0, None) + 0.055) / 1.055) ** 2.4, c / 12.92)
def enc(l): return np.where(l > 0.0031308, 1.055 * np.clip(l, 0, None) ** (1 / 2.4) - 0.055, 12.92 * l)
def ss(a, b, x): t = np.clip((x - a) / (b - a), 0, 1); return t * t * (3 - 2 * t)


def lab(rgb):
    m = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    xyz = lin(rgb) @ m.T / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(np.clip(xyz, 0, None)), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1)


def look(rgb, P):
    l = lin(np.clip(rgb, 0, 1))
    keep = ss(0.88, 0.99, l.max(-1))[..., None]                   # only burned out white (a lamp, a window) stays white
    l = l * (np.array([P["gR"], 1, P["gB"]]) * (1 - keep) + keep)  # white balance in linear light
    Yl = l @ LUMA; g = 2 ** P["ev"]; knee = 0.80                   # brightness with a soft shoulder
    y = Yl * (g + max(1 - g, 0) * ss(0.5, 1, Yl)); top = max(g, 1) - knee   # darker: white stays white, without a hard edge
    y = np.where(y > knee, knee + (1 - knee) * np.tanh((y - knee) / (1 - knee)) / np.tanh(top / (1 - knee)), y)
    l = l * (y / np.maximum(Yl, 1e-6))[..., None]; m = l.max(-1)
    l = np.where((m > 1)[..., None], y[..., None] + (l - y[..., None]) * ((1 - y) / np.maximum(m - y, 1e-6))[..., None], l)
    rgb = enc(np.clip(l, 0, 1)); Y = rgb @ LUMA
    Y1 = np.clip((Y - P["bp"]) / (1 - P["bp"]), 0, 1)              # black point
    s = P["con"] * (Y1 * Y1 * (3 - 2 * Y1) - Y1)                   # gentle S-curve; the deepest tones stay as filmed,
    Y2 = Y1 + np.where(s < 0, s * ss(0.02, 0.22, Y1), s)           #   so black clothes keep their folds
    t = np.clip((Y2 - P["hk"]) / (1 - P["hk"] + 1e-9), 0, 1)       # highlights held back, so faces are not shiny
    Y2 = np.where(Y2 > P["hk"], P["hk"] + (1 - P["hk"]) * (t + P["ha"] * t * t * (t - 1)), Y2)
    k = (np.maximum(Y2, 1e-4) / np.maximum(Y, 1e-4)) ** 0.6
    rgb = Y2[..., None] + (rgb - Y[..., None]) * k[..., None]
    mx, mn = rgb.max(-1), rgb.min(-1); c = mx - mn + 1e-9; R, G, B = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    h = np.where(mx == R, ((G - B) / c) % 6, np.where(mx == G, (B - R) / c + 2, (R - G) / c + 4)) * 60
    skin = ss(2, 8, h) * (1 - ss(19, 23, h)) * ss(0.10, 0.22, c / np.maximum(mx, 1e-4))
    d = (rgb - Y2[..., None]) * (1 + P["sat"] * ss(0.02, 0.10, Y2))[..., None]
    a = np.radians(P["hue"]) * skin[..., None]; n = np.ones(3) / np.sqrt(3)
    d = d * np.cos(a) + np.cross(n, d) * np.sin(a) + n * (d @ n)[..., None] * (1 - np.cos(a))
    return np.clip(Y2[..., None] + d, 0, 1)


def write_cube(path, P, N=65):
    v = np.linspace(0, 1, N); b, g, r = np.meshgrid(v, v, v, indexing="ij")
    out = look(np.stack([r, g, b], -1).reshape(-1, 3), P)
    grey = look(np.linspace(0, 1, 256)[:, None].repeat(3, 1), P) @ LUMA
    if out[0].max() > 0.02 or out[-1].min() < 0.95 or np.any(np.diff(grey) < -1e-4):
        sys.exit("STOP: these settings break the picture (black not black, white not white, or tones flip): %s" % P)
    with open(path, "w") as f:
        f.write("LUT_3D_SIZE %d\n" % N); f.writelines("%.6f %.6f %.6f\n" % tuple(x) for x in out)


# ---------- reading video
def num(f): return float(f.split("/")[0]) / float(f.split("/")[1]) if f and not f.endswith("/0") else 0


def probe(v):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name,width,height,pix_fmt,"
                        "color_space,color_transfer,color_primaries,color_range,r_frame_rate,avg_frame_rate:"
                        "stream_side_data=rotation:format=duration,start_time", "-of", "json", v], capture_output=True, text=True)
    if r.returncode: sys.exit("STOP: cannot read %s\n%s" % (v, r.stderr.strip()))
    j = json.loads(r.stdout); s = next((x for x in j["streams"] if x["codec_type"] == "video"), None)
    if not s: sys.exit("STOP: no picture in %s" % v)
    if s.get("color_transfer") in ("arib-std-b67", "smpte2084") or s.get("color_primaries") == "bt2020":
        sdr = os.path.splitext(v)[0] + "-sdr.mov"
        sys.exit("STOP: this is an HDR video (usual for iPhones). Make a normal copy first, then use that file:\n"
                 '  avconvert --preset PresetHighestQuality --source "%s" --output "%s"' % (v, sdr))
    w, h = s["width"] // 2 * 2, s["height"] // 2 * 2                # video needs even sizes
    if any(abs(int(d.get("rotation", 0))) % 180 == 90 for d in s.get("side_data_list", [])): w, h = h, w
    fps = s["r_frame_rate"] if num(s["r_frame_rate"]) <= 1.2 * (num(s["avg_frame_rate"]) or 1e9) else s["avg_frame_rate"]
    cs = s.get("color_space", "unknown")
    mat = "bt709" if cs == "bt709" or (cs not in ("smpte170m", "bt470bg") and max(w, h) >= 1280) else "bt601"
    rng = "pc" if s.get("color_range") == "pc" or "yuvj" in s.get("pix_fmt", "") else "tv"
    photo = s["codec_name"] in ("mjpeg", "png", "webp", "bmp", "tiff")
    if photo: rng, mat = ("pc", "bt601") if s["codec_name"] == "mjpeg" else ("auto", "auto")
    return dict(w=w, h=h, fps=fps, photo=photo, dur=0 if photo else float(j["format"].get("duration", 0)),
                t0=float(j["format"].get("start_time") or 0), sounds=sum(x["codec_type"] == "audio" for x in j["streams"]),
                to_rgb="scale=in_color_matrix=%s:in_range=%s%s" % (mat, rng, ACC),
                audio=next((x["codec_name"] for x in j["streams"] if x["codec_type"] == "audio"), None))


def frame(v, I, t, side=960):
    """The upright picture shown at second t, as 0..1 RGB; `side` = longest side in px, 0 = full size."""
    k = min(1, side / max(I["w"], I["h"])) if side else 1
    w, h = round(I["w"] * k / 2) * 2, round(I["h"] * k / 2) * 2
    vf = I["to_rgb"] + ",format=gbrp16le,scale=%d:%d:flags=area,format=rgb48le" % (w, h)
    seek = []
    if not I["photo"]:                                             # same steady frame grid as the render: phones film unevenly
        F = num(I["fps"]); at_ = I["t0"] + (int(t * F + 1e-3) - 0.5) / F
        back = 12 if v.lower().endswith((".ts", ".mts", ".m2ts")) else 1   # these files cannot jump exactly to a second
        seek = ["-copyts", "-ss", "%.3f" % max(t - back, 0)]; vf = "fps=%s,select='gte(t,%.5f)'," % (I["fps"], at_) + vf
    b = subprocess.run(["ffmpeg", "-v", "error"] + seek + ["-i", v, "-frames:v", "1", "-vf", vf, "-fps_mode", "passthrough",
                        "-f", "rawvideo", "-"], capture_output=True).stdout
    if len(b) != w * h * 6: sys.exit("STOP: no picture at %.2f s in %s" % (t, v))
    return np.frombuffer(b, "<u2").reshape(h, w, 3) / 65535.0


def shots(v, I):
    """Start times of the shots (a cut = a change far above the motion on both sides), plus the end."""
    b = subprocess.run(["ffmpeg", "-v", "error", "-i", v, "-vf", "fps=%s,scale=54:54" % I["fps"], "-f", "rawvideo",
                        "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
    s = np.frombuffer(b, np.uint8).reshape(-1, 54 * 54 * 3); n = len(s)
    if not n: sys.exit("STOP: no picture can be read from %s" % v)
    d = np.r_[0, [np.abs(s[i].astype(np.int16) - s[i - 1]).mean() for i in range(1, n)]]
    c = []
    for i in range(1, n):
        side = max([float(np.median(x)) for x in (d[max(1, i - 6):i], d[i + 1:i + 7]) if len(x)] or [0])
        if d[i] > max(12, 2.5 * side):
            if c and i - c[-1] < 8: c[-1] = i if d[i] > d[c[-1]] else c[-1]
            else: c.append(i)
    f = 1 / num(I["fps"])                                          # not the file length: sound can be longer than the picture
    return [0.0] + [i * f for i in c] + [n * f]


def sample_times(cuts, most=12):
    """Start, middle and end of every shot; long videos: spread evenly over at most `most` shots."""
    sh = list(zip(cuts[:-1], cuts[1:]))
    if len(sh) > most: sh = [sh[i] for i in np.linspace(0, len(sh) - 1, most).round().astype(int)]
    return list(dict.fromkeys(a + (b - a) * p for a, b in sh for p in (0.12, 0.5, 0.88)))


def find_faces(imgs):
    """Every face per picture: [x0, y0, x1, y1] in pixels of that picture."""
    if not os.path.exists(FACES): sys.exit("STOP: the face finder is not built. Run ./setup.sh once.")
    with tempfile.TemporaryDirectory() as d:
        for i, im in enumerate(imgs): Image.fromarray((im * 255).round().astype(np.uint8)).save("%s/%05d.jpg" % (d, i), quality=95)
        r = subprocess.run([FACES, d], capture_output=True, text=True, check=True)
    out = []
    for line in r.stdout.splitlines():
        p = line.split()[1:]; fs = []
        for k in range(0, len(p), 8):
            x, y, w, h = map(float, p[k + 1:k + 5])
            if float(p[k + 7]) >= 0.5 and w >= 20: fs.append([int(max(x, 0)), int(max(y, 0)), int(x + w), int(y + h)])
        out.append(fs)
    return out


# ---------- numbers
def face_numbers(L, f):                                           # middle of the face: no hair, no background
    x0, y0, x1, y1 = f; w, h = x1 - x0, y1 - y0
    p = L[int(y0 + .25 * h):int(y0 + .85 * h), int(x0 + .2 * w):int(x0 + .8 * w)].reshape(-1, 3)
    return (float(np.median(p[:, 0])), float(np.percentile(p[:, 0], 95)), float(np.median(p[:, 1])), float(np.median(p[:, 2])))


def neutral(L, mask=None):                                       # colour cast of pale, nearly grey surfaces
    m = (np.hypot(L[..., 1], L[..., 2]) < 16) & (L[..., 0] > 45) & (L[..., 0] < 92) if mask is None else mask
    return m, (L[m][:, 1:].mean(0) if m.mean() > 0.01 else None)


def report(times, cuts, cam, out, sheet, bad=()):
    """Compares graded frames with the camera frames, writes the picture, returns the list of problems."""
    bad, rows, shift = list(bad), [], {}
    faces = find_faces(cam)
    for t, c, o, fs in zip(times, cam, out, faces):
        Lc, Lo = lab(c), lab(o); row = [c, o]
        for f in fs:
            a, b = face_numbers(Lc, f), face_numbers(Lo, f)
            print("  %7.2f s  face  light %.1f -> %.1f   brightest %.1f -> %.1f   red %.1f -> %.1f   yellow %.1f -> %.1f"
                  % (t, a[0], b[0], a[1], b[1], a[2], b[2], a[3], b[3]))
            if b[0] - a[0] > FACE_UP: bad.append("%.2f s: a face is %.1f brighter than the camera (limit %.0f)" % (t, b[0] - a[0], FACE_UP))
            if b[1] > max(SHINE, a[1] + 0.5): bad.append("%.2f s: a face looks shiny (brightest part %.0f, camera %.0f)" % (t, b[1], a[1]))
            row.append((f, c, o))
        pb = [float((x <= 4.5 / 255).all(-1).mean() * 100) for x in (c, o)]
        if pb[1] > pb[0] + BLACK_UP: bad.append("%.2f s: %.1f %% of the picture is pure black, camera %.1f %% (folds get lost)" % (t, pb[1], pb[0]))
        m, nc = neutral(Lc)
        if nc is not None:
            no = neutral(Lo, m)[1]; shift[t] = no - nc
            if np.hypot(*no) > np.hypot(*nc) + CAST_UP: bad.append("%.2f s: walls and other grey things got more coloured than in the camera file" % t)
        rows.append((t, row))
    for k in cuts[1:-1]:                                          # the grade must not add a colour jump at a cut
        a, b = [t for t in shift if t < k], [t for t in shift if t >= k]
        if a and b and np.hypot(*(shift[max(a)] - shift[min(b)])) > JUMP: bad.append("%.2f s: the grade adds a colour jump at this cut" % k)
    draw_sheet(rows, sheet)
    bad = list(dict.fromkeys(bad))
    if not any(faces): print("  no face found in the checked frames: look at the people yourself")
    print("\n".join("  LOOK AT  " + b for b in bad) or "  numbers are fine")
    print("  picture: %s   (camera left, graded right; now open it and look at EVERY person)" % sheet)
    return bad


def draw_sheet(rows, path, names=None, H=420):
    pic = lambda a, h: (lambda im: im.resize((max(1, round(im.width * h / im.height)), h), Image.LANCZOS))(Image.fromarray((a * 255).round().astype(np.uint8)))
    lines = []
    for t, row in rows:
        ims = [pic(r, H) for r in row if not isinstance(r, tuple)]
        for (x0, y0, x1, y1), c, o in [r for r in row if isinstance(r, tuple)][:4]:                   # up to four faces, with some room around them
            p = int(.35 * (x1 - x0)); s = np.s_[max(0, y0 - p):y1 + p, max(0, x0 - p):x1 + p]
            ims += [pic(c[s], H), pic(o[s], H)]
        line = Image.new("RGB", (sum(i.width + 6 for i in ims), H + 24), "white"); x = 0
        for n, i in enumerate(ims): line.paste(i, (x, 24)); ImageDraw.Draw(line).text((x + 4, 6), names.pop(0) if names else "%.2f s  %s" % (t, "graded" if n % 2 else "camera"), fill="black"); x += i.width + 6
        lines.append(line)
    out = Image.new("RGB", (max(l.width for l in lines), sum(l.height for l in lines)), "white"); y = 0
    for l in lines: out.paste(l, (0, y)); y += l.height
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True); out.save(path, quality=90)


# ---------- commands
def settings(a):
    p = a.look if a.look.endswith(".json") else os.path.join(HERE, "../looks", a.look + ".json")
    if not os.path.exists(p): sys.exit("STOP: no look file %s" % p)
    P = {k: v for k, v in json.load(open(p)).items() if not isinstance(v, str)}
    def put(P, kv):
        for k, v in kv.items():
            if k not in P: sys.exit("STOP: unknown setting '%s', use one of %s" % (k, ", ".join(P)))
            P = dict(P, **{k: float(v)})
        return P
    P = put(P, dict(s.split("=", 1) for s in a.set))
    S = [(float(s["from"]), float(s["to"]), put(P, s["set"])) for s in (json.load(open(a.shots)) if a.shots else [])]
    if any(x[1] > y[0] for x, y in zip(S, S[1:])): sys.exit("STOP: shots.json ranges overlap or are not in order")
    odd = ["%s=%g is outside the normal range (%g to %g). Only right if 'match' or 'white' printed that number" % (k, q[k], lo, hi)
           for q in [P] + [x[2] for x in S] for k, (lo, hi) in NORMAL.items() if not lo <= q[k] <= hi]
    return P, S, odd


def at(P, S, t): return next((q for a, b, q in S if a <= t < b), P)


def patch(arg):
    try: f, r = arg.rsplit("@", 1); t, r = r.split(":"); x, y, w, h = map(int, r.split(",")); t = float(t)
    except ValueError: sys.exit("STOP: write it as FILE@SECOND:X,Y,W,H, not '%s'" % arg)
    I = probe(f); p = frame(f, I, t, 0)[y:y + h, x:x + w]
    if w < 4 or h < 4 or p.shape[:2] != (h, w): sys.exit("STOP: that patch is too small or outside the picture (%dx%d)" % (I["w"], I["h"]))
    if np.percentile(p.max(-1), 90) > 0.94: sys.exit("STOP: that spot is too bright to measure its colour. Pick a darker part of the same thing, for example its shaded side")
    return p.reshape(-1, 3)


def solve(p, P, target):                                         # target Lab; L None = keep the brightness
    keys = ["gR", "gB"] + ([] if target[0] is None else ["ev"])
    def err(x):
        L = lab(look(p, dict(P, **dict(zip(keys, x))))).mean(0)
        return [L[1] - target[1], L[2] - target[2]] + ([] if target[0] is None else [L[0] - target[0]])
    r = least_squares(err, [P[k] for k in keys], bounds=([.6, .6, -1][:len(keys)], [1.6, 1.6, 1][:len(keys)]), diff_step=0.02)
    if np.hypot(*r.fun[:2]) > 1.5 or (len(keys) > 2 and abs(r.fun[2]) > 1.5) or min(r.x[:2]) < .61 or max(r.x[:2]) > 1.59 or (len(keys) > 2 and abs(r.x[2]) > .98):
        sys.exit("STOP: no sensible settings (%s). Wrong spot, or not the same thing in the same light. Cut the patch out, look at it, pick another."
                 % " ".join("%s=%.2f" % z for z in zip(keys, r.x)))
    print("settings: " + " ".join("--set %s=%.3f" % z for z in zip(keys, r.x)))
    if min(r.x[:2]) < .8 or max(r.x[:2]) > 1.25: print("LOOK AT: a very strong correction. Only right if the light was really that coloured. Check every face in a preview")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["measure", "white", "match", "preview", "grade", "check"]); ap.add_argument("files", nargs="+")
    ap.add_argument("--look", default="natural"); ap.add_argument("--set", action="append", default=[]); ap.add_argument("--shots"); ap.add_argument("--sheet")
    a = ap.parse_args(); F = a.files; need = dict(white=1, match=2, preview=2, grade=2, check=2).get(a.cmd)
    if need and len(F) != need: sys.exit("STOP: '%s' needs %d file(s), see --help" % (a.cmd, need))
    P, S, odd = settings(a)
    if a.cmd == "white": return solve(patch(F[0]), P, (None, 0.0, 0.0))
    if a.cmd == "match": return solve(patch(F[1]), P, lab(patch(F[0])).mean(0))
    if a.cmd == "measure":
        mids = []
        bad = 0
        for v in F:
            try: I = probe(v); cuts = shots(v, I)
            except SystemExit as e: print(e); bad = 1; continue
            print("%s  %dx%d  %s fps  %.1f s  %d shot(s)" % (v, I["w"], I["h"], I["fps"], I["dur"], len(cuts) - 1))
            half = .5 / num(I["fps"])
            if cuts[1:-1]: print("  cuts, for shots.json: " + "  ".join("%.3f" % (c - half) for c in cuts[1:-1]))
            T = [(x + y) / 2 for x, y in zip(cuts[:-1], cuts[1:])]; X = [frame(v, I, t) for t in T]; mids.append((v, X[len(X) // 2]))
            for t, x, fs in zip(T, X, find_faces(X)):
                L = lab(x); lo, hi = np.percentile(L[..., 0], [1, 99.5]); n = neutral(L)[1]
                print("  %7.2f s  darkest %.0f  lightest %.0f  grey things red/yellow %s  faces %s" % (t, lo, hi, "none" if n is None else "%.1f/%.1f" % tuple(n),
                      "  ".join("light %.0f brightest %.0f red %.0f yellow %.0f" % face_numbers(L, f) for f in fs) or "none"))
                if lo > 8 and hi < 80: print("           LOOK AT: grey, flat picture. Fog, or log footage? Log needs the camera maker's LUT first, ask Marian")
        if a.sheet and mids: draw_sheet([(0, [x for _, x in mids[i:i + 4]]) for i in range(0, len(mids), 4)], a.sheet, [os.path.basename(v)[:40] for v, _ in mids]); print("picture:", a.sheet)
        sys.exit(bad)
    cam, out = F; I = probe(cam)
    if a.cmd == "grade":
        if not out.endswith(".mp4"): sys.exit("STOP: OUT must be a new .mp4 file")
        if os.path.exists(out) and (os.path.samefile(out, cam) or not os.path.exists(out[:-4] + ".grade.json")):   # A.MP4 and a.mp4 are one file on a Mac
            sys.exit("STOP: %s exists and was not made by this tool. Nothing was changed. Choose a new name in graded/" % out)
        with tempfile.TemporaryDirectory() as d:
            L = []
            for i, (q, on) in enumerate([(P, "*".join("not(gte(t,%g)*lt(t,%g))" % s[:2] for s in S))] + [(s[2], "gte(t,%g)*lt(t,%g)" % s[:2]) for s in S]):
                write_cube("%s/%d.cube" % (d, i), q)
                L.append("lut3d=file='%s/%d.cube':interp=tetrahedral" % (d, i) + (":enable='%s'" % on if on else ""))
            vf = ("fps=%s,crop=trunc(iw/2)*2:trunc(ih/2)*2,%s,format=gbrp16le,%s,scale=out_color_matrix=bt709:out_range=tv%s,format=yuv420p,unsharp=5:5:%g:5:5:0"
                  % (I["fps"], I["to_rgb"], ",".join(L), ACC, P["sharp"]))
            os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True); part = out[:-4] + ".part.mp4"   # a stopped run never looks finished
            R = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", cam, "-vf", vf, "-fps_mode", "passthrough", "-map", "0:v:0", "-map", "0:a:0?",
                            "-c:v", "libx264", "-preset", "slow", "-crf", "16", "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
                            "-color_range", "tv"] + (["-c:a", "copy"] if I["audio"] == "aac" else ["-c:a", "aac", "-b:a", "256k"]) + ["-movflags", "+faststart", part], stderr=subprocess.PIPE, text=True)
            if R.returncode: sys.exit("STOP: the render failed, there is no new video\n" + R.stderr[-800:])
            os.replace(part, out)
        json.dump(dict(camera=os.path.abspath(cam), look=a.look, settings=P, shots=[dict(zip(("from", "to", "set"), s)) for s in S]), open(out[:-4] + ".grade.json", "w"), indent=1)
    if a.cmd != "grade": R = None
    if I["sounds"] > 1: print("  NOTE: the camera file has %d sound tracks, only the first is kept. Ask the person to listen" % I["sounds"])
    cuts = shots(cam, I); T = sample_times(cuts); C = [frame(cam, I, t) for t in T]; bad = odd if a.cmd != "check" else []
    if a.cmd == "preview": O, sheet = [look(c, at(P, S, t)) for c, t in zip(C, T)], out
    else:
        J = probe(out); O = [frame(out, J, t) for t in T]; sheet = out[:-4] + " check.jpg"
        if O[0].shape != C[0].shape or abs(shots(out, J)[-1] - cuts[-1]) > 0.05: sys.exit("STOP: the graded file has another size or length than the camera file")
        if R and R.stderr.strip(): bad.append("parts of the camera file are broken or not fully copied. Copy it again and compare. First message: " + R.stderr.strip().splitlines()[0][:140])
        if bool(I["audio"]) != bool(J["audio"]): bad.append("the sound is missing")
    sys.exit(1 if report(T, cuts, C, O, sheet, bad) else 0)


if __name__ == "__main__":
    main()
