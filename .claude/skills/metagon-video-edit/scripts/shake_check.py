"""Does the picture shake? Measures frame-to-frame motion of the whole frame (camera or crop moving),
not of the people. Every frame is split into tiles; each tile's shift against the previous frame is found
by phase correlation, and the median tile shift is the frame's global motion (people cover a minority of
tiles). Shot cuts are skipped. Reports px per frame in OUTPUT pixels.

  .venv/bin/python .claude/skills/metagon-video-edit/scripts/shake_check.py VIDEO [--start S --dur D] [--every 30]

PASS: 95th percentile of global jumps under 0.5 px and no direction flips (jitter) above 1 px.
A slow intended zoom shows as smooth growth, a shake as back-and-forth jumps; with no zoom it must be ~0."""
import argparse, subprocess, json, sys
import numpy as np, cv2

ap = argparse.ArgumentParser()
ap.add_argument("video"); ap.add_argument("--start", type=float, default=0); ap.add_argument("--dur", type=float, default=0)
ap.add_argument("--every", type=float, default=0, help="sample a 6 s window every N s instead of reading all")
a = ap.parse_args()
pr = json.loads(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                "stream=width,height:stream_side_data=rotation:format=duration", "-print_format", "json", a.video],
                               capture_output=True, text=True).stdout)
W, H = pr["streams"][0]["width"], pr["streams"][0]["height"]; DUR = float(pr["format"]["duration"])
if any(abs(int(d.get("rotation", 0))) % 180 == 90 for d in pr["streams"][0].get("side_data_list", [])): W, H = H, W   # phones
SC = 480 / max(W, H)                       # analyse at 480 px on the long side, report in output px
w, h = int(W * SC) // 2 * 2, int(H * SC) // 2 * 2

def frames(ss, d):
    p = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(ss), "-t", str(d), "-i", a.video, "-vf",
                        "scale=%d:%d,format=gray" % (w, h), "-f", "rawvideo", "-"], capture_output=True)
    x = np.frombuffer(p.stdout, np.uint8); n = len(x) // (w * h)
    return x[:n * w * h].reshape(n, h, w).astype(np.float32)

def glob_shift(f0, f1):
    T = 64; win = cv2.createHanningWindow((T, T), cv2.CV_32F); sh = []
    for y in range(0, h - T + 1, T):
        for x in range(0, w - T + 1, T):
            # copies: OpenCV 5 phaseCorrelate writes the window into its inputs, which corrupts the next frame pair
            (dx, dy), r = cv2.phaseCorrelate(f0[y:y+T, x:x+T].copy(), f1[y:y+T, x:x+T].copy(), win)
            if r > 0.3: sh.append((dx, dy))
    if len(sh) < 6: return None              # a cut or a blank frame
    return np.median(np.array(sh), 0) / SC

wins = [(a.start, a.dur or DUR - a.start)] if not a.every else \
       [(t, 6.0) for t in np.arange(a.start + 1, DUR - 6, a.every)]
mv = []
for ss, d in wins:
    f = frames(ss, d)
    for i in range(1, len(f)):
        if np.abs(f[i] - f[i-1]).mean() > 18: continue     # shot cut
        s = glob_shift(f[i-1], f[i])
        if s is not None: mv.append(s)
mv = np.array(mv); mag = np.hypot(mv[:, 0], mv[:, 1])
flip = [float(np.hypot(*(mv[i] - mv[i-1]))) for i in range(1, len(mv)) if np.dot(mv[i], mv[i-1]) < 0]
res = {"video": a.video, "frames": len(mv), "p50_px": round(float(np.percentile(mag, 50)), 2),
       "p95_px": round(float(np.percentile(mag, 95)), 2), "max_px": round(float(mag.max()), 2),
       "jitter_flips_over_1px": sum(1 for x in flip if x > 1.0)}
res["verdict"] = "PASS" if res["p95_px"] < 0.5 and res["jitter_flips_over_1px"] == 0 else "SHAKES"
print(json.dumps(res))
