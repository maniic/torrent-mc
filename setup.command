#!/bin/bash
# One-time setup on macOS: Python environment, install, offline tests, and a quick check that EESI is reachable.
# Double-click in Finder, or run ./setup.command in Terminal. Safe to run again.
cd "$(dirname "$0")"
echo "== Torrent setup ($(sw_vers -productVersion 2>/dev/null) $(uname -m))"

PY=$(command -v python3.13 || command -v python3.12 || command -v python3.11 || command -v python3.10 || command -v python3)
if [ -z "$PY" ]; then echo "!! Python 3.10+ not found. Install it from python.org, then run this again."; read -n1 -p "Press any key to close"; exit 1; fi
echo "== Python: $($PY --version 2>&1)"

[ -d .venv ] || "$PY" -m venv .venv
source .venv/bin/activate
pip install -q --upgrade pip
if pip install -q -e ".[dev]"; then echo "== Installed"; else echo "!! Install failed (see above)"; read -n1 -p "Press any key to close"; exit 1; fi
python -m pytest -q tests 2>&1 | tail -1

if [ ! -f .env ]; then cp .env.example .env; chmod 600 .env; fi
if grep -q "your-key-here" .env; then
  echo
  echo "!! Put your EESI API key in the .env file in this folder (platform.eesi.ai > API keys), then run setup again."
  open -e .env 2>/dev/null
  read -n1 -p "Press any key to close"; exit 0
fi

set -a; source .env; set +a
export SSL_CERT_FILE="$(python -m certifi)"
code=$(curl -s -o /dev/null -w "%{http_code}" --max-time 10 -H "Authorization: Bearer $EESI_API_KEY" https://api.eesi.ai/v1/models)
case "$code" in
  200) echo "== EESI key works" ;;
  401) echo "!! EESI rejected the key in .env. Check it and run setup again." ;;
  *)   echo "!! Could not reach EESI (HTTP $code). Check your internet connection." ;;
esac

echo "== Minecraft worlds found:"
python -m torrent worlds
echo
echo "Setup done. Next: install the mod (see README), then double-click play.command."
read -n1 -p "Press any key to close"
