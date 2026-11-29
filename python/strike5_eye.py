#!/usr/bin/env python3
"""Daemon E.Y.E. — 9 fonctions natives du module OLED du Mad Catz S.T.R.I.K.E.5.

Ordre officiel (Strike5.decompiled.cs:3618-3626, index = segment) :
  0 APP    lanceur d'applications (12 entrées max)
  1 VOL    volume général
  2 MIC    volume micro
  3 LED    luminosité OLED (VendorCommandOut 0x91, %*0.63, 0xB8)
  4 T10    minuteur rouge 10 s
  5 T30    minuteur vert 30 s
  6 T60    minuteur bleu 60 s
  7 STOP   chronomètre
  8 CLOCK  horloge

Cercle extérieur : 9 segments blancs, fonction sélectionnée en vert.
Second cercle    : jauge propre au mode (secondes pour CLOCK).
Boutons (hidraw3, report ID 2, bit = usage-1, cf. Strike5.decompiled.cs:3501) :
  bit 14 = MenuNext, 15 = MenuPrevious, 16 = Up, 17 = Down,
  bit 18 = Right / BezelClockwise, 19 = Left / BezelAnticlockwise.

Usage :
  python3 strike5_eye.py --list-modes
  python3 strike5_eye.py --preview-mode CLOCK --preview /tmp/clock.png
  python3 strike5_eye.py --dump-input            # appuie sur les boutons pour mapper
  sudo python3 strike5_eye.py --yes              # daemon complet
  sudo python3 strike5_eye.py --yes --dry-run    # sans commandes audio réelles
"""

import argparse
import json
import math
import os
import select
import signal
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime

from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from strike5_clock import BG, HOURS, MINUTES, SECONDS, SEG_OFF, SEG_ON, TRACK, _arc_ring, _font
from strike5_oled import Oled, image_to_frame
from eye_icons import draw_icon

SIZE = 96
SCALE = 4
BIG = SIZE * SCALE
C = BIG // 2

MODES = ["APP", "VOL", "MIC", "LED", "T10", "T30", "T60", "STOP", "CLOCK"]
MODE_LABEL = {
    "APP": "APPLI", "VOL": "VOLUME", "MIC": "MICRO", "LED": "LUMIERE",
    "T10": "MINUTEUR", "T30": "MINUTEUR", "T60": "MINUTEUR",
    "STOP": "CHRONO", "CLOCK": "HORLOGE",
}
MODE_COLOR = {"T10": (255, 60, 60), "T30": (60, 255, 60), "T60": (60, 120, 255)}
TIMER_DURATION = {"T10": 10.0, "T30": 30.0, "T60": 60.0}

BUTTON_BITS = {14: "next", 15: "prev", 16: "up", 17: "down", 18: "right", 19: "left"}
VID, PID = 0x0738, 0x1108


def find_hidraws():
    """Noeuds hidraw du clavier, quel que soit leur numéro (dock, hub...)."""
    found = []
    for i in range(16):
        base = f"/sys/class/hidraw/hidraw{i}/device/../.."
        try:
            vid = int(open(f"{base}/idVendor").read().strip(), 16)
            pid = int(open(f"{base}/idProduct").read().strip(), 16)
        except (OSError, ValueError):
            continue
        if (vid, pid) == (VID, PID):
            found.append(f"/dev/hidraw{i}")
    return found


HIDRAW_CANDIDATES = find_hidraws() or ["/dev/hidraw3", "/dev/hidraw2",
                                       "/dev/hidraw4", "/dev/hidraw5"]
APPS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "apps.json")

DEFAULT_APPS = [
    {"name": "Lutris", "cmd": "lutris", "icon": "lutris"},
    {"name": "Brave", "cmd": "brave", "icon": "brave"},
    {"name": "Discord", "cmd": "discord", "icon": "discord"},
    {"name": "Thunderbird", "cmd": "thunderbird", "icon": "thunderbird"},
    {"name": "Terminal", "cmd": "konsole", "icon": "terminal"},
    {"name": "Gemini", "cmd": "gemini-desktop", "icon": "gemini"},
    {"name": "Goose", "cmd": "goose", "icon": "goose"},
]


def load_apps():
    try:
        with open(APPS_FILE) as f:
            apps = json.load(f)
        if isinstance(apps, list) and apps:
            return apps[:12]
    except (OSError, ValueError):
        pass
    return DEFAULT_APPS[:12]


@dataclass
class State:
    mode: int = 8
    volume: int = 50
    mic: int = 50
    led: int = 100
    app_index: int = 0
    apps: list = field(default_factory=load_apps)
    timers: dict = field(default_factory=lambda: {k: TIMER_DURATION[k] for k in TIMER_DURATION})
    timer_running: dict = field(default_factory=lambda: {k: False for k in TIMER_DURATION})
    stopwatch_start: float | None = None
    stopwatch_elapsed: float = 0.0
    launch_flash_until: float = 0.0

    @property
    def mode_name(self):
        return MODES[self.mode]


def _center_text(d, text, y, color, px):
    font = _font(px)
    box = d.textbbox((0, 0), text, font=font)
    w, h = box[2] - box[0], box[3] - box[1]
    x = C - w // 2 - box[0]
    d.text((x, int(y) - h // 2 - box[1]), text, font=font, fill=color)


def _small_text(d, text, y, color=(160, 160, 175)):
    _center_text(d, text, y, color, 5)


def _gauge(state, now):
    """Retourne (fraction 0..1, couleur) pour le second cercle."""
    name = state.mode_name
    if name == "CLOCK":
        return (now.second + 1) / 60, SECONDS
    if name == "STOP":
        elapsed = state.stopwatch_elapsed
        if state.stopwatch_start is not None:
            elapsed += time.monotonic() - state.stopwatch_start
        return (elapsed % 60) / 60, SECONDS
    if name in TIMER_DURATION:
        remain = state.timers[name]
        return max(0.0, min(1.0, remain / TIMER_DURATION[name])), MODE_COLOR[name]
    if name in ("VOL", "MIC", "LED"):
        value = {"VOL": state.volume, "MIC": state.mic, "LED": state.led}[name]
        return max(0.0, value / 100), SECONDS
    return (state.app_index + 1) / max(1, len(state.apps)), SEG_ON


def render(state, now=None):
    """Image PIL 96x96 RGB pour l'état courant."""
    now = now or datetime.now()
    img = Image.new("RGB", (BIG, BIG), BG)
    d = ImageDraw.Draw(img)
    name = state.mode_name

    # Cercle extérieur : 9 segments, espacement 5°, décalage d'origine (cf. code officiel)
    for i in range(9):
        a0 = 23 + i * 40
        _arc_ring(d, 47, 43, a0, a0 + 35, SEG_ON if i == state.mode else SEG_OFF, C)

    # Second cercle : jauge du mode
    gauge, color = _gauge(state, now)
    _arc_ring(d, 40, 37, 0, 359.9, TRACK, C)
    if gauge > 0:
        _arc_ring(d, 40, 37, 0, max(0.1, gauge * 360), color, C)

    # Contenu central
    if name == "CLOCK":
        _center_text(d, now.strftime("%H"), C - 55, HOURS, 27)
        _center_text(d, now.strftime("%M"), C + 55, MINUTES, 27)
    elif name == "STOP":
        elapsed = state.stopwatch_elapsed
        if state.stopwatch_start is not None:
            elapsed += time.monotonic() - state.stopwatch_start
        m, s = divmod(int(elapsed), 60)
        _center_text(d, f"{m:02d}:{s:02d}", C, HOURS, 19)
    elif name in TIMER_DURATION:
        remain = max(0, state.timers[name])
        m, s = divmod(int(math.ceil(remain)), 60)
        col = MODE_COLOR[name]
        _center_text(d, f"{m:02d}", C - 55, col, 27)
        _center_text(d, f"{s:02d}", C + 55, col, 27)
    elif name in ("VOL", "MIC", "LED"):
        value = {"VOL": state.volume, "MIC": state.mic, "LED": state.led}[name]
        icon = {"VOL": "volume", "MIC": "mic", "LED": "light"}[name]
        draw_icon(d, icon, C, C - 72, 72)
        _center_text(d, str(value), C + 44, HOURS, 24)
    else:  # APP
        app = state.apps[state.app_index % len(state.apps)]
        draw_icon(d, app.get("icon", ""), C, C - 84, 72)
        _center_text(d, f"{state.app_index + 1}/{len(state.apps)}", C + 8, HOURS, 12)
        _center_text(d, app["name"][:12], C + 56, SEG_ON, 8)
        ok_color = SEG_ON if time.monotonic() < state.launch_flash_until else (0, 200, 255)
        _small_text(d, "OK=LANCER", C + 98, ok_color)

    return img.resize((SIZE, SIZE), Image.LANCZOS)


# ---------- Actions système ----------

def _run(cmd, dry_run=False):
    if dry_run:
        print(f"[dry-run] {' '.join(cmd)}")
        return True
    try:
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"Erreur commande {' '.join(cmd)} : {exc}", file=sys.stderr)
        return False


def _audio_backend(sink):
    """Choix wpctl (PipeWire) puis pactl (PulseAudio)."""
    if subprocess.run(["bash", "-c", "command -v wpctl"], capture_output=True).returncode == 0:
        target = "@DEFAULT_AUDIO_SINK@" if sink else "@DEFAULT_AUDIO_SOURCE@"
        return ["wpctl", "set-volume", target]
    if subprocess.run(["bash", "-c", "command -v pactl"], capture_output=True).returncode == 0:
        target = "@DEFAULT_SINK@" if sink else "@DEFAULT_SOURCE@"
        return ["pactl", "set-sink-volume" if sink else "set-source-volume", target]
    return None


def apply_audio(state, kind, dry_run=False):
    cmd = _audio_backend(kind == "VOL")
    if cmd is None:
        print("Aucun backend audio (wpctl/pactl) trouvé.", file=sys.stderr)
        return
    value = state.volume if kind == "VOL" else state.mic
    if cmd[0] == "wpctl":
        cmd.append(f"{value}%")
    else:
        cmd.append(f"{value}%")
    _run(cmd, dry_run)


def apply_brightness(oled, state, dry_run=False):
    if dry_run:
        print(f"[dry-run] luminosité OLED {state.led} % -> wValue=0x{int(state.led * 0.63):02x}")
        return
    oled.set_brightness(state.led)


def handle_action(state, action, oled, dry_run=False):
    name = state.mode_name
    if action == "next":
        state.mode = (state.mode + 1) % 9
    elif action == "prev":
        state.mode = (state.mode - 1) % 9
    elif action in ("right", "left"):
        delta = 1 if action == "right" else -1
        if name in ("VOL", "MIC", "LED"):
            key = {"VOL": "volume", "MIC": "mic", "LED": "led"}[name]
            setattr(state, key, max(0, min(100, getattr(state, key) + delta * 5)))
            if name == "LED":
                apply_brightness(oled, state, dry_run)
            else:
                apply_audio(state, name, dry_run)
        elif name == "APP":
            state.app_index = (state.app_index + delta) % len(state.apps)
    elif action == "up":
        if name == "STOP":
            if state.stopwatch_start is None:
                state.stopwatch_start = time.monotonic()
            else:
                state.stopwatch_elapsed += time.monotonic() - state.stopwatch_start
                state.stopwatch_start = None
        elif name in TIMER_DURATION:
            state.timer_running[name] = not state.timer_running[name]
        elif name == "APP":
            app = state.apps[state.app_index % len(state.apps)]
            print(f"Lancement : {app['name']}")
            state.launch_flash_until = time.monotonic() + 1.0
            if not dry_run:
                subprocess.Popen(app["cmd"], shell=True, start_new_session=True)
    elif action == "down":
        if name == "STOP":
            state.stopwatch_start = None
            state.stopwatch_elapsed = 0.0
        elif name in TIMER_DURATION:
            state.timer_running[name] = False
            state.timers[name] = TIMER_DURATION[name]


# ---------- Entrées ----------

def open_hidraw(verbose=True):
    denied = []
    for path in (find_hidraws() or HIDRAW_CANDIDATES):
        if not os.path.exists(path):
            continue
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        except PermissionError:
            denied.append(path)
            continue
        except OSError:
            continue
        if verbose:
            print(f"Entrée : {path}")
        return fd
    if verbose:
        if denied:
            print(f"ATTENTION : hidraw non accessible : {', '.join(denied)}", file=sys.stderr)
            print("Les boutons seront ignorés. Relancer install-eye.sh.", file=sys.stderr)
        else:
            print("Aucun noeud hidraw du clavier trouvé.", file=sys.stderr)
    return None


def check_access():
    """Diagnostic des permissions OLED et boutons."""
    from strike5_oled import find_device
    ok = True
    found = find_device()
    if found:
        bus, dev, _ = found
        node = f"/dev/bus/usb/{bus:03d}/{dev:03d}"
        writable = os.access(node, os.W_OK)
        print(f"OLED   {node} : {'OK (écriture)' if writable else 'REFUSÉ'}")
        ok &= writable
    else:
        print("OLED   : clavier 0738:1108 introuvable")
        ok = False
    hid_ok = False
    for path in (find_hidraws() or HIDRAW_CANDIDATES):
        if os.path.exists(path):
            readable = os.access(path, os.R_OK)
            print(f"Boutons {path} : {'OK (lecture)' if readable else 'REFUSÉ'}")
            hid_ok |= readable
    if not hid_ok:
        print("Boutons : aucun hidraw lisible du clavier")
    ok &= hid_ok
    print("Résultat : " + ("OK" if ok else "INCOMPLET — relancer install-eye.sh avec sudo"))
    return 0 if ok else 1


def read_buttons(fd, last_bits, on_action):
    """Lit les rapports disponibles, détecte les fronts montants et appelle on_action."""
    changed = False
    while True:
        try:
            data = os.read(fd, 64)
        except BlockingIOError:
            break
        if not data or data[0] != 2 or len(data) < 5:
            continue
        bits = int.from_bytes(data[1:5], "little")
        for bit, action in BUTTON_BITS.items():
            if (bits & (1 << bit)) and not (last_bits & (1 << bit)):
                print(f"Bouton {action} (bit {bit})")
                on_action(action)
        last_bits = bits
        changed = True
    return last_bits, changed


def dump_input():
    fd = open_hidraw()
    if fd is None:
        print("Aucun hidraw accessible (sudo ?)", file=sys.stderr)
        return 2
    print("Appuie sur les boutons du module E.Y.E. (Ctrl+C pour quitter)")
    prev = None
    try:
        while True:
            ready, _, _ = select.select([fd], [], [], 0.2)
            if not ready:
                continue
            try:
                data = os.read(fd, 64)
            except BlockingIOError:
                continue
            if not data:
                continue
            if data[0] == 2 and len(data) >= 5:
                bits = int.from_bytes(data[1:5], "little")
                if bits != prev:
                    pressed = [a for b, a in BUTTON_BITS.items() if bits & (1 << b)]
                    print(f"report 02 bits=0x{bits:08x} -> {pressed}")
                    prev = bits
    except KeyboardInterrupt:
        pass
    finally:
        os.close(fd)
    return 0


# ---------- Daemon ----------

def run_daemon(args):
    state = State(mode=8)
    if args.mode is not None:
        if args.mode not in MODES:
            print(f"Mode inconnu. Modes : {', '.join(MODES)}", file=sys.stderr)
            return 2
        state.mode = MODES.index(args.mode)

    # Rechargement à chaud de apps.json sans redémarrer le service.
    apps_mtime = os.path.getmtime(APPS_FILE) if os.path.exists(APPS_FILE) else 0

    oled = None
    if args.yes and not args.simulate:
        oled = Oled()
        apply_brightness(oled, state, args.dry_run)

    hid_fd = open_hidraw(verbose=not args.quiet) if not args.no_input else None

    running = True

    def stop(*_):
        nonlocal running
        running = False

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)

    last_bits = 0
    last_frame = 0.0
    last_key = None
    failures = 0

    try:
        while running:
            now = datetime.now()
            mtime = os.path.getmtime(APPS_FILE) if os.path.exists(APPS_FILE) else 0
            if mtime != apps_mtime:
                state.apps = load_apps()
                state.app_index = min(state.app_index, len(state.apps) - 1)
                apps_mtime = mtime
                print("apps.json rechargé")
            if hid_fd is not None:
                last_bits, _ = read_buttons(hid_fd, last_bits,
                                            lambda a: handle_action(state, a, oled, args.dry_run))

            # Mise à jour des minuteurs
            for name in TIMER_DURATION:
                if state.timer_running[name]:
                    state.timers[name] = max(0.0, state.timers[name] - 0.1)
                    if state.timers[name] <= 0:
                        state.timer_running[name] = False

            key = (state.mode, now.strftime("%H%M%S"),
                   state.app_index, state.volume, state.mic, state.led,
                   tuple(round(v, 1) for v in state.timers.values()),
                   tuple(state.timer_running.values()),
                   round(state.stopwatch_elapsed), state.stopwatch_start is not None)
            if key != last_key and time.monotonic() - last_frame >= args.interval:
                frame = image_to_frame(render(state, now))
                if oled is not None:
                    try:
                        oled.send_frame(frame)
                        failures = 0
                    except Exception as exc:
                        failures += 1
                        print(f"Erreur USB ({failures}/5) : {exc}", file=sys.stderr)
                        if failures >= 5:
                            return 1
                        time.sleep(2)
                else:
                    print(f"[preview] mode={state.mode_name} " +
                          f"vol={state.volume} mic={state.mic} led={state.led}")
                last_key = key
                last_frame = time.monotonic()
            time.sleep(0.05)
    finally:
        if hid_fd is not None:
            os.close(hid_fd)
        if oled is not None:
            oled.close()
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--yes", action="store_true", help="confirme l'écriture USB")
    parser.add_argument("--simulate", action="store_true", help="boucle sans écriture USB ni HID (test)")
    parser.add_argument("--dry-run", action="store_true", help="n'applique pas volume/luminosité réels")
    parser.add_argument("--no-input", action="store_true", help="ignore les boutons")
    parser.add_argument("--quiet", action="store_true", help="masque l'annonce de l'entrée HID")
    parser.add_argument("--mode", help=f"mode initial ({', '.join(MODES)})")
    parser.add_argument("--interval", type=float, default=0.1, help="intervalle d'envoi (défaut 0.1 s)")
    parser.add_argument("--preview-mode", help="rend un mode en PNG et quitte")
    parser.add_argument("--preview", help="chemin du PNG avec --preview-mode")
    parser.add_argument("--dump-input", action="store_true", help="affiche les rapports boutons bruts")
    parser.add_argument("--check", action="store_true", help="vérifie les accès OLED et boutons")
    parser.add_argument("--list-modes", action="store_true", help="liste les 9 modes")
    args = parser.parse_args()

    if args.check:
        return check_access()

    if args.list_modes:
        for i, name in enumerate(MODES):
            print(f"{i}  {name:<6} {MODE_LABEL[name]}")
        return 0

    if args.dump_input:
        return dump_input()

    if args.preview_mode:
        if args.preview_mode not in MODES:
            print(f"Mode inconnu. Modes : {', '.join(MODES)}", file=sys.stderr)
            return 2
        state = State(mode=MODES.index(args.preview_mode))
        path = args.preview or f"/tmp/opencode/eye_{args.preview_mode.lower()}.png"
        render(state).save(path)
        print(f"Aperçu écrit : {path}")
        return 0

    if not args.yes and not args.simulate:
        print("Refus : ajouter --yes pour écrire sur l'OLED (ou --preview-mode).", file=sys.stderr)
        return 2

    return run_daemon(args)


if __name__ == "__main__":
    sys.exit(main())
