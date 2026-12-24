/*
 * Bildschirmtastatur für das Wachenterminal (Touch-Bildschirm am Raspberry Pi).
 *
 * Erscheint nur, wenn ein Textfeld angetippt wird und gerade weder eine
 * Hardware-Tastatur noch eine Maus benutzt wird:
 *   - ein echter Tastendruck blendet sie aus und unterdrückt sie 10 Minuten,
 *   - eine frei bewegte Maus (Zeiger bewegt sich ohne gedrückte Taste) ebenso.
 * Ist sie unterdrückt, bietet eine kleine Taste unten rechts sie trotzdem an.
 *
 * Nur für Linux-Kiosk-Browser: Handys, Tablets, Windows und ChromeOS bringen
 * eigene Bildschirmtastaturen mit. Der Server bindet die Datei nur auf
 * registrierten Terminals und am Server selbst (localhost) ein.
 * Auf Anmeldeseiten kommt sie auch über die öffentliche Adresse, dort aber nur
 * auf einem Touch-Bildschirm (data-osk-touch-only).
 * Datumsfelder bekommen statt der Tasten eine eigene Auswahl mit großen Knöpfen.
 * Texte kommen aus data-osk-* von #osk-root; Ausgabe nur über textContent.
 */
(function () {
  "use strict";

  // Ein Zahlenfeld verwirft ungültige Zwischenstände wie „12.“ und beginnt dann
  // von vorn: Aus 12,50 würde 50. Deshalb zählt der getippte Text, und ins Feld
  // kommt nur, was schon eine Zahl ist. null = Taste ohne Wirkung.
  function numberInput(buffer, key) {
    var next = key === "{bksp}" ? buffer.slice(0, -1) : buffer + (key === "," ? "." : key);
    if (!/^-?\d*(\.\d*)?$/.test(next)) {
      return null;
    }
    var digits = next.replace(/\.$/, "").replace(/^(-?)\./, "$10.");
    return { buffer: next, value: digits === "-" ? "" : digits };
  }

  function pad(number) {
    return String(number).padStart(2, "0");
  }

  function dateValue(date, type) {
    var day = String(date.getFullYear()).padStart(4, "0") + "-" + pad(date.getMonth() + 1) + "-" + pad(date.getDate());
    var time = pad(date.getHours()) + ":" + pad(date.getMinutes());
    return type === "date" ? day : type === "time" ? time : day + "T" + time;
  }

  // Schritt in der Datumsauswahl; der 31. wird im kürzeren Monat zum Monatsletzten.
  function dateStep(date, unit, amount) {
    var next = new Date(date.getTime());
    if (unit === "month" || unit === "year") {
      var day = next.getDate();
      next.setDate(1);
      next.setMonth(next.getMonth() + (unit === "year" ? 12 * amount : amount));
      next.setDate(Math.min(day, new Date(next.getFullYear(), next.getMonth() + 1, 0).getDate()));
    } else if (unit === "day") {
      next.setDate(next.getDate() + amount);
    } else if (unit === "hour") {
      next.setHours(next.getHours() + amount);
    } else {
      next.setMinutes((Math.floor(next.getMinutes() / 5) + amount) * 5);
    }
    return next;
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { numberInput: numberInput, dateValue: dateValue, dateStep: dateStep };
    return;
  }

  var root = document.getElementById("osk-root");
  var ua = navigator.userAgent || "";
  if (!root || !/Linux/.test(ua) || /Android|CrOS/.test(ua)) {
    return;
  }
  if (root.hasAttribute("data-osk-touch-only") && !navigator.maxTouchPoints) {
    return;
  }

  var SUPPRESS_MS = 10 * 60 * 1000;
  var TEXT_TYPES = { "": 1, text: 1, search: 1, email: 1, url: 1, tel: 1, password: 1, number: 1 };
  var DATE_TYPES = { date: ["day", "month", "year"], time: ["hour", "minute"], "datetime-local": ["day", "month", "year", "hour", "minute"] };
  var LETTERS = [
    ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "ß", "{bksp}"],
    ["q", "w", "e", "r", "t", "z", "u", "i", "o", "p", "ü"],
    ["a", "s", "d", "f", "g", "h", "j", "k", "l", "ö", "ä", "{enter}"],
    ["{shift}", "y", "x", "c", "v", "b", "n", "m", ",", ".", "-", "{shift}"],
    ["{sym}", "@", "{space}", "?", "{hide}"]
  ];
  var SYMBOLS = [
    ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "{bksp}"],
    ["!", "\"", "§", "$", "%", "&", "/", "(", ")", "=", "?"],
    ["+", "*", "#", "'", "_", ":", ";", "<", ">", "€", "{enter}"],
    ["@", "[", "]", "{", "}", "\\", "|", "~", "^", "°"],
    ["{abc}", "{space}", "{hide}"]
  ];

  var hardwareAt = 0;
  var mouseAt = 0;
  var hoverMoves = 0;
  var hoverSince = 0;
  var target = null;
  var layer = "letters";
  var shift = false;
  var caps = false;
  var lastShiftAt = 0;

  function text(name, fallback) {
    return root.getAttribute("data-osk-" + name) || fallback;
  }

  function editable(el) {
    if (!el || el.disabled || el.readOnly || root.contains(el)) {
      return false;
    }
    if (el.tagName === "TEXTAREA") {
      return true;
    }
    return el.tagName === "INPUT" &&
      (Object.prototype.hasOwnProperty.call(TEXT_TYPES, typeOf(el)) || Boolean(dateUnits(el)));
  }

  function typeOf(el) {
    return (el.getAttribute("type") || "").toLowerCase();
  }

  function dateUnits(el) {
    var type = typeOf(el);
    // el.type: Kennt der Browser den Typ nicht, ist es ein Textfeld.
    return el.type === type && Object.prototype.hasOwnProperty.call(DATE_TYPES, type) ? DATE_TYPES[type] : null;
  }

  function decimalKey() {
    return (document.documentElement.lang || "de").indexOf("en") === 0 ? "." : ",";
  }

  function numericKind(el) {
    var mode = (el.getAttribute("inputmode") || "").toLowerCase();
    var type = (el.getAttribute("type") || "").toLowerCase();
    if (type === "tel" || mode === "tel") {
      return "+";
    }
    if (type === "number") {
      // Ganze Zahlen (Django setzt dann kein step) brauchen kein Komma.
      var step = el.getAttribute("step") || "1";
      return step === "any" || step.indexOf(".") >= 0 ? decimalKey() : " ";
    }
    if (mode === "decimal") {
      return ",";
    }
    return mode === "numeric" ? " " : "";
  }

  function suppressed() {
    var now = Date.now();
    return now - hardwareAt < SUPPRESS_MS || now - mouseAt < SUPPRESS_MS;
  }

  // ---- Darstellung ---------------------------------------------------------

  var toggle = document.createElement("button");
  toggle.type = "button";
  toggle.className = "osk-toggle";
  toggle.hidden = true;
  toggle.tabIndex = -1;
  toggle.textContent = "⌨";
  toggle.setAttribute("aria-label", text("show", "Tastatur einblenden"));
  document.body.appendChild(toggle);

  function keyLabel(key) {
    switch (key) {
      case "{bksp}": return ["⌫", text("backspace", "Löschen")];
      case "{enter}": return ["↵", text("enter", "Weiter")];
      case "{shift}": return ["⇧", text("shift", "Umschalt")];
      case "{sym}": return ["&123", text("symbols", "Sonderzeichen")];
      case "{abc}": return ["ABC", text("letters", "Buchstaben")];
      case "{space}": return [" ", text("space", "Leertaste")];
      case "{hide}": return ["⌨ ▾", text("hide", "Tastatur ausblenden")];
      default: return [(shift || caps) ? key.toUpperCase() : key, ""];
    }
  }

  function rowsFor() {
    var kind = target ? numericKind(target) : "";
    if (kind) {
      return [
        ["1", "2", "3"],
        ["4", "5", "6"],
        ["7", "8", "9"],
        [kind === " " ? "{gap}" : kind, "0", "{bksp}"],
        ["{hide}", "{enter}"]
      ];
    }
    return layer === "symbols" ? SYMBOLS : LETTERS;
  }

  function clearRoot() {
    while (root.firstChild) {
      root.removeChild(root.firstChild);
    }
  }

  // ---- Datumsauswahl -------------------------------------------------------

  function currentDate(el) {
    var match = /^(?:(\d{4,})-(\d\d)-(\d\d))?T?(?:(\d\d):(\d\d))?/.exec(el.value || "");
    var now = new Date();
    if (!el.value || !match) {
      now.setHours(now.getHours() + 1, 0, 0, 0);
      return now;
    }
    return new Date(
      match[1] ? Number(match[1]) : now.getFullYear(), match[2] ? Number(match[2]) - 1 : now.getMonth(),
      match[3] ? Number(match[3]) : now.getDate(), Number(match[4] || 0), Number(match[5] || 0)
    );
  }

  function setDate(date) {
    target.value = date ? dateValue(date, typeOf(target)) : "";
    changed(target);
    target.dispatchEvent(new Event("change", { bubbles: true }));
    renderDate();
  }

  function dateButton(label, className, action, name) {
    var button = document.createElement("button");
    button.type = "button";
    button.tabIndex = -1;
    button.className = "osk-key " + className;
    button.setAttribute("data-date", action);
    button.textContent = label;
    if (name) {
      button.setAttribute("aria-label", name);
    }
    return button;
  }

  function renderDate() {
    var units = dateUnits(target);
    var date = currentDate(target);
    var values = {
      day: date.toLocaleDateString(document.documentElement.lang || "de", { weekday: "short", day: "numeric" }),
      month: date.toLocaleDateString(document.documentElement.lang || "de", { month: "short" }),
      year: String(date.getFullYear()), hour: pad(date.getHours()), minute: pad(date.getMinutes())
    };
    clearRoot();
    root.classList.remove("osk-numeric");
    if (units[0] === "day") {
      var quick = document.createElement("div");
      quick.className = "osk-row";
      quick.appendChild(dateButton(text("today", "Heute"), "osk-special", "in:0"));
      quick.appendChild(dateButton(text("tomorrow", "Morgen"), "osk-special", "in:1"));
      quick.appendChild(dateButton(text("next-week", "In 7 Tagen"), "osk-special", "in:7"));
      root.appendChild(quick);
    }
    [1, 0, -1].forEach(function (amount) {
      var line = document.createElement("div");
      line.className = "osk-row";
      units.forEach(function (unit) {
        if (amount) {
          line.appendChild(dateButton(amount > 0 ? "+" : "−", "", unit + ":" + amount,
            text(unit, unit) + (amount > 0 ? " +" : " −")));
          return;
        }
        var value = document.createElement("span");
        value.className = "osk-date-value";
        value.textContent = target.value ? values[unit] : text(unit, unit);
        line.appendChild(value);
      });
      root.appendChild(line);
    });
    var last = document.createElement("div");
    last.className = "osk-row";
    if (!target.required) {
      last.appendChild(dateButton(text("clear", "Leeren"), "osk-special", "clear"));
    }
    last.appendChild(dateButton(text("done", "Fertig"), "osk-special osk-enter", "done"));
    root.appendChild(last);
  }

  function pressDate(action) {
    var parts = action.split(":");
    var date = currentDate(target);
    if (action === "done") {
      hide(true);
    } else if (action === "clear") {
      setDate(null);
    } else if (parts[0] === "in") {
      var today = new Date();
      today.setHours(date.getHours(), date.getMinutes(), 0, 0);
      setDate(dateStep(today, "day", Number(parts[1])));
    } else {
      // Im leeren Feld trägt die erste Berührung den angezeigten Ausgangswert ein.
      setDate(target.value ? dateStep(date, parts[0], Number(parts[1])) : date);
    }
  }

  function render() {
    if (target && dateUnits(target)) {
      renderDate();
      return;
    }
    clearRoot();
    var rows = rowsFor();
    root.classList.toggle("osk-numeric", Boolean(target && numericKind(target)));
    rows.forEach(function (row) {
      var line = document.createElement("div");
      line.className = "osk-row";
      row.forEach(function (key) {
        if (key === "{gap}") {
          var gap = document.createElement("span");
          gap.className = "osk-key osk-gap";
          line.appendChild(gap);
          return;
        }
        var button = document.createElement("button");
        var label = keyLabel(key);
        button.type = "button";
        button.tabIndex = -1;
        button.className = "osk-key";
        button.setAttribute("data-key", key);
        button.textContent = label[0];
        if (label[1]) {
          button.setAttribute("aria-label", label[1]);
          button.classList.add("osk-special", "osk-" + key.replace(/[{}]/g, ""));
        }
        if (key === "{shift}" && (shift || caps)) {
          button.classList.add(caps ? "is-locked" : "is-active");
        }
        line.appendChild(button);
      });
      root.appendChild(line);
    });
    if (typeOf(target) === "number" && numericKind(target) !== " ") {
      // Das Zahlenfeld zeigt „12,“ nicht an; diese Zeile schon.
      var typed = document.createElement("output");
      typed.className = "osk-typed";
      root.insertBefore(typed, root.firstChild);
      showTyped();
    }
  }

  // ---- Tastatur im modalen Dialog --------------------------------------------

  // Ein modaler Dialog liegt über allem und sperrt den Rest der Seite. Die
  // Tastatur muss deshalb in ihm hängen, sonst kommt kein Tastendruck an.
  function place() {
    var dialog = target.closest("dialog");
    var host = dialog && dialog.matches(":modal") ? dialog : document.body;
    if (root.parentNode !== host) {
      leaveDialog();
      host.appendChild(root);
      host.appendChild(toggle);
    }
  }

  function leaveDialog() {
    var dialog = root.closest("dialog");
    if (dialog) {
      fitDialog(dialog, 0);
      document.body.appendChild(root);
      document.body.appendChild(toggle);
    }
  }

  function fitDialog(dialog, height) {
    dialog.classList.toggle("osk-dialog", height > 0);
    dialog.style.maxHeight = height > 0 ? Math.max(160, window.innerHeight - height - 16) + "px" : "";
  }

  document.addEventListener("close", function (event) {
    if (event.target.contains(root)) {
      target = null;
      hide(false);
      leaveDialog();
    }
  }, true);

  function show() {
    if (!target) {
      return;
    }
    place();
    render();
    root.hidden = false;
    toggle.hidden = true;
    keepVisible();
  }

  // Das aktive Feld liegt immer über der Tastatur: Platz unten schaffen und
  // nur so weit scrollen wie nötig.
  // Oben zählt die mitlaufende Terminal-Leiste, nicht der Fensterrand.
  function keepVisible() {
    var height = root.getBoundingClientRect().height;
    var dialog = root.closest("dialog");
    if (dialog) {
      fitDialog(dialog, height);
      target.scrollIntoView({ block: "nearest" });
      return;
    }
    document.body.style.paddingBottom = Math.ceil(height + 16) + "px";
    var bar = document.querySelector(".terminal-session-bar");
    var top = (bar ? bar.getBoundingClientRect().height : 0) + 8;
    var limit = window.innerHeight - height - 16;
    limitField(limit - top);
    var rect = target.getBoundingClientRect();
    if (rect.bottom > limit || rect.top < top) {
      window.scrollBy(0, rect.top < top ? rect.top - top : rect.bottom - limit);
    }
    followCaret(target);
  }

  // Ein hohes Textfeld wird vorübergehend so niedrig, dass es ganz sichtbar bleibt.
  var limited = null;
  function limitField(space) {
    if (limited && limited !== target) {
      limited.style.maxHeight = "";
      limited.style.minHeight = "";
      limited = null;
    }
    if (target && target.tagName === "TEXTAREA" && (limited || target.offsetHeight > space)) {
      limited = target;
      target.style.minHeight = "0";
      target.style.maxHeight = Math.max(72, space) + "px";
    }
  }

  function followCaret(el) {
    if (el.tagName === "TEXTAREA" && el.selectionEnd === el.value.length) {
      el.scrollTop = el.scrollHeight;
    }
  }

  function hide(keepToggle) {
    root.hidden = true;
    document.body.style.paddingBottom = "";
    if (limited) {
      limited.style.maxHeight = "";
      limited.style.minHeight = "";
      limited = null;
    }
    var dialog = root.closest("dialog");
    if (dialog) {
      fitDialog(dialog, 0);
    }
    toggle.hidden = !(keepToggle && target);
  }

  // ---- Eingabe -------------------------------------------------------------

  function selection(el) {
    try {
      if (typeof el.selectionStart === "number") {
        return [el.selectionStart, el.selectionEnd];
      }
    } catch (error) {
      // type=email/number kennen keine Auswahl
    }
    return null;
  }

  function changed(el) {
    el.dispatchEvent(new Event("input", { bubbles: true }));
  }

  // Getippter Text je Zahlenfeld, gültig solange niemand sonst das Feld ändert.
  var numbers = new WeakMap();

  function typedNumber(el) {
    var state = numbers.get(el);
    return state && state.value === el.value ? state.buffer : el.value;
  }

  function showTyped() {
    var typed = root.querySelector(".osk-typed");
    if (typed) {
      typed.textContent = typedNumber(target).replace(".", decimalKey()) || "0";
    }
  }

  function typeNumber(key) {
    var el = target;
    var state = numberInput(typedNumber(el), key);
    if (!state) {
      return;
    }
    el.value = state.value;
    state.value = el.value;
    numbers.set(el, state);
    showTyped();
    changed(el);
  }

  function insert(value) {
    var el = target;
    if (typeOf(el) === "number") {
      typeNumber(value);
      return;
    }
    var range = selection(el);
    var removed = range ? range[1] - range[0] : 0;
    if (el.maxLength >= 0 && el.value.length - removed + value.length > el.maxLength) {
      return;
    }
    if (range) {
      el.setRangeText(value, range[0], range[1], "end");
    } else {
      el.value += value;
    }
    followCaret(el);
    changed(el);
  }

  function backspace() {
    var el = target;
    if (typeOf(el) === "number") {
      typeNumber("{bksp}");
      return;
    }
    var range = selection(el);
    if (!range) {
      el.value = el.value.slice(0, -1);
    } else if (range[0] !== range[1]) {
      el.setRangeText("", range[0], range[1], "end");
    } else if (range[0] > 0) {
      el.setRangeText("", range[0] - 1, range[0], "end");
    }
    changed(el);
  }

  function fieldsAfter(el) {
    var scope = el.form || document;
    var fields = Array.prototype.filter.call(scope.querySelectorAll("input, textarea"), function (field) {
      return editable(field) && field.offsetParent !== null;
    });
    return fields.slice(fields.indexOf(el) + 1);
  }

  function enter() {
    var el = target;
    if (el.tagName === "TEXTAREA") {
      insert("\n");
      return;
    }
    var next = fieldsAfter(el)[0];
    if (next) {
      target = next;
      next.focus();
      show();
      return;
    }
    hide(false);
    if (el.form && typeof el.form.requestSubmit === "function") {
      el.form.requestSubmit();
    }
  }

  function press(key) {
    if (!target) {
      return;
    }
    switch (key) {
      case "{bksp}": backspace(); return;
      case "{enter}": enter(); return;
      case "{space}": insert(" "); return;
      case "{hide}": hide(true); return;
      case "{sym}": layer = "symbols"; render(); return;
      case "{abc}": layer = "letters"; render(); return;
      case "{shift}":
        // Einmal: nächster Buchstabe groß; zweimal schnell: Feststelltaste.
        var now = Date.now();
        if (caps) {
          caps = false;
          shift = false;
        } else if (shift && now - lastShiftAt < 400) {
          caps = true;
          shift = false;
        } else {
          shift = !shift;
        }
        lastShiftAt = now;
        render();
        return;
      default:
        insert((shift || caps) ? key.toUpperCase() : key);
        if (shift) {
          shift = false;
          render();
        }
    }
  }

  // Tasten nehmen dem Textfeld nie den Fokus.
  function keepFocus(event) {
    if (event.target.closest(".osk-key, .osk-toggle")) {
      event.preventDefault();
    }
  }
  document.addEventListener("pointerdown", keepFocus, true);
  document.addEventListener("mousedown", keepFocus, true);

  root.addEventListener("click", function (event) {
    var key = event.target.closest("[data-key]");
    if (key) {
      press(key.getAttribute("data-key"));
      return;
    }
    var date = event.target.closest("[data-date]");
    if (date && target) {
      pressDate(date.getAttribute("data-date"));
    }
  });

  toggle.addEventListener("click", function () {
    hardwareAt = 0;
    mouseAt = 0;
    show();
  });

  // ---- Erkennung -----------------------------------------------------------

  document.addEventListener("keydown", function (event) {
    // Nur echte Tasten; die Bildschirmtastatur erzeugt keine keydown-Ereignisse.
    if (event.isTrusted && event.key && event.key !== "Unidentified") {
      hardwareAt = Date.now();
      if (!root.hidden) {
        hide(false);
      }
    }
  }, true);

  document.addEventListener("pointermove", function (event) {
    // Eine echte Maus bewegt den Zeiger ohne gedrückte Taste; Touch (auch als
    // Maus emuliert) nicht. Erst viele solche Bewegungen zählen als Maus.
    if (event.pointerType !== "mouse" || event.buttons !== 0) {
      return;
    }
    var now = Date.now();
    if (now - hoverSince > 1500) {
      hoverSince = now;
      hoverMoves = 0;
    }
    hoverMoves += 1;
    if (hoverMoves > 12) {
      mouseAt = now;
    }
  }, { passive: true });

  document.addEventListener("pointerdown", function (event) {
    if (event.pointerType === "touch" || event.pointerType === "pen") {
      mouseAt = 0;
      hoverMoves = 0;
    }
  }, { capture: true, passive: true });

  document.addEventListener("click", function (event) {
    var el = event.target;
    if (!editable(el)) {
      return;
    }
    target = el;
    layer = "letters";
    if (suppressed()) {
      hide(true);
    } else {
      show();
    }
  });

  document.addEventListener("focusin", function (event) {
    if (editable(event.target)) {
      target = event.target;
      place();
      if (root.hidden) {
        toggle.hidden = false;
      } else {
        render();
        keepVisible();
      }
    }
  });

  document.addEventListener("focusout", function () {
    window.setTimeout(function () {
      if (!editable(document.activeElement)) {
        target = null;
        hide(false);
      }
    }, 0);
  });
})();
