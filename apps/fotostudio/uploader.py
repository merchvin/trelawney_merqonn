import json
import os
import posixpath
import re
import sys
from pathlib import Path

try:
    import paramiko
except ImportError:
    paramiko = None

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG_PATH = BASE_DIR / "upload_config.json"
DEFAULT_SAVE_DIR = BASE_DIR / "processed_images"

CONFIG_TEMPLATE = {
    "host": "access-XXXXXXXXXX.webspace-access.com",
    "port": 22,
    "username": "DEIN_IONOS_SFTP_BENUTZER",
    "password": "DEIN_IONOS_SFTP_PASSWORT",
    "key_file": "",
    "remote_base_dir": "media",
    "public_base_url": "https://trelawney-group.com/media",
    "timeout": 15,
}


def ensure_config_template(config_path=DEFAULT_CONFIG_PATH):
    path = Path(config_path)
    if not path.exists():
        path.write_text(
            json.dumps(CONFIG_TEMPLATE, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return True
    return False


def load_upload_config(config_path=DEFAULT_CONFIG_PATH):
    path = Path(config_path)
    if not path.exists():
        ensure_config_template(path)
        return None, f"Vorlage angelegt: {path} – bitte dort Host, Benutzer und Passwort eintragen."

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return None, f"upload_config.json konnte nicht gelesen werden: {exc}"

    host = str(raw.get("host", "")).strip()
    username = str(raw.get("username", "")).strip()
    password = str(raw.get("password", ""))
    key_file = str(raw.get("key_file", "")).strip()
    port = int(raw.get("port", 22) or 22)
    timeout = float(raw.get("timeout", 15) or 15)
    remote_base_dir = str(raw.get("remote_base_dir", "media")).strip().strip("/")
    public_base_url = str(raw.get("public_base_url", "https://trelawney-group.com/media")).strip().rstrip("/")

    if not host or "XXXXXXXX" in host or not username or username.startswith("DEIN_"):
        return None, "Bitte zuerst Zugangsdaten (host, username, password) in upload_config.json eintragen."
    if not password and not key_file:
        return None, "Bitte password oder key_file in upload_config.json eintragen."

    return {
        "host": host,
        "port": port,
        "username": username,
        "password": password,
        "key_file": key_file,
        "remote_base_dir": remote_base_dir,
        "public_base_url": public_base_url,
        "timeout": timeout,
    }, None


def _connect_sftp(cfg):
    if paramiko is None:
        raise RuntimeError(
            "Das Paket 'paramiko' fehlt. Bitte installieren: "
            "~/magenta_fotostudio/venv/bin/pip install paramiko"
        )

    client = paramiko.SSHClient()
    client.load_system_host_keys()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

    connect_kwargs = {
        "hostname": cfg["host"],
        "port": cfg["port"],
        "username": cfg["username"],
        "timeout": cfg["timeout"],
        "banner_timeout": cfg["timeout"],
        "auth_timeout": cfg["timeout"],
        "look_for_keys": bool(not cfg["password"]),
        "allow_agent": bool(not cfg["password"]),
    }

    if cfg["key_file"]:
        key_path = os.path.expanduser(cfg["key_file"])
        connect_kwargs["key_filename"] = key_path
        if cfg["password"]:
            connect_kwargs["passphrase"] = cfg["password"]
    else:
        connect_kwargs["password"] = cfg["password"]

    client.connect(**connect_kwargs)
    sftp = client.open_sftp()
    return client, sftp


def _ensure_remote_dir(sftp, remote_dir):
    if not remote_dir:
        return
    parts = [p for p in remote_dir.split("/") if p]
    current = "/" if remote_dir.startswith("/") else ""
    for part in parts:
        current = posixpath.join(current, part) if current else part
        try:
            sftp.stat(current)
        except OSError:
            sftp.mkdir(current)
            try:
                sftp.chmod(current, 0o755)
            except OSError:
                pass


def sanitize_article_id(raw_id):
    return re.sub(r"[^a-zA-Z0-9_-]", "", str(raw_id or "").strip())


def list_article_images(article_id, save_dir=DEFAULT_SAVE_DIR):
    safe_id = sanitize_article_id(article_id)
    if not safe_id:
        return []
    folder = Path(save_dir) / safe_id
    if not folder.is_dir():
        return []
    return sorted(
        p for p in folder.iterdir()
        if p.is_file() and p.suffix.lower() in {".webp", ".jpg", ".jpeg", ".png"}
    )


def test_connection(config_path=DEFAULT_CONFIG_PATH):
    cfg, err = load_upload_config(config_path)
    if err:
        return {"success": False, "error": err}

    client = None
    sftp = None
    try:
        client, sftp = _connect_sftp(cfg)
        _ensure_remote_dir(sftp, cfg["remote_base_dir"])
        entries = sftp.listdir(cfg["remote_base_dir"] or ".")
        return {
            "success": True,
            "message": f"SFTP-Verbindung zu {cfg['host']} steht! Ordner '/{cfg['remote_base_dir']}' bereit ({len(entries)} Einträge).",
        }
    except Exception as exc:
        return {"success": False, "error": f"SFTP-Verbindung fehlgeschlagen: {exc}"}
    finally:
        if sftp:
            try:
                sftp.close()
            except Exception:
                pass
        if client:
            try:
                client.close()
            except Exception:
                pass


def upload_article_folder(article_id, save_dir=DEFAULT_SAVE_DIR, config_path=DEFAULT_CONFIG_PATH):
    safe_id = sanitize_article_id(article_id)
    if not safe_id:
        return {"success": False, "error": "Keine gültige Artikel-Nr. / EAN angegeben."}

    files = list_article_images(safe_id, save_dir=save_dir)
    if not files:
        return {
            "success": False,
            "error": f"Keine Bilder im Ordner processed_images/{safe_id}/ gefunden.",
        }

    cfg, err = load_upload_config(config_path)
    if err:
        return {"success": False, "error": err}

    remote_article_dir = (
        posixpath.join(cfg["remote_base_dir"], safe_id)
        if cfg["remote_base_dir"]
        else safe_id
    )

    client = None
    sftp = None
    uploaded = []
    try:
        client, sftp = _connect_sftp(cfg)
        _ensure_remote_dir(sftp, remote_article_dir)

        for local_file in files:
            remote_file = posixpath.join(remote_article_dir, local_file.name)
            sftp.put(str(local_file), remote_file)
            try:
                sftp.chmod(remote_file, 0o644)
            except OSError:
                pass

            url = f"{cfg['public_base_url']}/{safe_id}/{local_file.name}"
            uploaded.append({
                "filename": local_file.name,
                "url": url,
                "size_kb": round(local_file.stat().st_size / 1024.0, 1),
            })

        return {
            "success": True,
            "article_id": safe_id,
            "count": len(uploaded),
            "uploaded": uploaded,
            "folder_url": f"{cfg['public_base_url']}/{safe_id}/",
            "message": f"{len(uploaded)} Bild(er) für #{safe_id} erfolgreich hochgeladen.",
        }
    except Exception as exc:
        return {"success": False, "error": f"Upload fehlgeschlagen: {exc}"}
    finally:
        if sftp:
            try:
                sftp.close()
            except Exception:
                pass
        if client:
            try:
                client.close()
            except Exception:
                pass


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print("Nutzung:")
        print("  python3 uploader.py --test          SFTP-Verbindung testen")
        print("  python3 uploader.py <Artikel-Nr>    Alle Bilder eines Artikels hochladen")
        sys.exit(0)

    if sys.argv[1] == "--test":
        res = test_connection()
    else:
        res = upload_article_folder(sys.argv[1])

    print(json.dumps(res, indent=2, ensure_ascii=False))
    sys.exit(0 if res.get("success") else 1)