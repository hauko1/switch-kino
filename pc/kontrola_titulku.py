#!/usr/bin/env python3
"""Zkontroluje, jestli titulky (SRT) časově sedí k filmu.

Ze zvuku filmu (ffmpeg, mono 16 kHz, pásmo řeči 300–3400 Hz) se po 50 ms spočítá, kdy se mluví,
a porovná se s intervaly titulků. Hledá se posun (±120 s) a případný rozdíl rychlosti
(PAL 25 ↔ 23,976 fps apod.), při kterém se řeč s titulky nejvíc překrývá.

  python3 kontrola_titulku.py FILM TITULKY [--opravit VÝSTUP.srt]

Výsledek: nejlepší posun a poměr rychlosti, shoda při nulovém posunu vs. nejlepší shoda.
--opravit zapíše titulky s nejlepším posunem / poměrem (UTF-8).
"""
import re, subprocess, sys
import numpy as np

KROK = 0.05          # s – rozlišení
MAX_POSUN = 120.0    # s
POMERY = {"1.000 (beze změny)": 1.0, "25 → 23,976 fps": 25 / (24000 / 1001), "23,976 → 25 fps": (24000 / 1001) / 25,
          "24 → 23,976 fps": 24 / (24000 / 1001), "23,976 → 24 fps": (24000 / 1001) / 24}


def nacti_srt(cesta):
    b = open(cesta, "rb").read()
    for enc in ("utf-8-sig", "cp1250", "latin-1"):
        try:
            t = b.decode(enc); break
        except UnicodeDecodeError:
            pass
    bloky = [x for x in re.split(r"\n\s*\n", t.replace("\r", "")) if x.strip()]
    cues = []
    for bl in bloky:
        m = re.search(r"(\d+):(\d\d):(\d\d)[,.](\d+)\s*-->\s*(\d+):(\d\d):(\d\d)[,.](\d+)", bl)
        if not m:
            continue
        g = [int(x) for x in m.groups()]
        a = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 10 ** len(m.group(4))
        z = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 10 ** len(m.group(8))
        text = bl[m.end():].strip()
        cues.append((a, z, text))
    return cues, enc


def rec_ze_zvuku(film):
    """Vrátí pole 0/1 po KROK s: 1 = v tom úseku je řeč (energie v pásmu řeči nad prahem)."""
    p = subprocess.run(["ffmpeg", "-v", "error", "-i", film, "-map", "0:a:0", "-ac", "1", "-ar", "16000",
                        "-af", "highpass=f=300,lowpass=f=3400", "-f", "s16le", "-"],
                       capture_output=True, check=True)
    x = np.frombuffer(p.stdout, dtype=np.int16).astype(np.float32)
    n = int(16000 * KROK)
    x = x[: len(x) // n * n].reshape(-1, n)
    e = 10 * np.log10((x ** 2).mean(axis=1) + 1e-3)
    # práh: relativně k místní úrovni (hudba/šum pozadí se mění) – 2 s okno
    okno = int(2 / KROK)
    lok = np.convolve(e, np.ones(okno) / okno, mode="same")
    return ((e > lok + 3) & (e > np.percentile(e, 30))).astype(np.float32)


def signal_titulku(cues, delka, pomer=1.0):
    s = np.zeros(delka, dtype=np.float32)
    for a, z, _ in cues:
        i, j = int(a * pomer / KROK), int(z * pomer / KROK)
        if i < delka:
            s[max(i, 0):min(j, delka)] = 1
    return s


def korelace(rec, tit):
    """Překryv pro všechny posuny ±MAX_POSUN (FFT). Kladný posun = titulky posunout později."""
    n = len(rec) + len(tit)
    f = np.fft.irfft(np.fft.rfft(rec - rec.mean(), n) * np.conj(np.fft.rfft(tit - tit.mean(), n)), n)
    m = int(MAX_POSUN / KROK)
    posuny = np.concatenate([np.arange(0, m + 1), np.arange(-m, 0)])
    hodnoty = np.concatenate([f[: m + 1], f[-m:]])
    return posuny * KROK, hodnoty


def main():
    film, srt = sys.argv[1], sys.argv[2]
    cues, enc = nacti_srt(srt)
    rec = rec_ze_zvuku(film)
    vysledky = []
    for nazev, pomer in POMERY.items():
        tit = signal_titulku(cues, len(rec), pomer)
        posuny, h = korelace(rec, tit)
        norm = np.sqrt(((rec - rec.mean()) ** 2).sum() * ((tit - tit.mean()) ** 2).sum()) or 1
        k = int(np.argmax(h))
        nula = float(h[0] / norm)
        vysledky.append((float(h[k] / norm), float(posuny[k]), nazev, pomer, nula))
    vysledky.sort(reverse=True)
    nej = vysledky[0]
    druhy = sorted(r[0] for r in vysledky)[-2]
    print(f"titulky: {len(cues)} řádků, kódování {enc}; film {len(rec) * KROK / 60:.1f} min, poslední titulek {cues[-1][1] / 60:.1f} min")
    for sk, po, nazev, _, nula in vysledky:
        print(f"  {nazev:22s} nejlepší posun {po:+7.2f} s  shoda {sk:.3f}   (při posunu 0: {nula:.3f})")
    sk, po, nazev, pomer, nula = nej
    verdikt = ("SEDÍ" if pomer == 1.0 and abs(po) <= 0.4 else
               "POSUNUTÉ" if pomer == 1.0 else "JINÁ RYCHLOST")
    jistota = "jasné" if sk > 0.12 and sk > 1.3 * max(druhy, 1e-6) or (pomer == 1.0 and sk > 0.12) else "nejisté"
    print(f"VERDIKT: {verdikt} (posun {po:+.2f} s, {nazev}; shoda {sk:.3f}, {jistota})")
    if "--opravit" in sys.argv and verdikt != "SEDÍ":
        out = sys.argv[sys.argv.index("--opravit") + 1]
        def fmt(t):
            t = max(0.0, t); ms = int(round(t * 1000))
            return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"
        with open(out, "w", encoding="utf-8") as f:
            for i, (a, z, t) in enumerate(cues, 1):
                f.write(f"{i}\n{fmt(a * pomer + po)} --> {fmt(z * pomer + po)}\n{t}\n\n")
        print(f"opraveno → {out}")


if __name__ == "__main__":
    main()
