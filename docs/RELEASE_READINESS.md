# MediaRelay: release readiness

Date: 2026-11-09. This checklist applies to preparing a first clean public
source repository, **not** to an actual GitHub publication.

## Verified so far

- [x] Source and Git history were scanned for common Telegram tokens,
  Instagram session cookies, API keys and private keys without printing
  secret contents. No live credentials were detected in the scanned objects.
- [x] A representative debug APK was scanned; no credential patterns or
  private application storage files were found.
- [x] Bot tokens and original post text are encrypted in app-private data.
  Instagram cookies remain in app-private WebView storage.
- [x] Critical source APIs have deterministic host tests, and isolated
  Android tests have been run on one ARM64 phone.
- [x] /t and /translate are treated identically by the same private-chat
  authorization check. Menu registration uses Telegram set/get API calls.
- [x] Portable Gradle build entry point is available (`./build.sh`).
- [x] Repository source is explicitly licensed, and dependencies are listed.
- [x] A source-export procedure can omit local Git history and private notes.

## Before publishing a SOURCE repository

- [ ] Re-run the secret scanner on the **final exported snapshot**, not
  only on the private development tree.
- [ ] Ensure the public export has no private author email in Git metadata.
- [ ] Validate the public export independently builds/tests on a clean
  Linux environment, not merely with personal ReaderAI caches.
- [ ] Check whether social test URLs and personal device details are removed.
- [ ] Configure GitHub issues/security advisories and the public project
  description if a GitHub repository is created.
- [ ] Decide whether the source license is acceptable for intended users.

## Before distributing a BINARY APK (BLOCKERS)

- [ ] Resolve potential GPL-2.0-only / Apache-2.0 integration incompatibility
  and verify Google ML Kit and other license obligations (see notices).
- [ ] Use a release signing key created by the maintainer and stored outside
  Git. Never commit passwords or the keystore.
- [ ] Run independent build, install, upgrade, error-path tests across real
  devices and Android versions, including large media, bad credentials and
  no connectivity. One Android phone is not a release matrix.
- [ ] Publish a supported-device list (currently ARM64 only).
- [ ] Validate trademark, copyright and acceptable-use notices.
- [ ] Verify the final signed APK is clean of developer paths and credentials.

## What is deliberately NOT being done

No GitHub repository is created or made public by the exporter. No bot
tokens, Instagram sessions, user messages, personal device data or signing
keys are exported. No automated tests send messages to a real Telegram bot.

**Current decision:** source preparation is possible; a combined public
release APK is **blocked pending third-party license compatibility review**.
