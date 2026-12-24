"""Push nur an aktive Mitglieder; Avatare mit begrenzter Pixelzahl."""

from __future__ import annotations

from io import BytesIO
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from PIL import Image

from core.avatars import process_avatar_upload
from core.management.commands.push_worker import process_once
from core.models import HandoverEntry, Membership, MobilePushDevice, PushOutbox, PushSubscription, Station
from core.push import _enqueue_outbox_rows


def png(width, height):
    buffer = BytesIO()
    Image.new("RGB", (width, height), (200, 30, 30)).save(buffer, format="PNG")
    return buffer.getvalue()


class PushRecipientsTests(TestCase):
    def setUp(self):
        self.station = Station.objects.create(name="RW Nord", slug="rw-nord", city="Nordstadt")
        self.author = User.objects.create_user("autor", password="x-test-pass-123")
        Membership.objects.create(user=self.author, station=self.station, role=Membership.Role.MEMBER)
        self.handover = HandoverEntry.objects.create(
            station=self.station,
            author=self.author,
            title="Dringend",
            details="Text",
            category=HandoverEntry.Category.STATION,
        )

    def subscriber(self, name, **membership):
        user = User.objects.create_user(name, password="x-test-pass-123")
        Membership.objects.create(user=user, station=self.station, role=Membership.Role.MEMBER, **membership)
        PushSubscription.objects.create(
            user=user,
            station=self.station,
            endpoint=f"https://push.example/{name}",
            p256dh="k",
            auth="a",
        )
        return user

    def test_only_active_members_receive_the_push(self):
        active = self.subscriber("aktiv")
        self.subscriber("ehemalig", is_active=False)
        locked = self.subscriber("gesperrt")
        locked.is_active = False
        locked.save(update_fields=["is_active"])

        created = _enqueue_outbox_rows(self.handover, self.author)

        self.assertEqual(created, 1)
        self.assertEqual(list(PushOutbox.objects.values_list("user_id", flat=True)), [active.pk])

    def _enqueued(self, name):
        user = self.subscriber(name)
        MobilePushDevice.objects.create(user=user, station=self.station, platform="ios", token=f"t-{name}")
        _enqueue_outbox_rows(self.handover, self.author)
        return user, PushOutbox.objects.get(user=user)

    def _assert_nothing_is_delivered(self, user, row):
        with patch("core.management.commands.push_worker.webpush") as webpush:
            process_once()
        self.assertNotIn(f"https://push.example/{user.username}", str(webpush.call_args_list))
        row.refresh_from_db()
        self.assertEqual(row.status, PushOutbox.Status.DISCARDED)
        self.assertFalse(PushSubscription.objects.filter(user=user).exists())
        self.assertFalse(MobilePushDevice.objects.filter(user=user).exists())

    def test_deactivated_membership_discards_open_push(self):
        user, row = self._enqueued("ausgeschieden")
        colleague = self.subscriber("bleibt")
        _enqueue_outbox_rows(self.handover, user)
        admin = User.objects.create_user("chefin", password="x-test-pass-123")
        Membership.objects.create(user=admin, station=self.station, role=Membership.Role.ADMIN)
        self.client.force_login(admin)
        response = self.client.post(
            reverse("membership_update", args=[user.station_memberships.get().pk]),
            {"role": Membership.Role.MEMBER},
        )
        self.assertRedirects(response, reverse("team"), fetch_redirect_response=False)
        self._assert_nothing_is_delivered(user, row)
        self.assertTrue(PushSubscription.objects.filter(user=colleague).exists())
        self.assertEqual(PushOutbox.objects.get(user=colleague).status, PushOutbox.Status.SENT)

    def test_deactivated_account_discards_open_push(self):
        user, row = self._enqueued("gesperrt")
        user.is_active = False
        user.save(update_fields=["is_active"])
        self._assert_nothing_is_delivered(user, row)

    def test_subscription_of_a_locked_account_gets_no_new_rows(self):
        # update() löst kein Signal aus: Der Filter beim Einreihen muss allein genügen.
        user = self.subscriber("gesperrt")
        User.objects.filter(pk=user.pk).update(is_active=False)
        self.assertEqual(_enqueue_outbox_rows(self.handover, self.author), 0)


class AvatarLimitTests(SimpleTestCase):
    def upload(self, data):
        return SimpleUploadedFile("bild.png", data, content_type="image/png")

    def test_normal_image_is_accepted(self):
        data, content_type = process_avatar_upload(self.upload(png(800, 600)))
        self.assertEqual(content_type, "image/jpeg")
        self.assertTrue(data.startswith(b"\xff\xd8"))

    def test_image_with_too_many_pixels_is_rejected(self):
        with self.assertRaises(ValidationError):
            process_avatar_upload(self.upload(png(6000, 6000)))

    def test_truncated_image_is_rejected_as_form_error(self):
        with self.assertRaises(ValidationError):
            process_avatar_upload(self.upload(png(800, 600)[:200]))
