import base64
import csv
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

from flask import Flask, Response, jsonify, render_template_string, request

BASE_DIR = Path(__file__).resolve().parent
SHARED_DIR = Path.home() / "trelawney" / "shared"
CONFIG_DIR = SHARED_DIR / "config"
IMPORTS_DIR = SHARED_DIR / "imports"
FLOUR_ARTICLES_CSV = SHARED_DIR / "latest_flour.csv"
FLOUR_BP_CSV = SHARED_DIR / "latest_businesspartners.csv"
GEMINI_CFG_PATH = CONFIG_DIR / "gemini_config.json"

IMPORTS_DIR.mkdir(parents=True, exist_ok=True)

app = Flask(__name__)

# Exakte Spaltenlisten aus den flour-Original-Exporten (65 bzw. 50 Spalten)
BP_COLUMNS = [
    "Typ", "Ist Kunde", "Ist Lieferant", "Kundennummer", "Lieferantennummer",
    "Anlagedatum", "Firma1", "Firma2", "Firma3", "Vorname", "Nachname",
    "Straße", "Hausnummer", "Plz", "Ort", "Land", "Email", "Tel.", "Mobil",
    "Web", "E-Mail Belegversand", "Briefanrede", "Anrede", "Archiviert",
    "UstID", "Steuernummer", "Finanzamt", "Erlösart Kunde", "Erlösart Lieferant",
    "DATEV Personenkonto (Debitor)", "Standard-Zahlungsart", "Mandatsreferenz",
    "Mandatsdatum", "BIC", "IBAN", "Bankname", "Aktueller Punktestand", "Tags",
    "Information", "Preisliste", "Rabatt", "_id", "LFA Firma1", "LFA Firma2",
    "LFA Firma3", "LFA Vorname", "LFA Nachname", "LFA Straße", "LFA Hausnummer",
    "LFA Plz", "LFA Ort", "LFA Land", "ANP Vorname", "ANP Nachname",
    "ANP Briefanrede", "ANP Tel.", "ANP Notiz", "ANP Handy", "ANP Fax",
    "ANP Email", "ANP Web", "Notiz Titel", "Notiz Text", "Notiz Typ",
    "Individualfeld: Eigentümer-ID",
]

ART_COLUMNS = [
    "Artikel-Nr", "Bezeichnung", "Langtext", "Zugangslager", "Abgangslager",
    "Maßeinheit", "Anzahl pro Maßeinheit", "Grundeinheit", "Verpackungseinheit",
    "EAN", "Hersteller", "Herstellernummer", "Kontenzuordnung",
    "Kontenzuordnung Kasse", "Leistung", "Bestandsführung",
    "Negativbestand erlaubt", "Rabattfähig", "Gewicht", "Länge", "Breite", "Höhe",
    "Erstellt am", "Zuletzt aktualisiert am", "Preis: Endkundenpreis",
    "Individualfeld: Lagerplatz", "Individualfeld: Eigentümer-ID",
    "Individualfeld: Eigentümer seit ...", "Individualfeld: Weiterverkaufspreis",
    "Individualfeld: Hermes-Paket", "Individualfeld: eBay-Kategorie",
    "Individualfeld: eBay-Merkmale", "Individualfeld: Shop-Kategorie",
    "Individualfeld: Online-Titel", "Individualfeld: Sicherheitshinweis",
    "Individualfeld: Online-Kanal", "Individualfeld: Online-Beschreibung",
    "Einkauf Lieferant 0", "Einkauf Lieferant Nummer 0", "Einkauf VPE0",
    "Einkauf Bestellnummer 0", "Einkauf Preis 0", "Einkauf Rabatt 0",
    "Einkauf Menge 0", "Tags", "Codes", "Bundle Artikelnummer: 0",
    "Bundle Menge: 0", "Bild 0", "Warenwert Gesamt:",
]


def _read_csv_rows(path: Path):
    if not path.exists():
        return []
    raw = path.read_text(encoding="utf-8-sig", errors="replace")
    return list(csv.DictReader(io.StringIO(raw), delimiter=";"))


def _get_existing_state():
    bp_rows = _read_csv_rows(FLOUR_BP_CSV)
    art_rows = _read_csv_rows(FLOUR_ARTICLES_CSV)

    bp_nums = []
    bp_by_name = {}
    for r in bp_rows:
        num = (r.get("Lieferantennummer") or "").strip()
        if num.isdigit():
            bp_nums.append(int(num))
        name = (r.get("Firma1") or "").strip().lower()
        if name:
            bp_by_name[name] = num

    art_nums = []
    existing_eans = set()
    existing_mpns = set()
    for r in art_rows:
        num = (r.get("Artikel-Nr") or "").strip()
        if num.isdigit():
            art_nums.append(int(num))
        ean = (r.get("EAN") or "").strip()
        if ean:
            existing_eans.add(ean)
        mpn = (r.get("Herstellernummer") or r.get("Einkauf Bestellnummer 0") or "").strip()
        if mpn:
            existing_mpns.add(mpn.lower())

    return {
        "next_bp_num": (max(bp_nums) + 1) if bp_nums else 70028,
        "next_art_num": (max(art_nums) + 1) if art_nums else 10836,
        "bp_count": len(bp_rows),
        "art_count": len(art_rows),
        "bp_by_name": bp_by_name,
        "existing_eans": existing_eans,
        "existing_mpns": existing_mpns,
    }


def _fmt_price(val):
    s = str(val or "").strip().replace("€", "").replace("EUR", "").strip()
    if not s:
        return ""
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        return f"{float(s):.2f}".replace(".", ",")
    except ValueError:
        return str(val or "").strip()


def _extract_pdf_text(pdf_bytes: bytes) -> str:
    try:
        import pypdf
        reader = pypdf.PdfReader(io.BytesIO(pdf_bytes))
        txt = "\n".join((p.extract_text() or "") for p in reader.pages).strip()
        if txt:
            return txt
    except Exception:
        pass
    try:
        import pdfplumber
        with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
            txt = "\n".join((p.extract_text() or "") for p in pdf.pages).strip()
            if txt:
                return txt
    except Exception:
        pass
    return ""


def _render_pdf_images(pdf_bytes: bytes, dpi: int = 150):
    images = []
    with tempfile.TemporaryDirectory() as td:
        pdf_path = Path(td) / "doc.pdf"
        pdf_path.write_bytes(pdf_bytes)
        if shutil.which("pdftoppm"):
            prefix = Path(td) / "page"
            subprocess.run(
                ["pdftoppm", "-jpeg", "-r", str(dpi), str(pdf_path), str(prefix)],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            for p in sorted(Path(td).glob("page*.jpg")):
                images.append(p.read_bytes())
        if not images:
            try:
                import pypdfium2 as pdfium
                doc = pdfium.PdfDocument(str(pdf_path))
                scale = dpi / 72.0
                for i in range(len(doc)):
                    page = doc[i]
                    bitmap = page.render(scale=scale)
                    pil_img = bitmap.to_pil()
                    buf = io.BytesIO()
                    pil_img.save(buf, format="JPEG", quality=88)
                    images.append(buf.getvalue())
            except Exception:
                pass
    return images


def _ocr_images_tesseract(images):
    if not images or not shutil.which("tesseract"):
        return ""
    parts = []
    with tempfile.TemporaryDirectory() as td:
        for i, img in enumerate(images):
            p = Path(td) / f"p{i}.jpg"
            p.write_bytes(img)
            res = subprocess.run(
                ["tesseract", str(p), "stdout", "-l", "deu", "--psm", "6"],
                capture_output=True,
                text=True,
                timeout=90,
            )
            if res.returncode == 0 and res.stdout.strip():
                parts.append(res.stdout.strip())
    return "\n\n".join(parts).strip()


def _load_gemini_config():
    if not GEMINI_CFG_PATH.exists():
        return None, "Keine gemini_config.json gefunden."
    cfg = json.loads(GEMINI_CFG_PATH.read_text(encoding="utf-8"))
    return cfg, None



def _gemini_post_json(api_key: str, primary_model: str, payload: dict, timeout: int = 45):
    models = []
    for m in [primary_model, "gemini-flash-latest", "gemini-3.5-flash", "gemini-3.6-flash"]:
        m = (m or "").strip()
        if m and m not in models:
            models.append(m)
    last_err = "Unbekannter Fehler"
    for m in models:
        print(f"[IMPORTER] Frage Gemini-Modell an: {m} ...", flush=True)
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent?key={api_key}"
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                print(f"[IMPORTER] Antwort von {m} erhalten.", flush=True)
                return json.loads(resp.read().decode("utf-8")), None
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")[:250]
            last_err = f"Gemini ({m}) HTTP {e.code}: {body}"
            print(f"[IMPORTER] {last_err}", flush=True)
        except Exception as e:
            last_err = f"Gemini ({m}): {e}"
            print(f"[IMPORTER] {last_err}", flush=True)
    return None, last_err


def _split_text_chunks(text: str, max_chars: int = 6000):
    pages = [p.strip() for p in text.split("\n\n") if p.strip()]
    chunks, cur = [], ""
    for pg in pages:
        if cur and len(cur) + len(pg) + 2 > max_chars:
            chunks.append(cur)
            cur = pg
        else:
            cur = (cur + "\n\n" + pg).strip() if cur else pg
    if cur:
        chunks.append(cur)
    return chunks or [text[:max_chars]]


def _parse_with_ai(text: str):
    cfg, err = _load_gemini_config()
    if err:
        return None, f"{err} (Text wird nur als Vorschau angezeigt.)"
    api_key = (cfg.get("api_key") or "").strip()
    model = (cfg.get("text_model") or "gemini-3.5-flash-lite").strip()
    provider = (cfg.get("text_provider") or "gemini").strip()

    chunks = _split_text_chunks(text, max_chars=6000)
    print(f"[IMPORTER] Teile Text ({len(text)} Zeichen) in {len(chunks)} Block/Blöcke auf.", flush=True)

    merged_supplier = {}
    merged_articles = []
    errors = []

    for idx, chunk in enumerate(chunks, 1):
        print(f"[IMPORTER] Verarbeite Block {idx}/{len(chunks)} ({len(chunk)} Zeichen) ...", flush=True)
        prompt = (
            "Extrahiere aus dem folgenden Rechnungs- oder Lieferantentext den Lieferanten "
            "(falls in diesem Abschnitt vorhanden) und alle Artikelpositionen. "
            "Antworte AUSSCHLIESSLICH als gültiges JSON mit diesem Schema:\n"
            '{\n'
            '  "supplier": {"firma1":"","strasse":"","hausnummer":"","plz":"","ort":"","land":"Deutschland",'
            '"email":"","tel":"","ustid":"","steuernummer":"","iban":"","bic":"","bankname":""},\n'
            '  "articles": [{"bezeichnung":"","ean":"","hersteller":"","herstellernummer":"",'
            '"ek_preis":"","vk_preis":"","menge":"1","vpe":"1","masseinheit":"","anzahl_masseinheit":""}]\n'
            '}\n\nTEXT:\n' + chunk
        )

        if provider == "ollama":
            url = (cfg.get("ollama_url") or "http://localhost:11434").rstrip("/") + "/api/generate"
            body = json.dumps({
                "model": cfg.get("ollama_model") or "qwen2.5:7b",
                "prompt": prompt,
                "format": "json",
                "stream": False,
            }).encode("utf-8")
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=120) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            parsed = json.loads(data.get("response", "{}"))
        else:
            if not api_key:
                return None, "Kein Gemini API-Key hinterlegt."
            payload = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"responseMimeType": "application/json"},
            }
            data, g_err = _gemini_post_json(api_key, model, payload, timeout=45)
            if g_err or not data:
                errors.append(f"Block {idx}: {g_err}")
                continue
            out_txt = ""
            for cand in data.get("candidates") or []:
                for part in (cand.get("content") or {}).get("parts") or []:
                    if part.get("text"):
                        out_txt += part["text"]
            out_txt = re.sub(r"^```json\s*|\s*```$", "", out_txt.strip())
            try:
                parsed = json.loads(out_txt)
            except Exception as je:
                errors.append(f"Block {idx} JSON-Fehler: {je}")
                continue

        sup = parsed.get("supplier") or {}
        for k, v in sup.items():
            if v and not merged_supplier.get(k):
                merged_supplier[k] = v
        arts = parsed.get("articles") or []
        merged_articles.extend(arts)
        print(f"[IMPORTER] Block {idx}/{len(chunks)} fertig: +{len(arts)} Artikel (gesamt {len(merged_articles)})", flush=True)

    if not merged_supplier and not merged_articles and errors:
        return None, " | ".join(errors[:2])
    return {"supplier": merged_supplier, "articles": merged_articles}, (" | ".join(errors[:2]) if errors else None)


def _parse_pdf_vision_gemini(images):
    cfg, err = _load_gemini_config()
    if err:
        return None, err
    api_key = (cfg.get("api_key") or "").strip()
    model = (cfg.get("text_model") or "gemini-2.5-flash").strip()
    if not api_key:
        return None, "Kein Gemini API-Key hinterlegt."

    prompt = (
        "Extrahiere aus diesen Rechnungsseiten den Lieferanten und alle Artikelpositionen. "
        "Antworte AUSSCHLIESSLICH als gültiges JSON mit diesem Schema:\n"
        '{"supplier":{"firma1":"","strasse":"","hausnummer":"","plz":"","ort":"","land":"Deutschland",'
        '"email":"","tel":"","ustid":"","steuernummer":"","iban":"","bic":"","bankname":""},'
        '"articles":[{"bezeichnung":"","ean":"","hersteller":"","herstellernummer":"",'
        '"ek_preis":"","vk_preis":"","menge":"1","vpe":"1","masseinheit":"","anzahl_masseinheit":""}]}'
    )
    parts = [{"text": prompt}]
    for img in images[:6]:
        parts.append({
            "inline_data": {
                "mime_type": "image/jpeg",
                "data": base64.b64encode(img).decode("ascii"),
            }
        })

    payload = {
        "contents": [{"parts": parts}],
        "generationConfig": {"responseMimeType": "application/json"},
    }
    data, err = _gemini_post_json(api_key, model, payload, timeout=90)
    if err or not data:
        return None, err
    out_txt = "".join(
        part.get("text", "")
        for cand in (data.get("candidates") or [])
        for part in ((cand.get("content") or {}).get("parts") or [])
    ).strip()
    out_txt = re.sub(r"^```json\s*|\s*```$", "", out_txt)
    return json.loads(out_txt), None


@app.route("/api/state")
def api_state():
    st = _get_existing_state()
    return jsonify({
        "next_bp_num": st["next_bp_num"],
        "next_art_num": st["next_art_num"],
        "bp_count": st["bp_count"],
        "art_count": st["art_count"],
    })


@app.route("/api/parse_file", methods=["POST"])
def api_parse_file():
    f = request.files.get("file")
    if not f:
        return jsonify({"success": False, "error": "Keine Datei ausgewählt."}), 400
    name = (f.filename or "").lower()
    raw_bytes = f.read()

    if name.endswith(".pdf"):
        print(f"[IMPORTER] Starte PDF-Analyse: {f.filename} ({len(raw_bytes)} Bytes)", flush=True)
        warnings = []
        text = _extract_pdf_text(raw_bytes)
        print(f"[IMPORTER] Textschicht: {len(text)} Zeichen", flush=True)
        images = []
        source_mode = "text"

        if len(text) < 40:
            print("[IMPORTER] Rendere PDF-Seiten für OCR ...", flush=True)
            images = _render_pdf_images(raw_bytes)
            print(f"[IMPORTER] {len(images)} Seite(n) gerendert, starte Tesseract ...", flush=True)
            ocr_text = _ocr_images_tesseract(images)
            print(f"[IMPORTER] OCR-Text: {len(ocr_text)} Zeichen", flush=True)
            if len(ocr_text) > len(text):
                text = ocr_text
                source_mode = "ocr"

        if len(text) < 40 and images:
            parsed, err = _parse_pdf_vision_gemini(images)
            if not err and parsed:
                return jsonify({
                    "success": True,
                    "supplier": parsed.get("supplier") or {},
                    "articles": parsed.get("articles") or [],
                    "raw_text": text[:1500],
                    "mode": "vision",
                })
            if err:
                warnings.append(err)

        if not text:
            return jsonify({
                "success": False,
                "error": "PDF konnte weder per Textschicht noch per OCR/Vision ausgelesen werden (evtl. passwortgeschützt oder tesseract/pdftoppm fehlt).",
            }), 400

        parsed, err = _parse_with_ai(text)
        if err or not parsed:
            if err:
                warnings.append(err)
            return jsonify({
                "success": True,
                "supplier": {},
                "articles": [],
                "raw_text": text[:3000],
                "warning": " | ".join(warnings) if warnings else None,
                "mode": source_mode,
            })

        return jsonify({
            "success": True,
            "supplier": parsed.get("supplier") or {},
            "articles": parsed.get("articles") or [],
            "raw_text": text[:1500],
            "mode": source_mode,
        })

    if name.endswith(".csv"):
        text = raw_bytes.decode("utf-8-sig", errors="replace")
        delim = ";" if text.count(";") >= text.count(",") else ","
        rows = list(csv.DictReader(io.StringIO(text), delimiter=delim))
        articles = []
        for r in rows:
            def pick(*keys):
                for k in keys:
                    for rk, rv in r.items():
                        if rk and k in rk.strip().lower() and (rv or "").strip():
                            return rv.strip()
                return ""
            articles.append({
                "bezeichnung": pick("bezeichnung", "name", "titel", "artikelbeschreibung", "description"),
                "ean": pick("ean", "gtin", "barcode"),
                "hersteller": pick("hersteller", "brand", "marke"),
                "herstellernummer": pick("herstellernummer", "art.-nr", "artikelnr", "sku", "mpn", "bestellnummer"),
                "ek_preis": pick("einkauf preis", "einkaufspreis", "ek-preis", "ek_preis", "ek preis", "einzelpreis", "ek", "price"),
                "vk_preis": pick("vk", "uvp", "endkundenpreis"),
                "menge": pick("menge", "qty", "anzahl") or "1",
                "vpe": pick("vpe", "pack") or "1",
                "masseinheit": pick("maßeinheit", "einheit"),
                "anzahl_masseinheit": pick("anzahl pro maßeinheit"),
            })
        return jsonify({"success": True, "supplier": {}, "articles": articles})

    return jsonify({"success": False, "error": "Bitte eine PDF- oder CSV-Datei hochladen."}), 400



def _parse_price_num(val):
    s = str(val or "").strip().replace("€", "").replace("EUR", "").strip()
    m = re.search(r"\d+[\d.,]*", s)
    if not m:
        return None
    s = m.group(0)
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def _parse_shipping_cost(delivery_str: str):
    s = str(delivery_str or "").lower()
    if not s:
        return 0.0, False
    if any(w in s for w in ("kostenlos", "gratis", "free", "0,00", "0.00")):
        return 0.0, True
    val = _parse_price_num(s)
    if val is not None and 0 <= val <= 50:
        return val, True
    return 0.0, False


def _title_match_score(target_text: str, candidate_title: str) -> float:
    stop = {"und", "für", "mit", "der", "die", "das", "set", "stück", "stk", "pack", "von", "aus", "inkl"}
    def tokens(s):
        return {t for t in re.findall(r"[a-zäöüß0-9]+", (s or "").lower()) if len(t) >= 2 and t not in stop}
    t_toks = tokens(target_text)
    c_toks = tokens(candidate_title)
    if not t_toks or not c_toks:
        return 0.0
    hits = t_toks & c_toks
    return len(hits) / max(1, min(len(t_toks), 4))


def _serper_shopping_lookup(serper_key: str, query: str, ref_text: str = "", min_plausible: float = 0.0):
    url = "https://google.serper.dev/shopping"
    payload = {"q": query, "gl": "de", "hl": "de", "num": 10}
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"X-API-KEY": serper_key, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        return None, str(e)

    offers = []
    for item in data.get("shopping") or []:
        p = _parse_price_num(item.get("price"))
        if not p or p <= 0:
            continue
        ship, ship_known = _parse_shipping_cost(item.get("delivery"))
        total = round(p + ship, 2)
        if min_plausible > 0 and total < min_plausible:
            continue
        title = (item.get("title") or "").strip()
        score = _title_match_score(ref_text, title) if ref_text else 1.0
        if ref_text and score < 0.35:
            continue
        offers.append({
            "price": total,
            "base_price": p,
            "shipping": ship,
            "ship_known": ship_known,
            "source": (item.get("source") or "").strip(),
            "title": title,
            "link": (item.get("link") or "").strip(),
        })
    if not offers:
        return None, None
    offers.sort(key=lambda x: x["price"])
    # Bei >= 3 Treffern zweitgünstigsten nehmen (schützt vor Ausreißern)
    chosen = offers[1] if len(offers) >= 3 else offers[0]
    return chosen, None


@app.route("/api/price_check", methods=["POST"])
def api_price_check():
    from concurrent.futures import ThreadPoolExecutor

    if not GEMINI_CFG_PATH.exists():
        return jsonify({"success": False, "error": "Keine gemini_config.json gefunden."}), 400
    cfg = json.loads(GEMINI_CFG_PATH.read_text(encoding="utf-8"))
    serper_key = (cfg.get("serper_api_key") or "").strip()
    if not serper_key:
        return jsonify({
            "success": False,
            "error": "Kein serper_api_key in ~/trelawney/shared/config/gemini_config.json hinterlegt.",
        }), 400

    b = request.get_json(silent=True) or {}
    items = b.get("items") or []

    def check_one(entry):
        idx = entry.get("index")
        ean = (entry.get("ean") or "").strip()
        bez = (entry.get("bezeichnung") or "").strip()
        her = (entry.get("hersteller") or "").strip()
        ek = _parse_price_num(entry.get("ek_preis")) or 0.0
        ref_text = f"{her} {bez}".strip()
        query = f'"{ean}"' if len(ean) >= 8 else ref_text
        if not query:
            return {"index": idx, "price": None, "source": "", "link": "", "title": ""}
        best, err = _serper_shopping_lookup(serper_key, query, ref_text=ref_text, min_plausible=ek)
        if not best and ean and ref_text:
            best, err = _serper_shopping_lookup(serper_key, ref_text, ref_text=ref_text, min_plausible=ek)
        if not best:
            return {"index": idx, "price": None, "source": "", "link": "", "title": "", "error": err}
        return {
            "index": idx,
            "price": round(best["price"], 2),
            "shipping": round(best["shipping"], 2),
            "source": best["source"],
            "title": best["title"],
            "link": best["link"],
        }

    with ThreadPoolExecutor(max_workers=5) as ex:
        results = list(ex.map(check_one, items))

    return jsonify({"success": True, "results": results})



@app.route("/api/dedup_check", methods=["POST"])
def api_dedup_check():
    ledger_path = Path.home() / "trelawney/apps/importer/dedup_ledger.json"
    if not ledger_path.exists():
        return jsonify({
            "success": False,
            "error": "Keine dedup_ledger.json gefunden. Bitte einmalig --sync-art ausführen.",
        }), 400

    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    ean_map = ledger.get("articles_ean") or {}
    mpn_map = ledger.get("articles_mpn") or {}

    def norm_text(s):
        s = (s or "").lower().strip()
        for w in ("gmbh", "co.", "co", "kg", "ohg", "ag", "ug", "mbh", "e.k.", "&"):
            s = re.sub(rf"\b{re.escape(w)}\b", " ", s)
        return re.sub(r"[^a-z0-9äöüß]+", "", s)

    def norm_code(s):
        return re.sub(r"[^A-Z0-9]+", "", (s or "").upper())

    def norm_ean(s):
        d = re.sub(r"\D+", "", (s or "").strip())
        return d if len(d) >= 8 else ""

    b = request.get_json(silent=True) or {}
    items = b.get("items") or []
    seen = set()
    dups = []

    for entry in items:
        idx = entry.get("index")
        ean = norm_ean(entry.get("ean"))
        her = norm_text(entry.get("hersteller"))
        mpn = norm_code(entry.get("herstellernummer"))
        mpn_key = f"{her}|{mpn}" if (her and mpn) else ""
        file_key = ean or mpn_key

        if file_key and file_key in seen:
            dups.append({"index": idx, "reason": "Doppelt in Datei", "flour_nr": ""})
            continue
        if file_key:
            seen.add(file_key)

        if ean and ean in ean_map:
            dups.append({"index": idx, "reason": "EAN", "flour_nr": ean_map[ean].get("nr", "")})
        elif mpn_key and mpn_key in mpn_map:
            dups.append({"index": idx, "reason": "Hersteller+Nr", "flour_nr": mpn_map[mpn_key].get("nr", "")})

    return jsonify({
        "success": True,
        "duplicates": dups,
        "max_art_nr": ledger.get("max_art_nr", 10010),
    })


@app.route("/api/export_supplier_csv", methods=["POST"])
def api_export_supplier_csv():
    b = request.get_json(silent=True) or {}
    sup = b.get("supplier") or {}
    bp_num = str(sup.get("lieferantennummer") or "").strip()
    if not bp_num:
        bp_num = str(_get_existing_state()["next_bp_num"])

    row = {c: "" for c in BP_COLUMNS}
    row.update({
        "Typ": "Kontakt",
        "Ist Kunde": "nein",
        "Ist Lieferant": "ja",
        "Lieferantennummer": bp_num,
        "Anlagedatum": datetime.now().strftime("%d.%m.%Y"),
        "Firma1": (sup.get("firma1") or "").strip(),
        "Straße": (sup.get("strasse") or "").strip(),
        "Hausnummer": (sup.get("hausnummer") or "").strip(),
        "Plz": (sup.get("plz") or "").strip(),
        "Ort": (sup.get("ort") or "").strip(),
        "Land": (sup.get("land") or "Deutschland").strip(),
        "Email": (sup.get("email") or "").strip(),
        "Tel.": (sup.get("tel") or "").strip(),
        "Archiviert": "nein",
        "UstID": (sup.get("ustid") or "").strip(),
        "Steuernummer": (sup.get("steuernummer") or "").strip(),
        "Erlösart Lieferant": (sup.get("erloesart") or "Wareneinkauf – Inland").strip(),
        "IBAN": (sup.get("iban") or "").strip(),
        "BIC": (sup.get("bic") or "").strip(),
        "Bankname": (sup.get("bankname") or "").strip(),
        "Preisliste": "Endkundenpreis",
        "Rabatt": "0",
        "Tags": (sup.get("tags") or "").strip(),
        "Individualfeld: Eigentümer-ID": (sup.get("eigentuemer_id") or "").strip(),
    })

    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=BP_COLUMNS, delimiter=";")
    w.writeheader()
    w.writerow(row)
    fname = f"flour_supplier_{bp_num}_{datetime.now().strftime('%Y%m%d_%H%M')}.csv"
    (IMPORTS_DIR / fname).write_text("\ufeff" + out.getvalue(), encoding="utf-8")
    return Response(
        "\ufeff" + out.getvalue(),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.route("/api/export_articles_csv", methods=["POST"])
def api_export_articles_csv():
    b = request.get_json(silent=True) or {}
    sup = b.get("supplier") or {}
    items = b.get("articles") or []
    st = _get_existing_state()
    next_art = int(b.get("start_art_num") or st["next_art_num"])
    bp_num = str(sup.get("lieferantennummer") or st["next_bp_num"]).strip()
    bp_name = (sup.get("firma1") or "").strip()
    eigentuemer_default = (sup.get("eigentuemer_id") or "").strip()
    bp_label = f"{bp_num} {bp_name}".strip()
    now_iso = datetime.now().strftime("%Y-%m-%dT%H:%M:%S.000Z")

    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=ART_COLUMNS, delimiter=";")
    w.writeheader()
    for it in items:
        if not (it.get("bezeichnung") or "").strip():
            continue
        art_nr = str(it.get("artikel_nr") or next_art).strip()
        if str(art_nr).isdigit() and int(art_nr) >= next_art:
            next_art = int(art_nr) + 1
        row = {c: "" for c in ART_COLUMNS}
        mpn = (it.get("herstellernummer") or "").strip()
        row.update({
            "Artikel-Nr": art_nr,
            "Bezeichnung": (it.get("bezeichnung") or "").strip(),
            "Maßeinheit": (it.get("masseinheit") or "").strip(),
            "Anzahl pro Maßeinheit": (it.get("anzahl_masseinheit") or "").strip(),
            "EAN": (it.get("ean") or "").strip(),
            "Hersteller": (it.get("hersteller") or bp_name).strip(),
            "Herstellernummer": mpn,
            "Kontenzuordnung": "10000",
            "Leistung": "0",
            "Bestandsführung": "1",
            "Negativbestand erlaubt": "1",
            "Rabattfähig": "1",
            "Erstellt am": now_iso,
            "Zuletzt aktualisiert am": now_iso,
            "Preis: Endkundenpreis": _fmt_price(it.get("vk_preis")),
            "Individualfeld: Eigentümer-ID": (it.get("eigentuemer_id") or eigentuemer_default).strip(),
            "Einkauf Lieferant 0": bp_label,
            "Einkauf Lieferant Nummer 0": bp_num,
            "Einkauf VPE0": (it.get("vpe") or "1").strip(),
            "Einkauf Bestellnummer 0": mpn,
            "Einkauf Preis 0": _fmt_price(it.get("ek_preis")),
            "Einkauf Menge 0": (it.get("menge") or "1").strip(),
            "Tags": (it.get("tags") or "").strip(),
        })
        w.writerow(row)

    fname = f"flour_articles_{bp_num}_{datetime.now().strftime('%Y%m%d_%H%M')}.csv"
    (IMPORTS_DIR / fname).write_text("\ufeff" + out.getvalue(), encoding="utf-8")
    return Response(
        "\ufeff" + out.getvalue(),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


HTML = r"""<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="utf-8">
<title>MerQonn Lieferanten- &amp; Artikel-Importer</title>
<style>
  body { background:#111114; color:#f5f5f7; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; margin:0; padding:20px; }
  .wrap { max-width:1280px; margin:0 auto; }
  h1 { margin:0 0 6px; font-size:22px; }
  .sub { color:#a1a1a6; font-size:13px; margin-bottom:18px; }
  .card { background:#1c1c1e; border:1px solid #2f2f35; border-radius:12px; padding:16px; margin-bottom:16px; }
  .grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(190px,1fr)); gap:10px; }
  label { display:block; font-size:12px; color:#a1a1a6; margin-bottom:3px; }
  input, select { width:100%; box-sizing:border-box; background:#2c2c30; border:1px solid #44444a; color:#fff; border-radius:8px; padding:7px 9px; font-size:13px; }
  .row { display:flex; gap:10px; align-items:center; flex-wrap:wrap; }
  .btn { border:none; border-radius:8px; padding:8px 14px; font-size:13px; font-weight:600; cursor:pointer; color:#fff; }
  .btn-blue { background:#0a84ff; }
  .btn-green { background:#30d158; color:#0b1a0f; }
  .btn-dark { background:#2c2c30; border:1px solid #44444a; }
  table { width:100%; border-collapse:collapse; font-size:12px; margin-top:10px; }
  th, td { padding:6px; border-bottom:1px solid #2f2f35; text-align:left; }
  th { color:#a1a1a6; }
  td input { padding:5px 6px; font-size:12px; }
  .status { font-size:13px; color:#ffd08a; margin-top:8px; }
</style>
</head>
<body>
<div class="wrap">
  <h1>📦 MerQonn Lieferanten- &amp; Artikel-Importer</h1>
  <div class="sub" id="stateInfo">Lade Nummernkreise…</div>

  <div class="card">
    <div class="row">
      <strong>1. Quelle laden (PDF-Rechnung oder Lieferanten-CSV):</strong>
      <input type="file" id="srcFile" accept=".pdf,.csv" style="width:auto;">
      <button class="btn btn-blue" onclick="parseFile()">📥 Datei auslesen</button>
      <span class="status" id="parseStatus" style="margin:0;"></span>
    </div>
  </div>

  <div class="card">
    <div class="row" style="justify-content:space-between; margin-bottom:10px;">
      <strong>2. Lieferant prüfen (zuerst in flour importieren)</strong>
      <button class="btn btn-green" onclick="exportSupplier()">⬇️ Lieferanten-CSV (65 Spalten)</button>
    </div>
    <div class="grid">
      <div><label>Lieferantennummer</label><input id="sup_num"></div>
      <div><label>Firma1</label><input id="sup_firma1"></div>
      <div><label>UstID</label><input id="sup_ustid"></div>
      <div><label>Straße</label><input id="sup_strasse"></div>
      <div><label>Hausnummer</label><input id="sup_hnr"></div>
      <div><label>PLZ</label><input id="sup_plz"></div>
      <div><label>Ort</label><input id="sup_ort"></div>
      <div><label>Land</label><input id="sup_land" value="Deutschland"></div>
      <div><label>E-Mail</label><input id="sup_email"></div>
      <div><label>Telefon</label><input id="sup_tel"></div>
      <div><label>IBAN</label><input id="sup_iban"></div>
      <div><label>BIC</label><input id="sup_bic"></div>
      <div><label>Bankname</label><input id="sup_bank"></div>
      <div><label>Erlösart Lieferant</label>
        <select id="sup_erloes">
          <option value="Wareneinkauf – Inland">Wareneinkauf – Inland</option>
          <option value="Wareneinkauf - innergemeinschaftliche steuerfreie EU-Lieferung">Wareneinkauf – steuerfreie EU-Lieferung</option>
        </select>
      </div>
      <div><label>Eigentümer-ID (optional, standardmäßig frei)</label><input id="sup_owner" placeholder="leer lassen"></div>
    </div>
  </div>

  <div class="card">
    <div class="row" style="justify-content:space-between;">
      <strong>3. Artikel prüfen (danach in flour importieren)</strong>
      <div class="row">
        <button class="btn btn-dark" onclick="addRow({})">➕ Zeile</button>
        <button class="btn btn-green" onclick="exportArticles()">⬇️ Artikel-CSV (50 Spalten)</button>
      </div>
    </div>
    <div class="row" style="margin-top:10px; padding:10px; background:#252529; border-radius:8px;">
      <label style="margin:0; width:auto;">Marge % <input id="calc_margin" type="number" value="35" step="1" style="width:62px; display:inline-block;"></label>
      <label style="margin:0; width:auto;">Modus
        <select id="calc_mode" style="width:auto; display:inline-block;">
          <option value="marge" selected>Handelsspanne (35% vom Netto-VK)</option>
          <option value="aufschlag">Aufschlag (+35% auf EK)</option>
        </select>
      </label>
      <label style="margin:0; width:auto;">MwSt % <input id="calc_mwst" type="number" value="19" step="1" style="width:58px; display:inline-block;"></label>
      <label style="margin:0; width:auto;">Min-VK € <input id="calc_minvk" type="number" value="1.00" step="0.10" style="width:68px; display:inline-block;"></label>
      <label style="margin:0; width:auto;">Online-Regel
        <select id="calc_online_rule" style="width:auto; display:inline-block;">
          <option value="match_up" selected>Bei höherem Online-Preis anheben (Online − 0,10 €)</option>
          <option value="warn_only">Nur vergleichen &amp; warnen</option>
        </select>
      </label>
      <button class="btn btn-blue" onclick="calcAllVK()">💰 VK berechnen</button>
      <button class="btn btn-dark" onclick="runOnlinePriceCheck()">🌐 Online-Preise (Serper)</button>
      <button class="btn btn-dark" onclick="runDedupCheck()">🛡️ Dubletten prüfen</button>
      <span class="status" id="priceStatus" style="margin:0;"></span>
    </div>
    <table>
      <thead>
        <tr>
          <th style="width:76px;">Art.-Nr.</th>
          <th>Bezeichnung</th>
          <th style="width:125px;">EAN</th>
          <th style="width:120px;">Hersteller</th>
          <th style="width:110px;">Herst.-Nr./Bestellnr.</th>
          <th style="width:76px;">EK €</th>
          <th style="width:76px;">VK €</th>
          <th style="width:125px;">Online / idealo</th>
          <th style="width:55px;">Menge</th>
          <th style="width:40px;"></th>
        </tr>
      </thead>
      <tbody id="artBody"></tbody>
    </table>
  </div>
</div>

<script>
let nextArt = 10836;
async function loadState() {
  const d = await (await fetch('/api/state')).json();
  document.getElementById('sup_num').value = d.next_bp_num;
  nextArt = d.next_art_num;
  document.getElementById('stateInfo').textContent =
    `Bestand: ${d.bp_count} Kontakte (nächste Lief.-Nr. ${d.next_bp_num}) · ${d.art_count} Artikel (nächste Art.-Nr. ${d.next_art_num})`;
}
function addRow(a) {
  const tr = document.createElement('tr');
  const nr = a.artikel_nr || nextArt++;
  tr.innerHTML = `
    <td><input class="a-nr" value="${nr}"></td>
    <td><input class="a-bez" value="${(a.bezeichnung||'').replace(/"/g,'&quot;')}"></td>
    <td><input class="a-ean" value="${a.ean||''}"></td>
    <td><input class="a-her" value="${(a.hersteller||'').replace(/"/g,'&quot;')}"></td>
    <td><input class="a-mpn" value="${a.herstellernummer||''}"></td>
    <td><input class="a-ek" value="${a.ek_preis||''}"></td>
    <td><input class="a-vk" value="${a.vk_preis||''}"></td>
    <td class="a-online" style="font-size:11px; color:#a1a1a6;">${a.ean ? `<a href="https://www.idealo.de/preisvergleich/MainSearchProductCategory.html?q=${encodeURIComponent(a.ean)}" target="_blank" style="color:#64d2ff; text-decoration:none;">🔍 idealo</a>` : '–'}</td>
    <td><input class="a-mng" value="${a.menge||'1'}"></td>
    <td><button class="btn btn-dark" style="padding:4px 7px;" onclick="this.closest('tr').remove()">✕</button></td>
  `;
  document.getElementById('artBody').appendChild(tr);
}
function collectSupplier() {
  return {
    lieferantennummer: document.getElementById('sup_num').value.trim(),
    firma1: document.getElementById('sup_firma1').value.trim(),
    ustid: document.getElementById('sup_ustid').value.trim(),
    strasse: document.getElementById('sup_strasse').value.trim(),
    hausnummer: document.getElementById('sup_hnr').value.trim(),
    plz: document.getElementById('sup_plz').value.trim(),
    ort: document.getElementById('sup_ort').value.trim(),
    land: document.getElementById('sup_land').value.trim(),
    email: document.getElementById('sup_email').value.trim(),
    tel: document.getElementById('sup_tel').value.trim(),
    iban: document.getElementById('sup_iban').value.trim(),
    bic: document.getElementById('sup_bic').value.trim(),
    bankname: document.getElementById('sup_bank').value.trim(),
    erloesart: document.getElementById('sup_erloes').value,
    eigentuemer_id: document.getElementById('sup_owner').value.trim(),
  };
}
function collectArticles() {
  return Array.from(document.querySelectorAll('#artBody tr')).map(tr => ({
    artikel_nr: tr.querySelector('.a-nr').value.trim(),
    bezeichnung: tr.querySelector('.a-bez').value.trim(),
    ean: tr.querySelector('.a-ean').value.trim(),
    hersteller: tr.querySelector('.a-her').value.trim(),
    herstellernummer: tr.querySelector('.a-mpn').value.trim(),
    ek_preis: tr.querySelector('.a-ek').value.trim(),
    vk_preis: tr.querySelector('.a-vk').value.trim(),
    menge: tr.querySelector('.a-mng').value.trim() || '1',
  }));
}
async function parseFile() {
  const inp = document.getElementById('srcFile');
  if (!inp.files.length) return;
  const st = document.getElementById('parseStatus');
  st.textContent = 'Lese Datei…';
  const fd = new FormData();
  fd.append('file', inp.files[0]);
  let d;
  try {
    const resp = await fetch('/api/parse_file', {method:'POST', body:fd});
    if (!resp.ok) {
      const txt = await resp.text();
      st.textContent = `⚠️ Serverfehler (${resp.status}): ${txt.slice(0, 140)}`;
      return;
    }
    d = await resp.json();
  } catch (e) {
    st.textContent = '⚠️ Verbindungs-/Antwortfehler: ' + e.message;
    return;
  }
  if (!d.success) { st.textContent = '⚠️ ' + (d.error || 'Fehler'); return; }
  const s = d.supplier || {};
  if (s.firma1) document.getElementById('sup_firma1').value = s.firma1;
  if (s.ustid) document.getElementById('sup_ustid').value = s.ustid;
  if (s.strasse) document.getElementById('sup_strasse').value = s.strasse;
  if (s.hausnummer) document.getElementById('sup_hnr').value = s.hausnummer;
  if (s.plz) document.getElementById('sup_plz').value = s.plz;
  if (s.ort) document.getElementById('sup_ort').value = s.ort;
  if (s.land) document.getElementById('sup_land').value = s.land;
  if (s.email) document.getElementById('sup_email').value = s.email;
  if (s.tel) document.getElementById('sup_tel').value = s.tel;
  if (s.iban) document.getElementById('sup_iban').value = s.iban;
  if (s.bic) document.getElementById('sup_bic').value = s.bic;
  if (s.bankname) document.getElementById('sup_bank').value = s.bankname;
  document.getElementById('artBody').innerHTML = '';
  (d.articles || []).forEach(addRow);
  const modeNote = d.mode ? ` (${d.mode})` : '';
  st.textContent = d.warning ? ('⚠️ ' + d.warning) : `✓ ${(d.articles||[]).length} Artikel geladen${modeNote}.`;
}
async function downloadCsv(url, payload, fallbackName) {
  const r = await fetch(url, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)});
  const blob = await r.blob();
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = fallbackName;
  a.click();
  URL.revokeObjectURL(a.href);
}
function exportSupplier() {
  downloadCsv('/api/export_supplier_csv', {supplier: collectSupplier()}, `ZUM_HOCHLADEN_LIEFERANT_${_uploadStamp()}.csv`);
}
function exportArticles() {
  downloadCsv('/api/export_articles_csv', {supplier: collectSupplier(), articles: collectArticles()}, `ZUM_HOCHLADEN_ARTIKEL_${_uploadStamp()}.csv`);
}
function parseDeNum(v) {
  const s = String(v || '').replace(/[€EUR\s]/g, '').replace(',', '.');
  const n = parseFloat(s);
  return isNaN(n) ? null : n;
}
function fmtDeNum(n) {
  return n.toFixed(2).replace('.', ',');
}
function roundUp10Cent(n, minVk) {
  const r = Math.ceil(n * 10 - 1e-9) / 10;
  return Math.max(r, minVk);
}
function calcMinVkFromEk(ek) {
  const pct = (parseFloat(document.getElementById('calc_margin').value) || 35) / 100;
  const mode = document.getElementById('calc_mode').value;
  const mwst = 1 + ((parseFloat(document.getElementById('calc_mwst').value) || 19) / 100);
  const minVk = parseFloat(document.getElementById('calc_minvk').value) || 1.0;
  const netVk = mode === 'marge' ? (ek / (1 - pct)) : (ek * (1 + pct));
  return roundUp10Cent(netVk * mwst, minVk);
}
function calcAllVK() {
  let count = 0;
  document.querySelectorAll('#artBody tr').forEach(tr => {
    const ek = parseDeNum(tr.querySelector('.a-ek').value);
    if (ek !== null && ek > 0) {
      const vk = calcMinVkFromEk(ek);
      tr.querySelector('.a-vk').value = fmtDeNum(vk);
      tr.dataset.minVk = vk.toFixed(2);
      count++;
    }
  });
  document.getElementById('priceStatus').textContent = `✓ VK für ${count} Artikel berechnet.`;
}
async function runOnlinePriceCheck() {
  const rows = Array.from(document.querySelectorAll('#artBody tr'));
  if (!rows.length) return;
  const st = document.getElementById('priceStatus');
  calcAllVK();
  const rule = document.getElementById('calc_online_rule').value;
  const minVkFloor = parseFloat(document.getElementById('calc_minvk').value) || 1.0;
  const batchSize = 15;
  let done = 0;

  for (let start = 0; start < rows.length; start += batchSize) {
    const slice = rows.slice(start, start + batchSize);
    st.textContent = `🌐 Prüfe Online-Preise ${start + 1}–${Math.min(start + batchSize, rows.length)} von ${rows.length}…`;
    const payload = {
      items: slice.map((tr, i) => ({
        index: start + i,
        ean: tr.querySelector('.a-ean').value.trim(),
        bezeichnung: tr.querySelector('.a-bez').value.trim(),
        hersteller: tr.querySelector('.a-her').value.trim(),
        ek_preis: tr.querySelector('.a-ek').value.trim(),
      }))
    };
    const resp = await fetch('/api/price_check', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(payload),
    });
    const d = await resp.json();
    if (!d.success) {
      st.textContent = '⚠️ ' + (d.error || 'Online-Check fehlgeschlagen');
      return;
    }
    for (const r of (d.results || [])) {
      const tr = rows[r.index];
      const cell = tr.querySelector('.a-online');
      const ean = tr.querySelector('.a-ean').value.trim();
      const idealoUrl = `https://www.idealo.de/preisvergleich/MainSearchProductCategory.html?q=${encodeURIComponent(ean || tr.querySelector('.a-bez').value.trim())}`;
      if (r.price) {
        const minVk = parseFloat(tr.dataset.minVk || '1.0');
        const link = r.link || idealoUrl;
        const tip = ((r.title || '') + (r.shipping > 0 ? ` | inkl. ${fmtDeNum(r.shipping)} € Versand` : '')).replace(/"/g, '&quot;');
        const shipTag = r.shipping > 0 ? ' 📦' : '';
        if (r.price < minVk) {
          cell.innerHTML = `<a href="${link}" target="_blank" title="${tip}" style="color:#ff9f0a; font-weight:600; text-decoration:none;">⚠️ ${fmtDeNum(r.price)} €${shipTag}</a> <span style="opacity:.7;">(${r.source || 'Web'})</span>`;
        } else {
          cell.innerHTML = `<a href="${link}" target="_blank" title="${tip}" style="color:#30d158; font-weight:600; text-decoration:none;">✓ ${fmtDeNum(r.price)} €${shipTag}</a> <span style="opacity:.7;">(${r.source || 'Web'})</span>`;
          if (rule === 'match_up' && (r.price - 0.10) > minVk) {
            const target = Math.max(minVk, Math.floor((r.price - 0.05) * 10) / 10);
            tr.querySelector('.a-vk').value = fmtDeNum(Math.max(target, minVkFloor));
          }
        }
      } else {
        cell.innerHTML = `<a href="${idealoUrl}" target="_blank" style="color:#64d2ff; text-decoration:none;">– 🔍 idealo</a>`;
      }
      done++;
    }
  }
  st.textContent = `✓ Online-Vergleich für ${done} Artikel abgeschlossen.`;
}

async function runDedupCheck() {
  const rows = Array.from(document.querySelectorAll('#artBody tr'));
  if (!rows.length) return;
  const st = document.getElementById('priceStatus');
  st.textContent = '🛡️ Prüfe auf Dubletten…';

  rows.forEach(tr => {
    tr.style.background = '';
    delete tr.dataset.isDup;
  });

  const payload = {
    items: rows.map((tr, i) => ({
      index: i,
      ean: (tr.querySelector('.a-ean')?.value || '').trim(),
      hersteller: (tr.querySelector('.a-her')?.value || '').trim(),
      herstellernummer: (tr.querySelector('.a-mpn, .a-hnr')?.value || '').trim(),
      bezeichnung: (tr.querySelector('.a-bez')?.value || '').trim(),
    }))
  };

  const resp = await fetch('/api/dedup_check', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(payload),
  });
  const d = await resp.json();
  if (!d.success) {
    st.textContent = '⚠️ ' + (d.error || 'Dubletten-Prüfung fehlgeschlagen');
    return;
  }

  const dups = d.duplicates || [];
  if (!dups.length) {
    st.textContent = `✓ Keine Dubletten gefunden (${rows.length} neue Artikel).`;
    return;
  }

  for (const dup of dups) {
    const tr = rows[dup.index];
    if (!tr) continue;
    tr.style.background = 'rgba(255, 69, 58, 0.22)';
    tr.dataset.isDup = '1';
    const cell = tr.querySelector('.a-online');
    if (cell) {
      const nrTxt = dup.flour_nr ? ` (flour #${dup.flour_nr})` : '';
      cell.innerHTML = `<span style="color:#ff453a; font-weight:600;">⚠️ Dublette: ${dup.reason}${nrTxt}</span>`;
    }
  }

  st.textContent = `⚠️ ${dups.length} Dublette(n) gefunden und markiert.`;
  if (confirm(`${dups.length} Dublette(n) gefunden und rot markiert.\n\nSollen diese jetzt direkt aus der Liste entfernt werden, damit nur neue Artikel exportiert werden?`)) {
    rows.forEach(tr => { if (tr.dataset.isDup === '1') tr.remove(); });
    const left = document.querySelectorAll('#artBody tr').length;
    st.textContent = `✓ ${dups.length} Dublette(n) entfernt — ${left} neue Artikel bereit für den Export.`;
  }
}

function _uploadStamp() {
  const d = new Date();
  const pad = n => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())}_${pad(d.getHours())}-${pad(d.getMinutes())}`;
}

loadState();
</script>
</body>
</html>
"""


@app.route("/")
def index():
    return render_template_string(HTML)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5001, debug=False)
