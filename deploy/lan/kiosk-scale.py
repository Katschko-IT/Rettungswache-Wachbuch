"""Zoom des Kiosk-Browsers aus der Bildschirmgröße (EDID) berechnen.

Ziel sind etwa 110 CSS-Pixel pro Zoll: Schrift und Tasten wirken dann auf
10 bis 24 Zoll ähnlich groß (14 Zoll Full HD: 1.5). Die Seite bleibt mindestens
1024 CSS-Pixel breit. Ergebnis in Viertelschritten zwischen 1 und 2; ohne
Angaben 1.

Läuft mit dem Python des Rechners (Ubuntu 24.04: 3.12, Raspberry Pi OS: 3.11),
deshalb Klammern um die Ausnahmen behalten.
"""

import sys
from pathlib import Path


def kiosk_scale(drm: Path) -> float:
    for status in sorted(drm.glob("card*-*/status")):
        try:
            if status.read_text().strip() != "connected":
                continue
            edid = (status.parent / "edid").read_bytes()
            width_px = int((status.parent / "modes").read_text().split()[0].split("x")[0])
        except (OSError, ValueError, IndexError):
            continue
        width_cm = edid[21] if len(edid) > 22 else 0
        if not width_cm:
            continue
        dpi = width_px / (width_cm / 2.54)
        scale = min(dpi / 110, width_px / 1024, 2.0)
        return max(1.0, round(scale * 4) / 4)
    return 1.0


if __name__ == "__main__":
    print(f"{kiosk_scale(Path(sys.argv[1] if len(sys.argv) > 1 else '/sys/class/drm')):g}")
