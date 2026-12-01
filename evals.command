#!/bin/bash
# Runs the six scripted cases against real EESI sessions (no microphone needed).
cd "$(dirname "$0")"
set -a; source .env; set +a
source .venv/bin/activate
export SSL_CERT_FILE="$(python -m certifi)"
python evals/run_evals.py --runs ${RUNS:-1} 2>&1 | tee evals/last-run.txt
echo "== DONE"
