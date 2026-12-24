#!/bin/sh
# Richtet auf einem Rechner mit Ubuntu Desktop (24.04 oder 26.04, GNOME), auf dem
# Staffeta selbst läuft, das Wachenterminal ein: Vollbild-Browser nach dem
# Einschalten, eigener Benutzer ohne sudo, kein Sperren, kein Schlafen.
# Raspberry Pi: deploy/pi/setup-pi.sh. Anleitung: docs/WACHENTERMINAL-UBUNTU.md
#
#   sudo sh deploy/lan/setup-kiosk.sh [--dir PFAD] [--label TEXT]
#   sudo sh deploy/lan/setup-kiosk.sh --uninstall
#
# Was das Skript tut (wiederholbar):
#   - setzt TERMINAL_ENABLED=true in .env (install.sh und Updates lassen den Wert
#     stehen) und startet Staffeta damit neu
#   - installiert Chromium (Snap) mit Vorgaben: keine Passwörter speichern, nur
#     die eigene Adresse
#   - legt den Benutzer "wachenterminal" ohne Passwort und ohne sudo an
#   - registriert den Bildschirm als Wachenterminal
#   - richtet Autostart und automatische Anmeldung (GDM) ein
#   - schaltet Standby, Ruhezustand und Reaktion auf den Deckel ab
set -eu

say() { printf '\n==> %s\n' "$*"; }
info() { printf '    %s\n' "$*"; }
warn() { printf 'Warnung: %s\n' "$*" >&2; }
die() { printf 'Fehler: %s\n' "$*" >&2; exit 1; }

# Nur für Tests: alle Systemdateien unter diesem Ordner statt unter /.
ROOT="${WACHBUCH_KIOSK_ROOT:-}"
CONF="$ROOT/etc/wachbuch-kiosk.conf"
MARKER="$ROOT/etc/wachbuch-kiosk.registered"
AUTOSTART="$ROOT/etc/xdg/autostart/wachbuch-kiosk.desktop"
LAUNCHER="$ROOT/usr/local/bin/wachbuch-kiosk"
LIB_DIR="$ROOT/usr/local/lib/wachbuch"
GDM_CONF="$ROOT/etc/gdm3/custom.conf"
LOGIND_CONF="$ROOT/etc/systemd/logind.conf.d/staffeta.conf"
# Das Chromium-Snap liest Vorgaben hier, nicht unter /etc/chromium.
POLICY="$ROOT/etc/chromium-browser/policies/managed/wachbuch-kiosk.json"
DEFAULT_USER=wachenterminal
USER_COMMENT=Wachenterminal
# Gruppen, mit denen ein Benutzer Verwaltungsrechte hätte oder erlangen könnte.
ADMIN_GROUPS="root sudo admin adm wheel docker lxd libvirt disk shadow"

# --- Hilfsfunktionen (einzeln geprüft in core/test_kiosk_scripts.py) -----------

# Wert von SCHLÜSSEL ($2) aus DATEI ($1): letzte Zeile, ohne Anführungszeichen.
file_get() {
    [ -r "$1" ] || return 0
    sed -n "s/^$2=//p" "$1" | tail -n 1 | sed "s/^['\"]//; s/['\"]\$//"
}

# Setzt SCHLÜSSEL ($2) in DATEI ($1) genau einmal auf WERT ($3); wie
# deploy/lan/setup-monitoring.sh (Rechte und Besitzer bleiben, Tausch per mv).
env_set() {
    env_tmp="$1.tmp.$$"
    if ! cp -p "$1" "$env_tmp" \
        || ! K="$2" V="$3" awk 'BEGIN { k = ENVIRON["K"]; v = ENVIRON["V"] }
            index($0, k "=") == 1 { if (!found) print k "=" v; found = 1; next } { print }
            END { if (!found) print k "=" v }' "$1" >"$env_tmp" \
        || ! mv -f "$env_tmp" "$1"; then
        rm -f "$env_tmp"
        die "$1 nicht geändert ($2); Platte voll oder Ordner nicht beschreibbar?"
    fi
}

# Automatische Anmeldung in DATEI ($1) für BENUTZER ($2) setzen; leer = aus.
# Nur diese beiden Schlüssel im Abschnitt [daemon] ändern sich.
gdm_autologin() {
    gdm_tmp="$1.tmp.$$"
    cp -p "$1" "$gdm_tmp"
    U="$2" awk '
        function put() {
            if (done) return
            done = 1
            if (ENVIRON["U"] == "") { print "AutomaticLoginEnable=false"; return }
            print "AutomaticLoginEnable=true"
            print "AutomaticLogin=" ENVIRON["U"]
        }
        /^[[:space:]]*\[/ { section = ($0 ~ /^[[:space:]]*\[daemon\]/); print; if (section) put(); next }
        section && /^[[:space:]]*AutomaticLogin(Enable)?[[:space:]]*=/ { next }
        { print }
        END { if (!done) { print "[daemon]"; put() } }' "$1" >"$gdm_tmp"
    mv -f "$gdm_tmp" "$1"
}

gdm_user() {  # Benutzer der automatischen Anmeldung in DATEI ($1)
    [ -r "$1" ] || return 0
    sed -n 's/^[[:space:]]*AutomaticLogin[[:space:]]*=[[:space:]]*//p' "$1" | tail -n 1
}

admin_group_of() {  # erste Gruppe von BENUTZER ($1) mit Verwaltungsrechten
    for member_of in $(id -nG "$1"); do
        for group in $ADMIN_GROUPS; do
            [ "$member_of" != "$group" ] || { printf '%s' "$group"; return 0; }
        done
    done
}

# Hat dieses Skript BENUTZER ($1) angelegt? Erkennbar am Namen aus useradd --comment.
made_by_us() {
    [ "$(getent passwd "$1" | cut -d: -f5 | cut -d, -f1)" = "$USER_COMMENT" ]
}

as_kiosk() {  # Befehl als Kiosk-Benutzer: root folgt so keinen Links in dessen Ordner
    runuser -u "$KIOSK_USER" -- "$@"
}

write_policy() {  # write_policy DATEI PORT
    install -d -m 0755 "$(dirname "$1")"
    cat >"$1" <<EOF
{
  "URLBlocklist": ["*"],
  "URLAllowlist": ["http://localhost:$2"],
  "PasswordManagerEnabled": false,
  "AutofillAddressEnabled": false,
  "AutofillCreditCardEnabled": false,
  "BrowserSignin": 0,
  "SyncDisabled": true,
  "MetricsReportingEnabled": false,
  "SearchSuggestEnabled": false,
  "TranslateEnabled": false,
  "BackgroundModeEnabled": false,
  "DefaultNotificationsSetting": 2,
  "DownloadRestrictions": 3,
  "PrintingEnabled": false,
  "DeveloperToolsAvailability": 2
}
EOF
    chmod 0644 "$1"
}

# Nur die Funktionen laden (Tests): WACHBUCH_KIOSK_LIB=1 . setup-kiosk.sh
if [ "${WACHBUCH_KIOSK_LIB:-}" = 1 ]; then
    # shellcheck disable=SC2317 # exit nur, falls nicht per "." geladen
    return 0 2>/dev/null || exit 0
fi

usage() {
    cat <<'EOF'
Wachenterminal auf Ubuntu Desktop einrichten

Aufruf: sudo sh deploy/lan/setup-kiosk.sh [Optionen]

  --dir PFAD        Staffeta-Ordner (Standard: /opt/wachbuch)
  --user NAME       Benutzer für den Bildschirm (Standard: wachenterminal);
                    wird angelegt, ohne Passwort und ohne sudo
  --label TEXT      Bezeichnung unter Team -> Wachenterminal
  --station SLUG    Wache, falls es mehrere gibt
  --scale ZAHL      Zoom von 1 bis 2, z. B. 1.25 (Standard: automatisch aus der
                    Bildschirmgröße; 14 Zoll Full HD ergibt 1.5)
  --platform ART    x11 (Standard) oder wayland: Anzeigeweg des Browsers
  --register        Bildschirm neu registrieren (nach einem Widerruf)
  --no-register     nicht registrieren (macht der Einrichtungsassistent am
                    Bildschirm selbst oder ein Admin unter Team -> Wachenterminal)
  --uninstall       Kiosk entfernen; Staffeta und seine Daten bleiben
  --remove-user     mit --uninstall: Benutzer samt Ordner löschen, wenn ihn
                    dieses Skript angelegt hat
  -y, --yes         keine Rückfragen
  -h, --help        diese Hilfe
EOF
}

DIR=/opt/wachbuch
KIOSK_USER=""
LABEL="Wachenterminal"
STATION=""
SCALE=""
PLATFORM=""
REGISTER=auto
UNINSTALL=0
REMOVE_USER=0
ASSUME_YES=0
need_value() { [ -n "${2:-}" ] || die "Option $1 braucht einen Wert."; }
while [ $# -gt 0 ]; do
    case "$1" in
        --dir) need_value "$@"; DIR="$2"; shift ;;
        --user) need_value "$@"; KIOSK_USER="$2"; shift ;;
        --label) need_value "$@"; LABEL="$2"; shift ;;
        --station) need_value "$@"; STATION="$2"; shift ;;
        --scale) need_value "$@"; SCALE="$2"; shift ;;
        --platform) need_value "$@"; PLATFORM="$2"; shift ;;
        --register) REGISTER=yes ;;
        --no-register) REGISTER=no ;;
        --uninstall) UNINSTALL=1 ;;
        --remove-user) REMOVE_USER=1 ;;
        -y|--yes) ASSUME_YES=1 ;;
        -h|--help) usage; exit 0 ;;
        *) usage >&2; die "Unbekannte Option: $1" ;;
    esac
    shift
done

[ "$(id -u)" -eq 0 ] || die "Bitte mit sudo ausführen (sudo sh deploy/lan/setup-kiosk.sh …)."
# Werte einer früheren Einrichtung gelten weiter, solange nichts anderes angegeben ist.
KIOSK_USER="${KIOSK_USER:-$(file_get "$CONF" KIOSK_USER)}"
KIOSK_USER="${KIOSK_USER:-$DEFAULT_USER}"
SCALE="${SCALE:-$(file_get "$CONF" KIOSK_SCALE)}"
SCALE="${SCALE:-auto}"
PLATFORM="${PLATFORM:-$(file_get "$CONF" KIOSK_PLATFORM)}"
PLATFORM="${PLATFORM:-x11}"
case "$KIOSK_USER" in
    *[!a-z0-9_-]*|[!a-z]*) die "--user: nur Kleinbuchstaben, Ziffern, - und _, am Anfang ein Buchstabe." ;;
esac
[ "$KIOSK_USER" != "${SUDO_USER:-}" ] || die "Der Bildschirm braucht einen eigenen Benutzer, nicht dein Konto $KIOSK_USER."
printf '%s\n' "$SCALE" | grep -Eqx 'auto|1(\.[0-9]+)?|2(\.0+)?' || die "--scale muss zwischen 1 und 2 liegen (z. B. 1.25)."
case "$PLATFORM" in x11|wayland) ;; *) die "--platform muss x11 oder wayland sein." ;; esac

confirm() {
    [ "$ASSUME_YES" -eq 0 ] && [ -t 0 ] || return 0
    printf '%s [J/n] ' "$1"
    read -r answer || answer=n
    case "$answer" in ''|j|J|ja|Ja|y|Y) ;; *) die "Abgebrochen." ;; esac
}

# --- Entfernen -----------------------------------------------------------------
if [ "$UNINSTALL" -eq 1 ]; then
    confirm "Wachenterminal ($KIOSK_USER) auf diesem Rechner entfernen?"
    # Ohne diese Dateien war hier kein Kiosk dieses Skripts (z. B. Raspberry Pi).
    [ -f "$CONF" ] || [ -f "$AUTOSTART" ] || die "Auf diesem Rechner ist kein Wachenterminal eingerichtet."
    # Sonst bliebe die automatische Anmeldung des eingerichteten Benutzers bestehen.
    set_up=$(file_get "$CONF" KIOSK_USER)
    [ -z "$set_up" ] || [ "$set_up" = "$KIOSK_USER" ] || die "Eingerichtet ist der Benutzer $set_up, nicht $KIOSK_USER. Bitte ohne --user aufrufen."
    id "$KIOSK_USER" >/dev/null 2>&1 || REMOVE_USER=0
    if [ "$REMOVE_USER" -eq 1 ]; then
        # Nie ein Konto löschen, das dieses Skript nicht angelegt hat (--user NAME).
        [ -z "$(admin_group_of "$KIOSK_USER")" ] || die "$KIOSK_USER hat Verwaltungsrechte und wird nicht gelöscht. Bitte ohne --remove-user aufrufen."
        made_by_us "$KIOSK_USER" || die "$KIOSK_USER gab es schon vor der Einrichtung und wird nicht gelöscht. Bitte ohne --remove-user aufrufen."
    fi
    say "Wachenterminal entfernen"
    if [ "$(gdm_user "$GDM_CONF")" = "$KIOSK_USER" ]; then
        gdm_autologin "$GDM_CONF" ""
        info "Automatische Anmeldung aus"
    fi
    if [ "$REMOVE_USER" -eq 1 ]; then
        # Vor den Dateien: Scheitert es, findet ein zweiter Aufruf die Einrichtung noch.
        loginctl terminate-user "$KIOSK_USER" >/dev/null 2>&1 || true
        tries=0
        until userdel --remove "$KIOSK_USER"; do
            tries=$((tries + 1))
            [ "$tries" -lt 5 ] || die "Benutzer $KIOSK_USER nicht gelöscht (noch angemeldet?). Neu starten und erneut versuchen."
            sleep 2
        done
        info "Benutzer $KIOSK_USER gelöscht"
    fi
    rm -f "$AUTOSTART" "$LAUNCHER" "$CONF" "$MARKER" "$POLICY" "$LIB_DIR/kiosk-scale.py"
    cat <<EOF

Entfernt. Beim nächsten Start erscheint wieder die normale Anmeldung.
  - Registrierung sperren: Team -> Wachenterminal -> Widerrufen
  - Bleibt bestehen: Staffeta mit allen Daten, Chromium, TERMINAL_ENABLED=true
    in .env (andere Terminals) und das abgeschaltete Standby (der Server darf
    nicht schlafen).
EOF
    exit 0
fi

# --- Vorprüfung ------------------------------------------------------------------
SCRIPT_DIR=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
for part in kiosk-session.sh kiosk-scale.py; do
    [ -f "$SCRIPT_DIR/$part" ] || die "$SCRIPT_DIR/$part fehlt (vollständigen Checkout verwenden)."
done
[ -d "$DIR" ] || die "$DIR ist kein Ordner. Staffeta zuerst mit install.sh einrichten oder --dir angeben."
DIR=$(CDPATH='' cd -- "$DIR" && pwd)
ENV_FILE="$DIR/.env"
[ -f "$ENV_FILE" ] || die "In $DIR ist Staffeta nicht eingerichtet (.env fehlt). Ordner mit --dir angeben."
[ -z "$(file_get "$ENV_FILE" PI_TLS_DIR)" ] || die "Raspberry Pi: bitte deploy/pi/setup-pi.sh verwenden (docs/PI-WACHENTERMINAL.md)."
[ -x "$DIR/wachbuch" ] || die "$DIR/wachbuch fehlt. Staffeta mit install.sh einrichten oder aktualisieren."
[ -f "$GDM_CONF" ] || die "$GDM_CONF fehlt: Ubuntu Desktop mit GNOME ist nötig (Ubuntu Server: sudo apt install ubuntu-desktop-minimal)."
for tool in snap curl python3 gsettings runuser useradd getent systemctl; do
    command -v "$tool" >/dev/null 2>&1 || die "$tool fehlt (sudo apt install snapd curl python3 libglib2.0-bin)."
done
PORT=$(file_get "$ENV_FILE" HTTP_PORT)
PORT="${PORT:-8090}"
case "$PORT" in *[!0-9]*) die "HTTP_PORT in $ENV_FILE ist keine Zahl." ;; esac
# Der Browser startet erst frisch, wenn sich das Terminal längst gesperrt hat.
IDLE=$(file_get "$ENV_FILE" TERMINAL_IDLE_SECONDS)
case "$IDLE" in ''|*[!0-9]*) IDLE=120 ;; esac
RESET_IDLE=$((IDLE + 60))
[ "$RESET_IDLE" -ge 300 ] || RESET_IDLE=300
SITE=$(file_get "$ENV_FILE" SITE_URL)
case "$SITE" in
    https://*|http://*) ;;
    *) warn "SITE_URL fehlt in $ENV_FILE: Der QR-Code für die App zeigt sonst auf localhost. Adresse eintragen, z. B. SITE_URL=https://wache.example.org" ;;
esac
if id "$KIOSK_USER" >/dev/null 2>&1; then
    [ "$(id -u "$KIOSK_USER")" -ge 1000 ] || die "$KIOSK_USER ist ein Systemkonto. Anderen Namen mit --user angeben."
    group=$(admin_group_of "$KIOSK_USER")
    [ -z "$group" ] || die "$KIOSK_USER gehört zur Gruppe $group. Der Bildschirm braucht einen Benutzer ohne Verwaltungsrechte (--user NAME)."
fi
other=$(gdm_user "$GDM_CONF")
if [ -n "$other" ] && [ "$other" != "$KIOSK_USER" ]; then
    warn "Bisher meldet sich $other automatisch an; künftig $KIOSK_USER."
fi

say "Wachenterminal für $DIR (Adresse am Bildschirm: http://localhost:$PORT)"
confirm "Benutzer $KIOSK_USER, automatische Anmeldung und Vollbild-Browser einrichten? Staffeta startet dabei kurz neu."

# --- 1. Staffeta ------------------------------------------------------------------
say "Wachenterminal in Staffeta einschalten"
if [ "$(file_get "$ENV_FILE" TERMINAL_ENABLED)" = true ]; then
    info "TERMINAL_ENABLED=true ist schon gesetzt"
else
    env_set "$ENV_FILE" TERMINAL_ENABLED true
    info "TERMINAL_ENABLED=true gesetzt, Staffeta startet neu"
    (cd "$DIR" && ./wachbuch start) || die "Staffeta startet nicht. Prüfen mit: sudo $DIR/wachbuch logs web"
fi
curl --noproxy '*' -fsS -o /dev/null --max-time 10 "http://localhost:$PORT/healthz/" \
    || die "http://localhost:$PORT/healthz/ antwortet nicht. Staffeta starten: sudo $DIR/wachbuch start"

# --- 2. Browser -------------------------------------------------------------------
say "Chromium (Snap)"
if snap list chromium >/dev/null 2>&1; then
    info "schon installiert"
else
    snap install chromium || die "Chromium nicht installiert. Internet vorhanden?"
fi
write_policy "$POLICY" "$PORT"
info "Vorgaben: $POLICY (gelten für alle, die auf diesem Rechner Chromium benutzen)"

# --- 3. Benutzer ------------------------------------------------------------------
say "Benutzer $KIOSK_USER"
if id "$KIOSK_USER" >/dev/null 2>&1; then
    info "vorhanden, ohne Verwaltungsrechte"
    made_by_us "$KIOSK_USER" || warn "$KIOSK_USER gab es schon: Alles in diesem Konto ist künftig ohne Passwort am Bildschirm erreichbar."
else
    # Ohne Passwort angelegt: Anmeldung nur automatisch am Bildschirm, nicht per SSH.
    useradd --create-home --shell /bin/bash --comment "$USER_COMMENT" "$KIOSK_USER"
    info "angelegt (Passwort gesperrt, kein sudo)"
fi
# shellcheck disable=SC2016  # Variablen gelten erst im Konto des Terminals
as_kiosk sh -eu -c '
    cd
    umask 077
    mkdir -p .config/autostart .config/wachbuch
    echo yes >.config/gnome-initial-setup-done
    for app in update-notifier gnome-initial-setup-first-login org.gnome.Software; do
        printf "[Desktop Entry]\nType=Application\nName=%s\nHidden=true\n" "$app" >".config/autostart/$app.desktop"
    done'
info "Willkommensdialog und Update-Fenster aus"

# --- 4. Vollbild-Browser ----------------------------------------------------------
say "Vollbild-Browser beim Anmelden"
install -d -m 0755 "$LIB_DIR" "$(dirname "$AUTOSTART")" "$(dirname "$LAUNCHER")"
install -m 0755 "$SCRIPT_DIR/kiosk-session.sh" "$LAUNCHER"
install -m 0644 "$SCRIPT_DIR/kiosk-scale.py" "$LIB_DIR/kiosk-scale.py"
cat >"$CONF.tmp" <<EOF
# Wachenterminal, eingerichtet von deploy/lan/setup-kiosk.sh
KIOSK_USER=$KIOSK_USER
KIOSK_PORT=$PORT
KIOSK_SCALE=$SCALE
KIOSK_PLATFORM=$PLATFORM
KIOSK_RESET_IDLE_SECONDS=$RESET_IDLE
EOF
chmod 0644 "$CONF.tmp"
mv -f "$CONF.tmp" "$CONF"
cat >"$AUTOSTART" <<'EOF'
[Desktop Entry]
Type=Application
Name=Wachenterminal
Comment=Vollbild-Browser für Staffeta (nur für den Kiosk-Benutzer)
Exec=/usr/local/bin/wachbuch-kiosk
Terminal=false
NoDisplay=true
EOF
chmod 0644 "$AUTOSTART"

# --- 5. Registrierung -------------------------------------------------------------
say "Bildschirm registrieren"
REGISTERED="noch nicht"
if [ "$REGISTER" = no ]; then
    info "übersprungen (--no-register)"
elif [ "$REGISTER" = auto ] && [ "$(cat "$MARKER" 2>/dev/null || true)" = "$KIOSK_USER" ]; then
    REGISTERED="ja"
    info "schon registriert (neu registrieren: --register)"
else
    set -- create_terminal --label "$LABEL"
    [ -z "$STATION" ] || set -- "$@" --station "$STATION"
    if result=$(cd "$DIR" && docker compose exec -T web python manage.py "$@" </dev/null 2>&1); then :; fi
    start_path=$(printf '%s\n' "$result" | grep -Eo '^/terminal/start/[A-Za-z0-9_-]+/' | tail -n 1 || true)
    case "$start_path$result" in
        /terminal/start/*)
            # Über die Standardeingabe, damit der Link in keiner Prozessliste steht.
            printf '%s' "$start_path" | as_kiosk sh -eu -c 'cd; umask 077; cat >.config/wachbuch/terminal-start'
            printf '%s\n' "$KIOSK_USER" >"$MARKER"
            REGISTERED="ja, wird beim ersten Start übernommen"
            info "$LABEL registriert"
            ;;
        *Ersteinrichtung*|*"genau eine aktive Wache"*)
            info "Staffeta meldet: Es gibt keine eindeutige Wache mit Admin-Konto."
            info "Noch keine Wache? Dann öffnet der Bildschirm nach dem Neustart die Ersteinrichtung"
            info "und registriert sich dort selbst. Mehrere Wachen: --station SLUG angeben."
            ;;
        *)
            printf '%s\n' "$result" | tail -n 5 >&2
            die "Registrierung fehlgeschlagen. Danach erneut starten; alles Übrige bleibt erhalten."
            ;;
    esac
fi

# --- 6. Kein Standby --------------------------------------------------------------
say "Standby aus, Deckel ohne Wirkung"
systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target >/dev/null 2>&1 \
    || warn "Standby nicht abgeschaltet (systemctl mask sleep.target …)."
install -d -m 0755 "$(dirname "$LOGIND_CONF")"
cat >"$LOGIND_CONF" <<'EOF'
# Staffeta läuft auf diesem Rechner: nie schlafen, auch nicht mit geschlossenem Deckel
[Login]
HandleLidSwitch=ignore
HandleLidSwitchExternalPower=ignore
HandleLidSwitchDocked=ignore
IdleAction=ignore
EOF
chmod 0644 "$LOGIND_CONF"

# --- 7. Automatische Anmeldung ----------------------------------------------------
# Zuletzt: Bis hier ändert ein Abbruch nichts am Start des Rechners.
say "Automatische Anmeldung"
[ -e "$GDM_CONF.vor-kiosk" ] || cp -p "$GDM_CONF" "$GDM_CONF.vor-kiosk"
gdm_autologin "$GDM_CONF" "$KIOSK_USER"
info "$GDM_CONF (vorher: custom.conf.vor-kiosk)"

cat <<EOF

Fertig. Jetzt neu starten: sudo reboot
  Bildschirm:   http://localhost:$PORT/terminal/ (funktioniert ohne Internet)
  Registriert:  $REGISTERED
  Wachen-Code:  Team -> Wachenterminal -> Wachen-Code
  Verwalten:    dein eigenes Konto; vom Bildschirm aus Strg+Alt+F3 oder per SSH
  Protokoll:    sudo journalctl -b _UID=$(id -u "$KIOSK_USER") | grep wachbuch-kiosk
  Entfernen:    sudo sh deploy/lan/setup-kiosk.sh --uninstall
Automatische Anmeldung heißt: Wer den Rechner einschalten kann, sieht den
Sperrbildschirm der Wache. BIOS-Passwort und Grenzen: docs/WACHENTERMINAL-UBUNTU.md
EOF
