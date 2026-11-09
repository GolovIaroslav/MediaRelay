# Privacy and data flow

MediaRelay runs on your Android device. There is no MediaRelay account,
analytics SDK, MediaRelay-operated server, ad network or central relay.

## What stays on the phone

- Your own Telegram bot token and verified private chat ID are encrypted in
  app-private preferences with a key from the Android Keystore (AES-GCM).
- Instagram is logged into only through an embedded, first-party HTTPS WebView.
  Its session cookies stay inside app-private WebView storage. For authenticated
  Instagram requests, cookies are used in memory and are **not** forwarded to
  third-party media/CDN domains.
- The last successfully sent original post text is encrypted on the device.
  Temporary media downloads use app-private storage and are normally deleted
  after successful delivery.
- You can disconnect the bot or clear the Instagram session in MediaRelay.
  Uninstalling the app also removes its private local data.

## Network requests

- Media is obtained from Instagram, X or YouTube and their supported media
  hosts. Third-party extractors may make related network requests.
- For public X posts, MediaRelay first requests metadata from X's syndication
  service. If that fails, it sends **only the public post ID** to the
  independent FxTwitter metadata service (`api.fxtwitter.com`). FxTwitter can
  therefore see which public post is requested and the requester's IP address.
  No Telegram token, Instagram session cookie or message content is sent
  there. Media files are still fetched directly from validated X CDN hosts.
  This external fallback has its own availability and privacy policies.
- Files and post text are transmitted to **your own paired Telegram bot chat**.
  Telegram stores those messages in its cloud, not in an end-to-end encrypted
  Secret Chat. See https://telegram.org/privacy .
- The optional /t and /translate feature uses Google ML Kit. Language models
  may be downloaded over Wi-Fi; inference runs on-device. Translation may be
  inaccurate. See https://developers.google.com/ml-kit/language/translation .
- A Telegram command listener runs for no more than 60 seconds following a
  successful user-triggered Share. There is no periodic background polling,
  webhook or constantly running hosted service.
- Registering the native Telegram command menu explicitly invokes the Telegram
  Bot API to set command *names* and to verify them. It does not send messages.

## Safety boundaries

MediaRelay has no access to your unrelated Telegram conversations or general
Instagram app cookies. Do not put real BotFather tokens, passwords, exported
cookies or screenshots of private messages in Git issues, logs or repositories.

No guarantee is made that a third-party service will remain accessible or that
material is lawful to download or redistribute. You are responsible for
respecting third-party platform terms and the rights of content owners.
