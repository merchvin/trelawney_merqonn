#!/usr/bin/env python3
"""
MerQonn / flour Dubletten-Schutz für Lieferanten- und Artikel-CSVs.
Prüft neue Import-CSVs gegen:
  1. Aktuelle flour-Exporte (businesspartners*.csv / articles*.csv)
  2. Lokale Merkliste (bereits heute geprüfte/exportierte Importe)
  3. Interne Dubletten innerhalb derselben Datei
"""
import argparse
import csv
import io
import json
import re
from pathlib import Path

STATE_FILE = Path.home() / "trelawney/apps/importer/dedup_ledger.json"
OUT_DIR = Path.home() / "Downloads"
OUT_DIR.mkdir(parents=True, exist_ok=True)


def norm_text(s: str) -> str:
    s = (s or "").lower().strip()
    for w in ("gmbh", "co.", "co", "kg", "ohg", "ag", "ug", "mbh", "e.k.", "&"):
        s = re.sub(rf"\b{re.escape(w)}\b", " ", s)
    return re.sub(r"[^a-z0-9äöüß]+", "", s)


def norm_code(s: str) -> str:
    return re.sub(r"[^A-Z0-9]+", "", (s or "").upper())


def norm_ean(s: str) -> str:
    digits = re.sub(r"\D+", "", (s or "").strip())
    return digits if len(digits) >= 8 else ""


def read_flour_csv(path: Path):
    raw = path.read_text(encoding="utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(raw), delimiter=";")
    return list(reader.fieldnames or []), list(reader)


def write_flour_csv(path: Path, fieldnames, rows):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fieldnames, delimiter=";")
    w.writeheader()
    for r in rows:
        w.writerow(r)
    path.write_text("\ufeff" + buf.getvalue(), encoding="utf-8")


def load_ledger():
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {"suppliers": {}, "articles_ean": {}, "articles_mpn": {}, "max_bp_nr": 70000, "max_art_nr": 10010}


def save_ledger(data):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def sync_from_flour(bp_csv: Path | None, art_csv: Path | None):
    ledger = load_ledger()
    if bp_csv and bp_csv.exists():
        _, rows = read_flour_csv(bp_csv)
        for r in rows:
            nr = (r.get("Lieferantennummer") or "").strip()
            if nr.isdigit():
                ledger["max_bp_nr"] = max(ledger["max_bp_nr"], int(nr))
            info = {"nr": nr, "firma": (r.get("Firma1") or "").strip()}
            ust = norm_code(r.get("UstID"))
            iban = norm_code(r.get("IBAN"))
            fp = f"{norm_text(r.get('Firma1'))}|{norm_code(r.get('Plz'))}"
            if ust:
                ledger["suppliers"][f"ust:{ust}"] = info
            if iban:
                ledger["suppliers"][f"iban:{iban}"] = info
            if fp != "|":
                ledger["suppliers"][f"fp:{fp}"] = info
        print(f"✓ Lieferanten-Stamm synchronisiert ({len(rows)} Zeilen, max. Nr. {ledger['max_bp_nr']})")

    if art_csv and art_csv.exists():
        _, rows = read_flour_csv(art_csv)
        for r in rows:
            nr = (r.get("Artikel-Nr") or "").strip()
            if nr.isdigit():
                ledger["max_art_nr"] = max(ledger["max_art_nr"], int(nr))
            info = {"nr": nr, "bez": (r.get("Bezeichnung") or "").strip()}
            ean = norm_ean(r.get("EAN"))
            her = norm_text(r.get("Hersteller"))
            mpn = norm_code(r.get("Herstellernummer"))
            if ean:
                ledger["articles_ean"][ean] = info
            if her and mpn:
                ledger["articles_mpn"][f"{her}|{mpn}"] = info
        print(f"✓ Artikel-Stamm synchronisiert ({len(rows)} Zeilen, max. Art-Nr. {ledger['max_art_nr']})")

    save_ledger(ledger)


def check_supplier_csv(in_csv: Path, commit: bool):
    ledger = load_ledger()
    cols, rows = read_flour_csv(in_csv)
    new_rows, dup_rows = [], []

    for r in rows:
        ust = norm_code(r.get("UstID"))
        iban = norm_code(r.get("IBAN"))
        fp = f"{norm_text(r.get('Firma1'))}|{norm_code(r.get('Plz'))}"
        match = None
        reason = ""
        for key, label in ((f"ust:{ust}", "UstID"), (f"iban:{iban}", "IBAN"), (f"fp:{fp}", "Firma+PLZ")):
            if key.split(":", 1)[1] and key in ledger["suppliers"]:
                match = ledger["suppliers"][key]
                reason = label
                break
        if match:
            print(f"⚠️  DUBLETTE ({reason}): '{r.get('Firma1')}' existiert bereits als Nr. {match['nr']} ({match['firma']})")
            dup_rows.append(r)
        else:
            nr = (r.get("Lieferantennummer") or "").strip()
            if not nr.isdigit() or int(nr) <= ledger["max_bp_nr"]:
                ledger["max_bp_nr"] += 1
                r["Lieferantennummer"] = str(ledger["max_bp_nr"])
            else:
                ledger["max_bp_nr"] = int(nr)
            print(f"✓  NEUER LIEFERANT: {r['Lieferantennummer']} – {r.get('Firma1')}")
            new_rows.append(r)
            if commit:
                info = {"nr": r["Lieferantennummer"], "firma": (r.get("Firma1") or "").strip()}
                if ust:
                    ledger["suppliers"][f"ust:{ust}"] = info
                if iban:
                    ledger["suppliers"][f"iban:{iban}"] = info
                if fp != "|":
                    ledger["suppliers"][f"fp:{fp}"] = info

    if new_rows:
        out_new = OUT_DIR / (in_csv.stem + "_ZUM_HOCHLADEN.csv")
        write_flour_csv(out_new, cols, new_rows)
        print(f"→ Gespeichert: {out_new} ({len(new_rows)} neu)")
    if dup_rows:
        out_dup = OUT_DIR / (in_csv.stem + "_DUBLETTEN.csv")
        write_flour_csv(out_dup, cols, dup_rows)
        print(f"→ Übersprungen: {out_dup} ({len(dup_rows)} bereits vorhanden)")
    if commit:
        save_ledger(ledger)
        print("✓ Merkliste aktualisiert (--commit).")


def check_article_csv(in_csv: Path, commit: bool):
    ledger = load_ledger()
    cols, rows = read_flour_csv(in_csv)
    new_rows, dup_rows = [], []
    seen_in_file = set()

    for r in rows:
        ean = norm_ean(r.get("EAN"))
        her = norm_text(r.get("Hersteller"))
        mpn = norm_code(r.get("Herstellernummer"))
        mpn_key = f"{her}|{mpn}" if (her and mpn) else ""

        file_key = ean or mpn_key
        if file_key and file_key in seen_in_file:
            print(f"⚠️  INTERNE DUBLETTE in Datei: {r.get('Bezeichnung')} (EAN {ean or '-'})")
            dup_rows.append(r)
            continue
        if file_key:
            seen_in_file.add(file_key)

        match = None
        reason = ""
        if ean and ean in ledger["articles_ean"]:
            match = ledger["articles_ean"][ean]
            reason = "EAN"
        elif mpn_key and mpn_key in ledger["articles_mpn"]:
            match = ledger["articles_mpn"][mpn_key]
            reason = "Hersteller+Nr"

        if match:
            r_upd = dict(r)
            r_upd["Artikel-Nr"] = match["nr"]
            dup_rows.append(r_upd)
            print(f"⚠️  EXISTIERT ({reason}): '{r.get('Bezeichnung')}' -> flour Art-Nr {match['nr']}")
        else:
            nr = (r.get("Artikel-Nr") or "").strip()
            if not nr.isdigit() or int(nr) <= ledger["max_art_nr"]:
                ledger["max_art_nr"] += 1
                r["Artikel-Nr"] = str(ledger["max_art_nr"])
            else:
                ledger["max_art_nr"] = int(nr)
            new_rows.append(r)
            if commit:
                info = {"nr": r["Artikel-Nr"], "bez": (r.get("Bezeichnung") or "").strip()}
                if ean:
                    ledger["articles_ean"][ean] = info
                if mpn_key:
                    ledger["articles_mpn"][mpn_key] = info

    out_new = OUT_DIR / (in_csv.stem + "_ZUM_HOCHLADEN.csv")
    write_flour_csv(out_new, cols, new_rows)
    print(f"\n✓ NEU (sicher für flour-Neuanlage): {len(new_rows)} Artikel -> {out_new}")
    if dup_rows:
        out_dup = OUT_DIR / (in_csv.stem + "_BEREITS_IN_FLOUR.csv")
        write_flour_csv(out_dup, cols, dup_rows)
        print(f"⚠️ BEREITS VORHANDEN (mit flour-Art-Nr): {len(dup_rows)} Artikel -> {out_dup}")
    if commit:
        save_ledger(ledger)
        print("✓ Merkliste aktualisiert (--commit).")


def main():
    ap = argparse.ArgumentParser(description="flour Dubletten-Schutz")
    ap.add_argument("--sync-bp", type=Path, help="Aktueller flour Lieferanten-Export (businesspartners*.csv)")
    ap.add_argument("--sync-art", type=Path, help="Aktueller flour Artikel-Export (articles*.csv)")
    ap.add_argument("--check-bp", type=Path, help="Neue Lieferanten-CSV prüfen")
    ap.add_argument("--check-art", type=Path, help="Neue Artikel-CSV prüfen")
    ap.add_argument("--commit", action="store_true", help="Neue Einträge direkt in lokale Merkliste übernehmen")
    args = ap.parse_args()

    if args.sync_bp or args.sync_art:
        sync_from_flour(args.sync_bp, args.sync_art)
    if args.check_bp:
        check_supplier_csv(args.check_bp, args.commit)
    if args.check_art:
        check_article_csv(args.check_art, args.commit)


if __name__ == "__main__":
    main()
