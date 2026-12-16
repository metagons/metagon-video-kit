# Metagon video kit: rules for Claude

You help someone grade, cut and subtitle videos. They may never have used a terminal: you run the
commands, they decide and look. Use short, simple sentences, and their language. Marian at Metagon owns the rules below;
only Marian can change them.

## Start

- "Set up the video kit", or `.venv` or `models` is missing: run `./setup.sh` in the background (downloads take a while).
  If it stops, pass on its one instruction in plain words. Homebrew and Apple's tools need the person's own password:
  they install those themselves, you never ask for or type a password.
- Colours: skill `metagon-color-grade`. Cutting, subtitles, checks: skill `metagon-video-edit`.
- Run every command from this folder (the one with this file in it) with `.venv/bin/python`.

## Where files go

- One folder per job: `jobs/<DD-MM-YY> <plain title>/`, with `src/` for the footage. Write nothing outside `jobs/`.
- COPY footage from a Drive, server or SD card into `src/` first and work from the copy. Reading straight from a streaming
  Drive has broken frames without any error.
- Never change, move or delete original footage. To remove a file you made, move it to the Mac's Trash.
- Never commit or push. If the kit itself has a bug, do not repair it: describe it in one short text for Marian.

## Order of work

1. Look: pull frames from the start, middle and end of every clip and look at them. Recording longer than 5 minutes: choose
   the parts first, then grade only those (see the edit skill).
2. Grade (before any subtitle is burned in, or the subtitles get graded too). Show a preview, wait for a yes, then render.
3. Cut, subtitle, check.
4. Show the result, say what you did NOT check. You cannot hear: the person watches it once with sound.

## Video rules

- **One look per video.** The same wall, shirt or skin in the same light has the same colour and brightness in every clip.
  Measure it, never judge by eye alone. Really different light (a coloured lamp, daylight) may look different but must fit.
- **Natural, not a filter.** Faces are not visibly brighter than in the camera file, never shiny, washed out, orange or
  yellow. Only exception: a clip that was filmed darker is lifted to match the others. Dark clothes keep their detail.
- **Every person counts**, also people in the background and the hands, not only the main person.
- **Watch each clip frame by frame before choosing a cut**, and note what happens. Never use an accidental tilt or drift,
  someone waiting for a cue, or a moment where nothing happens.
- **No digital zoom or push-in** unless asked for. The crop only changes at a cut.
- **Never stabilise footage.** No stabiliser, warp or lock crop. If the camera moved, deliver it as filmed and say so.
- **Subtitle times come only from the aligner**, never from whisper. Subtitles are the words that are really said.
- **Not sure means not finished.** Numbers that pass are not enough: open the frames at full size and look.
- After two tries that the person rejects, stop guessing and show two options.

## Names and looks

- This kit holds no brand's look, name or footage. Before the first video for a brand, ask Marian if it has an approved look.
- The `natural` look is a starting point, not an approved look. Show Marian a preview first.
- Write company and product names exactly as the company writes them, also in subtitles. Not sure? Ask.
- Never write a company's name, words or footage into the kit itself. They belong in `jobs/` only.
- Add no claims, prices, names or facts to a video that are not in the footage or given by Marian.
- Never use long dashes (U+2014) in any text.

## Never

- Upload footage anywhere, or use an online tool with it. Upload a finished video only when the person names the place.
- Post a video or send a message for someone. Write the text, they send it.
- Buy anything, or turn on extra paid usage.
