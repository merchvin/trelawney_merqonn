"""Show only Codex usage counters from the newest local session events."""
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

zone = ZoneInfo("Europe/Berlin")
paths = sorted((Path.home()/".codex/sessions").rglob("*.jsonl"),
               key=lambda p: p.stat().st_mtime, reverse=True)
latest = None
for path in paths:
    if latest and path.stat().st_mtime < latest[0].timestamp():
        break
    with path.open('rb') as f:
        for line in f:
            if b'"rate_limits":{' not in line:
                continue
            try:
                event = json.loads(line)
                limits = event['payload'].get('rate_limits')
                if not limits or limits.get('limit_id') != 'codex':
                    continue
                stamp = datetime.fromisoformat(event['timestamp'].replace('Z', '+00:00'))
                if not latest or stamp > latest[0]:
                    latest = stamp, limits
            except (ValueError, KeyError, AttributeError):
                continue
if not latest:
    raise SystemExit("Keine Codex-Limitdaten gefunden.")
stamp, limits = latest
print("Codex · Stand", stamp.astimezone(zone).strftime('%d.%m.%Y %H:%M %Z'))
for key in ('primary', 'secondary'):
    window = limits.get(key)
    if window:
        reset = datetime.fromtimestamp(window['resets_at'], zone)
        remaining = f"{100-window['used_percent']:g} % frei" if reset > datetime.now(zone) else "Daten abgelaufen"
        print(window['window_minutes']//60, "h ·", remaining, "· Reset", reset.strftime('%d.%m. %H:%M %Z'))
