#!/usr/bin/env python3
"""Horloge lisible pour l'écran OLED rond (96x96) du STRIKE 5, mise à jour en continu.

Mise en page : l'heure sur deux lignes (HH puis MM) en gros caractères au centre,
le SECOND cercle (intérieur) marque les secondes, le CERCLE EXTÉRIEUR porte les
9 segments des fonctions (un seul actif à la fois).

Aperçu sans toucher au matériel :
  python3 strike5_clock.py --preview apercu.png --active 0
  python3 strike5_clock.py --preview apercu.png --no-segments

Envoi continu à l'écran (même commande USB que oled_test.py, répétée) :
  sudo python3 strike5_clock.py --yes
  sudo python3 strike5_clock.py --yes --brightness 60 --interval 1

Dépend de strike5_oled.py (classe Oled, fonction image_to_frame) dans le même dossier.
"""

import argparse
import math
import os
import signal
import sys
import time
from datetime import datetime

from PIL import Image, ImageDraw, ImageFont

SIZE = 96          # taille réelle de l'écran
SCALE = 4          # dessin en 4x puis réduction : bords lisses
FONT_PATHS = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf",
]

BG = (0, 0, 0)
TRACK = (40, 40, 48)       # fond de l'anneau des secondes
SECONDS = (0, 200, 255)    # progression des secondes
HOURS = (255, 255, 255)
MINUTES = (255, 190, 40)
SEG_OFF = (255, 255, 255)   # cercle extérieur : 9 segments blancs
SEG_ON = (0, 230, 60)       # segment de la fonction sélectionnée : vert


def _font(px):
    for path in FONT_PATHS:
        if os.path.exists(path):
            return ImageFont.truetype(path, px * SCALE)
    return ImageFont.load_default()


def _arc_ring(d, r_out, r_in, start_deg, end_deg, color, c):
    """Arc épais entre deux rayons (angles en degrés, 0 = midi, sens horaire)."""
    box = [c - r_out * SCALE, c - r_out * SCALE, c + r_out * SCALE, c + r_out * SCALE]
    d.arc(box, start=start_deg - 90, end=end_deg - 90, fill=color,
          width=int((r_out - r_in) * SCALE))


def render_clock(now=None, segments=True, active=None):
    """Retourne une image PIL RGB 96x96.

    Cercle extérieur (r=43..47) : 9 segments blancs, celui de la fonction
                                  sélectionnée en vert.
    Second cercle (r=37..40)    : fond + progression des secondes.
    Centre                      : HH puis MM sur deux lignes.
    """
    now = now or datetime.now()
    big = SIZE * SCALE
    c = big // 2
    img = Image.new("RGB", (big, big), BG)
    d = ImageDraw.Draw(img)

    # Cercle extérieur : fonctions (9 segments de 40°, espacés de 6°)
    if segments:
        for i in range(9):
            a0 = i * 40 + 3
            a1 = (i + 1) * 40 - 3
            col = SEG_ON if active == i else SEG_OFF
            _arc_ring(d, 47, 43, a0, a1, col, c)

    # Second cercle : secondes (fond gris + progression cyan)
    _arc_ring(d, 40, 37, 0, 359.9, TRACK, c)
    sec_deg = (now.second + 1) / 60 * 360
    _arc_ring(d, 40, 37, 0, sec_deg, SECONDS, c)

    # Heure au centre : la place est fixée par le second cercle (r=37)
    px = int(34 * 0.80)
    font = _font(px)
    hh, mm = now.strftime("%H"), now.strftime("%M")
    for text, color, dy in ((hh, HOURS, -0.52), (mm, MINUTES, 0.52)):
        bbox = d.textbbox((0, 0), text, font=font)
        w, h = bbox[2] - bbox[0], bbox[3] - bbox[1]
        x = c - w // 2 - bbox[0]
        y = int(c + dy * px * SCALE) - h // 2 - bbox[1]
        d.text((x, y), text, font=font, fill=color)

    return img.resize((SIZE, SIZE), Image.LANCZOS)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--preview", help="écrit un PNG et quitte (aucun accès USB)")
    parser.add_argument("--segments", action=argparse.BooleanOptionalAction, default=True,
                        help="cercle extérieur : 9 segments de fonctions (défaut ; --no-segments pour masquer)")
    parser.add_argument("--active", type=int, default=None, help="segment de fonction actif (0..8)")
    parser.add_argument("--yes", action="store_true", help="confirme l'écriture USB répétée")
    parser.add_argument("--brightness", type=int, default=None, help="0..100")
    parser.add_argument("--interval", type=float, default=1.0, help="secondes entre deux images (défaut 1)")
    args = parser.parse_args()

    if args.preview:
        render_clock(segments=args.segments, active=args.active).save(args.preview)
        print(f"Aperçu écrit : {args.preview}")
        return 0

    if not args.yes:
        print("Refus : ajouter --yes pour envoyer des images au clavier en continu.", file=sys.stderr)
        return 2

    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from strike5_oled import Oled, image_to_frame

    running = True

    def stop(*_):
        nonlocal running
        running = False

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)

    failures = 0
    last_sent = 0.0
    last_key = None
    with Oled() as oled:
        if args.brightness is not None:
            oled.set_brightness(args.brightness)
        while running:
            now = datetime.now()
            key = now.strftime("%H%M%S")
            if key != last_key and time.monotonic() - last_sent >= args.interval:
                try:
                    oled.send_frame(image_to_frame(render_clock(now, args.segments, args.active)))
                    failures = 0
                    last_key = key
                    last_sent = time.monotonic()
                except Exception as exc:  # erreur USB : on réessaie puis on abandonne
                    failures += 1
                    print(f"Erreur d'envoi ({failures}/5) : {exc}", file=sys.stderr)
                    if failures >= 5:
                        return 1
                    time.sleep(2)
            time.sleep(0.1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
