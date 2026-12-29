"""Planung 29.12.2026. Nur lokale Simulation, keine Bestandsreservierung.
Vergleichswerte laut STATUS.md vom 28.12. für zehn Stück, bei kleineren
Mengen nur Szenario mit unverändertem einmaligem Fremdporto.
Warensendung ab Januar 2027 bis 1 kg, Passform und Materialkosten offen.
"""
import csv
from pathlib import Path
from math import ceil

base = Path(__file__).resolve().parent
with (base.parents[2]/'shared/latest_flour.csv').open(encoding='utf-8-sig') as source:
    costs = {next(iter(row.values())):float(row['Einkauf Preis 0'].replace(',','.'))
             for row in csv.DictReader(source,delimiter=';') if row['Einkauf Preis 0']}

def eur(x):
    return '' if x is None else f'{x:.2f}'.replace('.',',')

with (base/'Pica-Warensendung-2027.csv').open('w',encoding='utf-8-sig',newline='') as out:
    write=csv.writer(out,delimiter=';').writerow
    write(['Modell','Stückliste flour','EK netto','Porto netto','Arbeit','Material Annahme','Mindestpreis brutto inkl. Versand','Vergleich brutto','Vergleichsbasis','DB beim Vergleich','Ziel erreicht','Versandprüfung'])
    def test(name,parts,price=None,basis='offen',porto=3.10):
        ek=sum(costs[k]*n for k,n in parts.items())
        for material in [0,.5]:
            fixed=ek+porto+2+material+.35
            floor=ceil(100*max((fixed+4)/(1/1.19-.12),fixed/(.85/1.19-.12))-1e-9)/100
            db=None if price is None else price/1.19-.12*price-fixed
            write([name,' + '.join(f'{n} × {k}' for k,n in parts.items()),*map(eur,[ek,porto,2,material,floor,price]),basis,eur(db),'' if price is None else ('ja' if price>=floor else 'nein'),'offen'])
    for name,key,unit,ship in [('Dry 3030','10713',9.49,2.9),('BIG Ink Weiß (Beispiel)','10715',6.37,7.19),('Instant White','10694',1.48,6.71),('Classic 540/24','10647',None,None)]:
        for n in (1,2,3,4,5,6,8,10):
            if unit:
                test(name,{key:n},unit*n+ship,'28.12.2026' if n==10 else 'Porto angenommen')
            else:
                test(name,{key:n})
    test('Classic 540/24 Hermes Bestand prüfen',{'10647':100},porto=6/1.19)
    test('Dry + 4050',{'10713':1,'10645':1})
    test('BIG Ink vier Farben',dict.fromkeys(['10715','10717','10719','10721'],1))
    for n in (5,10,12,20):
        test('Classic + Spitzer 560-12',{'10647':n,'10711':1})
