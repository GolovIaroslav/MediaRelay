# Security policy

The app handles Telegram bot tokens, Instagram sessions and private post text.
Please report a security issue privately through GitHub's **Report a
vulnerability** button on the Security tab. Do not paste
a real bot token, cookie, chat ID, private screenshot or downloaded media into
a public GitHub issue.

If you suspect your bot token has escaped, revoke/rotate it through
`@BotFather`, then pair the new token on your phone. If an Instagram cookie
may have escaped, revoke active sessions in Instagram and sign in again.

## Current security boundaries

- Bot token and chat ID are encrypted at rest using Android Keystore AES-GCM.
- Bot commands are processed only when received from the paired private chat.
- All network operations are HTTPS. Inputs, download size and filenames are
  validated; private files are excluded from Android backups.
- MediaRelay has no server, account synchronization or automatic telemetry.
- Normal tests must use mock Telegram responses. Do not use a live bot or
  scrape authenticated content during automated testing.
- Installer signing keys and local application state must never enter Git.
