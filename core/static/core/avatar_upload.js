/*
 * Profilbild vor dem Hochladen verkleinern (Mein Konto).
 *
 * Ein Handyfoto hat oft 3 bis 12 MB; der Server nimmt höchstens 2 MB an. Das
 * Bild wird aufrecht gezeichnet und neu als JPEG geschrieben, dadurch verlassen
 * Aufnahmeort und Kameradaten das Gerät nicht. Der Server prüft unverändert
 * selbst; ohne JavaScript gilt nur dessen Grenze.
 */
(() => {
  "use strict";

  const MAX_EDGE = 768;
  const QUALITY = 0.88;

  const form = document.querySelector("[data-avatar-form]");
  const input = form && form.querySelector("[data-avatar-input]");
  const status = form && form.querySelector("[data-avatar-status]");
  const submit = form && form.querySelector("button[type=submit]");
  if (!input || !status || !submit || typeof DataTransfer !== "function") {
    return;
  }
  let run = 0;

  function show(text) {
    status.textContent = text || "";
    status.hidden = !text;
  }

  function decode(file) {
    // Ein <img> dreht nach EXIF in jedem Browser; createImageBitmap nicht überall.
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onerror = () => reject(new Error("read"));
      reader.onload = () => {
        const image = new Image();
        image.onload = () => resolve(image);
        image.onerror = () => reject(new Error("decode"));
        image.src = reader.result;
      };
      reader.readAsDataURL(file);
    });
  }

  async function shrink(file) {
    const image = await decode(file);
    const scale = Math.min(1, MAX_EDGE / Math.max(image.naturalWidth, image.naturalHeight));
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(image.naturalWidth * scale));
    canvas.height = Math.max(1, Math.round(image.naturalHeight * scale));
    const context = canvas.getContext("2d");
    context.fillStyle = "#fff";
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.drawImage(image, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise((resolve) => {
      canvas.toBlob(resolve, "image/jpeg", QUALITY);
    });
    if (!blob) {
      throw new Error("encode");
    }
    return new File([blob], "profilbild.jpg", { type: "image/jpeg" });
  }

  input.addEventListener("change", async () => {
    run += 1;
    const current = run;
    const file = input.files[0];
    submit.disabled = false;
    if (!file) {
      show("");
      return;
    }
    submit.disabled = true;
    show(form.dataset.textWorking);
    try {
      const small = await shrink(file);
      if (current !== run) {
        return;
      }
      const transfer = new DataTransfer();
      transfer.items.add(small);
      input.files = transfer.files;
      show(form.dataset.textReady);
    } catch (_error) {
      if (current !== run) {
        return;
      }
      input.value = "";
      show(form.dataset.textFailed);
    }
    submit.disabled = false;
  });
})();
