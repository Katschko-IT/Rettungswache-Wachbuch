import { argon2id } from "@noble/hashes/argon2.js";

// Eine Anfrage je Worker; danach beendet ihn die Seite, und der Speicher ist frei.
// Die Werte stehen hier fest: Kein Server kann ein Gerät mit anderen lahmlegen (ADR-0006).
// Nachrichten der eigenen Seite haben hier eine leere Herkunft (HTML-Standard, Worker).
self.onmessage = ({ data, origin }) => {
  if (origin !== "") {
    return;
  }
  self.postMessage(argon2id(data.passphrase, data.salt, { version: 0x13, m: 65536, t: 3, p: 4, dkLen: 32 }));
};
