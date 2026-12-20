#!/usr/bin/env bash
if ! ss -tln | grep -q ':8000 '; then
    nohup python3 "$HOME/trelawney/hub/app.py" > "$HOME/trelawney/hub/logs/hub.log" 2>&1 &
    sleep 1
fi
xdg-open "http://localhost:8000" >/dev/null 2>&1 &
