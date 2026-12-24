"""Bilder und Videos im Web-Chat (docs/adr/0003-chat-medien-und-push.md).

Prüft Anzeige nur bei eingeschaltetem Wachenschalter, die eng begrenzte CSP und
``core/static/core/chat_media.js`` über Node: Klartext, Verschlüsselung, MP4.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase
from django.urls import reverse

from .test_secure_verhalten import SecureBase

STATIC = Path(settings.BASE_DIR) / "core" / "static" / "core"
SCRIPT_PATH = STATIC / "chat_media.js"

NODE_HELPERS = """
const assert = require("node:assert/strict");
const m = require(process.argv[1]);
const u8 = (...n) => Uint8Array.from(n);
const u32 = (n) => u8(n >>> 24, n >>> 16, n >>> 8, n);
const str = (s) => Uint8Array.from(Buffer.from(s, "latin1"));
const cat = (...parts) => Uint8Array.from(parts.flatMap((p) => [...p]));
const box = (type, ...parts) => { const b = cat(...parts); return cat(u32(b.length + 8), str(type), b); };
const JPEG = cat(u8(0xff, 0xd8, 0xff, 0xe0, 0, 4, 0, 0, 0xff, 0xc0, 0, 11, 8, 2, 88, 3, 32, 1, 1, 17, 0), str("rest"));
const base = {
  id: "0b0f7c1e-1111-4222-8333-444455556666", kind: "image", mime: "image/jpeg", size: 100, width: 800, height: 600,
  duration_ms: null, key: "A".repeat(43), nonce: "A".repeat(16), sha256: "a".repeat(64),
};
const video = { ...base, kind: "video", mime: "video/mp4", duration_ms: 1000 };
const wrap = (item, extra) => JSON.stringify({ staffeta: 1, text: "Hallo", media: [item], ...extra });

function mp4(o = {}) {
  const dates = cat(u32(0), u32(0xaabbccdd), u32(0xaabbccdd));
  const mvhd = box("mvhd", dates, u32(1000), u32(o.ms ?? 2000), new Uint8Array(80));
  const matrix = o.rotated ? [0, 0x10000, 0] : [0x10000, 0, 0];
  const tkhd = box("tkhd", dates, u32(1), u32(0), u32(2000), new Uint8Array(16),
    ...matrix.map(u32), new Uint8Array(24), u32(640 << 16), u32(360 << 16));
  const trak = (handler, codec) => box("trak", tkhd, box("udta", str("GPSTRAK")), box("mdia",
    box("mdhd", dates, u32(1000), u32(o.ms ?? 2000), u32(0)),
    box("hdlr", new Uint8Array(8), str(handler), new Uint8Array(12), str("Geraetename\\0")),
    box("minf", box("vmhd", new Uint8Array(12)), box("stbl", box("stsd", u32(0), u32(1), box(codec, new Uint8Array(20))),
      box("stco", u32(0), u32(1), u32(777))))));
  return cat(
    box("ftyp", str(o.brand ?? "isom"), u32(0)),
    box("moov", mvhd, trak("vide", o.codec ?? "avc1"), ...(o.extra ? [trak(...o.extra)] : []),
      box("udta", box("\\u00a9xyz", str("+52.5200+013.4050/"))), box("meta", str("GPSMETA"))),
    box("uuid", str("GPSXMP")),
    box("mdat", str("bilddaten")),
  );
}
"""


def run_node(code: str) -> None:
    program = f"{NODE_HELPERS}\n(async () => {{\n{code}\n}})().catch((e) => {{ console.error(e); process.exit(1); }});"
    result = subprocess.run(
        ["node", "-e", program, str(SCRIPT_PATH)],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    if result.returncode != 0:
        raise AssertionError(result.stderr or result.stdout)


class ChatMediaScriptTests(SimpleTestCase):
    def test_no_html_sinks(self):
        source = SCRIPT_PATH.read_text(encoding="utf-8")
        for forbidden in (r"\.(inner|outer)HTML\b", r"insertAdjacentHTML", r"document\.write", r"\beval\s*\("):
            with self.subTest(forbidden):
                self.assertIsNone(re.search(forbidden, source))

    def test_valid_message_is_parsed(self):
        run_node("""
        const image = m.parsePlaintext(wrap(base));
        assert.equal(image.text, "Hallo");
        assert.equal(image.media.kind, "image");
        assert.equal(image.media.key.length, 32);
        assert.equal(m.parsePlaintext(wrap(video)).media.durationMs, 1000);
        """)

    def test_text_that_only_looks_like_json_stays_text(self):
        run_node("""
        for (const plain of [
          "Hallo", "", "{", "{}", "[]", "null", '{"text":"x"}', '{"staffeta":1}', '{"staffeta":1,"text":"x"}',
          '{"staffeta":1,"text":"x","media":[]}', '{"staffeta":1,"text":"x","media":{}}', " " + wrap(base),
          '{"staffeta":1,"text":{"a":1},"media":[{}]}', wrap(base, { staffeta: 2 }), wrap(base, { staffeta: "1" }),
          wrap(base, { staffeta: true }), wrap(base, { media: [base, base] }), '<img src=x onerror="alert(1)">',
        ]) {
          assert.deepEqual(m.parsePlaintext(plain), { text: plain, hasMedia: false, media: null });
        }
        """)

    def test_invalid_file_details_are_rejected(self):
        run_node("""
        const bad = [
          { id: "../../abmelden" }, { id: base.id.toUpperCase() }, { id: base.id + "/x" }, { id: 7 },
          { kind: "svg" }, { kind: "constructor" }, { kind: "__proto__" }, { kind: ["image"] },
          { mime: "image/svg+xml" }, { mime: "text/html" }, { mime: "video/mp4" },
          { size: 0 }, { size: -1 }, { size: 1.5 }, { size: "100" }, { size: 1024 * 1024 + 1 },
          { width: 0 }, { width: 4097 }, { width: "800" }, { height: null }, { height: 1e9 }, { duration_ms: 5 },
          { key: "A".repeat(42) }, { key: "A".repeat(42) + "B" }, { key: "A".repeat(42) + "+" }, { key: null },
          { nonce: "A".repeat(15) }, { nonce: "A".repeat(20) },
          { sha256: "A".repeat(64) }, { sha256: "a".repeat(63) }, { sha256: undefined },
        ];
        for (const patch of bad) {
          const result = m.parsePlaintext(wrap({ ...base, ...patch }));
          assert.equal(result.hasMedia, true);
          assert.equal(result.media, null, JSON.stringify(patch));
        }
        for (const patch of [{ duration_ms: null }, { duration_ms: 31001 }, { duration_ms: 0 }, { mime: "image/jpeg" },
          { size: 8 * 1024 * 1024 + 1 }]) {
          assert.equal(m.parsePlaintext(wrap({ ...video, ...patch })).media, null, JSON.stringify(patch));
        }
        for (const item of [null, 1, "x", []]) assert.equal(m.parsePlaintext(wrap(item)).media, null);
        assert.ok(m.parsePlaintext(wrap({ ...video, size: 8 * 1024 * 1024, duration_ms: 31000 })).media);
        """)

    def test_encryption_round_trip_and_tampering(self):
        run_node("""
        const secret = await m.encryptBytes(JPEG);
        const other = await m.encryptBytes(JPEG);
        assert.notEqual(secret.key, other.key);
        assert.notEqual(secret.nonce, other.nonce);
        assert.equal(secret.cipher.length, JPEG.length + 16);
        const item = { ...base, size: JPEG.length, key: secret.key, nonce: secret.nonce, sha256: secret.sha256 };
        const media = (patch) => m.parsePlaintext(wrap({ ...item, ...patch })).media;
        assert.deepEqual(await m.decryptBytes(secret.cipher, media({})), JPEG);
        const flipped = Uint8Array.from(secret.cipher); flipped[3] ^= 1;
        await assert.rejects(m.decryptBytes(flipped, media({})));
        await assert.rejects(m.decryptBytes(secret.cipher.slice(1), media({})), /size/);
        await assert.rejects(m.decryptBytes(secret.cipher, media({ size: JPEG.length + 1 })), /size/);
        await assert.rejects(m.decryptBytes(secret.cipher, media({ sha256: "0".repeat(64) })), /content/);
        await assert.rejects(m.decryptBytes(secret.cipher, media({ key: other.key })));
        await assert.rejects(
          m.decryptBytes(secret.cipher, media({ kind: "video", mime: "video/mp4", duration_ms: 1 })), /content/);
        // AAD laut ADR-0003, unabhängig nachgerechnet.
        const crypto = require("node:crypto");
        const plain = (aad) => {
          const d = crypto.createDecipheriv("aes-256-gcm", Buffer.from(secret.key, "base64url"), Buffer.from(secret.nonce, "base64url"));
          d.setAAD(Buffer.from(aad)); d.setAuthTag(secret.cipher.slice(-16));
          return Buffer.concat([d.update(secret.cipher.slice(0, -16)), d.final()]);
        };
        assert.deepEqual(Uint8Array.from(plain("staffeta-chat-media-v1")), JPEG);
        assert.throws(() => plain("anders"));
        """)

    def test_wrong_content_is_never_shown(self):
        run_node("""
        const huge = Uint8Array.from(JPEG); huge[13] = 0xff;
        for (const bytes of [str("<svg xmlns='http://www.w3.org/2000/svg'/>"), str("GIF89a............"), huge, JPEG.slice(0, 8)]) {
          const s = await m.encryptBytes(bytes);
          const media = m.parsePlaintext(wrap({ ...base, size: bytes.length, key: s.key, nonce: s.nonce, sha256: s.sha256 })).media;
          await assert.rejects(m.decryptBytes(s.cipher, media), /content/);
        }
        """)

    def test_mp4_loses_metadata_but_keeps_offsets(self):
        run_node("""
        const source = mp4();
        const clean = m.cleanMp4(source.buffer);
        const text = Buffer.from(clean.bytes).toString("latin1");
        for (const secret of ["+52.5200", "GPSMETA", "GPSTRAK", "GPSXMP", "Geraetename", "\\xaa\\xbb\\xcc\\xdd"]) {
          assert.ok(Buffer.from(source).toString("latin1").includes(secret));
          assert.ok(!text.includes(secret), secret);
        }
        assert.equal(clean.bytes.length, source.length);
        assert.equal(text.indexOf("bilddaten"), Buffer.from(source).toString("latin1").indexOf("bilddaten"));
        assert.deepEqual([clean.width, clean.height, clean.durationMs], [640, 360, 2000]);
        const turned = m.cleanMp4(mp4({ rotated: true }).buffer);
        assert.deepEqual([turned.width, turned.height], [360, 640]);
        assert.ok(m.cleanMp4(mp4({ extra: ["soun", "mp4a"] }).buffer));
        assert.equal(m.cleanMp4(mp4({ ms: 31000 }).buffer).durationMs, 31000);
        """)

    def test_unsuitable_mp4_is_rejected(self):
        run_node("""
        for (const options of [
          { codec: "hvc1" }, { codec: "hev1" }, { codec: "av01" }, { brand: "qt  " }, { ms: 0 },
          { extra: ["soun", "Opus"] }, { extra: ["meta", "mebx"] }, { extra: ["vide", "avc1"] },
        ]) {
          assert.throws(() => m.cleanMp4(mp4(options).buffer), /mp4/, JSON.stringify(options));
        }
        for (const bytes of [new Uint8Array(0), str("kein Video"), mp4().slice(0, -3), mp4().slice(0, 60), JPEG]) {
          assert.throws(() => m.cleanMp4(bytes.slice().buffer), /mp4/);
        }
        """)


class ChatMediaPageTests(SecureBase):
    def setUp(self):
        super().setUp()
        self._identity(self.alex)
        self._identity(self.mara)
        self.conversation = self._conversation(self.alex, self.mara)
        self.thread_url = reverse("private_chat_thread", args=[self.conversation.pk])

    def _switch(self, value):
        self.station.chat_media_enabled = value
        self.station.save(update_fields=["chat_media_enabled"])

    def _csp(self, response):
        parts = response["Content-Security-Policy"].split("; ")
        return dict(part.split(" ", 1) for part in parts)

    def test_switch_off_shows_no_file_button_and_keeps_strict_csp(self):
        response = self.client.get(self.thread_url)
        html = response.content.decode()
        self.assertNotIn("data-media-", html)
        # Das Skript bleibt: Es zeigt den Text alter Nachrichten mit Datei.
        self.assertIn("core/chat_media.js", html)
        self.assertNotIn("blob:", response["Content-Security-Policy"])

    def test_switch_on_shows_file_button_with_hint(self):
        self._switch(True)
        html = self.client.get(self.thread_url).content.decode()
        self.assertIn(f'data-media-url="{reverse("chat_media_upload")}"', html)
        self.assertIn(f'data-media-scope="private:{self.conversation.pk}"', html)
        self.assertIn("Keine Patienten- oder Einsatzfotos", html)
        self.assertIn("data-media-notice", html)
        self.assertLess(html.index("core/chat_media.js"), html.index("core/app.js"))

    def test_scope_id_is_not_localised(self):
        from .models import PrivateConversation

        self._switch(True)
        low, high = sorted((self.alex.id, self.lead.id))
        big = PrivateConversation.objects.create(pk=1234567, station=self.station, user_low_id=low, user_high_id=high)
        html = self.client.get(reverse("private_chat_thread", args=[big.pk])).content.decode()
        self.assertIn('data-media-scope="private:1234567"', html)

    def test_download_address_matches_what_the_script_builds(self):
        media_id = "0b0f7c1e-1111-4222-8333-444455556666"
        self.assertEqual(reverse("chat_media_download", args=[media_id]), f"{reverse('chat_media_upload')}{media_id}/")

    def test_csp_allows_blob_only_in_the_chat(self):
        self._switch(True)
        csp = self._csp(self.client.get(self.thread_url))
        self.assertEqual(csp["img-src"], "'self' data: blob:")
        self.assertEqual(csp["media-src"], "'self' blob:")
        self.assertEqual(csp["script-src"], "'self'")
        self.assertEqual(csp["default-src"], "'self'")
        for name in ("private_chat_home", "secure_mail_inbox", "dashboard", "more"):
            with self.subTest(name):
                other = self.client.get(reverse(name))["Content-Security-Policy"]
                self.assertNotIn("blob:", other)
                self.assertNotIn("media-src", other)

    def test_csp_is_never_unsafe(self):
        self._switch(True)
        self.assertNotIn("unsafe", self.client.get(self.thread_url)["Content-Security-Policy"])

    def test_foreign_person_gets_neither_page_nor_csp(self):
        self._switch(True)
        response = self._client_for(self.lead).get(self.thread_url)
        self.assertEqual(response.status_code, 404)
        self.assertNotContains(response, "data-media-url", status_code=404)

    def test_station_chat_uses_station_scope_only_when_switched_on(self):
        self._switch(True)
        self.assertContains(self.client.get(reverse("chat")), 'data-media-scope="station"')
        self._switch(False)
        self.assertNotContains(self.client.get(reverse("chat")), "data-media-")
