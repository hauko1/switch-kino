#!/usr/bin/env python3
"""Záloha a obnova oddílu SD karty Switche (FAT32) i s atributy FAT (archive bit u složek .nca).

  python3 sd_zaloha.py zaloha  "/run/media/$USER/SWITCH SD"  ~/switch_sd_zaloha
  python3 sd_zaloha.py obnova  ~/switch_sd_zaloha  "/run/media/$USER/SWITCH SD"

Záloha: zkopíruje všechny soubory, uloží atributy do atributy.json a celou kopii
porovná bajt po bajtu s kartou. Obnova: nakopíruje zpět, nastaví atributy a znovu porovná.
"""
import fcntl, json, os, shutil, struct, sys, time

GET, SET = 0x80047210, 0x40047211          # FAT_IOCTL_GET/SET_ATTRIBUTES
SKIP = {"System Volume Information"}
BLOK = 16 * 1024 * 1024


def attr_get(p):
    fd = os.open(p, os.O_RDONLY)
    try:
        b = bytearray(4); fcntl.ioctl(fd, GET, b); return struct.unpack("<I", b)[0]
    finally:
        os.close(fd)


def attr_set(p, a):
    fd = os.open(p, os.O_RDONLY)
    try:
        fcntl.ioctl(fd, SET, struct.pack("<I", a & 0x27))   # RO|HIDDEN|SYSTEM|ARCHIVE (bez DIR/VOLUME)
    finally:
        os.close(fd)


def projdi(koren):
    for d, dirs, files in os.walk(koren):
        if d == koren:
            dirs[:] = [x for x in dirs if x not in SKIP]
        dirs.sort(); files.sort()
        for x in dirs:
            yield os.path.join(d, x), True
        for x in files:
            yield os.path.join(d, x), False


def kopiruj(a, b, stav):
    with open(a, "rb") as fa, open(b, "wb") as fb:
        while blk := fa.read(BLOK):
            fb.write(blk); stav["hotovo"] += len(blk); ukaz(stav)
    shutil.copystat(a, b)


def stejne(a, b, stav):
    if os.path.getsize(a) != os.path.getsize(b):
        return False
    with open(a, "rb") as fa, open(b, "rb") as fb:
        while True:
            x, y = fa.read(BLOK), fb.read(BLOK)
            if x != y:
                return False
            if not x:
                return True
            stav["hotovo"] += len(x); ukaz(stav)


def ukaz(stav, konec=False):
    t = time.time()
    if konec or t - stav.get("t", 0) > 2:
        stav["t"] = t
        rych = stav["hotovo"] / max(1, t - stav["start"]) / 1024**2
        print(f"\r  {stav['co']}: {stav['hotovo'] / 1024**3:.1f} / {stav['celkem'] / 1024**3:.1f} GB  ({rych:.0f} MB/s)",
              end="\n" if konec else "", flush=True)


def prenes(zdroj, cil, atributy_ze_zdroje):
    polozky = list(projdi(zdroj))
    celkem = sum(os.path.getsize(p) for p, je_dir in polozky if not je_dir)
    stav = {"co": "kopíruji", "hotovo": 0, "celkem": celkem, "start": time.time()}
    for p, je_dir in polozky:
        c = os.path.join(cil, os.path.relpath(p, zdroj))
        if je_dir:
            os.makedirs(c, exist_ok=True)
        else:
            kopiruj(p, c, stav)
    ukaz(stav, True)
    stav = {"co": "kontroluji", "hotovo": 0, "celkem": celkem, "start": time.time()}
    for p, je_dir in polozky:
        if not je_dir and not stejne(p, os.path.join(cil, os.path.relpath(p, zdroj)), stav):
            sys.exit(f"\nCHYBA: kopie se liší: {p}")
    ukaz(stav, True)
    return polozky


def main():
    if len(sys.argv) != 4 or sys.argv[1] not in ("zaloha", "obnova"):
        sys.exit(__doc__)
    rezim, zdroj, cil = sys.argv[1], os.path.abspath(sys.argv[2]), os.path.abspath(sys.argv[3])
    if rezim == "zaloha":
        data = os.path.join(cil, "soubory")
        if os.path.exists(data) and os.listdir(data):
            sys.exit(f"{data} už existuje a není prázdná.")
        os.makedirs(data, exist_ok=True)
        atributy = {os.path.relpath(p, zdroj): attr_get(p) for p, _ in projdi(zdroj)}
        polozky = prenes(zdroj, data, True)
        json.dump(atributy, open(os.path.join(cil, "atributy.json"), "w"), indent=0)
        print(f"Záloha hotová a ověřená: {len(polozky)} položek, atributy u {sum(1 for a in atributy.values() if a & 0x27)} z nich.")
    else:
        data = os.path.join(zdroj, "soubory")
        atributy = json.load(open(os.path.join(zdroj, "atributy.json")))
        polozky = prenes(data, cil, False)
        spatne = 0
        for rel, a in atributy.items():
            p = os.path.join(cil, rel)
            attr_set(p, a)
            if attr_get(p) & 0x27 != a & 0x27:
                spatne += 1
        if spatne:
            sys.exit(f"CHYBA: atributy nesedí u {spatne} položek.")
        print(f"Obnova hotová a ověřená: {len(polozky)} položek, atributy nastaveny.")


if __name__ == "__main__":
    main()
