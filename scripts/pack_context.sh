#!/usr/bin/env bash
set -euo pipefail

BASE="$HOME/trelawney"
TARGET="${1:-uebersicht}"
STAMP="$(date +%Y%m%d_%H%M)"
OUT="$BASE/snapshots/kontext_${TARGET//\//_}_${STAMP}.md"

resolve_dir() {
  case "$1" in
    uebersicht) echo "" ;;
    hub) echo "$BASE/hub" ;;
    importer) echo "$BASE/apps/importer" ;;
    fotostudio) echo "$BASE/apps/fotostudio" ;;
    ebay|ebay_ausbau) echo "$BASE/projekte/01_handel/ebay_ausbau" ;;
    weiterverkauf|weiterverkaufspreis) echo "$BASE/projekte/01_handel/weiterverkaufspreis" ;;
    shop|eigener_shop) echo "$BASE/projekte/02_plattform/eigener_shop" ;;
    3d|3d_shop) echo "$BASE/projekte/02_plattform/3d_shop_shutter" ;;
    mitbestimmung) echo "$BASE/projekte/02_plattform/mitbestimmung" ;;
    blender|strasse) echo "$BASE/projekte/03_labor/blender_strassensystem" ;;
    farbe|farbmischer) echo "$BASE/projekte/03_labor/farbmischanlage_rgb" ;;
    schluessel) echo "$BASE/projekte/03_labor/schluesselerkennung" ;;
    *)
      if [ -d "$BASE/$1" ]; then
        echo "$BASE/$1"
      else
        found=""
        for cand in "$BASE"/projekte/*/"$1" "$BASE"/apps/"$1"; do
          if [ -d "$cand" ]; then found="$cand"; break; fi
        done
        if [ -n "$found" ]; then
          echo "$found"
        else
        echo "Unbekanntes Projekt: $1" >&2
        echo "Verfügbar: uebersicht, hub, importer, fotostudio, ebay, weiterverkauf, shop, 3d, mitbestimmung, blender, farbe, schluessel" >&2
        exit 1
        fi
      fi ;;
  esac
}

DIR="$(resolve_dir "$TARGET")"

{
  echo "# Gemini Kontext-Snapshot: $TARGET ($STAMP)"
  echo ""
  for core in "$BASE/GEMINI.md" "$BASE/MASTERPLAN.md"; do
    if [ -f "$core" ]; then
      echo "================================================================"
      echo "## DATEI: ${core#$BASE/}"
      echo "================================================================"
      cat "$core"
      echo ""
    fi
  done

  if [ -n "$DIR" ]; then
    # Erst Doku (.md), dann Quellcode (.py, .html, .sh, apps.json) – strikt ohne Geheimdaten/Backups/venv
    while IFS= read -r -d '' file; do
      rel="${file#$BASE/}"
      echo "================================================================"
      echo "## DATEI: $rel"
      echo "================================================================"
      cat "$file"
      echo ""
    done < <(find "$DIR" -maxdepth 3 -type f \
      \( -name "*.md" -o -name "*.py" -o -name "*.html" -o -name "*.sh" -o -name "apps.json" \) \
      ! -path "*/venv/*" ! -path "*/__pycache__/*" ! -name "*.bak*" ! -name "*secret*" ! -name "*key*" \
      -print0 | sort -z)
  fi
} > "$OUT"

SIZE="$(du -h "$OUT" | cut -f1)"
echo "✓ Kontext-Snapshot erstellt ($SIZE): $OUT"
