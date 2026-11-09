# Third-party licenses and distribution

Original MediaRelay source is licensed under [MIT](LICENSE).
Third-party code and services retain their own terms.

| Component | Use | Upstream license / terms |
| --- | --- | --- |
| [yt-dlp](https://github.com/yt-dlp/yt-dlp) | YouTube and supported video fallback | Unlicense |
| [yt-dlp-ejs](https://github.com/yt-dlp/ejs) | YouTube JavaScript helpers | Unlicense |
| [Requests](https://github.com/psf/requests) | Media and metadata HTTPS requests | Apache-2.0 |
| [Chaquopy](https://github.com/chaquo/chaquopy) | Android Python runtime | MIT |
| [CPython](https://docs.python.org/3/license.html) | Embedded Python interpreter | Python Software Foundation License |
| [QuickJS](https://bellard.org/quickjs/) | Bundled ARM64 JavaScript runtime | MIT; see `third_party/licenses/QuickJS-LICENSE.txt` |
| [AndroidX Core](https://developer.android.com/jetpack/androidx) | FileProvider and Android support | Apache-2.0 |
| [Kotlin](https://github.com/JetBrains/kotlin) | Application/runtime | Apache-2.0 |
| [Google ML Kit Translate](https://developers.google.com/ml-kit/language/translation) | On-device language detection and translation | Google's SDK and API terms; attribution retained |

## Previous GPL dependency

Earlier private builds used `gallery-dl`, licensed GPL-2.0-only.
The current Android build **does not package it**. X public post media is
downloaded through a narrowly scoped public embed extractor; authenticated
Instagram posts use the app's own REST downloader. Both have bounded file
sizes, validated media hosts and offline tests.

No GPL-2.0-only code was copied into the replacements. Public X embed
endpoints are undocumented and can stop working, so real-device validation
must be repeated before each release.

## FxTwitter public metadata service

On failure of X's first-party syndication metadata, MediaRelay can query
[FxTwitter](https://github.com/FxEmbed/FxEmbed/wiki/Status-Fetch-API) for a
**public post ID only**. FxTwitter is an external service, not bundled code
or a server run by MediaRelay. Images and videos still download from
validated `pbs.twimg.com` and `video.twimg.com` hosts. Its uptime,
rate limits and privacy practices are controlled by its operator; this
fallback may cease working. See [Privacy](PRIVACY.md).

## Binary distribution requirements

Choosing MIT for original source does not change third-party licenses.
Before a public binary release, verify dependency licenses and notices in
the **final signed APK**, Google ML Kit usage and attribution terms,
Android device coverage, and distribution rights for downloaded content.

Sources:
- https://www.apache.org/foundation/license-faq.html
- https://www.gnu.org/licenses/license-compatibility.html
- https://chaquo.com/chaquopy/chaquopy-is-now-open-source/
- https://developers.google.com/ml-kit/language/translation/translation-terms

This is a dependency inventory, not a legal opinion about every distribution
scenario. No publicly signed APK is currently released.
