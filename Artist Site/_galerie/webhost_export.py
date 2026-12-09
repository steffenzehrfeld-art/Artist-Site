#!/usr/bin/env python3
"""Öffentliche Galerie als ZIP für einen Webhoster.

Die ZIP-Datei landet auf dem Schreibtisch.
Der Name folgt den Angaben aus der Einrichtung.
Originale, Rechnungen, Zertifikate und Käuferdaten bleiben draußen.
Das Impressum zeigt nur die eingetragenen Angaben.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
GAL = HERE
DESKTOP = Path.home() / "Desktop"
STAGE = Path("/tmp/artist-webhost")
PREVIEW = Path("/tmp/artist-webhost-preview")
COPY_DIRS = ("thumbs", "katalog-pages", "archive-images", "assets")
CONTACT = ("name", "street", "zip", "city", "phone", "email", "website")
STATS_OPEN = '<div class="stats">'
DOCS_WRITE = "  <script>document.write('<script src=\"' + SZ.gal + 'sz-docs.js\"><\\/script>');</script>\n"
DOCS_FALLBACK = """  <script>
    if (!window.SZDocs) {
      var szDocsTag = document.createElement("script");
      szDocsTag.src = (window.SZ && SZ.gal != null ? SZ.gal : "") + "sz-docs.js";
      szDocsTag.async = false;
      document.head.appendChild(szDocsTag);
    }
  </script>
"""
ARCHIVE_WRITE = "  <script>document.write('<script src=\"' + SZ.gal + 'dokumente.js?v=' + Date.now() + '\"><\\/script>');</script>\n"
EMPTY = {
    "setupDone": False,
    "instance": "",
    "name": "",
    "street": "",
    "zip": "",
    "city": "",
    "phone": "",
    "email": "",
    "website": "",
    "job": "",
    "country": "",
    "bio": "",
    "radioName": "",
    "radioUrl": "",
    "radioApi": "",
    "vat": "none",
}


def clean(value) -> str:
    return str(value or "").strip()


def load_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def load_gallery() -> dict:
    raw = (GAL / "data.js").read_text(encoding="utf-8")
    return json.loads(raw.split("=", 1)[1].strip().rstrip(";"))


def load_overrides() -> dict:
    return load_json(GAL / "user-overrides.json")


def load_profile() -> dict:
    """Angaben aus artist.json, darüber nicht leere Kontaktfelder aus dem Billing."""
    profile = dict(EMPTY)
    file_data = load_json(GAL / "artist.json")
    for key in EMPTY:
        if key in file_data and file_data[key] not in (None, ""):
            profile[key] = file_data[key]
    if file_data.get("setupDone"):
        profile["setupDone"] = True
    seller = load_overrides().get("seller")
    if isinstance(seller, dict):
        for key in CONTACT:
            value = clean(seller.get(key))
            if value:
                profile[key] = value
    return profile


def public_artist(profile: dict) -> dict:
    out = dict(profile)
    out["radioName"] = ""
    out["radioUrl"] = ""
    out["radioApi"] = ""
    return out


def public_overrides(raw: dict, profile: dict) -> dict:
    out = {}
    for key in ("prices", "status", "items", "covers", "meta"):
        val = raw.get(key)
        if isinstance(val, dict):
            out[key] = val
    seller = {}
    for key in CONTACT:
        value = clean(profile.get(key))
        if value:
            seller[key] = value
    if seller:
        out["seller"] = seller
    out["savedAt"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return out


def clip(text: str, limit: int = 220) -> str:
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(s) <= limit:
        return s
    cut = s[:limit].rsplit(" ", 1)[0]
    return cut + "…"


def esc(text: str) -> str:
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def phone_href(raw: str) -> str:
    compact = re.sub(r"[^\d+]", "", clean(raw))
    if not compact:
        return ""
    if compact.startswith("00"):
        compact = "+" + compact[2:]
    return "tel:" + compact


def web_href(raw: str) -> str:
    s = clean(raw)
    if not s:
        return ""
    if not re.match(r"https?://", s, re.I):
        s = "https://" + s
    return s


def public_title(profile: dict) -> str:
    name = clean(profile.get("name"))
    job = clean(profile.get("job"))
    if name and job:
        return name + " – " + job
    if name:
        return name + " – Galerie"
    if job:
        return job
    return "Galerie"


def public_desc(profile: dict) -> str:
    bio = clip(profile.get("bio") or "", 220)
    if bio:
        return bio
    name = clean(profile.get("name"))
    job = clean(profile.get("job"))
    if name and job:
        text = name + ": " + job + "."
    elif name:
        text = "Galerie von " + name + "."
    elif job:
        text = job + "."
    else:
        text = "Galerie."
    place = " ".join(x for x in (clean(profile.get("zip")), clean(profile.get("city"))) if x)
    if place and name:
        text += " " + place + "."
    return text


def ascii_folder(name: str) -> str:
    raw = clean(name)
    if not raw:
        return "Galerie Web"
    trans = str.maketrans({
        "ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss",
        "Ä": "Ae", "Ö": "Oe", "Ü": "Ue",
    })
    s = unicodedata.normalize("NFKD", raw.translate(trans))
    s = "".join(ch for ch in s if ord(ch) < 128)
    s = re.sub(r"[^A-Za-z0-9 ._-]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip(" .-_")
    if not s:
        return "Galerie Web"
    return s + " Galerie Web"


def num_price(value):
    if value is None or value is False or value == "":
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        if value != value:
            return None
        return float(value)
    s = str(value).strip().replace("€", "").replace(" ", "")
    if not s or s == "—":
        return None
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".")
    elif "," in s:
        s = s.replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", s):
        s = s.replace(".", "")
    try:
        return float(s)
    except ValueError:
        return None


def price_out(value: float):
    if value == int(value):
        return int(value)
    return round(value, 2)


def item_ids(raw: dict) -> set[str]:
    found = set()
    for bucket in (raw.get("prices"), raw.get("status"), raw.get("items")):
        if not isinstance(bucket, dict):
            continue
        for key in bucket:
            mark = str(key).find("::img::")
            if mark > 0:
                found.add(str(key)[:mark])
    return found


def cover_thumb(col: dict, covers: dict) -> str:
    images = col.get("images") or []
    rel = covers.get(col.get("id")) if isinstance(covers, dict) else None
    if rel:
        for im in images:
            if im.get("rel") == rel and im.get("thumb"):
                return im["thumb"]
    if col.get("cover"):
        return str(col["cover"])
    if images and images[0].get("thumb"):
        return images[0]["thumb"]
    return ""


def col_status(col: dict, status_map: dict) -> str:
    cid = col.get("id")
    if cid in status_map and status_map[cid]:
        return str(status_map[cid])
    key = str(cid) + "::0"
    if key in status_map and status_map[key]:
        return str(status_map[key])
    pieces = col.get("pieces") or []
    if pieces and pieces[0].get("availability"):
        return str(pieces[0]["availability"])
    return "InStock"


def col_price(col: dict, prices: dict):
    cid = col.get("id")
    if cid in prices:
        return num_price(prices[cid])
    key = str(cid) + "::0"
    if key in prices:
        return num_price(prices[key])
    pieces = col.get("pieces") or []
    if len(pieces) == 1:
        return num_price(pieces[0].get("price"))
    return None


def imprint_inner(profile: dict) -> str:
    lines = []

    def add(html: str) -> None:
        if html:
            lines.append("      <p>" + html + "</p>")

    name = clean(profile.get("name"))
    if name:
        add(esc(name))
    street = clean(profile.get("street"))
    if street:
        add(esc(street))
    place = " ".join(x for x in (clean(profile.get("zip")), clean(profile.get("city"))) if x)
    if place:
        add(esc(place))
    phone = clean(profile.get("phone"))
    if phone:
        href = phone_href(phone)
        shown = esc(phone)
        add("Telefon: " + (f'<a href="{esc(href)}">{shown}</a>' if href else shown))
    email = clean(profile.get("email"))
    if email:
        add(f'E-Mail: <a href="mailto:{esc(email)}">{esc(email)}</a>')
    website = clean(profile.get("website"))
    if website:
        href = web_href(website)
        label = re.sub(r"^https?://", "", website)
        add(f'Website: <a href="{esc(href)}" rel="noopener">{esc(label)}</a>')
    who = ": " + esc(name) + "." if name else "."
    add("Verantwortlich für den Inhalt nach § 18 Abs. 2 MStV" + who)
    if email:
        lines.append(
            f'      <div class="cmd-actions"><a class="ghost-btn" href="mailto:{esc(email)}">E-Mail schreiben</a></div>'
        )
    return "\n".join(lines)


def json_ld(data: dict, baked: dict, profile: dict, title: str, desc: str) -> str:
    name = clean(profile.get("name"))
    job = clean(profile.get("job"))
    email = clean(profile.get("email"))
    phone = clean(profile.get("phone"))
    website = web_href(profile.get("website") or "")
    street = clean(profile.get("street"))
    zip_code = clean(profile.get("zip"))
    city = clean(profile.get("city"))
    country = clean(profile.get("country"))
    graph = []
    if name:
        person = {
            "@type": ["Person", "VisualArtist"],
            "@id": "#artist",
            "name": name,
        }
        if job:
            person["jobTitle"] = job
        if email:
            person["email"] = email
        if phone:
            person["telephone"] = phone
        address = {"@type": "PostalAddress"}
        if street:
            address["streetAddress"] = street
        if zip_code:
            address["postalCode"] = zip_code
        if city:
            address["addressLocality"] = city
        if country:
            address["addressCountry"] = country
        if len(address) > 1:
            person["address"] = address
        if website.startswith("http"):
            person["sameAs"] = [website]
        graph.append(person)
    site = {
        "@type": "WebSite",
        "name": title,
        "description": desc,
        "inLanguage": "de",
    }
    if name:
        site["publisher"] = {"@id": "#artist"}
    graph.append(site)
    covers = baked.get("covers") or {}
    works = []
    for col in data.get("collections") or []:
        work_title = clean(col.get("title"))
        if not work_title:
            continue
        pieces = col.get("pieces") or []
        piece = pieces[0] if pieces else {}
        node = {"@type": "VisualArtwork", "name": work_title}
        if name:
            node["creator"] = {"@id": "#artist"}
        medium = piece.get("medium") or ""
        artform = piece.get("artform") or ""
        year = piece.get("year")
        work_desc = clip(piece.get("description") or "")
        image = cover_thumb(col, covers)
        if medium:
            node["artMedium"] = medium
        if artform:
            node["artform"] = artform
        if year not in (None, ""):
            node["dateCreated"] = str(year)
        if work_desc:
            node["description"] = work_desc
        if image:
            node["image"] = image
        works.append(node)
    graph.append({
        "@type": "ItemList",
        "name": ("Werke von " + name) if name else "Werke",
        "numberOfItems": len(works),
        "itemListElement": [
            {"@type": "ListItem", "position": i + 1, "item": work}
            for i, work in enumerate(works)
        ],
    })
    raw = json.dumps({"@context": "https://schema.org", "@graph": graph}, ensure_ascii=False)
    raw = raw.replace("<", "\\u003c")
    return '<script type="application/ld+json">\n' + raw + "\n  </script>"


def noscript_block(data: dict, profile: dict, title: str) -> str:
    parts = [p.strip() for p in re.split(r"\n\s*\n", clean(profile.get("bio"))) if p.strip()]
    bios = "\n".join(f"    <p>{esc(p)}</p>" for p in parts)
    contact = imprint_inner(profile).replace("      ", "    ")
    titles = []
    for col in data.get("collections") or []:
        work_title = clean(col.get("title"))
        if work_title:
            titles.append(f"      <li>{esc(work_title)}</li>")
    portrait = ""
    if (GAL / "assets" / "portrait.jpg").exists():
        alt = clean(profile.get("name")) or "Porträt"
        portrait = f'\n    <img src="assets/portrait.jpg" alt="{esc(alt)}">'
    works = ""
    if titles:
        works = "\n    <h2>Werke</h2>\n    <ul>\n" + "\n".join(titles) + "\n    </ul>"
    return (
        "<noscript>\n  <article>\n    <h1>"
        + esc(title)
        + "</h1>\n"
        + bios
        + ("\n" if bios else "")
        + "    <h2>Impressum</h2>\n    <p>Angaben gemäß § 5 DDG</p>\n"
        + contact
        + portrait
        + works
        + "\n  </article>\n</noscript>\n"
    )


def strip_stats(html: str) -> str:
    start = html.find(STATS_OPEN)
    if start < 0:
        raise SystemExit("Statistik-Zeile in der Seite nicht gefunden.")
    i = start
    depth = 0
    while i < len(html):
        if html.startswith("<div", i):
            depth += 1
            i += 4
            continue
        if html.startswith("</div>", i):
            depth -= 1
            i += 6
            if depth == 0:
                return html[:start] + html[i:]
            continue
        i += 1
    raise SystemExit("Statistik-Zeile ist nicht geschlossen.")


def strip_donate(html: str) -> str:
    start = html.find('<div class="top-ctrl donate-ctrl">')
    if start < 0:
        raise SystemExit("Spende-Knopf nicht gefunden.")
    i = start
    depth = 0
    while i < len(html):
        if html.startswith("<div", i):
            depth += 1
            i += 4
            continue
        if html.startswith("</div>", i):
            depth -= 1
            i += 6
            if depth == 0:
                return html[:start] + html[i:]
            continue
        i += 1
    raise SystemExit("Spende-Knopf ist nicht geschlossen.")


def patch_visible(html: str, profile: dict) -> str:
    name = clean(profile.get("name")) or "Galerie"
    job = clean(profile.get("job"))
    country = clean(profile.get("country"))
    roles = " · ".join(x for x in (job, country) if x)
    bio = clean(profile.get("bio"))
    bits = []
    if clean(profile.get("name")):
        bits.append(clean(profile.get("name")))
        if clean(profile.get("city")):
            bits.append(clean(profile.get("city")))
        site = clean(profile.get("website"))
        if site:
            bits.append(re.sub(r"^https?://", "", site))
    swaps = [
        ('<em id="brand-name">Offline-Galerie</em>', '<em id="brand-name">' + esc(name) + "</em>"),
        (
            '<span data-i18n="brand.offline">Offline-Galerie</span>',
            "<span>" + esc(job or "Galerie") + "</span>",
        ),
        (
            '<h1 id="artist-heading">Offline-Galerie</h1>',
            '<h1 id="artist-heading">' + esc(name) + "</h1>",
        ),
        (
            '<p class="roles" id="roles">Maler · Zeichner · Digitaler Künstler</p>',
            '<p class="roles" id="roles">' + esc(roles) + "</p>",
        ),
        ('<p class="bio" id="bio"></p>', '<p class="bio" id="bio">' + esc(bio) + "</p>"),
        (
            '<p class="born-line" id="born-line"></p>',
            '<p class="born-line" id="born-line">' + esc(" · ".join(bits)) + "</p>",
        ),
        ("<div id=\"imprint-body\"></div>", "<div id=\"imprint-body\">\n" + imprint_inner(profile) + "\n    </div>"),
    ]
    for old, new in swaps:
        if old not in html:
            raise SystemExit("Stelle in der Seite nicht gefunden: " + old[:80])
        html = html.replace(old, new, 1)
    return html


def web_prices_ask() -> bool:
    """True: Besucher brauchen das Passwort. False: Preise sind online sichtbar."""
    raw = load_overrides()
    prefs = raw.get("prefs") if isinstance(raw, dict) else None
    if isinstance(prefs, dict) and str(prefs.get("webPrices") or "").strip() == "open":
        return False
    return True


def patch_html(src: Path, data: dict, baked: dict, profile: dict, price_ask: bool) -> str:
    html = src.read_text(encoding="utf-8")
    if html.count("window.SZ_PUBLIC = false;") != 1:
        raise SystemExit("SZ_PUBLIC-Schalter nicht eindeutig.")
    if html.count("window.SZ_PRICE_ASK = true;") != 1:
        raise SystemExit("SZ_PRICE_ASK-Schalter nicht eindeutig.")
    title = public_title(profile)
    desc = public_desc(profile)
    html = html.replace("window.SZ_PUBLIC = false;", "window.SZ_PUBLIC = true;", 1)
    if not price_ask:
        html = html.replace("window.SZ_PRICE_ASK = true;", "window.SZ_PRICE_ASK = false;", 1)
    public_class = "is-public is-price-ask" if price_ask else "is-public"
    html = html.replace(
        '<html lang="de" data-theme="night">',
        '<html lang="de" data-theme="night" class="' + public_class + '">',
        1,
    )
    html = re.sub(
        r"window\.SZ = \(function \(\) \{.*?\}\)\(\);",
        'window.SZ = { root: "", gal: "" };',
        html,
        count=1,
        flags=re.S,
    )
    html = html.replace("<title>Offline-Galerie</title>", "<title>" + esc(title) + "</title>", 1)
    author = clean(profile.get("name"))
    seo = (
        '\n  <meta name="description" content="' + esc(desc) + '">'
        + ('\n  <meta name="author" content="' + esc(author) + '">' if author else "")
        + '\n  <meta name="robots" content="index, follow, max-image-preview:large">'
        + '\n  <meta property="og:title" content="' + esc(title) + '">'
        + '\n  <meta property="og:description" content="' + esc(desc) + '">'
        + '\n  <meta property="og:type" content="website">'
        + '\n  <meta property="og:locale" content="de_DE">'
    )
    portrait = (GAL / "assets" / "portrait.jpg").exists()
    if portrait:
        seo += (
            '\n  <meta property="og:image" content="assets/portrait.jpg">'
            '\n  <meta name="twitter:card" content="summary_large_image">'
            '\n  <meta name="twitter:image" content="assets/portrait.jpg">'
        )
    else:
        seo += '\n  <meta name="twitter:card" content="summary">'
    seo += (
        '\n  <meta name="twitter:title" content="' + esc(title) + '">'
        '\n  <meta name="twitter:description" content="' + esc(desc) + '">'
        "\n  " + json_ld(data, baked, profile, title, desc)
    )
    html = html.replace("</title>", "</title>\n" + seo, 1)
    if portrait:
        html = html.replace(
            '<link rel="icon" id="favicon" href="">',
            '<link rel="icon" id="favicon" href="assets/portrait.jpg">',
            1,
        )
    html = patch_visible(html, profile)
    html = strip_stats(html)
    html = strip_donate(html)
    if DOCS_WRITE not in html or DOCS_FALLBACK not in html or ARCHIVE_WRITE not in html:
        raise SystemExit("Private Skripte lassen sich nicht aus der öffentlichen Seite entfernen.")
    html = html.replace(DOCS_WRITE, "", 1)
    html = html.replace(DOCS_FALLBACK, "", 1)
    html = html.replace(ARCHIVE_WRITE, "", 1)
    marker = "SZ.gal + 'data.js?v="
    if "SZ.gal + 'overrides.js" not in html:
        if marker not in html:
            raise SystemExit("data.js-Einbindung nicht gefunden.")
        html = html.replace(
            marker,
            "SZ.gal + 'overrides.js?v=' + Date.now() + '\"><\\/script>');</script>\n"
            "  <script>document.write('<script src=\"' + SZ.gal + 'data.js?v=",
            1,
        )
    html = html.replace(
        "im.src = orig(file.rel);",
        "im.src = file.thumb ? thumb(file.thumb) : orig(file.rel);",
        1,
    )
    html = html.replace(
        'const fallback = cov && cov.rel ? orig(cov.rel) : "";',
        'const fallback = cov && cov.thumb ? thumb(cov.thumb) : "";',
        1,
    )
    html = html.replace("Original anzeigen", "Groß anzeigen")
    if "<body>" not in html:
        raise SystemExit("body fehlt.")
    html = html.replace("<body>", "<body>\n" + noscript_block(data, profile, title), 1)
    check_html(html, profile, price_ask)
    return html


def check_html(html: str, profile: dict, price_ask: bool) -> None:
    need = [
        "window.SZ_PUBLIC = true",
        'if (window.SZ_PUBLIC || location.protocol !== "file:") return;',
        'class="is-public',
        'window.SZ = { root: "", gal: "" }',
        'meta name="robots" content="index, follow, max-image-preview:large"',
        'type="application/ld+json"',
        "SZ.gal + 'overrides.js",
        "SZ.gal + 'artist.js",
        "file.thumb ? thumb(file.thumb)",
        "cov.thumb ? thumb(cov.thumb)",
        'id="imprint-open"',
        'id="imprint-body"',
        'id="price-gate"',
        "Passwort anfordern",
        "html.is-public .vault-wrap",
        "html.is-public.is-price-ask #price-gate",
        "Angaben gemäß § 5 DDG",
        "Verantwortlich für den Inhalt nach § 18 Abs. 2 MStV",
        "<noscript>",
        "Groß anzeigen",
    ]
    email = clean(profile.get("email"))
    phone = clean(profile.get("phone"))
    name = clean(profile.get("name"))
    if email:
        need.append("mailto:" + email)
    if phone:
        need.append(phone)
    if name:
        need.append(name)
    for bit in need:
        if bit not in html:
            raise SystemExit("Öffentliche Seite unvollständig: " + bit)
    if price_ask:
        if 'class="is-public is-price-ask"' not in html or "window.SZ_PRICE_ASK = true" not in html:
            raise SystemExit("Die öffentliche Seite verlangt kein Passwort.")
        if "window.SZ_PRICE_ASK = false" in html:
            raise SystemExit("Der Preisschutz ist aus, obwohl ein Passwort verlangt wird.")
    else:
        if 'class="is-public is-price-ask"' in html or "window.SZ_PRICE_ASK = true" in html:
            raise SystemExit("Die Preise sollen sichtbar sein, der Schutz ist noch an.")
        if "window.SZ_PRICE_ASK = false" not in html:
            raise SystemExit("Schalter für sichtbare Preise fehlt.")
    banned = [
        'class="stats"',
        '"@type": "Offer"',
        "SZ.gal + 'sz-docs.js",
        "SZ.gal + 'dokumente.js",
        "szDocsTag",
        "window.SZ_PUBLIC = false",
        "Waldesruh",
        "Bahrenborstel",
        "+491798261170",
        "0179 8261170",
        "paypal.com",
        "Maler · Zeichner · Digitaler Künstler",
        "Original anzeigen",
    ]
    for bit in banned:
        if bit in html:
            raise SystemExit("Öffentliche Seite enthält noch: " + bit)


def write_robots(path: Path) -> None:
    path.write_text("User-agent: *\nAllow: /\n\nSitemap: /sitemap.xml\n", encoding="utf-8")


def write_sitemap(path: Path) -> None:
    today = datetime.now().strftime("%Y-%m-%d")
    path.write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url>
    <loc>/</loc>
    <lastmod>"""
        + today
        + """</lastmod>
  </url>
</urlset>
""",
        encoding="utf-8",
    )


def write_readme(path: Path, price_ask: bool) -> None:
    if price_ask:
        prices = """Preise sind ausgeblendet. Sie erscheinen erst, wenn oben in der Leiste das
Passwort eingegeben wird. Es wird aus einem Algorithmus der Angaben erzeugt.
Das Passwort kann per E-Mail angefordert werden. Die Adresse steht auf der
Seite und im Impressum. Sie kommt aus der Einrichtung oder aus der späteren
Änderung der Angaben. Wer anfragt, nimmt so den ersten Kontakt auf.
"""
    else:
        prices = """Die Preise sind auf dieser Seite sichtbar. Ein Passwort ist nicht nötig.
"""
    path.write_text(
        """Galerie fürs Webhosting

Diesen Ordner entpacken.
Den Inhalt so hochladen, dass index.html im Hauptverzeichnis der Website liegt.
Neben index.html müssen liegen: data.js, artist.js, overrides.js, robots.txt
und sitemap.xml. Bildordner liegen daneben, sobald Werke vorhanden sind.

Die Seite ist nur zum Ansehen. Texte und Status lassen sich nicht ändern.
"""
        + prices
        + """Sichtbar sind die Werke, die Vorschaubilder, die Werktexte, Verfügbar oder
Verkauft und das Impressum. Statistik, Radio, Hilfe, Rechnungen, Zertifikate
und Käuferdaten sind nicht enthalten.
Das Impressum zeigt die Angaben aus der Einrichtung.

Die Bilder sind Vorschaubilder, nicht die Originale.

Suchmaschinen erhalten Titel, Beschreibung und strukturierte Werkdaten.
Eine feste Webadresse ist nicht eingetragen, weil die Domain noch offen ist.
Sobald die Adresse feststeht, kann sitemap.xml die volle Adresse nennen.
""",
        encoding="utf-8",
    )


def scrub_dsstore(root: Path) -> None:
    for item in root.rglob(".DS_Store"):
        try:
            item.unlink()
        except OSError:
            pass


def copy_previews(out: Path) -> None:
    for name in COPY_DIRS:
        src = GAL / name
        if not src.is_dir():
            print(f"  übersprungen, Ordner fehlt: {name}", flush=True)
            continue
        print(f"  kopiere {name} …", flush=True)
        subprocess.check_call(["ditto", "--norsrc", str(src), str(out / name)])
    note = out / "assets" / "HIER portrait.jpg ablegen.txt"
    if note.exists():
        note.unlink()


def dir_bytes(path: Path) -> int:
    if not path.is_dir():
        return 0
    total = 0
    for item in path.rglob("*"):
        if item.is_file():
            try:
                total += item.stat().st_size
            except OSError:
                pass
    return total


def assert_clean(out: Path, baked_text: str) -> None:
    for name in (
        "sz-docs.js",
        "dokumente.js",
        "user-overrides.json",
        "serve.py",
        "build.py",
        "anleitung.html",
        "webhost_export.py",
    ):
        if (out / name).exists():
            raise SystemExit("Datei darf nicht in die öffentliche Kopie: " + name)
    if (out / "dokumente").exists() or (out / "dokumente-sicher").exists():
        raise SystemExit("Dokumentenarchiv darf nicht in die öffentliche Kopie.")
    for secret in ("buyerName", "buyerAddress", '"docs"', "docSeq"):
        if secret in baked_text:
            raise SystemExit("overrides.js enthält private Dokumentdaten.")
    data_text = (out / "data.js").read_text(encoding="utf-8")
    if "buyerName" in data_text or "buyerAddress" in data_text:
        raise SystemExit("data.js enthält Käuferfelder.")
    artist_text = (out / "artist.js").read_text(encoding="utf-8")
    if "radioUrl" in artist_text and '"radioUrl": ""' not in artist_text:
        raise SystemExit("artist.js enthält noch eine Radio-Adresse.")


def build_tree(out: Path, html: str, baked: dict, profile: dict, with_images: bool, price_ask: bool) -> None:
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    if with_images:
        copy_previews(out)
        scrub_dsstore(out)
    elif (GAL / "assets" / "portrait.jpg").exists():
        assets = out / "assets"
        assets.mkdir()
        shutil.copy2(GAL / "assets" / "portrait.jpg", assets / "portrait.jpg")
    shutil.copy2(GAL / "data.js", out / "data.js")
    artist = "window.ARTIST_FILE = " + json.dumps(public_artist(profile), ensure_ascii=False, indent=2) + ";\n"
    (out / "artist.js").write_text(artist, encoding="utf-8")
    baked_text = "window.GALLERY_OVERRIDES = " + json.dumps(baked, ensure_ascii=False) + ";\n"
    (out / "overrides.js").write_text(baked_text, encoding="utf-8")
    (out / "index.html").write_text(html, encoding="utf-8")
    write_robots(out / "robots.txt")
    write_sitemap(out / "sitemap.xml")
    write_readme(out / "Lesen-Upload.txt", price_ask)
    assert_clean(out, baked_text)


def write_zip(out: Path, zip_name: str) -> Path:
    zip_path = DESKTOP / zip_name
    if zip_path.exists():
        zip_path.unlink()
    print("ZIP wird geschrieben …", flush=True)
    subprocess.check_call(
        ["ditto", "-c", "-k", "--norsrc", "--keepParent", str(out), str(zip_path)]
    )
    return zip_path


def main() -> int:
    patch_only = "--patch-only" in sys.argv
    if not (GAL / "data.js").exists():
        print("data.js fehlt. Zuerst Galerie aktualisieren.")
        return 1
    profile = load_profile()
    folder = ascii_folder(clean(profile.get("name")))
    zip_name = folder + ".zip"
    data = load_gallery()
    baked = public_overrides(load_overrides(), profile)
    price_ask = web_prices_ask()
    print("Seite wird fürs Hosting vorbereitet …", flush=True)
    html = patch_html(GAL / "index.html", data, baked, profile, price_ask)
    if patch_only:
        build_tree(PREVIEW / folder, html, baked, profile, False, price_ask)
        print(f"Prüfung ohne Bilder: {PREVIEW / folder}")
        return 0
    need = 80_000_000
    for name in COPY_DIRS:
        need += dir_bytes(GAL / name)
    need = int(need * 1.3) + 20_000_000
    free_tmp = shutil.disk_usage("/tmp").free
    free_desk = shutil.disk_usage(str(DESKTOP)).free
    if free_tmp < need or free_desk < need:
        print("Zu wenig freier Speicher für die Kopie und das ZIP.")
        return 1
    if STAGE.exists():
        shutil.rmtree(STAGE)
    out = STAGE / folder
    build_tree(out, html, baked, profile, True, price_ask)
    zip_path = write_zip(out, zip_name)
    n_jpg = sum(1 for f in out.rglob("*.jpg") if f.is_file())
    print()
    print(f"Fertig. {n_jpg} Vorschaubilder.")
    print(f"Ordner: {out}")
    print(f"ZIP: {zip_path}")
    print(f"({zip_path.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
