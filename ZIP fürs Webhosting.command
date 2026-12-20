#!/bin/bash
HERE="$(cd "$(dirname "$0")" && pwd)"
echo "========================================"
echo "  Webseite fürs Hosting"
echo "========================================"
echo
echo "Packt eine öffentliche Kopie der Galerie."
echo "Die ZIP-Datei liegt danach auf dem Schreibtisch."
echo "Das Impressum übernimmt die Angaben aus der Einrichtung."
echo "Das kann einige Minuten dauern."
echo
python3 "$HERE/_galerie/webhost_export.py" | tee /tmp/artist-webhost-log.txt
status=${PIPESTATUS[0]}
echo
if [ "$status" -eq 0 ]; then
  zip=$(sed -n 's/^ZIP: //p' /tmp/artist-webhost-log.txt | tail -1)
  if [ -n "$zip" ]; then
    open "$zip"
  fi
  open "$HOME/Desktop"
else
  echo "ZIP ist fehlgeschlagen (Code $status)."
fi
echo
read -n 1 -s -r -p "Taste drücken zum Schließen …"
echo
