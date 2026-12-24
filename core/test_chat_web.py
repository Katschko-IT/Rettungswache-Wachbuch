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
from django.test import Client, SimpleTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from .models import (
    AuditEvent,
    ChatGroup,
    ChatGroupMember,
    ChatMessage,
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


class TerminalChatTests(TerminalTestCase):
    def test_everyday_mode_blocks_every_chat_page(self):
        self.use_terminal()
        self.unlock()
        group = ChatGroup.objects.create(station=self.station, name="G", created_by=self.user)
        for name, args in (
            ("chat", []),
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
        for name, args in (("chat_updates", []), ("chat_group_updates", [7]), ("private_chat_updates", [7])):
            self.assertTrue(BACKGROUND_PATHS.fullmatch(reverse(name, args=args)))
        for path in ("/chat/", "/chat/gruppe/7/", "/chat/neu.json/x", "/chat/gruppe/7/mitglieder/"):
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
            for target in ("chat", "chat_groups", "private_chat_home"):
                self.assertContains(response, f'href="{reverse(target)}"')
            self.assertIn("no-store", response["Cache-Control"])


class ScriptTests(SimpleTestCase):
    def test_decrypted_text_never_reaches_storage_or_html_sinks(self):
        source = (STATIC / "chat.js").read_text(encoding="utf-8")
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
