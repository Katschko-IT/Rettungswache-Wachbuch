/*
 * Bilder und kurze Videos im Ende-zu-Ende-verschlüsselten Chat (ADR-0003).
 *
 * Senden: verkleinern bzw. prüfen, Metadaten entfernen, verschlüsseln, hochladen.
 * Empfangen: Klartext streng prüfen, laden, entschlüsseln, erst dann anzeigen.
 * Kein innerHTML; Medien erscheinen nur über kurzlebige blob:-Adressen.
 * Die Datei steht vor app.js und hängt sich an window.StaffetaChatMedia.
 */
(() => {
  "use strict";

  const AAD_TEXT = "staffeta-chat-media-v1";
  const TAG_BYTES = 16;
  const MAX_IMAGE_EDGE = 1280;
  const IMAGE_TARGET_BYTES = 400 * 1000;
  const MAX_IMAGE_BYTES = 1024 * 1024;
  const MAX_VIDEO_BYTES = 8 * 1024 * 1024;
  const MAX_VIDEO_MS = 30000;
  // Beim Empfang wie in der App: mehr Kante erlaubt als gesendet wird und kleiner
  // Spielraum bei der Dauer, weil Ton und Bild selten auf die Millisekunde enden.
  const MAX_SHOWN_EDGE = 4096;
  const MAX_SHOWN_VIDEO_MS = MAX_VIDEO_MS + 1000;
  const MAX_SOURCE_BYTES = 40 * 1024 * 1024;
  const JPEG_QUALITIES = [0.82, 0.72, 0.62, 0.5];
  const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
  const SHA256_RE = /^[0-9a-f]{64}$/;
  const KINDS = {
    image: { mime: "image/jpeg", maxBytes: MAX_IMAGE_BYTES },
    video: { mime: "video/mp4", maxBytes: MAX_VIDEO_BYTES },
  };

  // --- Bytes ----------------------------------------------------------------

  function bytesToB64url(bytes) {
    let binary = "";
    bytes.forEach((value) => {
      binary += String.fromCharCode(value);
    });
    return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
  }

  /** Liefert genau ``length`` Bytes oder null; nur kanonisches base64url. */
  function b64urlExact(value, length) {
    if (typeof value !== "string" || !/^[A-Za-z0-9_-]+$/.test(value) || value.length > 64) {
      return null;
    }
    let raw;
    try {
      raw = atob(value.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - (value.length % 4)) % 4));
    } catch (_error) {
      return null;
    }
    const bytes = Uint8Array.from(raw, (char) => char.charCodeAt(0));
    return bytes.length === length && bytesToB64url(bytes) === value ? bytes : null;
  }

  async function sha256Hex(bytes) {
    const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
    return Array.from(digest, (value) => value.toString(16).padStart(2, "0")).join("");
  }

  function looksLikeKind(bytes, kind) {
    if (kind === "image") {
      return bytes.length > 3 && bytes[0] === 0xff && bytes[1] === 0xd8 && bytes[2] === 0xff;
    }
    return bytes.length > 12 && fourcc(bytes, 4) === "ftyp";
  }

  /** Pixelmaße aus dem JPEG-Kopf, ohne das Bild zu dekodieren. */
  function jpegSize(bytes) {
    let pos = 2;
    while (pos + 9 < bytes.length) {
      if (bytes[pos] !== 0xff) {
        return null;
      }
      const marker = bytes[pos + 1];
      if (marker === 0xff) {
        pos += 1;
        continue;
      }
      const length = (bytes[pos + 2] << 8) | bytes[pos + 3];
      if (length < 2 || marker === 0xda || marker === 0xd9) {
        return null;
      }
      if (marker >= 0xc0 && marker <= 0xcf && marker !== 0xc4 && marker !== 0xc8 && marker !== 0xcc) {
        return {
          height: (bytes[pos + 5] << 8) | bytes[pos + 6],
          width: (bytes[pos + 7] << 8) | bytes[pos + 8],
        };
      }
      pos += 2 + length;
    }
    return null;
  }

  // --- MP4: prüfen und Metadaten entfernen ----------------------------------

  function fourcc(bytes, pos) {
    return String.fromCharCode(bytes[pos], bytes[pos + 1], bytes[pos + 2], bytes[pos + 3]);
  }

  function listBoxes(bytes, view, start, end) {
    const boxes = [];
    let pos = start;
    while (pos < end) {
      if (end - pos < 8) {
        throw new Error("mp4");
      }
      let header = 8;
      let size = view.getUint32(pos);
      if (size === 1) {
        if (end - pos < 16) {
          throw new Error("mp4");
        }
        header = 16;
        size = Number(view.getBigUint64(pos + 8));
      } else if (size === 0) {
        size = end - pos;
      }
      if (size < header || size > end - pos) {
        throw new Error("mp4");
      }
      boxes.push({ type: fourcc(bytes, pos + 4), pos, body: pos + header, end: pos + size });
      pos += size;
    }
    return boxes;
  }

  function onlyBox(boxes, type) {
    const found = boxes.filter((box) => box.type === type);
    if (found.length !== 1) {
      throw new Error("mp4");
    }
    return found[0];
  }

  /**
   * Prüft ein MP4 (H.264, höchstens AAC-Ton, höchstens 30 s) und liefert eine
   * Kopie ohne Metadaten samt Maßen. Boxen außerhalb der Erlaubnisliste, etwa
   * ``udta`` und ``meta`` mit dem Aufnahmeort, werden an Ort und Stelle zu
   * leeren ``free``-Boxen: So bleiben alle Verweise auf die Bilddaten gültig.
   */
  function cleanMp4(source) {
    const bytes = new Uint8Array(source).slice();
    const view = new DataView(bytes.buffer);

    function need(box, length) {
      if (box.end - box.body < length) {
        throw new Error("mp4");
      }
    }
    function children(box, allowed) {
      const kept = [];
      for (const child of listBoxes(bytes, view, box.body, box.end)) {
        if (allowed.includes(child.type)) {
          kept.push(child);
        } else {
          bytes.set([0x66, 0x72, 0x65, 0x65], child.pos + 4);
          bytes.fill(0, child.body, child.end);
        }
      }
      return kept;
    }
    /** Löscht Aufnahme- und Änderungszeit; liefert die Position danach. */
    function clearDates(box) {
      need(box, 24);
      const wide = bytes[box.body] === 1;
      const after = box.body + 4 + (wide ? 16 : 8);
      bytes.fill(0, box.body + 4, after);
      return { wide, after };
    }
    function durationMs(box) {
      const { wide, after } = clearDates(box);
      need(box, wide ? 32 : 20);
      const scale = view.getUint32(after);
      const raw = wide ? Number(view.getBigUint64(after + 4)) : view.getUint32(after + 4);
      return scale > 0 ? { ms: (raw / scale) * 1000, scale } : { ms: 0, scale: 0 };
    }

    const root = { body: 0, end: bytes.length };
    const top = listBoxes(bytes, view, 0, bytes.length);
    if (!top.length || top[0].type !== "ftyp" || top[0].end - top[0].body < 8 || fourcc(bytes, top[0].body) === "qt  ") {
      throw new Error("mp4");
    }
    const topKept = children(root, ["ftyp", "styp", "moov", "mdat", "moof", "sidx", "mfra"]);
    const moov = onlyBox(topKept, "moov");
    onlyBox(topKept, "ftyp");
    for (const moof of topKept.filter((box) => box.type === "moof")) {
      for (const traf of children(moof, ["mfhd", "traf"]).filter((box) => box.type === "traf")) {
        children(traf, ["tfhd", "tfdt", "trun", "sdtp", "sbgp", "sgpd", "subs"]);
      }
    }

    const moovKept = children(moov, ["mvhd", "trak", "mvex"]);
    const movie = durationMs(onlyBox(moovKept, "mvhd"));
    let duration = movie.ms;
    for (const mvex of moovKept.filter((box) => box.type === "mvex")) {
      for (const mehd of children(mvex, ["mehd", "trex"]).filter((box) => box.type === "mehd")) {
        need(mehd, bytes[mehd.body] === 1 ? 12 : 8);
        const raw = bytes[mehd.body] === 1 ? Number(view.getBigUint64(mehd.body + 4)) : view.getUint32(mehd.body + 4);
        duration = Math.max(duration, movie.scale ? (raw / movie.scale) * 1000 : 0);
      }
    }

    let picture = null;
    let sounds = 0;
    for (const trak of moovKept.filter((box) => box.type === "trak")) {
      const trakKept = children(trak, ["tkhd", "edts", "mdia", "tref"]);
      const tkhd = onlyBox(trakKept, "tkhd");
      const { wide } = clearDates(tkhd);
      const mdiaKept = children(onlyBox(trakKept, "mdia"), ["mdhd", "hdlr", "minf", "elng"]);
      duration = Math.max(duration, durationMs(onlyBox(mdiaKept, "mdhd")).ms);
      const hdlr = onlyBox(mdiaKept, "hdlr");
      need(hdlr, 24);
      const handler = fourcc(bytes, hdlr.body + 8);
      bytes.fill(0, hdlr.body + 24, hdlr.end);
      const minfKept = children(onlyBox(mdiaKept, "minf"), ["vmhd", "smhd", "dinf", "stbl"]);
      const stblKept = children(onlyBox(minfKept, "stbl"), [
        "stsd", "stts", "ctts", "cslg", "stss", "stsc", "stsz", "stz2", "stco", "co64", "sdtp", "sbgp", "sgpd",
      ]);
      const stsd = onlyBox(stblKept, "stsd");
      need(stsd, 8);
      const codecs = listBoxes(bytes, view, stsd.body + 8, stsd.end).map((box) => box.type);
      if (handler === "vide" && !picture && codecs.length && codecs.every((type) => type === "avc1" || type === "avc3")) {
        const matrix = tkhd.body + (wide ? 52 : 40);
        need(tkhd, wide ? 96 : 84);
        const size = [view.getUint32(matrix + 36) >>> 16, view.getUint32(matrix + 40) >>> 16];
        // a = 0 in der Drehmatrix: hochkant aufgenommen, Breite und Höhe tauschen.
        picture = view.getInt32(matrix) === 0 ? size.reverse() : size;
      } else if (handler === "soun" && !sounds && codecs.length && codecs.every((type) => type === "mp4a")) {
        sounds += 1;
      } else {
        // Andere Codecs und Datenspuren (Handys legen dort Standorte ab).
        throw new Error("mp4");
      }
    }
    if (!picture || !picture.every((edge) => edge >= 1 && edge <= MAX_SHOWN_EDGE)) {
      throw new Error("mp4");
    }
    if (!Number.isFinite(duration) || duration <= 0) {
      throw new Error("mp4");
    }
    return { bytes, width: picture[0], height: picture[1], durationMs: Math.round(duration) };
  }

  // --- Klartext einer Nachricht ---------------------------------------------

  function wholeNumber(value, min, max) {
    return Number.isInteger(value) && value >= min && value <= max;
  }

  function validMedia(item) {
    if (!item || typeof item !== "object" || Array.isArray(item) || !Object.hasOwn(KINDS, item.kind)) {
      return null;
    }
    const rule = KINDS[item.kind];
    const key = b64urlExact(item.key, 32);
    const nonce = b64urlExact(item.nonce, 12);
    const durationOk =
      item.kind === "image"
        ? item.duration_ms === null || item.duration_ms === undefined
        : wholeNumber(item.duration_ms, 1, MAX_SHOWN_VIDEO_MS);
    if (
      typeof item.id !== "string" || !UUID_RE.test(item.id) ||
      item.mime !== rule.mime ||
      !wholeNumber(item.size, 1, rule.maxBytes) ||
      !wholeNumber(item.width, 1, MAX_SHOWN_EDGE) ||
      !wholeNumber(item.height, 1, MAX_SHOWN_EDGE) ||
      !durationOk || !key || !nonce ||
      typeof item.sha256 !== "string" || !SHA256_RE.test(item.sha256)
    ) {
      return null;
    }
    return {
      id: item.id, kind: item.kind, mime: rule.mime, size: item.size, width: item.width, height: item.height,
      durationMs: item.kind === "video" ? item.duration_ms : null, key, nonce, sha256: item.sha256,
    };
  }

  /**
   * Zerlegt den entschlüsselten Klartext. Alles, was nicht genau die Form aus
   * ADR-0003 hat, bleibt gewöhnlicher Text. ``media`` ist null, wenn die Form
   * stimmt, die Angaben zur Datei aber nicht: dann wird sie nicht angezeigt.
   */
  function parsePlaintext(plain) {
    const asText = { text: String(plain), hasMedia: false, media: null };
    if (typeof plain !== "string" || plain[0] !== "{") {
      return asText;
    }
    let data;
    try {
      data = JSON.parse(plain);
    } catch (_error) {
      return asText;
    }
    if (
      data === null || typeof data !== "object" || data.staffeta !== 1 || typeof data.text !== "string" ||
      !Array.isArray(data.media) || data.media.length !== 1
    ) {
      return asText;
    }
    return { text: data.text, hasMedia: true, media: validMedia(data.media[0]) };
  }

  // --- Verschlüsselung --------------------------------------------------------

  async function encryptBytes(bytes) {
    const key = crypto.getRandomValues(new Uint8Array(32));
    const nonce = crypto.getRandomValues(new Uint8Array(12));
    const aes = await crypto.subtle.importKey("raw", key, { name: "AES-GCM" }, false, ["encrypt"]);
    const additionalData = new TextEncoder().encode(AAD_TEXT);
    const cipher = await crypto.subtle.encrypt({ name: "AES-GCM", iv: nonce, additionalData }, aes, bytes);
    return {
      cipher: new Uint8Array(cipher),
      key: bytesToB64url(key),
      nonce: bytesToB64url(nonce),
      sha256: await sha256Hex(bytes),
    };
  }

  /** Entschlüsselt und prüft; wirft bei jeder Abweichung. */
  async function decryptBytes(cipher, media) {
    if (cipher.length !== media.size + TAG_BYTES) {
      throw new Error("size");
    }
    const aes = await crypto.subtle.importKey("raw", media.key, { name: "AES-GCM" }, false, ["decrypt"]);
    const additionalData = new TextEncoder().encode(AAD_TEXT);
    const bytes = new Uint8Array(
      await crypto.subtle.decrypt({ name: "AES-GCM", iv: media.nonce, additionalData }, aes, cipher),
    );
    if ((await sha256Hex(bytes)) !== media.sha256 || !looksLikeKind(bytes, media.kind)) {
      throw new Error("content");
    }
    if (media.kind === "image") {
      const size = jpegSize(bytes);
      if (!size || size.width !== media.width || size.height !== media.height) {
        throw new Error("content");
      }
    }
    return bytes;
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { b64urlExact, cleanMp4, decryptBytes, encryptBytes, jpegSize, parsePlaintext };
  }
  if (typeof document === "undefined") {
    return;
  }

  // --- Datei vorbereiten -------------------------------------------------------

  function toJpeg(canvas, quality) {
    return new Promise((resolve) => {
      canvas.toBlob(resolve, "image/jpeg", quality);
    });
  }

  async function prepareImage(file) {
    let bitmap;
    try {
      bitmap = await createImageBitmap(file, { imageOrientation: "from-image" });
    } catch (_error) {
      throw new Error(wbT("media_image_unreadable", "Dieses Bild kann dein Browser nicht lesen. Bitte wähle ein JPEG oder PNG."));
    }
    try {
      let edge = Math.min(MAX_IMAGE_EDGE, Math.max(bitmap.width, bitmap.height));
      let blob = null;
      let canvas = null;
      // Neu zeichnen entfernt alle Metadaten, auch den Aufnahmeort.
      for (let round = 0; round < 4; round += 1) {
        const scale = edge / Math.max(bitmap.width, bitmap.height);
        canvas = document.createElement("canvas");
        canvas.width = Math.max(1, Math.round(bitmap.width * scale));
        canvas.height = Math.max(1, Math.round(bitmap.height * scale));
        const context = canvas.getContext("2d");
        context.fillStyle = "#ffffff";
        context.fillRect(0, 0, canvas.width, canvas.height);
        context.imageSmoothingQuality = "high";
        context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
        for (const quality of JPEG_QUALITIES) {
          blob = await toJpeg(canvas, quality);
          if (blob && blob.size <= IMAGE_TARGET_BYTES) {
            break;
          }
        }
        if (blob && blob.size <= MAX_IMAGE_BYTES) {
          break;
        }
        edge = Math.round(edge * 0.7);
      }
      const bytes = blob ? new Uint8Array(await blob.arrayBuffer()) : new Uint8Array();
      if (!bytes.length || bytes.length > MAX_IMAGE_BYTES || !looksLikeKind(bytes, "image")) {
        throw new Error(wbT("media_image_failed", "Das Bild konnte nicht verkleinert werden."));
      }
      return { kind: "image", bytes, width: canvas.width, height: canvas.height, durationMs: null };
    } finally {
      bitmap.close();
    }
  }

  async function prepareVideo(file) {
    const useApp = wbT(
      "media_video_use_app",
      "Der Browser kann Videos nicht verkleinern. Er sendet nur MP4 (H.264) bis 30 Sekunden und 8 MB. Die Staffeta-App verkleinert Videos für dich.",
    );
    if (file.size > MAX_VIDEO_BYTES) {
      throw new Error(useApp);
    }
    let clean;
    try {
      clean = cleanMp4(await file.arrayBuffer());
    } catch (_error) {
      throw new Error(useApp);
    }
    if (clean.durationMs > MAX_VIDEO_MS) {
      throw new Error(useApp);
    }
    return { kind: "video", ...clean };
  }

  async function prepareFile(file) {
    if (file.type.startsWith("video/") || /\.(mp4|m4v|mov|webm)$/i.test(file.name)) {
      return prepareVideo(file);
    }
    if (file.size > MAX_SOURCE_BYTES) {
      throw new Error(wbT("media_source_too_large", "Die Datei ist zu groß. Bitte wähle ein Bild bis 40 MB."));
    }
    return prepareImage(file);
  }

  // --- Übertragung ---------------------------------------------------------------

  async function upload(baseUrl, scope, cipher) {
    const meta = document.querySelector('meta[name="csrf-token"]');
    const response = await fetch(`${baseUrl}?scope=${encodeURIComponent(scope)}`, {
      method: "POST",
      headers: {
        "Content-Type": "application/octet-stream",
        "X-CSRFToken": meta ? meta.getAttribute("content") : "",
      },
      credentials: "same-origin",
      body: cipher,
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok || data.ok !== true || typeof data.id !== "string" || !UUID_RE.test(data.id)) {
      throw new Error(
        typeof data.error === "string" && data.error
          ? data.error
          : wbT("media_upload_failed", "Die Datei konnte nicht hochgeladen werden."),
      );
    }
    return data.id;
  }

  async function download(baseUrl, media) {
    const response = await fetch(`${baseUrl}${media.id}/`, { credentials: "same-origin", cache: "no-store" });
    if (response.status === 410) {
      return { expired: true };
    }
    const length = Number(response.headers.get("Content-Length") || 0);
    if (!response.ok || length > media.size + TAG_BYTES) {
      throw new Error("download");
    }
    return { bytes: await decryptBytes(new Uint8Array(await response.arrayBuffer()), media) };
  }

  // --- Anzeige -------------------------------------------------------------------

  const liveUrls = new Set();
  const urlElements = new Map(); // blob:-Adresse -> Element, das sie anzeigt

  function blobUrl(bytes, mime) {
    const url = URL.createObjectURL(new Blob([bytes], { type: mime }));
    liveUrls.add(url);
    return url;
  }

  function release(url) {
    if (liveUrls.delete(url)) {
      URL.revokeObjectURL(url);
    }
    urlElements.delete(url);
  }

  window.addEventListener("pagehide", (event) => {
    if (!event.persisted) {
      [...liveUrls].forEach(release);
    }
  });

  const observer =
    "IntersectionObserver" in window
      ? new IntersectionObserver((entries) => {
          for (const entry of entries) {
            if (entry.isIntersecting) {
              observer.unobserve(entry.target);
              entry.target.dispatchEvent(new Event("staffeta:visible"));
            }
          }
        }, { rootMargin: "300px" })
      : null;

  // Entfernt der Verlauf eine Nachricht, gibt er ihre blob:-Adresse frei. Ein
  // Video, das noch im Dokument läuft, behält seine.
  const removals =
    "MutationObserver" in window
      ? new MutationObserver(() => {
          for (const [url, element] of urlElements) {
            if (!element.isConnected) {
              release(url);
            }
          }
        })
      : null;
  if (removals) {
    removals.observe(document.documentElement, { childList: true, subtree: true });
  }

  function sizeLabel(bytes) {
    const locale = document.documentElement.lang || "de";
    return bytes < 1000 * 1000
      ? `${Math.max(1, Math.round(bytes / 1000)).toLocaleString(locale)} KB`
      : `${(bytes / 1e6).toLocaleString(locale, { maximumFractionDigits: 1 })} MB`;
  }

  function videoLabel(durationMs, size) {
    return `${Math.max(1, Math.round(durationMs / 1000))} s, ${sizeLabel(size)}`;
  }

  /** Zeigt eine Nachricht an: Text immer nur als Text, Datei erst nach allen Prüfungen. */
  function renderMessage(bodyEl, plain, baseUrl) {
    const message = parsePlaintext(plain);
    bodyEl.textContent = message.text;
    if (!message.hasMedia) {
      return;
    }
    bodyEl.hidden = !message.text;
    const box = document.createElement("div");
    box.className = "chat-media";
    const note = document.createElement("p");
    note.className = "chat-media-note";
    box.append(note);
    bodyEl.after(box);

    const media = message.media;
    if (!media) {
      note.textContent = wbT("media_invalid", "Diese Datei wird nicht angezeigt, weil ihre Angaben nicht stimmen.");
      return;
    }
    if (!baseUrl) {
      note.textContent = wbT("media_disabled", "Bilder und Videos sind in dieser Wache ausgeschaltet.");
      return;
    }
    const button = document.createElement("button");
    button.type = "button";
    button.className = "button secondary";
    const isImage = media.kind === "image";
    const loadText = isImage ? wbT("media_image_load", "Bild laden") : wbT("media_video_load", "Video laden");
    button.textContent = isImage ? loadText : `${loadText} (${videoLabel(media.durationMs, media.size)})`;
    button.hidden = isImage && observer !== null;
    box.append(button);

    function show(bytes, focus) {
      if (!box.isConnected) {
        return; // Inzwischen gesperrt oder ausgeblendet.
      }
      const url = blobUrl(bytes, media.mime);
      const element = document.createElement(isImage ? "img" : "video");
      element.width = media.width;
      element.height = media.height;
      if (isImage) {
        element.alt = message.text || wbT("media_image_alt", "Bild ohne Beschreibung");
        element.addEventListener("load", () => release(url), { once: true });
      } else {
        element.controls = true;
        element.playsInline = true;
        element.preload = "metadata";
        element.setAttribute("aria-label", message.text || wbT("media_video_label", "Video ohne Beschreibung"));
      }
      element.addEventListener("error", () => {
        release(url);
        element.remove();
        note.textContent = wbT("media_not_playable", "Dein Browser kann diese Datei nicht anzeigen.");
      }, { once: true });
      element.src = url;
      box.append(element);
      urlElements.set(url, element);
      if (focus) {
        element.focus();
      }
    }

    let loading = false;
    async function load(focus) {
      if (loading) {
        return;
      }
      loading = true;
      button.disabled = true;
      if (focus) {
        // Nur nach eigenem Tippen vorlesen, nicht bei jedem Bild im Verlauf.
        note.setAttribute("role", "status");
      }
      note.textContent = wbT("media_loading", "Datei wird geladen …");
      try {
        const result = await download(baseUrl, media);
        button.remove();
        note.textContent = result.expired ? wbT("media_expired", "Datei abgelaufen") : "";
        if (!result.expired) {
          show(result.bytes, focus && !isImage);
        }
      } catch (_error) {
        loading = false;
        button.disabled = false;
        button.hidden = false;
        button.textContent = wbT("media_retry", "Erneut versuchen");
        note.textContent = wbT("media_load_failed", "Die Datei konnte nicht geladen oder geprüft werden.");
      }
    }

    button.addEventListener("click", () => load(true));
    if (isImage && observer) {
      box.addEventListener("staffeta:visible", () => load(false), { once: true });
      observer.observe(box);
    }
  }

  /** Für Zitate, Kopieren und Chatliste: der Text und eine Kurzform, die auch Dateien nennt. */
  function describe(plain) {
    const message = parsePlaintext(plain);
    const kind = message.media && message.media.kind === "video" ? wbT("media_video", "Video") : wbT("media_image", "Bild");
    return {
      text: message.text,
      summary: message.hasMedia ? `${kind}${message.text ? `: ${message.text}` : ""}` : message.text,
    };
  }

  // --- Auswahl im Schreibfeld -------------------------------------------------------

  function noticeSeen(key) {
    try {
      return localStorage.getItem(key) === "1";
    } catch (_error) {
      return false;
    }
  }

  /**
   * Bindet Auswahl, Hinweis und Vorschau. ``pending()`` sagt, ob eine Datei
   * gewählt ist. ``take()`` nimmt sie aus dem Schreibfeld; ihr ``send(text, say)``
   * lädt sie hoch und liefert Klartext und media_ids.
   */
  function bindCompose(compose, options) {
    const root = compose.querySelector("[data-media-compose]");
    if (!root || !options.baseUrl) {
      return null;
    }
    const input = root.querySelector("[data-media-input]");
    const pick = root.querySelector("[data-media-pick]");
    const selected = root.querySelector("[data-media-selected]");
    const preview = root.querySelector("[data-media-preview]");
    const label = root.querySelector("[data-media-label]");
    const remove = root.querySelector("[data-media-remove]");
    const status = root.querySelector("[data-media-status]");
    const notice = document.querySelector("[data-media-notice]");
    const textarea = compose.querySelector("[data-secret='body']");
    const noticeKey = `staffeta-chat-media-notice-${options.viewerId}`;
    let prepared = null;
    let picked = null; // die Datei hinter ``prepared``
    let previewUrl = "";
    let turn = 0;

    function clear() {
      turn += 1;
      prepared = null;
      picked = null;
      input.value = "";
      selected.hidden = true;
      preview.hidden = true;
      preview.removeAttribute("src");
      release(previewUrl);
      previewUrl = "";
      label.textContent = "";
      status.textContent = "";
      textarea.required = true;
    }

    function openPicker() {
      input.click();
    }

    pick.addEventListener("click", () => {
      if (noticeSeen(noticeKey) || !notice || typeof notice.showModal !== "function") {
        openPicker();
        return;
      }
      notice.showModal();
    });
    if (notice) {
      notice.querySelector("[data-media-notice-cancel]").addEventListener("click", () => {
        notice.close();
        pick.focus();
      });
      notice.querySelector("[data-media-notice-accept]").addEventListener("click", () => {
        try {
          localStorage.setItem(noticeKey, "1");
        } catch (_error) {
          // Ohne Speicher erscheint der Hinweis beim nächsten Mal wieder.
        }
        notice.close();
        pick.focus();
        openPicker();
      });
    }
    remove.addEventListener("click", () => {
      clear();
      pick.focus();
    });
    input.addEventListener("change", () => {
      const file = input.files && input.files[0];
      if (!file) {
        return;
      }
      clear();
      const mine = turn;
      status.textContent = wbT("media_preparing", "Datei wird vorbereitet …");
      textarea.required = false;
      picked = file;
      prepared = prepareFile(file);
      prepared.then(
        (result) => {
          if (mine !== turn) {
            return;
          }
          status.textContent = "";
          if (result.kind === "image") {
            previewUrl = blobUrl(result.bytes, "image/jpeg");
            preview.src = previewUrl;
            preview.hidden = false;
            label.textContent = `${wbT("media_image", "Bild")} (${sizeLabel(result.bytes.length)})`;
          } else {
            label.textContent = `${wbT("media_video", "Video")} (${videoLabel(result.durationMs, result.bytes.length)})`;
          }
          selected.hidden = false;
        },
        (error) => {
          if (mine === turn) {
            clear();
            status.textContent = error.message;
          }
        },
      );
    });
    clear();

    return {
      pending: () => prepared !== null,
      reset: clear,
      take() {
        const waiting = prepared;
        const pickedFile = picked;
        const name = label.textContent;
        clear();
        return {
          label: name,
          async send(text, say) {
            // Schlug die Vorbereitung fehl, versucht das Senden es mit der
            // gewählten Datei noch einmal, statt den abgelegten Fehler zu wiederholen.
            const file = await waiting.catch(() => prepareFile(pickedFile));
            const secret = await encryptBytes(file.bytes);
            say(wbT("media_uploading", "Datei wird hochgeladen …"));
            const id = await upload(options.baseUrl, options.scope, secret.cipher);
            const media = {
              id,
              kind: file.kind,
              mime: KINDS[file.kind].mime,
              size: file.bytes.length,
              width: file.width,
              height: file.height,
              duration_ms: file.durationMs,
              key: secret.key,
              nonce: secret.nonce,
              sha256: secret.sha256,
            };
            return { plaintext: JSON.stringify({ staffeta: 1, text, media: [media] }), mediaIds: [id] };
          },
        };
      },
    };
  }

  /** Alle entschlüsselten Dateien freigeben (Sperren, Seite verlassen). */
  function releaseAll() {
    [...liveUrls].forEach(release);
    if (observer) {
      observer.disconnect();
    }
  }

  window.StaffetaChatMedia = { bindCompose, describe, renderMessage, releaseAll };
})();
