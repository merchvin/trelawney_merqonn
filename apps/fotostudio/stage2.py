import csv
import hashlib
import sys
import subprocess
import io
import json
import os
import re
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path

from flask import Response, jsonify, request, send_file
from PIL import Image

import gemini_studio
import uploader
import supplier_media as media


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


def register_stage2(app, SHARED_DIR, ARTICLES_DIR, CONFIG_DIR, FLOUR_CSV, UPLOAD_CONFIG_PATH):
    if str(SHARED_DIR) not in sys.path:
        sys.path.insert(0, str(SHARED_DIR))
    from ebay_carousel_sync import render_description
    from pica_catalog import proposal

    catalog_path = SHARED_DIR / "catalogs" / "pica" / "Katalog-DE_EN_FR.pdf"

    @app.get("/api/pica/catalog.pdf")
    def catalog_pdf():
        return send_file(catalog_path, mimetype="application/pdf")

    @app.get("/api/article/catalog/<art_nr>")
    def catalog_proposal(art_nr):
        try:
            data = proposal(_flour_info(_clean_id(art_nr)), catalog_path)
            data["preview"] = render_description(data["html"], _clean_id(art_nr))
            return jsonify(data)
        except ValueError as exc:
            return jsonify(error=str(exc)), 422
        except (OSError, subprocess.SubprocessError):
            return jsonify(error="Pica-PDF oder pdftotext fehlt bzw. kann nicht gelesen werden."), 503

    @app.post("/api/studio/ebay-preview")
    def preview_ebay_description():
        body = request.get_json(silent=True) or {}
        try:
            html = render_description(body.get("html"), str(body.get("artikel_nr") or ""))
        except (OSError, ValueError):
            return jsonify(error="Karussell-Konfiguration oder Vorlage prüfen."), 500
        return jsonify(html=html)

    GEMINI_CFG_PATH = CONFIG_DIR / "gemini_config.json"
    EBAY_CFG_PATH = CONFIG_DIR / "ebay_export.json"
    GPSR_CFG_PATH = CONFIG_DIR / "gpsr_hersteller.json"
    gemini_studio.CONFIG_PATH = GEMINI_CFG_PATH
    gemini_studio.FLOUR_CSV_PATH = FLOUR_CSV

    def _clean_id(raw):
        return re.sub(r"[^a-zA-Z0-9_-]", "", str(raw or "").strip())

    def _article_images(art_nr):
        d = ARTICLES_DIR / art_nr
        if not d.exists():
            return []
        return sorted(
            [p.name for p in d.iterdir() if p.is_file() and re.match(r"^\d+\.webp$", p.name, re.I)]
        )

    def _load_meta(art_nr):
        p = ARTICLES_DIR / art_nr / "meta.json"
        if p.exists():
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {}

    def _save_meta(art_nr, data):
        d = ARTICLES_DIR / art_nr
        d.mkdir(parents=True, exist_ok=True)
        cur = _load_meta(art_nr)
        cur.update(data)
        cur["updated_at"] = datetime.now().strftime("%d.%m.%Y %H:%M")
        (d / "meta.json").write_text(json.dumps(cur, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return cur

    def _load_gpsr_profiles():
        if not GPSR_CFG_PATH.exists():
            GPSR_CFG_PATH.parent.mkdir(parents=True, exist_ok=True)
            GPSR_CFG_PATH.write_text(
                json.dumps(DEFAULT_GPSR_MANUFACTURERS, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            return dict(DEFAULT_GPSR_MANUFACTURERS)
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

    def _load_flour_map():
        by_nr = {}
        if not FLOUR_CSV.exists():
            return by_nr
        raw = FLOUR_CSV.read_text(encoding="utf-8-sig", errors="replace")
        for r in csv.DictReader(io.StringIO(raw), delimiter=";"):
            nr = (r.get("Artikel-Nr") or "").strip()
            if nr:
                by_nr[nr] = r
        return by_nr

    def _flour_info(art_nr, by_nr=None):
        by_nr = by_nr if by_nr is not None else _load_flour_map()
        row = by_nr.get(art_nr) or {}
        base_nr = (row.get("Bundle Artikelnummer: 0") or "").strip()
        base_row = by_nr.get(base_nr) or {} if base_nr else {}
        basis_ean = (base_row.get("EAN") or row.get("EAN") or "").strip()
        vk = (
            row.get("Preis: Endkundenpreis")
            or row.get("VK Brutto")
            or row.get("Verkaufspreis")
            or row.get("Preis")
            or ""
        ).strip()
        hersteller = (row.get("Hersteller") or base_row.get("Hersteller") or "").strip()
        herstellernummer = (row.get("Herstellernummer") or base_row.get("Herstellernummer") or "").strip()
        lieferant_nr = (row.get("Einkauf Lieferant Nummer 0") or base_row.get("Einkauf Lieferant Nummer 0") or "").strip()
        ek_netto = (base_row.get("Einkauf Preis 0") or row.get("Einkauf Preis 0") or "").strip()
        return {
            "artikel_nr": art_nr,
            "bezeichnung": (row.get("Bezeichnung") or "").strip(),
            "hersteller": hersteller,
            "herstellernummer": herstellernummer,
            "lieferant_nr": lieferant_nr,
            "ek_netto": ek_netto,
            "langtext": (row.get("Langtext") or "").strip(),
            "bild0": (row.get("Bild 0") or "").strip(),
            "bundle_menge": (row.get("Bundle Menge: 0") or "").strip(),
            "basis_nr": base_nr,
            "basis_ean": basis_ean,
            "angebot_ean": (row.get("EAN") or "").strip(),
            "vk_brutto": vk,
            "hermes": (row.get("Individualfeld: Hermes-Paket") or "").strip(),
        }

    def _load_ai_cfg():
        cfg = {
            "api_key": "",
            "text_provider": "gemini",
            "image_provider": "gemini",
            "text_model": "gemini-2.5-flash",
            "image_model": "gemini-2.5-flash-image",
            "ollama_url": "http://localhost:11434",
            "ollama_model": "qwen2.5:7b",
            "comfyui_url": "http://localhost:8188",
        }
        if GEMINI_CFG_PATH.exists():
            try:
                saved = json.loads(GEMINI_CFG_PATH.read_text(encoding="utf-8"))
                cfg.update(saved)
            except Exception:
                pass
        return cfg

    def _generate_copy_ollama(cfg, info, extra_notes=""):
        prompt = gemini_studio.build_listing_prompt(info, extra_notes)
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
        return {
            "titel": str(parsed.get("titel") or "")[:80].strip(),
            "html": gemini_studio.render_listing(parsed.get("beschreibung")),
            "ebay_kategorie": str(parsed.get("ebay_kategorie") or "").strip(),
            "ebay_merkmale": str(parsed.get("ebay_merkmale") or "").strip(),
        }

    @app.route("/api/settings/gpsr", methods=["GET", "POST"])
    def api_settings_gpsr():
        if request.method == "GET":
            return jsonify({"success": True, "profiles": _load_gpsr_profiles()})
        b = request.get_json(silent=True) or {}
        key = re.sub(r"[^a-z0-9_-]", "", str(b.get("key") or "").strip().lower())
        if not key:
            return jsonify({"success": False, "error": "Profil-Schluessel fehlt."}), 400
        profiles = _load_gpsr_profiles()
        profiles[key] = {
            "label": str(b.get("label") or b.get("name") or key).strip(),
            "supplier_nrs": [s.strip() for s in str(b.get("supplier_nrs") or "").split(",") if s.strip()],
            "match_brands": [s.strip().lower() for s in str(b.get("match_brands") or "").split(",") if s.strip()],
            "name": str(b.get("name") or "").strip(),
            "address1": str(b.get("address1") or "").strip(),
            "address2": str(b.get("address2") or "").strip(),
            "postal_code": str(b.get("postal_code") or "").strip(),
            "city": str(b.get("city") or "").strip(),
            "country": str(b.get("country") or "DE").strip().upper(),
            "phone": str(b.get("phone") or "").strip(),
            "email": str(b.get("email") or "").strip(),
            "contact_url": str(b.get("contact_url") or "").strip(),
            "responsible_person": b.get("responsible_person") if isinstance(b.get("responsible_person"), dict) else {},
        }
        GPSR_CFG_PATH.write_text(json.dumps(profiles, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return jsonify({"success": True, "profiles": profiles})

    @app.route("/api/settings/ai", methods=["GET", "POST"])
    def api_settings_ai():
        if request.method == "GET":
            cfg = _load_ai_cfg()
            key = cfg.get("api_key", "")
            masked = (key[:6] + "…" + key[-4:]) if len(key) > 12 else ("(gesetzt)" if key else "")
            return jsonify({
                "has_key": bool(key),
                "api_key_masked": masked,
                "text_provider": cfg.get("text_provider", "gemini"),
                "image_provider": cfg.get("image_provider", "gemini"),
                "text_model": cfg.get("text_model", "gemini-2.5-flash"),
                "image_model": cfg.get("image_model", "gemini-2.5-flash-image"),
                "ollama_url": cfg.get("ollama_url", "http://localhost:11434"),
                "ollama_model": cfg.get("ollama_model", "qwen2.5:7b"),
                "comfyui_url": cfg.get("comfyui_url", "http://localhost:8188"),
            })
        b = request.get_json(silent=True) or {}
        cfg = _load_ai_cfg()
        if (b.get("api_key") or "").strip():
            cfg["api_key"] = b["api_key"].strip()
        for k in ("text_provider", "image_provider", "text_model", "image_model", "ollama_url", "ollama_model", "comfyui_url"):
            if k in b and str(b[k]).strip():
                cfg[k] = str(b[k]).strip()
        GEMINI_CFG_PATH.parent.mkdir(parents=True, exist_ok=True)
        GEMINI_CFG_PATH.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        try:
            os.chmod(GEMINI_CFG_PATH, 0o600)
        except OSError:
            pass
        return jsonify({"success": True})

    @app.route("/api/article/meta/<art_nr>", methods=["GET", "POST"])
    def api_article_meta(art_nr):
        art_nr = _clean_id(art_nr)
        if not art_nr:
            return jsonify({"success": False, "error": "Artikel-Nr. fehlt."}), 400
        if request.method == "GET":
            meta = _load_meta(art_nr)
            fl = _flour_info(art_nr)
            profiles = _load_gpsr_profiles()
            auto_gpsr = meta.get("gpsr_key") or _match_gpsr_key(
                meta.get("marke") or fl["hersteller"], fl["lieferant_nr"], profiles
            )
            return jsonify({
                "success": True,
                "meta": meta,
                "flour": fl,
                "images": _article_images(art_nr),
                "gpsr_profiles": profiles,
                "suggested_gpsr_key": auto_gpsr,
            })
        b = request.get_json(silent=True) or {}
        allowed = (
            "titel", "html", "ebay_kategorie", "ebay_merkmale",
            "vk_brutto", "extra_notes", "marke", "herstellernummer", "gpsr_key",
            "ek_netto", "bundle_menge", "konk_stueckpreis", "versand_brutto", "ebay_gebuehr_pct",
        )
        patch = {k: str(b[k]).strip() for k in allowed if k in b}
        if "titel" in patch:
            patch["titel"] = patch["titel"][:80]
        saved = _save_meta(art_nr, patch)
        return jsonify({"success": True, "meta": saved})

    @app.route("/api/article/generate_copy", methods=["POST"])
    def api_generate_copy():
        b = request.get_json(silent=True) or {}
        art_nr = _clean_id(b.get("artikel_nr"))
        extra_notes = str(b.get("extra_notes") or "").strip()
        if not art_nr:
            return jsonify({"success": False, "error": "Keine Artikel-Nr. gewählt."}), 400
        info = _flour_info(art_nr)
        if b.get("vk_brutto"):
            info["vk_brutto"] = str(b["vk_brutto"]).strip()
        if b.get("marke"):
            info["hersteller"] = str(b["marke"]).strip()
        if b.get("herstellernummer"):
            info["herstellernummer"] = str(b["herstellernummer"]).strip()
        cfg = _load_ai_cfg()
        try:
            if cfg.get("text_provider") == "ollama":
                res = _generate_copy_ollama(cfg, info, extra_notes)
            else:
                imgs = _article_images(art_nr)
                img_bytes = None
                if imgs:
                    img_path = ARTICLES_DIR / art_nr / imgs[0]
                    buf = io.BytesIO()
                    Image.open(img_path).convert("RGB").save(buf, format="JPEG", quality=88)
                    img_bytes = buf.getvalue()
                res = gemini_studio.generate_listing_copy(
                    img_bytes=img_bytes,
                    mime_type="image/jpeg",
                    article_info=info,
                    extra_notes=extra_notes,
                )
            return jsonify({"success": True, **res})
        except Exception as exc:
            return jsonify({"success": False, "error": str(exc)})

    @app.post("/api/batch/quantity")
    def save_ebay_quantity():
        data = request.get_json(silent=True) or {}
        nr = str(data.get("artikel_nr") or "")
        qty = data.get("quantity")
        if not nr or nr != _clean_id(nr) or not (ARTICLES_DIR / nr).is_dir():
            return jsonify(error="Artikel nicht gefunden."), 404
        if type(qty) is not int or qty < 1:
            return jsonify(error="Bitte eine ganze Menge ab 1 eingeben."), 400
        _save_meta(nr, {"ebay_quantity": qty})
        return jsonify(success=True)

    @app.route("/api/batch/articles")
    def api_batch_articles():
        by_nr = _load_flour_map()
        profiles = _load_gpsr_profiles()
        items = []
        if ARTICLES_DIR.exists():
            for d in sorted(ARTICLES_DIR.iterdir()):
                if not d.is_dir():
                    continue
                art_nr = d.name
                imgs = _article_images(art_nr)
                meta = _load_meta(art_nr)
                fl = _flour_info(art_nr, by_nr)
                marke = (meta.get("marke") or fl["hersteller"] or "").strip()
                gpsr_key = meta.get("gpsr_key") or _match_gpsr_key(marke, fl["lieferant_nr"], profiles)
                gpsr_ok = bool(gpsr_key and gpsr_key in profiles and profiles[gpsr_key].get("name"))
                detail_main = False
                if "01.webp" in imgs and meta.get("supplier_media") and int(fl["bundle_menge"] or 0) > 1:
                    images = media.catalog(SHARED_DIR / "catalogs" / "pica", art_nr, fl)
                    with media.gallery_lock:
                        if (d / "01.webp").is_file():
                            digest = media.snapshot(d, ["01.webp"])["01.webp"]
                            detail_main = meta["supplier_media"].get(digest) in media.detail_sources(images)
                items.append({
                    "detail_main": detail_main,
                    "artikel_nr": art_nr,
                    "bezeichnung": fl["bezeichnung"],
                    "marke": marke,
                    "gpsr_key": gpsr_key,
                    "gpsr_ok": gpsr_ok,
                    "bundle_menge": fl["bundle_menge"],
                    "angebot_ean": fl["angebot_ean"],
                    "vk_brutto": meta.get("vk_brutto") or fl["vk_brutto"],
                    "images": imgs,
                    "photo_count": len(imgs),
                    "has_main": "01.webp" in imgs,
                    "has_text": bool((meta.get("titel") or "").strip() and (meta.get("html") or "").strip()),
                    "titel": meta.get("titel") or "",
                    "ebay_quantity": meta.get("ebay_quantity"),
                    "uploaded_1und1_at": meta.get("uploaded_1und1_at") or "",
                    "ebay_exported_at": meta.get("ebay_exported_at") or "",
                })
        return jsonify({"success": True, "articles": items})

    @app.route("/api/batch/upload_1und1", methods=["POST"])
    def api_batch_upload_1und1():
        b = request.get_json(silent=True) or {}
        art_list = [_clean_id(x) for x in (b.get("artikel_nrs") or []) if _clean_id(x)]
        if not art_list:
            return jsonify({"success": False, "error": "Keine Artikel ausgewählt."}), 400
        results = []
        now = datetime.now().strftime("%d.%m.%Y %H:%M")
        for art_nr in art_list:
            art_dir = ARTICLES_DIR / art_nr
            if not art_dir.exists() or not _article_images(art_nr):
                results.append({"artikel_nr": art_nr, "ok": False, "msg": "Keine Fotos vorhanden"})
                continue
            try:
                res = uploader.upload_article_folder(
                    art_nr, save_dir=str(ARTICLES_DIR), config_path=UPLOAD_CONFIG_PATH
                )
                if res.get("success"):
                    _save_meta(art_nr, {"uploaded_1und1_at": now})
                    results.append({"artikel_nr": art_nr, "ok": True, "msg": res.get("message", "Hochgeladen")})
                else:
                    results.append({"artikel_nr": art_nr, "ok": False, "msg": res.get("error", "Upload fehlgeschlagen")})
            except Exception as exc:
                results.append({"artikel_nr": art_nr, "ok": False, "msg": str(exc)})
        ok_cnt = sum(1 for r in results if r["ok"])
        return jsonify({"success": ok_cnt > 0, "uploaded": ok_cnt, "total": len(results), "results": results})

    @app.route("/api/batch/export_ebay_csv", methods=["POST"])
    def api_batch_export_ebay_csv():
        b = request.get_json(silent=True) or {}
        art_list = [_clean_id(x) for x in (b.get("artikel_nrs") or []) if _clean_id(x)]
        if not art_list:
            return jsonify({"success": False, "error": "Keine Artikel ausgewählt."}), 400
        cfg = json.loads(EBAY_CFG_PATH.read_text(encoding="utf-8")) if EBAY_CFG_PATH.exists() else {}
        by_nr = _load_flour_map()
        profiles = _load_gpsr_profiles()

        rows_data, all_spec_keys, parsed_specs = [], [], []
        any_resp_person = False
        now = datetime.now().strftime("%d.%m.%Y %H:%M")
        articles = [(nr, _load_meta(nr)) for nr in art_list]
        missing = [nr for nr, m in articles if type(m.get("ebay_quantity")) is not int or m["ebay_quantity"] < 1]
        if missing:
            return jsonify(error="Bitte eBay-Menge eingeben für " + ", ".join(missing)), 400
        for art_nr, meta in articles:
            fl = _flour_info(art_nr, by_nr)
            imgs = _article_images(art_nr)
            marke = (meta.get("marke") or fl["hersteller"] or "").strip()
            mpn = (meta.get("herstellernummer") or fl["herstellernummer"] or "").strip()

            specs = {}
            for part in (meta.get("ebay_merkmale") or "").split(";"):
                if "=" in part:
                    k, v = part.split("=", 1)
                    k, v = k.strip(), v.strip()
                    if k and v:
                        if k.lower() == "hersteller":
                            k = "Marke"
                        specs[k] = v
            for key in list(specs):
                if key.casefold() == "ean":
                    specs[key] = fl["angebot_ean"]
            if marke and not any(k.lower() == "marke" for k in specs):
                specs = {"Marke": marke, **specs}
            if mpn and not any(k.lower() in ("herstellernummer", "mpn") for k in specs):
                specs["Herstellernummer"] = mpn

            for k in specs:
                if k not in all_spec_keys:
                    all_spec_keys.append(k)
            parsed_specs.append(specs)

            gpsr_key = meta.get("gpsr_key") or _match_gpsr_key(marke, fl["lieferant_nr"], profiles)
            gpsr = profiles.get(gpsr_key, {}) if gpsr_key else {}
            rp = gpsr.get("responsible_person") or {}
            if rp.get("name"):
                any_resp_person = True

            clean_html = gemini_studio.apply_merqonn_h3(re.sub(r"\s*\r?\n\s*", " ", meta.get("html") or "").strip())
            rows_data.append({
                "artikel_nr": art_nr,
                "titel": (meta.get("titel") or fl["bezeichnung"])[:80],
                "quantity": meta["ebay_quantity"],
                "html": render_description(clean_html, art_nr),
                "ebay_kategorie": meta.get("ebay_kategorie") or "",
                "vk_brutto": meta.get("vk_brutto") or fl["vk_brutto"] or "",
                "angebot_ean": fl["angebot_ean"],
                "images": imgs,
                "bild0": fl["bild0"],
                "gpsr": gpsr,
                "rp": rp,
            })


        gpsr_headers = [
            "Manufacturer Name",
            "Manufacturer AddressLine1",
            "Manufacturer AddressLine2",
            "Manufacturer City",
            "Manufacturer PostalCode",
            "Manufacturer Country",
            "Manufacturer Phone",
            "Manufacturer Email",
            "Manufacturer ContactURL",
        ]
        rp_headers = [
            "Responsible Person 1",
            "Responsible Person 1 Type",
            "Responsible Person 1 AddressLine1",
            "Responsible Person 1 City",
            "Responsible Person 1 PostalCode",
            "Responsible Person 1 Country",
            "Responsible Person 1 Phone",
            "Responsible Person 1 Email",
            "Responsible Person 1 ContactURL",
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
        media_base = (cfg.get("media_base_url") or "https://trelawney-group.com/media").rstrip("/")
        for item, specs in zip(rows_data, parsed_specs):
            if item["images"]:
                pics = "|".join(f"{media_base}/{item['artikel_nr']}/{fn}" for fn in item["images"])
            else:
                pics = item["bild0"]
            price = str(item["vk_brutto"]).replace(".", ",").strip()
            g = item["gpsr"]
            rp = item["rp"]
            row = [
                cfg.get("action", "Add"), item["artikel_nr"], item["ebay_kategorie"],
                item["titel"], cfg.get("condition_id", "1000"), item["html"], pics,
                item["quantity"], "FixedPrice", price, "GTC",
                cfg.get("location", "Isen"), cfg.get("dispatch_time_max", 2),
                item["angebot_ean"], cfg.get("shipping_profile", ""),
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

        csv_text = out.getvalue()
        version = hashlib.sha256(csv_text.encode()).hexdigest()
        if b.get("preview"):
            fields = csv.DictReader(io.StringIO(csv_text), delimiter=";")
            return jsonify(version=version, items=[
                dict(fields=row, images=item["images"], uploaded=meta.get("uploaded_1und1_at"),
                     exported=meta.get("ebay_exported_at"))
                for row, item, (_, meta) in zip(fields, rows_data, articles)
            ])
        if "version" in b and version != b["version"]:
            return jsonify(error="Die Exportdaten haben sich geändert. Bitte Vorschau neu öffnen."), 409
        for art_nr in art_list:
            _save_meta(art_nr, {"ebay_exported_at": now})
        fname = f"ebay_export_{datetime.now().strftime('%Y%m%d_%H%M')}.csv"
        return Response(
            "\ufeff" + out.getvalue(),
            mimetype="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )

    @app.route("/api/article/flour_zip", methods=["POST"])
    def api_flour_zip():
        b = request.get_json(silent=True) or {}
        art_nr = _clean_id(b.get("artikel_nr"))
        files = b.get("files") or []
        as_jpg = bool(b.get("as_jpg", True))
        if not art_nr or not files:
            return jsonify({"success": False, "error": "Artikel oder Fotos fehlen."}), 400
        art_dir = ARTICLES_DIR / art_nr
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for fn in files:
                if not re.match(r"^\d+\.webp$", str(fn), re.I):
                    continue
                p = art_dir / fn
                if not p.exists():
                    continue
                if as_jpg:
                    jb = io.BytesIO()
                    Image.open(p).convert("RGB").save(jb, format="JPEG", quality=92)
                    zf.writestr(f"{art_nr}_{p.stem}.jpg", jb.getvalue())
                else:
                    zf.writestr(f"{art_nr}_{p.name}", p.read_bytes())
        return Response(
            buf.getvalue(),
            mimetype="application/zip",
            headers={"Content-Disposition": f'attachment; filename="flour_{art_nr}.zip"'},
        )

    @app.route("/stage2.css")
    def stage2_css():
        css = """
        #s4Preview h3 { color:#1B5352; }
        .s2-modal-bg { position:fixed; inset:0; background:rgba(0,0,0,0.72); display:none; align-items:center; justify-content:center; z-index:9999; padding:16px; }
        .s2-modal { background:#1c1c1e; border:1px solid #3a3a40; border-radius:14px; max-width:560px; width:100%; padding:20px; color:#f5f5f7; }
        .s2-field { margin-bottom:10px; }
        .s2-field label { display:block; font-size:12px; color:#a1a1a6; margin-bottom:4px; }
        .s2-field input, .s2-field select, .s2-field textarea { width:100%; box-sizing:border-box; background:#2c2c30; border:1px solid #44444a; color:#fff; border-radius:8px; padding:8px 10px; font-size:14px; font-family:inherit; }
        .s2-table { width:100%; border-collapse:collapse; font-size:13px; margin-top:10px; }
        .s2-table th, .s2-table td { padding:8px 10px; border-bottom:1px solid #323238; text-align:left; }
        .s2-table th { color:#a1a1a6; font-weight:600; }
        .s2-tag { display:inline-block; padding:2px 7px; border-radius:999px; font-size:11px; font-weight:600; }
        .s2-ok { background:rgba(48,209,88,0.18); color:#30d158; }
        .s2-wait { background:rgba(255,208,138,0.15); color:#ffd08a; }
        .s2-thumb-grid { display:flex; flex-wrap:wrap; gap:10px; margin-top:10px; }
        .s2-thumb { background:#25252a; border:1px solid #3c3c44; border-radius:8px; padding:6px; text-align:center; width:110px; font-size:12px; }
        .s2-thumb img { width:96px; height:96px; object-fit:contain; background:#fff; border-radius:6px; display:block; margin:0 auto 5px; }
        .s2-gpsr-box { background:#18181b; border:1px solid #383840; border-radius:9px; padding:10px 12px; font-size:12px; color:#d1d1d6; margin-bottom:10px; line-height:1.5; }
        .s2-calc-box { background:#18181b; border:1px solid #383840; border-radius:10px; padding:12px; margin-bottom:12px; }
        .s2-calc-kpis { display:grid; grid-template-columns:repeat(auto-fit, minmax(150px, 1fr)); gap:8px; margin-top:8px; }
        .s2-kpi { background:#232328; border:1px solid #383840; border-radius:8px; padding:8px 10px; font-size:12px; }
        .s2-kpi strong { display:block; font-size:15px; margin-top:2px; color:#fff; }
        .s2-ampel { padding:6px 10px; border-radius:8px; font-size:13px; font-weight:600; margin-top:8px; }
        .s2-ampel.go { background:rgba(48,209,88,0.16); border:1px solid rgba(48,209,88,0.45); color:#30d158; }
        .s2-ampel.warn { background:rgba(255,159,10,0.16); border:1px solid rgba(255,159,10,0.45); color:#ffd08a; }
        .s2-ampel.nogo { background:rgba(255,69,58,0.18); border:1px solid rgba(255,69,58,0.45); color:#ff6961; }
        """
        return Response(css, mimetype="text/css")

    @app.route("/stage2.js")
    def stage2_js():
        js = r"""
(function() {
  let gpsrProfilesCache = {};

  function escHtml(s) {
    return String(s ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
  }

  const step3 = document.getElementById('step-3');
  if (step3 && step3.parentElement && !document.getElementById('step-4')) {
    const wrap = document.createElement('div');
    wrap.innerHTML = `
      <div id="step-4" class="step-section">
        <div class="card">
          <div class="row" style="justify-content:space-between; margin-bottom:10px;">
            <h2 style="margin:0; font-size:18px;">Schritt 4: Textbesprechung, Merkmale &amp; GPSR <span id="s4ArtBadge" class="badge"></span></h2>
            <div class="row">
              <button class="btn btn-dark" onclick="s4Catalog()">📖 Herstellerkatalog auswerten</button>
              <button class="btn btn-blue" id="s4GenBtn" onclick="s4GenerateCopy()">✨ KI-Text vorschlagen</button>
              <button class="btn btn-green" onclick="s4SaveMeta(true)">💾 Speichern &amp; zur Übersicht</button>
            </div>
          </div>
          <div hidden id="s4CatalogPanel" style="padding:14px;margin:12px 0;background:#151519;border-radius:10px;overflow-wrap:anywhere;line-height:1.55"></div>
          <div class="row" style="margin-bottom:10px;">
            <input type="text" id="s4Notes" placeholder="Zusatzhinweise für die KI (z. B. Besonderheit, Lieferumfang, Einsatzbereich)…" style="flex:1;">
            <input type="text" id="s4Price" placeholder="VK Brutto € (z. B. 19,90)" style="width:170px;" oninput="s4RecalcBundle()">
          </div>
          <div class="row">
            <div class="s2-field" style="flex:1; min-width:170px;">
              <label>Marke / Hersteller (erscheint in eBay-Merkmalen als C:Marke)</label>
              <input type="text" id="s4Marke" placeholder="z. B. Filmer">
            </div>
            <div class="s2-field" style="flex:1; min-width:170px;">
              <label>Herstellernummer (C:Herstellernummer / MPN)</label>
              <input type="text" id="s4Mpn" placeholder="z. B. 40201">
            </div>
            <div class="s2-field" style="flex:1.3; min-width:220px;">
              <label>GPSR-Hersteller / Verantwortliche Person (eBay Pflichtangabe)</label>
              <select id="s4GpsrKey" onchange="s4UpdateGpsrBox()"></select>
            </div>
          </div>
          <div id="s4GpsrPreview" class="s2-gpsr-box">Noch kein GPSR-Herstellerprofil gewählt.</div>
          <div id="s4CalcBox" class="s2-calc-box">
            <div class="row" style="justify-content:space-between; margin-bottom:8px;">
              <strong style="font-size:13px;">📊 Bundle-Rentabilitäts-Check (Go / No-Go)</strong>
              <button type="button" class="btn btn-dark" style="padding:4px 10px; font-size:12px;" onclick="s4ApplyFlourVk()">💰 flour-Bundle-VK übernehmen</button>
            </div>
            <div class="row">
              <div class="s2-field" style="flex:1; min-width:110px;">
                <label>EK netto (€/Stk)</label>
                <input type="text" id="s4CalcEk" placeholder="z. B. 0,50" oninput="s4RecalcBundle()">
              </div>
              <div class="s2-field" style="flex:0.8; min-width:90px;">
                <label>Menge (Stk)</label>
                <input type="text" id="s4CalcQty" placeholder="24" oninput="s4RecalcBundle()">
              </div>
              <div class="s2-field" style="flex:1.1; min-width:130px;">
                <label>Konkurrenz (€/Stk inkl. Vers.)</label>
                <input type="text" id="s4CalcComp" placeholder="z. B. 1,293" oninput="s4RecalcBundle()">
              </div>
              <div class="s2-field" style="flex:0.9; min-width:100px;">
                <label>Versand brutto (€)</label>
                <input type="text" id="s4CalcShip" value="6,00" oninput="s4RecalcBundle()">
              </div>
              <div class="s2-field" style="flex:0.9; min-width:100px;">
                <label>eBay-Gebühr (%)</label>
                <input type="text" id="s4CalcFee" value="12,0" oninput="s4RecalcBundle()">
              </div>
            </div>
            <div id="s4CalcKpis" class="s2-calc-kpis"></div>
            <div id="s4CalcAmpel" class="s2-ampel warn">EK und VK eingeben für Rentabilitätsprüfung.</div>
          </div>
          <div id="s4Status" class="status" style="margin-bottom:10px;"></div>
          <div class="s2-field">
            <label>eBay-Titel (<span id="s4TitleLen">0</span>/80 Zeichen)</label>
            <input type="text" id="s4Title" maxlength="80" oninput="document.getElementById('s4TitleLen').textContent=this.value.length">
          </div>
          <div class="row">
            <div class="s2-field" style="width:200px;">
              <label>eBay-Kategorie-ID</label>
              <input type="text" id="s4Cat" placeholder="z. B. 179469">
            </div>
            <div class="s2-field" style="flex:1;">
              <label>eBay-Merkmale (Key=Wert; Key2=Wert2 – Marke &amp; Herstellernummer werden automatisch ergänzt)</label>
              <input type="text" id="s4Specs" placeholder="Marke=Filmer; Produktart=Spanngurt; Farbe=Schwarz">
            </div>
          </div>
          <div class="s2-field">
            <label>Artikeltext · Das MerQonn-Karussell wird für eBay automatisch ergänzt</label>
            <textarea id="s4Html" rows="9" oninput="s4RenderPreview()"></textarea>
          </div>
          <div style="font-size:12px; color:#a1a1a6; margin-bottom:4px;">eBay-Vorschau · MerQonn 3D-Karussell und Artikeltext <span id="s4PreviewStatus" role="status"></span></div>
          <iframe id="s4Preview" sandbox="allow-popups allow-popups-to-escape-sandbox" title="eBay-Angebotsvorschau" style="background:white;width:100%;height:570px;border:0;border-radius:10px;"></iframe>
        </div>
      </div>

      <div id="step-5" class="step-section">
        <div class="card">
          <div class="row" style="justify-content:space-between; margin-bottom:10px;">
            <h2 style="margin:0; font-size:18px;">Schritt 5: Artikel-Übersicht &amp; Massenverarbeitung</h2>
            <div class="row">
              <button class="btn btn-dark" onclick="s5LoadBatch()">🔄 Aktualisieren</button>
              <button class="btn btn-blue" onclick="s5BatchUpload()">☁️ Ausgewählte auf 1&amp;1 hochladen</button>
              <button class="btn btn-green" onclick="s5ExportEbayCsv()">👁 eBay-Vorschau &amp; CSV-Export</button>
            </div>
          </div>
          <div class="row" style="margin-top:14px">
            <input id="s5Search" type="text" aria-label="Artikel suchen" autocomplete="off"
              style="flex:1;min-width:220px" placeholder="Art.-Nr., EAN, Marke, Titel oder Bezeichnung" oninput="s5Filter()">
            <button id="s5Active" class="btn btn-blue" hidden onclick="s5SearchFor('#'+window.currentArt)"></button>
            <button class="btn btn-dark" onclick="s5SearchFor('')">Alle anzeigen</button>
            <span id="s5Count" class="info" role="status"></span>
          </div>
          <div id="s5Status" class="status"></div>
          <table class="s2-table">
            <thead>
              <tr>
                <th><input type="checkbox" id="s5CheckAll" title="Alle sichtbaren Artikel auswählen" onchange="s5ToggleAll(this.checked)"></th>
                <th>Art.-Nr.</th>
                <th>Bezeichnung / Titel</th>
                <th>Marke &amp; GPSR</th>
                <th>EAN</th>
                <th title="Anzahl verkaufbarer Packungen oder Einzelartikel">eBay-Menge</th>
                <th>Fotos</th>
                <th>Text</th>
                <th>1&amp;1</th>
                <th>eBay</th>
                <th>Aktion</th>
              </tr>
            </thead>
            <tbody id="s5Body"></tbody>
          </table>
        </div>

        <div class="card" id="s5FlourCard" style="display:none;">
          <div class="row" style="justify-content:space-between;">
            <strong id="s5FlourTitle">Fotos für flour herunterladen</strong>
            <div class="row">
              <label style="font-size:13px;"><input type="checkbox" id="s5AsJpg" checked> Als JPG für flour konvertieren</label>
              <button class="btn btn-green" onclick="s5DownloadFlourZip()">⬇️ Ausgewählte Fotos (ZIP)</button>
            </div>
          </div>
          <div id="s5FlourThumbs" class="s2-thumb-grid"></div>
        </div>
      </div>

      <div id="s2SettingsModal" class="s2-modal-bg" onclick="if(event.target===this) closeAiSettings()">
        <div class="s2-modal">
          <div class="row" style="justify-content:space-between; margin-bottom:12px;">
            <strong style="font-size:16px;">⚙️ KI- &amp; Provider-Einstellungen</strong>
            <button class="btn btn-dark" style="padding:4px 10px;" onclick="closeAiSettings()">✕</button>
          </div>
          <div class="s2-field">
            <label>Text-Provider (Schritt 4)</label>
            <select id="cfgTextProv">
              <option value="gemini">Gemini API (Cloud)</option>
              <option value="ollama">Ollama (lokal / LAN)</option>
            </select>
          </div>
          <div class="s2-field">
            <label>Gemini API-Key <span id="cfgKeyHint" style="color:#30d158;"></span></label>
            <input type="password" id="cfgApiKey" placeholder="Neuen Key eingeben (leer lassen = bisherigen behalten)">
          </div>
          <div class="row">
            <div class="s2-field" style="flex:1;">
              <label>Gemini Text-Modell</label>
              <input type="text" id="cfgTextModel" value="gemini-2.5-flash">
            </div>
            <div class="s2-field" style="flex:1;">
              <label>Gemini Bild-Modell</label>
              <input type="text" id="cfgImgModel" value="gemini-2.5-flash-image">
            </div>
          </div>
          <div class="row">
            <div class="s2-field" style="flex:1;">
              <label>Ollama URL (lokal/LAN)</label>
              <input type="text" id="cfgOllamaUrl" value="http://localhost:11434">
            </div>
            <div class="s2-field" style="flex:1;">
              <label>Ollama Modell</label>
              <input type="text" id="cfgOllamaModel" value="qwen2.5:7b">
            </div>
          </div>
          <div id="cfgStatus" class="status"></div>
          <div class="row" style="justify-content:flex-end; margin-top:12px;">
            <button class="btn btn-green" onclick="saveAiSettings()">💾 Einstellungen speichern</button>
          </div>
        </div>
      </div>
    `;
    while (wrap.firstChild) step3.parentElement.appendChild(wrap.firstChild);
  }

  const origGoStep = window.goStep;
  window.goStep = function(n) {
    if (typeof origGoStep === 'function') origGoStep(n);
    if (n === 4) s4LoadMeta();
    if (n === 5) s5LoadBatch();
  };

  window.s4UpdateGpsrBox = function() {
    const key = document.getElementById('s4GpsrKey').value;
    const box = document.getElementById('s4GpsrPreview');
    const p = gpsrProfilesCache[key];
    if (!p) {
      box.innerHTML = '⚠️ <strong>Kein GPSR-Profil gewählt</strong> – bitte Profil wählen oder in <code>shared/config/gpsr_hersteller.json</code> ergänzen.';
      return;
    }
    box.innerHTML =
      '<strong>GPSR Hersteller:</strong> ' + escHtml(p.name) + ' · ' +
      escHtml(p.address1) + ', ' + escHtml(p.postal_code) + ' ' + escHtml(p.city) + ' (' + escHtml(p.country) + ') · ' +
      'E-Mail: ' + escHtml(p.email || '-') + (p.phone ? (' · Tel: ' + escHtml(p.phone)) : '');
  };

  function s4Num(val, fallback) {
    const n = parseFloat(String(val ?? '').replace(',', '.').replace(/[^\d.-]/g, ''));
    return Number.isFinite(n) ? n : fallback;
  }

  function s4Fmt(n, dec) {
    return n.toFixed(dec ?? 2).replace('.', ',');
  }

  function s4FlourUnitVk(ekNet) {
    if (!(ekNet > 0)) return 1.00;
    return Math.max(1.00, Math.ceil(((ekNet / 0.65) * 1.19) * 10) / 10);
  }

  window.s4ApplyFlourVk = function() {
    const ek = s4Num(document.getElementById('s4CalcEk').value, 0);
    const qty = Math.max(1, Math.round(s4Num(document.getElementById('s4CalcQty').value, 1)));
    const ship = s4Num(document.getElementById('s4CalcShip').value, 6.0);
    const vk = qty * s4FlourUnitVk(ek) + ship;
    document.getElementById('s4Price').value = s4Fmt(vk, 2);
    s4RecalcBundle();
  };

  window.s4RecalcBundle = function() {
    const ek = s4Num(document.getElementById('s4CalcEk').value, NaN);
    const qty = Math.max(1, Math.round(s4Num(document.getElementById('s4CalcQty').value, 1)));
    const comp = s4Num(document.getElementById('s4CalcComp').value, NaN);
    const shipGross = s4Num(document.getElementById('s4CalcShip').value, 6.0);
    const feePct = s4Num(document.getElementById('s4CalcFee').value, 12.0);
    const vkGross = s4Num(document.getElementById('s4Price').value, NaN);

    const kpiBox = document.getElementById('s4CalcKpis');
    const ampel = document.getElementById('s4CalcAmpel');

    if (!Number.isFinite(ek) || !Number.isFinite(vkGross) || vkGross <= 0) {
      kpiBox.innerHTML = '';
      ampel.className = 's2-ampel warn';
      ampel.textContent = 'Bitte EK netto und VK Brutto eintragen (oder „flour-Bundle-VK übernehmen“ klicken).';
      return;
    }

    const revNet = vkGross / 1.19;
    const shipNet = shipGross / 1.19;
    const ekTot = qty * ek;
    const ebayFee = vkGross * (feePct / 100.0) + 0.35;
    const db = revNet - ekTot - shipNet - ebayFee;
    const dbPct = revNet > 0 ? (db / revNet) * 100.0 : 0.0;
    const myUnit = vkGross / qty;

    const unitVkFlour = s4FlourUnitVk(ek);
    let minQtyTxt = '—';
    let compDiffTxt = 'kein Vergleich';
    let isCheaper = true;

    if (Number.isFinite(comp) && comp > 0) {
      const diff = myUnit - comp;
      const diffPct = (diff / comp) * 100.0;
      isCheaper = myUnit < comp;
      compDiffTxt = (diff <= 0 ? '' : '+') + s4Fmt(diff, 3) + ' € (' + (diffPct <= 0 ? '' : '+') + s4Fmt(diffPct, 1) + ' %)';
      minQtyTxt = comp > unitVkFlour
        ? ('ab ' + Math.ceil(shipGross / (comp - unitVkFlour)) + ' Stk')
        : 'nicht billiger möglich';
    }

    kpiBox.innerHTML =
      `<div class="s2-kpi">Dein Stückpreis<strong>${s4Fmt(myUnit, 3)} €</strong><span>vs. Konk.: ${compDiffTxt}</span></div>` +
      `<div class="s2-kpi">Mindestmenge (flour-VK ${s4Fmt(unitVkFlour, 2)} €)<strong>${minQtyTxt}</strong><span>inkl. ${s4Fmt(shipGross, 2)} € Versand</span></div>` +
      `<div class="s2-kpi">eBay-Gebühr (${s4Fmt(feePct, 1)}% + 0,35 €)<strong>${s4Fmt(ebayFee, 2)} €</strong><span>EK ges.: ${s4Fmt(ekTot, 2)} €</span></div>` +
      `<div class="s2-kpi">Deckungsbeitrag (DB)<strong>${s4Fmt(db, 2)} € (${s4Fmt(dbPct, 1)} %)</strong><span>Netto-Umsatz: ${s4Fmt(revNet, 2)} €</span></div>`;

    if (db <= 0 || !isCheaper) {
      ampel.className = 's2-ampel nogo';
      ampel.textContent = !isCheaper
        ? `⛔ NO-GO: Teurer als Konkurrenz (${s4Fmt(myUnit, 3)} € vs. ${s4Fmt(comp, 3)} €) – Menge erhöhen (${minQtyTxt}) oder Artikel überspringen.`
        : `⛔ NO-GO: Negativer Deckungsbeitrag (${s4Fmt(db, 2)} €).`;
    } else if (db >= 4.0 && dbPct >= 15.0) {
      ampel.className = 's2-ampel go';
      ampel.textContent = `✅ GO: Rentables Bundle (${s4Fmt(db, 2)} € DB / ${s4Fmt(dbPct, 1)} %)` + (Number.isFinite(comp) ? ' und günstiger als Konkurrenz.' : '.');
    } else {
      ampel.className = 's2-ampel warn';
      ampel.textContent = `⚠️ PRÜFEN: Positiver DB (${s4Fmt(db, 2)} € / ${s4Fmt(dbPct, 1)} %), aber unter Zielwert (≥ 4,00 € und ≥ 15 %).`;
    }
  };

  let previewTimer, previewVersion = 0;
  window.s4RenderPreview = function() {
    clearTimeout(previewTimer);
    const version = ++previewVersion;
    const art = window.currentArt;
    const status = document.getElementById('s4PreviewStatus');
    const frame = document.getElementById('s4Preview');
    previewTimer = setTimeout(async () => {
      try {
        const response = await fetch('/api/studio/ebay-preview', {
          method:'POST', headers:{'Content-Type':'application/json'},
          body:JSON.stringify({artikel_nr:art,html:document.getElementById('s4Html').value})
        });
        const data = await response.json();
        if (version !== previewVersion || art !== window.currentArt) return;
        if (!response.ok) throw Error();
        frame.srcdoc = '<!doctype html><meta charset="utf-8">' + data.html;
        status.textContent = '';
      } catch {
        if (version !== previewVersion || art !== window.currentArt) return;
        frame.srcdoc = '';
        status.textContent = 'Vorschau nicht verfügbar. Vorlage und Karussell prüfen.';
      }
    }, 250);
  };

  window.s4Catalog = async function() {
    const art = window.currentArt;
    const panel = document.getElementById('s4CatalogPanel');
    panel.hidden = false;
    panel.textContent = 'Katalog wird lokal geprüft …';
    try {
      const response = await fetch('/api/article/catalog/' + encodeURIComponent(art));
      const d = await response.json();
      if (art !== window.currentArt) return;
      if (!response.ok) { panel.textContent = d.error; return; }
      const fields = ['s4Title','s4Mpn','s4Marke','s4Specs','s4Html','s4CalcQty'];
      const read = () => fields.map(id => document.getElementById(id).value);
      const old = read();
      const names = new Set([...Object.keys(d.specs),'MPN','Hersteller','Länge'].map(s=>s.toLowerCase()));
      const other = old[3].split(';').map(s=>s.trim()).filter(s=>s && !names.has(s.split('=')[0].trim().toLowerCase()));
      const specs = [...Object.entries(d.specs).map(([k,v])=>k+'='+v), ...other].join('; ');
      const source = '/api/pica/catalog.pdf#page=';
      panel.innerHTML = '<strong>Pica 2026/27 · Vorschlag für #'+escHtml(art)+'</strong> · '+
        '<a style="color:#65caff" target="_blank" rel="noopener" href="'+source+d.page+'">Tabelle S. '+d.page+'</a> · '+
        '<a style="color:#65caff" target="_blank" rel="noopener" href="'+source+d.source+'">Beschreibung S. '+d.source+'</a>'+
        '<p>Einzel-EAN '+escHtml(d.single)+' · '+d.amount+' Stück · Packungs-EAN '+escHtml(d.pack)+'</p>'+
        d.warnings.map(w=>'<div style="color:#ffd08a">'+escHtml(w)+'</div>').join('')+
        '<p>Aktueller Titel · '+escHtml(old[0])+'</p><strong>'+escHtml(d.title)+'</strong>'+
        '<p>'+escHtml(d.description)+'</p><p>'+escHtml(specs)+'</p>'+
        '<details style="margin:12px 0"><summary style="cursor:pointer">Vollständige eBay-Vorschau vorab ansehen</summary>'+
        '<iframe title="MerQonn-Textvorschlag" sandbox style="width:100%;height:420px;border:none;background:white"></iframe></details>';
      panel.querySelector('iframe').srcdoc = d.preview;
      if (Number(old[5]) !== d.amount) {
        panel.append('Stückzahl im Formular weicht ab. Bitte vor der Übernahme prüfen.');
        return;
      }
      const apply = document.createElement('button');
      apply.className = 'btn btn-blue';
      apply.textContent = 'Titel, Marke, Herstellernummer, Merkmale und Text ins Formular übernehmen';
      apply.onclick = () => {
        if (window.currentArt !== art || JSON.stringify(old)!==JSON.stringify(read())) {
          panel.textContent = 'Eingaben geändert. Bitte erneut prüfen.';
          return;
        }
        [d.title,d.specs.Herstellernummer,d.specs.Marke,specs,d.html].forEach((v,i)=>{
          document.getElementById(fields[i]).value=v;
        });
        document.getElementById('s4TitleLen').textContent=d.title.length;
        s4RenderPreview();
        apply.remove();
        document.getElementById('s4Status').textContent='Katalogvorschlag übernommen · noch nicht gespeichert.';
      };
      panel.append(apply);
    } catch {
      if (art===window.currentArt) panel.textContent='Katalogprüfung fehlgeschlagen.';
    }
  };

  window.s4LoadMeta = async function() {
    document.getElementById('s4CatalogPanel').hidden = true;
    const art = window.currentArt;
    if (!art) {
      document.getElementById('s4Status').textContent = 'Bitte zuerst in Schritt 1 einen Artikel auswählen.';
      return;
    }
    document.getElementById('s4ArtBadge').textContent = '#' + art;
    const d = await (await fetch('/api/article/meta/' + encodeURIComponent(art))).json();
    if (!d.success || window.currentArt !== art) return;
    const m = d.meta || {};
    const fl = d.flour || {};
    gpsrProfilesCache = d.gpsr_profiles || {};

    const sel = document.getElementById('s4GpsrKey');
    sel.innerHTML = '<option value="">— bitte wählen —</option>' +
      Object.entries(gpsrProfilesCache).map(([k, p]) =>
        '<option value="' + escHtml(k) + '">' + escHtml(p.label || p.name || k) + '</option>'
      ).join('');
    sel.value = m.gpsr_key || d.suggested_gpsr_key || '';
    s4UpdateGpsrBox();

    document.getElementById('s4Marke').value = m.marke || fl.hersteller || '';
    document.getElementById('s4Mpn').value = m.herstellernummer || fl.herstellernummer || '';
    document.getElementById('s4Title').value = m.titel || '';
    document.getElementById('s4TitleLen').textContent = (m.titel || '').length;
    document.getElementById('s4Cat').value = m.ebay_kategorie || '';
    document.getElementById('s4Specs').value = m.ebay_merkmale || '';
    document.getElementById('s4Html').value = m.html || '';
    s4RenderPreview();
    document.getElementById('s4Notes').value = m.extra_notes || '';
    document.getElementById('s4Price').value = m.vk_brutto || fl.vk_brutto || '';
    document.getElementById('s4CalcEk').value = m.ek_netto || fl.ek_netto || '';
    document.getElementById('s4CalcQty').value = m.bundle_menge || fl.bundle_menge || '1';
    document.getElementById('s4CalcComp').value = m.konk_stueckpreis || '';
    document.getElementById('s4CalcShip').value = m.versand_brutto || '6,00';
    document.getElementById('s4CalcFee').value = m.ebay_gebuehr_pct || '12,0';
    s4RecalcBundle();
    document.getElementById('s4Status').textContent = m.updated_at
      ? ('Zuletzt gespeichert: ' + m.updated_at)
      : 'Noch kein Text gespeichert – klicke auf „KI-Text vorschlagen“.';
  };

  window.s4GenerateCopy = async function() {
    const art = window.currentArt;
    if (!art) { alert('Bitte zuerst in Schritt 1 einen Artikel laden.'); return; }
    const btn = document.getElementById('s4GenBtn');
    btn.disabled = true;
    document.getElementById('s4Status').textContent = 'KI erstellt Textvorschlag…';
    try {
      const r = await fetch('/api/article/generate_copy', {
        method: 'POST',
        headers: {'Content-Type':'application/json'},
        body: JSON.stringify({
          artikel_nr: art,
          extra_notes: document.getElementById('s4Notes').value.trim(),
          vk_brutto: document.getElementById('s4Price').value.trim(),
          marke: document.getElementById('s4Marke').value.trim(),
          herstellernummer: document.getElementById('s4Mpn').value.trim(),
        }),
      });
      const d = await r.json();
      if (d.success) {
        document.getElementById('s4Title').value = d.titel || '';
        document.getElementById('s4TitleLen').textContent = (d.titel || '').length;
        document.getElementById('s4Cat').value = d.ebay_kategorie || '';
        document.getElementById('s4Specs').value = d.ebay_merkmale || '';
        document.getElementById('s4Html').value = d.html || '';
        s4RenderPreview();
        document.getElementById('s4Status').textContent = '✓ KI-Vorschlag bereit – prüfe Text, Marke & GPSR und klicke auf Speichern.';
      } else {
        document.getElementById('s4Status').textContent = '⚠️ ' + (d.error || 'Fehler bei KI-Text');
      }
    } finally {
      btn.disabled = false;
    }
  };

  window.s4SaveMeta = async function(goNext) {
    const art = window.currentArt;
    if (!art) return;
    const r = await fetch('/api/article/meta/' + encodeURIComponent(art), {
      method: 'POST',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify({
        titel: document.getElementById('s4Title').value.trim(),
        ebay_kategorie: document.getElementById('s4Cat').value.trim(),
        ebay_merkmale: document.getElementById('s4Specs').value.trim(),
        html: document.getElementById('s4Html').value.trim(),
        vk_brutto: document.getElementById('s4Price').value.trim(),
        extra_notes: document.getElementById('s4Notes').value.trim(),
        marke: document.getElementById('s4Marke').value.trim(),
        herstellernummer: document.getElementById('s4Mpn').value.trim(),
        gpsr_key: document.getElementById('s4GpsrKey').value.trim(),
        ek_netto: document.getElementById('s4CalcEk').value.trim(),
        bundle_menge: document.getElementById('s4CalcQty').value.trim(),
        konk_stueckpreis: document.getElementById('s4CalcComp').value.trim(),
        versand_brutto: document.getElementById('s4CalcShip').value.trim(),
        ebay_gebuehr_pct: document.getElementById('s4CalcFee').value.trim(),
      }),
    });
    const d = await r.json();
    if (d.success) {
      const p4 = document.getElementById('pill-4');
      if (p4) p4.classList.add('done');
      document.getElementById('s4Status').textContent = '✓ Gespeichert in meta.json';
      if (goNext) goStep(5);
    }
  };

  let s5CurrentFlourArt = null;
  window.s5LoadBatch = async function() {
    const active = document.getElementById('s5Active');
    active.style.display = window.currentArt ? 'inline-flex' : 'none';
    active.hidden = !window.currentArt;
    active.textContent = 'Nur #' + window.currentArt;
    const d = await (await fetch('/api/batch/articles')).json();
    const tb = document.getElementById('s5Body');
    tb.innerHTML = '';
    if (!d.articles || !d.articles.length) {
      s5Filter();
      tb.innerHTML = '<tr><td colspan="11" style="color:#a1a1a6;">Noch keine Artikel in shared/articles/ vorhanden.</td></tr>';
      return;
    }
    d.articles.forEach(a => {
      const tr = document.createElement('tr');
      tr.dataset.search = [a.artikel_nr, a.angebot_ean, a.marke, a.titel, a.bezeichnung].join(' ').toLowerCase();
      tr.innerHTML = `
        <td><input type="checkbox" class="s5-chk" onchange="s5CountSelection()" value="${escHtml(a.artikel_nr)}"></td>
        <td><strong>${escHtml(a.artikel_nr)}</strong></td>
        <td>${escHtml((a.titel || a.bezeichnung || '-').slice(0, 55))}</td>
        <td>${escHtml(a.marke || '—')} <span class="s2-tag ${a.gpsr_ok ? 's2-ok' : 's2-wait'}">${a.gpsr_ok ? '✓ GPSR' : 'GPSR?'}</span></td>
        <td style="font-family:monospace;">${escHtml(a.angebot_ean || '-')}</td>
        <td><input type="number" min="1" step="1" placeholder="offen" style="width:72px"
          aria-label="eBay-Menge für ${escHtml(a.artikel_nr)}" value="${a.ebay_quantity ?? ''}"
          oninput="this.dataset.state='dirty'" onchange="s5SaveQuantity(this)"></td>
        <td><button type="button" class="s2-tag s5-photos ${a.has_main && !a.detail_main ? 's2-ok' : 's2-wait'}"
          title="Galerie für #${escHtml(a.artikel_nr)} öffnen">${a.photo_count} ${a.photo_count === 1 ? 'Foto' : 'Fotos'}${a.detail_main ? ' · Setbild fehlt' : ''}</button></td>
        <td><span class="s2-tag ${a.has_text ? 's2-ok' : 's2-wait'}">${a.has_text ? '✓ Text' : 'offen'}</span></td>
        <td><span class="s2-tag ${a.uploaded_1und1_at ? 's2-ok' : 's2-wait'}">${escHtml(a.uploaded_1und1_at || 'offen')}</span></td>
        <td><span class="s2-tag ${a.ebay_exported_at ? 's2-ok' : 's2-wait'}">${escHtml(a.ebay_exported_at || 'offen')}</span></td>
        <td>
          <button class="btn btn-dark" style="padding:4px 8px; font-size:12px;" onclick="s5OpenText('${escHtml(a.artikel_nr)}')">✏️ Text</button>
          <button class="btn btn-dark" style="padding:4px 8px; font-size:12px;" onclick="s5OpenFlour('${escHtml(a.artikel_nr)}', ${JSON.stringify(a.images).replace(/"/g, '&quot;')})">📦 flour-Fotos</button>
        </td>
      `;
      tr.querySelector('.s5-photos').onclick = async () => {
        document.getElementById('artQuery').value = a.artikel_nr;
        try {
          if (await checkArticle(String(a.artikel_nr))) {
            goStep(3);
            window.scrollTo(0, 0);
          }
        } catch (error) { alert('Galerie konnte nicht geöffnet werden. ' + error.message); }
      };
      const preview = document.createElement('button');
      preview.className = 'btn btn-dark';
      preview.style.cssText = 'padding:4px 8px;font-size:12px';
      preview.textContent = 'Vorschau';
      preview.onclick = () => s5ExportEbayCsv(a.artikel_nr);
      tr.lastElementChild.prepend(preview);
      tb.appendChild(tr);
    });
    s5Filter();
  };

  window.s5SearchFor = function(value) {
    const input = document.getElementById('s5Search');
    input.value = value;
    s5Filter();
    input.focus();
    input.select();
  };

  window.s5Filter = function() {
    const query = document.getElementById('s5Search').value.trim().toLowerCase();
    const terms = query.split(/\s+/);
    document.querySelectorAll('#s5Body .s5-chk').forEach(c => {
      const row = c.closest('tr');
      row.hidden = query.startsWith('#') ? c.value.toLowerCase() !== query.slice(1)
        : !terms.every(term => row.dataset.search.includes(term));
      if (row.hidden) c.checked = false;
    });
    s5CountSelection();
  };

  const visibleChecks = () => Array.from(document.querySelectorAll('#s5Body tr:not([hidden]) .s5-chk'));

  window.s5CountSelection = function() {
    const shown = visibleChecks().length;
    const selected = s5Selected().length;
    const all = document.getElementById('s5CheckAll');
    all.disabled = !shown;
    all.checked = shown > 0 && selected === shown;
    all.indeterminate = selected > 0 && selected < shown;
    document.getElementById('s5Count').textContent = shown
      ? `${shown} von ${document.querySelectorAll('#s5Body .s5-chk').length} · ${selected} ausgewählt`
      : 'Keine Treffer';
  };

  window.s5ToggleAll = function(checked) {
    visibleChecks().forEach(c => c.checked = checked);
    s5CountSelection();
  };

  function s5Selected() {
    return visibleChecks().filter(c => c.checked).map(c => c.value);
  }

  window.s5OpenText = function(artNr) {
    window.currentArt = artNr;
    goStep(4);
  };

  window.s5BatchUpload = async function() {
    const sel = s5Selected();
    if (!sel.length) { alert('Bitte mindestens einen Artikel anhaken.'); return; }
    document.getElementById('s5Status').textContent = 'Lade ' + sel.length + ' Artikel auf 1&1 hoch…';
    const r = await fetch('/api/batch/upload_1und1', {
      method: 'POST',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify({ artikel_nrs: sel }),
    });
    const d = await r.json();
    const errs = (d.results || []).filter(x => !x.ok).map(x => '#' + x.artikel_nr + ': ' + x.msg).join(' | ');
    document.getElementById('s5Status').textContent =
      `1&1-Upload: ${d.uploaded || 0} von ${d.total || sel.length} erfolgreich.` + (errs ? (' ⚠️ ' + errs) : '');
    s5LoadBatch();
  };

  window.s5SaveQuantity = async function(input) {
    const status = document.getElementById('s5Status');
    const artikel_nr = input.closest('tr').querySelector('.s5-chk').value;
    const quantity = input.valueAsNumber;
    if (!Number.isSafeInteger(quantity) || quantity < 1) {
      status.textContent = 'Bitte eine ganze eBay-Menge ab 1 eingeben.';
      return;
    }
    input.disabled = true;
    input.dataset.state = 'saving';
    status.textContent = 'Speichere eBay-Menge…';
    try {
      const r = await fetch('/api/batch/quantity', {
        method:'POST', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({artikel_nr, quantity})
      });
      if (!(await r.json()).success) throw new Error();
      delete input.dataset.state;
      status.textContent = '#' + artikel_nr + ' · eBay-Menge ' + quantity + ' gespeichert.';
    } catch {
      input.dataset.state = 'dirty';
      status.textContent = 'Menge nicht gespeichert. Bitte erneut eingeben.';
    } finally { input.disabled = false; }
  };

  window.s5ExportEbayCsv = async function(single) {
    if (document.querySelector('#s5Body input[data-state]')) {
      alert('Bitte erst die eBay-Menge vollständig speichern.');
      return;
    }
    const sel = single ? [single] : s5Selected();
    if (!sel.length) { alert('Bitte mindestens einen Artikel anhaken.'); return; }
    const status = document.getElementById('s5Status');
    status.textContent = '';
    const dialog = document.createElement('dialog');
    dialog.style.cssText='width:min(980px,94vw);height:90vh;padding:0;background:#202025;color:white;border:1px solid #52525b;border-radius:16px';
    dialog.innerHTML = `<div style="display:flex;flex-direction:column;height:100%">
      <div class="row" style="padding:14px;justify-content:space-between">
        <strong>eBay-Vorschau · lokal</strong>
        <select aria-label="Angebot anzeigen"></select>
        <button class="btn btn-dark" id="cancelPreview">Zurück</button>
      </div>
      <section style="flex:1;overflow:auto;background:white;color:#182330;padding:18px">Lade Vorschau …</section>
      <div class="row" style="padding:12px;justify-content:space-between">
        <span style="font-size:13px">Der Download veröffentlicht keine Angebote.</span>
        <button class="btn btn-green" id="downloadPreview" disabled>CSV herunterladen (${sel.length})</button>
      </div></div>`;
    document.body.append(dialog);
    const area = dialog.querySelector('section');
    const select = dialog.querySelector('select');
    const download = dialog.querySelector('#downloadPreview');
    const back = dialog.querySelector('#cancelPreview');
    back.onclick = () => dialog.close();
    dialog.onclose = () => dialog.remove();
    dialog.showModal();
    const request = async options => {
      const r = await fetch('/api/batch/export_ebay_csv', {
        method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({artikel_nrs:sel,...options})
      });
      if (!r.ok) throw Error((await r.json()).error || 'CSV-Fehler');
      return r;
    };
    try {
      const data = await (await request({preview:true})).json();
      if (!dialog.open) return;
      data.items.forEach((item,i)=>select.add(new Option((i+1)+' / '+sel.length+' · #'+item.fields.CustomLabel,i)));
      select.onchange = () => {
        const {fields:f,images,uploaded,exported} = data.items[select.selectedIndex];
        const urls = images.length ? images.map(name=>'/article_img/'+encodeURIComponent(f.CustomLabel)+'/'+encodeURIComponent(name)+'?v='+Date.now())
          : (f.PicURL||'').split('|').filter(url=>url.startsWith('https://'));
        const details = Object.entries(f).filter(([k,v])=>v && k!=='*Description' && k!=='PicURL');
        area.innerHTML = `
          ${exported?'<p style="color:#934400">Bereits exportiert am '+escHtml(exported)+'. Vor erneutem Hochladen auf Doppelangebote prüfen.</p>':''}
          ${images.length && !uploaded?'<p style="color:#934400">1&amp;1-Upload noch offen. Angezeigt werden die lokalen Fotos.</p>':''}
          <div style="display:flex;flex-wrap:wrap;gap:22px">
            <div style="flex:1 1 270px;min-width:0">
              ${urls.length?'<img alt="Hauptfoto" style="width:100%;height:280px;object-fit:contain">':'Kein Foto vorhanden'}
              <div class="row" id="previewPhotos"></div>
            </div>
            <div style="flex:1 1 300px;overflow-wrap:anywhere">
              <h2 style="color:#153b3b">${escHtml(f['*Title'])}</h2>
              <strong style="font-size:24px">${escHtml(f['*StartPrice'])} €</strong>
              <p>eBay-Menge · ${escHtml(f['*Quantity'])} verfügbar</p>
              <p>EAN · ${escHtml(f['Product:EAN'])}</p>
              <p>Versand · ${escHtml(f.ShippingProfileName)}</p>
              <p>Hersteller · ${escHtml(f['Manufacturer Name'])}</p>
              <details><summary style="cursor:pointer">Merkmale, GPSR und CSV-Felder</summary>
              ${details.map(([k,v])=>'<p><b>'+escHtml(k)+'</b> · '+escHtml(v)+'</p>').join('')}
              <p>Bildadressen · ${escHtml(f.PicURL)}</p></details>
            </div>
          </div>
          <h3>Artikelbeschreibung</h3>
          <iframe sandbox="" title="eBay-Beschreibung mit Karussell" style="width:100%;height:65vh;border:0"></iframe>`;
        const main = area.querySelector('img');
        urls.forEach((url,i)=>{
          const thumb = document.createElement('button');
          thumb.style.cssText='background:white;border:1px solid #adbabe;border-radius:6px;cursor:pointer';
          thumb.innerHTML='<img width="58" height="58" style="object-fit:contain" alt="Bild '+(i+1)+'">';
          thumb.firstChild.src=url;
          thumb.onclick=()=>{main.src=url;main.alt=i?'Bild '+(i+1):'Hauptfoto';};
          area.querySelector('#previewPhotos').append(thumb);
          if (!i) thumb.click();
        });
        area.querySelector('iframe').srcdoc=f['*Description'];
        area.scrollTop=0;
      };
      select.onchange();
      download.disabled=false;
      download.onclick=async()=>{
        download.disabled=back.disabled=true;
        dialog.oncancel=e=>e.preventDefault();
        try {
          const blob=await (await request({version:data.version})).blob();
          const a=document.createElement('a');
          a.href=URL.createObjectURL(blob);
          a.download='ebay_export.csv';
          a.click();
          setTimeout(()=>URL.revokeObjectURL(a.href),30000);
          dialog.close();
          status.textContent='✓ eBay-CSV heruntergeladen (inkl. Marke & GPSR).';
          s5LoadBatch();
        } catch(e) {
          area.textContent=e.message;
          back.disabled=false;
          dialog.oncancel=null;
        }
      };
    } catch(e) { area.textContent=e.message; }
  };

  window.s5OpenFlour = function(artNr, images) {
    s5CurrentFlourArt = artNr;
    document.getElementById('s5FlourTitle').textContent = 'Fotos für flour herunterladen – Artikel #' + artNr;
    const box = document.getElementById('s5FlourThumbs');
    box.innerHTML = '';
    images.forEach(fn => {
      const div = document.createElement('label');
      div.className = 's2-thumb';
      div.innerHTML = `
        <img src="/article_img/${encodeURIComponent(artNr)}/${encodeURIComponent(fn)}?t=${Date.now()}" alt="${escHtml(fn)}">
        <input type="checkbox" class="s5-fl-chk" value="${escHtml(fn)}" checked> ${escHtml(fn)}
      `;
      box.appendChild(div);
    });
    document.getElementById('s5FlourCard').style.display = 'block';
  };

  window.s5DownloadFlourZip = async function() {
    if (!s5CurrentFlourArt) return;
    const files = Array.from(document.querySelectorAll('.s5-fl-chk:checked')).map(c => c.value);
    if (!files.length) { alert('Bitte mindestens ein Foto auswählen.'); return; }
    const r = await fetch('/api/article/flour_zip', {
      method: 'POST',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify({
        artikel_nr: s5CurrentFlourArt,
        files,
        as_jpg: document.getElementById('s5AsJpg').checked,
      }),
    });
    const blob = await r.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'flour_' + s5CurrentFlourArt + '.zip';
    a.click();
    URL.revokeObjectURL(url);
  };

  window.openAiSettings = async function() {
    const d = await (await fetch('/api/settings/ai')).json();
    document.getElementById('cfgTextProv').value = d.text_provider || 'gemini';
    document.getElementById('cfgKeyHint').textContent = d.has_key ? ('(aktiv: ' + d.api_key_masked + ')') : '(noch nicht gesetzt)';
    document.getElementById('cfgApiKey').value = '';
    document.getElementById('cfgTextModel').value = d.text_model || 'gemini-2.5-flash';
    document.getElementById('cfgImgModel').value = d.image_model || 'gemini-2.5-flash-image';
    document.getElementById('cfgOllamaUrl').value = d.ollama_url || 'http://localhost:11434';
    document.getElementById('cfgOllamaModel').value = d.ollama_model || 'qwen2.5:7b';
    document.getElementById('cfgStatus').textContent = '';
    document.getElementById('s2SettingsModal').style.display = 'flex';
  };

  window.closeAiSettings = function() {
    document.getElementById('s2SettingsModal').style.display = 'none';
  };

  window.saveAiSettings = async function() {
    const r = await fetch('/api/settings/ai', {
      method: 'POST',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify({
        text_provider: document.getElementById('cfgTextProv').value,
        api_key: document.getElementById('cfgApiKey').value.trim(),
        text_model: document.getElementById('cfgTextModel').value.trim(),
        image_model: document.getElementById('cfgImgModel').value.trim(),
        ollama_url: document.getElementById('cfgOllamaUrl').value.trim(),
        ollama_model: document.getElementById('cfgOllamaModel').value.trim(),
      }),
    });
    const d = await r.json();
    document.getElementById('cfgStatus').textContent = d.success ? '✓ Gespeichert.' : '⚠️ Fehler beim Speichern.';
    if (d.success) setTimeout(closeAiSettings, 600);
  };
})();
"""
        return Response(js, mimetype="application/javascript")
