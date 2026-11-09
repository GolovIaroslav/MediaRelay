#!/usr/bin/env bash
# Rebuild the bundled ARM64 QuickJS runtime using an existing Android NDK.
set -euo pipefail

root="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
ndk="${ANDROID_NDK_HOME:-}"
if [[ -z "$ndk" ]]; then
    sdk="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-}}"
    if [[ -n "$sdk" && -d "$sdk/ndk" ]]; then
        ndk="$(find "$sdk/ndk" -mindepth 1 -maxdepth 1 -type d | sort -V | tail -n 1)"
    fi
fi
if [[ -z "$ndk" || ! -d "$ndk" ]]; then
    printf 'Set ANDROID_NDK_HOME or install the Android NDK under ANDROID_HOME/ndk.\n' >&2
    exit 2
fi
bin="$ndk/toolchains/llvm/prebuilt/linux-x86_64/bin"
cc="$bin/aarch64-linux-android24-clang"
strip="$bin/llvm-strip"
version="2026-06-04"
sha="b376e839b322978313d929fd20663b11ba58b75df5a46c126dd19ea2fa70ad2a"

for dep in "$cc" "$strip"; do
    if [[ ! -x "$dep" ]]; then
        printf 'Missing existing NDK tool: %s\n' "$dep" >&2
        exit 2
    fi
done

mkdir -p "$root/scratch"
work="$(mktemp -d "$root/scratch/quickjs-build.XXXXXX")"
trap 'rm -rf -- "$work"' EXIT
archive="$work/quickjs-$version.tar.xz"
curl --fail --location --silent --show-error --connect-timeout 12 \
    --max-time 60 --max-filesize 2500000 \
    "https://bellard.org/quickjs/quickjs-$version.tar.xz" -o "$archive"
printf '%s  %s\n' "$sha" "$archive" | sha256sum -c - >/dev/null

mkdir "$work/android"
tar -xJf "$archive" -C "$work"
host="$work/quickjs-$version"
make -C "$host" -j2 qjsc repl.c >/dev/null

tar -xJf "$archive" -C "$work/android"
cross="$work/android/quickjs-$version"
cp "$host/repl.c" "$cross/repl.c"
make -C "$cross" -j2 qjs CC="$cc" QJSC="$host/qjsc" \
    LIBS="-lm -ldl" LDFLAGS="-Wl,-z,max-page-size=16384" >/dev/null

cp "$cross/qjs" "$work/libqjs.so"
"$strip" --strip-unneeded "$work/libqjs.so"
readelf -h "$work/libqjs.so" | grep -q 'Machine:.*AArch64'
readelf -h "$work/libqjs.so" | grep -q 'Type:.*DYN'
readelf -l "$work/libqjs.so" | grep -q '/system/bin/linker64'

dest="$root/app/src/main/jniLibs/arm64-v8a/libqjs.so"
install -D -m 0644 "$work/libqjs.so" "$dest"
printf 'QuickJS %s Android arm64-v8a, bytes: ' "$version"
wc -c < "$dest"
sha256sum "$dest"
