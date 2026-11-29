#!/usr/bin/env python3
"""Kino SD – připraví SD kartu Switche pro aplikaci Kino.

Co udělá:
  1. zkopíruje filmy ze zdrojové složky do <SD>/filmy/ pod jmény bez mezer a diakritiky,
  2. ke každému filmu najde na Wikipedii český název, popis, žánr a plakát
     (když plakát nenajde, vezme snímek z filmu),
  3. vytvoří katalog <SD>/filmy/filmy.tsv, který čte aplikace Kino,
  4. nahraje aplikace: <SD>/switch/kino/kino.nro, přehrávač <SD>/switch/SwitchWave/ (a záložní NXMP).

Použití:
  python3 kino_sd.py /run/media/$USER/SWITCH              # SD karta připojená přes Hekate (USB Tools → SD Card)
  python3 kino_sd.py /run/media/$USER/SWITCH --zdroj ~/Videa/filmy
  python3 kino_sd.py /run/media/$USER/SWITCH --bez-aplikaci  # jen filmy a katalog

Film smazaný z <SD>/filmy/ zmizí z katalogu při dalším spuštění.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

PRIPONY = {".mp4", ".mkv", ".avi", ".mov", ".m4v", ".webm", ".ts", ".m2ts", ".wmv", ".mpg", ".mpeg"}
UA = {"User-Agent": "KinoSD/0.1 (homebrew film catalog for a game console)"}
FAT32_MAX = 4 * 1024**3 - 1
PROJEKT = Path(__file__).resolve().parent.parent          # ~/switch-kino
KINO_NRO = PROJEKT / "kino.nro"
NXMP_ZIP = PROJEKT / "nxmp" / "nxmp-0.9.3.zip"
SWITCHWAVE_ZIP = PROJEKT / "switchwave" / "SwitchWave-1.1.2-e9a7737.zip"
SWITCHWAVE_KINO = PROJEKT / "switchwave-src" / "build" / "SwitchWave.nro"   # vlastní sestavení (sestav.sh)
POPIS_MAX = 1300   # bajtů; aplikace má na popis 1400
NAZEV_MAX = 150


# ------------------------------------------------------------------ pomocné

def info(*a):
    print(*a, flush=True)


def slug(text):
    """Název souboru bez mezer a diakritiky (NXMP dostává cestu jako argument oddělený mezerami)."""
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    t = re.sub(r"[^A-Za-z0-9.-]+", "_", t).strip("_.")
    return t or "film"


def utf8_zkrat(text, max_bajtu):
    b = text.encode()
    if len(b) <= max_bajtu:
        return text
    t = b[:max_bajtu].decode(errors="ignore")
    t = t[: t.rfind(" ")] if " " in t else t
    return t.rstrip(" ,;:") + "…"


def tsv_pole(text):
    return re.sub(r"[\t\r\n]+", " ", str(text or "")).strip()


def rozloz_nazev(jmeno):
    """'Nocni vlak (2019) (1080p BluRay x265)' → ('Nocni vlak', '2019'); 'Posledni.Leto.2015.1080p' → ('Posledni Leto', '2015')."""
    m = re.match(r"^(.*?)[\s._(\[]+((?:19|20)\d\d)(?:[\s._)\]]|$)", jmeno)
    if m:
        nazev, rok = m.group(1), m.group(2)
    else:
        nazev, rok = re.split(r"[(\[]", jmeno)[0], ""
    nazev = re.sub(r"[._]+", " ", nazev).strip(" -")
    return nazev or jmeno, rok


def delka_minut(soubor):
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                              "-of", "default=nw=1:nk=1", str(soubor)],
                             capture_output=True, text=True, timeout=60).stdout.strip()
        return round(float(out) / 60)
    except (ValueError, subprocess.SubprocessError, OSError):
        return 0


ZMENSENE = PROJEKT / "zmensene"


def zmensi_pro_fat32(zdroj, jmeno):
    """Překóduje film pod 4 GB (HEVC 8bit + stereo AAC) do ~/switch-kino/zmensene/. Originál zůstává."""
    ZMENSENE.mkdir(exist_ok=True)
    cil = ZMENSENE / jmeno
    if cil.exists() and 0 < cil.stat().st_size <= FAT32_MAX:
        info("    zmenšená kopie už existuje")
        return cil
    try:
        sekund = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                       "-of", "default=nw=1:nk=1", str(zdroj)],
                                      capture_output=True, text=True).stdout.strip())
    except ValueError:
        return None
    audio_k = 192
    video_k = int(3.5e9 * 8 / sekund / 1000) - audio_k        # cíl ~3,5 GB, rezerva pod 4 GB
    for koder in (["hevc_nvenc", "-preset", "p6", "-tune", "hq", "-rc", "vbr"],   # grafika NVIDIA
                  ["libx265", "-preset", "fast"]):                                 # procesor (pomalé)
        for pokus in range(2):
            vk = int(video_k * (0.85 ** pokus))
            info(f"    zmenšuji pro FAT32 ({koder[0]}, video {vk} kb/s)… může to trvat i desítky minut")
            docasny = cil.with_suffix(".castecne.mp4")
            prikaz = ["ffmpeg", "-v", "error", "-stats", "-y", "-i", str(zdroj),
                      "-map", "0:v:0", "-map", "0:a:0", "-dn", "-sn",
                      "-c:v", *koder, "-b:v", f"{vk}k", "-maxrate", f"{vk * 2}k", "-bufsize", f"{vk * 4}k",
                      "-pix_fmt", "yuv420p", "-profile:v", "main", "-tag:v", "hvc1",
                      "-c:a", "aac", "-ac", "2", "-b:a", f"{audio_k}k", "-movflags", "+faststart", str(docasny)]
            if subprocess.run(prikaz).returncode != 0:
                docasny.unlink(missing_ok=True)
                break                       # tenhle kodér nejde → zkusit další
            if docasny.stat().st_size <= FAT32_MAX:
                docasny.rename(cil)
                info(f"    zmenšeno na {cil.stat().st_size / 1024**3:.1f} GB → {cil}")
                return cil
            docasny.unlink()
    return None


def typ_fs(cesta):
    try:
        return subprocess.run(["findmnt", "-no", "FSTYPE", "--target", str(cesta)],
                              capture_output=True, text=True).stdout.strip()
    except OSError:
        return ""


# ------------------------------------------------------------------ Wikipedie

_posledni = 0.0


def api(url, **params):
    """GET s JSON odpovědí; drží rozestupy mezi dotazy a při 429 počká a zkusí znovu."""
    global _posledni
    params.setdefault("format", "json")
    params.setdefault("formatversion", 2)
    adresa = url + "?" + urllib.parse.urlencode(params)
    for pokus in range(5):
        cekej = 1.0 - (time.time() - _posledni)
        if cekej > 0:
            time.sleep(cekej)
        _posledni = time.time()
        try:
            with urllib.request.urlopen(urllib.request.Request(adresa, headers=UA), timeout=30) as o:
                return json.load(o)
        except urllib.error.HTTPError as e:
            if e.code in (429, 503) and pokus < 4:
                pauza = int(e.headers.get("Retry-After") or 0) or 5 * (pokus + 1)
                info(f"    Wikipedie žádá o zpomalení, čekám {pauza} s…")
                time.sleep(pauza)
                continue
            raise
    return None


def stahni(url, cil):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as o:
        cil.write_bytes(o.read())


ENWP = "https://en.wikipedia.org/w/api.php"
CSWP = "https://cs.wikipedia.org/w/api.php"
WD = "https://www.wikidata.org/w/api.php"


def je_film(wd_id):
    r = api(WD, action="wbgetentities", ids=wd_id, props="claims")
    claims = r["entities"][wd_id].get("claims", {}) if r else {}
    typy = {c["mainsnak"].get("datavalue", {}).get("value", {}).get("id") for c in claims.get("P31", [])}
    # Q11424 film, Q506240 televizní film, Q24862 krátký film, Q202866 animovaný film
    return bool(typy & {"Q11424", "Q506240", "Q24862", "Q202866"}), claims


def najdi_metadata(nazev, rok):
    """Vrátí dict s nazev, popis, zanr, plakat_url (cokoli může chybět)."""
    vysledek = {}
    dotazy = [f"{nazev} {rok} film", f"{nazev} film"] if rok else [f"{nazev} film"]
    stranka = claims = None
    for dotaz in dotazy:
        r = api(ENWP, action="query", list="search", srsearch=dotaz, srlimit=5)
        for hit in (r or {}).get("query", {}).get("search", []):
            p = api(ENWP, action="query", titles=hit["title"], prop="pageprops", ppprop="wikibase_item")
            wd = p["query"]["pages"][0].get("pageprops", {}).get("wikibase_item")
            if not wd:
                continue
            film, cl = je_film(wd)
            if not film:
                continue
            if rok:
                datumy = [c["mainsnak"].get("datavalue", {}).get("value", {}).get("time", "")
                          for c in cl.get("P577", [])]
                if datumy and not any(d[1:5] == rok for d in datumy):
                    continue
            stranka, claims = hit["title"], cl
            break
        if stranka:
            break
    if not stranka:
        return vysledek

    # český název a popis (když česká stránka není, anglický popis)
    p = api(ENWP, action="query", titles=stranka, prop="langlinks|extracts", lllang="cs",
            exintro=1, explaintext=1)["query"]["pages"][0]
    cs = (p.get("langlinks") or [{}])[0].get("title")
    popis = p.get("extract", "")
    if cs:
        vysledek["nazev"] = re.sub(r"\s*\([^)]*film[^)]*\)$", "", cs)
        pc = api(CSWP, action="query", titles=cs, prop="extracts", exintro=1, explaintext=1)
        popis = pc["query"]["pages"][0].get("extract") or popis
    vysledek["popis"] = re.sub(r"\s+", " ", popis).strip()

    # žánr z Wikidat česky („filmové drama“ → „drama“)
    zanry = [c["mainsnak"].get("datavalue", {}).get("value", {}).get("id") for c in claims.get("P136", [])]
    zanry = [z for z in zanry if z][:8]
    if zanry:
        r = api(WD, action="wbgetentities", ids="|".join(zanry), props="labels", languages="cs")
        nazvy = []
        for z in zanry:
            l = r["entities"].get(z, {}).get("labels", {}).get("cs", {}).get("value", "")
            if not l or l.endswith(" film") or l == "film":
                continue
            l = re.sub(r"\bfilmov(é|ý|á)\s+", "", l).strip()
            if l and l not in nazvy:
                nazvy.append(l)
        vysledek["zanr"] = ", ".join(nazvy[:3])

    # plakát z infoboxu anglické Wikipedie
    wt = api(ENWP, action="parse", page=stranka, prop="wikitext", section=0)["parse"]["wikitext"]
    m = re.search(r"\|\s*image\s*=\s*(?:\[\[)?(?:File:|Soubor:)?([^\n|\]]+)", wt)
    if m and m.group(1).strip():
        r = api(ENWP, action="query", titles="File:" + m.group(1).strip(), prop="imageinfo",
                iiprop="url", iiurlwidth=400)
        ii = (r["query"]["pages"][0].get("imageinfo") or [{}])[0]
        vysledek["plakat_url"] = ii.get("thumburl") or ii.get("url")
    vysledek["wiki"] = stranka
    return vysledek


# ------------------------------------------------------------------ plakáty

def uprav_plakat(vstup, vystup):
    """Na 300×450 (2:3), JPG – malé soubory, aplikace je načte rychle."""
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(vstup), "-vf",
                    "scale=300:450:force_original_aspect_ratio=increase,crop=300:450",
                    "-frames:v", "1", "-q:v", "3", str(vystup)], check=True, timeout=60)


def snimek_z_filmu(film, vystup, minut):
    for cas in (int(minut * 60 * 0.2), 0):   # 20 % filmu (mimo úvodní titulky), jinak úplný začátek
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(cas), "-i", str(film), "-vf",
                        "scale=-2:450,crop=300:450", "-frames:v", "1", "-q:v", "3", str(vystup)],
                       check=True, timeout=120)
        if vystup.exists() and vystup.stat().st_size > 0:
            return
    raise OSError("ze souboru nejde získat snímek")


# ------------------------------------------------------------------ kopírování

TITULKY = {".srt", ".ass", ".ssa", ".vtt"}


def kopiruj_titulky(film, cil_filmu):
    """Titulky vedle filmu ve zdrojové složce (Film.srt, Film.en.srt, Film.cs.srt …) → na kartu
    jako <jméno filmu na kartě>.<jazyk>.<přípona>, převedené do UTF-8. Přehrávač (mpv, sub-auto)
    si je načte sám."""
    for t in sorted(film.parent.iterdir()):
        if t.suffix.lower() not in TITULKY or not t.name.startswith(film.stem + "."):
            continue
        zbytek = t.name[len(film.stem) + 1:-len(t.suffix)]          # "en", "cs", "" …
        jazyk = zbytek.lower() if re.fullmatch(r"[a-z]{2,3}(\.sdh|\.forced)?", zbytek.lower()) else "en"
        cil = cil_filmu.with_name(f"{cil_filmu.stem}.{jazyk}{t.suffix.lower()}")
        b = t.read_bytes()
        for enc in ("utf-8-sig", "cp1250", "latin-1"):
            try:
                text = b.decode(enc); break
            except UnicodeDecodeError:
                pass
        cil.write_text(text, encoding="utf-8")
        info(f"    titulky {t.name} → filmy/{cil.name}" + (f" (převedeno z {enc})" if enc != "utf-8-sig" else ""))


def kopiruj(zdroj, cil):
    velikost = zdroj.stat().st_size
    if cil.exists() and cil.stat().st_size == velikost:
        info("    už je na kartě, přeskakuji kopírování")
        return
    docasny = cil.with_name(cil.name + ".castecne")
    hotovo, posledni = 0, -1
    with open(zdroj, "rb") as a, open(docasny, "wb") as b:
        while blok := a.read(8 * 1024 * 1024):
            b.write(blok)
            hotovo += len(blok)
            pct = hotovo * 100 // velikost
            if pct != posledni and pct % 5 == 0:
                print(f"\r    kopíruji… {pct} %  ({hotovo / 1024**3:.1f} / {velikost / 1024**3:.1f} GB)",
                      end="", flush=True)
                posledni = pct
        b.flush()
        os.fsync(b.fileno())
    docasny.rename(cil)
    print()


def vrat_hbmenu(sd):
    """Kdysi bylo Kino na místě sdmc:/hbmenu.nro – vrátit tam původní Homebrew Menu.
    (Návrat z filmu do Kina teď zařizuje upravený SwitchWave.)"""
    koren, puvodni = sd / "hbmenu.nro", sd / "switch" / "hbmenu.nro"
    if puvodni.exists() and b"nx-hbmenu" in puvodni.read_bytes() and \
            (not koren.exists() or b"nx-hbmenu" not in koren.read_bytes()):
        shutil.copy2(puvodni, koren)
        puvodni.unlink()
        info("Homebrew Menu vráceno na své místo (hbmenu.nro)")


def nainstaluj_aplikace(sd):
    if KINO_NRO.exists():
        (sd / "switch" / "kino").mkdir(parents=True, exist_ok=True)
        shutil.copy2(KINO_NRO, sd / "switch" / "kino" / "kino.nro")
        info("Aplikace Kino → switch/kino/kino.nro")
        vrat_hbmenu(sd)
    else:
        info(f"POZOR: chybí {KINO_NRO}, nejdřív aplikaci přelož (make v ~/switch-kino).")
    # SwitchWave – hlavní přehrávač (ovládání na obrazovce); zip obsahuje jen switch/SwitchWave/
    if SWITCHWAVE_ZIP.exists():
        with zipfile.ZipFile(SWITCHWAVE_ZIP) as z:
            for clen in z.namelist():
                if not clen.startswith("switch/") or ".." in clen:
                    raise SystemExit(f"Nečekaný soubor v archivu SwitchWave: {clen}")
            nro = sd / "switch" / "SwitchWave" / "SwitchWave.nro"
            conf = sd / "switch" / "SwitchWave" / "mpv.conf"
            if not conf.exists():
                z.extract("switch/SwitchWave/mpv.conf", sd)
            # upravená verze pro Kino (nová lišta, název filmu), jinak oficiální ze zipu
            data = SWITCHWAVE_KINO.read_bytes() if SWITCHWAVE_KINO.exists() else z.read("switch/SwitchWave/SwitchWave.nro")
            if nro.exists() and nro.read_bytes() == data:
                info("Přehrávač SwitchWave už na kartě je.")
            else:
                nro.parent.mkdir(parents=True, exist_ok=True)
                nro.write_bytes(data)
                info("Přehrávač SwitchWave " + ("(upravený pro Kino)" if SWITCHWAVE_KINO.exists() else "1.1.2") + " → switch/SwitchWave/")
    else:
        info(f"POZOR: chybí {SWITCHWAVE_ZIP}, SwitchWave nenainstalován.")
    if not NXMP_ZIP.exists():
        info(f"POZOR: chybí {NXMP_ZIP}, NXMP nenainstalován.")
        return
    nxmp_dir = sd / "switch" / "nxmp"
    with zipfile.ZipFile(NXMP_ZIP) as z:
        for clen in z.namelist():   # jen do switch/nxmp/, nic mimo
            if not clen.startswith("nxmp/") or ".." in clen:
                raise SystemExit(f"Nečekaný soubor v archivu NXMP: {clen}")
        stejny = (nxmp_dir / "nxmp.nro").exists() and \
            (nxmp_dir / "nxmp.nro").stat().st_size == z.getinfo("nxmp/nxmp.nro").file_size
        if stejny:
            info("Přehrávač NXMP 0.9.3 už na kartě je.")
            return
        if nxmp_dir.exists():
            # starší NXMP neumí otevřít film předaný z Kina → záloha do počítače a nahrazení
            zaloha = PROJEKT / "zaloha" / time.strftime("nxmp_z_karty_%Y-%m-%d_%H%M%S")
            shutil.copytree(nxmp_dir, zaloha)
            info(f"Starší NXMP zazálohován do {zaloha}")
        z.extractall(sd / "switch")
    info("Přehrávač NXMP 0.9.3 → switch/nxmp/")


# ------------------------------------------------------------------ hlavní

def main():
    ap = argparse.ArgumentParser(description="Nahraje filmy a katalog pro aplikaci Kino na SD kartu Switche.")
    ap.add_argument("sd", type=Path, help="kořen SD karty (např. /run/media/$USER/SWITCH)")
    ap.add_argument("--zdroj", type=Path, default=Path.home() / "Desktop" / "filmy",
                    help="složka s filmy (výchozí ~/Desktop/filmy)")
    ap.add_argument("--bez-aplikaci", action="store_true", help="nenahrávat kino.nro a NXMP")
    ap.add_argument("--nezmensovat", action="store_true", help="filmy nad 4 GB na FAT32 jen přeskočit")
    ap.add_argument("--bez-internetu", action="store_true", help="nehledat na Wikipedii, plakát = snímek z filmu")
    a = ap.parse_args()

    sd, zdroj = a.sd.expanduser().resolve(), a.zdroj.expanduser().resolve()
    if not sd.is_dir():
        sys.exit(f"{sd} neexistuje. Je SD karta připojená (Hekate → USB Tools → SD Card)?")
    if not (sd / "atmosphere").exists() and not (sd / "bootloader").exists():
        info(f"POZOR: v {sd} nevidím složky atmosphere/ ani bootloader/ – je to opravdu SD karta Switche?")
        if input("Pokračovat? [a/N] ").strip().lower() not in ("a", "ano", "y"):
            sys.exit(1)

    fs = typ_fs(sd)
    fat32 = fs in ("vfat", "fat", "msdos")
    info(f"SD karta: {sd}  (souborový systém: {fs or 'neznámý'})")

    filmy_dir, plakaty_dir = sd / "filmy", sd / "filmy" / "plakaty"
    plakaty_dir.mkdir(parents=True, exist_ok=True)
    meta_soubor = filmy_dir / "kino_meta.json"
    meta = json.loads(meta_soubor.read_text()) if meta_soubor.exists() else {}

    if not a.bez_aplikaci:
        nainstaluj_aplikace(sd)

    # 1) kopírování nových filmů
    preskocene = []
    zdrojove = sorted(p for p in zdroj.iterdir() if p.suffix.lower() in PRIPONY) if zdroj.is_dir() else []
    if not zdrojove:
        info(f"Ve složce {zdroj} nejsou žádné filmy, jen obnovím katalog z toho, co už je na kartě.")
    for p in zdrojove:
        nazev, rok = rozloz_nazev(p.stem)
        cilove = slug(f"{nazev} {rok}".strip()) + p.suffix.lower()
        info(f"\n{p.name}\n    → filmy/{cilove}")
        velikost = p.stat().st_size
        zdroj_souboru = p
        if fat32 and velikost > FAT32_MAX:
            info(f"    má {velikost / 1024**3:.1f} GB a karta je FAT32 (max. 4 GB na soubor)")
            cilove = Path(cilove).stem + ".mp4"
            zmenseny = None if a.nezmensovat else zmensi_pro_fat32(p, cilove)
            if not zmenseny:
                info("    PŘESKOČENO: nejde zmenšit pod 4 GB.")
                preskocene.append(p.name)
                continue
            zdroj_souboru, velikost = zmenseny, zmenseny.stat().st_size
            info(f"    → filmy/{cilove}")
        cil = filmy_dir / cilove
        volno = shutil.disk_usage(sd).free
        if not (cil.exists() and cil.stat().st_size == velikost) and velikost > volno - 200 * 1024**2:
            info(f"    PŘESKOČENO: na kartě je volných jen {volno / 1024**3:.1f} GB.")
            preskocene.append(p.name)
            continue
        kopiruj(zdroj_souboru, cil)
        kopiruj_titulky(p, cil)
        m = meta.setdefault(cilove, {})
        m.setdefault("nazev_soubor", nazev)
        m.setdefault("rok", rok)

    # 2) metadata a plakáty pro všechno, co na kartě je
    na_karte = sorted(p for p in filmy_dir.iterdir()
                      if p.is_file() and p.suffix.lower() in PRIPONY)
    for p in na_karte:
        m = meta.setdefault(p.name, {})
        if "nazev_soubor" not in m:
            m["nazev_soubor"], m["rok"] = rozloz_nazev(p.stem.replace("_", " "))
        if not m.get("minut"):
            m["minut"] = delka_minut(p)
        if not a.bez_internetu and not m.get("hledano"):
            info(f"\nHledám na Wikipedii: {m['nazev_soubor']} ({m['rok'] or '?'})")
            try:
                w = najdi_metadata(m["nazev_soubor"], m["rok"])
                m.update({k: v for k, v in w.items() if v})
                m["hledano"] = True
                info(f"    {'nalezeno: ' + w['wiki'] if w.get('wiki') else 'nenalezeno, použiji název ze souboru'}")
            except (urllib.error.URLError, KeyError, IndexError, TimeoutError) as e:
                info(f"    nepodařilo se ({e}); zkusím to příště znovu")
        plakat = plakaty_dir / (p.stem + ".jpg")
        if not plakat.exists():
            hotovo = False
            if m.get("plakat_url"):
                docasny = plakaty_dir / (p.stem + ".stazeno")
                try:
                    stahni(m["plakat_url"], docasny)
                    uprav_plakat(docasny, plakat)
                    hotovo = True
                    info("    plakát z Wikipedie")
                except (urllib.error.URLError, subprocess.SubprocessError, OSError) as e:
                    info(f"    plakát se nepodařilo stáhnout ({e})")
                finally:
                    docasny.unlink(missing_ok=True)
            if not hotovo:
                try:
                    snimek_z_filmu(p, plakat, m.get("minut", 0))
                    info("    plakát = snímek z filmu")
                except (subprocess.SubprocessError, OSError):
                    info("    plakát nebude (aplikace ukáže název)")
        m["plakat"] = plakat.name if plakat.exists() else ""
        meta_soubor.write_text(json.dumps(meta, ensure_ascii=False, indent=1))

    # 3) katalog
    radky = ["nazev\trok\tsoubor\tplakat\tminut\tzanr\tpopis"]
    polozky = []
    for p in na_karte:
        m = meta[p.name]
        nazev = utf8_zkrat(m.get("nazev") or m["nazev_soubor"], NAZEV_MAX)
        polozky.append((nazev.lower(), "\t".join(tsv_pole(x) for x in (
            nazev, m.get("rok", ""), p.name, m.get("plakat", ""), m.get("minut", 0),
            m.get("zanr", ""), utf8_zkrat(m.get("popis", ""), POPIS_MAX)))))
    radky += [r for _, r in sorted(polozky)]
    (filmy_dir / "filmy.tsv").write_text("\n".join(radky) + "\n", encoding="utf-8")
    meta_soubor.write_text(json.dumps({k: v for k, v in meta.items() if (filmy_dir / k).exists()},
                                      ensure_ascii=False, indent=1))
    for t in filmy_dir.iterdir():   # titulky smazaných filmů
        if t.suffix.lower() in TITULKY and not any(t.name.startswith(p.stem + ".") for p in na_karte):
            t.unlink()
    pouzite = {p.stem + ".jpg" for p in na_karte}
    for stary in plakaty_dir.glob("*.jpg"):   # plakáty smazaných filmů
        if stary.name not in pouzite:
            stary.unlink()

    n = len(polozky)
    slovo = "film" if n == 1 else "filmy" if 2 <= n <= 4 else "filmů"
    info(f"\nHotovo: v katalogu {'je' if n == 1 else 'jsou' if 2 <= n <= 4 else 'je'} {n} {slovo} → {filmy_dir / 'filmy.tsv'}")
    if preskocene:
        info("Nenahráno: " + ", ".join(preskocene))
        if fat32:
            info("Velké filmy: přeformátuj kartu na exFAT, nebo je pusť v NXMP po síti z počítače.")
    info("Teď kartu bezpečně odpoj (Vysunout), v Hekate ukonči USB a spusť Kino přes Homebrew Menu z hry (podržet R).")


if __name__ == "__main__":
    main()
