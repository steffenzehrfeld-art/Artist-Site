#!/bin/bash
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$HERE"
cd "$ROOT"
echo "========================================"
echo "  Galerie aktualisieren"
echo "========================================"
echo
echo "Ordner: $ROOT"
echo "Werk-Unterordner liegen neben _galerie."
echo
python3 "$ROOT/_galerie/build.py"
status=$?
echo
if [ "$status" -eq 0 ]; then
  echo "Fertig. Die Galerie wird geöffnet."
  open "$ROOT/Galerie öffnen.html"
else
  echo "Aktualisieren ist fehlgeschlagen (Code $status)."
fi
echo
read -n 1 -s -r -p "Taste drücken zum Schließen …"
echo
