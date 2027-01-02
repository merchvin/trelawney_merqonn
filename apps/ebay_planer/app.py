from selection import price_check
import gpsr_search
import market_research as research
from online_pricing import labor_cost, _calc_floor_vk, _calc_offer_margin, recommend
import base64
import csv
import html as _html
import io
import json
import math
import re
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

from flask import render_template, Flask, Response, jsonify, render_template_string, request

app = Flask(__name__)

BASE_DIR = Path(__file__).resolve().parent
TRELAWNEY_DIR = BASE_DIR.parent.parent
SHARED_DIR = TRELAWNEY_DIR / "shared"
sys.path.insert(0, str(SHARED_DIR))
import inventory
import blockpreis
import product_gallery
from merqonn_listing import COPY_RULE, render_listing

ARTICLES_DIR = SHARED_DIR / "articles"
CONFIG_DIR = SHARED_DIR / "config"
FLOUR_CSV = SHARED_DIR / "latest_flour.csv"
DB_PATH = SHARED_DIR / "trelawney.db"
QUEUE_FILE = SHARED_DIR / "fotostudio_queue.json"
GPSR_CFG_PATH = CONFIG_DIR / "gpsr_hersteller.json"
EBAY_CFG_PATH = CONFIG_DIR / "ebay_export.json"
GEMINI_CFG_PATH = CONFIG_DIR / "gemini_config.json"

PORT = 5002
SHARED_DIR.mkdir(parents=True, exist_ok=True)
ARTICLES_DIR.mkdir(parents=True, exist_ok=True)
CONFIG_DIR.mkdir(parents=True, exist_ok=True)

DEFAULT_SETTINGS = {
    "ebay_target_db_pct": 15.0,
    "ebay_min_db_eur": 4.00,
    "ebay_ship_gross": 6.00,
    # Simulation Januar 2027, DHL-Beispieltarif ohne kurzfristigen Zuschlag
    "warensendung": 3.10,
    "ware2kg": 4.00,
    "kleinpaket": 3.73,
    "pack_minutes": 5.0,
    "hourly_cost": 24.0,
    "include_work": 0.0,
    "ebay_fee_pct": 12.0,
    "ebay_fee_fix": 0.35,
    "ebay_undercut_pct": 2.0,
    "vat_pct": 19.0,
}

SUPPLIER_LABELS = {
    "70012": "70012 (Global Partner)",
    "70023": "70023 (Filmer)",
    "70028": "70028 (BGS)",
    "70029": "70029 (Interbosch)",
}

DEFAULT_GPSR_MANUFACTURERS = {
    "filmer": {
        "label": "Filmer (Diedrich Filmer GmbH)",
        "supplier_nrs": ["70023"],
        "match_brands": ["filmer", "diedrich filmer"],
        "name": "Diedrich Filmer GmbH",
        "address1": "Jeringhaver Gast 5",
        "address2": "",
        "postal_code": "26316",
        "city": "Varel",
        "country": "DE",
        "phone": "+49 4451 12090",
        "email": "info@filmer.de",
        "contact_url": "https://www.filmer.de",
        "responsible_person": {},
    },
    "bgs": {
        "label": "BGS technic (BGS technic KG)",
        "supplier_nrs": ["70028"],
        "match_brands": ["bgs", "bgs technic", "kraftmann"],
        "name": "BGS technic KG",
        "address1": "Bandwirkerstr. 3",
        "address2": "",
        "postal_code": "42929",
        "city": "Wermelskirchen",
        "country": "DE",
        "phone": "+49 2196 720480",
        "email": "mail@bgs-technic.de",
        "contact_url": "https://www.bgstechnic.com",
        "responsible_person": {},
    },
    "interbosch": {
        "label": "Interbosch / Benson (INTERBOSCH B.V.)",
        "supplier_nrs": ["70029"],
        "match_brands": ["interbosch", "benson", "stahlex", "höfftech", "hofftech"],
        "name": "INTERBOSCH B.V.",
        "address1": "Toermalijnstraat 11",
        "address2": "",
        "postal_code": "1812 RL",
        "city": "Alkmaar",
        "country": "NL",
        "phone": "+31 72 540 5024",
        "email": "info@interbosch.nl",
        "contact_url": "https://interbosch.nl",
        "responsible_person": {},
    },
}

CLEAN_IMG_RE = re.compile(r"^https?://[A-Za-z0-9._~:/?=&-]+\.jpg$", re.IGNORECASE)


def _to_float(val, default=0.0):
    try:
        s = str(val or "").strip().replace("€", "").replace(" ", "").replace(",", ".")
        return float(s) if s else default
    except ValueError:
        return default


def _fmt_de(val, dec=2):
    return f"{float(val):.{dec}f}".replace(".", ",")


def _clean_id(raw):
    return re.sub(r"[^a-zA-Z0-9_-]", "", str(raw or "").strip())


def _is_clean_img(url):
    return 1 if CLEAN_IMG_RE.match(str(url or "").strip()) else 0


def _article_studio_images(art_nr):
    safe = _clean_id(art_nr)
    if not safe:
        return []
    d = ARTICLES_DIR / safe
    if not d.is_dir():
        return []
    return sorted(p.name for p in d.iterdir() if p.is_file() and re.fullmatch(r"\d+\.webp", p.name, re.I))


def _load_meta(art_nr):
    safe = _clean_id(art_nr)
    if not safe:
        return {}
    p = ARTICLES_DIR / safe / "meta.json"
    if p.is_file():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def _save_meta(art_nr, patch):
    safe = _clean_id(art_nr)
    if not safe:
        return {}
    d = ARTICLES_DIR / safe
    d.mkdir(parents=True, exist_ok=True)
    cur = _load_meta(safe)
    cur.update(patch)
    cur["updated_at"] = datetime.now().strftime("%d.%m.%Y %H:%M")
    (d / "meta.json").write_text(json.dumps(cur, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return cur


def _load_gpsr_profiles():
    if GPSR_CFG_PATH.is_file():
        try:
            data = json.loads(GPSR_CFG_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return dict(DEFAULT_GPSR_MANUFACTURERS)


def _match_gpsr_key(hersteller="", lieferant_nr="", profiles=None):
    profiles = profiles if profiles is not None else _load_gpsr_profiles()
    lnr = str(lieferant_nr or "").strip()
    brand = str(hersteller or "").strip().lower()
    if lnr:
        for key, prof in profiles.items():
            if lnr in [str(x).strip() for x in (prof.get("supplier_nrs") or [])]:
                return key
    if brand:
        for key, prof in profiles.items():
            if key.lower() == brand or brand in str(prof.get("name") or "").lower():
                return key
            for mb in (prof.get("match_brands") or []):
                if mb.lower() in brand:
                    return key
    return ""


def _load_ebay_cfg():
    if EBAY_CFG_PATH.is_file():
        try:
            return json.loads(EBAY_CFG_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def _load_ai_cfg():
    cfg = {
        "api_key": "",
        "text_provider": "gemini",
        "text_model": "gemini-2.5-flash",
        "ollama_url": "http://localhost:11434",
        "ollama_model": "qwen2.5:7b",
    }
    if GEMINI_CFG_PATH.is_file():
        try:
            cfg.update(json.loads(GEMINI_CFG_PATH.read_text(encoding="utf-8")))
        except Exception:
            pass
    return cfg


def _db():
    conn = sqlite3.connect(str(DB_PATH), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    return conn


def init_db():
    with _db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS inventory_shipping (
                item_id TEXT PRIMARY KEY, methods TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS inventory_sets (
                item_id TEXT PRIMARY KEY, parts TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS market_results (
                offer_id INTEGER PRIMARY KEY,
                data TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS articles (
                artikel_nr TEXT PRIMARY KEY,
                bezeichnung TEXT DEFAULT '',
                hersteller TEXT DEFAULT '',
                herstellernummer TEXT DEFAULT '',
                ean TEXT DEFAULT '',
                lieferant_nr TEXT DEFAULT '',
                bild0 TEXT DEFAULT '',
                langtext TEXT DEFAULT '',
                is_bundle INTEGER DEFAULT 0,
                bundle_ref TEXT DEFAULT '',
                bundle_menge INTEGER DEFAULT 1,
                ek_net REAL DEFAULT 0.0,
                flour_vk REAL DEFAULT 0.0,
                has_ek INTEGER DEFAULT 0,
                has_ean INTEGER DEFAULT 0,
                has_clean_img INTEGER DEFAULT 0,
                updated_at TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS online_offers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                base_artikel_nr TEXT NOT NULL,
                flour_artikel_nr TEXT DEFAULT '',
                offer_qty INTEGER NOT NULL DEFAULT 1,
                offer_vk REAL NOT NULL DEFAULT 0.0,
                konk_unit REAL NOT NULL DEFAULT 0.0,
                notes TEXT DEFAULT '',
                created_at TEXT DEFAULT '',
                updated_at TEXT DEFAULT '',
                UNIQUE(base_artikel_nr, offer_qty)
            );

            CREATE INDEX IF NOT EXISTS idx_art_sup ON articles(lieferant_nr);
            CREATE INDEX IF NOT EXISTS idx_art_bundle ON articles(is_bundle);
            CREATE INDEX IF NOT EXISTS idx_art_ek ON articles(ek_net);
            CREATE INDEX IF NOT EXISTS idx_art_bref ON articles(bundle_ref);
            CREATE INDEX IF NOT EXISTS idx_off_base ON online_offers(base_artikel_nr);
            CREATE INDEX IF NOT EXISTS idx_off_flour ON online_offers(flour_artikel_nr);
            """
        )
        if 'price_release' not in {r[1] for r in conn.execute("PRAGMA table_info(online_offers)")}:
            conn.execute("ALTER TABLE online_offers ADD COLUMN price_release TEXT DEFAULT ''")
        for col_def in ("langtext TEXT DEFAULT ''",):
            try:
                conn.execute(f"ALTER TABLE articles ADD COLUMN {col_def}")
            except sqlite3.OperationalError:
                pass
        try:
            conn.execute("ALTER TABLE online_offers ADD COLUMN selected INTEGER NOT NULL DEFAULT 1")
        except sqlite3.OperationalError:
            pass


        # Bereits veröffentlichte Sets einmalig übernehmen. Lokale Änderungen bleiben erhalten.
        for marker, group in [('pica_03_04', PICA_SETS), ('charge_05', CHARGE05), ('charge_06', CHARGE06), ('charge_07', CHARGE07), ('charge_08', CHARGE08), ('charge_09', CHARGE09), ('charge_10a', CHARGE10A), ('charge_10b', CHARGE10B)]:
            if not conn.execute("INSERT OR IGNORE INTO settings(key,value) VALUES (?, '1')", (marker,)).rowcount:
                continue
            for item_id, spec in group.items():
                if conn.execute("INSERT OR IGNORE INTO inventory_sets VALUES (?,?)",
                                (item_id, json.dumps(spec['parts']))).rowcount:
                    conn.execute("INSERT OR IGNORE INTO inventory_shipping VALUES (?,?)",
                                 (item_id, json.dumps([spec['method']])))


PICA_SETS = json.loads(Path(__file__).with_name('pica_sets.json').read_text(encoding='utf-8'))


CHARGE10B = json.loads(Path(__file__).with_name('charge10b.json').read_text(encoding='utf-8'))
CHARGE10A = json.loads(Path(__file__).with_name('charge10a.json').read_text(encoding='utf-8'))
CHARGE09 = json.loads(Path(__file__).with_name('charge09.json').read_text(encoding='utf-8'))
CHARGE08 = json.loads(Path(__file__).with_name('charge08.json').read_text(encoding='utf-8'))
CHARGE07 = json.loads(Path(__file__).with_name('charge07.json').read_text(encoding='utf-8'))
CHARGE06 = json.loads(Path(__file__).with_name('charge06.json').read_text(encoding='utf-8'))
CHARGE05 = json.loads(Path(__file__).with_name('charge05.json').read_text(encoding='utf-8'))


def _get_settings(conn):
    cfg = dict(DEFAULT_SETTINGS)
    for row in conn.execute("SELECT key, value FROM settings").fetchall():
        k = row["key"]
        if k in cfg:
            cfg[k] = _to_float(row["value"], cfg[k])
    return cfg


def _set_setting(conn, key, value):
    conn.execute(
        "INSERT INTO settings(key, value) VALUES(?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, str(value)),
    )


def _load_queue_file():
    if QUEUE_FILE.is_file():
        try:
            data = json.loads(QUEUE_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("items"), list):
                return data
        except Exception:
            pass
    return {"updated_at": "", "items": []}


def _save_queue_file(queue_data):
    queue_data["updated_at"] = datetime.now().strftime("%d.%m.%Y %H:%M")
    tmp = QUEUE_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(queue_data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(QUEUE_FILE)


def _sync_offers_with_flour(conn):
    """Verknüpft geplante Online-Angebote mit flour-Artikelnummern und übernimmt bestehende Bundles."""
    now = datetime.now().strftime("%d.%m.%Y %H:%M")
    bundles = conn.execute(
        "SELECT artikel_nr, bundle_ref, bundle_menge, flour_vk FROM articles WHERE is_bundle = 1 AND bundle_ref != ''"
    ).fetchall()

    bundle_map = {}
    for b in bundles:
        key = (b["bundle_ref"], max(1, int(b["bundle_menge"] or 1)))
        bundle_map[key] = b["artikel_nr"]
        # Bestehende flour-Bundles automatisch einmalig in Tab 2 sichtbar machen
        conn.execute(
            """
            INSERT OR IGNORE INTO online_offers
                (base_artikel_nr, flour_artikel_nr, offer_qty, offer_vk, konk_unit, notes, created_at, updated_at)
            VALUES (?, ?, ?, ?, 0.0, 'Aus flour übernommen', ?, ?)
            """,
            (b["bundle_ref"], b["artikel_nr"], key[1], 0.0, now, now),
        )

    offers = conn.execute("SELECT id, base_artikel_nr, flour_artikel_nr, offer_qty FROM online_offers").fetchall()
    for o in offers:
        qty = max(1, int(o["offer_qty"] or 1))
        if qty == 1:
            resolved = o["base_artikel_nr"]
        else:
            resolved = bundle_map.get((o["base_artikel_nr"], qty), "")
        if resolved != (o["flour_artikel_nr"] or ""):
            conn.execute(
                "UPDATE online_offers SET flour_artikel_nr = ?, updated_at = ? WHERE id = ?",
                (resolved, now, o["id"]),
            )


def market_item(conn, offer_id):
    return conn.execute("""SELECT a.*, o.offer_qty, o.base_artikel_nr, o.flour_artikel_nr
        FROM online_offers o JOIN articles a ON a.artikel_nr=o.base_artikel_nr
        WHERE o.id=? AND o.selected=1""", (offer_id,)).fetchone()


def saved_market(conn, offer_id, product):
    row = conn.execute("SELECT data FROM market_results WHERE offer_id=?", (offer_id,)).fetchone()
    if row:
        saved = json.loads(row["data"])
        if saved["product"] == product:
            return research.shortlist(saved)


def save_market(offer_id, data):
    with _db() as conn:
        conn.execute("INSERT OR REPLACE INTO market_results(offer_id,data) VALUES (?,?)",
                     (offer_id, json.dumps(data, ensure_ascii=False)))


@app.post("/api/pricing/search/<int:offer_id>")
def search_market(offer_id):
    with _db() as conn:
        item = market_item(conn, offer_id)
        if not item:
            return jsonify(error="Auswahl prüfen."), 400
        product = research.product(item, FLOUR_CSV)
        saved = saved_market(conn, offer_id, product)
    options = request.get_json(silent=True) or {}
    cfg = _load_ai_cfg()
    queries = research.searches(product)
    if options.get("refresh"):
        saved = None
    if not saved:
        if not cfg.get("serper_api_key"):
            return jsonify(error="Serper-Schlüssel fehlt."), 400
        hits, completed = [], []
        for query in queries:
            try:
                hits.extend(research.shopping(query, cfg["serper_api_key"]))
                completed.append(query)
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                if not completed:
                    return jsonify(error="Serper-Suche fehlgeschlagen. Zugang und Guthaben prüfen."), 502
                break
        saved = dict(product=product, query=queries[0], queries=completed, partial=len(completed)<len(queries),
                     results=research.merge(hits, product["qty"]), checked=0,
                     stamp=datetime.now().strftime("%d.%m.%Y %H:%M"))
        research.shortlist(saved)
        save_market(offer_id, saved)
    if options.get("inspect") and saved["checked"] < len(saved["results"]):
        start = saved["checked"]
        batch = saved["results"][start:start+10]
        try:
            if not cfg.get("api_key"):
                raise KeyError("api_key")
            research.inspect_pages(product, batch, cfg)
        except urllib.error.HTTPError as error:
            saved["warning"] = f"Gemini HTTP {error.code} · " + (
                "Abrechnung prüfen." if error.code == 402 else "Zugang und Kontingent prüfen.")
        except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
            saved["warning"] = "KI-Prüfung fehlgeschlagen. Gemini-Zugang und Antwort prüfen."
        else:
            saved["checked"] += len(batch)
            save_market(offer_id, saved)
    return jsonify(saved)


@app.post("/api/pricing/<action>")
def plan_prices(action):
    items = (request.get_json(silent=True) or {}).get("items")
    if action not in ("preview", "apply") or not isinstance(items, list) or not items:
        return jsonify(error="Angebote auswählen."), 400
    plans = []
    with _db() as conn:
        conn.execute("BEGIN IMMEDIATE" if action == "apply" else "BEGIN")
        cfg = _get_settings(conn)
        for item in items:
            row = conn.execute("""SELECT o.*, a.ek_net, a.flour_vk FROM online_offers o JOIN articles a
                ON a.artikel_nr=o.base_artikel_nr WHERE o.id=? AND o.selected=1""",
                (item.get("id"),)).fetchone()
            if not row or row["offer_qty"] != item.get("qty"):
                return jsonify(error="Auswahl oder Menge geändert. Neu berechnen."), 409
            market = round(_to_float(str(item.get("market", "")), -1), 2)
            if not math.isfinite(market) or market < 0:
                return jsonify(error="Gesamtpreis prüfen."), 400
            qty = row["offer_qty"]
            floor = _calc_floor_vk(row["ek_net"], qty, cfg)
            price = recommend(floor, market, cfg["ebay_undercut_pct"])
            margin = _calc_offer_margin(row["ek_net"], qty, price or 0, market / qty, cfg)
            issue = retail_issue(row["flour_vk"], qty, price or 0, cfg)
            plan = dict(retail_issue=issue, id=row["id"], qty=qty, market=market, floor=floor, price=price,
                        old=row["offer_vk"], db=margin["db"], state=margin["margin_state"],
                        above=margin["above_market"], ok=not issue and margin["margin_ok"] and not margin["above_market"])
            if action == "apply" and (plan != item or not plan["ok"]):
                return jsonify(error="Kalkulation geändert oder Marge unzureichend. Bitte neu prüfen."), 409
            plans.append(plan)
        if action == "apply":
            conn.executemany("""UPDATE online_offers SET price_release='', offer_vk=:price,
                konk_unit=:market * 1.0 / :qty, updated_at=strftime('%d.%m.%Y %H:%M','now','localtime'),
                notes=CASE WHEN notes='Aus flour übernommen' THEN '' ELSE notes END WHERE id=:id""", plans)
    return jsonify(plans=plans)


def _flour_diff(previous, current):
    common = previous.keys() & current.keys()
    def ek(row):
        return _to_float(row.get("Einkauf Preis 0"), 0.0)

    return {
        "added": len(current.keys() - previous.keys()),
        "removed": len(previous.keys() - current.keys()),
        "changed": sum(previous[k] != current[k] for k in common),
        "prices": sum(ek(previous[k]) != ek(current[k]) for k in common),
    }


def sync_flour_csv(force=False, upload=None):
    init_db()
    if not FLOUR_CSV.is_file():
        return {"synced": False, "articles": 0}
    mtime_str = str(int(FLOUR_CSV.stat().st_mtime))
    with _db() as conn:
        if not force:
            cur = conn.execute("SELECT value FROM settings WHERE key = 'csv_mtime'").fetchone()
            ver = conn.execute("SELECT value FROM settings WHERE key = 'schema_v'").fetchone()
            cnt = conn.execute("SELECT COUNT(*) AS c FROM articles").fetchone()["c"]
            if cur and cur["value"] == mtime_str and ver and ver["value"] == "4" and cnt > 0:
                return {"synced": False, "articles": cnt}

        raw = FLOUR_CSV.read_text(encoding="utf-8-sig", errors="replace")
        rows = list(csv.DictReader(io.StringIO(raw), delimiter=";"))
        by_nr = {(r.get("Artikel-Nr") or "").strip(): r for r in rows if (r.get("Artikel-Nr") or "").strip()}
        now = datetime.now().strftime("%d.%m.%Y %H:%M")

        upsert = []
        seen = set()
        for r in rows:
            art_nr = (r.get("Artikel-Nr") or "").strip()
            if not art_nr or art_nr in seen:
                continue
            seen.add(art_nr)
            bundle_ref = (r.get("Bundle Artikelnummer: 0") or "").strip()
            is_bundle = 1 if bundle_ref else 0
            base_row = by_nr.get(bundle_ref) or {} if is_bundle else {}
            bundle_menge = max(1, int(round(_to_float(r.get("Bundle Menge: 0"), 1))))
            ek_net = _to_float(base_row.get("Einkauf Preis 0") or r.get("Einkauf Preis 0"), 0.0)
            flour_vk = _to_float(r.get("Preis: Endkundenpreis"), 0.0)
            sup_nr = (r.get("Einkauf Lieferant Nummer 0") or base_row.get("Einkauf Lieferant Nummer 0") or "").strip()
            hersteller = (r.get("Hersteller") or base_row.get("Hersteller") or "").strip()
            mpn = (r.get("Herstellernummer") or base_row.get("Herstellernummer") or "").strip()
            ean = (r.get("EAN") or "").strip()
            bild0 = (r.get("Bild 0") or base_row.get("Bild 0") or "").strip()
            langtext = (r.get("Langtext") or base_row.get("Langtext") or "").strip()
            bez = (r.get("Bezeichnung") or "").strip()

            upsert.append((
                art_nr, bez, hersteller, mpn, ean, sup_nr, bild0, langtext,
                is_bundle, bundle_ref, bundle_menge, ek_net, flour_vk,
                1 if ek_net > 0 else 0,
                1 if ean else 0,
                _is_clean_img(bild0),
                now,
            ))

        conn.executemany(
            """
            INSERT INTO articles (
                artikel_nr, bezeichnung, hersteller, herstellernummer, ean, lieferant_nr, bild0, langtext,
                is_bundle, bundle_ref, bundle_menge, ek_net, flour_vk,
                has_ek, has_ean, has_clean_img, updated_at
            ) VALUES (?,?,?,?,?,?,?,?, ?,?,?,?,?, ?,?,?,?)
            ON CONFLICT(artikel_nr) DO UPDATE SET
                bezeichnung=excluded.bezeichnung,
                hersteller=excluded.hersteller,
                herstellernummer=excluded.herstellernummer,
                ean=excluded.ean,
                lieferant_nr=excluded.lieferant_nr,
                bild0=excluded.bild0,
                langtext=excluded.langtext,
                is_bundle=excluded.is_bundle,
                bundle_ref=excluded.bundle_ref,
                bundle_menge=excluded.bundle_menge,
                ek_net=excluded.ek_net,
                flour_vk=excluded.flour_vk,
                has_ek=excluded.has_ek,
                has_ean=excluded.has_ean,
                has_clean_img=excluded.has_clean_img,
                updated_at=excluded.updated_at
            """,
            upsert,
        )

        _sync_offers_with_flour(conn)
        stats = {"articles": len(upsert), "bundles": sum(row[8] for row in upsert),
                 "mtime_ns": FLOUR_CSV.stat().st_mtime_ns}
        if upload is not None:
            filename, previous = upload
            stats.update(filename=filename, imported=datetime.now().isoformat(),
                         diff=_flour_diff(previous, by_nr))
        else:
            old = conn.execute("SELECT value FROM settings WHERE key='flour_import'").fetchone()
            if old and json.loads(old["value"])["mtime_ns"] == stats["mtime_ns"]:
                stats = json.loads(old["value"])
        _set_setting(conn, "flour_import", json.dumps(stats))
        _set_setting(conn, "csv_mtime", mtime_str)
        _set_setting(conn, "schema_v", "4")
        conn.commit()
        return {"synced": True, "articles": len(upsert)}


def _parse_specs_dict(raw_str, hersteller="", herstellernummer=""):
    specs = {}
    for part in str(raw_str or "").split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            k, v = k.strip(), v.strip()
            if k and v:
                if k.lower() == "hersteller":
                    k = "Marke"
                specs[k] = v
    if hersteller and not any(k.lower() == "marke" for k in specs):
        specs = {"Marke": str(hersteller).strip(), **specs}
    if herstellernummer and not any(k.lower() in ("herstellernummer", "mpn") for k in specs):
        specs["Herstellernummer"] = str(herstellernummer).strip()
    return specs


def _missing_required_aspects(req_list, raw_str, hersteller="", herstellernummer=""):
    specs = _parse_specs_dict(raw_str, hersteller, herstellernummer)
    present = {k.strip().lower(): v for k, v in specs.items() if str(v).strip()}
    missing = []
    for a in (req_list or []):
        name = str(a or "").strip()
        if name and name.lower() not in present:
            missing.append(name)
    return missing


def _fetch_required_aspects_live(kat_id):
    cid = str(kat_id or "").strip()
    if not cid:
        return []
    if str(SHARED_DIR) not in sys.path:
        sys.path.insert(0, str(SHARED_DIR))
    try:
        import ebay_taxonomy as et
        return [str(x).strip() for x in (et.get_required_aspects(cid) or []) if str(x).strip()]
    except Exception:
        return []


def _load_blocked_categories():
    p = CONFIG_DIR / "ebay_kategorien.json"
    if p.is_file():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            return {str(k).strip() for k in (data.get("blocked") or {}).keys() if str(k).strip()}
        except Exception:
            pass
    return set()


def retail_issue(unit, qty, price, cfg):
    return price_check(unit, qty, round(price * 100), round(cfg['ebay_ship_gross'] * 100))[2]


def release_key(row, ek, cfg, unit):
    # Die Freigabe gehört ausschließlich zur geprüften Kalkulation.
    return json.dumps([row['base_artikel_nr'],row['flour_artikel_nr'],row['offer_qty'],
                       row['offer_vk'],row['konk_unit'],ek,unit,labor_cost(cfg),
                       *[cfg[k] for k in ('ebay_ship_gross','vat_pct','ebay_fee_pct',
                                          'ebay_fee_fix','ebay_target_db_pct','ebay_min_db_eur')]])


@app.post('/api/offers/<int:offer_id>/release')
def release_price(offer_id):
    body = request.get_json(silent=True) or {}
    with _db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("""SELECT o.*,a.ek_net,a.flour_vk FROM online_offers o JOIN articles a
            ON a.artikel_nr=o.base_artikel_nr WHERE o.id=?""",(offer_id,)).fetchone()
        if not row:
            return jsonify(error="Angebot fehlt."),404
        cfg = _get_settings(conn)
        issue = retail_issue(row['flour_vk'], row['offer_qty'], row['offer_vk'], cfg)
        key = release_key(row,row['ek_net'],cfg,row['flour_vk'])
        m = _calc_offer_margin(row['ek_net'],row['offer_qty'],row['offer_vk'],row['konk_unit'],cfg)
        if body.get('confirm') is not True or body.get('key') != key or not (m['margin_ok'] and (m['above_market'] or issue)):
            return jsonify(error="Kalkulation prüfen. Keine Freigabe erteilt."),409
        conn.execute("UPDATE online_offers SET price_release=? WHERE id=?", (key,offer_id))
    return jsonify(success=True)


def _evaluate_offer(offer_row, base_art, bundle_art, cfg, profiles, queued_set, blocked_cats=None):
    qty = max(1, int(offer_row["offer_qty"] or 1))
    flour_nr = (offer_row["flour_artikel_nr"] or "").strip()
    if qty == 1 and not flour_nr:
        flour_nr = offer_row["base_artikel_nr"]

    ek_net = float(base_art["ek_net"] or 0.0) if base_art else 0.0
    bez = (bundle_art["bezeichnung"] if bundle_art else (base_art["bezeichnung"] if base_art else "")) or ""
    if qty > 1 and not bundle_art and bez and not bez.lower().startswith(f"{qty}x"):
        bez_display = f"{qty}x {bez}"
    else:
        bez_display = bez

    sup_nr = (base_art["lieferant_nr"] if base_art else "") or ""
    hersteller = (base_art["hersteller"] if base_art else "") or ""
    mpn = (base_art["herstellernummer"] if base_art else "") or ""
    ean = ((bundle_art if qty > 1 else base_art) or {}).get("ean") or ""
    bild0 = (bundle_art["bild0"] if (bundle_art and bundle_art["bild0"]) else (base_art["bild0"] if base_art else "")) or ""
    has_clean_img = _is_clean_img(bild0)
    langtext = (bundle_art["langtext"] if (bundle_art and bundle_art["langtext"]) else (base_art["langtext"] if base_art else "")) or ""

    meta = _load_meta(flour_nr) if flour_nr else {}
    studio_imgs = _article_studio_images(flour_nr) if flour_nr else []
    uploaded_1und1 = str(meta.get("uploaded_1und1_at") or "").strip()

    vk = float(offer_row["offer_vk"] or 0.0)
    shop = bundle_art if qty > 1 else base_art
    store_vk = float(shop["flour_vk"] or 0) if shop else 0
    # Alte Importe nicht löschen. Bei identischem Ladenpreis Bestätigung verlangen.
    if offer_row["notes"] == "Aus flour übernommen" and vk == store_vk:
        vk = 0.0
    konk = float(offer_row["konk_unit"] or 0.0)

    # Ampel 1: flour-Nr. vorhanden
    a1_ok = bool(flour_nr)
    a1_txt = f"#{flour_nr}" if a1_ok else "Bundle-CSV fehlt"

    # Ampel 2: Preis & Marge
    m = _calc_offer_margin(ek_net, qty, vk, konk, cfg)
    a2_ok = m["margin_ok"]
    a2_state = m["margin_state"]
    a2_txt = m["margin_msg"]

    pending_key = None
    unit = base_art["flour_vk"] if base_art else None
    issue = retail_issue(unit, qty, vk, cfg)
    if a2_ok and (m["above_market"] or issue):
        key = release_key(offer_row,ek_net,cfg,unit)
        a2_ok = offer_row['price_release'] == key
        a2_state = "premium"
        a2_txt += " · " + (issue or "über Markt") + (" ✓ freigegeben" if a2_ok else "")
        if not a2_ok:
            pending_key = key
    elif a2_ok and not konk:
        a2_txt += " · kein Vergleich"

    # Ampel 3: Marke & GPSR
    marke = (meta.get("marke") or hersteller or "").strip()
    mpn_eff = (meta.get("herstellernummer") or mpn or "").strip()
    gpsr_key = (meta.get("gpsr_key") or _match_gpsr_key(marke, sup_nr, profiles) or "").strip()
    gpsr_prof = profiles.get(gpsr_key) if gpsr_key else None
    a3_ok = bool(gpsr_prof and gpsr_prof.get("name"))
    a3_txt = gpsr_prof.get("name")[:20] if a3_ok else "GPSR fehlt"

    # Ampel 4: Fotos (Studio + 1&1 ODER sauberes Bild 0 bei Einzelartikel 1x)
    if studio_imgs:
        if uploaded_1und1:
            a4_ok, a4_state, a4_txt = True, "ok", f"Studio ({len(studio_imgs)}) + 1&1"
        else:
            a4_ok, a4_state, a4_txt = False, "warn", f"Studio ({len(studio_imgs)}) · 1&1 fehlt"
    elif qty == 1 and has_clean_img:
        a4_ok, a4_state, a4_txt = True, "ok", "Bild 0 (Direkt)"
    else:
        a4_ok, a4_state, a4_txt = False, "missing", "Fotostudio nötig"

    # Ampel 5: Text, eBay-Kategorie & Pflichtmerkmale
    titel = (meta.get("titel") or "").strip()
    html = (meta.get("html") or "").strip()
    ebay_kat = (meta.get("ebay_kategorie") or "").strip()
    ebay_kat_pfad = (meta.get("ebay_kategorie_pfad") or "").strip()
    ebay_merkmale = (meta.get("ebay_merkmale") or "").strip()
    ebay_req = [str(a).strip() for a in (meta.get("ebay_pflichtmerkmale") or []) if str(a).strip()]
    missing_aspects = _missing_required_aspects(ebay_req, ebay_merkmale, marke, mpn_eff)
    blocked_set = blocked_cats if ("blocked_cats" in locals() and blocked_cats is not None) else (_load_blocked_categories() if "_load_blocked_categories" in globals() else set())
    if ebay_kat and ebay_kat in blocked_set:
        a5_ok, a5_state, a5_txt = False, "bad", f"Kat. {ebay_kat} gesperrt"
    elif titel and html and ebay_kat and missing_aspects:
        miss_lbl = ", ".join(missing_aspects[:2]) + (" …" if len(missing_aspects) > 2 else "")
        a5_ok, a5_state, a5_txt = False, "warn", f"Fehlt: {miss_lbl}"
    elif titel and html and ebay_kat:
        a5_ok, a5_state, a5_txt = True, "ok", f"Kat. {ebay_kat}"
    elif titel or html:
        a5_ok, a5_state, a5_txt = False, "warn", "Kat./HTML offen"
    else:
        a5_ok, a5_state, a5_txt = False, "missing", "Text fehlt"

    all_green = a1_ok and a2_ok and a3_ok and a4_ok and a5_ok
    needs_photo = (not a4_ok) and (a4_state == "missing")
    in_queue = bool(flour_nr and flour_nr in queued_set)

    return {
        "id": offer_row["id"],
        "selected": bool(offer_row["selected"]) if "selected" in offer_row.keys() else True,
        "base_artikel_nr": offer_row["base_artikel_nr"],
        "flour_artikel_nr": flour_nr,
        "offer_qty": qty,
        "store_vk": round(store_vk, 2),
        "cost_total": round(ek_net * qty, 2),
        "market_total": round(konk * qty, 2),
        "ebay_quantity": meta.get("ebay_quantity"),
        "offer_vk": round(vk, 2),
        "konk_unit": round(konk, 4),
        "bezeichnung": bez_display,
        "base_ean": (base_art["ean"] if base_art else ""),
        "base_bezeichnung": (base_art["bezeichnung"] if base_art else ""),
        "lieferant_nr": sup_nr,
        "hersteller": marke,
        "herstellernummer": mpn_eff,
        "ean": ean,
        "ek_net": round(ek_net, 4),
        "bild0": bild0,
        "has_clean_img": has_clean_img,
        "langtext": langtext,
        "studio_imgs": studio_imgs,
        "uploaded_1und1_at": uploaded_1und1,
        "ebay_exported_at": str(meta.get("ebay_exported_at") or ""),
        "gpsr_key": gpsr_key,
        "titel": titel,
        "html": html,
        "ebay_kategorie": ebay_kat,
        "ebay_merkmale": ebay_merkmale,
        "ebay_kategorie_pfad": ebay_kat_pfad,
        "ebay_pflichtmerkmale": ebay_req,
        "missing_aspects": missing_aspects,
        "floor_vk": m["floor_vk"],
        "min_qty": m["min_qty"],
        "unit_vk": m["unit_vk"],
        "db": m["db"],
        "db_pct": m["db_pct"],
        "a1_ok": a1_ok, "a1_txt": a1_txt,
        "pending_key": pending_key,
        "a2_ok": a2_ok, "a2_state": a2_state, "a2_txt": a2_txt,
        "a3_ok": a3_ok, "a3_txt": a3_txt,
        "a4_ok": a4_ok, "a4_state": a4_state, "a4_txt": a4_txt,
        "a5_ok": a5_ok, "a5_state": a5_state, "a5_txt": a5_txt,
        "all_green": all_green,
        "needs_photo": needs_photo,
        "in_queue": in_queue,
    }


def _load_evaluated_offers(conn, supplier="", ampel_filter="", q=""):
    cfg = _get_settings(conn)
    profiles = _load_gpsr_profiles()
    queued_set = {str(x.get("artikel_nr") or "").strip() for x in _load_queue_file().get("items", [])}
    blocked_cats = _load_blocked_categories()

    rows = conn.execute("SELECT * FROM online_offers ORDER BY id DESC").fetchall()
    if not rows:
        return [], {
            "total": 0, "selected": 0, "ready": 0, "no_flour": 0, "bad_margin": 0,
            "no_gpsr": 0, "no_photo": 0, "no_text": 0, "exported": 0, "live": 0, "not_live": 0,
        }

    needed_nrs = set()
    for r in rows:
        needed_nrs.add(r["base_artikel_nr"])
        if r["flour_artikel_nr"]:
            needed_nrs.add(r["flour_artikel_nr"])

    placeholders = ",".join("?" for _ in needed_nrs)
    art_map = {
        a["artikel_nr"]: dict(a)
        for a in conn.execute(f"SELECT * FROM articles WHERE artikel_nr IN ({placeholders})", list(needed_nrs)).fetchall()
    }

    live_map, _ = _get_live_ebay_sku_map(force=False)
    sup_items = []
    for r in rows:
        base_art = art_map.get(r["base_artikel_nr"])
        bundle_art = art_map.get(r["flour_artikel_nr"]) if (r["flour_artikel_nr"] and r["offer_qty"] > 1) else None
        ev = _evaluate_offer(r, base_art, bundle_art, cfg, profiles, queued_set, blocked_cats)
        live_iid = live_map.get(str(ev.get("flour_artikel_nr") or "").strip(), "")
        ev["ebay_live"] = bool(live_iid)
        ev["ebay_item_id"] = live_iid
        if supplier and ev["lieferant_nr"] != supplier:
            continue
        sup_items.append(ev)

    summary = {
        "total": len(sup_items),
        "selected": sum(1 for x in sup_items if x["selected"]),
        "ready": sum(1 for x in sup_items if x["all_green"]),
        "no_flour": sum(1 for x in sup_items if not x["a1_ok"]),
        "bad_margin": sum(1 for x in sup_items if not x["a2_ok"]),
        "no_gpsr": sum(1 for x in sup_items if not x["a3_ok"]),
        "no_photo": sum(1 for x in sup_items if not x["a4_ok"]),
        "no_text": sum(1 for x in sup_items if not x["a5_ok"]),
        "exported": sum(1 for x in sup_items if x["ebay_exported_at"]),
        "live": sum(1 for x in sup_items if x["ebay_live"]),
        "not_live": sum(1 for x in sup_items if x["all_green"] and not x["ebay_live"]),
    }

    ql = (q or "").strip().lower()
    filtered = []
    for x in sup_items:
        if ql and ql not in (
            f"{x['base_artikel_nr']} {x['flour_artikel_nr']} {x['bezeichnung']} {x['hersteller']} {x['ean']} {x['titel']}"
        ).lower():
            continue
        if ampel_filter == "ready" and not x["all_green"]:
            continue
        elif ampel_filter == "no_flour" and x["a1_ok"]:
            continue
        elif ampel_filter == "bad_margin" and x["a2_ok"]:
            continue
        elif ampel_filter == "no_gpsr" and x["a3_ok"]:
            continue
        elif ampel_filter == "no_photo" and x["a4_ok"]:
            continue
        elif ampel_filter == "no_text" and x["a5_ok"]:
            continue
        elif ampel_filter == "exported" and not x["ebay_exported_at"]:
            continue
        elif ampel_filter == "live" and not x["ebay_live"]:
            continue
        elif ampel_filter == "not_live" and (not x["all_green"] or x["ebay_live"]):
            continue
        filtered.append(x)

    return filtered, summary


def _get_ebay_taxonomy():
    if str(SHARED_DIR) not in sys.path:
        sys.path.insert(0, str(SHARED_DIR))
    try:
        import ebay_taxonomy as et
        return et
    except Exception:
        return None


_EBAY_LIVE_CACHE = {"ts": 0.0, "map": {}, "error": ""}


def _get_live_ebay_sku_map(force=False, ttl=120):
    now_ts = datetime.now().timestamp()
    if not force and _EBAY_LIVE_CACHE["ts"] > 0 and (now_ts - _EBAY_LIVE_CACHE["ts"]) < ttl:
        return dict(_EBAY_LIVE_CACHE["map"]), _EBAY_LIVE_CACHE["error"]
    if str(SHARED_DIR) not in sys.path:
        sys.path.insert(0, str(SHARED_DIR))
    try:
        import ebay_carousel_sync as ecs
        api_cfg = ecs._load_json(ecs.API_CFG_PATH, {})
        at = ecs._refresh_access_token(api_cfg)
        active = ecs.fetch_all_active_listings(at)
        ecs.refresh_local_pool(active)
        sku_map = {}
        for row in active:
            sku = str(row.get("sku") or "").strip()
            iid = str(row.get("item_id") or "").strip()
            if sku and iid:
                sku_map[sku] = iid
        _EBAY_LIVE_CACHE["ts"] = now_ts
        _EBAY_LIVE_CACHE["map"] = sku_map
        _EBAY_LIVE_CACHE["error"] = ""
        return dict(sku_map), ""
    except Exception as exc:
        err = str(exc)
        _EBAY_LIVE_CACHE["error"] = err
        return dict(_EBAY_LIVE_CACHE["map"]), err


def _taxonomy_candidates(query_text, top_n=5):
    et = _get_ebay_taxonomy()
    if not et or not str(query_text or "").strip():
        return [], ""
    try:
        res = et.suggest_category(str(query_text).strip(), top_n=top_n)
        return list(res.get("candidates") or []), ""
    except Exception as exc:
        return [], str(exc)


def _resolve_taxonomy_category(ai_cat, ai_keyword, pre_candidates):
    ai_cat = str(ai_cat or "").strip()
    ai_keyword = str(ai_keyword or "").strip()
    et = _get_ebay_taxonomy()
    blocked = set()
    if et:
        try:
            blocked = set((et.load_cache().get("blocked") or {}).keys())
        except Exception:
            blocked = set()

    pre_map = {str(c.get("id") or ""): c for c in (pre_candidates or []) if str(c.get("id") or "") not in blocked}
    chosen_id = ""
    chosen_path = ""
    source = ""

    if ai_cat and ai_cat in pre_map:
        chosen_id = ai_cat
        chosen_path = str(pre_map[ai_cat].get("path") or "")
        source = "taxonomy_ai_pick"
    elif et and ai_keyword:
        kw_cands, _ = _taxonomy_candidates(ai_keyword, top_n=5)
        kw_valid = [c for c in kw_cands if str(c.get("id") or "") not in blocked]
        kw_map = {str(c["id"]): c for c in kw_valid}
        if ai_cat and ai_cat in kw_map:
            chosen_id = ai_cat
            chosen_path = str(kw_map[ai_cat].get("path") or "")
            source = "taxonomy_kw_match"
        elif kw_valid:
            chosen_id = str(kw_valid[0]["id"])
            chosen_path = str(kw_valid[0].get("path") or "")
            source = "taxonomy_kw_top1"

    if not chosen_id and pre_map:
        first = next(iter(pre_map.values()))
        chosen_id = str(first["id"])
        chosen_path = str(first.get("path") or "")
        source = "taxonomy_pre_top1"

    if not chosen_id and ai_cat and ai_cat not in blocked:
        chosen_id = ai_cat
        source = "ai_fallback"

    req_aspects = []
    if et and chosen_id and source.startswith("taxonomy"):
        try:
            req_aspects = list(et.get_required_aspects(chosen_id) or [])
        except Exception:
            req_aspects = []

    return {
        "ebay_kategorie": chosen_id,
        "ebay_kategorie_pfad": chosen_path,
        "ebay_kategorie_quelle": source,
        "ebay_pflichtmerkmale": req_aspects,
    }


def _build_listing_prompt(ev, cat_candidates=None):
    is_bundle = ev["offer_qty"] > 1
    offer_type = f"Bundle-Angebot ({ev['offer_qty']} Stueck)" if is_bundle else "Einzelartikel"
    menge_rule = (
        f"mit genauer Bundle-Menge ({ev['offer_qty']}x), "
        if is_bundle
        else "mit Marke (falls vorhanden) und den wichtigsten Suchbegriffen, "
    )
    lines = [
        f"Angebotstyp: {offer_type}",
        f"Bezeichnung (flour): {ev['bezeichnung'] or '-'}",
        f"Marke / Hersteller: {ev['hersteller'] or '-'}",
        f"Herstellernummer (MPN): {ev['herstellernummer'] or '-'}",
        f"EAN: {ev['ean'] or '-'}",
        f"Endpreis brutto: {_fmt_de(ev['offer_vk'])} EUR",
        f"Vorhandener Langtext: {(ev['langtext'] or '-')[:700]}",
    ]
    cand_block = ""
    if cat_candidates:
        cand_lines = [f"- [{c['id']}] {c['path']}" for c in cat_candidates]
        cand_block = "\nVerifizierte eBay.de Blatt-Kategorien (Taxonomy API):\n" + "\n".join(cand_lines) + "\n"
        kat_rule = (
            "4. ebay_kategorie: Waehle genau die sachlich passendste ID aus der obigen Liste verifizierter Blatt-Kategorien. "
            "Falls KEINE davon fachlich zum Produkt passt, gib einen leeren String \"\" zurueck.\n"
        )
    else:
        kat_rule = "4. ebay_kategorie: Passende numerische eBay.de Kategorie-ID als String (oder \"\" falls unsicher).\n"
    return (
        f"Du erstellst eine verkaufsstarke deutsche eBay.de-Artikelbeschreibung fuer ein {offer_type}.\n"
        "Stammdaten:\n" + "\n".join(lines) + cand_block + "\n\n"
        "STRIKTE REGELN:\n"
        "1. Antworte ausschliesslich als gueltiges JSON mit den Schluesseln: \"titel\", \"beschreibung\", \"ebay_kategorie\", \"kategorie_suchbegriff\", \"ebay_merkmale\".\n"
        f"2. titel: Maximal 80 Zeichen, verkaufsstark, {menge_rule}keine Sonderzeichen-Spams.\n"
        + COPY_RULE
        + kat_rule +
        "5. kategorie_suchbegriff: 1 bis 3 praezise deutsche Produkt-Nomen fuer die eBay-Kategoriesuche ohne Menge, Packung oder Marke (z. B. \"Heftzwecken\", \"Verschlussclips\").\n"
        "6. ebay_merkmale: Semikolon-getrennte eBay-Artikelmerkmale im Format 'Key=Wert; Key2=Wert2'. "
        "Immer 'Marke=<Herstellername>' (sofern bekannt) sowie relevante Produktmerkmale angeben."
    )


def _generate_copy_ai(ev):
    import time as _time
    cfg = _load_ai_cfg()
    seed_title = (ev.get("base_bezeichnung") or ev.get("bezeichnung") or "").strip()
    pre_cands, _ = _taxonomy_candidates(seed_title, top_n=5)
    prompt = _build_listing_prompt(ev, cat_candidates=pre_cands)
    if cfg.get("text_provider") == "ollama":
        url = cfg["ollama_url"].rstrip("/") + "/api/generate"
        body = json.dumps({
            "model": cfg["ollama_model"],
            "prompt": prompt,
            "format": "json",
            "stream": False,
        }).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        parsed = json.loads(data.get("response", "{}"))
    else:
        api_key = cfg.get("api_key", "")
        if not api_key:
            raise RuntimeError("Kein Gemini API-Key in shared/config/gemini_config.json hinterlegt.")
        primary = (cfg.get("text_model") or "gemini-2.5-flash").strip()
        candidates = []
        for m in (primary, "gemini-2.5-flash", "gemini-2.5-flash-lite"):
            if m and m not in candidates:
                candidates.append(m)

        payload_bytes = json.dumps({
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json"},
        }).encode("utf-8")

        data = None
        last_err = None
        for model in candidates:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
            for attempt in range(2):
                req = urllib.request.Request(
                    url, data=payload_bytes, headers={"Content-Type": "application/json"}, method="POST"
                )
                try:
                    with urllib.request.urlopen(req, timeout=60) as resp:
                        data = json.loads(resp.read().decode("utf-8"))
                    break
                except urllib.error.HTTPError as exc:
                    detail = exc.read().decode("utf-8", errors="replace")[:260]
                    last_err = RuntimeError(f"Gemini HTTP {exc.code} (Modell {model}): {detail}")
                    if exc.code in (429, 500, 503):
                        _time.sleep(2.0 * (attempt + 1))
                        continue
                    if exc.code == 404:
                        break
                    raise last_err from exc
            if data is not None:
                break

        if data is None:
            raise last_err or RuntimeError("Gemini-Anfrage fehlgeschlagen.")

        text_out = ""
        for cand in data.get("candidates") or []:
            for part in (cand.get("content") or {}).get("parts") or []:
                if part.get("text"):
                    text_out += part["text"]
        text_out = re.sub(r"^```json\s*|\s*```$", "", text_out.strip())
        parsed = json.loads(text_out)

    cat_info = _resolve_taxonomy_category(
        parsed.get("ebay_kategorie"),
        parsed.get("kategorie_suchbegriff"),
        pre_cands,
    )
    return {
        "titel": str(parsed.get("titel") or "")[:80].strip(),
        "html": render_listing(parsed.get("beschreibung")),
        "ebay_kategorie": cat_info["ebay_kategorie"],
        "ebay_kategorie_pfad": cat_info["ebay_kategorie_pfad"],
        "ebay_kategorie_quelle": cat_info["ebay_kategorie_quelle"],
        "ebay_pflichtmerkmale": cat_info["ebay_pflichtmerkmale"],
        "ebay_merkmale": str(parsed.get("ebay_merkmale") or "").strip(),
    }


def _flour_csv_stats():
    if not FLOUR_CSV.is_file():
        return {"exists": False, "articles": 0, "bundles": 0, "updated_at": "", "size_kb": 0}
    with _db() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key='flour_import'").fetchone()
    st = FLOUR_CSV.stat()
    info = json.loads(row["value"]) if row else {}
    if info.get("mtime_ns") != st.st_mtime_ns:
        with FLOUR_CSV.open(encoding="utf-8-sig", errors="replace") as f:
            rows = {r["Artikel-Nr"].strip(): r for r in csv.DictReader(f, delimiter=";")
                    if (r.get("Artikel-Nr") or "").strip()}
        info = {"articles": len(rows), "bundles": sum(bool((r.get("Bundle Artikelnummer: 0") or "").strip())
                                                       for r in rows.values())}
    stamp = datetime.fromisoformat(info["imported"]) if info.get("imported") else datetime.fromtimestamp(st.st_mtime)
    return {
        **info,
        "exists": True,
        "updated_at": stamp.strftime("%d.%m.%Y %H:%M"),
        "day": stamp.date().isoformat(),
        "size_kb": round(st.st_size / 1024.0, 1),
    }


HTML = r"""<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Online- &amp; Bundle-Planer (eBay &amp; Webshop)</title>
<style>
  * { box-sizing: border-box; }
  body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; margin: 0; padding: 16px; background: #121214; color: #f5f5f7; }
  .wrap { max-width: 1520px; margin: 0 auto; }
  header { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; margin-bottom: 12px; }
  h1 { margin: 0; font-size: 21px; }
  .sub { font-size: 12.5px; color: #a1a1a6; margin-top: 2px; }
  .card { background: #1e1e22; border: 1px solid #303036; border-radius: 12px; padding: 12px 15px; margin-bottom: 12px; }
  .row { display: flex; gap: 9px; align-items: flex-end; flex-wrap: wrap; }
  .field { display: flex; flex-direction: column; gap: 3px; }
  .field label { font-size: 11px; color: #a1a1a6; }
  input[type="text"], input[type="number"], select, textarea {
    padding: 7px 9px; border-radius: 8px; border: 1px solid #44444a;
    background: #121214; color: #fff; font-size: 13px; font-family: inherit;
  }
  .btn { border: none; border-radius: 9px; padding: 8px 12px; font-size: 13px; font-weight: 600; cursor: pointer; display: inline-flex; align-items: center; gap: 6px; }
  .btn:disabled { opacity: 0.45; cursor: not-allowed; }
  .btn-blue { background: #0a84ff; color: #fff; }
  .btn-green { background: #30d158; color: #08200f; }
  .btn-orange { background: #ff9f0a; color: #1c1100; }
  .btn-purple { background: #bf5af2; color: #fff; }
  .btn-dark { background: #2c2c30; color: #f5f5f7; border: 1px solid #44444a; }
  .btn-red { background: rgba(255,69,58,0.18); color: #ff6961; border: 1px solid rgba(255,69,58,0.4); }
  .btn-sm { padding: 4px 8px; font-size: 11.5px; border-radius: 6px; }
  label.btn { display: inline-flex; align-items: center; gap: 6px; }
  input[type="file"] { display: none; }
  .tabs { display: flex; gap: 8px; margin-bottom: 12px; }
  .tab-btn { padding: 10px 18px; border-radius: 10px; border: 1px solid #383840; background: #1e1e22; color: #a1a1a6; font-size: 14px; font-weight: 700; cursor: pointer; }
  .tab-btn.active { background: #0a84ff; border-color: #0a84ff; color: #fff; }
  .tab-pane { display: none; }
  .tab-pane.active { display: block; }
  .pill-bar { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 10px; }
  .pill { background: #25252a; border: 1px solid #383840; border-radius: 999px; padding: 6px 12px; font-size: 12px; color: #d1d1d6; cursor: pointer; user-select: none; }
  .pill:hover { border-color: #0a84ff; }
  .pill.active { background: rgba(10,132,255,0.22); border-color: #0a84ff; color: #fff; }
  .pill strong { color: #fff; margin-left: 4px; }
  .action-bar { display: flex; gap: 9px; align-items: center; flex-wrap: wrap; justify-content: space-between; background: #17191f; border: 1px solid #2e3b4e; border-radius: 10px; padding: 10px 12px; margin-bottom: 10px; }
  .table-wrap { overflow-x: auto; max-height: 58vh; overflow-y: auto; border: 1px solid #303036; border-radius: 10px; }
  table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
  th, td { padding: 7px 8px; border-bottom: 1px solid #2c2c32; text-align: left; white-space: nowrap; }
  th { position: sticky; top: 0; background: #222227; color: #a1a1a6; font-weight: 600; z-index: 2; }
  tr:hover { background: rgba(255,255,255,0.03); }
  .cell-in { width: 72px; padding: 4px 6px !important; font-size: 12px !important; text-align: right; }
  .cell-qty { width: 52px; padding: 4px 6px !important; font-size: 12px !important; text-align: right; }
  .tag { display: inline-block; padding: 2px 7px; border-radius: 999px; font-size: 11px; font-weight: 600; }
  .ok { background: rgba(48,209,88,0.18); color: #30d158; }
  .tag.warn { color:#ffa94d; }
  .premium { background:#514515; color:#ffe554; }
  .warn { background: rgba(255,159,10,0.18); color: #ffd08a; }
  .bad { background: rgba(255,69,58,0.18); color: #ff6961; }
  .info-tag { background: rgba(10,132,255,0.20); color: #64d2ff; }
  #offerGrid {table-layout:fixed;min-width:1030px}
  #offerGrid :is(td,th,.tag) {white-space:normal;overflow-wrap:anywhere;line-height:1.35}
  #offerGrid :is(td,th) {padding:8px 5px}
  #offerGrid .btn {padding:5px 7px;font-size:12px;margin:2px 0;white-space:normal}
  #offerGrid .tag {display:inline-block;margin:2px 0}
  #offerGrid .offer-prices {display:grid;grid-template-columns:1fr 1fr;gap:4px 10px;align-items:center}
  #offerGrid .offer-prices label {font-size:13px;font-weight:600;color:#88ceff}
  #offerGrid .offer-prices label+label {color:#81e7a1}
  #offerGrid .offer-prices input {display:block;width:100%;margin-top:4px;border:1px solid currentColor;color:inherit;font-size:14px;padding:7px}
  #offerGrid .offer-prices input::placeholder {font-size:12px;color:#b9b9c3}
  #offerGrid .offer-prices input:disabled {opacity:.55}
  #offerGrid .offer-prices b {color:#81e7a1}
  #offerGrid .offer-prices button {justify-content:center}
  #offerGrid .pricePreview:empty {display:none}
  .name-col { max-width: 260px; overflow: hidden; text-overflow: ellipsis; }
  .status { font-size: 13px; color: #30d158; font-weight: 600; min-height: 18px; }
  .pager { display: flex; justify-content: space-between; align-items: center; margin-top: 10px; font-size: 12.5px; color: #a1a1a6; }
  .modal-bg { position: fixed; inset: 0; background: rgba(0,0,0,0.74); display: none; align-items: center; justify-content: center; z-index: 999; padding: 16px; }
  .modal { background: #1e1e22; border: 1px solid #3c3c44; border-radius: 14px; max-width: 960px; width: 100%; max-height: 92vh; overflow-y: auto; padding: 18px; }
  .req-box { background: #16161a; border: 1px solid #3a3a44; border-radius: 10px; padding: 10px 12px; margin-bottom: 10px; }
  .req-box.has-missing { border-color: #f59e0b; background: #231b10; }
  .req-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 8px; margin-top: 8px; }
  .req-item label { display: flex; justify-content: space-between; font-size: 12px; margin-bottom: 3px; }
  .req-item.missing input { border-color: #f59e0b; background: #261f12; }
  .pv-card { background: #151519; border: 1px solid #33333c; border-radius: 10px; padding: 12px; margin-bottom: 10px; }
  .pv-imgs { display: flex; gap: 6px; flex-wrap: wrap; margin: 8px 0; }
  .pv-imgs img { width: 64px; height: 64px; object-fit: contain; background: #fff; border-radius: 6px; border: 1px solid #444; }
  .pv-frame { width: 100%; height: 470px; border: 1px solid #3c3c44; border-radius: 10px; background: #fff; }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>Angebotskontrolle <span style="font-size:13px; color:#64d2ff; font-weight:600;">eBay &amp; Webshop</span></h1>
      <div class="sub">Aktive Angebote, Stücklisten, Versand und Deckungsbeiträge prüfen · CSV als Reserve</div>
    </div>
    <div class="row" style="align-items:center;">
      <select id="globalSupplier" style="min-width:220px; font-weight:600;" onchange="onSupplierChange()">
        <option value="">Alle Lieferanten</option>
      </select>
      <label for="flourCsvInput" class="btn btn-dark">📄 Neue flour-CSV einlesen</label>
      <input type="file" id="flourCsvInput" accept=".csv,text/csv" onchange="uploadFlourCsv(this)">
      <button class="btn btn-dark" onclick="openGpsrModal()">⚙️ GPSR-Hersteller</button>
      <button class="btn btn-dark" onclick="resyncAll()">🔄 Sync</button>
    </div>
  </header>

  <div class="card" style="padding:10px 15px;">
    <div class="row" style="justify-content:space-between; align-items:center;">
      <div id="flourCsvStatus" role="status" style="font-size:13px;line-height:1.55;overflow-wrap:anywhere">Prüfe Datenbasis…</div>
      <div class="row" style="align-items:flex-end;">
        <div class="field"><label>eBay Ziel-DB (%)</label><input id="cfgDbPct" type="text" style="width:68px" onchange="saveSettings()"></div>
        <div class="field"><label>Min-DB (€)</label><input id="cfgDbEur" type="text" style="width:66px" onchange="saveSettings()"></div>
        <div class="field"><label>Versand (€)</label><input id="cfgShip" type="text" style="width:66px" onchange="saveSettings()"></div>
        <div class="field"><label>Gebühr (%)</label><input id="cfgFee" type="text" style="width:66px" onchange="saveSettings()"></div>
        <div class="field"><label>Unterbietung (%)</label><input id="cfgUndercut" type="text" style="width:72px" onchange="saveSettings()"></div>
      </div>
    </div>
  </div>

  <div class="tabs">
    <button class="tab-btn active" id="tabBtn-3" onclick="switchTab(3)">eBay-Bestand &amp; Versand</button>
    <button class="tab-btn" id="tabBtn-1" onclick="switchTab(1)">flour-Sortiment</button>
    <button class="tab-btn" id="tabBtn-2" onclick="switchTab(2)">Entwürfe &amp; CSV <span id="tab2Badge" class="tag info-tag" style="margin-left:6px;">0</span></button>
  </div>
  {% include 'inventory.html' %}

  <!-- TAB 1: KATALOG FILTERN & PLANEN -->
  <div id="tab-1" class="tab-pane">
    <div class="card">
      <div class="row" style="margin-bottom:10px;">
        <input id="cSearch" type="text" placeholder="Suche Art.-Nr., Bezeichnung, EAN, Marke…" style="width:240px" oninput="debounceCatalog()">
        <select id="cImg" onchange="resetCatPage()">
          <option value="">Bild 0: Alle</option>
          <option value="clean">✓ Sauberes Bild 0 (.jpg)</option>
          <option value="missing">✗ Kein Bild 0</option>
        </select>
        <select id="cEan" onchange="resetCatPage()">
          <option value="">EAN: Alle</option>
          <option value="yes">✓ Mit EAN</option>
          <option value="no">✗ Ohne EAN</option>
        </select>
        <select id="cPlanned" onchange="resetCatPage()">
          <option value="">Status: Alle</option>
          <option value="unplanned" selected>Noch nicht online geplant</option>
          <option value="planned">Schon in Tab 2 geplant</option>
        </select>
        <input id="cEkMin" type="text" placeholder="EK ≥ €" style="width:72px" oninput="debounceCatalog()">
        <input id="cEkMax" type="text" placeholder="EK ≤ €" style="width:72px" oninput="debounceCatalog()">
        <select id="cSort" onchange="resetCatPage()">
          <option value="ek_desc" selected>Sort: EK absteigend (Einzel-Quick-Wins oben)</option>
          <option value="ek_asc">Sort: EK aufsteigend (Bundle-Kandidaten oben)</option>
          <option value="nr_asc">Sort: Artikel-Nr.</option>
        </select>
      </div>

      <div class="action-bar">
        <span id="catFilterBadge" class="tag info-tag" style="font-size:12.5px; padding:5px 11px;">Filter: 0 Basisartikel</span>
        <div class="row" style="align-items:center;">
          <span style="font-size:12px; color:#a1a1a6;">Massen-Planung für aktiven Filter: Top</span>
          <input id="massPlanN" type="number" min="1" max="200" value="20" style="width:64px; text-align:center;">
          <span style="font-size:12px; color:#a1a1a6;">als Menge</span>
          <input id="massPlanQty" type="number" min="1" max="100" value="1" style="width:58px; text-align:center;">
          <button class="btn btn-green" onclick="massPlanFiltered()">⚡ In Tab 2 planen (zum Mindest-VK)</button>
        </div>
      </div>

      <div id="catStatus" class="status" style="margin-bottom:8px;"></div>

      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Art.-Nr.</th>
              <th>Bezeichnung</th>
              <th>Marke / MPN</th>
              <th>EAN / Bild 0</th>
              <th>EK netto</th>
              <th>Min-VK (1×)</th>
              <th>Menge</th>
              <th>Plan-VK (€)</th>
              <th>Aktion</th>
            </tr>
          </thead>
          <tbody id="catBody"></tbody>
        </table>
      </div>

      <div class="pager">
        <div id="catPagerInfo">Seite 1</div>
        <div class="row">
          <button class="btn btn-dark btn-sm" id="catPrev" onclick="changeCatPage(-1)">← Zurück</button>
          <button class="btn btn-dark btn-sm" id="catNext" onclick="changeCatPage(1)">Weiter →</button>
        </div>
      </div>
    </div>
  </div>

  <!-- TAB 2: GEPLANTE ONLINE-ANGEBOTE & 5-PUNKTE-AMPEL -->
  <div id="tab-2" class="tab-pane">
    <div class="card">
      <div class="pill-bar" id="offerPills"></div>

      <div class="row" style="justify-content:space-between; margin-bottom:10px;">
        <div class="row">
          <input id="oSearch" type="text" placeholder="Suche in geplanten Angeboten…" style="width:230px" oninput="debounceOffers()">
          <select id="oAmpel" onchange="loadOffers()">
            <option value="">Alle geplanten Angebote</option>
            <option value="ready">✅ eBay-bereit (alle Checks OK)</option>
            <option value="no_flour">1. flour-Bundle-Nr. fehlt</option>
            <option value="bad_margin">2. Preis/Marge prüfen</option>
            <option value="no_gpsr">3. GPSR fehlt</option>
            <option value="no_photo">4. Foto / 1&amp;1 fehlt</option>
            <option value="no_text">5. KI-Text / Kategorie fehlt</option>
            <option value="not_live">🆕 eBay-bereit &amp; noch nicht live</option>
            <option value="live">🟢 Bereits live auf eBay</option>
            <option value="exported">Bereits als eBay-CSV exportiert</option>
          </select>
        </div>
        <div id="ebayCfgHint" style="font-size:12px; color:#ffd08a;"></div>
      </div>

      <div class="action-bar">
        <div class="row" style="align-items:center;">
          <button class="btn btn-dark" onclick="exportFlourBundles()">1️⃣ Fehlende Bundles → flour-CSV</button>
          <button class="btn btn-orange" onclick="sendMissingPhotos()">2️⃣ Angehakte → Fotostudio öffnen</button>
          <button class="btn btn-purple" id="batchAiBtn" onclick="generateTextBatch()">3️⃣ KI-Text erzeugen (angehakte)</button>
        </div>
        <div class="row" style="align-items:center;">
          <button class="btn btn-blue" id="liveCheckBtn" onclick="refreshEbayLive()">🔄 eBay-Live prüfen</button>
          <button class="btn btn-green" onclick="exportEbayCsv()">🚀 eBay-CSV exportieren (nur neue)</button>
        </div>
      </div>

      <div class="row">
        <button class="btn btn-blue" onclick="findPrices(this)">🔍 Marktpreise recherchieren</button>
        <label><input type="checkbox" id="inspectPages"> KI-Detailprüfung</label>
        <label><input type="checkbox" id="refreshPrices"> Neu suchen</label>
        <button class="btn btn-dark" onclick="calculatePrices()">Online-Preise berechnen</button>
        <button class="btn btn-green" id="applyPrices" onclick="applyPrices()" disabled>Preisvorschläge übernehmen</button>
      </div>
      <p style="font-size:13px">Für sichtbare, angehakte Angebote: Modell, Menge und Lieferbarkeit prüfen. Eigene Treffer ausschließen. Günstigsten bestätigten Gesamtpreis inkl. Versand eintragen. Änderungen bleiben im Planer.</p>
      <div id="priceProgress" role="status" aria-atomic="true" style="font-weight:600;line-height:2"></div>
      <label style="font-size:13px"><input type="checkbox" id="onlyUnclear" onchange="filterResearch()"> Nur Angebote ohne passenden Direkttreffer zeigen</label>
      <div id="priceResults" style="max-height:280px;overflow:auto;line-height:1.7;font-size:13px"></div>
      <div id="offerStatus" class="status" style="margin-bottom:8px;"></div>

      <div class="table-wrap">
        <table id="offerGrid">
          <colgroup><col style="width:3%"><col style="width:9%"><col style="width:17%"><col style="width:10%"><col style="width:25%"><col style="width:14%"><col style="width:13%"><col style="width:9%"></colgroup>
          <thead><tr>
            <th><input type="checkbox" id="oCheckAll" title="Alle sichtbaren Angebote an-/abwählen" onchange="toggleAllOffers(this.checked)"></th>
            <th>Basis / Menge</th><th>Angebot · flour-Nr.</th>
            <th>EK netto<br>Stück / gesamt</th>
            <th>Preise je Angebot inkl. Versand</th>
            <th>Vorschlag<br>und Marge</th><th>GPSR · Foto · Text</th><th>Aktion</th>
          </tr></thead>
          <tbody id="offerBody"></tbody>
        </table>
      </div>
    </div>
  </div>
</div>

<!-- MODAL: SCHNELL-EDITOR FÜR TEXT, KATEGORIE & GPSR -->
<div id="editModalBg" class="modal-bg" onclick="if(event.target===this) closeEditModal()">
  <div class="modal">
    <div class="row" style="justify-content:space-between; margin-bottom:10px;">
      <strong id="emTitle" style="font-size:16px;">Angebot prüfen &amp; bearbeiten</strong>
      <div class="row" style="gap:6px;">
        <button class="btn btn-blue btn-sm" id="emModePreviewBtn" onclick="setEditMode('preview')">👁️ Vorschau</button>
        <button class="btn btn-dark btn-sm" id="emModeEditBtn" onclick="setEditMode('edit')">✏️ Details &amp; HTML</button>
        <button class="btn btn-dark btn-sm" onclick="closeEditModal()">✕</button>
      </div>
    </div>

    <!-- PFLICHTMERKMALE-BOX (IMMER SICHTBAR, FEHLENDE FELDER DIREKT NACHTRAGBAR) -->
    <div id="emReqBox" class="req-box">
      <div class="row" style="justify-content:space-between; align-items:center;">
        <div>
          <strong id="emReqHead" style="font-size:13px;">Pflichtmerkmale prüfen…</strong>
          <div id="emKatPath" style="font-size:11.5px; color:#a1a1a6;"></div>
        </div>
        <button class="btn btn-dark btn-sm" id="emCheckReqBtn" onclick="refreshRequiredAspects()">🔄 Pflichtfelder von eBay prüfen</button>
      </div>
      <div id="emReqGrid" class="req-grid"></div>
    </div>

    <!-- ANSICHT 1: LIVE-VORSCHAU INKL. 3D-KARUSSELL -->
    <div id="emPreviewPane" style="display:none;">
      <div class="pv-card">
        <div class="row" style="justify-content:space-between; align-items:flex-start;">
          <div style="flex:1; min-width:260px;">
            <div id="pvTitle" style="font-size:15px; font-weight:700; margin-bottom:4px;"></div>
            <div id="pvMeta" style="font-size:12px; color:#b8b8c2;"></div>
          </div>
          <div id="pvPrice" style="font-size:18px; font-weight:700; color:#4ade80;"></div>
        </div>
        <div id="pvImgs" class="pv-imgs"></div>
        <div id="pvSpecs" style="display:flex; flex-wrap:wrap; gap:5px; margin-top:6px;"></div>
      </div>
      <iframe id="emPreviewFrame" class="pv-frame" sandbox="allow-same-origin allow-popups"></iframe>
    </div>

    <!-- ANSICHT 2: DETAIL-EDITOR -->
    <div id="emEditPane">
      <div class="row" style="margin-bottom:8px;">
        <div class="field" style="flex:1;"><label>Marke</label><input id="emMarke" type="text" oninput="syncMarkeToReq()"></div>
        <div class="field" style="flex:1;"><label>Herstellernummer (MPN)</label><input id="emMpn" type="text"></div>
        <div class="field" style="flex:1.2;"><label>GPSR-Herstellerprofil</label><select id="emGpsr"></select></div>
      </div>
      <div class="field" style="margin-bottom:8px;">
        <label>eBay-Titel (<span id="emTitleLen">0</span>/80)</label>
        <input id="emTitel" type="text" maxlength="80" oninput="document.getElementById('emTitleLen').textContent=this.value.length">
      </div>
      <div class="row" style="margin-bottom:8px;">
        <div class="field" style="width:160px;"><label>eBay-Kategorie-ID</label><input id="emKat" type="text"></div>
        <div class="field" style="flex:1;"><label>eBay-Merkmale (Key=Wert; ...)</label><input id="emMerkmale" type="text" oninput="renderReqInputs()"></div>
      </div>
      <div class="field" style="margin-bottom:10px;">
        <label>Beschreibung (HTML)</label>
        <textarea id="emHtml" rows="8"></textarea>
      </div>
    </div>

    <div id="emStatus" class="status" style="margin:8px 0;"></div>
    <div class="row" style="justify-content:space-between;">
      <button class="btn btn-purple" id="emAiBtn" onclick="generateSingleText()">✨ KI-Text vorschlagen</button>
      <div class="row" style="gap:8px;">
        <button class="btn btn-dark" onclick="setEditMode('preview')">👁️ Vorschau aktualisieren</button>
        <button class="btn btn-green" onclick="saveEditModal()">💾 Speichern</button>
      </div>
    </div>
  </div>
</div>

<!-- MODAL: GPSR-HERSTELLER VERWALTEN -->
<div id="gpsrModalBg" class="modal-bg" onclick="if(event.target===this) closeGpsrModal()">
  <div class="modal">
    <div class="row" style="justify-content:space-between; margin-bottom:10px;">
      <strong style="font-size:16px;">⚙️ GPSR-Herstellerprofile (shared/config/gpsr_hersteller.json)</strong>
      <button class="btn btn-dark btn-sm" onclick="closeGpsrModal()">✕</button>
    </div>
    <div class="row" style="margin-bottom:12px;">
      <div class="field" style="flex:1;">
        <label>Bestehendes Profil bearbeiten oder neu anlegen</label>
        <select id="gpSelect" onchange="selectGpsrProfile(this.value)"></select>
      </div>
      <button class="btn btn-blue" onclick="newGpsrProfile()">+ Neu für aktuellen Lieferanten</button>
    </div>
    <div class="row" style="margin-bottom:8px;">
      <div class="field" style="flex:1;"><label>Profil-Schlüssel (z. B. global_partner)</label><input id="gpKey" type="text"></div>
      <div class="field" style="flex:1;"><label>Lieferanten-Nr. (Komma-getrennt, z. B. 70012)</label><input id="gpSupNrs" type="text"></div>
    </div>
    <div class="row" style="margin-bottom:8px;">
      <div class="field" style="flex:1.2;"><label>Offizieller Firmenname (Pflicht)</label><input id="gpName" type="text" placeholder="z. B. Global Partner GmbH"></div>
      <div class="field" style="flex:1;"><label>Marken-Stichwörter (Komma-getrennt)</label><input id="gpBrands" type="text" placeholder="z. B. global partner"></div>
    </div>
    <div class="row" style="margin-bottom:8px;">
      <div class="field" style="flex:1.4;"><label>Straße &amp; Hausnummer (Pflicht)</label><input id="gpAddr1" type="text"></div>
      <div class="field" style="flex:0.8;"><label>Adresszusatz (optional)</label><input id="gpAddr2" type="text"></div>
    </div>
    <div class="row" style="margin-bottom:8px;">
      <div class="field" style="width:110px;"><label>PLZ (Pflicht)</label><input id="gpPlz" type="text"></div>
      <div class="field" style="flex:1;"><label>Ort (Pflicht)</label><input id="gpCity" type="text"></div>
      <div class="field" style="width:85px;"><label>Land</label><input id="gpCountry" type="text" value="DE"></div>
    </div>
    <div class="row" style="margin-bottom:10px;">
      <div class="field" style="flex:1;"><label>E-Mail (Pflicht bei eBay)</label><input id="gpEmail" type="text"></div>
      <div class="field" style="flex:0.9;"><label>Telefon (optional)</label><input id="gpPhone" type="text"></div>
      <div class="field" style="flex:1;"><label>Website / Kontakt-URL (optional)</label><input id="gpUrl" type="text"></div>
    </div>
    <div id="gpResearch" role="status" style="font-size:13px;line-height:1.6;overflow-wrap:anywhere"></div>
    <div id="gpStatus" class="status" style="margin-bottom:8px;"></div>
    <div class="row" style="justify-content:flex-end;">
      <button class="btn btn-blue" id="gpSearch" onclick="researchGpsr()" title="Suche nach Marke oder Firmenname über Gemini mit Websuche">🔍 Herstellerdaten recherchieren</button>
      <button class="btn btn-green" onclick="saveGpsrProfile()">💾 GPSR-Profil speichern</button>
    </div>
  </div>
</div>

<script>
let ACTIVE_TAB = 3;
let CAT_PAGE = 1;
const CAT_PER_PAGE = 80;
let CAT_TOTAL = 0;
let CFG = {};
let GPSR_PROFILES = {};
let EDIT_OFFER_ID = null;
let VISIBLE_OFFER_IDS = [];
let T1 = null, T2 = null;

function num(v, fb = 0) {
  const n = parseFloat(String(v ?? '').replace(',', '.').replace(/[^\d.-]/g, ''));
  return Number.isFinite(n) ? n : fb;
}
function fmt(n, dec = 2) {
  return Number.isFinite(n) ? Number(n).toFixed(dec).replace('.', ',') : '—';
}
function esc(s) {
  return String(s ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
}

function switchTab(n) {
  ACTIVE_TAB = n;
  [1, 2, 3].forEach(i => {
    document.getElementById('tabBtn-' + i).classList.toggle('active', i === n);
    document.getElementById('tab-' + i).classList.toggle('active', i === n);
  });
  if (n === 1) loadCatalog();
  if (n === 2) loadOffers();
  if (n === 3) stockRows ? showInventory() : loadInventory();
}

function onSupplierChange() {
  showInventory();
  CAT_PAGE = 1;
  loadCatalog();
  loadOffers();
}

function debounceCatalog() { clearTimeout(T1); T1 = setTimeout(resetCatPage, 220); }
function debounceOffers() { clearTimeout(T2); T2 = setTimeout(loadOffers, 220); }
function resetCatPage() { CAT_PAGE = 1; loadCatalog(); }
function changeCatPage(d) {
  const maxP = Math.max(1, Math.ceil(CAT_TOTAL / CAT_PER_PAGE));
  const next = Math.max(1, Math.min(maxP, CAT_PAGE + d));
  if (next !== CAT_PAGE) { CAT_PAGE = next; loadCatalog(); }
}

function calcFloorJs(ek, qty, shippingNet = null) {
  if (!(ek > 0) || !(qty >= 1)) return 0;
  const vat = 1 + num(CFG.vat_pct, 19) / 100;
  const shipNet = shippingNet ?? (num(CFG.ebay_ship_gross, 6) / vat);
  const feePct = num(CFG.ebay_fee_pct, 12) / 100;
  const feeFix = num(CFG.ebay_fee_fix, 0.35);
  const tPct = num(CFG.ebay_target_db_pct, 15) / 100;
  const minEur = num(CFG.ebay_min_db_eur, 4);
  const fixedSum = qty * ek + shipNet + workCost() + feeFix;
  const dAbs = (1 / vat) - feePct;
  const dPct = ((1 - tPct) / vat) - feePct;
  if (dAbs <= 0 || dPct <= 0) return 0;
  return Math.ceil(Math.max((fixedSum + minEur) / dAbs, fixedSum / dPct) * 100 - 1e-9) / 100;
}

async function loadBootstrap() {
  const d = await (await fetch('/api/bootstrap')).json();
  CFG = d.settings || {};
  for (const id of costFields) inv(id).value = CFG[id] ?? '';
  inv('include_work').checked = !!CFG.include_work;
  previewWork();
  GPSR_PROFILES = d.gpsr_profiles || {};

  document.getElementById('cfgDbPct').value = fmt(CFG.ebay_target_db_pct, 1);
  document.getElementById('cfgDbEur').value = fmt(CFG.ebay_min_db_eur, 2);
  document.getElementById('cfgShip').value = fmt(CFG.ebay_ship_gross, 2);
  document.getElementById('cfgFee').value = fmt(CFG.ebay_fee_pct, 1);
  document.getElementById('cfgUndercut').value = fmt(CFG.ebay_undercut_pct, 1);

  const sel = document.getElementById('globalSupplier');
  const prev = sel.value;
  sel.innerHTML = '<option value="">Alle Lieferanten</option>' +
    (d.suppliers || []).map(s => `<option value="${esc(s.nr)}">${esc(s.label)} (${s.cnt})</option>`).join('');
  sel.value = prev;

  flourStatus = d.flour || {};
  renderFlourStatus();

  const ec = d.ebay_cfg || {};
  document.getElementById('ebayCfgHint').textContent =
    `Arbeit ${fmt(workCost())} € je Sendung · eBay-Menge je Artikel im Fotostudio (Schritt 5) · CSV-Standardprofil="${ec.shipping_profile || '(nicht gesetzt)'}"`;
}

async function saveSettings() {
  const body = {
    ebay_target_db_pct: num(document.getElementById('cfgDbPct').value, 15),
    ebay_min_db_eur: num(document.getElementById('cfgDbEur').value, 4),
    ebay_ship_gross: num(document.getElementById('cfgShip').value, 6),
    ebay_fee_pct: num(document.getElementById('cfgFee').value, 12),
    ebay_undercut_pct: num(document.getElementById('cfgUndercut').value, 2),
  };
  await fetch('/api/settings', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(body) });
  await loadBootstrap();
  if (ACTIVE_TAB === 3) loadInventory();
  loadCatalog();
  loadOffers();
}

let flourStatus = null;
let flourBusy = false;
function renderFlourStatus() {
  const st = flourStatus;
  if (!st || flourBusy) return;
  const el = document.getElementById('flourCsvStatus');
  const now = new Date();
  const age = (Date.UTC(now.getFullYear(), now.getMonth(), now.getDate()) - Date.parse(st.day)) / 86400000;
  const [color, label] = !st.exists ? ['#ccc', 'Keine flour-Daten · CSV einlesen']
    : age === 0 ? ['#30d158', 'Heute']
    : age === 1 ? ['#ffd08a', 'Gestern · Aktualisierung empfohlen']
    : age > 1 ? ['#ff7777', 'Veraltet · Neue flour-CSV einlesen']
    : ['#ffd08a', 'Datum prüfen'];
  const title = document.createElement('strong');
  title.style.cssText = 'font-size:16px;color:' + color;
  title.textContent = '● ' + label;
  el.replaceChildren(title);
  if (!st.exists) return;
  const line = text => {
    const div = document.createElement('div');
    div.textContent = text;
    el.append(div);
  };
  line((st.imported ? 'flour-Import erfolgreich · ' : 'Dateistand · ') + st.updated_at +
       ' Uhr · ' + (st.filename || 'latest_flour.csv'));
  line(st.articles.toLocaleString('de-DE') + ' Artikel, davon ' + st.bundles + ' Bundles');
  const d = st.diff;
  if (d) line(d.added + ' neu · ' + d.changed + ' geändert (davon ' + d.prices +
              ' mit EK-Änderung) · ' + d.removed + ' nicht mehr in der CSV');
}
setInterval(renderFlourStatus, 60000);

async function uploadFlourCsv(input) {
  const file = input.files && input.files[0];
  if (!file || flourBusy) return;
  flourBusy = true;
  input.disabled = true;
  document.getElementById('flourCsvStatus').textContent = 'Lese ' + file.name + ' ein…';
  try {
    const fd = new FormData();
    fd.append('csv', file);
    const r = await fetch('/api/flour/upload', { method: 'POST', body: fd });
    const d = await r.json();
    if (!d.success) throw new Error(d.error || 'CSV ungültig.');
    flourStatus = d;
    await loadBootstrap();
    loadCatalog();
    loadOffers();
  } catch (error) {
    alert('Bitte Importstatus prüfen: ' + error.message);
  } finally {
    input.value = '';
    input.disabled = false;
    flourBusy = false;
    renderFlourStatus();
  }
}

async function resyncAll() {
  await fetch('/api/sync', { method: 'POST' });
  await loadBootstrap();
  loadCatalog();
  loadOffers();
}

function getCatFilters() {
  return {
    supplier: document.getElementById('globalSupplier').value,
    q: document.getElementById('cSearch').value.trim(),
    img: document.getElementById('cImg').value,
    ean: document.getElementById('cEan').value,
    planned: document.getElementById('cPlanned').value,
    ek_min: document.getElementById('cEkMin').value.trim(),
    ek_max: document.getElementById('cEkMax').value.trim(),
    sort: document.getElementById('cSort').value,
  };
}

async function loadCatalog() {
  const f = getCatFilters();
  const qs = new URLSearchParams({ ...f, page: String(CAT_PAGE), per_page: String(CAT_PER_PAGE) });
  const d = await (await fetch('/api/catalog?' + qs.toString())).json();
  CAT_TOTAL = d.total || 0;
  document.getElementById('catFilterBadge').textContent = `Filter: ${CAT_TOTAL} Basisartikel`;

  const tb = document.getElementById('catBody');
  const rows = d.articles || [];
  if (!rows.length) {
    tb.innerHTML = '<tr><td colspan="9" style="color:#a1a1a6; text-align:center; padding:18px;">Keine Basisartikel für diesen Filter.</td></tr>';
  } else {
    tb.innerHTML = rows.map(r => {
      const defQty = r.ek_net >= 10 ? 1 : (r.ek_net > 0 ? Math.max(2, Math.min(24, Math.ceil(10 / r.ek_net))) : 1);
      const defVk = calcFloorJs(r.ek_net, defQty);
      const plannedBadge = r.offer_count > 0 ? `<span class="tag ok" style="margin-left:4px;">✓ ${r.offer_count}× geplant</span>` : '';
      const eanImg = `${r.has_ean ? '✓ EAN' : '✗ EAN'} · ${r.has_clean_img ? '✓ Bild 0' : '✗ Bild'}`;
      return `<tr>
        <td><strong>${esc(r.artikel_nr)}</strong>${plannedBadge}</td>
        <td class="name-col" title="${esc(r.bezeichnung)}">${esc(r.bezeichnung)}</td>
        <td>${esc(r.hersteller || '—')} <span style="color:#8e8e93;">${esc(r.herstellernummer || '')}</span></td>
        <td style="font-size:11.5px; color:${(r.has_ean && r.has_clean_img) ? '#30d158' : '#ffd08a'};">${eanImg}</td>
        <td>${r.ek_net > 0 ? fmt(r.ek_net, 2) + ' €' : '—'}</td>
        <td>${r.floor_1x > 0 ? fmt(r.floor_1x, 2) + ' €' : '—'}</td>
        <td><input id="qty-${esc(r.artikel_nr)}" class="cell-qty" type="number" min="1" value="${defQty}" onchange="recalcCatRow('${esc(r.artikel_nr)}', ${r.ek_net})"></td>
        <td><input id="vk-${esc(r.artikel_nr)}" class="cell-in" type="text" value="${defVk > 0 ? fmt(defVk, 2) : ''}"></td>
        <td>
          <button class="btn btn-green btn-sm" onclick="planSingle('${esc(r.artikel_nr)}')">+ Planen</button>
          <button class="btn btn-dark btn-sm" onclick="quickQty('${esc(r.artikel_nr)}', 1, ${r.ek_net})">1×</button>
          <button class="btn btn-dark btn-sm" onclick="quickQty('${esc(r.artikel_nr)}', 12, ${r.ek_net})">12×</button>
          <button class="btn btn-dark btn-sm" onclick="quickQty('${esc(r.artikel_nr)}', 24, ${r.ek_net})">24×</button>
        </td>
      </tr>`;
    }).join('');
  }

  const maxP = Math.max(1, Math.ceil(CAT_TOTAL / CAT_PER_PAGE));
  document.getElementById('catPagerInfo').textContent = `Seite ${CAT_PAGE} von ${maxP} (${CAT_TOTAL} Basisartikel)`;
  document.getElementById('catPrev').disabled = CAT_PAGE <= 1;
  document.getElementById('catNext').disabled = CAT_PAGE >= maxP;
}

function recalcCatRow(artNr, ek) {
  const qty = Math.max(1, parseInt(document.getElementById('qty-' + artNr).value || '1', 10));
  const vk = calcFloorJs(ek, qty);
  if (vk > 0) document.getElementById('vk-' + artNr).value = fmt(vk, 2);
}

function quickQty(artNr, qty, ek) {
  document.getElementById('qty-' + artNr).value = qty;
  recalcCatRow(artNr, ek);
}

async function planSingle(artNr) {
  const qty = Math.max(1, parseInt(document.getElementById('qty-' + artNr).value || '1', 10));
  const vk = num(document.getElementById('vk-' + artNr).value, 0);
  const r = await fetch('/api/offers/create', {
    method: 'POST',
    headers: {'Content-Type':'application/json'},
    body: JSON.stringify({ base_artikel_nr: artNr, offer_qty: qty, offer_vk: vk }),
  });
  const d = await r.json();
  if (d.success) {
    document.getElementById('catStatus').textContent = `✓ #${artNr} (${qty}× für ${fmt(vk)} €) in Tab 2 geplant.`;
    loadCatalog();
    loadOffers();
  } else {
    alert(d.error || 'Fehler beim Planen.');
  }
}

async function massPlanFiltered() {
  const limit = Math.max(1, Math.min(200, parseInt(document.getElementById('massPlanN').value || '20', 10)));
  const qty = Math.max(1, Math.min(100, parseInt(document.getElementById('massPlanQty').value || '1', 10)));
  const r = await fetch('/api/offers/create_mass', {
    method: 'POST',
    headers: {'Content-Type':'application/json'},
    body: JSON.stringify({ filters: getCatFilters(), limit, offer_qty: qty }),
  });
  const d = await r.json();
  if (d.success) {
    document.getElementById('catStatus').textContent = `✓ ${d.created} neue Online-Angebote (${qty}×) in Tab 2 angelegt.`;
    loadCatalog();
    loadOffers();
  } else {
    alert(d.error || 'Keine neuen Artikel zum Planen im Filter.');
  }
}

function setAmpelFilter(val) {
  document.getElementById('oAmpel').value = val;
  loadOffers();
}

async function loadOffers() {
  const sup = document.getElementById('globalSupplier').value;
  const ampel = document.getElementById('oAmpel').value;
  const q = document.getElementById('oSearch').value.trim();
  const qs = new URLSearchParams({ supplier: sup, ampel, q });
  const d = await (await fetch('/api/offers?' + qs.toString())).json();
  const s = d.summary || {};

  document.getElementById('tab2Badge').textContent = s.total || 0;
  document.getElementById('offerPills').innerHTML =
    `<div class="pill ${!ampel ? 'active' : ''}" onclick="setAmpelFilter('')">Geplant<strong>${s.total || 0}</strong></div>` +
    `<div class="pill" style="cursor:default;">☑️ Angehakt<strong>${s.selected || 0}</strong></div>` +
    `<div class="pill ${ampel === 'ready' ? 'active' : ''}" onclick="setAmpelFilter('ready')">✅ eBay-bereit<strong>${s.ready || 0}</strong></div>` +
    `<div class="pill ${ampel === 'no_flour' ? 'active' : ''}" onclick="setAmpelFilter('no_flour')">1. flour-Nr. fehlt<strong>${s.no_flour || 0}</strong></div>` +
    `<div class="pill ${ampel === 'bad_margin' ? 'active' : ''}" onclick="setAmpelFilter('bad_margin')">2. Marge prüfen<strong>${s.bad_margin || 0}</strong></div>` +
    `<div class="pill ${ampel === 'no_gpsr' ? 'active' : ''}" onclick="setAmpelFilter('no_gpsr')">3. GPSR fehlt<strong>${s.no_gpsr || 0}</strong></div>` +
    `<div class="pill ${ampel === 'no_photo' ? 'active' : ''}" onclick="setAmpelFilter('no_photo')">4. Foto/1&amp;1 fehlt<strong>${s.no_photo || 0}</strong></div>` +
    `<div class="pill ${ampel === 'no_text' ? 'active' : ''}" onclick="setAmpelFilter('no_text')">5. Text fehlt<strong>${s.no_text || 0}</strong></div>` +
    `<div class="pill ${ampel === 'not_live' ? 'active' : ''}" onclick="setAmpelFilter('not_live')">🆕 Noch nicht live<strong>${s.not_live || 0}</strong></div>` +
    `<div class="pill ${ampel === 'live' ? 'active' : ''}" onclick="setAmpelFilter('live')">🟢 Live auf eBay<strong>${s.live || 0}</strong></div>` +
    `<div class="pill ${ampel === 'exported' ? 'active' : ''}" onclick="setAmpelFilter('exported')">📄 Exportiert<strong>${s.exported || 0}</strong></div>`;

  const tb = document.getElementById('offerBody');
  const items = d.offers || [];
  invalidatePrices();
  priceRows = items.filter(x => x.selected);
  priceBox('priceResults').replaceChildren();
  priceBox('priceProgress').textContent = '';
  for (const x of priceRows) {
    if (x.research) showResearch(x, x.research);
  }
  plannedComparison = new Map(items.map(item=>[item.id,item]));
  VISIBLE_OFFER_IDS = items.map(x => x.id);
  const chkAll = document.getElementById('oCheckAll');
  if (chkAll) chkAll.checked = items.length > 0 && items.every(x => x.selected);
  if (!items.length) {
    tb.innerHTML = '<tr><td colspan="8" style="color:#a1a1a6; text-align:center; padding:18px;">Keine geplanten Online-Angebote in dieser Ansicht – wähle in Tab 1 Artikel aus.</td></tr>';
    return;
  }

  const clsOf = (ok, st) => ok ? 'ok' : (st === 'bad' ? 'bad' : 'warn');
  tb.innerHTML = items.map(x => {
    const qTag = x.in_queue ? ' <span class="tag info-tag">📸 Queue</span>' : '';
    const liveTag = x.ebay_live ? ` <a class="tag ok" href="https://www.ebay.de/itm/${esc(x.ebay_item_id)}" target="_blank" rel="noopener" style="text-decoration:none;" title="Aktiv auf eBay (${esc(x.ebay_item_id)})">🟢 Live</a>` : '';
    const expTag = (x.ebay_exported_at && !x.ebay_live) ? ' <span class="tag warn">CSV (nicht live)</span>' : '';
    return `<tr>
      <td><input type="checkbox" ${x.selected ? 'checked' : ''} onchange="toggleOfferSelect(${x.id}, this.checked)"></td>
      <td><strong>#${esc(x.base_artikel_nr)}</strong><br><input class="cell-qty" aria-label="Stück je Angebot" type="number" min="1" value="${x.offer_qty}" onchange="updateOffer(${x.id}, {offer_qty: parseInt(this.value || '1', 10)})"> ×</td>
      <td><span class="tag ${x.a1_ok ? 'ok' : 'warn'}">${esc(x.a1_txt)}</span>${liveTag}${expTag}<br>${esc(x.bezeichnung)}</td>
      <td>${fmt(x.ek_net)} €<br><b>${fmt(x.cost_total)} €</b><br>Laden<br>${x.store_vk ? fmt(x.store_vk)+' €' : '—'}</td>
      <td><div class="offer-prices">
        <label>Marktpreis (€)<input id="market${x.id}" type="text" inputmode="decimal" placeholder="Vergleichspreis" title="Preis der Konkurrenz inkl. Versand für ${x.offer_qty} Stück" value="${x.market_total ? fmt(x.market_total) : ''}" oninput="invalidatePrices()" ${x.selected ? '' : 'disabled'}></label>
        <label>Mein eBay-VK (€)<input id="sell${x.id}" type="text" inputmode="decimal" placeholder="Verkaufspreis" value="${x.offer_vk > 0 ? fmt(x.offer_vk, 2) : ''}" onchange="saveManualPrice(${x.id},this.value)"></label>
        <button class="btn btn-dark" onclick="comparePlanned(${x.id})">eBay prüfen</button>
        <b>Min. ${x.floor_vk ? fmt(x.floor_vk)+' €' : '—'}</b>
      </div></td>
      <td><div class="pricePreview" id="suggest${x.id}"></div><span class="tag ${x.a2_state}" title="Min-VK: ${fmt(x.floor_vk)} €">${esc(x.a2_txt)}</span>
        ${x.pending_key ? `<br><button class="btn premium" onclick="releasePrice(${x.id})">Preis freigeben</button>` : ''}</td>
      <td><span class="tag ${x.a3_ok ? 'ok' : 'bad'}">${esc(x.a3_txt)}</span><br><span class="tag ${clsOf(x.a4_ok, x.a4_state)}">${esc(x.a4_txt)}</span>${qTag}<br><span class="tag ${clsOf(x.a5_ok, x.a5_state)}" style="${x.a1_ok ? 'cursor:pointer;' : ''}" title="Klicken für Vorschau & Pflichtfelder" onclick="if(${x.a1_ok ? 'true' : 'false'}) openEditModal(${x.id}, 'preview')">${esc(x.a5_txt)}</span></td>
      <td>
        <button class="btn btn-blue btn-sm" onclick="openEditModal(${x.id}, 'preview')" ${x.a1_ok ? '' : 'disabled'} title="Vorschau & Pflichtfelder prüfen">👁️</button>
        <button class="btn btn-dark btn-sm" onclick="openEditModal(${x.id})" ${x.a1_ok ? '' : 'disabled title="Erst Bundle in flour anlegen"'}>✏️ Text/GPSR</button>
        <button class="btn btn-red btn-sm" onclick="deleteOffer(${x.id})">✕</button>
      </td>
    </tr>`;
  }).join('');
}

let priceRows = [], pricePlans = [], priceRevision = 0;
const priceBox = id => document.getElementById(id);
function invalidatePrices() {
  priceRevision++;
  pricePlans = [];
  priceBox('applyPrices').disabled = true;
  document.querySelectorAll('.pricePreview').forEach(el => el.textContent = '');
}
async function priceRequest(path, body) {
  const response = await fetch('/api/pricing/' + path, {method:'POST',
    headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || 'Anfrage fehlgeschlagen');
  return result;
}
function filterResearch() {
  const only = priceBox('onlyUnclear').checked;
  for (const group of priceBox('priceResults').children) {
    group.hidden = only && group.dataset.exact === 'yes';
  }
}
function showResearch(x, d) {
  const panel = priceBox('priceResults');
  const group = document.createElement('details');
  group.open = priceRows.length === 1;
  const label = document.createElement('summary');
  const ranks = ['exact','scaled','open','excluded'];
  const names = ['🟢 Menge und Kennung passend','🟡 Hochrechnung','⚪ Prüfung offen','🔴 Abweichend oder nicht lieferbar'];
  const hits = [...d.results].sort((a,b) => ranks.indexOf(a.rating)-ranks.indexOf(b.rating) ||
    (a.comparison.total ?? Infinity)-(b.comparison.total ?? Infinity));
  const pending = hits.length - d.checked;
  const other = d.other || [];
  const exactCount = hits.filter(h=>h.rating==='exact').length;
  label.textContent = d.query + ' · ' + d.stamp + ' · ' + hits.length + ' von ' +
    (hits.length + other.length) + ' nach Titel vorausgewählt' +
    (d.partial ? ' · Suche unvollständig' : '') +
    (d.checked ? ' · ' + exactCount + ' Direkttreffer · ' + pending + ' ungeprüft' :
      hits.length ? ' · KI-Prüfung ausstehend' : '');
  group.append(label);
  const info = document.createElement('div');
  info.textContent = 'Suchanfragen: ' + d.queries.join(' | ');
  group.append(info);
  const extras = document.createElement('details');
  const more = document.createElement('summary');
  more.textContent = other.length + ' weitere Treffer mit geringer Titelähnlichkeit anzeigen';
  extras.append(more);
  for (const h of [...hits, ...other]) {
    const line = document.createElement('div');
    const link = document.createElement('a');
    link.textContent = h.title || 'Angebot';
    if (h.link) { link.href = h.link; link.target = '_blank'; link.rel = 'noopener noreferrer'; }
    link.style.color = '#63caff';
    line.append(link, ' · ' + (h.seller || 'Händler unbekannt') + ' · ' +
      (h.price || 'Preis offen') + ' · ' + (h.shipping || 'Versand offen'));
    const c = h.comparison;
    const detail = document.createElement('div');
    detail.style.color = '#ffd08a';
    line.style.cssText = 'padding:5px 0;border-bottom:1px solid #38383c';
    if (!c.size) {
      detail.textContent = 'Packungsgröße unklar · kein Stückpreis';
    } else if (!c.packs) {
      detail.textContent = c.size + ' Stück · Packungspreis prüfen';
    } else {
      const exact = c.pieces === x.offer_qty;
      const kind = !exact ? 'Mehrmenge' : c.packs === 1 ? 'Passende Menge' : 'Hochrechnung';
      if (exact) detail.style.color = '#e5e5ea';
      const unit = fmt(c.unit, 4).replace(/0{1,2}$/, '');
      detail.textContent = kind + ' · ' + c.packs + ' × ' + c.size + ' = ' + c.pieces +
        ' Stück · ' + unit + ' €/Stk. ohne Versand · Warenwert ' + fmt(c.goods) + ' €' +
        (c.total != null ? ' · inkl. Versand ' + fmt(c.total) + ' €' : ' · Gesamtversand prüfen');
    }
    line.append(detail);
    const note = document.createElement('div');
    note.textContent = [names[ranks.indexOf(h.rating)],h.codes,h.availability,h.reason].filter(Boolean).join(' · ');
    for (const [i,url] of (h.sources || []).entries()) {
      const a = document.createElement('a');
      a.textContent = ' Quelle ' + (i+1);
      a.href = url; a.target = '_blank'; a.rel = 'noopener noreferrer'; a.style.color = '#63caff';
      note.append(a);
    }
    line.append(note);
    if (['exact','scaled'].includes(h.rating)) {
      const use = document.createElement('button');
      use.className = 'btn btn-dark btn-sm';
      use.textContent = 'Geprüften Gesamtpreis eintragen';
      use.onclick = () => {
        priceBox('market'+x.id).value = fmt(c.total);
        invalidatePrices();
      };
      line.append(use);
    }
    if (other.includes(h)) extras.append(line);
    else group.append(line);
  }
  if (other.length) group.append(extras);
  group.dataset.exact = hits.some(h=>h.rating==='exact') ? 'yes' : 'no';
  group.hidden = priceBox('onlyUnclear').checked && group.dataset.exact === 'yes';
  panel.append(group);
}

async function findPrices(button) {
  const rows = priceRows;
  if (!rows.length) return alert('Bitte sichtbare Angebote anhaken.');
  const refresh = priceBox('refreshPrices').checked;
  let inspect = priceBox('inspectPages').checked;
  const fresh = rows.filter(x=>refresh || !x.research).length;
  const checks = inspect ? rows.filter(x=>refresh || !x.research || x.research.checked < x.research.results.length).length : 0;
  if ((fresh || checks) && !confirm('Bis zu ' + fresh*4 + ' Serper-Suchen und ' + checks +
    ' Gemini-Anfragen mit Websuche (kostenpflichtig möglich). Je Durchlauf bis zu 10 weitere Treffer pro Angebot prüfen?')) return;
  priceBox('refreshPrices').checked = false;
  button.disabled = true;
  const status = priceBox('priceProgress');
  const panel = priceBox('priceResults');
  panel.replaceChildren();
  let done = 0, hits = 0, candidates = 0, warning = '';
  status.style.color = '#63caff';
  try {
    for (const x of rows) {
      if (rows !== priceRows) return;
      status.textContent = `Marktpreisrecherche läuft · Angebot ${done+1} von ${rows.length} …`;
      const d = await priceRequest('search/' + x.id, {refresh,inspect});
      if (rows !== priceRows) return;
      x.research = d;
      if (d.warning) { warning = d.warning; inspect = false; }
      if (d.partial && !warning) warning = 'Einzelne Suchanfragen fehlgeschlagen.';
      showResearch(x,d);
      candidates += d.results.length;
      hits += d.results.length + d.other.length;
      done++;
    }
    status.style.color = warning || !hits ? '#ffd08a' : '#30d158';
    status.textContent = `✓ Marktpreisrecherche fertig · ${done} von ${rows.length} abgeschlossen · ` +
      (hits ? hits + ' Treffer · ' + candidates + ' nach Titel vorausgewählt' : 'Keine Treffer gefunden') + (warning ? ' · ' + warning : '');
  } catch (e) {
    if (rows !== priceRows) return;
    status.style.color = '#ff7777';
    status.textContent = `Recherche abgebrochen · ${done} von ${rows.length} abgeschlossen · ${e.message}`;
  } finally { button.disabled = false; }
}
async function calculatePrices() {
  invalidatePrices();
  const rev = priceRevision;
  if (!priceRows.length) return alert('Bitte sichtbare Angebote anhaken.');
  const items = [];
  for (const x of priceRows) {
    const input = priceBox('market'+x.id);
    const raw = input.value.trim();
    if (raw && !/^\d{1,8}([.,]\d{1,2})?$/.test(raw)) {
      input.focus();
      return alert('Gesamtpreis ohne Tausendertrennzeichen eingeben, z. B. 89,90.');
    }
    items.push({id:x.id, qty:x.offer_qty, market:raw ? Number(raw.replace(',', '.')) : 0});
  }
  try {
    const d = await priceRequest('preview', {items});
    if (rev !== priceRevision) return;
    for (const p of d.plans) {
      const cell = priceBox('suggest'+p.id);
      cell.textContent = !p.floor ? 'EK / Kosten prüfen' : !p.market ? 'Marktpreis fehlt' :
        !p.price ? 'Unterbietung prüfen' : fmt(p.price) + ' € · DB ' + fmt(p.db) + ' €' +
        (p.ok ? '' : p.retail_issue ? ' · '+p.retail_issue : p.above && p.state==='ok' ? ' · über Markt' : ' · Marge zu niedrig');
      if (p.above && p.state==='ok') {
        const button=document.createElement('button');
        button.className='btn premium';
        button.textContent='Als Entwurf';
        button.title='Mindestpreis speichern und anschließend einzeln freigeben';
        button.onclick=()=>saveManualPrice(p.id,fmt(p.price));
        cell.append(document.createElement('br'),button);
      }
      cell.style.color = p.ok ? '#30d158' : '#ffd08a';
    }
    pricePlans = d.plans.filter(p => p.ok);
    priceBox('applyPrices').disabled = !pricePlans.length;
  } catch (e) { alert(e.message); }
}
async function applyPrices() {
  if (!pricePlans.length || !confirm(pricePlans.length + ' geprüfte Gesamtpreise im Planer speichern? Gesperrte Positionen werden übersprungen.')) return;
  priceBox('applyPrices').disabled = true;
  try {
    const applied = await priceRequest('apply', {items:pricePlans});
    priceBox('offerStatus').textContent = applied.plans.length + ' Online-Preise im Planer gespeichert.';
    await loadOffers();
  } catch (e) { invalidatePrices(); alert(e.message); }
}

async function toggleOfferSelect(id, checked) {
  await fetch('/api/offers/' + id, {
    method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ selected: checked })
  });
  loadOffers();
}

async function toggleAllOffers(checked) {
  if (!VISIBLE_OFFER_IDS.length) return;
  await fetch('/api/offers/select_bulk', {
    method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ ids: VISIBLE_OFFER_IDS, selected: checked })
  });
  loadOffers();
}

async function saveManualPrice(id,value) {
  const market=priceBox('market'+id).value.trim();
  if (![market,value.trim()].every(v=>!v || /^\d{1,8}([.,]\d{1,2})?$/.test(v))) {
    return alert('Bitte Preise mit maximal zwei Nachkommastellen eingeben.');
  }
  await updateOffer(id,{offer_vk:num(value,0),market_total:num(market,0)});
}

async function releasePrice(id) {
  const x=plannedComparison.get(id);
  if (!x?.pending_key || num(priceBox('market'+id).value,0)!==x.market_total)
    return alert('Geänderten Marktpreis zuerst mit dem eBay-VK speichern.');
  if (!confirm(x.bezeichnung+' · '+fmt(x.offer_vk)+' € · '+x.a2_txt+' · Sind externe Gesamtpreise und tatsächliche Nachfrage geprüft und die Ausnahme dokumentiert? Preis für den Export freigeben?')) return;
  const r=await fetch('/api/offers/'+id+'/release',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({confirm:true,key:x.pending_key})});
  if (!r.ok) alert((await r.json()).error);
  await loadOffers();
}

async function updateOffer(id, patch) {
  const response=await fetch('/api/offers/' + id, {
    method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(patch)
  });
  if (!response.ok) alert((await response.json()).error);
  await loadOffers();
}

async function deleteOffer(id) {
  await fetch('/api/offers/' + id, { method: 'DELETE' });
  loadOffers();
  loadCatalog();
}

async function exportFlourBundles() {
  const sup = document.getElementById('globalSupplier').value;
  const r = await fetch('/api/offers/export_flour_bundles', {
    method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ supplier: sup })
  });
  if (!r.ok) { const e = await r.json().catch(() => ({})); alert(e.error || 'Keine neuen Bundles ohne flour-Nr.'); return; }
  const cnt = r.headers.get('X-Export-Count') || '?';
  const blob = await r.blob();
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'flour_bundles_neu.csv';
  a.click();
  URL.revokeObjectURL(a.href);
  document.getElementById('offerStatus').textContent =
    `✓ ${cnt} neue Bundles als flour-CSV exportiert. Jetzt in flour importieren und frische flour-CSV oben wieder einlesen.`;
}

async function sendMissingPhotos() {
  const sup = document.getElementById('globalSupplier').value;
  const studioWin = window.open('about:blank', 'merqonn_fotostudio');
  if (studioWin) {
    try {
      studioWin.document.write('<body style="background:#121214;color:#f5f5f7;font-family:sans-serif;padding:30px;"><h2>📸 Starte MerQonn Fotostudio (Port 5000)…</h2><p>Angehakte Angebote werden übergeben, einen Moment bitte.</p></body>');
    } catch (e) {}
  }
  document.getElementById('offerStatus').textContent = 'Übergebe angehakte Angebote & öffne Fotostudio (Port 5000)…';
  try {
    const r = await fetch('/api/offers/send_to_fotostudio', {
      method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ supplier: sup })
    });
    const d = await r.json();
    if (d.success) {
      document.getElementById('offerStatus').textContent =
        `✓ ${d.handed_over} angehakte(s) Angebot(e) im Fotostudio bereit (Warteschlange gesamt: ${d.total}) · Fotostudio: ${d.studio_status || 'bereit'}.`;
      const targetUrl = window.location.protocol + '//' + window.location.hostname + ':5000/';
      if (d.studio_running && studioWin) {
        studioWin.location.href = targetUrl;
        studioWin.focus();
      } else if (studioWin) {
        studioWin.close();
      }
    } else {
      if (studioWin) studioWin.close();
      document.getElementById('offerStatus').textContent =
        '⚠️ ' + (d.error || 'Keine angehakten Angebote mit vorhandener flour-Nr.');
    }
  } catch (e) {
    if (studioWin) studioWin.close();
    document.getElementById('offerStatus').textContent = '⚠️ Verbindungsfehler beim Öffnen des Fotostudios.';
  }
  loadOffers();
}

async function generateTextBatch() {
  const btn = document.getElementById('batchAiBtn');
  btn.disabled = true;
  document.getElementById('offerStatus').textContent = 'Erzeuge KI-Texte & eBay-Kategorien (bis zu 10 Angebote)… bitte kurz warten.';
  try {
    const r = await fetch('/api/offers/generate_text_batch', {
      method: 'POST',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify({ supplier: document.getElementById('globalSupplier').value, limit: 10 }),
    });
    const d = await r.json();
    const errTxt = (d.errors || []).length ? (' | Fehler: ' + d.errors.slice(0, 2).join('; ')) : '';
    document.getElementById('offerStatus').textContent =
      `✓ KI-Texte erzeugt: ${d.done || 0} von ${d.attempted || 0}.${errTxt}`;
    loadOffers();
  } finally {
    btn.disabled = false;
  }
}

async function exportEbayCsv() {
  const sup = document.getElementById('globalSupplier').value;
  const r = await fetch('/api/offers/export_ebay_csv', {
    method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ supplier: sup })
  });
  if (!r.ok) { const e = await r.json().catch(() => ({})); alert(e.error || 'Keine 5× grünen Angebote zum Exportieren.'); return; }
  const cnt = r.headers.get('X-Export-Count') || '?';
  const skipped = r.headers.get('X-Skipped-Live') || '';
  const blob = await r.blob();
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'ebay_angebote_fertig.csv';
  a.click();
  URL.revokeObjectURL(a.href);
  const skipTxt = skipped ? ` (übersprungen, da schon live auf eBay: ${skipped})` : '';
  document.getElementById('offerStatus').textContent = `✓ eBay-CSV mit ${cnt} neuem/n Angebot(en) heruntergeladen!${skipTxt}`;
  loadOffers();
}

async function refreshEbayLive() {
  const btn = document.getElementById('liveCheckBtn');
  if (btn) btn.disabled = true;
  document.getElementById('offerStatus').textContent = '⏳ Prüfe aktive Angebote live bei eBay…';
  try {
    const r = await fetch('/api/ebay/live_refresh', { method: 'POST' });
    const d = await r.json().catch(() => ({}));
    if (!r.ok || !d.success) {
      document.getElementById('offerStatus').textContent = '✗ eBay-Live-Prüfung fehlgeschlagen: ' + (d.error || r.status);
    } else {
      document.getElementById('offerStatus').textContent = `✓ eBay-Live-Status aktualisiert: ${d.live_count} aktive SKU-Angebote gefunden.`;
      loadOffers();
    }
  } finally {
    if (btn) btn.disabled = false;
  }
}

let EDIT_OFFER_OBJ = null;
let EDIT_REQ_ASPECTS = [];
let EDIT_MODE = 'preview';

function parseSpecsMap(raw) {
  const list = [];
  (raw || '').split(';').forEach(part => {
    const idx = part.indexOf('=');
    if (idx > 0) {
      const k = part.slice(0, idx).trim();
      const v = part.slice(idx + 1).trim();
      if (k) list.push([k, v]);
    }
  });
  return list;
}

function getSpecValue(aspectName) {
  const low = (aspectName || '').trim().toLowerCase();
  const pairs = parseSpecsMap(document.getElementById('emMerkmale').value);
  for (const [k, v] of pairs) {
    if (k.toLowerCase() === low || (low === 'marke' && k.toLowerCase() === 'hersteller')) return v;
  }
  if (low === 'marke') return document.getElementById('emMarke').value.trim();
  if (low === 'herstellernummer') return document.getElementById('emMpn').value.trim();
  return '';
}

function setSpecValue(aspectName, val) {
  const cleanVal = (val || '').trim();
  const low = (aspectName || '').trim().toLowerCase();
  const pairs = parseSpecsMap(document.getElementById('emMerkmale').value);
  let found = false;
  const out = [];
  for (const [k, v] of pairs) {
    if (k.toLowerCase() === low || (low === 'marke' && k.toLowerCase() === 'hersteller')) {
      found = true;
      if (cleanVal) out.push([aspectName, cleanVal]);
    } else if (v) {
      out.push([k, v]);
    }
  }
  if (!found && cleanVal) out.push([aspectName, cleanVal]);
  document.getElementById('emMerkmale').value = out.map(([k, v]) => `${k}=${v}`).join('; ');
  if (low === 'marke') document.getElementById('emMarke').value = cleanVal;
  updateReqStatusOnly();
}

function syncMarkeToReq() {
  renderReqInputs();
}

function updateReqStatusOnly() {
  const box = document.getElementById('emReqBox');
  const head = document.getElementById('emReqHead');
  const kat = document.getElementById('emKat').value.trim();
  let missing = 0;
  document.querySelectorAll('#emReqGrid .req-item').forEach(el => {
    const inp = el.querySelector('input');
    const badge = el.querySelector('.req-badge');
    const ok = !!(inp && inp.value.trim());
    el.classList.toggle('missing', !ok);
    if (badge) {
      badge.textContent = ok ? '✓' : '⚠️ Fehlt';
      badge.style.color = ok ? '#4ade80' : '#fbbf24';
    }
    if (!ok) missing++;
  });
  box.classList.toggle('has-missing', missing > 0);
  if (!EDIT_REQ_ASPECTS.length) {
    head.textContent = kat ? `Kat. ${kat}: Keine zusätzlichen Pflichtmerkmale gemeldet` : 'Keine eBay-Kategorie gesetzt';
  } else if (missing > 0) {
    head.textContent = `⚠️ ${missing} Pflichtmerkmal(e) für Kat. ${kat} fehlen – hier direkt eintragen:`;
  } else {
    head.textContent = `✓ Alle ${EDIT_REQ_ASPECTS.length} Pflichtmerkmale für Kat. ${kat} ausgefüllt`;
  }
  if (EDIT_MODE === 'preview') renderPreviewMetaChips();
}

function renderReqInputs() {
  const grid = document.getElementById('emReqGrid');
  if (!EDIT_REQ_ASPECTS.length) {
    grid.innerHTML = '';
    updateReqStatusOnly();
    return;
  }
  grid.innerHTML = EDIT_REQ_ASPECTS.map((name, idx) => {
    const val = getSpecValue(name);
    const ok = !!val;
    const ph = /länge|breite|höhe|maß|größe/i.test(name)
      ? `z.B. 1,5 cm oder Verschiedene Größen`
      : `Wert für ${name} eingeben`;
    return `<div class="req-item ${ok ? '' : 'missing'}">
      <label><span>${esc(name)}</span><span class="req-badge" style="color:${ok ? '#4ade80' : '#fbbf24'};">${ok ? '✓' : '⚠️ Fehlt'}</span></label>
      <input type="text" data-aspect-idx="${idx}" value="${esc(val)}" placeholder="${esc(ph)}" oninput="setSpecValue(EDIT_REQ_ASPECTS[${idx}], this.value)">
    </div>`;
  }).join('');
  updateReqStatusOnly();
}

function renderPreviewMetaChips() {
  const x = EDIT_OFFER_OBJ || {};
  const titel = document.getElementById('emTitel').value.trim() || x.bezeichnung || '(Kein Titel)';
  const kat = document.getElementById('emKat').value.trim() || '—';
  const gpsrKey = document.getElementById('emGpsr').value;
  const gpsrName = (GPSR_PROFILES[gpsrKey] && GPSR_PROFILES[gpsrKey].name) ? GPSR_PROFILES[gpsrKey].name : '⚠️ GPSR fehlt';
  document.getElementById('pvTitle').textContent = titel;
  document.getElementById('pvMeta').textContent = `Kat. ${kat} · GPSR: ${gpsrName} · Artikel #${x.flour_artikel_nr || '—'} · EAN: ${x.ean || '—'}`;
  document.getElementById('pvPrice').textContent = x.offer_vk > 0 ? fmt(x.offer_vk, 2) + ' €' : '—';
  const pairs = parseSpecsMap(document.getElementById('emMerkmale').value);
  const chips = pairs.map(([k, v]) => `<span class="tag ok">${esc(k)}: ${esc(v)}</span>`);
  EDIT_REQ_ASPECTS.forEach(req => {
    if (!getSpecValue(req)) chips.unshift(`<span class="tag bad">⚠️ ${esc(req)} fehlt</span>`);
  });
  document.getElementById('pvSpecs').innerHTML = chips.join('') || '<span class="tag warn">Noch keine Merkmale</span>';
}

async function refreshPreviewFrame() {
  renderPreviewMetaChips();
  const x = EDIT_OFFER_OBJ || {};
  const frame = document.getElementById('emPreviewFrame');
  const r = await fetch('/api/offers/render_preview', {
    method: 'POST', headers: {'Content-Type':'application/json'},
    body: JSON.stringify({
      html: document.getElementById('emHtml').value,
      artikel_nr: (EDIT_OFFER_OBJ && EDIT_OFFER_OBJ.flour_artikel_nr) || '',
    }),
  });
  const d = await r.json();
  const body = (d && d.preview_html) ? d.preview_html : document.getElementById('emHtml').value;
  frame.srcdoc = '<!doctype html><html><head><meta charset="utf-8"><style>body{margin:12px;background:#fff;}</style></head><body>' + body + '</body></html>';
}

async function refreshRequiredAspects() {
  const kat = document.getElementById('emKat').value.trim();
  if (!kat) { document.getElementById('emStatus').textContent = 'Bitte zuerst eine eBay-Kategorie-ID eingeben.'; return; }
  const btn = document.getElementById('emCheckReqBtn');
  btn.disabled = true;
  document.getElementById('emStatus').textContent = `Frage Pflichtmerkmale für Kat. ${kat} bei eBay ab…`;
  try {
    const r = await fetch('/api/offers/render_preview', {
      method: 'POST', headers: {'Content-Type':'application/json'},
      body: JSON.stringify({
        html: document.getElementById('emHtml').value,
        artikel_nr: (EDIT_OFFER_OBJ && EDIT_OFFER_OBJ.flour_artikel_nr) || '',
        ebay_kategorie: kat,
        refresh_aspects: true,
      }),
    });
    const d = await r.json();
    EDIT_REQ_ASPECTS = d.required_aspects || [];
    renderReqInputs();
    document.getElementById('emStatus').textContent = `✓ ${EDIT_REQ_ASPECTS.length} Pflichtmerkmal(e) von eBay geladen.`;
  } finally {
    btn.disabled = false;
  }
}

function setEditMode(mode) {
  EDIT_MODE = (mode === 'preview') ? 'preview' : 'edit';
  const isPv = EDIT_MODE === 'preview';
  document.getElementById('emPreviewPane').style.display = isPv ? 'block' : 'none';
  document.getElementById('emEditPane').style.display = isPv ? 'none' : 'block';
  document.getElementById('emModePreviewBtn').className = isPv ? 'btn btn-blue btn-sm' : 'btn btn-dark btn-sm';
  document.getElementById('emModeEditBtn').className = isPv ? 'btn btn-dark btn-sm' : 'btn btn-blue btn-sm';
  if (isPv) refreshPreviewFrame();
}

async function openEditModal(id, mode) {
  EDIT_OFFER_ID = id;
  let d = null;
  try {
    const resp = await fetch('/api/offers/' + id + '/detail');
    const txt = await resp.text();
    d = JSON.parse(txt);
    if (!resp.ok || !d || !d.success) {
      alert((d && d.error) || ('Detail-Fehler (HTTP ' + resp.status + ')'));
      return;
    }
  } catch (err) {
    alert('Vorschau/Detail konnte nicht geladen werden: ' + err.message);
    return;
  }
  const x = d.offer;
  EDIT_OFFER_OBJ = x;
  EDIT_REQ_ASPECTS = x.ebay_pflichtmerkmale || [];
  document.getElementById('emTitle').textContent = `#${x.flour_artikel_nr} · ${x.bezeichnung}`;
  document.getElementById('emMarke').value = x.hersteller || '';
  document.getElementById('emMpn').value = x.herstellernummer || '';
  const sel = document.getElementById('emGpsr');
  sel.innerHTML = '<option value="">— bitte wählen —</option>' +
    Object.entries(GPSR_PROFILES).map(([k, p]) => `<option value="${esc(k)}">${esc(p.label || p.name || k)}</option>`).join('');
  sel.value = x.gpsr_key || '';
  document.getElementById('emTitel').value = x.titel || '';
  document.getElementById('emTitleLen').textContent = (x.titel || '').length;
  document.getElementById('emKat').value = x.ebay_kategorie || '';
  document.getElementById('emKatPath').textContent = x.ebay_kategorie_pfad || '';
  document.getElementById('emMerkmale').value = x.ebay_merkmale || '';
  document.getElementById('emHtml').value = x.html || '';
  document.getElementById('emStatus').textContent = '';
  const imgs = d.pic_urls || [];
  document.getElementById('pvImgs').innerHTML = imgs.map(u => `<img src="${esc(u)}" alt="Produktbild">`).join('') || '<span class="tag warn">Keine Bilder</span>';
  renderReqInputs();
  document.getElementById('editModalBg').style.display = 'flex';
  setEditMode(mode || 'edit');
}

function closeEditModal() {
  EDIT_OFFER_ID = null;
  EDIT_OFFER_OBJ = null;
  document.getElementById('editModalBg').style.display = 'none';
}

async function generateSingleText() {
  if (!EDIT_OFFER_ID) return;
  const btn = document.getElementById('emAiBtn');
  btn.disabled = true;
  document.getElementById('emStatus').textContent = 'KI erstellt Titel, Kategorie, Merkmale & HTML…';
  try {
    const r = await fetch('/api/offers/generate_text_batch', {
      method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ offer_id: EDIT_OFFER_ID })
    });
    const d = await r.json();
    if (d.done > 0) {
      await openEditModal(EDIT_OFFER_ID, EDIT_MODE);
      document.getElementById('emStatus').textContent = '✓ KI-Vorschlag erstellt & in meta.json gespeichert.';
      loadOffers();
    } else {
      document.getElementById('emStatus').textContent = '⚠️ ' + ((d.errors || [])[0] || 'Fehler bei KI-Text');
    }
  } finally {
    btn.disabled = false;
  }
}

async function saveEditModal() {
  if (!EDIT_OFFER_ID) return;
  const r = await fetch('/api/offers/' + EDIT_OFFER_ID + '/meta', {
    method: 'POST',
    headers: {'Content-Type':'application/json'},
    body: JSON.stringify({
      marke: document.getElementById('emMarke').value.trim(),
      herstellernummer: document.getElementById('emMpn').value.trim(),
      gpsr_key: document.getElementById('emGpsr').value.trim(),
      titel: document.getElementById('emTitel').value.trim(),
      ebay_kategorie: document.getElementById('emKat').value.trim(),
      ebay_merkmale: document.getElementById('emMerkmale').value.trim(),
      ebay_pflichtmerkmale: EDIT_REQ_ASPECTS,
      html: document.getElementById('emHtml').value.trim(),
    }),
  });
  const d = await r.json();
  if (d.success) {
    document.getElementById('emStatus').textContent = '✓ Gespeichert.';
    loadOffers();
    setTimeout(closeEditModal, 450);
  }
}

let gpsrRevision = 0;
function resetResearch() {
  gpsrRevision++;
  document.getElementById('gpResearch').replaceChildren();
  document.getElementById('gpSearch').disabled = false;
}

async function researchGpsr() {
  const field = id => document.getElementById('gp' + id);
  const revision = ++gpsrRevision;
  const panel = field('Research');
  const snapshot = () => JSON.stringify([...document.querySelectorAll('#gpsrModalBg input')].map(i => i.value));
  const before = snapshot();
  const supplier = field('SupNrs').value.trim();
  const brand = field('Name').value.trim() || field('Brands').value.split(',')[0].trim();
  panel.textContent = 'Hersteller wird gesucht …';
  field('Search').disabled = true;
  try {
    const response = await fetch('/api/gpsr/search', {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({supplier,brand})
    });
    const data = await response.json();
    if (revision !== gpsrRevision) return;
    if (!response.ok) { panel.textContent = data.error; return; }
    if (snapshot() !== before) { panel.textContent = 'Eingaben geändert. Bitte erneut suchen.'; return; }
    const ids = {Name:'name',Addr1:'address1',Plz:'postal_code',City:'city',Country:'country',
                 Email:'email',Phone:'phone',Url:'contact_url'};
    const fresh = !field('Select').value && !field('Addr1').value && !field('Email').value;
    const conflicts = Object.entries(ids).some(([id,key]) => field(id).value &&
      field(id).value !== (data.fields[key] || '') && !(fresh && (id==='Name' || id==='Country')));
    const apply = () => {
      for (const [id,key] of Object.entries(ids)) field(id).value = data.fields[key] || '';
      if (!field('Brands').value) field('Brands').value = data.brand;
      if (!field('Key').value || field('Key').value === 'lief_' + supplier) {
        const key = data.brand.toLowerCase().replace(/[^a-z0-9]+/g,'_');
        if (!GPSR_PROFILES[key]) field('Key').value = key;
      }
    };
    panel.textContent = conflicts ? 'Vorschlag: ' + Object.values(data.fields).filter(Boolean).join(' · ')
                                  : 'Vorschlag eingefügt. Vor dem Speichern Hersteller und Anschrift prüfen.';
    if (!conflicts) apply();
    else {
      const button = document.createElement('button');
      button.className = 'btn btn-dark btn-sm';
      button.textContent = 'Kontaktdaten ersetzen';
      button.onclick = () => { apply(); button.remove(); };
      panel.append(' ', button);
    }
    data.sources.forEach((url,i) => {
      const link = document.createElement('a');
      link.href = url;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      link.style.color = '#64d2ff';
      link.textContent = 'Quelle ' + (i+1);
      panel.append(' ', link);
    });
  } catch {
    if (revision === gpsrRevision) panel.textContent = 'Recherche fehlgeschlagen. Bitte erneut versuchen.';
  } finally {
    if (revision === gpsrRevision) field('Search').disabled = false;
  }
}

function openGpsrModal() {
  const sel = document.getElementById('gpSelect');
  sel.innerHTML = '<option value="">— Neues Profil anlegen —</option>' +
    Object.entries(GPSR_PROFILES).map(([k, p]) =>
      `<option value="${esc(k)}">${esc(p.label || p.name || k)} [${esc((p.supplier_nrs || []).join(', '))}]</option>`
    ).join('');
  document.getElementById('gpStatus').textContent = '';

  const curSup = document.getElementById('globalSupplier').value;
  const matchedKey = curSup
    ? Object.keys(GPSR_PROFILES).find(k => (GPSR_PROFILES[k].supplier_nrs || []).includes(curSup))
    : '';
  if (matchedKey) {
    sel.value = matchedKey;
    selectGpsrProfile(matchedKey);
  } else {
    sel.value = '';
    newGpsrProfile();
  }
  document.getElementById('gpsrModalBg').style.display = 'flex';
}

function closeGpsrModal() {
  resetResearch();
  document.getElementById('gpsrModalBg').style.display = 'none';
}

function selectGpsrProfile(key) {
  resetResearch();
  if (!key || !GPSR_PROFILES[key]) { newGpsrProfile(); return; }
  const p = GPSR_PROFILES[key];
  document.getElementById('gpKey').value = key;
  document.getElementById('gpSupNrs').value = (p.supplier_nrs || []).join(', ');
  document.getElementById('gpName').value = p.name || '';
  document.getElementById('gpBrands').value = (p.match_brands || []).join(', ');
  document.getElementById('gpAddr1').value = p.address1 || '';
  document.getElementById('gpAddr2').value = p.address2 || '';
  document.getElementById('gpPlz').value = p.postal_code || '';
  document.getElementById('gpCity').value = p.city || '';
  document.getElementById('gpCountry').value = p.country || 'DE';
  document.getElementById('gpEmail').value = p.email || '';
  document.getElementById('gpPhone').value = p.phone || '';
  document.getElementById('gpUrl').value = p.contact_url || '';
}

function newGpsrProfile() {
  resetResearch();
  const curSup = document.getElementById('globalSupplier').value || '';
  const sel = document.getElementById('globalSupplier');
  const rawTxt = curSup ? (sel.options[sel.selectedIndex]?.text || '') : '';
  const m = rawTxt.match(/\(([^)]+)\)/);
  const guessBrand = (m && !/^\d+$/.test(m[1])) ? m[1] : '';
  const guessKey = (guessBrand || ('lief_' + curSup)).toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '');
  document.getElementById('gpSelect').value = '';
  document.getElementById('gpKey').value = curSup ? guessKey : '';
  document.getElementById('gpSupNrs').value = curSup;
  document.getElementById('gpName').value = guessBrand;
  document.getElementById('gpBrands').value = guessBrand.toLowerCase();
  document.getElementById('gpAddr1').value = '';
  document.getElementById('gpAddr2').value = '';
  document.getElementById('gpPlz').value = '';
  document.getElementById('gpCity').value = '';
  document.getElementById('gpCountry').value = 'DE';
  document.getElementById('gpEmail').value = '';
  document.getElementById('gpPhone').value = '';
  document.getElementById('gpUrl').value = '';
}

async function saveGpsrProfile() {
  const payload = {
    key: document.getElementById('gpKey').value.trim(),
    supplier_nrs: document.getElementById('gpSupNrs').value.trim(),
    name: document.getElementById('gpName').value.trim(),
    match_brands: document.getElementById('gpBrands').value.trim(),
    address1: document.getElementById('gpAddr1').value.trim(),
    address2: document.getElementById('gpAddr2').value.trim(),
    postal_code: document.getElementById('gpPlz').value.trim(),
    city: document.getElementById('gpCity').value.trim(),
    country: document.getElementById('gpCountry').value.trim() || 'DE',
    email: document.getElementById('gpEmail').value.trim(),
    phone: document.getElementById('gpPhone').value.trim(),
    contact_url: document.getElementById('gpUrl').value.trim(),
  };
  const r = await fetch('/api/gpsr/save', {
    method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(payload)
  });
  const d = await r.json();
  if (d.success) {
    document.getElementById('gpStatus').textContent = '✓ Gespeichert in shared/config/gpsr_hersteller.json!';
    await loadBootstrap();
    await loadOffers();
    setTimeout(closeGpsrModal, 500);
  } else {
    document.getElementById('gpStatus').textContent = '⚠️ ' + (d.error || 'Fehler beim Speichern.');
  }
}

</script>
<script src="/static/inventory.js?v=library1"></script>
<script>
(async function init() {
  await loadBootstrap();
  loadInventory();
  await loadCatalog();
  await loadOffers();
})();
</script>
</body>
</html>
"""


@app.route("/")
def index():
    sync_flour_csv(force=False)
    return render_template_string(HTML)


@app.get("/artikelauswahl")
def article_selection():
    from selection import CHARGE15, evaluate, euro
    with _db() as conn:
        placeholders = ",".join("?" for _ in CHARGE15)
        articles = {r["artikel_nr"]: r for r in conn.execute(
            f"SELECT artikel_nr, bezeichnung, ean, ek_net, flour_vk FROM articles WHERE artikel_nr IN ({placeholders})",
            tuple(CHARGE15))}
    from shortlist import market_matches
    path = SHARED_DIR / "catalogs" / "Charge-15" / "market.json"
    report = json.loads(path.read_text()) if path.exists() else None
    market = market_matches(report["results"]) if report else None
    try:
        groups = evaluate(articles, request.args, market=market)
    except ValueError as exc:
        return str(exc), 400
    return render_template("selection.html", groups=groups, euro=euro, report=report)


@app.get("/preiswatch")
def price_report():
    path = SHARED_DIR / "catalogs" / "Preiswatch" / "index.html"
    warning = ""
    try:
        subprocess.run([BASE_DIR.parent / "fotostudio/venv/bin/python", BASE_DIR / "preiswatch_sync.py"],
                       check=True, timeout=15, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        warning = "<p>1&amp;1-Abruf fehlgeschlagen. Letzte lokale Kopie, bitte Zeitstempel prüfen.</p>"
    if not path.is_file():
        return "Noch kein Preisvergleich verfügbar.", 503
    body = path.read_text(encoding="utf-8").replace("</h1>", "</h1>" + warning, 1)
    return Response(body, headers={"Cache-Control": "no-store",
                                   "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"})


@app.get("/api/inventory")
def api_inventory():
    init_db()
    with _db() as conn:
        articles = [dict(r) for r in conn.execute(
            "SELECT artikel_nr,bezeichnung,bundle_menge,bundle_ref,is_bundle,ek_net,lieferant_nr,ean FROM articles")]
        cfg = _get_settings(conn)
        sets = {r["item_id"]: json.loads(r["parts"]) for r in conn.execute("SELECT * FROM inventory_sets")}
        shipping = {r["item_id"]: json.loads(r["methods"]) for r in conn.execute("SELECT * FROM inventory_shipping")}
    try:
        active = inventory.read_active(shipping)
    except Exception:
        return jsonify(error="eBay-Bestand konnte nicht abgerufen werden."), 502
    for item in active:
        spec = CHARGE10B.get(item['item_id']) or CHARGE10A.get(item['item_id']) or CHARGE09.get(item['item_id']) or CHARGE08.get(item['item_id']) or CHARGE07.get(item['item_id']) or CHARGE06.get(item['item_id']) or CHARGE05.get(item['item_id']) or PICA_SETS.get(item['item_id'])
        if spec and spec['parts'] == sets.get(item['item_id']):
            item['material'] = spec['material']
            if 'pack_minutes' in spec:
                item['pack_minutes'] = spec['pack_minutes']
    rows = inventory.compare(active, articles, cfg, sets)
    for row in rows:
        row.update(inventory.assess(row, cfg, shipping.get(row['item_id'])))
        row['gallery'] = product_gallery.planner_gallery(row)
    return jsonify(rows=rows, blockpreis=blockpreis.status())


@app.route("/api/inventory/shipping/<item_id>", methods=["PUT", "DELETE"])
def inventory_shipping(item_id):
    if not re.fullmatch(r"[0-9]{9,15}", item_id):
        return jsonify(error="Ungültige eBay-Nummer."), 400
    with _db() as conn:
        if request.method == 'DELETE':
            conn.execute("DELETE FROM inventory_shipping WHERE item_id=?", (item_id,))
        else:
            methods = request.get_json(silent=True)
            if not isinstance(methods, list) or any(m not in inventory.METHODS for m in methods):
                return jsonify(error="Versandart prüfen."), 400
            conn.execute("INSERT OR REPLACE INTO inventory_shipping VALUES (?,?)", (item_id,json.dumps(methods)))
    return jsonify(success=True)


@app.get("/api/inventory/components")
def component_search():
    q = request.args.get("q", "").strip().lower()
    if not q:
        return jsonify(items=[])
    with _db() as conn:
        rows = conn.execute("""SELECT artikel_nr, bezeichnung, ek_net FROM articles
            WHERE is_bundle=0 AND lieferant_nr!='70029' AND ek_net>0
            AND (instr(artikel_nr, ?) OR instr(lower(bezeichnung), ?))
            ORDER BY artikel_nr=? DESC, artikel_nr LIMIT 30""", (q, q, q))
        return jsonify(items=[dict(r) for r in rows])


@app.route("/api/inventory/sets/<item_id>", methods=["PUT", "DELETE"])
def inventory_set(item_id):
    if not re.fullmatch(r"[0-9]{9,15}", item_id):
        return jsonify(error="Ungültige eBay-Nummer."), 400
    with _db() as conn:
        if request.method == "DELETE":
            conn.execute("DELETE FROM inventory_shipping WHERE item_id=?", (item_id,))
            conn.execute("DELETE FROM inventory_sets WHERE item_id=?", (item_id,))
            return jsonify(success=True)
        parts = request.get_json(silent=True)
        if not isinstance(parts, dict) or not 2 <= len(parts) <= 100:
            return jsonify(error="Mindestens zwei verschiedene Basisartikel wählen."), 400
        for nr, qty in parts.items():
            if type(qty) is not int or not 1 <= qty <= 9999:
                return jsonify(error="Mengen müssen ganze Zahlen von 1 bis 9999 sein."), 400
            if not conn.execute("""SELECT 1 FROM articles WHERE artikel_nr=? AND is_bundle=0
                                  AND ek_net>0 AND lieferant_nr!='70029'""", (nr,)).fetchone():
                return jsonify(error=f"Basisartikel oder EK für {nr} fehlt."), 400
        conn.execute("DELETE FROM inventory_shipping WHERE item_id=?", (item_id,))
        conn.execute("INSERT OR REPLACE INTO inventory_sets VALUES (?, ?)", (item_id,json.dumps(parts)))
    return jsonify(success=True)


@app.get("/api/inventory/search")
def api_inventory_search():
    q = request.args.get('q', '').strip()
    postal = request.args.get('zip', '')
    if not 2 <= len(q) <= 100 or not re.fullmatch('[0-9]{5}', postal):
        return jsonify(error="Suchbegriff und fünfstellige PLZ prüfen."), 400
    target = request.args.get('target','1')
    ean = request.args.get('ean','').strip()
    if not re.fullmatch('[1-9][0-9]{0,3}',target) or (ean and not re.fullmatch('[0-9]{8,14}',ean)):
        return jsonify(error="Zielmenge oder Einzel-EAN prüfen."), 400
    try:
        return jsonify(rows=inventory.search(q, postal, int(target), ean))
    except Exception:
        return jsonify(error="eBay-Suche fehlgeschlagen. Bitte später erneut versuchen."), 502


@app.route("/api/bootstrap")
def api_bootstrap():
    sync_flour_csv(force=False)
    with _db() as conn:
        cfg = _get_settings(conn)
        sup_rows = conn.execute(
            "SELECT lieferant_nr, COUNT(*) AS cnt FROM articles WHERE lieferant_nr != '' GROUP BY lieferant_nr ORDER BY cnt DESC"
        ).fetchall()
    suppliers = [
        {"nr": r["lieferant_nr"], "label": SUPPLIER_LABELS.get(r["lieferant_nr"], r["lieferant_nr"]), "cnt": r["cnt"]}
        for r in sup_rows
    ]
    return jsonify({
        "success": True,
        "settings": cfg,
        "suppliers": suppliers,
        "flour": _flour_csv_stats(),
        "gpsr_profiles": _load_gpsr_profiles(),
        "ebay_cfg": _load_ebay_cfg(),
    })


@app.route("/api/sync", methods=["POST"])
def api_sync():
    res = sync_flour_csv(force=True)
    return jsonify({"success": True, **res})


@app.route("/api/flour/upload", methods=["POST"])
def api_flour_upload():
    f = request.files.get("csv")
    if not f:
        return jsonify({"success": False, "error": "Keine CSV-Datei empfangen."}), 400
    raw_bytes = f.read()
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw_bytes.decode("cp1252", errors="replace")

    reader = csv.DictReader(io.StringIO(text), delimiter=";")
    if "Artikel-Nr" not in (reader.fieldnames or []):
        return jsonify({"success": False, "error": "Ungültige flour-CSV (Spalte 'Artikel-Nr' fehlt oder falsches Trennzeichen ';')."}), 400
    if not any((r.get("Artikel-Nr") or "").strip() for r in reader):
        return jsonify({"success": False, "error": "Die CSV-Datei enthält keine Datenzeilen."}), 400

    previous = {}
    if FLOUR_CSV.is_file():
        with FLOUR_CSV.open(encoding="utf-8-sig", errors="replace") as old:
            previous = {r["Artikel-Nr"].strip(): r for r in csv.DictReader(old, delimiter=";")
                        if (r.get("Artikel-Nr") or "").strip()}
        backup_dir = SHARED_DIR / "csv_backups"
        backup_dir.mkdir(exist_ok=True)
        (backup_dir / f"flour_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv").write_bytes(FLOUR_CSV.read_bytes())

    tmp_path = FLOUR_CSV.with_suffix(".csv.tmp")
    tmp_path.write_text(text, encoding="utf-8")
    tmp_path.replace(FLOUR_CSV)

    sync_flour_csv(force=True, upload=(f.filename, previous))
    return jsonify({"success": True, **_flour_csv_stats()})


@app.route("/api/gpsr/search", methods=["POST"])
def api_gpsr_search():
    data = request.get_json(silent=True) or {}
    supplier = str(data.get("supplier") or "").strip()
    brand = str(data.get("brand") or "").strip()
    if supplier:
        with _db() as conn:
            brands = [r[0] for r in conn.execute(
                "SELECT DISTINCT trim(hersteller) COLLATE NOCASE FROM articles "
                "WHERE lieferant_nr=? AND trim(hersteller)<>''", (supplier,))]
        if len(brands) > 1:
            return jsonify(error="Mehrere Marken gefunden. Lieferanten-Nr. für ein Markenprofil leeren und eine Marke angeben."), 400
        if not brand and brands:
            brand = brands[0]
    if not brand or len(brand) > 120:
        return jsonify(error="Bitte Marke oder offiziellen Firmennamen eintragen."), 400
    try:
        fields, sources = gpsr_search.lookup(brand, _load_ai_cfg())
    except (OSError, KeyError, IndexError, TypeError, AttributeError, json.JSONDecodeError):
        return jsonify(error="Websuche fehlgeschlagen. Bitte Gemini-Zugang und Modell prüfen."), 502
    except ValueError as exc:
        return jsonify(error=str(exc)), 422
    return jsonify(fields=fields, sources=sources, brand=brand)


@app.route("/api/gpsr/save", methods=["POST"])
def api_gpsr_save():
    b = request.get_json(silent=True) or {}
    name = str(b.get("name") or "").strip()
    addr1 = str(b.get("address1") or "").strip()
    plz = str(b.get("postal_code") or "").strip()
    city = str(b.get("city") or "").strip()
    if not name or not addr1 or not plz or not city:
        return jsonify({"success": False, "error": "Bitte mindestens Firmenname, Straße, PLZ und Ort ausfüllen."}), 400
    raw_key = str(b.get("key") or name).strip().lower()
    key = re.sub(r"[^a-z0-9_-]+", "_", raw_key).strip("_") or "hersteller"
    profiles = _load_gpsr_profiles()
    profiles[key] = {
        "label": name,
        "supplier_nrs": [s.strip() for s in str(b.get("supplier_nrs") or "").split(",") if s.strip()],
        "match_brands": [s.strip().lower() for s in str(b.get("match_brands") or "").split(",") if s.strip()],
        "name": name,
        "address1": addr1,
        "address2": str(b.get("address2") or "").strip(),
        "postal_code": plz,
        "city": city,
        "country": (str(b.get("country") or "DE").strip().upper() or "DE"),
        "phone": str(b.get("phone") or "").strip(),
        "email": str(b.get("email") or "").strip(),
        "contact_url": str(b.get("contact_url") or "").strip(),
        "responsible_person": {},
    }
    GPSR_CFG_PATH.parent.mkdir(parents=True, exist_ok=True)
    GPSR_CFG_PATH.write_text(json.dumps(profiles, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return jsonify({"success": True, "key": key, "profiles": profiles})


@app.route("/api/settings", methods=["POST"])
def api_settings():
    b = request.get_json(silent=True) or {}
    with _db() as conn:
        for k in DEFAULT_SETTINGS:
            if k in b:
                _set_setting(conn, k, _to_float(str(b[k]), DEFAULT_SETTINGS[k]))
        conn.commit()
    return jsonify({"success": True})


def _catalog_where(f):
    clauses = ["a.is_bundle = 0"]
    params = []
    if (f.get("supplier") or "").strip():
        clauses.append("a.lieferant_nr = ?")
        params.append(f["supplier"].strip())
    if (f.get("img") or "") == "clean":
        clauses.append("a.has_clean_img = 1")
    elif (f.get("img") or "") == "missing":
        clauses.append("a.has_clean_img = 0")
    if (f.get("ean") or "") == "yes":
        clauses.append("a.has_ean = 1")
    elif (f.get("ean") or "") == "no":
        clauses.append("a.has_ean = 0")
    if (f.get("planned") or "") == "unplanned":
        clauses.append("NOT EXISTS (SELECT 1 FROM online_offers o WHERE o.base_artikel_nr = a.artikel_nr)")
    elif (f.get("planned") or "") == "planned":
        clauses.append("EXISTS (SELECT 1 FROM online_offers o WHERE o.base_artikel_nr = a.artikel_nr)")
    if (f.get("ek_min") or "").strip():
        clauses.append("a.ek_net >= ?")
        params.append(_to_float(f["ek_min"], 0.0))
    if (f.get("ek_max") or "").strip():
        clauses.append("a.ek_net <= ?")
        params.append(_to_float(f["ek_max"], 999999.0))
    q = (f.get("q") or "").strip()
    if q:
        like = f"%{q}%"
        clauses.append("(a.artikel_nr LIKE ? OR a.bezeichnung LIKE ? OR a.ean LIKE ? OR a.hersteller LIKE ? OR a.herstellernummer LIKE ?)")
        params.extend([like, like, like, like, like])
    return "WHERE " + " AND ".join(clauses), params


def _catalog_order(sort_key):
    return {
        "ek_desc": "a.ek_net DESC, a.artikel_nr ASC",
        "ek_asc": "CASE WHEN a.ek_net > 0 THEN 0 ELSE 1 END ASC, a.ek_net ASC, a.artikel_nr ASC",
        "nr_asc": "a.artikel_nr ASC",
    }.get(str(sort_key or "ek_desc"), "a.ek_net DESC, a.artikel_nr ASC")


@app.route("/api/catalog")
def api_catalog():
    sync_flour_csv(force=False)
    f = request.args.to_dict()
    page = max(1, int(_to_float(f.get("page"), 1)))
    per_page = max(10, min(200, int(_to_float(f.get("per_page"), 80))))
    offset = (page - 1) * per_page

    where_sql, params = _catalog_where(f)
    order_sql = _catalog_order(f.get("sort"))

    with _db() as conn:
        cfg = _get_settings(conn)
        total = conn.execute(f"SELECT COUNT(*) AS c FROM articles a {where_sql}", params).fetchone()["c"]
        rows = conn.execute(
            f"""
            SELECT a.*,
                   (SELECT COUNT(*) FROM online_offers o WHERE o.base_artikel_nr = a.artikel_nr) AS offer_count
            FROM articles a
            {where_sql}
            ORDER BY {order_sql}
            LIMIT ? OFFSET ?
            """,
            params + [per_page, offset],
        ).fetchall()

    out = []
    for r in rows:
        d = dict(r)
        d["floor_1x"] = _calc_floor_vk(float(d["ek_net"] or 0.0), 1, cfg)
        out.append(d)
    return jsonify({"success": True, "total": total, "articles": out})


@app.route("/api/offers/create", methods=["POST"])
def api_offers_create():
    b = request.get_json(silent=True) or {}
    base_nr = _clean_id(b.get("base_artikel_nr"))
    qty = max(1, int(_to_float(b.get("offer_qty"), 1)))
    vk = _to_float(b.get("offer_vk"), 0.0)
    konk = _to_float(b.get("konk_unit"), 0.0)
    if not base_nr:
        return jsonify({"success": False, "error": "Basis-Artikelnummer fehlt."}), 400

    now = datetime.now().strftime("%d.%m.%Y %H:%M")
    with _db() as conn:
        art = conn.execute("SELECT * FROM articles WHERE artikel_nr = ?", (base_nr,)).fetchone()
        if not art:
            return jsonify({"success": False, "error": "Artikel nicht gefunden."}), 404
        cfg = _get_settings(conn)
        if vk <= 0:
            vk = _calc_floor_vk(float(art["ek_net"] or 0.0), qty, cfg)
        flour_nr = base_nr if qty == 1 else ""
        conn.execute(
            """
            INSERT INTO online_offers (base_artikel_nr, flour_artikel_nr, offer_qty, offer_vk, konk_unit, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(base_artikel_nr, offer_qty) DO UPDATE SET
                offer_vk = excluded.offer_vk, notes = CASE WHEN online_offers.notes = 'Aus flour übernommen' THEN '' ELSE online_offers.notes END,
                konk_unit = CASE WHEN excluded.konk_unit > 0 THEN excluded.konk_unit ELSE online_offers.konk_unit END,
                updated_at = excluded.updated_at
            """,
            (base_nr, flour_nr, qty, vk, konk, now, now),
        )
        _sync_offers_with_flour(conn)
        conn.commit()
    return jsonify({"success": True})


@app.route("/api/offers/create_mass", methods=["POST"])
def api_offers_create_mass():
    b = request.get_json(silent=True) or {}
    f = b.get("filters") or {}
    limit = max(1, min(200, int(_to_float(b.get("limit"), 20))))
    qty = max(1, min(100, int(_to_float(b.get("offer_qty"), 1))))
    where_sql, params = _catalog_where(f)
    order_sql = _catalog_order(f.get("sort"))
    now = datetime.now().strftime("%d.%m.%Y %H:%M")

    with _db() as conn:
        cfg = _get_settings(conn)
        rows = conn.execute(
            f"SELECT artikel_nr, ek_net FROM articles a {where_sql} AND a.has_ek = 1 ORDER BY {order_sql} LIMIT ?",
            params + [limit],
        ).fetchall()
        created = 0
        for r in rows:
            vk = _calc_floor_vk(float(r["ek_net"] or 0.0), qty, cfg)
            if vk <= 0:
                continue
            flour_nr = r["artikel_nr"] if qty == 1 else ""
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO online_offers
                    (base_artikel_nr, flour_artikel_nr, offer_qty, offer_vk, konk_unit, created_at, updated_at)
                VALUES (?, ?, ?, ?, 0.0, ?, ?)
                """,
                (r["artikel_nr"], flour_nr, qty, vk, now, now),
            )
            if cur.rowcount > 0:
                created += 1
        _sync_offers_with_flour(conn)
        conn.commit()

    return jsonify({"success": created > 0, "created": created, "error": "Keine neuen Angebote im Filter angelegt." if created == 0 else ""})


@app.route("/api/offers")
def api_offers():
    sync_flour_csv(force=False)
    sup = (request.args.get("supplier") or "").strip()
    ampel = (request.args.get("ampel") or "").strip()
    q = (request.args.get("q") or "").strip()
    with _db() as conn:
        offers, summary = _load_evaluated_offers(conn, supplier=sup, ampel_filter=ampel, q=q)
        for offer in offers:
            if offer["selected"]:
                item = market_item(conn, offer["id"])
                if item:
                    offer["research"] = saved_market(conn, offer["id"], research.product(item, FLOUR_CSV))
    return jsonify({"success": True, "summary": summary, "offers": offers})


@app.route("/api/offers/select_bulk", methods=["POST"])
def api_offers_select_bulk():
    b = request.get_json(silent=True) or {}
    ids = [int(x) for x in (b.get("ids") or []) if str(x).isdigit()]
    sel = 1 if bool(b.get("selected")) else 0
    if not ids:
        return jsonify({"success": False, "error": "Keine Angebots-IDs übergeben."}), 400
    now = datetime.now().strftime("%d.%m.%Y %H:%M")
    placeholders = ",".join("?" for _ in ids)
    with _db() as conn:
        conn.execute(
            f"UPDATE online_offers SET selected = ?, updated_at = ? WHERE id IN ({placeholders})",
            [sel, now, *ids],
        )
        conn.commit()
    return jsonify({"success": True, "updated": len(ids)})


@app.route("/api/offers/<int:offer_id>", methods=["POST", "DELETE"])
def api_offer_update(offer_id):
    with _db() as conn:
        if request.method == "DELETE":
            conn.execute("DELETE FROM online_offers WHERE id = ?", (offer_id,))
            conn.commit()
            return jsonify({"success": True})

        b = request.get_json(silent=True) or {}
        row = conn.execute("SELECT * FROM online_offers WHERE id = ?", (offer_id,)).fetchone()
        if not row:
            return jsonify({"success": False, "error": "Angebot nicht gefunden."}), 404

        qty = max(1, int(_to_float(b.get("offer_qty"), row["offer_qty"])))
        vk = _to_float(str(b.get("offer_vk")), row["offer_vk"])
        konk = _to_float(str(b.get("konk_unit")), row["konk_unit"])
        if "market_total" in b:
            market = _to_float(str(b["market_total"]), -1)
            if not math.isfinite(market) or market < 0:
                return jsonify(error="Gesamtpreis prüfen."),400
            konk = market / qty
        if not math.isfinite(vk) or vk < 0 or not math.isfinite(konk) or konk < 0:
            return jsonify(error="Preis prüfen."),400
        if qty != row["offer_qty"]:
            konk = vk = 0.0
        if (qty,vk,konk) != (row["offer_qty"],row["offer_vk"],row["konk_unit"]):
            conn.execute("UPDATE online_offers SET price_release='' WHERE id=?", (offer_id,))
        if "offer_vk" in b:
            conn.execute("UPDATE online_offers SET notes='' WHERE id=? AND notes='Aus flour übernommen'", (offer_id,))
        cur_sel = int(row["selected"]) if "selected" in row.keys() else 1
        sel = (1 if bool(b["selected"]) else 0) if "selected" in b else cur_sel
        now = datetime.now().strftime("%d.%m.%Y %H:%M")

        conn.execute(
            "UPDATE online_offers SET offer_qty = ?, offer_vk = ?, konk_unit = ?, selected = ?, updated_at = ? WHERE id = ?",
            (qty, vk, konk, sel, now, offer_id),
        )
        _sync_offers_with_flour(conn)
        updated = conn.execute("SELECT flour_artikel_nr FROM online_offers WHERE id = ?", (offer_id,)).fetchone()
        conn.commit()

    if "offer_vk" in b and updated and updated["flour_artikel_nr"] and vk > 0:
        _save_meta(updated["flour_artikel_nr"], {"vk_brutto": _fmt_de(vk, 2)})
    return jsonify({"success": True})


@app.route("/api/offers/<int:offer_id>/detail")
def api_offer_detail(offer_id):
    with _db() as conn:
        offers, _ = _load_evaluated_offers(conn)
    match = next((x for x in offers if x["id"] == offer_id), None)
    if not match:
        return jsonify({"success": False, "error": "Angebot nicht gefunden."}), 404
    if match["flour_artikel_nr"] and match["ebay_kategorie"] and not match.get("ebay_pflichtmerkmale"):
        req = _fetch_required_aspects_live(match["ebay_kategorie"])
        if req:
            _save_meta(match["flour_artikel_nr"], {"ebay_pflichtmerkmale": req})
            match["ebay_pflichtmerkmale"] = req
            match["missing_aspects"] = _missing_required_aspects(
                req, match["ebay_merkmale"], match["hersteller"], match["herstellernummer"]
            )
    cfg = _load_ebay_cfg()
    media_base = (cfg.get("media_base_url") or "https://trelawney-group.com/media").rstrip("/")
    pic_urls = (
        [f"{media_base}/{match['flour_artikel_nr']}/{fn}" for fn in match["studio_imgs"]]
        if match["studio_imgs"]
        else ([match["bild0"]] if match["bild0"] else [])
    )
    return jsonify({"success": True, "offer": match, "pic_urls": pic_urls})


@app.route("/api/offers/render_preview", methods=["POST"])
def api_offer_render_preview():
    b = request.get_json(silent=True) or {}
    body_html = str(b.get("html") or "")
    art_nr = str(b.get("artikel_nr") or "").strip()
    preview_html = _render_ebay_description(body_html, art_nr)
    out = {"success": True, "preview_html": preview_html}
    if b.get("refresh_aspects") and str(b.get("ebay_kategorie") or "").strip():
        req = _fetch_required_aspects_live(b.get("ebay_kategorie"))
        out["required_aspects"] = req
        if art_nr and req:
            _save_meta(art_nr, {"ebay_pflichtmerkmale": req})
    return jsonify(out)


@app.route("/api/offers/<int:offer_id>/meta", methods=["POST"])
def api_offer_save_meta(offer_id):
    with _db() as conn:
        offers, _ = _load_evaluated_offers(conn)
    ev = next((x for x in offers if x["id"] == offer_id), None)
    if not ev or not ev["flour_artikel_nr"]:
        return jsonify({"success": False, "error": "Erst Bundle in flour anlegen (flour-Nr. fehlt)."}), 400
    b = request.get_json(silent=True) or {}
    new_kat = str(b.get("ebay_kategorie") or "").strip()
    req = [str(a).strip() for a in (b.get("ebay_pflichtmerkmale") or []) if str(a).strip()]
    if new_kat and (new_kat != ev["ebay_kategorie"] or not req):
        live_req = _fetch_required_aspects_live(new_kat)
        if live_req:
            req = live_req
    patch = {
        "marke": str(b.get("marke") or "").strip(),
        "herstellernummer": str(b.get("herstellernummer") or "").strip(),
        "gpsr_key": str(b.get("gpsr_key") or "").strip(),
        "titel": str(b.get("titel") or "").strip()[:80],
        "ebay_kategorie": new_kat,
        "ebay_merkmale": str(b.get("ebay_merkmale") or "").strip(),
        "ebay_pflichtmerkmale": req,
        "html": str(b.get("html") or "").strip(),
        "vk_brutto": _fmt_de(ev["offer_vk"], 2) if ev["offer_vk"] > 0 else "",
    }
    _save_meta(ev["flour_artikel_nr"], patch)
    return jsonify({"success": True})


@app.route("/api/offers/export_flour_bundles", methods=["POST"])
def api_export_flour_bundles():
    sup = ((request.get_json(silent=True) or {}).get("supplier") or "").strip()
    with _db() as conn:
        offers, _ = _load_evaluated_offers(conn, supplier=sup, ampel_filter="no_flour")

    if not offers:
        return jsonify({"success": False, "error": "Alle geplanten Bundles dieses Lieferanten haben bereits eine flour-Artikelnummer."}), 400

    # GEMINI.md: Bei Neuanlagen Spalte "Artikel-Nr" komplett weglassen
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", quoting=csv.QUOTE_ALL)
    writer.writerow([
        "Bezeichnung",
        "Hersteller",
        "Herstellernummer",
        "Einkauf Lieferant Nummer 0",
        "Bundle Artikelnummer: 0",
        "Bundle Menge: 0",
        "Bild 0",
    ])
    for x in offers:
        writer.writerow([
            x["bezeichnung"],
            x["hersteller"],
            x["herstellernummer"],
            x["lieferant_nr"],
            x["base_artikel_nr"],
            str(x["offer_qty"]),
            x["bild0"] if x["has_clean_img"] else "",
        ])

    fname = f"flour_bundles_neu_{sup or 'alle'}_{datetime.now().strftime('%Y%m%d_%H%M')}.csv"
    return Response(
        "\ufeff" + out.getvalue(),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"', "X-Export-Count": str(len(offers))},
    )


def _port_open(port, host="127.0.0.1", timeout=0.4):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _ensure_fotostudio_running():
    if _port_open(5000):
        return True, "läuft bereits"
    studio_dir = TRELAWNEY_DIR / "apps" / "fotostudio"
    py_bin = studio_dir / "venv" / "bin" / "python"
    app_py = studio_dir / "app.py"
    if not py_bin.is_file() or not app_py.is_file():
        return False, "Fotostudio-venv nicht gefunden"
    log_dir = TRELAWNEY_DIR / "hub" / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = open(log_dir / "fotostudio.log", "a", encoding="utf-8")
    try:
        subprocess.Popen(
            [str(py_bin), str(app_py)],
            cwd=str(studio_dir),
            stdout=log_file,
            stderr=log_file,
            start_new_session=True,
        )
    finally:
        log_file.close()
    for _ in range(28):
        time.sleep(0.25)
        if _port_open(5000):
            return True, "automatisch gestartet"
    return False, "Start dauert länger – bitte kurz im Hub (Port 8000) prüfen"


@app.post("/api/inventory/studio")
def inventory_studio():
    started, message = _ensure_fotostudio_running()
    return jsonify(success=started, message=message), 200 if started else 503


@app.route("/api/offers/send_to_fotostudio", methods=["POST"])
def api_send_to_fotostudio():
    sup = ((request.get_json(silent=True) or {}).get("supplier") or "").strip()
    with _db() as conn:
        offers, _ = _load_evaluated_offers(conn, supplier=sup)

    targets = [x for x in offers if x["selected"] and x["a1_ok"]]
    if not targets:
        return jsonify({
            "success": False,
            "error": "Bitte mindestens ein Angebot mit vorhandener flour-Nr. anhaken.",
        })

    now = datetime.now().strftime("%d.%m.%Y %H:%M")
    items = []
    for x in targets:
        items.append({
            "artikel_nr": x["flour_artikel_nr"],
            "bezeichnung": x["bezeichnung"],
            "hersteller": x["hersteller"],
            "ean": x["ean"],
            "ek_net": x["ek_net"],
            "ebay_qty": x["offer_qty"],
            "ebay_vk": x["offer_vk"],
            "konk_unit": x["konk_unit"],
            "released_at": now,
        })

    added = len(items)
    q = _load_queue_file()
    sent = {item["artikel_nr"] for item in items}
    q["items"] = items + [item for item in q["items"] if item["artikel_nr"] not in sent]
    _save_queue_file(q)
    studio_ok, studio_status = _ensure_fotostudio_running()
    return jsonify({
        "success": True,
        "added": added,
        "handed_over": len(targets),
        "total": len(q["items"]),
        "studio_running": studio_ok,
        "studio_status": studio_status,
    })


@app.route("/api/offers/generate_text_batch", methods=["POST"])
def api_generate_text_batch():
    b = request.get_json(silent=True) or {}
    offer_id = b.get("offer_id")
    sup = (b.get("supplier") or "").strip()
    limit = max(1, min(20, int(_to_float(b.get("limit"), 10))))

    with _db() as conn:
        if offer_id:
            all_offers, _ = _load_evaluated_offers(conn)
            targets = [x for x in all_offers if x["id"] == int(offer_id) and x["a1_ok"]]
        else:
            missing, _ = _load_evaluated_offers(conn, supplier=sup, ampel_filter="no_text")
            targets = [x for x in missing if x["a1_ok"] and x["selected"]][:limit]

    done = 0
    errors = []
    for ev in targets:
        try:
            res = _generate_copy_ai(ev)
            _save_meta(ev["flour_artikel_nr"], {
                "titel": res["titel"],
                "html": res["html"],
                "ebay_kategorie": res["ebay_kategorie"],
                "ebay_merkmale": res["ebay_merkmale"],
                "vk_brutto": _fmt_de(ev["offer_vk"], 2) if ev["offer_vk"] > 0 else "",
                "marke": ev["hersteller"],
                "herstellernummer": ev["herstellernummer"],
                "gpsr_key": ev["gpsr_key"],
            })
            done += 1
        except Exception as exc:
            errors.append(f"#{ev['flour_artikel_nr']}: {exc}")

    return jsonify({"success": done > 0, "done": done, "attempted": len(targets), "errors": errors})


def _render_ebay_description(body_html, current_art_nr=""):
    if str(TRELAWNEY_DIR / "shared") not in sys.path:
        sys.path.insert(0, str(TRELAWNEY_DIR / "shared"))
    from ebay_carousel_sync import render_description
    return render_description(body_html, current_art_nr)


@app.route("/api/ebay/live_refresh", methods=["POST"])
def api_ebay_live_refresh():
    live_map, err = _get_live_ebay_sku_map(force=True)
    if err:
        return jsonify({"success": False, "error": err}), 502
    return jsonify({"success": True, "live_count": len(live_map), "skus": sorted(live_map.keys())})


@app.route("/api/offers/export_ebay_csv", methods=["POST"])
def api_export_ebay_csv():
    sup = ((request.get_json(silent=True) or {}).get("supplier") or "").strip()
    with _db() as conn:
        all_sup, _ = _load_evaluated_offers(conn, supplier=sup)

    selected_offers = [x for x in all_sup if x["selected"]]
    if not selected_offers:
        return jsonify({"success": False, "error": "Bitte mindestens ein Angebot anhaken."}), 400

    ready = [x for x in selected_offers if x["all_green"]]
    if not ready:
        reasons = []
        if any(not x["a1_ok"] for x in selected_offers):
            reasons.append("flour-Nr. fehlt")
        if any(not x["a2_ok"] for x in selected_offers):
            reasons.append("Marge/VK nicht OK")
        if any(not x["a3_ok"] for x in selected_offers):
            reasons.append("GPSR fehlt")
        if any(not x["a4_ok"] for x in selected_offers):
            reasons.append("Foto/1&1-Upload fehlt")
        if any(not x["a5_ok"] for x in selected_offers):
            reasons.append("KI-Text/Kategorie fehlt")
        return jsonify({
            "success": False,
            "error": f"Keines der {len(selected_offers)} angehakten Angebote ist komplett fertig – noch offen: {', '.join(reasons)}.",
        }), 400

    live_map, live_err = _get_live_ebay_sku_map(force=True)
    if live_err:
        return jsonify({"success": False, "error": f"eBay-Live-Prüfung fehlgeschlagen (Duplikat-Schutz): {live_err}"}), 502
    skipped_live = [str(x["flour_artikel_nr"]) for x in ready if str(x["flour_artikel_nr"]) in live_map]
    ready = [x for x in ready if str(x["flour_artikel_nr"]) not in live_map]
    if not ready:
        return jsonify({
            "success": False,
            "error": f"Alle {len(skipped_live)} angehakten fertigen Angebote sind bereits live auf eBay (SKU: {', '.join(skipped_live)}). Keine neue CSV erzeugt.",
        }), 400

    cfg = _load_ebay_cfg()
    profiles = _load_gpsr_profiles()
    media_base = (cfg.get("media_base_url") or "https://trelawney-group.com/media").rstrip("/")
    now = datetime.now().strftime("%d.%m.%Y %H:%M")

    rows_data, all_spec_keys, parsed_specs = [], [], []
    any_resp_person = False

    missing = [str(x["flour_artikel_nr"]) for x in ready
               if type(x.get("ebay_quantity")) is not int or x["ebay_quantity"] < 1]
    if missing:
        return jsonify(success=False, error="eBay-Menge im Fotostudio (Schritt 5) eingeben für " + ", ".join(missing)), 400
    for x in ready:
        specs = {}
        for part in (x["ebay_merkmale"] or "").split(";"):
            if "=" in part:
                k, v = part.split("=", 1)
                k, v = k.strip(), v.strip()
                if k and v:
                    if k.lower() == "hersteller":
                        k = "Marke"
                    specs[k] = v
        for key in list(specs):
            if key.casefold() == "ean":
                specs[key] = x["ean"]
        if x["hersteller"] and not any(k.lower() == "marke" for k in specs):
            specs = {"Marke": x["hersteller"], **specs}
        if x["herstellernummer"] and not any(k.lower() in ("herstellernummer", "mpn") for k in specs):
            specs["Herstellernummer"] = x["herstellernummer"]

        for k in specs:
            if k not in all_spec_keys:
                all_spec_keys.append(k)
        parsed_specs.append(specs)

        gpsr = profiles.get(x["gpsr_key"], {}) if x["gpsr_key"] else {}
        rp = gpsr.get("responsible_person") or {}
        if rp.get("name"):
            any_resp_person = True

        pics = (
            "|".join(f"{media_base}/{x['flour_artikel_nr']}/{fn}" for fn in x["studio_imgs"])
            if x["studio_imgs"]
            else x["bild0"]
        )
        clean_html = _render_ebay_description(x["html"] or "", x["flour_artikel_nr"])
        rows_data.append({
            "quantity": x["ebay_quantity"],
            "artikel_nr": x["flour_artikel_nr"],
            "ebay_kategorie": x["ebay_kategorie"],
            "titel": (x["titel"] or x["bezeichnung"])[:80],
            "html": clean_html,
            "pics": pics,
            "vk": _fmt_de(x["offer_vk"], 2),
            "ean": x["ean"],
            "gpsr": gpsr,
            "rp": rp,
        })
        _save_meta(x["flour_artikel_nr"], {"ebay_exported_at": now})

    gpsr_headers = [
        "Manufacturer Name", "Manufacturer AddressLine1", "Manufacturer AddressLine2",
        "Manufacturer City", "Manufacturer PostalCode", "Manufacturer Country",
        "Manufacturer Phone", "Manufacturer Email", "Manufacturer ContactURL",
    ]
    rp_headers = [
        "Responsible Person 1", "Responsible Person 1 Type", "Responsible Person 1 AddressLine1",
        "Responsible Person 1 City", "Responsible Person 1 PostalCode", "Responsible Person 1 Country",
        "Responsible Person 1 Phone", "Responsible Person 1 Email", "Responsible Person 1 ContactURL",
    ] if any_resp_person else []

    headers = (
        [
            "*Action(SiteID=Germany|Country=DE|Currency=EUR|Version=1193)",
            "CustomLabel", "*Category", "*Title", "*ConditionID", "*Description",
            "PicURL", "*Quantity", "*Format", "*StartPrice", "*Duration",
            "*Location", "DispatchTimeMax", "Product:EAN",
            "ShippingProfileName", "ReturnProfileName", "PaymentProfileName", "ImmediatePayRequired",
        ]
        + gpsr_headers
        + rp_headers
        + [f"C:{k}" for k in all_spec_keys]
    )

    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", quoting=csv.QUOTE_ALL)
    writer.writerow(headers)
    for item, specs in zip(rows_data, parsed_specs):
        g, rp = item["gpsr"], item["rp"]
        row = [
            cfg.get("action", "Add"), item["artikel_nr"], item["ebay_kategorie"],
            item["titel"], cfg.get("condition_id", "1000"), item["html"], item["pics"],
            item["quantity"], "FixedPrice", item["vk"], "GTC",
            cfg.get("location", "Isen"), cfg.get("dispatch_time_max", 2),
            item["ean"], cfg.get("shipping_profile", ""),
            cfg.get("return_profile", ""), cfg.get("payment_profile", ""),
            "1" if cfg.get("immediate_pay", True) else "0",
            g.get("name", ""), g.get("address1", ""), g.get("address2", ""),
            g.get("city", ""), g.get("postal_code", ""), g.get("country", ""),
            g.get("phone", ""), g.get("email", ""), g.get("contact_url", ""),
        ]
        if any_resp_person:
            row.extend([
                rp.get("name", ""),
                rp.get("type", "EUResponsiblePerson") if rp.get("name") else "",
                rp.get("address1", ""), rp.get("city", ""), rp.get("postal_code", ""),
                rp.get("country", ""), rp.get("phone", ""), rp.get("email", ""),
                rp.get("contact_url", ""),
            ])
        row.extend([specs.get(k, "") for k in all_spec_keys])
        writer.writerow(row)

    fname = f"ebay_angebote_{sup or 'alle'}_{datetime.now().strftime('%Y%m%d_%H%M')}.csv"
    return Response(
        "\ufeff" + out.getvalue(),
        mimetype="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{fname}"',
            "X-Export-Count": str(len(rows_data)),
            "X-Skipped-Live": ", ".join(skipped_live),
            "X-Skipped-Live-Count": str(len(skipped_live)),
        },
    )


if __name__ == "__main__":
    sync_flour_csv(force=False)
    # Der Preiswächter auf IONOS verwaltet auch den A5-Zehnerpack.
    import os
    app.run(host=os.environ.get("PLANER_HOST", "0.0.0.0"), port=PORT, threaded=True, use_reloader=False)
