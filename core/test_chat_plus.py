"""Chat schneller und bequemer (docs/adr/0005-chat-schneller-und-bequemer.md)."""

from __future__ import annotations

import json
import threading
import uuid
from datetime import timedelta
from importlib import import_module
from unittest import mock

from django.apps import apps
from django.contrib import admin
from django.db import connection
from django.test import Client, TransactionTestCase, skipUnlessDBFeature
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from . import chat_delivery, chat_service
from .management.commands.housekeeping import run_housekeeping
from .messaging import MAX_CIPHER_CHARS
from .models import (
    AuditEvent,
    ChatBlock,
    ChatGroup,
    ChatGroupMember,
    ChatMedia,
    ChatMessage,
    ChatReadState,
    ChatReport,
    GroupMessage,
    Membership,
    MobilePushDevice,
    PrivateConversation,
    PrivateMessage,
    PushOutbox,
    PushSubscription,
    Station,
    UserCryptoIdentity,
)
from .test_chat_api import ChatApiBase, make_envelope
from .test_chat_media import MediaBase

Role = Membership.Role
API = "/api/v1/chat/"
MODELS = {"station": ChatMessage, "private": PrivateMessage, "group": GroupMessage}
SECRET = "Klartext der Meldung 4711"


class PlusBase(MediaBase):
    """Alex und Mara teilen Einzelchat und Gruppe, Timo nur den Wachenchat; Ext ist auf einer anderen Wache."""

    def setUp(self):
        super().setUp()
        self.auditor = self._member("audit@example.org", "Udo", self.station, Role.AUDITOR)
        self.tokens[self.auditor.pk] = self._token(self.auditor)
        self.scopes = ("station", self.private_scope, self.group_scope)

    def get(self, user, path, **params):
        return self.client.get(f"{API}{path}", params, **self._auth(self.tokens[user.pk]))

    def post(self, user, path, **body):
        return self._post_json(f"{API}{path}", self.tokens[user.pk], body)

    def url(self, scope):
        if scope == "station":
            return ""
        kind, pk = scope.split(":")
        return f"{'private' if kind == 'private' else 'groups'}/{pk}/"

    def write(self, user, scope="station", **extra):
        people = (self.alex, self.mara, self.timo) if scope == "station" else (self.alex, self.mara)
        with self.captureOnCommitCallbacks(execute=True):
            return self.post(user, self.url(scope), **make_envelope([person.pk for person in people]), **extra)

    def written(self, user, scope="station", **extra):
        response = self.write(user, scope, **extra)
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["id"]

    def cursor(self, user, scope="station"):
        response = self.get(user, "state/", scope=scope)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(set(response.json()), {"ok", "cursor"})
        return response.json()["cursor"]

    def overview(self, user):
        response = self.get(user, "overview/")
        self.assertEqual(response.status_code, 200, response.content)
        return {row["scope"]: row for row in response.json()["results"]}

    def unread(self, user):
        return {scope: row["unread"] for scope, row in self.overview(user).items()}


class AccessTests(PlusBase):
    def calls(self, scope, message_id=1):
        body = {"scope": scope, "message_id": message_id}
        return (
            ("GET", "state/", {"scope": scope}),
            ("POST", "read/", body),
            ("POST", "delete/", body),
            ("POST", "report/", {**body, "reason": "other", "text": SECRET}),
        )

    def call(self, user, method, path, data):
        return self.get(user, path, **data) if method == "GET" else self.post(user, path, **data)

    def test_foreign_and_unknown_threads_answer_alike(self):
        private, group = self.written(self.mara, self.private_scope), self.written(self.mara, self.group_scope)
        for user in (self.timo, self.foreign):
            for scope, unknown, message in (
                (self.private_scope, "private:999999", private),
                (self.group_scope, "group:999999", group),
            ):
                for foreign, missing in zip(self.calls(scope, message), self.calls(unknown, message), strict=True):
                    with self.subTest(user=user.username, call=foreign[1], scope=scope):
                        first, second = self.call(user, *foreign), self.call(user, *missing)
                        self.assertEqual((first.status_code, second.status_code), (404, 404))
                        self.assertEqual(first.json()["error"]["message"], second.json()["error"]["message"])
        self.assertFalse(ChatReport.objects.exists() or ChatReadState.objects.exists())
        self.assertFalse(PrivateMessage.objects.get().is_hidden or GroupMessage.objects.get().is_hidden)

    def test_message_of_another_thread_or_station_is_not_found(self):
        other = {scope: self.written(self.mara, scope) for scope in self.scopes}
        far = ChatMessage.objects.create(station=self.other_station, author=self.foreign, ciphertext="AAAA")
        # Nummern, die es in der jeweiligen Tabelle nicht oder nur woanders gibt.
        for scope in self.scopes:
            for message_id in (far.pk, 999999, 2**70):
                if message_id == other[scope]:
                    continue
                for call in self.calls(scope, message_id)[1:]:
                    with self.subTest(scope=scope, call=call[1], message=message_id):
                        self.assertEqual(self.call(self.alex, *call).status_code, 404)
                with self.subTest(scope=scope, before=message_id):
                    self.assertEqual(self.get(self.alex, self.url(scope), before=message_id).status_code, 404)
        far.refresh_from_db()
        self.assertEqual((far.ciphertext, far.is_hidden), ("AAAA", False))

    def test_auditor_reaches_nothing(self):
        message = self.written(self.mara)
        calls = (
            *self.calls("station", message),
            ("GET", "overview/", {}),
            ("POST", "block/", {"user_id": self.alex.pk, "blocked": True}),
        )
        for call in calls:
            with self.subTest(call=call[1]):
                self.assertEqual(self.call(self.auditor, *call).status_code, 403)
        self.assertFalse(ChatReport.objects.exists() or ChatBlock.objects.exists() or ChatReadState.objects.exists())

    def test_login_token_scope_and_module(self):
        message = self.written(self.mara)
        calls = (
            *self.calls("station", message),
            ("GET", "overview/", {}),
            ("POST", "block/", {"user_id": self.mara.pk, "blocked": True}),
        )
        good = self.tokens[self.alex.pk]
        for method, path, data in calls:
            with self.subTest(call=path):
                self.assertEqual(self.client.generic(method, f"{API}{path}").status_code, 401)
                wrong = "write:chat" if method == "GET" else "read:chat"
                self.tokens[self.alex.pk] = self._token(self.alex, [wrong])
                self.assertEqual(self.call(self.alex, method, path, data).status_code, 403)
                self.tokens[self.alex.pk] = good
        self.station.chat_enabled = False
        self.station.save(update_fields=["chat_enabled"])
        for call in calls:
            with self.subTest(call=call[1], module="aus"):
                self.assertEqual(self.call(self.alex, *call).status_code, 404)

    def test_module_flag_follows_the_chat(self):
        def flags():
            auth = self._auth(self.tokens[self.alex.pk])
            me = self.client.get(reverse("api_v1_me"), **auth).json()
            return [
                me["membership"]["station"]["modules"]["chat_plus"],
                self.client.get(reverse("api_v1_overview"), **auth).json()["modules"]["chat_plus"],
            ]

        self.assertEqual(flags(), [True, True])
        self.station.chat_enabled = False
        self.station.save(update_fields=["chat_enabled"])
        self.assertEqual(flags(), [False, False])

    def test_broken_input_is_refused(self):
        message = self.written(self.mara)
        for scope in ("", "alle", "private:", "group:0", ["station"], None, 7):
            with self.subTest(scope=scope):
                self.assertEqual(self.post(self.alex, "read/", scope=scope, message_id=message).status_code, 422)
        for message_id in (None, "", "eins", True, 1.5, [message], {}):
            with self.subTest(message_id=message_id):
                response = self.post(self.alex, "read/", scope="station", message_id=message_id)
                self.assertEqual(response.status_code, 422)
        for path in ("read/", "delete/", "report/", "block/"):
            for raw in ("[]", "kaputt", '"text"'):
                response = self.client.post(
                    f"{API}{path}", raw, content_type="application/json", **self._auth(self.tokens[self.alex.pk])
                )
                self.assertEqual(response.status_code, 400, (path, raw))


class CursorTests(PlusBase):
    def test_stays_until_something_changes(self):
        for scope in self.scopes:
            with self.subTest(scope=scope):
                before = self.cursor(self.alex, scope)
                self.assertEqual(before, self.cursor(self.alex, scope))
                message = self.written(self.mara, scope)
                after = self.cursor(self.alex, scope)
                self.assertNotEqual(before, after)
                self.post(self.alex, "read/", scope=scope, message_id=message)
                self.assertEqual(after, self.cursor(self.alex, scope))
                self.assertEqual(self.post(self.mara, "delete/", scope=scope, message_id=message).status_code, 200)
                self.assertNotIn(self.cursor(self.alex, scope), {before, after})

    def test_notices_hidden_and_old_messages(self):
        old = self.written(self.mara)
        with mock.patch.object(chat_service, "HISTORY_LIMIT", 2), mock.patch("core.chat_threads.HISTORY_LIMIT", 2):
            for _ in range(3):
                self.written(self.timo)
            before = self.cursor(self.alex)
            self.client.force_login(self.alex)
            self.client.post(reverse("chat_hide", args=[old]))
            self.assertNotEqual(before, self.cursor(self.alex))

    def test_notices_a_message_that_was_saved_late(self):
        first, second = self.written(self.mara), self.written(self.mara)
        ChatMessage.objects.filter(pk=first).update(is_hidden=True)
        # So sieht die Datenbank aus, solange die ältere Nachricht noch nicht gespeichert ist.
        with mock.patch("core.chat_threads.thread_messages") as rows:
            rows.return_value.filter.return_value.order_by.return_value.count.return_value = 0
            before = self.cursor(self.alex)
        ChatMessage.objects.filter(pk=first).update(is_hidden=False)
        self.assertGreater(second, first)
        self.assertNotEqual(before, self.cursor(self.alex))

    def test_notices_members_and_keys(self):
        for scope in self.scopes:
            with self.subTest(scope=scope):
                before = self.cursor(self.alex, scope)
                UserCryptoIdentity.objects.filter(user=self.mara).update(
                    public_jwk={"kty": "EC", "crv": "P-256", "x": scope, "y": "Y"}
                )
                self.assertNotEqual(before, self.cursor(self.alex, scope))
        station, group = self.cursor(self.alex), self.cursor(self.alex, self.group_scope)
        ChatGroupMember.objects.create(group=self.group, user=self.timo)
        self.assertEqual(station, self.cursor(self.alex))
        self.assertNotEqual(group, self.cursor(self.alex, self.group_scope))
        Membership.objects.filter(user=self.timo).update(is_active=False)
        self.assertNotEqual(station, self.cursor(self.alex))

    def test_other_threads_do_not_move_it(self):
        before = {scope: self.cursor(self.alex, scope) for scope in self.scopes}
        self.written(self.mara, self.private_scope)
        self.assertEqual(before["station"], self.cursor(self.alex))
        self.assertEqual(before[self.group_scope], self.cursor(self.alex, self.group_scope))

    def test_few_queries_whatever_the_size(self):
        def count(scope):
            with CaptureQueriesContext(
                connection,
            ) as queries:
                self.cursor(self.alex, scope)
            return len(queries)

        for scope in self.scopes:
            self.cursor(self.alex, scope)
            small = count(scope)
            for _ in range(5):
                self.written(self.mara, scope)
            self.assertEqual(count(scope), small, scope)
            self.assertLessEqual(small, 16, scope)

    def test_polling_has_its_own_limit(self):
        # Zwei Fenster zu je 20 Abfragen je Minute und die normalen Aufrufe behindern sich nicht.
        with mock.patch("core.api.views.consume", return_value=True) as consume:
            self.cursor(self.alex)
            self.overview(self.alex)
        self.assertEqual([call.args[0] for call in consume.call_args_list], ["chat_state", "default"])
        self.assertGreaterEqual(consume.call_args_list[0].kwargs["limit"], 60)
        with mock.patch("core.api.views.consume", return_value=False):
            response = self.get(self.alex, "state/", scope="station")
        self.assertEqual((response.status_code, response["Retry-After"]), (429, "60"))


class OverviewTests(PlusBase):
    def test_lists_exactly_the_own_threads(self):
        self.assertEqual(set(self.overview(self.alex)), set(self.scopes))
        self.assertEqual(set(self.overview(self.timo)), {"station"})
        self.assertEqual(set(self.overview(self.foreign)), {"station"})
        rows = self.overview(self.alex)
        self.assertEqual([rows[scope]["title"] for scope in self.scopes], ["Wachenchat", "Mara", "Früh"])
        for row in rows.values():
            self.assertEqual(set(row), {"scope", "title", "updated_at", "unread", "last_message", "blocked"})
            self.assertEqual((row["unread"], row["last_message"], row["blocked"]), (0, None, False))
            self.assertTrue(row["updated_at"])

    def test_last_message_is_the_envelope_of_the_history(self):
        for scope in self.scopes:
            self.written(self.alex, scope)
            newest = self.written(self.mara, scope)
            with self.subTest(scope=scope):
                history = self.get(self.alex, self.url(scope)).json()["results"]
                last = self.overview(self.alex)[scope]["last_message"]
                self.assertEqual((last, last["id"]), (history[-1], newest))
                self.assertNotIn("key_wraps", last)

    def test_newest_thread_first(self):
        self.written(self.mara, self.private_scope)
        self.written(self.mara, self.group_scope)
        self.written(self.mara)
        order = [row["scope"] for row in self.get(self.alex, "overview/").json()["results"]]
        self.assertEqual(order, ["station", self.group_scope, self.private_scope])

    def test_unread_ignores_own_hidden_and_read_messages(self):
        for scope in self.scopes:
            with self.subTest(scope=scope):
                first = self.written(self.mara, scope)
                self.written(self.alex, scope)
                gone, last = self.written(self.mara, scope), self.written(self.mara, scope)
                self.assertEqual(self.unread(self.alex)[scope], 3)
                self.post(self.mara, "delete/", scope=scope, message_id=gone)
                self.assertEqual(self.unread(self.alex)[scope], 2)
                self.assertEqual(self.post(self.alex, "read/", scope=scope, message_id=first).status_code, 200)
                self.assertEqual(self.unread(self.alex)[scope], 1)
                self.post(self.alex, "read/", scope=scope, message_id=last)
                self.assertEqual(self.unread(self.alex)[scope], 0)
                # Nie zurück.
                self.assertEqual(self.post(self.alex, "read/", scope=scope, message_id=first).status_code, 200)
                self.assertEqual(self.unread(self.alex)[scope], 0)
        self.assertEqual(ChatReadState.objects.count(), 3)

    def test_unread_stops_at_99(self):
        row = {"author": self.mara, "ciphertext": "AAAA", "nonce": "AAAA", "key_wraps": {}}
        ChatMessage.objects.bulk_create(
            [ChatMessage(station=self.station, is_encrypted=True, **row) for _ in range(120)]
        )
        PrivateMessage.objects.bulk_create([PrivateMessage(conversation=self.conversation, **row) for _ in range(120)])
        unread = self.unread(self.alex)
        self.assertEqual((unread["station"], unread[self.private_scope]), (99, 99))

    def test_messages_from_before_joining_are_not_unread(self):
        self.written(self.mara)
        old = self.written(self.mara, self.group_scope)
        ChatGroupMember.objects.create(group=self.group, user=self.timo)
        newcomer = self._member("neu@example.org", "Neu", self.station, Role.MEMBER)
        self.tokens[newcomer.pk] = self._token(newcomer)
        self.assertEqual(self.unread(self.timo)[self.group_scope], 0)
        # Auch nach dem Lesen einer alten Nachricht nicht.
        self.post(self.timo, "read/", scope=self.group_scope, message_id=old)
        self.assertEqual(self.unread(self.timo)[self.group_scope], 0)
        self.assertEqual(self.unread(newcomer), {"station": 0})
        GroupMessage.objects.create(group=self.group, author=self.mara, ciphertext="AAAA", nonce="AAAA")
        self.assertEqual(self.unread(self.timo)[self.group_scope], 1)

    def test_queries_do_not_grow_with_the_threads(self):
        self.overview(self.alex)
        with CaptureQueriesContext(connection) as few:
            self.overview(self.alex)
        for number in range(6):
            peer = self._member(f"p{number}@example.org", f"P{number}", self.station, Role.MEMBER)
            low, high = sorted((self.alex, peer), key=lambda user: user.pk)
            thread = PrivateConversation.objects.create(station=self.station, user_low=low, user_high=high)
            PrivateMessage.objects.create(conversation=thread, author=peer, ciphertext="AAAA", nonce="AAAA")
            group = ChatGroup.objects.create(station=self.station, name=f"G{number}", created_by=self.alex)
            ChatGroupMember.objects.create(group=group, user=self.alex)
            GroupMessage.objects.create(group=group, author=peer, ciphertext="AAAA", nonce="AAAA")
        with CaptureQueriesContext(connection) as many:
            self.assertEqual(len(self.overview(self.alex)), 15)
        self.assertLessEqual(len(many), len(few) + 3)


class ReadStatePrivacyTests(PlusBase):
    def test_nobody_else_learns_what_was_read(self):
        """Antworten an alle anderen, Audit und Verwaltung sind vorher und nachher gleich."""
        messages = {scope: self.written(self.mara, scope) for scope in self.scopes}

        def views():
            seen = []
            for user in (self.mara, self.timo):
                seen.append(self.get(user, "overview/").content)
                for scope in self.scopes if user == self.mara else ("station",):
                    seen += [self.get(user, self.url(scope)).content, self.cursor(user, scope)]
            return seen, list(AuditEvent.objects.values_list("action", "metadata"))

        before = views()
        for scope, message in messages.items():
            self.assertEqual(self.post(self.alex, "read/", scope=scope, message_id=message).json(), {"ok": True})
        self.assertEqual(ChatReadState.objects.filter(user=self.alex).count(), 3)
        self.assertEqual(views(), before)

    def test_admin_pages_do_not_know_them(self):
        self.assertFalse(any(admin.site.is_registered(model) for model in (ChatReadState, ChatBlock, ChatReport)))

    def test_history_names_no_reader(self):
        self.written(self.mara)
        item = self.get(self.alex, "").json()["results"][0]
        self.assertEqual(
            set(item),
            {
                "id",
                "author_id",
                "created_at",
                "is_encrypted",
                "ciphertext",
                "nonce",
                "wrap",
                "algo",
                "author_name",
                "is_own",
                "reply_to",
            },
        )


class HistoryTests(PlusBase):
    def test_pages_back_to_the_first_message(self):
        for scope in self.scopes:
            ids = [self.written(self.mara, scope) for _ in range(5)]
            with self.subTest(scope=scope), mock.patch.object(chat_service, "HISTORY_LIMIT", 2):
                page = self.get(self.alex, self.url(scope)).json()
                seen, more = [item["id"] for item in page["results"]], [page["has_more"]]
                while page["has_more"]:
                    page = self.get(self.alex, self.url(scope), before=seen[0]).json()
                    seen = [item["id"] for item in page["results"]] + seen
                    more.append(page["has_more"])
                self.assertEqual((seen, more), (ids, [True, True, False]))

    def test_exactly_80_messages_have_no_more(self):
        row = {
            "station": self.station,
            "author": self.mara,
            "ciphertext": "AAAA",
            "nonce": "AAAA",
            "is_encrypted": True,
        }
        ChatMessage.objects.bulk_create([ChatMessage(**row) for _ in range(80)])
        page = self.get(self.alex, "").json()
        self.assertEqual((len(page["results"]), page["has_more"]), (80, False))
        ChatMessage.objects.create(**row)
        page = self.get(self.alex, "").json()
        self.assertEqual((len(page["results"]), page["has_more"]), (80, True))

    def test_same_time_loses_and_doubles_nothing(self):
        ids = [self.written(self.mara) for _ in range(4)]
        ChatMessage.objects.update(created_at=timezone.now())
        page = self.get(self.alex, "", before=ids[2]).json()
        self.assertEqual([item["id"] for item in page["results"]], ids[:2])

    def test_deleted_message_stays_a_valid_start(self):
        ids = [self.written(self.mara) for _ in range(3)]
        self.post(self.mara, "delete/", scope="station", message_id=ids[1])
        page = self.get(self.alex, "", before=ids[1]).json()
        self.assertEqual([item["id"] for item in page["results"]], ids[:1])

    def test_app_13_gets_the_same_answers_with_additions_only(self):
        """Felder der App 1.3; neu sind nur ``has_more`` und ``reply_to``."""
        for scope in self.scopes:
            response = self.write(self.mara, scope)
            self.assertEqual((response.status_code, set(response.json())), (201, {"ok", "id"}))
        self.assertEqual(set(self.get(self.alex, "").json()), {"ok", "api_version", "results", "has_more"})
        self.assertEqual(
            set(self.get(self.alex, self.url(self.private_scope)).json()),
            {"ok", "other", "peer_keys", "results", "has_more"},
        )
        self.assertEqual(
            set(self.get(self.alex, self.url(self.group_scope)).json()),
            {"ok", "id", "name", "is_manager", "members", "results", "has_more"},
        )
        # Ohne Kennung bleibt jede Nachricht eine eigene.
        self.assertNotEqual(self.written(self.mara), self.written(self.mara))


class ClientIdTests(PlusBase):
    def test_same_id_gives_the_same_message_once(self):
        for scope in self.scopes:
            with self.subTest(scope=scope):
                client_id = str(uuid.uuid4())
                first = self.write(self.alex, scope, client_id=client_id)
                audits, pushes = AuditEvent.objects.count(), PushOutbox.objects.count()
                again = self.write(self.alex, scope, client_id=client_id.upper())
                self.assertEqual((again.status_code, again.json()), (first.status_code, first.json()))
                self.assertEqual(MODELS[scope.split(":")[0]].objects.count(), 1)
                self.assertEqual((AuditEvent.objects.count(), PushOutbox.objects.count()), (audits, pushes))

    def test_person_and_thread_keep_ids_apart(self):
        client_id = str(uuid.uuid4())
        ids = [self.written(user, client_id=client_id) for user in (self.alex, self.mara)]
        self.assertEqual(len(set(ids)), 2)
        self.written(self.alex, self.private_scope, client_id=client_id)
        self.written(self.alex, self.group_scope, client_id=client_id)
        self.assertEqual((PrivateMessage.objects.count(), GroupMessage.objects.count()), (1, 1))

    def test_repeat_survives_changed_readers_block_and_deletion(self):
        client_id = str(uuid.uuid4())
        first = self.written(self.alex, client_id=client_id)
        self._identity(self._member("neu@example.org", "Neu", self.station, Role.MEMBER))
        self.assertEqual(self.written(self.alex, client_id=client_id), first)
        private = self.written(self.alex, self.private_scope, client_id=client_id)
        self.post(self.mara, "block/", user_id=self.alex.pk, blocked=True)
        self.assertEqual(self.written(self.alex, self.private_scope, client_id=client_id), private)
        self.post(self.alex, "delete/", scope="station", message_id=first)
        self.assertEqual(self.written(self.alex, client_id=client_id), first)
        self.assertEqual(self.get(self.alex, "").json()["results"], [])

    def test_repeat_with_the_same_file(self):
        client_id, media = str(uuid.uuid4()), self.uploaded(self.alex)
        first = self.written(self.alex, client_id=client_id, media_ids=[media])
        self.assertEqual(self.written(self.alex, client_id=client_id, media_ids=[media]), first)
        self.assertEqual(self.write(self.alex, client_id=str(uuid.uuid4()), media_ids=[media]).status_code, 422)

    def test_loser_of_a_race_returns_the_winner(self):
        """Beide Versuche sehen noch keine Nachricht; der zweite scheitert erst beim Speichern."""
        original = chat_service._already_sent
        for media in (None, [self.uploaded(self.alex)]):
            client_id, extra = str(uuid.uuid4()), {"media_ids": media} if media else {}
            first = self.written(self.alex, client_id=client_id, **extra)
            with mock.patch.object(chat_service, "_already_sent", side_effect=[None, mock.DEFAULT]) as lookup:
                lookup.return_value = ChatMessage.objects.get(pk=first)
                self.assertEqual(self.written(self.alex, client_id=client_id, **extra), first)
                self.assertEqual(lookup.call_count, 2)
            self.assertIs(chat_service._already_sent, original)
        self.assertEqual(ChatMessage.objects.count(), 2)

    def test_invalid_ids_are_refused(self):
        for value in ("", "abc", 7, [], {}, True):
            with self.subTest(value=value):
                self.assertEqual(self.write(self.alex, client_id=value).status_code, 422)
        self.assertFalse(ChatMessage.objects.exists())

    def test_website_uses_the_same_service(self):
        self.client.force_login(self.alex)
        client_id, parent = str(uuid.uuid4()), self.written(self.mara)
        body = {**make_envelope([self.alex.pk, self.mara.pk, self.timo.pk]), "client_id": client_id, "reply_to": parent}
        ids = {
            self.client.post(reverse("chat"), json.dumps(body), content_type="application/json").json()["id"]
            for _ in range(2)
        }
        self.assertEqual(len(ids), 1)
        feed = self.client.get(reverse("chat_updates")).json()["results"]
        self.assertEqual([item["reply_to"] for item in feed], [None, parent])


@skipUnlessDBFeature("has_select_for_update")
class ClientIdRaceTests(TransactionTestCase):
    """Echte Gleichzeitigkeit, nur gegen PostgreSQL."""

    _member, _identity, _token = ChatApiBase._member, ChatApiBase._identity, ChatApiBase._token
    _auth, upload, uploaded = ChatApiBase._auth, MediaBase.upload, MediaBase.uploaded

    def setUp(self):
        self.station = Station.objects.create(name="Testwache", slug="testwache", chat_media_enabled=True)
        self.alex = self._member("alex@example.org", "Alex", self.station, Role.MEMBER)
        self._identity(self.alex)
        self.tokens = {self.alex.pk: self._token(self.alex)}

    def test_parallel_requests_store_one_message(self):
        client_id, media = str(uuid.uuid4()), self.uploaded(self.alex)
        body = {**make_envelope([self.alex.pk]), "client_id": client_id}
        start, answers = threading.Barrier(4), []

        def send():
            try:
                start.wait(10)
                response = Client().post(
                    API,
                    json.dumps({**body, "media_ids": [media]}),
                    content_type="application/json",
                    **self._auth(self.tokens[self.alex.pk]),
                )
                answers.append((response.status_code, response.json().get("id")))
            finally:
                connection.close()

        threads = [threading.Thread(target=send) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        self.assertEqual(ChatMessage.objects.count(), 1)
        self.assertEqual(answers, [(201, ChatMessage.objects.get().pk)] * 4)


class ReplyTests(PlusBase):
    def test_history_names_the_answered_message(self):
        for scope in self.scopes:
            with self.subTest(scope=scope):
                parent = self.written(self.mara, scope)
                self.written(self.alex, scope, reply_to=parent)
                feed = self.get(self.mara, self.url(scope)).json()["results"]
                self.assertEqual([item["reply_to"] for item in feed], [None, parent])

    def test_only_a_visible_message_of_the_same_thread(self):
        private = [self.written(self.mara, self.private_scope) for _ in range(3)][-1]
        gone = self.written(self.mara)
        self.post(self.mara, "delete/", scope="station", message_id=gone)
        for value in (private, gone, 999999, "abc", True, [], 0, -1):
            with self.subTest(value=value):
                self.assertEqual(self.write(self.alex, reply_to=value).status_code, 422)
        self.assertEqual(ChatMessage.objects.count(), 1)

    def test_answer_stays_when_the_original_disappears(self):
        parent = self.written(self.mara)
        answer = self.written(self.alex, reply_to=parent)
        self.post(self.mara, "delete/", scope="station", message_id=parent)
        feed = self.get(self.mara, "").json()["results"]
        self.assertEqual([(item["id"], item["reply_to"]) for item in feed], [(answer, parent)])

    def test_2000_characters_fit(self):
        # Ungünstigster Fall: jedes Zeichen wird in JSON zu sechs Byte.
        longest = -(-(6 * 2000 + 1000 + 16) * 4 // 3)
        self.assertLessEqual(longest, MAX_CIPHER_CHARS)
        body = {**make_envelope([self.alex.pk, self.mara.pk, self.timo.pk]), "ciphertext": "A" * longest}
        self.assertEqual(self.post(self.alex, "", **body).status_code, 201)


class DeleteTests(PlusBase):
    def test_empties_content_wraps_and_file(self):
        for scope in self.scopes:
            with self.subTest(scope=scope):
                media = self.uploaded(self.alex, scope)
                pk = self.written(self.alex, scope, media_ids=[media])
                for _ in range(2):  # Wiederholen nach verlorener Antwort ist kein Fehler.
                    response = self.post(self.alex, "delete/", scope=scope, message_id=pk)
                    self.assertEqual((response.status_code, response.json()), (200, {"ok": True}))
                message = MODELS[scope.split(":")[0]].objects.get(pk=pk)
                self.assertEqual(
                    (message.ciphertext, message.nonce, message.key_wraps, message.is_hidden), ("", "", {}, True)
                )
                self.assertFalse(ChatMedia.objects.filter(pk=media).exists())
                self.assertEqual(self.fetch(self.mara, media).status_code, 404)
                for user in (self.alex, self.mara):
                    self.assertEqual(self.get(user, self.url(scope)).json()["results"], [])
                    self.assertIsNone(self.overview(user)[scope]["last_message"])
        events = AuditEvent.objects.filter(action="chat.message_deleted")
        self.assertEqual(
            sorted(events.values_list("object_type", flat=True)), ["ChatMessage", "GroupMessage", "PrivateMessage"]
        )

    def test_only_own_messages(self):
        for scope in self.scopes:
            pk = self.written(self.mara, scope)
            with self.subTest(scope=scope):
                self.assertEqual(self.post(self.alex, "delete/", scope=scope, message_id=pk).status_code, 404)
                message = MODELS[scope.split(":")[0]].objects.get(pk=pk)
                self.assertTrue(message.ciphertext and message.key_wraps and not message.is_hidden)

    def test_hidden_and_readable_old_message_is_emptied_too(self):
        message = ChatMessage.objects.create(station=self.station, author=self.mara, body="alt", is_hidden=True)
        self.assertEqual(self.post(self.mara, "delete/", scope="station", message_id=message.pk).status_code, 200)
        message.refresh_from_db()
        self.assertEqual(message.body, "")


class BlockTests(PlusBase):
    def setUp(self):
        super().setUp()
        for user in (self.alex, self.mara, self.timo):
            MobilePushDevice.objects.create(
                station=self.station,
                user=user,
                platform=MobilePushDevice.Platform.IOS,
                token=f"token-{user.pk}-{'x' * 32}",
            )

    def block(self, user, peer, blocked=True):
        return self.post(user, "block/", user_id=peer.pk, blocked=blocked)

    def test_stops_both_directions_and_only_the_private_chat(self):
        self.assertEqual(self.block(self.alex, self.mara).json(), {"ok": True})
        self.assertEqual(self.block(self.alex, self.mara).status_code, 200)
        self.assertEqual(ChatBlock.objects.count(), 1)
        own, neutral = self.write(self.alex, self.private_scope), self.write(self.mara, self.private_scope)
        self.assertEqual((own.status_code, neutral.status_code), (403, 403))
        self.assertIn("blockiert", own.json()["error"]["message"])
        self.assertNotIn("block", neutral.content.decode().lower())
        self.assertFalse(PrivateMessage.objects.exists())
        for scope in ("station", self.group_scope):
            self.written(self.alex, scope)
            self.written(self.mara, scope)
        self.assertEqual(self.block(self.alex, self.mara, False).status_code, 200)
        self.written(self.mara, self.private_scope)

    def test_only_the_blocker_sees_it(self):
        before = self.get(self.mara, "overview/").content, self.cursor(self.mara, self.private_scope)
        thread = self.get(self.mara, self.url(self.private_scope)).content
        audits = AuditEvent.objects.count()
        self.block(self.alex, self.mara)
        self.assertEqual(
            {k: v["blocked"] for k, v in self.overview(self.alex).items() if v["blocked"]}, {self.private_scope: True}
        )
        self.assertEqual((self.get(self.mara, "overview/").content, self.cursor(self.mara, self.private_scope)), before)
        self.assertEqual(self.get(self.mara, self.url(self.private_scope)).content, thread)
        self.assertEqual(AuditEvent.objects.count(), audits)

    def test_unblocking_does_not_lift_the_other_block(self):
        self.block(self.alex, self.mara)
        self.assertEqual(self.block(self.mara, self.alex, False).status_code, 200)
        self.assertEqual(ChatBlock.objects.get().blocker, self.alex)

    def test_foreign_unknown_self_and_broken_input(self):
        for peer in (self.foreign.pk, self.auditor.pk, 999999):
            for blocked in (True, False):
                with self.subTest(peer=peer, blocked=blocked):
                    self.assertEqual(self.post(self.alex, "block/", user_id=peer, blocked=blocked).status_code, 404)
        for body in (
            {"user_id": self.alex.pk, "blocked": True},
            {"user_id": self.mara.pk},
            {"user_id": self.mara.pk, "blocked": "ja"},
            {"user_id": "x", "blocked": True},
            {"user_id": 2**70, "blocked": True},
            {"blocked": True},
        ):
            with self.subTest(body=body):
                self.assertEqual(self.post(self.alex, "block/", **body).status_code, 422)
        self.assertFalse(ChatBlock.objects.exists())

    def test_person_who_left_can_be_released(self):
        self.block(self.alex, self.mara)
        Membership.objects.filter(user=self.mara).update(is_active=False)
        self.assertEqual(self.block(self.alex, self.mara, False).status_code, 200)
        self.assertFalse(ChatBlock.objects.exists())

    def test_push_stays_silent(self):
        PushSubscription.objects.create(
            station=self.station, user=self.alex, endpoint="https://push.example/alex", p256dh="p", auth="a"
        )
        with self.settings(WEB_PUSH_ENABLED=True, PUSH_RELAY_URL="https://relay.example", PUSH_RELAY_TOKEN="t"):
            self.written(self.mara, self.private_scope)
            self.written(self.mara, self.group_scope)
            private = PushOutbox.objects.filter(dedupe_key__startswith=f"chat:{self.private_scope}:")
            group = PushOutbox.objects.filter(dedupe_key__startswith=f"chat:{self.group_scope}:")
            self.assertEqual((private.count(), group.count()), (2, 2))
            self.block(self.alex, self.mara)
            # Wartende Meldungen des Einzelchats entfallen, andere bleiben.
            self.assertEqual(set(private.values_list("status", flat=True)), {PushOutbox.Status.DISCARDED})
            self.assertEqual(set(group.values_list("status", flat=True)), {PushOutbox.Status.PENDING})
            # Sperre zwischen Speichern und Einreihen.
            chat_delivery._enqueue_push(
                self.station, {self.alex.pk}, self.private_scope, url="/chat/", conversation=self.conversation
            )
            self.assertEqual(private.count(), 2)

    def test_block_set_during_sending_still_stops_the_message(self):
        from .messaging import validate_encrypted_payload

        def validate_and_block(body, *, required_recipient_ids):
            ChatBlock.objects.get_or_create(station=self.station, blocker=self.mara, blocked=self.alex)
            return validate_encrypted_payload(body, required_recipient_ids=required_recipient_ids)

        with mock.patch("core.chat_service.validate_encrypted_payload", side_effect=validate_and_block):
            response = self.write(self.alex, self.private_scope)
        self.assertEqual(response.status_code, 403, response.content)
        self.assertFalse(PrivateMessage.objects.exists())
        self.assertFalse(PushOutbox.objects.exists())


class ReportTests(PlusBase):
    def report(self, user=None, scope="station", message_id=None, **extra):
        body = {"scope": scope, "message_id": message_id, "reason": "harassment", "text": SECRET, **extra}
        return self.post(user or self.alex, "report/", **body)

    def test_stores_what_the_device_sent(self):
        for scope in self.scopes:
            with self.subTest(scope=scope):
                pk = self.written(self.mara, scope)
                self.assertEqual(self.report(scope=scope, message_id=pk).status_code, 201)
                self.assertEqual(self.report(scope=scope, message_id=pk, text="anders").status_code, 201)
                report = ChatReport.objects.get(scope=scope.split(":")[0])
                self.assertEqual(
                    (report.station, report.reporter, report.reported, report.message_id, report.reason, report.text),
                    (self.station, self.alex, self.mara, pk, "harassment", SECRET),
                )
        events = AuditEvent.objects.filter(action="chat.message_reported")
        self.assertEqual(events.count(), 3)
        self.assertNotIn(SECRET, json.dumps(list(events.values_list("metadata", flat=True))))

    def test_limits_and_reasons(self):
        pk = self.written(self.mara)
        for extra in (
            {"text": "x" * 2001},
            {"text": 5},
            {"text": "a\0b"},
            {"text": "\ud800"},
            {"reason": ""},
            {"reason": None},
            {"reason": ["other"]},
        ):
            with self.subTest(extra=extra):
                self.assertEqual(self.report(message_id=pk, **extra).status_code, 422)
        self.assertFalse(ChatReport.objects.exists())
        self.assertEqual(self.report(message_id=pk, text="ü" * 2000, reason="neuer Grund").status_code, 201)
        self.assertEqual(ChatReport.objects.get().reason, "other")
        self.assertEqual(self.report(self.timo, message_id=pk, text=None).status_code, 201)

    def test_own_and_hidden_messages(self):
        own, gone = self.written(self.alex), self.written(self.mara)
        self.post(self.mara, "delete/", scope="station", message_id=gone)
        self.assertEqual(self.report(message_id=own).status_code, 422)
        self.assertEqual(self.report(message_id=gone).status_code, 404)

    def test_rate_limit(self):
        pk = self.written(self.mara)
        with mock.patch("core.chat_threads.consume", return_value=False):
            response = self.report(message_id=pk)
        self.assertEqual((response.status_code, response["Retry-After"]), (429, "60"))

    def test_deleting_the_message_keeps_the_report(self):
        pk = self.written(self.mara)
        self.report(message_id=pk)
        self.post(self.mara, "delete/", scope="station", message_id=pk)
        self.assertEqual(ChatReport.objects.get().text, SECRET)

    def page(self, user):
        self.client.force_login(user)
        return self.client.get(reverse("administration_chat_reports"))

    def test_only_admins_of_the_station_read_reports(self):
        self.report(message_id=self.written(self.mara))
        report = ChatReport.objects.get()
        close = reverse("administration_chat_report_close", args=[report.pk])
        lead = self._member("lead@example.org", "Lea", self.station, Role.SHIFT_LEAD)
        cashier = self._member("kasse@example.org", "Kai", self.station, Role.CASHIER)
        far = self._member("fern@example.org", "Fee", self.other_station, Role.ADMIN)
        for user in (lead, cashier, self.mara, self.auditor):
            with self.subTest(user=user.username):
                self.assertEqual(self.page(user).status_code, 403)
                self.assertEqual(self.client.post(close).status_code, 403)
        self.assertNotContains(self.page(far), SECRET)
        self.assertEqual(self.client.post(close).status_code, 404)
        response = self.page(self.alex)
        self.assertContains(response, SECRET)
        self.assertContains(response, "nicht bewiesen")
        self.assertIn("no-store", response["Cache-Control"])
        for user in (self.alex, self.auditor):
            self.client.force_login(user)
            self.assertNotContains(self.client.get(reverse("audit_log")), SECRET)
        report.refresh_from_db()
        self.assertIsNone(report.handled_at)

    def test_admin_page_escapes_and_closes(self):
        self.report(message_id=self.written(self.mara), text="<script>alert(1)</script>")
        self.client.force_login(self.alex)
        overview = self.client.get(reverse("administration"))
        self.assertContains(overview, "1 gemeldete Chatnachricht")
        self.assertNotContains(self.page(self.alex), "<script>alert(1)")
        close = reverse("administration_chat_report_close", args=[ChatReport.objects.get().pk])
        self.assertEqual(self.client.get(close).status_code, 405)
        for _ in range(2):
            self.assertRedirects(self.client.post(close), reverse("administration_chat_reports"))
        report = ChatReport.objects.get()
        self.assertEqual(report.handled_by, self.alex)
        self.assertEqual(AuditEvent.objects.filter(action="chat.report_closed").count(), 1)
        self.assertNotContains(self.page(self.alex), close)
        self.assertNotContains(self.client.get(reverse("administration")), "1 gemeldete Chatnachricht")

    def test_housekeeping_deletes_after_30_and_180_days(self):
        now = timezone.now()
        cases = {
            "erledigt alt": (31, 31, True),
            "erledigt neu": (100, 29, False),
            "offen alt": (181, None, True),
            "offen": (179, None, False),
            "spät erledigt": (181, 1, True),
        }
        for number, (text, (created, handled, _gone)) in enumerate(cases.items(), start=1):
            report = ChatReport.objects.create(
                station=self.station,
                reporter=self.alex,
                reported=self.mara,
                scope="station",
                message_id=number,
                message_created_at=now,
                reason="other",
                text=text,
                handled_at=now - timedelta(days=handled) if handled else None,
            )
            ChatReport.objects.filter(pk=report.pk).update(created_at=now - timedelta(days=created))
        counts, failed = run_housekeeping(now)
        self.assertEqual((counts["Chat-Meldungen"], failed), (3, []))
        self.assertEqual(
            set(ChatReport.objects.values_list("text", flat=True)),
            {text for text, (_created, _handled, gone) in cases.items() if not gone},
        )


class MigrationTests(PlusBase):
    def test_existing_messages_count_as_read(self):
        for scope in self.scopes:
            self.written(self.mara, scope)
        migration = import_module("core.migrations.0093_chat_lesestand_beginnt_jetzt")
        for _ in range(2):
            migration.mark_existing_messages_read(apps, mock.Mock(connection=connection))
        self.assertEqual(set(self.unread(self.alex).values()), {0})
        self.assertFalse(ChatReadState.objects.filter(user__in=[self.auditor, self.foreign]).exists())
        self.written(self.mara)
        self.assertEqual(self.unread(self.alex)["station"], 1)
