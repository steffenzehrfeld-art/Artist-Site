/* Offline: QR-Code, filigranes Zertifikat, Rechnung. */
(function (root) {
  "use strict";

  function esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, function (ch) {
      return ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch];
    });
  }

  function hash32(s) {
    var h = 2166136261;
    for (var i = 0; i < s.length; i++) {
      h ^= s.charCodeAt(i);
      h = Math.imul(h, 16777619);
    }
    return h >>> 0;
  }

  function rng(seed) {
    var a = seed >>> 0;
    return function () {
      a = (a + 0x6D2B79F5) >>> 0;
      var t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  /* —— QR Code (Byte, ECC M, Version 1–10) —— */
  var EXP = new Uint8Array(512);
  var LOG = new Uint8Array(256);
  (function initGF() {
    var x = 1, i;
    for (i = 0; i < 255; i++) {
      EXP[i] = x;
      LOG[x] = i;
      x <<= 1;
      if (x & 256) x ^= 0x11d;
    }
    for (i = 255; i < 512; i++) EXP[i] = EXP[i - 255];
  })();
  function gmul(a, b) {
    if (!a || !b) return 0;
    return EXP[LOG[a] + LOG[b]];
  }

  /* ECC-M: [ecPerBlock, g1, d1, g2, d2] */
  var EC_M = {
    1: [10, 1, 16, 0, 0],
    2: [16, 1, 28, 0, 0],
    3: [26, 1, 44, 0, 0],
    4: [18, 2, 32, 0, 0],
    5: [24, 2, 43, 0, 0],
    6: [16, 4, 27, 0, 0],
    7: [18, 4, 31, 0, 0],
    8: [22, 2, 38, 2, 39],
    9: [22, 3, 36, 2, 37],
    10: [26, 4, 43, 1, 44]
  };
  var ALIGN = {
    2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34],
    7: [6, 22, 38], 8: [6, 24, 42], 9: [6, 26, 46], 10: [6, 28, 50]
  };

  function rsGen(n) {
    var poly = [1], i, j, next;
    for (i = 0; i < n; i++) {
      next = new Array(poly.length + 1).fill(0);
      for (j = 0; j < poly.length; j++) {
        next[j] ^= gmul(poly[j], EXP[i]);
        next[j + 1] ^= poly[j];
      }
      poly = next;
    }
    return poly;
  }

  function rsEcc(data, nsym) {
    var gen = rsGen(nsym);
    var res = new Array(nsym).fill(0);
    var i, j, factor;
    for (i = 0; i < data.length; i++) {
      factor = data[i] ^ res[0];
      res.shift();
      res.push(0);
      if (!factor) continue;
      for (j = 0; j < nsym; j++) res[j] ^= gmul(gen[j + 1], factor);
    }
    return res;
  }

  function bytesOf(text) {
    return Array.from(new TextEncoder().encode(String(text)));
  }

  function bitBuf() {
    var bits = [];
    return {
      push: function (val, n) {
        for (var i = n - 1; i >= 0; i--) bits.push((val >>> i) & 1);
      },
      toBytes: function () {
        while (bits.length % 8) bits.push(0);
        var out = [];
        for (var i = 0; i < bits.length; i += 8) {
          var b = 0, j;
          for (j = 0; j < 8; j++) b = (b << 1) | bits[i + j];
          out.push(b);
        }
        return out;
      },
      len: function () { return bits.length; }
    };
  }

  function encodeData(text, ver) {
    var data = bytesOf(text);
    var spec = EC_M[ver];
    var cap = spec[1] * spec[2] + spec[3] * spec[4];
    var buf = bitBuf();
    buf.push(0b0100, 4);
    buf.push(data.length, ver >= 10 ? 16 : 8);
    for (var i = 0; i < data.length; i++) buf.push(data[i], 8);
    var need = cap * 8;
    var rest = need - buf.len();
    buf.push(0, Math.min(4, Math.max(0, rest)));
    var bytes = buf.toBytes();
    var pad = 0;
    while (bytes.length < cap) {
      bytes.push(pad % 2 ? 0x11 : 0xec);
      pad += 1;
    }
    return bytes.slice(0, cap);
  }

  function interleave(data, ver) {
    var spec = EC_M[ver];
    var nEc = spec[0], g1 = spec[1], d1 = spec[2], g2 = spec[3], d2 = spec[4];
    var blocks = [], i, off = 0, dlen, ecc;
    for (i = 0; i < g1; i++) {
      dlen = d1;
      ecc = rsEcc(data.slice(off, off + dlen), nEc);
      blocks.push({ d: data.slice(off, off + dlen), e: ecc });
      off += dlen;
    }
    for (i = 0; i < g2; i++) {
      dlen = d2;
      ecc = rsEcc(data.slice(off, off + dlen), nEc);
      blocks.push({ d: data.slice(off, off + dlen), e: ecc });
      off += dlen;
    }
    var out = [], maxD = Math.max(d1, d2 || 0), b;
    for (i = 0; i < maxD; i++) {
      for (b = 0; b < blocks.length; b++) if (i < blocks[b].d.length) out.push(blocks[b].d[i]);
    }
    for (i = 0; i < nEc; i++) {
      for (b = 0; b < blocks.length; b++) out.push(blocks[b].e[i]);
    }
    return out;
  }

  function sizeOf(ver) { return 17 + 4 * ver; }

  function isReserved(fun, r, c) { return fun[r][c] !== 0; }

  function placeFinder(mod, fun, r, c) {
    var i, j, d, rr, cc;
    for (i = -1; i <= 7; i++) {
      for (j = -1; j <= 7; j++) {
        rr = r + i; cc = c + j;
        if (rr < 0 || cc < 0 || rr >= mod.length || cc >= mod.length) continue;
        d = Math.max(Math.abs(i - 3), Math.abs(j - 3));
        mod[rr][cc] = (i >= 0 && i <= 6 && j >= 0 && j <= 6 && (d === 3 || d <= 1)) ? 1 : 0;
        fun[rr][cc] = 1;
      }
    }
  }

  function placeAlign(mod, fun, r, c) {
    var i, j, d;
    for (i = -2; i <= 2; i++) {
      for (j = -2; j <= 2; j++) {
        d = Math.max(Math.abs(i), Math.abs(j));
        if (fun[r + i][c + j]) continue;
        mod[r + i][c + j] = d === 2 || d === 0 ? 1 : 0;
        fun[r + i][c + j] = 1;
      }
    }
  }

  function formatBits(mask) {
    var data = (0 << 3) | mask;
    var d = data << 10;
    var gen = 0x537;
    var i;
    for (i = 14; i >= 10; i--) if ((d >>> i) & 1) d ^= gen << (i - 10);
    return ((data << 10) | d) ^ 0x5412;
  }

  function versionBits(ver) {
    var d = ver << 12;
    var gen = 0x1f25;
    var i;
    for (i = 17; i >= 12; i--) if ((d >>> i) & 1) d ^= gen << (i - 12);
    return (ver << 12) | d;
  }

  function placeFormat(mod, fun, mask) {
    var bits = formatBits(mask);
    var n = mod.length, i, bit, r, c;
    for (i = 0; i < 15; i++) {
      bit = (bits >>> (14 - i)) & 1;
      if (i < 6) { r = i; c = 8; }
      else if (i < 8) { r = i + 1; c = 8; }
      else { r = 8; c = 14 - i; }
      mod[r][c] = bit; fun[r][c] = 1;
      if (i < 8) { r = 8; c = n - 1 - i; }
      else { r = n - 15 + i; c = 8; }
      mod[r][c] = bit; fun[r][c] = 1;
    }
    mod[n - 8][8] = 1; fun[n - 8][8] = 1;
  }

  function placeVersion(mod, fun, ver) {
    if (ver < 7) return;
    var bits = versionBits(ver);
    var n = mod.length, i, bit, a, b;
    for (i = 0; i < 18; i++) {
      bit = (bits >>> i) & 1;
      a = i % 3;
      b = (i / 3) | 0;
      mod[n - 11 + a][b] = bit; fun[n - 11 + a][b] = 1;
      mod[b][n - 11 + a] = bit; fun[b][n - 11 + a] = 1;
    }
  }

  function buildFunctions(ver) {
    var n = sizeOf(ver);
    var mod = Array.from({ length: n }, function () { return new Array(n).fill(0); });
    var fun = Array.from({ length: n }, function () { return new Array(n).fill(0); });
    var i, j, pos, a, b;
    placeFinder(mod, fun, 0, 0);
    placeFinder(mod, fun, 0, n - 7);
    placeFinder(mod, fun, n - 7, 0);
    for (i = 0; i < n; i++) {
      if (!fun[6][i]) { mod[6][i] = i % 2 === 0 ? 1 : 0; fun[6][i] = 1; }
      if (!fun[i][6]) { mod[i][6] = i % 2 === 0 ? 1 : 0; fun[i][6] = 1; }
    }
    pos = ALIGN[ver] || [];
    for (i = 0; i < pos.length; i++) {
      for (j = 0; j < pos.length; j++) {
        a = pos[i]; b = pos[j];
        if (fun[a][b]) continue;
        placeAlign(mod, fun, a, b);
      }
    }
    placeVersion(mod, fun, ver);
    return { mod: mod, fun: fun };
  }

  function maskAt(mask, r, c) {
    switch (mask) {
      case 0: return ((r + c) & 1) === 0;
      case 1: return (r & 1) === 0;
      case 2: return c % 3 === 0;
      case 3: return (r + c) % 3 === 0;
      case 4: return (((r >> 1) + ((c / 3) | 0)) & 1) === 0;
      case 5: return (r * c) % 2 + (r * c) % 3 === 0;
      case 6: return (((r * c) % 2 + (r * c) % 3) & 1) === 0;
      default: return (((r + c) % 2 + (r * c) % 3) & 1) === 0;
    }
  }

  function placeData(mod, fun, bytes, mask) {
    var n = mod.length;
    var bits = [];
    var i, b, k, col, row, dir, c, r, bit;
    for (i = 0; i < bytes.length; i++) {
      b = bytes[i];
      for (k = 7; k >= 0; k--) bits.push((b >>> k) & 1);
    }
    i = 0;
    dir = -1;
    for (col = n - 1; col > 0; col -= 2) {
      if (col === 6) col -= 1;
      for (row = 0; row < n; row++) {
        r = dir < 0 ? n - 1 - row : row;
        for (c = 0; c < 2; c++) {
          if (fun[r][col - c]) continue;
          bit = i < bits.length ? bits[i++] : 0;
          if (maskAt(mask, r, col - c)) bit ^= 1;
          mod[r][col - c] = bit;
        }
      }
      dir = -dir;
    }
  }

  function cloneGrid(g) {
    return g.map(function (row) { return row.slice(); });
  }

  function penalty(mod) {
    var n = mod.length, s = 0, r, c, k, run, dark = 0, p1, p2;
    function same(a, b, cc, d) { return a === cc && b === d; }
    for (r = 0; r < n; r++) {
      run = 1;
      for (c = 1; c < n; c++) {
        if (mod[r][c] === mod[r][c - 1]) run++;
        else { if (run >= 5) s += 3 + (run - 5); run = 1; }
      }
      if (run >= 5) s += 3 + (run - 5);
    }
    for (c = 0; c < n; c++) {
      run = 1;
      for (r = 1; r < n; r++) {
        if (mod[r][c] === mod[r - 1][c]) run++;
        else { if (run >= 5) s += 3 + (run - 5); run = 1; }
      }
      if (run >= 5) s += 3 + (run - 5);
    }
    for (r = 0; r < n - 1; r++) {
      for (c = 0; c < n - 1; c++) {
        p1 = mod[r][c];
        if (p1 === mod[r][c + 1] && p1 === mod[r + 1][c] && p1 === mod[r + 1][c + 1]) s += 3;
      }
    }
    function finderRun(line) {
      var t = 0, i, pat;
      for (i = 0; i <= line.length - 11; i++) {
        pat = line.slice(i, i + 11).join("");
        if (pat === "10111010000" || pat === "00001011101") t += 40;
      }
      return t;
    }
    for (r = 0; r < n; r++) s += finderRun(mod[r]);
    for (c = 0; c < n; c++) {
      var col = [];
      for (r = 0; r < n; r++) col.push(mod[r][c]);
      s += finderRun(col);
    }
    for (r = 0; r < n; r++) for (c = 0; c < n; c++) if (mod[r][c]) dark++;
    k = Math.abs((dark * 100) / (n * n) - 50) / 5 | 0;
    s += k * 10;
    return s;
  }

  function pickVersion(nBytes) {
    var v, spec, cap, need;
    for (v = 1; v <= 10; v++) {
      spec = EC_M[v];
      cap = spec[1] * spec[2] + spec[3] * spec[4];
      need = 4 + (v >= 10 ? 16 : 8) + nBytes * 8 + 4;
      if (Math.ceil(need / 8) <= cap) return v;
    }
    return 10;
  }

  function qrMatrix(text) {
    var raw = bytesOf(text);
    var ver = pickVersion(raw.length);
    if (raw.length > 213) text = new TextDecoder().decode(new Uint8Array(raw.slice(0, 200)));
    raw = bytesOf(text);
    ver = pickVersion(raw.length);
    var data = encodeData(text, ver);
    var bytes = interleave(data, ver);
    var best = null, bestScore = 1e15, mask, built, grid, score;
    for (mask = 0; mask < 8; mask++) {
      built = buildFunctions(ver);
      placeFormat(built.mod, built.fun, mask);
      grid = cloneGrid(built.mod);
      placeData(grid, built.fun, bytes, mask);
      score = penalty(grid);
      if (score < bestScore) { bestScore = score; best = grid; }
    }
    return best;
  }

  function qrSvg(text, px) {
    var m = qrMatrix(text);
    var n = m.length, q = 4, s = n + q * 2, i, j, d = [];
    px = px || 140;
    for (i = 0; i < n; i++) {
      for (j = 0; j < n; j++) if (m[i][j]) d.push("M" + (j + q) + "," + (i + q) + "h1v1h-1z");
    }
    return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ' + s + " " + s +
      '" width="' + px + '" height="' + px + '" shape-rendering="crispEdges">' +
      '<rect width="' + s + '" height="' + s + '" fill="#f7f1e2"/>' +
      '<path fill="#1a120c" d="' + d.join("") + '"/></svg>';
  }

  /* —— Einzigartiges Filigran aus UUID —— */
  function polarPath(rnd, cx, cy, turns, r0, amp, freq, freq2) {
    var pts = [], i, t, r, n = 360 * turns;
    for (i = 0; i <= n; i++) {
      t = (i / n) * Math.PI * 2 * turns;
      r = r0 + amp * Math.sin(freq * t + rnd() * 6) + (amp * 0.35) * Math.sin(freq2 * t);
      pts.push((cx + r * Math.cos(t)).toFixed(2) + "," + (cy + r * Math.sin(t)).toFixed(2));
    }
    return "M" + pts.join(" L");
  }

  function artistName(seller) {
    return (seller && seller.name) || (window.AG && AG.name) || "";
  }
  function artistMail(seller) {
    return (seller && seller.email) || (window.AG && AG.email) || "";
  }
  function liveArtistSeller(seller) {
    var a = window.AG || {};
    var s = seller || {};
    return {
      name: s.name || a.name || "",
      street: s.street || a.street || "",
      zip: s.zip || a.zip || "",
      city: s.city || a.city || "",
      phone: s.phone || a.phone || "",
      email: s.email || a.email || "",
      website: s.website || a.website || "",
      vat: s.vat || a.vat || "none"
    };
  }
  function filigreeSvg(uuid, w, h, artist) {
    var rnd = rng(hash32(uuid + ":orn"));
    var petals = 9 + (hash32(uuid) % 11);
    var freq = 6 + (hash32(uuid + "f") % 9);
    var freq2 = 11 + (hash32(uuid + "g") % 13);
    var gold = "#b08d3e";
    var ink = "#2c1a10";
    var cx = w / 2, cy = 78;
    var layers = [], i, r0, amp;
    for (i = 0; i < 7; i++) {
      r0 = 18 + i * 6.2;
      amp = 2.2 + rnd() * 3.4;
      layers.push('<path fill="none" stroke="' + gold + '" stroke-width="' + (0.18 + rnd() * 0.22).toFixed(2) +
        '" opacity="' + (0.35 + rnd() * 0.45).toFixed(2) + '" d="' +
        polarPath(rnd, cx, cy, 1, r0, amp, freq + i, freq2 - (i % 4)) + '"/>');
    }
    var flour = [];
    for (i = 0; i < 4; i++) {
      var ox = i % 2 ? w - 18 : 18;
      var oy = i < 2 ? 18 : h - 18;
      flour.push('<g transform="translate(' + ox + "," + oy + ') rotate(' + (i * 90 + rnd() * 8) + ')">' +
        '<path fill="none" stroke="' + gold + '" stroke-width="0.35" d="M0,0 C8,-14 18,-8 22,0 C18,8 8,14 0,0 M4,0 C8,-6 14,-4 16,0"/>' +
        '<circle r="1.1" fill="' + gold + '"/></g>');
    }
    var who = String(artist || "").trim().toUpperCase() || "ORIGINAL";
    var micro = (uuid + " · " + who + " · ECHTHEIT · ").repeat(8);
    return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ' + w + " " + h + '" preserveAspectRatio="none" aria-hidden="true">' +
      '<defs><linearGradient id="pg" x1="0" y1="0" x2="1" y2="1">' +
      '<stop offset="0" stop-color="#fbf6e8"/><stop offset="1" stop-color="#ead9b4"/></linearGradient>' +
      '<pattern id="grain" width="3" height="3" patternUnits="userSpaceOnUse">' +
      '<circle cx="1" cy="1" r="0.25" fill="' + ink + '" opacity="0.05"/></pattern></defs>' +
      '<rect width="' + w + '" height="' + h + '" fill="url(#pg)"/>' +
      '<rect width="' + w + '" height="' + h + '" fill="url(#grain)"/>' +
      '<rect x="6" y="6" width="' + (w - 12) + '" height="' + (h - 12) + '" fill="none" stroke="' + gold + '" stroke-width="0.7"/>' +
      '<rect x="8.2" y="8.2" width="' + (w - 16.4) + '" height="' + (h - 16.4) + '" fill="none" stroke="' + ink + '" stroke-width="0.22"/>' +
      '<rect x="10" y="10" width="' + (w - 20) + '" height="' + (h - 20) + '" fill="none" stroke="' + gold + '" stroke-width="0.35" stroke-dasharray="1.2 0.7"/>' +
      layers.join("") + flour.join("") +
      '<text x="' + cx + '" y="' + (h - 8) + '" text-anchor="middle" font-size="2.1" fill="' + gold + '" opacity="0.7" font-family="Palatino, serif" letter-spacing="0.35">' +
      esc(micro.slice(0, 220)) + "</text></svg>";
  }

  function preferOverlay() {
    var ua = navigator.userAgent || "";
    if (/iPad|iPhone|iPod/.test(ua)) return true;
    if (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1) return true;
    if (/Android/i.test(ua)) return true;
    return false;
  }

  function buildHtml(title, css, body) {
    var fit = "@media screen{html,body{margin:0;max-width:100%;-webkit-text-size-adjust:100%}" +
      ".sheet,.inv{width:auto!important;max-width:190mm;min-height:0!important;margin:10px auto;box-sizing:border-box}" +
      ".facts,.legal,.sec,.sign{width:auto!important;max-width:92%}" +
      ".ptag-wrap{justify-content:center}" +
      ".seal{position:relative;right:auto;bottom:auto;margin:18px auto 0}}";
    return "<!DOCTYPE html><html lang=\"de\"><head><meta charset=\"utf-8\">" +
      "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">" +
      "<title>" + esc(title) + "</title><style>" + css + fit + "</style></head><body>" +
      body + "</body></html>";
  }

  function fileName(title) {
    var n = String(title || "Dokument").replace(/[^\w\-äöüÄÖÜß ]+/g, " ").replace(/\s+/g, " ").trim();
    return (n || "Dokument").slice(0, 60) + ".html";
  }

  var VIEWER_CSS = "#sz-printview{display:none;position:fixed;inset:0;z-index:520;background:#1a140c;flex-direction:column}" +
    "#sz-printview.open{display:flex}" +
    "#sz-printview .sz-pv-bar{flex:none;display:flex;flex-wrap:wrap;align-items:center;gap:8px;" +
    "padding:10px 12px;padding-top:max(10px,env(safe-area-inset-top));background:#2a2118;color:#f6edd8;" +
    "font-family:Avenir Next,Segoe UI,sans-serif}" +
    "#sz-printview .sz-pv-bar strong{flex:1;min-width:8rem;font-size:14px;font-weight:600}" +
    "#sz-printview .sz-pv-bar button{border:1px solid #b08d3e;background:#f6edd8;color:#1a140c;border-radius:999px;" +
    "padding:8px 14px;font:inherit;font-weight:600;min-height:40px;cursor:pointer}" +
    "#sz-printview iframe{flex:1;width:100%;border:0;background:#fff}" +
    "body.sz-printview-open{overflow:hidden}";

  var viewerEl = null;
  var viewerHtml = "";
  var viewerTitle = "";

  function ensureViewer() {
    if (viewerEl && document.body.contains(viewerEl)) return viewerEl;
    if (!document.getElementById("sz-printview-css")) {
      var st = document.createElement("style");
      st.id = "sz-printview-css";
      st.textContent = VIEWER_CSS;
      document.head.appendChild(st);
    }
    viewerEl = document.createElement("div");
    viewerEl.id = "sz-printview";
    viewerEl.setAttribute("role", "dialog");
    viewerEl.setAttribute("aria-modal", "true");
    viewerEl.innerHTML = '<div class="sz-pv-bar">' +
      '<strong class="sz-pv-title"></strong>' +
      '<button type="button" class="sz-pv-share">Teilen</button>' +
      '<button type="button" class="sz-pv-print">Drucken</button>' +
      '<button type="button" class="sz-pv-close">Schließen</button>' +
      "</div><iframe title=\"Dokument\"></iframe>";
    document.body.appendChild(viewerEl);
    viewerEl.querySelector(".sz-pv-close").addEventListener("click", closeViewer);
    viewerEl.querySelector(".sz-pv-print").addEventListener("click", printViewer);
    viewerEl.querySelector(".sz-pv-share").addEventListener("click", shareViewer);
    return viewerEl;
  }

  function showViewer(title, html) {
    var el = ensureViewer();
    viewerHtml = html;
    viewerTitle = title || "Dokument";
    el.querySelector(".sz-pv-title").textContent = viewerTitle;
    var frame = el.querySelector("iframe");
    frame.srcdoc = html;
    el.classList.add("open");
    document.body.classList.add("sz-printview-open");
    return true;
  }

  function closeViewer() {
    if (!viewerEl) return;
    viewerEl.classList.remove("open");
    document.body.classList.remove("sz-printview-open");
    var frame = viewerEl.querySelector("iframe");
    if (frame) frame.srcdoc = "";
  }

  function isViewerOpen() {
    return !!(viewerEl && viewerEl.classList.contains("open"));
  }

  function printViewer() {
    var frame = viewerEl && viewerEl.querySelector("iframe");
    var win = frame && frame.contentWindow;
    if (win) {
      try {
        win.focus();
        win.print();
        return;
      } catch (_) {}
    }
    try { window.print(); } catch (_) {}
  }

  function saveBlob(blob, name) {
    var url = URL.createObjectURL(blob);
    var a = document.createElement("a");
    a.href = url;
    a.download = name;
    a.rel = "noopener";
    document.body.appendChild(a);
    a.click();
    setTimeout(function () {
      a.remove();
      URL.revokeObjectURL(url);
    }, 2500);
  }

  function shareViewer() {
    var html = viewerHtml;
    var title = viewerTitle || "Dokument";
    var name = fileName(title);
    var blob = new Blob([html], { type: "text/html;charset=utf-8" });
    var shareFail = function () { saveBlob(blob, name); };
    if (navigator.share) {
      try {
        var file = new File([blob], name, { type: "text/html" });
        var canFiles = !navigator.canShare || navigator.canShare({ files: [file] });
        if (canFiles) {
          navigator.share({ title: title, files: [file] }).catch(function (e) {
            if (e && e.name === "AbortError") return;
            shareFail();
          });
          return;
        }
        navigator.share({ title: title, text: title }).catch(function (e) {
          if (e && e.name === "AbortError") return;
          shareFail();
        });
        return;
      } catch (_) {
        shareFail();
        return;
      }
    }
    shareFail();
  }

  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && isViewerOpen()) {
      closeViewer();
      e.preventDefault();
    }
  });

  function printShell(title, css, body) {
    return showViewer(title, buildHtml(title, css, body));
  }

  var CERT_CSS = "@page{size:A4;margin:10mm}" +
    "html,body{margin:0;padding:0;background:#f3ead6}" +
    ".sheet{position:relative;width:190mm;min-height:277mm;margin:0 auto;padding:14mm 16mm 16mm;box-sizing:border-box;color:#1c120c;overflow:hidden}" +
    ".bg{position:absolute;inset:0;z-index:0}" +
    ".bg svg{width:100%;height:100%;display:block}" +
    ".fg{position:relative;z-index:1}" +
    ".kicker{font-family:Didot,Palatino,\"Times New Roman\",serif;letter-spacing:.42em;font-size:11pt;text-align:center;color:#7a5a22;margin:6mm 0 1mm}" +
    "h1{font-family:Didot,Palatino,serif;font-weight:400;font-size:22pt;letter-spacing:.18em;text-align:center;margin:0 0 7mm;color:#2a1810}" +
    ".rule{height:0;border:0;border-top:0.35mm solid #b08d3e;border-bottom:0.15mm solid #2c1a10;width:62%;margin:0 auto 8mm}" +
    ".facts{width:78%;margin:0 auto 8mm;font-family:Palatino,\"Hoefler Text\",serif;font-size:12pt}" +
    ".facts div{display:flex;gap:8mm;padding:2.1mm 0;border-bottom:0.12mm solid rgba(176,141,62,.45)}" +
    ".facts span{width:32mm;color:#7a5a22;letter-spacing:.12em;text-transform:uppercase;font-size:8.5pt;padding-top:.4mm}" +
    ".facts b{flex:1;font-weight:500}" +
    ".legal{width:78%;margin:0 auto 9mm;font-family:Palatino,serif;font-size:11pt;line-height:1.55;text-align:justify}" +
    ".sec{width:78%;margin:0 auto 8mm;display:flex;justify-content:space-between;gap:8mm;align-items:flex-start}" +
    ".nr{font-family:\"SF Mono\",ui-monospace,Menlo,monospace;font-size:8.5pt;letter-spacing:.04em;color:#3a2a18}" +
    ".nr small{display:block;color:#7a5a22;letter-spacing:.14em;text-transform:uppercase;font-size:7pt;margin-bottom:1.5mm}" +
    ".qr{text-align:center;font-family:Palatino,serif;font-size:7.5pt;color:#7a5a22;letter-spacing:.08em}" +
    ".sign{width:78%;margin:10mm auto 0;display:flex;justify-content:space-between;gap:12mm}" +
    ".sign p{margin:0;font-family:Palatino,serif;font-size:10pt}" +
    ".sign .lab{color:#7a5a22;letter-spacing:.16em;text-transform:uppercase;font-size:8pt;margin-bottom:11mm}" +
    ".sign .name{font-family:\"Snell Roundhand\",\"Apple Chancery\",Palatino,cursive;font-size:18pt}" +
    ".seal{position:relative;right:auto;bottom:auto;margin:18px auto 0;width:28mm;height:28mm;border:0.35mm solid #b08d3e;border-radius:50%;display:grid;place-items:center;font-family:Didot,serif;font-size:7pt;letter-spacing:.14em;text-align:center;color:#7a5a22;transform:none}" +    ".qr .seal{margin:5mm auto 0}" +
    "@media print{body{background:#fff}.sheet{box-shadow:none}}";

  var INV_CSS = "@page{size:A4;margin:14mm}" +
    "html,body{margin:0;background:#fff;color:#1a140c;font-family:Avenir Next,Palatino,sans-serif}" +
    ".inv{width:182mm;margin:0 auto;padding:4mm 0}" +
    ".top{display:flex;justify-content:space-between;align-items:flex-start;gap:12mm;border-bottom:0.4mm solid #b08d3e;padding-bottom:6mm}" +
    ".brand{font-family:Didot,Palatino,serif;font-size:22pt;letter-spacing:.06em}" +
    ".brand small{display:block;font-family:Avenir Next,sans-serif;font-size:9pt;letter-spacing:.18em;text-transform:uppercase;color:#7a5a22;margin-top:2mm}" +
    ".seller{font-size:10pt;line-height:1.45;text-align:right}" +
    "h1{font-family:Didot,Palatino,serif;font-weight:400;font-size:20pt;letter-spacing:.2em;margin:9mm 0 6mm}" +
    ".meta{display:grid;grid-template-columns:1fr 1fr;gap:8mm;margin-bottom:8mm;font-size:10.5pt}" +
    ".box{border:0.2mm solid #d7c7a2;padding:4mm 5mm;min-height:28mm}" +
    ".box h2{margin:0 0 2mm;font-size:8pt;letter-spacing:.16em;text-transform:uppercase;color:#7a5a22;font-weight:600}" +
    "table{width:100%;border-collapse:collapse;font-size:10.5pt;margin:2mm 0 8mm}" +
    "th{text-align:left;font-size:8pt;letter-spacing:.12em;text-transform:uppercase;color:#7a5a22;border-bottom:0.25mm solid #b08d3e;padding:2mm 2mm}" +
    "td{padding:3.2mm 2mm;border-bottom:0.12mm solid #e4d8be;vertical-align:top}" +
    "td.r,th.r{text-align:right}" +
    ".sum{display:flex;justify-content:flex-end;margin-bottom:10mm}" +
    ".sum div{min-width:62mm;border-top:0.4mm solid #2c1a10;padding-top:3mm;display:flex;justify-content:space-between;font-size:13pt}" +
    ".sum table{min-width:72mm;border-collapse:collapse;font-size:11pt}" +
    ".sum td{padding:1.1mm 0;border:0}" +
    ".sum td.r{text-align:right;padding-left:8mm}" +
    ".sum tr.tot td{border-top:0.4mm solid #2c1a10;padding-top:3mm;font-size:13pt}" +
    ".note{font-size:9pt;color:#5c5346;line-height:1.5}" +
    ".foot{margin-top:10mm;display:flex;justify-content:space-between;align-items:flex-end;font-size:8pt;color:#7a5a22}" +
    ".foot .nr{font-family:ui-monospace,Menlo,monospace;color:#1a140c}" +
    "@media print{body{background:#fff}}";

  function qrPayload(doc, seller) {
    return [
      artistName(seller),
      "Echtheitszertifikat",
      "Nr " + (doc.nr || ""),
      "UUID " + (doc.uuid || ""),
      "Titel " + String(doc.title || "").slice(0, 80),
      "Jahr " + (doc.year || ""),
      "Medium " + String(doc.medium || "").slice(0, 60)
    ].join("\n");
  }

  function safeQr(doc, px, seller) {
    try { return qrSvg(qrPayload(doc, seller), px); } catch (_) { return ""; }
  }

  function certHtml(doc, seller) {
    seller = liveArtistSeller(seller);
    var place = doc.place || (seller && seller.city) || "";
    var date = doc.dateLabel || doc.date || "";
    var who = artistName(seller);
    var mail = artistMail(seller);
    var web = (seller && seller.website) || (window.AG && AG.website) || "";
    var qr = safeQr(doc, 118, seller);
    var bg = filigreeSvg(doc.uuid || doc.nr || "ag", 210, 297, who);
    var seal = String(doc.nr || "").split("-").pop() || "AG";
    return '<div class="sheet">' +
      '<div class="bg">' + bg + "</div>" +
      '<div class="fg">' +
      '<p class="kicker">KUNSTWERK</p>' +
      "<h1>ECHTHEITSZERTIFIKAT</h1>" +
      '<div class="rule"></div>' +
      '<div class="facts">' +
      "<div><span>Bildtitel</span><b>" + esc(doc.title || "—") + "</b></div>" +
      "<div><span>Medium</span><b>" + esc(doc.medium || "—") + "</b></div>" +
      "<div><span>Größe</span><b>" + esc(doc.size || "—") + "</b></div>" +
      "<div><span>Jahr</span><b>" + esc(doc.year || "—") + "</b></div>" +
      "<div><span>Künstler</span><b>" + esc(who || "—") + "</b></div>" +
      (web ? "<div><span>Web</span><b>" + esc(web) + "</b></div>" : "") +
      "</div>" +
      '<p class="legal">Hiermit wird bestätigt, dass das vorliegende Werk von mir, ' + esc(who) + ', als alleinigem Urheber erstellt wurde. Das Copyright liegt ausschließlich und uneingeschränkt bei mir' + (mail ? ': (' + esc(mail) + ')' : '.') + '</p>' +
      '<div class="sec">' +
      '<div class="nr"><small>Zertifikats- und Rechnungsnummer</small>' + esc(doc.nr || "") +
      "<br>UUID " + esc(doc.uuid || "") + "</div>" +
      '<div class="qr">' + qr + "<div>Digitale Prüfung</div>" +
      '<div class="seal">ECHT<br>' + esc(seal) + "</div></div>" +
      "</div>" +
      '<div class="sign">' +
      "<div><p class=\"lab\">Ort</p><p>" + esc(place) + "</p></div>" +
      "<div><p class=\"lab\">Datum</p><p>" + esc(date) + "</p></div>" +
      "<div><p class=\"lab\">Urheber</p><p class=\"name\">" + esc(who) + "</p></div>" +
      "</div>" +
      "</div></div>";
  }

  function sellerBlock(s) {
    s = s || {};
    return [s.name, s.street, ((s.zip || "") + " " + (s.city || "")).trim(), s.phone ? "Tel. " + s.phone : "", s.email]
      .filter(Boolean).map(esc).join("<br>");
  }

  function euro2(n) {
    if (n == null || n === "" || isNaN(Number(n))) return "—";
    return new Intl.NumberFormat("de-DE", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(Number(n)) + " €";
  }
  function vatModeOf(doc, seller) {
    var m = (doc && doc.vat) || (seller && seller.vat) || "none";
    return m === "19" || m === "7" ? m : "none";
  }
  function invoiceHtml(doc, seller) {
    seller = liveArtistSeller(seller);
    var qr = safeQr(doc, 88, seller);
    var who = artistName(seller);
    var mail = artistMail(seller);
    var price = doc.price != null && doc.price !== "" ? doc.price : null;
    var priceTxt = price == null ? "—" : new Intl.NumberFormat("de-DE", { maximumFractionDigits: 0 }).format(Number(price)) + " €";
    var buyer = esc(doc.buyerName || "") + (doc.buyerAddress ? "<br>" + esc(doc.buyerAddress).replace(/\n/g, "<br>") : "");
    var vatMode = vatModeOf(doc, seller);
    var sumHtml;
    var vatNote;
    var rate = vatMode === "19" ? 1.19 : vatMode === "7" ? 1.07 : 0;
    if (rate && price != null && !isNaN(Number(price))) {
      var gross = Number(price);
      var net = gross / rate;
      var vat = gross - net;
      var pct = vatMode === "19" ? "19" : "7";
      sumHtml = '<div class="sum"><table>' +
        "<tr><td>Netto</td><td class=\"r\">" + euro2(net) + "</td></tr>" +
        "<tr><td>MwSt " + pct + " %</td><td class=\"r\">" + euro2(vat) + "</td></tr>" +
        "<tr class=\"tot\"><td>Gesamt</td><td class=\"r\"><b>" + euro2(gross) + "</b></td></tr>" +
        "</table></div>";
      vatNote = vatMode === "19"
        ? "Umsatzsteuer 19 % (Regelsteuersatz). Händler und Galerien, die Kunstwerke weiterverkaufen, unterliegen grundsätzlich dem Regelsteuersatz von 19 % (§ 12 Abs. 1 UStG). Der ermäßigte Steuersatz von 7 % gilt für die Lieferung bestimmter Kunstgegenstände, die dem Urheberrechtsgesetz unterliegen, wenn die gesetzlichen Voraussetzungen erfüllt sind. Ab dem 1. Januar 2025 kann die Lieferung von Kunstgegenständen einheitlich mit 7 % besteuert werden. Beim Weiterverkauf gebrauchter Kunstwerke können Händler und Galerien unter den Voraussetzungen des § 25a UStG die Differenzbesteuerung anwenden."
        : "Umsatzsteuer 7 % auf Kunstgegenstände. Künstler, die ihre Werke hauptberuflich verkaufen, können von einem ermäßigten Steuersatz von 7 % profitieren, wenn ihre Werke dem Urheberrechtsgesetz unterliegen. Dies gilt für Kunstgegenstände, die vollständig von Hand geschaffen wurden, wie Gemälde, Zeichnungen und Collagen. Die Lieferung von Kunstgegenständen, egal ob durch den Künstler oder den Handel, kann ab dem 1. Januar 2025 einheitlich mit 7 % besteuert werden.";
    } else {
      sumHtml = '<div class="sum"><div><span>Gesamt</span><b>' + esc(priceTxt) + "</b></div></div>";
      vatNote = "Keine Umsatzsteuer: nebenberufliche künstlerische Tätigkeit.";
    }
    return '<div class="inv">' +
      '<div class="top"><div><div class="brand">' + esc(who) + '<small>Originalkunst</small></div></div>' +
      '<div class="seller">' + sellerBlock(seller) + "</div></div>" +
      "<h1>RECHNUNG</h1>" +
      '<div class="meta">' +
      '<div class="box"><h2>Rechnungsempfänger</h2>' + (buyer || "—") + "</div>" +
      '<div class="box"><h2>Angaben</h2>Rechnungsnr. ' + esc(doc.nr || "") +
      "<br>Datum " + esc(doc.dateLabel || doc.date || "") +
      "<br>UUID " + esc(doc.uuid || "") + "</div></div>" +
      "<table><thead><tr><th>Pos.</th><th>Beschreibung</th><th class=\"r\">Betrag</th></tr></thead><tbody>" +
      "<tr><td>1</td><td><b>" + esc(doc.title || "Kunstwerk") + "</b><br>" +
      [doc.medium, doc.size, doc.year].filter(Boolean).map(esc).join(" · ") +
      "</td><td class=\"r\">" + esc(priceTxt) + "</td></tr></tbody></table>" +
      sumHtml +
      '<p class="note">Diese Rechnung gilt zugleich als Nachweis des Kaufs. Die Zertifikatsnummer ist identisch mit der Rechnungsnummer. Das Copyright liegt ausschließlich bei ' + esc(who) + (mail ? ' (' + esc(mail) + ')' : '') + '.</p>' +
      '<p class="note">' + vatNote + "</p>" +
      '<div class="foot"><div class="nr">Nr. ' + esc(doc.nr || "") + "</div><div>" + qr + "</div></div>" +
      "</div>";
  }

  root.SZDocs = {
    qrSvg: qrSvg,
    qrMatrix: qrMatrix,
    qrPayload: qrPayload,
    certHtml: certHtml,
    invoiceHtml: invoiceHtml,
    openHtml: printShell,
    closeView: closeViewer,
    isOpen: isViewerOpen,
    printCert: function (doc, seller) {
      try {
        return printShell("Echtheitszertifikat " + (doc.nr || ""), CERT_CSS, certHtml(doc, seller));
      } catch (e) {
        return printShell("Echtheitszertifikat", "body{font-family:sans-serif;padding:24px}", "<p>Zertifikat konnte nicht erzeugt werden.</p><pre>" + esc(e && e.message ? e.message : e) + "</pre>");
      }
    },
    printInvoice: function (doc, seller) {
      try {
        return printShell("Rechnung " + (doc.nr || ""), INV_CSS, invoiceHtml(doc, seller));
      } catch (e) {
        return printShell("Rechnung", "body{font-family:sans-serif;padding:24px}", "<p>Rechnung konnte nicht erzeugt werden.</p><pre>" + esc(e && e.message ? e.message : e) + "</pre>");
      }
    }
  };
})(window);
