# Changelog

## 0.1.0-dev (unreleased)

- Android Sharesheet intake for Instagram, X and YouTube/Shorts.
- Android app-private downloads and delivery to a paired Telegram bot.
- Encrypted Android Keystore storage for bot credentials.
- Authenticated Instagram WebView and bounded media extraction fallback.
- Replaced bundled gallery-dl with a bounded public X syndication extractor
  and authenticated Instagram REST downloads; the Android APK no longer
  contains that GPL-2.0-only library.
- Separate media and link-free post text, ordered albums and animated X GIF
  mapping to Telegram animations.
- Optional on-device Russian translation of the last saved post via Google
  ML Kit, with `/translate` and `/t` commands.
- A one-minute post-Share command listening window; no periodic background jobs.
- Owner-triggered command menu registration with Telegram Bot API read-back.

No signed public release, Play Store listing or reproducible cross-device
acceptance is claimed.
