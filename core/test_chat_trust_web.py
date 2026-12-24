"""Schlüsselvertrauen und Passphrasen im Browser (docs/adr/0004-schluesselvertrauen-im-chat.md).

Läuft über Node wie ``test_chat_script.py``. Die Beispiele für Passphrasen und
die Prüfsumme der Wortliste stehen gleich in der App
(``test/crypto/passphrase_test.dart``).
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

from .test_chat_script import run_chat

STATIC = Path(settings.BASE_DIR) / "core" / "static" / "core"


def run_node(code: str) -> None:
    program = f"""(async () => {{
const assert = require("node:assert/strict");
const load = (name) => require({str(STATIC)!r} + "/" + name);
globalThis.window = globalThis;
{code}
}})().catch((error) => {{ console.error(error); process.exit(1); }});"""
    result = subprocess.run(
        ["node", "-e", program],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    if result.returncode != 0:
        raise AssertionError(result.stderr or result.stdout)


class PassphraseTests(SimpleTestCase):
    def test_rules(self):
        run_node("""
        const { problem } = load("passphrase.js");
        const names = ["Mara", "Muster", "mara.muster@example.org"];
        for (const [text, expected] of [
          ["zu kurz 13 !!", "short"], ["12345678901234", "common"], ["Passwort123456!", "common"],
          ["RettungswacheBerlin2024", "common"], ["abcabcabcabcabcabc", "common"],
          ["hundkatzehundkatze", "common"], ["correct horse battery staple", "common"],
          ["mara.muster@example.org", "name"], ["MaraMuster2024!!", "name"],
          ["k9#Fw2!qLz7$Rt", ""], ["gelber Bagger fährt nachts", ""],
        ]) assert.equal(problem(text, names), expected, text);
        """)

    def test_suggestion_has_66_bits_from_the_shared_list(self):
        run_node("""
        const words = load("passphrase_words.js");
        assert.equal(new Set(words).size, 2048);
        const digest = require("node:crypto").createHash("sha256").update(words.join(" ")).digest("hex");
        assert.equal(digest, "2a8ff88ba44a6c2f3a93b7133357c09b4baf115dbdec37295662dfef846ae760");
        const { suggest, problem } = load("passphrase.js");
        const seen = new Set();
        for (let i = 0; i < 200; i += 1) {
          const text = suggest([]);
          assert.equal(text.split(" ").length, 6);
          assert.ok(text.split(" ").every((word) => words.includes(word)));
          assert.equal(problem(text, []), "");
          seen.add(text);
        }
        assert.equal(seen.size, 200);
        """)

    def test_suggestion_uses_the_secure_random_source(self):
        source = (STATIC / "passphrase.js").read_text(encoding="utf-8")
        self.assertIn("getRandomValues", source)
        self.assertNotIn("Math.random", source)


STORAGE = """
const storage = { data: {}, getItem(key) { return this.data[key] ?? null; }, setItem(key, value) { this.data[key] = value; } };
const swap = (server, jwk) => { server.members = [server.members[0], person(2, "Mara", jwk), server.members[2]]; };
"""


class KeyChangeTests(SimpleTestCase):
    def test_replaced_key_blocks_even_after_reopening_the_page(self):
        run_chat(
            STORAGE
            + """
        const server = newServer({ storage }); await page(server);
        swap(server, await newKey());
        const chat = await page(server);
        chat.input.value = "vertraulich";
        for (let i = 0; i < 3; i += 1) await chat.send();
        assert.equal(chat.calls.posts, 0);
        assert.equal(chat.input.value, "vertraulich");
        const root = chat.document.querySelector();
        assert.equal(root.querySelector("[data-key-changed]").hidden, false);
        const [row] = root.querySelector("[data-key-changed-list]").children;
        assert.equal(row.children[0].textContent, "Mara");
        const buttons = row.children.filter((node) => node.handlers.click);
        assert.equal(buttons.length, 2);
        await buttons[1].fire("click");
        await chat.send();
        assert.equal(chat.calls.posts, 1);
        assert.match(root.querySelector("[data-key-replaced-names]").textContent, /Mara/);
        """
        )

    def test_confirmed_key_needs_a_new_confirmation(self):
        run_chat(
            STORAGE
            + """
        const server = newServer({ storage }); const first = await page(server);
        const row = first.part("members").children[1];
        await row.children.at(-1).fire("click");
        assert.match(first.part("members").children[1].children.at(-1).textContent, /bestätigt/);
        swap(server, await newKey());
        const chat = await page(server);
        const [changed] = chat.document.querySelector().querySelector("[data-key-changed-list]").children;
        const buttons = changed.children.filter((node) => node.handlers.click);
        assert.equal(buttons.length, 1);
        chat.input.value = "x";
        await chat.send();
        assert.equal(chat.calls.posts, 0);
        await buttons[0].fire("click");
        await chat.send();
        assert.equal(chat.calls.posts, 1);
        """
        )

    def test_memory_is_separate_per_account_and_holds_no_content(self):
        run_chat(
            STORAGE
            + """
        const server = newServer({ storage }); const chat = await page(server);
        chat.input.value = "geheimer Text";
        await chat.send();
        assert.deepEqual(Object.keys(storage.data), ["staffeta-chat-trust-1"]);
        const text = JSON.stringify(storage.data);
        for (const word of ["geheimer", "Mara", own.x, other.x]) assert.ok(!text.includes(word), word);
        """
        )

    def test_new_reader_is_still_unseen_on_the_next_visit(self):
        run_chat(
            STORAGE
            + """
        const server = newServer({ storage }); await page(server);
        server.members = [...server.members, person(4, "Neu", other)];
        const chat = await page(server);
        assert.match(chat.part("missing").textContent, /Neu dabei.*Neu/);
        chat.input.value = "x";
        await chat.send();
        assert.equal(chat.calls.posts, 0);
        await chat.send();
        assert.equal(chat.calls.posts, 1);
        assert.doesNotMatch((await page(server)).part("missing").textContent, /Neu dabei/);
        """
        )

    def test_private_chat_accepts_exactly_two_people(self):
        run_chat("""
        const two = [person(1, "Ich", own), person(2, "Mara", other)];
        const chat = await page(newServer({ members: two, dataset: { room: "", peerId: "2" } }));
        assert.equal(chat.part("open").hidden, false);
        assert.match(chat.part("recipients").textContent, /Geht an: Mara$/);
        // Der erste Schlüssel gilt, aber nicht stillschweigend.
        assert.match(chat.part("missing").textContent, /noch nicht verglichen: Mara/);
        await chat.part("members").children[1].children.at(-1).fire("click");
        assert.equal(chat.part("missing").textContent, "");
        for (const members of [[...two, person(3, "Dritter", other)], [two[0], person(3, "Falsch", other)]]) {
          const bad = await page(newServer({ members, dataset: { room: "", peerId: "2" } }));
          assert.equal(bad.part("open").hidden, true);
          assert.match(bad.part("status").textContent, /andere Personen/);
          bad.input.value = "x";
          await bad.send();
          assert.equal(bad.calls.posts, 0);
        }
        """)

    def test_short_old_passphrase_is_named_after_unlocking(self):
        run_chat("""
        for (const [short, expected] of [[true, /Passphrase ist kurz/], [false, /^$/]]) {
          const chat = await page(newServer({ storedKey: null, short }));
          await chat.part("unlock").fire("click");
          assert.equal(chat.part("open").hidden, false);
          assert.match(chat.part("status").textContent, expected);
        }
        """)

    def test_second_entry_for_the_own_account_stops_the_chat(self):
        run_chat("""
        const foreign = await newKey();
        for (const id of [1, "1", 2, "2"]) {
          const server = newServer();
          const chat = await page(server);
          server.members = [...server.members, person(id, "Ich", foreign)];
          chat.input.value = "vertraulich";
          await chat.send();
          assert.equal(chat.calls.posts, 0, String(id));
          assert.equal(chat.part("open").hidden, true);
        }
        """)

    def test_station_line_is_short_and_groups_name_everyone(self):
        run_chat("""
        const members = [person(1, "Ich", own)];
        for (let id = 2; id < 10; id += 1) members.push(person(id, `P${id}`, other));
        const station = await page(newServer({ members, dataset: { maxNames: "5" } }));
        assert.equal(station.part("recipients").textContent, "Geht an: P2, P3, P4, P5, P6 und 3 weitere (Liste unten)");
        const group = await page(newServer({ members, dataset: { room: "group:1" } }));
        assert.match(group.part("recipients").textContent, /P8, P9$/);
        """)


class QrTests(SimpleTestCase):
    def test_code_has_the_expected_shape(self):
        run_node("""
        const { matrix } = load("key_qr.js");
        const code = matrix("0123abcd 4567ef01 89abcdef 01234567");
        assert.equal(code.length, 29);
        for (const [top, left] of [[0, 0], [0, 22], [22, 0]]) {
          for (let i = 0; i < 7; i += 1) assert.ok(code[top][left + i] && code[top + 6][left + i]);
          assert.ok(!code[top + 1][left + 1] && code[top + 3][left + 3]);
        }
        assert.notDeepEqual(code, matrix("1123abcd 4567ef01 89abcdef 01234567"));
        """)


class UnlockedKeyTests(SimpleTestCase):
    def test_session_storage_alone_never_holds_the_private_key(self):
        """Der Browser schreibt sessionStorage auf die Festplatte und löscht dort nicht sofort."""
        source = (STATIC / "app.js").read_text(encoding="utf-8")
        start = source.index("  // --- Entsperrter Schlüssel ---")
        block = source[start : source.index("  // --- Ende entsperrter Schlüssel ---")]
        self.assertEqual(source.count("sessionStorage.setItem"), block.count("sessionStorage.setItem"))
        run_node(
            """
        const written = [];
        const data = {};
        globalThis.sessionStorage = {
          getItem: (key) => data[key] ?? null, removeItem: (key) => { delete data[key]; },
          setItem: (key, value) => { data[key] = value; written.push(value); },
        };
        window.name = "";
        const SESSION_KEY = "k"; const te = new TextEncoder(); const td = new TextDecoder();
        const bytesToB64url = (bytes) => Buffer.from(bytes).toString("base64url");
        const b64urlToBytes = (text) => new Uint8Array(Buffer.from(text, "base64url"));
        """
            + block
            + """
        const jwk = { kty: "EC", crv: "P-256", x: "xx", y: "yy", d: "privater-teil-privater-teil" };
        storeKey(jwk);
        assert.deepEqual(loadSessionPrivateJwk(), jwk);
        storeKey(jwk);
        assert.notEqual(written[0], written[1]);
        const all = written.map((text) => Buffer.from(text, "base64url").toString("latin1")).join() + written.join();
        assert.ok(!all.includes(jwk.d) && !all.includes("kty"));
        forgetKey();
        assert.equal(window.name, "");
        assert.equal(loadSessionPrivateJwk(), null);
        // Anderes Fenster ohne zweite Hälfte, oder Klartext aus einer früheren Version: gesperrt und gelöscht.
        for (const old of [written[1], JSON.stringify(jwk)]) {
          data.k = old;
          assert.equal(loadSessionPrivateJwk(), null);
          assert.equal(data.k, undefined);
        }
        window.name = "fremd";
        forgetKey();
        assert.equal(window.name, "fremd");
        """
        )
