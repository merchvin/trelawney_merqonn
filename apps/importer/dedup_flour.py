#!/usr/bin/env python3
"""
MerQonn / flour Dubletten-Schutz für Lieferanten- und Artikel-CSVs.
Prüft neue Import-CSVs gegen:
  1. Aktuelle flour-Exporte (businesspartners*.csv / articles*.csv)
  2. Lokale Merkliste (dedup_ledger.json)
  3. Interne Dubletten innerhalb derselben Datei
Schreibt streng nach flour-Import-Regeln (UTF-8-BOM, ';', QUOTE_ALL,
Neuanlagen ohne 'Artikel-Nr', ohne 'Einkauf Lieferant 0', Maße mit '.').
"""
import argparse
import csv
import io
import json
import re
from datetime import datetime
from pathlib import Path

STATE_FILE = Path(__file__).resolve().parent / "dedup_ledger.json"
OUT_DIR = Path.home() / "Downloads"
OUT_DIR.mkdir(parents=True, exist_ok=True)

CLEAN_IMG_RE = re.compile(r"^https://[A-Za-z0-9._/-]+\.jpe?g$", re.IGNORECASE)
PRICE_COLS = {"Einkauf Preis 0", "Preis: Endkundenpreis"}
DIM_COLS = {"Länge", "Breite", "Höhe"}


def single_line(val) -> str:
    s = str(val or "").strip()
    if not s:
        return ""
    parts = [re.sub(r"\s+", " ", line).strip() for line in re.split(r"[\r\n]+", s)]
    return " | ".join(p for p in parts if p)


def parse_num(val):
    s = str(val or "").strip().replace("€", "").replace("EUR", "").strip()
    m = re.search(r"\d+[\d.,]*", s)
    if not m:
        return None
    s = m.group(0)
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def fmt_price(val) -> str:
    n = parse_num(val)
    return f"{n:.2f}".replace(".", ",") if n is not None else ""


def fmt_dim(val) -> str:
    n = parse_num(val)
    return f"{n:.4f}".rstrip("0").rstrip(".") if n is not None else ""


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


def sanitize_article_row(row: dict, fieldnames: list[str]) -> dict:
    clean = {}
    for col in fieldnames:
        val = row.get(col, "")
        if col in PRICE_COLS:
            clean[col] = fmt_price(val)
        elif col in DIM_COLS:
            clean[col] = fmt_dim(val)
        elif col == "Bild 0":
            url = str(val or "").strip()
            clean[col] = url if (url and CLEAN_IMG_RE.fullmatch(url)) else ""
        elif col == "Einkauf Rabatt 0":
            clean[col] = ""
        else:
            clean[col] = single_line(val)
    return clean


def write_flour_csv(path: Path, fieldnames, rows, is_articles: bool = False):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fieldnames, delimiter=";", quoting=csv.QUOTE_ALL)
    w.writeheader()
    for r in rows:
        if is_articles:
            w.writerow(sanitize_article_row(r, fieldnames))
        else:
            w.writerow({c: single_line(r.get(c, "")) for c in fieldnames})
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
        write_flour_csv(out_new, cols, new_rows, is_articles=False)
        print(f"→ Gespeichert: {out_new} ({len(new_rows)} neu)")
    if dup_rows:
        out_dup = OUT_DIR / (in_csv.stem + "_DUBLETTEN.csv")
        write_flour_csv(out_dup, cols, dup_rows, is_articles=False)
        print(f"→ Übersprungen: {out_dup} ({len(dup_rows)} bereits vorhanden)")
    if commit:
        save_ledger(ledger)
        print("✓ Merkliste aktualisiert (--commit).")


def check_article_csv(in_csv: Path, commit: bool):
    ledger = load_ledger()
    cols, rows = read_flour_csv(in_csv)
    cols_new = [c for c in cols if c not in ("Artikel-Nr", "Einkauf Lieferant 0")]
    cols_upd = [c for c in cols if c != "Einkauf Lieferant 0"]

    new_rows, dup_rows = [], []
    seen_in_file = set()
    stamp = datetime.now().strftime("%Y-%m-%d")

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
            new_rows.append(r)
            if commit:
                info = {"nr": f"NEU ({stamp})", "bez": (r.get("Bezeichnung") or "").strip()}
                if ean:
                    ledger["articles_ean"][ean] = info
                if mpn_key:
                    ledger["articles_mpn"][mpn_key] = info

    out_new = OUT_DIR / (in_csv.stem + "_ZUM_HOCHLADEN.csv")
    write_flour_csv(out_new, cols_new, new_rows, is_articles=True)
    print(f"\n✓ NEU (sicher für flour-Neuanlage, ohne Art.-Nr., QUOTE_ALL): {len(new_rows)} Artikel -> {out_new}")
    if dup_rows:
        out_dup = OUT_DIR / (in_csv.stem + "_BEREITS_IN_FLOUR.csv")
        write_flour_csv(out_dup, cols_upd, dup_rows, is_articles=True)
        print(f"⚠️ BEREITS VORHANDEN (mit flour-Art-Nr für Updates): {len(dup_rows)} Artikel -> {out_dup}")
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
