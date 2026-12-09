#!/bin/bash
HERE="$(cd "$(dirname "$0")" && pwd)"
cd "$HERE"
echo "========================================"
echo "  Galerie einrichten"
echo "========================================"
echo
echo "Wähle den Ordner, in dem die Unterordner deiner Werke liegen."
echo "Jedes Werk ist ein eigener Unterordner mit Bildern."
echo
SRC=$(osascript -e 'try
POSIX path of (choose folder with prompt "Ordner mit den Unterordnern deiner Werke")
on error
return ""
end try' 2>/dev/null)
if [ -z "$SRC" ]; then
  echo "Kein Ordner gewählt. Die Werke liegen dann direkt in:"
  echo "  $HERE"
  echo
  read -n 1 -s -r -p "Taste drücken zum Schließen …"
  echo
  exit 0
fi
printf '%s\n' "$SRC" > "$HERE/_galerie/werke-quelle.txt"
echo "Gespeichert: $SRC"
echo "Neue Unterordner werden verknüpft. Galerie aktualisieren liest sie später wieder ein."
echo
python3 "$HERE/_galerie/build.py"
status=$?
echo
if [ "$status" -eq 0 ]; then
  echo "Fertig. Die Galerie wird geöffnet."
  open "$HERE/Galerie öffnen.html"
else
  echo "Einrichten ist fehlgeschlagen (Code $status)."
fi
echo
read -n 1 -s -r -p "Taste drücken zum Schließen …"
echo
