import argparse, base64, hashlib, html as _html, json, math, re, shutil, sys, time
import urllib.error, urllib.parse, urllib.request, xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
SHARED_DIR = BASE_DIR / "shared"
CONFIG_DIR = SHARED_DIR / "config"
ARTICLES_DIR = SHARED_DIR / "articles"
BACKUP_DIR = SHARED_DIR / "csv_backups" / "ebay_desc_backups"

API_CFG_PATH = CONFIG_DIR / "ebay_api.json"
CAROUSEL_CFG_PATH = CONFIG_DIR / "carousel.json"
TEMPLATE_PATH = SHARED_DIR / "templates" / "ebay_carousel.html"
STATE_PATH = CONFIG_DIR / "carousel_sync_state.json"

NS = {"e": "urn:ebay:apis:eBLBaseComponents"}
TRADING_URL = "https://api.ebay.com/ws/api.dll"
TOKEN_URL = "https://api.ebay.com/identity/v1/oauth2/token"
SITE_ID = "77"
COMPAT_LEVEL = "1271"

MARKER_START = "<!-- TQ_CAROUSEL_START -->"
MARKER_END = "<!-- TQ_CAROUSEL_END -->"


def _now_ts():
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def _load_json(path, default):
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _save_json(path, data, backup=False, mode=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    if backup and path.is_file():
        shutil.copy2(path, path.with_name(path.name + ".bak_" + _now_ts()))
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if mode is not None:
        path.chmod(mode)


def _clean_url(url):
    u = str(url or "").strip()
    return u.split("](", 1)[0].strip() if "](" in u else u


def _short_label(title, max_len=28):
    t = re.sub(r"\s+", " ", str(title or "").strip())
    if len(t) <= max_len:
        return t
    cut = t[:max_len].rsplit(" ", 1)[0]
    return (cut if len(cut) >= 10 else t[:max_len - 1]).rstrip(",;-/") + "…"


def _escape_cdata(text):
    return str(text or "").replace("]]>", "]]]]><![CDATA[>")


def _minify_html(raw_html):
    return re.sub(r"\s*\r?\n\s*", " ", str(raw_html or "")).strip()


def _refresh_access_token(api_cfg):
    cid = str(api_cfg.get("client_id") or "").strip()
    csec = str(api_cfg.get("client_secret") or "").strip()
    rtok = str(api_cfg.get("refresh_token") or "").strip()
    if not cid or not csec or not rtok:
        raise RuntimeError("client_id, client_secret oder refresh_token fehlt in ebay_api.json.")
    auth = base64.b64encode((cid + ":" + csec).encode("utf-8")).decode("ascii")
    body = urllib.parse.urlencode({"grant_type": "refresh_token", "refresh_token": rtok}).encode("utf-8")
    req = urllib.request.Request(
        TOKEN_URL, data=body, method="POST",
        headers={"Authorization": "Basic " + auth, "Content-Type": "application/x-www-form-urlencoded"},
    )
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError("OAuth-Refresh HTTP " + str(exc.code) + ": " + exc.read().decode("utf-8", errors="ignore")[:300])
    at = str(data.get("access_token") or "").strip()
    if not at:
        raise RuntimeError("Kein access_token in OAuth-Antwort.")
    return at


def _trading_call(call_name, xml_body, access_token):
    req = urllib.request.Request(
        TRADING_URL, data=xml_body.encode("utf-8"), method="POST",
        headers={
            "X-EBAY-API-SITEID": SITE_ID,
            "X-EBAY-API-COMPATIBILITY-LEVEL": COMPAT_LEVEL,
            "X-EBAY-API-CALL-NAME": call_name,
            "X-EBAY-API-IAF-TOKEN": access_token,
            "Content-Type": "text/xml; charset=utf-8",
        },
    )
    with urllib.request.urlopen(req, timeout=35) as resp:
        root = ET.fromstring(resp.read())
    ack = root.findtext("e:Ack", default="", namespaces=NS)
    errors = [{
        "code": e.findtext("e:ErrorCode", default="", namespaces=NS),
        "severity": e.findtext("e:SeverityCode", default="", namespaces=NS),
        "short": e.findtext("e:ShortMessage", default="", namespaces=NS),
        "long": e.findtext("e:LongMessage", default="", namespaces=NS),
    } for e in root.findall("e:Errors", NS)]
    return root, ack, errors


def fetch_all_active_listings(access_token, per_page=100):
    listings, page, total_pages = [], 1, 1
    while page <= total_pages:
        xml_body = (
            "<?xml version=\"1.0\" encoding=\"utf-8\"?>"
            "<GetMyeBaySellingRequest xmlns=\"urn:ebay:apis:eBLBaseComponents\">"
            "<ActiveList><Include>true</Include>"
            "<Pagination><EntriesPerPage>" + str(per_page) + "</EntriesPerPage>"
            "<PageNumber>" + str(page) + "</PageNumber></Pagination>"
            "</ActiveList><DetailLevel>ReturnSummary</DetailLevel></GetMyeBaySellingRequest>"
        )
        root, ack, errors = _trading_call("GetMyeBaySelling", xml_body, access_token)
        if ack not in ("Success", "Warning"):
            raise RuntimeError("GetMyeBaySelling Fehler (" + ack + "): " + str(errors))
        pag = root.find("e:ActiveList/e:PaginationResult", NS)
        if pag is not None:
            try:
                total_pages = max(1, int(pag.findtext("e:TotalNumberOfPages", default="1", namespaces=NS)))
            except ValueError:
                total_pages = 1
        for it in root.findall("e:ActiveList/e:ItemArray/e:Item", NS):
            iid = it.findtext("e:ItemID", default="", namespaces=NS).strip()
            if not iid:
                continue
            view_url = it.findtext("e:ListingDetails/e:ViewItemURL", default="", namespaces=NS).strip() or ("https://www.ebay.de/itm/" + iid)
            price = it.find("e:SellingStatus/e:CurrentPrice", NS)
            listings.append({
                "price": price.text if price is not None and price.get("currencyID") == "EUR" else None,
                "available": it.findtext("e:QuantityAvailable", namespaces=NS),
                "shipping": it.findtext("e:ShippingDetails/e:ShippingServiceOptions/e:ShippingServiceCost", namespaces=NS),
                "profile": it.findtext("e:SellerProfiles/e:SellerShippingProfile/e:ShippingProfileName", default="", namespaces=NS),
                "item_id": iid,
                "sku": it.findtext("e:SKU", default="", namespaces=NS).strip(),
                "title": it.findtext("e:Title", default="", namespaces=NS).strip(),
                "listing_type": it.findtext("e:ListingType", default="FixedPriceItem", namespaces=NS).strip() or "FixedPriceItem",
                "gallery_url": it.findtext("e:PictureDetails/e:GalleryURL", default="", namespaces=NS).strip(),
                "ebay_url": view_url,
            })
        page += 1
    return list({row["item_id"]: row for row in listings}.values())


def fetch_item_details(access_token, item_id):
    xml_body = (
        "<?xml version=\"1.0\" encoding=\"utf-8\"?>"
        "<GetItemRequest xmlns=\"urn:ebay:apis:eBLBaseComponents\">"
        "<ItemID>" + _html.escape(str(item_id)) + "</ItemID>"
        "<DetailLevel>ReturnAll</DetailLevel><IncludeItemSpecifics>false</IncludeItemSpecifics>"
        "</GetItemRequest>"
    )
    root, ack, errors = _trading_call("GetItem", xml_body, access_token)
    if ack not in ("Success", "Warning"):
        raise RuntimeError("GetItem " + str(item_id) + " (" + ack + "): " + str(errors))
    it = root.find("e:Item", NS)
    if it is None:
        return {"description": "", "picture_urls": [], "listing_type": "FixedPriceItem", "sku": ""}
    pics = [(p.text or "").strip() for p in it.findall("e:PictureDetails/e:PictureURL", NS) if (p.text or "").strip()]
    gal = it.findtext("e:PictureDetails/e:GalleryURL", default="", namespaces=NS).strip()
    if not pics and gal:
        pics.append(gal)
    return {
        "description": it.findtext("e:Description", default="", namespaces=NS),
        "picture_urls": pics,
        "listing_type": it.findtext("e:ListingType", default="FixedPriceItem", namespaces=NS).strip(),
        "sku": it.findtext("e:SKU", default="", namespaces=NS).strip(),
    }


def revise_item_description(access_token, item_id, new_html, listing_type="FixedPriceItem"):
    call_name = "ReviseFixedPriceItem" if listing_type == "FixedPriceItem" else "ReviseItem"
    req_tag = call_name + "Request"
    xml_body = (
        "<?xml version=\"1.0\" encoding=\"utf-8\"?>"
        "<" + req_tag + " xmlns=\"urn:ebay:apis:eBLBaseComponents\">"
        "<Item><ItemID>" + _html.escape(str(item_id)) + "</ItemID>"
        "<Description><![CDATA[" + _escape_cdata(new_html) + "]]></Description>"
        "</Item></" + req_tag + ">"
    )
    _, ack, errors = _trading_call(call_name, xml_body, access_token)
    return ack, errors


def _local_meta(sku):
    return _load_json(ARTICLES_DIR / str(sku) / "meta.json", {}) if sku else {}


def _best_image_for_listing(listing, media_base, existing_entry=None):
    if existing_entry and str(existing_entry.get("image_url") or "").strip():
        return str(existing_entry["image_url"]).strip()
    sku = listing.get("sku") or ""
    if sku:
        art_dir = ARTICLES_DIR / sku
        for name in ("01.webp", "01.jpg", "01.png"):
            if (art_dir / name).is_file():
                return media_base.rstrip("/") + "/" + sku + "/" + name
    if listing.get("gallery_url"):
        return listing["gallery_url"]
    return (media_base.rstrip("/") + "/" + sku + "/01.webp") if sku else ""


def build_synced_carousel_cfg(current_cfg, active_listings, include_legacy=True):
    media_base = str(current_cfg.get("media_base_url") or "https://trelawney-group.com/media").rstrip("/")
    by_item_id, by_sku = {}, {}
    for it in (current_cfg.get("items") or []):
        if not isinstance(it, dict):
            continue
        m = re.search(r"/itm/(?:[^/]+/)?(\d{9,})", _clean_url(it.get("ebay_url")))
        if m:
            by_item_id[m.group(1)] = it
        sku = str(it.get("artikel_nr") or "").strip()
        if sku:
            by_sku[sku] = it
    new_items = []
    for row in sorted(active_listings, key=lambda x: (0 if x.get("sku") else 1, str(x.get("sku") or ""), x["item_id"])):
        if not include_legacy and not row.get("sku"):
            continue
        old = by_item_id.get(row["item_id"]) or (by_sku.get(row["sku"]) if row.get("sku") else None)
        img = _best_image_for_listing(row, media_base, old)
        if not img:
            continue
        new_items.append({
            "artikel_nr": row.get("sku") or "",
            "item_id": row["item_id"],
            "label": str((old or {}).get("label") or "").strip() or _short_label(row.get("title") or ""),
            "image_url": img,
            "ebay_url": "https://www.ebay.de/itm/" + row["item_id"],
        })
    out = dict(current_cfg)
    out.setdefault("mode", "fill_shop")
    out.setdefault("shop_url", "https://www.ebay.de/")
    out.setdefault("subtitle", "Weitere Angebote aus unserem Shop – zum Ansehen einfach anklicken")
    out["media_base_url"] = media_base
    out["items"] = new_items
    out["synced_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return out


def refresh_local_pool(active_listings):
    """Update only the local preview/export pool, never published descriptions."""
    import os
    from tempfile import NamedTemporaryFile

    current = json.loads(CAROUSEL_CFG_PATH.read_text(encoding="utf-8"))
    updated = build_synced_carousel_cfg(current, active_listings)
    with NamedTemporaryFile("w", dir=CONFIG_DIR, encoding="utf-8", delete=False) as tmp:
        json.dump(updated, tmp, ensure_ascii=False, indent=2)
        tmp.write("\n")
    os.replace(tmp.name, CAROUSEL_CFG_PATH)


def render_description(body_html, current_sku=""):
    """Build the eBay template once while keeping the editable body independent."""
    cfg = json.loads(CAROUSEL_CFG_PATH.read_text(encoding="utf-8"))
    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    block = render_carousel_block(cfg, current_sku=current_sku)
    if not block:
        block = render_carousel_block(dict(cfg, mode="fill_shop"), current_sku=current_sku)
    body = (body_html or "").strip()
    if _find_div_span(body, "mq-wrap"):
        span = _find_div_span(body, "mq-desc")
        if span:
            content = body[span[0]:span[1]]
            body = content[content.index(">")+1:content.lower().rindex("</div>")].strip()
            body = re.sub(r"^<!-- Hier fügt der Trelawney Hub .*?-->\s*", "", body)
    return _minify_html(template.replace("{{KARUSSELL_BLOCK}}", block)
                        .replace("{{ONLINE_BESCHREIBUNG}}", body))


def _select_carousel_items(all_items, current_item_id="", current_sku="", max_slots=12):
    pool = []
    for it in all_items:
        if not isinstance(it, dict):
            continue
        url = _clean_url(it.get("ebay_url"))
        img = str(it.get("image_url") or "").strip()
        if not url or not img:
            continue
        iid = str(it.get("item_id") or "").strip()
        if not iid:
            m = re.search(r"/itm/(?:[^/]+/)?(\d{9,})", url)
            iid = m.group(1) if m else ""
        sku = str(it.get("artikel_nr") or "").strip()
        if (current_item_id and iid == str(current_item_id)) or (current_sku and sku and sku == str(current_sku)):
            continue
        pool.append({"kind": "item", "item_id": iid, "artikel_nr": sku, "image_url": img, "ebay_url": url, "label": str(it.get("label") or "").strip()})
    if len(pool) <= max_slots:
        return pool
    sku_items = [x for x in pool if x["artikel_nr"]]
    legacy_items = [x for x in pool if not x["artikel_nr"]]
    offset = int(hashlib.sha256(str(current_item_id or current_sku or "0").encode("utf-8")).hexdigest()[:8], 16)
    chosen = []
    if sku_items:
        rot_s = sku_items[offset % len(sku_items):] + sku_items[:offset % len(sku_items)]
        chosen.extend(rot_s[:max_slots])
    rem = max_slots - len(chosen)
    if rem > 0 and legacy_items:
        step = max(1, len(legacy_items) // rem)
        idx, used = offset % len(legacy_items), set()
        while len(chosen) < max_slots and len(used) < len(legacy_items):
            if idx not in used:
                chosen.append(legacy_items[idx])
                used.add(idx)
            idx = (idx + step) % len(legacy_items)
            while idx in used and len(used) < len(legacy_items):
                idx = (idx + 1) % len(legacy_items)
    return chosen


def render_carousel_block(cfg, current_item_id="", current_sku="", max_slots_override=None):
    mode = str(cfg.get("mode") or "fill_shop").strip().lower()
    if mode == "off":
        return ""
    shop_url = _clean_url(cfg.get("shop_url") or "https://www.ebay.de/")
    subtitle = str(cfg.get("subtitle") or "").strip()
    max_slots = max(9, min(12, int(max_slots_override or cfg.get("max_slots") or 12)))
    valid_items = _select_carousel_items(cfg.get("items") or [], current_item_id, current_sku, max_slots)
    if not valid_items and mode != "fill_shop":
        return ""
    n_slots = max(9, min(max_slots, len(valid_items)))
    if mode == "repeat" and valid_items:
        slots = [valid_items[i % len(valid_items)] for i in range(n_slots)]
    else:
        slots = [{"kind": "shop", "ebay_url": shop_url}] * n_slots
        if valid_items:
            step, used = n_slots / len(valid_items), set()
            for idx, it in enumerate(valid_items[:n_slots]):
                pos = int(round(idx * step)) % n_slots
                while pos in used:
                    pos = (pos + 1) % n_slots
                slots[pos] = it
                used.add(pos)
    angle_step = 360.0 / n_slots
    radius = int(round((176.0 / 2.0) / math.tan(math.pi / n_slots))) + 24
    cards = []
    for i, sl in enumerate(slots):
        deg = round(i * angle_step, 2)
        tr_f = "transform: rotateY(" + str(deg) + "deg) translateZ(" + str(radius) + "px);"
        tr_b = "transform: rotateY(" + str(deg) + "deg) translateZ(" + str(radius) + "px) rotateY(180deg);"
        href = _html.escape(sl["ebay_url"], quote=True)
        if sl["kind"] == "item":
            img_esc = _html.escape(sl["image_url"], quote=True)
            lbl_esc = _html.escape(sl["label"])
            lbl_html = ("<span class=\"mq-label\">" + lbl_esc + "</span>") if lbl_esc else ""
            inner = "<span class=\"mq-inner\"><img src=\"" + img_esc + "\" alt=\"" + lbl_esc + "\">" + lbl_html + "</span>"
        else:
            inner = "<span class=\"mq-inner mq-shop-card\"><span class=\"mq-shop-brand\">MerQonn</span><span class=\"mq-shop-cta\">Weitere Angebote im Shop entdecken</span></span>"
        cards.append("<a class=\"mq-slide\" href=\"" + href + "\" target=\"_blank\" rel=\"noopener\" style=\"" + tr_f + "\">" + inner + "</a>")
        cards.append("<div class=\"mq-back\" style=\"" + tr_b + "\"></div>")
    sub_html = ("<div class=\"mq-subtitle\">" + _html.escape(subtitle) + "</div>") if subtitle else ""
    return MARKER_START + sub_html + "<div class=\"mq-stage\"><div class=\"mq-carousel\"><div class=\"mq-ring\">" + "".join(cards) + "</div></div></div>" + MARKER_END


def _find_div_span(html_text, class_name):
    q = "[" + chr(34) + chr(39) + "]"
    nq = "[^" + chr(34) + chr(39) + "]"
    pat = re.compile(r"<div\b[^>]*class\s*=\s*" + q + nq + r"*\b" + re.escape(class_name) + r"\b" + nq + r"*" + q + r"[^>]*>", re.I)
    m = pat.search(html_text)
    if not m:
        return None
    depth = 1
    for tm in re.compile(r"<(/?)div\b[^>]*>", re.I).finditer(html_text, m.end()):
        depth += -1 if tm.group(1) == "/" else 1
        if depth == 0:
            return m.start(), tm.end()
    return None


def update_description_with_carousel(existing_html, karussell_block, template_html, wrap_legacy=False, local_body=""):
    if local_body:
        return _minify_html(template_html.replace("{{KARUSSELL_BLOCK}}", karussell_block).replace("{{ONLINE_BESCHREIBUNG}}", local_body)), "local_meta"
    cur = str(existing_html or "")
    if MARKER_START in cur and MARKER_END in cur:
        s_idx = cur.index(MARKER_START)
        e_idx = cur.index(MARKER_END, s_idx) + len(MARKER_END)
        return _minify_html(cur[:s_idx] + karussell_block + cur[e_idx:]), "marker_replaced"
    stage_span = _find_div_span(cur, "mq-stage")
    if stage_span is not None:
        head, tail = cur[:stage_span[0]], cur[stage_span[1]:]
        sub_span = _find_div_span(head, "mq-subtitle")
        if sub_span is not None and not head[sub_span[1]:].strip():
            head = head[:sub_span[0]]
        return _minify_html(head + karussell_block + tail), "stage_replaced"
    if wrap_legacy:
        return _minify_html(template_html.replace("{{KARUSSELL_BLOCK}}", karussell_block).replace("{{ONLINE_BESCHREIBUNG}}", cur.strip())), "legacy_wrapped"
    return None, "skipped_no_carousel"


def _hash_text(text):
    return hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()[:16]


def main(argv=None):
    ap = argparse.ArgumentParser(description="Trelawney eBay 3D-Karussell Sync")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--write-config", action="store_true")
    ap.add_argument("--only-sku", default="")
    ap.add_argument("--only-item", default="")
    ap.add_argument("--only-sku-items", action="store_true")
    ap.add_argument("--include-legacy", action="store_true")
    ap.add_argument("--wrap-legacy", action="store_true")
    ap.add_argument("--inspect-html", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--max-slots", type=int, default=0)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--delay", type=float, default=0.35)
    args = ap.parse_args(argv)

    api_cfg = _load_json(API_CFG_PATH, {})
    carousel_cfg = _load_json(CAROUSEL_CFG_PATH, {})
    if not TEMPLATE_PATH.is_file():
        sys.exit("Template fehlt: " + str(TEMPLATE_PATH))
    template_html = TEMPLATE_PATH.read_text(encoding="utf-8")
    state = _load_json(STATE_PATH, {"items": {}})
    if not isinstance(state.get("items"), dict):
        state = {"items": {}}

    access_token = _refresh_access_token(api_cfg)
    active = fetch_all_active_listings(access_token)
    with_sku = [x for x in active if x.get("sku")]
    without_sku = [x for x in active if not x.get("sku")]
    with_gal = sum(1 for x in active if x.get("gallery_url"))
    print("Aktive eBay-Angebote gesamt:", len(active), "| mit SKU:", len(with_sku), "| ohne SKU:", len(without_sku), "| mit GalleryURL:", with_gal)
    if with_sku:
        print("Angebote mit SKU:")
        for row in sorted(with_sku, key=lambda r: r["sku"]):
            print("  - SKU=" + row["sku"] + " | ItemID=" + row["item_id"] + " | " + row["title"][:65])
    else:
        print("  (Keine Angebote mit SKU gefunden.)")

    synced_cfg = build_synced_carousel_cfg(carousel_cfg, active, include_legacy=(not args.only_sku_items))
    print("Karussell-Pool nach Abgleich:", len(synced_cfg.get("items") or []), "Angebote")
    if args.write_config or args.apply:
        _save_json(CAROUSEL_CFG_PATH, synced_cfg, backup=True)
        print("✓ carousel.json aktualisiert (Backup angelegt).")
    else:
        print("  (Dry-Run: carousel.json nicht veraendert. Mit --write-config speichern.)")

    only_skus = {s.strip() for s in args.only_sku.split(",") if s.strip()}
    only_items = {s.strip() for s in args.only_item.split(",") if s.strip()}
    targets = []
    for row in active:
        if only_skus and row.get("sku") not in only_skus:
            continue
        if only_items and row["item_id"] not in only_items:
            continue
        if not only_skus and not only_items and not row.get("sku") and not (args.include_legacy or args.wrap_legacy):
            continue
        targets.append(row)

    print("Ziel-Angebote fuer Check/Update:", len(targets))
    if not args.apply and not args.inspect_html:
        print("Dry-Run beendet. Nutze --inspect-html zum Pruefen oder --apply zum Aktualisieren.")
        return 0

    updated = skipped = failed = 0
    for row in targets:
        if args.limit > 0 and updated >= args.limit:
            print("Limit erreicht (" + str(args.limit) + ").")
            break
        iid, sku = row["item_id"], row.get("sku") or ""
        kblock = render_carousel_block(synced_cfg, iid, sku, args.max_slots or None)
        k_hash = _hash_text(kblock)
        local_body = str(_local_meta(sku).get("html") or "").strip()
        prev = state["items"].get(iid) or {}
        if args.apply and not args.force and prev.get("carousel_hash") == k_hash and prev.get("body_hash") == _hash_text(local_body):
            skipped += 1
            continue
        try:
            details = fetch_item_details(access_token, iid)
            new_html, mode_used = update_description_with_carousel(details["description"], kblock, template_html, args.wrap_legacy, local_body)
            if new_html is None:
                print("  [SKIP] ItemID=" + iid + " | SKU=" + sku + " -> kein Karussell im HTML")
                skipped += 1
                continue
            if not args.apply:
                print("  [PLAN] ItemID=" + iid + " | SKU=" + sku + " | Modus=" + mode_used + " | Groesse=" + str(len(new_html)) + " Bytes")
                continue
            BACKUP_DIR.mkdir(parents=True, exist_ok=True)
            (BACKUP_DIR / (iid + "_" + _now_ts() + ".html")).write_text(details["description"], encoding="utf-8")
            ack, errors = revise_item_description(access_token, iid, new_html, details.get("listing_type") or row.get("listing_type") or "FixedPriceItem")
            if ack in ("Success", "Warning"):
                state["items"][iid] = {"sku": sku, "carousel_hash": k_hash, "body_hash": _hash_text(local_body), "mode": mode_used, "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
                _save_json(STATE_PATH, state)
                updated += 1
                warn_txt = (" (Warnung: " + errors[0]["code"] + ")") if errors else ""
                print("  [OK]   ItemID=" + iid + " | SKU=" + sku + " | " + ack + warn_txt + " | Modus=" + mode_used)
            else:
                failed += 1
                print("  [ERR]  ItemID=" + iid + " | SKU=" + sku + " | " + ack + " | " + "; ".join(e["code"] + ": " + e["short"] for e in errors))
            if args.delay > 0:
                time.sleep(args.delay)
        except Exception as exc:
            failed += 1
            print("  [ERR]  ItemID=" + iid + " | SKU=" + sku + " | " + str(exc))
    print("Ergebnis -> aktualisiert:", updated, "| uebersprungen:", skipped, "| fehlerhaft:", failed)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
