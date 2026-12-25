/*
 * Darstellungsgröße am Wachenterminal („A−“, „A+“).
 *
 * Der Server schreibt die Größe aus dem Cookie wb_terminal_size an <html>,
 * terminal.css setzt danach die Grundschrift; fast alle Maße sind rem und wachsen
 * mit. Media-Queries rechnen aber immer mit der Schriftgröße des Browsers. Damit
 * sich das Layout wie bei echtem Zoom an den kleineren Platz anpasst, werden ihre
 * Grenzen hier mitgerechnet. Das Script steht nach den Stylesheets im <head>,
 * also vor dem ersten Bild.
 *
 * Cookie statt localStorage: Sperren und Abmelden leeren den Browserspeicher.
 */
(function () {
  "use strict";

  var html = document.documentElement;
  var queries = [];

  function current() {
    return parseInt(html.getAttribute("data-terminal-size"), 10) || 100;
  }

  function collect(rules) {
    Array.prototype.forEach.call(rules, function (rule) {
      if (rule.media && /\d(px|r?em)\b/.test(rule.media.mediaText)) {
        queries.push([rule.media, rule.media.mediaText]);
      }
      if (rule.cssRules) {
        collect(rule.cssRules);
      }
    });
  }

  function scaleQueries() {
    var factor = current() / 100;
    queries.forEach(function (entry) {
      entry[0].mediaText = entry[1].replace(/(\d*\.?\d+)(px|r?em)\b/g, function (_all, value, unit) {
        return Math.round(value * factor * 1e4) / 1e4 + unit;
      });
    });
  }

  function save(size) {
    document.cookie = "wb_terminal_size=" + size + "; path=/; max-age=31536000; SameSite=Lax" +
      (window.location.protocol === "https:" ? "; Secure" : "");
  }

  function setup() {
    var box = document.querySelector("[data-terminal-size-controls]");
    if (!box) {
      return;
    }
    var steps = box.getAttribute("data-steps").split(" ").map(Number);
    var buttons = box.querySelectorAll("[data-size-step]");
    if (current() !== 100) {
      save(current()); // Frist erneuern, sonst fiele die Größe nach einem Jahr zurück.
    }
    Array.prototype.forEach.call(buttons, function (button) {
      button.addEventListener("click", function () {
        var size = steps[steps.indexOf(current()) + Number(button.getAttribute("data-size-step"))];
        if (!size) {
          return;
        }
        html.setAttribute("data-terminal-size", String(size));
        scaleQueries();
        save(size);
        box.querySelector("[data-size-value]").textContent = size + " %";
        buttons[0].disabled = size === steps[0];
        buttons[1].disabled = size === steps[steps.length - 1];
      });
    });
  }

  document.addEventListener("DOMContentLoaded", setup);
  Array.prototype.forEach.call(document.styleSheets, function (sheet) {
    collect(sheet.cssRules);
  });
  if (current() !== 100) {
    scaleQueries();
  }
})();
