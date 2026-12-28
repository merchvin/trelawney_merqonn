"""Lokale Tabellenprüfung und redaktionelle Texte für Pica 2026/27."""
from merqonn_listing import render_listing
import re
import subprocess
from functools import lru_cache

ROW = re.compile(r'^\s*(\d[\d/-]*)\s+(.+?)\s+(4260056\s*\d{6})\s+(\d+)\s+'
                 r'(?:pencils|markers|pens)\s+(4260056\s*\d{6})\b')

# Redaktionelle Bausteine nach deutscher Produktseite und Verpackungstabelle.
TEXTS = {
    '559-50': (53, 'Classic Double 559', 'Markierstift', 'Rot und Blau',
        'Zwei Farben, ein Stift – für übersichtliche Markierungen und Kontrollarbeiten.',
        'Mit dem Pica Classic Double 559 wechseln Sie durch einfaches Umdrehen zwischen Rot und Blau. '
        'So können Sie Arbeitsschritte oder Prüfergebnisse farblich voneinander unterscheiden.',
        ['Eine rote und eine blaue Spitze an jedem Stift', 'Beidseitig angespitzt und sofort einsatzbereit',
         'Kräftige Minen mit guter Farbabgabe', 'Leicht anzuspitzendes Holz aus nachhaltig bewirtschafteten Wäldern'],
        'Kennzeichnen Sie in Werkstatt und Industrie beispielsweise Prüfstellen in Rot und erledigte Arbeiten in Blau.',
        'Markierstiften'),
    '540/24-100': (50, 'Classic 540', 'Zimmermannsbleistift', 'Graphit',
        'Ein ovaler Holzstift für kräftige Anrisse.',
        'Mit der festen 2H-Grafitmine zeichnen Sie Maße und Schnittlinien auf Holz an.',
        ['Bruchfeste Grafitmine', 'Leicht anzuspitzendes Holz', 'Ovale Stiftform'],
        'Übertragen Sie Maße auf Bretter oder markieren Sie die Schnittlinie vor dem Sägen.',
        'Zimmermannsbleistiften'),
    '3030': (11, 'Dry Longlife 3030', 'Druckbleistift', 'Graphit',
        'Die Mine bleibt beim Anzeichnen fest in Position.',
        'Die Power-Lock-Mechanik hält die Mine. Eine Kappe am Drücker und ein Dichtring am Schaft schützen den Stift vor Staub und Nässe.',
        ['Fester Minenhalt beim Markieren', 'Schutz am Drücker und am Schaft', 'Grafitmine mit Härtegrad 2B'],
        'Zeichnen Sie bei der Montage Bohrpunkte an oder übertragen Sie Maße auf Werkstücke.',
        'Druckbleistiften'),
    '532/52': (58, 'Classic Instant-White 532/52', 'Permanentstift', 'Weiß',
        'Weiße Markierungen ohne Schütteln oder Pumpen.',
        'Mit dem Instant-White Pen können Sie direkt losschreiben. Pica empfiehlt, den Stift waagerecht zu lagern.',
        ['Permanente Tinte auf Wasserbasis', 'Nach spätestens 20 Sekunden wasser- und wischfest',
         'Frei von Xylol und Toluol'],
        'Beschriften Sie dunkle Werkstücke oder markieren Sie Prüfstellen mit weißer Tinte.',
        'Permanentstiften'),
}
for code, color in [('170/40','Rot'), ('170/41','Blau'), ('170/46','Schwarz'), ('170/52','Weiß')]:
    TEXTS[code] = (35, 'BIG Ink XL ' + code, 'Tieflochmarker', color,
        'Bohrpunkte und gut sichtbare Linien mit demselben Marker anzeichnen.',
        f'Mit dem BIG Ink XL setzen Sie Markierungen in {color} durch Öffnungen hindurch. '
        'Auch für breitere Linien auf glatten, trockenen Flächen eignet sich die Spitze.',
        ['Permanentmarker und Tieflochmarker in einem', 'Weiche, formstabile Spitze', 'Nachfüllbar'],
        'Markieren Sie bei der Montage die Bohrlöcher durch einen Beschlag, bevor Sie ihn abnehmen.',
        'Tieflochmarkern')


@lru_cache(maxsize=2)
def index(path, version):
    text = subprocess.run(['pdftotext', '-layout', str(path), '-'], capture_output=True,
                          timeout=30, check=True).stdout.decode('utf-8')
    if '2026/27' not in text[:1500]:
        raise ValueError('Bitte die Pica-Katalogausgabe 2026/27 prüfen.')
    entries = []
    for page, section in enumerate(text.split('\f'), 1):
        for line in section.splitlines():
            match = ROW.match(line)
            if match:
                code, details, single, amount, pack = match.groups()
                entries.append((code, page, single.replace(' ', ''), int(amount),
                                pack.replace(' ', ''), ' '.join(details.split())))
    return entries


def proposal(fl, path):
    if fl['lieferant_nr'] != '70021' or not fl['basis_nr']:
        raise ValueError('Die lokale Katalogprüfung unterstützt derzeit Pica-Bundles von Lieferant 70021.')
    rows = index(path, path.stat().st_mtime_ns)
    matches = [r for r in rows if r[2] == fl['basis_ean'] and str(r[3]) == fl['bundle_menge']]
    if len(matches) != 1:
        raise ValueError('Keine eindeutige Katalogzeile für Basis-EAN und Stückzahl. Bitte manuell prüfen.')
    code, page, single, amount, pack, details = matches[0]
    if fl['angebot_ean'] != pack:
        raise ValueError(f'Packungs-EAN in flour {fl["angebot_ean"] or "fehlt"} · Katalog {pack} (S. {page}). Bitte zuerst in flour klären.')
    if code not in TEXTS:
        raise ValueError(f'Katalognummer {code} auf Seite {page} gefunden. Text noch nicht vorbereitet.')
    source, model, kind, color, lead, text, benefits, use, plural = TEXTS[code]
    title = f'{amount}x Pica {model} {kind} {color}'
    if code == '559-50':
        title = f'{amount}x Pica Classic Double 559-50 Markierstift Rot Blau Kontrollstift Holzstift'
    specs = {'Marke':'Pica', 'Herstellernummer':code, 'EAN':pack, 'Produktart':kind,
             'Farbe':color, 'Stückzahl':str(amount), 'Angebotspaket':'Ja'}
    warnings = []
    if fl['herstellernummer'] != code:
        warnings.append(f'Herstellernummer in flour: {fl["herstellernummer"] or "fehlt"} · Katalog: {code}')
    length = re.search(r'(\d+(?:[.,]\d+)?)\s*cm', details)
    local = re.search(r'(\d+(?:[.,]\d+)?)\s*cm', fl['bezeichnung'], re.I)
    if length and local and local[1].replace(',', '.') != length[1].replace(',', '.'):
        warnings.append(f'Länge in flour: {local[0]} · Katalog: {length[0]}. Länge vor Veröffentlichung prüfen.')
    facts = {'Hersteller':'Pica-Marker GmbH', 'Modell':model, 'Herstellerartikelnummer':code,
             'Schreibfarben' if code == '559-50' else 'Schreibfarbe':color}
    if code == '540/24-100':
        facts.update({'Härtegrad':'2H', 'Stiftlänge':'24 cm'})
    if code == '3030':
        facts['Härtegrad'] = '2B'
    facts.update({'Verpackungseinheit':f'{amount} Stück', 'EAN':pack})
    heading = 'Zweifarbiger Markierstift' if code == '559-50' else kind
    supply = (f'1 Originalschachtel mit {amount} Pica {model} {plural}.'
              if code == '559-50' else f'{amount} × Pica {model}, {kind}, {color}.')
    body = render_listing(dict(produkt=f'Pica {model} – {heading}', kernnutzen=lead,
        einleitung=text, vorteile=benefits, daten=facts, anwendung=use, lieferumfang=supply))
    return dict(title=title, specs=specs, html=body, description=text, page=page, source=source,
                warnings=warnings, single=single, pack=pack, amount=amount)
