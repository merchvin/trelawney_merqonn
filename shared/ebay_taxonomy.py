#!/usr/bin/env python3
"""Kompakter Client für die eBay Taxonomy API (EBAY_DE) mit lokalem JSON-Cache."""

import base64
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

SHARED_DIR = Path(__file__).resolve().parent
CONFIG_DIR = SHARED_DIR / "config"
API_CFG_PATH = CONFIG_DIR / "ebay_api.json"
CACHE_PATH = CONFIG_DIR / "ebay_kategorien.json"

PROD_BASE = "https://api.ebay.com"
SANDBOX_BASE = "https://api.sandbox.ebay.com"
OAUTH_SCOPE = "https://api.ebay.com/oauth/api_scope"

_TOKEN_CACHE = {"token": "", "expires_at": 0.0, "env": ""}

API_CFG_TEMPLATE = {
    "environment": "production",
    "marketplace_id": "EBAY_DE",
    "category_tree_id": "77",
    "client_id": "",
    "client_secret": "",
}


def ensure_api_config():
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    if not API_CFG_PATH.is_file():
        API_CFG_PATH.write_text(
            json.dumps(API_CFG_TEMPLATE, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    cfg = dict(API_CFG_TEMPLATE)
    try:
        cfg.update(json.loads(API_CFG_PATH.read_text(encoding="utf-8")))
    except Exception:
        pass
    return cfg


def load_cache():
    if CACHE_PATH.is_file():
        try:
            data = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("verified", {})
                data.setdefault("blocked", {})
                data.setdefault("suggestions", {})
                return data
        except Exception:
            pass
    return {"verified": {}, "blocked": {}, "suggestions": {}}


def save_cache(data):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CACHE_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(CACHE_PATH)


def normalize_query(title):
    """Bereinigt Produkttitel (Bundle-Vorsaetze, Packungszusaetze, Masse, Bindestriche) fuer die eBay-Kategoriesuche."""
    orig = str(title or "").strip()
    s = orig
    # Bundle-Vorsaetze und Rechnungen entfernen (z. B. "48x ", "= 480 St...")
    s = re.sub(r"^\s*\d+\s*[x×]\s*", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\s*=\s*\d+.*$", "", s)
    # Masse wie "200 x 4,8 mm" oder "50mm x 50m" entfernen
    s = re.sub(r"\b\d+(?:[.,]\d+)?\s*(?:mm|cm|m|ml|l|g|kg)?\s*[x×]\s*\d+(?:[.,]\d+)?\s*(?:mm|cm|m|ml|l|g|kg)(?!\w)", " ", s, flags=re.IGNORECASE)
    # Packungs- und Set-Zusatzphrasen entfernen (z. B. "im 80er Pack", "10er-Pack", "3er Vorteilspack")
    pack_words = r"(?:pack|packung|packungen|packs|set|sets|vorteilspack|sparpack|vorratspack|grosspackung|großpackung|blister|blisterkarte|sb-karte|beutel|box|karton|display|tüte|tuete|ve|bundle)"
    s = re.sub(r"\b(?:im|in|als|je|pro|mit|à|á)\s+\d+\s*-?\s*er\b(?:\s*-?\s*" + pack_words + r")?", " ", s, flags=re.IGNORECASE)
    s = re.sub(r"\b\d+\s*-?\s*er\s*-?\s*" + pack_words + r"(?!\w)", " ", s, flags=re.IGNORECASE)
    # Stueckzahl- und Einheitsangaben entfernen (z. B. "80 Stück", "480 Stk.", "12-teilig", "250 ml")
    s = re.sub(r"\b\d+(?:[.,]\d+)?\s*-?\s*(?:stück|stueck|stk\.?|st\.|tlg\.?|teilig|teile|pack|packung|packungen|packs|set|sets|paar|paare|rollen?|blatt|bögen|boegen|beutel|karton|display|blister|ve|mm|cm|m|ml|l|g|kg)(?!\w)", " ", s, flags=re.IGNORECASE)
    s = re.sub(r"\b(?:im|in|als|je|pro|auf)\s+(?:pack|packung|set|vorteilspack|sparpack|vorratspack|großpackung|grosspackung|blister|blisterkarte|sb-karte|karte|rolle|beutel|box|karton|display|ve|bundle)(?!\w)", " ", s, flags=re.IGNORECASE)
    s = re.sub(r"\b(?:stück|stueck|stk\.?|vorteilspack|sparpack|vorratspack|großpackung|grosspackung|einzelpack|packung|packs|pack)(?!\w)", " ", s, flags=re.IGNORECASE)
    # Bindestriche, Schraegstriche, Klammern und Satzzeichen durch Leerzeichen ersetzen
    s = re.sub(r"[-–—_/\\,;:()\[\]{}|]+", " ", s)
    # Mehrfach-Leerzeichen und fuehrende/abschliessende Fuellwoerter bereinigen
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"^(?:(?:im|in|mit|für|fuer|und|oder|aus|von|zu|am|an|je|pro|auf)\s+)+", "", s, flags=re.IGNORECASE)
    s = re.sub(r"(?:\s+(?:im|in|mit|für|fuer|und|oder|aus|von|zu|am|an|je|pro|auf|x|×))+$", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\s+", " ", s).strip()
    # Fallback, falls nach dem Bereinigen nichts uebrig bleibt
    if not s:
        s = re.sub(r"[-–—_/]+", " ", re.sub(r"^\s*\d+\s*[x×]\s*", "", orig, flags=re.IGNORECASE))
        s = re.sub(r"\s+", " ", s).strip()
    return s


def _base_url(cfg):
    return SANDBOX_BASE if str(cfg.get("environment", "")).lower() == "sandbox" else PROD_BASE


def get_app_token(cfg=None):
    cfg = cfg or ensure_api_config()
    env = str(cfg.get("environment", "production")).lower()
    now = time.time()
    if _TOKEN_CACHE["token"] and _TOKEN_CACHE["env"] == env and now < _TOKEN_CACHE["expires_at"]:
        return _TOKEN_CACHE["token"]

    cid = str(cfg.get("client_id") or "").strip()
    csec = str(cfg.get("client_secret") or "").strip()
    if not cid or not csec:
        raise RuntimeError(
            f"eBay API-Zugangsdaten fehlen. Bitte client_id und client_secret in {API_CFG_PATH} eintragen."
        )

    basic = base64.b64encode(f"{cid}:{csec}".encode("utf-8")).decode("ascii")
    body = urllib.parse.urlencode({
        "grant_type": "client_credentials",
        "scope": OAUTH_SCOPE,
    }).encode("utf-8")

    req = urllib.request.Request(
        f"{_base_url(cfg)}/identity/v1/oauth2/token",
        data=body,
        headers={
            "Authorization": f"Basic {basic}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:240]
        raise RuntimeError(f"eBay OAuth HTTP {exc.code}: {detail}") from exc

    token = payload.get("access_token") or ""
    if not token:
        raise RuntimeError("eBay OAuth lieferte keinen access_token.")
    ttl = max(60, int(payload.get("expires_in") or 7200) - 60)
    _TOKEN_CACHE.update({"token": token, "expires_at": now + ttl, "env": env})
    return token


def _api_get(path, cfg):
    token = get_app_token(cfg)
    req = urllib.request.Request(
        f"{_base_url(cfg)}{path}",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "Accept-Language": "de-DE",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:240]
        raise RuntimeError(f"eBay Taxonomy HTTP {exc.code}: {detail}") from exc


def _build_path(suggestion):
    ancestors = sorted(
        suggestion.get("categoryTreeNodeAncestors") or [],
        key=lambda a: int(a.get("categoryTreeNodeLevel") or 0),
    )
    parts = [a.get("categoryName", "") for a in ancestors if a.get("categoryName")]
    cat = suggestion.get("category") or {}
    if cat.get("categoryName"):
        parts.append(cat["categoryName"])
    return " > ".join(parts)


def suggest_category(title, force_refresh=False, top_n=5):
    """
    Ermittelt passende eBay.de Leaf-Kategorien für einen Artikeltitel.
    Nutzt zuerst den Cache in ebay_kategorien.json und filtert gesperrte IDs aus.
    """
    clean_q = normalize_query(title)
    if not clean_q:
        return {"query": "", "best_id": "", "best_path": "", "candidates": [], "from_cache": False}

    cache_key = clean_q.lower()
    cache = load_cache()
    blocked = set(cache.get("blocked", {}).keys())

    # 1. Zuerst im lokalen Cache nachsehen
    cached = cache.get("suggestions", {}).get(cache_key)
    if cached and not force_refresh:
        valid = [c for c in cached.get("candidates", []) if str(c.get("id")) not in blocked]
        if valid:
            return {
                "query": clean_q,
                "best_id": valid[0]["id"],
                "best_path": valid[0]["path"],
                "candidates": valid[:top_n],
                "from_cache": True,
            }

    # 2. eBay Taxonomy API (getCategorySuggestions liefert ausschließlich Leaf-Kategorien)
    cfg = ensure_api_config()
    tree_id = str(cfg.get("category_tree_id") or "77").strip()
    q_enc = urllib.parse.quote(clean_q, safe="")
    raw = _api_get(f"/commerce/taxonomy/v1/category_tree/{tree_id}/get_category_suggestions?q={q_enc}", cfg)

    candidates = []
    for item in raw.get("categorySuggestions") or []:
        cat = item.get("category") or {}
        cid = str(cat.get("categoryId") or "").strip()
        if not cid or cid in blocked:
            continue
        candidates.append({
            "id": cid,
            "name": cat.get("categoryName") or "",
            "path": _build_path(item),
            "level": int(item.get("categoryTreeNodeLevel") or 0),
        })
        if len(candidates) >= top_n:
            break

    entry = {
        "query": clean_q,
        "best_id": candidates[0]["id"] if candidates else "",
        "best_path": candidates[0]["path"] if candidates else "",
        "candidates": candidates,
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }
    cache["suggestions"][cache_key] = entry
    save_cache(cache)

    return {**entry, "from_cache": False}


def get_required_aspects(category_id):
    """Gibt die Pflicht-Artikelmerkmale (Required Aspects) für eine Leaf-Kategorie zurück."""
    cid = str(category_id or "").strip()
    if not cid:
        return []
    cfg = ensure_api_config()
    tree_id = str(cfg.get("category_tree_id") or "77").strip()
    raw = _api_get(
        f"/commerce/taxonomy/v1/category_tree/{tree_id}/get_item_aspects_for_category?category_id={urllib.parse.quote(cid)}",
        cfg,
    )
    required = []
    for asp in raw.get("aspects") or []:
        if (asp.get("aspectConstraint") or {}).get("aspectRequired"):
            required.append(asp.get("localizedAspectName") or "")
    return [x for x in required if x]


def mark_blocked(category_id, reason=""):
    """Sperrt eine abgelehnte Kategorie-ID (z. B. nach eBay-Fehler 87 oder 107)."""
    cid = str(category_id or "").strip()
    if not cid:
        return
    cache = load_cache()
    cache["blocked"][cid] = {
        "reason": reason or "Von eBay abgelehnt",
        "updated_at": datetime.now().strftime("%Y-%m-%d"),
    }
    save_cache(cache)


if __name__ == "__main__":
    ensure_api_config()
    if len(sys.argv) < 2:
        print(f"Konfiguration liegt unter: {API_CFG_PATH}")
        print(f"Cache liegt unter:         {CACHE_PATH}")
        print('Aufruf: python3 ~/trelawney/shared/ebay_taxonomy.py "48x Heftzwecken im 80er Pack"')
        sys.exit(0)

    query = " ".join(sys.argv[1:])
    res = suggest_category(query)
    print(f"Suche: {res['query']} ({'Cache' if res['from_cache'] else 'eBay API'})")
    for idx, c in enumerate(res["candidates"], 1):
        print(f"  {idx}. [{c['id']}] {c['path']}")
