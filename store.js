// The store's page: its language, the filters, and an item's details. The items are in the page already (store/web.py),
// so without this it's a list of links; index.json has the rest of what the details show.
(function () {
  "use strict";
  var one = function (s) { return document.querySelector(s); },
      all = function (s) { return Array.prototype.slice.call(document.querySelectorAll(s)); },
      SITE = "https://digiex.github.io/Silverdash360/", PAGE = 24,
      words = JSON.parse(one("#words").textContent), sources = JSON.parse(one("#sources").textContent),
      covers = all("#items .cover"), query = new URLSearchParams(location.search);

  // The language: the address's, the one picked on Silverdash360's site or here, or the browser's.
  function known(tag) {
    var t = String(tag).toLowerCase(), main = t.split(/[-_]/)[0];
    if (main === "zh") { return /hant|tw|hk|mo/.test(t) ? "zh_TW" : "zh_CN"; }
    if (main === "no" || main === "nn") { return "nb"; }
    return words[main] ? main : null;
  }
  var picked = query.get("lang");
  try { picked = picked || localStorage.getItem("silverdash360-language"); } catch (e) { /* not kept */ }
  var code = (picked ? [picked] : navigator.languages || [navigator.language]).map(known).filter(Boolean)[0] || "en", w;
  function say(text, value) { return text.replace("{0}", value); }
  function number(n) {
    var rule = "other";
    try { rule = new Intl.PluralRules(code.replace("_", "-")).select(n); } catch (e) { /* English's */ }
    return say(w[rule] || w.other, n);
  }
  function translate() {
    w = words[code];
    document.documentElement.lang = { zh_TW: "zh-Hant", zh_CN: "zh-Hans" }[code] || code;
    all("[data-t]").forEach(function (el) { el.textContent = w[el.dataset.t]; });
    all("[data-label]").forEach(function (el) { el.setAttribute("aria-label", w[el.dataset.label]); });
    one("#q").placeholder = w.search;
    one("#site-docs").textContent = code === "de" ? w.docs : w.docs.toLowerCase();
    var base = SITE + (code === "en" ? "" : code + "/");
    all("[data-site]").forEach(function (a) { a.href = base + a.dataset.site; });
    one("[data-language]").value = code;
    document.title = w.store.charAt(0).toUpperCase() + w.store.slice(1) + " - Silverdash360";
  }
  one("[data-language]").addEventListener("change", function () {
    code = this.value;
    try { localStorage.setItem("silverdash360-language", code); } catch (e) { /* not kept */ }
    query.delete("lang");
    translate(); draw();
  });

  // The filters, each kept in the address so a filtered page can be linked to.
  var state = { platform: query.get("platform") || "", category: query.get("category") || "", source: query.get("source") || "",
                q: query.get("q") || "", sort: query.get("sort") || "" }, shown = PAGE;
  function runs(el, platform) { return !platform || el.dataset.platform === platform || el.dataset.platform === "managed"; }
  function fits(el, but) {
    return (but === "platform" || runs(el, state.platform)) && (but === "category" || !state.category || el.dataset.category === state.category) &&
      (!state.source || el.dataset.source === state.source) &&
      state.q.toLowerCase().split(/\s+/).every(function (part) { return el.dataset.find.indexOf(part) >= 0; });
  }
  function buttons(box, key, names) {
    if (!box.children.length || !box.querySelector("button")) {
      Object.keys(names).reverse().forEach(function (value) {
        var b = document.createElement("button");
        b.type = "button"; b.dataset.value = value; b.append(document.createElement("span"), document.createElement("b"));
        b.addEventListener("click", function () { state[key] = value; shown = PAGE; draw(); });
        box.prepend(b);
      });
    }
    all("#" + box.id + " button").forEach(function (b) {
      var value = b.dataset.value;
      b.firstChild.textContent = names[value];
      b.lastChild.textContent = covers.filter(function (el) {
        return fits(el, key) && (key === "platform" ? runs(el, value) : !value || el.dataset.category === value);
      }).length;
      b.setAttribute("aria-pressed", String(state[key] === value));
    });
  }
  function options(select, key, names) {
    select.replaceChildren.apply(select, Object.keys(names).map(function (value) { return new Option(names[value], value, false, state[key] === value); }));
  }
  function draw() {
    buttons(one("#platforms"), "platform", { "": w.any_platform, xbox360: "Xbox 360", windows: "Windows" });
    buttons(one("#categories"), "category", { "": w.everything, games: w.games, apps: w.apps, plugins: w.plugins, shells: w.shells, dashlaunch: w.dashlaunch });
    options(one("#source"), "source", Object.assign({ "": w.every_source }, sources));
    options(one("#sort"), "sort", { "": w.pictures_first, name: w.by_name, size: w.by_size });
    var list = covers.filter(function (el) { return fits(el); }), box = one("#items");
    list.sort(function (a, b) {
      return (state.sort === "size" ? b.dataset.size - a.dataset.size : state.sort === "" ? b.dataset.picture - a.dataset.picture : 0) ||
        a.dataset.order - b.dataset.order;
    });
    covers.forEach(function (el) { el.parentNode.hidden = true; });
    list.forEach(function (el, i) { el.parentNode.hidden = i >= shown; box.appendChild(el.parentNode); });
    one("#count").textContent = number(list.length);
    one("#none").hidden = list.length > 0;
    one("#more").hidden = list.length <= shown;
    var kept = new URLSearchParams();
    if (query.get("lang")) { kept.set("lang", query.get("lang")); }
    Object.keys(state).forEach(function (k) { if (state[k]) { kept.set(k, state[k]); } });
    history.replaceState(history.state, "", location.pathname + (String(kept) ? "?" + kept : "") + location.hash);
  }
  one("#q").addEventListener("input", function () { state.q = this.value.trim(); shown = PAGE; draw(); });
  ["source", "sort"].forEach(function (key) {
    one("#" + key).addEventListener("change", function () { state[key] = this.value; shown = PAGE; draw(); });
  });
  one("#more").addEventListener("click", function () {
    var first = all("#items li:not([hidden])").length;
    shown += PAGE; draw();
    var next = all("#items li:not([hidden]) .cover")[first];
    if (next) { next.focus(); }
  });

  // An item's details, at an address of its own (#id): Back closes them.
  var dialog = one("dialog"), index = null, opened = false;
  function load() {
    index = index || fetch("index.json").then(function (r) { return r.json(); });
    return index;
  }
  function el(tag, text, name) { var e = document.createElement(tag); if (text) { e.textContent = text; } if (name) { e.className = name; } return e; }
  // A link from the index: to the web, and nothing else.
  function link(text, url, name) { var a = el("a", text, "button" + (name || "")); a.href = /^https?:\/\//i.test(url) ? url : "#"; return a; }
  function size(item) {
    var bytes = (item.package || {}).size;
    return item.sizeText || (bytes ? bytes < 1048576 ? Math.ceil(bytes / 1024) + " KB" : (bytes / 1048576).toLocaleString(document.documentElement.lang, { maximumFractionDigits: 1 }) + " MB" : "");
  }
  function show(id) {
    var cover = covers.filter(function (c) { return c.dataset.id === id; })[0];
    if (!cover) { return; }
    load().then(function (data) {
      var item = data.apps.filter(function (a) { return a.id === id; })[0], box = one("#detail"), side = el("div"), facts = el("dl"),
          text = el("div"), shots = el("div"), picture = cover.cloneNode(true);
      if (!item || decodeURIComponent(location.hash.slice(1)) !== id) { return; }
      // The cover without its link: it's a picture here.
      var still = el("div", "", "cover"); still.append.apply(still, Array.from(picture.childNodes)); side.appendChild(still);
      function fact(name, value) { if (value) { facts.append(el("dt", name), el("dd", value)); } }
      var title = el("h2", item.name); title.id = "detail-name";
      text.append(title, el("p", say(w.by, item.author) + "  ·  " + say(w.version, item.version) + (item.via ? "  ·  " + say(w.from, sources[item.via.id] || item.via.name) : ""), "facts"), el("div", item.description || item.summary, "text"));
      fact(w.platform, { xbox360: "Xbox 360", windows: "Windows", managed: "Xbox 360, Windows" }[item.platform] || item.platform);
      fact(w.size, size(item));
      fact(w.needs, item.needs);
      if (item.attested) { fact("✓", w.attested); }
      text.appendChild(facts);
      var web = /^https:\/\/github\.com\//i.test(item.source);
      text.appendChild(link(web ? "GitHub" : sources[(item.via || {}).id] || item.source, item.releaseUrl || item.source, " first"));
      if (item.homepage && item.homepage !== item.source) { text.appendChild(link(item.homepage.replace(/^https?:\/\/(www\.)?/, "").split("/")[0], item.homepage)); }
      shots.id = "shots";
      (item.screenshots || []).forEach(function (url) { var img = el("img"); img.src = url; img.alt = ""; img.loading = "lazy"; shots.appendChild(img); });
      box.replaceChildren(side, text, shots);
      if (!dialog.open) { dialog.showModal(); }
      dialog.scrollTop = 0;
    }).catch(function () { index = null; location.href = cover.href; });
  }
  covers.forEach(function (c) {
    c.addEventListener("click", function (e) {
      if (e.ctrlKey || e.metaKey || e.shiftKey || !dialog.showModal) { return; }
      e.preventDefault();
      opened = true;
      history.pushState(null, "", "#" + encodeURIComponent(c.dataset.id));
      show(c.dataset.id);
    });
  });
  function follow() { var id = decodeURIComponent(location.hash.slice(1)); if (id) { show(id); } else if (dialog.open) { opened = false; dialog.close(); } }
  addEventListener("popstate", follow);
  dialog.addEventListener("close", function () {
    if (!location.hash) { return; }
    // Closed by its button or B: the address goes back to the list's.
    if (opened) { opened = false; history.back(); } else { history.replaceState(null, "", location.pathname + location.search); }
  });
  dialog.addEventListener("click", function (e) { if (e.target === dialog || e.target.id === "close") { dialog.close(); } });

  document.body.classList.add("ready");
  all("[data-script]").forEach(function (e) { e.hidden = false; });
  one("#q").value = state.q;
  translate(); draw(); follow();
})();
