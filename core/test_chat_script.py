"""Verhalten von ``core/static/core/chat.js`` über Node mit einem kleinen Ersatz für die Seite.

Geprüft wird, was erst im Zusammenspiel mit dem Server auffällt: neue
Empfänger kurz vor dem Senden, verlorene Antworten, veraltete Abfragen und ein
anderswo ersetzter Schlüssel.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

SCRIPT_PATH = Path(settings.BASE_DIR) / "core" / "static" / "core" / "chat.js"

HARNESS = r"""
const assert = require("node:assert/strict");
const { webcrypto } = require("node:crypto");
const tick = () => new Promise((resolve) => setTimeout(resolve, 5));

class Node {
  constructor() {
    Object.assign(this, { dataset: {}, children: [], handlers: {}, textContent: "", value: "", hidden: false });
    this.classList = { add() {} };
    this.scrollHeight = this.scrollTop = this.clientHeight = 0;
  }
  addEventListener(type, handler) { (this.handlers[type] ||= []).push(handler); }
  async fire(type) {
    for (const handler of this.handlers[type] || []) await handler({ preventDefault() {}, currentTarget: this });
  }
  append(...nodes) { nodes.forEach((node) => { node.parent = this; this.children.push(node); }); }
  replaceChildren(...nodes) { this.children = []; this.append(...nodes); }
  insertBefore(node, next) {
    node.parent = this;
    this.children.splice(next ? this.children.indexOf(next) : this.children.length, 0, node);
  }
  remove() { this.parent.children = this.parent.children.filter((node) => node !== this); }
  querySelectorAll() { return this.children.filter((node) => node.dataset.messageId); }
  querySelector(name) { return name === "[data-message-id]" ? this.querySelectorAll()[0] || null : (this.parts ||= {})[name] ||= new Node(); }
  setAttribute() {} removeAttribute() {} focus() {} scrollIntoView() {}
}

async function newKey() {
  const pair = await webcrypto.subtle.generateKey({ name: "ECDH", namedCurve: "P-256" }, true, ["deriveBits"]);
  const { kty, crv, x, y } = await webcrypto.subtle.exportKey("jwk", pair.publicKey);
  return { kty, crv, x, y };
}
const person = (id, label, jwk) => ({ user_id: id, label, public_jwk: jwk, has_keys: Boolean(jwk) });

async function page(server) {
  const root = new Node();
  Object.assign(root.dataset, { viewerId: "1", context: "1:1", updatesUrl: "/neu.json", room: "station:1", ...server.dataset });
  root.querySelector("[data-feed-json]").textContent = "[]";
  root.querySelector("[data-members-json]").textContent = JSON.stringify(server.members);
  const part = (name) => root.querySelector(`[data-chat-${name}]`);
  let start = null;
  let counter = 0;
  const calls = { posts: 0, reloads: 0, forgotten: 0 };
  const document = {
    documentElement: { lang: "de" }, hidden: false, handlers: {},
    querySelector: () => root, querySelectorAll: () => [], createElement: () => new Node(),
    addEventListener(type, handler) { if (type === "DOMContentLoaded") start = handler; else this.handlers[type] = handler; },
  };
  const window = {
    location: { pathname: "/chat/", reload: () => { calls.reloads += 1; } }, addEventListener() {},
    setTimeout: () => 0, clearTimeout() {},
    localStorage: server.storage,
    StaffetaCrypto: {
      csrfToken: () => "", storedKey: () => server.storedKey, forgetKey: () => { calls.forgotten += 1; },
      ensureUnlocked: async () => server.typedKey, passphraseIsShort: () => Boolean(server.short),
      decryptEnvelope: async (item) => item.plain,
      encryptForRecipients: async (text, people) => ({ ciphertext: `c${(counter += 1)}`, plain: text, people }),
    },
  };
  const fetch = async (url, options) => {
    if (options.method === "POST") {
      calls.posts += 1;
      return server.post(JSON.parse(options.body));
    }
    const data = {
      ok: true, context: "1:1", members: server.members,
      ids: server.messages.map((item) => item.id), results: [...server.messages],
    };
    if (server.slow) await server.slow(url);
    return reply(data);
  };
  // Das Gedächtnis für Schlüssel lädt die Seite vor dem Chat.
  const trustPath = process.argv[1].replace("chat.js", "chat_trust.js");
  new Function("module", "document", "window", "crypto", "wbT", require("node:fs").readFileSync(trustPath, "utf8"))(
    undefined, document, window, webcrypto, (_key, text) => text);
  const run = new Function("document", "window", "fetch", "crypto", "wbT", require("node:fs").readFileSync(process.argv[1], "utf8"));
  run(document, window, fetch, webcrypto, (_key, text) => text);
  start();
  for (let i = 0; i < 10; i += 1) await tick();
  return {
    calls, document, part,
    input: part("compose").querySelector("[data-secret='body']"),
    texts: () => part("log").querySelectorAll().map((row) => row.children[1].children[1].textContent),
    send: () => part("compose").fire("submit"),
  };
}
const reply = (data) => ({ ok: true, status: 200, json: async () => data });
const own = await newKey();
const other = await newKey();
function newServer(extra) {
  const server = {
    members: [person(1, "Ich", own), person(2, "Mara", other), person(3, "Timo", null)],
    messages: [], storedKey: own, typedKey: own, ...extra,
  };
  server.store = (body) => {
    server.messages.push({ id: server.messages.length + 1, is_own: true, created_at: "2026-12-24T10:00:00Z", ...body });
    return reply({ ok: true });
  };
  server.post ||= server.store;
  return server;
}
"""


def run_chat(code: str) -> None:
    program = f"(async () => {{\n{HARNESS}\n{code}\n}})().catch((e) => {{ console.error(e); process.exit(1); }});"
    result = subprocess.run(
        ["node", "-e", program, str(SCRIPT_PATH)],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    if result.returncode != 0:
        raise AssertionError(result.stderr or result.stdout)


class ChatScriptTests(SimpleTestCase):
    def test_message_is_sent_once_and_shown(self):
        run_chat("""
        const server = newServer(); const chat = await page(server);
        chat.input.value = "Hallo";
        await Promise.all([chat.send(), chat.send(), chat.send()]);
        assert.equal(chat.calls.posts, 1);
        assert.deepEqual(chat.texts(), ["Hallo"]);
        assert.equal(chat.input.value, "");
        """)

    def test_new_reader_is_named_before_anything_is_sent(self):
        run_chat("""
        const server = newServer(); const chat = await page(server);
        server.members = [...server.members.slice(0, 2), person(3, "Timo", other), person(4, "Fremd", other)];
        chat.input.value = "vertraulich";
        await chat.send();
        assert.equal(chat.calls.posts, 0);
        assert.equal(chat.input.value, "vertraulich");
        assert.match(chat.part("status").textContent, /Timo, Fremd/);
        assert.match(chat.part("missing").textContent, /Neu dabei.*Timo, Fremd/);
        await chat.send();
        assert.equal(chat.calls.posts, 1);
        """)

    def test_lost_answer_does_not_lead_to_a_second_message(self):
        run_chat("""
        const lost = () => { throw new TypeError("fetch failed"); };
        const server = newServer(); const chat = await page(server);
        // Gespeichert, aber die Antwort kommt nicht an.
        server.post = (body) => { server.store(body); lost(); };
        chat.input.value = "einmal";
        await chat.send();
        assert.deepEqual(chat.texts(), ["einmal"]);
        assert.equal(chat.input.value, "");
        // Auch das Nachladen scheitert zuerst: Der zweite Versuch merkt es.
        server.slow = () => { if (server.messages.length > 1 && chat.calls.posts === 2 && !server.back) lost(); };
        chat.input.value = "zweimal getippt";
        await chat.send();
        assert.equal(chat.input.value, "zweimal getippt");
        assert.match(chat.part("status").textContent, /Senden fehlgeschlagen/);
        server.back = true;
        await chat.send();
        assert.equal(chat.calls.posts, 2);
        assert.equal(chat.input.value, "");
        // Nie angekommen: Der Entwurf bleibt und lässt sich erneut senden.
        server.post = lost;
        chat.input.value = "dritte";
        await chat.send();
        assert.equal(chat.input.value, "dritte");
        server.post = server.store;
        await chat.send();
        assert.deepEqual(chat.texts(), ["einmal", "zweimal getippt", "dritte"]);
        """)

    def test_own_message_appears_although_an_older_reload_is_running(self):
        run_chat("""
        const server = newServer(); const chat = await page(server);
        let release = null;
        server.post = async (body) => {
          server.slow = () => new Promise((resolve) => { release = resolve; });
          chat.document.handlers.visibilitychange();
          await tick();
          server.slow = null;
          return server.store(body);
        };
        chat.input.value = "sofort sichtbar";
        const sending = chat.send();
        while (!release) await tick();
        await tick();
        release();
        await sending;
        assert.deepEqual(chat.texts(), ["sofort sichtbar"]);
        """)

    def test_key_replaced_elsewhere_reloads_the_page_instead_of_looping(self):
        run_chat("""
        const fresh = await newKey();
        const server = newServer({ storedKey: null, typedKey: fresh }); const chat = await page(server);
        await chat.part("unlock").fire("click");
        assert.deepEqual([chat.calls.reloads, chat.calls.forgotten], [1, 0]);
        // Passt der abgelegte Schlüssel auch nach dem Laden nicht, wird er gelöscht.
        const again = await page(newServer({ storedKey: fresh }));
        assert.deepEqual([again.calls.reloads, again.calls.forgotten], [0, 1]);
        """)
