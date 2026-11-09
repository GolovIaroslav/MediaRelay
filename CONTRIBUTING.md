# Contributing

MediaRelay is a small Android/Kotlin application with embedded Python
downloaders. Contributions should preserve private on-device authentication,
bounded downloads and the no-server design.

## Development setup

- JDK 17, Android SDK API 36, Build Tools 35.0.0, Python 3.12.
- A compatible Android ARM64 device, or a suitable emulator with limitations.
- Build: `./build.sh :app:assembleDebug` (requires Android SDK and dependencies).
- Tests: `python3.12 -m unittest discover -s tests -q`.
- Android instrumentation: `./build.sh :app:assembleDebugAndroidTest`.
- Offline builds: `./build.sh --offline :app:assembleDebug` after resolving
  dependencies once online.

Provide reproducible tests and document affected Android versions. Do not
submit personal tokens, session cookies, real post text, device logs containing
private data, local build caches or media files. Tests invoking Telegram must
mock HTTPS, except for explicit owner-triggered manual acceptance.

Code contributions should explain their security boundary and avoid adding
hosted infrastructure or paid API keys. MediaRelay deliberately supports only
a small set of platforms.

## Licensing

Original MediaRelay source is offered under `GPL-2.0-only` (see `LICENSE`).
Third-party components retain their own licenses. Review
`THIRD_PARTY_NOTICES.md` and `docs/RELEASE_READINESS.md` before distributing
a combined APK; there are unresolved licensing questions.
