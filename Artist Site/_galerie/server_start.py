#!/usr/bin/env python3
"""Startet den Galerie-Server, falls er fehlt oder noch die alte Speicherfassung hat."""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PORT = 8766
LOG = Path("/tmp/ag-galerie-8766.log")


def listening() -> bool:
    try:
        out = subprocess.check_output(
            ["lsof", "-nP", f"-iTCP:{PORT}", "-sTCP:LISTEN", "-t"],
            text=True,
            stderr=subprocess.DEVNULL,
        )
    except subprocess.CalledProcessError:
        return False
    return bool(out.strip())


def current_ok() -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/_galerie/save-check", timeout=0.6) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data.get("save") == 2 and data.get("root") == str(ROOT)
    except Exception:
        return False


def listener_pids() -> list[int]:
    try:
        out = subprocess.check_output(
            ["lsof", "-nP", f"-iTCP:{PORT}", "-sTCP:LISTEN", "-t"],
            text=True,
            stderr=subprocess.DEVNULL,
        )
    except subprocess.CalledProcessError:
        return []
    pids = []
    for bit in out.split():
        try:
            pids.append(int(bit))
        except ValueError:
            pass
    return pids


def command_of(pid: int) -> str:
    try:
        return subprocess.check_output(["ps", "-p", str(pid), "-o", "command="], text=True)
    except subprocess.CalledProcessError:
        return ""


def stop_old_server() -> None:
    # Ein alter Galerie-Server auf diesem Port zählt auch, wenn sein Ordner
    # inzwischen im Papierkorb liegt oder der Pfad nicht mehr derselbe ist.
    doomed = []
    for pid in listener_pids():
        cmd = command_of(pid)
        if "serve.py" not in cmd:
            continue
        doomed.append(pid)
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    for _ in range(20):
        if not listening():
            return
        time.sleep(0.15)
    for pid in doomed:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    for _ in range(20):
        if not listening():
            return
        time.sleep(0.15)


def spawn() -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    log = open(LOG, "a", encoding="utf-8")
    subprocess.Popen(
        [sys.executable, str(HERE / "serve.py")],
        cwd=str(ROOT),
        stdout=log,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )


def main() -> int:
    if not (HERE / "serve.py").is_file():
        return 0
    if current_ok():
        return 0
    print("Galerie-Server wird gestartet …", flush=True)
    if listening():
        stop_old_server()
    if not current_ok():
        if "--foreground" in sys.argv:
            os.chdir(ROOT)
            os.execv(sys.executable, [sys.executable, str(HERE / "serve.py")])
        spawn()
    for _ in range(50):
        if current_ok():
            print("Galerie-Server ist bereit.", flush=True)
            return 0
        time.sleep(0.3)
    print("Der Galerie-Server antwortet nicht.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
