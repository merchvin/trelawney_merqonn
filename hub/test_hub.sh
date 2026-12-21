#!/usr/bin/env bash
set -e
echo "Starte Test-Hub auf http://localhost:8001 (Beenden mit Strg+C)..."
HUB_PORT=8001 python3 "$HOME/trelawney/hub/app.py"
