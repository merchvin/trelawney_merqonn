"""Synchronize marked photo lists with the local studio queue."""
import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]


def photo_rows(path):
    text = path.read_text(encoding="utf-8")
    if "<!-- fotostudio -->" not in text:
        return
    lines = text.split("<!-- fotostudio -->", 1)[1].strip().splitlines()
    if len(lines) < 3 or not lines[0].startswith("| flour"):
        raise ValueError(f"{path.parent.name} · Tabelle fehlt")
    for line in lines[2:]:
        if not line.startswith("|"):
            break
        sku, code, title, price, *_ = [c.strip() for c in line.strip("|").split("|")]
        qty = int(title.split()[0])
        vk = float(price.removesuffix("€").strip().replace(",", "."))
        if not sku.isdigit() or qty < 1 or not 0 < vk < 100000:
            raise ValueError(f"{path.parent.name} · Artikel, Menge oder Preis prüfen")
        yield sku, code.split()[-1], qty, vk


def sync(root=ROOT):
    shared = root / "shared"
    path = shared / "fotostudio_queue.json"
    queue = json.loads(path.read_text()) if path.exists() else {"items": []}
    imported = queue.setdefault("photo_lists", {})
    now = datetime.now(ZoneInfo("Europe/Berlin")).strftime("%d.%m.%Y %H:%M")
    changes = {}
    folder = root / "projekte/01_handel/ebay_ausbau"
    for source in sorted(folder.glob("Charge-*/Fotoliste.md")):
        for sku, ean, qty, price in photo_rows(source):
            key = source.parent.name + "/" + sku
            if imported.get(key) != [ean, qty, price]:
                changes[sku] = (key, ean, qty, price)
    if not changes:
        return queue
    items = []
    with sqlite3.connect(f"file:{shared}/trelawney.db?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        for sku, (key, ean, qty, price) in changes.items():
            row = db.execute("SELECT artikel_nr, bezeichnung, hersteller, ean, ek_net "
                             "FROM articles WHERE artikel_nr=?", (sku,)).fetchone()
            if not row or row["ean"] != ean:
                raise ValueError(f"{key} · flour-Nummer oder EAN prüfen")
            items.append(dict(row, ebay_qty=qty, ebay_vk=price, konk_unit=None,
                              released_at=now, source=key.split('/')[0]))
            imported[key] = [ean, qty, price]
    queue["items"] = items + [r for r in queue["items"] if r["artikel_nr"] not in changes]
    queue["updated_at"] = now
    temp = path.with_suffix(".sync.tmp")
    temp.write_text(json.dumps(queue, indent=2, ensure_ascii=False) + "\n")
    temp.replace(path)
    return queue


if __name__ == "__main__":
    for item in sync()["items"]:
        print(item["artikel_nr"], item["ebay_qty"], item["ebay_vk"])
