package dev.mediarelay

import android.app.Activity
import android.app.Instrumentation
import android.os.Bundle
import android.os.Build
import android.content.Intent
import java.io.File
import java.util.concurrent.TimeUnit
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import org.json.JSONArray
import org.json.JSONObject

// Headless instrumentation. Only explicit probe cases make network requests;
// none send media to the Telegram bot.
class HeadlessBridgeInstrumentation : Instrumentation() {
    private var downloadX = false
    private var probeFxTwitter = false
    private var probeXUrl: String? = null
    private var probePublicInstagram = false
    private var probeUserLinks = false
    private var probeInstagramSession = false
    private var inspectInstagramPost: String? = null
    private var secureStoreTest = false
    private var blockedServiceTest = false
    private var downloadYouTube = false
    private var executeQuickJs = false
    private var probeYtDlpQuickJs = false
    private var probeEjsScripts = false
    private var validateCache = false
    private var photoMusicTest = false
    private var mockTelegram = false
    private var shareIntakeTest = false
    private var sharesheetResolverTest = false
    private var translateOfflineTest = false
    private var autoTranslationTest = false
    private var translateWindowTest = false
    private var translateModelSmokeTest = false
    private var configureOwnerBotMenu = false
    private var manualShareTest = false
    override fun onCreate(arguments: Bundle?) {
        super.onCreate(arguments)
        downloadX = arguments?.getString("case") in setOf("download_x", "probe_x")
        probeFxTwitter = arguments?.getString("case") == "probe_x_fxtwitter"
        if (arguments?.getString("case") in setOf("probe_x", "probe_x_fxtwitter")) {
            probeXUrl = arguments?.getString("x_url")
        }
        probePublicInstagram = arguments?.getString("case") == "probe_instagram_public"
        probeUserLinks = arguments?.getString("case") == "probe_user_links"
        probeInstagramSession = arguments?.getString("case") == "probe_instagram_session"
        if (arguments?.getString("case") == "inspect_instagram_post") {
            inspectInstagramPost = arguments.getString("ig_url")
        }
        secureStoreTest = arguments?.getString("case") == "secure_store"
        blockedServiceTest = arguments?.getString("case") == "service_blocked"
        downloadYouTube = arguments?.getString("case") == "download_youtube"
        executeQuickJs = arguments?.getString("case") == "quickjs_exec"
        probeYtDlpQuickJs = arguments?.getString("case") == "quickjs_ytdlp"
        probeEjsScripts = arguments?.getString("case") == "quickjs_ejs"
        validateCache = arguments?.getString("case") == "cache_validation"
        photoMusicTest = arguments?.getString("case") == "photo_music_encode"
        mockTelegram = arguments?.getString("case") == "mock_telegram"
        shareIntakeTest = arguments?.getString("case") == "share_intake"
        sharesheetResolverTest = arguments?.getString("case") == "sharesheet_resolver"
        translateOfflineTest = arguments?.getString("case") == "translate_offline"
        autoTranslationTest = arguments?.getString("case") == "auto_translation"
        translateWindowTest = arguments?.getString("case") == "translate_window"
        translateModelSmokeTest = arguments?.getString("case") == "translate_model_smoke"
        // This is never part of a regression suite. Only an explicit owner
        // request may trigger command-metadata updates on their real bot.
        configureOwnerBotMenu = arguments?.getString("case") == "configure_bot_menu"
            && arguments.getString("owner_approved") == "true"
        manualShareTest = arguments?.getString("case") == "manual_share"
        start()
    }

    override fun onStart() {
        val result = Bundle()
        try {
            if (!Python.isStarted()) {
                Python.start(AndroidPlatform(targetContext.applicationContext))
            }
            val bridge = Python.getInstance().getModule("mediarelay_bridge")
            val imports = JSONObject(bridge.callAttr("capabilities").toString())
            check(imports.getString("status") == "imports_ok") {
                "Extractor imports failed: ${imports.optString("status")}"
            }
            val recognized = imports.getJSONObject("recognized")
            for (platform in listOf("instagram", "x", "youtube")) {
                check(recognized.getBoolean(platform)) { "No extractor for $platform" }
            }
            val classification = JSONObject(
                bridge.callAttr(
                    "classify_share",
                    "https://www.youtube.com/watch?v=jNQXAC9IVRw"
                ).toString()
            )
            check(classification.getBoolean("supported"))
            check(classification.getString("platform") == "youtube")

            if (configureOwnerBotMenu) {
                val store = SecureBotStore(targetContext.applicationContext)
                val pinned = store.load()
                if (pinned == null || !store.isTranslateEnabled()) {
                    result.putString("bot_menu_status", "NOT_PAIRED_OR_DISABLED")
                } else {
                    // Do not print token, Telegram chat/user IDs or raw
                    // Telegram responses. Only command metadata is changed.
                    val outcome = JSONObject(
                        Python.getInstance().getModule("mediarelay_telegram")
                            .callAttr("setup_private_translate_menu",
                                pinned.token, pinned.chatId).toString()
                    )
                    result.putString("bot_menu_status",
                        if (outcome.optBoolean("verified")) "VERIFIED"
                        else "UNVERIFIED")
                }
            }

            if (sharesheetResolverTest) {
                // Check Android's actual resolver, Kotlin intake and Python URL parser
                // without ever launching MainActivity or sending a Telegram request.
                // https://developer.android.com/reference/android/content/pm/PackageManager#queryIntentActivities(android.content.Intent,int)
                val samples = listOf(
                    Triple(
                        "instagram",
                        "Посмотри: https://www.instagram.com/reel/DbB2nNjkkGb/?igsh=sample",
                        "https://www.instagram.com/reel/DbB2nNjkkGb/"
                    ),
                    Triple(
                        "x",
                        "Post https://x.com/someuser/status/604341487988576256?s=20",
                        "https://x.com/i/status/604341487988576256"
                    ),
                    Triple(
                        "youtube",
                        "https://youtu.be/jNQXAC9IVRw?si=sample",
                        "https://www.youtube.com/watch?v=jNQXAC9IVRw"
                    )
                )
                for ((platform, shared, canonical) in samples) {
                    val intent = Intent(Intent.ACTION_SEND).apply {
                        addCategory(Intent.CATEGORY_DEFAULT)
                        type = "text/plain"
                        setPackage(targetContext.packageName)
                        putExtra(Intent.EXTRA_TEXT, android.text.SpannableString(shared))
                    }
                    val candidates = targetContext.packageManager.queryIntentActivities(
                        intent, android.content.pm.PackageManager.MATCH_DEFAULT_ONLY
                    )
                    check(candidates.any {
                        it.activityInfo.packageName == targetContext.packageName
                            && it.activityInfo.name == MainActivity::class.java.name
                            && it.activityInfo.exported
                    }) { "Sharesheet failed to resolve MediaRelay for $platform" }
                    val extracted = MainActivity.extractSharedText(intent)
                    check(extracted == shared) { "Share payload changed for $platform" }
                    val parsed = JSONObject(
                        bridge.callAttr("classify_share", extracted).toString()
                    )
                    check(parsed.getBoolean("supported")
                        && parsed.getString("platform") == platform
                        && parsed.getString("url") == canonical) {
                        "Kotlin/Python share contract failed for $platform"
                    }
                }
                val invalid = Intent(Intent.ACTION_SEND).apply {
                    type = "image/png"
                    setPackage(targetContext.packageName)
                    putExtra(Intent.EXTRA_TEXT, "https://x.com/i/status/604341487988576256")
                }
                check(targetContext.packageManager.queryIntentActivities(
                    invalid, android.content.pm.PackageManager.MATCH_DEFAULT_ONLY
                ).isEmpty()) { "Non-text share resolved MediaRelay unexpectedly" }
                result.putString("sharesheet_resolver", "PASS")
                result.putString("sharesheet_samples", samples.size.toString())
            }

            if (shareIntakeTest) {
                // Pure Android Intent payload checks; no Activity launch or network.
                val source = "https://www.youtube.com/watch?v=jNQXAC9IVRw"
                fun shared(payload: CharSequence): Intent =
                    Intent(Intent.ACTION_SEND).apply {
                        type = "text/plain"
                        putExtra(Intent.EXTRA_TEXT, payload)
                    }
                check(MainActivity.extractSharedText(shared(source)) == source)
                check(MainActivity.extractSharedText(
                    shared(android.text.SpannableString(source))
                ) == source) { "CharSequence share rejected" }
                check(MainActivity.extractSharedText(
                    shared("a".repeat(MainActivity.MAX_SHARED_TEXT))
                )?.length == MainActivity.MAX_SHARED_TEXT)
                check(MainActivity.extractSharedText(
                    shared("a".repeat(MainActivity.MAX_SHARED_TEXT + 1))
                ) == null) { "Oversized share must not be truncated" }
                check(MainActivity.extractSharedText(shared("   ")) == null)
                check(MainActivity.extractSharedText(
                    shared(source).apply { type = "image/png" }
                ) == null)
                check(MainActivity.extractSharedText(
                    shared(source).apply { action = Intent.ACTION_VIEW }
                ) == null)
                check(MainActivity.extractSharedText(
                    Intent(Intent.ACTION_SEND).apply {
                        type = "text/plain"
                        putExtra(Intent.EXTRA_TEXT, 123)
                    }
                ) == null) { "Wrong-typed share must not be accepted" }
                check(MainActivity.extractSharedText(null) == null)
                check(MainActivity.transferStatusMessage(
                    "sent_1_music_unavailable").contains("музыку"))
                check(TransferService.postText("Оригинальный текст") == "Оригинальный текст")
                check(TransferService.postText("  ") == null)
                check(TransferService.postText("https://x.com/i/status/123") == null)
                check(TransferService.postText("Текст https://x.com/post") == "Текст")
                check(TransferService.postText("Описание\nhttps://youtu.be/123") == "Описание")
                result.putString("post_text_plan", "PASS")
                val statuses = mapOf(
                    "download_size_limit" to "48 МиБ",
                    "download_unsupported" to "не поддерживается",
                    "download_unavailable" to "Причина не установлена",
                    "send_size_limit" to "размер",
                    "partial_send" to "Часть сообщений",
                    "delivery_uncertain" to "не подтверждена",
                    "in_progress" to "ещё не подтверждён",
                    "service_unavailable" to "фоновую передачу"
                )
                for ((code, expected) in statuses) {
                    check(MainActivity.transferStatusMessage(code).contains(expected)) {
                        "Missing safe diagnostic for $code"
                    }
                }
                result.putString("status_messages", "PASS")
                result.putString("post_text_delivery", "PASS")
                result.putString("share_intake", "PASS")
            }

            if (manualShareTest) {
                // No Activity launch, playback, network or Telegram; preserve existing user files.
                val root = File(targetContext.filesDir, "manual-share")
                check(root.isDirectory || root.mkdir())
                if (!root.listFiles().isNullOrEmpty()) {
                    result.putString("manual_share", "skipped_existing_user_file")
                } else {
                    val dir = File(root, "relay-" +
                        java.util.UUID.randomUUID().toString().replace("-", ""))
                    check(dir.mkdir())
                    try {
                        val video = File(dir, "fake.mp4")
                        video.writeBytes("synthetic-media-not-played".toByteArray())
                        result.putString("manual_stage", "file_validation")
                        val prepared = ManualShare.preparedVideo(targetContext.filesDir)
                        result.putString("manual_file_match", when {
                            prepared == null -> "not_found"
                            prepared == video.canonicalFile -> "canonical_match"
                            else -> "unexpected"
                        })
                        check(prepared == video.canonicalFile) {
                            "prepared_file_mismatch"
                        }
                        result.putString("manual_stage", "create_uri")
                        val send = ManualShare.shareIntent(targetContext, video)
                        check(send.action == Intent.ACTION_SEND)
                        check(send.type == "video/mp4")
                        check(send.flags and Intent.FLAG_GRANT_READ_URI_PERMISSION != 0)
                        val uri = send.clipData?.getItemAt(0)?.uri
                            ?: error("Missing URI grant ClipData")
                        check(uri.scheme == "content")
                        check(uri.authority == "${targetContext.packageName}.fileprovider")
                        result.putString("manual_stage", "read_uri")
                        val content = targetContext.contentResolver.openInputStream(uri)
                            ?.use { it.readBytes().decodeToString() }
                        check(content == "synthetic-media-not-played")
                        result.putString("manual_stage", "delete_prepared")
                        check(ManualShare.deletePrepared(targetContext.filesDir)) {
                            "delete_prepared_failed"
                        }
                        check(ManualShare.preparedVideo(targetContext.filesDir) == null)
                        check(dir.mkdir())
                        File(dir, "interrupted.part").writeBytes("incomplete".toByteArray())
                        check(ManualShare.preparedVideo(targetContext.filesDir) == null)
                        check(ManualShare.hasStoredData(targetContext.filesDir))
                        result.putString("manual_stage", "delete_interrupted")
                        check(ManualShare.deleteStored(targetContext.filesDir)) {
                            "delete_interrupted_failed"
                        }
                        check(!ManualShare.hasStoredData(targetContext.filesDir))
                        result.putString("manual_share", "PASS")
                    } finally {
                        // Only the synthetic directory created by this case.
                        if (dir.exists()) check(dir.deleteRecursively())
                    }
                }
            }

            if (mockTelegram) {
                // Fake HTTPS connection + blocked socket creation in Python.
                // Does not load saved bot data, contact Telegram or send a message.
                val report = JSONObject(
                    bridge.callAttr(
                        "probe_mock_telegram_upload", targetContext.cacheDir.canonicalPath
                    ).toString()
                )
                val status = report.getString("status")
                result.putString("mock_telegram", status)
                check(status == "mock_upload_pass") { "Synthetic upload test failed: $status" }
                check(report.getString("album") == "PASS") { "Synthetic album test failed" }
                check(report.getString("media_no_caption") == "PASS")
                check(report.getString("text_after_media") == "PASS")
                check(report.getString("gif_as_animation") == "PASS")
                result.putString("mock_album", "PASS")
                result.putString("mock_no_caption", "PASS")
                result.putString("mock_text_after_media", "PASS")
                result.putString("mock_gif_animation", "PASS")
            }

            if (photoMusicTest) {
                // A synthetic AAC tone and a synthetic bitmap: no Instagram,
                // user credentials or Telegram requests are accessed.
                // Production uses a canonical private cache path. Android may
                // expose /data/data as a symlink to /data/user/0 in test contexts.
                val dir = File(targetContext.cacheDir,
                    "relay-music-test-" + System.nanoTime().toString()).canonicalFile
                check(dir.mkdir()) { "photo_music_create_dir" }
                try {
                    val photo = File(dir, "one.jpg")
                    val image = android.graphics.Bitmap.createBitmap(256, 256,
                        android.graphics.Bitmap.Config.ARGB_8888)
                    try {
                        image.eraseColor(android.graphics.Color.GREEN)
                        photo.outputStream().use { out ->
                            check(image.compress(android.graphics.Bitmap.CompressFormat.JPEG,
                                85, out)) { "photo_music_write_jpeg" }
                        }
                    } finally { image.recycle() }
                    val audio = File(dir, "audio.mp4")
                    context.assets.open("music-tone.mp4").use { input ->
                        audio.outputStream().use { output -> input.copyTo(output) }
                    }
                    result.putString("photo_music_audio_guard", listOf(
                        "dir_canonical=${dir == dir.canonicalFile}",
                        "audio_canonical=${audio.absoluteFile == audio.canonicalFile}",
                        "parent_match=${audio.canonicalFile.parentFile == dir}",
                        "size_ok=${audio.length() in 1..(16L * 1024L * 1024L)}"
                    ).joinToString(","))
                    check(TransferService.validatedMusicFile(
                        dir, audio.absolutePath, listOf(photo)) == audio) { "photo_music_validate_audio" }
                    check(TransferService.validatedMusicFile(
                        dir, photo.absolutePath, listOf(photo)) == null) { "photo_music_reject_image_as_audio" }
                    val output = PhotoMusicVideo.compose(photo, audio, dir, 0, 3000)
                        ?: error("native_photo_music_composition_unavailable")
                    val reader = android.media.MediaExtractor()
                    try {
                        reader.setDataSource(output.absolutePath)
                        val codecs = (0 until reader.trackCount).map {
                            reader.getTrackFormat(it).getString(
                                android.media.MediaFormat.KEY_MIME)
                        }
                        check("video/avc" in codecs && "audio/mp4a-latm" in codecs) {
                            "photo_music_output_codecs:$codecs"
                        }
                    } finally { reader.release() }
                    result.putString("photo_music_mp4", "PASS")
                    result.putString("photo_music_bytes", output.length().toString())
                } finally {
                    check(dir.deleteRecursively()) { "photo_music_cleanup" }
                }
            }

            if (validateCache) {
                // Isolated app-private fake media. Never downloads, uploads or opens UI.
                val root = targetContext.cacheDir.canonicalFile
                val dir = File(root, "relay-" + java.util.UUID.randomUUID().toString().replace("-", ""))
                check(dir.mkdir()) { "Cannot create private cache test folder" }
                try {
                    check(TransferService.scopedCacheDirectory(root, dir.absolutePath) == dir)
                    check(TransferService.scopedCacheDirectory(root, root.absolutePath) == null)
                    check(TransferService.scopedCacheDirectory(root, "/sdcard/Download") == null)
                    val nested = File(dir, "nested")
                    check(nested.mkdir())
                    val media = File(nested, "test.jpg")
                    media.writeText("test-data")
                    val files = JSONArray().put(media.absolutePath)
                    check(TransferService.validatedMediaFiles(dir, files) == listOf(media))
                    val video = File(nested, "second.mp4")
                    video.writeText("fake-video-data-not-played")
                    val mixed = JSONArray().put(media.absolutePath).put(video.absolutePath)
                    val album = TransferService.validatedMediaFiles(dir, mixed)
                    check(album == listOf(media, video))
                    check(TransferService.isAlbumCandidate(album!!))
                    val animated = JSONArray().put(video.canonicalPath)
                    check(TransferService.validatedAnimations(album, animated) == setOf(video))
                    check(TransferService.validatedAnimations(album,
                        JSONArray().put(media.canonicalPath)) == null)
                    check(TransferService.validatedAnimations(album,
                        JSONArray().put(video.canonicalPath).put(video.canonicalPath)) == null)
                    check(TransferService.validatedAnimations(album,
                        JSONArray().put(File(dir, "outside.mp4").canonicalPath)) == null)
                    check(TransferService.validatedAnimations(album, null)?.isEmpty() == true)
                    result.putString("animation_manifest", "PASS")
                    check(!TransferService.isAlbumCandidate(listOf(media)))
                    check(!TransferService.isAlbumCandidate(listOf(media, File(dir, "clip.gif"))))
                    result.putString("album_selection", "PASS")
                    val carousel = (1..20).map { index ->
                        File(dir, "slide_${index}.jpg").apply { writeBytes(byteArrayOf(1)) }
                    }
                    val fullManifest = JSONArray(carousel.map { it.canonicalPath })
                    check(TransferService.validatedMediaFiles(dir, fullManifest) == carousel)
                    for ((n, sizes) in mapOf(
                        2 to listOf(2), 7 to listOf(7), 10 to listOf(10),
                        11 to listOf(9, 2), 12 to listOf(10, 2),
                        20 to listOf(10, 10)
                    )) {
                        val groups = TransferService.albumGroups(carousel.take(n))
                        check(groups.map { it.size } == sizes)
                        check(groups.flatten() == carousel.take(n))
                    }
                    result.putString("album_partition_20", "PASS")
                    check(TransferService.validatedMediaFiles(dir, null) == null)
                    check(TransferService.validatedMediaFiles(
                        dir, JSONArray().put(File(dir, "nested/../nested/test.jpg").absolutePath)
                    ) == null)
                    val tooMany = JSONArray()
                    repeat(21) { tooMany.put(media.absolutePath) }
                    check(TransferService.validatedMediaFiles(dir, tooMany) == null)
                    check(TransferService.validatedMediaFiles(dir,
                        JSONArray().put(media.absolutePath).put(media.absolutePath)) == null)
                    val webp = File(dir, "photo.webp")
                    val syntheticImage = android.graphics.Bitmap.createBitmap(
                        64, 64, android.graphics.Bitmap.Config.ARGB_8888)
                    try {
                        syntheticImage.eraseColor(android.graphics.Color.WHITE)
                        webp.outputStream().use { stream ->
                            check(syntheticImage.compress(
                                android.graphics.Bitmap.CompressFormat.WEBP, 90, stream))
                        }
                    } finally {
                        syntheticImage.recycle()
                    }
                    val prepared = TransferService.prepareInstagramMedia(
                        dir, listOf(webp, media))
                    check(prepared?.size == 2)
                    check(prepared[0].extension == "jpg"
                        && prepared[0].canonicalFile.parentFile == dir)
                    check(prepared[0].inputStream().use { stream ->
                        stream.read() == 0xff && stream.read() == 0xd8
                    })
                    check(TransferService.albumGroups(prepared).map { it.size } == listOf(2))
                    val corruptWebp = File(dir, "invalid.webp")
                    corruptWebp.writeText("not a valid image")
                    check(TransferService.prepareInstagramMedia(
                        dir, listOf(corruptWebp)) == null)
                    result.putString("instagram_webp_photo_album", "PASS")
                    result.putString("cache_validation", "PASS")
                } finally {
                    check(dir.deleteRecursively()) { "Private test cache was not removed" }
                }
            }

            if (blockedServiceTest) {
                val app = targetContext.applicationContext
                val botStore = SecureBotStore(app)
                check(botStore.load() == null && !botStore.isAutoSendEnabled()) {
                    "Refusing background service test when a bot is paired"
                }
                val prefs = app.getSharedPreferences(TransferService.STATUS_PREFS, 0)
                check(prefs.edit().remove(TransferService.STATUS_KEY).commit())
                val transfer = Intent(app, TransferService::class.java).apply {
                    action = TransferService.ACTION_TRANSFER
                    putExtra(
                        TransferService.EXTRA_SHARED_TEXT,
                        "https://x.com/i/status/604341487988576256"
                    )
                }
                try {
                    if (Build.VERSION.SDK_INT >= 26) app.startForegroundService(transfer)
                    else app.startService(transfer)
                    var observed = ""
                    for (attempt in 0..20) {
                        observed = prefs.getString(TransferService.STATUS_KEY, "") ?: ""
                        if (observed == "blocked") break
                        Thread.sleep(150)
                    }
                    check(observed == "blocked") { "Unpaired service did not block" }
                    result.putString("service_guard", "PASS")
                } catch (failure: android.app.ForegroundServiceStartNotAllowedException) {
                    result.putString("service_guard", "ANDROID_BACKGROUND_START_RESTRICTED")
                }
            }

            if (secureStoreTest) {
                val app = targetContext.applicationContext
                val testPrefs = "mediarelay_test_store"
                val testKey = "mediarelay_test_key"
                val store = SecureBotStore(app, testKey, testPrefs)
                try {
                    store.clear()
                    check(store.load() == null)
                    val testBot = PairedBot("123456789:" + "A".repeat(30), 123456789L, "TestBot_2026")
                    store.save(testBot)
                    val encrypted = app.getSharedPreferences(testPrefs, 0).getString("sealed", "")!!
                    check(!encrypted.contains(testBot.token)) { "Token stored as plaintext" }
                    check(store.load() == testBot) { "Keystore roundtrip failed" }
                    check(!store.isAutoSendEnabled()) { "Auto-send enabled without consent" }
                    store.setAutoSendEnabled(true)
                    check(store.isAutoSendEnabled())
                    store.setAutoSendEnabled(false)
                    check(!store.isAutoSendEnabled())
                    val original = "日本語のテキストと絵文字 😀 " .repeat(120)
                    store.saveLastPostText(original)
                    check(store.loadLastPostText() == original)
                    val sealedText = app.getSharedPreferences(testPrefs, 0)
                        .getString("last_post_v1", "") ?: ""
                    check(!sealedText.contains(original.take(8))) {
                        "Original text leaked into plaintext storage"
                    }
                    check(!store.isTranslateEnabled())
                    store.setTranslateEnabled(true)
                    check(store.isTranslateEnabled())
                    store.acknowledgeUpdate(12)
                    check(store.translateCursor() == 13L)
                    store.acknowledgeUpdate(9)
                    check(store.translateCursor() == 13L)
                    store.setTranslateEnabled(false)
                    check(!store.isTranslateEnabled())
                    store.setTranslateEnabled(true)
                    store.save(testBot.copy(chatId = testBot.chatId + 1))
                    check(store.loadLastPostText() == null) {
                        "Previous pairing's original text was retained"
                    }
                    check(!store.isTranslateEnabled()) {
                        "Translation consent survived a new pairing"
                    }
                    store.save(testBot)
                    val pending = PendingBot(testBot.token, testBot.username, "N".repeat(32), 1000L)
                    store.savePending(pending)
                    check(store.loadPending() == pending) { "Pending token roundtrip failed" }
                    store.clearPending()
                    check(store.loadPending() == null) { "Pending token was not cleared" }
                    check(store.load() == testBot) { "Clearing pending broke paired settings" }
                    val prefs = app.getSharedPreferences(testPrefs, 0)
                    prefs.edit().putString(
                        "sealed", android.util.Base64.encodeToString(
                            ByteArray(36), android.util.Base64.NO_WRAP
                        )
                    ).commit()
                    check(store.load() == null) { "Corrupted ciphertext accepted" }
                    result.putString("secure_store", "PASS")
                } finally {
                    store.clear()
                }
                check(store.load() == null)
            }

            if (translateOfflineTest) {
                // Verify the in-app command-menu bridge exists without
                // invoking it or connecting to the owner's real Telegram bot.
                val menu = Python.getInstance().getModule("mediarelay_telegram")
                    .get("setup_private_translate_menu")
                check(menu != null) { "Bot command menu bridge missing" }
                result.putString("telegram_menu_bridge", "PASS")
                // Construction verifies the packaged ML Kit runtime without
                // asking Google Play Services to download any model.
                val translator = com.google.mlkit.nl.translate.Translation.getClient(
                    com.google.mlkit.nl.translate.TranslatorOptions.Builder()
                        .setSourceLanguage(
                            com.google.mlkit.nl.translate.TranslateLanguage.JAPANESE)
                        .setTargetLanguage(
                            com.google.mlkit.nl.translate.TranslateLanguage.RUSSIAN)
                        .build()
                )
                translator.close()
                result.putString("translate_client_loaded", "PASS")
                val sample = ("日本語の文章 😀 с дополнениями\n".repeat(100))
                val parts = OfflineRussianTranslator.chunks(sample, 900)
                check(parts.size > 1)
                check(parts.joinToString("") == sample)
                check(parts.all { it.length <= 900 })
                check(OfflineRussianTranslator.guessScript("こんにちは世界") == "ja")
                check(OfflineRussianTranslator.guessScript("Русский текст") == "ru")
                check(OfflineRussianTranslator.guessScript("안녕하세요") == "ko")
                check(OfflineRussianTranslator.guessScript("Привіт, як справи?") == "uk")
                check(OfflineRussianTranslator.identify(
                    targetContext.applicationContext, "Привіт, як справи?") == "uk")
                check(OfflineRussianTranslator.guessScript("你好世界") == "zh")
                check(OfflineRussianTranslator.identify(
                    targetContext.applicationContext, "日本語の文章です") == "ja")
                val english = "This is a simple English sentence about a video, a friend, and a movie. ".repeat(5)
                result.putString("translate_english_detection",
                    OfflineRussianTranslator.identify(
                        targetContext.applicationContext, english) ?: "und")
                val fake = JSONArray()
                    .put(JSONObject().put("update_id", 5)
                        .put("message", JSONObject()
                            .put("text", "/translate")
                            .put("date", 1002)
                            .put("chat", JSONObject()
                                .put("id", 123456789)
                                .put("type", "private"))
                            .put("from", JSONObject().put("id", 123456789))))
                    .put(JSONObject().put("update_id", 6)
                        .put("message", JSONObject()
                            .put("text", "/translate")
                            .put("date", 1003)
                            .put("chat", JSONObject()
                                .put("id", 123456789)
                                .put("type", "private"))
                            .put("from", JSONObject().put("id", 123456788))))
                val json = Python.getInstance().getModule("json")
                val parsed = json.callAttr("loads", fake.toString())
                val classified = Python.getInstance().getModule("mediarelay_commands")
                    .callAttr("classify_updates", parsed,
                        123456789, "TestBot_2026", 1000)
                val commands = JSONArray(json.callAttr("dumps", classified).toString())
                check(commands.length() == 2)
                check(commands.getJSONObject(0).getBoolean("translate"))
                check(!commands.getJSONObject(1).getBoolean("translate"))
                result.putString("translate_chunking", "PASS")
                result.putString("translate_language_scripts", "PASS")
                result.putString("translate_command_filter", "PASS")
                result.putString("translate_offline", "PASS")
            }

            if (autoTranslationTest) {
                val english = "The movie is coming tomorrow."
                val russian = "Фильм выходит завтра."
                val translated = AutoRussianDelivery.format(
                    english, OfflineRussianTranslator.Result("translated", russian))
                check(translated == "$russian\n\n· Google Translate")
                check(!translated.contains(english))
                check(AutoRussianDelivery.format(
                    russian, OfflineRussianTranslator.Result("already_russian")) == russian)
                val failed = AutoRussianDelivery.format(
                    english, OfflineRussianTranslator.Result("model_unavailable"))
                check(failed.startsWith(english))
                check(failed.contains("Автоперевод недоступен"))
                check(AutoRussianDelivery.format(
                    "a".repeat(20480),
                    OfflineRussianTranslator.Result("language_unknown")).length == 20480)
                val disabled = AutoRussianDelivery.prepare(
                    targetContext.applicationContext, english, false)
                check(disabled.text == english && disabled.status == "disabled")
                result.putString("auto_translation", "PASS")
            }

            if (translateModelSmokeTest) {
                // The owner opted in to translation. Test only a synthetic
                // phrase with no Telegram access and no private post data.
                val store = SecureBotStore(targetContext.applicationContext)
                if (!store.isTranslateEnabled()) {
                    result.putString("synthetic_translation", "SKIPPED_NOT_ENABLED")
                } else {
                    val reply = OfflineRussianTranslator.translate(
                        targetContext.applicationContext, "こんにちは世界")
                    if (reply.status == "translated") {
                        check(reply.text?.any { it in '\u0400'..'\u04ff' } == true)
                        result.putString("synthetic_translation", "PASS")
                    } else {
                        result.putString("synthetic_translation", reply.status.uppercase())
                    }
                }
            }

            if (translateWindowTest) {
                val app = targetContext.applicationContext
                check(TransferService.COMMAND_WINDOW_MS == 60_000L)
                check(TransferService.listenAfterTransfer("sent_1", true))
                check(TransferService.listenAfterTransfer("sent_4", true))
                check(!TransferService.listenAfterTransfer("sent_4", false))
                check(!TransferService.listenAfterTransfer("partial_send", true))
                check(!TransferService.listenAfterTransfer("download_unavailable", true))
                // Clean up only the old recurring job created by the prior
                // version; no bot polling or Telegram network operation.
                TranslateLegacyJobs.cancel(app)
                val scheduler = app.getSystemService(android.app.job.JobScheduler::class.java)
                check(scheduler.getPendingJob(TranslateLegacyJobs.OLD_JOB_ID) == null)
                result.putString("translate_window", "PASS")
                result.putString("no_periodic_job", "PASS")
            }

            if (executeQuickJs) {
                // No UI, audio, media download, account access, or Telegram calls.
                val binary = File(targetContext.applicationInfo.nativeLibraryDir, "libqjs.so")
                check(binary.isFile && binary.canExecute()) { "QuickJS not extracted/executable" }
                val process = ProcessBuilder(
                    binary.absolutePath, "-e", "print('QJS_NATIVE_OK')"
                ).redirectErrorStream(true).start()
                try {
                    check(process.waitFor(8, TimeUnit.SECONDS)) { "QuickJS process timed out" }
                    check(process.exitValue() == 0) { "QuickJS process exited nonzero" }
                    val output = process.inputStream.bufferedReader().use { it.readText().trim() }
                    check(output == "QJS_NATIVE_OK") { "Unexpected QuickJS output" }
                    result.putString("quickjs_exec", "PASS")
                    result.putString("quickjs_extracted", "true")
                } finally {
                    process.destroyForcibly()
                }
            }

            if (probeYtDlpQuickJs) {
                // Offline integration: yt-dlp probes QuickJS --help, no URLs or uploads.
                val binary = File(targetContext.applicationInfo.nativeLibraryDir, "libqjs.so")
                val report = JSONObject(
                    bridge.callAttr("probe_yt_dlp_quickjs", binary.absolutePath).toString()
                )
                val status = report.getString("status")
                result.putString("quickjs_ytdlp", status)
                check(status == "supported") { "yt-dlp runtime probe failed: $status" }
                result.putString("quickjs_version", report.getString("quickjs_version"))
                result.putString("ejs_version", report.getString("ejs_version"))
            }

            if (probeEjsScripts) {
                // Offline EJS script execution through an app-private temporary .js file.
                // Uses no media, account, network or Telegram resources.
                val binary = File(targetContext.applicationInfo.nativeLibraryDir, "libqjs.so")
                val report = JSONObject(
                    bridge.callAttr("probe_ejs_script_execution", binary.absolutePath).toString()
                )
                val status = report.getString("status")
                result.putString("quickjs_ejs", status)
                check(status == "scripts_executed") { "EJS offline probe failed: $status" }
            }

            if (downloadYouTube) {
                val cache = File(targetContext.cacheDir, "headless-youtube-${System.nanoTime()}")
                check(cache.mkdir()) { "Could not create private test cache" }
                try {
                    val data = JSONObject(
                        Python.getInstance().getModule("mediarelay_download").callAttr(
                            "download_share",
                            "https://www.youtube.com/watch?v=jNQXAC9IVRw",
                            cache.absolutePath,
                            File(targetContext.applicationInfo.nativeLibraryDir, "libqjs.so")
                                .let { if (it.isFile && it.canExecute()) it.absolutePath else "" }
                        ).toString()
                    )
                    val status = data.getString("status")
                    result.putString("quickjs_extracted", File(
                        targetContext.applicationInfo.nativeLibraryDir, "libqjs.so"
                    ).let { (it.isFile && it.canExecute()).toString() })
                    result.putString("youtube_status", status)
                    check(status == "ready") { "YouTube extractor status: $status" }
                    val bytes = data.getLong("total_bytes")
                    check(bytes in 1..(48L * 1024L * 1024L))
                    result.putString("youtube_bytes", bytes.toString())
                    val list = data.getJSONArray("files")
                    check(list.length() > 0)
                    val media = File(list.getString(0))
                    check(media.isFile && media.length() > 0)
                    val scope = TransferService.scopedCacheDirectory(
                        cache, data.getString("cache_dir")
                    ) ?: error("YouTube cache path is outside the test scope")
                    check(TransferService.validatedMediaFiles(scope, list)?.isNotEmpty() == true) {
                        "YouTube files failed Android transfer validation"
                    }
                    result.putString("youtube_scoped_cache", "PASS")
                    // Existence check only: never play or preview media.
                    result.putString("youtube_media", "file_exists")
                } finally {
                    cache.deleteRecursively()
                }
            }

            if (probeUserLinks) {
                // User-supplied public URLs only. No Activity, FGS, Telegram or playback.
                // A paired bot may have auto-send enabled; this test never accesses it.
                val samples = listOf(
                    "shorts" to "https://www.youtube.com/shorts/ABCDEFGHIJK",
                    "x" to "https://x.com/i/status/1234567890123456789",
                    "instagram" to "https://www.instagram.com/reel/AABBBCCDD/"
                )
                for ((platform, url) in samples) {
                    val root = File(targetContext.cacheDir,
                        "headless-user-$platform-${System.nanoTime()}")
                    check(root.mkdir()) { "Could not create private link probe cache" }
                    try {
                        val quickjs = File(
                            targetContext.applicationInfo.nativeLibraryDir, "libqjs.so"
                        )
                        val runtime = if (quickjs.isFile && quickjs.canExecute())
                            quickjs.absolutePath else ""
                        val response = JSONObject(
                            Python.getInstance().getModule("mediarelay_download").callAttr(
                                "download_share", url, root.canonicalPath, runtime
                            ).toString()
                        )
                        val state = response.optString("status", "unknown")
                        result.putString("${platform}_source_status", state)
                        if (state == "ready") {
                            val scoped = TransferService.scopedCacheDirectory(
                                root, response.getString("cache_dir")
                            ) ?: error("Invalid downloaded directory for $platform")
                            val validated = TransferService.validatedMediaFiles(
                                scoped, response.getJSONArray("files")
                            ) ?: error("Invalid downloaded files for $platform")
                            check(validated.isNotEmpty())
                            result.putString("${platform}_source_media", "PASS")
                            result.putString("${platform}_source_bytes",
                                validated.sumOf { it.length() }.toString())
                            result.putString("${platform}_source_text_length",
                                response.optString("text").length.toString())
                        } else {
                            result.putString("${platform}_source_media", "UNAVAILABLE")
                        }
                    } finally {
                        check(root.deleteRecursively()) { "Sample media cleanup failed" }
                    }
                }
            }

            if (probeInstagramSession) {
                // An explicit owner sign-in has been completed inside MediaRelay.
                // Probe a user-supplied Reel in private cache, without Telegram
                // calls, posts, UI changes, or returning session credentials.
                val cookieHeader = InstagramSession.cookieHeader()
                result.putString("instagram_session",
                    if (cookieHeader.isEmpty()) "MISSING" else "PRESENT")
                if (cookieHeader.isNotEmpty()) {
                    // A WebView session marker does not prove the downloader
                    // accepted the complete Cookie header. Report only a bool.
                    val parsed = Python.getInstance().getModule("mediarelay_download")
                        .callAttr("_instagram_cookies", cookieHeader)
                    val cookieAccepted = parsed.callAttr("__len__").toInt() > 0
                    result.putString("instagram_cookie_accepted",
                        if (cookieAccepted) "YES" else "NO")
                    if (!cookieAccepted) {
                        result.putString("instagram_auth_status", "cookie_header_rejected")
                        result.putString("instagram_auth_media", "UNAVAILABLE")
                    } else {
                    // Compare with the same REST endpoint used by gallery-dl.
                    // Do not read the response body or follow any redirect,
                    // preventing the cookie from leaving instagram.com.
                    var apiHttp = "NETWORK_ERROR"
                    var apiType = "OTHER"
                    var connection: java.net.HttpURLConnection? = null
                    try {
                        val endpoint = java.net.URL(
                            "https://www.instagram.com/api/v1/media/69810528451/info/"
                        )
                        connection = endpoint.openConnection() as java.net.HttpURLConnection
                        connection.connectTimeout = 12000
                        connection.readTimeout = 12000
                        connection.instanceFollowRedirects = false
                        connection.setRequestProperty("Cookie", cookieHeader)
                        connection.setRequestProperty("Accept", "*/*")
                        connection.setRequestProperty("X-IG-App-ID", "936619743392459")
                        connection.setRequestProperty("X-Requested-With", "XMLHttpRequest")
                        val csrf = cookieHeader.split(';').map { it.trim() }
                            .firstOrNull { it.startsWith("csrftoken=") }
                            ?.substringAfter('=')
                        if (!csrf.isNullOrBlank()) {
                            connection.setRequestProperty("X-CSRFToken", csrf)
                        }
                        apiHttp = "HTTP_${connection.responseCode}"
                        val content = connection.contentType?.lowercase().orEmpty()
                        apiType = when {
                            "json" in content -> "JSON"
                            "html" in content -> "HTML"
                            else -> "OTHER"
                        }
                        if (apiHttp == "HTTP_200" && apiType == "JSON") {
                            try {
                                // Inspect only the JSON structure and variant
                                // counts; never return captions, URLs, IDs, or
                                // media/account fields to instrumentation.
                                val output = java.io.ByteArrayOutputStream()
                                val buffer = ByteArray(8192)
                                connection.inputStream.use { body ->
                                    while (output.size() <= 512 * 1024) {
                                        val count = body.read(buffer)
                                        if (count < 0) break
                                        output.write(buffer, 0, count)
                                    }
                                }
                                if (output.size() > 512 * 1024) {
                                    result.putString("instagram_api_structure", "TOO_LARGE")
                                } else {
                                    val json = JSONObject(output.toString("UTF-8"))
                                    val items = json.optJSONArray("items")
                                    val first = items?.optJSONObject(0)
                                    result.putString("instagram_api_structure", "PARSED")
                                    result.putString("instagram_api_items",
                                        (items?.length() ?: 0).toString())
                                    result.putString("instagram_api_video_variants",
                                        (first?.optJSONArray("video_versions")?.length() ?: 0).toString())
                                    result.putString("instagram_api_carousel_items",
                                        (first?.optJSONArray("carousel_media")?.length() ?: 0).toString())
                                    result.putString("instagram_api_status",
                                        if (json.optString("status") == "ok") "OK" else "OTHER")
                                }
                            } catch (_: Exception) {
                                result.putString("instagram_api_structure", "UNREADABLE")
                            }
                        }
                    } catch (_: Exception) {
                        // Deliberately do not disclose exception text or cookies.
                    } finally {
                        connection?.disconnect()
                    }
                    result.putString("instagram_api_http", apiHttp)
                    result.putString("instagram_api_type", apiType)
                    val cache = File(targetContext.cacheDir,
                        "headless-ig-auth-${System.nanoTime()}")
                    check(cache.mkdir()) { "Could not create private Instagram cache" }
                    try {
                        val downloader = Python.getInstance().getModule("mediarelay_download")
                        val response = JSONObject(downloader.callAttr(
                            "download_share",
                            "https://www.instagram.com/reel/AABBBCCDD/",
                            cache.canonicalPath, "", cookieHeader
                        ).toString())
                        val state = response.optString("status", "unavailable")
                        result.putString("instagram_auth_status", state)
                        if (state == "ready") {
                            val scoped = TransferService.scopedCacheDirectory(
                                cache, response.optString("cache_dir")
                            )
                            val validated = scoped?.let {
                                TransferService.validatedMediaFiles(
                                    it, response.optJSONArray("files")
                                )
                            }
                            check(!validated.isNullOrEmpty()) { "Invalid media manifest" }
                            result.putString("instagram_auth_media", "PASS")
                            result.putString("instagram_auth_media_count", validated.size.toString())
                            result.putString("instagram_auth_bytes",
                                validated.sumOf { it.length() }.toString())
                        } else {
                            result.putString("instagram_auth_media", "UNAVAILABLE")
                        }
                    } catch (_: Exception) {
                        // Extractor failures may include URLs or headers;
                        // never print the raw exception into instrumentation.
                        result.putString("instagram_auth_status", "exception")
                        result.putString("instagram_auth_media", "UNAVAILABLE")
                    } finally {
                        check(cache.deleteRecursively()) {
                            "Instagram probe private cache cleanup failed"
                        }
                    }
                    }
                }
            }

            if (inspectInstagramPost != null) {
                // Read only the structure of a user-provided post with the
                // existing WebView session. No media upload and no secrets,
                // captions, private URLs or post/account IDs in results.
                val shared = inspectInstagramPost!!
                val classified = JSONObject(bridge.callAttr(
                    "classify_share", shared).toString())
                check(classified.optBoolean("supported")
                    && classified.optString("platform") == "instagram")
                val header = InstagramSession.cookieHeader()
                result.putString("ig_session", if (header.isEmpty()) "MISSING" else "PRESENT")
                if (header.isNotEmpty()) {
                    try {
                        val py = Python.getInstance()
                        val cookies = py.getModule("mediarelay_download")
                            .callAttr("_instagram_cookies", header)
                        val info = py.getModule("mediarelay_instagram")
                            .callAttr("_api_json", classified.getString("url"), cookies)
                        val payload = JSONObject(py.getModule("json")
                            .callAttr("dumps", info).toString())
                        val carousel = payload.optJSONArray("carousel_media")
                        val total = carousel?.length() ?: 1
                        var videos = 0
                        var images = 0
                        var hasBoth = 0
                        var ownVideo = 0
                        for (i in 0 until total) {
                            val entry = carousel?.optJSONObject(i) ?: payload
                            val v = (entry.optJSONArray("video_versions")?.length() ?: 0) > 0
                            val p = (entry.optJSONObject("image_versions2")
                                ?.optJSONArray("candidates")?.length() ?: 0) > 0
                            if (v) videos++
                            if (p) images++
                            if (v && p) hasBoth++
                            if (entry.optInt("media_type", 0) == 2) ownVideo++
                        }
                        result.putString("ig_meta_status", "PARSED")
                        result.putString("ig_items", total.toString())
                        result.putString("ig_has_video_versions", videos.toString())
                        result.putString("ig_has_image_versions", images.toString())
                        result.putString("ig_has_both_variants", hasBoth.toString())
                        result.putString("ig_video_media_type", ownVideo.toString())
                        result.putString("ig_root_music", (payload.has("music_metadata")
                            || payload.has("music_info")).toString())
                        result.putString("ig_root_media_type",
                            payload.optInt("media_type", 0).toString())
                        val cache = File(targetContext.cacheDir,
                            "headless-ig-carousel-${System.nanoTime()}")
                        check(cache.mkdir())
                        try {
                            val download = JSONObject(py.getModule("mediarelay_download")
                                .callAttr("download_share", classified.getString("url"),
                                    cache.canonicalPath, "", header).toString())
                            result.putString("ig_download_status",
                                download.optString("status"))
                            result.putString("ig_music_omitted",
                                download.optBoolean("music_omitted").toString())
                            if (download.optString("status") == "ready") {
                                val mediaDir = TransferService.scopedCacheDirectory(
                                    cache, download.getString("cache_dir"))
                                    ?: error("Invalid Instagram cache directory")
                                val files = TransferService.validatedMediaFiles(
                                    mediaDir, download.getJSONArray("files"))
                                    ?: error("Invalid Instagram media manifest")
                                result.putString("ig_download_count", files.size.toString())
                                result.putString("ig_download_extensions",
                                    files.map { it.extension.lowercase() }
                                        .groupingBy { it }.eachCount().toString())
                                result.putString("ig_album_candidate",
                                    TransferService.isAlbumCandidate(files).toString())
                                result.putString("ig_download_bytes",
                                    files.sumOf { it.length() }.toString())
                                val prepared = TransferService.prepareInstagramMedia(
                                    mediaDir, files)
                                result.putString("ig_prepared_count",
                                    (prepared?.size ?: 0).toString())
                                result.putString("ig_original_audio_available",
                                    download.has("music_file").toString())
                                if (prepared != null && prepared.size == 1
                                    && download.has("music_file")) {
                                    val music = TransferService.validatedMusicFile(
                                        mediaDir, download.optString("music_file"), prepared)
                                    val output = if (music != null) {
                                        PhotoMusicVideo.compose(prepared[0], music,
                                            mediaDir, download.optInt("music_start_ms", -1),
                                            download.optInt("music_duration_ms", -1))
                                    } else null
                                    result.putString("ig_photo_music_video",
                                        if (output?.isFile == true) "PASS"
                                        else "UNAVAILABLE")
                                    result.putString("ig_photo_music_bytes",
                                        (output?.length() ?: 0).toString())
                                }
                                if (prepared != null) {
                                    result.putString("ig_prepared_extensions",
                                        prepared.map { it.extension.lowercase() }
                                            .groupingBy { it }.eachCount().toString())
                                    result.putString("ig_prepared_album_sizes",
                                        TransferService.albumGroups(prepared)
                                            .map { it.size }.toString())
                                }
                            }
                        } finally {
                            check(cache.deleteRecursively())
                        }
                    } catch (_: Exception) {
                        result.putString("ig_meta_status", "UNAVAILABLE")
                    }
                }
            }

            if (probePublicInstagram) {
                // One anonymous public sample. No credentials, UI, playback or Telegram.
                val cache = File(targetContext.cacheDir, "headless-instagram-${System.nanoTime()}")
                check(cache.mkdir()) { "Cannot create isolated Instagram probe cache" }
                try {
                    val data = JSONObject(
                        Python.getInstance().getModule("mediarelay_download").callAttr(
                            "download_share",
                            "https://www.instagram.com/p/DbB2nNjkkGb/",
                            cache.canonicalPath
                        ).toString()
                    )
                    check(data.optString("platform") == "instagram" ||
                        data.optString("status") == "ready") {
                        "Instagram probe returned inconsistent platform"
                    }
                    val status = data.getString("status")
                    result.putString("instagram_status", status)
                    if (status == "ready") {
                        val directory = TransferService.scopedCacheDirectory(
                            cache, data.getString("cache_dir")
                        ) ?: error("Instagram cache outside app scope")
                        val validated = TransferService.validatedMediaFiles(
                            directory, data.getJSONArray("files")
                        ) ?: error("Invalid Instagram download")
                        check(validated.isNotEmpty())
                        result.putString("instagram_media", "PASS")
                        result.putString("instagram_file_count", validated.size.toString())
                    } else {
                        // A public guest request may redirect to login. This is not
                        // a positive media acceptance; distinguish it from test failure.
                        result.putString("instagram_media", "UNAVAILABLE")
                    }
                } finally {
                    // Only dispose of isolated probe media, not any user files.
                    check(cache.deleteRecursively())
                }
            }

            if (downloadX) {
                val source = probeXUrl
                    ?: "https://x.com/i/status/604341487988576256"
                val checked = JSONObject(
                    bridge.callAttr("classify_share", source).toString()
                )
                check(checked.optString("platform") == "x" &&
                    checked.optBoolean("supported")) { "Invalid X sample" }
                val cache = File(targetContext.cacheDir, "headless-x-${System.nanoTime()}")
                check(cache.mkdir()) { "Could not create private test cache" }
                try {
                    val report = JSONObject(
                        Python.getInstance().getModule("mediarelay_download").callAttr(
                            "download_share",
                            source,
                            cache.absolutePath
                        ).toString()
                    )
                    val state = report.getString("status")
                    result.putString("x_status", state)
                    // Expose only character count, never the post text or user data.
                    result.putString("x_text_chars", report.optString("text").length.toString())
                    if (probeXUrl != null && state != "ready") {
                        // Diagnostic mode intentionally does not contact Telegram.
                        result.putString("x_scoped_cache", "UNAVAILABLE")
                    } else {
                        check(state == "ready") { "X extractor status: $state" }
                        val bytes = report.getLong("total_bytes")
                        check(bytes in 1..(48L * 1024L * 1024L)) {
                            "Unexpected download size"
                        }
                        check(report.getJSONArray("files").length() > 0)
                        val scope = TransferService.scopedCacheDirectory(
                            cache, report.getString("cache_dir")
                        ) ?: error("X download cache path is outside the test scope")
                        check(TransferService.validatedMediaFiles(
                            scope, report.getJSONArray("files")
                        )?.isNotEmpty() == true) {
                            "X files failed Android transfer validation"
                        }
                        result.putString("x_scoped_cache", "PASS")
                        result.putString("x_bytes", bytes.toString())
                    }
                } finally {
                    cache.deleteRecursively()
                }
            }

            if (probeFxTwitter) {
                val source = probeXUrl ?: error("Missing public X test URL")
                val parsed = JSONObject(
                    bridge.callAttr("classify_share", source).toString()
                )
                check(parsed.optBoolean("supported") &&
                    parsed.optString("platform") == "x") { "Invalid X test URL" }
                val cache = File(targetContext.cacheDir,
                    "headless-fxtwitter-${System.nanoTime()}")
                check(cache.mkdir()) { "Cannot create isolated test cache" }
                try {
                    val py = Python.getInstance()
                    val payload = py.getModule("mediarelay_x_fxtwitter")
                        .callAttr("download_x_post", parsed.getString("url"),
                            cache.canonicalPath)
                    val data = JSONObject(
                        py.getModule("json").callAttr("dumps", payload).toString()
                    )
                    val media = data.getJSONArray("files")
                    check(media.length() in 1..10)
                    var bytes = 0L
                    for (index in 0 until media.length()) {
                        val file = File(media.getString(index)).canonicalFile
                        check(file.parentFile == cache.canonicalFile &&
                            file.isFile && file.length() > 0) {
                            "FxTwitter file outside isolated test scope"
                        }
                        bytes += file.length()
                    }
                    check(bytes in 1..(48L * 1024L * 1024L))
                    result.putString("fxtwitter_status", "PASS")
                    result.putString("fxtwitter_file_count", media.length().toString())
                    result.putString("fxtwitter_bytes", bytes.toString())
                } finally {
                    check(cache.deleteRecursively()) {
                        "FxTwitter probe cache cleanup failed"
                    }
                }
            }

            result.putString("headless_bridge", "PASS")
            result.putString("python", imports.getString("python_version"))
            result.putString("yt_dlp", imports.getString("yt_dlp_version"))
            result.putString("x_extractor",
                imports.getJSONObject("extractor_backends").getString("x"))
            finish(Activity.RESULT_OK, result)
        } catch (failure: Throwable) {
            result.putString("headless_bridge", "FAIL")
            result.putString(
                "reason",
                "${failure.javaClass.simpleName}: ${failure.message.orEmpty().take(220)}"
            )
            finish(Activity.RESULT_CANCELED, result)
        }
    }
}
