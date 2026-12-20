import json
import os
import signal
import socket
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORT = 8000
HUB_DIR = Path(__file__).resolve().parent
APPS_CONFIG = HUB_DIR / "apps.json"
LOG_DIR = HUB_DIR / "logs"
LOG_DIR.mkdir(exist_ok=True)

RUNNING_PROCS = {}


def load_apps():
    if not APPS_CONFIG.exists():
        return []
    try:
        data = json.loads(APPS_CONFIG.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def is_port_open(port):
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=0.35):
            return True
    except OSError:
        return False


def app_status_list():
    items = []
    for app in load_apps():
        app_id = app["id"]
        port = int(app["port"])
        proc = RUNNING_PROCS.get(app_id)
        if proc is not None and proc.poll() is not None:
            RUNNING_PROCS.pop(app_id, None)
            proc = None
        workdir = (HUB_DIR / app["workdir"]).resolve()
        entry_script = workdir / app["command"][-1]
        items.append({
            "id": app_id,
            "name": app.get("name", app_id),
            "icon": app.get("icon", "🧩"),
            "description": app.get("description", ""),
            "port": port,
            "running": is_port_open(port),
            "ready": entry_script.exists(),
        })
    return items


def start_app(app_id):
    apps = {a["id"]: a for a in load_apps()}
    app = apps.get(app_id)
    if not app:
        return False, "Anwendung nicht gefunden."
    if is_port_open(app["port"]):
        return True, f"{app['name']} läuft bereits auf Port {app['port']}."
    workdir = (HUB_DIR / app["workdir"]).resolve()
    entry_script = workdir / app["command"][-1]
    if not entry_script.exists():
        return False, f"Noch nicht angelegt: {entry_script}"
    log_file = open(LOG_DIR / f"{app_id}.log", "ab")
    proc = subprocess.Popen(
        app["command"],
        cwd=str(workdir),
        stdout=log_file,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    RUNNING_PROCS[app_id] = proc
    return True, f"{app['name']} wird gestartet (Port {app['port']})..."


def stop_app(app_id):
    proc = RUNNING_PROCS.pop(app_id, None)
    if proc is not None and proc.poll() is None:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            proc.wait(timeout=3)
        except Exception:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except Exception:
                pass
        return True, f"Anwendung '{app_id}' gestoppt."
    return True, f"Anwendung '{app_id}' war nicht über den Hub aktiv."


HTML = r"""<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Trelawney Hub</title>
<style>
  * { box-sizing: border-box; }
  body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #121214; color: #f5f5f7; margin: 0; padding: 28px; }
  .wrap { max-width: 980px; margin: 0 auto; }
  header { display: flex; justify-content: space-between; align-items: baseline; flex-wrap: wrap; gap: 10px; margin-bottom: 22px; }
  h1 { margin: 0; font-size: 26px; }
  .sub { color: #a1a1a6; font-size: 14px; }
  .status-bar { min-height: 22px; font-size: 13px; color: #64d2ff; margin-bottom: 14px; }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 16px; }
  .card { background: #1e1e22; border: 1px solid #303036; border-radius: 14px; padding: 18px; display: flex; flex-direction: column; gap: 10px; }
  .card-top { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
  .title { font-size: 18px; font-weight: 700; }
  .badge { font-size: 12px; font-weight: 600; padding: 3px 10px; border-radius: 999px; background: #2c2c30; color: #a1a1a6; }
  .badge.on { background: rgba(48, 209, 88, 0.16); color: #30d158; }
  .badge.todo { background: rgba(255, 159, 10, 0.16); color: #ffd08a; }
  .desc { font-size: 13px; color: #b5b5bc; line-height: 1.5; flex: 1; }
  .meta { font-size: 12px; color: #8e8e93; }
  .actions { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 4px; }
  .btn { border: none; border-radius: 9px; padding: 9px 14px; font-size: 13px; font-weight: 600; cursor: pointer; text-decoration: none; display: inline-flex; align-items: center; gap: 6px; }
  .btn-start { background: #30d158; color: #08200f; }
  .btn-open { background: #0a84ff; color: #fff; }
  .btn-stop { background: #2c2c30; color: #ff6961; border: 1px solid #44444a; }
  .btn:disabled { opacity: 0.4; cursor: not-allowed; }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>Trelawney Hub</h1>
      <div class="sub">Zentrale Startoberfläche auf Node f · Port 8000 · Erweiterbar über <code>hub/apps.json</code></div>
    </div>
  </header>
  <div id="msg" class="status-bar"></div>
  <div id="grid" class="grid"></div>
</div>
<script>
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

async function loadApps() {
  const res = await fetch("/api/apps");
  const apps = await res.json();
  const grid = document.getElementById("grid");
  grid.innerHTML = "";
  apps.forEach(a => {
    const badge = a.running
      ? '<span class="badge on">● Läuft</span>'
      : (a.ready ? '<span class="badge">● Gestoppt</span>' : '<span class="badge todo">○ Noch leer</span>');
    const url = `${location.protocol}//${location.hostname}:${a.port}`;
    const card = document.createElement("div");
    card.className = "card";
    card.innerHTML = `
      <div class="card-top">
        <div class="title">${esc(a.icon)} ${esc(a.name)}</div>
        ${badge}
      </div>
      <div class="desc">${esc(a.description)}</div>
      <div class="meta">Port: ${a.port}</div>
      <div class="actions">
        ${a.running
          ? `<a class="btn btn-open" href="${url}" target="_blank">↗ Öffnen</a>
             <button class="btn btn-stop" onclick="ctrl('${esc(a.id)}', 'stop')">■ Stop</button>`
          : `<button class="btn btn-start" ${a.ready ? "" : "disabled"} onclick="ctrl('${esc(a.id)}', 'start')">▶ Starten</button>`}
      </div>
    `;
    grid.appendChild(card);
  });
}

async function ctrl(id, action) {
  const res = await fetch(`/api/${action}/${encodeURIComponent(id)}`, { method: "POST" });
  const data = await res.json();
  document.getElementById("msg").textContent = data.message || "";
  setTimeout(loadApps, 700);
}

loadApps();
setInterval(loadApps, 3000);
</script>
</body>
</html>
"""


class HubHandler(BaseHTTPRequestHandler):
    def send_json(self, obj, status=200):
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path == "/api/apps":
            self.send_json(app_status_list())
            return
        if self.path in ("/", "/index.html"):
            raw = HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        self.send_error(404)

    def do_POST(self):
        if self.path.startswith("/api/start/"):
            ok, msg = start_app(self.path.split("/api/start/", 1)[1])
            self.send_json({"ok": ok, "message": msg}, 200 if ok else 400)
            return
        if self.path.startswith("/api/stop/"):
            ok, msg = stop_app(self.path.split("/api/stop/", 1)[1])
            self.send_json({"ok": ok, "message": msg})
            return
        self.send_error(404)

    def log_message(self, format, *args):
        pass


class ReusableServer(ThreadingHTTPServer):
    allow_reuse_address = True


if __name__ == "__main__":
    srv = ReusableServer(("0.0.0.0", PORT), HubHandler)
    print(f"Trelawney Hub läuft auf http://localhost:{PORT}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        srv.server_close()