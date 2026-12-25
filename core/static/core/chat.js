/*
 * Wachenchat, Gruppen und Einzelchats: Verlauf, Nachladen, Senden und
 * Aktionen an einer Nachricht (ADR-0005).
 *
 * Entschlüsselter Text steht nur im Dokument: nicht im Speicher des Browsers,
 * nicht in Adressen und nicht in Protokollen. Sperren, Abmelden und Verlassen
 * der Seite leeren ihn. Kein innerHTML. Schlüssel und Verfahren kommen aus
 * app.js (window.StaffetaCrypto), Dateien aus chat_media.js, bekannte und
 * bestätigte Sicherheitsnummern aus chat_trust.js (window.StaffetaTrust).
 */
document.addEventListener("DOMContentLoaded", () => {
  "use strict";

  const root = document.querySelector("[data-chat]");
  const kit = window.StaffetaCrypto;
  const trustKit = window.StaffetaTrust;
  if (!root || !kit || !trustKit) {
    return;
  }

  const POLL_MS = 3000; // fragt nur den Stand ab, den Verlauf erst bei einer Änderung
  const RETRY_MS = 15000; // nach einem Fehler
  const REQUEST_TIMEOUT_MS = 30000;
  const NEAR_END_PX = 80;
  const NEAR_START_PX = 200;
  const REPORT_TEXT_MAX = 2000;

  const find = (name) => root.querySelector(`[data-chat-${name}]`);
  const lockPanel = find("locked");
  const thread = find("open");
  const log = find("log");
  const empty = find("empty");
  const older = find("older");
  const newer = find("newer");
  const status = find("status");
  const recipientsNote = find("missing");
  const recipientLine = find("recipients");
  const ownWarning = find("own-changed");
  const ownQr = find("own-qr");
  const memberList = find("members");
  const memberCount = find("member-count");
  const compose = find("compose");
  const input = compose.querySelector("[data-secret='body']");
  const counter = find("count");
  const replyBar = find("reply");
  const replyText = find("reply-text");
  const actions = find("actions");
  const report = find("report");
  const blockedNote = find("blocked"); // Sperren gibt es nur im Einzelchat
  const mediaKit = window.StaffetaChatMedia || null;
  const media = mediaKit
    ? mediaKit.bindCompose(compose, {
        baseUrl: root.dataset.mediaUrl || "",
        scope: root.dataset.mediaScope || "",
        viewerId: root.dataset.viewerId || "",
      })
    : null;

  const viewerId = Number(root.dataset.viewerId);
  const peerId = Number(root.dataset.peerId || 0); // nur im Einzelchat
  const room = root.dataset.room || "";
  const maxNames = Number(root.dataset.maxNames || 0); // 0 heißt: alle Namen zeigen
  const trust = trustKit.open(viewerId);
  const warnings = trustKit.warnings(root, trust, () => {
    say("");
    showMembers();
  });
  const language = document.documentElement.lang || "de";
  const timeFormat = new Intl.DateTimeFormat(language, { hour: "2-digit", minute: "2-digit" });
  const dayFormat = new Intl.DateTimeFormat(language, { weekday: "long", day: "numeric", month: "long", year: "numeric" });
  const scope = root.dataset.scope;
  const urls = thread.dataset; // stateUrl, readUrl, deleteUrl, reportUrl, blockUrl

  let privateJwk = null; // null heißt gesperrt
  let session = 0; // zählt beim Sperren hoch; ältere Abläufe brechen dann ab
  let ended = false;
  let lastId = 0;
  let timer = 0;
  let refreshing = null;
  let loading = Promise.resolve(); // Nachladen und Hochblättern laufen nacheinander
  let cursor = null; // Stand des Servers, zu dem der Verlauf gehört
  let hasMore = false;
  let loadingOlder = false;
  let readId = 0;
  let replyId = 0;
  let chosen = null; // Nachricht, zu der ein Dialog offen ist
  const shown = new Map(); // id -> { item, plain, row, quote }
  const gone = new Set(); // gelöscht, während die Seite offen war
  let outbox = []; // eigene Nachrichten, die noch nicht im Verlauf stehen
  let queue = Promise.resolve(); // immer nur eine Nachricht senden, sonst dreht sich die Reihenfolge
  let consent = 0; // zählt hoch, wenn der Nutzer vor dem Senden etwas prüfen muss
  let stick = true;
  let members = [];
  let checkFirst = false; // geänderter Schlüssel, noch nicht entschieden
  let arriving = []; // liest neu mit und wurde noch nicht zur Kenntnis genommen
  let askedFor = new Set(); // wer dem Absender dabei schon genannt wurde
  const joined = new Set(); // wer seit dem letzten Besuch dazukam

  const shortText = wbT(
    "passphrase_is_short",
    "Deine Passphrase ist kurz. Wer die Datenbank hat, könnte sie durchprobieren und deine Nachrichten lesen. Ändere sie unter Mein Konto → Chat-Schlüssel.",
  );

  class Stopped extends Error {}
  class Held extends Error {} // nicht gesendet, weil der Nutzer zuerst etwas prüfen muss

  function say(text) {
    status.hidden = false; // ensureUnlocked blendet leere Meldungen aus
    status.textContent = text || "";
  }

  // --- Anfragen -----------------------------------------------------------------

  /** ``action``: Eine Ablehnung betrifft nur diese Aktion, nicht den Zugriff auf die Unterhaltung. */
  async function call(url, payload, action = false) {
    const abort = new AbortController();
    const timeout = window.setTimeout(() => abort.abort(), REQUEST_TIMEOUT_MS);
    try {
      const response = await fetch(url, {
        method: payload ? "POST" : "GET",
        headers: payload ? { "Content-Type": "application/json", "X-CSRFToken": kit.csrfToken() } : {},
        body: payload ? JSON.stringify(payload) : undefined,
        credentials: "same-origin",
        cache: "no-store",
        redirect: "manual",
        signal: abort.signal,
      });
      if (response.type === "opaqueredirect" || response.status === 401) {
        kit.forgetKey();
        end(wbT("chat_signed_out", "Deine Sitzung ist beendet. Bitte melde dich neu an."));
        throw new Stopped();
      }
      if (!action && (response.status === 403 || response.status === 404)) {
        end(wbT("chat_no_access", "Du hast keinen Zugriff mehr auf diese Unterhaltung."));
        throw new Stopped();
      }
      const data = await response.json().catch(() => ({}));
      if (!response.ok || !data.ok) {
        throw new Error(data.error || wbT("request_failed", "Anfrage fehlgeschlagen."));
      }
      return data;
    } catch (error) {
      if (error instanceof TypeError || error.name === "AbortError") {
        const offline = new Error(wbT("chat_offline", "Keine Verbindung zum Server."));
        offline.unanswered = true;
        throw offline;
      }
      throw error;
    } finally {
      window.clearTimeout(timeout);
    }
  }

  /** Bricht ab, wenn inzwischen gesperrt oder in einem anderen Fenster gewechselt wurde. */
  function checkAnswer(data, mine) {
    if (mine !== session) {
      throw new Stopped();
    }
    if (data.context !== root.dataset.context) {
      kit.forgetKey();
      end(wbT("chat_context_changed", "Konto oder Wache wurde gewechselt. Bitte lade die Seite neu."));
      throw new Stopped();
    }
  }

  // --- Empfänger -----------------------------------------------------------------

  const names = (list) => list.map((member) => member.label).join(", ");

  async function setMembers(list) {
    const ids = list.map((member) => member.user_id).sort((a, b) => a - b);
    // Jede Person genau einmal, mit einer Zahl als ID: Ein zweiter Eintrag für das
    // eigene Konto bekäme sonst unbemerkt den Umschlag.
    const clean = ids.every(Number.isInteger) && new Set(ids).size === ids.length;
    if (!clean) {
      end(wbT("chat_bad_list", "Die Empfängerliste vom Server ist fehlerhaft. Es wird nichts gesendet."));
      throw new Stopped();
    }
    if (peerId && ids.join() !== [viewerId, peerId].sort((a, b) => a - b).join()) {
      end(wbT("chat_wrong_people", "Der Server nennt andere Personen als euch beide. Es wird nichts gesendet."));
      throw new Stopped();
    }
    members = await Promise.all(list.map(trustKit.inspect));
    showMembers();
  }

  function showMembers() {
    const review = trust.review(room, members);
    checkFirst = warnings.show(review);
    arriving = review.added;
    arriving.forEach((member) => joined.add(member.user_id));

    const none = members.filter((member) => member.state === "none");
    const invalid = members.filter((member) => member.state === "invalid");
    const added = members.filter((member) => member.state === "ok" && joined.has(member.user_id));
    const notes = [];
    if (added.length) {
      notes.push(`${wbT("chat_joined", "Neu dabei, liest ab jetzt mit:")} ${names(added)}`);
    }
    if (none.length) {
      notes.push(`${wbT("chat_without_key", "Ohne Schlüssel, kann neue Nachrichten nicht lesen:")} ${names(none)}`);
    }
    if (invalid.length) {
      notes.push(`${wbT("chat_invalid_key", "Ungültiger Schlüssel, Senden ist gesperrt:")} ${names(invalid)}`);
    }
    if (peerId) {
      const open = members.filter((member) => member.user_id === peerId && member.state === "ok" && !trust.isConfirmed(member));
      if (open.length) {
        notes.push(
          `${wbT("chat_not_compared", "Nummer noch nicht verglichen:")} ${names(open)}. ${
            wbT("chat_not_compared_why", "Erst nach dem Vergleich ist sicher, dass niemand sonst mitliest.")}`,
        );
      }
    }
    recipientsNote.hidden = !notes.length;
    recipientsNote.className = added.length ? "notice" : "hint";
    recipientsNote.textContent = notes.join(" · ");

    const readers = members.filter((member) => member.state === "ok" && member.user_id !== viewerId);
    const more = maxNames && readers.length > maxNames ? readers.length - maxNames : 0;
    recipientLine.textContent = readers.length
      ? `${wbT("chat_recipients", "Geht an:")} ${names(more ? readers.slice(0, maxNames) : readers)}${
          more ? ` ${wbT("chat_recipients_more", "und %(count)s weitere (Liste unten)").replace("%(count)s", more)}` : ""
        }`
      : wbT("chat_recipients_none", "Niemand außer dir kann das lesen.");

    const own = members.find((member) => member.user_id === viewerId);
    ownWarning.hidden = !(own && own.state === "ok" && trust.ownDiffers(own.number));
    if (own && own.number && ownQr.dataset.number !== own.number && window.StaffetaKeyQr) {
      ownQr.dataset.number = own.number;
      window.StaffetaKeyQr.draw(ownQr, own.number, own.number);
    }

    memberCount.textContent = String(members.length);
    const waiting = review.changed.map((member) => member.user_id);
    memberList.replaceChildren(...members.map((member) => memberRow(member, waiting)));
  }

  function memberRow(member, waiting) {
    const row = document.createElement("li");
    const name = document.createElement("strong");
    name.textContent = member.label;
    const number = document.createElement(member.number ? "code" : "span");
    number.textContent = member.number || wbT("chat_no_valid_key", "kein gültiger Schlüssel");
    row.append(name, number);
    if (member.state !== "ok" || member.user_id === viewerId || waiting.includes(member.user_id)) {
      return row;
    }
    const state = document.createElement("span");
    state.className = "chat-warning-tag";
    const confirmed = trust.isConfirmed(member);
    state.textContent = confirmed
      ? wbT("key_confirmed", "bestätigt")
      : wbT("key_unconfirmed", "noch nicht verglichen");
    row.append(state);
    if (!confirmed) {
      const confirm = document.createElement("button");
      confirm.type = "button";
      confirm.className = "button secondary";
      confirm.textContent = wbT("key_confirm", "Nummer verglichen");
      confirm.setAttribute("aria-label", `${confirm.textContent}: ${member.label}`);
      confirm.addEventListener("click", () => {
        trust.confirm(member);
        showMembers();
      });
      row.append(confirm);
    }
    return row;
  }

  /** Der Schlüssel im Fenster muss zum hinterlegten eigenen Schlüssel gehören. */
  function isOwnKey(jwk) {
    const own = members.find((member) => member.user_id === viewerId);
    return Boolean(own && own.public_jwk && own.public_jwk.x === jwk.x && own.public_jwk.y === jwk.y);
  }

  // --- Verlauf ----------------------------------------------------------------------

  const messageRows = () => [...log.querySelectorAll("[data-message-id]")];
  const rowId = (row) => Number(row.dataset.messageId);

  function element(tag, className, text) {
    const node = document.createElement(tag);
    node.className = className;
    node.textContent = text || "";
    return node;
  }

  function actionButton(text, action, className = "button secondary") {
    const button = element("button", className, text);
    button.type = "button";
    button.addEventListener("click", action);
    return button;
  }

  /** Gerüst einer Nachricht; ``text`` füllt der Aufrufer. */
  function bubble({ own, author, authorId, initials, hasAvatar, createdAt, replyTo }) {
    const row = element("article", own ? "chat-bubble is-own" : "chat-bubble");
    row.dataset.createdAt = createdAt;
    const avatar = element("div", "chat-avatar");
    avatar.setAttribute("aria-hidden", "true");
    if (hasAvatar) {
      const image = document.createElement("img");
      image.src = root.dataset.avatarUrl.replace("/0/", `/${authorId}/`);
      image.alt = "";
      image.width = 40;
      image.height = 40;
      avatar.append(image);
    } else {
      avatar.append(element("span", "", initials));
    }
    const body = element("div", "chat-body");
    const head = document.createElement("header");
    const time = document.createElement("time");
    time.dateTime = createdAt;
    time.textContent = timeFormat.format(new Date(createdAt));
    head.append(element("strong", "", author), time);
    const quote = replyTo ? element("p", "chat-quote") : null;
    const text = element("p", "chat-text");
    body.append(head, ...(quote ? [quote] : []), text);
    row.append(avatar, body);
    return { row, body, head, quote, text };
  }

  function addMessage(item, plain) {
    const parts = bubble({
      own: item.is_own,
      author: item.author_name,
      authorId: item.author_id,
      initials: item.initials,
      hasAvatar: item.has_avatar,
      createdAt: item.created_at,
      replyTo: item.reply_to,
    });
    const { row, head, text } = parts;
    row.dataset.messageId = String(item.id);
    if (item.is_own) {
      head.append(sentMark());
    }
    if (!item.is_encrypted) {
      head.append(element("span", "chat-warning-tag", wbT("chat_readable", "Unverschlüsselt: Der Server konnte diese Nachricht lesen und schreiben.")));
    }
    const entry = { item, plain, row, quote: parts.quote };
    const more = actionButton("⋯", () => openActions(entry), "icon-button chat-more");
    more.setAttribute(
      "aria-label",
      `${wbT("chat_actions", "Aktionen zur Nachricht")}: ${item.author_name || ""}, ${timeFormat.format(new Date(item.created_at))}`,
    );
    row.append(more);
    const next = messageRows().find((other) => rowId(other) > item.id) || (outbox[0] && outbox[0].row) || null;
    log.insertBefore(row, next);
    shown.set(item.id, entry);
    if (plain === null) {
      row.classList.add("is-unreadable");
      text.textContent = item.wrap
        ? wbT("encrypted_unreadable", "Verschlüsselt – nicht entschlüsselbar (fehlende Schlüssel).")
        : wbT("chat_not_for_you", "Diese Nachricht wurde nicht für deinen Schlüssel verschlüsselt.");
    } else if (mediaKit && item.is_encrypted) {
      mediaKit.renderMessage(text, plain, root.dataset.mediaUrl || "");
    } else {
      text.textContent = plain;
    }
  }

  function sentMark() {
    const mark = element("span", "chat-sent", "✓");
    mark.setAttribute("role", "img");
    mark.setAttribute("aria-label", wbT("chat_sent", "Gesendet"));
    return mark;
  }

  function dayLabel(date) {
    const today = new Date();
    const yesterday = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 1);
    if (date.toDateString() === today.toDateString()) {
      return wbT("chat_today", "Heute");
    }
    return date.toDateString() === yesterday.toDateString() ? wbT("chat_yesterday", "Gestern") : dayFormat.format(date);
  }

  const dayLines = new Map(); // Tag -> Zeile; bestehende bleiben stehen, sonst liest ein Vorleseprogramm sie neu vor

  function drawDays() {
    const used = new Set();
    let before = "";
    for (const row of [...messageRows(), ...outbox.map((job) => job.row)]) {
      const date = new Date(row.dataset.createdAt);
      const day = date.toDateString();
      if (day !== before && !used.has(day)) {
        const line = dayLines.get(day) || element("p", "chat-day");
        dayLines.set(day, line);
        used.add(day);
        if (line.textContent !== dayLabel(date)) {
          line.textContent = dayLabel(date);
        }
        if (row.previousElementSibling !== line) {
          log.insertBefore(line, row);
        }
      }
      before = day;
    }
    for (const [day, line] of dayLines) {
      if (!used.has(day)) {
        line.remove();
        dayLines.delete(day);
      }
    }
  }

  const textOf = (plain) => (mediaKit ? mediaKit.describe(plain).text : plain);

  /** Das Zitat entsteht nur hier aus dem entschlüsselten Verlauf; der Server kennt bloß die Nummer. */
  function quoteOf(id) {
    const entry = shown.get(id);
    if (!entry) {
      return wbT("chat_quote_missing", "Ältere oder gelöschte Nachricht");
    }
    const text = entry.plain === null
      ? wbT("chat_quote_unreadable", "Nicht lesbare Nachricht")
      : mediaKit ? mediaKit.describe(entry.plain).summary : entry.plain;
    return `${entry.item.author_name || ""}: ${text}`;
  }

  /** Alles, was vom ganzen Verlauf abhängt: Tageslinien, Zitate, Leerzustand. */
  function drawThread() {
    drawDays();
    const quoted = [...shown.values()].map((entry) => [entry.quote, entry.item.reply_to]);
    for (const [quote, id] of [...quoted, ...outbox.map((job) => [job.quote, job.replyTo])]) {
      if (quote && quote.textContent !== quoteOf(id)) {
        quote.textContent = quoteOf(id);
      }
    }
    if (replyId && !shown.has(replyId)) {
      setReply(0);
    }
    empty.hidden = Boolean(shown.size || outbox.length);
    older.hidden = !hasMore;
  }

  function toEnd() {
    log.scrollTop = log.scrollHeight;
    stick = true;
    newer.hidden = true;
  }

  /** Ändert den Verlauf, ohne dass sich die gerade gelesene Nachricht verschiebt. */
  function keepPlace(change) {
    const top = log.getBoundingClientRect().top;
    const anchor = messageRows().find((row) => row.getBoundingClientRect().bottom > top);
    const before = anchor ? anchor.getBoundingClientRect().top : 0;
    change();
    if (anchor && anchor.isConnected) {
      log.scrollTop += anchor.getBoundingClientRect().top - before;
    }
  }

  /** ``isOlder``: Seite von weiter oben; die Ansicht bleibt dann immer stehen. */
  async function show(items, isOlder = false) {
    const mine = session;
    const plains = await Promise.all(
      items.map((item) => (shown.has(item.id) ? null : kit.decryptEnvelope(item, privateJwk).catch(() => null))),
    );
    if (mine !== session) {
      return;
    }
    let arrived = false;
    const insert = () => {
      items.forEach((item, index) => {
        lastId = Math.max(lastId, item.id);
        const job = item.is_own && outbox.find((entry) => entry.id === item.id || entry.ciphertexts.has(item.ciphertext));
        if (job) {
          dropJob(job);
        }
        if (!shown.has(item.id)) {
          addMessage(item, plains[index]);
          arrived = arrived || !item.is_own;
        }
      });
      drawThread();
    };
    if (stick && !isOlder) {
      insert();
      toEnd();
    } else {
      keepPlace(insert);
      if (arrived && !isOlder) {
        newer.hidden = false;
      }
    }
  }

  function removeMessage(id) {
    const entry = shown.get(id);
    if (entry) {
      entry.row.remove();
      shown.delete(id);
    }
    if (chosen && chosen.item.id === id) {
      closeDialogs();
    }
  }

  /** Beide Abläufe vergleichen den Verlauf mit der Antwort; gleichzeitig entfernten sie Nachrichten des anderen. */
  function exclusively(run) {
    const result = loading.then(run);
    loading = result.catch(() => {});
    return result;
  }

  async function loadOlder() {
    if (loadingOlder || !hasMore || !privateJwk || ended) {
      return;
    }
    loadingOlder = true;
    older.textContent = wbT("chat_older_loading", "Ältere Nachrichten werden geladen …");
    try {
      await exclusively(loadPageBefore);
    } catch (error) {
      if (!(error instanceof Stopped)) {
        say(`${wbT("chat_older_failed", "Ältere Nachrichten konnten nicht geladen werden.")} ${error.message}`);
      }
    } finally {
      loadingOlder = false;
      older.textContent = wbT("chat_older", "Ältere Nachrichten laden");
    }
  }

  async function loadPageBefore() {
    const [first] = messageRows(); // erst jetzt: Das Nachladen davor kann den Verlauf geändert haben
    if (!hasMore || !first || !privateJwk || ended) {
      return;
    }
    const mine = session;
    const data = await call(`${root.dataset.updatesUrl}?before=${rowId(first)}`);
    checkAnswer(data, mine);
    hasMore = data.has_more;
    if (!hasMore && document.activeElement === older) {
      log.focus({ preventScroll: true });
    }
    await show(data.results, true);
  }

  // --- Nachladen ----------------------------------------------------------------------

  async function load() {
    if (ended || !privateJwk) {
      throw new Stopped();
    }
    const mine = session;
    const state = await call(`${urls.stateUrl}?scope=${encodeURIComponent(scope)}`);
    checkAnswer(state, mine);
    if (state.cursor === cursor) {
      return;
    }
    const delivered = outbox.filter((job) => job.id);
    const [first] = messageRows();
    const from = first ? `&ab=${rowId(first)}` : "";
    const update = async (after) => {
      const data = await call(`${root.dataset.updatesUrl}?nach=${after}${from}`);
      checkAnswer(data, mine);
      const known = new Set([...shown.keys(), ...data.results.map((item) => item.id)]);
      return { data, complete: data.ids.every((id) => known.has(id)) };
    };
    let { data, complete } = await update(lastId);
    if (!complete) {
      ({ data, complete } = await update(0)); // Eine Nachricht wurde verspätet gespeichert.
    }
    const visible = new Set(data.ids);
    const latest = new Set(data.results.map((item) => item.id));
    const vanished = [...shown.keys()].filter((id) => !visible.has(id));
    vanished.forEach((id) => gone.add(id));
    // Nach langer Pause fehlt ein Stück dazwischen: mit den neuesten neu beginnen.
    const dropped = complete ? vanished : [...shown.keys()].filter((id) => !latest.has(id));
    if (!complete || (!first && "has_more" in data)) {
      hasMore = data.has_more;
    }
    keepPlace(() => dropped.forEach(removeMessage));
    delivered.filter((job) => !visible.has(job.id)).forEach(dropJob); // gleich wieder gelöscht
    await setMembers(data.members);
    if (mine !== session) {
      throw new Stopped();
    }
    if (!isOwnKey(privateJwk)) {
      kit.forgetKey();
      lock(wbT("chat_own_key_changed", "Dein Schlüssel wurde ersetzt. Bitte neu entsperren."));
      throw new Stopped();
    }
    await show(data.results);
    if (mine !== session) {
      throw new Stopped();
    }
    cursor = state.cursor;
  }

  /** Nie zwei Anfragen gleichzeitig: Wer dazukommt, wartet auf die laufende. */
  function refresh() {
    refreshing = refreshing || exclusively(load).finally(() => {
      refreshing = null;
    });
    return refreshing;
  }

  /** Stand nach diesem Aufruf: eine schon laufende Anfrage kann älter sein. */
  async function refreshNow() {
    if (refreshing) {
      await refreshing.catch(() => {});
    }
    return refresh();
  }

  let pollFailed = false;

  function plan() {
    window.clearTimeout(timer);
    if (privateJwk && !ended && !document.hidden) {
      timer = window.setTimeout(poll, pollFailed ? RETRY_MS : POLL_MS);
    }
  }

  async function poll() {
    try {
      await refreshNow();
      if (pollFailed) {
        pollFailed = false;
        say("");
      }
      markRead();
    } catch (error) {
      if (!(error instanceof Stopped)) {
        pollFailed = true;
        say(`${wbT("chat_refresh_failed", "Neue Nachrichten konnten nicht geladen werden.")} ${error.message}`);
      }
    }
    plan();
  }

  /** Eigener Lesestand; niemand sonst sieht ihn. Nur, was wirklich auf dem Bildschirm steht. */
  function markRead() {
    if (!privateJwk || ended || document.hidden || !stick || !lastId || readId === lastId) {
      return;
    }
    const id = lastId;
    readId = id;
    call(urls.readUrl, { scope, message_id: id }, true).catch(() => {
      if (readId === id) {
        readId = 0; // beim nächsten Nachladen noch einmal
      }
    });
  }

  // --- Aktionen an einer Nachricht -------------------------------------------------------------

  function setReply(id) {
    replyId = id;
    replyBar.hidden = !id;
    replyText.textContent = id ? quoteOf(id) : "";
  }

  function closeDialogs() {
    chosen = null;
    [actions, report].forEach((dialog) => dialog.open && dialog.close());
    find("report-text").textContent = "";
  }

  function openActions(entry) {
    const own = entry.item.is_own;
    chosen = entry;
    find("actions-title").textContent = `${entry.item.author_name || ""}, ${timeFormat.format(new Date(entry.item.created_at))}`;
    find("do-reply").hidden = compose.hidden;
    find("do-copy").hidden = entry.plain === null || !textOf(entry.plain);
    find("do-delete").hidden = !own;
    find("do-report").hidden = own;
    find("do-hide").hidden = own || !root.dataset.hideUrl;
    actions.showModal();
  }

  /** Knopf im Aktionsdialog: schließt ihn und meldet Fehler über dem Verlauf. */
  function onAction(name, run) {
    find(name).addEventListener("click", async () => {
      const entry = chosen;
      closeDialogs();
      if (!entry) {
        return;
      }
      try {
        await run(entry);
      } catch (error) {
        if (!(error instanceof Stopped)) {
          say(error.message);
        }
      }
    });
  }

  async function erase(entry, url, payload) {
    await call(url, payload, true);
    keepPlace(() => {
      gone.add(entry.item.id);
      removeMessage(entry.item.id);
      drawThread();
    });
    log.focus({ preventScroll: true });
  }

  onAction("do-reply", (entry) => {
    setReply(entry.item.id);
    input.focus();
  });
  onAction("do-copy", async (entry) => {
    try {
      await navigator.clipboard.writeText(textOf(entry.plain));
    } catch (_error) {
      throw new Error(wbT("chat_copy_failed", "Kopieren hat nicht geklappt. Markiere den Text und kopiere ihn von Hand."));
    }
    say(wbT("copied", "Kopiert"));
  });
  onAction("do-delete", async (entry) => {
    if (window.confirm(wbT("chat_delete_confirm", "Diese Nachricht für alle löschen? Text und Datei werden entfernt."))) {
      await erase(entry, urls.deleteUrl, { scope, message_id: entry.item.id });
    }
  });
  onAction("do-hide", async (entry) => {
    if (window.confirm(wbT("chat_hide_confirm", "Diese Nachricht für alle ausblenden? Eine Datei daran wird gelöscht."))) {
      await erase(entry, root.dataset.hideUrl.replace("/0/", `/${entry.item.id}/`), {});
    }
  });
  onAction("do-report", (entry) => {
    chosen = entry;
    find("report-form").reset();
    find("report-error").textContent = "";
    find("report-text").textContent = reportText(entry) || wbT("chat_report_no_text", "Kein Text. Es wird nur die Meldung selbst geschickt.");
    report.showModal();
  });
  find("actions-close").addEventListener("click", closeDialogs);
  find("report-cancel").addEventListener("click", closeDialogs);
  find("reply-cancel").addEventListener("click", () => {
    setReply(0);
    input.focus();
  });

  function reportText(entry) {
    const text = entry.plain === null ? "" : textOf(entry.plain).replaceAll("\0", "");
    return Array.from(text).slice(0, REPORT_TEXT_MAX).join("");
  }

  let reporting = false;
  find("report-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const entry = chosen;
    const reason = find("report-form").querySelector("[name='reason']:checked");
    if (!entry || !reason || reporting) {
      return;
    }
    reporting = true;
    try {
      await call(urls.reportUrl, { scope, message_id: entry.item.id, reason: reason.value, text: reportText(entry) }, true);
      closeDialogs();
      say(wbT("chat_reported", "Danke. Die Meldung ist bei der Verwaltung deiner Wache."));
    } catch (error) {
      if (!(error instanceof Stopped)) {
        find("report-error").textContent = error.message;
      }
    } finally {
      reporting = false;
    }
  });

  // --- Blockieren (nur Einzelchat) -----------------------------------------------------------------

  function showBlocked(blocked) {
    blockedNote.hidden = !blocked;
    compose.hidden = blocked;
    find("block").hidden = blocked;
  }

  async function setBlocked(blocked) {
    try {
      await call(urls.blockUrl, { user_id: peerId, blocked }, true);
      showBlocked(blocked);
      say("");
      (blocked ? find("unblock") : input).focus();
    } catch (error) {
      if (!(error instanceof Stopped)) {
        say(error.message);
      }
    }
  }

  if (peerId) {
    showBlocked(urls.blocked === "1");
    find("block").addEventListener("click", () => {
      if (window.confirm(wbT("chat_block_confirm", "Diese Person blockieren? Ihr könnt euch dann hier nicht mehr schreiben. Wachenchat und Gruppen bleiben, wie sie sind."))) {
        setBlocked(true);
      }
    });
    find("unblock").addEventListener("click", () => setBlocked(false));
  }

  // --- Sperren und Entsperren --------------------------------------------------------------

  function wipe() {
    session += 1;
    privateJwk = null;
    outbox.forEach((job) => job.row.remove());
    outbox = [];
    shown.clear();
    gone.clear();
    cursor = null;
    lastId = 0;
    readId = 0;
    stick = true;
    window.clearTimeout(timer);
    messageRows().forEach((row) => row.remove());
    closeDialogs();
    setReply(0);
    drawDays();
    setDraft("");
    newer.hidden = true;
    if (media) {
      media.reset();
    }
    if (mediaKit) {
      mediaKit.releaseAll();
    }
  }

  function lock(text) {
    wipe();
    thread.hidden = true;
    lockPanel.hidden = false;
    say(text);
  }

  function end(text) {
    ended = true;
    wipe();
    thread.hidden = true;
    lockPanel.hidden = true;
    say(text);
  }

  async function open(jwk) {
    if (!isOwnKey(jwk)) {
      kit.forgetKey();
      say(wbT("chat_own_key_changed", "Dein Schlüssel wurde ersetzt. Bitte neu entsperren."));
      return;
    }
    privateJwk = jwk;
    lockPanel.hidden = true;
    thread.hidden = false;
    say("");
    const mine = session;
    hasMore = urls.hasMore === "1";
    log.setAttribute("aria-busy", "true");
    await show(JSON.parse(root.querySelector("[data-feed-json]").textContent || "[]"));
    log.removeAttribute("aria-busy");
    if (mine === session) {
      await poll();
    }
  }

  find("unlock").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    button.disabled = true;
    say("");
    try {
      const jwk = await kit.ensureUnlocked(status);
      if (!isOwnKey(jwk)) {
        // Schlüssel anderswo ersetzt: Diese Seite kennt noch den alten.
        window.location.reload();
        return;
      }
      await open(jwk);
      if (privateJwk) {
        if (kit.passphraseIsShort()) {
          say(shortText);
        }
        input.focus();
      }
    } catch (error) {
      say(error.message || wbT("unlock_failed", "Entsperren fehlgeschlagen."));
    } finally {
      button.disabled = false;
    }
  });

  find("lock").addEventListener("click", () => {
    kit.forgetKey();
    lock(wbT("chat_locked", "Gesperrt. Der Schlüssel ist aus diesem Fenster gelöscht."));
    find("unlock").focus();
  });

  // --- Senden ---------------------------------------------------------------------------------

  function recipientsOrThrow() {
    if (checkFirst) {
      throw new Error(wbT("chat_check_first", "Bitte zuerst die Warnung über dem Schreibfeld prüfen."));
    }
    if (members.some((member) => member.state === "invalid")) {
      throw new Error(recipientsNote.textContent);
    }
    const ready = members.filter((member) => member.state === "ok");
    if (root.dataset.needsAll && ready.length !== members.length) {
      throw new Error(recipientsNote.textContent);
    }
    return ready.map((member) => ({ user_id: member.user_id, public_jwk: member.public_jwk }));
  }

  function setDraft(text) {
    input.value = text;
    showCount();
  }

  /** Zeigt die Länge erst kurz vor der Grenze; das Feld nimmt danach nichts mehr an. */
  function showCount() {
    const near = input.maxLength > 0 && input.value.length >= input.maxLength * 0.9;
    counter.textContent = near
      ? wbT("chat_length", "%(count)s von %(max)s Zeichen")
          .replace("%(count)s", input.value.length)
          .replace("%(max)s", input.maxLength)
      : "";
  }

  input.addEventListener("input", showCount);

  function dropJob(job) {
    job.row.remove();
    outbox = outbox.filter((other) => other !== job);
  }

  /** Eigene Nachricht sofort anzeigen; ``client_id`` bleibt bei jedem Versuch gleich. */
  function newJob(text, file, replyTo) {
    const own = members.find((member) => member.user_id === viewerId);
    const parts = bubble({ own: true, author: own ? own.label : "", createdAt: new Date().toISOString(), replyTo });
    const job = {
      id: 0, clientId: crypto.randomUUID(), text, file, replyTo, consent, ciphertexts: new Set(),
      row: parts.row, quote: parts.quote,
      state: element("p", "chat-state"), choices: element("div", "chat-actions"),
    };
    job.row.classList.add("is-pending");
    parts.text.textContent = text;
    parts.text.hidden = !text;
    job.choices.append(
      actionButton(wbT("chat_resend", "Erneut senden"), () => {
        job.consent = consent;
        enqueue(job);
      }),
      actionButton(wbT("chat_discard", "Verwerfen"), () => {
        dropJob(job);
        drawThread();
        input.focus();
      }),
    );
    parts.body.append(...(file ? [element("p", "chat-media-note", file.label)] : []), job.state, job.choices);
    outbox.push(job);
    log.append(job.row);
    return job;
  }

  function setState(job, text, failed = false) {
    job.state.textContent = text;
    job.row.classList.toggle("is-failed", failed);
    job.choices.hidden = !failed;
  }

  function enqueue(job) {
    setState(job, wbT("chat_sending", "Wird gesendet …"));
    queue = queue.then(() => deliver(job));
    return queue;
  }

  /** Letzte Prüfung vor dem Verschlüsseln; wirft ``Held``, wenn der Nutzer erst entscheiden muss. */
  function checkedRecipients() {
    try {
      // Neue Leser zuerst nennen; das zweite Senden gilt als Zustimmung.
      if (arriving.some((member) => !askedFor.has(member.user_id))) {
        askedFor = new Set(arriving.map((member) => member.user_id));
        throw new Error(`${wbT("chat_joined_send", "Es liest jemand neu mit. Bitte prüfen und noch einmal senden:")} ${names(arriving)}`);
      }
      const recipients = recipientsOrThrow();
      if (arriving.length) {
        trust.welcome(room, arriving);
        arriving = [];
        askedFor.clear();
      }
      return recipients;
    } catch (error) {
      consent += 1; // Was schon wartet, hat der Nutzer ohne diesen Hinweis abgeschickt.
      throw new Held(error.message);
    }
  }

  async function deliver(job) {
    const mine = session;
    if (!outbox.includes(job)) {
      return;
    }
    try {
      // Empfänger unmittelbar vorher holen: Gruppen und Schlüssel ändern sich.
      await refreshNow();
      if (!outbox.includes(job)) {
        return; // Der letzte Versuch war doch angekommen.
      }
      if (job.consent !== consent) {
        throw new Held(wbT("chat_held", "Bitte zuerst den Hinweis prüfen, dann erneut senden."));
      }
      const recipients = checkedRecipients();
      let plain = job.text;
      if (job.file) {
        job.upload = job.upload || await job.file.send(job.text, (text) => setState(job, text));
        plain = job.upload.plaintext;
      }
      const payload = await kit.encryptForRecipients(plain, recipients);
      if (mine !== session) {
        throw new Stopped();
      }
      payload.client_id = job.clientId;
      if (job.upload) {
        payload.media_ids = job.upload.mediaIds;
      }
      if (job.replyTo && !gone.has(job.replyTo)) {
        payload.reply_to = job.replyTo;
      }
      job.ciphertexts.add(payload.ciphertext);
      setState(job, wbT("chat_sending", "Wird gesendet …"));
      job.id = (await call(window.location.pathname, payload)).id;
      if (mine !== session) {
        throw new Stopped();
      }
      setState(job, `✓ ${wbT("chat_sent", "Gesendet")}`);
      say("");
      await poll();
    } catch (error) {
      if (error.unanswered && job.ciphertexts.size) {
        await refreshNow().catch(() => {}); // Vielleicht ging nur die Antwort verloren.
      }
      if (error instanceof Stopped || mine !== session || !outbox.includes(job)) {
        return;
      }
      if (!error.unanswered) {
        job.upload = null; // Der Server hat abgelehnt; die Datei kann der Grund sein.
      }
      fail(job, error);
    }
  }

  function fail(job, error) {
    say(`${wbT("send_failed", "Senden fehlgeschlagen.")} ${error.message || ""}`);
    if (error instanceof Held && !job.file && !input.value && !replyId && !(media && media.pending())) {
      // Nichts ging hinaus: Text zurück ins Schreibfeld, neben den Hinweis.
      dropJob(job);
      setDraft(job.text);
      setReply(job.replyTo);
      drawThread();
      status.scrollIntoView({ block: "center" });
      return;
    }
    setState(job, `${wbT("chat_failed", "Nicht gesendet.")} ${error.message || ""}`, true);
    if (stick) {
      toEnd();
    }
  }

  compose.addEventListener("submit", async (event) => {
    event.preventDefault();
    const text = input.value.trim();
    const withFile = Boolean(media && media.pending());
    if (!privateJwk || (!text && !withFile)) {
      return;
    }
    const job = newJob(text, withFile ? media.take() : null, replyId);
    setDraft("");
    setReply(0);
    const sent = enqueue(job);
    drawThread();
    toEnd();
    input.focus({ preventScroll: true });
    await sent;
  });

  // --- Seite --------------------------------------------------------------------------------------

  log.addEventListener("scroll", () => {
    stick = log.scrollHeight - log.scrollTop - log.clientHeight < NEAR_END_PX;
    if (stick) {
      newer.hidden = true;
      markRead();
    }
    if (log.scrollTop < NEAR_START_PX) {
      loadOlder();
    }
  }, { passive: true });
  older.addEventListener("click", loadOlder);
  // Bilder wachsen erst beim Laden; am Ende bleiben, wer am Ende war.
  log.addEventListener("load", () => {
    if (stick) {
      toEnd();
    }
  }, true);
  newer.addEventListener("click", () => {
    toEnd();
    markRead();
    log.focus();
  });

  document.addEventListener("visibilitychange", () => {
    window.clearTimeout(timer);
    if (!document.hidden && privateJwk && !ended) {
      poll();
    }
  });
  window.addEventListener("online", () => {
    if (pollFailed && !document.hidden) {
      poll();
    }
  });
  // Es gibt keine Warteschlange über das Neuladen hinaus.
  window.addEventListener("beforeunload", (event) => {
    if (outbox.some((job) => !job.id)) {
      event.preventDefault();
    }
  });
  window.addEventListener("pagehide", wipe);
  window.addEventListener("pageshow", (event) => {
    if (event.persisted) {
      window.location.reload();
    }
  });
  document.querySelectorAll("[data-clear-cache-on-submit]").forEach((form) => {
    form.addEventListener("submit", () => lock(""));
  });

  (async () => {
    try {
      await setMembers(JSON.parse(root.querySelector("[data-members-json]").textContent || "[]"));
      const jwk = kit.storedKey();
      if (jwk) {
        await open(jwk);
      }
    } catch (error) {
      if (!(error instanceof Stopped)) {
        throw error;
      }
    }
  })();
});
