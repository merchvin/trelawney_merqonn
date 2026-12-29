"""Verknüpfung von eBay-Angeboten, lokalen Galerien und Basisartikeln."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GROUPS = json.loads((ROOT / "apps/fotostudio/scene_articles.json").read_text(encoding="utf-8"))
LIBRARY = ROOT / "shared/catalogs/product_gallery"


def variants(base):
    return sorted((dict(record, item_id=item) for item, record in GROUPS.items()
                   if record['base'] == base), key=lambda r: r['qty'])


def assets(base, root=LIBRARY):
    if not re.fullmatch(r'[A-Za-z0-9_-]+', base):
        return {}
    folder = root / base
    if folder.is_symlink():
        return {}
    return {f.stem: f for f in sorted(folder.glob('*.webp'))
            if re.fullmatch('[a-f0-9]{64}', f.stem) and f.is_file() and not f.is_symlink()}


def planner_gallery(row):
    linked = GROUPS.get(row['item_id'])
    if linked:
        base = linked['base']
        article = linked['article']
    elif row['match'] == 'SKU' and row.get('nr') and row.get('base'):
        base, article = row['base'], row['nr']
    else:
        return None
    if not all(re.fullmatch(r'[A-Za-z0-9_-]+', x) for x in (article, base)):
        return None
    return dict(article=article, base=base, count=len(assets(base)))
