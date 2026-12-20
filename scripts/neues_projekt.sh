#!/usr/bin/env bash
set -euo pipefail

BASE="$HOME/trelawney"

echo "=== Neues Trelawney-Projekt anlegen ==="
echo "Welche Ebene?"
echo "  1) Ebene 1 – Der Motor (Handel, Umsatz & Datenfundament)"
echo "  2) Ebene 2 – Eigene Plattform (Shop, Web-Module)"
echo "  3) Ebene 3 – F&E-Labor (Hardware, Blender, Prototypen)"
echo "  4) Ebene 4 – Eigene Visionen & Unternehmungen (ohne Hub/Software)"
read -rp "Auswahl [1/2/3/4]: " EBENE

case "$EBENE" in
  1) SUB="projekte/01_handel" ;;
  2) SUB="projekte/02_plattform" ;;
  3) SUB="projekte/03_labor" ;;
  4) SUB="projekte/04_visionen" ;;
  *) echo "Abbruch: Bitte 1, 2, 3 oder 4 eingeben."; exit 1 ;;
esac

read -rp "Projektname: " TITLE
[ -n "$TITLE" ] || { echo "Abbruch: Projektname darf nicht leer sein."; exit 1; }

read -rp "Kurze Beschreibung / Ziel (1 Satz): " GOAL
[ -n "$GOAL" ] || GOAL="Idee grob festhalten und ersten kleinen Meilenstein definieren."

SLUG="$(python3 - "$TITLE" <<'PY'
import re, sys
s = sys.argv[1].lower()
for a, b in [("ä","ae"),("ö","oe"),("ü","ue"),("ß","ss")]:
    s = s.replace(a, b)
s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
print(s or "neues_projekt")
PY
)"

REL_DIR="$SUB/$SLUG"
FULL_DIR="$BASE/$REL_DIR"

if [ -d "$FULL_DIR" ]; then
  echo "Hinweis: Ordner $REL_DIR existiert bereits – nichts überschrieben."
  exit 1
fi

TODAY="$(date +%d.%m.%Y)"
mkdir -p "$FULL_DIR"

cat <<EOT > "$FULL_DIR/KONZEPT.md"
# $TITLE – Konzept

## Ziel & Vision
$GOAL

## Feste Regeln & Entscheidungen
- (Hier halten wir getroffene Grundsatzentscheidungen fest.)
EOT

cat <<EOT > "$FULL_DIR/STATUS.md"
# $TITLE – Status
Stand: $TODAY

## Aktueller Stand
- Projektakte neu angelegt (Status: Geparkt).

## Nächster Schritt
- Idee im Gespräch konkretisieren und ersten kleinen, testbaren Meilenstein festlegen.
EOT

cat <<EOT > "$FULL_DIR/IDEEN.md"
# $TITLE – Ideen-Parkplatz

- $GOAL
EOT

python3 - "$BASE/MASTERPLAN.md" "$EBENE" "$TITLE" "$REL_DIR" "$GOAL" <<'PY'
import sys
from pathlib import Path

mp_path, ebene, title, rel_dir, goal = Path(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5]
lines = mp_path.read_text(encoding="utf-8").splitlines()
marker = f"## Ebene {ebene}"
in_sec = False
last_table_idx = -1
for i, line in enumerate(lines):
    if line.startswith("## Ebene "):
        if in_sec:
            break
        if line.startswith(marker):
            in_sec = True
    elif in_sec and line.strip().startswith("|"):
        last_table_idx = i

safe_title = title.replace("|", "/")
safe_goal = goal.replace("|", "/")
new_row = f"| **{safe_title}** | \`{rel_dir}/\` | Geparkt | {safe_goal} |"

if last_table_idx >= 0:
    lines.insert(last_table_idx + 1, new_row)
else:
    lines.append(new_row)

mp_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
PY

echo ""
echo "✓ Projektakte angelegt: $REL_DIR/"
echo "✓ In MASTERPLAN.md (Ebene $EBENE) als 'Geparkt' eingetragen."
echo "✓ Späterer Chat-Start:  ~/trelawney/scripts/pack_context.sh $SLUG"
echo ""

read -rp "Direkt in Git speichern und auf GitHub sichern? [j/N]: " PUSH_ANS
if [[ "$PUSH_ANS" =~ ^[jJyY]$ ]]; then
  cd "$BASE"
  git add MASTERPLAN.md "$REL_DIR"
  git commit -m "Neues Projekt angelegt: $TITLE ($REL_DIR)"
  git push
  echo "✓ Auf GitHub gesichert."
fi
