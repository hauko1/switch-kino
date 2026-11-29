#!/bin/bash
# Sestaví upravený přehrávač SwitchWave pro Kino (bez Dockeru, bez GIMPu).
#
# Postup odpovídá oficiálnímu Dockerfile + build-docker.sh SwitchWave, jen přímo v systému:
#   1. stáhne SwitchWave v1.1.2 (averne/SwitchWave) se submoduly (FFmpeg nvtegra, mpv deko3d, libuam…)
#   2. použije patches/switchwave-kino.patch (nová lišta, název filmu z Kina, návrat do Kina)
#   3. přeloží závislosti (libusbhsfs, libsmb2, libnfs) do $DEVKITPRO/portlibs/switch
#   4. přeloží FFmpeg, libuam, mpv a SwitchWave
#
# Potřeba: devkitPro (switch-dev, switch-portlibs) v $DEVKITPRO, python3, git, wget,
#          autoconf/automake/libtool, bison, flex, ninja, ImageMagick (magick).
# Výsledek: switchwave-src/build/SwitchWave.nro
set -eo pipefail

ZDE="$(cd "$(dirname "$0")/.." && pwd)"
export DEVKITPRO=${DEVKITPRO:-/opt/devkitpro}
export PORTLIBS_PREFIX=$DEVKITPRO/portlibs/switch
TOP=${SWITCHWAVE_SRC:-$ZDE/switchwave-src}
DEPS=${SWITCHWAVE_DEPS:-$ZDE/switchwave-deps}
mkdir -p "$DEPS"
krok() { echo; echo "===== $(date +%T) $*"; }

if [ ! -d "$TOP/.git" ]; then
  krok "SwitchWave v1.1.2"
  git clone -q https://github.com/averne/SwitchWave "$TOP"
  git -C "$TOP" checkout -q v1.1.2
  git -C "$TOP" submodule update --init --depth 1
  git -C "$TOP" apply "$ZDE/patches/switchwave-kino.patch"
fi
# meson cross-file má v originále napevno /opt/devkitpro
sed -i "s|/opt/devkitpro|$DEVKITPRO|g" "$TOP/misc/crossfile.txt"

# python nástroje ve vlastním venv (setuptools kvůli distutils v libuam na Pythonu 3.12+)
if [ ! -x "$DEPS/venv/bin/meson" ]; then
  krok "venv: meson + mako + setuptools"
  python3 -m venv "$DEPS/venv"
  "$DEPS/venv/bin/pip" install -q meson mako setuptools
fi
export PATH=$DEPS/venv/bin:$PATH

if [ ! -f "$PORTLIBS_PREFIX/lib/libusbhsfs.a" ]; then
  krok "libusbhsfs"
  rm -rf "$DEPS/libusbhsfs"
  git clone -q --depth 1 -b dev https://github.com/DarkMatterCore/libusbhsfs.git "$DEPS/libusbhsfs"
  ( cd "$DEPS/libusbhsfs" && source "$DEVKITPRO/switchvars.sh" && make BUILD_TYPE=gpl install )
fi

if [ ! -f "$PORTLIBS_PREFIX/lib/libsmb2.a" ]; then
  krok "libsmb2"
  rm -rf "$DEPS/libsmb2"
  git clone -q --depth 1 https://github.com/sahlberg/libsmb2.git "$DEPS/libsmb2"
  ( cd "$DEPS/libsmb2" && make -f Makefile.platform switch_install )
fi

if [ ! -f "$PORTLIBS_PREFIX/lib/libnfs.a" ]; then
  krok "libnfs 5.0.2"
  rm -rf "$DEPS/libnfs-libnfs-5.0.2"
  wget -qO- https://github.com/sahlberg/libnfs/archive/refs/tags/libnfs-5.0.2.tar.gz | tar xz -C "$DEPS"
  ( cd "$DEPS/libnfs-libnfs-5.0.2" && patch -Np1 -i "$TOP/misc/libnfs/switch.patch" \
    && source "$DEVKITPRO/switchvars.sh" && ./bootstrap \
    && ./configure --prefix="$PORTLIBS_PREFIX" --host=aarch64-none-elf \
       --disable-shared --enable-static --disable-werror --disable-utils --disable-examples \
    && make && make install )
fi

cd "$TOP"
J=$(nproc)
[ -f build/install/lib/libavcodec.a ] || { krok "FFmpeg (nvtegra)"; make configure-ffmpeg; make build-ffmpeg -j"$J"; }
[ -f build/install/lib/libuam.a ]     || { krok "libuam"; make configure-uam; make build-uam; }
[ -f build/install/lib/libmpv.a ]     || { krok "mpv (deko3d)"; make configure-mpv; make build-mpv; }
krok "SwitchWave"
make -j"$J"
ls -la build/SwitchWave.nro
