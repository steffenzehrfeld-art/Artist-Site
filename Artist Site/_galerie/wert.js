/* Wert eines Kunstwerks. Nur die lokale Galerie lädt diese Datei. */
(function (root) {
  if (root.SZ_PUBLIC || root.__szWert) return;
  root.__szWert = true;

  var ui = null;
  var open = false;
  var guideOpen = false;
  var seenKey = "";

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text != null) node.textContent = text;
    return node;
  }

  function parseNum(raw) {
    if (raw == null) return null;
    var s = String(raw).trim().replace(/\s/g, "").replace(/€/g, "");
    if (!s) return null;
    if (s.indexOf(",") >= 0 && s.indexOf(".") >= 0) s = s.replace(/\./g, "").replace(",", ".");
    else if (s.indexOf(",") >= 0) s = s.replace(",", ".");
    var n = Number(s);
    return isFinite(n) ? n : null;
  }

  function euro2(n) {
    return new Intl.NumberFormat("de-DE", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(n) + " €";
  }

  function euro0(n) {
    return new Intl.NumberFormat("de-DE", { maximumFractionDigits: 0 }).format(Math.round(n)) + " €";
  }

  function fieldText(n) {
    if (n == null || !isFinite(Number(n))) return "";
    return String(n).replace(".", ",");
  }

  function api() {
    return root.SZWert || null;
  }

  function vatMode() {
    if (!ui) return "none";
    var picked = ui.vat.querySelector("input:checked");
    return picked ? picked.value : "none";
  }

  function workKey(info) {
    if (!info || !info.open) return "";
    return [info.title, info.piece, info.h, info.w, info.locked, info.item].join("|");
  }

  function fillFromWork(force) {
    var bridge = api();
    if (!bridge || !ui) return;
    var info = bridge.read();
    var key = workKey(info);
    if (!force && key === seenKey) {
      paint();
      return;
    }
    seenKey = key;
    ui.work.textContent = info.open
      ? ("Gerade offen: " + (info.title || "Werk"))
      : "Kein Werk geöffnet. Der Wert lässt sich trotzdem ausrechnen.";
    ui.note.textContent = info.locked
      ? "Dieses Werk ist gesperrt. Eine Korrektur geht über die Hilfe."
      : (info.piece ? ("Der Preis geht auf das erste Stück: " + info.piece) : "");
    ui.h.value = info.h != null && isFinite(info.h) ? fieldText(info.h) : "";
    ui.w.value = info.w != null && isFinite(info.w) ? fieldText(info.w) : "";
    if (info.factor && !ui.factor.value) ui.factor.value = info.factor;
    ui.vat.querySelectorAll("input").forEach(function (input) {
      input.checked = input.value === (info.vat || "none");
    });
    paint();
  }

  function quote() {
    var h = parseNum(ui.h.value);
    var w = parseNum(ui.w.value);
    var f = parseNum(ui.factor.value);
    if (h == null || w == null || f == null || h < 0 || w < 0 || f < 0) return null;
    var cm = h + w;
    var net = cm * f;
    var rate = vatMode() === "19" ? 0.19 : vatMode() === "7" ? 0.07 : 0;
    var vat = net * rate;
    var gross = net + vat;
    return { h: h, w: w, f: f, cm: cm, net: net, rate: rate, vat: vat, gross: gross, price: Math.round(gross) };
  }

  function paint() {
    if (!ui) return;
    var bridge = api();
    var info = bridge ? bridge.read() : { open: false, locked: false };
    var q = quote();
    if (!q) {
      ui.math.textContent = "Höhe, Breite und Künstlerfaktor eintragen.";
      ui.sum.textContent = "";
    } else if (!q.rate) {
      ui.math.textContent = fieldText(q.h) + " + " + fieldText(q.w) + " = " + fieldText(q.cm) + " cm × " + fieldText(q.f) + " = " + euro2(q.net);
      ui.sum.textContent = "Keine Umsatzsteuer. Preis " + euro0(q.price) + ".";
    } else {
      ui.math.textContent = fieldText(q.h) + " + " + fieldText(q.w) + " = " + fieldText(q.cm) + " cm × " + fieldText(q.f) + " = " + euro2(q.net) + " netto";
      ui.sum.textContent = "Zuzüglich " + (q.rate === 0.19 ? "19" : "7") + " % Umsatzsteuer " + euro2(q.vat) + ". Preis " + euro0(q.price) + ".";
    }
    var blocked = !info.open || info.locked || !q;
    ui.take.disabled = blocked;
    ui.take.textContent = q && !blocked ? ("Als Preis übernehmen · " + euro0(q.price)) : "Als Preis übernehmen";
  }

  function hideGuide() {
    if (!ui || !guideOpen) return;
    guideOpen = false;
    ui.guide.hidden = true;
    ui.layer.classList.remove("is-guide");
    ui.bang.setAttribute("aria-expanded", "false");
  }

  function showGuide() {
    if (!ui) return;
    ui.guide.hidden = false;
    guideOpen = true;
    ui.layer.classList.add("is-guide");
    ui.bang.setAttribute("aria-expanded", "true");
    ui.guideClose.focus();
  }

  function toggleGuide() {
    if (guideOpen) {
      hideGuide();
      if (ui) ui.bang.focus();
    } else {
      showGuide();
    }
  }

  function hide() {
    if (!ui || !open) return;
    hideGuide();
    open = false;
    ui.layer.hidden = true;
    document.body.style.overflow = "";
    var btn = document.getElementById("wert-open");
    if (btn) btn.focus();
  }

  function show() {
    if (!ui) return;
    ui.layer.hidden = false;
    open = true;
    document.body.style.overflow = "hidden";
    fillFromWork(true);
    var focus = ui.h.value && ui.w.value && !ui.factor.value ? ui.factor : ui.h;
    focus.focus();
    focus.select();
  }

  function addLines(node, lines) {
    lines.forEach(function (line, i) {
      if (i) node.appendChild(document.createElement("br"));
      node.appendChild(document.createTextNode(line));
    });
  }

  function buildGuide() {
    var guide = el("aside", "wr-guide");
    guide.id = "wert-guide";
    guide.hidden = true;
    guide.setAttribute("data-no-i18n", "");
    guide.setAttribute("role", "dialog");
    guide.setAttribute("aria-modal", "false");
    guide.setAttribute("aria-label", "Hinweis zum Künstlerfaktor");

    var head = el("div", "wr-guide-head");
    var titles = el("div");
    titles.appendChild(el("p", "wr-kicker", "Hinweis"));
    titles.appendChild(el("h2", null, "Künstlerfaktor"));
    var closeBtn = el("button", "wr-close", "Schließen");
    closeBtn.type = "button";
    closeBtn.setAttribute("aria-label", "Hinweis schließen");
    head.appendChild(titles);
    head.appendChild(closeBtn);

    var rules = el("ul", "wr-rules");
    [
      ["Preise niemals senken:", "Ein einmal veranschlagter Künstlerfaktor darf auf dem Markt nicht wieder reduziert werden, da dies das Vertrauen bestehender Sammler zerstört. Steigerungen sollten moderat (ca. 10–15 % pro Jahr bei stabiler Nachfrage) erfolgen."],
      ["Kein reines Wunschdenken:", "Ein hoher Faktor nützt nichts, wenn er nicht durch echte Verkäufe unterfüttert ist. Wenn sich Bilder zu einem Faktor nicht verkaufen, war der gewählte Faktor für den aktuellen Marktstand zu hoch angesetzt."]
    ].forEach(function (pair) {
      var li = el("li");
      li.appendChild(el("strong", null, pair[0]));
      li.appendChild(document.createTextNode(" " + pair[1]));
      rules.appendChild(li);
    });

    var stagesTitle = el("h3", null, "Stufe / Niveau");
    var table = el("table", "wr-table");
    var thead = document.createElement("thead");
    var hr = document.createElement("tr");
    ["Stufe / Niveau", "Typischer Faktor", "Was man dafür geleistet oder erreicht haben muss"].forEach(function (label) {
      hr.appendChild(el("th", null, label));
    });
    thead.appendChild(hr);
    var tbody = document.createElement("tbody");
    [
      {
        name: "1. Einstieg & Resonanz",
        who: "Hobby, Autodidakten und Akademie-Neulinge",
        factor: "3 – 5",
        lines: [
          "Regelmäßige Produktion: Eine erste, zusammenhängende Serie ist fertiggestellt.",
          "Erste Verkäufe: Mindestens 5 Werke innerhalb von 12 Monaten an familienfremde Personen verkauft.",
          "Präsentation: Solide Online-Präsenz (Social Media, eigene Website) oder Ausstellungen im lokalen Raum (Cafés, kleine Gemeindesäle)."
        ]
      },
      {
        name: "2. Konzeptbeweis",
        who: "Fortgeschrittene und Kunst-Absolventen",
        factor: "5 – 10",
        lines: [
          "Akademischer Abschluss: Absolvent einer Kunstakademie (oft Direkteinstieg bei Faktor 5–10) oder jahrelange, nachweisbare autodidaktische Praxis.",
          "Wiederkehrende Käufer: Erste Sammler kaufen mehr als ein Werk; die Nachfrage ist planbar.",
          "Kuratierte Ausstellungen: Teilnahme an Gruppenausstellungen in regionalen Galerien oder Kunstvereinen.",
          "Einzigartige Handschrift: Ein klares, wiedererkennbares Thema zieht sich durch das Gesamtwerk."
        ]
      },
      {
        name: "3. Regelmäßigkeit & Etablierung",
        who: "Professionelle Künstler",
        factor: "10 – 25",
        lines: [
          "Galerie-Vertretung: Feste Zusammenarbeit mit mindestens einer etablierten, kommerziellen Galerie (inklusive Provisionsabgaben von ca. 50 %).",
          "Schnelle Verkäufe: Neue Serien verkaufen sich oft innerhalb weniger Wochen nach der Veröffentlichung vollständig.",
          "Sichtbarkeit: Regelmäßige Erwähnungen in der Fachpresse, Kunstzeitschriften oder überregionalen Medien.",
          "Auszeichnungen und Stipendien: Erste Kunstpreise gewonnen, öffentliche Förderungen oder Residenzen erhalten."
        ]
      },
      {
        name: "4. Serien-Ausverkauf / Elite",
        who: "Etablierter Kunstmarkt",
        factor: "25 – 50+",
        lines: [
          "Wartelisten: Sammler müssen sich auf Wartelisten setzen lassen, um überhaupt ein Werk erwerben zu können.",
          "Museums- und Institutionenrelevanz: Werke befinden sich in renommierten, öffentlichen Sammlungen oder Museen.",
          "Internationale Präsenz: Einladungen zu wichtigen internationalen Kunstmessen (zum Beispiel Art Basel) oder Biennalen.",
          "Starke Provenienz: Prominente Sammler oder namhafte Auktionshäuser handeln die eigenen Werke erfolgreich weiter."
        ]
      }
    ].forEach(function (row) {
      var tr = document.createElement("tr");
      var stage = el("td");
      stage.appendChild(el("div", "wr-stage", row.name));
      stage.appendChild(el("div", "wr-sub", row.who));
      var factor = el("td", "wr-num", row.factor);
      var done = el("td", "wr-done");
      addLines(done, row.lines);
      tr.appendChild(stage);
      tr.appendChild(factor);
      tr.appendChild(done);
      tbody.appendChild(tr);
    });
    table.appendChild(thead);
    table.appendChild(tbody);

    guide.appendChild(head);
    guide.appendChild(rules);
    guide.appendChild(stagesTitle);
    guide.appendChild(table);
    closeBtn.addEventListener("click", function () {
      hideGuide();
      if (ui) ui.bang.focus();
    });
    return { guide: guide, guideClose: closeBtn };
  }

  function mount() {
    if (!document.body || !document.getElementById("wert-open")) return;
    var style = document.createElement("style");
    style.textContent = [
      ".wr-layer{position:fixed;inset:0;z-index:470;background:rgba(6,8,14,.72);backdrop-filter:blur(16px);overflow:auto;padding:.8rem}",
      ".wr-sheet{box-sizing:border-box;width:100%;max-width:440px;margin:4vh auto;background:var(--bg,#0b0e16);color:var(--text,#f3ecdf);border:1px solid var(--line,rgba(255,177,74,.28));border-radius:22px;padding:1.05rem 1.05rem 1.15rem;box-shadow:0 24px 70px rgba(0,0,0,.45)}",
      ".wr-head,.wr-guide-head,.wr-factor-head{display:flex;justify-content:space-between;gap:.8rem;align-items:flex-start}",
      ".wr-factor-head{align-items:center;justify-content:flex-start;gap:.45rem}",
      ".wr-kicker{margin:0 0 .2rem;letter-spacing:.16em;text-transform:uppercase;font-size:.68rem;color:var(--accent,#ffb14a)}",
      ".wr-sheet h2,.wr-guide h2{margin:0;font-size:1.35rem;font-weight:600}",
      ".wr-guide h2{font-size:1.25rem}",
      ".wr-guide h3{margin:1.15rem 0 .45rem;font-size:1rem;font-weight:600}",
      ".wr-lead,.wr-work,.wr-note,.wr-math,.wr-sum{margin:.45rem 0 0;color:var(--muted,#c9c2b6);font-size:.92rem}",
      ".wr-math,.wr-sum{color:var(--text,#f3ecdf)}",
      ".wr-sum{font-variant-numeric:tabular-nums}",
      ".wr-close,.wr-take,.wr-bang{background:transparent;color:var(--text,#f3ecdf);border:1px solid var(--line,rgba(255,177,74,.4));border-radius:999px;padding:.42rem .85rem;font:inherit;cursor:pointer}",
      ".wr-close:hover,.wr-take:hover{border-color:var(--accent,#ffb14a);color:var(--accent,#ffb14a)}",
      ".wr-bang:hover,.wr-bang[aria-expanded=true]{background:var(--accent,#ffb14a);color:#14110c;border-color:var(--accent,#ffb14a)}",
      ".wr-take{margin-top:.9rem;width:100%}",
      ".wr-take:disabled{opacity:.45;cursor:default}",
      ".wr-bang{width:1.7rem;height:1.7rem;padding:0;font-weight:700;font-size:1.05rem;line-height:1;flex:0 0 auto}",
      ".wr-factor .wr-bang{color:var(--accent,#ffb14a);letter-spacing:0;background:transparent}",
      ".wr-factor .wr-bang:hover,.wr-factor .wr-bang[aria-expanded=true]{background:var(--accent,#ffb14a);color:#14110c}",
      ".wr-grid{display:grid;grid-template-columns:1fr 1fr;gap:.55rem;margin-top:.85rem}",
      ".wr-grid label,.wr-factor{display:flex;flex-direction:column;gap:.25rem;font-size:.78rem;letter-spacing:.06em;text-transform:uppercase;color:var(--accent,#ffb14a)}",
      ".wr-factor{margin-top:.55rem}",
      ".wr-grid input,.wr-factor input{text-transform:none;letter-spacing:0;font:inherit;font-size:1rem;color:var(--text,#f3ecdf);background:rgba(255,255,255,.04);border:1px solid var(--line,rgba(255,177,74,.28));border-radius:12px;padding:.45rem .6rem}",
      ".wr-vat{display:flex;flex-direction:column;gap:.35rem;margin-top:.85rem;font-size:.95rem}",
      ".wr-vat label{display:flex;gap:.45rem;align-items:center;text-transform:none;letter-spacing:0;font-size:.95rem;color:var(--text,#f3ecdf)}",
      ".wr-hint{margin:.4rem 0 0;font-size:.8rem;color:var(--muted,#c9c2b6);text-transform:none;letter-spacing:0}",
      ".wr-guide{position:fixed;top:0;right:0;bottom:0;z-index:480;box-sizing:border-box;width:100%;overflow:auto;background:var(--bg,#0b0e16);color:var(--text,#f3ecdf);border-left:1px solid var(--line,rgba(255,177,74,.28));padding:1.05rem 1.1rem 1.5rem;box-shadow:-20px 0 54px rgba(0,0,0,.42)}",
      ".wr-guide[hidden]{display:none !important}",
      ".wr-rules{margin:.8rem 0 0;padding:0;list-style:none;display:flex;flex-direction:column;gap:.75rem}",
      ".wr-rules li{font-size:.92rem;line-height:1.45;text-transform:none;letter-spacing:0;color:var(--text,#f3ecdf)}",
      ".wr-rules strong{color:var(--accent,#ffb14a)}",
      ".wr-table{width:100%;border-collapse:collapse;font-size:.84rem;line-height:1.42;text-transform:none;letter-spacing:0}",
      ".wr-table th,.wr-table td{text-align:left;vertical-align:top;padding:.55rem .55rem .55rem 0;border-bottom:1px solid var(--line,rgba(255,177,74,.22))}",
      ".wr-table th{font-size:.68rem;letter-spacing:.04em;text-transform:uppercase;color:var(--accent,#ffb14a);font-weight:600}",
      ".wr-stage{font-weight:650;color:var(--text,#f3ecdf)}",
      ".wr-sub{margin-top:.15rem;color:var(--muted,#c9c2b6);font-size:.78rem;font-weight:400}",
      ".wr-num{white-space:nowrap;font-variant-numeric:tabular-nums}",
      ".wr-done{color:var(--text,#f3ecdf)}",
      "@media (min-width:1040px){.wr-guide{width:min(36rem,44vw)}.wr-layer.is-guide{padding-right:min(36rem,44vw)}}"
    ].join("");
    document.head.appendChild(style);

    var layer = el("div", "wr-layer");
    layer.id = "wert-layer";
    layer.hidden = true;
    layer.setAttribute("data-no-i18n", "");
    layer.setAttribute("role", "dialog");
    layer.setAttribute("aria-modal", "true");
    layer.setAttribute("aria-label", "Wert eines Kunstwerks");
    var sheet = el("div", "wr-sheet");
    var head = el("div", "wr-head");
    var titles = el("div");
    titles.appendChild(el("p", "wr-kicker", "Rechner"));
    titles.appendChild(el("h2", null, "Wert"));
    titles.appendChild(el("p", "wr-lead", "Höhe plus Breite in Zentimetern, mal der Künstlerfaktor."));
    var closeBtn = el("button", "wr-close", "Schließen");
    closeBtn.type = "button";
    head.appendChild(titles);
    head.appendChild(closeBtn);
    var work = el("p", "wr-work", "");
    var grid = el("div", "wr-grid");
    function numField(label) {
      var lab = el("label", null, label);
      var input = document.createElement("input");
      input.type = "text";
      input.inputMode = "decimal";
      input.autocomplete = "off";
      input.setAttribute("aria-label", label);
      lab.appendChild(input);
      grid.appendChild(lab);
      return input;
    }
    var h = numField("Höhe, cm");
    var w = numField("Breite, cm");
    var factorLab = el("div", "wr-factor");
    var factorHead = el("div", "wr-factor-head");
    var factorName = el("label", null, "Künstlerfaktor");
    factorName.htmlFor = "wert-factor";
    var bang = el("button", "wr-bang", "!");
    bang.type = "button";
    bang.setAttribute("aria-label", "Hinweis zum Künstlerfaktor");
    bang.setAttribute("aria-expanded", "false");
    bang.setAttribute("aria-controls", "wert-guide");
    factorHead.appendChild(factorName);
    factorHead.appendChild(bang);
    var factor = document.createElement("input");
    factor.id = "wert-factor";
    factor.type = "text";
    factor.inputMode = "decimal";
    factor.autocomplete = "off";
    factor.setAttribute("aria-label", "Künstlerfaktor");
    factorLab.appendChild(factorHead);
    factorLab.appendChild(factor);
    var vat = el("div", "wr-vat");
    [["none", "Keine Umsatzsteuer"], ["7", "7 % Umsatzsteuer"], ["19", "19 % Umsatzsteuer"]].forEach(function (pair) {
      var lab = el("label");
      var input = document.createElement("input");
      input.type = "radio";
      input.name = "wert-vat";
      input.value = pair[0];
      lab.appendChild(input);
      lab.appendChild(document.createTextNode(pair[1]));
      vat.appendChild(lab);
    });
    var hint = el("p", "wr-hint", "Dieselbe Auswahl gilt für neue Rechnungen.");
    var math = el("p", "wr-math", "");
    var sum = el("p", "wr-sum", "");
    var note = el("p", "wr-note", "");
    var take = el("button", "wr-take", "Als Preis übernehmen");
    take.type = "button";
    sheet.appendChild(head);
    sheet.appendChild(work);
    sheet.appendChild(grid);
    sheet.appendChild(factorLab);
    sheet.appendChild(vat);
    sheet.appendChild(hint);
    sheet.appendChild(math);
    sheet.appendChild(sum);
    sheet.appendChild(note);
    sheet.appendChild(take);
    layer.appendChild(sheet);
    var built = buildGuide();
    document.body.appendChild(layer);
    document.body.appendChild(built.guide);
    ui = {
      layer: layer,
      work: work,
      h: h,
      w: w,
      factor: factor,
      vat: vat,
      math: math,
      sum: sum,
      note: note,
      take: take,
      bang: bang,
      guide: built.guide,
      guideClose: built.guideClose
    };

    function onEdit() { paint(); }
    [h, w, factor].forEach(function (input) {
      input.addEventListener("input", onEdit);
    });
    factor.addEventListener("change", function () {
      var bridge = api();
      if (bridge) bridge.setFactor(factor.value);
    });
    vat.addEventListener("change", function () {
      var bridge = api();
      if (bridge) bridge.setVat(vatMode());
      paint();
    });
    take.addEventListener("click", function () {
      var bridge = api();
      var q = quote();
      if (!bridge || !q) return;
      var result = bridge.apply(q.price);
      if (result && result.ok) hide();
      else paint();
    });
    bang.addEventListener("click", function (e) {
      e.preventDefault();
      e.stopPropagation();
      toggleGuide();
    });
    closeBtn.addEventListener("click", hide);
    layer.addEventListener("click", function (e) { if (e.target === layer) hide(); });
    sheet.addEventListener("click", function (e) { e.stopPropagation(); });
    document.getElementById("wert-open").addEventListener("click", show);
    document.addEventListener("keydown", function (e) {
      if (!open || e.key !== "Escape") return;
      e.preventDefault();
      e.stopPropagation();
      if (guideOpen) hideGuide();
      else hide();
    }, true);
    root.addEventListener("hashchange", function () {
      if (open) fillFromWork(false);
    });
  }

  if (document.body) mount();
  else document.addEventListener("DOMContentLoaded", mount);
})(typeof window !== "undefined" ? window : this);
