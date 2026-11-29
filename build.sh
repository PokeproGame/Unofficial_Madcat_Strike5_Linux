#!/usr/bin/env bash
# Recompile le binaire depuis les sources fournies.
# eye_assets.h est déjà généré : ni Python ni Pillow ne sont nécessaires.
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"

echo "[*] Compilation de strike5-eye..."
gcc -O2 -Wall -Wextra -o strike5-eye strike5_eye.c -lm
echo "Binaire prêt : $DIR/strike5-eye"
