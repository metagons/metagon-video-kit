#!/bin/bash
# Sets up the video kit on a Mac. Safe to run again: it skips what is already there. Run:  ./setup.sh
set -Eeuo pipefail
cd "$(dirname "$0")"
say() { printf '\n%s\n' "$*"; }
stop() { printf '\nSTOP: %s\n' "$*" >&2; exit 1; }
trap 'stop "this step did not work. Check the internet connection, then run ./setup.sh again. It goes on where it stopped. Same message again? Send Marian the lines above."' ERR

[ "$(uname -s)" = Darwin ] || stop "this kit only works on a Mac."
[ "$(uname -m)" = arm64 ] || stop "this kit needs a Mac with an Apple chip (M1 or newer). Tell Marian."   # LIMIT: torch has no new Intel Mac builds
xcode-select -p >/dev/null 2>&1 || { xcode-select --install || true; stop "a window opened to install Apple's command line tools. Click Install, wait until it is finished, then run ./setup.sh again."; }
RESTART=""
if ! command -v brew >/dev/null && [ -x /opt/homebrew/bin/brew ]; then   # installed, but this Mac's shell does not know it yet
  eval "$(/opt/homebrew/bin/brew shellenv)"; RESTART=1
  grep -qs 'brew shellenv' ~/.zprofile || { echo 'eval "$(/opt/homebrew/bin/brew shellenv)"' >> ~/.zprofile; echo "Added Homebrew to ~/.zprofile, as its installer asks."; }
fi
command -v brew >/dev/null || stop "Homebrew is missing (the Mac's tool installer). Open https://brew.sh, follow the one step there, then run ./setup.sh again."
if [ ! -d .venv ] && [ "$(df -g . | awk 'NR==2{print $4}')" -lt 10 ]; then stop "less than 10 GB free on this Mac. Make room first."; fi

say "1/5 Video tools"
for t in ffmpeg:ffmpeg whisper-cli:whisper-cpp uv:uv; do command -v "${t%%:*}" >/dev/null || brew install "${t##*:}"; done

say "2/5 Python parts"
[ -x .venv/bin/python ] || uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -q -r requirements.txt

say "3/5 Speech models (about 3 GB, only the first time)"
good() { [ -f "$1" ] && echo "$2  $1" | shasum -a 256 -c - >/dev/null 2>&1; }
get() {  # file, address, checksum: a broken or changed download is never used
  [ ! -f "$1" ] || return 0
  mkdir -p "$(dirname "$1")"
  if ! good "$1.part" "$3"; then
    curl -fL -C - --retry 3 -o "$1.part" "$2" || stop "the download stopped. Check the internet connection, then run ./setup.sh again. It goes on where it stopped."
    good "$1.part" "$3" || { mv "$1.part" "$1.bad"; stop "the download of $1 is broken. Run ./setup.sh again."; }
  fi
  mv "$1.part" "$1"
}
get models/ggml-large-v3-turbo.bin https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo.bin 1fc70f774d38eb169993ac391eea357ef47c88757ef72ee5943879b7e8e2bc69
get models/torch/checkpoints/model.pt https://dl.fbaipublicfiles.com/mms/torchaudio/ctc_alignment_mling_uroman/model.pt 20ef12963ab4924bef49ac4fc7f58ad5da2ee43b2c11bc8c853c9b90ecdbc680

say "4/5 Face and text finder"
S=.claude/skills/metagon-video-edit/scripts
for b in face_track read_text; do [ "$S/.$b" -nt "$S/$b.swift" ] || swiftc -O -o "$S/.$b" "$S/$b.swift"; done

say "5/5 Test run"
mkdir -p jobs
.venv/bin/python selftest.py
say "READY. Say what you want to do."
[ -z "$RESTART" ] || say "One last thing: quit the Claude app (Cmd and Q), open it again, and open this folder."
