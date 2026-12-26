"""Verschlüsselte Bilder und Videos im Chat und Push bei neuer Nachricht (ADR-0003)."""

from __future__ import annotations

import json
import re
import uuid
from datetime import timedelta
from unittest.mock import patch

from django.db import IntegrityError, OperationalError, transaction
from django.http import UnreadablePostError
from django.test import Client, SimpleTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import chat_media
from .demo_sandbox import sandbox_upload_bytes
from .management.commands.housekeeping import run_housekeeping
from .models import (
    AuditEvent,
    ChatGroup,
    ChatGroupMember,
    ChatMedia,
    ChatMessage,
    GroupMessage,
    Membership,
    MobilePushDevice,
    PrivateConversation,
    PrivateMessage,
    PushOutbox,
    PushSubscription,
    RateLimit,
)
from .test_chat_api import ChatApiBase, make_envelope

BLOB = b"\x00\xff verschluesselt" + b"t" * 16
UPLOAD = "/api/v1/chat/media/"


class MediaBase(ChatApiBase):
    def setUp(self):
        super().setUp()
        for station in (self.station, self.other_station):
            station.chat_media_enabled = True
            station.save(update_fields=["chat_media_enabled"])
        self.timo = self._member("timo@example.org", "Timo", self.station, Membership.Role.MEMBER)
        for user in (self.alex, self.mara, self.timo, self.foreign):
            self._identity(user)
        low, high = sorted((self.alex, self.mara), key=lambda user: user.pk)
        self.conversation = PrivateConversation.objects.create(station=self.station, user_low=low, user_high=high)
        self.group = ChatGroup.objects.create(station=self.station, name="Früh", created_by=self.alex)
        for user in (self.alex, self.mara):
            ChatGroupMember.objects.create(group=self.group, user=user)
        self.tokens = {user.pk: self._token(user) for user in (self.alex, self.mara, self.timo, self.foreign)}
        self.private_scope = f"private:{self.conversation.pk}"
        self.group_scope = f"group:{self.group.pk}"

    def upload(self, user, scope="station", data=BLOB, content_type="application/octet-stream", **extra):
        return self.client.generic(
            "POST",
            f"{UPLOAD}?scope={scope}",
            data,
            content_type=content_type,
            **self._auth(self.tokens[user.pk]),
            **extra,
        )

    def uploaded(self, user, scope="station", data=BLOB):
        response = self.upload(user, scope, data)
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["id"]

    def send(self, user, scope="station", media_ids=None, recipients=None):
        if scope == "station":
            url, people = reverse("api_v1_chat"), (self.alex, self.mara, self.timo)
        elif scope.startswith("private:"):
            url, people = reverse("api_v1_chat_private_thread", args=[scope[8:]]), (self.alex, self.mara)
        else:
            url, people = reverse("api_v1_chat_group_detail", args=[scope[6:]]), (self.alex, self.mara)
        payload = make_envelope([person.pk for person in recipients or people])
        if media_ids is not None:
            payload["media_ids"] = media_ids
        with self.captureOnCommitCallbacks(execute=True):
            return self._post_json(url, self.tokens[user.pk], payload)

    def fetch(self, user, media_id):
        return self.client.get(f"{UPLOAD}{media_id}/", **self._auth(self.tokens[user.pk]))

    def sent_media(self, user, scope="station"):
        media_id = self.uploaded(user, scope)
        response = self.send(user, scope, [media_id])
        self.assertEqual(response.status_code, 201, response.content)
        return media_id


class UploadTests(MediaBase):
    def test_upload_answers_id_and_expiry_after_retention(self):
        response = self.upload(self.alex)
        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertEqual(set(body), {"ok", "id", "expires_at"})
        media = ChatMedia.objects.get(pk=body["id"])
        self.assertEqual((bytes(media.data), media.size, media.uploader), (BLOB, len(BLOB), self.alex))
        self.assertAlmostEqual(media.expires_at, timezone.now() + timedelta(days=30), delta=timedelta(minutes=1))

    @override_settings(CHAT_MEDIA_RETENTION_DAYS=3)
    def test_retention_setting_counts_from_upload(self):
        media = ChatMedia.objects.get(pk=self.uploaded(self.alex))
        self.assertAlmostEqual(media.expires_at, timezone.now() + timedelta(days=3), delta=timedelta(minutes=1))

    def test_module_flag_needs_chat_and_media_switch(self):
        def flags():
            auth = self._auth(self.tokens[self.alex.pk])
            me = self.client.get(reverse("api_v1_me"), **auth).json()
            overview = self.client.get(reverse("api_v1_overview"), **auth).json()
            return [me["membership"]["station"]["modules"]["chat_media"], overview["modules"]["chat_media"]]

        self.assertEqual(flags(), [True, True])
        self.station.chat_enabled = False
        self.station.save(update_fields=["chat_enabled"])
        self.assertEqual(flags(), [False, False])

    def test_disabled_switch_blocks_upload_send_and_download(self):
        bound, unbound = self.sent_media(self.alex), self.uploaded(self.alex)
        for field in ("chat_media_enabled", "chat_enabled"):
            with self.subTest(field=field):
                setattr(self.station, field, False)
                self.station.save(update_fields=[field])
                self.assertEqual(self.upload(self.alex).status_code, 404)
                self.assertEqual(self.fetch(self.alex, bound).status_code, 404)
                self.assertIn(self.send(self.alex, media_ids=[unbound]).status_code, {404, 422})
                setattr(self.station, field, True)
                self.station.save(update_fields=[field])
        self.assertEqual(ChatMessage.objects.count(), 1)

    def test_text_messages_work_without_media_switch(self):
        self.station.chat_media_enabled = False
        self.station.save(update_fields=["chat_media_enabled"])
        for media_ids in (None, []):
            self.assertEqual(self.send(self.alex, media_ids=media_ids).status_code, 201)

    def test_scope_must_be_a_readable_conversation(self):
        cases = {
            "": 422,
            "alle": 422,
            "private:": 422,
            "private:-1": 422,
            "station:1": 422,
            "private:99999999999999999999": 422,
            "private:999999": 404,
            self.private_scope: 404,
            self.group_scope: 404,
        }
        for scope, status in cases.items():
            with self.subTest(scope=scope):
                self.assertEqual(self.upload(self.timo, scope).status_code, status)
        self.assertEqual(self.upload(self.foreign, self.group_scope).status_code, 404)
        self.assertFalse(ChatMedia.objects.exists())

    def test_size_and_type_are_checked_before_reading(self):
        with patch("django.http.HttpRequest.read", side_effect=AssertionError("Körper gelesen")):
            cases = [
                (413, {"CONTENT_LENGTH": str(8 * 1024 * 1024 + 17)}),
                (411, {"CONTENT_LENGTH": ""}),
                (411, {"CONTENT_LENGTH": "-5"}),
                (422, {"CONTENT_LENGTH": "16"}),
                (415, {"content_type": "image/jpeg"}),
                (415, {"content_type": "multipart/form-data; boundary=x"}),
            ]
            for status, extra in cases:
                with self.subTest(extra=extra):
                    self.assertEqual(self.upload(self.alex, **extra).status_code, status)
        self.assertFalse(ChatMedia.objects.exists())

    def test_largest_allowed_block_and_truncated_body(self):
        self.assertEqual(self.upload(self.alex, data=b"x" * (8 * 1024 * 1024 + 16)).status_code, 201)
        for broken in ({"return_value": BLOB[:-1]}, {"side_effect": UnreadablePostError("abgebrochen")}):
            with self.subTest(broken=broken), patch("django.http.HttpRequest.read", **broken):
                self.assertEqual(self.upload(self.alex).status_code, 400)
        self.assertEqual(ChatMedia.objects.count(), 1)

    @override_settings(CHAT_MEDIA_QUOTA_MB=1)
    def test_quota_per_station(self):
        half = b"x" * (600 * 1024)
        self.uploaded(self.alex, data=half)
        response = self.upload(self.mara, data=half)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "conflict")
        self.assertEqual(self.upload(self.foreign, data=half).status_code, 201)

    def test_unsent_uploads_per_person_are_limited(self):
        with patch.object(chat_media, "MAX_UNBOUND_PER_USER", 2):
            bound = self.sent_media(self.alex)
            other = self.uploaded(self.mara)
            ids = [self.uploaded(self.alex) for _ in range(3)]
        left = {str(pk) for pk in ChatMedia.objects.values_list("pk", flat=True)}
        self.assertEqual(left, {bound, other, *ids[1:]})

    def test_rate_limit_is_shared_between_app_and_web(self):
        with patch.object(chat_media, "UPLOADS_PER_MINUTE", 1):
            self.uploaded(self.alex)
            limited = self.upload(self.alex)
            self.assertEqual((limited.status_code, limited["Retry-After"]), (429, "60"))
            self.client.force_login(self.alex)
            web = self.client.generic(
                "POST", reverse("chat_media_upload") + "?scope=station", BLOB, content_type="application/octet-stream"
            )
            self.assertEqual((web.status_code, web["Retry-After"]), (429, "60"))
            self.assertEqual(self.upload(self.mara).status_code, 201)

    def test_scopes_and_auditor_role(self):
        media_id = self.sent_media(self.alex)
        self.tokens[self.alex.pk] = self._token(self.alex, scopes=["read:me"])
        self.assertEqual(self.upload(self.alex).status_code, 403)
        self.assertEqual(self.fetch(self.alex, media_id).status_code, 403)
        Membership.objects.filter(user=self.mara).update(role=Membership.Role.AUDITOR)
        self.assertEqual(self.upload(self.mara).status_code, 403)
        self.assertEqual(self.fetch(self.mara, media_id).status_code, 403)
        self.assertEqual(self.client.get(f"{UPLOAD}{media_id}/").status_code, 401)


class InactivePeerTests(MediaBase):
    def _set_peer(self, kind, active):
        if kind == "membership":
            Membership.objects.filter(user=self.mara, station=self.station).update(is_active=active)
        else:
            type(self.mara).objects.filter(pk=self.mara.pk).update(is_active=active)

    def test_send_rejects_inactive_peer_but_history_stays_readable(self):
        first = self.send(self.alex, self.private_scope)
        self.assertEqual(first.status_code, 201, first.content)
        message_id = first.json()["id"]
        for kind in ("membership", "account"):
            with self.subTest(kind):
                self._set_peer(kind, False)
                try:
                    api = self.send(self.alex, self.private_scope)
                    self.assertEqual(api.status_code, 403, api.content)
                    self.assertEqual(
                        api.json()["error"]["message"], "Diese Person kann hier keine Nachrichten mehr empfangen."
                    )
                    self.assertEqual(PrivateMessage.objects.count(), 1)
                    history = self.client.get(
                        reverse("api_v1_chat_private_thread", args=[self.conversation.pk]),
                        **self._auth(self.tokens[self.alex.pk]),
                    )
                    self.assertEqual(history.status_code, 200)
                    self.assertEqual([row["id"] for row in history.json()["results"]], [message_id])
                    client = Client()
                    client.force_login(self.alex)
                    url = reverse("private_chat_thread", args=[self.conversation.pk])
                    web = client.post(
                        url,
                        json.dumps(make_envelope([self.alex.pk, self.mara.pk])),
                        content_type="application/json",
                    )
                    self.assertEqual(web.status_code, 400, web.content)
                    self.assertEqual(web.json()["error"], "Diese Person kann hier keine Nachrichten mehr empfangen.")
                    page = client.get(url)
                    self.assertEqual(page.status_code, 200)
                    self.assertIn(str(message_id), page.content.decode())
                    self.assertEqual(PrivateMessage.objects.count(), 1)
                finally:
                    self._set_peer(kind, True)

    def test_repeated_client_id_returns_stored_message_after_peer_left(self):
        body = {**make_envelope([self.alex.pk, self.mara.pk]), "client_id": str(uuid.uuid4())}
        url = reverse("api_v1_chat_private_thread", args=[self.conversation.pk])
        with self.captureOnCommitCallbacks(execute=True):
            first = self._post_json(url, self.tokens[self.alex.pk], body)
        self.assertEqual(first.status_code, 201, first.content)
        self._set_peer("membership", False)
        with self.captureOnCommitCallbacks(execute=True):
            again = self._post_json(url, self.tokens[self.alex.pk], body)
        self.assertEqual(again.status_code, 201, again.content)
        self.assertEqual(again.json()["id"], first.json()["id"])
        self.assertEqual(PrivateMessage.objects.count(), 1)

    def test_media_upload_rejected_for_inactive_peer_in_api_and_web(self):
        upload_url = reverse("chat_media_upload")
        for kind in ("membership", "account"):
            with self.subTest(kind):
                self._set_peer(kind, False)
                try:
                    api = self.upload(self.alex, self.private_scope)
                    self.assertEqual(api.status_code, 422, api.content)
                    client = Client()
                    client.force_login(self.alex)
                    web = client.generic(
                        "POST",
                        f"{upload_url}?scope={self.private_scope}",
                        BLOB,
                        content_type="application/octet-stream",
                    )
                    self.assertEqual(web.status_code, 422, web.content)
                    self.assertFalse(ChatMedia.objects.exists())
                finally:
                    self._set_peer(kind, True)


class BindTests(MediaBase):
    def assert_rejected(self, response):
        self.assertEqual(response.status_code, 422, response.content)

    def message_count(self):
        return ChatMessage.objects.count() + PrivateMessage.objects.count() + GroupMessage.objects.count()

    def test_binds_in_every_conversation(self):
        for scope, field in (
            ("station", "station_message"),
            (self.private_scope, "private_message"),
            (self.group_scope, "group_message"),
        ):
            with self.subTest(scope=scope):
                media_id = self.uploaded(self.alex, scope)
                response = self.send(self.alex, scope, [media_id])
                self.assertEqual(response.status_code, 201)
                media = ChatMedia.objects.get(pk=media_id)
                self.assertEqual(getattr(media, f"{field}_id"), response.json()["id"])
                self.assertEqual(self.fetch(self.mara, media_id).content, BLOB)

    def test_foreign_reused_and_unknown_media_are_rejected_alike(self):
        used = self.sent_media(self.alex)
        cases = {
            "andere Person": self.uploaded(self.mara),
            "andere Wache": self.uploaded(self.foreign),
            "schon gesendet": used,
            "unbekannt": str(uuid.uuid4()),
        }
        messages = set()
        for name, media_id in cases.items():
            with self.subTest(name):
                response = self.send(self.alex, media_ids=[media_id])
                self.assert_rejected(response)
                messages.add(response.json()["error"]["message"])
        self.assertEqual(len(messages), 1)
        self.assertEqual(self.message_count(), 1)

    def test_wrong_conversation_is_rejected(self):
        second = ChatGroup.objects.create(station=self.station, name="Spät", created_by=self.alex)
        for user in (self.alex, self.mara):
            ChatGroupMember.objects.create(group=second, user=user)
        scopes = ["station", self.private_scope, self.group_scope, f"group:{second.pk}"]
        media = {scope: self.uploaded(self.alex, scope) for scope in scopes}
        for source in scopes:
            for target in scopes:
                if source != target:
                    with self.subTest(source=source, target=target):
                        self.assert_rejected(self.send(self.alex, target, [media[source]]))
        self.assertEqual(self.message_count(), 0)

    def test_malformed_media_ids(self):
        media_id = self.uploaded(self.alex)
        for value in (media_id, [media_id, media_id], ["x"], [1], [None], {"id": media_id}, 0, ""):
            with self.subTest(value=value):
                payload = {**make_envelope([self.alex.pk, self.mara.pk, self.timo.pk]), "media_ids": value}
                self.assert_rejected(self._post_json(reverse("api_v1_chat"), self.tokens[self.alex.pk], payload))
        self.assertEqual(self.message_count(), 0)

    def test_old_or_expired_upload_cannot_be_sent(self):
        now = timezone.now()
        for change in ({"created_at": now - timedelta(hours=25)}, {"expires_at": now - timedelta(seconds=1)}):
            with self.subTest(change=change):
                media_id = self.uploaded(self.alex)
                ChatMedia.objects.filter(pk=media_id).update(**change)
                self.assert_rejected(self.send(self.alex, media_ids=[media_id]))

    def test_failed_send_keeps_nothing_and_media_stays_usable(self):
        media_id = self.uploaded(self.alex)
        with patch("core.chat_delivery.audit", side_effect=OperationalError), self.assertRaises(OperationalError):
            self.send(self.alex, media_ids=[media_id])
        self.assertEqual(self.message_count(), 0)
        self.assertEqual(self.send(self.alex, media_ids=[media_id]).status_code, 201)

    def test_feed_and_audit_do_not_reveal_media(self):
        media_id = self.sent_media(self.alex)
        feed = self.client.get(reverse("api_v1_chat"), **self._auth(self.tokens[self.mara.pk]))
        self.assertNotIn(media_id, feed.content.decode())
        event = AuditEvent.objects.get(action="chat.message_created")
        self.assertNotIn(media_id, json.dumps(event.metadata))

    def test_database_refuses_inconsistent_scope(self):
        base = {"station": self.station, "uploader": self.alex, "data": b"", "size": 0, "expires_at": timezone.now()}
        for fields in (
            {"scope": "station", "group": self.group},
            {"scope": "private"},
            {"scope": "group", "conversation": self.conversation},
            {"scope": "private", "conversation": self.conversation, "group": self.group},
        ):
            with self.subTest(fields=fields), self.assertRaises(IntegrityError), transaction.atomic():
                ChatMedia.objects.create(**base, **fields)


class DownloadTests(MediaBase):
    def test_headers(self):
        response = self.fetch(self.mara, self.sent_media(self.alex))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/octet-stream")
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(response["Content-Length"], str(len(BLOB)))

    def test_only_conversation_members(self):
        for scope in (self.private_scope, self.group_scope):
            media_id = self.sent_media(self.alex, scope)
            for user in (self.timo, self.foreign):
                with self.subTest(scope=scope, user=user.username):
                    self.assertEqual(self.fetch(user, media_id).status_code, 404)
        self.assertEqual(self.fetch(self.foreign, self.sent_media(self.alex)).status_code, 404)

    def test_removed_group_member_loses_access(self):
        media_id = self.sent_media(self.alex, self.group_scope)
        self.assertEqual(self.fetch(self.mara, media_id).status_code, 200)
        ChatGroupMember.objects.filter(group=self.group, user=self.mara).delete()
        self.assertEqual(self.fetch(self.mara, media_id).status_code, 404)
        self.assertEqual(self.upload(self.mara, self.group_scope).status_code, 404)

    def test_unsent_media_is_not_served(self):
        media_id = self.uploaded(self.alex)
        for user in (self.alex, self.mara):
            self.assertEqual(self.fetch(user, media_id).status_code, 404)

    def test_expired_answers_410_before_and_after_housekeeping(self):
        media_id = self.sent_media(self.alex)
        ChatMedia.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.fetch(self.mara, media_id).status_code, 410)
        run_housekeeping()
        self.assertEqual(self.fetch(self.mara, media_id).status_code, 410)
        media = ChatMedia.objects.get(pk=media_id)
        self.assertEqual((bytes(media.data), media.size), (b"", 0))
        self.assertTrue(ChatMessage.objects.filter(pk=media.station_message_id).exists())
        self.assertEqual(self.fetch(self.foreign, media_id).status_code, 404)

    def test_download_has_its_own_limit(self):
        media_id = self.sent_media(self.alex)
        RateLimit.objects.all().delete()
        with patch.object(chat_media, "DOWNLOADS_PER_MINUTE", 2):
            self.assertEqual([self.fetch(self.mara, media_id).status_code for _ in range(3)], [200, 200, 429])
        self.assertFalse(RateLimit.objects.filter(bucket="default").exists())


class CleanupTests(MediaBase):
    def test_hiding_message_deletes_media(self):
        media_id = self.sent_media(self.alex)
        message = ChatMessage.objects.get()
        self.client.force_login(self.mara)
        self.client.post(reverse("chat_hide", args=[message.pk]))
        self.assertTrue(ChatMedia.objects.filter(pk=media_id).exists())
        self.client.force_login(self.alex)
        self.client.post(reverse("chat_hide", args=[message.pk]))
        message.refresh_from_db()
        self.assertTrue(message.is_hidden)
        self.assertFalse(ChatMedia.objects.exists())
        self.assertEqual(self.fetch(self.mara, media_id).status_code, 404)

    def test_hidden_message_is_blocked_and_purged_even_without_the_view(self):
        media_id = self.sent_media(self.alex, self.private_scope)
        PrivateMessage.objects.update(is_hidden=True)
        self.assertEqual(self.fetch(self.mara, media_id).status_code, 404)
        chat_media.purge_chat_media()
        self.assertFalse(ChatMedia.objects.exists())

    def test_housekeeping_deletes_unsent_after_a_day_and_keeps_the_rest(self):
        old, fresh, bound = self.uploaded(self.alex), self.uploaded(self.alex), self.sent_media(self.alex)
        ChatMedia.objects.filter(pk__in=[old, bound]).update(created_at=timezone.now() - timedelta(hours=25))
        run_housekeeping()
        self.assertEqual({str(pk) for pk in ChatMedia.objects.values_list("pk", flat=True)}, {fresh, bound})
        self.assertEqual(self.fetch(self.mara, bound).content, BLOB)

    @override_settings(CHAT_MEDIA_QUOTA_MB=1)
    def test_expired_media_frees_quota(self):
        big = b"x" * (900 * 1024)
        self.send(self.alex, media_ids=[self.uploaded(self.alex, data=big)])
        self.assertEqual(self.upload(self.alex, data=big).status_code, 409)
        ChatMedia.objects.update(expires_at=timezone.now())
        chat_media.purge_chat_media()
        self.assertEqual(self.upload(self.alex, data=big).status_code, 201)

    def test_deleting_message_or_conversation_deletes_media(self):
        self.sent_media(self.alex, self.private_scope)
        self.sent_media(self.alex, self.group_scope)
        PrivateMessage.objects.all().delete()
        self.group.delete()
        self.assertFalse(ChatMedia.objects.exists())

    def test_demo_upload_budget_counts_media(self):
        self.uploaded(self.alex)
        sandbox = type("Sandbox", (), {"station": self.station, "station_id": self.station.pk})()
        self.assertEqual(sandbox_upload_bytes(sandbox), len(BLOB))


class WebTests(MediaBase):
    def web_upload(self, client, scope="station", **extra):
        return client.generic(
            "POST",
            f"{reverse('chat_media_upload')}?scope={scope}",
            BLOB,
            content_type="application/octet-stream",
            **extra,
        )

    def test_csrf_and_login_required(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.alex)
        self.assertEqual(self.web_upload(client).status_code, 403)
        page = client.get(reverse("station_settings")).content.decode()
        token = re.search(r'<meta name="csrf-token" content="([^"]+)"', page)[1]
        self.assertEqual(self.web_upload(client, HTTP_X_CSRFTOKEN=token).status_code, 201)
        self.assertEqual(self.web_upload(Client()).status_code, 302)

    def test_send_and_download_in_station_and_private_chat(self):
        self.client.force_login(self.alex)
        everyone = [self.alex.pk, self.mara.pk, self.timo.pk]
        for scope, url, ids in (
            ("station", reverse("chat"), everyone),
            (self.private_scope, reverse("private_chat_thread", args=[self.conversation.pk]), everyone[:2]),
        ):
            with self.subTest(scope=scope):
                media_id = self.web_upload(self.client, scope).json()["id"]
                payload = json.dumps({**make_envelope(ids), "media_ids": [media_id]})
                sent = self.client.post(url, payload, content_type="application/json")
                self.assertEqual(sent.status_code, 200, sent.content)
                again = self.client.post(url, payload, content_type="application/json")
                self.assertEqual(again.status_code, 422)
                self.assertIsInstance(again.json()["error"], str)
                download = self.client.get(reverse("chat_media_download", args=[media_id]))
                self.assertEqual(download.content, BLOB)
                self.assertIn("no-store", download["Cache-Control"])

    def test_foreign_people_and_auditor(self):
        media_id = self.sent_media(self.alex, self.private_scope)
        url = reverse("chat_media_download", args=[media_id])
        for user in (self.timo, self.foreign):
            self.client.force_login(user)
            self.assertEqual(self.client.get(url).status_code, 404)
            self.assertEqual(self.web_upload(self.client, self.private_scope).status_code, 404)
        Membership.objects.filter(user=self.mara).update(role=Membership.Role.AUDITOR)
        self.client.force_login(self.mara)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.web_upload(self.client).status_code, 403)

    def test_switch_is_admin_only_off_by_default_and_audited(self):
        self.assertFalse(type(self.station)().chat_media_enabled)
        self.station.chat_media_enabled = False
        self.station.save(update_fields=["chat_media_enabled"])
        data = {"name": self.station.name, "tasks_enabled": "on", "chat_media_enabled": "on"}
        self.client.force_login(self.mara)
        self.assertEqual(self.client.post(reverse("station_settings"), data).status_code, 403)
        self.client.force_login(self.alex)
        self.assertContains(self.client.get(reverse("station_settings")), "Bilder und kurze Videos im Chat")
        self.assertEqual(self.client.post(reverse("station_settings"), data).status_code, 302)
        self.station.refresh_from_db()
        self.assertTrue(self.station.chat_media_enabled)
        event = AuditEvent.objects.filter(action="station.settings_updated").latest("pk")
        self.assertIn("chat_media_enabled", event.metadata["fields"])


@override_settings(WEB_PUSH_ENABLED=True, PUSH_RELAY_URL="https://push.example.org/v1/push")
class PushTests(MediaBase):
    def setUp(self):
        super().setUp()
        self.subs, self.devices = {}, {}
        for user in (self.alex, self.mara, self.timo, self.foreign):
            station = self.other_station if user == self.foreign else self.station
            self.subs[user.pk] = PushSubscription.objects.create(
                user=user, station=station, endpoint=f"https://push.example.org/{user.pk}", p256dh="p", auth="a"
            )
            self.devices[user.pk] = MobilePushDevice.objects.create(
                user=user, station=station, platform="ios", token=f"geraet-{user.pk}"
            )

    def recipients(self):
        return sorted(PushOutbox.objects.values_list("user_id", flat=True))

    def test_station_message_reaches_everyone_but_the_author(self):
        self.send(self.alex)
        self.assertEqual(self.recipients(), sorted([self.mara.pk, self.timo.pk] * 2))

    def test_private_and_group_reach_only_the_others_with_url(self):
        for scope, url in (
            (self.private_scope, f"/chat/privat/{self.conversation.pk}/"),
            (self.group_scope, f"/chat/gruppe/{self.group.pk}/"),
        ):
            with self.subTest(scope=scope):
                PushOutbox.objects.all().delete()
                self.send(self.alex, scope)
                self.assertEqual(self.recipients(), [self.mara.pk] * 2)
                self.assertEqual({row.payload["url"] for row in PushOutbox.objects.all()}, {url})

    def test_payload_names_neither_sender_nor_content(self):
        self.send(self.alex, self.group_scope, [self.uploaded(self.alex, self.group_scope)])
        for row in PushOutbox.objects.all():
            self.assertEqual(set(row.payload), {"title", "body", "url"})
            text = json.dumps(row.payload, ensure_ascii=False)
            for secret in ("Alex", "alex", self.group.name, "AAAABBBBCCCC", self.station.name):
                self.assertNotIn(secret, text)

    def test_one_open_row_per_device_and_conversation(self):
        for _ in range(3):
            self.send(self.alex, self.private_scope)
        self.assertEqual(PushOutbox.objects.count(), 2)
        self.send(self.alex, self.group_scope)
        self.assertEqual(PushOutbox.objects.count(), 4)
        PushOutbox.objects.update(status=PushOutbox.Status.SENT)
        self.send(self.alex, self.private_scope)
        self.assertEqual(PushOutbox.objects.filter(status=PushOutbox.Status.PENDING).count(), 2)

    def test_new_message_shortens_the_wait_after_an_outage(self):
        """Nach einem Ausfall des Relays darf eine neue Nachricht nicht stundenlang stumm bleiben."""
        self.send(self.alex, self.private_scope)
        now = timezone.now()
        waiting, claimed = PushOutbox.objects.order_by("pk")
        PushOutbox.objects.filter(pk=waiting.pk).update(attempts=5, next_attempt_at=now + timedelta(hours=6))
        # Vom Worker reserviert: Ein zweiter Versuch jetzt würde doppelt zustellen.
        lease = now + timedelta(seconds=300)
        PushOutbox.objects.filter(pk=claimed.pk).update(next_attempt_at=lease)
        self.send(self.alex, self.group_scope)
        waiting.refresh_from_db()
        self.assertEqual(waiting.next_attempt_at, now + timedelta(hours=6))
        self.send(self.alex, self.private_scope)
        waiting.refresh_from_db()
        claimed.refresh_from_db()
        self.assertLess(waiting.next_attempt_at, timezone.now() + timedelta(seconds=61))
        self.assertEqual(claimed.next_attempt_at, lease)
        self.assertEqual(PushOutbox.objects.filter(dedupe_key__startswith="chat:private:").count(), 2)

    def test_reused_phone_or_browser_does_not_get_the_previous_persons_push(self):
        from .management.commands.push_worker import process_once

        self.send(self.alex, self.private_scope)
        device = self.devices[self.mara.pk]
        response = self._post_json(
            reverse("api_v1_push_devices"), self.tokens[self.timo.pk], {"platform": "ios", "token": device.token}
        )
        self.assertEqual(response.status_code, 201)
        self.client.force_login(self.timo)
        endpoint = "https://updates.push.services.mozilla.com/wpush/v2/geteilt"
        PushSubscription.objects.filter(pk=self.subs[self.mara.pk].pk).update(endpoint=endpoint)
        with patch("core.account_views.web_push_enabled", return_value=True):
            response = self.client.post(
                reverse("push_settings"),
                data=json.dumps({"endpoint": endpoint, "keys": {"p256dh": "p", "auth": "a"}}),
                content_type="application/json",
            )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(MobilePushDevice.objects.get(token=device.token).user, self.timo)
        self.assertEqual(PushSubscription.objects.get(endpoint=endpoint).user, self.timo)
        with (
            patch("core.management.commands.push_worker.webpush") as webpush,
            patch("core.management.commands.push_worker.urllib.request.build_opener") as opener,
        ):
            process_once()
        webpush.assert_not_called()
        opener.assert_not_called()
        self.assertEqual(set(PushOutbox.objects.values_list("status", flat=True)), {PushOutbox.Status.DISCARDED})

    def test_given_up_row_ends_even_if_the_audit_fails(self):
        """Ein Datenbankfehler beim Audit bricht die Transaktion ab; der Status muss trotzdem stehen."""
        from .management.commands import push_worker

        def broken_audit(**kwargs):
            transaction.set_rollback(True)
            raise OperationalError("permission denied")

        for finish, status in (
            (push_worker._schedule_retry, PushOutbox.Status.DISCARDED),
            (push_worker._mark_failed, PushOutbox.Status.FAILED),
        ):
            row = PushOutbox.objects.create(
                station=self.station, user=self.mara, payload={}, attempts=PushOutbox.MAX_ATTEMPTS - 1
            )
            with (
                self.subTest(status=status),
                patch.object(push_worker, "audit", side_effect=broken_audit),
                self.assertLogs("core.management.commands.push_worker", "ERROR"),
            ):
                finish(row, "relay HTTP 500")
            row.refresh_from_db()
            self.assertEqual((row.status, row.attempts), (status, PushOutbox.MAX_ATTEMPTS))

    def test_other_push_rows_are_not_deduplicated(self):
        for _ in range(2):
            PushOutbox.objects.create(station=self.station, user=self.mara, payload={})
        self.assertEqual(PushOutbox.objects.count(), 2)

    def test_inactive_people_and_auditors_get_nothing(self):
        Membership.objects.filter(user=self.mara).update(role=Membership.Role.AUDITOR)
        Membership.objects.filter(user=self.timo).update(is_active=False)
        self.send(self.alex, recipients=[self.alex])
        self.send(self.alex, self.private_scope)
        self.assertEqual(PushOutbox.objects.count(), 0)

    def test_removed_group_member_gets_nothing(self):
        ChatGroupMember.objects.filter(user=self.mara).delete()
        self.assertEqual(self.send(self.alex, self.group_scope, recipients=[self.alex]).status_code, 201)
        self.assertEqual(PushOutbox.objects.count(), 0)

    def test_disabled_channels(self):
        with override_settings(WEB_PUSH_ENABLED=False):
            self.send(self.alex, self.private_scope)
        self.assertEqual(PushOutbox.objects.exclude(device=None).count(), 1)
        self.assertEqual(PushOutbox.objects.count(), 1)
        PushOutbox.objects.all().delete()
        with override_settings(PUSH_RELAY_URL=""):
            self.send(self.alex, self.private_scope)
        self.assertEqual(PushOutbox.objects.exclude(subscription=None).count(), 1)
        self.assertEqual(PushOutbox.objects.count(), 1)

    def test_push_failure_never_blocks_the_message(self):
        with (
            patch.object(PushOutbox.objects, "bulk_create", side_effect=OperationalError("kaputt")),
            self.assertLogs("django.test", "ERROR"),
        ):
            response = self.send(self.alex)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(ChatMessage.objects.count(), 1)

    def test_rejected_message_sends_no_push(self):
        self.assertEqual(self.send(self.alex, media_ids=[str(uuid.uuid4())]).status_code, 422)
        self.assertEqual(PushOutbox.objects.count(), 0)

    def test_query_count_does_not_grow_with_recipients(self):
        from .chat_delivery import _enqueue_push

        everyone = {self.alex.pk, self.mara.pk, self.timo.pk}
        for recipients in ({self.mara.pk}, everyone):
            PushOutbox.objects.all().delete()
            # Savepoint, zwei Abfragen, ein Einfügen, Wartezeit kürzen, Savepoint-Ende.
            with self.assertNumQueries(6):
                _enqueue_push(self.station, recipients, "station:1", url="/chat/")

    def test_removing_group_member_discards_only_their_open_push(self):
        ChatGroupMember.objects.create(group=self.group, user=self.timo)
        with self.captureOnCommitCallbacks(execute=True):
            response = self._post_json(
                reverse("api_v1_chat_group_detail", args=[self.group.pk]),
                self.tokens[self.alex.pk],
                make_envelope([self.alex.pk, self.mara.pk, self.timo.pk]),
            )
        self.assertEqual(response.status_code, 201, response.content)
        removed = self._post_json(
            reverse("api_v1_chat_group_members", args=[self.group.pk]),
            self.tokens[self.alex.pk],
            {"remove": [self.mara.pk]},
        )
        self.assertEqual(removed.status_code, 200, removed.content)
        mara_rows = PushOutbox.objects.filter(user=self.mara)
        timo_rows = PushOutbox.objects.filter(user=self.timo)
        self.assertTrue(mara_rows.exists())
        self.assertEqual(set(mara_rows.values_list("status", flat=True)), {PushOutbox.Status.DISCARDED})
        self.assertEqual(set(timo_rows.values_list("status", flat=True)), {PushOutbox.Status.PENDING})

    def test_message_enqueued_after_leaving_group_sends_no_push(self):
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            response = self._post_json(
                reverse("api_v1_chat_group_detail", args=[self.group.pk]),
                self.tokens[self.alex.pk],
                make_envelope([self.alex.pk, self.mara.pk]),
            )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(len(callbacks), 1)
        removed = self._post_json(
            reverse("api_v1_chat_group_members", args=[self.group.pk]),
            self.tokens[self.alex.pk],
            {"remove": [self.mara.pk]},
        )
        self.assertEqual(removed.status_code, 200, removed.content)
        for callback in callbacks:
            callback()
        self.assertFalse(PushOutbox.objects.exists())


@override_settings(WEB_PUSH_ENABLED=True, PUSH_RELAY_URL="")
class PushWorkerRaceTests(MediaBase):
    def setUp(self):
        super().setUp()
        for user in (self.mara, self.timo):
            PushSubscription.objects.create(
                user=user,
                station=self.station,
                endpoint=f"https://push.example.org/{user.pk}",
                p256dh="p",
                auth="a",
            )

    def test_worker_does_not_send_or_overwrite_discarded_row(self):
        from .management.commands import push_worker

        self.send(self.alex, self.private_scope)
        row = PushOutbox.objects.get()
        claimed = push_worker._claim_batch(timezone.now(), 10)
        self.assertEqual([item.pk for item in claimed], [row.pk])
        PushOutbox.objects.filter(pk=row.pk).update(status=PushOutbox.Status.DISCARDED, error_message="blocked")
        with patch.object(push_worker, "webpush") as webpush:
            push_worker._deliver(claimed[0])
        webpush.assert_not_called()
        row.refresh_from_db()
        self.assertEqual((row.status, row.error_message), (PushOutbox.Status.DISCARDED, "blocked"))

    def test_status_updates_are_conditional_on_pending(self):
        from .management.commands import push_worker

        for finish, message in (
            (push_worker._mark_sent, None),
            (push_worker._schedule_retry, "boom"),
            (push_worker._mark_failed, "boom"),
        ):
            with self.subTest(finish.__name__):
                row = PushOutbox.objects.create(
                    station=self.station,
                    user=self.mara,
                    subscription=PushSubscription.objects.get(user=self.mara),
                    payload={},
                    dedupe_key="",
                )
                PushOutbox.objects.filter(pk=row.pk).update(status=PushOutbox.Status.DISCARDED, error_message="blocked")
                if message is None:
                    finish(row)
                else:
                    finish(row, message)
                row.refresh_from_db()
                self.assertEqual(
                    (row.status, row.attempts, row.error_message),
                    (PushOutbox.Status.DISCARDED, 0, "blocked"),
                )

    def test_discard_during_delivery_is_not_overwritten_by_sent(self):
        from .management.commands import push_worker

        self.send(self.alex, self.private_scope)
        row = PushOutbox.objects.get()

        def discard(*args, **kwargs):
            PushOutbox.objects.filter(pk=row.pk).update(status=PushOutbox.Status.DISCARDED, error_message="blocked")

        with patch.object(push_worker, "webpush", side_effect=discard):
            push_worker.process_once()
        row.refresh_from_db()
        self.assertEqual((row.status, row.error_message, row.sent_at), (PushOutbox.Status.DISCARDED, "blocked", None))

    def test_discard_during_delivery_is_not_reset_by_retry(self):
        from .management.commands import push_worker

        self.send(self.alex, self.private_scope)
        row = PushOutbox.objects.get()

        def discard_then_fail(*args, **kwargs):
            PushOutbox.objects.filter(pk=row.pk).update(status=PushOutbox.Status.DISCARDED, error_message="blocked")
            raise RuntimeError("network")

        with patch.object(push_worker, "webpush", side_effect=discard_then_fail):
            push_worker.process_once()
        row.refresh_from_db()
        self.assertEqual((row.status, row.attempts, row.error_message), (PushOutbox.Status.DISCARDED, 0, "blocked"))

    def test_vanished_subscription_does_not_overwrite_discarded_row(self):
        from .management.commands import push_worker

        subscription = PushSubscription.objects.get(user=self.mara)
        row = PushOutbox.objects.create(
            station=self.station,
            user=self.mara,
            subscription=subscription,
            payload={},
            dedupe_key="",
        )
        PushSubscription.objects.filter(pk=subscription.pk).delete()
        PushOutbox.objects.filter(pk=row.pk).update(status=PushOutbox.Status.DISCARDED, error_message="blocked")
        with patch.object(push_worker, "webpush") as webpush:
            push_worker._deliver(row)
        webpush.assert_not_called()
        row.refresh_from_db()
        self.assertEqual((row.status, row.error_message), (PushOutbox.Status.DISCARDED, "blocked"))

    def test_new_message_during_delivery_gets_its_own_pending_row(self):
        from .management.commands import push_worker

        self.send(self.alex, self.private_scope)
        claimed = push_worker._claim_batch(timezone.now(), 10)
        self.assertEqual(len(claimed), 1)
        claimed_ids = {row.pk for row in claimed}
        self.send(self.alex, self.private_scope)
        fresh = PushOutbox.objects.filter(status=PushOutbox.Status.PENDING).exclude(pk__in=claimed_ids)
        self.assertEqual(fresh.count(), 1)
        for row in claimed:
            push_worker._mark_sent(row)
        self.assertEqual(PushOutbox.objects.filter(status=PushOutbox.Status.PENDING).count(), 1)
        self.assertEqual(
            set(PushOutbox.objects.filter(status=PushOutbox.Status.SENT).values_list("pk", flat=True)),
            claimed_ids,
        )

    def test_repeated_failures_with_new_messages_keep_one_open_row(self):
        from .management.commands import push_worker

        self.send(self.alex, self.private_scope)

        def fail_and_send(*args, **kwargs):
            self.send(self.alex, self.private_scope)
            self.send(self.alex, self.private_scope)
            raise RuntimeError("outage")

        with patch.object(push_worker, "webpush", side_effect=fail_and_send):
            for _ in range(3):
                PushOutbox.objects.filter(status=PushOutbox.Status.PENDING).update(
                    next_attempt_at=timezone.now() - timedelta(seconds=1)
                )
                push_worker.process_once()
                self.assertEqual(PushOutbox.objects.filter(status=PushOutbox.Status.PENDING).count(), 1)
        pending = PushOutbox.objects.get(status=PushOutbox.Status.PENDING)
        self.assertNotIn(":claimed:", pending.dedupe_key)

    def test_new_message_after_failure_pulls_waiting_row_forward(self):
        from .management.commands import push_worker

        self.send(self.alex, self.private_scope)
        with patch.object(push_worker, "webpush", side_effect=RuntimeError("outage")):
            push_worker.process_once()
        row = PushOutbox.objects.get()
        self.assertEqual(row.status, PushOutbox.Status.PENDING)
        self.assertNotIn(":claimed:", row.dedupe_key)
        original = row.dedupe_key
        PushOutbox.objects.filter(pk=row.pk).update(attempts=5, next_attempt_at=timezone.now() + timedelta(hours=6))
        self.send(self.alex, self.private_scope)
        row.refresh_from_db()
        self.assertEqual(PushOutbox.objects.filter(status=PushOutbox.Status.PENDING).count(), 1)
        self.assertEqual((row.pk, row.dedupe_key), (row.pk, original))
        self.assertLess(row.next_attempt_at, timezone.now() + timedelta(seconds=61))

    def test_failed_row_is_superseded_when_newer_row_exists(self):
        from .management.commands import push_worker

        self.send(self.alex, self.private_scope)
        old = PushOutbox.objects.get()
        claimed = push_worker._claim_batch(timezone.now(), 10)
        self.send(self.alex, self.private_scope)
        newer = PushOutbox.objects.exclude(pk=old.pk).get()
        original = newer.dedupe_key
        push_worker._schedule_retry(claimed[0], "boom")
        old.refresh_from_db()
        newer.refresh_from_db()
        self.assertEqual((old.status, old.error_message), (PushOutbox.Status.DISCARDED, "superseded"))
        self.assertEqual((newer.status, newer.dedupe_key), (PushOutbox.Status.PENDING, original))
        self.assertFalse(AuditEvent.objects.filter(action="push.outbox_failed").exists())

    def test_retry_without_dedupe_key_keeps_it_empty(self):
        from .management.commands import push_worker

        row = PushOutbox.objects.create(
            station=self.station,
            user=self.mara,
            subscription=PushSubscription.objects.get(user=self.mara),
            payload={},
            dedupe_key="",
        )
        with patch.object(push_worker, "webpush", side_effect=RuntimeError("outage")):
            push_worker.process_once()
        row.refresh_from_db()
        self.assertEqual((row.status, row.attempts, row.dedupe_key), (PushOutbox.Status.PENDING, 1, ""))


class SettingsTests(SimpleTestCase):
    def test_limits_match_contract(self):
        self.assertEqual(chat_media.MAX_BYTES, 8 * 1024 * 1024 + 16)
        self.assertEqual(chat_media.MAX_PER_MESSAGE, 1)
        self.assertEqual(chat_media.UNBOUND_LIFETIME, timedelta(hours=24))
