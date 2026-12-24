"""Verwaltung: Handlungen anderer Rollen und anderer Wachen, Schutz der Server-Konten, Spuren im Audit."""

from __future__ import annotations

import json
from datetime import timedelta

from django.contrib.auth.models import User
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from core.administration import ENTRIES
from core.display_models import DisplayToken
from core.models import (
    AuditEvent,
    CalendarFeedToken,
    EmployeeActivation,
    Membership,
    RegistrationRequest,
    TotpDevice,
)
from core.terminal import set_station_code
from core.terminal_models import StationTerminal, TerminalPairing
from core.test_administration_forms import SECRET, FormsTestCase
from core.test_administration_rights import FUNCTIONS

Role = Membership.Role


@override_settings(TERMINAL_ENABLED=True)
class ForeignHandsTests(FormsTestCase):
    """Ein fehlender Link schützt nichts: Jede Handlung prüft selbst Rolle und Wache."""

    def objects(self, station):
        """Je ein Objekt der Wache, das sich in der Verwaltung ändern lässt."""
        tag = station.slug
        person = User.objects.create_user(f"person-{tag}")
        TotpDevice.objects.create(user=person, secret="x", is_confirmed=True)
        waiting = User.objects.create_user(f"wartet-{tag}")
        invited = User.objects.create_user(f"gast-{tag}", is_active=False)
        return {
            "member": Membership.objects.create(user=person, station=station, role=Role.MEMBER),
            "registration": RegistrationRequest.objects.create(user=waiting, preferred_station=station),
            "invite": EmployeeActivation.objects.create(
                station=station,
                user=invited,
                token_hash=f"{tag:x<64}",
                expires_at=timezone.now() + timedelta(days=1),
                created_by=self.admin,
            ),
            "display": DisplayToken.objects.create(station=station, label=SECRET, token_hash=f"d-{tag}"),
            "feed": CalendarFeedToken.objects.create(
                station=station, label=SECRET, token=f"f-{tag}", created_by=self.admin
            ),
            "terminal": StationTerminal.objects.create(
                station=station, label=SECRET, token_hash=f"t-{tag}", created_by=self.admin
            ),
        }

    def actions(self, found):
        """(Adresse, Formulardaten, Objekt) – alles, was nur der Master-Admin darf."""
        member, terminal = found["member"], reverse("terminal_admin")
        return [
            (reverse("membership_update", args=[member.pk]), {"role": Role.ADMIN, "is_active": "on"}, member),
            (reverse("membership_mfa_reset", args=[member.pk]), {}, member),
            (reverse("membership_password_reset", args=[member.pk]), {"way": "personal"}, member),
            (reverse("registration_reject", args=[found["registration"].pk]), {}, found["registration"]),
            (reverse("team_invite_revoke", args=[found["invite"].pk]), {}, found["invite"]),
            (reverse("display_token_configure", args=[found["display"].pk]), {}, found["display"]),
            (reverse("display_token_revoke", args=[found["display"].pk]), {}, found["display"]),
            (terminal, {"action": "revoke", "terminal_id": found["terminal"].pk}, found["terminal"]),
            (terminal, {"action": "pair-member", "membership_id": member.pk}, member),
        ]

    def state(self, found):
        return [type(obj).objects.filter(pk=obj.pk).values().get() for obj in found.values()] + [
            TotpDevice.objects.count(),
            TerminalPairing.objects.count(),
            AuditEvent.objects.count(),
        ]

    def test_other_roles_and_functions_can_do_nothing(self):
        found = self.objects(self.station)
        before = self.state(found)
        plain = [
            ("station_settings", {"name": "Übernommen"}),
            ("presentation_settings", {"order": "chat"}),
            ("legal_settings", {"operator_name": "Übernommen"}),
            ("integrations", {"action": "email_remove"}),
            ("display_token_create", {"label": "x"}),
            ("display_tokens", {"action": "save_modules"}),
            ("terminal_admin", {"action": "generate-code"}),
            ("team_user_create", {"username": "x"}),
            ("team_create", {"user": "1"}),
            ("team_invite_create", {"username": "x"}),
        ]
        requests = [(url, data) for url, data, _obj in self.actions(found)]
        requests += [(reverse(name), data) for name, data in plain]
        for role in (Role.MEMBER, Role.SHIFT_LEAD, Role.CASHIER, Role.AUDITOR):
            Membership.objects.filter(pk=self.membership.pk).update(role=role, **dict.fromkeys(FUNCTIONS, True))
            for url, data in requests:
                with self.subTest(role=role, url=url):
                    self.assertEqual(self.client.post(url, data).status_code, 403)
        self.assertEqual(self.state(found), before)

    def test_admin_pages_stay_closed_for_everyone_else(self):
        """Gegenprobe zur Sichtbarkeit: Was nur der Master-Admin sieht, öffnet auch nur er."""
        # Eigene Einstellung bzw. Lesezugriff: für andere erlaubt, in der Verwaltung nur nicht gezeigt.
        open_elsewhere = {"api_tokens_manage", "push_settings", "audit_log", "audit_report", "admin:index"}
        names = {entry.url_name for entry in ENTRIES if entry.roles == (Role.ADMIN,)} - open_elsewhere
        self.assertGreater(len(names), 15)
        for role in (Role.MEMBER, Role.SHIFT_LEAD, Role.CASHIER, Role.AUDITOR):
            Membership.objects.filter(pk=self.membership.pk).update(role=role, **dict.fromkeys(FUNCTIONS, True))
            for name in sorted(names):
                with self.subTest(role=role, page=name):
                    self.assertEqual(self.client.get(reverse(name)).status_code, 403)

    def test_master_admin_cannot_touch_another_station(self):
        found = self.objects(self.other)
        before = self.state(found)
        for url, data, obj in self.actions(found):
            with self.subTest(url=url, data=data):
                self.assertIn(self.client.post(url, data).status_code, (302, 404))
                self.assertEqual(
                    type(obj).objects.filter(pk=obj.pk).values().get(), before[list(found.values()).index(obj)]
                )
        self.client.post(reverse("calendar_feed_manage"), {"action": "revoke", "token_id": found["feed"].pk})
        self.client.post(reverse("display_tokens"), {"action": "save_modules"})
        # Einzige Spur: die Änderung an den eigenen Displays (keine vorhanden).
        after = self.state(found)
        self.assertEqual(after[:-1], before[:-1])
        self.assertEqual(self.last_audit("display.link_updated").metadata["displays"], 0)
        for name in ("team", "team_invites", "display_tokens", "calendar_feed_manage", "terminal_admin"):
            page = self.client.get(reverse(name))
            self.assertNotContains(page, SECRET)
            self.assertNotContains(page, "rw-sued")


@override_settings(TERMINAL_ENABLED=True)
class TakeoverTests(FormsTestCase):
    def pair(self, member):
        return self.client.post(
            reverse("terminal_admin"), {"action": "pair-member", "membership_id": member.pk}, follow=True
        )

    def test_no_phone_pairing_for_accounts_that_run_the_server(self):
        """Der Handy-QR meldet als diese Person an: nicht für die Server-Verwaltung."""
        for flag in ("is_staff", "is_superuser"):
            with self.subTest(flag=flag):
                account = User.objects.create_user(f"betrieb-{flag}", **{flag: True})
                member = Membership.objects.create(user=account, station=self.station, role=Role.MEMBER)
                self.assertContains(self.pair(member), "Für dieses Konto ist das nicht möglich.")
                self.assertFalse(TerminalPairing.objects.exists())
                self.assertFalse(AuditEvent.objects.filter(action="terminal.pairing_created").exists())
        # Eigenes Handy und andere Mitglieder: wie bisher.
        User.objects.filter(pk=self.admin.pk).update(is_staff=True)
        self.pair(self.membership)
        self.assertEqual(TerminalPairing.objects.count(), 1)
        colleague = User.objects.create_user("kollegin")
        self.pair(Membership.objects.create(user=colleague, station=self.station, role=Role.MEMBER))
        self.assertEqual(TerminalPairing.objects.count(), 2)

    def test_new_station_code_asks_first_when_one_is_in_use(self):
        question = "Neuen Wachen-Code erzeugen? Der bisherige gilt dann nicht mehr."
        self.assertNotContains(self.client.get(reverse("terminal_admin")), question)
        set_station_code(self.station, "4827", set_by=self.admin)
        self.assertContains(self.client.get(reverse("terminal_admin")), question)

    def test_address_set_by_the_admin_leaves_a_trace_without_the_address(self):
        """An diese Adresse geht später das Einmalpasswort."""
        people = {
            "membership.user_created": ("team_user_create", {"password1": "Lang-genug-4711"}),
            "activation.created": ("team_invite_create", {}),
        }
        for action, (name, extra) in people.items():
            for mail in ("", "neu@example.org"):
                with self.subTest(action=action, mail=mail):
                    data = {"username": f"{name}{len(mail)}", "email": mail, "role": Role.MEMBER} | extra
                    if extra:
                        data["password2"] = extra["password1"]
                    self.client.post(reverse(name), data)
                    metadata = self.last_audit(action).metadata
                    self.assertEqual("email" in metadata["fields"], bool(mail))
                    self.assertNotIn("example.org", json.dumps(metadata))
