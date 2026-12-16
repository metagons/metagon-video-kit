"""Small check that the kit works on this Mac: a made-up clip is graded and checked, a spoken sentence gets its word
times, a vertical clip with subtitles is cut. Run by setup.sh:  .venv/bin/python selftest.py"""
import json, os, subprocess, sys, tempfile
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); S = os.path.join(HERE, ".claude/skills")
COLOR, EDIT = f"{S}/metagon-color-grade/scripts/color.py", f"{S}/metagon-video-edit/scripts"
sys.path.insert(0, os.path.dirname(COLOR)); import color

def run(*c, ok=(0,)):
    r = subprocess.run([str(x) for x in c], capture_output=True, text=True)
    assert r.returncode in ok, "%s\n%s%s" % (" ".join(map(str, c))[:200], r.stdout[-1500:], r.stderr[-1500:]); return r.stdout

with tempfile.TemporaryDirectory() as d:
    # a landscape clip with a warm cast: grey wall at RGB 190/180/165, a dark box, a spoken sentence
    run("say", "-o", f"{d}/v.aiff", "This is a short test for the video kit. Every word gets its own time.")
    run("ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=0xBEB4A5:s=1920x1080:r=25,drawbox=x=100:y=700:w=160:h=200:color=0x203040:t=fill",
        "-i", f"{d}/v.aiff", "-shortest", "-vf", "scale=out_color_matrix=bt709:out_range=tv", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-colorspace", "bt709",
        "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv", "-c:a", "aac", f"{d}/cam.mp4")
    out = run(sys.executable, COLOR, "white", f"{d}/cam.mp4@1:900,100,200,200")
    sets = [w for w in out.splitlines()[0].split()[1:]]
    run(sys.executable, COLOR, "grade", f"{d}/cam.mp4", f"{d}/graded.mp4", *sets)
    I = color.probe(f"{d}/graded.mp4"); p = color.lab(color.frame(f"{d}/graded.mp4", I, 1, 0)[100:300, 900:1100].reshape(-1, 3)).mean(0)
    assert np.hypot(p[1], p[2]) < 1.5, f"the grey wall is still coloured: {p}"; print("colour grading ok")
    A = f"{EDIT}/../assets"; P = json.load(open(f"{A}/project.template.json")); P["source"] = "graded.mp4"
    json.dump(P, open(f"{d}/project.json", "w")); open(f"{d}/styles.json", "w").write(open(f"{A}/styles.json").read())
    json.dump([{"n": 1, "slug": "test", "start": "0:00.0", "end": "0:%04.1f" % (int(I["dur"] * 10) / 10)}], open(f"{d}/clips.json", "w"))
    run(sys.executable, f"{EDIT}/cut_clips.py", "--project", d, "--clip", 1, "--audio")
    run("whisper-cli", "-m", f"{HERE}/models/ggml-large-v3-turbo.bin", "-f", f"{d}/audio/01.wav", "-l", "en", "-np", "-otxt", "-of", f"{d}/text-01")
    heard = open(f"{d}/text-01.txt").read(); assert "video" in heard.lower(), heard; print("speech to text ok")
    run(sys.executable, f"{EDIT}/align_words.py", "--audio", f"{d}/audio/01.wav", "--text", f"{d}/text-01.txt", "--out", f"{d}/words/01-fa.json", ok=(0, 2)); print("word times ok")
    run(sys.executable, f"{EDIT}/cut_clips.py", "--project", d, "--clip", 1)
    J = color.probe(f"{d}/out/01-test.mp4"); assert (J["w"], J["h"]) == (1080, 1920), J
    text = run(f"{EDIT}/.read_text", *[(run("ffmpeg", "-v", "error", "-ss", t, "-i", f"{d}/out/01-test.mp4", "-frames:v", "1", f"{d}/s{t}.png"), f"{d}/s{t}.png")[1] for t in (1, 2, 3)])
    assert text.strip(), "no subtitle can be read in the cut clip"; print("vertical cut with subtitles ok")
