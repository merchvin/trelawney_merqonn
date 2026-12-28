"""Herstellervorschläge ohne Schreibzugriff auf die GPSR-Profile."""
import json
import re
import urllib.request
from urllib.parse import urlsplit


PICA = dict(name="Pica-Marker GmbH", address1="Picastraße 5", postal_code="91356",
            city="Kirchehrenbach", country="DE", phone="+49 9191 320403-0",
            email="info@pica-marker.com", contact_url="https://pica-marker.com")


def lookup(brand, cfg):
    if brand.casefold() in {"pica", "pica-marker", "pica-marker gmbh"}:
        return PICA, ["https://pica-marker.com/impressum/"]
    if not cfg.get("api_key"):
        raise ValueError("Für die Websuche fehlt der Gemini-API-Schlüssel.")
    model = cfg.get("text_model") or "gemini-2.5-flash"
    if not re.fullmatch(r'[a-zA-Z0-9._-]+', model):
        raise ValueError("Bitte Gemini-Modell prüfen.")
    prompt = (
        "Suche das offizielle Hersteller-Impressum der Marke " + json.dumps(brand) +
        ". Keine Händler. Bei Uneindeutigkeit antworte mit {}. Gib ausschließlich ein "
        "JSON-Objekt mit folgenden String-Feldern zurück: " + ", ".join(PICA) +
        ". country als ISO-2-Code. Unbelegte Daten leer lassen. Keine Vermutungen."
    )
    req = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        data=json.dumps({"contents": [{"parts": [{"text": prompt}]}],
                         "tools": [{"google_search": {}}]}).encode(),
        headers={"Content-Type": "application/json", "x-goog-api-key": cfg["api_key"]})
    with urllib.request.urlopen(req, timeout=40) as response:
        candidate = json.load(response)["candidates"][0]
    sources = []
    for chunk in candidate.get("groundingMetadata", {}).get("groundingChunks", []):
        url = chunk.get("web", {}).get("uri", "")
        if url.startswith("https://") and urlsplit(url).hostname and url not in sources:
            sources.append(url)
    if not sources:
        raise ValueError("Keine Webquelle gefunden. Bitte den offiziellen Firmennamen angeben.")
    text = ''.join(p.get('text', '') for p in candidate['content']['parts'])
    obj = json.loads(text[text.index('{'):text.rindex('}') + 1])
    fields = {k: obj[k].strip() for k in PICA if isinstance(obj.get(k), str)}
    if not fields.get("name") or not re.fullmatch("[A-Z]{2}", fields.get("country", "")):
        raise ValueError("Hersteller oder Land unklar. Bitte die Suche präzisieren.")
    if not fields.get("contact_url", "").startswith("https://"):
        fields.pop("contact_url", None)
    return fields, sources
