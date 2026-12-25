/*
 * Deklarative UI-Bausteine für CSP ohne 'unsafe-inline'.
 *
 * Templates beschreiben Verhalten nur über data-Attribute; dieses Script
 * verdrahtet sie. Damit gibt es keine Inline-Handler (onclick=…), keine
 * Inline-Skripte und keine style-Attribute, die die Content-Security-Policy
 * blockieren würde. Werte aus Attributen werden nie als HTML interpretiert.
 *
 *   data-order="3"                 CSS-Reihenfolge (Leiste, „Mehr“)
 *   data-band="#aabbcc"            Farbband einer Aufgabe (--band)
 *   data-bar="42"                  Füllstand 0–100 % eines Balkens
 *   data-shift-band data-now="875" Schichtband: Jetzt-Marke rückt im Minutentakt
 *   data-modal-open="id"           öffnet <div class="wb-modal" id="id" hidden>
 *     data-modal-action="/pfad/"   … und setzt action des [data-modal-form]
 *     data-modal-label="Text"      … und den Text von [data-modal-label-target]
 *   data-modal-close               schließt das umgebende Modal
 *   data-auto-submit               sendet das Formular bei Änderung ab
 *   data-show-when="repeat=weekly|monthly month_week="
 *                                  zeigt den Block nur, wenn jedes genannte Feld des
 *                                  Formulars einen der Werte hat (leer = nichts gewählt);
 *                                  ausgeblendete Felder prüft und sendet der Browser nicht
 *   data-print                     öffnet den Druckdialog
 *   data-confirm="Frage?"          Formular nur nach Bestätigung absenden
 *   data-submit-once               Formular nur einmal absenden; nach „Zurück“ im
 *                                  Browser wieder frei. Ohne das Attribut ist jedes
 *                                  POST-Formular nach dem Absenden 10 s gesperrt
 *                                  (Doppeltipp); Ausnahme: data-submit-repeat
 *   data-password-reveal="Text"    Formular: Knopf „Passwort anzeigen“ an jedem
 *     data-password-hide="Text"    … Passwortfeld (autocomplete enthält „password“)
 *   data-scanner                   Kamera-Scanner im Modal (siehe unten)
 *   data-filter-input="selector"   Live-Filter über Karten (Seite „Mehr“)
 *   data-pin-pad="input-id"        Ziffernblock für ein Code-Feld (Wachenterminal)
 *     data-pin-key="7|back|clear"  … Taste; bei voller Länge wird abgesendet
 *   data-pin-dots="input-id"       Punkte-Anzeige der eingegebenen Ziffern
 *   data-lock-screen               Sperrbildschirm: Antippen öffnet [data-unlock-panel]
 *   data-idle-logout="120"         sendet dieses Formular nach N Sekunden ohne
 *                                  Eingabe ab; Restzeit in [data-idle-countdown];
 *                                  20 s vorher erscheinen [data-idle-warning] und
 *                                  [data-idle-extend] („Weiter arbeiten“)
 *     data-idle-ping="/pfad/"      … meldet echte Bedienung gedrosselt an den Server,
 *                                  damit dort dieselbe Frist läuft wie in der Anzeige
 *   data-terminal-device           (body) fremde Adressen und neue Fenster öffnen sich
 *                                  nicht, sondern in #terminal-viewer: Ohne Tastatur
 *                                  gibt es dort keinen Weg zurück
 *   data-checklist-progress        Formular mit Prüfpunkten ([data-item-id]): zeigt in
 *                                  [data-progress-box] „x von y beantwortet“ (Fortschritt,
 *                                  kein Live-Bereich); ohne JS bleibt der Kasten verborgen
 *   data-theme-toggle              wechselt hell/dunkel; die Wahl liegt im Cookie
 *                                  wb_theme, damit der Server sie beim nächsten
 *                                  Laden ohne Aufblitzen setzt
 */
(function () {
  "use strict";

  function each(selector, root, fn) {
    Array.prototype.forEach.call((root || document).querySelectorAll(selector), fn);
  }

  function applyLayoutHints(root) {
    each("[data-order]", root, function (el) {
      var value = parseInt(el.getAttribute("data-order"), 10);
      if (!isNaN(value)) {
        el.style.order = String(value);
      }
    });
    each("[data-band]", root, function (el) {
      var color = el.getAttribute("data-band") || "";
      if (/^#[0-9a-fA-F]{3,8}$/.test(color)) {
        el.style.setProperty("--band", color);
      }
    });
    each("[data-bar]", root, function (el) {
      var value = parseFloat(el.getAttribute("data-bar"));
      if (!isNaN(value)) {
        el.style.width = Math.max(0, Math.min(100, value)) + "%";
      }
    });
  }

  // --- Modals -------------------------------------------------------------

  var lastTrigger = null;
  var inertedByModal = [];

  var FOCUSABLE = "a[href], button:not([disabled]), input:not([type=hidden]):not([disabled]), " +
    "select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex='-1'])";

  // Alles außerhalb des Modals wird für Tastatur und Screenreader gesperrt
  // (aria-modal allein verhindert das nicht überall).
  function inertBackground(modal) {
    var node = modal;
    while (node && node !== document.body) {
      var parent = node.parentElement;
      if (!parent) {
        break;
      }
      Array.prototype.forEach.call(parent.children, function (sibling) {
        // Die Bildschirmtastatur bleibt bedienbar, sonst nimmt das Modal keinen Text an.
        if (sibling !== node && !sibling.inert && sibling.tagName !== "SCRIPT" &&
            !sibling.matches("#osk-root, .osk-toggle")) {
          sibling.inert = true;
          inertedByModal.push(sibling);
        }
      });
      node = parent;
    }
  }

  function releaseBackground() {
    inertedByModal.forEach(function (el) {
      el.inert = false;
    });
    inertedByModal = [];
  }

  function trapTab(event, modal) {
    var items = Array.prototype.filter.call(modal.querySelectorAll(FOCUSABLE), function (el) {
      return !el.hidden && el.offsetParent !== null;
    });
    if (!items.length) {
      event.preventDefault();
      return;
    }
    var first = items[0];
    var last = items[items.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  }

  function openModal(modal, trigger) {
    if (!modal) {
      return;
    }
    if (trigger) {
      var action = trigger.getAttribute("data-modal-action");
      if (action) {
        each("[data-modal-form]", modal, function (form) {
          form.setAttribute("action", action);
        });
      }
      var label = trigger.getAttribute("data-modal-label");
      if (label !== null) {
        each("[data-modal-label-target]", modal, function (el) {
          el.textContent = label;
        });
      }
    }
    lastTrigger = trigger || null;
    modal.hidden = false;
    releaseBackground();
    inertBackground(modal);
    document.body.classList.add("has-open-modal");
    var focusTarget = modal.querySelector("[autofocus], input:not([type=hidden]), select, textarea, button");
    if (focusTarget) {
      focusTarget.focus();
    }
    modal.dispatchEvent(new CustomEvent("wb:modal-open", { bubbles: true }));
  }

  function closeModal(modal) {
    if (!modal || modal.hidden) {
      return;
    }
    modal.hidden = true;
    releaseBackground();
    if (!document.querySelector(".wb-modal:not([hidden])")) {
      document.body.classList.remove("has-open-modal");
    }
    modal.dispatchEvent(new CustomEvent("wb:modal-close", { bubbles: true }));
    if (lastTrigger && document.contains(lastTrigger)) {
      lastTrigger.focus();
    }
    lastTrigger = null;
  }

  document.addEventListener("click", function (event) {
    var opener = event.target.closest("[data-modal-open]");
    if (opener) {
      event.preventDefault();
      openModal(document.getElementById(opener.getAttribute("data-modal-open")), opener);
      return;
    }
    var closer = event.target.closest("[data-modal-close]");
    if (closer) {
      event.preventDefault();
      closeModal(closer.closest(".wb-modal"));
      return;
    }
    // Klick auf den abgedunkelten Hintergrund schließt das Modal.
    if (event.target.classList && event.target.classList.contains("wb-modal")) {
      closeModal(event.target);
      return;
    }
    if (event.target.closest("[data-print]")) {
      event.preventDefault();
      window.print();
    }
  });

  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape") {
      each(".wb-modal:not([hidden])", document, closeModal);
    } else if (event.key === "Tab") {
      var open = document.querySelector(".wb-modal:not([hidden])");
      if (open) {
        trapTab(event, open);
      }
    }
  });

  document.addEventListener("change", function (event) {
    var field = event.target.closest("[data-auto-submit]");
    if (field && field.form) {
      if (typeof field.form.requestSubmit === "function") {
        field.form.requestSubmit();
      } else {
        field.form.submit();
      }
    }
  });

  // --- Felder nur bei passender Auswahl ------------------------------------

  function applyShowWhen(block) {
    // Ein Feld mit Fehler bleibt immer sichtbar.
    block.hidden = !block.classList.contains("has-error") && !block.getAttribute("data-show-when").split(" ").every(function (rule) {
      var parts = rule.split("=");
      var field = block.closest("form").elements[parts[0]];
      return field && parts[1].split("|").indexOf(field.value) !== -1;
    });
    // Ein leeres Pflichtfeld, das niemand sieht, hielte das Speichern ohne Meldung auf.
    each("input, select, textarea", block, function (field) { field.disabled = block.hidden; });
  }

  document.addEventListener("change", function (event) {
    if (event.target.form) {
      each("[data-show-when]", event.target.form, applyShowWhen);
    }
  });

  // --- Absendesperre --------------------------------------------------------

  var SUBMIT_LOCK_MS = 10000;

  function lockForm(form, submitter) {
    form.setAttribute("data-submitted", "1");
    each("[type=submit], button:not([type])", form, function (button) {
      button.setAttribute("aria-disabled", "true");
    });
    if (submitter && submitter.tagName === "BUTTON" && submitter.classList.contains("primary")) {
      // Beschriftung nur verstecken: Der Knopf sendet seinen name/value noch mit.
      var label = document.createElement("span");
      label.className = "submit-label";
      label.hidden = true;
      while (submitter.firstChild) {
        label.appendChild(submitter.firstChild);
      }
      var busy = document.createElement("span");
      busy.className = "submit-busy";
      busy.textContent = window.wbT ? window.wbT("submit_busy", "Bitte warten …") : "…";
      submitter.appendChild(label);
      submitter.appendChild(busy);
    }
    if (!form.hasAttribute("data-submit-once")) {
      // Antwortet der Server mit einem Download, bleibt die Seite stehen.
      window.setTimeout(function () { unlockForm(form); }, SUBMIT_LOCK_MS);
    }
  }

  function unlockForm(form) {
    form.removeAttribute("data-submitted");
    each("[type=submit], button:not([type])", form, function (button) {
      button.removeAttribute("aria-disabled");
      each(".submit-busy", button, function (busy) { busy.remove(); });
      each(".submit-label", button, function (label) { label.replaceWith.apply(label, label.childNodes); });
    });
  }

  document.addEventListener("submit", function (event) {
    var form = event.target;
    var question = form.getAttribute && form.getAttribute("data-confirm");
    if (question && !window.confirm(question)) {
      event.preventDefault();
      return;
    }
    if (event.defaultPrevented || !form.getAttribute) {
      // Ein anderes Skript sendet selbst (z. B. Chat, Schlüssel).
      return;
    }
    var posts = (form.getAttribute("method") || "").toLowerCase() === "post";
    if (form.hasAttribute("data-submit-once") || (posts && !form.hasAttribute("data-submit-repeat"))) {
      if (form.getAttribute("data-submitted") === "1") {
        event.preventDefault();
        return;
      }
      lockForm(form, event.submitter);
    }
  });

  // Aus dem Browser-Verlauf wiederhergestellte Seiten: Formulare wieder freigeben.
  window.addEventListener("pageshow", function (event) {
    if (event.persisted) {
      each("form[data-submitted]", document, unlockForm);
    }
  });

  // --- Scanner ------------------------------------------------------------
  //
  // <div class="wb-modal" data-scanner data-scanner-search="/mpg/"
  //      data-scanner-formats="qr_code,data_matrix" data-scanner-gs1
  //      data-msg-active="…" data-msg-detected="…" data-msg-manual="…"
  //      data-msg-denied="…">
  //   <video data-scanner-video></video><span data-scanner-status></span>
  //   <input data-scanner-input><button data-scanner-submit></button>
  // </div>
  //
  // Erkannte Werte führen nur zu Adressen derselben Origin. Ein gescannter
  // fremder Link wird wie ein Suchbegriff behandelt, damit präparierte
  // Aufkleber nicht auf externe Seiten umleiten.

  function parseGS1(raw) {
    var gtin = raw.match(/\(01\)(\d{14})|^01(\d{14})/);
    var lot = raw.match(/\(10\)([^()]+)/);
    return (gtin && (gtin[1] || gtin[2])) || (lot && lot[1]) || raw;
  }

  function scannerTarget(modal, raw) {
    var value = (raw || "").trim();
    if (!value) {
      return null;
    }
    try {
      var url = new URL(value, window.location.href);
      if (/^https?:\/\//i.test(value) && url.origin === window.location.origin) {
        return url.pathname + url.search;
      }
    } catch (err) {
      /* kein URL-Wert */
    }
    if (modal.hasAttribute("data-scanner-gs1")) {
      value = parseGS1(value);
    }
    var base = modal.getAttribute("data-scanner-search") || window.location.pathname;
    return base + "?q=" + encodeURIComponent(value.slice(0, 120));
  }

  function setupScanner(modal) {
    var video = modal.querySelector("[data-scanner-video]");
    var status = modal.querySelector("[data-scanner-status]");
    var input = modal.querySelector("[data-scanner-input]");
    var submit = modal.querySelector("[data-scanner-submit]");
    var stream = null;
    var timer = null;

    function say(key, suffix) {
      if (status) {
        status.textContent = (modal.getAttribute("data-msg-" + key) || "") + (suffix || "");
      }
    }

    function go(raw) {
      var target = scannerTarget(modal, raw);
      if (target) {
        window.location.assign(target);
      }
    }

    function stop() {
      window.clearInterval(timer);
      timer = null;
      if (stream) {
        stream.getTracks().forEach(function (track) { track.stop(); });
        stream = null;
      }
      if (video) {
        video.srcObject = null;
      }
    }

    function start() {
      if (!video || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !window.isSecureContext) {
        say("manual");
        return;
      }
      navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } }).then(function (media) {
        if (modal.hidden) {
          media.getTracks().forEach(function (track) { track.stop(); });
          return;
        }
        stream = media;
        video.srcObject = media;
        video.setAttribute("playsinline", "");
        return video.play().then(function () {
          if (!("BarcodeDetector" in window)) {
            say("manual");
            return;
          }
          say("active");
          var formats = (modal.getAttribute("data-scanner-formats") || "qr_code").split(",");
          var detector = new window.BarcodeDetector({ formats: formats });
          timer = window.setInterval(function () {
            if (!stream) {
              return;
            }
            detector.detect(video).then(function (codes) {
              if (codes.length && stream) {
                var value = codes[0].rawValue;
                stop();
                say("detected", value);
                go(value);
              }
            }).catch(function () { /* nächster Versuch */ });
          }, 300);
        });
      }).catch(function () {
        say("denied");
      });
    }

    modal.addEventListener("wb:modal-open", start);
    modal.addEventListener("wb:modal-close", stop);
    if (submit && input) {
      submit.addEventListener("click", function () { go(input.value); });
      input.addEventListener("keydown", function (event) {
        if (event.key === "Enter") {
          event.preventDefault();
          go(input.value);
        }
      });
    }
  }

  // --- Live-Filter --------------------------------------------------------

  function setupFilter(input) {
    var scope = document.querySelector(input.getAttribute("data-filter-input")) || document;
    var hint = input.getAttribute("data-filter-hint");
    var hintEl = hint ? document.getElementById(hint) : null;

    function run() {
      var query = input.value.toLowerCase().trim();
      if (hintEl) {
        hintEl.hidden = query === "";
      }
      each("[data-filter-group]", scope, function (group) {
        var visible = 0;
        each("[data-filter-item]", group, function (item) {
          var match = query === "" || item.textContent.toLowerCase().indexOf(query) !== -1;
          item.hidden = !match;
          if (match) {
            visible += 1;
          }
        });
        group.hidden = query !== "" && visible === 0;
      });
    }

    input.addEventListener("input", run);
    input.addEventListener("keydown", function (event) {
      if (event.key === "Escape") {
        input.value = "";
        run();
        input.blur();
      }
    });
  }

  function setupPinPad(pad) {
    var input = document.getElementById(pad.getAttribute("data-pin-pad") || "");
    if (!input) {
      return;
    }
    var length = parseInt(input.getAttribute("maxlength"), 10) || 6;
    each("[data-pin-key]", pad, function (key) {
      key.addEventListener("click", function () {
        var value = key.getAttribute("data-pin-key");
        if (value === "back") {
          input.value = input.value.slice(0, -1);
        } else if (value === "clear") {
          input.value = "";
        } else if (/^[0-9]$/.test(value) && input.value.length < length) {
          input.value += value;
        }
        input.dispatchEvent(new Event("input"));
        if (input.value.length === length && input.form && pad.hasAttribute("data-pin-autosubmit")) {
          input.form.requestSubmit ? input.form.requestSubmit() : input.form.submit();
        }
      });
    });
  }

  function setupPinDots(dots) {
    var input = document.getElementById(dots.getAttribute("data-pin-dots") || "");
    if (!input) {
      return;
    }
    var marks = dots.querySelectorAll("span");
    function render() {
      Array.prototype.forEach.call(marks, function (mark, index) {
        mark.classList.toggle("is-filled", index < input.value.length);
      });
    }
    input.addEventListener("input", render);
    render();
  }

  function setupLockScreen(body) {
    var panel = document.querySelector("[data-unlock-panel]");
    if (!panel) {
      return;
    }
    var input = panel.querySelector("input[name=code]");
    var closeTimer = null;
    function scheduleClose() {
      window.clearTimeout(closeTimer);
      closeTimer = window.setTimeout(close, 20000);
    }
    function open() {
      if (!panel.hidden) {
        scheduleClose();
        return;
      }
      panel.hidden = false;
      panel.classList.remove("has-error");
      if (input) {
        input.value = "";
        input.dispatchEvent(new Event("input"));
      }
      scheduleClose();
    }
    function close() {
      panel.hidden = true;
      window.clearTimeout(closeTimer);
      if (input) {
        input.value = "";
        input.dispatchEvent(new Event("input"));
      }
    }
    body.addEventListener("click", function (event) {
      if (panel.hidden && !event.target.closest("[data-unlock-panel], [data-lock-ignore], .terminal-app-qr, .terminal-preview-note")) {
        open();
      }
    });
    each("[data-unlock-close]", document, function (button) {
      button.addEventListener("click", function (event) {
        event.stopPropagation();
        close();
      });
    });
    panel.addEventListener("click", scheduleClose);
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape") {
        close();
        return;
      }
      if (!/^[0-9]$/.test(event.key) && event.key !== "Backspace") {
        return;
      }
      open();
      var key = event.key === "Backspace" ? "back" : event.key;
      var button = panel.querySelector('[data-pin-key="' + key + '"]');
      if (button && document.activeElement !== input) {
        event.preventDefault();
        button.click();
      }
    });
    if (!panel.hidden) {
      // Nach einem Fehlversuch: Feld leeren, Panel offen lassen.
      scheduleClose();
    }
  }

  function setupIdleLogout(form) {
    var seconds = parseInt(form.getAttribute("data-idle-logout"), 10);
    if (!seconds || seconds < 10) {
      return;
    }
    var counter = document.querySelector("[data-idle-countdown]");
    var warning = document.querySelector("[data-idle-warning]");
    var extend = document.querySelector("[data-idle-extend]");
    var warnAt = Math.min(20, Math.floor(seconds / 2));
    var deadline = Date.now() + seconds * 1000;
    var sent = false;
    var warned = false;
    function showWarning(on) {
      if (warning) {
        warning.hidden = !on;
      }
      if (extend) {
        extend.hidden = !on;
      }
      warned = on;
    }

    // Der Server zählt ab der letzten Anfrage. Wer lange an einem Text schreibt,
    // meldet sich deshalb zwischendurch, höchstens alle pingEvery Millisekunden.
    var pingUrl = form.getAttribute("data-idle-ping");
    var token = form.querySelector("input[name=csrfmiddlewaretoken]");
    var pingEvery = Math.min(25, Math.floor(seconds / 3)) * 1000;
    var pingedAt = Date.now();
    var pingTimer = null;
    function ping() {
      window.clearTimeout(pingTimer);
      pingTimer = null;
      pingedAt = Date.now();
      fetch(pingUrl, {
        method: "POST",
        credentials: "same-origin",
        cache: "no-store",
        redirect: "manual",
        headers: { "X-CSRFToken": token ? token.value : "" }
      }).then(function (response) {
        if (response.status === 401 && !sent) {
          sent = true;
          window.location.replace(form.getAttribute("data-idle-home") || "/terminal/");
        }
      }).catch(function () { /* Server kurz weg: die nächste Berührung meldet sich wieder. */ });
    }
    function report(now) {
      if (!pingUrl || sent) {
        return;
      }
      var wait = pingedAt + pingEvery - Date.now();
      if (now || wait <= 0) {
        ping();
      } else if (!pingTimer) {
        pingTimer = window.setTimeout(ping, wait);
      }
    }
    function reset(event) {
      if (event && !event.isTrusted) {
        return;
      }
      deadline = Date.now() + seconds * 1000;
      if (warned) {
        showWarning(false);
        report(true);
      } else {
        report(false);
      }
    }
    ["pointerdown", "keydown", "touchstart", "wheel"].forEach(function (name) {
      document.addEventListener(name, reset, { passive: true });
    });
    if (extend) {
      extend.addEventListener("click", reset);
    }
    window.setInterval(function () {
      var left = Math.max(0, Math.round((deadline - Date.now()) / 1000));
      if (counter) {
        counter.textContent = String(left);
      }
      // WCAG 2.2.1: Vorwarnung mit einfacher Möglichkeit zum Verlängern.
      if (left <= warnAt && left > 0 && !warned) {
        showWarning(true);
        if (extend) {
          extend.focus();
        }
      }
      if (left === 0 && !sent) {
        sent = true;
        form.submit();
      }
    }, 1000);
  }

  // --- Formularfehler -----------------------------------------------------
  // Verknüpft Fehlermeldungen mit ihrem Feld (aria-invalid, aria-describedby)
  // und füllt die Fehlerübersicht mit Links auf die betroffenen Felder.

  var CONTROL = "input:not([type=hidden]):not([type=submit]):not([type=button]), select, textarea";
  var errorCounter = 0;

  function controlForError(error) {
    var node = error.parentElement;
    for (var depth = 0; node && depth < 3 && node.tagName !== "FORM"; depth += 1) {
      var controls = node.querySelectorAll(CONTROL);
      if (controls.length) {
        var names = {};
        Array.prototype.forEach.call(controls, function (c) {
          names[c.name || c.id] = true;
        });
        return Object.keys(names).length === 1 ? controls[0] : null;
      }
      node = node.parentElement;
    }
    return null;
  }

  function labelText(control) {
    var label = control.id ? document.querySelector("label[for='" + control.id + "']") : null;
    if (!label) {
      label = control.closest("label");
    }
    return label ? label.textContent.replace(/\s+/g, " ").trim().replace(/\s*:$/, "") : "";
  }

  function setupFormErrors() {
    var links = [];
    each(".field-error, .form-error, .errorlist", document, function (error) {
      var text = error.textContent.replace(/\s+/g, " ").trim();
      // Verschachtelt (div.form-error > ul.errorlist): nur der innere zählt; Django
      // setzt aria-describedby auf die Liste mit eigener ID bereits selbst.
      var nested = error.querySelector(".field-error, .form-error, .errorlist");
      if (!text || error.closest(".error-summary") || nested) {
        return;
      }
      if (!error.id) {
        errorCounter += 1;
        error.id = "wb-error-" + errorCounter;
      }
      var control = controlForError(error);
      if (control && control.id) {
        control.setAttribute("aria-invalid", "true");
        var ids = (control.getAttribute("aria-describedby") || "").split(" ").filter(Boolean);
        if (ids.indexOf(error.id) === -1) {
          ids.push(error.id);
        }
        control.setAttribute("aria-describedby", ids.join(" "));
      }
      links.push({ control: control, text: text });
    });
    each(".error-summary", document, function (summary) {
      if (!links.length || summary.querySelector("[data-error-list]")) {
        return;
      }
      var list = document.createElement("ul");
      list.setAttribute("data-error-list", "");
      links.forEach(function (entry) {
        var li = document.createElement("li");
        var label = entry.control ? labelText(entry.control) : "";
        var message = label ? label + ": " + entry.text : entry.text;
        if (entry.control && entry.control.id) {
          var a = document.createElement("a");
          a.href = "#" + entry.control.id;
          a.textContent = message;
          li.appendChild(a);
        } else {
          li.textContent = message;
        }
        list.appendChild(li);
      });
      summary.appendChild(list);
      summary.removeAttribute("role");
      summary.setAttribute("aria-labelledby", "wb-error-summary-title");
      var heading = summary.querySelector("h2");
      if (heading && !heading.id) {
        heading.id = "wb-error-summary-title";
      }
      summary.focus();
    });
  }

  // --- Checklisten-Fortschritt ---------------------------------------------

  function setupChecklistProgress(form) {
    var box = form.querySelector("[data-progress-box]");
    var bar = form.querySelector("[data-progress-bar]");
    var text = form.querySelector("[data-progress-text]");
    var rows = form.querySelectorAll("[data-item-id]");
    if (!box || !bar || !text || !rows.length) {
      return;
    }
    var template = text.getAttribute("data-progress-template") || "%(done)s / %(total)s";
    function update() {
      var done = 0;
      Array.prototype.forEach.call(rows, function (row) {
        if (row.querySelector("input[type=radio]:checked")) {
          done += 1;
        }
      });
      bar.max = rows.length;
      bar.value = done;
      text.textContent = template.replace("%(done)s", String(done)).replace("%(total)s", String(rows.length));
    }
    form.addEventListener("change", update);
    update();
    box.hidden = false;
  }

  function effectiveTheme() {
    var chosen = document.documentElement.getAttribute("data-theme");
    if (chosen === "dark" || chosen === "light") { return chosen; }
    return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }

  function setupThemeToggle(button) {
    button.addEventListener("click", function () {
      var next = effectiveTheme() === "dark" ? "light" : "dark";
      document.documentElement.setAttribute("data-theme", next);
      document.cookie = "wb_theme=" + next + "; path=/; max-age=31536000; SameSite=Lax";
    });
  }

  // Schichtband: Die Jetzt-Marke rückt im Minutentakt nach. Ausgangspunkt ist
  // die Serverzeit der Wache (data-now, Minuten seit Mitternacht), gezählt
  // wird die seither vergangene Zeit – unabhängig von der Zeitzone des Geräts.
  // Nach Mitternacht bleibt die Marke am Tagesende stehen, bis neu geladen wird.
  function setupShiftBand(band) {
    var base = parseInt(band.getAttribute("data-now"), 10);
    if (isNaN(base)) {
      return;
    }
    var loaded = Date.now();
    var label = band.querySelector("[data-shift-now]");
    var past = band.querySelector("[data-shift-past]");
    function pad(value) {
      return value < 10 ? "0" + value : String(value);
    }
    function tick() {
      var minutes = Math.min(1440, base + Math.floor((Date.now() - loaded) / 60000));
      each("[data-shift-now-line]", band, function (line) {
        line.setAttribute("x1", String(minutes));
        line.setAttribute("x2", String(minutes));
      });
      if (past) {
        past.setAttribute("width", String(minutes));
      }
      if (label && minutes < 1440) {
        label.textContent = pad(Math.floor(minutes / 60)) + ":" + pad(minutes % 60);
      }
    }
    window.setInterval(tick, 20000);
  }

  /* Einrichtungsassistent: ein Formular, in Schritten gezeigt. Ohne JavaScript
     bleibt es die lange Seite; geprüft und gespeichert wird nur auf dem Server. */
  function setupWizard(form) {
    var steps = Array.prototype.slice.call(form.querySelectorAll("[data-wizard-step]"));
    if (steps.length < 2) return;
    var shell = form.closest("[data-wizard-shell]") || document;
    var links = Array.prototype.slice.call(shell.querySelectorAll("[data-wizard-link]"));
    var bar = shell.querySelector("[data-wizard-bar]");
    var count = shell.querySelector("[data-wizard-count]");
    var back = form.querySelector("[data-wizard-back]");
    var next = form.querySelector("[data-wizard-next]");
    var submit = form.querySelector("[data-wizard-submit]");
    var summary = form.querySelector("[data-wizard-summary]");
    var last = steps.length - 1;
    var index = 0;

    function controls(step) {
      return Array.prototype.slice.call(step.querySelectorAll("input, select, textarea")).filter(function (control) {
        return control.type !== "hidden" && !control.disabled;
      });
    }

    function firstInvalid(step) {
      var list = controls(step);
      for (var i = 0; i < list.length; i += 1) {
        if (!list[i].checkValidity()) return list[i];
      }
      return null;
    }

    function blockedBefore(target) {
      for (var i = 0; i < target; i += 1) {
        if (firstInvalid(steps[i])) return i;
      }
      return -1;
    }

    function labelFor(control) {
      var label = control.id ? form.querySelector('label[for="' + control.id + '"]') : null;
      label = label || control.closest("label");
      return label ? label.textContent.replace(/[:\s]+$/, "").trim() : control.name;
    }

    function valueOf(control) {
      if (control.type === "checkbox") return control.checked ? summary.getAttribute("data-yes") : "";
      if (!control.value) return "";
      if (control.hasAttribute("data-wizard-secret") || control.type === "password") {
        return summary.getAttribute("data-secret");
      }
      if (control.tagName === "SELECT") {
        var option = control.options[control.selectedIndex];
        return option ? option.textContent.trim() : "";
      }
      return control.value;
    }

    function buildSummary() {
      if (!summary) return;
      summary.textContent = "";
      steps.slice(0, last).forEach(function (step) {
        var rows = [];
        controls(step).forEach(function (control) {
          var value = valueOf(control);
          if (value) rows.push([labelFor(control), value]);
        });
        if (!rows.length) return;
        var heading = document.createElement("h3");
        var title = step.querySelector("h2");
        heading.textContent = title ? title.textContent : "";
        var list = document.createElement("dl");
        rows.forEach(function (row) {
          var term = document.createElement("dt");
          var detail = document.createElement("dd");
          term.textContent = row[0];
          detail.textContent = row[1];
          list.appendChild(term);
          list.appendChild(detail);
        });
        summary.appendChild(heading);
        summary.appendChild(list);
      });
      summary.hidden = false;
    }

    function show(target, focus) {
      index = Math.max(0, Math.min(last, target));
      steps.forEach(function (step, i) { step.hidden = i !== index; });
      links.forEach(function (link, i) {
        var item = link.closest("li");
        if (item) {
          item.classList.toggle("is-current", i === index);
          item.classList.toggle("is-done", i < index);
        }
        if (i === index) link.setAttribute("aria-current", "step");
        else link.removeAttribute("aria-current");
      });
      if (bar) { bar.hidden = false; bar.max = steps.length; bar.value = index + 1; bar.textContent = String(index + 1); }
      if (count) {
        count.hidden = false;
        count.textContent = (count.getAttribute("data-template") || "")
          .replace("{current}", String(index + 1)).replace("{total}", String(steps.length));
      }
      if (back) back.hidden = index === 0;
      if (next) next.hidden = index === last;
      if (submit) submit.hidden = index !== last;
      if (index === last) buildSummary();
      if (focus) {
        var heading = steps[index].querySelector("h2");
        if (heading) heading.focus({ preventScroll: true });
        if (shell !== document && shell.scrollIntoView) shell.scrollIntoView({ block: "start" });
      }
    }

    function go(target) {
      if (target > index) {
        var blocked = blockedBefore(target);
        if (blocked !== -1) {
          show(blocked, false);
          var control = firstInvalid(steps[blocked]);
          if (control) control.reportValidity();
          return;
        }
      }
      show(target, true);
    }

    function startIndex() {
      for (var i = 0; i < steps.length; i += 1) {
        if (steps[i].querySelector(".field-error")) return i;
      }
      for (var j = 0; j < steps.length; j += 1) {
        if (steps[j].hasAttribute("data-wizard-current")) return j;
      }
      return 0;
    }

    form.noValidate = true;
    form.classList.add("is-stepped");
    if (shell !== document) shell.classList.add("is-stepped");
    if (back) back.addEventListener("click", function () { go(index - 1); });
    if (next) next.addEventListener("click", function () { go(index + 1); });
    links.forEach(function (link, i) {
      link.addEventListener("click", function (event) {
        event.preventDefault();
        go(i);
      });
    });
    form.addEventListener("submit", function (event) {
      var submitter = event.submitter;
      if (submitter && submitter.hasAttribute("formnovalidate")) return;
      if (index !== last) {
        // Eingabetaste in einem Feld: zum nächsten Schritt statt absenden.
        event.preventDefault();
        go(index + 1);
        return;
      }
      var blocked = blockedBefore(steps.length);
      if (blocked !== -1) {
        event.preventDefault();
        show(blocked, false);
        var control = firstInvalid(steps[blocked]);
        if (control) control.reportValidity();
      }
    });
    show(startIndex(), false);
  }

  // --- Passwort anzeigen --------------------------------------------------

  function setupPasswordReveal(form) {
    var fields = [];
    each("input[type=password][autocomplete*=password]", form, function (input) {
      var button = document.createElement("button");
      button.type = "button";
      button.className = "text-action password-reveal";
      if (input.id) {
        button.setAttribute("aria-controls", input.id);
      }
      function show(visible) {
        input.type = visible ? "text" : "password";
        button.setAttribute("aria-pressed", String(visible));
        button.textContent = form.getAttribute(visible ? "data-password-hide" : "data-password-reveal");
      }
      show(false);
      button.addEventListener("click", function () { show(input.type === "password"); });
      input.insertAdjacentElement("afterend", button);
      fields.push(show);
    });
    // Beim Absenden wieder verdecken: Browser merken sich Klartextfelder.
    form.addEventListener("submit", function () {
      fields.forEach(function (show) { show(false); });
    });
  }

  // --- Wachenterminal: keine fremden Seiten, keine neuen Fenster -------------

  function setupTerminalLinks(viewer) {
    var title = viewer.querySelector("[data-viewer-title]");
    var text = viewer.querySelector("[data-viewer-text]");
    var address = viewer.querySelector("[data-viewer-address]");
    var image = viewer.querySelector("[data-viewer-image]");

    function open(heading, message, url) {
      title.textContent = heading;
      text.textContent = message;
      text.hidden = !message;
      address.textContent = url;
      address.hidden = !url;
      image.hidden = true;
      image.removeAttribute("src");
      if (!viewer.open) {
        viewer.showModal();
      }
    }

    image.addEventListener("load", function () {
      image.hidden = false;
      text.hidden = true;
    });
    image.addEventListener("error", function () {
      if (image.getAttribute("src")) {
        text.textContent = viewer.getAttribute("data-text-file");
        text.hidden = false;
      }
    });
    viewer.querySelector("[data-viewer-close]").addEventListener("click", function () { viewer.close(); });

    document.addEventListener("click", function (event) {
      var link = event.target.closest && event.target.closest("a[href]");
      if (!link) {
        return;
      }
      var label = link.textContent.trim().replace(/\s+/g, " ");
      if (link.origin !== window.location.origin) {
        event.preventDefault();
        open(viewer.getAttribute("data-title-external"), viewer.getAttribute("data-text-external"),
          link.href.replace(/^(mailto|tel):/, ""));
      } else if (link.target && link.target !== "_self") {
        event.preventDefault();
        open(label, viewer.getAttribute("data-text-loading"), "");
        image.alt = label;
        image.src = link.href;
      }
    }, true);
  }

  function init() {
    applyLayoutHints(document);
    each("[data-shift-band]", document, setupShiftBand);
    each("[data-theme-toggle]", document, setupThemeToggle);
    setupFormErrors();
    each("[data-show-when]", document, applyShowWhen);
    each("form[data-checklist-progress]", document, setupChecklistProgress);
    each("[data-scanner]", document, setupScanner);
    each("[data-filter-input]", document, setupFilter);
    each("[data-pin-pad]", document, setupPinPad);
    each("[data-pin-dots]", document, setupPinDots);
    each("[data-lock-screen]", document, setupLockScreen);
    each("form[data-idle-logout]", document, setupIdleLogout);
    each("form[data-wizard]", document, setupWizard);
    each("form[data-password-reveal]", document, setupPasswordReveal);
    each("body[data-terminal-device] #terminal-viewer", document, setupTerminalLinks);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }

  window.WachbuchUI = { applyLayoutHints: applyLayoutHints, scannerTarget: scannerTarget };
})();
