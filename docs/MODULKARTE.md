# Modulkarte für `core`

Stand: 18. Dezember 2026 · Vorbereitung der Aufteilung von `core` gemäß [`ROADMAP.md`](ROADMAP.md) (Version 0.29, Teil B).

Jedes Python-Modul in `core/` (ohne Tests unter `core/test_*.py`, `core/tests.py` und ohne Migrationen unter `core/migrations/`) ist genau einer Ziel-App und einer Zielebene zugeordnet. Die daraus abgeleiteten Import-Grenzen prüft `.importlinter` in der CI (`lint-imports`).

## Zielebenen

Abhängigkeiten sind nur nach unten zulässig (höhere Ebene darf niedrigere Ebene importieren, nicht umgekehrt). Fachmodule sprechen miteinander nicht über fremde Views.

| Ebene | Ziel-Apps |
|---|---|
| `0 Kern` | `core` |
| `1 Querschnitt` | `accounts`, `defects`, `notifications` |
| `2 Fachmodule` | `calendar`, `chat`, `checklists`, `coffee`, `fleet`, `mpg`, `orga`, `safety`, `wachalltag`, `warehouse`, `wiki` |
| `3 Oberflächen und Betrieb` | `api`, `demo`, `operations`, `terminal` |

> **Hinweis zu Sammelmodulen:** Einige heute noch übergreifende Dateien (`core.admin`, `core.apps`, `core.context`, `core.forms`, `core.models`, `core.module_overview`, `core.module_views`, `core.retire_views`, `core.services`, `core.urls`, `core.views` sowie `core.wachalltag_models` mit den Mängel-Modellen für `defects`) bündeln Inhalte mehrerer Ziel-Apps. Sie werden beim schrittweisen Umzug der einzelnen Apps entkernt; bis dahin sind bestehende Übergangsimporte in `.importlinter` als Altbestand vermerkt.

## Zuordnung (sortiert nach Ziel-App)

| Modul | Ziel-App | Ebene |
|---|---|---|
| `core.account_forms` | `accounts` | 1 Querschnitt |
| `core.account_service` | `accounts` | 1 Querschnitt |
| `core.account_views` | `accounts` | 1 Querschnitt |
| `core.auth_session` | `accounts` | 1 Querschnitt |
| `core.auth_views` | `accounts` | 1 Querschnitt |
| `core.community_views` | `accounts` | 1 Querschnitt |
| `core.management.commands.qr_login_cleanup` | `accounts` | 1 Querschnitt |
| `core.mfa` | `accounts` | 1 Querschnitt |
| `core.password_reset` | `accounts` | 1 Querschnitt |
| `core.password_reset_views` | `accounts` | 1 Querschnitt |
| `core.qr_login` | `accounts` | 1 Querschnitt |
| `core.qr_login_views` | `accounts` | 1 Querschnitt |
| `core.setup_views` | `accounts` | 1 Querschnitt |
| `core.setup_wizard` | `accounts` | 1 Querschnitt |
| `core.webauthn_auth` | `accounts` | 1 Querschnitt |
| `core.api` | `api` | 3 Oberflächen und Betrieb |
| `core.api.account` | `api` | 3 Oberflächen und Betrieb |
| `core.api.chat` | `api` | 3 Oberflächen und Betrieb |
| `core.api.notifications` | `api` | 3 Oberflächen und Betrieb |
| `core.api.sop` | `api` | 3 Oberflächen und Betrieb |
| `core.api.urls` | `api` | 3 Oberflächen und Betrieb |
| `core.api.views` | `api` | 3 Oberflächen und Betrieb |
| `core.api.wachalltag` | `api` | 3 Oberflächen und Betrieb |
| `core.holidays` | `calendar` | 2 Fachmodule |
| `core.management.commands.sync_waste_calendar` | `calendar` | 2 Fachmodule |
| `core.waste_sync` | `calendar` | 2 Fachmodule |
| `core.chat_backgrounds` | `chat` | 2 Fachmodule |
| `core.chat_delivery` | `chat` | 2 Fachmodule |
| `core.chat_identity` | `chat` | 2 Fachmodule |
| `core.chat_media` | `chat` | 2 Fachmodule |
| `core.chat_service` | `chat` | 2 Fachmodule |
| `core.chat_threads` | `chat` | 2 Fachmodule |
| `core.chat_views` | `chat` | 2 Fachmodule |
| `core.messaging` | `chat` | 2 Fachmodule |
| `core.secure_views` | `chat` | 2 Fachmodule |
| `core.checklists_admin_views` | `checklists` | 2 Fachmodule |
| `core.checklists_forms` | `checklists` | 2 Fachmodule |
| `core.checklists_models` | `checklists` | 2 Fachmodule |
| `core.checklists_service` | `checklists` | 2 Fachmodule |
| `core.checklists_views` | `checklists` | 2 Fachmodule |
| `coffee.admin` | `coffee` | 2 Fachmodule |
| `coffee.apps` | `coffee` | 2 Fachmodule |
| `coffee.forms` | `coffee` | 2 Fachmodule |
| `coffee.models` | `coffee` | 2 Fachmodule |
| `coffee.services` | `coffee` | 2 Fachmodule |
| `coffee.urls` | `coffee` | 2 Fachmodule |
| `coffee.views` | `coffee` | 2 Fachmodule |
| `core` | `core` | 0 Kern |
| `core.access` | `core` | 0 Kern |
| `core.app_labels` | `core` | 0 Kern |
| `core.admin` | `core` | 0 Kern |
| `core.apps` | `core` | 0 Kern |
| `core.attachments` | `core` | 0 Kern |
| `core.audit_labels` | `core` | 0 Kern |
| `core.avatars` | `core` | 0 Kern |
| `core.checks` | `core` | 0 Kern |
| `core.context` | `core` | 0 Kern |
| `core.crypto_at_rest` | `core` | 0 Kern |
| `core.csv_safety` | `core` | 0 Kern |
| `core.errors` | `core` | 0 Kern |
| `core.evidence` | `core` | 0 Kern |
| `core.form_once` | `core` | 0 Kern |
| `core.forms` | `core` | 0 Kern |
| `core.gunicorn_logging` | `core` | 0 Kern |
| `core.i18n` | `core` | 0 Kern |
| `core.i18n_views` | `core` | 0 Kern |
| `core.image_privacy` | `core` | 0 Kern |
| `core.integration_models` | `core` | 0 Kern |
| `core.integrations` | `core` | 0 Kern |
| `core.logging_redaction` | `core` | 0 Kern |
| `core.management` | `core` | 0 Kern |
| `core.management.commands` | `core` | 0 Kern |
| `core.management.commands.grant_station_admin` | `core` | 0 Kern |
| `core.management.commands.rotate_crypto_key` | `core` | 0 Kern |
| `core.middleware` | `core` | 0 Kern |
| `core.models` | `core` | 0 Kern |
| `core.module_overview` | `core` | 0 Kern |
| `core.module_views` | `core` | 0 Kern |
| `core.navigation` | `core` | 0 Kern |
| `core.paper_backfill` | `core` | 0 Kern |
| `core.password_reset_models` | `core` | 0 Kern |
| `core.privacy_models` | `core` | 0 Kern |
| `core.rate_limit` | `core` | 0 Kern |
| `core.retire_views` | `core` | 0 Kern |
| `core.services` | `core` | 0 Kern |
| `core.site_profile` | `core` | 0 Kern |
| `core.templatetags` | `core` | 0 Kern |
| `core.templatetags.js_i18n` | `core` | 0 Kern |
| `core.urls` | `core` | 0 Kern |
| `core.version` | `core` | 0 Kern |
| `core.views` | `core` | 0 Kern |
| `core.defect_refs` | `defects` | 1 Querschnitt |
| `core.demo` | `demo` | 3 Oberflächen und Betrieb |
| `core.demo_models` | `demo` | 3 Oberflächen und Betrieb |
| `core.demo_modules` | `demo` | 3 Oberflächen und Betrieb |
| `core.demo_sandbox` | `demo` | 3 Oberflächen und Betrieb |
| `core.demo_stats` | `demo` | 3 Oberflächen und Betrieb |
| `core.management.commands.demo_stats` | `demo` | 3 Oberflächen und Betrieb |
| `core.management.commands.disable_shared_demo_accounts` | `demo` | 3 Oberflächen und Betrieb |
| `core.management.commands.load_demo_data` | `demo` | 3 Oberflächen und Betrieb |
| `core.management.commands.purge_demo_sandboxes` | `demo` | 3 Oberflächen und Betrieb |
| `core.showcase_views` | `demo` | 3 Oberflächen und Betrieb |
| `core.templatetags.demo_stats_tags` | `demo` | 3 Oberflächen und Betrieb |
| `core.disinfection_plan` | `fleet` | 2 Fachmodule |
| `core.fleet_forms` | `fleet` | 2 Fachmodule |
| `core.fleet_models` | `fleet` | 2 Fachmodule |
| `core.fleet_views` | `fleet` | 2 Fachmodule |
| `core.device_status` | `mpg` | 2 Fachmodule |
| `core.mpg_forms` | `mpg` | 2 Fachmodule |
| `core.mpg_models` | `mpg` | 2 Fachmodule |
| `core.mpg_views` | `mpg` | 2 Fachmodule |
| `core.crew_notifications` | `notifications` | 1 Querschnitt |
| `core.deadline_reminders` | `notifications` | 1 Querschnitt |
| `core.management.commands.cleanup_pushoutbox` | `notifications` | 1 Querschnitt |
| `core.management.commands.notify_crew` | `notifications` | 1 Querschnitt |
| `core.management.commands.push_worker` | `notifications` | 1 Querschnitt |
| `core.management.commands.send_deadline_reminders` | `notifications` | 1 Querschnitt |
| `core.notification_models` | `notifications` | 1 Querschnitt |
| `core.push` | `notifications` | 1 Querschnitt |
| `core.reminder_views` | `notifications` | 1 Querschnitt |
| `core.signal_messenger` | `notifications` | 1 Querschnitt |
| `core.signal_views` | `notifications` | 1 Querschnitt |
| `core.administration` | `operations` | 3 Oberflächen und Betrieb |
| `core.administration_state` | `operations` | 3 Oberflächen und Betrieb |
| `core.administration_urls` | `operations` | 3 Oberflächen und Betrieb |
| `core.administration_views` | `operations` | 3 Oberflächen und Betrieb |
| `core.audit_report` | `operations` | 3 Oberflächen und Betrieb |
| `core.data_catalog` | `operations` | 3 Oberflächen und Betrieb |
| `core.data_flows` | `operations` | 3 Oberflächen und Betrieb |
| `core.diagnostics` | `operations` | 3 Oberflächen und Betrieb |
| `core.diagnostics_export` | `operations` | 3 Oberflächen und Betrieb |
| `core.diagnostics_models` | `operations` | 3 Oberflächen und Betrieb |
| `core.diagnostics_views` | `operations` | 3 Oberflächen und Betrieb |
| `core.feedback` | `operations` | 3 Oberflächen und Betrieb |
| `core.feedback_models` | `operations` | 3 Oberflächen und Betrieb |
| `core.help` | `operations` | 3 Oberflächen und Betrieb |
| `core.help_views` | `operations` | 3 Oberflächen und Betrieb |
| `core.host_health` | `operations` | 3 Oberflächen und Betrieb |
| `core.integration_forms` | `operations` | 3 Oberflächen und Betrieb |
| `core.integration_views` | `operations` | 3 Oberflächen und Betrieb |
| `core.legacy_cleanup` | `operations` | 3 Oberflächen und Betrieb |
| `core.mail_backend` | `operations` | 3 Oberflächen und Betrieb |
| `core.management.commands._watch` | `operations` | 3 Oberflächen und Betrieb |
| `core.management.commands.apply_retention` | `operations` | 3 Oberflächen und Betrieb |
| `core.management.commands.betreiber_uebernehmen` | `operations` | 3 Oberflächen und Betrieb |
| `core.operator_file` | `operations` | 3 Oberflächen und Betrieb |
| `core.management.commands.bootstrap_project` | `operations` | 3 Oberflächen und Betrieb |
| `core.management.commands.cleanup_legacy_data` | `operations` | 3 Oberflächen und Betrieb |
| `core.management.commands.data_catalog` | `operations` | 3 Oberflächen und Betrieb |
| `core.management.commands.grant_database_access` | `operations` | 3 Oberflächen und Betrieb |
| `core.management.commands.housekeeping` | `operations` | 3 Oberflächen und Betrieb |
| `core.management.commands.purge_error_events` | `operations` | 3 Oberflächen und Betrieb |
| `core.masterdata_import` | `operations` | 3 Oberflächen und Betrieb |
| `core.masterdata_import_views` | `operations` | 3 Oberflächen und Betrieb |
| `core.masterdata_views` | `operations` | 3 Oberflächen und Betrieb |
| `core.paper` | `operations` | 3 Oberflächen und Betrieb |
| `core.paper_urls` | `operations` | 3 Oberflächen und Betrieb |
| `core.paper_views` | `operations` | 3 Oberflächen und Betrieb |
| `core.templatetags.administration_tags` | `operations` | 3 Oberflächen und Betrieb |
| `core.orga_forms` | `orga` | 2 Fachmodule |
| `core.orga_models` | `orga` | 2 Fachmodule |
| `core.orga_views` | `orga` | 2 Fachmodule |
| `safety.forms` (eigene App) | `safety` | 2 Fachmodule |
| `safety.models` (eigene App) | `safety` | 2 Fachmodule |
| `safety.presets` (eigene App) | `safety` | 2 Fachmodule |
| `safety.services` (eigene App) | `safety` | 2 Fachmodule |
| `safety.urls` (eigene App) | `safety` | 2 Fachmodule |
| `safety.views` (eigene App) | `safety` | 2 Fachmodule |
| `core.display` | `terminal` | 3 Oberflächen und Betrieb |
| `core.display_models` | `terminal` | 3 Oberflächen und Betrieb |
| `core.display_views` | `terminal` | 3 Oberflächen und Betrieb |
| `core.feed_sync` | `terminal` | 3 Oberflächen und Betrieb |
| `core.lockscreen` | `terminal` | 3 Oberflächen und Betrieb |
| `core.management.commands.create_terminal` | `terminal` | 3 Oberflächen und Betrieb |
| `core.management.commands.sync_feeds` | `terminal` | 3 Oberflächen und Betrieb |
| `core.terminal` | `terminal` | 3 Oberflächen und Betrieb |
| `core.terminal_models` | `terminal` | 3 Oberflächen und Betrieb |
| `core.terminal_views` | `terminal` | 3 Oberflächen und Betrieb |
| `core.traffic` | `terminal` | 3 Oberflächen und Betrieb |
| `core.weather` | `terminal` | 3 Oberflächen und Betrieb |
| `core.news` | `wachalltag` | 2 Fachmodule |
| `core.news_views` | `wachalltag` | 2 Fachmodule |
| `core.shift_band` | `wachalltag` | 2 Fachmodule |
| `core.task_board` | `wachalltag` | 2 Fachmodule |
| `core.wachalltag_media` | `wachalltag` | 2 Fachmodule |
| `core.wachalltag_models` | `wachalltag` | 2 Fachmodule |
| `core.wachalltag_web` | `wachalltag` | 2 Fachmodule |
| `core.warehouse_forms` | `warehouse` | 2 Fachmodule |
| `core.warehouse_models` | `warehouse` | 2 Fachmodule |
| `core.warehouse_views` | `warehouse` | 2 Fachmodule |
| `wiki.forms` (eigene App) | `wiki` | 2 Fachmodule |
| `wiki.models` (eigene App) | `wiki` | 2 Fachmodule |
| `wiki.services` (eigene App) | `wiki` | 2 Fachmodule |
| `wiki.urls` (eigene App) | `wiki` | 2 Fachmodule |
| `wiki.views` (eigene App) | `wiki` | 2 Fachmodule |
