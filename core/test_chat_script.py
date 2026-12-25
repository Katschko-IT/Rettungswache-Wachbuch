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
    this.classList = { add() {}, toggle() {} };
    this.scrollHeight = this.scrollTop = this.clientHeight = 0;
  }
  addEventListener(type, handler) { (this.handlers[type] ||= []).push(handler); }
  async fire(type) {
    for (const handler of this.handlers[type] || []) await handler({ preventDefault() {}, currentTarget: this });
  }
  append(...nodes) { nodes.forEach((node) => { node.parent = this; this.children.push(node); }); }
  replaceChildren(...nodes) { this.children = []; this.append(...nodes); }
  insertBefore(node, next) {
    node.remove();
    node.parent = this;
    this.children.splice(next ? this.children.indexOf(next) : this.children.length, 0, node);
  }
  remove() {
    if (this.parent) this.parent.children = this.parent.children.filter((node) => node !== this);
    this.parent = null;
  }
  get isConnected() { return Boolean(this.parent); }
  get previousElementSibling() { return this.parent.children[this.parent.children.indexOf(this) - 1] || null; }
  getBoundingClientRect() { return { top: 0, bottom: 0 }; }
  showModal() { this.open = true; }
  close() { this.open = false; }
  reset() {}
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
  Object.assign(root.dataset, { scope: "station", ...server.dataset });
  Object.assign(part("open").dataset, { stateUrl: "/stand", readUrl: "/gelesen", deleteUrl: "/loeschen", blockUrl: "/blockieren", hasMore: server.older ? "1" : "0" });
  let start = null;
  let counter = 0;
  const calls = { posts: 0, reloads: 0, forgotten: 0, loads: 0, actions: [] };
  const document = {
    documentElement: { lang: "de" }, hidden: false, handlers: {},
    querySelector: () => root, querySelectorAll: () => [], createElement: () => new Node(),
    addEventListener(type, handler) { if (type === "DOMContentLoaded") start = handler; else this.handlers[type] = handler; },
  };
  const window = {
    location: { pathname: "/chat/", reload: () => { calls.reloads += 1; } }, addEventListener() {},
    setTimeout: () => 0, clearTimeout() {}, confirm: () => true,
    localStorage: server.storage,
    StaffetaCrypto: {
      csrfToken: () => "", storedKey: () => server.storedKey, forgetKey: () => { calls.forgotten += 1; },
      ensureUnlocked: async () => server.typedKey, passphraseIsShort: () => Boolean(server.short),
      decryptEnvelope: async (item) => item.plain,
      encryptForRecipients: async (text, people) => ({ ciphertext: `c${(counter += 1)}`, plain: text, people }),
    },
  };
  const fetch = async (url, options) => {
    if (options.method === "POST" && url !== window.location.pathname) {
      const body = JSON.parse(options.body);
      calls.actions.push([url, body]);
      return server.action ? server.action(url, body) : reply({ ok: true });
    }
    if (options.method === "POST") {
      calls.posts += 1;
      return server.post(JSON.parse(options.body));
    }
    const query = new URL(url, "https://wache.example").searchParams;
    const visible = server.messages.map((item) => item.id);
    let data = { ok: true, context: "1:1", cursor: JSON.stringify([visible, server.members]) };
    if (query.has("before")) {
      data = { ok: true, context: "1:1", results: server.older, has_more: false };
    } else if (!url.startsWith("/stand")) {
      calls.loads += 1;
      const oldest = Number(query.get("ab") || 0);
      data = {
        ok: true, context: "1:1", members: server.members,
        ids: [...(server.older || []).map((item) => item.id).filter((id) => oldest && id >= oldest), ...visible],
        results: server.messages.filter((item) => item.id > Number(query.get("nach"))),
      };
      if (query.get("nach") === "0") data.has_more = Boolean(server.older);
    }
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
    texts: () => part("log").querySelectorAll().map((row) => row.children[1].children.at(-1).textContent),
    pending: () => part("log").children.filter((row) => row.dataset.createdAt && !row.dataset.messageId).map((row) => {
      const [, text, state, choices] = row.children[1].children;
      return { text: text.textContent, state: state.textContent, choices, click: (index) => choices.children[index].fire("click") };
    }),
    act: async (row, name) => {
      await part("log").querySelectorAll()[row].children.at(-1).fire("click");
      await part(name).fire("click");
    },
    poll: () => document.handlers.visibilitychange(),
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
    const known = body.client_id && server.messages.find((item) => item.client_id === body.client_id);
    const id = known ? known.id : (server.messages.at(-1)?.id || 0) + 1;
    if (!known) server.messages.push({ id, is_own: true, is_encrypted: true, created_at: "2026-12-24T10:00:00Z", ...body });
    return reply({ ok: true, id });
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
        assert.deepEqual(chat.pending(), []);
        assert.equal(chat.input.value, "");
        // Auch das Nachladen scheitert zuerst: Der zweite Versuch merkt es.
        server.slow = () => { if (server.messages.length > 1 && chat.calls.posts === 2 && !server.back) lost(); };
        chat.input.value = "zweimal getippt";
        await chat.send();
        assert.equal(chat.pending()[0].text, "zweimal getippt");
        assert.match(chat.pending()[0].state, /Nicht gesendet/);
        assert.equal(chat.pending()[0].choices.hidden, false);
        assert.match(chat.part("status").textContent, /Senden fehlgeschlagen/);
        server.back = true;
        await chat.pending()[0].click(0);
        while (chat.pending().length) await tick();
        assert.equal(chat.calls.posts, 2);
        assert.deepEqual(chat.texts(), ["einmal", "zweimal getippt"]);
        // Nie angekommen: Die Nachricht bleibt stehen und geht mit derselben Kennung noch einmal hinaus.
        const ids = [];
        server.post = (body) => { ids.push(body.client_id); lost(); };
        chat.input.value = "dritte";
        await chat.send();
        assert.equal(chat.pending()[0].text, "dritte");
        server.post = (body) => { ids.push(body.client_id); return server.store(body); };
        await chat.pending()[0].click(0);
        while (chat.pending().length) await tick();
        assert.deepEqual(chat.texts(), ["einmal", "zweimal getippt", "dritte"]);
        assert.equal(ids.length, 2);
        assert.match(ids[0], /^[0-9a-f-]{36}$/);
        assert.equal(ids[0], ids[1]);
        """)

    def test_message_is_visible_before_the_server_answers(self):
        run_chat("""
        const server = newServer(); const chat = await page(server);
        let release = null;
        server.post = async (body) => { await new Promise((resolve) => { release = resolve; }); return server.store(body); };
        chat.input.value = "erste";
        const first = chat.send();
        assert.deepEqual(chat.pending().map((job) => [job.text, job.choices.hidden]), [["erste", true]]);
        assert.match(chat.pending()[0].state, /Wird gesendet/);
        assert.equal(chat.input.value, "");
        // Weiterschreiben geht sofort; die Reihenfolge bleibt.
        chat.input.value = "zweite";
        const second = chat.send();
        while (!release) await tick();
        assert.equal(chat.calls.posts, 1);
        server.post = server.store;
        release();
        await Promise.all([first, second]);
        assert.deepEqual(chat.texts(), ["erste", "zweite"]);
        assert.deepEqual(chat.pending(), []);
        """)

    def test_waiting_messages_do_not_pass_a_warning_unseen(self):
        run_chat("""
        const server = newServer(); const chat = await page(server);
        server.members = [...server.members.slice(0, 2), person(3, "Timo", other)];
        chat.input.value = "eins";
        const first = chat.send();
        chat.input.value = "zwei";
        await Promise.all([first, chat.send()]);
        assert.equal(chat.calls.posts, 0);
        // Die erste steht wieder im Schreibfeld, die zweite wartet auf eine Entscheidung.
        assert.equal(chat.input.value, "eins");
        assert.deepEqual(chat.pending().map((job) => [job.text, job.choices.hidden]), [["zwei", false]]);
        await chat.pending()[0].click(1);
        assert.deepEqual(chat.pending(), []);
        await chat.send();
        assert.deepEqual(chat.texts(), ["eins"]);
        """)

    def test_history_is_loaded_only_when_the_cursor_changes(self):
        run_chat("""
        const server = newServer(); const chat = await page(server);
        assert.equal(chat.calls.loads, 1);
        for (let i = 0; i < 3; i += 1) await chat.poll();
        assert.equal(chat.calls.loads, 1);
        server.store({ is_own: false, plain: "neu" });
        chat.poll();
        while (!chat.texts().length) await tick();
        assert.equal(chat.calls.loads, 2);
        await tick();
        assert.deepEqual(chat.calls.actions.at(-1), ["/gelesen", { scope: "station", message_id: 1 }]);
        // Verschwindet sie beim Server, verschwindet sie auch hier.
        server.messages = [];
        chat.poll();
        while (chat.texts().length) await tick();
        """)

    def test_older_messages_and_day_lines(self):
        run_chat("""
        const old = (id, day) => ({ id, is_own: false, is_encrypted: true, plain: `alt ${id}`, created_at: `2026-12-${day}T10:00:00Z` });
        const server = newServer({ older: [old(1, 20), old(2, 20), old(3, 21)] });
        server.messages = [{ ...old(4, 21), plain: "neu", reply_to: 1 }];
        const chat = await page(server);
        const quote = () => chat.part("log").querySelectorAll().at(-1).children[1].children[1].textContent;
        assert.match(quote(), /Ältere oder gelöschte/);
        assert.equal(chat.part("older").hidden, false);
        await Promise.all([chat.part("older").fire("click"), chat.part("older").fire("click")]);
        assert.deepEqual(chat.texts(), ["alt 1", "alt 2", "alt 3", "neu"]);
        assert.match(quote(), /alt 1/);
        assert.equal(chat.part("older").hidden, true);
        const order = chat.part("log").children.map((node) => node.dataset.messageId || node.textContent);
        assert.deepEqual(order.map((text) => /Dezember/.test(text)), [true, false, false, true, false, false]);
        // Beim nächsten Nachladen bleiben die älteren stehen.
        server.store({ is_own: false, plain: "neuer" });
        chat.poll();
        while (chat.texts().length < 5) await tick();
        assert.equal(chat.texts()[0], "alt 1");
        """)

    def test_reload_keeps_older_messages_loaded_meanwhile(self):
        run_chat("""
        const old = (id) => ({ id, is_own: false, is_encrypted: true, plain: `alt ${id}`, created_at: "2026-12-20T10:00:00Z" });
        const server = newServer({ older: [old(1), old(2), old(3)] });
        server.messages = [{ ...old(4), plain: "vier" }];
        const chat = await page(server);
        const bodies = []; server.post = (body) => { bodies.push(body); return server.store(body); };
        // Das Nachladen hängt, während die Person hochblättert.
        let release = null;
        server.slow = (url) => url.includes("nach=") ? new Promise((resolve) => { release = resolve; }) : undefined;
        server.store({ is_own: false, plain: "neuer" });
        chat.poll();
        while (!release) await tick();
        server.slow = null;
        const paging = chat.part("older").fire("click");
        for (let i = 0; i < 3; i += 1) await tick();
        release();
        await paging;
        assert.deepEqual(chat.texts(), ["alt 1", "alt 2", "alt 3", "vier", "neuer"]);
        // Umgekehrt: Das Hochblättern hängt, während nachgeladen wird.
        const second = await page(server);
        let releaseOlder = null;
        server.slow = (url) => url.includes("before=") ? new Promise((resolve) => { releaseOlder = resolve; }) : undefined;
        const slowPaging = second.part("older").fire("click");
        while (!releaseOlder) await tick();
        server.store({ is_own: false, plain: "sechs" });
        second.poll();
        for (let i = 0; i < 3; i += 1) await tick();
        releaseOlder();
        await slowPaging;
        while (second.texts().length < 6) await tick();
        assert.deepEqual(second.texts(), ["alt 1", "alt 2", "alt 3", "vier", "neuer", "sechs"]);
        // Eine Antwort auf eine ältere Nachricht behält ihren Bezug.
        await chat.act(0, "do-reply");
        chat.input.value = "Antwort";
        await chat.send();
        assert.equal(bodies[0].reply_to, 1);
        """)

    def test_answer_names_the_message_until_it_is_deleted(self):
        run_chat("""
        const server = newServer(); server.store({ is_own: false, plain: "Frage", author_name: "Mara", client_id: "a" });
        const bodies = []; server.post = (body) => { bodies.push(body); return server.store(body); };
        const chat = await page(server);
        await chat.act(0, "do-reply");
        assert.match(chat.part("reply-text").textContent, /Mara: Frage/);
        chat.input.value = "Antwort";
        await chat.send();
        assert.equal(bodies[0].reply_to, 1);
        assert.equal(chat.part("reply").hidden, true);
        await chat.act(1, "do-delete");
        assert.deepEqual(chat.calls.actions.at(-1), ["/loeschen", { scope: "station", message_id: 2 }]);
        assert.deepEqual(chat.texts(), ["Frage"]);
        """)

    def test_refused_action_keeps_the_chat_open(self):
        run_chat("""
        const server = newServer(); server.store({ plain: "meine" });
        server.action = () => ({ ok: false, status: 404, json: async () => ({ ok: false, error: "Nicht gefunden." }) });
        const chat = await page(server);
        await chat.act(0, "do-delete");
        assert.equal(chat.part("status").textContent, "Nicht gefunden.");
        assert.equal(chat.part("open").hidden, false);
        assert.deepEqual(chat.texts(), ["meine"]);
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
