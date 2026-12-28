"""Lokale Pica-Sichtung, ohne Änderungen an flour oder den Angebotsdaten."""
import csv
import hashlib
import html
import json
import re
import sys
import zipfile
from collections import Counter
from io import BytesIO
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'shared/catalogs/pica'
ARCHIVE = Path.home() / 'Downloads/Datapackage-Entire-Range_Pica-Marker.zip'


def candidates(code, bundle, files):
    code = code.replace('/', '-').upper()
    if not code:
        return []
    aliases = {'546-24-50': '546_BlackandWhite_50er-', '545-24-100': '545-24_FOR-ALL_Box_',
               '560-12': '560-Jumbo_Sharpener_', '505-01': '505-01-SB_Pocket_Bundle_Carpenter_'}
    if code in aliases:
        return list({f[1]:f for f in files if f[0].startswith(aliases[code])}.values())
    hits = []
    for f in files:
        stem = f[0].upper().replace('_', '-')
        if not stem.startswith(code + '-'):
            continue
        if stem.startswith(code + '-SB-'):
            continue
        if bundle and code == '540-24' and stem.startswith('540-24-10-'):
            continue
        if code == '559':
            if '559-10-' in stem or ('BOX' in stem and bundle != '50'):
                continue
        hits.append(f)
    return hits


def main(archive):
    OUT.mkdir(parents=True, exist_ok=True)
    with (ROOT/'shared/latest_flour.csv').open(encoding='utf-8-sig', newline='') as stream:
        rows = {r['Artikel-Nr']:r for r in csv.DictReader(stream, delimiter=';')}
    files, sizes, digests = [], [], set()
    with zipfile.ZipFile(archive) as z:
        for i in z.infolist():
            path = Path(i.filename)
            if i.is_dir() or any(p.startswith(('.', '__MACOSX')) for p in path.parts):
                continue
            data = z.read(i)
            if path.parts[0] == '_Logos' or path.suffix.lower() not in ('.png','.jpg','.jpeg','.tif'):
                continue
            digest = hashlib.sha256(data).hexdigest()
            digests.add(digest)
            with Image.open(BytesIO(data)) as img:
                w,h = img.size
                img.verify()
            sizes.append(max(w,h))
            files.append((path.name,digest + path.suffix.lower(),w,h,i.filename))
        selected = []
        for nr,r in rows.items():
            ref = r['Bundle Artikelnummer: 0']
            base = rows.get(ref,r) if ref else r
            if (r['Einkauf Lieferant Nummer 0'] or base['Einkauf Lieferant Nummer 0']) != '70021':
                continue
            code = base['Einkauf Bestellnummer 0'].strip()
            qty = r['Bundle Menge: 0'] if ref else ''
            hits = candidates(code,qty,files)
            selected.append((nr,r['Bezeichnung'],code,qty,hits))
        selected.sort(key=lambda x:(x[0]!='10724',not x[3],x[0]))
        matches = {f for *_,hits in selected for f in hits}
        for name,dest,w,h,src in matches:
            (OUT/dest).write_bytes(z.read(src))
    manifest = {}
    for nr,name,code,qty,hits in selected:
        manifest[nr] = dict(code=code, qty=qty, name=name, images=[
            dict(file=dest, name=filename, width=w, height=h)
            for filename,dest,w,h,src in hits])
    tmp = OUT/'manifest.json.tmp'
    tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    tmp.replace(OUT/'manifest.json')
    print(len(files),len(digests),min(sizes),max(sizes),len(matches),Counter(bool(x[4]) for x in selected))
    print('Ohne Treffer:',[(nr,code) for nr,_,code,_,hits in selected if not hits])
    print('Bundles:',[(nr,qty,len(hits)) for nr,_,_,qty,hits in selected if qty])
    esc = html.escape
    page = ['''<!doctype html><html lang="de"><meta charset="utf-8"><title>Pica · Bildprüfung</title>
<style>body{background:#12171c;color:#eee;font:16px system-ui;margin:4vw}h1,b{color:#70dfce}
section{border-top:1px solid #53606a;padding:14px 0}article{display:flex;flex-wrap:wrap;gap:12px}
a{width:205px;color:#acd8ff;font-size:13px;overflow-wrap:anywhere;text-decoration:none}
img{width:100%;height:160px;object-fit:contain;background:white;border-radius:6px}small{color:#abb}</style>
<h1>Pica · Bildprüfung</h1><p>Lieferant 70021 · Bundles zuerst. Klick auf ein Bild öffnet das Original.</p>
<p>Zuordnung nach Bestellnummer. Farben, Packungsgrößen und Nutzungsrechte vor Freigabe prüfen.</p>''']
    with (OUT/'Inventar.csv').open('w',encoding='utf-8-sig',newline='') as out:
        writer=csv.writer(out,delimiter=';')
        writer.writerow(['ZIP-Pfad','Breite','Höhe','flour-Kandidaten'])
        for f in files:
            writer.writerow([f[4],f[2],f[3],', '.join(x[0] for x in selected if f in x[4])])
    for nr,name,code,qty,hits in selected:
        page.append(f'<section><b>#{esc(nr)}</b> · {esc(name)} <small> · {esc(code)} · {len(hits)} Bildkandidaten</small>')
        if code in ('546/24-50','545/24-100','560-12','505/01'):
            page.append('<p>Abweichender Dateiname · Variante und Verpackung manuell prüfen.</p>')
        if nr=='10724' and any(f[1].startswith('0372d0156ec7bd6f') for f in hits):
            page.append('<p>Im geprüften Paket trägt das Foto 559-24 auf der Schachtel den Aufdruck 559-50 · 50 Stück.</p>')
        page.append('<article>')
        for filename,dest,w,h,src in hits:
            page.append(f'<a href="{dest}"><img loading="lazy" src="{dest}" alt="{esc(filename)}">{esc(filename)}<br>{w} × {h} px</a>')
            if nr=='10724': print(filename,dest)
        page.append('</article></section>')
    (OUT/'index.html').write_text('\n'.join(page)+'</html>',encoding='utf-8')


if __name__ == '__main__':
    main(Path(sys.argv[1]) if len(sys.argv)>1 else ARCHIVE)
