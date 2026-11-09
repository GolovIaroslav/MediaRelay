package dev.mediarelay

import android.content.ClipData
import android.content.Context
import android.content.Intent
import androidx.core.content.FileProvider
import java.io.File

/** A single, explicitly prepared private video. Never triggers an upload. */
internal object ManualShare {
    private const val MAX_BYTES = 192L * 1024L * 1024L
    private val folderName = Regex("relay-[a-f0-9]{32}")

    fun preparedVideo(filesDir: File): File? {
        val root = File(filesDir, "manual-share").canonicalFile
        if (!root.isDirectory) return null
        val folder = root.listFiles()?.singleOrNull() ?: return null
        if (folder.absoluteFile != folder.canonicalFile ||
            folder.canonicalFile.parentFile != root ||
            !folder.isDirectory || !folderName.matches(folder.name)) return null
        val video = folder.listFiles()?.singleOrNull() ?: return null
        if (!video.isFile || video.absoluteFile != video.canonicalFile ||
            video.canonicalFile.parentFile != folder.canonicalFile ||
            video.extension.lowercase() !in setOf("mp4", "webm") ||
            video.length() !in 1..MAX_BYTES) return null
        return video.canonicalFile
    }

    fun hasStoredData(filesDir: File): Boolean =
        !File(filesDir, "manual-share").listFiles().isNullOrEmpty()

    fun deleteStored(filesDir: File): Boolean {
        val root = File(filesDir, "manual-share").canonicalFile
        val folder = root.listFiles()?.singleOrNull() ?: return false
        if (!folder.isDirectory || folder.absoluteFile != folder.canonicalFile ||
            folder.canonicalFile.parentFile != root ||
            !folderName.matches(folder.name)) return false
        return folder.deleteRecursively()
    }

    fun deletePrepared(filesDir: File): Boolean {
        if (preparedVideo(filesDir) == null) return false
        return deleteStored(filesDir)
    }

    fun shareIntent(context: Context, video: File): Intent {
        require(preparedVideo(context.filesDir) == video.canonicalFile) {
            "Not a validated manual video"
        }
        // https://developer.android.com/training/secure-file-sharing/setup-sharing
        val uri = FileProvider.getUriForFile(
            context, "${context.packageName}.fileprovider", video
        )
        return Intent(Intent.ACTION_SEND).apply {
            type = if (video.extension.equals("mp4", true)) "video/mp4" else "video/webm"
            putExtra(Intent.EXTRA_STREAM, uri)
            clipData = ClipData.newRawUri("Video", uri)
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }
    }
}
