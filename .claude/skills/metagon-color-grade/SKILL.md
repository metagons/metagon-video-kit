---
name: metagon-color-grade
description: Colour grade camera footage so every clip in a video matches and skin looks natural. Measures colours, fixes white balance, matches clips, shows before and after, renders and checks. Runs on this Mac. Use for "grade this", "colour correct", "color grading", "fix the colours", "match these clips", "too yellow", "too dark", "too bright", "make it look the same", "before and after".
---

# Colour grading

Grade the clean camera files first, then cut and add subtitles. Never grade a video that already has text on it.

Run everything from the kit folder. In the examples, replace `JOB` with the real job folder, in quotes because of the
spaces: `"jobs/05-01-27 My first reel/src/a.MOV"`. `color.py` is short for
`.venv/bin/python .claude/skills/metagon-color-grade/scripts/color.py`.

## Steps

1. **Prepare.** `mkdir -p "JOB/src" "JOB/look" "JOB/graded"`, then copy the footage into `JOB/src/`.
2. **Measure** all clips, each by its own name: `color.py measure "JOB/src/a.MOV" "JOB/src/b.MP4" --sheet "JOB/look/all.jpg"`.
   Open the picture.
   - "HDR video": run the `avconvert` line it prints, then use the new `-sdr.mov` everywhere instead of the original.
     (A 4K 60 file becomes 30 pictures a second. That is fine for us.)
   - "grey, flat picture": maybe log footage. Ask Marian which camera and setting, do not guess.
3. **Pick one hero clip**: the best light, the main person. Everything else follows it.
4. **White balance of the hero.** Find something that is really white or grey in the same light as the face: a wall, a shirt,
   paper. Not a lamp, not a window. Too bright does not work: take the shaded side.
   `color.py white "JOB/src/a.MOV@3.5:900,400,80,80"` prints the settings (second 3.5, then x, y, width, height). Nothing
   really white in the picture? Then keep the camera's colour.
5. **Preview**: `color.py preview "JOB/src/a.MOV" "JOB/look/a.jpg" --set gR=0.95 --set gB=1.06`. Open it, look at every face,
   fix, repeat.
6. **Show** the before and after picture to the person and wait for their yes. Then render the hero:
   `color.py grade "JOB/src/a.MOV" "JOB/graded/a.mp4" --set gR=0.95 --set gB=1.06`
7. **Match the other clips** with an object that is in both, in the same light (same wall, shirt, skin of the same person):
   `color.py match "JOB/graded/a.mp4@3.5:900,400,80,80" "JOB/src/b.MOV@1.0:300,500,80,80"` prints the settings for b.
   Preview b with them, then grade b.
8. **Compare**: `color.py measure "JOB/graded/a.mp4" "JOB/graded/b.mp4" --sheet "JOB/look/graded.jpg"`. The same object should
   be within about 2 points of light, red and yellow in every clip. Write the numbers into `JOB/notes.md`.

**Finding a position.** Read it from a full size picture, never from a small preview:

    ffmpeg -y -v error -ss 3.5 -i "JOB/src/a.MOV" -frames:v 1 "JOB/look/a-full.png"

If you are told the picture is displayed smaller, multiply the position by the factor you are given. Then cut the spot out
and look at it, to be sure it is only that one object (width:height:x:y):

    ffmpeg -y -v error -i "JOB/look/a-full.png" -vf crop=80:80:900:400 "JOB/look/a-patch.png"

## Settings

| Name | What it does | Normal range |
|---|---|---|
| `gR`, `gB` | red and blue (white balance) | 0.80 to 1.25 |
| `ev` | brightness, in camera stops | -0.15 to 0.10. Start at 0 |
| `bp` | darker blacks (+) or softer blacks (-) | -0.01 to 0.02 |
| `con` | contrast | 0.10 to 0.28 |
| `sat` | more or less colour | -0.10 to 0.10 |
| `hk`, `ha` | hold back highlights so faces do not shine | leave alone |
| `hue` | skin more red (-) or more yellow (+) | -3 to 3 |
| `sharp` | sharpening. Only for a soft clip, never for a dark one: it eats detail in black | 0 to 0.35. Start at 0 |

**A video that is already cut, with different light per shot.** `color.py measure` prints the cut times. Copy them exactly, all
three decimals, into `JOB/shots.json`: `[{"from": 4.517, "to": 9.283, "set": {"gB": 1.04}}]`. Shots that are not in the list get
the normal settings. Pass it with `--shots "JOB/shots.json"`. Keep `gR` and `gB` of one shot within about 0.03 of the others,
unless the camera itself jumps there.

## What "LOOK AT" means

`preview`, `grade` and `check` compare with the camera file and print a line for each problem (and exit 1):

- *a face is brighter than the camera*: lower `ev`. Only exception: `match` lifted a clip that was filmed darker. Then the face
  must not be brighter than the same face in the hero clip (`measure` both).
- *a face looks shiny*: lower `ev`. Already shiny in the camera file? Say so, it cannot be fixed.
- *pure black*: lower `con`, or `bp=-0.005`.
- *got more coloured*: the white balance went the wrong way. Pick a better white object.
- *colour jump at this cut*: the settings of the two shots are too far apart.
- *outside the normal range*: fine only if `match` or `white` printed that number. Otherwise go back into the range.
- *broken or not fully copied*: stop, copy the camera file again, grade again.

No "LOOK AT" does not mean good. Open the check picture and look at every person, then look at full size frames from the
start, middle and end. Too bright, too white, shiny, orange or washed out is a fail, whatever the numbers say.

## Learned the hard way

- Brighter is not better. A lift of a quarter stop already looks overexposed. Start at camera brightness.
- Matching only the main person can leave someone else in the same shot overexposed. Check everyone.
- Different lamps in one room: match within the same light, do not force daylight and lamp to the same white.
- Make no look from memory. A brand's approved look is a file in `looks/`. Only Marian adds one. Use it with `--look name`.
