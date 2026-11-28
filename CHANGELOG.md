# Changelog

## 0.1.0-dev (unreleased)

- Single Instagram music photos may be combined with their verified
  original audio excerpt using Android MediaCodec/MediaMuxer, without a server.
  Unsupported/missing/muted audio degrades to a photo with an explicit status.
- X long-form note tweets no longer stop at the first-party embed teaser:
  the full public post text is recovered through the existing FxTwitter fallback.
- Authenticated Instagram Reels try the original playable video with audio
  before the REST image fallback; audio is not fabricated when unavailable.
- Android Sharesheet intake for Instagram, X and YouTube/Shorts.
- Android app-private downloads and delivery to a paired Telegram bot.
- Encrypted Android Keystore storage for bot credentials.
- Authenticated Instagram WebView and bounded media extraction fallback.
- Instagram carousels of 11–20 items are split into Telegram albums, and
  static Instagram WebP images are converted to JPEG before photo upload.
- Replaced bundled gallery-dl with a bounded public X syndication extractor
  and authenticated Instagram REST downloads; the Android APK no longer
  contains that GPL-2.0-only library.
- Separate media and link-free post text, ordered albums and animated X GIF
  mapping to Telegram animations.
- Optional on-device Russian translation of the last saved post via Google
  ML Kit, with `/translate` and `/t` commands.
- A one-minute post-Share command listening window; no periodic background jobs.
- Command menu registration from the app with Telegram Bot API read-back.
