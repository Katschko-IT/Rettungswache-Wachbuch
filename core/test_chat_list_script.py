"""Verhalten von ``core/static/core/chat_list.js`` über Node mit einer Attrappe der Seite.

Wie ``test_chat_script.py`` läuft die echte Datei gegen kleine Ersatze für
Dokument, Fenster und Server. Geprüft wird, was erst im Zusammenspiel mit dem
Server auffällt: überlappende Abfragen, späte Antworten nach dem Sitzungsende
und Fehlerantworten, die nicht als Daten gelten dürfen.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

SCRIPT_PATH = Path(settings.BASE_DIR) / "core" / "static" / "core" / "chat_list.js"

HARNESS = r"""
const assert = require("node:assert/strict");
const fs = require("node:fs");
const tick = () => new Promise((resolve) => setTimeout(resolve, 5));
const settle = async () => { for (let i = 0; i < 5; i += 1) await tick(); };

class El {
  constructor(tag) {
    Object.assign(this, {
      tagName: tag, children: [], parent: null, handlers: {}, parts: {}, dataset: {},
      textContent: "", className: "", hidden: false, href: "", dateTime: "",
    });
  }
  append(...nodes) { nodes.forEach((node) => { node.parent = this; this.children.push(node); }); }
  replaceChildren(...nodes) { this.children = []; this.append(...nodes); }
  contains(other) { for (let node = other; node; node = node.parent) if (node === this) return true; return false; }
  querySelector(name) { return (this.parts[name] ||= new El("div")); }
  addEventListener(type, handler) { (this.handlers[type] ||= []).push(handler); }
  focus() {}
  remove() {
    if (this.parent) this.parent.children = this.parent.children.filter((node) => node !== this);
    this.parent = null;
  }
}

const list = new El("div");
const status = new El("p");
const root = new El("div");
Object.assign(root.dataset, { url: "/chat/liste.json", context: "1:1" });
root.parts["[data-chat-list-rows]"] = list;
root.parts["[data-chat-list-status]"] = status;

const handlers = {};
let forgotten = 0;
let calls = 0;
let fetchImpl = async () => { throw new Error("kein Server"); };
let timerId = 0;
const timers = new Map();

const document = {
  documentElement: { lang: "de" },
  hidden: false,
  activeElement: null,
  querySelector: (name) => (name === "[data-chat-list]" ? root : null),
  getElementById: () => ({ textContent: "[]" }),
  createElement: (tag) => new El(tag),
  addEventListener: (type, handler) => { (handlers[type] ||= []).push(handler); },
};
const window = {
  StaffetaCrypto: {
    storedKey: () => null,
    forgetKey: () => { forgotten += 1; },
    decryptEnvelope: async (item) => item.plain,
  },
  StaffetaChatMedia: { describe: (plain) => ({ text: plain, summary: plain }) },
  setTimeout: (callback) => { timers.set((timerId += 1), callback); return timerId; },
  clearTimeout: (id) => { timers.delete(id); },
  addEventListener: (type, handler) => { (handlers[type] ||= []).push(handler); },
  location: { reload() {} },
};
const fetch = (...args) => { calls += 1; return fetchImpl(...args); };

new Function("document", "window", "fetch", "wbT", fs.readFileSync(process.argv[1], "utf8"))(
  document, window, fetch, (_key, text) => text,
);

function start() { (handlers.DOMContentLoaded || []).forEach((handler) => handler()); }
function fire(type) { (handlers[type] || []).forEach((handler) => handler()); }
function runTimers() {
  const pending = [...timers.values()];
  timers.clear();
  pending.forEach((callback) => callback());
}
"""


def run_list(code: str) -> None:
    program = f"{HARNESS}\n(async () => {{\n{code}\n}})().catch((e) => {{ console.error(e); process.exit(1); }});"
    result = subprocess.run(
        ["node", "-e", program, str(SCRIPT_PATH)],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    if result.returncode != 0:
        raise AssertionError(result.stderr or result.stdout)


class ChatListScriptTests(SimpleTestCase):
    def test_no_overlapping_queries_and_the_end_hint_survives(self):
        """Eine späte Antwort darf den Hinweis „Sitzung beendet“ nicht löschen."""
        run_list("""
        start();
        await settle();
        // Eine Abfrage läuft (durch den Sichtbarkeitswechsel angestoßen).
        let answer;
        fetchImpl = () => new Promise((resolve) => { answer = resolve; });
        fire("visibilitychange");
        await tick();
        assert.equal(calls, 1);
        // Ein weiterer Wechsel startet keine zweite Abfrage.
        fire("visibilitychange");
        await tick();
        assert.equal(calls, 1);
        // Die Antwort beendet die Sitzung.
        answer({ type: "basic", ok: false, status: 401, json: async () => ({}) });
        await settle();
        assert.match(status.textContent, /Sitzung ist beendet/);
        assert.equal(forgotten, 1);
        // Später kommt keine neue Abfrage mehr, der Hinweis bleibt stehen.
        fire("visibilitychange");
        runTimers();
        await settle();
        assert.equal(calls, 1);
        assert.match(status.textContent, /Sitzung ist beendet/);
        """)

    def test_error_response_with_matching_context_is_not_data(self):
        """Eine Fehlerantwort darf keine Zeilen zeichnen und kein Sitzungsende melden."""
        run_list("""
        start();
        await settle();
        fetchImpl = async () => ({
          type: "basic", ok: false, status: 500,
          json: async () => ({
            context: "1:1",
            results: [{ scope: "station:1", title: "Wache", updated_at: "2026-12-26T10:00:00Z", unread: 1, last_message: null }],
          }),
        });
        runTimers();
        await settle();
        assert.equal(calls, 1);
        assert.equal(list.children.length, 0);
        assert.match(status.textContent, /Keine Verbindung/);
        assert.equal(forgotten, 0);
        // Die nächste Abfrage ist weiterhin geplant.
        runTimers();
        await settle();
        assert.equal(calls, 2);
        """)

    def test_error_response_with_foreign_context_keeps_the_session(self):
        """Ein Serverfehler mit anderem Kontext ist kein Kontowechsel."""
        run_list("""
        start();
        await settle();
        fetchImpl = async () => ({
          type: "basic", ok: false, status: 500,
          json: async () => ({ context: "ANDERS", results: [] }),
        });
        runTimers();
        await settle();
        assert.equal(calls, 1);
        assert.match(status.textContent, /Keine Verbindung/);
        assert.equal(forgotten, 0);
        runTimers();
        await settle();
        assert.equal(calls, 2);
        """)
