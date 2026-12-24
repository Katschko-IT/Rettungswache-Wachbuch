/*
 * Sperrbildschirm des Wachenterminals: Uhr, Datum und Glas-Karten.
 *
 * Der Server rendert den ersten Stand; dieses Script aktualisiert die Karten
 * jede Minute aus /terminal/daten/ und lädt die Seite beim Datumswechsel neu
 * (neues Hintergrundbild des Tages). Ausgabe nur über textContent.
 * Texte für leere Listen kommen aus data-empty-text der Templates.
 */
(function () {
  "use strict";

  var POLL_MS = 60 * 1000;
  var root = document.querySelector("[data-lock-root]");
  if (!root) {
    return;
  }
  var lang = document.documentElement.lang || "de";
  var startDay = new Date().toDateString();

  function $(selector) {
    return root.querySelector(selector);
  }

  function setText(selector, value) {
    var node = $(selector);
    if (node) {
      node.textContent = value;
    }
  }

  function tick() {
    var now = new Date();
    setText("[data-lock-clock]", String(now.getHours()).padStart(2, "0") + ":" + String(now.getMinutes()).padStart(2, "0"));
    try {
      setText("[data-lock-date]", new Intl.DateTimeFormat(lang, { weekday: "long", day: "numeric", month: "long" }).format(now));
    } catch (error) {
      setText("[data-lock-date]", now.toLocaleDateString());
    }
    var day = $("[data-lock-day]");
    if (day) {
      var position = ((now.getHours() * 60 + now.getMinutes()) / 1440) * 100 + "%";
      $("[data-lock-day-past]").style.width = position;
      $("[data-lock-day-now]").style.left = position;
      day.hidden = false;
    }
    var panel = document.querySelector("[data-unlock-panel]");
    if (now.toDateString() !== startDay && (!panel || panel.hidden)) {
      window.location.reload();
    }
  }

  function fillList(selector, items, render) {
    var list = $(selector);
    if (!list) {
      return;
    }
    while (list.firstChild) {
      list.removeChild(list.firstChild);
    }
    if (!items || !items.length) {
      var empty = document.createElement("li");
      empty.className = "lock-empty";
      empty.textContent = list.getAttribute("data-empty-text") || "";
      list.appendChild(empty);
      return;
    }
    items.forEach(function (item) {
      var li = document.createElement("li");
      render(li, item);
      list.appendChild(li);
    });
  }

  function pair(li, strong, rest) {
    var b = document.createElement("strong");
    b.textContent = strong;
    li.appendChild(b);
    li.appendChild(document.createTextNode(" " + rest));
  }

  function apply(data) {
    var weather = data.weather;
    var weatherCard = $("[data-lock-weather]");
    if (weatherCard) {
      weatherCard.classList.toggle("is-empty", !weather);
      if (weather) {
        setText("[data-lock-weather-temp]", weather.max + "° / " + weather.min + "°");
        setText("[data-lock-weather-label]", weather.label || "");
      }
    }
    fillList("[data-lock-events]", (data.events || []).slice(0, 3), function (li, item) {
      pair(li, item.time, item.title);
    });
    fillList("[data-lock-waste]", (data.waste || []).slice(0, 3), function (li, item) {
      pair(li, item.day, item.title);
    });
    var tasks = data.tasks || {};
    setText("[data-lock-tasks-open]", String(tasks.open || 0));
    setText("[data-lock-tasks-done]", String(tasks.done || 0) + " / " + String(tasks.total || 0));
    var bar = $("[data-lock-tasks-bar]");
    if (bar) {
      var percent = tasks.total ? Math.round((100 * (tasks.done || 0)) / tasks.total) : 0;
      bar.style.width = percent + "%";
    }
    setText("[data-lock-handovers-open]", String(data.open_handovers || 0));
    setText("[data-lock-handovers-urgent]", String(data.urgent_handovers || 0));
    var urgentRow = $("[data-lock-handovers-urgent-row]");
    if (urgentRow) {
      urgentRow.hidden = !data.urgent_handovers;
    }
    var vehicles = data.fleet_vehicles || [];
    fillList("[data-lock-fleet]", vehicles.slice(0, 6), function (li, item) {
      li.className = "lock-chip lock-status-" + String(item.status || "").replace(/[^a-z0-9_-]/gi, "");
      pair(li, item.call_sign, item.status_short || item.status_label || "");
    });
    if (vehicles.length > 6) {
      var fleetList = $("[data-lock-fleet]");
      if (fleetList) {
        var moreLi = document.createElement("li");
        moreLi.className = "lock-chip lock-chip-more";
        moreLi.textContent = "+" + (vehicles.length - 6) + " weitere";
        fleetList.appendChild(moreLi);
      }
    }
  }

  // Alte Daten dürfen nicht aktuell wirken (Server weg oder Terminal widerrufen).
  var STALE_MS = 3 * 60 * 1000;
  var updatedAt = new Date();

  function showStale() {
    var note = document.querySelector("[data-lock-stale]");
    if (!note) {
      return;
    }
    note.hidden = Date.now() - updatedAt.getTime() < STALE_MS;
    note.textContent = (note.getAttribute("data-text") || "").replace(
      "{time}", String(updatedAt.getHours()).padStart(2, "0") + ":" + String(updatedAt.getMinutes()).padStart(2, "0")
    );
  }

  function poll() {
    var url = root.getAttribute("data-data-url");
    if (!url) {
      // Vorschau aus der Demo: kein Terminal, also auch kein Datenabruf.
      return;
    }
    fetch(url, { credentials: "same-origin", cache: "no-store", headers: { Accept: "application/json" } })
      .then(function (response) {
        if (response.status === 403) {
          // Registrierung widerrufen: Die Seite erklärt, wie es weitergeht.
          window.location.reload();
        }
        if (!response.ok) {
          throw new Error("HTTP " + response.status);
        }
        return response.json();
      })
      .then(function (data) {
        updatedAt = new Date();
        apply(data);
      })
      .catch(function () {})
      .then(function () {
        showStale();
        window.setTimeout(poll, POLL_MS);
      });
  }

  // Code per fetch senden: Startet der Server gerade neu, bliebe sonst die
  // Fehlerseite des Browsers stehen, ohne Tastatur ohne Weg zurück.
  function setupCodeForm(form) {
    var panel = document.querySelector("[data-unlock-panel]");
    var input = form.querySelector("input[name=code]");
    var error = form.querySelector(".terminal-unlock-error");
    var busy = false;

    function clear() {
      input.value = "";
      input.dispatchEvent(new Event("input"));
    }

    function say(message, shake) {
      panel.classList.remove("has-error");
      if (shake) {
        void panel.offsetWidth; // Animation neu starten
        panel.classList.add("has-error");
      }
      error.textContent = message;
    }

    function waitForServer() {
      fetch(form.getAttribute("data-health-url"), { cache: "no-store" }).then(function (response) {
        if (!response.ok) {
          throw new Error("HTTP " + response.status);
        }
        busy = false;
        clear();
        say(form.getAttribute("data-text-ready"), false);
      }).catch(function () {
        window.setTimeout(waitForServer, 3000);
      });
    }

    form.addEventListener("submit", function (event) {
      event.preventDefault();
      if (busy || !input.value) {
        return;
      }
      busy = true;
      fetch(form.getAttribute("action"), {
        method: "POST",
        credentials: "same-origin",
        cache: "no-store",
        headers: { Accept: "application/json" },
        body: new FormData(form)
      }).then(function (response) {
        if (response.status >= 500) {
          throw new Error("HTTP " + response.status);
        }
        var json = (response.headers.get("Content-Type") || "").indexOf("application/json") === 0;
        if (!json) {
          // Formularschutz abgelaufen oder Terminal widerrufen: Seite frisch laden.
          window.location.reload();
          return undefined;
        }
        return response.json().then(function (data) {
          if (data.url) {
            window.location.assign(data.url);
            return;
          }
          busy = false;
          clear();
          say(data.error || "", true);
        });
      }).catch(function () {
        clear();
        say(form.getAttribute("data-text-down"), false);
        window.setTimeout(waitForServer, 3000);
      });
    });
  }

  // Der Hinweis nach dem Sperren verdeckt sonst dauerhaft die Fahrzeuge.
  window.setTimeout(function () {
    document.querySelectorAll(".lock-notice:not([data-lock-stale])").forEach(function (notice) {
      notice.hidden = true;
    });
  }, 60000);

  var codeForm = document.querySelector("form[data-code-form]");
  if (codeForm) {
    setupCodeForm(codeForm);
  }

  tick();
  window.setInterval(tick, 1000);
  window.setTimeout(poll, POLL_MS);
  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "visible") {
      tick();
    }
  });
})();
