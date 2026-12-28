"""Lokale Pica-Entwürfe. Keine Uploads, keine Änderung von Preisen oder Beständen."""
import csv
import json
import sys
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHARED = ROOT / 'shared'
CAT = SHARED / 'catalogs/pica'
sys.path[:0] = [str(SHARED), str(ROOT/'apps/fotostudio'), str(ROOT/'apps/ebay_planer')]
from pica_catalog import proposal
from supplier_media import catalog, save, metadata
from online_pricing import _calc_floor_vk, _calc_offer_margin
from ebay_carousel_sync import render_description

# Kalkulationsstand 28.12.2026
CFG = dict(vat_pct=19, ebay_ship_gross=6, ebay_fee_pct=12, ebay_fee_fix=.35,
           ebay_target_db_pct=15, ebay_min_db_eur=4, ebay_undercut_pct=2)
MOTIFS = {
    '10723': ['100-Box', 'Hero_MASTER'],
    '10714': ['Packshot_10', 'Hero-1_', 'Use-1.', 'Feature-1_'],
    '10716': ['Packshot_10', 'Hero-1_', 'Hero-2_'],
    '10718': ['Packshot_10', 'Hero-1_', 'Hero-2_'],
    '10720': ['Hero-1_', 'Hero-2_', 'Hero-3_'],
    '10722': ['Hero-1_', 'Hero-2_', 'Hero-3_'],
    '10695': ['_open_', '_closed_', '_use_1_'],
}


def prepare(nr, rows, out):
    r = rows[nr]
    base = r['Bundle Artikelnummer: 0']
    b = rows[base]
    fl = dict(basis_nr=base, basis_ean=b['EAN'], angebot_ean=r['EAN'],
              lieferant_nr=b['Einkauf Lieferant Nummer 0'], bundle_menge=r['Bundle Menge: 0'],
              hersteller=r['Hersteller'] or b['Hersteller'], herstellernummer=r['Herstellernummer'],
              bezeichnung=r['Bezeichnung'])
    d = proposal(fl, CAT/'Katalog-DE_EN_FR.pdf')
    images = catalog(CAT, nr, fl)
    order = []
    for motif in MOTIFS[nr]:
        key, = [k for k, item in images.items() if motif in item['name']]
        order.append(key)
    folder = out/nr
    if not folder.exists():
        save(folder, CAT, images, {}, order)
    m = metadata(folder)
    specs = d['specs']
    m.update(titel=d['title'], html=d['html'], marke='Pica', gpsr_key='pica',
             herstellernummer=specs['Herstellernummer'],
             ebay_merkmale='; '.join(f'{k}={v}' for k,v in specs.items()))
    (folder/'meta.json').write_text(json.dumps(m, ensure_ascii=False, indent=2))
    ek = float(b['Einkauf Preis 0'].replace(',', '.'))
    qty = d['amount']
    floor = _calc_floor_vk(ek, qty, CFG)
    price = _calc_floor_vk(ek, qty, dict(CFG, ebay_target_db_pct=20))
    db = _calc_offer_margin(ek, qty, price, 0, CFG)['db']
    print(nr, d['title'], d['pack'], floor, price, db, d['warnings'])
    photos = ''.join(f'<a href="{nr}/{i:02}.webp"><img src="{nr}/{i:02}.webp" alt="{escape(images[key]["name"])}"></a>'
                     for i,key in enumerate(order,1))
    (folder/'Vorschau.html').write_text('<meta charset="utf-8">'+render_description(d['html'], nr))
    return format_card(nr,d,photos,ek*qty,floor,price,db)


def format_card(nr,d,photos,cost,floor,price,db):
    def eur(n):
        return f'{n:.2f} €'.replace('.', ',')
    return f'''<section><h2>{nr} · {escape(d['title'])}</h2>
    <p>Packungs-EAN {d['pack']} · <a href="../Katalog-DE_EN_FR.pdf#page={d['page']}">Katalog S. {d['page']}</a>
    · <a href="{nr}/Vorschau.html">Beschreibung mit Karussell</a></p>
    <p>EK netto {eur(cost)} · Mindestpreis {eur(floor)} · <b>Preisvorschlag {eur(price)}</b> · DB {eur(db)}</p>
    {photos}<p>{escape(d['description'])}</p></section>'''


if __name__ == '__main__':
    out = CAT/'Charge-02'
    with (SHARED/'latest_flour.csv').open(encoding='utf-8-sig') as f:
        rows = {r['Artikel-Nr']:r for r in csv.DictReader(f, delimiter=';')}
    cards = [prepare(n, rows, out) for n in MOTIFS]
    (out/'index.html').write_text('''<!doctype html><meta charset=utf-8><title>Pica · Charge 2</title>
    <style>body{background:#edf4f4;color:#163435;font:16px/1.5 system-ui;max-width:980px;margin:3% auto}
    section{background:white;border-radius:12px;padding:1em 2em;margin:1em 0}img{width:23%;height:160px;object-fit:contain}
    a,b{color:#006761}h2{font-size:1.2em}</style><h1>MerQonn · Pica · 7 Entwürfe</h1>
    <p>Je 2 Packungen vorläufig eingeplant. Bestand mit anderen Angeboten abgleichen.
    Preisvorschlag mit 20 % Ziel-DB, mindestens 4 € DB. Untergrenze mit 15 % und mindestens 4 €.
    Versand 6 €, Gebühr 12 % + 0,35 €. Kein Marktvergleich. Erstes Foto ist das Hauptbild.</p>''' + ''.join(cards))
