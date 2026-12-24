#!/usr/bin/env python3
"""Screenshots der Oberfläche für Startseite, Vorführung, Projektseite und Folien.

Nur synthetische Demodaten: Läuft gegen einen lokalen Server mit
`DEMO_MODE=true`, `TERMINAL_ENABLED=true` und den Daten aus `scripts/screenshot_data.py`. Braucht
Playwright (`pip install playwright pillow && playwright install chromium`;
ein vorhandenes Chromium nennt `CHROMIUM_PATH`).

Der Chat ist echt: Zwei Demo-Konten richten je einen Schlüssel ein und
schreiben sich, das Bild darin zeichnet dieses Skript. Kein Bild zeigt
Zugangslinks, QR-Codes, Codes oder Passphrasen.

    python scripts/capture_screens.py [http://127.0.0.1:8765]
    python scripts/sync_design_assets.py   # Kopien für site/ und docs/praesentation/
"""

from __future__ import annotations

import io
import json
import os
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "core" / "static" / "core" / "screens"
BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8765"
PASSWORD = "Demo-Passwort-12345"  # noqa: S105
ADMIN, LEAD, MEMBER = "demo-admin", "demo-schicht", "demo-mitglied"
# Wie in scripts/screenshot_data.py; gilt nur in der Wegwerf-Datenbank.
SCREENSHOT_SECRET = "nur-fuer-bildschirmaufnahmen"  # noqa: S105
PASSPHRASE = "erfundene passphrase nur fuer bilder 4711"  # noqa: S105
# Hintergrund ohne Organisation im Bild, mit seinem Bildnachweis (docs/BILDNACHWEISE.md).
CREDITS = json.loads((ROOT / "core" / "lockscreen_credits.json").read_text(encoding="utf-8"))
BACKGROUND = {
    "css": "lock-bg-33",
    "credit": f"Foto: {CREDITS[32]['artist']} · {CREDITS[32]['license']} · Wikimedia Commons",
}
# Kein QR-Code in veröffentlichten Bildern, auch kein harmloser.
CLEAN_LOCKSCREEN = """background => {
    document.querySelectorAll(".terminal-app-qr, .osk-toggle").forEach(element => element.remove());
    const image = document.querySelector(".lock-bg");
    const credit = document.querySelector(".lock-credit");
    if (image && credit) {
        image.className = "lock-bg " + background.css;
        credit.textContent = background.credit;
    }
}"""
FONT = ROOT / "core" / "static" / "core" / "fonts"

PHONE = {"width": 390, "height": 844}
DESKTOP = {"width": 1440, "height": 900}
TABLET = {"width": 1280, "height": 800}
MONITOR = {"width": 1920, "height": 1080}

# Name, Pfad, Gerät, Farbschema
SHOTS = [
    ("overview-desktop-light", "/uebersicht/", DESKTOP, "light"),
    ("overview-desktop-dark", "/uebersicht/", DESKTOP, "dark"),
    ("overview-phone-light", "/uebersicht/", PHONE, "light"),
    ("overview-phone-dark", "/uebersicht/", PHONE, "dark"),
    ("handovers-phone-light", "/uebergaben/", PHONE, "light"),
    ("warehouse-desktop-light", "/lager/", DESKTOP, "light"),
    ("fleet-desktop-light", "/fuhrpark/", DESKTOP, "light"),
    ("mpg-desktop-dark", "/mpg/", DESKTOP, "dark"),
    ("more-phone-dark", "/mehr/", PHONE, "dark"),
    ("tasks-phone-light", "/aufgaben/", PHONE, "light"),
    ("admin-desktop-light", "/verwaltung/", DESKTOP, "light"),
    ("account-phone-light", "/konto/", PHONE, "light"),
]


def save_webp(png: bytes, target: Path, width: int) -> None:
    image = Image.open(io.BytesIO(png)).convert("RGB")
    if image.width > width:
        image = image.resize((width, round(image.height * width / image.width)), Image.LANCZOS)
    image.save(target, "WEBP", quality=82, method=6)


def login(page, username: str) -> None:
    page.goto(BASE + "/anmelden/")
    page.fill("input[name=username]", username)
    page.fill("input[name=password]", PASSWORD)
    page.click("main form button[type=submit]")
    page.wait_for_load_state("networkidle")


def shelf_picture() -> bytes:
    """Gezeichnetes Materialregal als Bild für den Chat: erfunden, ohne fremde Rechte."""
    from fontTools.ttLib import TTFont

    ttf = io.BytesIO()
    font_file = TTFont(FONT / "atkinson-hyperlegible-next-latin-700-normal.woff2")
    font_file.flavor = None
    font_file.save(ttf)
    ttf.seek(0)
    font = ImageFont.truetype(ttf, 44)
    image = Image.new("RGB", (960, 640), "#dfe6de")
    draw = ImageDraw.Draw(image)
    colors = ("#f8eccf", "#dcebec", "#e4f0dc", "#ece6f6", "#f8e4e0", "#ffffff")
    for index, color in enumerate(colors):
        left, top = 50 + (index % 3) * 295, 50 + (index // 3) * 280
        draw.rectangle((left, top, left + 270, top + 210), fill=color, outline="#14212b", width=5)
        draw.rectangle((left + 30, top + 125, left + 240, top + 185), fill="#ffffff", outline="#14212b", width=3)
        draw.text((left + 135, top + 155), f"Fach {index + 1}", fill="#14212b", font=font, anchor="mm")
        draw.rectangle((left - 12, top + 210, left + 282, top + 230), fill="#66766f")
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=88)
    return buffer.getvalue()


def unlock_chat(page) -> None:
    page.goto(BASE + "/chat/", wait_until="networkidle")
    opener = page.locator("[data-chat-unlock]")
    if opener.count() and opener.first.is_visible():
        opener.first.click()
    dialog = page.locator("#crypto-unlock-dialog")
    if dialog.count() and dialog.is_visible():
        dialog.locator("input[type=password]").first.fill(PASSPHRASE)
        dialog.locator("button[type=submit]").first.click()
        page.wait_for_timeout(2500)


def send(page, text: str, picture: bytes | None = None) -> None:
    if picture:
        page.click("[data-media-pick]")
        with page.expect_file_chooser() as chooser:
            page.click("[data-media-notice-accept]")
        chooser.value.set_files({"name": "regal.jpg", "mimeType": "image/jpeg", "buffer": picture})
        page.wait_for_selector("[data-media-preview]:not([hidden])")
    page.fill("[data-chat-compose] textarea", text)
    page.click("[data-chat-compose] [type=submit]")
    page.wait_for_timeout(2500)


def capture_chat(browser) -> None:
    pages = {}
    for username in (LEAD, MEMBER):
        context = browser.new_context(
            viewport=PHONE, color_scheme="dark", device_scale_factor=2, locale="de-DE", timezone_id="Europe/Berlin"
        )
        page = pages[username] = context.new_page()
        page.on("dialog", lambda dialog: dialog.accept())
        login(page, username)
        page.goto(BASE + "/konto/crypto/")
        for field in page.locator("[data-crypto-setup] input[type=password]").all():
            field.fill(PASSPHRASE)
        page.click("[data-crypto-setup] button[type=submit]")
        page.wait_for_timeout(4000)
    for page in pages.values():
        unlock_chat(page)
    send(pages[LEAD], "Das Materialregal ist neu sortiert. Verbände liegen jetzt in Fach 3.", shelf_picture())
    unlock_chat(pages[MEMBER])
    send(pages[MEMBER], "Danke! Die Etiketten am Schrank klebe ich heute Abend um.")
    pages[MEMBER].evaluate(
        """() => {
            // Bildschirmtastatur des Wachenterminals: an einem Handy gibt es sie nicht.
            document.querySelector(".osk-toggle")?.remove();
            document.activeElement?.blur();
            window.scrollTo(0, window.scrollY + document.querySelector("[data-chat-log]").getBoundingClientRect().top - 90);
            document.querySelector("[data-chat-log]").scrollTop = 0;
        }"""
    )
    pages[MEMBER].wait_for_timeout(1500)
    save_webp(pages[MEMBER].screenshot(), OUT / "chat-phone-dark.webp", PHONE["width"] * 2)
    print("chat-phone-dark.webp")
    for page in pages.values():
        page.context.close()


def capture_station_screens(browser) -> None:
    """Sperrbildschirm des Wachenterminals und Wachen-Display."""
    for name, path, viewport in (
        ("lockscreen-tablet", f"/terminal/start/{SCREENSHOT_SECRET}/", TABLET),
        ("display-monitor-dark", f"/display/start/{SCREENSHOT_SECRET}/", MONITOR),
    ):
        context = browser.new_context(
            viewport=viewport, color_scheme="dark", locale="de-DE", timezone_id="Europe/Berlin", has_touch=True
        )
        page = context.new_page()
        page.goto(BASE + path)
        page.wait_for_timeout(3000)
        fullscreen = page.locator("[data-display-fullscreen]")
        if fullscreen.count():
            # An der Wand läuft das Display im Vollbild, ohne Knöpfe.
            fullscreen.click()
            page.mouse.move(5, 5)
            page.wait_for_timeout(8000)
        page.evaluate(CLEAN_LOCKSCREEN, BACKGROUND)
        page.wait_for_timeout(1500)
        save_webp(page.screenshot(), OUT / f"{name}.webp", viewport["width"])
        print(f"{name}.webp")
        context.close()


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=os.environ.get("CHROMIUM_PATH") or None,
            # Beschriftung des Dateifelds kommt vom Browser, nicht von der Seite.
            env={**os.environ, "LANGUAGE": "de", "LANG": "de_DE.UTF-8"},
            args=["--lang=de-DE"],
        )
        for name, path, viewport, scheme in SHOTS:
            # Sprache festlegen: Ohne locale hängt die Oberfläche (de/en) vom Rechner ab.
            context = browser.new_context(
                viewport=viewport,
                color_scheme=scheme,
                device_scale_factor=2,
                locale="de-DE",
                timezone_id="Europe/Berlin",
            )
            page = context.new_page()
            login(page, ADMIN)
            page.goto(BASE + path, wait_until="networkidle")
            page.evaluate("document.activeElement?.blur(); window.scrollTo(0, 0)")
            # Sichtbarer Bildschirmausschnitt wie auf dem Gerät, keine Ganzseite.
            png = page.screenshot(full_page=False)
            save_webp(png, OUT / f"{name}.webp", viewport["width"] * 2)
            print(f"{name}.webp")
            context.close()
        capture_station_screens(browser)
        capture_chat(browser)
        browser.close()


if __name__ == "__main__":
    main()
