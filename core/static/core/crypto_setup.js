/*
 * Seite „Chat-Schlüssel“: einrichten, entsperren, Passphrase ändern, ersetzen.
 *
 * Passphrase und privater Schlüssel verlassen den Browser nie. Der Server
 * bekommt den öffentlichen Schlüssel und den umschlossenen privaten.
 */
document.addEventListener("DOMContentLoaded", () => {
  "use strict";

  const page = document.querySelector("[data-crypto-page]");
  const kit = window.StaffetaCrypto;
  if (!page || !kit) {
    return;
  }

  const rules = window.StaffetaPassphrase;
  const viewerId = Number(page.dataset.viewerId);
  const trust = window.StaffetaTrust.open(viewerId);
  const names = JSON.parse(document.getElementById("crypto-own-names").textContent);
  const status = page.querySelector("[data-crypto-status]");
  const say = (text) => {
    kit.setStatus(status, text);
    if (text) {
      status.scrollIntoView({ block: "center" });
    }
  };

  function problemText(passphrase) {
    return {
      short: wbT("passphrase_too_short", "Die Passphrase braucht mindestens 14 Zeichen."),
      name: wbT("passphrase_has_name", "Bitte nicht deinen Namen oder Benutzernamen verwenden."),
      common: wbT("passphrase_common", "Diese Passphrase ist zu leicht zu erraten. Nimm mehrere Wörter ohne Zusammenhang oder einen Vorschlag."),
    }[rules.problem(passphrase, names)] || "";
  }

  /** Geprüfte neue Passphrase oder eine Fehlermeldung. */
  function newPassphrase(form) {
    const value = form.querySelector("[data-secret='new']").value;
    const problem = problemText(value);
    if (problem) {
      throw new Error(problem);
    }
    if (value !== form.querySelector("[data-secret='repeat']").value) {
      throw new Error(wbT("passphrases_mismatch", "Passphrasen stimmen nicht überein."));
    }
    return value;
  }

  function bind(selector, run) {
    const form = page.querySelector(selector);
    if (!form) {
      return;
    }
    const submit = form.querySelector("[type='submit']");
    const suggest = form.querySelector("[data-passphrase-suggest]");
    if (suggest) {
      suggest.addEventListener("click", () => {
        const text = rules.suggest(names);
        form.querySelector("[data-secret='new']").value = text;
        form.querySelector("[data-secret='repeat']").value = text;
        form.querySelector("[data-passphrase-text]").textContent = text;
        form.querySelector("[data-passphrase-shown]").hidden = false;
      });
    }
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (submit.disabled) {
        return;
      }
      submit.disabled = true;
      try {
        await run(form);
      } catch (error) {
        say(error.message || wbT("key_setup_failed", "Schlüsselsetup fehlgeschlagen."));
      } finally {
        submit.disabled = false;
      }
    });
  }

  const envelope = (wrapped) => ({
    wrapped_private_jwk: wrapped.wrapped_private_jwk,
    kdf: wrapped.kdf,
    kdf_salt: wrapped.kdf_salt,
    kdf_iterations: wrapped.kdf_iterations,
  });

  bind("[data-crypto-setup]", async (form) => {
    const passphrase = newPassphrase(form);
    say(wbT("keys_generating", "Schlüssel werden erzeugt …"));
    const identity = await kit.generateIdentity(passphrase, kit.newKdf(await kit.fetchBundle()));
    await kit.postJson("/konto/crypto/", {
      public_jwk: identity.public_jwk,
      ...envelope(identity),
      replace: form.dataset.replace === "1",
    });
    kit.storeKey(identity.private_jwk);
    await kit.rememberOwnKey(viewerId, identity.private_jwk);
    window.location.assign("/konto/crypto/");
  });

  bind("[data-crypto-unlock]", async (form) => {
    const field = form.querySelector("[data-secret='current']");
    say(wbT("keys_unlocking", "Schlüssel werden entsperrt …"));
    await kit.unlockIdentity(await kit.ownBundle(), field.value);
    field.value = "";
    say(
      kit.passphraseIsShort()
        ? wbT(
            "passphrase_is_short",
            "Deine Passphrase ist kurz. Wer die Datenbank hat, könnte sie durchprobieren und deine Nachrichten lesen. Ändere sie unter Mein Konto → Chat-Schlüssel.",
          )
        : wbT("keys_unlocked", "Schlüssel entsperrt."),
    );
    await showOwn();
  });

  bind("[data-crypto-rewrap]", async (form) => {
    const next = newPassphrase(form);
    say(wbT("keys_unlocking", "Schlüssel werden entsperrt …"));
    const bundle = await kit.ownBundle();
    const privateJwk = await kit.openIdentity(bundle, form.querySelector("[data-secret='current']").value);
    await kit.postJson("/konto/crypto/", {
      public_jwk: kit.publicPart(privateJwk),
      ...envelope(await kit.wrapPrivateJwk(privateJwk, next, kit.newKdf(bundle))),
      expected_salt: bundle.kdf_salt,
      passphrase_changed: true, // Keine stille Umstellung: Der Server verlangt eine frische Anmeldung.
      replace: true,
      rewrap: true,
    });
    await kit.rememberOwnKey(viewerId, privateJwk);
    form.reset();
    form.querySelector("[data-passphrase-shown]").hidden = true;
    form.querySelector("[data-passphrase-text]").textContent = "";
    say(wbT("passphrase_changed", "Passphrase geändert. Alte Nachrichten bleiben lesbar."));
  });

  /** Eigene Nummer aus dem entsperrten Schlüssel, nie die vom Server, mit QR-Code. */
  async function showOwn() {
    const serverNumber = page.dataset.serverNumber;
    const privateJwk = kit.storedKey();
    const local = privateJwk ? await window.StaffetaTrust.number(kit.publicPart(privateJwk)) : "";
    const warning = page.querySelector("[data-crypto-own-changed]");
    warning.hidden = local ? local === serverNumber : !trust.ownDiffers(serverNumber);
    const box = page.querySelector("[data-own-qr]");
    if (!local || !box) {
      return;
    }
    page.querySelector("[data-own-number]").textContent = local;
    page.querySelector("[data-own-locked]").hidden = true;
    window.StaffetaKeyQr.draw(box, local, box.dataset.label);
    box.hidden = false;
  }

  showOwn();
});
