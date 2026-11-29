<p align="center"><img src="docs/banner.svg" alt="Kino" width="100%"></p>

Browse **your own movie files** on a Nintendo Switch the way you'd browse a streaming service:
a big preview with the poster and plot, a row of posters, title, year, runtime and genre. Press A and it plays.
A small PC tool copies the movies to the SD card and finds the poster, title and description on Wikipedia for you.

<p align="center"><img src="docs/kino-2.png" alt="Kino on the Switch: movie preview and a row of posters" width="760"></p>

> **Your own files only.** Kino doesn't download or stream anything. It shows movies that are already on
> your SD card and hands them to a local player. The posters in these screenshots are made-up movies
> from [`ukazka/`](ukazka/). The UI is in Czech.

## How it works

<p align="center"><img src="docs/how-it-works.svg" alt="Movies in a folder, kino_sd.py copies them, pick a movie in Kino, SwitchWave plays it" width="100%"></p>

1. **On the PC**, `pc/kino_sd.py` copies the movies to `sd:/filmy/` and writes a catalog (`filmy.tsv`).
   For every movie it looks up Wikipedia and Wikidata: the local-language title and plot (Czech if available, English otherwise),
   the genre and the poster from the infobox. The runtime comes from `ffprobe`. When there's no poster, it uses a frame from the movie.
2. **Too big for FAT32?** Files over 4 GB are re-encoded to about 3.5 GB first (HEVC 8-bit + stereo AAC,
   `hevc_nvenc` on NVIDIA GPUs, `libx265` otherwise). The original is left alone.
3. **Subtitles** lying next to a movie (`Movie (2001).en.srt`) are copied as `Movie_2001.en.srt` in UTF-8, and the player loads them automatically.
4. **On the Switch**, Kino shows the catalog. Pressing A starts [SwitchWave](https://github.com/averne/SwitchWave)
   (hardware decoding of H.264/HEVC, 10-bit included) with the movie. With the patched SwitchWave from this repo,
   the seek bar looks like a streaming service, the movie's title is shown on top, and pressing **+** returns you to Kino.

<p align="center"><img src="docs/kino-3.png" alt="Movie details" width="49%"> <img src="docs/kino-1.png" alt="Main screen" width="49%"></p>

## Install

You need a Switch running Atmosphère.

1. Download `kino.nro` and `SwitchWave-1.1.2-kino.zip` from [Releases](../../releases).
2. Copy `kino.nro` to `sd:/switch/kino/kino.nro`.
3. Unzip `SwitchWave-1.1.2-kino.zip` to the root of the SD card (you get `sd:/switch/SwitchWave/`).
   The official SwitchWave works too, just without the new seek bar and without returning to Kino.
4. Put movies on the card with `pc/kino_sd.py` (see below).
5. Start a game while **holding R** → Homebrew Menu → **Kino**.

Start it through a game, not through the Album. From the Album, homebrew gets very little memory and SwitchWave only shows a
black screen. Kino notices this and falls back to [NXMP](https://github.com/proconsule/nxmp) (if it's on the card), which plays
the movie but has no on-screen controls.

## Usage

**PC tool** (Linux; needs Python 3, `ffmpeg`/`ffprobe`):

```
python3 pc/kino_sd.py "/run/media/$USER/SWITCH SD"                       # movies from ~/Desktop/filmy
python3 pc/kino_sd.py "/run/media/$USER/SWITCH SD" --zdroj ~/Videos/movies
python3 pc/kino_sd.py "/run/media/$USER/SWITCH SD" --bez-aplikaci        # movies and catalog only
```

File names like `Title (2001).mkv` or `Title.2001.1080p.BluRay.mkv` are split into title and year for the Wikipedia search.
A movie you delete from `sd:/filmy/` disappears from the catalog, with its poster and subtitles, on the next run.
To also install the apps, put the official `nxmp-0.9.3.zip` into `nxmp/` and `SwitchWave-1.1.2-e9a7737.zip` into `switchwave/`.

**Checking subtitles.** Do they belong to this release of the movie?

```
python3 pc/kontrola_titulku.py "Movie.mkv" "Movie.en.srt"                     # SEDÍ (in sync) / POSUNUTÉ (shifted) / JINÁ RYCHLOST (other fps)
python3 pc/kontrola_titulku.py "Movie.mkv" "Movie.en.srt" --opravit fixed.srt # write a corrected copy
```

It finds where people speak in the audio (speech band 300–3400 Hz, 50 ms steps) and correlates that with the subtitle
timings for every shift within ±120 s and for the usual frame rate mismatches (25 ↔ 23.976 fps etc.).

**Backing up the SD card**, keeping the FAT attributes (the archive bit on `.nca` folders, without which installed games break after a restore):

```
python3 pc/sd_zaloha.py zaloha "/run/media/$USER/SWITCH SD" ~/sd_backup
python3 pc/sd_zaloha.py obnova ~/sd_backup "/run/media/$USER/SWITCH SD"
```

### Controls

| Kino | |
|---|---|
| ← → (hold to scroll fast) | choose a movie |
| A | play |
| X | details |
| B | back |
| + / − | back to the Homebrew Menu |

| Player (patched SwitchWave) | |
|---|---|
| A / X | pause / play |
| L / R | −5 s / +5 s |
| ZL / ZR | −1 min / +1 min |
| left stick | scrub |
| right stick | volume / brightness |
| Y | audio, subtitles, video menu |
| B | hide the bar |
| + | stop → back to Kino |

### SD card layout

```
sd:/filmy/filmy.tsv                 catalog: title, year, file, poster, minutes, genre, plot (tab-separated)
sd:/filmy/Movie_2001.mkv            movies (no spaces in names)
sd:/filmy/Movie_2001.en.srt         subtitles (optional)
sd:/filmy/plakaty/Movie_2001.jpg    posters, 300×450
sd:/switch/kino/kino.nro
sd:/switch/SwitchWave/SwitchWave.nro
```

## Building

**Kino** needs devkitPro with `switch-dev`, `switch-sdl2`, `switch-sdl2_image` and `switch-sdl2_ttf`:

```
make                         # → kino.nro
```

**Preview on the PC.** Same code, in a window on Linux (SDL2, SDL2_image, SDL2_ttf):

```
scripts/nahled.sh ukazka     # ← → Enter X Esc
```

**Patched SwitchWave.** No Docker and no GIMP needed:

```
DEVKITPRO=/opt/devkitpro scripts/sestav-switchwave.sh    # → switchwave-src/build/SwitchWave.nro
```

The script clones SwitchWave v1.1.2 with its submodules (FFmpeg with nvtegra, mpv with deko3d, libuam), applies
[`patches/switchwave-kino.patch`](patches/switchwave-kino.patch), builds the dependencies (libusbhsfs, libsmb2, libnfs)
and then everything else. About 5 minutes on a 12-core PC. The patch:

- `ui_player.cpp`: the new seek bar (gradients, title, red progress bar with a knob, `1:02:33 / 2:19:05`, button hints),
  a big pause icon, the bar stays visible while paused, A/X pause even when the bar is shown
- `main.cpp`: `argv[2]` is the movie title (URL-encoded) → `force-media-title`. When Kino started the movie, `sd:/switch/kino/kino.nro` is opened again afterwards
- `Makefile` + `misc/bc4-convert.py`: SVG icons are converted to BC4 with ImageMagick + Python instead of GIMP; version `1.1.2-kino`

## Notes

- Kino closes its fonts before unmounting romfs. Otherwise `exit()` closes the leftover `FILE`s, seeks on a
  device that is already gone, and the app crashes with error 2168-0002.
- Atmosphère's homebrew loader always loads `sdmc:/hbmenu.nro`, so Kino doesn't replace the Homebrew Menu.
  Going back to Kino after a movie is done by the patched player.

## License

Kino and the tools in `pc/` and `scripts/`: [MIT](LICENSE).
The SwitchWave patch and the patched build in Releases are derived from [SwitchWave](https://github.com/averne/SwitchWave) © averne
and are under [GPL-3.0](patches/LICENSE-GPL-3.0). The full source of that build is in Releases as well (`SwitchWave-1.1.2-kino-src.tar.xz`).
The font is [Noto Sans](https://fonts.google.com/noto) (SIL Open Font License).
