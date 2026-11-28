# MediaRelay

MediaRelay is an Android app that sends posts from Instagram, X and YouTube
to your own Telegram bot. You tap **Share → MediaRelay** in the source app,
MediaRelay downloads the photos or video on the phone and posts them to a
private chat with your bot, followed by the post text.

There is no MediaRelay server and no account. The app talks to the source
sites and to the Telegram Bot API directly from your phone.

Status: early beta. I have tested it on one ARM64 phone only. There is no
signed release APK yet, so you need to build it yourself.

## What it handles

- X: photos, videos, albums, GIFs and long note posts.
- Instagram: posts, Reels and carousels of up to 20 items. Login-only posts
  work after you sign in to Instagram inside the app. Albums over 10 items go
  out as several Telegram albums in order.
- YouTube videos and Shorts.
- Optional translation of the post text to Russian on the device with
  Google ML Kit. The `/t` and `/translate` bot commands retry a translation.
- Single Instagram photos with music become a short video with the original
  audio when Instagram provides it.

## Install

You need an ARM64 Android phone with Android 7.0 (API 24) or newer.

1. Build the APK (see below).
2. Install it: `adb install -r app/build/outputs/apk/debug/app-debug.apk`.
3. Create a bot with [@BotFather](https://t.me/BotFather) and copy its token.

## Usage

1. Open MediaRelay and paste the bot token. The app stores it encrypted with
   the Android Keystore.
2. Send the `/start <code>` message the app shows to your bot from your own
   Telegram account. This pairs the app with your private chat.
3. Turn on auto-send.
4. In Instagram, X or YouTube, tap **Share** and pick **MediaRelay**.
   The media and then the text arrive in the bot chat.

Optional settings in the app:

- **Instagram login** opens Instagram's own sign-in page in a WebView. You
  only need it for posts that Instagram hides from logged-out users.
- **Autotranslate to Russian** sends the translated text instead of the
  original. The first run downloads the language model over Wi-Fi.
- **Add /t and /translate to Telegram menu** registers the bot commands.

MediaRelay has no background service. It reads bot commands for 60 seconds
after each share, or when you press the check button in the app.

## Build from source

Requirements:

- JDK 17 (`JAVA_HOME` set)
- Android SDK Platform 36 and Build Tools 35.0.0 (`ANDROID_HOME` set, or a
  `local.properties` file)
- Python 3.12 available as `python3.12`
- Internet access on the first build for Gradle, Maven and PyPI packages

```bash
./build.sh :app:assembleDebug
python3.12 -m unittest discover -s tests -q
```

The APK ends up in `app/build/outputs/apk/debug/app-debug.apk`. Update an
installed copy with `adb install -r`; uninstalling deletes the saved bot
pairing and Instagram login.

The app ships a prebuilt QuickJS binary for YouTube. You can rebuild it with
`scripts/build-android-quickjs.sh` and `ANDROID_NDK_HOME` set.

## Limitations

- Only ARM64 (`arm64-v8a`) builds are supported.
- Sites change their formats and rules. Private, expired or DRM-protected
  posts may fail.
- If X does not return post data, MediaRelay asks the public FxTwitter API
  for it. FxTwitter sees the post ID and your IP address, nothing else.
- Telegram Bot API file size limits apply to large videos.
- Instagram carousel music is not added to albums.
- One installation pairs with one private chat.

See [PRIVACY.md](PRIVACY.md) for the full list of network requests and
[SECURITY.md](SECURITY.md) for how to report a problem.

## License

MediaRelay is released under the [MIT License](LICENSE). Bundled libraries
keep their own licenses; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
Download only content you have the right to save.
