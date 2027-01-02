"""Read-only eBay batch research. Run with the planner's Python interpreter."""
import json
import sqlite3
import sys
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from ebay_compare import compare_hits
from selection import CHARGE15, evaluate, euro

SHARED = Path(__file__).resolve().parents[2] / "shared"
sys.path.insert(0, str(SHARED))
import inventory

QUERIES = {
    "15930": "Color Expert Lasur Flächenstreicher 120",
    "15800": "Color Expert Bauplane 4x5 schwarz",
    "15985": "Color Expert Lackier Rollerset 11",
    "15984": "Color Expert Farbwalze 12 glatt",
}


def research(headers, batch, queries):
    fetch = lru_cache(maxsize=512)(inventory.detail_reader(headers))
    results = {}
    for sku, (ean, offers) in batch.items():
        hits = {}
        for params in (dict(gtin=ean), dict(q=queries[sku])):
            for row in inventory.browse_rows(headers, **params):
                hits.setdefault((row['item_id'], row['variant']), row)
        for qty, _ in offers:
            key = f"{sku}-{qty}"
            results[key] = compare_hits(list(hits.values()), qty, ean, fetch)
            print(key, len(hits), 'Treffer', [(r['item_id'], r['total'], r['reason'],
                  r['coupon']) for r in results[key] if 'total' in r][:4], flush=True)
    return results


def market_matches(results):
    fields = {}
    for key, rows in results.items():
        matches = [r for r in rows if r.get('reason') == 'Einzel-EAN passt' and 'total' in r]
        if matches:
            fields[key] = min(matches, key=lambda r: r['total'])
    return fields


def main():
    headers = inventory.browse_headers("83512")
    results = research(headers, CHARGE15, QUERIES)
    fields = market_matches(results)
    with sqlite3.connect(f"file:{SHARED}/trelawney.db?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        articles = {r['artikel_nr']: r for r in db.execute(
            "SELECT artikel_nr, ean, ek_net, flour_vk FROM articles") if r['artikel_nr'] in CHARGE15}
    for group in evaluate(articles, {}, market=fields):
        for row in group['rows']:
            key = row['key']
            print(key, 'EAN' if key in fields else 'ALT',
                  'Testpreis', euro(row['target']), 'DB', euro(row['margin']),
                  'flour gesamt', euro(row['store']), 'Aufschlag %', row['premium'], row['problems'])
    report = dict(checked=datetime.now(timezone.utc).isoformat(), results=results)
    path = SHARED / 'catalogs' / 'Charge-15'
    path.mkdir(exist_ok=True, parents=True)
    tmp = path / 'market.tmp'
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    tmp.replace(path / 'market.json')


if __name__ == '__main__':
    main()
