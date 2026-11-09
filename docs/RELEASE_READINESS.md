# Release readiness

Updated 2026-11-09. MediaRelay is currently in a private GitHub repository.
Source readiness and public binary readiness are separate decisions.

## Completed and verified

- [x] Private GitHub repository with history-free initial source snapshot.
- [x] Current source is licensed under MIT.
- [x] APK build no longer installs the GPL-2.0-only gallery-dl dependency.
- [x] Built Android APK's Chaquopy Python archives were inspected:
  no gallery-dl package, and Requests/yt-dlp/ejs were present.
- [x] New X public embed extractor passed local mocked security tests and
  live public photo/video downloads on the development Linux host.
- [x] On-device X download, app-private credential storage and Python import
  tests passed after the no-gallery Android APK was installed.
- [x] The Telegram bot commands /t and /translate were verified with
  Telegram Bot API readback; paired bot state was preserved across upgrades.
- [x] README, security and privacy documents and independent build entrypoint.
- [x] Automated source checks and Android build in GitHub Actions.

## Before public source access

- [ ] Run a final credential/history review after all code changes.
- [ ] Audit MIT and third-party notices and ensure no private test URLs leak.
- [ ] Confirm the latest GitHub Actions commit has passing checks.
- [ ] Decide repository visibility and public issue/contact policy.

## Before public APK release

- [ ] Review the final APK license/notice inventory and Google ML Kit SDK
  redistribution and attribution obligations.
- [ ] Independently verify authorized Instagram Reels, photo posts, mixed
  carousels and X GIF behavior on real devices with the new extractors.
- [ ] Validate upgrade, offline, network failure and storage edge cases on
  more than one Android device. Currently ARM64 only.
- [ ] Create a secure release signing key outside Git and verify the signed
  final artifact; debug-signed APKs are not public releases.
- [ ] Publish a privacy policy, limitations, supported devices, changelog
  and dependency source/notice information with the release.
- [ ] Check platform terms and the copyright status of redistributed media.

The former GPL-2.0/Apache-2.0 combined-work conflict was addressed by
removing the GPL runtime dependency, not by relabeling it. This does not
constitute a legal guarantee about every third-party component.

No public GitHub visibility change or binary release is performed by this file.
