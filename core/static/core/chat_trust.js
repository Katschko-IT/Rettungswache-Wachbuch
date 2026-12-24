/*
 * Gedächtnis des Browsers für Chat-Schlüssel (ADR-0004).
 *
 * Merkt sich je eigenem Konto, welche Sicherheitsnummer ein Kollege zuerst
 * hatte, welche persönlich bestätigt wurde und wer in einer Unterhaltung war.
 * Gespeichert werden nur Konto-IDs und Sicherheitsnummern: keine Namen, keine
 * Texte, keine Schlüssel. Der Speicher gilt für diese Adresse in diesem Browser.
 * Grenze: Auch diese Datei kommt vom Server. Wer ihn verändert, kann die Prüfung
 * im Web abschalten; die installierte App ist davon nicht betroffen.
 */
(() => {
  "use strict";

  const PREFIX = "staffeta-chat-trust-";
  const NUMBER_RE = /^[0-9a-f]{8}( [0-9a-f]{8}){3}$/;

  /** Sicherheitsnummer; selbst gerechnet, Form wie auf dem Server und in der App. */
  async function number(jwk) {
    const text = new TextEncoder().encode(`${jwk.crv}|${jwk.x}|${jwk.y}`);
    const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", text)).slice(0, 16);
    const hex = Array.from(digest, (value) => value.toString(16).padStart(2, "0")).join("");
    return hex.match(/.{8}/g).join(" ");
  }

  /** Ergänzt eine Person um state (ok, none, invalid) und number. */
  async function inspect(member) {
    const jwk = member.public_jwk;
    if (!member.has_keys || !jwk) {
      return { ...member, state: "none", number: "" };
    }
    try {
      await crypto.subtle.importKey("jwk", jwk, { name: "ECDH", namedCurve: "P-256" }, false, []);
      return { ...member, state: "ok", number: await number(jwk) };
    } catch (_error) {
      return { ...member, state: "invalid", number: "" };
    }
  }

  function numbers(value) {
    const clean = Object.create(null);
    for (const [id, text] of Object.entries(value && typeof value === "object" ? value : {})) {
      if (/^\d+$/.test(id) && NUMBER_RE.test(text)) {
        clean[id] = text;
      }
    }
    return clean;
  }

  function parse(raw) {
    let data = {};
    try {
      data = JSON.parse(raw || "{}") || {};
    } catch (_error) {
      data = {};
    }
    const rooms = Object.create(null);
    for (const [room, ids] of Object.entries(data.rooms && typeof data.rooms === "object" ? data.rooms : {})) {
      if (Array.isArray(ids)) {
        rooms[room] = ids.filter(Number.isInteger);
      }
    }
    return {
      v: 1,
      own: NUMBER_RE.test(data.own) ? data.own : "",
      seen: numbers(data.seen),
      confirmed: numbers(data.confirmed),
      replaced: Array.isArray(data.replaced) ? data.replaced.filter(Number.isInteger) : [],
      rooms,
    };
  }

  /** Gedächtnis eines Kontos. Ohne Browserspeicher gilt es nur bis zum Neuladen. */
  function open(viewerId, storage) {
    const key = `${PREFIX}${viewerId}`;
    let memory = "";
    let lasting = Boolean(storage);

    function read() {
      if (lasting) {
        try {
          return parse(storage.getItem(key));
        } catch (_error) {
          lasting = false;
        }
      }
      return parse(memory);
    }

    // Jedes Mal frisch lesen: Ein zweites Fenster kann inzwischen geschrieben haben.
    function change(edit) {
      const data = read();
      edit(data);
      memory = JSON.stringify(data);
      if (lasting) {
        try {
          storage.setItem(key, memory);
        } catch (_error) {
          lasting = false;
        }
      }
    }

    /**
     * Prüft Personen aus inspect(). Erste Nummern und die erste Liste einer
     * Unterhaltung werden gemerkt; danach muss jede Änderung bestätigt werden.
     */
    function review(room, people) {
      const others = people.filter((person) => person.user_id !== viewerId && person.state === "ok");
      const before = read();
      const unseen = others.filter((person) => !before.seen[person.user_id]);
      // Zur Unterhaltung zählt, wer mitlesen kann: Auch ein neu eingerichteter
      // Schlüssel ist ein neuer Leser, ebenso wer geht und zurückkommt.
      const known = room ? before.rooms[room] : null;
      const roster = known ? known.filter((id) => others.some((person) => person.user_id === id)) : null;
      const list = roster || others.map((person) => person.user_id);
      if (unseen.length || (room && (!known || known.length !== list.length))) {
        change((data) => {
          unseen.forEach((person) => {
            data.seen[person.user_id] = person.number;
          });
          if (room) {
            data.rooms[room] = list;
          }
        });
      }
      const data = read();
      const changed = others.filter((person) => data.seen[person.user_id] !== person.number);
      return {
        changed: changed.map((person) => ({ ...person, wasConfirmed: Boolean(data.confirmed[person.user_id]) })),
        added: roster ? others.filter((person) => !roster.includes(person.user_id)) : [],
        replaced: others.filter((person) => data.replaced.includes(person.user_id) && !changed.includes(person)),
      };
    }

    return {
      review,
      lasting: () => {
        read();
        return lasting;
      },
      isConfirmed: (person) => person.state === "ok" && read().confirmed[person.user_id] === person.number,
      /** Neuer Schlüssel ohne Vergleich angenommen; bleibt als „ersetzt“ sichtbar. */
      accept: (person) =>
        change((data) => {
          if (data.confirmed[person.user_id] && data.confirmed[person.user_id] !== person.number) {
            throw new Error("confirm");
          }
          data.seen[person.user_id] = person.number;
          data.replaced = [...data.replaced.filter((id) => id !== person.user_id), person.user_id];
        }),
      /** Nummer persönlich verglichen. */
      confirm: (person) =>
        change((data) => {
          data.seen[person.user_id] = person.number;
          data.confirmed[person.user_id] = person.number;
          data.replaced = data.replaced.filter((id) => id !== person.user_id);
        }),
      /** Neue Leser zur Kenntnis genommen. */
      welcome: (room, people) =>
        change((data) => {
          data.rooms[room] = [...new Set([...(data.rooms[room] || []), ...people.map((person) => person.user_id)])];
        }),
      /** Wahr, wenn der hinterlegte eigene Schlüssel nicht der zuletzt hier entsperrte ist. */
      ownDiffers: (text) => {
        const own = read().own;
        return Boolean(own) && own !== text;
      },
      rememberOwn: (text) =>
        change((data) => {
          data.own = text;
        }),
    };
  }

  function browserStorage() {
    try {
      return window.localStorage;
    } catch (_error) {
      return null;
    }
  }

  /**
   * Warnungen über dem Schreibfeld (templates/core/_chat_key_warnings.html).
   * ``show`` meldet, ob noch etwas zu prüfen ist; so lange darf nichts gesendet
   * werden. ``settled`` läuft nach jeder Entscheidung.
   */
  function warnings(root, trust, settled) {
    const find = (name) => root.querySelector(`[data-key-${name}]`);
    const changedList = find("changed-list");
    let shown = "";

    function decide(action) {
      action();
      settled();
    }

    function row(person) {
      const item = document.createElement("li");
      const name = document.createElement("strong");
      name.textContent = person.label;
      const code = document.createElement("code");
      code.textContent = person.number;
      item.append(name, code);
      const choices = [[wbT("key_compared", "Nummer verglichen, bestätigen"), trust.confirm]];
      if (person.wasConfirmed) {
        const before = document.createElement("span");
        before.textContent = wbT("key_was_confirmed", "Den alten Schlüssel hattest du bestätigt.");
        item.append(before);
      } else {
        choices.push([wbT("key_use_anyway", "Ohne Vergleich verwenden"), trust.accept]);
      }
      for (const [text, action] of choices) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "button secondary";
        button.textContent = text;
        button.addEventListener("click", () => decide(() => action(person)));
        item.append(button);
      }
      return item;
    }

    return {
      show(result) {
        const names = (list) => list.map((person) => person.label).join(", ");
        const state = JSON.stringify([
          result.changed.map((person) => [person.user_id, person.number, person.wasConfirmed]),
          result.replaced.map((person) => person.user_id),
        ]);
        // Nur bei Neuem zeichnen: Das Nachladen soll niemandem den Knopf wegnehmen.
        if (state !== shown) {
          shown = state;
          find("changed").hidden = !result.changed.length;
          changedList.replaceChildren(...result.changed.map(row));
          find("replaced").hidden = !result.replaced.length;
          find("replaced-names").textContent = names(result.replaced);
        }
        find("memory").hidden = trust.lasting();
        return result.changed.length > 0;
      },
    };
  }

  const api = { inspect, number, open: (viewerId) => open(viewerId, browserStorage()), warnings };
  if (typeof module === "object" && module.exports) {
    module.exports = { inspect, number, open };
  } else {
    window.StaffetaTrust = api;
  }
})();
