#!/usr/bin/env python3
"""Icônes vectorielles pour l'OLED 96x96 du module E.Y.E.

Dessinées en 4x (384x384) puis réduites par le renderer : aucun asset externe,
aucune dépendance autre que Pillow. Les logos sont des approximations
reconnaissables, adaptées à la résolution et au nombre de couleurs de l'écran.
"""

import math

WHITE = (240, 240, 245)
CYAN = (0, 210, 255)
YELLOW = (255, 210, 60)
BLURPLE = (88, 101, 242)


def _p(cx, cy, size, x, y):
    """Coordonnée normalisée (0..1) -> coordonnée canvas."""
    return (cx + (x - 0.5) * size, cy + (y - 0.5) * size)


def _w(size, frac):
    return max(1, int(size * frac))


def volume(d, cx, cy, size):
    p = lambda x, y: _p(cx, cy, size, x, y)
    d.rectangle([p(0.08, 0.38), p(0.30, 0.62)], fill=WHITE)
    d.polygon([p(0.30, 0.38), p(0.52, 0.18), p(0.52, 0.82), p(0.30, 0.62)], fill=WHITE)
    for r in (0.13, 0.25):
        d.arc([p(0.52 - r, 0.5 - r), p(0.52 + r, 0.5 + r)],
              start=-58, end=58, fill=CYAN, width=_w(size, 0.035))


def mic(d, cx, cy, size):
    p = lambda x, y: _p(cx, cy, size, x, y)
    d.rounded_rectangle([p(0.36, 0.12), p(0.64, 0.60)],
                        radius=_w(size, 0.14), fill=WHITE)
    for gy in (0.24, 0.34, 0.44):
        d.line([p(0.41, gy), p(0.59, gy)], fill=(120, 180, 220), width=_w(size, 0.02))
    d.arc([p(0.26, 0.34), p(0.74, 0.82)], start=0, end=180, fill=CYAN, width=_w(size, 0.04))
    d.line([p(0.50, 0.74), p(0.50, 0.88)], fill=CYAN, width=_w(size, 0.04))
    d.line([p(0.36, 0.88), p(0.64, 0.88)], fill=CYAN, width=_w(size, 0.04))


def light(d, cx, cy, size):
    p = lambda x, y: _p(cx, cy, size, x, y)
    r = 0.17
    d.ellipse([p(0.5 - r, 0.5 - r), p(0.5 + r, 0.5 + r)], fill=YELLOW)
    for i in range(8):
        a = i * math.pi / 4
        d.line([p(0.5 + 0.26 * math.cos(a), 0.5 + 0.26 * math.sin(a)),
                p(0.5 + 0.42 * math.cos(a), 0.5 + 0.42 * math.sin(a))],
               fill=YELLOW, width=_w(size, 0.045))


def lutris(d, cx, cy, size):
    p = lambda x, y: _p(cx, cy, size, x, y)
    d.rounded_rectangle([p(0.12, 0.12), p(0.88, 0.88)],
                        radius=_w(size, 0.18), fill=(40, 90, 200))
    d.rectangle([p(0.35, 0.24), p(0.47, 0.72)], fill=WHITE)
    d.rectangle([p(0.35, 0.60), p(0.71, 0.72)], fill=WHITE)
    d.polygon([p(0.47, 0.24), p(0.66, 0.24), p(0.47, 0.52)], fill=(130, 185, 255))


def brave(d, cx, cy, size):
    p = lambda x, y: _p(cx, cy, size, x, y)
    d.polygon([p(0.50, 0.07), p(0.91, 0.24), p(0.86, 0.62),
               p(0.50, 0.93), p(0.14, 0.62), p(0.09, 0.24)], fill=(240, 90, 40))
    d.polygon([p(0.50, 0.17), p(0.80, 0.30), p(0.50, 0.83)], fill=(255, 155, 65))
    d.polygon([p(0.50, 0.17), p(0.20, 0.30), p(0.50, 0.83)], fill=(205, 60, 30))
    d.polygon([p(0.50, 0.30), p(0.66, 0.43), p(0.50, 0.71), p(0.34, 0.43)], fill=WHITE)


def discord(d, cx, cy, size):
    p = lambda x, y: _p(cx, cy, size, x, y)
    d.polygon([p(0.22, 0.16), p(0.78, 0.16), p(0.90, 0.38), p(0.84, 0.76),
               p(0.62, 0.90), p(0.38, 0.90), p(0.16, 0.76), p(0.10, 0.38)], fill=BLURPLE)
    d.ellipse([p(0.31, 0.42), p(0.43, 0.56)], fill=WHITE)
    d.ellipse([p(0.57, 0.42), p(0.69, 0.56)], fill=WHITE)
    d.arc([p(0.30, 0.47), p(0.70, 0.81)], start=15, end=165,
          fill=WHITE, width=_w(size, 0.045))


def thunderbird(d, cx, cy, size):
    p = lambda x, y: _p(cx, cy, size, x, y)
    d.ellipse([p(0.08, 0.08), p(0.92, 0.92)], fill=(30, 110, 200))
    d.rounded_rectangle([p(0.22, 0.52), p(0.78, 0.84)],
                        radius=_w(size, 0.04), fill=(235, 245, 255))
    d.line([p(0.22, 0.54), p(0.50, 0.71), p(0.78, 0.54)],
           fill=(30, 110, 200), width=_w(size, 0.025))
    d.polygon([p(0.19, 0.40), p(0.46, 0.29), p(0.54, 0.48), p(0.30, 0.56)], fill=WHITE)
    d.polygon([p(0.54, 0.29), p(0.81, 0.40), p(0.70, 0.56), p(0.46, 0.48)],
              fill=(200, 225, 255))
    d.ellipse([p(0.44, 0.21), p(0.62, 0.40)], fill=WHITE)
    d.polygon([p(0.60, 0.27), p(0.77, 0.30), p(0.60, 0.35)], fill=(255, 180, 50))


def terminal(d, cx, cy, size):
    p = lambda x, y: _p(cx, cy, size, x, y)
    d.rounded_rectangle([p(0.10, 0.16), p(0.90, 0.84)], radius=_w(size, 0.06),
                        fill=(18, 20, 26), outline=(120, 130, 150), width=_w(size, 0.02))
    w = _w(size, 0.05)
    d.line([p(0.28, 0.37), p(0.44, 0.50), p(0.28, 0.63)], fill=(0, 230, 120), width=w)
    d.line([p(0.50, 0.64), p(0.72, 0.64)], fill=(0, 230, 120), width=w)


def gemini(d, cx, cy, size):
    p = lambda x, y: _p(cx, cy, size, x, y)
    star = []
    for i in range(8):
        a = i * math.pi / 4 - math.pi / 2
        r = 0.44 if i % 2 == 0 else 0.16
        star.append(p(0.50 + r * math.cos(a), 0.50 + r * math.sin(a)))
    d.polygon(star, fill=(120, 130, 255))
    star2 = []
    for i in range(8):
        a = i * math.pi / 4 - math.pi / 2
        r = 0.29 if i % 2 == 0 else 0.10
        star2.append(p(0.52 + r * math.cos(a), 0.48 + r * math.sin(a)))
    d.polygon(star2, fill=(215, 190, 255))


def goose(d, cx, cy, size):
    p = lambda x, y: _p(cx, cy, size, x, y)
    d.ellipse([p(0.08, 0.08), p(0.92, 0.92)], fill=(28, 62, 72))
    d.ellipse([p(0.17, 0.52), p(0.73, 0.87)], fill=WHITE)
    d.rounded_rectangle([p(0.51, 0.29), p(0.66, 0.67)],
                        radius=_w(size, 0.07), fill=WHITE)
    d.ellipse([p(0.51, 0.17), p(0.75, 0.41)], fill=WHITE)
    d.polygon([p(0.72, 0.25), p(0.91, 0.30), p(0.72, 0.35)], fill=(255, 150, 40))
    d.ellipse([p(0.63, 0.24), p(0.68, 0.29)], fill=(20, 20, 25))


ICONS = {
    "volume": volume, "mic": mic, "light": light,
    "lutris": lutris, "brave": brave, "discord": discord,
    "thunderbird": thunderbird, "terminal": terminal,
    "gemini": gemini, "goose": goose,
}


def draw_icon(d, kind, cx, cy, size):
    fn = ICONS.get(kind)
    if fn is not None:
        fn(d, cx, cy, size)
    return fn is not None
