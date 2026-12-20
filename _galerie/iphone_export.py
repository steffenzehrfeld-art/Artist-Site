#!/usr/bin/env python3
"""iPhone-Galerie mit großen Vorschaubildern; EPUB bleibt klein."""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import sys
import unicodedata
import zipfile
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape

from PIL import Image, ImageOps

GAL = Path(__file__).resolve().parent
ROOT = GAL.parent
OUT = ROOT / "Galerie iPhone"
DESKTOP = Path.home() / "Desktop"
MAX_SIDE = 1260
JPEG_Q = 72
EPUB_MAX_SIDE = 420
EPUB_JPEG_Q = 56
WORKERS = max(4, min(8, os.cpu_count() or 4))


def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-") or "werk"


def load_gallery() -> dict:
    raw = (GAL / "data.js").read_text(encoding="utf-8")
    start = raw.find("{")
    end = raw.rfind("}")
    return json.loads(raw[start : end + 1])


def collect_jobs(data: dict, missing_only: bool) -> list[tuple[str, str, str]]:
    jobs = []
    seen = set()
    for col in data.get("collections") or []:
        for im in col.get("images") or []:
            dest_rel = im.get("thumb")
            if not dest_rel or dest_rel in seen:
                continue
            seen.add(dest_rel)
            orig = ROOT / (im.get("rel") or "")
            thumb_src = GAL / dest_rel
            src = orig if orig.exists() else thumb_src
            if not src.exists():
                continue
            dest = OUT / dest_rel
            if missing_only and dest.exists():
                try:
                    with Image.open(dest) as im0:
                        if max(im0.size) >= int(MAX_SIDE * 0.8):
                            continue
                except Exception:
                    pass
            jobs.append((str(src), str(dest), "thumb"))
        cov = col.get("cover")
        if cov and cov not in seen:
            seen.add(cov)
            src = GAL / cov
            dest = OUT / cov
            if src.exists() and not (missing_only and dest.exists()):
                jobs.append((str(src), str(dest), "cover"))
    portrait_src = GAL / "assets" / "portrait.jpg"
    portrait_dest = OUT / "assets" / "portrait.jpg"
    if portrait_src.exists() and not (missing_only and portrait_dest.exists()):
        jobs.append((str(portrait_src), str(portrait_dest), "portrait"))
    return jobs


def _to_rgb(im: Image.Image) -> Image.Image:
    if im.mode in ("RGBA", "LA"):
        bg = Image.new("RGB", im.size, (24, 22, 18))
        bg.paste(im, mask=im.split()[-1])
        return bg
    if im.mode != "RGB":
        return im.convert("RGB")
    return im


def compress_one(args: tuple[str, str, str]) -> tuple[str, int, str]:
    src_s, dest_s, kind = args
    src = Path(src_s)
    dest = Path(dest_s)
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        Image.MAX_IMAGE_PIXELS = 250_000_000
        im = Image.open(src)
        im = ImageOps.exif_transpose(im)
        im = _to_rgb(im)
        im.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
        im.save(dest, "JPEG", quality=JPEG_Q, optimize=True, progressive=True)
        return dest_s, dest.stat().st_size, "ok"
    except Exception as e:
        return dest_s, 0, str(e)


def jpeg_small(src: Path, max_side: int = EPUB_MAX_SIDE, quality: int = EPUB_JPEG_Q) -> bytes | None:
    try:
        Image.MAX_IMAGE_PIXELS = 250_000_000
        im = Image.open(src)
        im = ImageOps.exif_transpose(im)
        im = _to_rgb(im)
        im.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=quality, optimize=True, progressive=True)
        return buf.getvalue()
    except Exception:
        return None


def epub_one(args: tuple[str, str]) -> tuple[str, bytes | None]:
    rel, src_s = args
    return rel, jpeg_small(Path(src_s))


def patch_html(src: Path) -> str:
    html = src.read_text(encoding="utf-8")
    marker = "SZ.gal + 'data.js?v="
    legacy = "SZ.gal + 'data.js\">"
    if "SZ.gal + 'overrides.js" not in html:
        if marker in html:
            html = html.replace(
                marker,
                "SZ.gal + 'overrides.js?v=' + Date.now() + '\"><\\/script>');</script>\n  <script>document.write('<script src=\"' + SZ.gal + 'data.js?v=",
                1,
            )
        elif legacy in html:
            html = html.replace(
                legacy,
                "SZ.gal + 'overrides.js\"><\\/script>');</script>\n  <script>document.write('<script src=\"' + SZ.gal + 'data.js\">",
                1,
            )
    html = html.replace(
        '<meta name="viewport" content="width=device-width, initial-scale=1.0">',
        '<meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover">\n'
        '  <meta name="apple-mobile-web-app-capable" content="yes">\n'
        '  <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">\n'
        '  <meta name="apple-mobile-web-app-title" content="Zehrfeld">\n'
        '  <link rel="apple-touch-icon" href="assets/portrait.jpg">',
    )
    html = re.sub(
        r"window\.SZ = \(function \(\) \{.*?\}\)\(\);",
        'window.SZ = { root: "", gal: "" };',
        html,
        count=1,
        flags=re.S,
    )
    html = html.replace(
        "im.src = orig(file.rel);",
        "im.src = file.thumb ? thumb(file.thumb) : orig(file.rel);",
    )
    html = html.replace(
        "const fallback = cov && cov.rel ? orig(cov.rel) : \"\";",
        "const fallback = cov && cov.thumb ? thumb(cov.thumb) : \"\";",
    )
    html = html.replace(
        "(function introScene() {",
        "(function introScene() {\n"
        "      var wrap0 = document.getElementById('intro');\n"
        "      if (wrap0) wrap0.remove();\n"
        "      document.documentElement.classList.remove('intro-lock');\n"
        "      if (document.body) document.body.classList.remove('intro-lock');\n"
        "      return;",
    )
    extra = """
    html, body { -webkit-text-size-adjust: 100%; }
    .chip, .status-btn, .radio-play, .icon-btn { min-height: 36px; }
    .sheet { max-height: none; }
    .detail-wrap { min-height: 100svh; }
    """
    html = html.replace("  </style>", extra + "  </style>", 1)
    return html


def write_readme(path: Path, size_mb: float, n_img: int) -> None:
    path.write_text(
        f"""Offline-Galerie fürs iPhone
=====================================

Das ist die Offline-Galerie fürs iPhone mit schärferen Vorschaubildern
({n_img} Bilder, etwa {size_mb:.0f} MB, lange Seite 1260 Pixel).
Die großen Originaldateien sind nicht enthalten.
Das EPUB auf dem Schreibtisch bleibt extra klein (lange Seite 420 Pixel).

So kommt sie aufs iPhone
------------------------
1. Die Datei „Galerie.epub“ oder das ZIP per AirDrop
   auf das iPhone senden (oder per USB / iCloud Drive).
2. Auf dem iPhone: Mitteilungen → AirDrop → „Für „Dateien“ sichern“.
3. App „Dateien“ öffnen, ZIP antippen – sie wird entpackt.
4. Den Ordner „Galerie iPhone“ öffnen und auf „index.html“ tippen.

Wenn die Bilder nicht erscheinen
--------------------------------
Das iPhone darf in Safari oft keine lokalen Bilder neben einer HTML-Datei laden.
Dann eine kostenlose App nutzen, die lokale Webseiten kann:

  • Documents von Readdle (kostenlos im App Store)
    → Ordner „Galerie iPhone“ öffnen → index.html antippen

  • oder „HTML Viewer“, „iCab Mobile“

Danach: Teilen → „Zum Home-Bildschirm“ – dann öffnet sie sich wie eine App.

Was du darin tun kannst
-----------------------
Blättern, suchen, Preise und Status (die Änderungen bleiben auf dem iPhone).
Radio braucht Internet. Große Originalfotos sind absichtlich nicht dabei,
damit die Datei klein bleibt.

Neu erzeugen
------------
ZIP (Galerie fürs iPhone): „ZIP für iPhone“ doppelt anklicken.
EPUB (Preis, Maße, Texte): „EPUB für iPhone“ doppelt anklicken.
Komplett (ZIP + EPUB): „Für iPhone vorbereiten“ doppelt anklicken.
""",
        encoding="utf-8",
    )


def de_price(n) -> str | None:
    if n is None or n == "":
        return None
    try:
        v = float(n)
    except (TypeError, ValueError):
        return None
    s = f"{v:,.0f}".replace(",", ".")
    return s + " €"


def de_dims(p: dict) -> str | None:
    if p.get("sizeLabel"):
        return str(p.get("sizeLabel"))
    h, w, d = p.get("height_cm"), p.get("width_cm"), p.get("depth_cm")
    if h is None and w is None:
        return None
    if h is not None and w is not None:
        s = f"{h:g} × {w:g} cm"
    else:
        s = f"{(h if h is not None else w):g} cm"
    if d is not None:
        s += f" · T {d:g} cm"
    return s


def de_status(a) -> str | None:
    if not a:
        return None
    return {
        "InStock": "Verfügbar",
        "OutOfStock": "Verkauft",
        "SoldOut": "Verkauft",
        "Info": "Info",
        "PreOrder": "Vorbestellung",
        "LimitedAvailability": "Begrenzt",
    }.get(a, str(a))


def uses_item_meta(col: dict) -> bool:
    n = f"{col.get('id', '')} {col.get('folder', '')} {col.get('title', '')}".lower()
    return bool(
        re.search(
            r"kaleidoskop|k-scheune|skizzen und zeichnungen|texte comic|texte-comic|stein und skulptur|vector shirts",
            n,
        )
    ) or col.get("category") == "Design"


def find_overrides_file() -> Path | None:
    for p in (
        GAL / "user-overrides.json",
        DESKTOP / "user-overrides.json",
        Path.home() / "Downloads" / "user-overrides.json",
    ):
        if p.exists():
            return p
    return None


def apply_user_overrides(data: dict) -> dict:
    path = find_overrides_file()
    if not path:
        print("Hinweis: keine user-overrides.json gefunden.")
        print("  Galerie über „Galerie starten“ öffnen oder in der Hilfe „Werte für iPhone/EPUB sichern“.")
        return data
    try:
        o = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return data
    print(f"Eigene Werte aus {path}")
    prices = o.get("prices") or {}
    status = o.get("status") or {}
    items = o.get("items") or {}
    covers = o.get("covers") or {}
    meta = o.get("meta") or {}
    print(f"  Preise {len(prices)}, Status {len(status)}, Einzeldateien {len(items)}, Titelbilder {len(covers)}, Werktexte {len(meta)}")
    for col in data.get("collections") or []:
        cid = col.get("id") or ""
        pieces = col.get("pieces") or []
        if not pieces and (cid in prices or cid in status or cid in meta):
            col["pieces"] = [{
                "title": col.get("title"),
                "price": prices.get(cid),
                "availability": status.get(cid) or "InStock",
            }]
            pieces = col["pieces"]
        def patch_meta(p, rec):
            if not rec:
                return
            for key in ("year", "medium", "surface", "artform", "description"):
                if key in rec:
                    p[key] = rec[key]
            if "size" in rec:
                p["sizeLabel"] = rec["size"]
        for i, p in enumerate(pieces):
            k = f"{cid}::{i}"
            if k in prices:
                p["price"] = prices[k]
            elif cid in prices and len(pieces) == 1:
                p["price"] = prices[cid]
            if k in status:
                p["availability"] = status[k]
            elif cid in status:
                p["availability"] = status[cid]
            rec = meta.get(k) or (meta.get(cid) if len(pieces) == 1 else None)
            patch_meta(p, rec)
        for i, im in enumerate(col.get("images") or []):
            rec = items.get(f"{cid}::img::{i}")
            if not rec:
                continue
            if "price" in rec:
                im["price"] = rec["price"]
            if rec.get("status"):
                im["status"] = rec["status"]
        rel = covers.get(cid)
        if rel:
            for im in col.get("images") or []:
                if im.get("rel") == rel:
                    col["cover"] = im.get("thumb")
                    col["coverRel"] = im.get("rel")
                    break
    return data


def write_data_js(data: dict, path: Path) -> None:
    path.write_text(
        "window.GALLERY = " + json.dumps(data, ensure_ascii=False) + ";\n",
        encoding="utf-8",
    )


def dl_row(label: str, value) -> str:
    if value is None or value == "":
        return ""
    return f"<div class=\"row\"><span>{escape(label)}</span><b>{escape(str(value))}</b></div>"


def piece_block(p: dict) -> str:
    bits = []
    title = p.get("title")
    if title:
        bits.append(f"<h2>{escape(str(title))}</h2>")
    facts = [
        dl_row("Jahr", p.get("year")),
        dl_row("Technik", p.get("medium")),
        dl_row("Träger", p.get("surface")),
        dl_row("Form", p.get("artform")),
        dl_row("Maße", de_dims(p)),
        dl_row("Preis", de_price(p.get("price")) if p.get("availability") != "Info" else None),
        dl_row("Status", de_status(p.get("availability"))),
    ]
    facts = [f for f in facts if f]
    if facts:
        bits.append('<div class="facts">' + "".join(facts) + "</div>")
    desc = (p.get("description") or "").strip()
    if desc:
        bits.append(f'<p class="desc">{escape(desc)}</p>')
    return "\n".join(bits)


def write_epub(out_dir: Path, data: dict, epub_path: Path) -> None:
    ns_items = []
    spine = []
    nav_lis = []
    chapters = []

    cover_src = out_dir / "assets" / "portrait.jpg"
    if not cover_src.exists():
        cover_src = GAL / "assets" / "portrait.jpg"
    has_cover = cover_src.exists()
    cover_page = """<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="de">
<head><title>Galerie</title><link rel="stylesheet" href="style.css"/></head>
<body class="cover">
""" + ('<img class="cover-photo" src="images/cover.jpg" alt="Künstler"/>' if has_cover else "") + """
<p class="cover-name">Galerie</p>
</body></html>
"""
    chapters.append(("cover.xhtml", cover_page))
    ns_items.append('<item id="coverpage" href="cover.xhtml" media-type="application/xhtml+xml"/>')
    spine.append('<itemref idref="coverpage"/>')
    nav_lis.append('<li><a href="cover.xhtml">Galerie</a></li>')

    img_items = []
    img_id = 0
    for col in data.get("collections") or []:
        cid = slugify(col.get("id") or col.get("title") or "werk")
        title = col.get("title") or col.get("folder") or cid
        imgs = col.get("images") or []
        pieces = col.get("pieces") or []
        meta_bits = [col.get("category") or "", f"{len(imgs)} Bilder"]
        if uses_item_meta(col):
            total = sold = 0.0
            for im in imgs:
                if im.get("status") == "Info":
                    continue
                try:
                    n = float(im.get("price"))
                except (TypeError, ValueError):
                    continue
                total += n
                if im.get("status") in ("SoldOut", "OutOfStock"):
                    sold += n
            if total:
                meta_bits.append("Summe " + (de_price(total) or ""))
            if sold:
                meta_bits.append("Verkauft " + (de_price(sold) or ""))
        parts = [
            '<?xml version="1.0" encoding="utf-8"?>',
            '<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="de">',
            f"<head><title>{escape(title)}</title><link rel=\"stylesheet\" href=\"style.css\"/></head>",
            "<body>",
            f"<h1>{escape(title)}</h1>",
            f'<p class="meta">{escape(" · ".join(x for x in meta_bits if x))}</p>',
        ]
        for p in pieces:
            parts.append(piece_block(p))
        parts.append('<div class="grid">')
        folder_name = col.get("folder") or title or "Bild"
        for i, im in enumerate(imgs):
            t = im.get("thumb")
            if not t:
                continue
            src_file = out_dir / t
            if not src_file.exists():
                continue
            img_id += 1
            iid = f"img{img_id}"
            href = t.replace("\\", "/")
            img_items.append(
                f'<item id="{iid}" href="{escape(href)}" media-type="image/jpeg"/>'
            )
            label = f"{folder_name} {i + 1}"
            cap = [escape(label)]
            st = de_status(im.get("status"))
            if st:
                cap.append(escape(st))
            if im.get("status") != "Info":
                pr = de_price(im.get("price"))
                if pr:
                    cap.append(escape(pr))
            parts.append(
                "<figure><img src=\""
                + escape(href)
                + f"\" alt=\"{escape(label)}\"/>"
                + f'<figcaption>{" · ".join(cap)}</figcaption></figure>'
            )
        parts.append("</div></body></html>")
        fname = f"c-{cid}.xhtml"
        chapters.append((fname, "\n".join(parts)))
        ns_items.append(
            f'<item id="c-{cid}" href="{fname}" media-type="application/xhtml+xml"/>'
        )
        spine.append(f'<itemref idref="c-{cid}"/>')
        nav_lis.append(f'<li><a href="{fname}">{escape(title)}</a></li>')

    nav = f"""<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="de">
<head><title>Inhalt</title></head>
<body>
<nav epub:type="toc"><h1>Inhalt</h1>
<ol>
{"".join(nav_lis)}
</ol>
</nav>
</body></html>
"""
    css = """
body { font-family: -apple-system, "Avenir Next", sans-serif; background: #111; color: #eee; margin: 1.2rem; }
body.cover { margin: 0; text-align: center; background: #000; }
.cover-photo { width: 100%; height: auto; display: block; }
.cover-name { font-family: "Avenir Next", -apple-system, sans-serif; font-size: 1.6rem; font-weight: 600; letter-spacing: .04em; margin: 1.4rem 0 2rem; color: #fff; }
h1 { font-weight: 600; font-size: 1.6rem; margin-bottom: .3rem; }
h2 { font-weight: 600; font-size: 1.15rem; margin: 1rem 0 .4rem; }
.meta { color: #aaa; font-size: .9rem; margin-bottom: 1rem; }
.facts { margin: 0 0 1rem; }
.row { display: flex; justify-content: space-between; gap: 1rem; padding: .28rem 0; border-bottom: 1px solid #333; font-size: .92rem; }
.row span { color: #999; }
.row b { font-weight: 600; text-align: right; }
.desc { color: #ccc; font-size: .95rem; line-height: 1.45; margin: 0 0 1.2rem; }
.grid { display: block; margin-top: 1rem; }
figure { margin: 0 0 1.2rem; page-break-inside: avoid; }
img { width: 100%; height: auto; }
figcaption { font-size: .8rem; color: #bbb; margin-top: .3rem; }
"""
    cover_item = '<item id="cover-img" href="images/cover.jpg" media-type="image/jpeg" properties="cover-image"/>' if has_cover else ""
    opf = f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" unique-identifier="bid" version="3.0" xml:lang="de">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
  <dc:identifier id="bid">urn:uuid:artist-site-galerie</dc:identifier>
  <dc:title>Galerie</dc:title>
  <dc:creator>Galerie</dc:creator>
  <dc:language>de</dc:language>
  <meta property="dcterms:modified">2026-09-23T00:00:00Z</meta>
  <meta name="cover" content="cover-img"/>
</metadata>
<manifest>
<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
<item id="css" href="style.css" media-type="text/css"/>
{cover_item}
{"".join(ns_items)}
{"".join(img_items)}
</manifest>
<spine>
{"".join(spine)}
</spine>
</package>
"""
    container = """<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>
"""
    if epub_path.exists():
        epub_path.unlink()
    with zipfile.ZipFile(epub_path, "w") as z:
        z.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", container)
        z.writestr("OEBPS/content.opf", opf)
        z.writestr("OEBPS/nav.xhtml", nav)
        z.writestr("OEBPS/style.css", css)
        for name, body in chapters:
            z.writestr(f"OEBPS/{name}", body)
        if has_cover:
            cover_bytes = jpeg_small(cover_src) or cover_src.read_bytes()
            z.writestr("OEBPS/images/cover.jpg", cover_bytes)
        jobs = []
        packed = set()
        for col in data.get("collections") or []:
            for im in col.get("images") or []:
                t = im.get("thumb")
                if not t or t in packed:
                    continue
                f = out_dir / t
                if f.exists():
                    packed.add(t)
                    jobs.append((t.replace(os.sep, "/"), str(f)))
        blobs: dict[str, bytes] = {}
        if jobs:
            print(f"  EPUB-Bilder auf {EPUB_MAX_SIDE} px verkleinern ({len(jobs)}) …")
            with ProcessPoolExecutor(max_workers=WORKERS) as ex:
                futs = [ex.submit(epub_one, job) for job in jobs]
                n = len(futs)
                for i, fut in enumerate(as_completed(futs), 1):
                    rel, blob = fut.result()
                    if blob:
                        blobs[rel] = blob
                    if i % 200 == 0 or i == n:
                        print(f"    {i}/{n}")
        for rel, blob in blobs.items():
            z.writestr(f"OEBPS/{rel}", blob)
        print(f"  {len(blobs)} kleine Bilder ins EPUB")


def compress_jobs(jobs: list[tuple[str, str, str]]) -> tuple[int, int, int]:
    if not jobs:
        return 0, 0, 0
    ok = err = total_bytes = 0
    with ProcessPoolExecutor(max_workers=WORKERS) as ex:
        futs = [ex.submit(compress_one, job) for job in jobs]
        n = len(futs)
        for i, fut in enumerate(as_completed(futs), 1):
            _, size, status = fut.result()
            if status == "ok":
                ok += 1
                total_bytes += size
            else:
                err += 1
            if i % 200 == 0 or i == n:
                print(f"  Bilder {i}/{n}")
    return ok, err, total_bytes


def build_jobs(data: dict, missing_only: bool) -> list[tuple[str, str, str]]:
    return collect_jobs(data, missing_only)


def write_zip() -> Path:
    zip_path = DESKTOP / "Galerie iPhone.zip"
    if zip_path.exists():
        zip_path.unlink()
    print("ZIP wird geschrieben …")
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for f in OUT.rglob("*"):
            if f.is_file():
                z.write(f, Path("Galerie iPhone") / f.relative_to(OUT))
    return zip_path


def main() -> int:
    epub_only = "--epub-only" in sys.argv
    zip_only = "--zip-only" in sys.argv
    if not (GAL / "data.js").exists():
        print("data.js fehlt. Zuerst Galerie aktualisieren.")
        return 1
    data = apply_user_overrides(load_gallery())
    OUT.mkdir(parents=True, exist_ok=True)
    has_imgs = any(OUT.rglob("*.jpg"))

    if has_imgs:
        print("Vorschaubilder bleiben, Daten (Preise, Cover, Status) werden eingebaut …")
        jobs = build_jobs(data, missing_only=True)
        if jobs:
            ok, err, added = compress_jobs(jobs)
            print(f"  {ok} Bilder ergänzt, Fehler: {err}")
    else:
        print("iPhone-Galerie wird gebaut …")
        jobs = build_jobs(data, missing_only=False)
        ok, err, added = compress_jobs(jobs)
        print(f"  {ok} Vorschaubilder, Fehler: {err}")

    write_data_js(data, OUT / "data.js")
    ov = find_overrides_file()
    baked = {"prices": {}, "status": {}, "items": {}, "covers": {}, "seller": {}, "docs": {}, "docSeq": 0}
    if ov:
        try:
            baked = json.loads(ov.read_text(encoding="utf-8"))
        except Exception:
            pass
        shutil.copy2(ov, OUT / "user-overrides.json")
        gal_ov = GAL / "user-overrides.json"
        if ov.resolve() != gal_ov.resolve():
            shutil.copy2(ov, gal_ov)
    baked["savedAt"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    (OUT / "overrides.js").write_text(
        "window.GALLERY_OVERRIDES = " + json.dumps(baked, ensure_ascii=False) + ";\n",
        encoding="utf-8",
    )
    packed = patch_html(GAL / "index.html")
    if "SZ.gal + 'overrides.js" not in packed:
        print("Warnung: overrides.js wurde nicht in index.html eingetragen.")
    (OUT / "index.html").write_text(packed, encoding="utf-8")
    docs_js = GAL / "sz-docs.js"
    if docs_js.exists():
        shutil.copy2(docs_js, OUT / "sz-docs.js")
    wert_js = GAL / "wert.js"
    if wert_js.exists():
        shutil.copy2(wert_js, OUT / "wert.js")
    archive_js = GAL / "dokumente.js"
    if archive_js.exists():
        shutil.copy2(archive_js, OUT / "dokumente.js")
    archive_dir = GAL / "dokumente"
    if archive_dir.is_dir():
        dest_docs = OUT / "dokumente"
        if dest_docs.exists():
            shutil.rmtree(dest_docs)
        shutil.copytree(archive_dir, dest_docs)
    guide = GAL / "anleitung.html"
    if guide.exists():
        shutil.copy2(guide, OUT / "anleitung.html")
    img_bytes = sum(f.stat().st_size for f in OUT.rglob("*.jpg") if f.is_file())
    img_n = sum(1 for f in OUT.rglob("*.jpg") if f.is_file())
    write_readme(OUT / "So kommt die Galerie aufs iPhone.txt", img_bytes / 1e6, img_n)

    epub_path = None
    if not zip_only:
        epub_path = DESKTOP / "Galerie.epub"
        print("Buch für Apple Bücher wird geschrieben …")
        try:
            write_epub(OUT, data, epub_path)
        except Exception as e:
            print("EPUB nicht erzeugt:", e)
            epub_path = None

    zip_path = None
    if not epub_only:
        zip_path = write_zip()

    print()
    print(f"Fertig. iPhone-Galerie: {img_n} Bilder, {img_bytes/1e6:.1f} MB (1260 px)")
    print(f"Ordner: {OUT}")
    if zip_path and zip_path.exists():
        print(f"ZIP:    {zip_path} ({zip_path.stat().st_size/1e6:.1f} MB)")
    if epub_path and epub_path.exists():
        print(f"Buch:   {epub_path} ({epub_path.stat().st_size/1e6:.1f} MB, 420 px)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

