// The website's shared behaviour, for the docs (theme/) and the store's page: the button legend and Xbox controllers.
// tools/site_words.py copies it to the store.
(function () {
  "use strict";
  var one = function (s) { return document.querySelector(s); };

  function search() {
    var box = one("[data-search]");
    if (!box) { return; }
    box.focus();
    box.scrollIntoView({ block: "nearest" });
    box.select();
  }
  function language() { var pick = one("[data-language]"); if (pick) { pick.focus(); try { pick.showPicker(); } catch (e) { /* needs a click */ } } }
  // The section before or after this one, round from the last to the first.
  function section(step) {
    var links = Array.prototype.slice.call(document.querySelectorAll(".sections a")),
        at = links.findIndex(function (a) { return a.hasAttribute("aria-current"); });
    if (links.length) { links[(at + step + links.length) % links.length].click(); }
  }
  function back() {
    var open = one("dialog[open]");
    if (open) { open.close(); } else { history.back(); }
  }
  var actions = { search: search, language: language, sections: function () { section(1); } };
  document.addEventListener("click", function (e) {
    var button = e.target.closest && e.target.closest("[data-do]");
    if (button) { actions[button.dataset.do](); }
  });

  // An Xbox controller moves the focus from one link or button to the next in the direction pressed.
  function targets() {
    var root = one("dialog[open]") || document;
    return Array.prototype.filter.call(root.querySelectorAll("a[href], button, input, select, summary"), function (el) {
      if (el.disabled || el.closest(".legend, .skip")) { return false; }
      var r = el.getBoundingClientRect();
      return r.width > 1 && r.height > 1 && getComputedStyle(el).visibility !== "hidden";
    });
  }
  function move(dx, dy) {
    var all = targets(), from = document.activeElement, best = null, least = Infinity;
    if (all.indexOf(from) < 0) {
      best = all.find(function (el) { return el.getBoundingClientRect().top >= 0; }) || all[0];
    } else {
      var a = from.getBoundingClientRect();
      all.forEach(function (el) {
        if (el === from) { return; }
        var b = el.getBoundingClientRect(),
            ahead = dx ? (dx > 0 ? b.left - a.right : a.left - b.right) : (dy > 0 ? b.top - a.bottom : a.top - b.bottom),
            aside = dx ? Math.max(0, b.top - a.bottom, a.top - b.bottom) : Math.max(0, b.left - a.right, a.left - b.right),
            middle = dx ? Math.abs((b.top + b.bottom - a.top - a.bottom) / 2) : Math.abs((b.left + b.right - a.left - a.right) / 2);
        if (ahead < -4 || (dx && aside > 0)) { return; }
        var score = Math.max(0, ahead) + aside * 3 + middle * .3;
        if (score < least) { least = score; best = el; }
      });
    }
    if (best) { best.focus({ focusVisible: true }); best.scrollIntoView({ block: "nearest" }); }
  }
  function press() {
    var el = document.activeElement;
    if (!el || el === document.body) { return; }
    if (el.tagName === "SELECT") {
      el.selectedIndex = (el.selectedIndex + 1) % el.options.length;
      el.dispatchEvent(new Event("input", { bubbles: true }));
      if (!el.hasAttribute("data-language")) { el.dispatchEvent(new Event("change", { bubbles: true })); }
    } else { el.click(); }
  }
  var buttons = {
    0: press, 1: back, 2: search, 3: language, 4: function () { section(-1); }, 5: function () { section(1); },
    6: function () { scrollBy(0, -innerHeight * .8); }, 7: function () { scrollBy(0, innerHeight * .8); },
    12: function () { move(0, -1); }, 13: function () { move(0, 1); }, 14: function () { move(-1, 0); }, 15: function () { move(1, 0); }
  };
  var held = {}, running = false;
  function read(now) {
    var down = {}, any = false;
    Array.prototype.forEach.call(navigator.getGamepads(), function (pad) {
      if (!pad || !pad.connected || pad.mapping !== "standard") { return; }
      any = true;
      pad.buttons.forEach(function (b, i) { if (b.pressed) { down[i] = true; } });
      var x = pad.axes[0] || 0, y = pad.axes[1] || 0;
      if (Math.abs(x) > .6 || Math.abs(y) > .6) { down[Math.abs(x) > Math.abs(y) ? (x > 0 ? 15 : 14) : (y > 0 ? 13 : 12)] = true; }
    });
    Object.keys(buttons).forEach(function (i) {
      if (!down[i]) { delete held[i]; return; }
      // A direction held repeats, as in the dashboard: after 350 ms, then every 180.
      if (held[i] === undefined) { held[i] = now + 350; } else if (i >= 12 && now >= held[i]) { held[i] = now + 180; } else { return; }
      if (document.hasFocus()) { buttons[i](); }
    });
    var hint = one("[data-pad]");
    if (hint) { hint.hidden = !any; }
    running = any;
    if (any) { requestAnimationFrame(read); }
  }
  function start() {
    if (running || !navigator.getGamepads) { return; }
    running = true;
    // Buttons already down as the page opens (the one that opened it) wait until they're let go.
    Array.prototype.forEach.call(navigator.getGamepads(), function (pad) {
      if (pad) { pad.buttons.forEach(function (b, i) { if (b.pressed) { held[i] = Infinity; } }); }
    });
    requestAnimationFrame(read);
  }
  addEventListener("gamepadconnected", start);
})();
