"""Argon2id im Browser und die stille Umstellung beim Entsperren (docs/adr/0006-…).

Der Prüfwert steht gleich in der App. Hier rechnen ihn die ausgelieferte Datei
(@noble/hashes) und OpenSSL über ``cryptography`` unabhängig voneinander.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
from django.conf import settings
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from .test_chat_trust_web import run_node

ROOT = Path(settings.BASE_DIR)
WORKER = ROOT / "core" / "static" / "core" / "argon2_worker.js"
BUILD = ROOT / "scripts" / "argon2_worker"

PASSPHRASE = "korrekt pferd batterie"
SALT = b"\x07" * 16
EXPECTED = "385de689510bf26ea78b1af495726ea2513031efacb9083ce11614ff86138a27"

# Der Schlüsselteil von app.js mit Ersatz für Seite, Server und Worker. Der Worker
# lädt die echte Datei und antwortet wie im Browser erst später.
HARNESS = r"""
const fs = require("node:fs");
let workers = 0;
const settings = { broken: false, locked: false };
class Worker {
  constructor(url) {
    assert.equal(url, "/static/argon2.js");
    workers += 1;
    this.scope = { postMessage: (data) => setTimeout(() => this.onmessage({ data }), 0) };
    new Function("self", fs.readFileSync(STATICDIR + "/argon2_worker.js", "utf8"))(this.scope);
  }
  postMessage(data) {
    if (settings.broken) setTimeout(() => this.onerror({}), 0);
    else this.scope.onmessage({ data, origin: "" });
  }
  terminate() {}
}
const source = fs.readFileSync(STATICDIR + "/app.js", "utf8");
const part = source.slice(source.indexOf('  const SESSION_KEY = '), source.indexOf("  const mailRoot = "));
const helpers = source.slice(source.indexOf("  function base64urlToBuffer"), source.indexOf("  async function postJson"));
const server = { bundle: null, posts: [], refuse: false };
const page = { name: "" };
const store = {};
// Wie ein Browser mit gesperrtem Speicher: jeder Zugriff wirft.
const session = {
  getItem: (key) => { if (settings.locked) throw new Error("gesperrt"); return store[key] ?? null; },
  setItem: (key, value) => { if (settings.locked) throw new Error("gesperrt"); store[key] = value; },
  removeItem: (key) => { if (settings.locked) throw new Error("gesperrt"); delete store[key]; },
};
new Function("doc", "window", "sessionStorage", "fetch", "Worker", "wbT", "setStatus", "csrfToken", "postJson",
  helpers + part)(
  { currentScript: { dataset: { argon2Worker: "/static/argon2.js" } }, querySelectorAll: () => [{ addEventListener() {} }] },
  page,
  session,
  async () => ({ json: async () => server.bundle }),
  Worker, (_key, text) => text, () => {}, () => "",
  async (url, body) => {
    assert.equal(url, "/konto/crypto/");
    server.posts.push(JSON.parse(JSON.stringify(body)));
    if (server.refuse) throw new Error("409");
  },
);
const kit = page.StaffetaCrypto;
const ARGON = "argon2id-m65536-t3-p4";
const PBKDF2 = "pbkdf2-sha256";
const own = await kit.generateIdentity("alte passphrase", PBKDF2);
const bundleOf = (item, extra) => ({
  configured: true, user_id: 1, public_jwk: own.public_jwk, wrapped_private_jwk: item.wrapped_private_jwk,
  kdf: item.kdf, kdf_salt: item.kdf_salt, kdf_iterations: item.kdf_iterations, kdf_new: ARGON, ...extra,
});
"""


def run_app(code: str) -> None:
    run_node(f"const STATICDIR = {json.dumps(str(WORKER.parent))};\n{HARNESS}\n{code}")


class WorkerFileTests(SimpleTestCase):
    def test_shared_vector_in_two_implementations(self):
        reference = Argon2id(salt=SALT, length=32, iterations=3, lanes=4, memory_cost=65536)
        self.assertEqual(reference.derive(PASSPHRASE.encode()).hex(), EXPECTED)
        run_node(f"""
        let answer = null;
        globalThis.self = {{ postMessage: (data) => {{ answer = data; }} }};
        load("argon2_worker.js");
        const passphrase = new TextEncoder().encode({json.dumps(PASSPHRASE)});
        const data = {{ passphrase, salt: new Uint8Array(16).fill(7) }};
        self.onmessage({{ data, origin: "https://fremd.example" }});
        assert.equal(answer, null);
        self.onmessage({{ data, origin: "" }});
        assert.equal(Buffer.from(answer).toString("hex"), "{EXPECTED}");
        """)

    def test_file_is_the_reviewed_build(self):
        """Weicht die Datei ab: ``sh scripts/argon2_worker/build.sh`` und den Unterschied lesen."""
        digest = hashlib.sha256(WORKER.read_bytes()).hexdigest()
        self.assertEqual(
            (BUILD / "SHA256SUMS").read_text(encoding="utf-8").split(), [digest, "core/static/core/argon2_worker.js"]
        )
        lock = json.loads((BUILD / "package-lock.json").read_text(encoding="utf-8"))
        version = lock["packages"]["node_modules/@noble/hashes"]["version"]
        source = WORKER.read_text(encoding="utf-8")
        self.assertIn(f"@noble/hashes {version} ", source)
        self.assertIn("The MIT License", source)

    def test_ci_rebuilds_the_file(self):
        """Die Prüfsumme allein ließe sich im selben Commit mitändern."""
        workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertIn("        run: sh scripts/argon2_worker/build.sh --check\n", workflow)

    def test_file_needs_no_relaxed_csp(self):
        source = WORKER.read_text(encoding="utf-8")
        for word in ("eval(", "new Function", "WebAssembly", "importScripts", "fetch("):
            self.assertNotIn(word, source)


class WorkerAddressTests(TestCase):
    def test_page_names_the_worker_and_csp_stays_strict(self):
        response = self.client.get(reverse("login"))
        self.assertContains(response, 'data-argon2-worker="/static/core/argon2_worker.js"')
        policy = response.headers["Content-Security-Policy"]
        self.assertIn("script-src 'self';", policy)
        for word in ("unsafe-eval", "unsafe-inline", "blob:", "worker-src"):
            self.assertNotIn(word, policy)


class UpgradeTests(SimpleTestCase):
    def test_unlock_moves_the_same_key_to_argon2id(self):
        run_app("""
        server.bundle = bundleOf(own);
        const jwk = await kit.unlockIdentity(server.bundle, "alte passphrase");
        assert.equal(jwk.d, own.private_jwk.d);
        assert.equal(server.posts.length, 0); // Entsperren wartet nicht auf die Umstellung.
        await kit.fetchBundle();
        const [post] = server.posts;
        assert.deepEqual(
          { ...post, wrapped_private_jwk: "", kdf_salt: "" },
          { public_jwk: own.public_jwk, wrapped_private_jwk: "", kdf: ARGON, kdf_salt: "", kdf_iterations: 3,
            expected_salt: own.kdf_salt, replace: true, rewrap: true },
        );
        assert.equal(Buffer.from(post.kdf_salt, "base64url").length, 16);
        assert.notEqual(post.kdf_salt, own.kdf_salt);
        // Der neue Umschlag öffnet sich mit derselben Passphrase und stellt nichts mehr um.
        const opened = await kit.unlockIdentity(bundleOf(post), "alte passphrase");
        assert.equal(opened.d, own.private_jwk.d);
        await kit.fetchBundle();
        assert.equal(server.posts.length, 1);
        await assert.rejects(kit.unlockIdentity(bundleOf(post), "falsch"), /Passphrase stimmt nicht/);
        """)

    def test_changing_the_passphrase_is_marked_as_such(self):
        """Sonst hielte der Server es für die stille Umstellung und verlangte keine frische Anmeldung."""
        run_app("""
        const values = { current: "alte passphrase", new: "gelber Bagger fährt nachts", repeat: "gelber Bagger fährt nachts" };
        const node = () => ({ addEventListener() {}, scrollIntoView() {}, dataset: {} });
        let submit;
        const form = {
          querySelector: (selector) => {
            const secret = /data-secret='(\\w+)'/.exec(selector);
            return secret ? { value: values[secret[1]] } : node();
          },
          addEventListener: (_name, run) => { submit = run; },
          reset() {},
        };
        const area = {
          dataset: { viewerId: "1", serverNumber: "" },
          querySelector: (selector) => {
            if (selector === "[data-crypto-rewrap]") return form;
            return /^.data-crypto-(setup|unlock)/.test(selector) ? null : node();
          },
        };
        globalThis.document = {
          addEventListener: (_name, run) => run(),
          querySelector: () => area,
          getElementById: () => ({ textContent: "[]" }),
        };
        globalThis.wbT = (_key, text) => text;
        globalThis.StaffetaCrypto = kit;
        globalThis.StaffetaPassphrase = load("passphrase.js");
        globalThis.StaffetaTrust = { open: () => ({ ownDiffers: () => false }), number: async () => "" };
        server.bundle = bundleOf(own);
        load("crypto_setup.js");
        await submit({ preventDefault() {} });
        assert.equal(server.posts.length, 1);
        const [post] = server.posts;
        assert.deepEqual(
          [post.passphrase_changed, post.rewrap, post.expected_salt, post.kdf], [true, true, own.kdf_salt, ARGON],
        );
        assert.equal((await kit.openIdentity(bundleOf(post), values.new)).d, own.private_jwk.d);
        """)

    def test_unlock_works_when_the_upgrade_fails(self):
        run_app("""
        server.bundle = bundleOf(own);
        server.refuse = true;
        assert.ok(await kit.unlockIdentity(server.bundle, "alte passphrase"));
        await kit.fetchBundle();
        assert.equal(server.posts.length, 1);
        settings.broken = true;
        assert.ok(await kit.unlockIdentity(server.bundle, "alte passphrase"));
        await kit.fetchBundle();
        assert.equal(server.posts.length, 1);
        assert.equal(kit.storedKey().d, own.private_jwk.d);
        """)

    def test_unlock_survives_blocked_storage(self):
        """NEGATIV: Gesperrter Speicher darf das Entsperren nicht abbrechen."""
        run_app("""
        settings.locked = true;
        server.bundle = bundleOf(own);
        const jwk = await kit.unlockIdentity(server.bundle, "alte passphrase");
        assert.equal(jwk.d, own.private_jwk.d);
        assert.equal(kit.storedKey(), null); // Nichts bleibt im Speicher liegen.
        """)

    def test_nothing_changes_after_a_wrong_passphrase_or_while_the_app_is_old(self):
        run_app("""
        await assert.rejects(kit.unlockIdentity(bundleOf(own), "falsch"), /Passphrase stimmt nicht/);
        assert.ok(await kit.unlockIdentity(bundleOf(own, { kdf_new: PBKDF2 }), "alte passphrase"));
        await kit.fetchBundle();
        assert.equal(server.posts.length + workers, 0);
        """)

    def test_only_the_two_names_count(self):
        run_app("""
        for (const extra of [
          { kdf: "argon2id-m4194304-t99-p1" }, { kdf: ARGON, kdf_iterations: 4 }, { kdf_iterations: 4000000000 },
        ]) await assert.rejects(kit.openIdentity(bundleOf(own, extra), "alte passphrase"), /kennt das Verfahren/);
        assert.equal(workers, 0);
        assert.equal(kit.newKdf({ kdf: ARGON, kdf_new: PBKDF2 }), ARGON);
        assert.equal(kit.newKdf({ kdf: PBKDF2, kdf_new: "neu" }), PBKDF2);
        assert.equal(kit.newKdf({ kdf: null, kdf_new: ARGON }), ARGON);
        """)
