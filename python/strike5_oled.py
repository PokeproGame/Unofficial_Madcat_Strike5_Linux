#!/usr/bin/env python3
"""Accès bas niveau à l'écran OLED du Mad Catz S.T.R.I.K.E.5 sous Linux.

Protocole établi par analyse statique (voir notes/protocole.md) :
  - transferts de contrôle constructeur sur EP0 : OUT  bmRequestType=0x40, bRequest=0x91, wValue, wIndex
  - image : bulk OUT sur l'endpoint 0x04 de l'interface 2,
            96x96 pixels RGB565 little-endian = 18 432 octets,
            lignes dans l'ordre inverse (miroir vertical).

Dépendances : ctypes/fcntl (stdlib) + Pillow pour le rendu.
Accès : root ou règle udev.
"""

import ctypes
import fcntl
import os
import struct
import time
import math

VID = 0x0738
PID = 0x1108
INTERFACE = 2
EP_OUT = 0x04
EP_IN = 0x83

SCREEN_W = 96
SCREEN_H = 96
FRAME_BYTES = SCREEN_W * SCREEN_H * 2

REQ_VENDOR_OUT = 0x91
REQ_VENDOR_IN = 0x90
IDX_SCREEN_UPDATE = 0x0075
IDX_BRIGHTNESS = 0x00B8

USBDEVFS_CLAIMINTERFACE = 0x8004550F
USBDEVFS_RELEASEINTERFACE = 0x80045510
USBDEVFS_CONTROL = 0xC0185500
USBDEVFS_BULK = 0xC0185502


class CtrlTransfer(ctypes.Structure):
    _fields_ = [
        ("bRequestType", ctypes.c_uint8),
        ("bRequest", ctypes.c_uint8),
        ("wValue", ctypes.c_uint16),
        ("wIndex", ctypes.c_uint16),
        ("wLength", ctypes.c_uint16),
        ("timeout", ctypes.c_uint32),
        ("data", ctypes.c_void_p),
    ]


class BulkTransfer(ctypes.Structure):
    _fields_ = [
        ("ep", ctypes.c_uint),
        ("len", ctypes.c_uint),
        ("timeout", ctypes.c_uint),
        ("data", ctypes.c_void_p),
    ]


def find_device():
    base = "/sys/bus/usb/devices"
    for name in os.listdir(base):
        path = os.path.join(base, name)
        try:
            with open(os.path.join(path, "idVendor")) as f:
                vid = int(f.read().strip(), 16)
            with open(os.path.join(path, "idProduct")) as f:
                pid = int(f.read().strip(), 16)
            if (vid, pid) != (VID, PID):
                continue
            with open(os.path.join(path, "busnum")) as f:
                bus = int(f.read().strip())
            with open(os.path.join(path, "devnum")) as f:
                dev = int(f.read().strip())
        except OSError:
            continue
        return bus, dev, path
    return None


class Oled:
    def __init__(self):
        found = find_device()
        if not found:
            raise RuntimeError("clavier 0738:1108 introuvable")
        bus, dev, self.syspath = found
        self.node = f"/dev/bus/usb/{bus:03d}/{dev:03d}"
        self.fd = os.open(self.node, os.O_RDWR)
        self._iface = ctypes.c_uint(INTERFACE)
        fcntl.ioctl(self.fd, USBDEVFS_CLAIMINTERFACE, self._iface)

    def close(self):
        try:
            fcntl.ioctl(self.fd, USBDEVFS_RELEASEINTERFACE, self._iface)
        finally:
            os.close(self.fd)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def control_out(self, request, value, index, data=b"", timeout=1000):
        buf = ctypes.create_string_buffer(data, len(data)) if data else None
        xfer = CtrlTransfer(
            bRequestType=0x40,
            bRequest=request,
            wValue=value,
            wIndex=index,
            wLength=len(data),
            timeout=timeout,
            data=ctypes.cast(buf, ctypes.c_void_p) if buf else None,
        )
        fcntl.ioctl(self.fd, USBDEVFS_CONTROL, xfer)

    def control_in(self, request, value, index, length, timeout=1000):
        buf = ctypes.create_string_buffer(length)
        xfer = CtrlTransfer(
            bRequestType=0xC0,
            bRequest=request,
            wValue=value,
            wIndex=index,
            wLength=length,
            timeout=timeout,
            data=ctypes.cast(buf, ctypes.c_void_p),
        )
        fcntl.ioctl(self.fd, USBDEVFS_CONTROL, xfer)
        return bytes(buf.raw[:length])

    def bulk_out(self, data, timeout=5000):
        buf = ctypes.create_string_buffer(data, len(data))
        xfer = BulkTransfer(
            ep=EP_OUT,
            len=len(data),
            timeout=timeout,
            data=ctypes.cast(buf, ctypes.c_void_p),
        )
        fcntl.ioctl(self.fd, USBDEVFS_BULK, xfer)

    def set_brightness(self, percent):
        percent = max(0, min(100, int(percent)))
        value = int(percent * 0.63)
        self.control_out(REQ_VENDOR_OUT, value, IDX_BRIGHTNESS)
        return value

    def send_frame(self, frame):
        if len(frame) != FRAME_BYTES:
            raise ValueError(f"frame de {len(frame)} octets, attendu {FRAME_BYTES}")
        self.control_out(REQ_VENDOR_OUT, 0x0000, IDX_SCREEN_UPDATE)
        self.bulk_out(frame)

    def read_ids(self):
        vid = struct.unpack("<H", self.control_in(REQ_VENDOR_IN, 0, 0, 2))[0]
        pid = struct.unpack("<H", self.control_in(REQ_VENDOR_IN, 0, 1, 2))[0]
        return vid, pid


def image_to_frame(img):
    """Image Pillow 96x96 RGB -> 18 432 octets RGB565, miroir vertical."""
    img = img.convert("RGB").resize((SCREEN_W, SCREEN_H))
    px = img.load()
    out = bytearray(FRAME_BYTES)
    o = 0
    for y in range(SCREEN_H - 1, -1, -1):
        for x in range(SCREEN_W):
            r, g, b = px[x, y]
            v = ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)
            out[o] = v & 0xFF
            out[o + 1] = v >> 8
            o += 2
    return bytes(out)


def render_time(now=None):
    """Retourne une image 96×96 RGB prête à envoyer vers l'OLED.
    - Fond très sombre, couleur brute d'après capture officielle : (~16, 15, 24)
    - Texte HH:MM en petit, au centre de l'écran, couleur blanche cassé
    - Deux cadrans extérieurs ronds en contour gris moyen
    - Pas de seconde main (trait bleu central retiré)
    - Pas de deuxième affichage d'heure en haut
    - 4 barres en bas suggérant les modes / sélections
    """
    from PIL import Image, ImageDraw, ImageFont

    now = now or time.localtime()

    # Couleurs d'après capture officielle analysée :
    # Fond : très sombre bleu-noir (~16, 15, 24)
    # Texte : cassé/blanc pour contraste sur fond sombre
    # Cercles : contour gris moyen
    # Barres du bas : gris moyen
    
    BG_DARK = (16, 15, 24)   # fond très sombre d'après capture officielle
    TEXT = (220, 220, 220)   # texte cassé/blanc
    CIRCLE_OUTLINE = (150, 150, 150)  # contours des cadrans en gris moyen
    BAR_COLOR = (150, 150, 150)  # barres du bas

    img = Image.new("RGB", (SCREEN_W, SCREEN_H), BG_DARK)
    draw = ImageDraw.Draw(img)

    text = time.strftime("%H:%M", now)

    # Chargement de la police, ajustement de la taille
    font_path = None
    for p in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        if os.path.exists(p):
            font_path = p
            break
    if font_path is None:
        font = ImageFont.load_default()
    else:
        fs = 22
        while fs >= 8:
            font = ImageFont.truetype(font_path, fs)
            box = draw.textbbox((0, 0), text, font=font)
            w, h = box[2] - box[0], box[3] - box[1]
            # Texte doit tenir dans le cercle intérieur (rayon 18)
            # en étant centré au milieu de l'écran
            if w <= 32 and h <= 32:
                break
            fs -= 2
        if fs < 8:
            font = ImageFont.load_default()

    box = draw.textbbox((0, 0), text, font=font)
    w, h = box[2] - box[0], box[3] - box[1]
    # Positionner l'heure en petit au centre de l'écran,
    # mais en bas du tiers supérieur pour éviter le haut de l'écran
    tx = (SCREEN_W - w) / 2 - box[0]
    # Placer le texte: y = 3/8 de l'écran (milieu-bas, pas en haut)
    ty = SCREEN_H * 3 // 8 - box[1]
    draw.text((tx, ty), text, fill=TEXT, font=font)

    # --- Deux cadrans extérieurs (contours ronds) ---
    # Dessin de deux cercles extérieurs en contour gris
    # Cercle extérieur: rayon 42, centred, epaisseur 2
    # Cercle intérieur: rayon 18, centred, epaisseur 1
    center_x, center_y = SCREEN_W // 2, SCREEN_H // 2
    radius_outer = 42
    radius_inner = 18

    # Cercle extérieur (grand cadran)
    draw.ellipse(
        [center_x - radius_outer, center_y - radius_outer, center_x + radius_outer, center_y + radius_outer],
        outline=CIRCLE_OUTLINE,
        width=2,
    )

    # Cercle intérieur (petit cadran)
    draw.ellipse(
        [center_x - radius_inner, center_y - radius_inner, center_x + radius_inner, center_y + radius_inner],
        outline=CIRCLE_OUTLINE,
        width=1,
    )

    # --- 4 barres en bas suggérant les modes / sélections ---
    bar_h = 3
    bar_y = SCREEN_H - 8
    bar_gap = 16
    for i in range(4):
        bx = 6 + i * bar_gap
        draw.rectangle([bx, bar_y - bar_h, bx + 10, bar_y], fill=BAR_COLOR)

    return img