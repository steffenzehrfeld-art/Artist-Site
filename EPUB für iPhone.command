#!/bin/bash
HERE="$(cd "$(dirname "$0")" && pwd)"
echo "EPUB für Apple Bücher …"
python3 "$HERE/_galerie/iphone_export.py" --epub-only
status=$?
echo
if [ "$status" -eq 0 ]; then
  open "$HOME/Desktop"
else
  echo "EPUB ist fehlgeschlagen (Code $status)."
fi
read -n 1 -s -r -p "Taste drücken zum Schließen …"
echo
