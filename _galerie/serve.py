#!/usr/bin/env python3
"""Lokaler Galerie-Server: Dateien, Preis-Speichern, optionale SZ-MKI-Texte (SpaceXAI)."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OVERRIDE = HERE / "user-overrides.json"
PORT = 8766
PATHS = {"/user-overrides.json", "/_galerie/user-overrides.json"}
PURGE_PATHS = {"/purge-overrides", "/_galerie/purge-overrides"}
ARTIST_PATHS = {"/artist.json", "/_galerie/artist.json"}
ARTIST_JS = {"/artist.js", "/_galerie/artist.js"}
MKI_PATHS = {"/mki-generate", "/_galerie/mki-generate"}
RADIO_PATHS = {"/radio-resolve", "/_galerie/radio-resolve"}
RUN_PATHS = {"/run-cmd", "/_galerie/run-cmd"}
COMMANDS = {
    "einrichten": "Galerie einrichten.command",
    "aktualisieren": "Galerie aktualisieren.command",
    "starten": "Galerie starten.command",
    "iphone": "Für iPhone vorbereiten.command",
    "zip": "ZIP für iPhone.command",
    "epub": "EPUB für iPhone.command",
}
XAI_URL = "https://api.x.ai/v1/responses"
UA = {"User-Agent": "Mozilla/5.0 (Galerie Radio)"}


def _http_json(url: str, timeout: int = 12):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def _uniq(items):
    out = []
    for raw in items:
        u = str(raw or "").strip()
        if u and u not in out:
            out.append(u)
    https = [u for u in out if u.lower().startswith("https://")]
    other = [u for u in out if not u.lower().startswith("https://")]
    return https + other


def _laut_pack(slug: str) -> dict:
    slug = (slug or "").strip().lower()
    return {
        "ok": True,
        "id": "lautfm-" + slug,
        "name": slug.replace("-", " ").title(),
        "streams": [
            f"https://{slug}.stream.laut.fm/{slug}",
            f"https://stream.laut.fm/{slug}",
        ],
        "api": f"https://api.laut.fm/station/{slug}/current_song",
        "page": f"https://www.radio.de/s/lautfm-{slug}",
    }


def _station_id(raw: str) -> str:
    s = (raw or "").strip()
    m = re.search(r"radio\.de/s/([^/?#]+)", s, re.I)
    if m:
        return urllib.parse.unquote(m.group(1))
    m = re.match(r"https?://([a-z0-9_-]+)\.radio\.de(?:/|$)", s, re.I)
    if m:
        return m.group(1)
    return s


def resolve_radio(raw: str) -> dict:
    ident = _station_id(raw)
    if not ident:
        return {"ok": False, "error": "Kein Sender"}
    pack = None
    if ident.lower().startswith("lautfm-"):
        pack = _laut_pack(ident[7:])
        ident = pack["id"]
    try:
        data = _http_json(
            "https://prod.radio-api.net/stations/details?stationIds="
            + urllib.parse.quote(ident)
        )
        if isinstance(data, list) and data:
            st = data[0] or {}
            streams = _uniq((s.get("url") or "") for s in (st.get("streams") or []))
            if pack:
                streams = _uniq(list(streams) + pack["streams"])
            if streams:
                api = pack["api"] if pack else ""
                return {
                    "ok": True,
                    "id": st.get("id") or ident,
                    "name": st.get("name") or (pack["name"] if pack else ident),
                    "streams": streams,
                    "api": api,
                    "page": f"https://www.radio.de/s/{ident}",
                }
    except Exception:
        pass
    if pack:
        return pack
    try:
        q = ident.replace("-", " ")
        data = _http_json(
            "https://de1.api.radio-browser.info/json/stations/search?"
            + urllib.parse.urlencode({"name": q, "limit": 8, "hidebroken": "true"})
        )
        streams = []
        name = ident
        if isinstance(data, list):
            for st in data:
                u = (st.get("url_resolved") or st.get("url") or "").strip()
                if u.lower().startswith("http"):
                    streams.append(u)
                if st.get("name") and name == ident:
                    name = st["name"]
        streams = _uniq(streams)
        if streams:
            return {
                "ok": True,
                "id": ident,
                "name": name,
                "streams": streams,
                "api": "",
                "page": f"https://www.radio.de/s/{ident}",
            }
    except Exception:
        pass
    return {"ok": False, "error": "Sender nicht gefunden", "id": ident}


def run_build() -> dict:
    """Liest Werk-Ordner neu ein. data.js wird geschrieben, auch wenn einzelne Vorschaubilder scheitern."""
    try:
        proc = subprocess.run(
            [sys.executable, str(HERE / "build.py")],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=1800,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "Aktualisieren hat zu lange gedauert."}
    except Exception as e:
        return {"ok": False, "error": str(e)}
    if proc.returncode != 0:
        err = ((proc.stderr or "") + "\n" + (proc.stdout or "")).strip()
        return {"ok": False, "error": (err or "Aktualisieren fehlgeschlagen.")[-700:]}
    return {"ok": True, "reload": True, "msg": "Neue Ordner sind eingelesen. Die Seite lädt neu."}


def run_webhost() -> dict:
    """Öffentliche Kopie als ZIP auf den Schreibtisch. Die Galerie lädt nicht neu."""
    try:
        proc = subprocess.run(
            [sys.executable, str(HERE / "webhost_export.py")],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=1800,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "Das Web-ZIP hat zu lange gedauert."}
    except Exception as e:
        return {"ok": False, "error": str(e)}
    if proc.returncode != 0:
        err = ((proc.stderr or "") + "\n" + (proc.stdout or "")).strip()
        return {"ok": False, "error": (err or "Web-ZIP fehlgeschlagen.")[-700:]}
    msg = "Die Web-ZIP liegt auf dem Schreibtisch."
    for line in (proc.stdout or "").splitlines():
        if line.startswith("ZIP: "):
            name = Path(line[5:].strip()).name
            if name:
                msg = name + " liegt auf dem Schreibtisch."
    return {"ok": True, "msg": msg}


def choose_works_folder() -> str:
    """Ordnerdialog. Leer, wenn der Nutzer abbricht."""
    script = (
        'try\n'
        'POSIX path of (choose folder with prompt '
        '"Ordner mit den Unterordnern deiner Werke")\n'
        "on error\n"
        'return ""\n'
        "end try"
    )
    proc = subprocess.run(
        ["osascript", "-e", script],
        capture_output=True,
        text=True,
        timeout=600,
    )
    if proc.returncode != 0 and not (proc.stdout or "").strip():
        err = (proc.stderr or "").strip()
        raise RuntimeError(err or "Der Ordner-Dialog konnte nicht geöffnet werden.")
    return (proc.stdout or "").strip()


def run_einrichten() -> dict:
    """Merkt sich einen Ordner außerhalb der Galerie und verknüpft seine Unterordner."""
    try:
        src = choose_works_folder()
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "Der Ordner-Dialog wurde zu lange nicht beantwortet."}
    except Exception as e:
        return {
            "ok": False,
            "error": "Der Ordner-Dialog konnte nicht geöffnet werden. "
            + str(e)[-300:],
        }
    if not src:
        return {"ok": True, "msg": "Kein Ordner gewählt."}
    note = HERE / "werke-quelle.txt"
    note.write_text(src + "\n", encoding="utf-8")
    result = run_build()
    if result.get("ok"):
        result["msg"] = "Die Unterordner sind verknüpft. Die Seite lädt neu."
    return result


def run_gallery_cmd(name: str) -> dict:
    key = str(name or "").strip().lower()
    if key == "aktualisieren":
        return run_build()
    if key == "einrichten":
        return run_einrichten()
    if key == "webhost":
        return run_webhost()
    fname = COMMANDS.get(key)
    if not fname:
        return {"ok": False, "error": "Unbekannter Befehl."}
    path = ROOT / fname
    if not path.is_file():
        return {"ok": False, "error": "Datei fehlt: " + fname}
    if key == "starten":
        return {
            "ok": True,
            "already": True,
            "msg": "Galerie starten läuft bereits. Die Seite neu laden (cmd+R).",
        }
    try:
        os.chmod(path, 0o755)
    except OSError:
        pass
    try:
        subprocess.Popen(["open", str(path)], cwd=str(ROOT))
    except Exception as e:
        return {"ok": False, "error": str(e)}
    label = fname.replace(".command", "")
    return {"ok": True, "msg": label + " wird ausgeführt."}


def load_xai_key() -> str:
    for key in ("XAI_API_KEY", "XAI_KEY"):
        val = (os.environ.get(key) or "").strip()
        if val:
            return val
    for p in (HERE / ".xai_key", Path.home() / ".xai_key"):
        if p.exists():
            return p.read_text(encoding="utf-8").strip()
    return ""


def xai_text(question: str, context: str) -> str:
    key = load_xai_key()
    if not key:
        raise RuntimeError(
            "Kein XAI_API_KEY. Im Terminal: export XAI_API_KEY=… und dann „Galerie starten“."
        )
    payload = {
        "model": "grok-4.7",
        "instructions": (
            "Du bist MKI, die Mini-KI dieser Offline-Galerie. "
            "Schreibe auf Deutsch, klar und korrekt (Grammatik, Rechtschreibung). "
            "Nutze ausschließlich die gelieferten Archivtexte. Erfinde keine Werke, "
            "Preise oder Ausstellungen, die nicht im Archiv stehen. "
            "Keine Internetsuche, keine fremden Quellen."
        ),
        "input": (
            "Archivauszug:\n" + (context or "(leer)")[:24000]
            + "\n\nAuftrag:\n" + question
        ),
        "search_parameters": {"mode": "off"},
    }
    req = urllib.request.Request(
        XAI_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + key,
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=90) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    chunks = []
    for item in data.get("output") or []:
        if item.get("type") != "message":
            continue
        for part in item.get("content") or []:
            if part.get("type") == "output_text" and part.get("text"):
                chunks.append(part["text"])
    text = "\n".join(chunks).strip()
    if not text:
        raise RuntimeError("Leere Antwort vom Schreibdienst.")
    return text


MAP_KEYS = ("prices", "status", "items", "covers", "meta")
DOC_DIR = HERE / "dokumente"
SAFE_DIR = HERE / "dokumente-sicher"


def _load_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _stamp(doc: dict) -> str:
    if not isinstance(doc, dict):
        return ""
    return str(doc.get("updatedAt") or "")


def _prefer_doc(disk_doc: dict, in_doc: dict) -> dict:
    if not isinstance(disk_doc, dict):
        return in_doc
    if not isinstance(in_doc, dict):
        return disk_doc
    left, right = _stamp(in_doc), _stamp(disk_doc)
    if left and right:
        return in_doc if left >= right else disk_doc
    if left:
        return in_doc
    if right:
        return disk_doc
    return in_doc


def _seq_num(value) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return 0
    return n if n > 0 else 0


def _seq_from_docs(docs: dict) -> int:
    best = 0
    for doc in docs.values():
        if not isinstance(doc, dict):
            continue
        match = re.search(r"(\d+)$", str(doc.get("nr") or ""))
        if match:
            best = max(best, int(match.group(1)))
    return best


def _merge_maps(disk, incoming) -> dict:
    if not isinstance(incoming, dict) or not incoming:
        return dict(disk) if isinstance(disk, dict) else {}
    base = dict(disk) if isinstance(disk, dict) else {}
    base.update(incoming)
    return base


def _merge_maps_fill(disk, incoming) -> dict:
    """Beim Nachreichen einer alten Datei-Seite nur fehlende Einträge ergänzen."""
    base = dict(disk) if isinstance(disk, dict) else {}
    if not isinstance(incoming, dict):
        return base
    for key, value in incoming.items():
        if key not in base:
            base[key] = value
    return base


def _merge_prefs(disk, incoming, newer: bool) -> dict:
    base = dict(disk) if isinstance(disk, dict) else {}
    if not isinstance(incoming, dict):
        return base
    for key, value in incoming.items():
        if value in (None, "", {}, []):
            continue
        if newer or key not in base:
            base[key] = value
    return base


def _merge_docs(disk_docs, incoming_docs, folder_docs) -> dict:
    base: dict = {}
    if isinstance(folder_docs, dict):
        for key, doc in folder_docs.items():
            if isinstance(doc, dict):
                base[str(key)] = doc
    if isinstance(disk_docs, dict):
        for key, doc in disk_docs.items():
            if not isinstance(doc, dict):
                continue
            name = str(key)
            base[name] = _prefer_doc(base[name], doc) if name in base else doc
    if not isinstance(incoming_docs, dict) or not incoming_docs:
        return base
    out = dict(base)
    for key, doc in incoming_docs.items():
        if not isinstance(doc, dict):
            continue
        name = str(key)
        out[name] = _prefer_doc(out[name], doc) if name in out else doc
    return out


def _merge_seller(disk, incoming) -> dict:
    disk = disk if isinstance(disk, dict) else {}
    if not isinstance(incoming, dict):
        return dict(disk)
    filled = any(str(incoming.get(k) or "").strip() for k in ("name", "street", "zip", "city", "phone", "email", "website"))
    if not filled:
        return dict(disk) if disk else dict(incoming)
    merged = dict(disk)
    for key, value in incoming.items():
        if value not in (None, ""):
            merged[key] = value
        elif key not in merged:
            merged[key] = value
    return merged


def _handoff_substantive(disk: dict, incoming: dict, merged_docs: dict) -> bool:
    """Eine leere Datei-Seite darf die Platte nicht als neuer ausgeben."""
    for key in MAP_KEYS:
        inc = incoming.get(key)
        if isinstance(inc, dict) and inc:
            return True
    seller = incoming.get("seller") if isinstance(incoming.get("seller"), dict) else {}
    if any(str(seller.get(k) or "").strip() for k in ("name", "street", "zip", "city", "phone", "email", "website")):
        return True
    prefs = incoming.get("prefs") if isinstance(incoming.get("prefs"), dict) else {}
    if any(value not in (None, "", {}, []) for value in prefs.values()):
        return True
    if "radio" in incoming:
        return True
    if "skizzen" in incoming and incoming.get("skizzen") not in (None, "") and incoming.get("skizzen") != disk.get("skizzen"):
        return True
    disk_docs = disk.get("docs") if isinstance(disk.get("docs"), dict) else {}
    return merged_docs != disk_docs


def merge_overrides(disk: dict, incoming: dict, folder_docs: dict) -> dict:
    disk = disk if isinstance(disk, dict) else {}
    incoming = incoming if isinstance(incoming, dict) else {}
    handoff = bool(incoming.get("handoff"))
    disk_stamp = str(disk.get("savedAt") or "")
    incoming_stamp = str(incoming.get("savedAt") or "")
    out = dict(disk)
    out["docs"] = _merge_docs(disk.get("docs"), incoming.get("docs") if "docs" in incoming else None, folder_docs)
    out["docSeq"] = max(
        _seq_num(disk.get("docSeq")),
        _seq_num(incoming.get("docSeq")),
        _seq_from_docs(out["docs"]),
    )
    substantive = True if not handoff else _handoff_substantive(disk, incoming, out["docs"])
    if handoff and substantive and not incoming_stamp:
        incoming_stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if not handoff:
        newer = True
    else:
        newer = substantive and ((not disk_stamp) or (incoming_stamp > disk_stamp))
    for key in MAP_KEYS:
        inc = incoming.get(key) if key in incoming else None
        out[key] = _merge_maps(disk.get(key), inc) if newer else _merge_maps_fill(disk.get(key), inc)
    out["prefs"] = _merge_prefs(disk.get("prefs"), incoming.get("prefs") if "prefs" in incoming else None, newer)
    if not out["prefs"]:
        out.pop("prefs", None)
    if newer:
        out["seller"] = _merge_seller(disk.get("seller"), incoming.get("seller") if "seller" in incoming else None)
        if "skizzen" in incoming and incoming.get("skizzen") not in (None, ""):
            out["skizzen"] = incoming.get("skizzen")
        if isinstance(incoming.get("radio"), dict):
            out["radio"] = incoming["radio"]
        elif "radio" in incoming and incoming.get("radio") is None:
            out.pop("radio", None)
        stamp = incoming_stamp or disk_stamp
        if stamp:
            out["savedAt"] = stamp
        else:
            out.pop("savedAt", None)
    else:
        if not isinstance(out.get("radio"), dict) and isinstance(incoming.get("radio"), dict):
            out["radio"] = incoming["radio"]
        if disk_stamp:
            out["savedAt"] = disk_stamp
        else:
            out.pop("savedAt", None)
    out.pop("purge", None)
    out.pop("handoff", None)
    return out


def _merge_artist_keep(disk: dict, incoming: dict) -> dict:
    """Leere Felder einer Datei-Seite löschen keine schon gespeicherte Einrichtung."""
    disk = disk if isinstance(disk, dict) else {}
    incoming = incoming if isinstance(incoming, dict) else {}
    out = dict(disk)
    for key, value in incoming.items():
        if key in ("reset", "handoff"):
            continue
        if key == "setupDone":
            if value:
                out["setupDone"] = True
            continue
        if value in (None, ""):
            continue
        out[key] = value
    if disk.get("setupDone"):
        out["setupDone"] = True
    elif "setupDone" not in out:
        out["setupDone"] = False
    if not str(out.get("instance") or "").strip() and disk.get("instance"):
        out["instance"] = disk["instance"]
    return out


def _write_artist(obj: dict) -> None:
    clean = dict(obj)
    clean.pop("reset", None)
    clean.pop("handoff", None)
    raw = json.dumps(clean, ensure_ascii=False, indent=2).encode("utf-8") + b"\n"
    _atomic_write(HERE / "artist.json", raw)
    js = "window.ARTIST_FILE = " + json.dumps(clean, ensure_ascii=False, indent=2) + ";\n"
    _atomic_write(HERE / "artist.js", js.encode("utf-8"))


def save_artist(incoming: dict) -> None:
    incoming = dict(incoming) if isinstance(incoming, dict) else {}
    reset = bool(incoming.pop("reset", False))
    handoff = bool(incoming.pop("handoff", False))
    disk = _load_json(HERE / "artist.json")
    if reset:
        merged = incoming
    elif handoff or (
        disk.get("setupDone")
        and not incoming.get("setupDone")
        and not str(incoming.get("name") or "").strip()
    ):
        merged = _merge_artist_keep(disk, incoming)
    else:
        merged = incoming
        if not str(merged.get("instance") or "").strip() and disk.get("instance"):
            merged["instance"] = disk["instance"]
    _write_artist(merged)


def _artist_from_js(body: bytes) -> dict:
    text = body.decode("utf-8")
    marker = "window.ARTIST_FILE = "
    start = text.find(marker)
    if start < 0:
        raise ValueError("js")
    raw = text[start + len(marker):].strip()
    if raw.endswith(";"):
        raw = raw[:-1].strip()
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("js")
    return data


def _doc_files(folder: Path) -> dict:
    docs = {}
    if not folder.is_dir():
        return docs
    for path in folder.glob("*.json"):
        if path.name == "index.json":
            continue
        data = _load_json(path)
        if not isinstance(data, dict):
            continue
        if not (data.get("key") or data.get("nr") or data.get("uuid")):
            continue
        key = str(data.get("key") or path.stem)
        docs[key] = data
    return docs


def _doc_filename(doc: dict, key: str, used: set) -> str:
    nr = str(doc.get("nr") or "").strip()
    raw = nr or str(doc.get("uuid") or "") or key or "dokument"
    raw = raw.replace("::", "-")
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", raw).strip("._") or "dokument"
    cleaned = cleaned[:80]
    name = cleaned + ".json"
    if name == "index.json" or name in used:
        extra = re.sub(r"[^A-Za-z0-9]+", "", key)[:24] or "x"
        name = cleaned[:60] + "-" + extra + ".json"
    used.add(name)
    return name


def _lesen_text(rows: list) -> str:
    lines = [
        "Rechnungen und Zertifikate dieser Galerie.",
        "Jede JSON-Datei ist ein Dokument. Diesen Ordner nicht löschen.",
        "Öffnen und korrigieren: in der Galerie Billing öffnen, suchen und den Eintrag antippen.",
        "Jede Änderung wird auf diesem Mac gespeichert, auch wenn die Seite nur als Datei geöffnet wurde.",
        "Die Dateien bleiben auf diesem Mac, auch wenn der Browser geleert wird.",
        "",
    ]
    if not rows:
        lines.append("Noch keine Rechnung und kein Zertifikat.")
    for row in rows:
        kind = []
        if row["invoice"]:
            kind.append("Rechnung")
        if row["cert"]:
            kind.append("Zertifikat")
        bits = [row["nr"] or "ohne Nummer", row["date"], row["title"], row["buyer"], ", ".join(kind), row["file"]]
        lines.append(" · ".join(bit for bit in bits if bit))
    lines.append("")
    return "\n".join(lines)


def _write_docs_js(docs: dict, doc_seq: int) -> None:
    payload = {
        "savedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "docSeq": doc_seq,
        "docs": docs,
    }
    js = "window.GALLERY_DOCS = " + json.dumps(payload, ensure_ascii=False).replace("<", "\\u003c") + ";\n"
    _atomic_write(HERE / "dokumente.js", js.encode("utf-8"))


def _write_doc_archive(docs: dict, doc_seq: int) -> None:
    DOC_DIR.mkdir(parents=True, exist_ok=True)
    used: set = set()
    rows = []
    for key, doc in docs.items():
        if not isinstance(doc, dict):
            continue
        stored = dict(doc)
        stored["key"] = stored.get("key") or key
        name = _doc_filename(stored, key, used)
        _atomic_write(DOC_DIR / name, json.dumps(stored, ensure_ascii=False, indent=2).encode("utf-8") + b"\n")
        rows.append({
            "file": name,
            "key": stored.get("key") or key,
            "nr": stored.get("nr") or "",
            "date": stored.get("date") or "",
            "title": stored.get("title") or "",
            "buyer": stored.get("buyerName") or "",
            "invoice": bool(stored.get("hasInvoice")),
            "cert": bool(stored.get("hasCert")),
        })
    rows.sort(key=lambda row: (str(row["nr"]), str(row["title"]), str(row["file"])))
    _atomic_write(
        DOC_DIR / "index.json",
        json.dumps({"docSeq": doc_seq, "count": len(rows), "docs": rows}, ensure_ascii=False, indent=2).encode("utf-8") + b"\n",
    )
    (DOC_DIR / "Lesen.txt").write_text(_lesen_text(rows), encoding="utf-8")
    for path in DOC_DIR.glob("*.json"):
        if path.name != "index.json" and path.name not in used:
            path.unlink()
    _write_docs_js(docs, doc_seq)


def _write_state(state: dict) -> None:
    docs = state.get("docs") if isinstance(state.get("docs"), dict) else {}
    clean = dict(state)
    clean.pop("purge", None)
    clean["docs"] = docs
    raw = json.dumps(clean, ensure_ascii=False, indent=2).encode("utf-8") + b"\n"
    _atomic_write(OVERRIDE, raw)
    _write_doc_archive(docs, _seq_num(clean.get("docSeq")))


def ensure_backup() -> None:
    if not OVERRIDE.exists():
        return
    data = _load_json(OVERRIDE)
    docs = data.get("docs") if isinstance(data.get("docs"), dict) else {}
    if not docs:
        return
    SAFE_DIR.mkdir(parents=True, exist_ok=True)
    dest = SAFE_DIR / "user-overrides-2026-10-08.json"
    if not dest.exists():
        shutil.copy2(OVERRIDE, dest)
    note = SAFE_DIR / "Lesen.txt"
    if not note.exists():
        note.write_text(
            "Sicherung der Rechnungen und Zertifikate. Diesen Ordner nicht löschen.\n"
            "Die Galerie liest die aktuellen Dokumente aus _galerie/user-overrides.json\n"
            "und aus _galerie/dokumente.\n",
            encoding="utf-8",
        )


def purge_overrides() -> None:
    ensure_backup()
    SAFE_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d-%H%M%S")
    if OVERRIDE.exists():
        shutil.copy2(OVERRIDE, SAFE_DIR / f"user-overrides-vor-loeschung-{stamp}.json")
    if DOC_DIR.is_dir():
        kept = SAFE_DIR / f"dokumente-{stamp}"
        kept.mkdir(parents=True, exist_ok=True)
        for path in DOC_DIR.iterdir():
            if path.is_file():
                shutil.copy2(path, kept / path.name)
    _write_state({
        "prices": {},
        "status": {},
        "items": {},
        "covers": {},
        "meta": {},
        "seller": {},
        "docs": {},
        "docSeq": 0,
    })


def save_overrides(body: bytes) -> None:
    try:
        incoming = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("json")
    if not isinstance(incoming, dict):
        raise ValueError("json")
    ensure_backup()
    disk = _load_json(OVERRIDE) if OVERRIDE.exists() else {}
    folder_docs = _doc_files(DOC_DIR)
    merged = merge_overrides(disk, incoming, folder_docs)
    disk_docs = disk.get("docs") if isinstance(disk.get("docs"), dict) else {}
    if len(merged.get("docs") or {}) < max(len(disk_docs), len(folder_docs)):
        raise ValueError("shrink")
    _write_state(merged)


def repair_archives() -> int:
    if not OVERRIDE.exists() and not _doc_files(DOC_DIR):
        DOC_DIR.mkdir(parents=True, exist_ok=True)
        lesen = DOC_DIR / "Lesen.txt"
        if not lesen.exists():
            lesen.write_text(_lesen_text([]), encoding="utf-8")
        if not (HERE / "dokumente.js").exists():
            _write_docs_js({}, 0)
        return 0
    ensure_backup()
    disk = _load_json(OVERRIDE) if OVERRIDE.exists() else {}
    folder_docs = _doc_files(DOC_DIR)
    before = disk.get("docs") if isinstance(disk.get("docs"), dict) else {}
    merged = merge_overrides(disk, {}, folder_docs)
    after = merged.get("docs") if isinstance(merged.get("docs"), dict) else {}
    if len(after) < max(len(before), len(folder_docs)):
        raise RuntimeError("Dokumentenbestand würde schrumpfen")
    _write_state(merged)
    return len(after)


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def _cors(self):
        origin = self.headers.get("Origin") or "*"
        self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Vary", "Origin")

    def end_headers(self):
        path = urllib.parse.urlparse(self.path).path.lower()
        if path.endswith((".html", ".js", ".json")):
            self.send_header("Cache-Control", "no-cache, must-revalidate")
        self._cors()
        super().end_headers()

    def do_OPTIONS(self):
        self.send_response(204)
        self.end_headers()

    def _json(self, code: int, obj: dict):
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        if path in {"/mki-status", "/_galerie/mki-status"}:
            self._json(200, {"ok": True, "has_key": bool(load_xai_key())})
            return
        if path in {"/save-check", "/_galerie/save-check"}:
            self._json(200, {"ok": True, "save": 2, "root": str(ROOT)})
            return
        if path in RADIO_PATHS:
            qs = urllib.parse.parse_qs(parsed.query)
            ident = (qs.get("id") or qs.get("url") or [""])[0]
            self._json(200, resolve_radio(ident))
            return
        super().do_GET()

    def do_POST(self):
        path = self.path.split("?", 1)[0].rstrip("/") or "/"
        n = int(self.headers.get("Content-Length") or "0")
        if n > 8_000_000:
            self.send_error(413)
            return
        body = self.rfile.read(n)
        if path in PATHS:
            try:
                save_overrides(body)
            except ValueError:
                self.send_error(400, "Ungültige Datei")
                return
            self.send_response(204)
            self.end_headers()
            return
        if path in PURGE_PATHS:
            purge_overrides()
            self.send_response(204)
            self.end_headers()
            return
        if path in ARTIST_PATHS or path in ARTIST_JS:
            try:
                incoming = _artist_from_js(body) if path in ARTIST_JS else json.loads(body.decode("utf-8"))
                if not isinstance(incoming, dict):
                    raise ValueError("json")
                save_artist(incoming)
            except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
                self.send_error(400, "Ungültige Datei")
                return
            self.send_response(204)
            self.end_headers()
            return
        if path in RUN_PATHS:
            try:
                data = json.loads(body.decode("utf-8") or "{}")
            except json.JSONDecodeError:
                self._json(400, {"error": "Ungültige Anfrage."})
                return
            self._json(200, run_gallery_cmd(str(data.get("name") or "")))
            return
        if path in MKI_PATHS:
            try:
                data = json.loads(body.decode("utf-8") or "{}")
            except json.JSONDecodeError:
                self._json(400, {"error": "Ungültige Anfrage."})
                return
            try:
                text = xai_text(str(data.get("question") or ""), str(data.get("context") or ""))
                self._json(200, {"text": text})
            except urllib.error.HTTPError as e:
                err = e.read().decode("utf-8", "replace")[:300]
                self._json(502, {"error": "Schreibdienst: " + err})
            except Exception as e:
                self._json(503, {"error": str(e)})
            return
        self.send_error(404)

    def log_message(self, fmt, *args):
        msg = fmt % args
        if "user-overrides.json" in msg or "mki-generate" in msg or "POST" in msg:
            print(msg)


if __name__ == "__main__":
    archived = repair_archives()
    print(f"Dokumente im Archiv: {archived}")
    os.chdir(ROOT)
    httpd = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"Galerie-Server http://127.0.0.1:{PORT}/")
    if load_xai_key():
        print("MKI: Schreibdienst bereit (XAI_API_KEY gefunden).")
    else:
        print("MKI: ohne XAI_API_KEY nur lokales Archiv, keine Internet-Texte.")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print()
