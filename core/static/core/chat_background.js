/*
 * Hintergrundbild im Chat (ADR-0005): mitgelieferte Bilder, Auswahl nur in diesem Browser.
 * Die Liste steht in core/chat_backgrounds.py.
 */
(() => {
  "use strict";

  const select = document.querySelector("[data-chat-background]");
  const log = document.querySelector("[data-chat-log]");
  if (!select || !log) {
    return;
  }
  const key = `staffeta-chat-background-${select.dataset.chatBackground}`;

  function show() {
    const { light, dark } = select.selectedOptions[0].dataset;
    log.classList.toggle("has-background", Boolean(light));
    log.style.setProperty("--chat-light", light ? `url("${light}")` : "none");
    log.style.setProperty("--chat-dark", dark ? `url("${dark}")` : "none");
  }

  try {
    select.value = localStorage.getItem(key) || "";
  } catch (_error) {
    /* ohne Speicher gilt „Ohne“ */
  }
  if (select.selectedIndex < 0) {
    select.value = ""; // Das Bild gibt es nicht mehr.
  }
  show();
  select.addEventListener("change", () => {
    show();
    try {
      localStorage.setItem(key, select.value);
    } catch (_error) {
      /* gilt dann nur bis zum Neuladen */
    }
  });
})();
