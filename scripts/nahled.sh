#!/bin/bash
# Náhled Kina na PC (Linux) – stejný kód jako na Switchi, jen bez libnx; cesty míří do složek na disku.
#
#   scripts/nahled.sh <složka-jako-SD>            # otevře okno: ←/→ výběr, Enter přehrát, X podrobnosti, Esc konec
#   KINO_SCENAR="40:shot1,45:R,70:shot2,72:Q" SDL_VIDEODRIVER=offscreen scripts/nahled.sh <sd>   # snímky obrazovky
#
# <složka-jako-SD> musí obsahovat filmy/filmy.tsv (a volitelně filmy/plakaty/*.jpg).
# Potřeba: gcc, SDL2, SDL2_image, SDL2_ttf (vývojové hlavičky).
set -e
ZDE="$(cd "$(dirname "$0")/.." && pwd)"
SD="$(cd "${1:?cesta ke složce se SD daty}" && pwd)/"
gcc -O2 -DNAHLED -DSD="\"$SD\"" -DROMFS="\"$ZDE/romfs/\"" "$ZDE/source/main.c" -o /tmp/kino_nahled \
    $(pkg-config --cflags --libs sdl2 SDL2_image SDL2_ttf) -lm
exec /tmp/kino_nahled
