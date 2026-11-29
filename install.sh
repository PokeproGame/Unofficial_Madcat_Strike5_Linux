#!/usr/bin/env bash
# Installation portable du daemon E.Y.E. sur une machine Linux (x86_64).
# Copier ce dossier sur la cible puis : ./install.sh
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
ME="$(id -un)"

echo "[*] Prérequis..."
for c in systemctl udevadm install gcc getent; do
  command -v "$c" >/dev/null || { echo "Outil manquant : $c" >&2; exit 1; }
done

echo "[*] Binaire et configuration..."
mkdir -p "$HOME/.local/bin" "$HOME/.config/strike5-eye" "$HOME/.config/systemd/user"
install -m 0755 "$DIR/strike5-eye" "$HOME/.local/bin/strike5-eye"
install -m 0644 "$DIR/apps.tsv" "$HOME/.config/strike5-eye/apps.tsv"

echo "[*] Règle udev (OLED + boutons)..."
RULE_TMP="$(mktemp)"
if getent group plugdev >/dev/null 2>&1; then
  cp "$DIR/99-strike5-oled.rules" "$RULE_TMP"
else
  # Pas de groupe plugdev : on garde uniquement uaccess.
  sed 's/, GROUP="plugdev"//' "$DIR/99-strike5-oled.rules" > "$RULE_TMP"
fi
sudo install -m 0644 "$RULE_TMP" /etc/udev/rules.d/99-strike5-oled.rules
rm -f "$RULE_TMP"
sudo udevadm control --reload-rules
sudo udevadm trigger --subsystem-match=usb --attr-match=idVendor=0738 --attr-match=idProduct=1108
sudo udevadm trigger --subsystem-match=hidraw

echo "[*] Service utilisateur..."
SERVICE_TMP="$(mktemp)"
cp "$DIR/strike5-eye.service" "$SERVICE_TMP"
if [ -n "${EYE_DISPLAY:-}" ]; then
  sed -i "s|^Environment=DISPLAY=.*|Environment=DISPLAY=$EYE_DISPLAY|" "$SERVICE_TMP"
fi
install -m 0644 "$SERVICE_TMP" "$HOME/.config/systemd/user/strike5-eye.service"
rm -f "$SERVICE_TMP"

echo "[*] Démarrage au boot (linger)..."
sudo loginctl enable-linger "$ME"
systemctl --user daemon-reload
systemctl --user enable strike5-eye.service
systemctl --user restart strike5-eye.service

echo "[*] Vérification..."
"$HOME/.local/bin/strike5-eye" --check || true
systemctl --user --no-pager status strike5-eye.service || true
echo
echo "Terminé. Logs : journalctl --user -u strike5-eye.service -f"
echo "Si aucune fenêtre ne s'ouvre depuis le lanceur, ajustez DISPLAY :"
echo "  EYE_DISPLAY=:0 ./install.sh"
