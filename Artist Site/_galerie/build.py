#!/usr/bin/env python3
"""Build the offline gallery: parse SINGULART webarchives, inventory images, make thumbs."""
from __future__ import annotations

import hashlib
import html as htmllib
import io
import json
import os
import plistlib
import re
import subprocess
import sys
import unicodedata
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from PIL import Image, ImageOps

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = HERE
THUMBS = OUT / "thumbs"
ARCHIVE_IMG = OUT / "archive-images"
DATA_JS = OUT / "data.js"

IMAGE_EXT = {".jpg", ".jpeg", ".jpe", ".jfif", ".png", ".gif", ".webp", ".avif", ".tif", ".tiff", ".heic", ".heif", ".bmp"}
SKIP_DIR_NAMES = {".ds_store", "_galerie", "galerie iphone", "assets"}


def skip_dir(name: str) -> bool:
    """Werkordner sind Bildordner. Programm-Pakete wie Galerie Befehl.app bleiben unsichtbar."""
    low = name.lower()
    return name.startswith(".") or low in SKIP_DIR_NAMES or low.endswith(".app")
MAX_SIDE = 900
WORKERS = max(4, min(8, os.cpu_count() or 4))

SPECIAL_CATEGORY = {
    "Kataloge": "Kataloge",
    "Skizzen": "Skizzen",
    "Skizzen und Zeichnungen": "Skizzen",
    "Skulptur": "Skulptur",
    "Stein und Skulptur": "Skulptur",
    "Design": "Design",
    "Dokumente": "Dokumente",
}


def folder_category(folder_name: str, pieces: list) -> str:
    """Ordner nur mit Bildern sind Werke. Die frühere Kategorie Archiv hat keinen Filter mehr."""
    key = folder_name.strip()
    cat = SPECIAL_CATEGORY.get(folder_name) or SPECIAL_CATEGORY.get(key)
    if cat:
        return cat
    if len(pieces) >= 2:
        return "Serie"
    return "Werke"

def load_artist() -> dict:
    for p in (HERE / "artist.json", ROOT / "artist.json"):
        if p.exists():
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                pass
    return {}



def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-") or "werk"


def natural_key(name: str):
    parts = re.split(r"(\d+)", name.lower())
    return [int(p) if p.isdigit() else p for p in parts]


def decode_html(res: dict) -> str:
    data = res.get("WebResourceData", b"")
    enc = res.get("WebResourceTextEncodingName") or "utf-8"
    if isinstance(data, (bytes, bytearray)):
        return data.decode(enc, errors="replace")
    return str(data)


def _as_types(val) -> set[str]:
    if isinstance(val, list):
        return {str(x) for x in val if x}
    if val:
        return {str(val)}
    return set()


def _clean_html_text(raw: str) -> str:
    t = htmllib.unescape(re.sub(r"(?s)<[^>]+>", " ", raw or ""))
    t = t.replace("\xa0", " ").replace("\u200b", "")
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n[ \t]+", "\n", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()


def html_to_readable(html: str) -> str:
    html = re.sub(r"(?is)<(script|style|noscript|svg|iframe)[^>]*>.*?</\1>", " ", html)
    html = re.sub(r"(?is)<!--.*?-->", " ", html)
    html = re.sub(r"(?i)<br\s*/?>", "\n", html)
    html = re.sub(r"(?i)</(p|div|h[1-6]|li|tr|section|article|header|blockquote|figcaption)>", "\n", html)
    text = _clean_html_text(html)
    junk = re.compile(
        r"cookie|javascript|function\s*\(|webpack|wixDesktop|Anmelden|Abmelden|"
        r"undefined|hasOwnProperty|document\.|window\.",
        re.I,
    )
    lines = []
    seen = set()
    for ln in text.splitlines():
        ln = ln.strip()
        if len(ln) < 28:
            continue
        if ln.count("{") + ln.count("}") > 2:
            continue
        if junk.search(ln) and len(ln) < 120:
            continue
        if "wix.com erstellt" in ln.lower() or "erstelle noch heute deine eigene website" in ln.lower():
            continue
        key = ln[:90]
        if key in seen:
            continue
        seen.add(key)
        lines.append(ln)
    out = "\n".join(lines).strip()
    if len(out) > 14000:
        out = out[:14000].rsplit("\n", 1)[0] + "\n…"
    return out


def extract_form_text(html: str) -> str:
    parts = []
    for m in re.finditer(r"<textarea([^>]*)>(.*?)</textarea>", html, re.I | re.S):
        attrs, body = m.group(1), m.group(2)
        t = _clean_html_text(body)
        if len(t) < 30:
            continue
        label = None
        inv = re.search(r'data-invmsg="([^"]+?)\s+ist ungültig"', attrs, re.I)
        if inv:
            label = inv.group(1).strip()
        parts.append(f"{label}\n{t}" if label else t)
    return "\n\n".join(parts).strip()


def extract_html_meta(html: str) -> dict:
    title = None
    m = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
    if m:
        title = _clean_html_text(m.group(1))
        title = re.sub(r"\s+", " ", title).strip() or None
    og = None
    m = re.search(r'property=["\']og:description["\'][^>]*content=["\']([^"\']+)', html, re.I)
    if not m:
        m = re.search(r'content=["\']([^"\']+)["\'][^>]*property=["\']og:description["\']', html, re.I)
    if m:
        og = htmllib.unescape(m.group(1)).strip()
    meta = None
    m = re.search(r'<meta[^>]+name=["\']description["\'][^>]*content=["\']([^"\']+)', html, re.I)
    if m:
        meta = htmllib.unescape(m.group(1)).strip()
    url = None
    m = re.search(r'property=["\']og:url["\'][^>]*content=["\']([^"\']+)', html, re.I)
    if m:
        url = m.group(1).strip()
    return {"title": title, "og": og, "meta": meta, "url": url}


def parse_webarchive(path: Path) -> dict | None:
    try:
        with open(path, "rb") as f:
            pl = plistlib.load(f)
    except Exception as e:
        print(f"  ! archive unreadable: {path.name}: {e}", flush=True)
        return None
    main = pl.get("WebMainResource") or {}
    html = decode_html(main)
    page_url = main.get("WebResourceURL")
    blocks = re.findall(
        r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        html,
        re.I | re.S,
    )
    artwork = {}
    product = {}
    person = {}
    for raw in blocks:
        raw = htmllib.unescape(raw.strip())
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            continue
        items = []
        if isinstance(data, dict) and "@graph" in data:
            items = data["@graph"]
        elif isinstance(data, dict):
            items = [data]
        elif isinstance(data, list):
            items = data
        for item in items:
            if not isinstance(item, dict):
                continue
            types = _as_types(item.get("@type"))
            if "VisualArtwork" in types:
                artwork = item
            elif "Product" in types:
                product = item
            elif "Person" in types:
                person = item

    def qv(obj, key):
        v = (obj or {}).get(key)
        if isinstance(v, dict):
            return v.get("value")
        return v

    offers = product.get("offers") or {}
    if isinstance(offers, list):
        offers = offers[0] if offers else {}
    price = offers.get("price")
    try:
        price = float(price) if price is not None else None
    except (TypeError, ValueError):
        price = None
    avail = offers.get("availability") or ""
    if isinstance(avail, str):
        avail = avail.rsplit("/", 1)[-1]

    meta = extract_html_meta(html)
    form = extract_form_text(html)
    readable = html_to_readable(html)

    title = artwork.get("name") or product.get("name") or meta.get("title")
    if not title:
        title = re.sub(r"\s+von .*?– SINGULART.*$", "", path.stem, flags=re.I).strip()
        title = title.replace("…", "").strip(" :")

    desc = (artwork.get("description") or product.get("description") or "").strip()
    desc = re.sub(r"[ \t]+\n", "\n", desc)
    desc = re.sub(r"\n{3,}", "\n\n", desc)
    if not desc:
        chunks = []
        if meta.get("og"):
            chunks.append(meta["og"])
        elif meta.get("meta"):
            chunks.append(meta["meta"])
        if form:
            chunks.append(form)
        elif readable:
            chunks.append(readable)
        desc = "\n\n".join(chunks).strip()
    elif form and form[:80] not in desc:
        desc = desc + "\n\n" + form

    keywords = artwork.get("keywords") or ""
    if isinstance(keywords, list):
        keywords = ", ".join(keywords)

    genre = artwork.get("genre") or ""
    if isinstance(genre, list):
        genre = ", ".join(genre)

    if not title and not desc:
        return None

    return {
        "title": title,
        "description": desc or None,
        "year": str(artwork.get("dateCreated") or "").strip() or None,
        "medium": artwork.get("artMedium") or None,
        "surface": artwork.get("artworkSurface") or None,
        "artform": artwork.get("artform") or None,
        "width_cm": qv(artwork, "width"),
        "height_cm": qv(artwork, "height"),
        "depth_cm": qv(artwork, "depth"),
        "price": price,
        "currency": offers.get("priceCurrency") or "EUR",
        "availability": avail or None,
        "keywords": keywords or None,
        "genre": genre or None,
        "url": artwork.get("url") or product.get("url") or meta.get("url") or page_url,
        "archive": path.name,
        "artist_job": person.get("jobTitle"),
        "artist_born": str(person.get("birthDate") or "") or None,
    }


def list_images(folder: Path) -> list[dict]:
    images = []
    for dirpath, dirnames, filenames in os.walk(folder):
        dirnames[:] = [d for d in dirnames if not skip_dir(d)]
        for fn in filenames:
            if fn.startswith("."):
                continue
            p = Path(dirpath) / fn
            try:
                if p.suffix.lower() not in IMAGE_EXT or not p.is_file():
                    continue
                rel = p.relative_to(ROOT).as_posix()
                images.append(
                    {
                        "name": fn,
                        "rel": rel,
                        "size": p.stat().st_size,
                        "ext": p.suffix.lower(),
                        "src_path": str(p),
                    }
                )
            except OSError as e:
                print(f"  ! übersprungen {p.name}: {e}", flush=True)
    images.sort(key=lambda i: natural_key(i["rel"]))
    return images


def _archive_media_key(url: str, data: bytes) -> str:
    m = re.search(r"/media/([a-zA-Z0-9_~.-]+)", url)
    if m:
        return "wix:" + m.group(1).split("~")[0][:70]
    m = re.search(r"/([^/]+?)(?:-\d+x\d+)?\.(jpe?g|png|webp|avif|gif)$", url.split("?")[0], re.I)
    if m:
        return "fn:" + m.group(1).lower()
    return "h:" + hashlib.md5(data[:8192]).hexdigest()


def _bytes_to_jpeg(data: bytes, dest: Path, max_side: int = 1400) -> bool:
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        Image.MAX_IMAGE_PIXELS = 200_000_000
        with Image.open(io.BytesIO(data)) as im:
            im = ImageOps.exif_transpose(im)
            if max(im.size) < 80:
                return False
            if im.mode in {"RGBA", "LA", "P"}:
                bg = Image.new("RGB", im.size, (20, 18, 16))
                if im.mode == "P":
                    im = im.convert("RGBA")
                bg.paste(im, mask=im.split()[-1] if im.mode == "RGBA" else None)
                im = bg
            elif im.mode != "RGB":
                im = im.convert("RGB")
            im.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
            im.save(dest, "JPEG", quality=85, optimize=True, progressive=True)
        return dest.exists() and dest.stat().st_size > 800
    except Exception:
        tmp = dest.with_suffix(".src")
        try:
            tmp.write_bytes(data)
            r = subprocess.run(
                ["sips", "-s", "format", "jpeg", "-Z", str(max_side), str(tmp), "--out", str(dest)],
                capture_output=True,
                text=True,
            )
            return r.returncode == 0 and dest.exists()
        except Exception:
            return False
        finally:
            if tmp.exists():
                tmp.unlink(missing_ok=True)


def images_from_archives(folder: Path, archives: list[Path]) -> list[dict]:
    skip_mime = {"image/svg+xml", "image/x-icon", "image/gif", "image/vnd.microsoft.icon"}
    best: dict[str, tuple[bytes, str]] = {}
    for arch in archives:
        try:
            with open(arch, "rb") as f:
                pl = plistlib.load(f)
        except Exception:
            continue
        for res in pl.get("WebSubresources") or []:
            mime = (res.get("WebResourceMIMEType") or "").lower()
            url = res.get("WebResourceURL") or ""
            data = res.get("WebResourceData") or b""
            if not isinstance(data, (bytes, bytearray)):
                continue
            if not mime.startswith("image/") or mime in skip_mime:
                continue
            if "favicon" in url.lower() or url.startswith("data:"):
                continue
            if len(data) < 5000:
                continue
            key = _archive_media_key(url, data)
            prev = best.get(key)
            if prev is None or len(data) > len(prev[0]):
                best[key] = (bytes(data), url)

    if not best:
        return []

    dest_dir = ARCHIVE_IMG / slugify(folder.name)
    dest_dir.mkdir(parents=True, exist_ok=True)
    ranked = sorted(best.values(), key=lambda x: -len(x[0]))
    out = []
    n = 0
    for data, url in ranked:
        n += 1
        name = f"bild-{n:03d}.jpg"
        dest = dest_dir / name
        if dest.exists() and dest.stat().st_size > 800:
            ok = True
        else:
            ok = _bytes_to_jpeg(data, dest)
        if not ok:
            n -= 1
            continue
        rel = f"_galerie/archive-images/{slugify(folder.name)}/{name}"
        thumb = f"archive-images/{slugify(folder.name)}/{name}"
        out.append(
            {
                "name": name,
                "rel": rel,
                "thumb": thumb,
                "size": dest.stat().st_size,
                "fromArchive": True,
            }
        )
    print(f"  🖼 {folder.name}: {len(out)} Bilder aus Webarchiv", flush=True)
    return out


def pick_cover(images: list[dict], folder_name: str) -> dict | None:
    if not images:
        return None
    usable = [i for i in images if i["size"] > 20_000]
    pool = usable or images
    folder_l = folder_name.lower()
    named = [
        i
        for i in pool
        if folder_l[:8] in i["name"].lower() or i["name"].lower().startswith(folder_l[:6])
    ]
    numbered = [i for i in (named or pool) if re.search(r"[\s_-]1\.", i["name"])]
    return (numbered or named or pool)[0]


def thumb_rel_for(rel: str) -> str:
    p = Path(rel)
    slug = slugify(str(p.parent)) if str(p.parent) != "." else "root"
    stem = slugify(p.stem)[:80]
    ext = p.suffix.lower().lstrip(".") or "img"
    return f"thumbs/{slug}/{stem}-{ext}.jpg"


def _make_one_thumb(args):
    src_s, dest_s, max_side = args
    src = Path(src_s)
    dest = Path(dest_s)
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists() and dest.stat().st_mtime >= src.stat().st_mtime and dest.stat().st_size > 1000:
            return dest_s, True, None
        ext = src.suffix.lower()
        if ext in {".heic", ".heif"}:
            r = subprocess.run(
                ["sips", "-s", "format", "jpeg", "-Z", str(max_side), str(src), "--out", str(dest)],
                capture_output=True,
                text=True,
            )
            if r.returncode != 0 or not dest.exists():
                return dest_s, False, r.stderr[-200:]
            return dest_s, True, None
        Image.MAX_IMAGE_PIXELS = 200_000_000
        with Image.open(src) as im:
            im = ImageOps.exif_transpose(im)
            if im.mode in {"RGBA", "LA", "P"}:
                bg = Image.new("RGB", im.size, (20, 18, 16))
                if im.mode == "P":
                    im = im.convert("RGBA")
                bg.paste(im, mask=im.split()[-1] if im.mode == "RGBA" else None)
                im = bg
            elif im.mode != "RGB":
                im = im.convert("RGB")
            im.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
            im.save(dest, "JPEG", quality=82, optimize=True, progressive=True)
        return dest_s, True, None
    except Exception as e:
        try:
            r = subprocess.run(
                ["sips", "-s", "format", "jpeg", "-Z", str(max_side), str(src), "--out", str(dest)],
                capture_output=True,
                text=True,
            )
            if r.returncode == 0 and dest.exists():
                return dest_s, True, None
        except Exception:
            pass
        return dest_s, False, str(e)


def make_thumbs(jobs: list[tuple[str, str]], label: str):
    if not jobs:
        return
    print(f"→ {label}: {len(jobs)} Vorschaubilder, {WORKERS} Prozesse", flush=True)
    ok = skip_fail = 0
    with ProcessPoolExecutor(max_workers=WORKERS) as ex:
        futs = [ex.submit(_make_one_thumb, (s, d, MAX_SIDE)) for s, d in jobs]
        for i, fut in enumerate(as_completed(futs), 1):
            dest, success, err = fut.result()
            if success:
                ok += 1
            else:
                skip_fail += 1
                print(f"  ! thumb fail {dest}: {err}", flush=True)
            if i % 50 == 0 or i == len(futs):
                print(f"  {i}/{len(futs)} ({ok} ok, {skip_fail} fehlgeschlagen)", flush=True)


ANIM_SLUGS = {
    "Katalog 2022 Art-VisionZ.png": "2022",
    "Katalog 2023 Art-VisionZ.png": "2023",
}


def expand_animated(images: list[dict]) -> list[dict]:
    """Turn animated PNGs into still pages; skip stills that duplicate those stems."""
    anim_stems = set()
    for img in images:
        src = ROOT / img["rel"]
        if src.suffix.lower() != ".png" or not src.exists():
            continue
        try:
            with Image.open(src) as im:
                n = getattr(im, "n_frames", 1) or 1
        except Exception:
            continue
        if n > 1:
            anim_stems.add(src.stem)

    out = []
    for img in images:
        src = ROOT / img["rel"]
        if src.stem in anim_stems and src.suffix.lower() != ".png":
            continue
        n = 1
        if src.suffix.lower() == ".png" and src.exists():
            try:
                with Image.open(src) as im:
                    n = getattr(im, "n_frames", 1) or 1
                    if n > 1:
                        slug = ANIM_SLUGS.get(src.name) or slugify(src.stem)[:40]
                        dest_dir = OUT / "katalog-pages" / slug
                        dest_dir.mkdir(parents=True, exist_ok=True)
                        print(f"  ☰ {src.name}: {n} Seiten", flush=True)
                        for i in range(n):
                            im.seek(i)
                            frame = im.convert("RGB")
                            name = f"seite-{i+1:02d}.jpg"
                            dest = dest_dir / name
                            if not dest.exists() or dest.stat().st_size < 1000:
                                frame.save(dest, "JPEG", quality=86, optimize=True, progressive=True)
                            out.append(
                                {
                                    "name": f"{src.stem} · Seite {i + 1}",
                                    "rel": f"_galerie/katalog-pages/{slug}/{name}",
                                    "thumb": f"katalog-pages/{slug}/{name}",
                                    "size": dest.stat().st_size,
                                    "page": i + 1,
                                    "pages": n,
                                    "document": src.stem,
                                }
                            )
                        continue
            except Exception:
                n = 1
        rec = {
            "name": img["name"],
            "rel": img["rel"],
            "thumb": thumb_rel_for(img["rel"]),
            "size": img["size"],
        }
        out.append(rec)
    return out


def assign_view(col: dict) -> str:
    if col.get("category") == "Kataloge" or any(im.get("page") for im in col["images"]):
        return "pages"
    if col.get("category") == "Design" or len(col["images"]) >= 28:
        return "sheet"
    return "stage"


def dimensions_text(piece: dict) -> str | None:
    w, h, d = piece.get("width_cm"), piece.get("height_cm"), piece.get("depth_cm")
    if not w and not h:
        return None
    parts = []
    if h is not None and w is not None:
        parts.append(f"{h} × {w} cm")
    elif w is not None:
        parts.append(f"{w} cm")
    if d is not None:
        parts.append(f"T {d} cm")
    return " · ".join(parts)


def sync_source() -> None:
    """Neue Werk-Unterordner aus dem bei „Galerie einrichten“ gewählten Ordner verknüpfen."""
    note = HERE / "werke-quelle.txt"
    if not note.is_file():
        return
    raw = note.read_text(encoding="utf-8").strip()
    if not raw:
        return
    src = Path(raw).expanduser()
    try:
        if not src.is_dir():
            print(f"Werk-Ordner nicht gefunden:\n  {src}", flush=True)
            return
        src = src.resolve()
        if src == ROOT.resolve():
            return
        try:
            src.relative_to(ROOT.resolve())
            print("Der gewählte Ordner liegt schon in der Galerie.", flush=True)
            return
        except ValueError:
            pass
        children = list(src.iterdir())
    except OSError as e:
        print(f"Werk-Ordner nicht lesbar ({src}): {e}", flush=True)
        return
    n = 0
    for p in sorted(children, key=lambda item: item.name.lower()):
        if skip_dir(p.name):
            continue
        try:
            if not p.is_dir():
                continue
        except OSError:
            continue
        dest = ROOT / p.name
        if dest.exists() or dest.is_symlink():
            continue
        try:
            os.symlink(p.resolve(), dest)
        except OSError as e:
            print(f"  ! nicht verknüpft {p.name}: {e}", flush=True)
            continue
        print(f"  verknüpft: {p.name}", flush=True)
        n += 1
    if n:
        print(f"{n} neue Werk-Ordner aus {src.name} verknüpft.", flush=True)
    else:
        print(f"Keine neuen Unterordner in {src.name}.", flush=True)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    THUMBS.mkdir(parents=True, exist_ok=True)

    print("1) Werk-Ordner abgleichen …", flush=True)
    sync_source()
    print("2) Webarchives lesen …", flush=True)
    collections = []
    folders = sorted(
        [
            p
            for p in ROOT.iterdir()
            if p.is_dir() and not skip_dir(p.name)
        ],
        key=lambda p: p.name.lower(),
    )

    for folder in folders:
        try:
            if not folder.is_dir():
                continue
        except OSError as e:
            print(f"  ! {folder.name} nicht lesbar: {e}", flush=True)
            continue
        try:
            archives = sorted(folder.rglob("*.webarchive"), key=lambda p: natural_key(p.name))
        except OSError as e:
            print(f"  ! {folder.name} nicht lesbar: {e}", flush=True)
            continue
        pieces = []
        for arch in archives:
            parsed = parse_webarchive(arch)
            if parsed:
                pieces.append(parsed)
                print(f"  ✓ {folder.name} / {parsed['title']}", flush=True)
            else:
                print(f"  • {folder.name}: {arch.name} ohne Metadaten", flush=True)

        images = expand_animated(list_images(folder))
        if not images and archives:
            images = images_from_archives(folder, archives)
        cat = folder_category(folder.name, pieces)

        title = folder.name
        if len(pieces) == 1 and pieces[0].get("title"):
            title = pieces[0]["title"]

        col = {
            "id": slugify(folder.name),
            "folder": folder.name,
            "title": title,
            "category": cat,
            "pieces": pieces,
            "images": images,
        }
        col["view"] = assign_view(col)
        collections.append(col)

    # artist page archive at root (bio already known; collect listed prices as fallback)
    root_archives = list(ROOT.glob("*.webarchive"))
    prof = load_artist()
    artist = {
        "name": prof.get("name") or "",
        "job": prof.get("job") or "",
        "born": "",
        "country": prof.get("country") or "",
        "bio": prof.get("bio") or "",
        "note": "",
        "site": prof.get("website") or "",
    }
    if root_archives:
        parsed = parse_webarchive(root_archives[0])
        if parsed:
            if parsed.get("artist_job"):
                artist["job"] = parsed["artist_job"].replace(", ", " · ")

    print(f"\n{len(collections)} Ordner, {sum(len(c['images']) for c in collections)} Bilder, "
          f"{sum(len(c['pieces']) for c in collections)} SINGULART-Einträge", flush=True)
    if not collections:
        print(f"Keine Werk-Ordner gefunden in:\n  {ROOT}")
        print("Lege Unterordner an (jedes Werk ein Ordner mit Bildern) und starte erneut.")

    # thumbs: covers first, then the rest (extracted catalog pages are already display-sized)
    cover_jobs = []
    all_jobs = []
    seen = set()
    for col in collections:
        imgs_full = list_images(ROOT / col["folder"])
        by_rel = {i["rel"]: i for i in imgs_full}
        first = col["images"][0] if col["images"] else None
        cover = None
        if first and first["rel"].startswith("_galerie/"):
            cover = {"rel": first["rel"], "src_path": str(ROOT / first["rel"]), "thumb": first["thumb"]}
            col["cover"] = first["thumb"]
            col["coverRel"] = first["rel"]
        else:
            picked = pick_cover(imgs_full, col["folder"])
            if picked:
                cover = picked
                col["cover"] = thumb_rel_for(picked["rel"])
                col["coverRel"] = picked["rel"]
                dest = OUT / col["cover"]
                cover_jobs.append((picked["src_path"], str(dest)))
                seen.add(picked["rel"])
            else:
                col["cover"] = None
                col["coverRel"] = None
        for img in col["images"]:
            if img["rel"].startswith("_galerie/"):
                continue
            src = by_rel.get(img["rel"])
            if not src:
                continue
            dest = OUT / img["thumb"]
            if img["rel"] not in seen:
                all_jobs.append((src["src_path"], str(dest)))

    payload = {
        "artist": artist,
        "generatedFrom": str(ROOT),
        "collections": collections,
    }
    DATA_JS.write_text(
        "window.GALLERY = " + json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + ";\n",
        encoding="utf-8",
    )
    print(f"\n✓ data.js ({DATA_JS.stat().st_size} Bytes) – Ordner sind gespeichert.", flush=True)
    try:
        make_thumbs(cover_jobs, "Titelbilder")
        make_thumbs(all_jobs, "alle Bilder")
    except Exception as e:
        print(f"Vorschaubilder unvollständig: {e}", flush=True)
        print("Neue Ordner stehen trotzdem in der Galerie.", flush=True)
    print("Neue oder geänderte Ordner erscheinen nach dem Neuladen der Galerie.", flush=True)


if __name__ == "__main__":
    main()
