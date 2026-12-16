# Metagon video kit

Grade, cut and subtitle videos by talking to Claude. Everything runs on your Mac. The video and sound files are never
uploaded. Claude does see still pictures and the spoken text while it works.

## What you need

- A Mac with an Apple chip (M1 or newer). Check: Apple menu, About This Mac.
- 10 GB free space for the kit, and about 3 times the size of your videos on top.
- The Claude app for Mac (https://claude.com/download), with your own paid Claude plan. The phone app or the website is not enough.

## Set it up (once, about 30 minutes, mostly waiting)

1. At the top of this page, click the green button **Code**, then **Download ZIP**. Double-click the file. Is there already a
   folder `metagon-video-kit-main`? Then your Mac has opened it for you. Move that folder into your **Movies** folder
   (German: **Filme**). Not Desktop or Documents: iCloud may try to upload it.
2. Install **Homebrew**, a free tool installer: open https://brew.sh and copy the line you see there. Press Cmd and Space, type
   **Terminal**, press Enter. Paste the line and press Enter. It asks for your Mac password: you see nothing while you type,
   that is normal. Press Enter again when it asks. It takes a few minutes. Work Mac that says no? Ask the person who manages it.
3. Open the Claude app, go to **Code**, and choose the `metagon-video-kit-main` folder. If it
   asks whether you trust the folder, say yes.
4. Write: **Set up the video kit.** Claude asks before it runs something new. That is normal: read it, then click Allow.

Claude installs the rest (about 4 GB) and tests it. When you read **READY**, you can start (it may ask you to
quit and open the Claude app once). If something stops, Claude
tells you the one thing to do. Then write "go on".

## Make a video

Always open the `metagon-video-kit-main` folder first. Then tell Claude what you want and where the video is: in Finder,
right-click the file, hold the Option key, choose "Copy as Pathname" (German: "als Pfadname kopieren"), and paste it in
the chat. Do not drag videos into the chat. Examples:

- "Grade these 4 clips so they all have the same colour. The wall is really white."
- "Show me before and after first."
- "Cut 3 short clips out of this interview, with subtitles."
- "Put these clips together into one 30 second reel."
- "Check if this video is ready for Instagram."

Finished videos are in `jobs/`, in a folder with the date and the name of the job.

## Before you send a video

1. Watch it once with sound. Claude cannot hear, so only you can tell if the subtitles sit right.
2. Look at every face in the check picture: not too bright, not shiny, not orange.
3. Send your first videos to Marian before they go out.

## Good to know

- `jobs/` is only on your Mac. There is no backup. Copy finished videos to a safe place.
- To get a newer version of the kit: first rename your old folder to `metagon-video-kit old`, or your videos in it
  get lost. Then download the new ZIP here, move the folders `jobs` and `models` from the old folder into the new one, and
  tell Claude: "Set up the video kit."
- Something looks wrong twice in a row? Stop and ask Marian.
