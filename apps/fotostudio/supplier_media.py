"""Herstellerbilder in die nummerierte WebP-Galerie übernehmen."""
import hashlib
import io
import json
import re
import tempfile
from datetime import datetime
from pathlib import Path
from threading import RLock

from PIL import Image, ImageOps

gallery_lock = RLock()


def catalog(root, article, flour):
    manifest = root / 'manifest.json'
    if not flour or not manifest.is_file():
        return {}
    entry = json.loads(manifest.read_text(encoding='utf-8')).get(article)
    if not entry or flour['hersteller'].casefold() != 'pica':
        return {}
    if entry['name'] != flour['bezeichnung'] or entry['qty'] != flour['bundle_menge']:
        return {}
    return {i['file']: i for i in entry['images']
            if re.fullmatch(r'[a-f0-9]{64}\.(?:jpg|jpeg|png|tif)', i['file'])
            and (root / i['file']).is_file()}


def detail_sources(images):
    # Die BIG Ink Hero-Motive zeigen den einzelnen Marker offen und/oder geschlossen.
    return [key for key, image in images.items()
            if re.search(r'Big-Ink_.*_Hero-', image.get('name', ''), re.I)]


def converted(path, size, fmt):
    with Image.open(path) as src:
        image = ImageOps.exif_transpose(src)
        image.thumbnail((size, size), Image.Resampling.LANCZOS)
        rgba = image.convert('RGBA')
        white = Image.new('RGB', rgba.size, 'white')
        white.paste(rgba, mask=rgba.getchannel('A'))
        out = io.BytesIO()
        metadata = {}
        if fmt == 'WEBP':
            exif = image.getexif()
            for key in (315, 33432):
                if exif.get(key):
                    white.getexif()[key] = exif[key]
            metadata['exif'] = white.getexif().tobytes()
        white.save(out, fmt, quality=92, **metadata)
        return out.getvalue()


def snapshot(folder, names):
    return {name: hashlib.sha256((folder/name).read_bytes()).hexdigest() for name in names}


def metadata(folder):
    path = folder / 'meta.json'
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}


def save(folder, root, allowed, existing, order):
    if (not isinstance(order, list) or not order or len(order) > 99
            or not all(isinstance(k, str) for k in order)
            or len(set(order)) != len(order) or not set(existing) <= set(order)
            or not set(order) <= set(existing) | set(allowed)):
        raise ValueError('Auswahl ungültig. Vorhandene Bilder müssen erhalten bleiben.')
    folder.mkdir(exist_ok=True, parents=True)
    meta = metadata(folder)
    sources = meta.get('supplier_media', {})
    active = {sources.get(digest) for digest in existing.values()}
    output = {}
    for i, key in enumerate(order, 1):
        if key in existing:
            data = (folder/key).read_bytes()
        else:
            if key in active:
                raise ValueError('Dieses Herstellerbild ist bereits gespeichert.')
            data = converted(root/key, 1600, 'WEBP')
            sources[hashlib.sha256(data).hexdigest()] = key
        output[f'{i:02d}.webp'] = data
    meta['supplier_media'] = sources
    install(folder, existing, output, meta)


def prepend_main(folder, existing, data):
    if len(existing) >= 99:
        raise ValueError('Galerie voll. Bitte zuerst Platz schaffen.')
    output = {'01.webp': data}
    for i, name in enumerate(sorted(existing), 2):
        output[f'{i:02d}.webp'] = (folder/name).read_bytes()
    install(folder, existing, output, metadata(folder))


def install(folder, existing, output, meta):
    meta.update(uploaded_1und1_at='',
                updated_at=datetime.now().strftime('%d.%m.%Y %H:%M'))
    output['meta.json'] = json.dumps(meta, ensure_ascii=False, indent=2).encode()
    # Erst alle Dateien bereitstellen, dann austauschen. Bei Fehlern zurückrollen.
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        stage = Path(temp)
        for key, data in output.items():
            (stage/key).write_bytes(data)
        moved, installed = [], []
        try:
            for name in [*existing, 'meta.json']:
                if (folder/name).exists():
                    (folder/name).replace(stage/('old-'+name))
                    moved.append(name)
            for name in output:
                (stage/name).replace(folder/name)
                installed.append(name)
        except OSError:
            for name in installed:
                (folder/name).unlink(missing_ok=True)
            for name in moved:
                (stage/('old-'+name)).replace(folder/name)
            raise
