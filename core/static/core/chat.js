/*
 * Wachenchat, Gruppen und Einzelchats: Verlauf, Nachladen und Senden.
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

  const POLL_MS = 15000;
  const REQUEST_TIMEOUT_MS = 30000;
  const NEAR_END_PX = 80;

  const find = (name) => root.querySelector(`[data-chat-${name}]`);
  const lockPanel = find("locked");
  const thread = find("open");
  const log = find("log");
  const empty = find("empty");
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
  const submit = compose.querySelector("[type='submit']");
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
  const timeFormat = new Intl.DateTimeFormat(document.documentElement.lang || "de", {
    day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit",
  });

  let privateJwk = null; // null heißt gesperrt
  let session = 0; // zählt beim Sperren hoch; ältere Abläufe brechen dann ab
  let ended = false;
  let lastId = 0;
  let timer = 0;
  let refreshing = null;
  let sending = false;
  let stick = true;
  let members = [];
  let checkFirst = false; // geänderter Schlüssel, noch nicht entschieden
  let arriving = []; // liest neu mit und wurde noch nicht zur Kenntnis genommen
  let askedFor = new Set(); // wer dem Absender dabei schon genannt wurde
  const joined = new Set(); // wer seit dem letzten Besuch dazukam
  let unsure = null; // abgeschickt, aber ohne Antwort: kam die Nachricht an?

  const shortText = wbT(
    "passphrase_is_short",
    "Deine Passphrase ist kurz. Wer die Datenbank hat, könnte sie durchprobieren und deine Nachrichten lesen. Ändere sie unter Mein Konto → Chat-Schlüssel.",
  );

  class Stopped extends Error {}

  function say(text) {
    status.hidden = false; // ensureUnlocked blendet leere Meldungen aus
    status.textContent = text || "";
  }

  // --- Anfragen -----------------------------------------------------------------

  async function call(url, payload) {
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
      if (response.status === 403 || response.status === 404) {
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
        throw new Error(wbT("chat_offline", "Keine Verbindung zum Server."));
      }
      throw error;
    } finally {
      window.clearTimeout(timeout);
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

  function article(item) {
    const row = document.createElement("article");
    row.className = item.is_own ? "chat-bubble is-own" : "chat-bubble";
    row.dataset.messageId = String(item.id);

    const avatar = document.createElement("div");
    avatar.className = "chat-avatar";
    avatar.setAttribute("aria-hidden", "true");
    if (item.has_avatar) {
      const image = document.createElement("img");
      image.src = root.dataset.avatarUrl.replace("/0/", `/${item.author_id}/`);
      image.alt = "";
      image.width = 40;
      image.height = 40;
      avatar.append(image);
    } else {
      const initials = document.createElement("span");
      initials.textContent = item.initials || "";
      avatar.append(initials);
    }

    const body = document.createElement("div");
    body.className = "chat-body";
    const head = document.createElement("header");
    const author = document.createElement("strong");
    author.textContent = item.author_name || "";
    const time = document.createElement("time");
    time.dateTime = item.created_at;
    time.textContent = timeFormat.format(new Date(item.created_at));
    head.append(author, time);
    if (!item.is_encrypted) {
      const readable = document.createElement("span");
      readable.className = "chat-warning-tag";
      readable.textContent = wbT("chat_readable", "Unverschlüsselt: Der Server konnte diese Nachricht lesen und schreiben.");
      head.append(readable);
    }
    const text = document.createElement("p");
    text.className = "chat-text";
    body.append(head, text);
    if (root.dataset.hideUrl) {
      const hide = document.createElement("button");
      hide.type = "button";
      hide.className = "button secondary";
      hide.textContent = wbT("chat_hide", "Ausblenden");
      hide.addEventListener("click", () => hideMessage(item.id, row, hide));
      body.append(hide);
    }
    row.append(avatar, body);
    return { row, text };
  }

  async function hideMessage(id, row, button) {
    if (!window.confirm(wbT("chat_hide_confirm", "Diese Nachricht für alle ausblenden? Eine Datei daran wird gelöscht."))) {
      return;
    }
    button.disabled = true;
    try {
      await call(root.dataset.hideUrl.replace("/0/", `/${id}/`), {});
      row.remove();
      empty.hidden = Boolean(log.querySelector("[data-message-id]"));
      log.focus();
    } catch (error) {
      button.disabled = false;
      if (!(error instanceof Stopped)) {
        say(error.message);
      }
    }
  }

  function toEnd() {
    log.scrollTop = log.scrollHeight;
    stick = true;
    newer.hidden = true;
  }

  async function show(items) {
    const mine = session;
    let arrived = false;
    for (const item of items) {
      if (unsure && item.ciphertext === unsure.ciphertext) {
        unsure.arrived = true;
      }
      let plain = null;
      try {
        plain = await kit.decryptEnvelope(item, privateJwk);
      } catch (_error) {
        /* unten als nicht lesbar gemeldet */
      }
      if (mine !== session) {
        return;
      }
      lastId = Math.max(lastId, item.id);
      const rows = [...log.querySelectorAll("[data-message-id]")];
      if (rows.some((row) => Number(row.dataset.messageId) === item.id)) {
        continue;
      }
      const { row, text } = article(item);
      log.insertBefore(row, rows.find((other) => Number(other.dataset.messageId) > item.id) || null);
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
      arrived = arrived || !item.is_own;
    }
    empty.hidden = Boolean(log.querySelector("[data-message-id]"));
    if (stick) {
      toEnd();
    } else if (arrived) {
      newer.hidden = false;
    }
  }

  // --- Nachladen ----------------------------------------------------------------------

  async function load() {
    if (ended || !privateJwk) {
      throw new Stopped();
    }
    const mine = session;
    let data = await call(`${root.dataset.updatesUrl}?nach=${lastId}`);
    if (mine !== session) {
      throw new Stopped();
    }
    if (data.context !== root.dataset.context) {
      kit.forgetKey();
      end(wbT("chat_context_changed", "Konto oder Wache wurde gewechselt. Bitte lade die Seite neu."));
      throw new Stopped();
    }
    const known = new Set(data.results.map((item) => item.id));
    log.querySelectorAll("[data-message-id]").forEach((row) => known.add(Number(row.dataset.messageId)));
    if (data.ids.some((id) => !known.has(id))) {
      // Ältere Nachricht nachgerückt oder verspätet gespeichert.
      data = await call(`${root.dataset.updatesUrl}?nach=0`);
      if (mine !== session) {
        throw new Stopped();
      }
    }
    const visible = new Set(data.ids);
    log.querySelectorAll("[data-message-id]").forEach((row) => {
      if (!visible.has(Number(row.dataset.messageId))) {
        row.remove();
      }
    });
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
    settleUnsure();
  }

  /** Die Antwort ging verloren, die Nachricht nicht: Entwurf leeren statt doppelt senden. */
  function settleUnsure() {
    if (!unsure || !unsure.arrived) {
      return;
    }
    if (input.value.trim() === unsure.text) {
      clearDraft();
    }
    unsure = null;
  }

  function clearDraft() {
    input.value = "";
    if (media) {
      media.reset();
    }
    say("");
  }

  /** Nie zwei Anfragen gleichzeitig: Wer dazukommt, wartet auf die laufende. */
  function refresh() {
    refreshing = refreshing || load().finally(() => {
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

  function plan() {
    window.clearTimeout(timer);
    if (privateJwk && !ended && !document.hidden) {
      timer = window.setTimeout(poll, POLL_MS);
    }
  }

  let pollFailed = false;

  async function poll() {
    try {
      await refreshNow();
      if (pollFailed) {
        pollFailed = false;
        say("");
      }
    } catch (error) {
      if (!(error instanceof Stopped)) {
        pollFailed = true;
        say(`${wbT("chat_refresh_failed", "Neue Nachrichten konnten nicht geladen werden.")} ${error.message}`);
      }
    }
    plan();
  }

  // --- Sperren und Entsperren --------------------------------------------------------------

  function wipe() {
    session += 1;
    privateJwk = null;
    unsure = null;
    lastId = 0;
    stick = true;
    window.clearTimeout(timer);
    log.querySelectorAll("[data-message-id]").forEach((row) => row.remove());
    input.value = "";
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

  compose.addEventListener("submit", async (event) => {
    event.preventDefault();
    const text = input.value.trim();
    if (sending || !privateJwk || (!text && !(media && media.pending()))) {
      return;
    }
    sending = true;
    const mine = session;
    input.readOnly = true;
    submit.setAttribute("aria-disabled", "true");
    say(wbT("chat_sending", "Wird gesendet …"));
    try {
      // Empfänger unmittelbar vorher holen: Gruppen und Schlüssel ändern sich.
      await refreshNow();
      if (!input.value.trim() && !(media && media.pending())) {
        return; // Der letzte Versuch war doch angekommen.
      }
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
      let payload;
      if (media && media.pending()) {
        const prepared = await media.send(text);
        payload = await kit.encryptForRecipients(prepared.plaintext, recipients);
        payload.media_ids = prepared.mediaIds;
      } else {
        payload = await kit.encryptForRecipients(text, recipients);
      }
      if (mine !== session) {
        throw new Stopped();
      }
      unsure = { ciphertext: payload.ciphertext, text, arrived: false };
      await call(window.location.pathname, payload);
      unsure = null;
      clearDraft();
      stick = true;
      await poll();
    } catch (error) {
      if (unsure) {
        await refreshNow().catch(() => {});
      }
      if (!(error instanceof Stopped) && mine === session && (input.value.trim() || (media && media.pending()))) {
        say(`${wbT("send_failed", "Senden fehlgeschlagen.")} ${error.message || ""}`);
        status.scrollIntoView({ block: "center" });
      }
    } finally {
      sending = false;
      input.readOnly = false;
      submit.removeAttribute("aria-disabled");
      if (privateJwk) {
        input.focus({ preventScroll: true });
      }
    }
  });

  // --- Seite --------------------------------------------------------------------------------------

  log.addEventListener("scroll", () => {
    stick = log.scrollHeight - log.scrollTop - log.clientHeight < NEAR_END_PX;
    if (stick) {
      newer.hidden = true;
    }
  }, { passive: true });
  // Bilder wachsen erst beim Laden; am Ende bleiben, wer am Ende war.
  log.addEventListener("load", () => {
    if (stick) {
      toEnd();
    }
  }, true);
  newer.addEventListener("click", () => {
    toEnd();
    log.focus();
  });

  document.addEventListener("visibilitychange", () => {
    window.clearTimeout(timer);
    if (!document.hidden && privateJwk && !ended) {
      poll();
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
