# Third-party components and distribution review

MediaRelay's original source is licensed under GPL-2.0-only. This is **not**
a claim that all bundled libraries use that license. The following components
keep their upstream copyright notices and license terms:

| Component | Role | Upstream license / terms |
| --- | --- | --- |
| [gallery-dl](https://github.com/mikf/gallery-dl) | Media extraction | GPL-2.0-only |
| [yt-dlp](https://github.com/yt-dlp/yt-dlp) | Video extraction | Unlicense |
| [yt-dlp-ejs](https://github.com/yt-dlp/ejs) | YouTube JS helpers | Unlicense |
| [QuickJS](https://bellard.org/quickjs/) | Embedded ARM64 JS runtime | MIT (copy in `third_party/licenses/QuickJS-LICENSE.txt`) |
| [Chaquopy](https://github.com/chaquo/chaquopy) | Python on Android | MIT |
| [AndroidX Core](https://developer.android.com/jetpack/androidx) | FileProvider | Apache-2.0 |
| [Kotlin](https://github.com/JetBrains/kotlin) | Android app source/runtime | Apache-2.0 |
| [Google ML Kit Translate](https://developers.google.com/ml-kit/language/translation) | On-device translation and models | Google API / ML Kit terms; attribution required |

**Distribution blocker:** gallery-dl is GPL-2.0-only, while AndroidX and
some Android dependencies use Apache-2.0. The Apache Software Foundation and
GNU project state that Apache-2.0 is **not compatible with GPL version 2**
for a combined derivative work. Whether this particular integration creates
such a combined work and how ML Kit's terms apply to distribution must be
resolved before publishing a redistributed APK. Merely copying the GPL text
into this project does not remove the conflict.

Sources:
- https://github.com/mikf/gallery-dl/blob/master/LICENSE
- https://www.apache.org/foundation/license-faq.html
- https://www.gnu.org/licenses/license-compatibility.html
- https://developers.google.com/ml-kit/language/translation/translation-terms
- https://chaquo.com/chaquopy/license/

No public signed APK should be distributed until rights and notices are
reviewed. A source-only repository can remain available for inspection,
personal builds and contributions under its own terms.
