/*
 * Chatliste: alle Unterhaltungen mit ungelesenen Nachrichten (ADR-0005).
 *
 * Ist der Schlüssel in diesem Fenster entsperrt, steht der Anfang der letzten
 * Nachricht dabei. Entschlüsselter Text bleibt im Dokument; kein innerHTML.
 */
document.addEventListener("DOMContentLoaded", () => {
  "use strict";

  const root = document.querySelector("[data-chat-list]");
  const kit = window.StaffetaCrypto;
  const mediaKit = window.StaffetaChatMedia;
  if (!root || !kit || !mediaKit) {
    return;
  }

  const POLL_MS = 10000;
  const list = root.querySelector("[data-chat-list-rows]");
  const status = root.querySelector("[data-chat-list-status]");
  const language = document.documentElement.lang || "de";
  const timeFormat = new Intl.DateTimeFormat(language, { hour: "2-digit", minute: "2-digit" });
  const dateFormat = new Intl.DateTimeFormat(language, { day: "2-digit", month: "2-digit", year: "2-digit" });

  let timer = 0;
  let ended = false;
  let drawn = "";
  let polling = false;

  function element(tag, className, text) {
    const node = document.createElement(tag);
    node.className = className;
    node.textContent = text || "";
    return node;
  }

  function timeLabel(date) {
    const now = new Date();
    if (date.toDateString() === now.toDateString()) {
      return timeFormat.format(date);
    }
    const yesterday = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1);
    return date.toDateString() === yesterday.toDateString() ? wbT("chat_yesterday", "Gestern") : dateFormat.format(date);
  }

  async function preview(message, jwk) {
    if (!message) {
      return wbT("chat_list_empty", "Noch keine Nachrichten");
    }
    if (!jwk) {
      return wbT("chat_list_locked", "Verschlüsselte Nachricht");
    }
    const author = message.is_own ? wbT("chat_you", "Du") : message.author_name;
    try {
      return `${author}: ${mediaKit.describe(await kit.decryptEnvelope(message, jwk)).summary}`;
    } catch (_error) {
      return `${author}: ${wbT("chat_quote_unreadable", "Nicht lesbare Nachricht")}`;
    }
  }

  /** Adresse der Unterhaltung aus Art und Nummer (Wege wie in core/urls.py). */
  function threadUrl(scope) {
    const [kind, id] = scope.split(":");
    if (kind === "private") {
      return `/chat/privat/${Number(id)}/`;
    }
    return kind === "group" ? `/chat/gruppe/${Number(id)}/` : "/chat/";
  }

  function row(item, text) {
    const link = element("a", "list-row");
    link.href = threadUrl(item.scope);
    const time = document.createElement("time");
    time.dateTime = item.updated_at;
    time.textContent = timeLabel(new Date(item.updated_at));
    const content = element("div", "row-content");
    content.append(element("strong", "", item.title), element("small", "chat-list-preview", text));
    link.append(time, content);
    if (item.blocked) {
      link.append(element("span", "status-label locked", wbT("chat_blocked", "blockiert")));
    } else if (item.unread) {
      const count = element("span", "nav-badge", item.unread >= 99 ? "99+" : String(item.unread));
      const label = element("span", "sr-only", ` ${wbT("chat_unread", "ungelesen")}`);
      count.append(label);
      link.append(count);
    }
    return link;
  }

  async function draw(items) {
    const jwk = kit.storedKey();
    const state = JSON.stringify([items, Boolean(jwk), new Date().toDateString()]);
    if (state === drawn) {
      return; // Nichts Neues: Der Fokus bleibt in der Liste.
    }
    const rows = await Promise.all(items.map(async (item) => row(item, await preview(item.last_message, jwk))));
    if (ended) {
      return;
    }
    const focused = list.contains(document.activeElement) ? document.activeElement.href : "";
    list.replaceChildren(...rows);
    drawn = state;
    const again = focused && rows.find((link) => link.href === focused);
    if (again) {
      again.focus({ preventScroll: true });
    }
  }

  function end(text) {
    ended = true;
    window.clearTimeout(timer);
    list.replaceChildren();
    status.textContent = text;
  }

  async function poll() {
    window.clearTimeout(timer);
    if (polling || ended) {
      return; // Nie zwei Abfragen gleichzeitig, nach dem Ende keine mehr.
    }
    polling = true;
    try {
      const response = await fetch(root.dataset.url, { credentials: "same-origin", cache: "no-store", redirect: "manual" });
      if (response.type === "opaqueredirect" || [401, 403, 404].includes(response.status)) {
        kit.forgetKey();
        end(wbT("chat_signed_out", "Deine Sitzung ist beendet. Bitte melde dich neu an."));
        return;
      }
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`); // Fehlerantworten sind keine Daten.
      }
      const data = await response.json();
      if (data.context !== root.dataset.context) {
        kit.forgetKey();
        end(wbT("chat_context_changed", "Konto oder Wache wurde gewechselt. Bitte lade die Seite neu."));
        return;
      }
      await draw(data.results);
      status.textContent = "";
    } catch (_error) {
      status.textContent = wbT("chat_offline", "Keine Verbindung zum Server.");
    } finally {
      polling = false;
    }
    if (!document.hidden && !ended) {
      timer = window.setTimeout(poll, POLL_MS);
    }
  }

  document.addEventListener("visibilitychange", () => {
    window.clearTimeout(timer);
    if (!document.hidden && !ended) {
      poll();
    }
  });
  window.addEventListener("pagehide", () => end(""));
  window.addEventListener("pageshow", (event) => {
    if (event.persisted) {
      window.location.reload();
    }
  });

  draw(JSON.parse(document.getElementById("chat-overview-json").textContent)).then(() => {
    timer = window.setTimeout(poll, POLL_MS);
  });
});
