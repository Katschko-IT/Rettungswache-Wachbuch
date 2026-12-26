(() => {
  const doc = document;
  const root = doc.documentElement;

  function csrfToken() {
    const meta = doc.querySelector('meta[name="csrf-token"]');
    return meta ? meta.getAttribute("content") : "";
  }

  function setStatus(el, text) {
    if (!el) {
      return;
    }
    el.hidden = !text;
    el.textContent = text || "";
  }

  function bufferToBase64url(buffer) {
    const bytes = new Uint8Array(buffer);
    let binary = "";
    bytes.forEach((value) => {
      binary += String.fromCharCode(value);
    });
    return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
  }

  function base64urlToBuffer(value) {
    const padded = value.replace(/-/g, "+").replace(/_/g, "/");
    const pad = "=".repeat((4 - (padded.length % 4)) % 4);
    const raw = atob(padded + pad);
    const bytes = new Uint8Array(raw.length);
    for (let i = 0; i < raw.length; i += 1) {
      bytes[i] = raw.charCodeAt(i);
    }
    return bytes.buffer;
  }

  function revivePublicKeyOptions(options) {
    const copy = structuredClone(options);
    copy.challenge = base64urlToBuffer(copy.challenge);
    if (copy.user && copy.user.id) {
      copy.user.id = base64urlToBuffer(copy.user.id);
    }
    if (copy.excludeCredentials) {
      copy.excludeCredentials = copy.excludeCredentials.map((item) => ({
        ...item,
        id: base64urlToBuffer(item.id),
      }));
    }
    if (copy.allowCredentials) {
      copy.allowCredentials = copy.allowCredentials.map((item) => ({
        ...item,
        id: base64urlToBuffer(item.id),
      }));
    }
    return copy;
  }

  function serializeCredential(credential) {
    const response = credential.response;
    const raw = {
      id: credential.id,
      rawId: bufferToBase64url(credential.rawId),
      type: credential.type,
      response: {},
      clientExtensionResults: credential.getClientExtensionResults(),
    };
    if (response.attestationObject) {
      raw.response = {
        clientDataJSON: bufferToBase64url(response.clientDataJSON),
        attestationObject: bufferToBase64url(response.attestationObject),
      };
    } else {
      raw.response = {
        clientDataJSON: bufferToBase64url(response.clientDataJSON),
        authenticatorData: bufferToBase64url(response.authenticatorData),
        signature: bufferToBase64url(response.signature),
        userHandle: response.userHandle ? bufferToBase64url(response.userHandle) : null,
      };
    }
    return raw;
  }

  async function postJson(url, payload) {
    const response = await fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": csrfToken(),
      },
      credentials: "same-origin",
      body: JSON.stringify(payload),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok || data.ok === false) {
      throw new Error(data.error || wbT("request_failed", "Anfrage fehlgeschlagen."));
    }
    return data;
  }

  // Rohmeldungen des Browsers sind englisch und helfen niemandem weiter.
  function passkeyMessage(error, fallback) {
    if (!(error instanceof DOMException)) {
      return error.message || fallback;
    }
    return error.name === "SecurityError" ? wbT("passkey_wrong_address", fallback) : fallback;
  }

  async function runPasskeyLogin(statusEl) {
    setStatus(statusEl, wbT("passkey_checking", "Passkey wird geprüft …"));
    const optionsResponse = await fetch("/anmelden/passkey/optionen/", { credentials: "same-origin" });
    if (!optionsResponse.ok) {
      throw new Error(wbT("passkey_unavailable", "Passkeys sind hier nicht verfügbar."));
    }
    const options = revivePublicKeyOptions(await optionsResponse.json());
    const credential = await navigator.credentials.get({ publicKey: options });
    const result = await postJson("/anmelden/passkey/pruefen/", {
      credential: serializeCredential(credential),
    });
    window.location.href = result.redirect || "/";
  }

  async function runPasskeyMfa(statusEl) {
    setStatus(statusEl, wbT("passkey_checking", "Passkey wird geprüft …"));
    const optionsResponse = await fetch("/anmelden/mfa/passkey/optionen/", { credentials: "same-origin" });
    if (!optionsResponse.ok) {
      throw new Error(wbT("passkey_confirm_impossible", "Passkey-Bestätigung nicht möglich."));
    }
    const options = revivePublicKeyOptions(await optionsResponse.json());
    const credential = await navigator.credentials.get({ publicKey: options });
    const result = await postJson("/anmelden/mfa/passkey/pruefen/", {
      credential: serializeCredential(credential),
    });
    window.location.href = result.redirect || "/";
  }

  async function runPasskeyRegister(statusEl) {
    setStatus(statusEl, wbT("passkey_registering", "Passkey wird registriert …"));
    const optionsResponse = await fetch("/konto/mfa/passkey/optionen/", { credentials: "same-origin" });
    if (!optionsResponse.ok) {
      throw new Error(wbT("passkey_register_impossible", "Passkey-Registrierung nicht möglich."));
    }
    const options = revivePublicKeyOptions(await optionsResponse.json());
    const credential = await navigator.credentials.create({ publicKey: options });
    await postJson("/konto/mfa/passkey/pruefen/", {
      credential: serializeCredential(credential),
      device_name: navigator.platform || "Passkey",
    });
    window.location.reload();
  }

  function urlBase64ToUint8Array(base64String) {
    const padding = "=".repeat((4 - (base64String.length % 4)) % 4);
    const base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
    const raw = atob(base64);
    const output = new Uint8Array(raw.length);
    for (let i = 0; i < raw.length; i += 1) {
      output[i] = raw.charCodeAt(i);
    }
    return output;
  }

  // Push-Abo dieses Browsers. Der Server löscht es bei einem Passwortwechsel auf
  // allen Geräten. Nach der nächsten Anmeldung (neues „check“) meldet es sich
  // wieder an, aber nur für die Person, die es hier eingeschaltet hat („owner“).
  const PUSH_KEY = "wachbuch-push";
  const pushMeta = doc.querySelector('meta[name="push-check"]');

  function readPush() {
    try {
      return JSON.parse(localStorage.getItem(PUSH_KEY)) || {};
    } catch (_error) {
      return {};
    }
  }

  function rememberPush(owner) {
    try {
      localStorage.setItem(PUSH_KEY, JSON.stringify({ owner, check: pushMeta ? pushMeta.content : "" }));
    } catch (_error) {
      /* ohne Speicher fragt jede Seite erneut */
    }
  }

  // true, wenn dieser Browser für das angemeldete Konto Push bekommt.
  async function syncPush() {
    if (!pushMeta || !("serviceWorker" in navigator) || !("PushManager" in window) || Notification.permission !== "granted") {
      return false;
    }
    const registration = await navigator.serviceWorker.ready;
    const subscription = await registration.pushManager.getSubscription();
    if (!subscription) {
      return false;
    }
    const { owner, url } = pushMeta.dataset;
    const status = await postJson(url, { action: "status", endpoint: subscription.endpoint });
    if (!status.registered) {
      if (readPush().owner !== owner) {
        return false;
      }
      await postJson(url, subscription.toJSON());
    }
    rememberPush(owner);
    return true;
  }

  async function runPushSubscribe(statusEl, config) {
    setStatus(statusEl, "Berechtigung wird angefragt …");
    const permission = await Notification.requestPermission();
    if (permission !== "granted") {
      throw new Error(wbT("notifications_not_allowed", "Benachrichtigungen wurden nicht erlaubt."));
    }
    const registration = await navigator.serviceWorker.ready;
    const subscription = await registration.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: urlBase64ToUint8Array(config.vapidPublicKey),
    });
    await postJson(config.subscribeUrl, subscription.toJSON());
    rememberPush(pushMeta ? pushMeta.dataset.owner : "");
    window.location.reload();
  }

  async function runPushUnsubscribe(statusEl, config) {
    setStatus(statusEl, "Push wird deaktiviert …");
    const registration = await navigator.serviceWorker.ready;
    const subscription = await registration.pushManager.getSubscription();
    const endpoint = subscription ? subscription.endpoint : "";
    rememberPush("");
    if (subscription) {
      await subscription.unsubscribe();
    }
    await postJson(config.subscribeUrl, { action: "unsubscribe", endpoint });
    window.location.reload();
  }

  // Verbindungsbanner: steht, solange das Gerät offline ist ODER der Server
  // der Wache nicht antwortet (WLAN da, Server aus). Das zweite merkt
  // navigator.onLine nicht, deshalb fragt probeServer() eine kleine statische
  // Datei am Service Worker vorbei ab (HEAD, ohne Cache).
  let serverReachable = true;

  function setOnlineState() {
    const online = navigator.onLine && serverReachable;
    root.dataset.connection = online ? "online" : "offline";
    const chip = doc.querySelector("[data-connection-chip]");
    if (!chip) {
      return;
    }
    chip.hidden = online;
    const text = chip.querySelector("[data-connection-text]") || chip;
    text.textContent = wbT("offline_banner", "Offline – angezeigte Daten können veraltet sein");
  }

  function probeServer() {
    const chip = doc.querySelector("[data-connection-chip]");
    const url = chip && chip.getAttribute("data-probe-url");
    if (!url || !navigator.onLine || typeof fetch !== "function") {
      return;
    }
    fetch(url, { method: "HEAD", cache: "no-store", credentials: "same-origin" })
      .then((response) => { serverReachable = response.ok || response.status < 500; })
      .catch(() => { serverReachable = false; })
      .then(setOnlineState);
  }

  window.addEventListener("online", () => { setOnlineState(); probeServer(); });
  window.addEventListener("offline", setOnlineState);
  window.addEventListener("load", probeServer);
  doc.addEventListener("visibilitychange", () => {
    if (!doc.hidden) {
      probeServer();
    }
  });
  setOnlineState();

  if ("serviceWorker" in navigator) {
    window.addEventListener("load", () => {
      if (doc.body.hasAttribute("data-terminal-device")) {
        // Wachenterminal: kein Offline-Seitencache auf einem gemeinsamen Gerät.
        navigator.serviceWorker.getRegistrations()
          .then((registrations) => registrations.forEach((registration) => registration.unregister()))
          .catch(() => {});
        return;
      }
      navigator.serviceWorker.register("/service-worker.js", { scope: "/" }).catch(() => {});
    });
  }

  let deferredPrompt = null;
  const installBanner = doc.querySelector("[data-install-banner]");
  const installButton = doc.querySelector("[data-install-button]");
  const dismissButton = doc.querySelector("[data-install-dismiss]");

  function hideInstallBanner() {
    if (installBanner) {
      installBanner.hidden = true;
    }
  }

  function installDismissed() {
    try {
      return Boolean(
        localStorage.getItem("rwsth-install-dismissed") ||
          localStorage.getItem("rwsth-installed")
      );
    } catch (_error) {
      return false;
    }
  }

  window.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault();
    deferredPrompt = event;
    // Ein einmal abgelehnter oder installierter Hinweis darf nicht bei jedem
    // Seitenaufruf erneut erscheinen.
    if (
      installBanner &&
      !installDismissed() &&
      !window.matchMedia("(display-mode: standalone)").matches
    ) {
      installBanner.hidden = false;
    }
  });

  window.addEventListener("appinstalled", () => {
    deferredPrompt = null;
    hideInstallBanner();
    try {
      localStorage.setItem("rwsth-installed", "1");
    } catch (_error) {
      /* ignore quota / private mode */
    }
  });

  if (installButton) {
    installButton.addEventListener("click", async () => {
      if (!deferredPrompt) {
        return;
      }
      deferredPrompt.prompt();
      await deferredPrompt.userChoice;
      deferredPrompt = null;
      hideInstallBanner();
    });
  }

  if (dismissButton) {
    dismissButton.addEventListener("click", () => {
      hideInstallBanner();
      try {
        localStorage.setItem("rwsth-install-dismissed", String(Date.now()));
      } catch (_error) {
        /* ignore */
      }
    });
  }

  try {
    if (localStorage.getItem("rwsth-install-dismissed")) {
      hideInstallBanner();
    }
  } catch (_error) {
    /* ignore */
  }

  doc.querySelectorAll("[data-clear-cache-on-submit]").forEach((form) => {
    form.addEventListener("submit", () => {
      if (navigator.serviceWorker && navigator.serviceWorker.controller) {
        navigator.serviceWorker.controller.postMessage({ type: "CLEAR_CACHES" });
      }
    });
  });

  const loginBtn = doc.querySelector("[data-passkey-login]");
  if (loginBtn) {
    loginBtn.addEventListener("click", async () => {
      const status = doc.querySelector("[data-passkey-login-status]");
      try {
        await runPasskeyLogin(status);
      } catch (error) {
        const failed = wbT("passkey_login_failed", "Passkey-Anmeldung fehlgeschlagen.");
        const refused = error.name === "NotAllowedError";
        setStatus(status, refused ? wbT("passkey_not_allowed", failed) : passkeyMessage(error, failed));
      }
    });
  }

  const mfaBtn = doc.querySelector("[data-passkey-mfa]");
  if (mfaBtn) {
    mfaBtn.addEventListener("click", async () => {
      const status = doc.querySelector("[data-passkey-mfa-status]");
      try {
        await runPasskeyMfa(status);
      } catch (error) {
        setStatus(status, passkeyMessage(error, wbT("passkey_confirm_failed", "Passkey-Bestätigung fehlgeschlagen.")));
      }
    });
  }

  const registerBtn = doc.querySelector("[data-passkey-register]");
  if (registerBtn) {
    registerBtn.addEventListener("click", async () => {
      const status = doc.querySelector("[data-passkey-register-status]");
      try {
        await runPasskeyRegister(status);
      } catch (error) {
        setStatus(status, passkeyMessage(error, wbT("passkey_register_failed", "Passkey-Registrierung fehlgeschlagen.")));
      }
    });
  }

  const pushConfigEl = doc.getElementById("push-config");
  if (pushConfigEl) {
    const config = JSON.parse(pushConfigEl.textContent || "{}");
    const status = doc.querySelector("[data-push-status]");
    const subscribeBtn = doc.querySelector("[data-push-subscribe]");
    const unsubscribeBtn = doc.querySelector("[data-push-unsubscribe]");
    const state = doc.querySelector("[data-push-state]");
    syncPush().then((active) => {
      if (subscribeBtn) {
        subscribeBtn.hidden = active;
      }
      if (unsubscribeBtn) {
        unsubscribeBtn.hidden = !active;
      }
      if (state) {
        state.textContent = active ? state.dataset.on : state.dataset.off;
      }
    }).catch(() => {});
    if (subscribeBtn) {
      subscribeBtn.addEventListener("click", async () => {
        try {
          await runPushSubscribe(status, config);
        } catch (error) {
          setStatus(status, error.message || wbT("push_enable_failed", "Push konnte nicht aktiviert werden."));
        }
      });
    }
    if (unsubscribeBtn) {
      unsubscribeBtn.addEventListener("click", async () => {
        try {
          await runPushUnsubscribe(status, config);
        } catch (error) {
          setStatus(status, error.message || wbT("push_disable_failed", "Push konnte nicht deaktiviert werden."));
        }
      });
    }
  }

  if (pushMeta && !pushConfigEl) {
    const stored = readPush();
    const mine = !stored.owner || stored.owner === pushMeta.dataset.owner;
    if (mine && stored.check !== pushMeta.content) {
      syncPush().then((active) => {
        if (!active && !stored.owner) {
          rememberPush("");
        }
      }).catch(() => {});
    }
  }

  const SESSION_KEY = "rwsth-e2ee-private-jwk";
  const te = new TextEncoder();
  const td = new TextDecoder();

  function bytesToB64url(bytes) {
    const view = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
    let binary = "";
    view.forEach((value) => {
      binary += String.fromCharCode(value);
    });
    return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
  }

  function b64urlToBytes(value) {
    return new Uint8Array(base64urlToBuffer(value));
  }

  // Nur diese zwei Namen gelten, auch wenn der Server etwas anderes nennt (ADR-0006).
  const PBKDF2 = "pbkdf2-sha256";
  const ARGON2ID = "argon2id-m65536-t3-p4";
  const argon2WorkerUrl = doc.currentScript ? doc.currentScript.dataset.argon2Worker : "";

  /** Argon2id rechnet je nach Gerät einige Sekunden, deshalb im Worker. */
  function argon2id(passphrase, salt) {
    return new Promise((resolve, reject) => {
      const worker = new Worker(argon2WorkerUrl);
      worker.onmessage = (event) => {
        worker.terminate();
        resolve(event.data);
      };
      worker.onerror = () => {
        worker.terminate();
        reject(new Error(wbT("key_derivation_failed", "Dein Browser konnte die Passphrase nicht verarbeiten. Bitte lade die Seite neu.")));
      };
      worker.postMessage({ passphrase: te.encode(passphrase), salt });
    });
  }

  async function deriveWrapKey(passphrase, saltB64, kdf, iterations) {
    if (kdf === ARGON2ID && iterations === 3) {
      const raw = await argon2id(passphrase, b64urlToBytes(saltB64));
      return crypto.subtle.importKey("raw", raw, { name: "AES-GCM" }, false, ["encrypt", "decrypt"]);
    }
    if (kdf !== PBKDF2 || iterations > 1000000) {
      throw new Error(wbT("key_kdf_unknown", "Diese Seite kennt das Verfahren deines Schlüssels nicht. Bitte lade sie neu."));
    }
    const baseKey = await crypto.subtle.importKey("raw", te.encode(passphrase), "PBKDF2", false, ["deriveKey"]);
    return crypto.subtle.deriveKey(
      { name: "PBKDF2", salt: b64urlToBytes(saltB64), iterations, hash: "SHA-256" },
      baseKey,
      { name: "AES-GCM", length: 256 },
      false,
      ["encrypt", "decrypt"],
    );
  }

  /** Umschließt den privaten Schlüssel mit einer Passphrase; das Ergebnis darf der Server speichern. */
  async function wrapPrivateJwk(privateJwk, passphrase, kdf) {
    const salt = bytesToB64url(crypto.getRandomValues(new Uint8Array(16)));
    const iterations = kdf === ARGON2ID ? 3 : 600000;
    const wrapKey = await deriveWrapKey(passphrase, salt, kdf, iterations);
    const iv = crypto.getRandomValues(new Uint8Array(12));
    const wrapped = await crypto.subtle.encrypt(
      { name: "AES-GCM", iv },
      wrapKey,
      te.encode(JSON.stringify(privateJwk)),
    );
    return {
      wrapped_private_jwk: `${bytesToB64url(iv)}.${bytesToB64url(new Uint8Array(wrapped))}`,
      kdf,
      kdf_salt: salt,
      kdf_iterations: iterations,
    };
  }

  const publicPart = (jwk) => ({ kty: "EC", crv: "P-256", x: jwk.x, y: jwk.y });

  async function generateIdentity(passphrase, kdf) {
    const pair = await crypto.subtle.generateKey({ name: "ECDH", namedCurve: "P-256" }, true, ["deriveBits"]);
    const privateJwk = await crypto.subtle.exportKey("jwk", pair.privateKey);
    return {
      public_jwk: publicPart(privateJwk),
      private_jwk: privateJwk,
      ...(await wrapPrivateJwk(privateJwk, passphrase, kdf)),
    };
  }

  /** Merkt sich hier die eigene Sicherheitsnummer, damit ein Austausch später auffällt. */
  async function rememberOwnKey(userId, privateJwk) {
    if (window.StaffetaTrust) {
      window.StaffetaTrust.open(Number(userId)).rememberOwn(await window.StaffetaTrust.number(publicPart(privateJwk)));
    }
  }

  async function openIdentity(bundle, passphrase) {
    const [ivB64, dataB64] = String(bundle.wrapped_private_jwk || "").split(".");
    if (!ivB64 || !dataB64) {
      throw new Error(wbT("key_envelope_corrupt", "Gespeicherter Schlüsselumschlag ist beschädigt."));
    }
    const wrapKey = await deriveWrapKey(
      passphrase,
      bundle.kdf_salt,
      bundle.kdf || PBKDF2,
      bundle.kdf_iterations || 600000,
    );
    let plain;
    try {
      plain = await crypto.subtle.decrypt(
        { name: "AES-GCM", iv: b64urlToBytes(ivB64) },
        wrapKey,
        b64urlToBytes(dataB64),
      );
    } catch (_error) {
      throw new Error(wbT("passphrase_wrong", "Die Passphrase stimmt nicht."));
    }
    const privateJwk = JSON.parse(td.decode(plain));
    const stored = bundle.public_jwk || {};
    if (stored.x !== privateJwk.x || stored.y !== privateJwk.y) {
      throw new Error(
        wbT(
          "own_key_mismatch",
          "Auf dem Server steht ein anderer Schlüssel als deiner. Schreib nichts Vertrauliches und melde das.",
        ),
      );
    }
    return privateJwk;
  }

  /** Verfahren für einen neuen Umschlag: Von Argon2id geht es nie zurück. */
  function newKdf(bundle) {
    return bundle.kdf === ARGON2ID || bundle.kdf_new === ARGON2ID ? ARGON2ID : PBKDF2;
  }

  /**
   * Stellt den Umschlag nach dem Entsperren still auf Argon2id um. Der Schlüssel bleibt
   * derselbe. Der Server bekommt den neuen Umschlag erst, wenn er sich hier öffnen ließ,
   * und nimmt ihn nur, wenn die Passphrase nicht inzwischen woanders geändert wurde.
   */
  async function upgradeEnvelope(bundle, passphrase, privateJwk) {
    const public_jwk = publicPart(privateJwk);
    const envelope = await wrapPrivateJwk(privateJwk, passphrase, ARGON2ID);
    const opened = await openIdentity({ ...envelope, public_jwk }, passphrase);
    if (opened.d !== privateJwk.d) {
      return;
    }
    await postJson("/konto/crypto/", {
      public_jwk,
      ...envelope,
      expected_salt: bundle.kdf_salt,
      replace: true,
      rewrap: true,
    });
  }

  let upgrading = Promise.resolve();
  let shortPassphrase = false;

  async function unlockIdentity(bundle, passphrase) {
    const privateJwk = await openIdentity(bundle, passphrase);
    shortPassphrase = Array.from(passphrase).length < 14; // wie MIN_LENGTH in passphrase.js
    storeKey(privateJwk);
    await rememberOwnKey(bundle.user_id, privateJwk);
    if (bundle.kdf === PBKDF2 && newKdf(bundle) === ARGON2ID) {
      // Läuft nebenher. Klappt es nicht, bleibt der alte Umschlag bis zum nächsten Entsperren.
      upgrading = upgradeEnvelope(bundle, passphrase, privateJwk).catch(() => {});
    }
    return privateJwk;
  }

  async function fetchBundle() {
    await upgrading;
    const response = await fetch("/konto/crypto/bundle.json", { credentials: "same-origin", cache: "no-store" });
    return response.json();
  }

  async function ownBundle() {
    const bundle = await fetchBundle();
    if (!bundle.configured) {
      throw new Error(wbT("setup_keys_first", "Bitte zuerst unter Mein Konto Schlüssel einrichten."));
    }
    return bundle;
  }

  // --- Entsperrter Schlüssel ---
  // Browser schreiben sessionStorage auf die Festplatte, und dort bleibt es auch
  // nach dem Löschen lesbar. Deshalb liegt dort nur der Schlüssel, überlagert mit
  // gleich vielen Zufallsbytes. Die Zufallsbytes stehen in window.name, das zum
  // offenen Fenster gehört. Eine Hälfte allein verrät nichts.
  const PAD_PREFIX = "staffeta-chat-pad:";

  const hasPad = () => String(window.name || "").startsWith(PAD_PREFIX);

  function overlay(bytes, pad) {
    return bytes.map((value, index) => value ^ pad[index]);
  }

  function storeKey(jwk) {
    try {
      const bytes = te.encode(JSON.stringify(jwk));
      const pad = crypto.getRandomValues(new Uint8Array(bytes.length));
      sessionStorage.setItem(SESSION_KEY, bytesToB64url(overlay(bytes, pad)));
      window.name = PAD_PREFIX + bytesToB64url(pad);
    } catch (_error) {
      /* ohne Speicher bleibt der Schlüssel nur in diesem Fenster */
    }
  }

  function loadSessionPrivateJwk() {
    try {
      const stored = sessionStorage.getItem(SESSION_KEY);
      if (!stored || !hasPad()) {
        forgetKey(); // auch ein Schlüssel aus einer früheren Version
        return null;
      }
      const pad = b64urlToBytes(window.name.slice(PAD_PREFIX.length));
      const bytes = b64urlToBytes(stored);
      return bytes.length === pad.length ? JSON.parse(td.decode(overlay(bytes, pad))) : null;
    } catch (_error) {
      return null;
    }
  }

  function forgetKey() {
    if (hasPad()) {
      window.name = "";
    }
    try {
      sessionStorage.removeItem(SESSION_KEY);
    } catch (_error) {
      /* ohne Speicher gibt es nichts zu löschen */
    }
  }
  // --- Ende entsperrter Schlüssel ---

  // Nach dem Abmelden darf der Schlüssel nicht im Fenster liegen bleiben.
  // Ohne Abmeldeformular ist niemand angemeldet.
  const logoutForms = doc.querySelectorAll("[data-clear-cache-on-submit]");
  logoutForms.forEach((form) => form.addEventListener("submit", forgetKey));
  if (!logoutForms.length) {
    forgetKey();
  }

  async function importPrivateKey(jwk) {
    return crypto.subtle.importKey("jwk", jwk, { name: "ECDH", namedCurve: "P-256" }, false, ["deriveBits"]);
  }

  async function importPublicKey(jwk) {
    return crypto.subtle.importKey("jwk", jwk, { name: "ECDH", namedCurve: "P-256" }, false, []);
  }

  async function wrapKeyForRecipient(messageKeyRaw, recipientPublicJwk) {
    const ephemeral = await crypto.subtle.generateKey({ name: "ECDH", namedCurve: "P-256" }, true, ["deriveBits"]);
    const recipientKey = await importPublicKey(recipientPublicJwk);
    const bits = await crypto.subtle.deriveBits({ name: "ECDH", public: recipientKey }, ephemeral.privateKey, 256);
    const hkdfBase = await crypto.subtle.importKey("raw", bits, "HKDF", false, ["deriveKey"]);
    const aesKey = await crypto.subtle.deriveKey(
      { name: "HKDF", hash: "SHA-256", salt: new Uint8Array(32), info: te.encode("wachbuch-e2ee-v1") },
      hkdfBase,
      { name: "AES-GCM", length: 256 },
      false,
      ["encrypt"],
    );
    const iv = crypto.getRandomValues(new Uint8Array(12));
    const wrapped = await crypto.subtle.encrypt({ name: "AES-GCM", iv }, aesKey, messageKeyRaw);
    const epk = await crypto.subtle.exportKey("jwk", ephemeral.publicKey);
    return {
      epk: { kty: epk.kty, crv: epk.crv, x: epk.x, y: epk.y },
      wrapped_key: `${bytesToB64url(iv)}.${bytesToB64url(new Uint8Array(wrapped))}`,
    };
  }

  async function unwrapMessageKey(wrap, privateJwk) {
    const privateKey = await importPrivateKey(privateJwk);
    const epk = await importPublicKey(wrap.epk);
    const bits = await crypto.subtle.deriveBits({ name: "ECDH", public: epk }, privateKey, 256);
    const hkdfBase = await crypto.subtle.importKey("raw", bits, "HKDF", false, ["deriveKey"]);
    const aesKey = await crypto.subtle.deriveKey(
      { name: "HKDF", hash: "SHA-256", salt: new Uint8Array(32), info: te.encode("wachbuch-e2ee-v1") },
      hkdfBase,
      { name: "AES-GCM", length: 256 },
      false,
      ["decrypt"],
    );
    const [ivB64, dataB64] = String(wrap.wrapped_key || "").split(".");
    return crypto.subtle.decrypt({ name: "AES-GCM", iv: b64urlToBytes(ivB64) }, aesKey, b64urlToBytes(dataB64));
  }

  async function encryptForRecipients(plaintext, recipients) {
    const messageKeyRaw = crypto.getRandomValues(new Uint8Array(32));
    const messageKey = await crypto.subtle.importKey("raw", messageKeyRaw, { name: "AES-GCM" }, false, ["encrypt"]);
    const nonce = crypto.getRandomValues(new Uint8Array(12));
    const ciphertext = await crypto.subtle.encrypt({ name: "AES-GCM", iv: nonce }, messageKey, te.encode(plaintext));
    const key_wraps = {};
    for (const recipient of recipients) {
      if (!recipient.public_jwk) {
        continue;
      }
      key_wraps[String(recipient.user_id)] = await wrapKeyForRecipient(messageKeyRaw, recipient.public_jwk);
    }
    return {
      ciphertext: bytesToB64url(new Uint8Array(ciphertext)),
      nonce: bytesToB64url(nonce),
      key_wraps,
    };
  }

  async function decryptEnvelope(envelope, privateJwk) {
    if (!envelope.is_encrypted) {
      return envelope.legacy_body || "";
    }
    if (!envelope.wrap) {
      throw new Error(wbT("no_envelope", "Kein Schlüsselumschlag für dich – Nachricht nicht lesbar."));
    }
    const rawKey = await unwrapMessageKey(envelope.wrap, privateJwk);
    const messageKey = await crypto.subtle.importKey("raw", rawKey, { name: "AES-GCM" }, false, ["decrypt"]);
    const plain = await crypto.subtle.decrypt(
      { name: "AES-GCM", iv: b64urlToBytes(envelope.nonce) },
      messageKey,
      b64urlToBytes(envelope.ciphertext),
    );
    return td.decode(plain);
  }

  async function ensureUnlocked(statusEl) {
    let privateJwk = loadSessionPrivateJwk();
    if (privateJwk) {
      return privateJwk;
    }
    const passphrase = await window.requestCryptoUnlock();
    if (!passphrase) {
      throw new Error(wbT("unlock_cancelled", "Entsperren abgebrochen."));
    }
    const bundle = await ownBundle();
    setStatus(statusEl, wbT("keys_unlocking", "Schlüssel werden entsperrt …"));
    try {
      privateJwk = await unlockIdentity(bundle, passphrase);
    } finally {
      setStatus(statusEl, "");
    }
    return privateJwk;
  }

  // Für chat.js und crypto_setup.js. Der Schlüssel bleibt dort, wo er schon liegt.
  window.StaffetaCrypto = {
    csrfToken,
    decryptEnvelope,
    encryptForRecipients,
    ensureUnlocked,
    fetchBundle,
    forgetKey,
    generateIdentity,
    newKdf,
    openIdentity,
    ownBundle,
    passphraseIsShort: () => shortPassphrase,
    postJson,
    publicPart,
    rememberOwnKey,
    setStatus,
    storedKey: loadSessionPrivateJwk,
    storeKey,
    unlockIdentity,
    wrapPrivateJwk,
  };

  const mailRoot = doc.querySelector("[data-e2ee-mail]");
  if (mailRoot) {
    const status = mailRoot.querySelector("[data-crypto-status]");
    const colleagues = JSON.parse(mailRoot.querySelector("[data-members-json]").textContent || "[]");
    const compose = mailRoot.querySelector("[data-e2ee-mail-compose]");
    if (compose && window.StaffetaTrust) {
      const viewerId = Number(mailRoot.dataset.viewerId);
      const trust = window.StaffetaTrust.open(viewerId);
      const warnings = window.StaffetaTrust.warnings(mailRoot, trust, () => setStatus(status, ""));
      compose.addEventListener("submit", async (event) => {
        event.preventDefault();
        const subject = compose.querySelector("[data-secret='subject']").value.trim();
        const body = compose.querySelector("[data-secret='body']").value.trim();
        const selected = [...compose.querySelectorAll("[name='recipient_ids']:checked")].map((el) => Number(el.value));
        if (!selected.length || !body) {
          setStatus(status, wbT("recipient_and_text_required", "Empfänger und Text sind nötig."));
          return;
        }
        try {
          const privateJwk = await ensureUnlocked(status);
          // Der eigene Umschlag entsteht mit dem entsperrten Schlüssel, nicht mit dem vom Server gemeldeten.
          const own = { user_id: viewerId, public_jwk: publicPart(privateJwk), has_keys: true };
          const people = await Promise.all(
            colleagues.filter((item) => selected.includes(item.user_id)).map(window.StaffetaTrust.inspect),
          );
          if (people.length !== selected.length || people.some((person) => person.state !== "ok")) {
            throw new Error(wbT("mail_recipient_key", "Ein Empfänger hat keinen gültigen Schlüssel."));
          }
          if (warnings.show(trust.review("", people))) {
            throw new Error(wbT("chat_check_first", "Bitte zuerst die Warnung über dem Schreibfeld prüfen."));
          }
          const payload = await encryptForRecipients(JSON.stringify({ subject, body }), [...people, own]);
          payload.recipient_ids = selected;
          const result = await postJson(window.location.pathname, payload);
          window.location.href = result.redirect || window.location.pathname;
        } catch (error) {
          setStatus(status, error.message || wbT("send_failed", "Senden fehlgeschlagen."));
        }
      });
    }
  }

  const mailDetail = doc.querySelector("[data-e2ee-mail-detail]");
  if (mailDetail) {
    const status = mailDetail.querySelector("[data-crypto-status]");
    const envelope = JSON.parse(mailDetail.querySelector("[data-envelope-json]").textContent || "{}");
    (async () => {
      try {
        const privateJwk = await ensureUnlocked(status);
        const plain = await decryptEnvelope(envelope, privateJwk);
        const parsed = JSON.parse(plain);
        mailDetail.querySelector("[data-mail-subject]").textContent = parsed.subject || "(ohne Betreff)";
        mailDetail.querySelector("[data-mail-body]").textContent = parsed.body || "";
      } catch (error) {
        setStatus(status, error.message || wbT("mail_undecryptable", "Mail nicht entschlüsselbar."));
      }
    })();
  }

  const demoDeck = doc.querySelector("[data-demo-deck]");
  if (demoDeck) {
    const slides = [...demoDeck.querySelectorAll("[data-demo-slide]")];
    const prevBtn = demoDeck.querySelector("[data-demo-prev]");
    const nextBtn = demoDeck.querySelector("[data-demo-next]");
    const musicBtn = demoDeck.querySelector("[data-demo-music]");
    const countEl = demoDeck.querySelector("[data-demo-count]");
    const bar = demoDeck.querySelector("[data-demo-bar]");
    const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const autoplay = new URLSearchParams(window.location.search).get("autoplay") === "1" && !reduceMotion;
    const AUTO_MS = 6200;
    let index = 0;
    let timer = null;
    let audioCtx = null;
    let masterGain = null;
    let padOsc = null;
    let phraseTimer = null;
    let playing = false;

    function show(nextIndex) {
      index = (nextIndex + slides.length) % slides.length;
      slides.forEach((slide, slideIndex) => {
        const on = slideIndex === index;
        slide.classList.toggle("is-on", on);
        slide.setAttribute("aria-hidden", on ? "false" : "true");
        if (on) {
          slide.scrollTop = 0;
        }
      });
      demoDeck.setAttribute("data-demo-index", String(index));
      if (countEl) {
        countEl.textContent = `${index + 1} / ${slides.length}`;
      }
    }

    function armAuto() {
      window.clearInterval(timer);
      if (autoplay) {
        timer = window.setInterval(() => {
          show(index + 1);
        }, AUTO_MS);
      }
    }

    function startPhrase() {
      if (!audioCtx || !masterGain || !playing) {
        return;
      }
      const seq = [261.63, 329.63, 392, 440, 392, 329.63];
      seq.forEach((freq, idx) => {
        const osc = audioCtx.createOscillator();
        const gain = audioCtx.createGain();
        osc.type = "sine";
        osc.frequency.value = freq;
        gain.gain.value = 0;
        osc.connect(gain);
        gain.connect(masterGain);
        const t0 = audioCtx.currentTime + idx * 0.95;
        gain.gain.setValueAtTime(0, t0);
        gain.gain.linearRampToValueAtTime(0.18, t0 + 0.1);
        gain.gain.exponentialRampToValueAtTime(0.001, t0 + 1.4);
        osc.start(t0);
        osc.stop(t0 + 1.5);
      });
    }

    function startMusic() {
      const AudioContextCtor = window.AudioContext || window.webkitAudioContext;
      if (!AudioContextCtor || playing) {
        return;
      }
      audioCtx = audioCtx || new AudioContextCtor();
      masterGain = audioCtx.createGain();
      masterGain.gain.value = 0.07;
      masterGain.connect(audioCtx.destination);
      const notes = [196, 246.94, 293.66, 329.63, 392, 329.63, 293.66, 246.94];
      notes.forEach((freq, idx) => {
        const osc = audioCtx.createOscillator();
        const gain = audioCtx.createGain();
        osc.type = "sine";
        osc.frequency.value = freq;
        gain.gain.value = 0;
        osc.connect(gain);
        gain.connect(masterGain);
        const t0 = audioCtx.currentTime + idx * 0.85;
        gain.gain.setValueAtTime(0, t0);
        gain.gain.linearRampToValueAtTime(0.22, t0 + 0.12);
        gain.gain.exponentialRampToValueAtTime(0.001, t0 + 1.6);
        osc.start(t0);
        osc.stop(t0 + 1.7);
      });
      padOsc = audioCtx.createOscillator();
      const padGain = audioCtx.createGain();
      padOsc.type = "triangle";
      padOsc.frequency.value = 98;
      padGain.gain.value = 0.04;
      padOsc.connect(padGain);
      padGain.connect(masterGain);
      padOsc.start();
      playing = true;
      if (musicBtn) {
        musicBtn.setAttribute("aria-pressed", "true");
      }
      phraseTimer = window.setInterval(startPhrase, 6800);
    }

    function stopMusic() {
      playing = false;
      window.clearInterval(phraseTimer);
      phraseTimer = null;
      if (padOsc) {
        try {
          padOsc.stop();
        } catch (_error) {
          /* already stopped */
        }
        padOsc.disconnect();
        padOsc = null;
      }
      if (masterGain) {
        masterGain.disconnect();
        masterGain = null;
      }
      if (audioCtx) {
        audioCtx.close();
        audioCtx = null;
      }
      if (musicBtn) {
        musicBtn.setAttribute("aria-pressed", "false");
      }
    }

    demoDeck.classList.add("is-js");
    /* Seite wird zur Bühne: Kopf, Folie und Steuerleiste füllen den Bildschirm. */
    doc.body.classList.add("demo-deck-active");
    if (bar) {
      bar.hidden = false;
    }
    show(0);
    armAuto();

    if (prevBtn) {
      prevBtn.addEventListener("click", () => {
        show(index - 1);
        armAuto();
      });
    }
    if (nextBtn) {
      nextBtn.addEventListener("click", () => {
        show(index + 1);
        armAuto();
      });
    }
    if (musicBtn) {
      musicBtn.addEventListener("click", () => {
        if (playing) {
          stopMusic();
          return;
        }
        if (audioCtx && audioCtx.state === "suspended") {
          audioCtx.resume();
        }
        startMusic();
      });
    }
    doc.addEventListener("keydown", (event) => {
      const tag = event.target && event.target.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") {
        return;
      }
      if (event.key === "ArrowRight") {
        event.preventDefault();
        show(index + 1);
        armAuto();
      }
      if (event.key === "ArrowLeft") {
        event.preventDefault();
        show(index - 1);
        armAuto();
      }
    });
  }

  doc.addEventListener("click", (event) => {
    const btn = event.target.closest && event.target.closest(".copy-iban");
    if (!btn) {
      return;
    }
    const el = doc.getElementById(btn.dataset.target);
    if (!el) {
      return;
    }
    const text = el.textContent.trim().replace(/\s+/g, "");
    navigator.clipboard.writeText(text).then(() => {
      const old = btn.textContent;
      btn.textContent = wbT("copied", "Kopiert");
      btn.classList.add("copied");
      setTimeout(() => {
        btn.textContent = old;
        btn.classList.remove("copied");
      }, 2000);
    });
  });
})();

/* Sortierbare Listen (Einstellungen → Darstellung): Maus-Drag und Pfeiltasten. */
(() => {
  const lists = document.querySelectorAll("[data-sortable]");
  if (!lists.length) return;

  lists.forEach((list) => {
    const output = document.querySelector(
      `[data-sortable-output="${list.dataset.input}"]`
    );
    const sync = () => {
      if (!output) return;
      output.value = [...list.children]
        .map((item) => item.dataset.key)
        .filter(Boolean)
        .join(",");
    };

    list.addEventListener("click", (event) => {
      const button = event.target.closest("[data-move]");
      if (!button) return;
      const item = button.closest("li");
      if (!item) return;
      if (button.dataset.move === "up" && item.previousElementSibling) {
        list.insertBefore(item, item.previousElementSibling);
      } else if (button.dataset.move === "down" && item.nextElementSibling) {
        list.insertBefore(item.nextElementSibling, item);
      }
      sync();
    });

    let dragged = null;
    list.addEventListener("dragstart", (event) => {
      dragged = event.target.closest("li");
      if (dragged) dragged.classList.add("is-dragging");
    });
    list.addEventListener("dragend", () => {
      if (dragged) dragged.classList.remove("is-dragging");
      dragged = null;
      sync();
    });
    list.addEventListener("dragover", (event) => event.preventDefault());
    list.addEventListener("drop", (event) => {
      event.preventDefault();
      const target = event.target.closest("li");
      if (!target || !dragged || target === dragged) return;
      const rect = target.getBoundingClientRect();
      const after = event.clientY - rect.top > rect.height / 2;
      list.insertBefore(dragged, after ? target.nextSibling : target);
      sync();
    });

    sync();
  });
})();

/* Desinfektionsplan: Bei Auswahl einer bestätigten Stufe Werte automatisch vorbefüllen. */
(() => {
  const levelSelect = document.querySelector("#fleet-disinfection select[name='level']");
  if (!levelSelect) return;

  const form = levelSelect.closest("form");
  if (!form) return;

  const disinfectantSelect = form.querySelector("select[name='disinfectant']");
  const exposureInput = form.querySelector("input[name='exposure_minutes']");
  const lockTimerCheckbox = form.querySelector("input[name='lock_timer_applied']");

  levelSelect.addEventListener("change", () => {
    const selected = levelSelect.selectedOptions[0];
    if (!selected) return;

    if (selected.getAttribute("data-confirmed") === "1") {
      const dis = selected.getAttribute("data-disinfectant");
      if (dis && disinfectantSelect) {
        disinfectantSelect.value = dis;
      }
      const exp = selected.getAttribute("data-exposure-minutes");
      if (exp && exposureInput) {
        exposureInput.value = exp;
      }
      const rule = selected.getAttribute("data-release-rule");
      if (rule && lockTimerCheckbox) {
        lockTimerCheckbox.checked = (rule === "exposure" || rule === "timer");
      }
    }
  });
})();
