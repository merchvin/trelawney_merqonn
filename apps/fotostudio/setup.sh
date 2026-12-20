#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if command -v apt-get >/dev/null 2>&1; then
    if ! PATH="/usr/sbin:/sbin:$PATH" ldconfig -p 2>/dev/null | grep -q libzbar; then
        echo "Installiere libzbar0 fuer pyzbar..."
        sudo apt-get update && sudo apt-get install -y libzbar0
    fi
fi

python3 -m venv venv
./venv/bin/pip install --upgrade pip
./venv/bin/pip install -r requirements.txt
echo "Fertig: $(pwd)/venv ist einsatzbereit."
