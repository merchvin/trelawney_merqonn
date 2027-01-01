import json
from html import escape
import os
import re
import signal
import socket
import subprocess
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

if __package__:
    from . import mailer
else:
    import mailer

PORT = int(os.environ.get("HUB_PORT", "8000"))
HUB_DIR = Path(__file__).resolve().parent
BASE_DIR = HUB_DIR.parent
APPS_CONFIG = HUB_DIR / "apps.json"
MASTERPLAN_PATH = BASE_DIR / "MASTERPLAN.md"
PACK_SCRIPT = BASE_DIR / "scripts" / "pack_context.sh"
LOG_DIR = HUB_DIR / "logs"
LOG_DIR.mkdir(exist_ok=True)

RUNNING_PROCS = {}

LEVEL_SUBDIRS = {
    "1": "projekte/01_handel",
    "2": "projekte/02_plattform",
    "3": "projekte/03_labor",
    "4": "projekte/04_visionen",
}

ALLOWED_DOC_FILES = ("STATUS.md", "IDEEN.md", "KONZEPT.md")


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
        try:
            rel_dir = workdir.relative_to(BASE_DIR).as_posix()
        except ValueError:
            rel_dir = app_id
        items.append({
            "id": app_id,
            "name": app.get("name", app_id),
            "icon": app.get("icon", "🧩"),
            "description": app.get("description", ""),
            "port": port,
            "rel_dir": rel_dir,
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
    apps = {a["id"]: a for a in load_apps()}
    app = apps.get(app_id)
    if app and is_port_open(app["port"]):
        try:
            workdir = str((HUB_DIR / app["workdir"]).resolve())
            script = app["command"][-1]
            res = subprocess.run(
                ["pkill", "-f", f"{workdir}.*{script}"],
                capture_output=True,
                text=True,
                timeout=3,
            )
            if res.returncode == 0:
                return True, f"Anwendung '{app_id}' gestoppt."
        except Exception:
            pass
    return True, f"Anwendung '{app_id}' war nicht über den Hub aktiv."


def _safe_project_dir(rel_dir):
    clean = str(rel_dir or "").strip().strip("/")
    if not clean or ".." in clean.split("/"):
        return None
    target = (BASE_DIR / clean).resolve()
    try:
        target.relative_to(BASE_DIR.resolve())
    except ValueError:
        return None
    return target if target.is_dir() else None


def _read_status_preview(proj_dir):
    p = proj_dir / "STATUS.md"
    if not p.exists():
        return {"stand": "", "next_step": ""}
    txt = p.read_text(encoding="utf-8", errors="replace")
    stand = ""
    m_stand = re.search(r"^Stand:\s*(.+)$", txt, re.M)
    if m_stand:
        stand = m_stand.group(1).strip()
    next_step = ""
    m_next = re.search(r"^##\s+.*Nächster.*?\n([\s\S]+?)(?:\n##\s+|\Z)", txt, re.M | re.I)
    if m_next:
        for line in m_next.group(1).splitlines():
            line = line.strip()
            if line:
                next_step = re.sub(r"^[-*0-9.)\s]+", "", line).strip()
                break
    return {"stand": stand, "next_step": next_step}


def parse_masterplan():
    levels = []
    if not MASTERPLAN_PATH.exists():
        return levels
    current = None
    for raw in MASTERPLAN_PATH.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        m_lvl = re.match(r"^##\s+Ebene\s+(\d+)\s*[–-]\s*(.+)$", line)
        if m_lvl:
            current = {
                "nr": m_lvl.group(1),
                "title": m_lvl.group(2).strip(),
                "projects": [],
            }
            levels.append(current)
            continue
        if current is not None and line.startswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if len(cells) < 4:
                continue
            if cells[0].lower().startswith("projekt") or set(cells[0]) <= set("-: "):
                continue
            name = re.sub(r"\*\*(.+?)\*\*", r"\1", cells[0]).strip()
            rel_dir = cells[1].strip("` ").strip("/")
            status = re.sub(r"\*\*(.+?)\*\*", r"\1", cells[2]).strip()
            milestone = cells[3].strip()
            pdir = _safe_project_dir(rel_dir)
            st_info = _read_status_preview(pdir) if pdir else {"stand": "", "next_step": ""}
            has_docs = bool(pdir and any((pdir / fn).exists() for fn in ALLOWED_DOC_FILES))
            current["projects"].append({
                "name": name,
                "rel_dir": rel_dir,
                "status": status,
                "milestone": milestone,
                "stand": st_info["stand"],
                "next_step": st_info["next_step"] or milestone,
                "exists": bool(pdir),
                "has_docs": has_docs,
            })
    return levels


def get_git_status():
    if not (BASE_DIR / ".git").exists():
        return {"enabled": False, "dirty": [], "dirty_count": 0, "ahead": 0, "branch": "", "last_commit": ""}
    try:
        st = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=str(BASE_DIR),
            capture_output=True,
            text=True,
            timeout=5,
        )
        dirty = [ln for ln in st.stdout.splitlines() if ln.strip()]
        br = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=str(BASE_DIR),
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout.strip()
        ahead = 0
        ah = subprocess.run(
            ["git", "rev-list", "--count", "@{u}..HEAD"],
            cwd=str(BASE_DIR),
            capture_output=True,
            text=True,
            timeout=5,
        )
        if ah.returncode == 0 and ah.stdout.strip().isdigit():
            ahead = int(ah.stdout.strip())
        lc = subprocess.run(
            ["git", "log", "-1", "--format=%cd · %s", "--date=format:%d.%m.%Y %H:%M"],
            cwd=str(BASE_DIR),
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout.strip()
        return {
            "enabled": True,
            "dirty": dirty,
            "dirty_count": len(dirty),
            "ahead": ahead,
            "branch": br or "main",
            "last_commit": lc,
        }
    except Exception as exc:
        return {"enabled": True, "error": str(exc), "dirty": [], "dirty_count": 0, "ahead": 0}


def git_backup(message):
    msg = (message or "").strip() or f"Sicherung über Trelawney Hub ({datetime.now().strftime('%d.%m.%Y %H:%M')})"
    try:
        st = get_git_status()
        if st.get("dirty_count", 0) > 0:
            subprocess.run(["git", "add", "-A"], cwd=str(BASE_DIR), check=True, capture_output=True, text=True, timeout=15)
            c = subprocess.run(
                ["git", "commit", "-m", msg],
                cwd=str(BASE_DIR),
                capture_output=True,
                text=True,
                timeout=15,
            )
            if c.returncode != 0 and "nothing to commit" not in (c.stdout + c.stderr).lower():
                return False, (c.stderr or c.stdout or "Git-Commit fehlgeschlagen.").strip()
        p = subprocess.run(
            ["git", "push"],
            cwd=str(BASE_DIR),
            capture_output=True,
            text=True,
            timeout=30,
        )
        if p.returncode != 0:
            return False, f"Lokal gespeichert, aber GitHub-Push fehlgeschlagen: {(p.stderr or p.stdout).strip()}"
        return True, "Alles lokal gespeichert und sicher auf GitHub hochgeladen."
    except Exception as exc:
        return False, f"Git-Fehler: {exc}"


def build_snapshot(target):
    t = str(target or "").strip().strip("/")
    if not t:
        return None, None, "Kein Ziel für Snapshot angegeben."
    if t != "uebersicht" and not _safe_project_dir(t):
        if not re.match(r"^[a-zA-Z0-9_-]+$", t):
            return None, None, "Ungültiges Snapshot-Ziel."
    if not PACK_SCRIPT.exists():
        return None, None, f"Skript fehlt: {PACK_SCRIPT}"
    res = subprocess.run(
        ["bash", str(PACK_SCRIPT), t],
        cwd=str(BASE_DIR),
        capture_output=True,
        text=True,
        timeout=20,
    )
    if res.returncode != 0:
        return None, None, (res.stderr or res.stdout or "Snapshot konnte nicht erstellt werden.").strip()
    out_path = None
    for line in res.stdout.splitlines():
        m = re.search(r"(/[^\s]+\.md)", line)
        if m and Path(m.group(1)).exists():
            out_path = Path(m.group(1))
    if not out_path:
        snaps = sorted((BASE_DIR / "snapshots").glob("kontext_*.md"), key=lambda p: p.stat().st_mtime, reverse=True)
        if snaps:
            out_path = snaps[0]
    if not out_path or not out_path.exists():
        return None, None, "Snapshot-Datei wurde nicht gefunden."
    return out_path.name, out_path.read_bytes(), None


def create_new_project(ebene, title, goal, push_to_github=False):
    ebene = str(ebene or "").strip()
    title = str(title or "").strip()
    goal = str(goal or "").strip() or "Idee grob festhalten und ersten kleinen Meilenstein definieren."
    if ebene not in LEVEL_SUBDIRS:
        return False, "Bitte Ebene 1, 2, 3 oder 4 auswählen."
    if not title:
        return False, "Bitte einen Projektnamen eingeben."

    slug = title.lower()
    for a, b in [("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")]:
        slug = slug.replace(a, b)
    slug = re.sub(r"[^a-z0-9]+", "_", slug).strip("_") or "neues_projekt"

    rel_dir = f"{LEVEL_SUBDIRS[ebene]}/{slug}"
    full_dir = BASE_DIR / rel_dir
    if full_dir.exists():
        return False, f"Ordner {rel_dir} existiert bereits."

    today = datetime.now().strftime("%d.%m.%Y")
    full_dir.mkdir(parents=True, exist_ok=True)
    (full_dir / "KONZEPT.md").write_text(
        f"# {title} – Konzept\n\n## Ziel & Vision\n{goal}\n\n## Feste Regeln & Entscheidungen\n- (Hier halten wir getroffene Grundsatzentscheidungen fest.)\n",
        encoding="utf-8",
    )
    (full_dir / "STATUS.md").write_text(
        f"# {title} – Status\nStand: {today}\n\n## Aktueller Stand\n- Projektakte neu angelegt (Status: Geparkt).\n\n## Nächster Schritt\n- Idee im Gespräch konkretisieren und ersten kleinen, testbaren Meilenstein festlegen.\n",
        encoding="utf-8",
    )
    (full_dir / "IDEEN.md").write_text(
        f"# {title} – Ideen-Parkplatz\n\n- {goal}\n",
        encoding="utf-8",
    )

    if MASTERPLAN_PATH.exists():
        lines = MASTERPLAN_PATH.read_text(encoding="utf-8").splitlines()
        marker = f"## Ebene {ebene}"
        in_sec = False
        last_table_idx = -1
        for i, line in enumerate(lines):
            if line.startswith("## Ebene "):
                if in_sec:
                    break
                if line.startswith(marker):
                    in_sec = True
            elif in_sec and line.strip().startswith("|"):
                last_table_idx = i
        safe_title = title.replace("|", "/")
        safe_goal = goal.replace("|", "/")
        new_row = f"| **{safe_title}** | `{rel_dir}/` | Geparkt | {safe_goal} |"
        if last_table_idx >= 0:
            lines.insert(last_table_idx + 1, new_row)
        else:
            lines.append(new_row)
        MASTERPLAN_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")

    msg = f"Projekt '{title}' unter {rel_dir}/ angelegt und im Masterplan eingetragen."
    if push_to_github:
        _, git_msg = git_backup(f"Neues Projekt angelegt: {title} ({rel_dir})")
        msg += f" {git_msg}"
    return True, msg


def decision_notes():
    """Render the curated notes and the current bindery draft as plain text."""
    notes = HUB_DIR / "entscheidungen.md"
    draft = BASE_DIR / "projekte/01_handel/eigenproduktion/Buchbinderei.md"
    try:
        lines = notes.read_text(encoding="utf-8").splitlines()
    except OSError:
        return "<p>Die Notizen sind derzeit nicht verfügbar.</p>"
    parts = []
    for line in lines:
        if line.startswith("## "):
            parts.append(f'<h2 class="sec">{escape(line[3:])}</h2>')
        elif line.startswith("### "):
            parts.append([f"<summary>{escape(line[4:])}</summary>"])
        elif line.strip() and parts and isinstance(parts[-1], list):
            parts[-1].append(f"<p>{escape(line)}</p>")
    try:
        letter = draft.read_text(encoding="utf-8").removeprefix("# ")
        pos = next((i + 1 for i, part in enumerate(parts) if isinstance(part, list) and
                    "Buchbinderei" in part[0]), len(parts))
        parts.insert(pos, ["<summary>Anfrage an die Buchbinderei · Entwurf</summary>",
                      f'<div class="letter">{escape(letter)}</div>'])
    except OSError:
        pass
    return "".join(part if isinstance(part, str) else
                   "<details>" + "".join(part) + "</details>" for part in parts)


HTML = r"""<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Trelawney Hub</title>
<style>
  * { box-sizing: border-box; }
  body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #111114; color: #f5f5f7; margin: 0; padding: 24px; }
  .wrap { max-width: 1120px; margin: 0 auto; }
  .test-banner { background: #ff9f0a; color: #1c1200; font-weight: 700; padding: 10px 14px; border-radius: 10px; margin-bottom: 16px; display: none; }
  header { display: flex; justify-content: space-between; align-items: flex-start; flex-wrap: wrap; gap: 14px; margin-bottom: 18px; }
  h1 { margin: 0; font-size: 26px; display: flex; align-items: center; gap: 10px; }
  .sub { color: #a1a1a6; font-size: 13px; margin-top: 4px; }
  .top-actions { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
  .git-bar { background: #1a1a1f; border: 1px solid #2e2e36; border-radius: 12px; padding: 12px 16px; margin-bottom: 18px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; }
  .git-info { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; font-size: 13px; }
  .dot { width: 10px; height: 10px; border-radius: 50%; display: inline-block; }
  .dot-ok { background: #30d158; box-shadow: 0 0 8px rgba(48,209,88,0.6); }
  .dot-warn { background: #ffd60a; box-shadow: 0 0 8px rgba(255,214,10,0.5); }
  .status-bar { min-height: 20px; font-size: 13px; color: #64d2ff; margin-bottom: 14px; }
  h2.sec { font-size: 17px; margin: 24px 0 12px; color: #e5e5ea; display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(310px, 1fr)); gap: 16px; }
  .card { background: #1c1c21; border: 1px solid #2f2f37; border-radius: 14px; padding: 18px; display: flex; flex-direction: column; gap: 10px; }
  .card-top { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
  .title { font-size: 17px; font-weight: 700; }
  .badge { font-size: 12px; font-weight: 600; padding: 3px 10px; border-radius: 999px; background: #2c2c32; color: #a1a1a6; white-space: nowrap; }
  .badge.on { background: rgba(48, 209, 88, 0.16); color: #30d158; }
  .badge.focus { background: rgba(10, 132, 255, 0.2); color: #64d2ff; }
  .badge.todo { background: rgba(255, 159, 10, 0.16); color: #ffd08a; }
  .desc { font-size: 13px; color: #b5b5bc; line-height: 1.5; flex: 1; }
  .meta { font-size: 12px; color: #8e8e93; }
  .actions { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 4px; }
  .btn { border: none; border-radius: 9px; padding: 8px 13px; font-size: 13px; font-weight: 600; cursor: pointer; text-decoration: none; display: inline-flex; align-items: center; gap: 6px; font-family: inherit; }
  .btn-sm { padding: 5px 10px; font-size: 12px; border-radius: 7px; }
  .btn-start { background: #30d158; color: #08200f; }
  .btn-open { background: #0a84ff; color: #fff; }
  .btn-dark { background: #2a2a31; color: #f5f5f7; border: 1px solid #3f3f48; }
  .btn-warn { background: #ffd60a; color: #1c1500; }
  .btn-stop { background: #2c2c30; color: #ff6961; border: 1px solid #44444a; }
  .btn:disabled { opacity: 0.4; cursor: not-allowed; }
  .level-card { background: #19191e; border: 1px solid #2b2b33; border-radius: 14px; padding: 14px 16px; margin-bottom: 14px; }
  .level-head { font-size: 14px; font-weight: 700; color: #d1d1d6; margin-bottom: 10px; }
  .proj-table { width: 100%; border-collapse: collapse; font-size: 13px; }
  .proj-table th, .proj-table td { padding: 9px 8px; border-top: 1px solid #292930; text-align: left; vertical-align: middle; }
  .proj-table th { border-top: none; color: #8e8e93; font-weight: 600; font-size: 12px; }
  .proj-next { color: #b5b5bc; font-size: 12px; margin-top: 2px; }
  .modal-bg { position: fixed; inset: 0; background: rgba(0,0,0,0.74); display: none; align-items: center; justify-content: center; z-index: 9999; padding: 16px; }
  .modal { background: #1c1c21; border: 1px solid #3a3a44; border-radius: 14px; max-width: 680px; width: 100%; padding: 20px; max-height: 90vh; overflow-y: auto; }
  .field { margin-bottom: 12px; }
  .field label { display: block; font-size: 12px; color: #a1a1a6; margin-bottom: 4px; }
  .field input, .field select, .field textarea { width: 100%; background: #2a2a31; border: 1px solid #43434d; color: #fff; border-radius: 8px; padding: 9px 11px; font-size: 14px; font-family: inherit; }
  .field textarea { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 13px; line-height: 1.45; }
  .tabs { display: flex; gap: 6px; margin-bottom: 10px; }
  .tab { background: #2a2a31; color: #b5b5bc; border: 1px solid #3e3e48; border-radius: 8px; padding: 6px 12px; font-size: 12px; font-weight: 600; cursor: pointer; }
  .tab.active { background: #0a84ff; color: #fff; border-color: #0a84ff; }
  .dirty-list { background: #131317; border: 1px solid #2e2e36; border-radius: 8px; padding: 8px 10px; font-family: monospace; font-size: 12px; max-height: 140px; overflow-y: auto; color: #ffd08a; margin-bottom: 10px; white-space: pre-wrap; }
  .hub-nav { display:flex; gap:16px; border-bottom:1px solid #393941; margin-bottom:18px; }
  .hub-nav a { padding:10px 4px; color:#b5b5bc; text-decoration:none; font-size:14px; font-weight:600; }
  .hub-nav a[aria-current] { color:#74c9ff; border-bottom:3px solid #0a84ff; }
  #notes details { background:#1c1c21; border:1px solid #34343d; border-radius:12px; margin-bottom:8px; }
  #notes summary { padding:16px; cursor:pointer; font-weight:600; }
  #notes summary::marker { color:#74c9ff; }
  #notes details[open] { border-color:#41759c; }
  #notes details[open] summary { color:#74c9ff; }
  #notes p, #notes .letter { margin:0 16px 16px; line-height:1.55; max-width:80ch; color:#dedee5; }
  #notes .letter { white-space:pre-wrap; }
  @media(max-width:550px) { body { padding:12px; } .hub-nav { gap:8px; } .grid { grid-template-columns:1fr; } }
</style>
</head>
<body>
<div class="wrap">
  <div id="testBanner" class="test-banner">⚠️ TEST-MODUS (Port <span id="testPort"></span>) – Deine echte Startseite auf Port 8000 bleibt davon unberührt.</div>

  <header>
    <div>
      <h1>Trelawney Hub</h1>
      <div class="sub">Deine Startseite für Betrieb &amp; Entwicklung · Port <span id="portLabel">8000</span></div>
    </div>
    <div class="top-actions">
      <button class="btn btn-dark" onclick="location.href='/mail'">✉ E-Mail</button>
      <button class="btn btn-dark" onclick="downloadSnapshot('uebersicht')">📦 Gesamt-Übersicht</button>
      <button class="btn btn-dark" onclick="downloadSnapshot('hub')">🛠️ Hub-Snapshot</button>
      <button class="btn btn-open" onclick="openNewProject()">➕ Neues Projekt</button>
    </div>
  </header>

  <nav class="hub-nav" aria-label="Hub-Bereiche">
    <a href="#start" aria-current="page">Übersicht</a>
    <a href="#entscheidungen">Entscheidungen &amp; nächste Schritte</a>
  </nav>
  <section id="notes" aria-label="Entscheidungen und nächste Schritte" hidden>
    <div class="sub">Stand 01.01.2027 · Zum Nachlesen einen Punkt aufklappen.</div>
    <!-- DECISION_NOTES -->
  </section>
  <section id="overview" aria-label="Übersicht">
  <div class="git-bar">
    <div class="git-info">
      <span id="gitDot" class="dot dot-ok"></span>
      <strong id="gitTitle">GitHub-Tresor wird geprüft…</strong>
      <span id="gitMeta" class="meta"></span>
    </div>
    <div class="top-actions">
      <button class="btn btn-sm btn-dark" onclick="refreshAll()">🔄 Aktualisieren</button>
      <button id="gitSaveBtn" class="btn btn-sm btn-start" onclick="openGitModal()">💾 Auf GitHub sichern</button>
    </div>
  </div>

  <div id="msg" class="status-bar"></div>

  <h2 class="sec">⚡ Laufende Anwendungen</h2>
  <div id="grid" class="grid"></div>

  <h2 class="sec">
    <span>🗂️ Projekte &amp; Entwicklung (Masterplan · Ebenen 1–4)</span>
    <span class="meta">Klick auf „📦 Snapshot“ lädt die Datei direkt für Deinen neuen Gemini-Chat herunter</span>
  </h2>
  <div id="levels"></div>
  </section>
</div>

<!-- Modal: Neues Projekt -->
<div id="newProjModal" class="modal-bg" onclick="if(event.target===this) closeModal('newProjModal')">
  <div class="modal">
    <div class="card-top" style="margin-bottom:12px;">
      <strong style="font-size:17px;">➕ Neues Projekt anlegen</strong>
      <button class="btn btn-sm btn-dark" onclick="closeModal('newProjModal')">✕</button>
    </div>
    <div class="field">
      <label>Ebene im Masterplan</label>
      <select id="npEbene">
        <option value="1">Ebene 1 – Der Motor (Handel, Umsatz &amp; Datenfundament)</option>
        <option value="2">Ebene 2 – Eigene Plattform (Shop, Web-Module)</option>
        <option value="3">Ebene 3 – F&amp;E-Labor (Hardware, Blender, Prototypen)</option>
        <option value="4">Ebene 4 – Eigene Visionen &amp; Unternehmungen (ohne Hub/Software)</option>
      </select>
    </div>
    <div class="field">
      <label>Projektname</label>
      <input type="text" id="npTitle" placeholder="z. B. Funketiketten ESL oder Motorsport-Ferien-Camp">
    </div>
    <div class="field">
      <label>Kurze Beschreibung / Ziel (1 Satz)</label>
      <input type="text" id="npGoal" placeholder="Worum geht es und was ist der erste kleine Meilenstein?">
    </div>
    <div class="field">
      <label style="display:flex; align-items:center; gap:8px; color:#f5f5f7; font-size:13px;">
        <input type="checkbox" id="npPush" checked style="width:auto;"> Direkt in Git speichern &amp; auf GitHub sichern
      </label>
    </div>
    <div id="npStatus" class="status-bar" style="margin-bottom:8px;"></div>
    <div class="actions" style="justify-content:flex-end;">
      <button class="btn btn-dark" onclick="closeModal('newProjModal')">Abbrechen</button>
      <button class="btn btn-start" id="npSubmit" onclick="submitNewProject()">✓ Projekt anlegen</button>
    </div>
  </div>
</div>

<!-- Modal: Projekt-Akte -->
<div id="docModal" class="modal-bg" onclick="if(event.target===this) closeModal('docModal')">
  <div class="modal">
    <div class="card-top" style="margin-bottom:10px;">
      <strong id="docTitle" style="font-size:16px;">Projektakte</strong>
      <button class="btn btn-sm btn-dark" onclick="closeModal('docModal')">✕</button>
    </div>
    <div class="tabs">
      <button class="tab active" id="tab-STATUS.md" onclick="switchDocFile('STATUS.md')">STATUS.md</button>
      <button class="tab" id="tab-IDEEN.md" onclick="switchDocFile('IDEEN.md')">IDEEN.md</button>
      <button class="tab" id="tab-KONZEPT.md" onclick="switchDocFile('KONZEPT.md')">KONZEPT.md</button>
    </div>
    <div class="field">
      <textarea id="docContent" rows="15"></textarea>
    </div>
    <div id="docStatus" class="status-bar" style="margin-bottom:8px;"></div>
    <div class="actions" style="justify-content:space-between;">
      <button class="btn btn-dark" onclick="downloadSnapshot(currentDocDir)">📦 Snapshot für Gemini</button>
      <div class="actions" style="margin-top:0;">
        <button class="btn btn-dark" onclick="closeModal('docModal')">Schließen</button>
        <button class="btn btn-start" onclick="saveDocFile()">💾 Speichern</button>
      </div>
    </div>
  </div>
</div>

<!-- Modal: Auf GitHub sichern -->
<div id="gitModal" class="modal-bg" onclick="if(event.target===this) closeModal('gitModal')">
  <div class="modal">
    <div class="card-top" style="margin-bottom:10px;">
      <strong style="font-size:17px;">💾 Stand im GitHub-Tresor sichern</strong>
      <button class="btn btn-sm btn-dark" onclick="closeModal('gitModal')">✕</button>
    </div>
    <div class="meta" style="margin-bottom:8px;">Folgende Änderungen werden gesichert (Geheimdaten, CSVs und Bilder bleiben durch .gitignore automatisch ausgeschlossen):</div>
    <div id="gitDirtyList" class="dirty-list">Keine offenen Dateiänderungen.</div>
    <div class="field">
      <label>Kurze Notiz für die Zeitmaschine (Commit-Nachricht)</label>
      <input type="text" id="gitMsg" placeholder="z. B. Pause: Importer angepasst oder Idee ergänzt">
    </div>
    <div id="gitModalStatus" class="status-bar" style="margin-bottom:8px;"></div>
    <div class="actions" style="justify-content:flex-end;">
      <button class="btn btn-dark" onclick="closeModal('gitModal')">Abbrechen</button>
      <button class="btn btn-start" id="gitPushSubmit" onclick="submitGitBackup()">☁️ Jetzt sichern &amp; hochladen</button>
    </div>
  </div>
</div>

<script>
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
let lastGit = { dirty: [], dirty_count: 0, ahead: 0 };
let currentDocDir = "";
let currentDocFile = "STATUS.md";

function setMsg(text) {
  document.getElementById("msg").textContent = text || "";
}

function closeModal(id) {
  document.getElementById(id).style.display = "none";
}

async function loadMeta() {
  const r = await fetch("/api/info");
  const d = await r.json();
  document.getElementById("portLabel").textContent = d.port;
  if (d.port !== 8000) {
    document.getElementById("testPort").textContent = d.port;
    document.getElementById("testBanner").style.display = "block";
    document.title = `Trelawney Hub [TEST :${d.port}]`;
  }
}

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
      <div class="meta">Port: ${a.port} · Ordner: <code>${esc(a.rel_dir)}/</code></div>
      <div class="actions">
        ${a.running
          ? `<a class="btn btn-open" href="${url}" target="_blank">↗ Öffnen</a>
             <button class="btn btn-stop" onclick="ctrl('${esc(a.id)}', 'stop')">■ Stop</button>`
          : `<button class="btn btn-start" ${a.ready ? "" : "disabled"} onclick="ctrl('${esc(a.id)}', 'start')">▶ Starten</button>`}
        <button class="btn btn-dark" onclick="downloadSnapshot('${esc(a.id)}')" title="Snapshot für neuen Gemini-Chat herunterladen">📦 Snapshot</button>
        <button class="btn btn-dark" onclick="openDocModal('${esc(a.rel_dir)}', '${esc(a.name)}')" title="STATUS.md / IDEEN.md bearbeiten">📝 Akte</button>
      </div>
    `;
    grid.appendChild(card);
  });
}

async function loadProjects() {
  const res = await fetch("/api/projects");
  const levels = await res.json();
  const box = document.getElementById("levels");
  box.innerHTML = "";
  levels.forEach(lvl => {
    const div = document.createElement("div");
    div.className = "level-card";
    const rows = (lvl.projects || []).map(p => {
      let bClass = "badge";
      const sl = (p.status || "").toLowerCase();
      if (sl.includes("aktiv")) bClass = "badge on";
      else if (sl.includes("fokus") || sl.includes("geplant")) bClass = "badge focus";
      return `
        <tr>
          <td style="width:24%;">
            <strong>${esc(p.name)}</strong>
            <div class="meta"><code>${esc(p.rel_dir)}/</code></div>
          </td>
          <td style="width:14%;"><span class="${bClass}">${esc(p.status)}</span></td>
          <td>
            <div>${esc(p.next_step)}</div>
            ${p.stand ? `<div class="proj-next">Stand: ${esc(p.stand)}</div>` : ""}
          </td>
          <td style="width:210px; text-align:right; white-space:nowrap;">
            <button class="btn btn-sm btn-open" onclick="downloadSnapshot('${esc(p.rel_dir)}')">📦 Snapshot</button>
            ${p.exists ? `<button class="btn btn-sm btn-dark" onclick="openDocModal('${esc(p.rel_dir)}', '${esc(p.name)}')">📝 Akte</button>` : ""}
          </td>
        </tr>
      `;
    }).join("");
    div.innerHTML = `
      <div class="level-head">Ebene ${esc(lvl.nr)} – ${esc(lvl.title)}</div>
      <table class="proj-table">
        <thead>
          <tr><th>Projekt</th><th>Status</th><th>Nächster Schritt / Meilenstein</th><th style="text-align:right;">Entwicklung</th></tr>
        </thead>
        <tbody>${rows || '<tr><td colspan="4" class="meta">Noch keine Projekte eingetragen.</td></tr>'}</tbody>
      </table>
    `;
    box.appendChild(div);
  });
}

async function loadGitStatus() {
  const res = await fetch("/api/git/status");
  const g = await res.json();
  lastGit = g;
  const dot = document.getElementById("gitDot");
  const title = document.getElementById("gitTitle");
  const meta = document.getElementById("gitMeta");
  const btn = document.getElementById("gitSaveBtn");
  if (!g.enabled) {
    title.textContent = "Git nicht aktiv";
    return;
  }
  const pending = (g.dirty_count || 0) > 0 || (g.ahead || 0) > 0;
  dot.className = pending ? "dot dot-warn" : "dot dot-ok";
  if (pending) {
    const parts = [];
    if (g.dirty_count) parts.push(`${g.dirty_count} geänderte Datei(en)`);
    if (g.ahead) parts.push(`${g.ahead} lokale(r) Commit(s) noch nicht hochgeladen`);
    title.textContent = `Offen: ${parts.join(" · ")}`;
    btn.className = "btn btn-sm btn-warn";
  } else {
    title.textContent = "Alles sicher auf GitHub";
    btn.className = "btn btn-sm btn-dark";
  }
  meta.textContent = g.last_commit ? `Letzter Stand: ${g.last_commit}` : "";
}

async function ctrl(id, action) {
  const res = await fetch(`/api/${action}/${encodeURIComponent(id)}`, { method: "POST" });
  const data = await res.json();
  setMsg(data.message || "");
  setTimeout(loadApps, 700);
}

function downloadSnapshot(target) {
  setMsg(`Erzeuge Gemini-Snapshot für „${target}“…`);
  const a = document.createElement("a");
  a.href = `/api/snapshot?target=${encodeURIComponent(target)}`;
  a.click();
  setTimeout(() => setMsg(`✓ Snapshot für „${target}“ heruntergeladen – einfach aus dem Download-Ordner in einen neuen Gemini-Chat ziehen.`), 600);
}

function openNewProject() {
  document.getElementById("npTitle").value = "";
  document.getElementById("npGoal").value = "";
  document.getElementById("npStatus").textContent = "";
  document.getElementById("newProjModal").style.display = "flex";
}

async function submitNewProject() {
  const btn = document.getElementById("npSubmit");
  btn.disabled = true;
  document.getElementById("npStatus").textContent = "Projektakte wird angelegt…";
  try {
    const r = await fetch("/api/projects/new", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ebene: document.getElementById("npEbene").value,
        title: document.getElementById("npTitle").value.trim(),
        goal: document.getElementById("npGoal").value.trim(),
        push: document.getElementById("npPush").checked,
      }),
    });
    const d = await r.json();
    document.getElementById("npStatus").textContent = (d.ok ? "✓ " : "⚠️ ") + (d.message || "");
    if (d.ok) {
      await refreshAll();
      setTimeout(() => closeModal("newProjModal"), 900);
    }
  } finally {
    btn.disabled = false;
  }
}

async function openDocModal(relDir, title) {
  currentDocDir = relDir;
  document.getElementById("docTitle").textContent = `📝 ${title} (${relDir}/)`;
  document.getElementById("docModal").style.display = "flex";
  await switchDocFile("STATUS.md");
}

async function switchDocFile(filename) {
  currentDocFile = filename;
  ["STATUS.md", "IDEEN.md", "KONZEPT.md"].forEach(fn => {
    document.getElementById("tab-" + fn).classList.toggle("active", fn === filename);
  });
  document.getElementById("docStatus").textContent = "Lade Datei…";
  const r = await fetch(`/api/project/doc?dir=${encodeURIComponent(currentDocDir)}&file=${encodeURIComponent(filename)}`);
  const d = await r.json();
  document.getElementById("docContent").value = d.content || "";
  document.getElementById("docStatus").textContent = d.exists ? "" : "Datei existiert noch nicht – beim Speichern wird sie neu angelegt.";
}

async function saveDocFile() {
  document.getElementById("docStatus").textContent = "Speichere…";
  const r = await fetch("/api/project/doc", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      dir: currentDocDir,
      file: currentDocFile,
      content: document.getElementById("docContent").value,
    }),
  });
  const d = await r.json();
  document.getElementById("docStatus").textContent = (d.ok ? "✓ " : "⚠️ ") + (d.message || "");
  if (d.ok) {
    loadProjects();
    loadGitStatus();
  }
}

function openGitModal() {
  const list = document.getElementById("gitDirtyList");
  if (lastGit.dirty && lastGit.dirty.length) {
    list.textContent = lastGit.dirty.join("\n");
  } else if (lastGit.ahead > 0) {
    list.textContent = `${lastGit.ahead} lokale(r) Commit(s) warten auf den Upload zu GitHub.`;
  } else {
    list.textContent = "Alles ist bereits aktuell – Du kannst trotzdem kurz mit GitHub abgleichen.";
  }
  document.getElementById("gitMsg").value = "";
  document.getElementById("gitModalStatus").textContent = "";
  document.getElementById("gitModal").style.display = "flex";
}

async function submitGitBackup() {
  const btn = document.getElementById("gitPushSubmit");
  btn.disabled = true;
  document.getElementById("gitModalStatus").textContent = "Speichere und lade zu GitHub hoch…";
  try {
    const r = await fetch("/api/git/backup", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: document.getElementById("gitMsg").value.trim() }),
    });
    const d = await r.json();
    document.getElementById("gitModalStatus").textContent = (d.ok ? "✓ " : "⚠️ ") + (d.message || "");
    await loadGitStatus();
    if (d.ok) setTimeout(() => closeModal("gitModal"), 900);
  } finally {
    btn.disabled = false;
  }
}

async function refreshAll() {
  await Promise.all([loadApps(), loadProjects(), loadGitStatus()]);
}

function showHubSection() {
  const notes = location.hash === "#entscheidungen";
  document.getElementById("notes").hidden = !notes;
  document.getElementById("overview").hidden = notes;
  for (const link of document.querySelectorAll(".hub-nav a")) {
    if (link.hash === (notes ? "#entscheidungen" : "#start")) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
}
window.addEventListener("hashchange", showHubSection);
showHubSection();
loadMeta();
refreshAll();
setInterval(loadApps, 4000);
setInterval(loadGitStatus, 15000);
</script>
</body>
</html>
"""


class HubHandler(BaseHTTPRequestHandler):
    def read_json(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    def send_json(self, obj, status=200):
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path in ("/mail", "/mail/guide"):
            if not mailer.allowed(self):
                self.send_error(403, "Bitte den Hub direkt am Rechner ueber localhost oeffnen.")
                return
            guide = path == "/mail/guide"
            source = mailer.GUIDE if guide else HUB_DIR / "mail.html"
            if not source.is_file():
                self.send_error(404)
                return
            raw = source.read_bytes()
            if not guide:
                raw = raw.replace(b"__ACCOUNT__", mailer.ACCOUNT.encode())
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf" if guide else "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if path == "/api/info":
            self.send_json({"port": PORT, "base_dir": str(BASE_DIR)})
            return
        if path == "/api/apps":
            self.send_json(app_status_list())
            return
        if path == "/api/projects":
            self.send_json(parse_masterplan())
            return
        if path == "/api/git/status":
            self.send_json(get_git_status())
            return
        if path == "/api/snapshot":
            target = (qs.get("target") or [""])[0]
            fname, data, err = build_snapshot(target)
            if err or data is None:
                self.send_json({"ok": False, "message": err or "Fehler"}, 400)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/markdown; charset=utf-8")
            self.send_header("Content-Disposition", f'attachment; filename="{fname}"')
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if path == "/api/project/doc":
            rel_dir = (qs.get("dir") or [""])[0]
            fn = (qs.get("file") or ["STATUS.md"])[0]
            pdir = _safe_project_dir(rel_dir)
            if not pdir or fn not in ALLOWED_DOC_FILES:
                self.send_json({"ok": False, "message": "Ungültiger Pfad oder Dateiname."}, 400)
                return
            fp = pdir / fn
            self.send_json({
                "ok": True,
                "exists": fp.exists(),
                "content": fp.read_text(encoding="utf-8", errors="replace") if fp.exists() else "",
            })
            return
        if path in ("/", "/index.html"):
            raw = HTML.replace("<!-- DECISION_NOTES -->", decision_notes()).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        self.send_error(404)

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/mail":
            if not mailer.allowed(self, post=True):
                self.send_json({"ok": False, "message": "Nur lokal über den Hub möglich."}, 403)
                return
            try:
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 15 * 1024 * 1024:
                    raise ValueError
                ok, message = mailer.deliver(json.loads(self.rfile.read(size)))
            except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
                ok, message = False, "Bitte Eingaben und Dateigröße prüfen."
            self.send_json({"ok": ok, "message": message}, 200 if ok else 400)
            return

        if path.startswith("/api/start/"):
            app_id = unquote(path.split("/api/start/", 1)[1])
            ok, msg = start_app(app_id)
            self.send_json({"ok": ok, "message": msg}, 200 if ok else 400)
            return
        if path.startswith("/api/stop/"):
            app_id = unquote(path.split("/api/stop/", 1)[1])
            ok, msg = stop_app(app_id)
            self.send_json({"ok": ok, "message": msg})
            return
        if path == "/api/projects/new":
            b = self.read_json()
            ok, msg = create_new_project(b.get("ebene"), b.get("title"), b.get("goal"), bool(b.get("push")))
            self.send_json({"ok": ok, "message": msg}, 200 if ok else 400)
            return
        if path == "/api/project/doc":
            b = self.read_json()
            pdir = _safe_project_dir(b.get("dir"))
            fn = str(b.get("file") or "")
            if not pdir or fn not in ALLOWED_DOC_FILES:
                self.send_json({"ok": False, "message": "Ungültiger Pfad oder Dateiname."}, 400)
                return
            content = str(b.get("content") or "")
            (pdir / fn).write_text(content.rstrip() + "\n", encoding="utf-8")
            self.send_json({"ok": True, "message": f"{fn} gespeichert."})
            return
        if path == "/api/git/backup":
            b = self.read_json()
            ok, msg = git_backup(b.get("message"))
            self.send_json({"ok": ok, "message": msg}, 200 if ok else 400)
            return
        self.send_error(404)

    def log_message(self, format, *args):
        pass


class ReusableServer(ThreadingHTTPServer):
    allow_reuse_address = True


if __name__ == "__main__":
    srv = ReusableServer(("0.0.0.0", PORT), HubHandler)
    print(f"Trelawney Hub läuft auf http://localhost:{PORT}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        srv.server_close()
