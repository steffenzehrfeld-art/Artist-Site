#!/bin/bash
cd "$(dirname "$0")/.."
if ! python3 "./_galerie/server_start.py"; then
  echo "Der Galerie-Server ist nicht gestartet."
  read -n 1
  exit 1
fi
