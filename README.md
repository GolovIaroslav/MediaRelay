# MediaRelay

MediaRelay is an experimental, **local-first Android Share-to-Telegram app**.
From Instagram, X or YouTube/Shorts, choose **Share → MediaRelay** to download
available media and forward it to a private Telegram conversation with
**your own Telegram bot**. It needs no backend operated by MediaRelay or
paid API key; the fallback for public X metadata uses an external service.

**Release status:** source preview / personal-use beta. It has been exercised
on one Android phone, but not validated across devices or all post types.
There is **no publicly signed release APK**. Consult
[release readiness](docs/RELEASE_READINESS.md) before redistributing a built APK:
licensing of the combined dependencies is still under review.

## Features

- Media-only Telegram messages followed by separate, link-free post text.
- X photos, videos, albums and source-marked GIF animations.
- Resilient public X metadata lookup: X syndication first, FxTwitter fallback
  if X does not provide a usable response (public post IDs only).
- Instagram posts/Reels through an optional first-party in-app WebView login.
- Instagram carousels with up to 20 media items. WebP photos are converted to
  JPEG inside the app's private cache and albums larger than 10 are sent in
  ordered Telegram groups of 2–10 items.
- YouTube videos and Shorts with an embedded ARM64 QuickJS runtime.
- Pairing to your bot using a one-time code in a private Telegram chat.
- Optional **/t** or **/translate** to translate the last fully delivered
  original post text into Russian, on the phone via Google ML Kit.
- Telegram command menu registration, explicitly triggered from the app.
- No periodic background monitoring: Telegram commands are checked briefly
  for up to 60 seconds following a successful user Share, or when you press
  the manual check button in MediaRelay.
- Private app cache, Android Keystore protection for the bot token, no ads or
  analytics. See [Privacy](PRIVACY.md) and [Security](SECURITY.md).

## Using MediaRelay

1. Create **your own** bot with Telegram's official `@BotFather`.
2. Install a build of MediaRelay and open it.
3. Paste the bot's token **only into the app on your phone**, not into GitHub,
   a terminal or an issue. Complete the one-time `/start <code>` pairing in
   your private chat, then enable auto-send.
4. To share a post, use the source app's **Share → MediaRelay** option.
   The app will send media and text separately to the paired private chat.
5. For Instagram login-restricted posts, open the **Instagram login** screen
   inside MediaRelay; sign in only on Instagram's HTTPS page.
6. To use translation, enable `/translate` in MediaRelay, then send `/t` or
   `/translate` to your bot within one minute of sharing a post. For later
   commands, open MediaRelay and use its one-time check button.
7. To display the slash commands as suggestions, tap **Add /t and /translate
   to Telegram menu** in MediaRelay. The app sets both command names via
   the Telegram Bot API and verifies that Telegram retained them.

**Important:** Merely registering commands does not keep an Android app alive
forever. Without a hosted webhook there are no immediate unattended replies
outside that short post-Share listening window.

## Build from source

Supported local build target: **Android ARM64** (`arm64-v8a`), Android API 24+.
A different architecture is not supported by the bundled QuickJS build.

Prerequisites:

- JDK **17** (set `JAVA_HOME`).
- Android SDK Platform **36** and Build Tools **35.0.0** (set `ANDROID_HOME`
  or configure an ignored `local.properties`).
- **Python 3.12** available as `python3.12` on the build PATH.
- Network access for first-time Maven and Chaquopy/PyPI dependencies. After
  dependencies are cached, an offline Gradle build may work.

```bash
./build.sh :app:assembleDebug
python3.12 -m unittest discover -s tests -q
```

The development APK is at `app/build/outputs/apk/debug/app-debug.apk`.
Install on a device you control with `adb install -r` (never uninstall
just to update; uninstalling removes private app settings). Debug APKs are
**not release artifacts** and should not be distributed to strangers.

The bundled native QuickJS binary is reproducible using
`scripts/build-android-quickjs.sh` with `ANDROID_NDK_HOME` set. See
[Contributing](CONTRIBUTING.md) for development guidelines.

## Limitations

- Site behavior, authorization, regional restrictions and download formats
  change. Not every private/expired/DRM-protected post can be downloaded.
- The FxTwitter fallback is a third-party metadata service: it receives a
  public X post ID and can see the requester's IP. No login cookies or bot
  credentials are shared with it. See [Privacy](PRIVACY.md).
- Telegram Bot API file limits still apply; large video may require manual
  Android sharing rather than an automatic bot upload.
- Music attached to Instagram photo carousels is not added to Telegram albums.
  An original video variant, when available, is sent as video; synthesizing a
  video from a static photo and a separate licensed music track is unsupported.
- On-device translation is machine-generated and may be imperfect. Initial
  models may require a Wi-Fi download. Google attribution is retained.
- Only one paired Telegram private chat is supported per installation.
- Do not use it to violate applicable law, copyrights or platform terms.

## Licensing and publication

Original MediaRelay source is licensed under [MIT](LICENSE).
The current APK does not bundle the GPL-2.0-only gallery-dl package.
Bundled components retain their own licenses, and the Google ML Kit SDK
has separate service and distribution terms. No publicly signed release
APK is offered yet. See [Third-party notices](THIRD_PARTY_NOTICES.md)
and [Release readiness](docs/RELEASE_READINESS.md).

No personal bot account, Telegram credentials or Instagram session is part of
this repository. Every installation must be configured by its own user.
