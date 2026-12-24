/*
 * Regeln und Vorschlag für die Chat-Passphrase.
 *
 * Der umschlossene private Schlüssel liegt auf dem Server. Wer ihn dort liest,
 * kann Passphrasen ohne Begrenzung durchprobieren; deshalb die strengen Regeln.
 * Die App prüft gleich (lib/crypto/passphrase.dart).
 */
(() => {
  "use strict";

  const node = typeof module === "object" && module.exports;
  const words = node ? require("./passphrase_words.js") : window.StaffetaWords;

  const MIN_LENGTH = 14;
  const WORD_COUNT = 6; // 6 von 2048 Wörtern: 66 Bit
  const MIN_REST = 10;
  const MIN_DISTINCT = 6;
  const COMMON = [
    "passwort", "password", "passphrase", "kennwort", "geheim", "secret", "hallo", "willkommen", "welcome",
    "admin", "test", "login", "master", "rettungswache", "rettungsdienst", "rettung", "feuerwehr", "notarzt",
    "sanitäter", "sani", "wache", "staffeta", "wachbuch", "wachwerk", "schicht", "chat", "schlüssel",
    "qwertzuiopü", "qwertzuiop", "qwertz", "qwerty", "asdfghjklöä", "asdfghjkl", "asdfgh", "asdf", "yxcvbnm", "yxcv",
    "sommer", "winter", "frühling", "herbst", "sonne", "schatz", "liebe", "ichliebedich", "iloveyou",
    "fussball", "fußball", "ficken", "dragon", "monkey", "letmein", "berlin", "hamburg", "münchen",
    "correcthorsebatterystaple", "korrektpferdbatterieheftklammer",
  ];

  function nameParts(names) {
    return names
      .flatMap((name) => {
        const lower = String(name || "").toLowerCase();
        return [lower.replace(/\s+/g, ""), ...lower.split(/[\s@._+-]+/)];
      })
      .filter((part) => Array.from(part).length >= 3);
  }

  /** Was übrig bleibt, wenn alles leicht Erratbare weg ist. */
  function rest(text, tokens) {
    let left = text;
    for (const token of [...tokens].sort((a, b) => b.length - a.length)) {
      left = left.split(token).join("");
    }
    left = left.replace(/(19|20)\d\d/g, "");
    const chars = Array.from(left);
    return chars.filter((char, index) => {
      const step = index ? char.codePointAt(0) - chars[index - 1].codePointAt(0) : 9;
      return Math.abs(step) > 1; // Wiederholung (aaa) oder Folge (abc, 321)
    });
  }

  /** Leer, wenn die Passphrase taugt; sonst "short", "name" oder "common". */
  function problem(passphrase, names = []) {
    const text = String(passphrase || "");
    if (Array.from(text).length < MIN_LENGTH) {
      return "short";
    }
    const plain = text.toLowerCase().replace(/\s+/g, "");
    const own = nameParts(names).filter((part) => plain.includes(part));
    const left = rest(plain, [...COMMON, ...own]);
    const repeated = (plain + plain).indexOf(plain, 1) < plain.length;
    if (!repeated && left.length >= MIN_REST && new Set(left).size >= MIN_DISTINCT) {
      return "";
    }
    return own.length ? "name" : "common";
  }

  /** Sechs zufällige Wörter; 2048 teilt 65536, deshalb ohne Verzerrung. */
  function suggest() {
    const picks = crypto.getRandomValues(new Uint16Array(WORD_COUNT));
    return Array.from(picks, (value) => words[value % words.length]).join(" ");
  }

  function suggestFor(names = []) {
    let text = suggest();
    while (problem(text, names)) {
      text = suggest();
    }
    return text;
  }

  const api = { MIN_LENGTH, WORD_COUNT, problem, suggest: suggestFor };
  if (node) {
    module.exports = api;
  } else {
    window.StaffetaPassphrase = api;
  }
})();
