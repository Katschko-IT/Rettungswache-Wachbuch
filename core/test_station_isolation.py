"""Umfassender Wachentrennungs-Test über alle Web- und API-Routen (Roadmap 0.29, Teil D).

Belegt die Invariante aus ``AGENTS.md`` § 4: „Jede fachliche Abfrage bleibt
an ``request.membership.station`` gebunden.“

1. Rekursives Einsammeln aller Routen über ``django.urls.get_resolver()``.
2. Vollständigkeitsprüfung: Jede Nicht-Admin-Route steht in genau einer der
   Listen (``WEB_OBJECT_ROUTES``, ``API_OBJECT_ROUTES``, ``WEB_LIST_ROUTES``,
   ``API_LIST_ROUTES`` oder ``AUSNAHMEN``). Neue Routen lassen den Test
   sofort fehlschlagen, bis sie geprüft oder bewusst ausgenommen werden.
3. Jede Objekt-Route von Wache B wird durch Admin (bzw. Kassenwart) von Wache A
   aufgerufen (GET und/oder POST/PATCH/PUT/DELETE); erwartet wird Abweisung
   (403/404 oder sichere Weiterleitung ohne Fremddaten) sowie unveränderter
   DB-Stand in Wache B.
4. Jede wachengebundene Übersichts-/Export-/API-Listenroute wird als Wache A
   abgerufen und darf keine Kennwörter/Kanarienzeichen von Wache B enthalten.
"""

from __future__ import annotations

import io
import json
import secrets
from datetime import timedelta

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.urls import URLPattern, URLResolver, get_resolver, reverse
from django.utils import timezone
from PIL import Image, PngImagePlugin

from coffee.models import CoffeeCashMovement, CoffeeEntry, CoffeeFund, CoffeeParticipant
from core.api.views import DEFAULT_MOBILE_SCOPES, generate_api_token
from core.diagnostics_models import ErrorEvent
from core.disinfection_plan import ensure_default_levels
from core.display_models import DisplayToken
from core.feedback_models import Feedback
from core.fleet_models import DisinfectionLevel, Vehicle
from core.models import (
    ApiToken,
    CalendarEvent,
    CalendarFeedToken,
    ChatGroup,
    ChatGroupMember,
    ChatMedia,
    ChatMessage,
    ChatReport,
    Checklist,
    ChecklistCompletion,
    ChecklistItem,
    HandoverAttachment,
    HandoverEntry,
    InstallationSetup,
    Membership,
    NewsAttachment,
    NewsPost,
    PinboardAttachment,
    PinboardNote,
    PrivateConversation,
    QrLoginRequest,
    RegistrationRequest,
    SecureMail,
    SecureMailRecipient,
    Station,
    StationTask,
    UserCryptoIdentity,
    UserProfile,
    WebAuthnCredential,
)
from core.mpg_models import DeviceRoutineCheck, MedicalDevice
from core.notification_models import UserNotification
from core.orga_models import SOPDocument, SOPRevision, StationContact
from core.setup_wizard import create_employee_invite
from core.wachalltag_models import Defect, DefectAttachment, InventoryItem, StationAsset
from core.warehouse_models import ItemBatch, MedicalItem, StockItem, StorageLocation
from safety.models import SafetyForm, SafetySession
from safety.services import publish_revision
from wiki.services import create_article

B_CANARY = "WACHE-BETA-GEHEIM-7391"
B_STATION_NAME = "Wache Beta Geheim 7391"
B_USER_CANARY = "betageheim7391"
CANARY_MARKERS = (B_CANARY, B_STATION_NAME, B_USER_CANARY)

FAKE_CRYPTO_PAYLOAD = {
    "ciphertext": "AAAABBBBCCCC",
    "nonce": "AAAAAAAAAAAA",
    "key_wraps": {},
}

# Alle Parameter-Routen im Web, die an Wachen-/Benutzerobjekte gebunden sind.
# Jeder Eintrag definiert die abzurufenden HTTP-Methoden, die Resolver-Funktion
# für die URL-Parameter von Wache B sowie optionale Nutzdaten/Rollen.
WEB_OBJECT_ROUTES: dict[str, dict] = {
    "avatar_image": {
        "methods": ["GET"],
        "kwargs": lambda fx: {"user_id": fx["member_b"].pk},
    },
    "passkey_delete": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"pk": fx["passkey_b"].pk},
    },
    "qr_login_status": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"login_id": fx["qr_req_b"].pk},
    },
    "qr_login_confirm": {
        "methods": ["GET", "POST"],
        "kwargs": lambda fx: {"login_id": fx["qr_req_b"].pk},
    },
    "qr_login_passkey_options": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"login_id": fx["qr_req_b"].pk},
    },
    "qr_login_passkey_verify": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"login_id": fx["qr_req_b"].pk},
        "json": {"credential": {}},
        "setup_session": lambda session, fx: session.__setitem__(
            "qr_passkey_challenge",
            {"challenge": "AAAA", "login_id": str(fx["qr_req_b"].pk)},
        ),
    },
    "qr_login_deny": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"login_id": fx["qr_req_b"].pk},
    },
    "qr_login_exchange": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"login_id": fx["qr_req_b"].pk},
    },
    "feedback_status": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"pk": fx["feedback_b"].pk},
        "post": {"status": "done"},
    },
    "feedback_delete": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"pk": fx["feedback_b"].pk},
    },
    "wiki_detail": {
        "methods": ["GET"],
        "kwargs": lambda fx: {"pk": fx["wiki_b"].pk},
    },
    "wiki_edit": {
        "methods": ["GET", "POST"],
        "kwargs": lambda fx: {"pk": fx["wiki_b"].pk},
        "post": {"title": "Geaendert", "body": "Geaendert"},
    },
    "wiki_archive": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"pk": fx["wiki_b"].pk},
    },
    "wiki_restore": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"pk": fx["wiki_b"].pk},
    },
    "notification_read": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"pk": fx["notif_b"].pk},
    },
    "handover_detail": {
        "methods": ["GET", "POST"],
        "kwargs": lambda fx: {"pk": fx["handover_b"].pk},
    },
    "handover_edit": {
        "methods": ["GET", "POST"],
        "kwargs": lambda fx: {"pk": fx["handover_b"].pk},
        "post": {"title": "Geaendert", "details": "Geaendert", "category": "station"},
    },
    "handover_status": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"pk": fx["handover_b"].pk},
        "post": {"status": "done"},
    },
    "defect_detail_web": {
        "methods": ["GET", "POST"],
        "kwargs": lambda fx: {"pk": fx["defect_b"].pk},
        "post": {"status": "done"},
    },
    "defect_attachment_web": {
        "methods": ["GET"],
        "kwargs": lambda fx: {"pk": fx["defect_att_b"].pk},
    },
    "handover_attachment": {
        "methods": ["GET"],
        "kwargs": lambda fx: {"pk": fx["handover_att_b"].pk},
    },
    "display_token_revoke": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"pk": fx["display_token_b"].pk},
    },
    "display_token_configure": {
        "methods": ["GET", "POST"],
        "kwargs": lambda fx: {"pk": fx["display_token_b"].pk},
    },
    "mpg_device_detail": {
        "methods": ["GET"],
        "kwargs": lambda fx: {"slug": fx["device_b"].slug},
    },
    "mpg_device_edit": {
        "methods": ["GET", "POST"],
        "kwargs": lambda fx: {"slug": fx["device_b"].slug},
        "post": {"name": "Geaendert"},
    },
    "mpg_routine_check": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"slug": fx["device_b"].slug},
        "post": {"battery_ok": "on", "visual_ok": "on", "function_ok": "on"},
    },
    "mpg_routine_check_storno": {
        "methods": ["POST"],
        "kwargs": lambda fx: {
            "slug": fx["device_b"].slug,
            "check_id": fx["device_check_b"].pk,
        },
    },
    "mpg_routine_check_storno_by_pk": {
        "methods": ["POST"],
        "kwargs": lambda fx: {
            "pk": fx["device_b"].pk,
            "check_id": fx["device_check_b"].pk,
        },
    },
    "mpg_maintenance_create": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"slug": fx["device_b"].slug},
    },
    "mpg_training_create": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"slug": fx["device_b"].slug},
    },
    "mpg_device_defect": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"slug": fx["device_b"].slug},
    },
    "mpg_device_release": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"slug": fx["device_b"].slug},
    },
    "mpg_device_retire": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"slug": fx["device_b"].slug},
    },
    "mpg_device_reactivate": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"slug": fx["device_b"].slug},
    },
    "mpg_device_qr": {
        "methods": ["GET"],
        "kwargs": lambda fx: {"slug": fx["device_b"].slug},
    },
    "warehouse_item_detail": {
        "methods": ["GET"],
        "kwargs": lambda fx: {"slug": fx["med_item_b"].slug},
    },
    "warehouse_item_edit": {
        "methods": ["GET", "POST"],
        "kwargs": lambda fx: {"slug": fx["med_item_b"].slug},
        "post": {"name": "Geaendert"},
    },
    "warehouse_batch_create": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"slug": fx["med_item_b"].slug},
    },
    "warehouse_stock_transfer": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"batch_id": fx["batch_b"].pk},
    },
    "warehouse_stock_consume": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"batch_id": fx["batch_b"].pk},
    },
    "administration_checklist_edit": {
        "methods": ["GET", "POST"],
        "kwargs": lambda fx: {"pk": fx["checklist_b"].pk},
    },
    "administration_location_edit": {
        "methods": ["GET", "POST"],
        "kwargs": lambda fx: {"pk": fx["location_b"].pk},
    },
    "administration_disinfectant_edit": {
        "methods": ["GET", "POST"],
        "kwargs": lambda fx: {"pk": fx["disinfectant_b"].pk},
    },
    "fleet_disinfection_level_confirm": {
        "methods": ["GET", "POST"],
        "kwargs": lambda fx: {"pk": fx["disinfection_level_b"].pk},
    },
    "fleet_vehicle_detail": {
        "methods": ["GET"],
        "kwargs": lambda fx: {"slug": fx["vehicle_b"].slug},
    },
    "fleet_vehicle_edit": {
        "methods": ["GET", "POST"],
        "kwargs": lambda fx: {"slug": fx["vehicle_b"].slug},
        "post": {"call_sign": "Geaendert"},
    },
    "fleet_vehicle_status_change": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"slug": fx["vehicle_b"].slug},
        "post": {"tactical_status": "workshop"},
    },
    "fleet_vehicle_disinfection_create": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"slug": fx["vehicle_b"].slug},
    },
    "fleet_vehicle_handover_create": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"slug": fx["vehicle_b"].slug},
    },
    "fleet_vehicle_defect_report": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"slug": fx["vehicle_b"].slug},
    },
    "fleet_vehicle_retire": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"slug": fx["vehicle_b"].slug},
    },
    "fleet_vehicle_reactivate": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"slug": fx["vehicle_b"].slug},
    },
    "fleet_vehicle_qr": {
        "methods": ["GET"],
        "kwargs": lambda fx: {"slug": fx["vehicle_b"].slug},
    },
    "safety_training_detail": {
        "methods": ["GET"],
        "kwargs": lambda fx: {"pk": fx["safety_form_b"].pk},
    },
    "safety_training_confirm": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"pk": fx["safety_form_b"].pk},
    },
    "safety_form_edit": {
        "methods": ["GET", "POST"],
        "kwargs": lambda fx: {"pk": fx["safety_form_b"].pk},
        "post": {"title": "Geaendert"},
    },
    "safety_session_create": {
        "methods": ["GET", "POST"],
        "kwargs": lambda fx: {"pk": fx["safety_form_b"].pk},
    },
    "safety_training_status": {
        "methods": ["GET"],
        "kwargs": lambda fx: {"pk": fx["safety_form_b"].pk},
    },
    "safety_session_signlist": {
        "methods": ["GET"],
        "kwargs": lambda fx: {
            "pk": fx["safety_form_b"].pk,
            "session_pk": fx["safety_session_b"].pk,
        },
    },
    "sop_detail": {
        "methods": ["GET"],
        "kwargs": lambda fx: {"slug": fx["sop_b"].slug},
    },
    "sop_edit": {
        "methods": ["GET", "POST"],
        "kwargs": lambda fx: {"slug": fx["sop_b"].slug},
        "post": {"title": "Geaendert"},
    },
    "sop_acknowledge": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"slug": fx["sop_b"].slug},
    },
    "sop_remind": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"slug": fx["sop_b"].slug},
    },
    "sop_revision_create": {
        "methods": ["GET", "POST"],
        "kwargs": lambda fx: {"slug": fx["sop_b"].slug},
    },
    "sop_export_audit": {
        "methods": ["GET"],
        "kwargs": lambda fx: {"slug": fx["sop_b"].slug},
    },
    "contact_delete": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"pk": fx["contact_b"].pk},
    },
    "pinboard_attachment": {
        "methods": ["GET"],
        "kwargs": lambda fx: {"pk": fx["pinboard_att_b"].pk},
    },
    "news_detail": {
        "methods": ["GET", "POST"],
        "kwargs": lambda fx: {"pk": fx["news_b"].pk},
        "post": {"action": "acknowledge"},
    },
    "news_attachment": {
        "methods": ["GET"],
        "kwargs": lambda fx: {"pk": fx["news_att_b"].pk},
    },
    "calendar_event_ics": {
        "methods": ["GET"],
        "kwargs": lambda fx: {"pk": fx["event_b"].pk},
    },
    "coffee_cash_received": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"user_id": fx["member_b"].pk},
        "also_cashier": True,
    },
    "coffee_email_reminder": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"user_id": fx["member_b"].pk},
        "also_cashier": True,
    },
    "coffee_waive": {
        "methods": ["POST"],
        "kwargs": lambda fx: {
            "user_id": fx["member_b"].pk,
            "period": fx["coffee_period_b"],
        },
        "also_cashier": True,
    },
    "coffee_correct": {
        "methods": ["GET", "POST"],
        "kwargs": lambda fx: {"pk": fx["coffee_entry_b"].pk},
        "post": {"reason": "Geaendert"},
        "also_cashier": True,
    },
    "coffee_movement_correct": {
        "methods": ["GET", "POST"],
        "kwargs": lambda fx: {"pk": fx["coffee_movement_b"].pk},
        "post": {"reason": "Geaendert"},
        "also_cashier": True,
    },
    "task_edit": {
        "methods": ["GET", "POST"],
        "kwargs": lambda fx: {"pk": fx["task_b"].pk},
        "post": {"title": "Geaendert"},
    },
    "task_toggle": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"pk": fx["task_b"].pk},
    },
    "checklist_complete": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"pk": fx["checklist_b"].pk},
    },
    "checklist_history": {
        "methods": ["GET"],
        "kwargs": lambda fx: {"pk": fx["checklist_b"].pk},
    },
    "checklist_runs_export": {
        "methods": ["GET"],
        "kwargs": lambda fx: {"pk": fx["checklist_b"].pk},
    },
    "checklist_run_detail": {
        "methods": ["GET"],
        "kwargs": lambda fx: {"pk": fx["checklist_run_b"].pk},
    },
    "pinboard_edit": {
        "methods": ["GET", "POST"],
        "kwargs": lambda fx: {"pk": fx["pinboard_b"].pk},
        "post": {"title": "Geaendert", "body": "Geaendert"},
    },
    "pinboard_pin": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"pk": fx["pinboard_b"].pk},
    },
    "pinboard_archive": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"pk": fx["pinboard_b"].pk},
    },
    "chat_hide": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"pk": fx["chat_msg_b"].pk},
    },
    "administration_chat_report_close": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"pk": fx["chat_report_b"].pk},
    },
    "chat_group_thread": {
        "methods": ["GET", "POST"],
        "kwargs": lambda fx: {"pk": fx["chat_group_b"].pk},
        "json": FAKE_CRYPTO_PAYLOAD,
    },
    "chat_group_updates": {
        "methods": ["GET"],
        "kwargs": lambda fx: {"pk": fx["chat_group_b"].pk},
    },
    "chat_group_members": {
        "methods": ["GET", "POST"],
        "kwargs": lambda fx: {"pk": fx["chat_group_b"].pk},
    },
    "private_chat_updates": {
        "methods": ["GET"],
        "kwargs": lambda fx: {"pk": fx["private_conv_b"].pk},
    },
    "private_chat_thread": {
        "methods": ["GET", "POST"],
        "kwargs": lambda fx: {"pk": fx["private_conv_b"].pk},
        "json": FAKE_CRYPTO_PAYLOAD,
    },
    "chat_media_download": {
        "methods": ["GET"],
        "kwargs": lambda fx: {"pk": fx["chat_media_b"].pk},
    },
    "secure_mail_detail": {
        "methods": ["GET"],
        "kwargs": lambda fx: {"pk": fx["secure_mail_b"].pk},
    },
    "registration_reject": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"pk": fx["registration_b"].pk},
    },
    "team_invite_revoke": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"pk": fx["activation_b"].pk},
    },
    "membership_update": {
        "methods": ["GET", "POST"],
        "kwargs": lambda fx: {"pk": fx["membership_member_b"].pk},
        "post": {"role": Membership.Role.MEMBER, "is_active": "on"},
    },
    "membership_password_reset": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"pk": fx["membership_member_b"].pk},
    },
    "membership_mfa_reset": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"pk": fx["membership_member_b"].pk},
    },
}

# Alle Parameter-Routen der Token-API (core/api/).
API_OBJECT_ROUTES: dict[str, dict] = {
    "api_v1_handover_detail": {
        "methods": ["GET"],
        "kwargs": lambda fx: {"pk": fx["handover_b"].pk},
    },
    "api_v1_handover_status": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"pk": fx["handover_b"].pk},
        "json": {"status": "done"},
    },
    "api_v1_handover_acks": {
        "methods": ["GET"],
        "kwargs": lambda fx: {"pk": fx["handover_b"].pk},
    },
    "api_v1_handover_ack": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"pk": fx["handover_b"].pk},
    },
    "api_v1_defect_detail": {
        "methods": ["GET", "PATCH"],
        "kwargs": lambda fx: {"pk": fx["defect_b"].pk},
        "json": {"description": "Fremdzugriff"},
    },
    "api_v1_defect_status": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"pk": fx["defect_b"].pk},
        "json": {"status": "done"},
    },
    "api_v1_defect_attachments": {
        "methods": ["GET", "POST"],
        "kwargs": lambda fx: {"pk": fx["defect_b"].pk},
        "json": {},
    },
    "api_v1_attachment_download": {
        "methods": ["GET"],
        "kwargs": lambda fx: {"pk": fx["defect_att_b"].pk},
    },
    "api_v1_asset_status": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"asset_id": fx["asset_b"].asset_id},
        "json": {"status": "ready"},
    },
    "api_v1_inventory_checkout": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"item_id": fx["inventory_b"].item_id},
    },
    "api_v1_inventory_checkin": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"item_id": fx["inventory_b"].item_id},
    },
    "api_v1_uebergabe_detail": {
        "methods": ["GET"],
        "kwargs": lambda fx: {"pk": fx["handover_b"].pk},
    },
    "api_v1_uebergabe_status": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"pk": fx["handover_b"].pk},
        "json": {"status": "done"},
    },
    "api_v1_checkliste_erledigt": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"pk": fx["checklist_b"].pk},
        "json": {"note": "Fremdzugriff"},
    },
    "api_v1_checkliste_abschluss": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"pk": fx["checklist_b"].pk},
        "json": {"note": "Fremdzugriff"},
    },
    "api_v1_checkliste_schedule": {
        "methods": ["GET", "PUT", "DELETE"],
        "kwargs": lambda fx: {"pk": fx["checklist_b"].pk},
        "json": {"interval": "daily"},
    },
    "api_v1_checkliste_zwischenstand": {
        "methods": ["GET", "POST", "PUT"],
        "kwargs": lambda fx: {"pk": fx["checklist_b"].pk},
        "json": {"note": "Fremdzugriff"},
    },
    "api_v1_chat_private_thread": {
        "methods": ["GET", "POST"],
        "kwargs": lambda fx: {"pk": fx["private_conv_b"].pk},
        "json": FAKE_CRYPTO_PAYLOAD,
    },
    "api_v1_chat_media_download": {
        "methods": ["GET"],
        "kwargs": lambda fx: {"pk": fx["chat_media_b"].pk},
    },
    "api_v1_post_detail": {
        "methods": ["GET"],
        "kwargs": lambda fx: {"pk": fx["secure_mail_b"].pk},
    },
    "api_v1_chat_group_detail": {
        "methods": ["GET", "POST"],
        "kwargs": lambda fx: {"pk": fx["chat_group_b"].pk},
        "json": FAKE_CRYPTO_PAYLOAD,
    },
    "api_v1_chat_group_members": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"pk": fx["chat_group_b"].pk},
        "json": {"add": []},
    },
    "api_v1_notification_read": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"pk": fx["notif_b"].pk},
    },
    "api_v1_task_status": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"pk": fx["task_b"].pk},
        "json": {"date": "2026-12-25", "done": True},
    },
    "api_v1_sop_ack": {
        "methods": ["POST"],
        "kwargs": lambda fx: {"pk": fx["sop_b"].pk},
        "json": {},
    },
}

# Wachengebundene Listen-, Übersichts-, Druck- und Export-Routen im Web (GET).
# Keine dieser Antworten darf Kanarienzeichen von Wache B enthalten.
WEB_LIST_ROUTES: dict[str, dict] = {
    "dashboard": {"status": 200},
    "handover_list": {"status": 200},
    "defects_web": {"status": 200},
    "wiki_index": {"status": 200},
    "mpg_dashboard": {"status": 200},
    "mpg_geraetepass": {"status": 200},
    "mpg_export_bestandsverzeichnis": {"status": 200},
    "mpg_retired_list": {"status": 200},
    "warehouse_dashboard": {"status": 200},
    "warehouse_reorder_proposal": {"status": 200},
    "warehouse_export_fefo": {"status": 200},
    "fleet_dashboard": {"status": 200},
    "fleet_disinfection_levels_manage": {"status": 200},
    "administration_checklists": {"status": 200},
    "administration_locations": {"status": 200},
    "administration_disinfectants": {"status": 200},
    "administration_chat_reports": {"status": 200},
    "fleet_export_csv": {"status": 200},
    "fleet_retired_list": {"status": 200},
    "safety_dashboard": {"status": 200},
    "safety_trainings": {"status": 200},
    "orga_dashboard": {"status": 200},
    "news_index": {"status": 200},
    "assets_inventory_web": {"status": 200},
    "checklist_schedules_web": {"status": 200},
    "wachalltag_reports_web": {"status": 200},
    "calendar": {"status": 200},
    "calendar_feed_ics": {"status": 200},
    "birthdays": {"status": 200},
    "coffee": {"status": 200},
    "coffee_cash": {"status": 200},
    "coffee_book": {"status": 403, "cashier_status": 200},
    "coffee_ledger": {"status": 403, "cashier_status": 200},
    "coffee_export": {"status": 403, "cashier_status": 200},
    "tasks_today": {"status": 200},
    "tasks_week": {"status": 200},
    "tasks_month": {"status": 200},
    "tasks_manage": {"status": 200},
    "checklists": {"status": 200},
    "pinboard": {"status": 200},
    "chat": {"status": 200},
    "chat_updates": {"status": 200},
    "chat_list": {"status": 200},
    "chat_overview": {"status": 200},
    "chat_groups": {"status": 200},
    "private_chat_home": {"status": 200},
    "secure_mail_inbox": {"status": 200},
    "station_member_keys": {"status": 200},
    "team": {"status": 200},
    "team_invites": {"status": 200},
    "audit_log": {"status": 200},
    "audit_report": {"status": 200},
    "display_tokens": {"status": 200},
    "paper_hub": {"status": 200},
    "paper_deadlines": {"status": 200},
    "paper_phonebook": {"status": 200},
    "paper_checklists": {"status": 200},
    "paper_vehicle_handover": {"status": 200},
    "paper_disinfection": {"status": 200},
    "paper_device_checks": {"status": 200},
    "error_events": {"status": 200},
    "support_export": {"status": 200},
    "feedback_inbox": {"status": 404},
}

# Wachengebundene Listen-Endpunkte der Token-API (GET).
API_LIST_ROUTES: tuple[str, ...] = (
    "api_v1_me",
    "api_v1_overview",
    "api_v1_handovers",
    "api_v1_uebergaben",
    "api_v1_defects",
    "api_v1_assets",
    "api_v1_inventory",
    "api_v1_reports",
    "api_v1_kalender",
    "api_v1_kaffeekasse",
    "api_v1_checklisten",
    "api_v1_chat",
    "api_v1_chat_keys",
    "api_v1_chat_private",
    "api_v1_post",
    "api_v1_chat_groups",
    "api_v1_chat_overview",
    "api_v1_pinnwand",
    "api_v1_notifications",
    "api_v1_sops",
    "api_v1_tasks",
    "api_v1_vehicle_locks",
)

# Öffentliche, persönliche oder rein wachenlokale Endpunkte ohne Fremdwachen-Objektparameter.
AUSNAHMEN: dict[str, str] = {
    # Öffentliche System-, Statik-, Rechtstext- und Marketing-Routen
    "healthz": "Öffentlicher Healthcheck ohne Wachendaten.",
    "<unnamed>:favicon.ico": "Statische Weiterleitung auf das App-Icon.",
    "<unnamed>:django-admin/password_change/": "Weiterleitung zum eigenen Konto, ohne Wachendaten.",
    "web_manifest": "Öffentliches Web-App-Manifest ohne Wachendaten.",
    "service_worker": "Öffentlicher Service-Worker ohne Wachendaten.",
    "offline": "Öffentliche Offline-Seite ohne Wachendaten.",
    "privacy": "Öffentliche Datenschutzerklärung (nur Betreiber-Profile, keine Wachendaten).",
    "legal_notice": "Öffentliches Impressum ohne fachliche Wachendaten.",
    "landing": "Öffentliche Startseite ohne Wachendaten.",
    "vorfuehrung": "Öffentliche Produktvorführung ohne Wachendaten.",
    "install_guide": "Öffentliche Selbstbetriebs-Anleitung ohne Wachendaten.",
    "it_privacy": "Öffentliche IT-/Datenschutz-Informationsseite ohne Wachendaten.",
    "feedback": "Öffentliches Rückmelde-Formular ohne Wachendaten.",
    "access": "Hinweisseite für angemeldete Konten ohne aktive Wachenmitgliedschaft.",
    "set_language": "Globale Spracheinstellung im Session-/Cookie-Kontext.",
    "more": "Globales Menü ohne fachliche Wachendaten.",
    "administration": "Verwaltung der eigenen Wache, ohne Objektparameter (Zahlen: core/test_administration.py).",
    "administration_checklist_create": "Leeres Formular der eigenen Wache (core/test_administration_forms.py).",
    "administration_location_create": "Leeres Formular; fremde Orte lehnt core/test_administration_forms.py ab.",
    "administration_disinfectant_create": "Leeres Formular der eigenen Wache (core/test_administration_forms.py).",
    "administration_roles": "Rechteübersicht aus dem Code, ohne Wachendaten und Objektparameter.",
    "help_index": "Statisches Hilfeverzeichnis aus Paketdaten.",
    "help_article": "Statischer Hilfeartikel aus Paketdaten (slug benennt Artikel, kein Wachenobjekt).",
    "system_status": "Technischer Systemzustand der Installation ohne Wachendaten.",
    "feeds": "Externe RSS-/Lage-Feeds ohne fachliche Fremdwachenobjekte.",
    # Anmeldung, Konto, MFA, Passkeys, persönliche Einstellungen
    "login": "Öffentliche Anmeldeseite.",
    "password_reset_request": "Öffentliche Seite „Passwort vergessen?“; antwortet für jedes Konto gleich.",
    "register": "Öffentliche Registrierungsseite.",
    "logout": "Abmelde-Endpunkt der eigenen Session.",
    "account_home": "Persönliches Kontoprofil des angemeldeten Benutzers.",
    "crypto_setup": "Persönliche Schlüsselverwaltung des angemeldeten Benutzers.",
    "crypto_bundle": "Persönliches Schlüsselpaket des angemeldeten Benutzers.",
    "mfa_verify": "Zweiter Faktor für die laufende eigene Anmeldung.",
    "mfa_setup": "Persönliche MFA-Einrichtung.",
    "mfa_authenticator": "Eigene Authenticator-App hinzufügen oder übertragen.",
    "mfa_disable": "Deaktivieren der eigenen MFA.",
    "mfa_hint_later": "Legt den eigenen Hinweis auf den zweiten Faktor in diesem Browser weg.",
    "passkey_login_options": "Öffentliche WebAuthn-Anmeldeoptionen.",
    "passkey_login_verify": "Öffentliche WebAuthn-Anmeldeprüfung.",
    "passkey_mfa_options": "WebAuthn-MFA-Optionen der eigenen Session.",
    "passkey_mfa_verify": "WebAuthn-MFA-Prüfung der eigenen Session.",
    "passkey_register_options": "Passkey-Registrierungsoptionen für eigenes Konto.",
    "passkey_register_verify": "Passkey-Registrierungsprüfung für eigenes Konto.",
    "api_tokens_manage": "Verwaltung der eigenen App-Tokens.",
    "mobile_setup_qr": "QR-Code für eigenes App-Token.",
    "qr_login_wait": "Öffentliche Warteseite für QR-Anmeldung.",
    "qr_login_start": "Startet eine neue anonyme QR-Anmelde-Transaktion.",
    "qr_login_manual": "Manuelle Code-Eingabe in der eigenen Wache (station=membership.station).",
    "qr_login_wait_id": "Öffentliche Warteseite mit UUID; liefert keine Daten der Wache.",
    "push_settings": "Persönliche Push-Subscription in der eigenen Wache.",
    "reminder_settings": "Persönliche Fristenerinnerungen.",
    "birthday_settings": "Eigene Geburtstagssichtbarkeit.",
    "coffee_email_preference": "Eigene E-Mail-Erinnerung der Kaffeekasse.",
    "coffee_pay": "Eigene Zahlungsmeldung an die eigene Kaffeekasse.",
    "coffee_test_email": "Test-E-Mail an die eigene Adresse.",
    # Capability-Tokens (Geheimtoken im Pfad authentifiziert genau ein Gerät/Abo)
    "activate_account": "Einmal-Aktivierungstoken authentifiziert das eingeladene Konto; keine Wachenliste.",
    "display_start": "Display-Starttoken setzt nur Cookie für den zum Token gehörenden Monitor.",
    "terminal_start": "Terminal-Starttoken setzt nur Cookie für das zum Token gehörende Terminal.",
    "calendar_feed_token_ics": "Abo-Token authentifiziert die Wache; zusätzlich separat in Testmethode geprüft.",
    # Ersteinrichtung, Demo, Display-/Terminal-Laufzeit
    "setup_wizard": "Ersteinrichtung der Installation.",
    "setup_weather_preview": "Wettervorschau der Ersteinrichtung.",
    "setup_done": "Abschlussseite der Ersteinrichtung.",
    "demo_login": "Öffentlicher Demo-Einstieg.",
    "demo_switch_role": "Rollenwechsel innerhalb einer Demo-Sandbox.",
    "demo_lock_screen": "Öffentliche Sperrbildschirm-Vorschau.",
    "display_home": "Display-Laufzeitansicht, gebunden an das eigene Display-Cookie.",
    "display_data": "Display-JSON-Daten, gebunden an das eigene Display-Cookie.",
    "display_stream": "Display-SSE-Stream, gebunden an das eigene Display-Cookie.",
    "terminal_home": "Terminal-Laufzeitansicht, gebunden an das eigene Terminal-Cookie.",
    "terminal_data": "Terminal-Daten, gebunden an das eigene Terminal-Cookie.",
    "terminal_connect_qr": "Terminal-QR-Code für eigene Wache.",
    "terminal_web_qr": "Terminal-QR-Code mit der öffentlichen Anmeldeadresse, ohne Wachendaten.",
    "terminal_wifi_qr": "Terminal-WLAN-QR-Code für eigene Wache.",
    "terminal_logout": "Abmelden des Wachenterminals.",
    "terminal_active": "Lebenszeichen der eigenen Terminal-Sitzung; nimmt keine Objekt-ID an.",
    "terminal_personal_login": "Beendet nur die eigene Terminal-Sitzung und führt zur Anmeldung.",
    "terminal_menu": "Terminal-Alltagsmenü für eigene Wache.",
    "terminal_pair": "Kopplung eines Geräts am eigenen Terminal.",
    "terminal_pair_qr": "Kopplungs-QR für eigenes Terminal.",
    # Parameterlose Erstell-, Verwaltungs- und Einstellungsrouten (wirken nur auf eigene Wache)
    "handover_create": "Erstellt Übergabe nur in request.membership.station.",
    "defect_create_web": "Erstellt Mangel nur in request.membership.station.",
    "wiki_create": "Erstellt Wiki-Artikel nur in request.membership.station.",
    "mpg_device_create": "Erstellt Medizingerät nur in request.membership.station.",
    "warehouse_item_create": "Erstellt Lagerartikel nur in request.membership.station.",
    "warehouse_batch_recall": "Chargenrückruf nur in request.membership.station.",
    "warehouse_express_transfer": "Schnellumbuchung nur in request.membership.station.",
    "fleet_vehicle_create": "Erstellt Fahrzeug nur in request.membership.station.",
    "safety_form_create": "Erstellt Unterweisung nur in request.membership.station.",
    "safety_presets_install": "Übernimmt Standardvorlagen nur in request.membership.station.",
    "sop_create": "Erstellt Dienstanweisung nur in request.membership.station.",
    "contact_create": "Erstellt Kontakt nur in request.membership.station.",
    "news_create": "Erstellt Neuigkeit nur in request.membership.station.",
    "calendar_create": "Erstellt Termin nur in request.membership.station.",
    "calendar_feed_manage": "Verwaltet Kalender-Abos nur in request.membership.station.",
    "coffee_create": "Erstellt Buchung nur in request.membership.station.",
    "coffee_participants": "Verwaltet Teilnehmende nur in request.membership.station.",
    "coffee_settings": "Einstellungen der Kaffeekasse nur für request.membership.station.",
    "coffee_purchase": "Kasseneinkauf nur in request.membership.station.",
    "coffee_movement": "Kassenbewegung nur in request.membership.station.",
    "coffee_count": "Kassensturz nur in request.membership.station.",
    "chat_media_upload": "Legt eine Datei nur in request.membership.station ab; fremde Unterhaltung: test_chat_media.",
    "api_v1_chat_media_upload": "Wie chat_media_upload, mit App-Token.",
    "chat_state": "Braucht ?scope=; fremde Wache und fremde Unterhaltung: test_chat_web.",
    "chat_read": "Unterhaltung steht im Körper; fremde Wache: test_chat_web.",
    "chat_delete": "Unterhaltung steht im Körper; fremde Wache: test_chat_web.",
    "chat_report": "Unterhaltung steht im Körper; fremde Wache: test_chat_web.",
    "chat_block": "Person steht im Körper; fremde Wache: test_chat_web.",
    "api_v1_chat_state": "Braucht ?scope=; fremde Wache und fremde Unterhaltung: test_chat_plus.",
    "api_v1_chat_read": "Unterhaltung steht im Körper; fremde Wache: test_chat_plus.",
    "api_v1_chat_delete": "Unterhaltung steht im Körper; fremde Wache: test_chat_plus.",
    "api_v1_chat_report": "Unterhaltung steht im Körper; fremde Wache: test_chat_plus.",
    "api_v1_chat_block": "Person steht im Körper; fremde Wache: test_chat_plus.",
    "task_create": "Erstellt Aufgabe nur in request.membership.station.",
    "pinboard_create": "Erstellt Pinnwandeintrag nur in request.membership.station.",
    "display_token_create": "Erstellt Display-Link nur für request.membership.station.",
    "team_user_create": "Legt Konto mit Mitgliedschaft nur in request.membership.station an.",
    "team_create": "Vergibt Mitgliedschaft nur für request.membership.station.",
    "team_invite_create": "Erstellt Einladungslink nur für request.membership.station.",
    "station_settings": "Einstellungen nur für request.membership.station.",
    "legal_settings": "Impressum/Datenschutz-Ansprechpartner der eigenen Wache.",
    "presentation_settings": "Leisten-Sortierung nur für request.membership.station.",
    "integrations": "Anbindungen nur für request.membership.station.",
    "terminal_admin": "Terminalverwaltung nur für request.membership.station.",
    "masterdata_import": "Stammdatenimport-Übersicht für eigene Wache.",
    "masterdata_import_run": "Stammdatenimport-Assistent (kind ist fixer Importtyp, kein Wachenobjekt).",
    "masterdata_import_template": "CSV-Vorlage (kind ist fixer Importtyp, kein Wachenobjekt).",
    # Öffentliche/Authentifizierungs- und parameterlose Aktions-Endpunkte der API
    "api_v1_root": "Öffentliche API-Fähigkeitenübersicht ohne Wachendaten.",
    "api_v1_openapi": "Öffentliche OpenAPI-Spezifikation ohne Wachendaten.",
    "api_v1_token": "Öffentlicher Token-Login-Endpunkt.",
    "api_v1_token_pairing": "Öffentlicher Kopplungs-Austausch-Endpunkt.",
    "api_v1_anmeldung": "Deutscher Alias für api_v1_token.",
    "api_v1_status": "Öffentlicher API-Status ohne Wachendaten.",
    "api_v1_check_update": "Öffentliche App-Versionsprüfung ohne Wachendaten.",
    "api_v1_update": "Alias für api_v1_check_update.",
    "api_v1_kaffeekasse_bezahlt": "Meldet eigene Zahlung nur in request.membership.station.",
    "api_v1_chat_identity": "Eigene E2EE-Schlüsselidentität des authentifizierten Benutzers.",
    "api_v1_notifications_read_kinds": "Markiert eigene Hinweise nur in request.membership.station.",
    "api_v1_me_profile": "Eigene Angaben des authentifizierten Kontos.",
    "api_v1_me_avatar": "Eigenes Profilbild des authentifizierten Kontos.",
    "api_v1_me_password": "Eigenes Passwort des authentifizierten Kontos.",
    "api_v1_push_devices": "Registriert/entfernt Push-Token nur für eigenes Konto in request.membership.station.",
}


def collect_routes() -> dict[str, tuple[str, tuple[str, ...]]]:
    """Sammelt rekursiv alle Nicht-Admin-Routen als {name: (muster, parameter)}."""
    collected: dict[str, tuple[str, tuple[str, ...]]] = {}

    def walk(patterns, prefix: str = "", ns: str = "") -> None:
        for pattern in patterns:
            if isinstance(pattern, URLResolver):
                if pattern.namespace == "admin":
                    continue
                sub_ns = f"{ns}:{pattern.namespace}" if (ns and pattern.namespace) else (pattern.namespace or ns)
                walk(pattern.url_patterns, prefix + str(pattern.pattern), sub_ns)
            elif isinstance(pattern, URLPattern):
                full_pattern = prefix + str(pattern.pattern)
                if ns and pattern.name:
                    full_name = f"{ns}:{pattern.name}"
                elif pattern.name:
                    full_name = pattern.name
                else:
                    full_name = f"<unnamed>:{full_pattern}"
                if full_name in collected:
                    raise AssertionError(f"Doppelter Routenname im URL-Resolver: {full_name}")
                params = tuple(getattr(pattern.pattern, "converters", {}).keys())
                collected[full_name] = (full_pattern, params)

    walk(get_resolver().url_patterns)
    return collected


def _png_bytes_with_canary(text: str = B_CANARY) -> bytes:
    """Erzeugt ein gültiges PNG mit Kanarienzeichen im tEXt-Chunk."""
    buf = io.BytesIO()
    meta = PngImagePlugin.PngInfo()
    meta.add_text("Comment", text)
    Image.new("RGB", (4, 4), "white").save(buf, format="PNG", pnginfo=meta)
    return buf.getvalue()


@override_settings(
    FEEDBACK_ENABLED=True,
    QR_LOGIN_ENABLED=True,
    QR_LOGIN_ALLOW_INSECURE_TEST_ORIGIN=True,
    TERMINAL_ENABLED=True,
    WEBAUTHN_ENABLED=True,
    REGISTRATION_ENABLED=True,
)
class StationIsolationTests(TestCase):
    """Automatische Vollständigkeits- und Isolationstests über alle Web- und API-Routen."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        now = timezone.now()
        today = timezone.localdate()

        station_flags = {
            "is_active": True,
            "calendar_enabled": True,
            "birthdays_enabled": True,
            "coffee_enabled": True,
            "feeds_enabled": True,
            "tasks_enabled": True,
            "chat_enabled": True,
            "chat_media_enabled": True,
            "pinboard_enabled": True,
            "holidays_enabled": True,
            "checklists_enabled": True,
            "mpg_enabled": True,
            "warehouse_enabled": True,
            "fleet_enabled": True,
            "display_enabled": True,
            "orga_enabled": True,
            "safety_enabled": True,
            "safety_trainings_enabled": True,
            "safety_names_agreed": True,
            "sop_receipt_names_agreed": True,
        }
        cls.station_a = Station.objects.create(
            name="Wache Alpha",
            slug="wache-alpha",
            **station_flags,
        )
        cls.station_b = Station.objects.create(
            name=B_STATION_NAME,
            slug="wache-beta-geheim-7391",
            **station_flags,
        )
        # Wache B ist die Betreiber-Wache, damit feedback_inbox/status/delete für Wache A gesperrt bleiben.
        InstallationSetup.objects.update_or_create(
            pk=1,
            defaults={"completed_at": now, "station": cls.station_b},
        )

        # Benutzer von Wache A
        cls.admin_a = User.objects.create_user(
            username="admin_alpha",
            password="AlphaPassword123!",
            first_name="Alex",
            last_name="Alpha",
            email="admin_alpha@example.org",
        )
        cls.membership_admin_a = Membership.objects.create(
            user=cls.admin_a,
            station=cls.station_a,
            role=Membership.Role.ADMIN,
            is_mpg_lead=True,
            is_hygiene_lead=True,
            is_material_lead=True,
            is_fleet_lead=True,
            is_safety_lead=True,
            is_active=True,
        )
        UserCryptoIdentity.objects.create(
            user=cls.admin_a,
            public_jwk={"kty": "EC", "crv": "P-256", "x": "AAAA", "y": "BBBB"},
            wrapped_private_jwk="AAAA.BBBB",
            kdf_salt="c2FsdHNhbHRzYWx0",
            kdf_iterations=600000,
        )
        WebAuthnCredential.objects.create(
            user=cls.admin_a,
            device_name="Passkey Alpha",
            credential_id=b"cred-alpha-1",
            public_key=b"pk-alpha-1",
        )

        cls.cashier_a = User.objects.create_user(
            username="cashier_alpha",
            password="AlphaPassword123!",
            first_name="Kai",
            last_name="Alpha",
        )
        Membership.objects.create(
            user=cls.cashier_a,
            station=cls.station_a,
            role=Membership.Role.CASHIER,
            is_active=True,
        )

        raw_token_a, token_hash_a, prefix_a = generate_api_token()
        cls.raw_token_a = raw_token_a
        ApiToken.objects.create(
            user=cls.admin_a,
            label="Isolationstest Token A",
            token_prefix=prefix_a,
            token_hash=token_hash_a,
            scopes=list(DEFAULT_MOBILE_SCOPES),
            expires_at=now + timedelta(days=7),
        )

        # Eigenes Kalender-Abo & Termin für Wache A (für Token-Feed-Test)
        CalendarEvent.objects.create(
            station=cls.station_a,
            title="Termin Alpha",
            description="Nur Alpha",
            starts_at=now + timedelta(days=1),
            ends_at=now + timedelta(days=1, hours=1),
            created_by=cls.admin_a,
        )
        cls.cal_feed_token_a = CalendarFeedToken.objects.create(
            station=cls.station_a,
            token=secrets.token_urlsafe(24),
            label="Abo Alpha",
            created_by=cls.admin_a,
        )

        # Benutzer von Wache B (alle mit Kanarienzeichen im Namen)
        cls.admin_b = User.objects.create_user(
            username=f"{B_USER_CANARY}_admin",
            password="BetaPassword123!",
            first_name=B_CANARY,
            last_name="Admin",
            email=f"{B_USER_CANARY}_admin@example.org",
        )
        cls.membership_admin_b = Membership.objects.create(
            user=cls.admin_b,
            station=cls.station_b,
            role=Membership.Role.ADMIN,
            is_mpg_lead=True,
            is_hygiene_lead=True,
            is_material_lead=True,
            is_fleet_lead=True,
            is_safety_lead=True,
            is_active=True,
        )

        cls.member_b = User.objects.create_user(
            username=B_USER_CANARY,
            password="BetaPassword123!",
            first_name=B_CANARY,
            last_name="Mitglied",
            email=f"{B_USER_CANARY}@example.org",
        )
        cls.membership_member_b = Membership.objects.create(
            user=cls.member_b,
            station=cls.station_b,
            role=Membership.Role.MEMBER,
            is_active=True,
        )
        png_canary = _png_bytes_with_canary()
        profile_b = UserProfile.for_user(cls.member_b)
        profile_b.avatar = png_canary
        profile_b.avatar_content_type = "image/png"
        profile_b.avatar_updated_at = now
        profile_b.save()

        cls.passkey_b = WebAuthnCredential.objects.create(
            user=cls.member_b,
            device_name=f"Passkey {B_CANARY}",
            credential_id=b"cred-beta-1",
            public_key=b"pk-beta-1",
        )

        cls.pending_user_b = User.objects.create_user(
            username=f"{B_USER_CANARY}_pending",
            password="BetaPassword123!",
            first_name=B_CANARY,
        )
        cls.registration_b = RegistrationRequest.objects.create(
            user=cls.pending_user_b,
            preferred_station=cls.station_b,
            note=B_CANARY,
            status=RegistrationRequest.Status.PENDING,
        )

        _, cls.activation_b, _ = create_employee_invite(
            station=cls.station_b,
            created_by=cls.admin_b,
            data={
                "username": f"{B_USER_CANARY}_invite",
                "first_name": B_CANARY,
                "last_name": "Einladung",
                "role": Membership.Role.MEMBER,
            },
        )

        cls.qr_req_b = QrLoginRequest.objects.create(
            secret_hash="sec-" + secrets.token_hex(16),
            manual_code_hash="man-" + secrets.token_hex(16),
            browser_session_hash="ses-" + secrets.token_hex(16),
            browser_nonce_hash="non-" + secrets.token_hex(16),
            station=cls.station_b,
            origin="https://example.org",
            expires_at=now + timedelta(minutes=10),
            check_word=B_CANARY[:20],
        )

        cls.feedback_b = Feedback.objects.create(
            message=f"Rückmeldung {B_CANARY}",
            name=B_CANARY,
        )

        # Fachliche Musterdaten in Wache B
        cls.handover_b = HandoverEntry.objects.create(
            station=cls.station_b,
            category=HandoverEntry.Category.STATION,
            title=f"Übergabe {B_CANARY}",
            details=f"Details {B_CANARY}",
            author=cls.admin_b,
        )
        cls.handover_att_b = HandoverAttachment.objects.create(
            handover=cls.handover_b,
            station=cls.station_b,
            filename="uebergabe-beta.png",
            content_type="image/png",
            data=png_canary,
            size=len(png_canary),
            uploaded_by=cls.admin_b,
        )

        cls.defect_b = Defect.objects.create(
            station=cls.station_b,
            title=f"Mangel {B_CANARY}",
            description=f"Beschreibung {B_CANARY}",
            created_by=cls.admin_b,
        )
        cls.defect_att_b = DefectAttachment.objects.create(
            defect=cls.defect_b,
            station=cls.station_b,
            filename="mangel-beta.png",
            content_type="image/png",
            data=png_canary,
            size=len(png_canary),
            uploaded_by=cls.admin_b,
        )

        cls.asset_b = StationAsset.objects.create(
            station=cls.station_b,
            asset_id="asset-beta-7391",
            label=f"Gerät {B_CANARY}",
        )
        cls.inventory_b = InventoryItem.objects.create(
            station=cls.station_b,
            item_id="inv-beta-7391",
            label=f"Inventar {B_CANARY}",
        )

        cls.pinboard_b = PinboardNote.objects.create(
            station=cls.station_b,
            title=f"Pinnwand {B_CANARY}",
            body=f"Aushang {B_CANARY}",
            author=cls.admin_b,
        )
        cls.pinboard_att_b = PinboardAttachment.objects.create(
            note=cls.pinboard_b,
            station=cls.station_b,
            filename="pinnwand-beta.png",
            content_type="image/png",
            data=png_canary,
            size=len(png_canary),
            uploaded_by=cls.admin_b,
        )

        cls.news_b = NewsPost.objects.create(
            station=cls.station_b,
            title=f"Neuigkeit {B_CANARY}",
            body=f"Inhalt {B_CANARY}",
            created_by=cls.admin_b,
        )
        cls.news_att_b = NewsAttachment.objects.create(
            post=cls.news_b,
            station=cls.station_b,
            filename="news-beta.png",
            content_type="image/png",
            data=png_canary,
            size=len(png_canary),
            uploaded_by=cls.admin_b,
        )

        cls.event_b = CalendarEvent.objects.create(
            station=cls.station_b,
            title=f"Termin {B_CANARY}",
            description=f"Beschreibung {B_CANARY}",
            starts_at=now + timedelta(days=2),
            ends_at=now + timedelta(days=2, hours=2),
            created_by=cls.admin_b,
        )

        cls.wiki_b = create_article(
            station=cls.station_b,
            user=cls.admin_b,
            title=f"Wiki {B_CANARY}",
            body=f"Wikiseite {B_CANARY}",
        )

        cls.task_b = StationTask.objects.create(
            station=cls.station_b,
            title=f"Aufgabe {B_CANARY}",
            notes=B_CANARY,
        )

        cls.checklist_b = Checklist.objects.create(
            station=cls.station_b,
            title=f"Checkliste {B_CANARY}",
        )
        ChecklistItem.objects.create(
            checklist=cls.checklist_b,
            text=f"Prüfpunkt {B_CANARY}",
        )
        cls.checklist_run_b = ChecklistCompletion.objects.create(
            station=cls.station_b,
            checklist=cls.checklist_b,
            completed_by=cls.admin_b,
            note=B_CANARY,
            item_results={},
        )

        cls.display_token_b = DisplayToken.objects.create(
            station=cls.station_b,
            label=f"Display {B_CANARY}",
            token_hash="disp-" + secrets.token_hex(16),
            created_by=cls.admin_b,
        )

        cls.device_b = MedicalDevice.objects.create(
            station=cls.station_b,
            slug="defi-beta-7391",
            name=f"Defi {B_CANARY}",
        )
        cls.device_check_b = DeviceRoutineCheck.objects.create(
            station=cls.station_b,
            device=cls.device_b,
            performed_by=cls.admin_b,
            notes=B_CANARY,
        )

        cls.location_b = StorageLocation.objects.create(
            station=cls.station_b,
            slug="lager-beta-7391",
            name=f"Lager {B_CANARY}",
        )
        cls.med_item_b = MedicalItem.objects.create(
            station=cls.station_b,
            slug="artikel-beta-7391",
            name=f"Artikel {B_CANARY}",
        )
        cls.batch_b = ItemBatch.objects.create(
            station=cls.station_b,
            item=cls.med_item_b,
            batch_number=f"LOT-{B_CANARY}",
            manufacturer_exp_date=today + timedelta(days=180),
        )
        StockItem.objects.create(
            station=cls.station_b,
            item=cls.med_item_b,
            batch=cls.batch_b,
            location=cls.location_b,
            quantity=5,
        )

        ensure_default_levels(cls.station_b)
        cls.disinfectant_b = cls.station_b.disinfectants.create(name=f"Mittel {B_CANARY}")
        cls.disinfection_level_b = DisinfectionLevel.objects.filter(station=cls.station_b).first()
        cls.vehicle_b = Vehicle.objects.create(
            station=cls.station_b,
            slug="rtw-beta-7391",
            call_sign=f"RTW {B_CANARY}",
            license_plate="BE-TA 7391",
        )

        cls.safety_form_b = SafetyForm.objects.create(
            station=cls.station_b,
            title=f"Unterweisung {B_CANARY}",
            created_by=cls.admin_b,
        )
        safety_rev_b = publish_revision(
            cls.safety_form_b,
            content=f"Unterweisungstext {B_CANARY}",
            fields=[],
            user=cls.admin_b,
        )
        cls.safety_session_b = SafetySession.objects.create(
            station=cls.station_b,
            form=cls.safety_form_b,
            revision=safety_rev_b,
            held_on=today,
            instructor=cls.admin_b,
            created_by=cls.admin_b,
        )

        cls.sop_b = SOPDocument.objects.create(
            station=cls.station_b,
            slug="sop-beta-7391",
            doc_number="DA-BETA-7391",
            title=f"Dienstanweisung {B_CANARY}",
            status=SOPDocument.Status.ACTIVE,
            requires_acknowledgment=True,
            created_by=cls.admin_b,
        )
        SOPRevision.objects.create(
            sop=cls.sop_b,
            version_label="1.0",
            content_markdown=f"Anweisung {B_CANARY}",
            content_hash=secrets.token_hex(32),
            approved_by=cls.admin_b,
        )
        cls.contact_b = StationContact.objects.create(
            station=cls.station_b,
            name=f"Kontakt {B_CANARY}",
            phone_primary="0123456789",
        )

        CoffeeFund.objects.create(station=cls.station_b, monthly_fee_cents=500)
        CoffeeParticipant.objects.create(
            station=cls.station_b,
            user=cls.member_b,
            since=today.replace(day=1),
        )
        coffee_period = today.replace(day=1)
        cls.coffee_period_b = coffee_period.isoformat()
        cls.coffee_entry_b = CoffeeEntry.objects.create(
            station=cls.station_b,
            member=cls.member_b,
            amount_cents=500,
            reason=f"Beitrag {B_CANARY}",
            kind=CoffeeEntry.Kind.FEE,
            period=coffee_period,
            created_by=cls.admin_b,
        )
        cls.coffee_movement_b = CoffeeCashMovement.objects.create(
            station=cls.station_b,
            kind=CoffeeCashMovement.Kind.PURCHASE,
            amount_cents=-250,
            reason=f"Kaffee {B_CANARY}",
            created_by=cls.admin_b,
        )

        cls.chat_msg_b = ChatMessage.objects.create(
            station=cls.station_b,
            author=cls.member_b,
            body=f"Chat {B_CANARY}",
        )
        # Auch die Wache A hat Medien an (siehe Modulschalter), damit nur die Wache trennt.
        cls.chat_media_b = ChatMedia.objects.create(
            station=cls.station_b,
            uploader=cls.member_b,
            scope=ChatMedia.Scope.STATION,
            station_message=cls.chat_msg_b,
            data=B_CANARY.encode(),
            size=len(B_CANARY),
            expires_at=timezone.now() + timedelta(days=1),
        )
        cls.chat_report_b = ChatReport.objects.create(
            station=cls.station_b,
            reporter=cls.admin_b,
            reported=cls.member_b,
            scope=ChatReport.Scope.STATION,
            message_id=cls.chat_msg_b.pk,
            message_created_at=cls.chat_msg_b.created_at,
            reason=ChatReport.Reason.OTHER,
            text=f"Meldung {B_CANARY}",
        )
        low_b, high_b = (cls.admin_b, cls.member_b) if cls.admin_b.pk < cls.member_b.pk else (cls.member_b, cls.admin_b)
        cls.private_conv_b = PrivateConversation.objects.create(
            station=cls.station_b,
            user_low=low_b,
            user_high=high_b,
        )
        cls.secure_mail_b = SecureMail.objects.create(
            station=cls.station_b,
            sender=cls.admin_b,
            ciphertext="AAAABBBBCCCC",
            nonce="AAAAAAAAAAAA",
            key_wraps={},
        )
        SecureMailRecipient.objects.create(mail=cls.secure_mail_b, user=cls.member_b)
        cls.chat_group_b = ChatGroup.objects.create(
            station=cls.station_b,
            name=f"Gruppe {B_CANARY}",
            created_by=cls.admin_b,
        )
        ChatGroupMember.objects.create(group=cls.chat_group_b, user=cls.admin_b)

        cls.notif_b = UserNotification.objects.create(
            station=cls.station_b,
            user=cls.member_b,
            kind=UserNotification.Kind.SOP_DUE,
            title=f"Hinweis {B_CANARY}",
            body=B_CANARY,
            dedupe_key=f"beta-notif-{B_CANARY}",
        )

        ErrorEvent.objects.create(
            station=cls.station_b,
            correlation_id="corr-" + secrets.token_hex(6),
            route_name=B_CANARY[:40],
            http_status=500,
            app_version="test",
        )

        cls.fixtures = {
            "admin_b": cls.admin_b,
            "member_b": cls.member_b,
            "membership_member_b": cls.membership_member_b,
            "passkey_b": cls.passkey_b,
            "registration_b": cls.registration_b,
            "activation_b": cls.activation_b,
            "qr_req_b": cls.qr_req_b,
            "feedback_b": cls.feedback_b,
            "handover_b": cls.handover_b,
            "handover_att_b": cls.handover_att_b,
            "defect_b": cls.defect_b,
            "defect_att_b": cls.defect_att_b,
            "asset_b": cls.asset_b,
            "inventory_b": cls.inventory_b,
            "pinboard_b": cls.pinboard_b,
            "pinboard_att_b": cls.pinboard_att_b,
            "news_b": cls.news_b,
            "news_att_b": cls.news_att_b,
            "event_b": cls.event_b,
            "wiki_b": cls.wiki_b,
            "task_b": cls.task_b,
            "checklist_b": cls.checklist_b,
            "location_b": cls.location_b,
            "disinfectant_b": cls.disinfectant_b,
            "checklist_run_b": cls.checklist_run_b,
            "display_token_b": cls.display_token_b,
            "device_b": cls.device_b,
            "device_check_b": cls.device_check_b,
            "med_item_b": cls.med_item_b,
            "batch_b": cls.batch_b,
            "disinfection_level_b": cls.disinfection_level_b,
            "vehicle_b": cls.vehicle_b,
            "safety_form_b": cls.safety_form_b,
            "safety_session_b": cls.safety_session_b,
            "sop_b": cls.sop_b,
            "contact_b": cls.contact_b,
            "coffee_period_b": cls.coffee_period_b,
            "coffee_entry_b": cls.coffee_entry_b,
            "coffee_movement_b": cls.coffee_movement_b,
            "chat_msg_b": cls.chat_msg_b,
            "chat_media_b": cls.chat_media_b,
            "chat_report_b": cls.chat_report_b,
            "private_conv_b": cls.private_conv_b,
            "secure_mail_b": cls.secure_mail_b,
            "chat_group_b": cls.chat_group_b,
            "notif_b": cls.notif_b,
        }

    def setUp(self):
        super().setUp()
        cache.clear()

    def tearDown(self):
        cache.clear()
        super().tearDown()

    def _assert_no_canary(self, response, context_label: str) -> None:
        raw = response.content if hasattr(response, "content") else b""
        text = raw.decode("utf-8", errors="ignore")
        location = response.get("Location", "")
        for marker in CANARY_MARKERS:
            self.assertNotIn(marker, text, f"Fremdwachendaten ({marker}) im Body von {context_label}")
            self.assertNotIn(marker, location, f"Fremdwachendaten ({marker}) in Location von {context_label}")
            self.assertNotIn(marker.encode("utf-8"), raw, f"Fremdwachendaten ({marker}) in Bytes von {context_label}")

    def _login_client(self, user: User) -> Client:
        client = Client()
        client.force_login(user)
        return client

    def _call_web(self, client: Client, url: str, method: str, spec: dict):
        if "setup_session" in spec:
            session = client.session
            spec["setup_session"](session, self.fixtures)
            session.save()
        if method == "GET":
            return client.get(url)
        if "json" in spec:
            return client.post(
                url,
                data=json.dumps(spec["json"]),
                content_type="application/json",
            )
        return client.post(url, data=spec.get("post", {}))

    def _call_api(self, client: Client, url: str, method: str, spec: dict):
        headers = {"HTTP_AUTHORIZATION": f"Token {self.raw_token_a}"}
        if method == "GET":
            return client.get(url, **headers)
        if method == "DELETE":
            return client.delete(url, **headers)
        payload = spec.get("json", {})
        return getattr(client, method.lower())(
            url,
            data=json.dumps(payload),
            content_type="application/json",
            **headers,
        )

    def test_all_routes_classified_and_disjoint(self):
        """Vollständigkeitstest: Jede URL-Route muss geprüft oder begründet ausgenommen sein."""
        routes = collect_routes()
        groups = {
            "WEB_OBJECT_ROUTES": set(WEB_OBJECT_ROUTES),
            "API_OBJECT_ROUTES": set(API_OBJECT_ROUTES),
            "WEB_LIST_ROUTES": set(WEB_LIST_ROUTES),
            "API_LIST_ROUTES": set(API_LIST_ROUTES),
            "AUSNAHMEN": set(AUSNAHMEN),
        }

        all_classified: set[str] = set()
        for name_a, set_a in groups.items():
            for name_b, set_b in groups.items():
                if name_a < name_b:
                    overlap = set_a & set_b
                    self.assertEqual(
                        overlap,
                        set(),
                        f"Doppelte Zuordnung zwischen {name_a} und {name_b}: {sorted(overlap)}",
                    )
            all_classified |= set_a

        discovered = set(routes)
        missing = sorted(discovered - all_classified)
        stale = sorted(all_classified - discovered)
        self.assertEqual(missing, [], f"Nicht klassifizierte Routen gefunden: {missing}")
        self.assertEqual(stale, [], f"Veraltete Routen in Testlisten: {stale}")

        for name, reason in AUSNAHMEN.items():
            self.assertTrue(reason.strip(), f"AUSNAHMEN['{name}'] braucht eine Begründung.")

        # Jede Route mit Parametern außerhalb AUSNAHMEN muss im Objekt-Test stehen.
        param_routes = {name for name, (_pat, params) in routes.items() if params}
        untested_param_routes = sorted(param_routes - set(WEB_OBJECT_ROUTES) - set(API_OBJECT_ROUTES) - set(AUSNAHMEN))
        self.assertEqual(
            untested_param_routes,
            [],
            f"Parametrisierte Routen ohne Objekt-Isolationstest: {untested_param_routes}",
        )

        # Prüfen, dass API-Routen nicht fälschlich in Web-Listen landen und umgekehrt.
        for name in set(API_OBJECT_ROUTES) | set(API_LIST_ROUTES):
            self.assertTrue(routes[name][0].startswith("api/v1/"), name)
        for name in set(WEB_OBJECT_ROUTES) | set(WEB_LIST_ROUTES):
            self.assertFalse(routes[name][0].startswith("api/v1/"), name)

    def test_web_object_routes_block_foreign_station(self):
        """Admin (und Kassenwart) von Wache A dürfen Objekte von Wache B weder lesen noch ändern."""
        admin_client = self._login_client(self.admin_a)
        cashier_client = self._login_client(self.cashier_a)

        for name, spec in WEB_OBJECT_ROUTES.items():
            kwargs = spec["kwargs"](self.fixtures)
            url = reverse(name, kwargs=kwargs)
            actors = [("admin_a", admin_client)]
            if spec.get("also_cashier"):
                actors.append(("cashier_a", cashier_client))

            for actor_name, client in actors:
                for method in spec["methods"]:
                    with self.subTest(route=name, actor=actor_name, method=method):
                        response = self._call_web(client, url, method, spec)
                        self.assertIn(
                            response.status_code,
                            {302, 403, 404},
                            f"{name} ({method}, {actor_name}) lieferte unerwarteten Status {response.status_code}",
                        )
                        if response.status_code == 302:
                            # Weiterleitung darf nie auf ein Wache-B-Objekt zeigen.
                            self.assertNotIn(str(self.station_b.slug), response.get("Location", ""))
                        self._assert_no_canary(response, f"{name} {method} ({actor_name})")

        # Sicherstellen, dass kein Objekt von Wache B still verändert oder gelöscht wurde.
        self.assertIsNone(UserNotification.objects.get(pk=self.notif_b.pk).read_at)
        self.assertIsNone(DisplayToken.objects.get(pk=self.display_token_b.pk).revoked_at)
        self.assertTrue(WebAuthnCredential.objects.filter(pk=self.passkey_b.pk).exists())
        self.assertEqual(Feedback.objects.get(pk=self.feedback_b.pk).status, Feedback.Status.NEW)
        self.assertTrue(StationContact.objects.filter(pk=self.contact_b.pk).exists())
        self.assertEqual(
            RegistrationRequest.objects.get(pk=self.registration_b.pk).status,
            RegistrationRequest.Status.PENDING,
        )
        self.assertIsNone(self.activation_b.__class__.objects.get(pk=self.activation_b.pk).revoked_at)
        self.assertEqual(
            QrLoginRequest.objects.get(pk=self.qr_req_b.pk).state,
            QrLoginRequest.State.CREATED,
        )
        self.assertEqual(
            MedicalDevice.objects.get(pk=self.device_b.pk).current_status,
            MedicalDevice.Status.READY,
        )
        self.assertTrue(Vehicle.objects.get(pk=self.vehicle_b.pk).is_active)
        self.assertFalse(ChatMessage.objects.get(pk=self.chat_msg_b.pk).is_hidden)
        self.assertEqual(CoffeeEntry.objects.filter(station=self.station_b).count(), 1)
        self.assertEqual(CoffeeCashMovement.objects.filter(station=self.station_b).count(), 1)
        self.assertEqual(HandoverEntry.objects.get(pk=self.handover_b.pk).status, HandoverEntry.Status.OPEN)
        self.assertEqual(Defect.objects.get(pk=self.defect_b.pk).status, Defect.Status.OPEN)
        self.assertTrue(Membership.objects.get(pk=self.membership_member_b.pk).is_active)

    def test_api_object_routes_block_foreign_station(self):
        """API-Token von Admin A darf auf kein Objekt von Wache B zugreifen."""
        client = Client()
        for name, spec in API_OBJECT_ROUTES.items():
            url = reverse(name, kwargs=spec["kwargs"](self.fixtures))
            for method in spec["methods"]:
                with self.subTest(route=name, method=method):
                    response = self._call_api(client, url, method, spec)
                    self.assertIn(
                        response.status_code,
                        {403, 404},
                        f"{name} ({method}) lieferte unerwarteten Status {response.status_code}: "
                        f"{response.content[:200]!r}",
                    )
                    self._assert_no_canary(response, f"{name} {method}")

        # DB-Gegenprüfung auch für API-Objekte von Wache B.
        self.assertEqual(StationAsset.objects.get(pk=self.asset_b.pk).status, StationAsset.Status.READY)
        self.assertIsNone(InventoryItem.objects.get(pk=self.inventory_b.pk).holder_id)
        self.assertEqual(DefectAttachment.objects.filter(defect=self.defect_b).count(), 1)
        self.assertEqual(ChecklistCompletion.objects.filter(station=self.station_b).count(), 1)

    def test_web_list_routes_never_leak_foreign_station(self):
        """Wachengebundene Übersichts-, Druck- und Exportseiten enthalten keine Daten von Wache B."""
        admin_client = self._login_client(self.admin_a)
        cashier_client = self._login_client(self.cashier_a)

        for name, spec in WEB_LIST_ROUTES.items():
            url = reverse(name)
            with self.subTest(route=name, actor="admin_a"):
                response = admin_client.get(url)
                self.assertEqual(response.status_code, spec["status"], name)
                self._assert_no_canary(response, f"{name} (admin_a)")

            if "cashier_status" in spec:
                with self.subTest(route=name, actor="cashier_a"):
                    response = cashier_client.get(url)
                    self.assertEqual(response.status_code, spec["cashier_status"], name)
                    self._assert_no_canary(response, f"{name} (cashier_a)")

    def test_api_list_routes_never_leak_foreign_station(self):
        """Listen-Endpunkte der Token-API geben nur Daten der eigenen Wache A zurück."""
        client = Client()
        headers = {"HTTP_AUTHORIZATION": f"Token {self.raw_token_a}"}
        for name in API_LIST_ROUTES:
            url = reverse(name)
            with self.subTest(route=name):
                response = client.get(url, **headers)
                self.assertEqual(response.status_code, 200, f"{name}: {response.content[:200]!r}")
                self._assert_no_canary(response, name)

    def test_django_admin_blocks_station_admin(self):
        """Ein normaler Wachen-Admin ohne Staff-Status erhält keinen Django-Admin-Zugriff."""
        client = self._login_client(self.admin_a)
        response = client.get(reverse("admin:index"), follow=True)
        self.assertEqual(response.status_code, 403)
        self._assert_no_canary(response, "admin:index")

    def test_calendar_feed_token_scoped_to_own_station(self):
        """Ein Kalender-Abo-Token von Wache A liefert keine Termine von Wache B."""
        client = Client()
        url = reverse("calendar_feed_token_ics", kwargs={"token": self.cal_feed_token_a.token})
        response = client.get(url)
        self.assertEqual(response.status_code, 200)
        body = response.content.decode("utf-8")
        self.assertIn("Termin Alpha", body)
        self._assert_no_canary(response, "calendar_feed_token_ics")
