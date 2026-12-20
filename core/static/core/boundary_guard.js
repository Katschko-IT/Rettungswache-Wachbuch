/*
 * Lokale Freitext-Grenzwarnung (Roadmap 0.30).
 *
 * Prüft Eingaben in mehrzeiligen Textfeldern ausschließlich lokal im Browser
 * auf Muster von Patienten-, Einsatz-, Diagnose- oder Erregerangaben.
 * - Warnt nur (blockiert nie das Absenden).
 * - Speichert und überträgt nichts (kein Storage, kein Cookie, kein Netzwerk).
 * - CSP-konform (kein innerHTML, kein inline-Style, nur textContent).
 */
(function () {
  "use strict";

  var DEFAULT_WARNING =
    "Hinweis: Bitte keine Patienten-, Einsatz-, Diagnose- oder Erregerangaben eintragen. " +
    "Diese Prüfung läuft nur lokal im Browser und speichert nichts.";

  var RULES = [
    {
      category: "patient",
      patterns: [
        /\b(?:patient(?:in|en)?|pat\.)\b/i,
        /\b(?:geb\.?\s*(?:am)?|geburtsdatum)\s*:?\s*\d{1,2}\.\d{1,2}\.\d{2,4}\b/i,
      ],
    },
    {
      category: "mission",
      patterns: [
        /\b(?:einsatz(?:nummer|nr\.?|-nr\.?)|alarm(?:nummer|zeit)|fms[-\s]*status\s*[1-9]|status\s*[34])\b/i,
      ],
    },
    {
      category: "clinical",
      patterns: [
        /\b(?:icd-?10|naca\s*[0-7iv]+|versichertennummer|krankenkasse|reanimation|blutdruck\s*\d{2,3}\s*\/\s*\d{2,3})\b/i,
      ],
    },
    {
      category: "pathogen",
      patterns: [
        /\b(?:mrsa|vre|[34]?mrgn|norovirus|rotavirus|clostridioides|c\.\s*diff(?:icile)?|tuberkulose|sars-cov-2|covid-?19)\b/i,
      ],
    },
  ];

  function detectBoundaryCategories(text) {
    if (typeof text !== "string" || !text.trim()) {
      return [];
    }
    var matched = [];
    for (var i = 0; i < RULES.length; i += 1) {
      var rule = RULES[i];
      for (var j = 0; j < rule.patterns.length; j += 1) {
        if (rule.patterns[j].test(text)) {
          matched.push(rule.category);
          break;
        }
      }
    }
    return matched;
  }

  function warningMessage() {
    if (typeof window !== "undefined" && typeof window.wbT === "function") {
      return window.wbT("boundary_warning", DEFAULT_WARNING);
    }
    return DEFAULT_WARNING;
  }

  function splitTokens(value) {
    if (!value) {
      return [];
    }
    return value
      .split(/\s+/)
      .filter(function (token) {
        return token.length > 0;
      });
  }

  function setDescribedBy(field, id, active) {
    var tokens = splitTokens(field.getAttribute("aria-describedby"));
    var idx = tokens.indexOf(id);
    if (active && idx === -1) {
      tokens.push(id);
    } else if (!active && idx !== -1) {
      tokens.splice(idx, 1);
    }
    if (tokens.length > 0) {
      field.setAttribute("aria-describedby", tokens.join(" "));
    } else {
      field.removeAttribute("aria-describedby");
    }
  }

  function attachField(field, index) {
    if (
      field.disabled ||
      field.readOnly ||
      field.getAttribute("data-boundary-check") === "off" ||
      field.getAttribute("data-boundary-bound") === "true"
    ) {
      return;
    }
    field.setAttribute("data-boundary-bound", "true");
    var warningEl = null;
    var warningId = (field.id || "wb-textarea-" + index) + "-boundary-warning";

    function ensureWarningElement() {
      if (warningEl) {
        return warningEl;
      }
      warningEl = document.createElement("p");
      warningEl.id = warningId;
      warningEl.className = "boundary-guard-warning";
      warningEl.setAttribute("role", "status");
      warningEl.setAttribute("aria-live", "polite");
      warningEl.hidden = true;
      warningEl.textContent = warningMessage();
      field.insertAdjacentElement("afterend", warningEl);
      return warningEl;
    }

    function update() {
      var hits = detectBoundaryCategories(field.value);
      if (hits.length > 0) {
        var el = ensureWarningElement();
        el.textContent = warningMessage();
        el.hidden = false;
        setDescribedBy(field, warningId, true);
      } else if (warningEl) {
        warningEl.hidden = true;
        setDescribedBy(field, warningId, false);
      }
    }

    field.addEventListener("input", update);
    field.addEventListener("blur", update);
  }

  function init() {
    var fields = document.querySelectorAll("textarea");
    for (var i = 0; i < fields.length; i += 1) {
      attachField(fields[i], i);
    }
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { detectBoundaryCategories: detectBoundaryCategories };
  }

  if (typeof document !== "undefined") {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", init);
    } else {
      init();
    }
  }
})();
