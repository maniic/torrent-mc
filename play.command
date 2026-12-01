#!/bin/bash
# Start Torrent. Uses your most recently played Minecraft world, or the world folder path written in a file named .world.
# Double-click in Finder, or run ./play.command in Terminal. Close the window (or Ctrl+C) to stop him.
cd "$(dirname "$0")"
if [ ! -d .venv ] || [ ! -f .env ]; then echo "Run setup.command first."; read -n1 -p "Press any key to close"; exit 1; fi
set -a; source .env; set +a
source .venv/bin/activate
export SSL_CERT_FILE="$(python -m certifi)"
[ -d fixtures ] || python -m torrent fixtures fixtures >/dev/null
WORLD="$(cat .world 2>/dev/null)"
[ -n "$WORLD" ] || WORLD="$(python -c 'from torrent.save_files import find_worlds; w=find_worlds(); print(w[0] if w else "fixtures/returning-rider")')"
echo "World: $WORLD"
python -m torrent play "$WORLD" $(cat .play-flags 2>/dev/null)
