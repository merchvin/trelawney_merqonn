"""Ein gemeinsamer Artikeltext für Katalog, Gemini und Ollama. Ohne Kanalrahmen."""
from html import escape

COPY_RULE = (
    '3. beschreibung ist ein JSON-Objekt mit folgenden Feldern: '
    '"produkt" (Überschrift mit Modell), "kernnutzen" (ein kurzer Satz), '
    '"einleitung" (ein bis zwei Sätze in Sie-Form), "vorteile" (Liste kurzer Texte), '
    '"daten" (Objekt aus Eigenschaft und Wert als Text), "anwendung" (konkrete Beispiele), '
    '"lieferumfang" (genaue Menge und Artikel). Nur Klartext, kein HTML. '
    'Nur belegte Produktangaben verwenden. Keine Versandversprechen, Preise, internen Nummern '
    'oder erfundenen Eigenschaften. Unbekannte Daten weglassen.\n'
)


def render_listing(copy):
    if not isinstance(copy, dict):
        raise ValueError('Strukturierte MerQonn-Beschreibung fehlt.')

    def text(value):
        if not isinstance(value, (str, int, float)) or not str(value).strip():
            raise ValueError('Unvollständige Produktbeschreibung. Bitte Angaben prüfen.')
        return escape(str(value).strip())

    def heading(value):
        return f'<h3 style="color:#1B5352;">{text(value)}</h3>'

    benefits = copy.get('vorteile')
    facts = copy.get('daten')
    if not isinstance(benefits, list) or not benefits or not isinstance(facts, dict) or not facts:
        raise ValueError('Produktvorteile oder technische Daten fehlen.')
    items = ''.join(f'<li>{text(item)}</li>' for item in benefits)
    rows = ''.join(f'<tr><th scope="row">{text(key)}</th><td>{text(value)}</td></tr>'
                   for key, value in facts.items())
    return '\n'.join([
        heading(copy.get('produkt')),
        f'<p><strong>{text(copy.get("kernnutzen"))}</strong></p>',
        f'<p>{text(copy.get("einleitung"))}</p>',
        '<div class="mq-highlights">', heading('Ihre Vorteile'), f'<ul>{items}</ul></div>',
        heading('Technische Daten'), f'<table class="mq-specs"><tbody>{rows}</tbody></table>',
        heading('Anwendungsbereiche'), f'<p>{text(copy.get("anwendung"))}</p>',
        heading('Lieferumfang'), f'<p><strong>{text(copy.get("lieferumfang"))}</strong></p>',
    ])
