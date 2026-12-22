import csv
import io
import json
import math
import re
import sqlite3
from datetime import datetime
from pathlib import Path

from flask import Flask, Response, jsonify, render_template_string, request

app = Flask(__name__)

BASE_DIR = Path(__file__).resolve().parent
TRELAWNEY_DIR = BASE_DIR.parent.parent
SHARED_DIR = TRELAWNEY_DIR / "shared"
FLOUR_CSV = SHARED_DIR / "latest_flour.csv"
DB_PATH = SHARED_DIR / "trelawney.db"
LEGACY_STATE_FILE = SHARED_DIR / "ebay_planer_state.json"
QUEUE_FILE = SHARED_DIR / "fotostudio_queue.json"

PORT = 5002
SHARED_DIR.mkdir(parents=True, exist_ok=True)

DEFAULT_SETTINGS = {
    "laden_spanne_pct": 35.0,
    "laden_min_vk": 1.00,
    "ebay_target_db_pct": 15.0,
    "ebay_min_db_eur": 4.00,
    "ebay_ship_gross": 6.00,
    "ebay_fee_pct": 12.0,
    "ebay_fee_fix": 0.35,
    "ebay_undercut_pct": 2.0,
    "single_ek_min": 10.00,
    "vat_pct": 19.0,
}

SUPPLIER_LABELS = {
    "70023": "70023 (Filmer)",
    "70028": "70028 (BGS)",
    "70029": "70029 (Interbosch)",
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


def _is_clean_img(url):
    return 1 if CLEAN_IMG_RE.match(str(url or "").strip()) else 0


def _calc_laden_vk(ek_net, spanne_pct=35.0, min_vk=1.00, vat_pct=19.0):
    if ek_net <= 0:
        return 0.0
    denom = max(0.05, 1.0 - (spanne_pct / 100.0))
    vk_gross = (ek_net / denom) * (1.0 + vat_pct / 100.0)
    vk_rounded = math.ceil(vk_gross * 10.0 - 1e-9) / 10.0
    return round(max(min_vk, vk_rounded), 2)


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
                is_bundle INTEGER DEFAULT 0,
                bundle_ref TEXT DEFAULT '',
                bundle_menge INTEGER DEFAULT 1,
                ek_net REAL DEFAULT 0.0,
                flour_vk REAL DEFAULT 0.0,

                plan_laden_vk REAL DEFAULT 0.0,
                konk_unit REAL DEFAULT 0.0,
                ebay_qty INTEGER DEFAULT 1,
                ebay_vk REAL DEFAULT 0.0,

                calc_laden_vk REAL DEFAULT 0.0,
                eff_laden_vk REAL DEFAULT 0.0,
                laden_margin_pct REAL DEFAULT 0.0,
                min_qty INTEGER DEFAULT 0,
                eff_ebay_vk REAL DEFAULT 0.0,
                ebay_db REAL DEFAULT 0.0,
                ebay_db_pct REAL DEFAULT 0.0,
                ebay_status TEXT DEFAULT 'offen',

                has_ek INTEGER DEFAULT 0,
                has_ean INTEGER DEFAULT 0,
                has_clean_img INTEGER DEFAULT 0,
                segment TEXT DEFAULT 'unvollstaendig',

                in_queue INTEGER DEFAULT 0,
                released_at TEXT DEFAULT '',
                updated_at TEXT DEFAULT ''
            );

            CREATE INDEX IF NOT EXISTS idx_art_sup ON articles(lieferant_nr);
            CREATE INDEX IF NOT EXISTS idx_art_bundle ON articles(is_bundle);
            CREATE INDEX IF NOT EXISTS idx_art_seg ON articles(segment);
            CREATE INDEX IF NOT EXISTS idx_art_status ON articles(ebay_status);
            CREATE INDEX IF NOT EXISTS idx_art_img ON articles(has_clean_img);
            CREATE INDEX IF NOT EXISTS idx_art_vk ON articles(eff_laden_vk);
            CREATE INDEX IF NOT EXISTS idx_art_queue ON articles(in_queue);
            CREATE INDEX IF NOT EXISTS idx_art_ek ON articles(ek_net);
            """
        )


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


def _compute_metrics(row_dict, cfg):
    ek = float(row_dict.get("ek_net") or 0.0)
    flour_vk = float(row_dict.get("flour_vk") or 0.0)
    plan_laden_vk = float(row_dict.get("plan_laden_vk") or 0.0)
    konk_unit = float(row_dict.get("konk_unit") or 0.0)
    qty = max(1, int(round(float(row_dict.get("ebay_qty") or row_dict.get("bundle_menge") or 1))))
    ebay_vk = float(row_dict.get("ebay_vk") or 0.0)
    has_ek = 1 if ek > 0 else 0
    has_ean = 1 if str(row_dict.get("ean") or "").strip() else 0
    has_clean_img = _is_clean_img(row_dict.get("bild0"))

    vat = 1.0 + cfg["vat_pct"] / 100.0
    calc_laden_vk = _calc_laden_vk(ek, cfg["laden_spanne_pct"], cfg["laden_min_vk"], cfg["vat_pct"])
    eff_laden_vk = plan_laden_vk if plan_laden_vk > 0 else flour_vk
    if eff_laden_vk > 0 and ek > 0:
        l_net = eff_laden_vk / vat
        laden_margin_pct = round(((l_net - ek) / l_net) * 100.0, 2) if l_net > 0 else 0.0
    else:
        laden_margin_pct = 0.0

    ship_net = cfg["ebay_ship_gross"] / vat
    fee_pct = cfg["ebay_fee_pct"] / 100.0
    fee_fix = cfg["ebay_fee_fix"]
    target_pct = cfg["ebay_target_db_pct"] / 100.0
    min_db_eur = cfg["ebay_min_db_eur"]
    undercut = cfg["ebay_undercut_pct"] / 100.0

    min_qty = 0
    if ek > 0 and konk_unit > 0:
        p_target = konk_unit * (1.0 - undercut)
        denom_pct = (p_target * (1.0 - target_pct)) / vat - p_target * fee_pct - ek
        denom_abs = p_target / vat - p_target * fee_pct - ek
        if denom_pct > 0 and denom_abs > 0:
            n1 = math.ceil((ship_net + fee_fix) / denom_pct)
            n2 = math.ceil((ship_net + fee_fix + min_db_eur) / denom_abs)
            min_qty = max(1, n1, n2)
        else:
            min_qty = -1

    eff_ebay_vk = ebay_vk if ebay_vk > 0 else (round(qty * konk_unit * (1.0 - undercut), 2) if konk_unit > 0 else 0.0)
    ebay_db = 0.0
    ebay_db_pct = 0.0
    ebay_status = "offen"

    if ek > 0 and eff_ebay_vk > 0:
        rev_net = eff_ebay_vk / vat
        ebay_fee = eff_ebay_vk * fee_pct + fee_fix
        ebay_db = round(rev_net - qty * ek - ship_net - ebay_fee, 2)
        ebay_db_pct = round((ebay_db / rev_net) * 100.0, 1) if rev_net > 0 else 0.0
        my_unit = eff_ebay_vk / qty
        cheaper = (konk_unit <= 0) or (my_unit < konk_unit)
        if ebay_db <= 0 or not cheaper:
            ebay_status = "nogo"
        elif ebay_db >= min_db_eur and ebay_db_pct >= cfg["ebay_target_db_pct"]:
            ebay_status = "go"
        else:
            ebay_status = "warn"

    if not has_ek or not has_ean:
        segment = "unvollstaendig"
    elif ebay_status == "nogo":
        segment = "nogo"
    elif ebay_status == "go":
        segment = "fast_track" if (qty == 1 and has_clean_img) else "bundle_studio"
    else:
        if not has_clean_img:
            segment = "kein_bild"
        elif ek >= cfg["single_ek_min"]:
            segment = "fast_track"
        else:
            segment = "bundle_studio"

    return {
        "ebay_qty": qty,
        "calc_laden_vk": calc_laden_vk,
        "eff_laden_vk": round(eff_laden_vk, 2),
        "laden_margin_pct": laden_margin_pct,
        "min_qty": min_qty,
        "eff_ebay_vk": round(eff_ebay_vk, 2),
        "ebay_db": ebay_db,
        "ebay_db_pct": ebay_db_pct,
        "ebay_status": ebay_status,
        "has_ek": has_ek,
        "has_ean": has_ean,
        "has_clean_img": has_clean_img,
        "segment": segment,
    }


def _load_queue_file():
    if QUEUE_FILE.exists():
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


def _reconcile_queue(conn):
    q = _load_queue_file()
    q_map = {str(x.get("artikel_nr") or "").strip(): str(x.get("released_at") or "") for x in q.get("items", []) if x.get("artikel_nr")}
    conn.execute("UPDATE articles SET in_queue = 0 WHERE in_queue = 1")
    if q_map:
        conn.executemany(
            "UPDATE articles SET in_queue = 1, released_at = CASE WHEN ? != '' THEN ? ELSE released_at END WHERE artikel_nr = ?",
            [(rel, rel, nr) for nr, rel in q_map.items()],
        )


def _migrate_legacy_json(conn):
    row = conn.execute("SELECT value FROM settings WHERE key = 'legacy_migrated'").fetchone()
    if row and row["value"] == "1":
        return
    if LEGACY_STATE_FILE.exists():
        try:
            saved = json.loads(LEGACY_STATE_FILE.read_text(encoding="utf-8"))
            for k, v in (saved.get("settings") or {}).items():
                if k in DEFAULT_SETTINGS:
                    _set_setting(conn, k, _to_float(v, DEFAULT_SETTINGS[k]))
            items = saved.get("items") or {}
            for nr, it in items.items():
                conn.execute(
                    """
                    UPDATE articles
                    SET plan_laden_vk = CASE WHEN ? > 0 THEN ? ELSE plan_laden_vk END,
                        konk_unit = CASE WHEN ? > 0 THEN ? ELSE konk_unit END,
                        ebay_qty = CASE WHEN ? >= 1 THEN ? ELSE ebay_qty END,
                        ebay_vk = CASE WHEN ? > 0 THEN ? ELSE ebay_vk END
                    WHERE artikel_nr = ?
                    """,
                    (
                        _to_float(it.get("laden_vk"), 0.0), _to_float(it.get("laden_vk"), 0.0),
                        _to_float(it.get("konk_unit"), 0.0), _to_float(it.get("konk_unit"), 0.0),
                        int(round(_to_float(it.get("ebay_qty"), 0))), max(1, int(round(_to_float(it.get("ebay_qty"), 1)))),
                        _to_float(it.get("ebay_vk"), 0.0), _to_float(it.get("ebay_vk"), 0.0),
                        str(nr).strip(),
                    ),
                )
        except Exception:
            pass
    _set_setting(conn, "legacy_migrated", "1")


def _recompute_all(conn):
    cfg = _get_settings(conn)
    rows = conn.execute(
        "SELECT artikel_nr, ek_net, flour_vk, plan_laden_vk, konk_unit, ebay_qty, ebay_vk, bundle_menge, ean, bild0 FROM articles"
    ).fetchall()
    batch = []
    for r in rows:
        m = _compute_metrics(dict(r), cfg)
        batch.append((
            m["ebay_qty"], m["calc_laden_vk"], m["eff_laden_vk"], m["laden_margin_pct"],
            m["min_qty"], m["eff_ebay_vk"], m["ebay_db"], m["ebay_db_pct"], m["ebay_status"],
            m["has_ek"], m["has_ean"], m["has_clean_img"], m["segment"], r["artikel_nr"],
        ))
    conn.executemany(
        """
        UPDATE articles
        SET ebay_qty=?, calc_laden_vk=?, eff_laden_vk=?, laden_margin_pct=?,
            min_qty=?, eff_ebay_vk=?, ebay_db=?, ebay_db_pct=?, ebay_status=?,
            has_ek=?, has_ean=?, has_clean_img=?, segment=?
        WHERE artikel_nr=?
        """,
        batch,
    )


def sync_flour_csv(force=False):
    init_db()
    if not FLOUR_CSV.exists():
        return {"synced": False, "articles": 0}
    mtime_str = str(int(FLOUR_CSV.stat().st_mtime))
    with _db() as conn:
        if not force:
            cur = conn.execute("SELECT value FROM settings WHERE key = 'csv_mtime'").fetchone()
            cnt_row = conn.execute("SELECT COUNT(*) AS c FROM articles").fetchone()
            if cur and cur["value"] == mtime_str and cnt_row["c"] > 0:
                _reconcile_queue(conn)
                return {"synced": False, "articles": cnt_row["c"]}

        raw = FLOUR_CSV.read_text(encoding="utf-8-sig", errors="replace")
        rows = list(csv.DictReader(io.StringIO(raw), delimiter=";"))
        by_nr = {(r.get("Artikel-Nr") or "").strip(): r for r in rows if (r.get("Artikel-Nr") or "").strip()}
        now = datetime.now().strftime("%d.%m.%Y %H:%M")

        existing = {
            r["artikel_nr"]: dict(r)
            for r in conn.execute(
                "SELECT artikel_nr, plan_laden_vk, konk_unit, ebay_qty, ebay_vk, in_queue, released_at FROM articles"
            ).fetchall()
        }

        cfg = _get_settings(conn)
        upsert_rows = []
        seen_nrs = set()

        for r in rows:
            art_nr = (r.get("Artikel-Nr") or "").strip()
            if not art_nr or art_nr in seen_nrs:
                continue
            seen_nrs.add(art_nr)
            bundle_ref = (r.get("Bundle Artikelnummer: 0") or "").strip()
            is_bundle = 1 if bundle_ref else 0
            base_row = by_nr.get(bundle_ref) or {} if is_bundle else {}
            bundle_menge = max(1, int(round(_to_float(r.get("Bundle Menge: 0"), 1))))
            ek_net = _to_float(base_row.get("Einkauf Preis 0") or r.get("Einkauf Preis 0"), 0.0)
            flour_vk = _to_float(r.get("Preis: Endkundenpreis"), 0.0)
            sup_nr = (r.get("Einkauf Lieferant Nummer 0") or base_row.get("Einkauf Lieferant Nummer 0") or "").strip()
            hersteller = (r.get("Hersteller") or base_row.get("Hersteller") or "").strip()
            mpn = (r.get("Herstellernummer") or base_row.get("Herstellernummer") or "").strip()
            ean = (base_row.get("EAN") or r.get("EAN") or "").strip()
            bild0 = (r.get("Bild 0") or base_row.get("Bild 0") or "").strip()
            bez = (r.get("Bezeichnung") or "").strip()

            prev = existing.get(art_nr) or {}
            plan_laden_vk = float(prev.get("plan_laden_vk") or 0.0)
            konk_unit = float(prev.get("konk_unit") or 0.0)
            ebay_qty = int(prev.get("ebay_qty") or bundle_menge or 1)
            ebay_vk = float(prev.get("ebay_vk") or 0.0)
            in_queue = int(prev.get("in_queue") or 0)
            released_at = str(prev.get("released_at") or "")

            m = _compute_metrics(
                {
                    "ek_net": ek_net,
                    "flour_vk": flour_vk,
                    "plan_laden_vk": plan_laden_vk,
                    "konk_unit": konk_unit,
                    "ebay_qty": ebay_qty,
                    "ebay_vk": ebay_vk,
                    "bundle_menge": bundle_menge,
                    "ean": ean,
                    "bild0": bild0,
                },
                cfg,
            )

            upsert_rows.append((
                art_nr, bez, hersteller, mpn, ean, sup_nr, bild0,
                is_bundle, bundle_ref, bundle_menge, ek_net, flour_vk,
                plan_laden_vk, konk_unit, m["ebay_qty"], ebay_vk,
                m["calc_laden_vk"], m["eff_laden_vk"], m["laden_margin_pct"],
                m["min_qty"], m["eff_ebay_vk"], m["ebay_db"], m["ebay_db_pct"], m["ebay_status"],
                m["has_ek"], m["has_ean"], m["has_clean_img"], m["segment"],
                in_queue, released_at, now,
            ))

        conn.executemany(
            """
            INSERT INTO articles (
                artikel_nr, bezeichnung, hersteller, herstellernummer, ean, lieferant_nr, bild0,
                is_bundle, bundle_ref, bundle_menge, ek_net, flour_vk,
                plan_laden_vk, konk_unit, ebay_qty, ebay_vk,
                calc_laden_vk, eff_laden_vk, laden_margin_pct,
                min_qty, eff_ebay_vk, ebay_db, ebay_db_pct, ebay_status,
                has_ek, has_ean, has_clean_img, segment,
                in_queue, released_at, updated_at
            ) VALUES (
                ?,?,?,?,?,?,?,
                ?,?,?,?,?,
                ?,?,?,?,
                ?,?,?,
                ?,?,?,?,?,
                ?,?,?,?,
                ?,?,?
            )
            ON CONFLICT(artikel_nr) DO UPDATE SET
                bezeichnung=excluded.bezeichnung,
                hersteller=excluded.hersteller,
                herstellernummer=excluded.herstellernummer,
                ean=excluded.ean,
                lieferant_nr=excluded.lieferant_nr,
                bild0=excluded.bild0,
                is_bundle=excluded.is_bundle,
                bundle_ref=excluded.bundle_ref,
                bundle_menge=excluded.bundle_menge,
                ek_net=excluded.ek_net,
                flour_vk=excluded.flour_vk,
                calc_laden_vk=excluded.calc_laden_vk,
                eff_laden_vk=excluded.eff_laden_vk,
                laden_margin_pct=excluded.laden_margin_pct,
                min_qty=excluded.min_qty,
                eff_ebay_vk=excluded.eff_ebay_vk,
                ebay_db=excluded.ebay_db,
                ebay_db_pct=excluded.ebay_db_pct,
                ebay_status=excluded.ebay_status,
                has_ek=excluded.has_ek,
                has_ean=excluded.has_ean,
                has_clean_img=excluded.has_clean_img,
                segment=excluded.segment,
                updated_at=excluded.updated_at
            """,
            upsert_rows,
        )

        _migrate_legacy_json(conn)
        _recompute_all(conn)
        _reconcile_queue(conn)
        _set_setting(conn, "csv_mtime", mtime_str)
        conn.commit()
        return {"synced": True, "articles": len(upsert_rows)}


def _build_where(f):
    clauses = []
    params = []

    typ = str(f.get("typ") or "base")
    if typ == "base":
        clauses.append("is_bundle = 0")
    elif typ == "bundles":
        clauses.append("is_bundle = 1")

    sup = str(f.get("supplier") or "").strip()
    if sup:
        clauses.append("lieferant_nr = ?")
        params.append(sup)

    seg = str(f.get("segment") or "").strip()
    if seg:
        clauses.append("segment = ?")
        params.append(seg)

    st = str(f.get("ebay_status") or "").strip()
    if st == "has_comp":
        clauses.append("konk_unit > 0")
    elif st == "queued":
        clauses.append("in_queue = 1")
    elif st == "not_queued":
        clauses.append("in_queue = 0")
    elif st in ("go", "warn", "nogo", "offen"):
        clauses.append("ebay_status = ?")
        params.append(st)

    vk_mode = str(f.get("vk_mode") or "").strip()
    if vk_mode == "no_vk":
        clauses.append("eff_laden_vk <= 0")
    elif vk_mode == "has_vk":
        clauses.append("eff_laden_vk > 0")

    img_mode = str(f.get("img_mode") or "").strip()
    if img_mode == "clean":
        clauses.append("has_clean_img = 1")
    elif img_mode == "missing":
        clauses.append("has_clean_img = 0")

    ek_min = str(f.get("ek_min") or "").strip()
    if ek_min:
        clauses.append("ek_net >= ?")
        params.append(_to_float(ek_min, 0.0))

    ek_max = str(f.get("ek_max") or "").strip()
    if ek_max:
        clauses.append("ek_net <= ?")
        params.append(_to_float(ek_max, 999999.0))

    q = str(f.get("q") or "").strip()
    if q:
        like = f"%{q}%"
        clauses.append("(artikel_nr LIKE ? OR bezeichnung LIKE ? OR ean LIKE ? OR hersteller LIKE ? OR herstellernummer LIKE ?)")
        params.extend([like, like, like, like, like])

    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    return where_sql, params


def _order_sql(sort_key):
    mapping = {
        "prio": "CASE ebay_status WHEN 'go' THEN 0 WHEN 'warn' THEN 1 WHEN 'offen' THEN 2 ELSE 3 END ASC, ebay_db DESC, ek_net DESC, artikel_nr ASC",
        "ek_desc": "ek_net DESC, artikel_nr ASC",
        "ek_asc": "CASE WHEN ek_net > 0 THEN 0 ELSE 1 END ASC, ek_net ASC, artikel_nr ASC",
        "db_desc": "ebay_db DESC, ek_net DESC",
        "nr_asc": "artikel_nr ASC",
    }
    return mapping.get(str(sort_key or "prio"), mapping["prio"])


def _flour_csv_stats():
    if not FLOUR_CSV.exists():
        return {"exists": False, "articles": 0, "bundles": 0, "updated_at": "", "size_kb": 0}
    with _db() as conn:
        tot = conn.execute("SELECT COUNT(*) AS c, SUM(is_bundle) AS b FROM articles").fetchone()
    st = FLOUR_CSV.stat()
    return {
        "exists": True,
        "articles": int(tot["c"] or 0),
        "bundles": int(tot["b"] or 0),
        "updated_at": datetime.fromtimestamp(st.st_mtime).strftime("%d.%m.%Y %H:%M"),
        "size_kb": round(st.st_size / 1024.0, 1),
    }


HTML = r"""<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Omnichannel-Kalkulator &amp; eBay-Planer (SQLite)</title>
<style>
  * { box-sizing: border-box; }
  body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; margin: 0; padding: 16px; background: #121214; color: #f5f5f7; }
  .wrap { max-width: 1500px; margin: 0 auto; }
  header { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; margin-bottom: 12px; }
  h1 { margin: 0; font-size: 21px; }
  .sub { font-size: 12.5px; color: #a1a1a6; margin-top: 2px; }
  .card { background: #1e1e22; border: 1px solid #303036; border-radius: 12px; padding: 12px 15px; margin-bottom: 12px; }
  .row { display: flex; gap: 9px; align-items: flex-end; flex-wrap: wrap; }
  .field { display: flex; flex-direction: column; gap: 3px; }
  .field label { font-size: 11px; color: #a1a1a6; }
  input[type="text"], input[type="number"], select {
    padding: 7px 9px; border-radius: 8px; border: 1px solid #44444a;
    background: #121214; color: #fff; font-size: 13px;
  }
  .btn { border: none; border-radius: 9px; padding: 8px 12px; font-size: 13px; font-weight: 600; cursor: pointer; display: inline-flex; align-items: center; gap: 6px; }
  .btn:disabled { opacity: 0.45; cursor: not-allowed; }
  .btn-blue { background: #0a84ff; color: #fff; }
  .btn-green { background: #30d158; color: #08200f; }
  .btn-orange { background: #ff9f0a; color: #1c1100; }
  .btn-dark { background: #2c2c30; color: #f5f5f7; border: 1px solid #44444a; }
  .btn-sm { padding: 4px 8px; font-size: 11.5px; border-radius: 6px; }
  label.btn { display: inline-flex; align-items: center; gap: 6px; }
  input[type="file"] { display: none; }
  .csv-info { font-size: 12.5px; color: #a1a1a6; margin-top: 2px; }
  .seg-bar { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 10px; }
  .seg-pill { background: #25252a; border: 1px solid #383840; border-radius: 999px; padding: 6px 12px; font-size: 12px; color: #d1d1d6; cursor: pointer; user-select: none; }
  .seg-pill:hover { border-color: #0a84ff; }
  .seg-pill.active { background: rgba(10,132,255,0.22); border-color: #0a84ff; color: #fff; }
  .seg-pill strong { color: #fff; margin-left: 4px; }
  .mass-bar { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; justify-content: space-between; background: #17191f; border: 1px solid #2e3b4e; border-radius: 10px; padding: 10px 12px; margin-bottom: 10px; }
  .filter-badge { background: rgba(10,132,255,0.18); color: #64d2ff; border: 1px solid rgba(10,132,255,0.4); padding: 4px 10px; border-radius: 999px; font-size: 12.5px; font-weight: 700; }
  .table-wrap { overflow-x: auto; max-height: 58vh; overflow-y: auto; border: 1px solid #303036; border-radius: 10px; }
  table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
  th, td { padding: 6px 8px; border-bottom: 1px solid #2c2c32; text-align: left; white-space: nowrap; }
  th { position: sticky; top: 0; background: #222227; color: #a1a1a6; font-weight: 600; z-index: 2; }
  tr:hover { background: rgba(255,255,255,0.03); }
  .cell-in { width: 74px; padding: 4px 6px !important; font-size: 12px !important; text-align: right; }
  .cell-qty { width: 52px; padding: 4px 6px !important; font-size: 12px !important; text-align: right; }
  .tag { display: inline-block; padding: 2px 7px; border-radius: 999px; font-size: 11px; font-weight: 600; }
  .t-fast { background: rgba(48,209,88,0.18); color: #30d158; }
  .t-bundle { background: rgba(10,132,255,0.20); color: #64d2ff; }
  .t-img { background: rgba(255,159,10,0.18); color: #ffd08a; }
  .t-nogo { background: rgba(255,69,58,0.18); color: #ff6961; }
  .t-park { background: #2c2c30; color: #8e8e93; }
  .t-queue { background: rgba(255,159,10,0.25); color: #ffb340; margin-left: 4px; }
  .name-col { max-width: 250px; overflow: hidden; text-overflow: ellipsis; }
  .status { font-size: 13px; color: #30d158; font-weight: 600; min-height: 18px; }
  .pager { display: flex; justify-content: space-between; align-items: center; margin-top: 10px; font-size: 12.5px; color: #a1a1a6; }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>📊 Omnichannel-Kalkulator &amp; eBay-Planer <span style="font-size:13px; color:#64d2ff; font-weight:600;">SQLite</span></h1>
      <div class="sub">Schritt 2 zwischen Importer (5001) und Fotostudio (5000) · DB: <code>shared/trelawney.db</code></div>
    </div>
    <div class="row">
      <button class="btn btn-dark" onclick="resyncCsv()">🔄 CSV → SQLite synchronisieren</button>
    </div>
  </header>

  <div class="card" style="padding:11px 15px;">
    <div class="row" style="justify-content:space-between; align-items:center;">
      <div>
        <strong style="font-size:13.5px;">Datenbasis (<code>shared/latest_flour.csv</code> → <code>shared/trelawney.db</code>)</strong>
        <div id="flourCsvStatus" class="csv-info">Prüfe Datenbasis…</div>
      </div>
      <div>
        <label for="flourCsvInput" class="btn btn-dark">📄 Neue flour-CSV einlesen</label>
        <input type="file" id="flourCsvInput" accept=".csv,text/csv" onchange="uploadFlourCsv(this)">
      </div>
    </div>
  </div>

  <div class="card">
    <div class="row" style="justify-content:space-between;">
      <div class="row">
        <div class="field"><label>Laden-Spanne (%)</label><input id="cfgLadenSpanne" type="text" style="width:78px" onchange="saveSettings()"></div>
        <div class="field"><label>Laden Min-VK (€)</label><input id="cfgLadenMin" type="text" style="width:78px" onchange="saveSettings()"></div>
        <div class="field"><label>Fast-Track EK ≥ (€)</label><input id="cfgSingleEk" type="text" style="width:82px" onchange="saveSettings()"></div>
        <div class="field"><label>eBay Ziel-DB (%)</label><input id="cfgEbayDbPct" type="text" style="width:78px" onchange="saveSettings()"></div>
        <div class="field"><label>eBay Min-DB (€)</label><input id="cfgEbayDbEur" type="text" style="width:78px" onchange="saveSettings()"></div>
        <div class="field"><label>Versand brutto (€)</label><input id="cfgShip" type="text" style="width:78px" onchange="saveSettings()"></div>
        <div class="field"><label>eBay Gebühr (%)</label><input id="cfgFee" type="text" style="width:78px" onchange="saveSettings()"></div>
        <div class="field"><label>Unterbietung (%)</label><input id="cfgUndercut" type="text" style="width:78px" onchange="saveSettings()"></div>
      </div>
    </div>
    <div class="seg-bar" id="segBar"></div>
  </div>

  <div class="card">
    <div class="row" style="margin-bottom:10px;">
      <input id="fSearch" type="text" placeholder="Suche Art.-Nr., Name, EAN, Marke…" style="width:220px" oninput="debounceLoad()">
      <select id="fSupplier" onchange="resetPageAndLoad()"><option value="">Alle Lieferanten</option></select>
      <select id="fType" onchange="resetPageAndLoad()">
        <option value="base" selected>Nur Basisartikel</option>
        <option value="all">Alle Artikel</option>
        <option value="bundles">Nur Bundles</option>
      </select>
      <select id="fSegment" onchange="resetPageAndLoad()">
        <option value="">Alle Segmente</option>
        <option value="fast_track">⚡ Fast-Track (Einzel+Bild)</option>
        <option value="bundle_studio">📦 Bundle / Fotostudio</option>
        <option value="kein_bild">📷 Foto fehlt (ohne Bild 0)</option>
        <option value="nogo">⛔ NO-GO</option>
        <option value="unvollstaendig">⏸️ Parken (EK/EAN fehlt)</option>
      </select>
      <select id="fVkMode" onchange="resetPageAndLoad()">
        <option value="">Laden-VK: Alle</option>
        <option value="no_vk">Ohne Laden-VK</option>
        <option value="has_vk">Mit Laden-VK</option>
      </select>
      <select id="fImgMode" onchange="resetPageAndLoad()">
        <option value="">Bild 0: Alle</option>
        <option value="clean">Nur sauberes Bild 0</option>
        <option value="missing">Kein sauberes Bild 0</option>
      </select>
      <select id="fEbayStatus" onchange="resetPageAndLoad()">
        <option value="">eBay/Queue: Alle</option>
        <option value="go">eBay: GO</option>
        <option value="warn">eBay: Prüfen</option>
        <option value="nogo">eBay: NO-GO</option>
        <option value="has_comp">Mit Konkurrenzpreis</option>
        <option value="not_queued">Noch nicht im Fotostudio</option>
        <option value="queued">Im Fotostudio freigegeben</option>
      </select>
      <input id="fEkMin" type="text" placeholder="EK ≥ €" style="width:70px" oninput="debounceLoad()">
      <input id="fEkMax" type="text" placeholder="EK ≤ €" style="width:70px" oninput="debounceLoad()">
      <select id="fSort" onchange="resetPageAndLoad()">
        <option value="prio" selected>Sort: Priorität (DB → EK)</option>
        <option value="ek_desc">Sort: EK absteigend</option>
        <option value="ek_asc">Sort: EK aufsteigend</option>
        <option value="db_desc">Sort: eBay-DB absteigend</option>
        <option value="nr_asc">Sort: Art.-Nr.</option>
      </select>
    </div>

    <div class="mass-bar">
      <div class="row" style="align-items:center;">
        <span id="filterCountBadge" class="filter-badge">Aktiver Filter: 0 Artikel</span>
        <button class="btn btn-dark" onclick="massCalcLadenVk()">🧮 Laden-VK für alle gefilterten berechnen</button>
        <button class="btn btn-blue" onclick="massExportLadenCsv()">🏪 Laden-VK Update-CSV (Filter)</button>
        <button class="btn btn-green" onclick="massExportBundlesCsv()">📦 eBay-Bundles CSV (Filter)</button>
      </div>
      <div class="row" style="align-items:center;">
        <span style="font-size:12px; color:#a1a1a6;">Top</span>
        <input id="topNInput" type="number" min="1" max="500" value="25" style="width:68px; text-align:center;">
        <button class="btn btn-orange" onclick="massReleaseTopN()">📸 Top N für Fotostudio freigeben</button>
      </div>
    </div>

    <div id="statusMsg" class="status" style="margin-bottom:8px;"></div>

    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Art.-Nr.</th>
            <th>Segment</th>
            <th>Bezeichnung</th>
            <th>Lieferant / Marke</th>
            <th>EAN / Bild 0</th>
            <th>EK netto</th>
            <th>Laden-VK (€)</th>
            <th>Spanne</th>
            <th>Konk. €/Stk</th>
            <th>Min-Menge</th>
            <th>eBay-Menge</th>
            <th>eBay-VK (€)</th>
            <th>eBay-DB (€ / %)</th>
            <th>Aktion</th>
          </tr>
        </thead>
        <tbody id="tbody"></tbody>
      </table>
    </div>

    <div class="pager">
      <div id="pagerInfo">Seite 1</div>
      <div class="row">
        <button class="btn btn-dark btn-sm" id="prevBtn" onclick="changePage(-1)">← Zurück</button>
        <button class="btn btn-dark btn-sm" id="nextBtn" onclick="changePage(1)">Weiter →</button>
      </div>
    </div>
  </div>
</div>

<script>
let PAGE = 1;
const PER_PAGE = 100;
let TOTAL_FILTERED = 0;
let CFG = {};
let SEARCH_TIMER = null;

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

function getFilters() {
  return {
    q: document.getElementById('fSearch').value.trim(),
    supplier: document.getElementById('fSupplier').value,
    typ: document.getElementById('fType').value,
    segment: document.getElementById('fSegment').value,
    vk_mode: document.getElementById('fVkMode').value,
    img_mode: document.getElementById('fImgMode').value,
    ebay_status: document.getElementById('fEbayStatus').value,
    ek_min: document.getElementById('fEkMin').value.trim(),
    ek_max: document.getElementById('fEkMax').value.trim(),
    sort: document.getElementById('fSort').value,
  };
}

function debounceLoad() {
  clearTimeout(SEARCH_TIMER);
  SEARCH_TIMER = setTimeout(resetPageAndLoad, 220);
}
function resetPageAndLoad() { PAGE = 1; loadArticles(); }
function changePage(delta) {
  const maxPage = Math.max(1, Math.ceil(TOTAL_FILTERED / PER_PAGE));
  const next = Math.max(1, Math.min(maxPage, PAGE + delta));
  if (next !== PAGE) { PAGE = next; loadArticles(); }
}

function quickSegment(seg) {
  document.getElementById('fSegment').value = seg;
  document.getElementById('fVkMode').value = '';
  document.getElementById('fEbayStatus').value = '';
  resetPageAndLoad();
}
function quickNoVk() {
  document.getElementById('fSegment').value = '';
  document.getElementById('fVkMode').value = 'no_vk';
  document.getElementById('fEbayStatus').value = '';
  resetPageAndLoad();
}
function quickQueued() {
  document.getElementById('fSegment').value = '';
  document.getElementById('fVkMode').value = '';
  document.getElementById('fEbayStatus').value = 'queued';
  resetPageAndLoad();
}

async function loadFlourStatus() {
  const el = document.getElementById('flourCsvStatus');
  try {
    const d = await (await fetch('/api/flour/status')).json();
    if (d.exists) {
      el.style.color = '#30d158';
      el.textContent = `✓ Aktiv: ${d.articles} Artikel (${d.bundles} Bundles) in SQLite · Stand: ${d.updated_at} (${d.size_kb} KB)`;
    } else {
      el.style.color = '#ffd08a';
      el.textContent = '⚠️ Noch keine flour-CSV hinterlegt – bitte rechts einlesen.';
    }
  } catch (e) {
    el.style.color = '#ff6961';
    el.textContent = 'Status konnte nicht geladen werden.';
  }
}

async function uploadFlourCsv(input) {
  const file = input.files && input.files[0];
  if (!file) return;
  const el = document.getElementById('flourCsvStatus');
  el.style.color = '#64d2ff';
  el.textContent = 'Importiere ' + file.name + ' in SQLite…';
  const fd = new FormData();
  fd.append('csv', file);
  try {
    const r = await fetch('/api/flour/upload', { method: 'POST', body: fd });
    const d = await r.json();
    if (d.success) {
      document.getElementById('statusMsg').textContent = `✓ ${d.articles} Artikel erfolgreich in shared/trelawney.db synchronisiert.`;
      PAGE = 1;
      await loadArticles();
    } else {
      el.style.color = '#ff6961';
      el.textContent = '⚠️ ' + (d.error || 'CSV ungültig.');
    }
  } catch (e) {
    el.style.color = '#ff6961';
    el.textContent = 'Verbindungsfehler beim Upload.';
  } finally {
    input.value = '';
  }
}

async function resyncCsv() {
  document.getElementById('statusMsg').textContent = 'Synchronisiere latest_flour.csv → SQLite…';
  const d = await (await fetch('/api/sync', { method: 'POST' })).json();
  document.getElementById('statusMsg').textContent = `✓ Synchronisiert: ${d.articles} Artikel in SQLite.`;
  await loadArticles();
}

async function loadArticles() {
  loadFlourStatus();
  const f = getFilters();
  const qs = new URLSearchParams({ ...f, page: String(PAGE), per_page: String(PER_PAGE) });
  const d = await (await fetch('/api/articles?' + qs.toString())).json();
  CFG = d.settings || {};
  TOTAL_FILTERED = d.filtered_total || 0;

  document.getElementById('cfgLadenSpanne').value = fmt(CFG.laden_spanne_pct, 1);
  document.getElementById('cfgLadenMin').value = fmt(CFG.laden_min_vk, 2);
  document.getElementById('cfgSingleEk').value = fmt(CFG.single_ek_min, 2);
  document.getElementById('cfgEbayDbPct').value = fmt(CFG.ebay_target_db_pct, 1);
  document.getElementById('cfgEbayDbEur').value = fmt(CFG.ebay_min_db_eur, 2);
  document.getElementById('cfgShip').value = fmt(CFG.ebay_ship_gross, 2);
  document.getElementById('cfgFee').value = fmt(CFG.ebay_fee_pct, 1);
  document.getElementById('cfgUndercut').value = fmt(CFG.ebay_undercut_pct, 1);

  const supSel = document.getElementById('fSupplier');
  const prevSup = supSel.value;
  supSel.innerHTML = '<option value="">Alle Lieferanten</option>' +
    (d.suppliers || []).map(s => `<option value="${esc(s.nr)}">${esc(s.label)} (${s.cnt})</option>`).join('');
  supSel.value = prevSup;

  const s = d.summary || {};
  const curSeg = f.segment;
  document.getElementById('segBar').innerHTML =
    `<div class="seg-pill ${!curSeg && !f.vk_mode && f.ebay_status !== 'queued' ? 'active' : ''}" onclick="quickSegment('')">Gesamt<strong>${s.total || 0}</strong></div>` +
    `<div class="seg-pill ${curSeg === 'fast_track' ? 'active' : ''}" onclick="quickSegment('fast_track')">⚡ Fast-Track<strong>${s.fast_track || 0}</strong></div>` +
    `<div class="seg-pill ${curSeg === 'bundle_studio' ? 'active' : ''}" onclick="quickSegment('bundle_studio')">📦 Bundle / Studio<strong>${s.bundle_studio || 0}</strong></div>` +
    `<div class="seg-pill ${curSeg === 'kein_bild' ? 'active' : ''}" onclick="quickSegment('kein_bild')">📷 Foto fehlt<strong>${s.kein_bild || 0}</strong></div>` +
    `<div class="seg-pill ${curSeg === 'nogo' ? 'active' : ''}" onclick="quickSegment('nogo')">⛔ NO-GO<strong>${s.nogo || 0}</strong></div>` +
    `<div class="seg-pill ${curSeg === 'unvollstaendig' ? 'active' : ''}" onclick="quickSegment('unvollstaendig')">⏸️ Parken<strong>${s.unvollstaendig || 0}</strong></div>` +
    `<div class="seg-pill ${f.vk_mode === 'no_vk' ? 'active' : ''}" onclick="quickNoVk()">🏪 Ohne Laden-VK<strong>${s.no_vk || 0}</strong></div>` +
    `<div class="seg-pill ${f.ebay_status === 'queued' ? 'active' : ''}" onclick="quickQueued()">📸 Im Fotostudio<strong>${s.in_queue || 0}</strong></div>`;

  document.getElementById('filterCountBadge').textContent = `Aktiver Filter: ${TOTAL_FILTERED} Artikel`;

  const segMeta = {
    fast_track: ['t-fast', '⚡ Fast-Track'],
    bundle_studio: ['t-bundle', '📦 Bundle/Studio'],
    kein_bild: ['t-img', '📷 Foto fehlt'],
    nogo: ['t-nogo', '⛔ NO-GO'],
    unvollstaendig: ['t-park', '⏸️ Parken'],
  };

  const tb = document.getElementById('tbody');
  const rows = d.articles || [];
  if (!rows.length) {
    tb.innerHTML = '<tr><td colspan="14" style="color:#a1a1a6; text-align:center; padding:18px;">Keine Artikel für diesen Filter gefunden.</td></tr>';
  } else {
    tb.innerHTML = rows.map(r => {
      const [cls, lbl] = segMeta[r.segment] || ['t-park', r.segment];
      const qBadge = r.in_queue ? '<span class="tag t-queue">📸 Frei</span>' : '';
      const minTxt = r.min_qty === 0 ? '—' : (r.min_qty < 0 ? 'unmöglich' : (r.min_qty === 1 ? '1 Stk' : `ab ${r.min_qty} Stk`));
      const eanImg = `${r.has_ean ? '✓ EAN' : '✗ EAN'} · ${r.has_clean_img ? '✓ Bild' : '✗ Bild'}`;
      const dbTxt = r.eff_ebay_vk > 0 ? `${fmt(r.ebay_db, 2)} € (${fmt(r.ebay_db_pct, 1)} %)` : '—';
      return `<tr>
        <td><strong>${esc(r.artikel_nr)}</strong></td>
        <td><span class="tag ${cls}">${lbl}</span>${qBadge}</td>
        <td class="name-col" title="${esc(r.bezeichnung)}">${esc(r.bezeichnung)}</td>
        <td>${esc(r.lieferant_nr || '—')} · ${esc(r.hersteller || '—')}</td>
        <td style="font-size:11.5px; color:${(r.has_ean && r.has_clean_img) ? '#30d158' : '#ffd08a'};">${eanImg}</td>
        <td>${r.ek_net > 0 ? fmt(r.ek_net, 2) + ' €' : '—'}</td>
        <td><input class="cell-in" type="text" placeholder="${r.calc_laden_vk > 0 ? fmt(r.calc_laden_vk, 2) : ''}" value="${r.eff_laden_vk > 0 ? fmt(r.eff_laden_vk, 2) : ''}" onchange="patchItem('${esc(r.artikel_nr)}', {laden_vk: num(this.value, 0)})"></td>
        <td>${r.laden_margin_pct > 0 ? fmt(r.laden_margin_pct, 1) + ' %' : '—'}</td>
        <td><input class="cell-in" type="text" placeholder="z.B. 1,29" value="${r.konk_unit > 0 ? fmt(r.konk_unit, 3) : ''}" onchange="patchItem('${esc(r.artikel_nr)}', {konk_unit: num(this.value, 0)})"></td>
        <td>${minTxt}</td>
        <td><input class="cell-qty" type="text" value="${r.ebay_qty}" onchange="patchItem('${esc(r.artikel_nr)}', {ebay_qty: Math.max(1, Math.round(num(this.value, 1)))})"></td>
        <td><input class="cell-in" type="text" value="${r.eff_ebay_vk > 0 ? fmt(r.eff_ebay_vk, 2) : ''}" onchange="patchItem('${esc(r.artikel_nr)}', {ebay_vk: num(this.value, 0)})"></td>
        <td>${dbTxt}</td>
        <td><button class="btn btn-dark btn-sm" onclick="applyAutoBundle('${esc(r.artikel_nr)}')">Auto n<sub>min</sub></button></td>
      </tr>`;
    }).join('');
  }

  const maxPage = Math.max(1, Math.ceil(TOTAL_FILTERED / PER_PAGE));
  document.getElementById('pagerInfo').textContent = `Seite ${PAGE} von ${maxPage} (${TOTAL_FILTERED} gefilterte Artikel)`;
  document.getElementById('prevBtn').disabled = PAGE <= 1;
  document.getElementById('nextBtn').disabled = PAGE >= maxPage;
}

async function saveSettings() {
  const body = {
    laden_spanne_pct: num(document.getElementById('cfgLadenSpanne').value, 35),
    laden_min_vk: num(document.getElementById('cfgLadenMin').value, 1),
    single_ek_min: num(document.getElementById('cfgSingleEk').value, 10),
    ebay_target_db_pct: num(document.getElementById('cfgEbayDbPct').value, 15),
    ebay_min_db_eur: num(document.getElementById('cfgEbayDbEur').value, 4),
    ebay_ship_gross: num(document.getElementById('cfgShip').value, 6),
    ebay_fee_pct: num(document.getElementById('cfgFee').value, 12),
    ebay_undercut_pct: num(document.getElementById('cfgUndercut').value, 2),
  };
  document.getElementById('statusMsg').textContent = 'Berechne alle Artikel in SQLite neu…';
  await fetch('/api/settings', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(body) });
  document.getElementById('statusMsg').textContent = '✓ Regeln gespeichert & alle Segmente neu berechnet.';
  loadArticles();
}

async function patchItem(artNr, patch) {
  await fetch('/api/item/' + encodeURIComponent(artNr), {
    method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(patch)
  });
  loadArticles();
}

async function applyAutoBundle(artNr) {
  const r = await fetch('/api/item/' + encodeURIComponent(artNr) + '/auto_bundle', { method: 'POST' });
  const d = await r.json();
  if (!d.success) alert(d.error || 'Kein rentables Bundle möglich.');
  loadArticles();
}

async function massCalcLadenVk() {
  if (!TOTAL_FILTERED) return;
  document.getElementById('statusMsg').textContent = `Berechne fehlende Laden-VKs im aktiven Filter (${TOTAL_FILTERED} Artikel)…`;
  const r = await fetch('/api/mass/calc_laden_vk', {
    method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ filters: getFilters() })
  });
  const d = await r.json();
  document.getElementById('statusMsg').textContent = `✓ ${d.updated} fehlende Laden-VKs regelbasiert berechnet und in SQLite gespeichert.`;
  loadArticles();
}

async function massDownload(url, filename) {
  if (!TOTAL_FILTERED) { alert('Keine Artikel im aktiven Filter.'); return; }
  document.getElementById('statusMsg').textContent = `Erzeuge ${filename} für aktiven Filter (${TOTAL_FILTERED} Artikel)…`;
  const r = await fetch(url, {
    method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ filters: getFilters() })
  });
  if (!r.ok) {
    const err = await r.json().catch(() => ({}));
    alert(err.error || 'Export fehlgeschlagen.');
    return;
  }
  const exportedCount = r.headers.get('X-Export-Count') || '?';
  const blob = await r.blob();
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  a.click();
  URL.revokeObjectURL(a.href);
  document.getElementById('statusMsg').textContent = `✓ ${filename} exportiert (${exportedCount} Zeilen – ganz ohne manuelles Anhaken).`;
}

function massExportLadenCsv() { massDownload('/api/export/laden_vk_csv', 'flour_laden_vk_update.csv'); }
function massExportBundlesCsv() { massDownload('/api/export/ebay_bundles_csv', 'flour_ebay_bundles_neu.csv'); }

async function massReleaseTopN() {
  const topN = Math.max(1, Math.min(500, parseInt(document.getElementById('topNInput').value || '25', 10)));
  document.getElementById('statusMsg').textContent = `Gebe Top ${topN} Artikel aus dem aktiven Filter für das Fotostudio frei…`;
  const r = await fetch('/api/mass/release_top_n', {
    method: 'POST',
    headers: {'Content-Type':'application/json'},
    body: JSON.stringify({ filters: getFilters(), limit: topN }),
  });
  const d = await r.json();
  if (d.success) {
    document.getElementById('statusMsg').textContent =
      `✓ ${d.released} neue Artikel automatisch für das Fotostudio freigegeben (Warteschlange gesamt: ${d.total}).`;
    loadArticles();
  } else {
    alert(d.error || 'Keine neuen Artikel zum Freigeben im aktuellen Filter.');
  }
}

loadArticles();
</script>
</body>
</html>
"""


@app.route("/")
def index():
    sync_flour_csv(force=False)
    return render_template_string(HTML)


@app.route("/api/flour/status")
def api_flour_status():
    sync_flour_csv(force=False)
    return jsonify(_flour_csv_stats())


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
    headers = [h.strip() for h in (reader.fieldnames or [])]
    if "Artikel-Nr" not in headers:
        return jsonify({
            "success": False,
            "error": "Ungültige flour-CSV (Spalte 'Artikel-Nr' fehlt oder falsches Trennzeichen ';').",
        }), 400
    rows = list(reader)
    if not rows:
        return jsonify({"success": False, "error": "Die CSV-Datei enthält keine Datenzeilen."}), 400

    if FLOUR_CSV.exists():
        backup_dir = SHARED_DIR / "csv_backups"
        backup_dir.mkdir(exist_ok=True)
        stamp_b = datetime.now().strftime("%Y%m%d_%H%M%S")
        (backup_dir / f"flour_{stamp_b}.csv").write_bytes(FLOUR_CSV.read_bytes())

    tmp_path = FLOUR_CSV.with_suffix(".csv.tmp")
    tmp_path.write_text(text, encoding="utf-8")
    tmp_path.replace(FLOUR_CSV)

    sync_flour_csv(force=True)
    return jsonify({"success": True, **_flour_csv_stats()})


@app.route("/api/articles")
def api_articles():
    sync_flour_csv(force=False)
    f = request.args.to_dict()
    page = max(1, int(_to_float(f.get("page"), 1)))
    per_page = max(10, min(500, int(_to_float(f.get("per_page"), 100))))
    offset = (page - 1) * per_page

    where_sql, params = _build_where(f)
    order_sql = _order_sql(f.get("sort"))

    with _db() as conn:
        cfg = _get_settings(conn)
        filtered_total = conn.execute(f"SELECT COUNT(*) AS c FROM articles {where_sql}", params).fetchone()["c"]
        rows = conn.execute(
            f"SELECT * FROM articles {where_sql} ORDER BY {order_sql} LIMIT ? OFFSET ?",
            params + [per_page, offset],
        ).fetchall()

        sup_rows = conn.execute(
            "SELECT lieferant_nr, COUNT(*) AS cnt FROM articles WHERE lieferant_nr != '' GROUP BY lieferant_nr ORDER BY cnt DESC"
        ).fetchall()
        suppliers = [
            {"nr": r["lieferant_nr"], "label": SUPPLIER_LABELS.get(r["lieferant_nr"], r["lieferant_nr"]), "cnt": r["cnt"]}
            for r in sup_rows
        ]

        sum_row = conn.execute(
            """
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN segment='fast_track' THEN 1 ELSE 0 END) AS fast_track,
                SUM(CASE WHEN segment='bundle_studio' THEN 1 ELSE 0 END) AS bundle_studio,
                SUM(CASE WHEN segment='kein_bild' THEN 1 ELSE 0 END) AS kein_bild,
                SUM(CASE WHEN segment='nogo' THEN 1 ELSE 0 END) AS nogo,
                SUM(CASE WHEN segment='unvollstaendig' THEN 1 ELSE 0 END) AS unvollstaendig,
                SUM(CASE WHEN is_bundle=0 AND eff_laden_vk <= 0 THEN 1 ELSE 0 END) AS no_vk,
                SUM(CASE WHEN in_queue=1 THEN 1 ELSE 0 END) AS in_queue
            FROM articles
            """
        ).fetchone()

    return jsonify({
        "success": True,
        "settings": cfg,
        "filtered_total": filtered_total,
        "page": page,
        "per_page": per_page,
        "suppliers": suppliers,
        "summary": dict(sum_row),
        "articles": [dict(r) for r in rows],
    })


@app.route("/api/settings", methods=["POST"])
def api_settings():
    b = request.get_json(silent=True) or {}
    with _db() as conn:
        for k in DEFAULT_SETTINGS:
            if k in b:
                _set_setting(conn, k, _to_float(b[k], DEFAULT_SETTINGS[k]))
        _recompute_all(conn)
        conn.commit()
        cfg = _get_settings(conn)
    return jsonify({"success": True, "settings": cfg})


@app.route("/api/item/<art_nr>", methods=["POST"])
def api_item(art_nr):
    b = request.get_json(silent=True) or {}
    with _db() as conn:
        row = conn.execute("SELECT * FROM articles WHERE artikel_nr = ?", (art_nr,)).fetchone()
        if not row:
            return jsonify({"success": False, "error": "Artikel nicht gefunden."}), 404
        d = dict(row)
        if "laden_vk" in b:
            d["plan_laden_vk"] = _to_float(b["laden_vk"], 0.0)
        if "konk_unit" in b:
            d["konk_unit"] = _to_float(b["konk_unit"], 0.0)
        if "ebay_qty" in b:
            d["ebay_qty"] = max(1, int(round(_to_float(b["ebay_qty"], 1))))
        if "ebay_vk" in b:
            d["ebay_vk"] = _to_float(b["ebay_vk"], 0.0)
        cfg = _get_settings(conn)
        m = _compute_metrics(d, cfg)
        conn.execute(
            """
            UPDATE articles
            SET plan_laden_vk=?, konk_unit=?, ebay_qty=?, ebay_vk=?,
                calc_laden_vk=?, eff_laden_vk=?, laden_margin_pct=?,
                min_qty=?, eff_ebay_vk=?, ebay_db=?, ebay_db_pct=?, ebay_status=?,
                has_ek=?, has_ean=?, has_clean_img=?, segment=?
            WHERE artikel_nr=?
            """,
            (
                d["plan_laden_vk"], d["konk_unit"], m["ebay_qty"], d["ebay_vk"],
                m["calc_laden_vk"], m["eff_laden_vk"], m["laden_margin_pct"],
                m["min_qty"], m["eff_ebay_vk"], m["ebay_db"], m["ebay_db_pct"], m["ebay_status"],
                m["has_ek"], m["has_ean"], m["has_clean_img"], m["segment"], art_nr,
            ),
        )
        conn.commit()
    return jsonify({"success": True})


@app.route("/api/item/<art_nr>/auto_bundle", methods=["POST"])
def api_item_auto_bundle(art_nr):
    with _db() as conn:
        row = conn.execute("SELECT * FROM articles WHERE artikel_nr = ?", (art_nr,)).fetchone()
        if not row:
            return jsonify({"success": False, "error": "Artikel nicht gefunden."}), 404
        d = dict(row)
        cfg = _get_settings(conn)
        if d["min_qty"] <= 0 or d["konk_unit"] <= 0:
            return jsonify({"success": False, "error": "Kein gültiger Konkurrenzpreis oder bei diesem EK kein rentables Bundle möglich."})
        d["ebay_qty"] = int(d["min_qty"])
        d["ebay_vk"] = round(d["ebay_qty"] * d["konk_unit"] * (1.0 - cfg["ebay_undercut_pct"] / 100.0), 2)
        m = _compute_metrics(d, cfg)
        conn.execute(
            """
            UPDATE articles
            SET ebay_qty=?, ebay_vk=?, eff_ebay_vk=?, ebay_db=?, ebay_db_pct=?, ebay_status=?, segment=?
            WHERE artikel_nr=?
            """,
            (m["ebay_qty"], d["ebay_vk"], m["eff_ebay_vk"], m["ebay_db"], m["ebay_db_pct"], m["ebay_status"], m["segment"], art_nr),
        )
        conn.commit()
    return jsonify({"success": True})


@app.route("/api/mass/calc_laden_vk", methods=["POST"])
def api_mass_calc_laden_vk():
    f = (request.get_json(silent=True) or {}).get("filters") or {}
    where_sql, params = _build_where(f)
    extra = " AND is_bundle = 0 AND ek_net > 0 AND eff_laden_vk <= 0" if where_sql else "WHERE is_bundle = 0 AND ek_net > 0 AND eff_laden_vk <= 0"
    with _db() as conn:
        cfg = _get_settings(conn)
        rows = conn.execute(f"SELECT artikel_nr, ek_net, calc_laden_vk FROM articles {where_sql}{extra}", params).fetchall()
        vat = 1.0 + cfg["vat_pct"] / 100.0
        batch = []
        for r in rows:
            vk = r["calc_laden_vk"] if r["calc_laden_vk"] > 0 else _calc_laden_vk(r["ek_net"], cfg["laden_spanne_pct"], cfg["laden_min_vk"], cfg["vat_pct"])
            l_net = vk / vat
            margin = round(((l_net - r["ek_net"]) / l_net) * 100.0, 2) if l_net > 0 else 0.0
            batch.append((vk, vk, margin, r["artikel_nr"]))
        conn.executemany(
            "UPDATE articles SET plan_laden_vk=?, eff_laden_vk=?, laden_margin_pct=? WHERE artikel_nr=?",
            batch,
        )
        conn.commit()
    return jsonify({"success": True, "updated": len(batch)})


@app.route("/api/export/laden_vk_csv", methods=["POST"])
def api_export_laden_vk():
    f = (request.get_json(silent=True) or {}).get("filters") or {}
    where_sql, params = _build_where(f)
    order_sql = _order_sql(f.get("sort"))

    with _db() as conn:
        cfg = _get_settings(conn)
        rows = conn.execute(
            f"SELECT artikel_nr, bezeichnung, ek_net, eff_laden_vk, calc_laden_vk FROM articles {where_sql} ORDER BY {order_sql}",
            params,
        ).fetchall()

    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", quoting=csv.QUOTE_ALL)
    writer.writerow(["Artikel-Nr", "Bezeichnung", "Preis: Endkundenpreis"])
    cnt = 0
    for r in rows:
        vk = r["eff_laden_vk"] if r["eff_laden_vk"] > 0 else r["calc_laden_vk"]
        if vk <= 0 and r["ek_net"] > 0:
            vk = _calc_laden_vk(r["ek_net"], cfg["laden_spanne_pct"], cfg["laden_min_vk"], cfg["vat_pct"])
        if vk > 0:
            writer.writerow([r["artikel_nr"], r["bezeichnung"], _fmt_de(vk, 2)])
            cnt += 1

    fname = f"flour_laden_vk_{datetime.now().strftime('%Y%m%d_%H%M')}.csv"
    return Response(
        "\ufeff" + out.getvalue(),
        mimetype="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{fname}"',
            "X-Export-Count": str(cnt),
        },
    )


@app.route("/api/export/ebay_bundles_csv", methods=["POST"])
def api_export_ebay_bundles():
    f = (request.get_json(silent=True) or {}).get("filters") or {}
    where_sql, params = _build_where(f)
    order_sql = _order_sql(f.get("sort"))

    with _db() as conn:
        rows = conn.execute(
            f"SELECT * FROM articles {where_sql} ORDER BY {order_sql}",
            params,
        ).fetchall()

    # GEMINI.md Regel: Bei Neuanlagen Spalte "Artikel-Nr" komplett weglassen!
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", quoting=csv.QUOTE_ALL)
    writer.writerow([
        "Bezeichnung",
        "Hersteller",
        "Herstellernummer",
        "Einkauf Lieferant Nummer 0",
        "Preis: Endkundenpreis",
        "Bundle Artikelnummer: 0",
        "Bundle Menge: 0",
        "Bild 0",
    ])
    cnt = 0
    for r in rows:
        vk = r["eff_ebay_vk"]
        if vk <= 0:
            continue
        qty = max(1, int(r["ebay_qty"] or 1))
        title = f"{qty}x {r['bezeichnung']}" if qty > 1 else r["bezeichnung"]
        bild0 = r["bild0"] if r["has_clean_img"] else ""
        writer.writerow([
            title, r["hersteller"], r["herstellernummer"], r["lieferant_nr"],
            _fmt_de(vk, 2), r["artikel_nr"], str(qty), bild0,
        ])
        cnt += 1

    if cnt == 0:
        return jsonify({"success": False, "error": "Keine Artikel mit eBay-VK im aktiven Filter (erst Konkurrenzpreis/eBay-VK setzen)."}), 400

    fname = f"flour_ebay_bundles_{datetime.now().strftime('%Y%m%d_%H%M')}.csv"
    return Response(
        "\ufeff" + out.getvalue(),
        mimetype="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{fname}"',
            "X-Export-Count": str(cnt),
        },
    )


@app.route("/api/mass/release_top_n", methods=["POST"])
def api_mass_release_top_n():
    b = request.get_json(silent=True) or {}
    f = b.get("filters") or {}
    limit = max(1, min(500, int(_to_float(b.get("limit"), 25))))
    where_sql, params = _build_where(f)
    extra = " AND in_queue = 0 AND has_ek = 1" if where_sql else "WHERE in_queue = 0 AND has_ek = 1"
    order_sql = _order_sql(f.get("sort") or "prio")

    with _db() as conn:
        rows = conn.execute(
            f"SELECT * FROM articles {where_sql}{extra} ORDER BY {order_sql} LIMIT ?",
            params + [limit],
        ).fetchall()

        if not rows:
            return jsonify({"success": False, "error": "Keine weiteren freigebbaren Artikel (mit EK, noch nicht in Warteschlange) im aktuellen Filter."})

        q = _load_queue_file()
        by_q = {str(x.get("artikel_nr")): x for x in q.get("items", []) if x.get("artikel_nr")}
        order = [str(x.get("artikel_nr")) for x in q.get("items", []) if x.get("artikel_nr")]
        now = datetime.now().strftime("%d.%m.%Y %H:%M")

        released_nrs = []
        for r in rows:
            nr = r["artikel_nr"]
            entry = {
                "artikel_nr": nr,
                "bezeichnung": r["bezeichnung"],
                "hersteller": r["hersteller"],
                "ean": r["ean"],
                "ek_net": round(float(r["ek_net"]), 4),
                "ebay_qty": max(1, int(r["ebay_qty"] or 1)),
                "ebay_vk": round(float(r["eff_ebay_vk"] or r["eff_laden_vk"] or r["calc_laden_vk"] or 0.0), 2),
                "konk_unit": round(float(r["konk_unit"] or 0.0), 4),
                "released_at": now,
            }
            if nr not in by_q:
                order.append(nr)
            by_q[nr] = entry
            released_nrs.append((now, nr))

        q["items"] = [by_q[k] for k in order if k in by_q]
        _save_queue_file(q)
        conn.executemany("UPDATE articles SET in_queue = 1, released_at = ? WHERE artikel_nr = ?", released_nrs)
        conn.commit()

    return jsonify({"success": True, "released": len(released_nrs), "total": len(q["items"])})


if __name__ == "__main__":
    sync_flour_csv(force=False)
    app.run(host="0.0.0.0", port=PORT, threaded=True, use_reloader=False)
