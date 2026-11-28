package dev.mediarelay

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Intent
import android.content.pm.ServiceInfo
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import android.os.Build
import android.os.IBinder
import android.os.SystemClock
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.util.concurrent.atomic.AtomicBoolean

/**
 * A transfer starts only from an explicit user Share and a verified, opted-in bot.
 * https://developer.android.com/develop/background-work/services/fgs/service-types#data-sync
 */
class TransferService : Service() {
    companion object {
        const val ACTION_TRANSFER = "dev.mediarelay.TRANSFER"
        const val EXTRA_SHARED_TEXT = "shared_text"
        const val STATUS_PREFS = "mediarelay_status"
        const val STATUS_KEY = "last_status"
        private const val CHANNEL = "mediarelay_silent_transfers"
        private const val NOTIFICATION_ID = 1007
        private const val MAX_BYTES = 48L * 1024L * 1024L
        private const val MAX_MEDIA_ITEMS = 20
        private const val MAX_PHOTO_BYTES = 10L * 1024L * 1024L
        internal const val COMMAND_WINDOW_MS = 60_000L
        private const val MAX_PENDING_SHARES = 3
        private val RELAY_NAME = Regex("relay-[a-f0-9]{32}")

        internal fun listenAfterTransfer(status: String, enabled: Boolean): Boolean =
            enabled && status.startsWith("sent_")

        // Never delete an arbitrary path provided by a downloader manifest.
        internal fun scopedCacheDirectory(root: File, path: String): File? {
            if (path.isBlank() || path.length > 4096) return null
            val candidate = File(path)
            if (!candidate.isAbsolute || !candidate.isDirectory) return null
            val canonical = candidate.canonicalFile
            return canonical.takeIf {
                candidate.absoluteFile == canonical
                    && canonical.parentFile == root.canonicalFile
                    && RELAY_NAME.matches(canonical.name)
            }
        }

        // The source URL and metadata-derived music notices never accompany media.
        // The only optional follow-up message is the original post text.
        internal fun postText(raw: String): String? {
            // Keep the original words while omitting source hyperlinks.
            val withoutLinks = raw.replace(
                Regex("""(?i)\b(?:https?://|www\.)\S+"""), ""
            ).trim()
            return withoutLinks.takeIf { it.isNotBlank() }
        }

        internal fun isAlbumCandidate(files: List<File>): Boolean =
            files.size in 2..MAX_MEDIA_ITEMS && files.all {
                it.extension.lowercase() in setOf("jpg", "jpeg", "png", "mp4")
            }

        // Telegram permits 2-10 entries per album. A remainder of one must
        // be avoided (11 items become 9+2, not 10+1).
        internal fun albumGroups(files: List<File>): List<List<File>> {
            if (!isAlbumCandidate(files)) return emptyList()
            val groups = mutableListOf<List<File>>()
            var index = 0
            while (index < files.size) {
                val remaining = files.size - index
                val size = if (remaining == 11) 9 else minOf(10, remaining)
                if (size !in 2..10) return emptyList()
                groups.add(files.subList(index, index + size))
                index += size
            }
            return groups
        }

        // Telegram photo albums do not accept WebP. Instagram often serves
        // static photos as WebP, so decode them within app-private cache.
        // BitmapFactory inSampleSize avoids full-resolution memory spikes.
        // https://developer.android.com/reference/android/graphics/BitmapFactory.Options
        internal fun prepareInstagramMedia(directory: File, files: List<File>): List<File>? {
            if (files.size !in 1..MAX_MEDIA_ITEMS) return null
            val parent = directory.canonicalFile
            val prepared = mutableListOf<File>()
            var total = 0L
            for (source in files) {
                val canonical = source.canonicalFile
                if (canonical != source.absoluteFile || !canonical.isFile
                    || !canonical.toPath().startsWith(parent.toPath())) return null
                val photo = if (canonical.extension.lowercase() == "webp") {
                    webpToJpeg(canonical, parent) ?: return null
                } else canonical
                val size = photo.length()
                if (size <= 0L || size > MAX_BYTES - total) return null
                total += size
                prepared.add(photo)
            }
            return prepared
        }

        private fun webpToJpeg(source: File, directory: File): File? {
            val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
            BitmapFactory.decodeFile(source.absolutePath, bounds)
            if (bounds.outWidth !in 1..30_000 || bounds.outHeight !in 1..30_000) {
                return null
            }
            var sampleSize = 1
            while (maxOf(bounds.outWidth, bounds.outHeight) / sampleSize > 2560) {
                sampleSize *= 2
            }
            var bitmap: Bitmap? = null
            var opaque: Bitmap? = null
            var output: File? = null
            var success = false
            try {
                bitmap = BitmapFactory.decodeFile(source.absolutePath,
                    BitmapFactory.Options().apply { inSampleSize = sampleSize })
                    ?: return null
                val image = if (bitmap.hasAlpha()) {
                    opaque = Bitmap.createBitmap(bitmap.width, bitmap.height,
                        Bitmap.Config.ARGB_8888)
                    Canvas(opaque!!).apply {
                        drawColor(Color.WHITE)
                        drawBitmap(bitmap, 0f, 0f, null)
                    }
                    opaque!!
                } else bitmap
                output = File.createTempFile("mediarelay-photo-", ".jpg", directory)
                for (quality in intArrayOf(90, 78, 65)) {
                    val compressed = FileOutputStream(output).use {
                        image.compress(Bitmap.CompressFormat.JPEG, quality, it)
                    }
                    if (!compressed) return null
                    if (output.length() in 1..MAX_PHOTO_BYTES) {
                        success = true
                        return output
                    }
                }
                return null
            } catch (_: Exception) {
                return null
            } finally {
                if (!success) output?.delete()
                opaque?.recycle()
                bitmap?.recycle()
            }
        }

        internal fun validatedMusicFile(directory: File, path: String,
                                        photos: List<File>): File? {
            if (path.isBlank() || path.length > 4096) return null
            val source = File(path)
            if (!source.isAbsolute || !source.isFile || source.extension.lowercase() != "mp4") {
                return null
            }
            val canonical = source.canonicalFile
            if (canonical != source.absoluteFile || canonical.parentFile != directory
                || photos.any { it == canonical }
                || canonical.length() !in 1..(16L * 1024L * 1024L)) return null
            return canonical
        }

        internal fun validatedMediaFiles(directory: File, files: JSONArray?): List<File>? {
            if (files == null || files.length() !in 1..MAX_MEDIA_ITEMS) return null
            val validated = mutableListOf<File>()
            val seen = mutableSetOf<File>()
            var total = 0L
            for (index in 0 until files.length()) {
                val file = File(files.getString(index))
                if (!file.isAbsolute || !file.isFile) return null
                val canonical = file.canonicalFile
                if (file.absoluteFile != canonical
                    || canonical == directory
                    || !canonical.toPath().startsWith(directory.toPath())
                    || !seen.add(canonical)) return null
                val bytes = file.length()
                if (bytes <= 0 || bytes > MAX_BYTES - total) return null
                total += bytes
                validated.add(canonical)
            }
            return validated
        }

        // Only X metadata explicitly tagged "animated_gif" may select Telegram
        // sendAnimation for a silent MP4. Never guess from file extension alone.
        internal fun validatedAnimations(files: List<File>, names: JSONArray?): Set<File>? {
            if (names == null) return emptySet()
            if (names.length() > files.size) return null
            val candidates = files.toSet()
            val animated = mutableSetOf<File>()
            for (index in 0 until names.length()) {
                val value = try { names.getString(index) } catch (_: Exception) { return null }
                val file = File(value)
                if (value.isBlank() || !file.isAbsolute
                    || file.absoluteFile != file.canonicalFile
                    || file !in candidates || file.extension.lowercase() != "mp4"
                    || !animated.add(file)) return null
            }
            return animated
        }
    }

    private val active = AtomicBoolean(false)
    private val stateLock = Any()
    private val pendingShares = ArrayDeque<String>()
    private var generation = 0L
    private var newestStartId = 0
    @Volatile private var expired = false
    private var worker: Thread? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        // Promote before doing any Python startup, disk access or network work.
        try {
            val notification = silentNotification()
            if (Build.VERSION.SDK_INT >= 29) {
                startForeground(NOTIFICATION_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
            } else {
                startForeground(NOTIFICATION_ID, notification)
            }
        } catch (_: Exception) {
            // A foreground promotion failure must not leave a false in-progress status.
            record("service_unavailable")
            stopSelf()
            return START_NOT_STICKY
        }

        val text = intent?.getStringExtra(EXTRA_SHARED_TEXT)
        val store = SecureBotStore(this)
        if (intent?.action != ACTION_TRANSFER || text.isNullOrBlank() || text.length > 4096
            || !store.isAutoSendEnabled()) {
            record("blocked")
            stopSelf()
            return START_NOT_STICKY
        }
        val myGeneration = synchronized(stateLock) {
            newestStartId = startId
            if (!active.compareAndSet(false, true)) {
                // A new Share must not be lost while the previous post's
                // one-minute command window is listening.
                if (pendingShares.size < MAX_PENDING_SHARES) {
                    pendingShares.addLast(text)
                    record("queued")
                } else {
                    record("queue_full")
                }
                -1L
            } else {
                generation++
                generation
            }
        }
        if (myGeneration < 0L) {
            return START_NOT_STICKY
        }

        record("in_progress")
        worker = Thread {
            var current: String? = text
            try {
                while (current != null && !expired) {
                    val source = current
                    val result = try {
                        execute(source)
                    } catch (_: Exception) {
                        "failed"
                    }
                    record(result)
                    current = awaitNextShare(result)
                    if (current != null) record("in_progress")
                }
            } finally {
                synchronized(stateLock) {
                    if (generation == myGeneration && active.get()) {
                        active.set(false)
                        pendingShares.clear()
                        stopForeground(STOP_FOREGROUND_REMOVE)
                        stopSelfResult(newestStartId)
                    }
                }
            }
        }.also { it.start() }
        return START_NOT_STICKY
    }

    private fun awaitNextShare(status: String): String? {
        val enabled = listenAfterTransfer(
            status, SecureBotStore(this).isTranslateEnabled())
        val deadline = SystemClock.elapsedRealtime() + COMMAND_WINDOW_MS
        if (enabled) {
            getSystemService(NotificationManager::class.java).notify(
                NOTIFICATION_ID, silentNotification(
                    "Ожидание /translate после отправки — до 60 секунд"))
        }

        while (!expired && enabled
               && SecureBotStore(this).isTranslateEnabled()
               && SystemClock.elapsedRealtime() < deadline) {
            synchronized(stateLock) {
                if (pendingShares.isNotEmpty()) return pendingShares.removeFirst()
            }
            // Five-second Telegram long polling is responsive while avoiding
            // 15-minute periodic jobs and busy short-poll loops.
            TranslateCommandProcessor.poll(applicationContext, 5)
            // Avoid hammering Telegram on immediate network failures.
            Thread.sleep(1000L)
            if (Thread.currentThread().isInterrupted) break
        }
        return synchronized(stateLock) {
            if (!expired && pendingShares.isNotEmpty()) {
                pendingShares.removeFirst()
            } else {
                // Release atomically with the queue check: a new Share will
                // either be queued here or start a fresh worker.
                active.set(false)
                stopForeground(STOP_FOREGROUND_REMOVE)
                stopSelfResult(newestStartId)
                null
            }
        }
    }

    private fun execute(shared: String): String {
        val store = SecureBotStore(this)
        if (!store.isAutoSendEnabled()) return "blocked"
        val pinnedRecipient = store.load() ?: return "blocked"
        synchronized(Python::class.java) {
            if (!Python.isStarted()) Python.start(AndroidPlatform(applicationContext))
        }
        val py = Python.getInstance()
        val quickjs = File(applicationInfo.nativeLibraryDir, "libqjs.so")
        val runtime = if (quickjs.isFile && quickjs.canExecute()) quickjs.absolutePath else ""
        val result = JSONObject(
            py.getModule("mediarelay_download")
                .callAttr(
                    "download_share", shared, cacheDir.canonicalPath, runtime,
                    InstagramSession.cookieHeader()
                ).toString()
        )
        val sender = py.getModule("mediarelay_transfer")
        if (result.optString("status") == "text_ready") {
            val body = postText(result.optString("text")) ?: return "invalid_download"
            val outgoing = AutoRussianDelivery.prepare(
                applicationContext, body, store.isTranslateEnabled())
            val current = store.load() ?: return "blocked"
            if (current != pinnedRecipient || !store.isAutoSendEnabled() || expired) {
                return "blocked"
            }
            val reply = JSONObject(sender.callAttr(
                "send_verified_text", current.token, current.chatId, outgoing.text
            ).toString())
            return when (reply.optString("status")) {
                "sent" -> {
                    // Keep the original for an optional explicit retry.
                    runCatching { store.saveLastPostText(body) }
                    if (outgoing.status != "disabled") {
                        runCatching { store.setTranslateStatus(outgoing.status) }
                    }
                    "sent_1"
                }
                "delivery_uncertain" -> "delivery_uncertain"
                "partial_send" -> "partial_send"
                else -> "send_rejected"
            }
        }
        if (result.optString("status") != "ready") {
            return "download_" + result.optString("status", "failed").take(32)
        }

        val directory = scopedCacheDirectory(cacheDir, result.optString("cache_dir"))
            ?: return "invalid_download"
        var preserveCache = false
        var sent = 0
        try {
            val validated = validatedMediaFiles(directory, result.optJSONArray("files"))
                ?: return "invalid_download"
            // A broken/foreign manifest must never silently downgrade an
            // animation to an ordinary video or mislabel another file.
            val animations = when {
                !result.has("animations") -> emptySet()
                result.optString("platform") != "x" -> emptySet()
                result.optJSONArray("animations") == null -> return "invalid_download"
                else -> validatedAnimations(validated, result.optJSONArray("animations"))
                    ?: return "invalid_download"
            }
            val prepared = if (result.optString("platform") == "instagram") {
                prepareInstagramMedia(directory, validated) ?: return "invalid_download"
            } else validated
            val musicAudio = if (result.has("music_file")) {
                if (result.optString("platform") != "instagram" || prepared.size != 1
                    || prepared[0].extension.lowercase() !in setOf("jpg", "jpeg", "png")
                ) return "invalid_download"
                validatedMusicFile(directory, result.optString("music_file"), prepared)
                    ?: return "invalid_download"
            } else null
            // Only a single Instagram photo may be converted. Albums and real
            // videos retain their existing paths, order and file types.
            val converted = if (musicAudio != null) {
                PhotoMusicVideo.compose(prepared[0], musicAudio, directory,
                    result.optInt("music_start_ms", -1),
                    result.optInt("music_duration_ms", -1))
            } else null
            val toSend = if (converted != null) listOf(converted) else prepared
            val musicUnavailable = prepared.size == 1 &&
                (result.optBoolean("music_omitted") ||
                    (musicAudio != null && converted == null))
            val postText = postText(result.optString("text"))
            if (isAlbumCandidate(toSend) && animations.isEmpty()) {
                for (group in albumGroups(toSend)) {
                    // Check consent and the pinned chat before every album.
                    val current = store.load() ?: return if (sent > 0) "partial_send" else "blocked"
                    if (current != pinnedRecipient || !store.isAutoSendEnabled() || expired) {
                        return if (sent > 0) "partial_send" else "blocked"
                    }
                    val paths = JSONArray(group.map { it.canonicalPath }).toString()
                    val reply = JSONObject(
                        sender.callAttr(
                            "send_verified_album", current.token, current.chatId,
                            paths, ""
                        ).toString()
                    )
                    when (reply.optString("status")) {
                        "sent" -> sent += group.size
                        "delivery_uncertain" -> {
                            preserveCache = true
                            return "delivery_uncertain"
                        }
                        "size_limit" ->
                            return if (sent > 0) "partial_send" else "send_size_limit"
                        else -> return if (sent > 0) "partial_send" else "send_rejected"
                    }
                }
            } else for (file in toSend) {
                // Recheck consent and recipient immediately before every network upload.
                val current = store.load() ?: return "blocked"
                if (current != pinnedRecipient || !store.isAutoSendEnabled() || expired) {
                    return if (sent > 0) "partial_send" else "blocked"
                }
                val reply = JSONObject(
                    sender.callAttr(
                        "send_verified_file", current.token, current.chatId,
                        file.canonicalPath, "", file in animations
                    ).toString()
                )
                when (reply.optString("status")) {
                    "sent" -> sent++
                    "delivery_uncertain" -> {
                        preserveCache = true
                        return "delivery_uncertain"
                    }
                    "size_limit" ->
                        return if (sent > 0) "partial_send" else "send_size_limit"
                    else -> return if (sent > 0) "partial_send" else "send_rejected"
                }
            }
            // After media uploads: translate and send one text-only message.
            if (postText != null) {
                val outgoing = AutoRussianDelivery.prepare(
                    applicationContext, postText, store.isTranslateEnabled())
                val current = store.load() ?: return "partial_send"
                if (current != pinnedRecipient || !store.isAutoSendEnabled() || expired) {
                    return "partial_send"
                }
                val reply = JSONObject(sender.callAttr(
                    "send_verified_text", current.token, current.chatId, outgoing.text
                ).toString())
                when (reply.optString("status")) {
                    "sent" -> {
                        runCatching { store.saveLastPostText(postText) }
                        if (outgoing.status != "disabled") {
                            runCatching { store.setTranslateStatus(outgoing.status) }
                        }
                    }
                    "delivery_uncertain" -> {
                        preserveCache = true
                        return "delivery_uncertain"
                    }
                    "partial_send" -> {
                        preserveCache = true
                        return "partial_send"
                    }
                    else -> return "partial_send"
                }
            }
            return if (musicUnavailable) "sent_${sent}_music_unavailable"
                   else "sent_$sent"
        } finally {
            // On unknown delivery never retry automatically; keep bounded private media.
            if (!preserveCache) directory.deleteRecursively()
        }
    }

    private fun record(status: String) {
        getSharedPreferences(STATUS_PREFS, MODE_PRIVATE)
            .edit().putString(STATUS_KEY, status).apply()
    }

    private fun silentNotification(message: String = "Передача файла по вашему запросу"): Notification {
        val manager = getSystemService(NotificationManager::class.java)
        if (Build.VERSION.SDK_INT >= 26) {
            val channel = NotificationChannel(
                CHANNEL, "MediaRelay — передача файлов", NotificationManager.IMPORTANCE_LOW
            )
            channel.setSound(null, null)
            channel.enableVibration(false)
            manager.createNotificationChannel(channel)
        }
        val builder = if (Build.VERSION.SDK_INT >= 26) {
            Notification.Builder(this, CHANNEL)
        } else {
            Notification.Builder(this)
        }
        builder.setSmallIcon(android.R.drawable.stat_sys_upload)
            .setContentTitle("MediaRelay")
            .setContentText(message)
            .setPriority(Notification.PRIORITY_LOW)
            .setOnlyAlertOnce(true)
            .setOngoing(true)
            .setVisibility(Notification.VISIBILITY_PRIVATE)
        if (Build.VERSION.SDK_INT < 26) {
            builder.setDefaults(0)
            builder.setSound(null)
        }
        return builder.build()
    }

    override fun onTimeout(startId: Int, fgsType: Int) {
        expired = true
        worker?.interrupt()
        stopSelf()
    }

    override fun onDestroy() {
        expired = true
        worker?.interrupt()
        super.onDestroy()
    }
}
