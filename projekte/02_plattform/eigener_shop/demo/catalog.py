"""Generate demo offers from local flour rows and the single-unit photos."""
import csv
import json
from decimal import Decimal
from pathlib import Path

here = Path(__file__).resolve().parent
shared = here.parents[3] / 'shared'
names = {'15930': ('Lasur-Flächenstreicher', '30 × 120 mm · Mischborste'),
         '15800': ('Bauplane', '4 × 5 m · Schwarz'),
         '15985': ('Lackier-Rollerset', '11 cm · Mit Griff und Wanne')}
with (shared/'latest_flour.csv').open(encoding='utf-8-sig', newline='') as f:
    rows = {r['Artikel-Nr']: r for r in csv.DictReader(f, delimiter=';') if r['Artikel-Nr'] in names}
offers = []
for sku, (name, detail) in names.items():
    row = rows[sku]
    cents = Decimal(row['Preis: Endkundenpreis'].replace(',', '.')) * 100
    if not cents.is_finite() or cents <= 0 or int(cents) != cents:
        raise ValueError(sku)
    photo = shared / 'articles' / sku / '02.webp'
    (here / (sku+'.webp')).write_bytes(photo.read_bytes())
    offers.append(dict(id='merqonn-'+sku, sellerId='merqonn', productId=row['EAN'],
                       name=name, detail=detail, cents=int(cents), image=sku+'.webp'))
(here/'offers.js').write_text('const offers = '+json.dumps(offers, ensure_ascii=False, indent=2)+';\n')
