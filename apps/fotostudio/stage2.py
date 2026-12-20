import csv
import io
import json
import os
import re
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path

from flask import Response, jsonify, request
from PIL import Image

import gemini_studio
import uploader


def register_stage2(app, SHARED_DIR, ARTICLES_DIR, CONFIG_DIR, FLOUR_CSV, UPLOAD_CONFIG_PATH):
    GEMINI_CFG_PATH = CONFIG_DIR / "gemini_config.json"
    EBAY_CFG_PATH = CONFIG_DIR / "ebay_export.json"
    gemini_studio.CONFIG_PATH = GEMINI_CFG_PATH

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
        vk = (row.get("VK Brutto") or row.get("Verkaufspreis") or row.get("Preis") or "").strip()
        return {
            "artikel_nr": art_nr,
            "bezeichnung": (row.get("Bezeichnung") or "").strip(),
            "bundle_menge": (row.get("Bundle Menge: 0") or "").strip(),
            "basis_nr": base_nr,
            "basis_ean": basis_ean,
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
        prompt = (
            "Erstelle eine verkaufsstarke deutsche eBay.de-Artikelbeschreibung fuer ein Bundle-Angebot.\n"
            f"Bezeichnung: {info.get('bezeichnung') or '-'}\n"
            f"Bundle-Menge: {info.get('bundle_menge') or '-'}\n"
            f"Preis brutto: {info.get('vk_brutto') or '-'} EUR\n"
            f"Zusatzhinweise: {extra_notes or '-'}\n\n"
            "Antworte AUSSCHLIESSLICH als gueltiges JSON mit den Schluesseln: "
            '"titel" (max 80 Zeichen, mit Menge), "html" (nur <h3>, <p>, <ul>, <li>, <b>, <hr>, '
            "KEIN Hersteller, KEINE Herstellernummer, kurzer Hinweis auf versicherten Hermes-Versand), "
            '"ebay_kategorie" (numerische eBay.de Kategorie-ID als String), '
            '"ebay_merkmale" (Semikolon-getrennt Key=Wert ohne Hersteller/MPN).'
        )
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
            "html": str(parsed.get("html") or "").strip(),
            "ebay_kategorie": str(parsed.get("ebay_kategorie") or "").strip(),
            "ebay_merkmale": str(parsed.get("ebay_merkmale") or "").strip(),
        }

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
            return jsonify({
                "success": True,
                "meta": _load_meta(art_nr),
                "flour": _flour_info(art_nr),
                "images": _article_images(art_nr),
            })
        b = request.get_json(silent=True) or {}
        allowed = ("titel", "html", "ebay_kategorie", "ebay_merkmale", "vk_brutto", "extra_notes")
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
        cfg = _load_ai_cfg()
        try:
            if cfg.get("text_provider") == "ollama":
                res = _generate_copy_ollama(cfg, info, extra_notes)
            else:
                imgs = _article_images(art_nr)
                if not imgs:
                    return jsonify({"success": False, "error": "Bitte zuerst mindestens das Hauptfoto (01.webp) speichern."}), 400
                img_path = ARTICLES_DIR / art_nr / imgs[0]
                buf = io.BytesIO()
                Image.open(img_path).convert("RGB").save(buf, format="JPEG", quality=88)
                res = gemini_studio.generate_listing_copy(
                    buf.getvalue(),
                    mime_type="image/jpeg",
                    article_info=info,
                    extra_notes=extra_notes,
                )
            return jsonify({"success": True, **res})
        except Exception as exc:
            return jsonify({"success": False, "error": str(exc)})

    @app.route("/api/batch/articles")
    def api_batch_articles():
        by_nr = _load_flour_map()
        items = []
        if ARTICLES_DIR.exists():
            for d in sorted(ARTICLES_DIR.iterdir()):
                if not d.is_dir():
                    continue
                art_nr = d.name
                imgs = _article_images(art_nr)
                meta = _load_meta(art_nr)
                fl = _flour_info(art_nr, by_nr)
                items.append({
                    "artikel_nr": art_nr,
                    "bezeichnung": fl["bezeichnung"],
                    "bundle_menge": fl["bundle_menge"],
                    "basis_ean": fl["basis_ean"],
                    "vk_brutto": meta.get("vk_brutto") or fl["vk_brutto"],
                    "images": imgs,
                    "photo_count": len(imgs),
                    "has_main": "01.webp" in imgs,
                    "has_text": bool((meta.get("titel") or "").strip() and (meta.get("html") or "").strip()),
                    "titel": meta.get("titel") or "",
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
                uploader.upload_article_folder(str(art_dir), UPLOAD_CONFIG_PATH)
                _save_meta(art_nr, {"uploaded_1und1_at": now})
                results.append({"artikel_nr": art_nr, "ok": True, "msg": "Hochgeladen"})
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

        rows_data, all_spec_keys, parsed_specs = [], [], []
        now = datetime.now().strftime("%d.%m.%Y %H:%M")
        for art_nr in art_list:
            meta = _load_meta(art_nr)
            fl = _flour_info(art_nr, by_nr)
            imgs = _article_images(art_nr)
            specs = {}
            for part in (meta.get("ebay_merkmale") or "").split(";"):
                if "=" in part:
                    k, v = part.split("=", 1)
                    k, v = k.strip(), v.strip()
                    if k and v and k.lower() not in ("hersteller", "marke", "mpn", "herstellernummer"):
                        specs[k] = v
                        if k not in all_spec_keys:
                            all_spec_keys.append(k)
            parsed_specs.append(specs)
            rows_data.append({
                "artikel_nr": art_nr,
                "titel": (meta.get("titel") or fl["bezeichnung"])[:80],
                "html": meta.get("html") or "",
                "ebay_kategorie": meta.get("ebay_kategorie") or "",
                "vk_brutto": meta.get("vk_brutto") or fl["vk_brutto"] or "",
                "basis_ean": fl["basis_ean"],
                "images": imgs,
            })
            _save_meta(art_nr, {"ebay_exported_at": now})

        headers = [
            "*Action(SiteID=Germany|Country=DE|Currency=EUR|Version=1193)",
            "CustomLabel", "*Category", "*Title", "*ConditionID", "*Description",
            "PicURL", "*Quantity", "*Format", "*StartPrice", "*Duration",
            "*Location", "DispatchTimeMax", "Product:EAN",
            "ShippingProfileName", "ReturnProfileName", "PaymentProfileName", "ImmediatePayRequired",
        ] + [f"C:{k}" for k in all_spec_keys]

        out = io.StringIO()
        writer = csv.writer(out, delimiter=";", quoting=csv.QUOTE_MINIMAL)
        writer.writerow(headers)
        media_base = (cfg.get("media_base_url") or "https://trelawney-group.com/media").rstrip("/")
        for item, specs in zip(rows_data, parsed_specs):
            pics = "|".join(f"{media_base}/{item['artikel_nr']}/{fn}" for fn in item["images"])
            price = str(item["vk_brutto"]).replace(".", ",").strip()
            row = [
                cfg.get("action", "Add"), item["artikel_nr"], item["ebay_kategorie"],
                item["titel"], cfg.get("condition_id", "1000"), item["html"], pics,
                cfg.get("default_quantity", 24), "FixedPrice", price, "GTC",
                cfg.get("location", "Wasserburg am Inn"), cfg.get("dispatch_time_max", 2),
                item["basis_ean"], cfg.get("shipping_profile", ""),
                cfg.get("return_profile", ""), cfg.get("payment_profile", ""),
                "1" if cfg.get("immediate_pay", True) else "0",
            ] + [specs.get(k, "") for k in all_spec_keys]
            writer.writerow(row)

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
        """
        return Response(css, mimetype="text/css")

    @app.route("/stage2.js")
    def stage2_js():
        js = r"""
(function() {
  const pill3 = document.getElementById('pill-3');
  if (pill3 && pill3.parentElement) {
    const p4 = document.createElement('div');
    p4.id = 'pill-4'; p4.className = 'pill'; p4.textContent = '4. Textbesprechung';
    p4.onclick = () => goStep(4);

    const p5 = document.createElement('div');
    p5.id = 'pill-5'; p5.className = 'pill'; p5.textContent = '5. Übersicht & Export';
    p5.onclick = () => goStep(5);

    const cfgBtn = document.createElement('button');
    cfgBtn.className = 'btn btn-dark';
    cfgBtn.style.cssText = 'padding:6px 12px; font-size:13px; margin-left:auto;';
    cfgBtn.textContent = '⚙️ KI-Einstellungen';
    cfgBtn.onclick = openAiSettings;

    pill3.parentElement.appendChild(p4);
    pill3.parentElement.appendChild(p5);
    pill3.parentElement.appendChild(cfgBtn);
  }

  const step3 = document.getElementById('step-3');
  if (step3 && step3.parentElement) {
    const wrap = document.createElement('div');
    wrap.innerHTML = `
      <div id="step-4" class="step-section">
        <div class="card">
          <div class="row" style="justify-content:space-between; margin-bottom:10px;">
            <h2 style="margin:0; font-size:18px;">Schritt 4: Textbesprechung &amp; eBay-Daten <span id="s4ArtBadge" class="badge"></span></h2>
            <div class="row">
              <button class="btn btn-blue" id="s4GenBtn" onclick="s4GenerateCopy()">✨ KI-Text vorschlagen</button>
              <button class="btn btn-green" onclick="s4SaveMeta(true)">💾 Speichern &amp; zur Übersicht</button>
            </div>
          </div>
          <div class="row" style="margin-bottom:10px;">
            <input type="text" id="s4Notes" placeholder="Zusatzhinweise für die KI (z. B. Besonderheit, Farbe, Verpackung)…" style="flex:1;">
            <input type="text" id="s4Price" placeholder="VK Brutto € (z. B. 19,90)" style="width:170px;">
          </div>
          <div id="s4Status" class="status" style="margin-bottom:10px;"></div>
          <div class="s2-field">
            <label>eBay-Titel (<span id="s4TitleLen">0</span>/80 Zeichen)</label>
            <input type="text" id="s4Title" maxlength="80" oninput="document.getElementById('s4TitleLen').textContent=this.value.length">
          </div>
          <div class="row">
            <div class="s2-field" style="width:200px;">
              <label>eBay-Kategorie-ID</label>
              <input type="text" id="s4Cat" placeholder="z. B. 2550">
            </div>
            <div class="s2-field" style="flex:1;">
              <label>eBay-Merkmale (Key=Wert; Key2=Wert2 – ohne Hersteller/MPN)</label>
              <input type="text" id="s4Specs" placeholder="Produktart=Spielblock; Format=DIN A5">
            </div>
          </div>
          <div class="s2-field">
            <label>Beschreibung (HTML für flour &amp; eBay)</label>
            <textarea id="s4Html" rows="9" oninput="document.getElementById('s4Preview').innerHTML=this.value"></textarea>
          </div>
          <div style="font-size:12px; color:#a1a1a6; margin-bottom:4px;">Live-Vorschau:</div>
          <div id="s4Preview" style="background:#fff; color:#111; padding:14px; border-radius:10px; min-height:60px;"></div>
        </div>
      </div>

      <div id="step-5" class="step-section">
        <div class="card">
          <div class="row" style="justify-content:space-between; margin-bottom:10px;">
            <h2 style="margin:0; font-size:18px;">Schritt 5: Artikel-Übersicht &amp; Massenverarbeitung</h2>
            <div class="row">
              <button class="btn btn-dark" onclick="s5LoadBatch()">🔄 Aktualisieren</button>
              <button class="btn btn-blue" onclick="s5BatchUpload()">☁️ Ausgewählte auf 1&amp;1 hochladen</button>
              <button class="btn btn-green" onclick="s5ExportEbayCsv()">📄 eBay-CSV für Ausgewählte</button>
            </div>
          </div>
          <div id="s5Status" class="status"></div>
          <table class="s2-table">
            <thead>
              <tr>
                <th><input type="checkbox" id="s5CheckAll" onchange="s5ToggleAll(this.checked)"></th>
                <th>Art.-Nr.</th>
                <th>Bezeichnung / Titel</th>
                <th>Basis-EAN</th>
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
              <option value="gemini">Gemini API (Cloud, Free Tier für Text)</option>
              <option value="ollama">Ollama (lokal / LAN – später nach Upgrade)</option>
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

  window.s4LoadMeta = async function() {
    if (!window.currentArt) {
      document.getElementById('s4Status').textContent = 'Bitte zuerst in Schritt 1 einen Artikel auswählen.';
      return;
    }
    document.getElementById('s4ArtBadge').textContent = '#' + window.currentArt;
    const d = await (await fetch('/api/article/meta/' + encodeURIComponent(window.currentArt))).json();
    if (!d.success) return;
    const m = d.meta || {};
    const fl = d.flour || {};
    document.getElementById('s4Title').value = m.titel || '';
    document.getElementById('s4TitleLen').textContent = (m.titel || '').length;
    document.getElementById('s4Cat').value = m.ebay_kategorie || '';
    document.getElementById('s4Specs').value = m.ebay_merkmale || '';
    document.getElementById('s4Html').value = m.html || '';
    document.getElementById('s4Preview').innerHTML = m.html || '';
    document.getElementById('s4Notes').value = m.extra_notes || '';
    document.getElementById('s4Price').value = m.vk_brutto || fl.vk_brutto || '';
    document.getElementById('s4Status').textContent = m.updated_at ? ('Zuletzt gespeichert: ' + m.updated_at) : 'Noch kein Text gespeichert – klicke auf „KI-Text vorschlagen“.';
  };

  window.s4GenerateCopy = async function() {
    if (!window.currentArt) { alert('Bitte zuerst in Schritt 1 einen Artikel laden.'); return; }
    const btn = document.getElementById('s4GenBtn');
    btn.disabled = true;
    document.getElementById('s4Status').textContent = 'KI erstellt Textvorschlag…';
    try {
      const r = await fetch('/api/article/generate_copy', {
        method: 'POST',
        headers: {'Content-Type':'application/json'},
        body: JSON.stringify({
          artikel_nr: window.currentArt,
          extra_notes: document.getElementById('s4Notes').value.trim(),
          vk_brutto: document.getElementById('s4Price').value.trim(),
        }),
      });
      const d = await r.json();
      if (d.success) {
        document.getElementById('s4Title').value = d.titel || '';
        document.getElementById('s4TitleLen').textContent = (d.titel || '').length;
        document.getElementById('s4Cat').value = d.ebay_kategorie || '';
        document.getElementById('s4Specs').value = d.ebay_merkmale || '';
        document.getElementById('s4Html').value = d.html || '';
        document.getElementById('s4Preview').innerHTML = d.html || '';
        document.getElementById('s4Status').textContent = '✓ KI-Vorschlag bereit – prüfe den Text und klicke auf Speichern.';
      } else {
        document.getElementById('s4Status').textContent = '⚠️ ' + (d.error || 'Fehler bei KI-Text');
      }
    } finally {
      btn.disabled = false;
    }
  };

  window.s4SaveMeta = async function(goNext) {
    if (!window.currentArt) return;
    const r = await fetch('/api/article/meta/' + encodeURIComponent(window.currentArt), {
      method: 'POST',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify({
        titel: document.getElementById('s4Title').value.trim(),
        ebay_kategorie: document.getElementById('s4Cat').value.trim(),
        ebay_merkmale: document.getElementById('s4Specs').value.trim(),
        html: document.getElementById('s4Html').value.trim(),
        vk_brutto: document.getElementById('s4Price').value.trim(),
        extra_notes: document.getElementById('s4Notes').value.trim(),
      }),
    });
    const d = await r.json();
    if (d.success) {
      document.getElementById('pill-4').classList.add('done');
      document.getElementById('s4Status').textContent = '✓ Gespeichert in meta.json';
      if (goNext) goStep(5);
    }
  };

  let s5CurrentFlourArt = null;
  window.s5LoadBatch = async function() {
    const d = await (await fetch('/api/batch/articles')).json();
    const tb = document.getElementById('s5Body');
    tb.innerHTML = '';
    if (!d.articles || !d.articles.length) {
      tb.innerHTML = '<tr><td colspan="9" style="color:#a1a1a6;">Noch keine Artikel in shared/articles/ vorhanden.</td></tr>';
      return;
    }
    d.articles.forEach(a => {
      const tr = document.createElement('tr');
      tr.innerHTML = `
        <td><input type="checkbox" class="s5-chk" value="${a.artikel_nr}"></td>
        <td><strong>${a.artikel_nr}</strong></td>
        <td>${(a.titel || a.bezeichnung || '-').slice(0, 60)}</td>
        <td style="font-family:monospace;">${a.basis_ean || '-'}</td>
        <td><span class="s2-tag ${a.has_main ? 's2-ok' : 's2-wait'}">${a.photo_count} Foto(s)</span></td>
        <td><span class="s2-tag ${a.has_text ? 's2-ok' : 's2-wait'}">${a.has_text ? '✓ Text' : 'offen'}</span></td>
        <td><span class="s2-tag ${a.uploaded_1und1_at ? 's2-ok' : 's2-wait'}">${a.uploaded_1und1_at || 'offen'}</span></td>
        <td><span class="s2-tag ${a.ebay_exported_at ? 's2-ok' : 's2-wait'}">${a.ebay_exported_at || 'offen'}</span></td>
        <td>
          <button class="btn btn-dark" style="padding:4px 8px; font-size:12px;" onclick="s5OpenText('${a.artikel_nr}')">✏️ Text</button>
          <button class="btn btn-dark" style="padding:4px 8px; font-size:12px;" onclick="s5OpenFlour('${a.artikel_nr}', ${JSON.stringify(a.images).replace(/"/g, '&quot;')})">📦 flour-Fotos</button>
        </td>
      `;
      tb.appendChild(tr);
    });
  };

  window.s5ToggleAll = function(checked) {
    document.querySelectorAll('.s5-chk').forEach(c => c.checked = checked);
  };

  function s5Selected() {
    return Array.from(document.querySelectorAll('.s5-chk:checked')).map(c => c.value);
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
    document.getElementById('s5Status').textContent = `1&1-Upload: ${d.uploaded || 0} von ${d.total || sel.length} erfolgreich.`;
    s5LoadBatch();
  };

  window.s5ExportEbayCsv = async function() {
    const sel = s5Selected();
    if (!sel.length) { alert('Bitte mindestens einen Artikel anhaken.'); return; }
    document.getElementById('s5Status').textContent = 'Erstelle eBay-CSV…';
    const r = await fetch('/api/batch/export_ebay_csv', {
      method: 'POST',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify({ artikel_nrs: sel }),
    });
    if (!r.ok) { alert('Fehler beim CSV-Export.'); return; }
    const blob = await r.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'ebay_export.csv';
    a.click();
    URL.revokeObjectURL(url);
    document.getElementById('s5Status').textContent = '✓ eBay-CSV heruntergeladen.';
    s5LoadBatch();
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
        <img src="/articles/${encodeURIComponent(artNr)}/${encodeURIComponent(fn)}?t=${Date.now()}" alt="${fn}">
        <input type="checkbox" class="s5-fl-chk" value="${fn}" checked> ${fn}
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
