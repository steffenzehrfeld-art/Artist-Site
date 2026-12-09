#!/bin/bash
cd "$(dirname "$0")"
if ! python3 "$PWD/_galerie/server_start.py"; then
  echo "Der Galerie-Server ist nicht gestartet."
  read -n 1
  exit 1
fi
open "http://127.0.0.1:8766/Galerie%20%C3%B6ffnen.html"
