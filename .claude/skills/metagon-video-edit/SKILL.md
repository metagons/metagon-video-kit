---
name: metagon-video-edit
description: Cut footage into short vertical videos with word-by-word subtitles that sit exactly on the voice, put several clips together into one reel, and check a video before it is posted. Interviews, testimonials, UGC, podcasts. Runs on this Mac, nothing uploaded. Use for "cut this", "make reels from this", "put these clips together", "add subtitles", "subtitles out of sync", "word by word", "is this ready to post".
---

# Cutting and subtitles

Grade first (`metagon-color-grade`), then cut the graded file.

Run everything from the kit folder. In the examples, replace `JOB` with the real job folder, in quotes because of the
spaces: `"jobs/05-01-27 My first reel"`. `cut_clips.py` and the other scripts are short for
`.venv/bin/python .claude/skills/metagon-video-edit/scripts/cut_clips.py` and so on.

> **Subtitle times come from the aligner (`align_words.py`). Never from whisper's timestamps.**
> Whisper is only used to write down the words. Its times are wrong by up to 1.6 seconds.

## Recording longer than 5 minutes

Do not grade all of it, that takes hours. Do steps 1 to 3 on the camera file, then cut out every chosen part with 2 seconds
extra on both sides, and grade only those parts. Each part gets big (4K: about 1 GB for 30 seconds), so check the free space:

    ffmpeg -y -v error -ss 754.0 -t 38 -i "JOB/src/talk.MOV" -c:v libx264 -crf 10 -preset fast -c:a pcm_s16le "JOB/src/talk-part1.mov"

Each graded part is then its own source: give its clip a `"source": "graded/talk-part1.mp4"` in `clips.json`, with new start
and end times counted from the start of that part.

## Short clips from one recording

Make the folders and copy the two settings files:

    mkdir -p "JOB/look"
    cp .claude/skills/metagon-video-edit/assets/project.template.json "JOB/project.json"
    cp .claude/skills/metagon-video-edit/assets/styles.json "JOB/styles.json"

Set `source` in `project.json` to the graded video, seen from the job folder: `graded/a.mp4`.

**1. Look.** Read size, length and frame rate with ffprobe. Pull frames across the whole video and look at them.

**2. Read it.** Write down all the words and read them to the end before you choose:

    ffmpeg -y -v error -i "JOB/graded/a.mp4" -ac 1 -ar 16000 "JOB/full.wav"
    whisper-cli -m models/ggml-large-v3-turbo.bin -f "JOB/full.wav" -l de -np -osrt -of "JOB/full"

`-l de` for German, `-l en` for English.

**3. Choose.** One idea per clip, start to finish. Open on the person, not on the interviewer's question. 20 to 45 seconds.
Cut at the end of a sentence, with 0.25 s of air before the first word and 0.45 s after the last. Show the list to the
person, then save `JOB/clips.json`: `[{"n": 1, "slug": "short-name", "start": "1:02.4", "end": "1:31.0"}]`.
Landscape video: the sides are cut off. `"crop_x"` says where to look, 0 is left, 0.5 the middle, 1 right. One value per
clip, so the picture never moves. Check that the face stays in the picture for the whole clip.

**4. Words of each clip**, from that clip's own sound:

    cut_clips.py --project "JOB" --clip 1 --audio
    whisper-cli -m models/ggml-large-v3-turbo.bin -f "JOB/audio/01.wav" -l de -np -otxt -of "JOB/text-01"

This writes `JOB/text-01.txt`. Never add `-nt`: with it whisper can skip whole sentences without a warning.
Compare with the full text from step 2: nothing may be missing. Fix brand names and misheard words. Keep every filler
and repeated word, and never tidy the grammar: the aligner needs exactly what is said. Read each sentence: a word that makes
no sense was misheard. Cut out that moment, transcribe it alone, and ask the person to listen if it is still unclear.

**5. Times.**

    align_words.py --audio "JOB/audio/01.wav" --text "JOB/text-01.txt" --out "JOB/words/01-fa.json" --lang de

Exit code 2 is a fail. SILENT START: a word in your text is not said there. SPEECH, NO WORD: something is said that is not
in your text, or it is a breath. Several of these in a row: whole sentences are missing from the text. Cut out that moment,
transcribe it alone, then fix the text. Never change the text only to make a warning go away.

Changed the start, the end or the video? Then do steps 4 and 5 again. The next step stops if you forget.

**6. Render.** `cut_clips.py --project "JOB" --clip 1` writes `JOB/out/01-short-name.mp4`, 1080x1920, sound at -14 LUFS.
Styles: `clean` (standard), `plate` (dark box), `lines`. Change with `--style`. The pictures per second fit the camera by themselves.

**7. Check**, see below.

**Other shapes.** Set `frame` and `safe` in `project.json`:

| For | `frame` | `safe` |
|---|---|---|
| Instagram, Facebook, TikTok 9:16 | w 1080, h 1920 | top 270, bottom 1420, left 95, right 985 |
| LinkedIn, X 4:5 | w 1080, h 1350 | top 60, bottom 1240, left 60, right 1020 |
| YouTube 16:9 | w 1920, h 1080 | top 60, bottom 980, left 160, right 1760 |

Upright footage does not become a wide video: heads are cut off. Say so instead of doing it.

**A photo or product shot over the picture**: put it in the job folder and write `JOB/inserts-01.json`:
`[{"file": "src/product.jpg", "in": 4.2, "out": 6.0, "crop_x": 0.5}]`. The times count from the start of the clip.

## Several clips into one reel

1. Watch every clip frame by frame and write down the good moments: file, from, to, what happens, why the camera moves.
2. Show the order to the person before rendering.
3. Grade every clip so they match, then join the pieces in ONE command, with their sound. Example with two pieces:

       ffmpeg -y -v error -ss 3.2 -t 2.5 -i "JOB/graded/a.mp4" -ss 0.8 -t 3 -i "JOB/graded/b.mp4" -filter_complex "
       [0:v]fps=25,scale=1080:1920:force_original_aspect_ratio=increase:flags=lanczos,crop=1080:1920,setsar=1[v0];
       [1:v]fps=25,scale=1080:1920:force_original_aspect_ratio=increase:flags=lanczos,crop=1080:1920,setsar=1[v1];
       [0:a]aresample=48000,aformat=channel_layouts=stereo[a0];[1:a]aresample=48000,aformat=channel_layouts=stereo[a1];
       [v0][a0][v1][a1]concat=n=2:v=1:a=1[v][a];[a]loudnorm=I=-14:TP=-1.5:LRA=11[s]" -map "[v]" -map "[s]" \
       -c:v libx264 -crf 17 -pix_fmt yuv420p -c:a aac -b:a 256k -ar 48000 -movflags +faststart "JOB/graded/reel.mp4"

   `fps=25` when the clips have 25 or 50 pictures a second, `fps=30` for 30 or 60. Mixed: take what most clips have. A clip
   without sound: add `-f lavfi -t 3 -i anullsrc=r=48000:cl=stereo` and use that input as its sound. The 3 is the length of
   that piece, exactly, or the sound runs away from the picture. No zooms, no effects.
4. With speech, use `graded/reel.mp4` as the `source` for the steps above, with one clip from start to end.

## Checks before you show it

1. `verify_words.py "JOB/audio/01.wav" "JOB/words/01-fa.json" de` listens to each word alone. Report the score, also a bad
   one. Some misses are normal when words run together or the room is loud.
2. `shake_check.py "JOB/out/01-short-name.mp4"` must print PASS. SHAKES? Check the camera file the same way. If that shakes
   too, the camera moved: deliver as filmed and say so. Never stabilise.
3. `check_post_video.py "JOB/out/01-short-name.mp4" --for instagram,facebook` must say ready. (Also: tiktok, linkedin, x,
   youtube.) Not ready because of the subtitles? Look at frames at those moments. Are the right words there, or is it a pause
   in the talking? Then say so and go on. Never change a correct text to make this check happy.
4. The whole file plays without errors: `ffmpeg -v error -i "JOB/out/01-short-name.mp4" -f null -` prints nothing.
5. Pull full size frames from the start, middle, end and each cut, and look: faces, subtitles, spelling, black frames.
6. Say plainly: "I cannot hear. Please watch it once with sound."
