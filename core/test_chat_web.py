"""Wachenchat und Gruppen im Web: Rechte, Empfänger, Nachladen und Grenzen des Browsers.

Die Verschlüsselung selbst läuft im Browser; der Server sieht hier Umschläge aus
``make_envelope``. Rechte müssen denen der Token-API entsprechen
(``core/chat_service.py``).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.db import connection
from django.template.loader import render_to_string
from django.test import Client, SimpleTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from .chat_backgrounds import CHAT_BACKGROUNDS, background_files
from .models import (
    AuditEvent,
    ChatGroup,
    ChatGroupMember,
    ChatMessage,
    ChatReport,
    GroupMessage,
    Membership,
    PrivateConversation,
    UserProfile,
)
from .terminal import BACKGROUND_PATHS, SESSION_LAST_SEEN
from .terminal_models import StationTerminalCode
from .test_chat_api import ChatApiBase, make_envelope
from .test_terminal import TerminalTestCase

STATIC = Path(settings.BASE_DIR) / "core" / "static" / "core"
TEMPLATES = Path(settings.BASE_DIR) / "templates" / "core"


class WebChatBase(ChatApiBase):
    def setUp(self):
        super().setUp()
        self.timo = self._member("timo@example.org", "Timo", self.station, Membership.Role.MEMBER)
        self.auditor = self._member("audit@example.org", "Audit", self.station, Membership.Role.AUDITOR)
        for user in (self.alex, self.mara, self.timo, self.foreign):
            self._identity(user)
        # Mara legt an, Timo ist Mitglied; Alex ist Master-Admin, aber nicht dabei.
        self.group = ChatGroup.objects.create(station=self.station, name="Frühschicht", created_by=self.mara)
        for user in (self.mara, self.timo):
            ChatGroupMember.objects.create(group=self.group, user=user)
        self.thread = reverse("chat_group_thread", args=[self.group.pk])
        self.updates = reverse("chat_group_updates", args=[self.group.pk])
        self.members = reverse("chat_group_members", args=[self.group.pk])

    def web(self, user) -> Client:
        client = Client()
        client.force_login(user)
        return client

    def send(self, user, url, recipients, client=None):
        return (client or self.web(user)).post(
            url, json.dumps(make_envelope([person.pk for person in recipients])), content_type="application/json"
        )

    def member_names(self):
        return set(self.group.members.values_list("user__first_name", flat=True))


class GroupRightsTests(WebChatBase):
    def test_only_members_reach_a_group(self):
        for user, expected in ((self.mara, 200), (self.timo, 200), (self.alex, 404), (self.foreign, 404)):
            client = self.web(user)
            for url in (self.thread, self.updates, self.members):
                with self.subTest(user=user.first_name, url=url):
                    self.assertEqual(client.get(url).status_code, expected)
        self.assertEqual(self.send(self.alex, self.thread, [self.mara, self.timo]).status_code, 404)
        self.assertFalse(GroupMessage.objects.exists())

    def test_overview_lists_own_groups_only(self):
        url = reverse("chat_groups")
        self.assertContains(self.web(self.timo).get(url), "Frühschicht")
        for user in (self.alex, self.foreign):
            self.assertNotContains(self.web(user).get(url), "Frühschicht")

    def test_removed_member_loses_access_at_once(self):
        timo = self.web(self.timo)
        self.assertEqual(self.send(self.timo, self.thread, [self.mara, self.timo], timo).status_code, 200)
        self.web(self.mara).post(self.members, {"remove": self.timo.pk})
        self.assertEqual(self.member_names(), {"Mara"})
        for url in (self.thread, self.updates, self.members):
            self.assertEqual(timo.get(url).status_code, 404)
        self.assertEqual(self.send(self.timo, self.thread, [self.mara, self.timo], timo).status_code, 404)
        # Ein veralteter Umschlag für die entfernte Person wird nicht gespeichert.
        response = self.send(self.mara, self.thread, [self.mara, self.timo])
        self.assertEqual(set(GroupMessage.objects.get(pk=response.json()["id"]).key_wraps), {str(self.mara.pk)})

    def test_lost_station_membership_ends_group_access(self):
        Membership.objects.filter(user=self.timo).update(is_active=False)
        self.assertNotEqual(self.web(self.timo).get(self.updates).status_code, 200)

    def test_new_member_gets_no_wrap_for_older_messages(self):
        self.send(self.mara, self.thread, [self.mara, self.timo])
        self.web(self.mara).post(self.members, {"add": self.alex.pk})
        rows = self.web(self.alex).get(self.updates).json()["results"]
        self.assertEqual([row["wrap"] for row in rows], [None])
        self.assertContains(self.web(self.mara).get(self.members), "Neue Mitglieder können ältere Nachrichten nicht")

    def test_create_uses_station_people_only(self):
        client, url = self.web(self.timo), reverse("chat_groups")
        for data in (
            {"name": " "},
            {"name": "x" * 121},
            {"name": "A", "member_ids": [self.foreign.pk]},
            {"name": "A", "member_ids": ["abc"]},
            {"name": "A", "member_ids": [self.auditor.pk]},
        ):
            with self.subTest(data=data):
                self.assertEqual(client.post(url, data).status_code, 400)
        self.assertEqual(ChatGroup.objects.count(), 1)
        response = client.post(url, {"name": " Nacht ", "member_ids": [self.alex.pk]})
        group = ChatGroup.objects.get(name="Nacht")
        self.assertRedirects(response, reverse("chat_group_thread", args=[group.pk]))
        self.assertEqual(set(group.members.values_list("user_id", flat=True)), {self.timo.pk, self.alex.pk})
        event = AuditEvent.objects.get(action="chat_group.created")
        self.assertNotIn("Nacht", json.dumps(event.metadata))

    def test_only_creator_or_admin_member_manages(self):
        timo = self.web(self.timo)
        for data in (
            {"add": self.alex.pk},
            {"remove": self.mara.pk},
            {"remove": [self.timo.pk, self.mara.pk]},
            {"add": self.alex.pk, "remove": self.timo.pk},
            {},
        ):
            with self.subTest(data=data):
                timo.post(self.members, data)
                self.assertEqual(self.member_names(), {"Mara", "Timo"})
        self.assertNotContains(timo.get(self.members), 'name="add"')
        self.web(self.mara).post(self.members, {"add": [self.alex.pk]})
        self.web(self.alex).post(self.members, {"remove": [self.timo.pk]})
        self.assertEqual(self.member_names(), {"Mara", "Alex"})
        self.web(self.mara).post(self.members, {"add": [self.foreign.pk]})
        self.assertEqual(self.member_names(), {"Mara", "Alex"})

    def test_leave_and_creator_stays(self):
        response = self.web(self.timo).post(self.members, {"remove": self.timo.pk})
        self.assertRedirects(response, reverse("chat_groups"))
        self.web(self.mara).post(self.members, {"remove": self.mara.pk})
        self.assertEqual(self.member_names(), {"Mara"})

    def test_api_has_the_same_leave_rule(self):
        raw = self._token(self.timo)
        url = reverse("api_v1_chat_group_members", args=[self.group.pk])
        for payload in ({"add": []}, {}, {"remove": [self.mara.pk]}, {"add": [self.alex.pk], "remove": [self.timo.pk]}):
            with self.subTest(payload=payload):
                self.assertEqual(self._post_json(url, raw, payload).status_code, 403)
        self.assertEqual(self._post_json(url, raw, {"remove": [self.timo.pk]}).status_code, 200)
        self.assertEqual(self._post_json(url, raw, {"remove": [self.timo.pk]}).status_code, 404)

    def test_overview_query_count_does_not_grow(self):
        client, url = self.web(self.mara), reverse("chat_groups")
        client.get(url)
        with CaptureQueriesContext(connection) as first:
            client.get(url)
        for number in range(5):
            group = ChatGroup.objects.create(station=self.station, name=f"G{number}", created_by=self.mara)
            ChatGroupMember.objects.create(group=group, user=self.mara)
        with self.assertNumQueries(len(first)):
            client.get(url)


class GateTests(WebChatBase):
    def urls(self):
        return (
            reverse("chat"),
            reverse("chat_updates"),
            reverse("chat_groups"),
            self.thread,
            self.updates,
            self.members,
        )

    def test_disabled_module(self):
        type(self.station).objects.filter(pk=self.station.pk).update(chat_enabled=False)
        client = self.web(self.mara)
        for url in self.urls():
            with self.subTest(url=url):
                self.assertNotEqual(client.get(url).status_code, 200)
        self.assertNotEqual(self.send(self.mara, self.thread, [self.mara, self.timo]).status_code, 200)
        self.assertFalse(GroupMessage.objects.exists())

    def test_auditor_and_anonymous(self):
        ChatGroupMember.objects.create(group=self.group, user=self.auditor)
        client = self.web(self.auditor)
        for url in self.urls():
            with self.subTest(url=url):
                self.assertEqual(client.get(url).status_code, 403)
                self.assertEqual(Client().get(url).status_code, 302)

    def test_csrf_is_required(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.mara)
        payload = json.dumps(make_envelope([self.mara.pk, self.timo.pk]))
        for url in (reverse("chat"), self.thread):
            self.assertEqual(client.post(url, payload, content_type="application/json").status_code, 403)
        self.assertEqual(client.post(self.members, {"remove": self.timo.pk}).status_code, 403)
        self.assertEqual(client.post(reverse("chat_groups"), {"name": "A"}).status_code, 403)
        self.assertEqual(self.member_names(), {"Mara", "Timo"})
        client.get(reverse("chat"))
        token = client.cookies[settings.CSRF_COOKIE_NAME].value
        response = client.post(self.thread, payload, content_type="application/json", headers={"X-CSRFToken": token})
        self.assertEqual(response.status_code, 200)

    def test_no_store_and_csp(self):
        type(self.station).objects.filter(pk=self.station.pk).update(chat_media_enabled=True)
        client = self.web(self.mara)
        for url in self.urls():
            with self.subTest(url=url):
                response = client.get(url)
                self.assertIn("no-store", response["Cache-Control"])
                self.assertNotIn("unsafe", response["Content-Security-Policy"])
        self.assertIn("media-src 'self' blob:", client.get(self.thread)["Content-Security-Policy"])
        self.assertNotIn("blob:", client.get(self.members)["Content-Security-Policy"])

    def test_service_account_of_the_terminal_is_no_recipient(self):
        service = User.objects.create_user("wachenterminal-1", first_name="Wachenterminal")
        Membership.objects.create(user=service, station=self.station, role=Membership.Role.MEMBER)
        StationTerminalCode.objects.create(station=self.station, service_user=service)
        members = json.loads(self.web(self.mara).get(reverse("chat")).context["members_json"])
        self.assertEqual({row["label"] for row in members}, {"Alex", "Mara", "Timo"})
        self.assertNotContains(self.web(self.mara).get(reverse("chat_groups")), "Wachenterminal")


class UpdatesTests(WebChatBase):
    def test_new_and_hidden_messages(self):
        for _ in range(3):
            self.send(self.mara, reverse("chat"), [self.alex, self.mara, self.timo])
        first, second, third = ChatMessage.objects.order_by("pk").values_list("pk", flat=True)
        client, url = self.web(self.timo), reverse("chat_updates")
        data = client.get(url, {"nach": first}).json()
        self.assertEqual([row["id"] for row in data["results"]], [second, third])
        self.assertEqual(data["context"], f"{self.station.pk}:{self.timo.pk}")
        self.assertEqual({row["label"] for row in data["members"]}, {"Alex", "Mara", "Timo"})

        hide = reverse("chat_hide", args=[second])
        body = {"data": "{}", "content_type": "application/json"}
        self.assertEqual(client.post(hide, **body).status_code, 403)
        self.assertEqual(self.web(self.alex).post(hide, **body).json(), {"ok": True})
        data = client.get(url, {"nach": third}).json()
        self.assertEqual(data["results"], [])
        self.assertEqual(sorted(data["ids"]), [first, third])

    def test_reload_reads_no_pictures_and_stays_constant(self):
        UserProfile.objects.update_or_create(user=self.mara, defaults={"avatar": b"bild"})
        UserProfile.objects.update_or_create(user=self.alex, defaults={"avatar": b""})
        UserProfile.objects.update_or_create(user=self.timo, defaults={"avatar": None})
        client, url, everyone = self.web(self.timo), reverse("chat_updates"), [self.alex, self.mara, self.timo]
        for user in everyone:
            self.send(user, reverse("chat"), everyone)
        client.get(url)
        with CaptureQueriesContext(connection) as first:
            rows = client.get(url).json()["results"]
        self.assertEqual(
            {row["author_name"]: row["has_avatar"] for row in rows}, {"Alex": False, "Mara": True, "Timo": False}
        )
        count, selected = len(first), [query["sql"].split(" FROM ")[0] for query in first.captured_queries]
        self.assertFalse([sql for sql in selected if '"avatar"' in sql])
        for _ in range(5):
            self.send(self.mara, reverse("chat"), everyone)
        with self.assertNumQueries(count):
            client.get(url)

    def test_bad_cursor_is_harmless(self):
        self.send(self.mara, reverse("chat"), [self.alex, self.mara, self.timo])
        client = self.web(self.mara)
        for value in ("", "-1", "abc", "²", "9" * 30, "1.5"):
            with self.subTest(value=value):
                response = client.get(reverse("chat_updates"), {"nach": value})
                self.assertEqual((response.status_code, len(response.json()["results"])), (200, 1))
        self.assertEqual(client.get(reverse("chat_updates"), {"nach": "9" * 19}).json()["results"], [])

    def test_stations_and_conversations_do_not_mix(self):
        self.send(self.foreign, reverse("chat"), [self.foreign])
        self.send(self.mara, self.thread, [self.mara, self.timo])
        self.assertEqual(self.web(self.mara).get(reverse("chat_updates")).json()["ids"], [])
        conversation = PrivateConversation.objects.create(station=self.station, user_low=self.alex, user_high=self.mara)
        url = reverse("private_chat_updates", args=[conversation.pk])
        self.assertEqual(self.web(self.mara).get(url).json()["ids"], [])
        for user in (self.timo, self.foreign):
            self.assertEqual(self.web(user).get(url).status_code, 404)


class PlusTests(WebChatBase):
    """Stand, Übersicht und Aktionen im Web (ADR-0005); die Regeln selbst prüft ``test_chat_plus``."""

    def setUp(self):
        super().setUp()
        self.group_scope = f"group:{self.group.pk}"
        self.conversation = PrivateConversation.objects.create(
            station=self.station, user_low=self.alex, user_high=self.mara
        )
        self.everyone = [self.alex, self.mara, self.timo]

    def written(self, user, url=None, recipients=None):
        return self.send(user, url or reverse("chat"), recipients or self.everyone).json()["id"]

    def act(self, user, name, client=None, **body):
        return (client or self.web(user)).post(reverse(name), json.dumps(body), content_type="application/json")

    def state(self, user, scope="station"):
        return self.web(user).get(reverse("chat_state"), {"scope": scope})

    def test_only_readers_reach_a_thread(self):
        pk = self.written(self.mara, self.thread, [self.mara, self.timo])
        body = {"scope": self.group_scope, "message_id": pk}
        for user in (self.alex, self.foreign):
            for scope in (self.group_scope, "group:999999"):
                with self.subTest(user=user.first_name, scope=scope):
                    self.assertEqual(self.state(user, scope).status_code, 404)
                    for name in ("chat_read", "chat_delete", "chat_report"):
                        response = self.act(user, name, **{**body, "scope": scope}, reason="other")
                        self.assertEqual(response.status_code, 404)
        self.assertFalse(GroupMessage.objects.get(pk=pk).is_hidden)
        self.assertFalse(ChatReport.objects.exists())
        self.assertEqual(self.act(self.mara, "chat_block", user_id=self.foreign.pk, blocked=True).status_code, 404)

    def test_rights_module_method_and_csrf(self):
        reads, actions = (
            ("chat_list", "chat_overview", "chat_state"),
            ("chat_read", "chat_delete", "chat_report", "chat_block"),
        )
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.mara)
        for name in actions:
            with self.subTest(name):
                self.assertEqual(self.act(self.auditor, name).status_code, 403)
                self.assertEqual(self.act(self.mara, name, client=Client()).status_code, 302)
                self.assertEqual(self.act(self.mara, name, client=strict).status_code, 403)
                self.assertEqual(self.web(self.mara).get(reverse(name)).status_code, 405)
                response = self.web(self.mara).post(reverse(name), "[1]", content_type="application/json")
                self.assertEqual((response.status_code, response.json()["ok"]), (400, False))
        for name in reads:
            with self.subTest(name):
                self.assertEqual(self.web(self.auditor).get(reverse(name), {"scope": "station"}).status_code, 403)
                self.assertEqual(self.web(self.mara).post(reverse(name)).status_code, 405)
                self.assertIn("no-store", self.web(self.mara).get(reverse(name), {"scope": "station"})["Cache-Control"])
        type(self.station).objects.filter(pk=self.station.pk).update(chat_enabled=False)
        for name in reads:
            self.assertNotEqual(self.web(self.mara).get(reverse(name), {"scope": "station"}).status_code, 200)
        self.assertNotEqual(self.act(self.mara, "chat_block", user_id=self.timo.pk, blocked=True).status_code, 200)

    def test_state_moves_with_messages_and_names_the_context(self):
        before = self.state(self.timo).json()
        self.assertEqual(before["context"], f"{self.station.pk}:{self.timo.pk}")
        self.assertEqual(self.state(self.timo).json(), before)
        self.written(self.mara)
        self.assertNotEqual(self.state(self.timo).json()["cursor"], before["cursor"])

    def test_overview_counts_unread_until_read(self):
        self.written(self.mara)
        newest = self.written(self.mara)

        def station_row():
            rows = self.web(self.timo).get(reverse("chat_overview")).json()["results"]
            return next(row for row in rows if row["scope"] == "station")

        row = station_row()
        self.assertEqual((row["unread"], row["title"]), (2, "Wachenchat"))
        self.assertEqual(self.act(self.timo, "chat_read", scope="station", message_id=newest).json(), {"ok": True})
        self.assertEqual(station_row()["unread"], 0)
        scopes = {row["scope"] for row in self.web(self.mara).get(reverse("chat_list")).context["overview"]}
        self.assertEqual(scopes, {"station", self.group_scope, f"private:{self.conversation.pk}"})

    def test_delete_and_report(self):
        pk = self.written(self.mara)
        self.assertEqual(self.act(self.timo, "chat_delete", scope="station", message_id=pk).status_code, 404)
        body = {"scope": "station", "message_id": pk, "reason": "privacy", "text": "Wortlaut"}
        self.assertEqual(self.act(self.timo, "chat_report", **body).json(), {"ok": True})
        self.assertEqual(ChatReport.objects.get().text, "Wortlaut")
        self.assertEqual(self.act(self.mara, "chat_delete", scope="station", message_id=pk).json(), {"ok": True})
        self.assertEqual(ChatMessage.objects.get(pk=pk).ciphertext, "")

    def test_block_shows_only_to_the_blocker(self):
        url = reverse("private_chat_thread", args=[self.conversation.pk])
        self.assertEqual(self.act(self.mara, "chat_block", user_id=self.alex.pk, blocked=True).json(), {"ok": True})
        self.assertContains(self.web(self.mara).get(url), 'data-blocked="1"')
        self.assertContains(self.web(self.alex).get(url), 'data-blocked="0"')
        response = self.send(self.alex, url, [self.alex, self.mara])
        self.assertEqual((response.status_code, "blockiert" in response.json()["error"]), (400, False))
        self.act(self.mara, "chat_block", user_id=self.alex.pk, blocked=False)
        self.assertEqual(self.send(self.alex, url, [self.alex, self.mara]).status_code, 200)

    def test_paging_back_and_ids_since_the_oldest_loaded(self):
        source = ChatMessage.objects.get(pk=self.written(self.mara))
        ChatMessage.objects.bulk_create(
            ChatMessage(station=self.station, author=self.mara, ciphertext=source.ciphertext, nonce=source.nonce,
                        key_wraps=source.key_wraps, is_encrypted=True)
            for _ in range(99)
        )  # fmt: skip
        pks = list(ChatMessage.objects.order_by("created_at", "pk").values_list("pk", flat=True))
        client, url = self.web(self.timo), reverse("chat_updates")
        self.assertContains(client.get(reverse("chat")), 'data-has-more="1"')
        latest = client.get(url).json()
        self.assertEqual(([row["id"] for row in latest["results"]], latest["has_more"]), (pks[20:], True))
        page = client.get(url, {"before": pks[20]}).json()
        self.assertEqual(([row["id"] for row in page["results"]], page["has_more"]), (pks[:20], False))
        self.assertEqual({"initials", "has_avatar", "reply_to"} - set(page["results"][0]), set())
        self.assertEqual(sorted(client.get(url, {"nach": pks[-1]}).json()["ids"]), pks[20:])
        ChatMessage.objects.filter(pk=pks[5]).update(is_hidden=True)
        data = client.get(url, {"nach": pks[-1], "ab": pks[0]}).json()
        self.assertEqual((data["results"], sorted(data["ids"])), ([], pks[:5] + pks[6:]))
        self.assertEqual(client.get(url, {"before": 999999}).status_code, 400)
        # ``ab`` aus einer fremden Unterhaltung zählt nicht.
        foreign = self.written(self.foreign, recipients=[self.foreign])
        self.assertEqual(len(client.get(url, {"nach": pks[-1], "ab": foreign}).json()["ids"]), 80)


class PrivacyTextTests(WebChatBase):
    def test_readers_learn_about_reports_reading_state_and_blocks(self):
        client = self.web(self.mara)
        for page in (reverse("chat"), reverse("privacy")):
            with self.subTest(page):
                text = client.get(page).content.decode()
                for part in (
                    "Wer eine Chatnachricht meldet",
                    "nach 180 Tagen",
                    "bis wohin du gelesen",
                    "blockiert hast",
                ):
                    self.assertIn(part, text)
        page = render_to_string("core/it_privacy.html")
        self.assertIn("nur Chiffretext, außer bewusst gemeldeten Chatnachrichten", page)


class BackgroundTests(WebChatBase):
    def test_every_listed_picture_exists(self):
        for name, _label in CHAT_BACKGROUNDS:
            self.assertRegex(name, r"^[a-z0-9-]+$")
            for path in background_files(name):
                with self.subTest(path):
                    self.assertTrue((STATIC.parent / path).is_file())
        listed = {Path(path).name for name, _label in CHAT_BACKGROUNDS for path in background_files(name)}
        self.assertEqual({path.name for path in (STATIC / "chat").glob("*.webp")}, listed)

    def test_selection_is_offered(self):
        self.assertTrue(CHAT_BACKGROUNDS)
        self.assertContains(self.web(self.mara).get(reverse("chat")), "core/chat/nebel-hell.webp")

    def test_none_is_the_default(self):
        page = self.web(self.mara).get(reverse("chat"))
        self.assertContains(page, '<option value="">Ohne</option>', html=True)
        self.assertEqual(page.content.decode().count("data-light="), len(CHAT_BACKGROUNDS))


class TerminalChatTests(TerminalTestCase):
    def test_everyday_mode_blocks_every_chat_page(self):
        self.use_terminal()
        self.unlock()
        group = ChatGroup.objects.create(station=self.station, name="G", created_by=self.user)
        for name, args in (
            ("chat", []),
            ("chat_list", []),
            ("chat_overview", []),
            ("chat_state", []),
            ("chat_updates", []),
            ("chat_groups", []),
            ("chat_group_thread", [group.pk]),
            ("chat_group_updates", [group.pk]),
            ("chat_group_members", [group.pk]),
        ):
            with self.subTest(name):
                self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 302)

    def test_background_reload_does_not_extend_a_personal_session(self):
        self.use_terminal()
        self.client.force_login(self.user)
        seen = timezone.now().timestamp() - 30
        session = self.client.session
        session[SESSION_LAST_SEEN] = seen
        session.save()
        self.assertEqual(self.client.get(reverse("chat_updates")).status_code, 200)
        self.assertEqual(self.client.session[SESSION_LAST_SEEN], seen)
        self.client.get(reverse("chat"))
        self.assertGreater(self.client.session[SESSION_LAST_SEEN], seen)

    def test_background_paths_match_the_routes(self):
        for name, args in (
            ("chat_updates", []),
            ("chat_group_updates", [7]),
            ("private_chat_updates", [7]),
            ("chat_state", []),
            ("chat_overview", []),
            ("chat_read", []),
        ):
            self.assertTrue(BACKGROUND_PATHS.fullmatch(reverse(name, args=args)))
        for path in (
            reverse("chat_list"),
            reverse("chat_delete"),
            "/chat/gruppe/7/stand.json",
            "/chat/",
            "/chat/gruppe/7/",
            "/chat/neu.json/x",
            "/chat/gruppe/7/mitglieder/",
        ):
            self.assertIsNone(BACKGROUND_PATHS.fullmatch(path))


class PageTests(WebChatBase):
    @override_settings(USE_THOUSAND_SEPARATOR=True)
    def test_thread_page_carries_scope_and_no_plaintext_rendering(self):
        type(self.station).objects.filter(pk=self.station.pk).update(chat_media_enabled=True)
        ChatGroup.objects.filter(pk=self.group.pk).update(name="<b>Früh</b>")
        response = self.web(self.mara).get(self.thread)
        self.assertContains(response, f'data-media-scope="group:{self.group.pk}"')
        self.assertContains(response, f'data-updates-url="{self.updates}"')
        self.assertContains(response, "&lt;b&gt;Früh&lt;/b&gt;")
        self.assertNotContains(response, "<b>Früh</b>")
        self.assertNotContains(response, "data-hide-url")

    def test_hide_is_offered_to_leads_only(self):
        self.assertContains(self.web(self.alex).get(reverse("chat")), "data-hide-url")
        self.assertNotContains(self.web(self.mara).get(reverse("chat")), "data-hide-url")

    def test_tabs_lead_to_all_areas(self):
        client = self.web(self.mara)
        for name in ("chat", "chat_groups", "private_chat_home", "secure_mail_inbox"):
            response = client.get(reverse(name))
            for target in ("chat_list", "chat", "chat_groups", "private_chat_home"):
                self.assertContains(response, f'href="{reverse(target)}"')
            self.assertIn("no-store", response["Cache-Control"])


class ScriptTests(SimpleTestCase):
    def test_chat_list_uses_the_real_addresses(self):
        source = (STATIC / "chat_list.js").read_text(encoding="utf-8")
        for name in ("private_chat_thread", "chat_group_thread"):
            path = reverse(name, args=[0]).replace("/0/", "/${Number(id)}/")
            self.assertIn(f"`{path}`", source)
        self.assertIn(f'"{reverse("chat")}"', source)
        avatar = reverse("avatar_image", args=[0]).replace("/0/", "/${Number(authorId)}/")
        self.assertIn(f"`{avatar}`", (STATIC / "chat.js").read_text(encoding="utf-8"))

    def test_decrypted_text_never_reaches_storage_or_html_sinks(self):
        source = "".join((STATIC / name).read_text(encoding="utf-8") for name in ("chat.js", "chat_list.js"))
        for forbidden in (
            r"(inner|outer)HTML\s*=",
            r"insertAdjacentHTML",
            r"Storage\b",
            r"indexedDB",
            r"\bcaches\b",
            r"console\.",
            r"history\.",
            r"document\.cookie",
        ):
            with self.subTest(forbidden):
                self.assertIsNone(re.search(forbidden, source))

    def test_service_worker_respects_no_store(self):
        self.assertIn("no-store", (TEMPLATES / "service_worker.js").read_text(encoding="utf-8"))
