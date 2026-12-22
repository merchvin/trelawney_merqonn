import base64
import csv
import io
import json
import re
import urllib.error
import urllib.request
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "gemini_config.json"
FLOUR_CSV_PATH = Path.home() / "trelawney" / "shared" / "latest_flour.csv"

DEFAULT_GEMINI_CONFIG = {
    "api_key": "",
    "image_model": "gemini-2.5-flash-image",
    "text_model": "gemini-2.5-flash",
}


def load_gemini_config():
    cfg = dict(DEFAULT_GEMINI_CONFIG)
    if CONFIG_PATH.exists():
        try:
            saved = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                for k in cfg:
                    if k in saved and saved[k] is not None:
                        cfg[k] = str(saved[k]).strip()
                return cfg
        except (OSError, ValueError, json.JSONDecodeError):
            pass
    save_gemini_config(cfg)
    return cfg


def save_gemini_config(cfg):
    clean = {
        "api_key": str(cfg.get("api_key", "")).strip(),
        "image_model": str(cfg.get("image_model") or DEFAULT_GEMINI_CONFIG["image_model"]).strip(),
        "text_model": str(cfg.get("text_model") or DEFAULT_GEMINI_CONFIG["text_model"]).strip(),
    }
    CONFIG_PATH.write_text(json.dumps(clean, indent=2, ensure_ascii=False), encoding="utf-8")
    return clean


def lookup_flour_article(artikel_nr):
    """Liest Stammdaten (inkl. Basisartikel-EAN) fuer eine Artikel-Nr aus latest_flour.csv."""
    art = str(artikel_nr or "").strip()
    if not art or not FLOUR_CSV_PATH.exists():
        return None
    raw = FLOUR_CSV_PATH.read_text(encoding="utf-8-sig", errors="replace")
    rows = list(csv.DictReader(io.StringIO(raw), delimiter=";"))
    ean_by_art = {}
    for r in rows:
        a = (r.get("Artikel-Nr") or "").strip()
        e = (r.get("EAN") or "").strip()
        if a and e:
            ean_by_art[a] = e
    for r in rows:
        if (r.get("Artikel-Nr") or "").strip() == art:
            ref = (r.get("Bundle Artikelnummer: 0") or "").strip()
            return {
                "artikel_nr": art,
                "bezeichnung": (r.get("Bezeichnung") or "").strip(),
                "hersteller": (r.get("Hersteller") or "").strip(),
                "herstellernummer": (r.get("Herstellernummer") or "").strip(),
                "lieferant_nr": (r.get("Einkauf Lieferant Nummer 0") or "").strip(),
                "bundle_ref": ref,
                "bundle_menge": (r.get("Bundle Menge: 0") or "").strip(),
                "ean": ean_by_art.get(ref) or (r.get("EAN") or "").strip(),
                "vk_brutto": (r.get("Preis: Endkundenpreis") or "").strip(),
                "hermes": (r.get("Individualfeld: Hermes-Paket") or "").strip(),
                "langtext": (r.get("Langtext") or "").strip(),
                "ebay_kategorie": (r.get("Individualfeld: eBay-Kategorie") or "").strip(),
                "ebay_merkmale": (r.get("Individualfeld: eBay-Merkmale") or "").strip(),
                "online_titel": (r.get("Individualfeld: Online-Titel") or "").strip(),
                "online_beschreibung": (r.get("Individualfeld: Online-Beschreibung") or "").strip(),
            }
    return None


def _gemini_post(model, api_key, payload, timeout=90):
    if not api_key:
        raise RuntimeError("Kein Gemini API-Key hinterlegt (bitte in den KI-Einstellungen speichern).")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:400]
        if exc.code == 429:
            raise RuntimeError(f"Gemini Limit erreicht (HTTP 429) – kurz warten oder Modell/Tarif pruefen: {detail}") from exc
        raise RuntimeError(f"Gemini HTTP {exc.code}: {detail}") from exc
    except Exception as exc:
        raise RuntimeError(f"Gemini-Verbindungsfehler: {exc}") from exc


def generate_scene_image(source_img_bytes, mime_type="image/jpeg", scene_hint="", article_info=None):
    """Erzeugt ein realistisches Szenenfoto aus einem Zusatzfoto (nicht aus 01.webp)."""
    cfg = load_gemini_config()
    b64_in = base64.b64encode(source_img_bytes).decode("utf-8")

    product_name = (article_info or {}).get("bezeichnung") or "das abgebildete Produkt"
    scene_text = (scene_hint or "").strip() or "natuerliche, helle Alltagsszene auf einem warmen Holztisch bei weichem Tageslicht"

    prompt = (
        f"Erstelle ein hochwertiges, fotorealistisches E-Commerce-Szenenfoto fuer: {product_name}. "
        "Behalte das exakte Produkt aus dem Referenzfoto unveraendert in Form, Farbe, Proportion und Aufdruck bei. "
        f"Platziere es glaubwuerdig in folgender Umgebung: {scene_text}. "
        "Kein Text, keine Logos, keine Wasserzeichen, keine Preise im Bild. "
        "Professionelle Produktfotografie, natuerliche Schatten, gestochen scharf."
    )

    payload = {
        "contents": [{
            "parts": [
                {"text": prompt},
                {"inline_data": {"mime_type": mime_type, "data": b64_in}},
            ]
        }],
        "generationConfig": {
            "responseModalities": ["TEXT", "IMAGE"],
        },
    }

    data = _gemini_post(cfg["image_model"], cfg["api_key"], payload, timeout=110)
    for cand in data.get("candidates") or []:
        for part in (cand.get("content") or {}).get("parts") or []:
            inline = part.get("inlineData") or part.get("inline_data")
            if inline and inline.get("data"):
                return base64.b64decode(inline["data"])
    raise RuntimeError("Gemini hat kein Bild zurueckgegeben (evtl. anderes Bild-Modell waehlen).")


MERQONN_GREEN = "#1B5352"


def apply_merqonn_h3(html_text):
    s = str(html_text or "").strip()
    if not s:
        return ""
    return re.sub(r"<h3(?:\s+[^>]*)?>", f'<h3 style="color:{MERQONN_GREEN};">', s, flags=re.IGNORECASE)


def build_listing_prompt(article_info=None, extra_notes=""):
    info = article_info or {}
    bundle_menge = str(info.get("bundle_menge") or "").strip()
    is_bundle = bool(bundle_menge and bundle_menge not in ("0", "1"))
    offer_type = f"Bundle-Angebot ({bundle_menge} Stueck)" if is_bundle else "Einzelartikel"

    context_lines = [
        f"Angebotstyp: {offer_type}",
        f"Bezeichnung (flour): {info.get('bezeichnung') or '-'}",
        f"Marke / Hersteller: {info.get('hersteller') or '-'}",
        f"Herstellernummer (MPN): {info.get('herstellernummer') or '-'}",
        f"EAN: {info.get('basis_ean') or info.get('ean') or '-'}",
        f"Endpreis brutto: {info.get('vk_brutto') or '-'} EUR",
        f"Vorhandener Langtext: {(info.get('langtext') or '-')[:600]}",
        f"Zusatzhinweise: {extra_notes or '-'}",
    ]
    if is_bundle:
        context_lines.insert(2, f"Bundle-Menge: {bundle_menge}")

    menge_rule = (
        f"mit genauer Bundle-Menge ({bundle_menge}x), "
        if is_bundle
        else "mit Marke (falls vorhanden) und den wichtigsten Suchbegriffen, "
    )
    return (
        f"Du erstellst eine verkaufsstarke deutsche eBay.de-Artikelbeschreibung fuer ein {offer_type}.\n"
        "Stammdaten:\n" + "\n".join(context_lines) + "\n\n"
        "STRIKTE REGELN:\n"
        "1. Antworte ausschliesslich als gueltiges JSON mit den Schluesseln: "
        '"titel", "html", "ebay_kategorie", "ebay_merkmale".\n'
        f"2. titel: Maximal 80 Zeichen, verkaufsstark, {menge_rule}keine Sonderzeichen-Spams.\n"
        "3. html: Nur einfaches HTML fuer den flour- & eBay-Editor (ausschliesslich <h3 style=\"color:#1B5352;\">, <p>, <ul>, <li>, <b>, <hr> – "
        "KEIN <div>, KEIN <table>, KEINE class-Attribute, KEIN <script>). Keine internen Artikelnummern nennen. "
        "Klare Vorteile, technische Daten/Lieferumfang als Liste und kurzer Hinweis auf versicherten Versand mit Sendungsverfolgung.\n"
        "4. ebay_kategorie: Passende numerische eBay.de Kategorie-ID als String.\n"
        "5. ebay_merkmale: Semikolon-getrennte eBay-Artikelmerkmale im Format 'Key=Wert; Key2=Wert2'. "
        "Immer 'Marke=<Herstellername>' (sofern bekannt) sowie relevante Produktmerkmale (z. B. Produktart, Farbe, Material, Einsatzbereich) angeben."
    )


def generate_listing_copy(img_bytes=None, mime_type="image/jpeg", article_info=None, extra_notes=""):
    """Schlaegt Titel (<= 80 Zeichen), HTML, Kategorie-ID und Merkmale vor."""
    cfg = load_gemini_config()
    parts = [{"text": build_listing_prompt(article_info, extra_notes)}]
    if img_bytes:
        parts.append({"inline_data": {"mime_type": mime_type, "data": base64.b64encode(img_bytes).decode("utf-8")}})

    payload = {
        "contents": [{"parts": parts}],
        "generationConfig": {
            "responseMimeType": "application/json",
        },
    }

    data = _gemini_post(cfg["text_model"], cfg["api_key"], payload, timeout=60)
    text_out = ""
    for cand in data.get("candidates") or []:
        for part in (cand.get("content") or {}).get("parts") or []:
            if part.get("text"):
                text_out += part["text"]

    text_out = re.sub(r"^```json\s*|\s*```$", "", text_out.strip())
    parsed = json.loads(text_out)
    return {
        "titel": str(parsed.get("titel") or "")[:80].strip(),
        "html": apply_merqonn_h3(parsed.get("html")),
        "ebay_kategorie": str(parsed.get("ebay_kategorie") or "").strip(),
        "ebay_merkmale": str(parsed.get("ebay_merkmale") or "").strip(),
    }
