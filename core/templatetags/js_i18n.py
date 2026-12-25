"""Sprachkatalog fuer die JavaScript-Oberflaeche (F4).

Die msgids stehen als literale ``gettext``-Aufrufe im Renderingpfad, damit
``gettext`` erst zur Rendertime in der aktivierten Sprache aufloest und der
Katalog-Extraktor alle msgids findet.
Das Template gibt das Ergebnis ueber ``json_script`` aus.
"""

from django import template
from django.utils.translation import gettext

register = template.Library()


@register.simple_tag
def js_i18n_data():
    """Liefert die JS-Texte in der aktuell aktiven Sprache."""
    return {
        "request_failed": gettext("Anfrage fehlgeschlagen."),
        "submit_busy": gettext("Bitte warten …"),
        "passkey_not_allowed": gettext(
            "Kein Passkey bestätigt. Hat dieses Gerät keinen passenden Passkey, melde dich mit Passwort an."
        ),
        "passkey_wrong_address": gettext(
            "Passkeys gelten nicht für die Adresse, unter der diese Seite geöffnet ist. Melde dich mit Passwort an."
        ),
        "passkey_checking": gettext("Passkey wird geprüft …"),
        "passkey_unavailable": gettext("Passkeys sind hier nicht verfügbar."),
        "passkey_confirm_impossible": gettext("Passkey-Bestätigung nicht möglich."),
        "passkey_registering": gettext("Passkey wird registriert …"),
        "passkey_register_impossible": gettext("Passkey-Registrierung nicht möglich."),
        "notifications_not_allowed": gettext("Benachrichtigungen wurden nicht erlaubt."),
        "offline_banner": gettext("Offline – angezeigte Daten können veraltet sein"),
        "passkey_login_failed": gettext("Passkey-Anmeldung fehlgeschlagen."),
        "passkey_confirm_failed": gettext("Passkey-Bestätigung fehlgeschlagen."),
        "passkey_register_failed": gettext("Passkey-Registrierung fehlgeschlagen."),
        "push_enable_failed": gettext("Push konnte nicht aktiviert werden."),
        "push_disable_failed": gettext("Push konnte nicht deaktiviert werden."),
        "key_envelope_corrupt": gettext("Gespeicherter Schlüsselumschlag ist beschädigt."),
        "no_envelope": gettext("Kein Schlüsselumschlag für dich – Nachricht nicht lesbar."),
        "unlock_cancelled": gettext("Entsperren abgebrochen."),
        "setup_keys_first": gettext("Bitte zuerst unter Mein Konto Schlüssel einrichten."),
        "keys_unlocking": gettext("Schlüssel werden entsperrt …"),
        "key_derivation_failed": gettext(
            "Dein Browser konnte die Passphrase nicht verarbeiten. Bitte lade die Seite neu."
        ),
        "key_kdf_unknown": gettext("Diese Seite kennt das Verfahren deines Schlüssels nicht. Bitte lade sie neu."),
        "passphrase_too_short": gettext("Die Passphrase braucht mindestens 14 Zeichen."),
        "passphrase_has_name": gettext("Bitte nicht deinen Namen oder Benutzernamen verwenden."),
        "passphrase_common": gettext(
            "Diese Passphrase ist zu leicht zu erraten. Nimm mehrere Wörter ohne Zusammenhang oder einen Vorschlag."
        ),
        "passphrase_changed": gettext("Passphrase geändert. Alte Nachrichten bleiben lesbar."),
        "own_key_mismatch": gettext(
            "Auf dem Server steht ein anderer Schlüssel als deiner. Schreib nichts Vertrauliches und melde das."
        ),
        "mail_recipient_key": gettext("Ein Empfänger hat keinen gültigen Schlüssel."),
        "key_compared": gettext("Nummer verglichen, bestätigen"),
        "key_was_confirmed": gettext("Den alten Schlüssel hattest du bestätigt."),
        "key_use_anyway": gettext("Ohne Vergleich verwenden"),
        "key_confirmed": gettext("bestätigt"),
        "key_unconfirmed": gettext("noch nicht verglichen"),
        "key_confirm": gettext("Nummer verglichen"),
        "chat_check_first": gettext("Bitte zuerst die Warnung über dem Schreibfeld prüfen."),
        "chat_recipients": gettext("Geht an:"),
        "chat_recipients_none": gettext("Niemand außer dir kann das lesen."),
        "chat_recipients_more": gettext("und %(count)s weitere (Liste unten)"),
        "chat_not_compared": gettext("Nummer noch nicht verglichen:"),
        "chat_not_compared_why": gettext("Erst nach dem Vergleich ist sicher, dass niemand sonst mitliest."),
        "passphrase_is_short": gettext(
            "Deine Passphrase ist kurz. Wer die Datenbank hat, könnte sie durchprobieren und deine Nachrichten lesen. "
            "Ändere sie unter Mein Konto → Chat-Schlüssel."
        ),
        "chat_bad_list": gettext("Die Empfängerliste vom Server ist fehlerhaft. Es wird nichts gesendet."),
        "chat_wrong_people": gettext(
            "In diesem Einzelchat steht nicht genau dein Kollege. Es wird nichts gesendet. Bitte melde das."
        ),
        "chat_readable": gettext("Unverschlüsselt: Der Server konnte diese Nachricht lesen und schreiben."),
        "passphrases_mismatch": gettext("Passphrasen stimmen nicht überein."),
        "keys_generating": gettext("Schlüssel werden erzeugt …"),
        "key_setup_failed": gettext("Schlüsselsetup fehlgeschlagen."),
        "keys_unlocked": gettext("Schlüssel entsperrt."),
        "unlock_failed": gettext("Entsperren fehlgeschlagen."),
        "encrypted_unreadable": gettext("Verschlüsselt – nicht entschlüsselbar (fehlende Schlüssel)."),
        "send_failed": gettext("Senden fehlgeschlagen."),
        "recipient_and_text_required": gettext("Empfänger und Text sind nötig."),
        "media_image_unreadable": gettext("Dieses Bild kann dein Browser nicht lesen. Bitte wähle ein JPEG oder PNG."),
        "media_image_failed": gettext("Das Bild konnte nicht verkleinert werden."),
        "media_video_use_app": gettext(
            "Der Browser kann Videos nicht verkleinern. Er sendet nur MP4 (H.264) bis 30 Sekunden und 8 MB. "
            "Die Staffeta-App verkleinert Videos für dich."
        ),
        "media_source_too_large": gettext("Die Datei ist zu groß. Bitte wähle ein Bild bis 40 MB."),
        "media_upload_failed": gettext("Die Datei konnte nicht hochgeladen werden."),
        "media_invalid": gettext("Diese Datei wird nicht angezeigt, weil ihre Angaben nicht stimmen."),
        "media_disabled": gettext("Bilder und Videos sind in dieser Wache ausgeschaltet."),
        "media_image_load": gettext("Bild laden"),
        "media_video_load": gettext("Video laden"),
        "media_image_alt": gettext("Bild ohne Beschreibung"),
        "media_video_label": gettext("Video ohne Beschreibung"),
        "media_not_playable": gettext("Dein Browser kann diese Datei nicht anzeigen."),
        "media_loading": gettext("Datei wird geladen …"),
        "media_expired": gettext("Datei abgelaufen"),
        "media_retry": gettext("Erneut versuchen"),
        "media_load_failed": gettext("Die Datei konnte nicht geladen oder geprüft werden."),
        "media_preparing": gettext("Datei wird vorbereitet …"),
        "media_uploading": gettext("Datei wird hochgeladen …"),
        "media_image": gettext("Bild"),
        "media_video": gettext("Video"),
        "mail_undecryptable": gettext("Mail nicht entschlüsselbar."),
        "copied": gettext("Kopiert"),
        "chat_signed_out": gettext("Deine Sitzung ist beendet. Bitte melde dich neu an."),
        "chat_no_access": gettext("Du hast keinen Zugriff mehr auf diese Unterhaltung."),
        "chat_offline": gettext("Keine Verbindung zum Server."),
        "chat_without_key": gettext("Ohne Schlüssel, kann neue Nachrichten nicht lesen:"),
        "chat_invalid_key": gettext("Ungültiger Schlüssel, Senden ist gesperrt:"),
        "chat_joined": gettext("Neu dabei, liest ab jetzt mit:"),
        "chat_joined_send": gettext("Es liest jemand neu mit. Bitte prüfen und noch einmal senden:"),
        "chat_no_valid_key": gettext("kein gültiger Schlüssel"),
        "chat_hide_confirm": gettext("Diese Nachricht für alle ausblenden? Eine Datei daran wird gelöscht."),
        "chat_not_for_you": gettext("Diese Nachricht wurde nicht für deinen Schlüssel verschlüsselt."),
        "chat_context_changed": gettext("Konto oder Wache wurde gewechselt. Bitte lade die Seite neu."),
        "chat_own_key_changed": gettext("Dein Schlüssel wurde ersetzt. Bitte neu entsperren."),
        "chat_refresh_failed": gettext("Neue Nachrichten konnten nicht geladen werden."),
        "chat_locked": gettext("Gesperrt. Der Schlüssel ist aus diesem Fenster gelöscht."),
        "chat_sending": gettext("Wird gesendet …"),
        "chat_actions": gettext("Aktionen zur Nachricht"),
        "chat_sent": gettext("Gesendet"),
        "chat_today": gettext("Heute"),
        "chat_yesterday": gettext("Gestern"),
        "chat_quote_missing": gettext("Ältere oder gelöschte Nachricht"),
        "chat_quote_unreadable": gettext("Nicht lesbare Nachricht"),
        "chat_older_loading": gettext("Ältere Nachrichten werden geladen …"),
        "chat_older_failed": gettext("Ältere Nachrichten konnten nicht geladen werden."),
        "chat_older": gettext("Ältere Nachrichten laden"),
        "chat_copy_failed": gettext("Kopieren hat nicht geklappt. Markiere den Text und kopiere ihn von Hand."),
        "chat_delete_confirm": gettext("Diese Nachricht für alle löschen? Text und Datei werden entfernt."),
        "chat_report_no_text": gettext("Kein Text. Es wird nur die Meldung selbst geschickt."),
        "chat_reported": gettext("Danke. Die Meldung ist bei der Verwaltung deiner Wache."),
        "chat_block_confirm": gettext(
            "Diese Person blockieren? Ihr könnt euch dann hier nicht mehr schreiben. "
            "Wachenchat und Gruppen bleiben, wie sie sind."
        ),
        "chat_length": gettext("%(count)s von %(max)s Zeichen"),
        "chat_resend": gettext("Erneut senden"),
        "chat_discard": gettext("Verwerfen"),
        "chat_held": gettext("Bitte zuerst den Hinweis prüfen, dann erneut senden."),
        "chat_failed": gettext("Nicht gesendet."),
        "chat_list_empty": gettext("Noch keine Nachrichten"),
        "chat_list_locked": gettext("Verschlüsselte Nachricht"),
        "chat_you": gettext("Du"),
        "chat_blocked": gettext("blockiert"),
        "chat_unread": gettext("ungelesen"),
        "passphrase_wrong": gettext("Die Passphrase stimmt nicht."),
        "qr_expired_renew": gettext("QR-Code ist abgelaufen. Bitte erneuern."),
        "qr_expired": gettext("QR-Code ist abgelaufen."),
        "qr_approved_closing": gettext("Anmeldung freigegeben! Anmeldung wird abgeschlossen …"),
        "qr_denied": gettext("Anmeldung wurde auf dem Mobilgerät abgelehnt."),
        "qr_revoked": gettext("Anmeldung wurde widerrufen."),
        "qr_complete_failed": gettext("Anmeldung konnte nicht abgeschlossen werden."),
        "qr_connection_error_exchange": gettext("Verbindungsfehler beim Austausch."),
        "qr_wait_init": gettext("Warte auf Initialisierung …"),
        "qr_start_failed": gettext("QR-Login konnte nicht gestartet werden."),
        "qr_wait_confirm": gettext("Warte auf Bestätigung durch das Smartphone …"),
        "qr_connection_error_start": gettext("Verbindungsfehler beim Start."),
        "passkey_requesting": gettext("Passkey wird abgefragt …"),
        "passkey_options_unavailable": gettext("Passkey-Optionen nicht verfügbar."),
        "passkey_check_failed": gettext("Passkey-Prüfung fehlgeschlagen."),
        "passkey_verified_submit": gettext("Passkey erfolgreich geprüft. Bitte Freigabe absenden."),
        "passkey_verified": gettext("Passkey verifiziert ✓"),
        "passkey_check_cancelled": gettext("Passkey-Prüfung abgebrochen."),
        "unlock": gettext("Entsperren"),
        "passphrase_required": gettext("Bitte Passphrase eingeben."),
        "boundary_warning": gettext(
            "Hinweis: Bitte keine Patienten-, Einsatz-, Diagnose- oder Erregerangaben eintragen. "
            "Diese Prüfung läuft nur lokal im Browser und speichert nichts."
        ),
    }
