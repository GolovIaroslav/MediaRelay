#!/usr/bin/env bash
# Portable Android build entry point. No references to another local project.
set -euo pipefail

ROOT="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

if [[ -z "${ANDROID_HOME:-}" && -n "${ANDROID_SDK_ROOT:-}" ]]; then
    export ANDROID_HOME="$ANDROID_SDK_ROOT"
fi
if [[ -z "${ANDROID_HOME:-}" && ! -f local.properties ]]; then
    printf 'Set ANDROID_HOME to your Android SDK, or create an ignored local.properties with sdk.dir.\n' >&2
    exit 2
fi
if ! command -v python3.12 >/dev/null 2>&1; then
    printf 'Python 3.12 is required on the build PATH (Chaquopy).\n' >&2
    exit 2
fi
if ! command -v java >/dev/null 2>&1; then
    printf 'JDK 17 is required on the build PATH.\n' >&2
    exit 2
fi
exec ./gradlew --no-daemon --max-workers=2 --console=plain "$@"
