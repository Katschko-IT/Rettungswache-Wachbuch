#!/bin/sh
# Startet das Wachenterminal im Vollbild und hält es am Laufen. Installiert von
# deploy/lan/setup-kiosk.sh als /usr/local/bin/wachbuch-kiosk; der Autostart
# (/etc/xdg/autostart/wachbuch-kiosk.desktop) ruft es bei jeder Anmeldung auf,
# es arbeitet aber nur für den Kiosk-Benutzer aus /etc/wachbuch-kiosk.conf.
# Anleitung: docs/WACHENTERMINAL-UBUNTU.md
#
# - wartet, bis der Server antwortet, und öffnet erst dann den Browser
# - startet den Browser nach einem Absturz neu
# - startet ihn frisch, wenn er benutzt wurde und danach RESET_IDLE_SECONDS
#   lang niemand den Bildschirm berührt hat. Damit verschwinden offene Tabs und
#   Dialoge, die sich ohne Tastatur nicht schließen lassen, und das Chromium-Snap
#   kann sich aktualisieren (snapd wartet sonst bis zu 14 Tage).
# - startet ihn frisch, wenn der Server weg war und wieder antwortet (Update,
#   Neustart): Sonst bliebe eine Fehlerseite des Browsers stehen. Wer gerade
#   tippt, wird nicht unterbrochen (OUTAGE_IDLE_SECONDS ohne Eingabe).
set -u

CONF="${WACHBUCH_KIOSK_CONF:-/etc/wachbuch-kiosk.conf}"
[ -r "$CONF" ] || exit 0
# shellcheck source=/dev/null
. "$CONF"
[ "$(id -un)" = "${KIOSK_USER:-}" ] || exit 0

PORT="${KIOSK_PORT:-8090}"
ORIGIN="http://localhost:$PORT"
CHROMIUM="${KIOSK_CHROMIUM:-/snap/bin/chromium}"
SCALE="${KIOSK_SCALE:-auto}"
PLATFORM="${KIOSK_PLATFORM:-x11}"
RESET_IDLE_SECONDS="${KIOSK_RESET_IDLE_SECONDS:-300}"
OUTAGE_IDLE_SECONDS="${KIOSK_OUTAGE_IDLE_SECONDS:-60}"
INTERVAL="${KIOSK_INTERVAL:-5}"
LIB="${KIOSK_LIB:-/usr/local/lib/wachbuch}"
# Das Snap darf in $HOME keine versteckten Ordner lesen; sein eigener Ordner geht.
PROFILE="$HOME/snap/chromium/common/wachenterminal"
START_FILE="$HOME/.config/wachbuch/terminal-start"

log() { printf 'wachbuch-kiosk: %s\n' "$*" >&2; }

# --- Desktop des Kiosk-Benutzers -------------------------------------------
# Bei jedem Start neu gesetzt; unbekannte Schlüssel (andere GNOME-Version)
# werden übergangen.
gset() { gsettings set "$@" >/dev/null 2>&1 || true; }
prepare_desktop() {
    gset org.gnome.desktop.session idle-delay 0
    gset org.gnome.desktop.screensaver lock-enabled false
    gset org.gnome.desktop.screensaver idle-activation-enabled false
    gset org.gnome.desktop.screensaver ubuntu-lock-on-suspend false
    gset org.gnome.desktop.lockdown disable-lock-screen true
    gset org.gnome.desktop.lockdown disable-user-switching true
    gset org.gnome.desktop.lockdown disable-command-line true
    gset org.gnome.desktop.notifications show-banners false
    gset org.gnome.desktop.notifications show-in-lock-screen false
    gset org.gnome.settings-daemon.plugins.power sleep-inactive-ac-type nothing
    gset org.gnome.settings-daemon.plugins.power sleep-inactive-battery-type nothing
    gset org.gnome.settings-daemon.plugins.power idle-dim false
    gset org.gnome.settings-daemon.plugins.power power-button-action interactive
    gset org.gnome.settings-daemon.peripherals.touchscreen orientation-lock true
    gset org.gnome.desktop.interface enable-hot-corners false
    # Staffeta bringt eine eigene Bildschirmtastatur mit; zwei wären zu viel.
    gset org.gnome.desktop.a11y.applications screen-keyboard-enabled false
}

server_up() { curl --noproxy '*' -fs -o /dev/null --max-time 3 "$ORIGIN/healthz/"; }

# Läuft die Ersteinrichtung noch? Dann bleibt der Browser offen, sonst gingen
# halb ausgefüllte Schritte verloren.
setup_running() {
    curl --noproxy '*' -s -o /dev/null --max-time 3 -w '%{redirect_url}' "$ORIGIN/terminal/" | grep -q '/setup/'
}

# Sekunden seit der letzten Eingabe (Touch, Maus, Tastatur); leer = unbekannt.
idle_seconds() {
    idle_ms=$(gdbus call --session --dest org.gnome.Mutter.IdleMonitor \
        --object-path /org/gnome/Mutter/IdleMonitor/Core \
        --method org.gnome.Mutter.IdleMonitor.GetIdletime 2>/dev/null \
        | sed -n 's/^(uint64 \([0-9][0-9]*\),)$/\1/p')
    [ -z "$idle_ms" ] || printf '%s' "$((idle_ms / 1000))"
}

browser_pids() { pgrep -u "$(id -u)" -f -- "--user-data-dir=$PROFILE" || true; }

stop_browser() {
    # TERM, damit Chromium Cookies (Registrierung des Terminals) noch speichert.
    # BROWSER_PID ist 0, solange noch kein Browser läuft; kill 0 träfe dann die
    # ganze Prozessgruppe statt nur des Browsers.
    if [ "$BROWSER_PID" -gt 0 ]; then
        kill "$BROWSER_PID" 2>/dev/null || true
    fi
    pkill -TERM -u "$(id -u)" -f -- "--user-data-dir=$PROFILE" 2>/dev/null || true
    tries=0
    while [ -n "$(browser_pids)" ] && [ "$tries" -lt 10 ]; do
        sleep 1
        tries=$((tries + 1))
    done
    pkill -KILL -u "$(id -u)" -f -- "--user-data-dir=$PROFILE" 2>/dev/null || true
    if [ "$BROWSER_PID" -gt 0 ]; then
        wait "$BROWSER_PID" 2>/dev/null || true
    fi
}

start_browser() {
    path=/terminal/
    if [ -s "$START_FILE" ]; then
        candidate=$(cat "$START_FILE")
        case "$candidate" in
            /terminal/start/*[!A-Za-z0-9/_-]*) ;;
            /terminal/start/?*) path=$candidate ;;
        esac
    fi
    scale="$SCALE"
    if [ "$scale" = auto ]; then
        scale=$(python3 "$LIB/kiosk-scale.py" 2>/dev/null || echo 1)
    fi
    LANGUAGE=de "$CHROMIUM" --kiosk --lang=de --ozone-platform="$PLATFORM" \
        --force-device-scale-factor="${scale:-1}" \
        --no-first-run --noerrdialogs --disable-infobars \
        --disable-session-crashed-bubble --hide-crash-restore-bubble \
        --disable-features=Translate --disable-pinch --overscroll-history-navigation=0 \
        --check-for-update-interval=31536000 --password-store=basic \
        --user-data-dir="$PROFILE" "$ORIGIN$path" &
    BROWSER_PID=$!
    STARTED=$(date +%s)
}

# Nur die Funktionen laden (Tests).
if [ "${WACHBUCH_KIOSK_LIB:-}" = 1 ]; then
    # shellcheck disable=SC2317 # exit nur, falls nicht per "." geladen
    return 0 2>/dev/null || exit 0
fi

BROWSER_PID=0
trap 'stop_browser; exit 0' TERM INT HUP
prepare_desktop
short_runs=0
while :; do
    waited=0
    until server_up; do
        [ "$waited" -ne 0 ] || log "warte auf $ORIGIN"
        waited=1
        sleep 3
    done
    start_browser
    misses=0
    while kill -0 "$BROWSER_PID" 2>/dev/null; do
        sleep "$INTERVAL"
        age=$(($(date +%s) - STARTED))
        # Der Start-Link ist eingelöst, sobald der Browser eine Minute lief:
        # Chromium schreibt Cookies erst nach etwa 30 Sekunden auf die Platte.
        if [ -e "$START_FILE" ] && [ "$age" -ge "${KIOSK_START_FILE_SECONDS:-60}" ] && server_up; then
            rm -f "$START_FILE"
        fi
        idle=$(idle_seconds)
        [ -n "$idle" ] || continue
        # Erst zwei Fehlschläge in Folge sind ein Ausfall, einer kann Last sein.
        if ! server_up; then
            misses=$((misses + 1))
        elif [ "$misses" -lt 2 ]; then
            misses=0
        elif [ "$idle" -ge "$OUTAGE_IDLE_SECONDS" ] && ! setup_running; then
            log "Server antwortet wieder, Browser startet frisch"
            stop_browser
            break
        fi
        # Seit dem Start benutzt (idle < age) und jetzt lange genug in Ruhe.
        if [ "$idle" -ge "$RESET_IDLE_SECONDS" ] && [ "$((idle + 2 * INTERVAL))" -lt "$age" ] \
            && server_up && ! setup_running; then
            log "seit $idle s keine Eingabe, Browser startet frisch"
            stop_browser
            break
        fi
    done
    wait "$BROWSER_PID" 2>/dev/null || true
    if [ "$(($(date +%s) - STARTED))" -lt 20 ]; then
        # Stürzt er immer wieder sofort ab, langsamer werden statt die CPU zu belegen.
        [ "$short_runs" -ge 11 ] || short_runs=$((short_runs + 1))
        log "Browser sofort beendet, neuer Versuch in $((short_runs * 5)) s"
        sleep "$((short_runs * ${KIOSK_BACKOFF_SECONDS:-5}))"
    else
        short_runs=0
        sleep 1
    fi
done
