#!/bin/sh
# Container entrypoint: build the canonical layer (printing each stage as it
# runs), then hand off to the Go API. `exec` replaces the shell so the API
# receives signals (Ctrl-C / docker stop) directly.
set -e

echo "=================================================="
echo " Mini Hotels Layer — container start"
echo "=================================================="
echo
echo "[1/2] Building canonical layer (run_pipeline.py)…"
echo "--------------------------------------------------"
python3 -u run_pipeline.py
echo
echo "[2/2] Starting API + UI on http://localhost:8080 …"
echo "--------------------------------------------------"
cd /app/api
exec ./hotels-api
