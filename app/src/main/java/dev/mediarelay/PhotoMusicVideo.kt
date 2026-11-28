package dev.mediarelay

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.media.Image
import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaExtractor
import android.media.MediaFormat
import android.media.MediaMuxer
import android.os.SystemClock
import java.io.File
import java.nio.ByteBuffer

/**
 * Compose one authenticated Instagram photo with its own verified source AAC.
 * Uses Android's bundled codecs, with no FFmpeg binary or external process.
 * Only app-private, bounded files are accepted.
 *
 * Codec / muxer contracts:
 * https://developer.android.com/reference/android/media/MediaCodec
 * https://developer.android.com/reference/android/media/MediaMuxer
 */
internal object PhotoMusicVideo {
    private const val MAX_OUTPUT_BYTES = 48L * 1024L * 1024L
    private const val MAX_SIDE = 720
    private const val TIMEOUT_US = 10_000L

    private class Frame(val y: ByteArray, val u: ByteArray, val v: ByteArray,
                        val width: Int, val height: Int) {
        fun fill(image: Image) {
            require(image.width == width && image.height == height)
            val sources = arrayOf(y, u, v)
            for (planeIndex in 0..2) {
                val plane = image.planes[planeIndex]
                val pixels = sources[planeIndex]
                val columns = if (planeIndex == 0) width else width / 2
                val rows = if (planeIndex == 0) height else height / 2
                val dest = plane.buffer
                for (row in 0 until rows) {
                    for (column in 0 until columns) {
                        dest.put(row * plane.rowStride + column * plane.pixelStride,
                                 pixels[row * columns + column])
                    }
                }
            }
        }

        fun fill(buffer: ByteBuffer, color: Int) {
            buffer.clear()
            buffer.put(y)
            if (color == MediaCodecInfo.CodecCapabilities.COLOR_FormatYUV420Planar) {
                buffer.put(u)
                buffer.put(v)
            } else {
                for (index in u.indices) {
                    buffer.put(u[index])
                    buffer.put(v[index])
                }
            }
        }
    }

    private fun frame(photo: File): Frame? {
        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeFile(photo.absolutePath, bounds)
        if (bounds.outWidth !in 1..16000 || bounds.outHeight !in 1..16000) return null
        var sample = 1
        while (maxOf(bounds.outWidth, bounds.outHeight) / sample > MAX_SIDE * 2) {
            sample *= 2
        }
        val source = BitmapFactory.decodeFile(photo.absolutePath,
            BitmapFactory.Options().apply { inSampleSize = sample }) ?: return null
        val scale = minOf(1.0,
            MAX_SIDE.toDouble() / maxOf(source.width, source.height))
        val width = maxOf(64, (source.width * scale).toInt() / 16 * 16)
        val height = maxOf(64, (source.height * scale).toInt() / 16 * 16)
        val image = Bitmap.createScaledBitmap(source, width, height, true)
        if (image !== source) source.recycle()
        val pixels = IntArray(width * height)
        try {
            image.getPixels(pixels, 0, width, 0, 0, width, height)
        } finally {
            image.recycle()
        }
        val yPlane = ByteArray(width * height)
        val uPlane = ByteArray(width * height / 4)
        val vPlane = ByteArray(width * height / 4)
        for (row in 0 until height) {
            for (column in 0 until width) {
                val pixel = pixels[row * width + column]
                val red = pixel shr 16 and 255
                val green = pixel shr 8 and 255
                val blue = pixel and 255
                val yValue = ((66 * red + 129 * green + 25 * blue + 128) shr 8) + 16
                yPlane[row * width + column] = yValue.coerceIn(0, 255).toByte()
            }
        }
        for (row in 0 until height step 2) {
            for (column in 0 until width step 2) {
                var red = 0
                var green = 0
                var blue = 0
                for (dy in 0..1) for (dx in 0..1) {
                    val pixel = pixels[(row + dy) * width + column + dx]
                    red += pixel shr 16 and 255
                    green += pixel shr 8 and 255
                    blue += pixel and 255
                }
                red /= 4
                green /= 4
                blue /= 4
                val uValue = (((-38 * red - 74 * green + 112 * blue + 128) shr 8) + 128)
                val vValue = (((112 * red - 94 * green - 18 * blue + 128) shr 8) + 128)
                val at = row / 2 * (width / 2) + column / 2
                uPlane[at] = uValue.coerceIn(0, 255).toByte()
                vPlane[at] = vValue.coerceIn(0, 255).toByte()
            }
        }
        return Frame(yPlane, uPlane, vPlane, width, height)
    }

    fun compose(photo: File, audio: File, directory: File,
                startMs: Int, durationMs: Int): File? {
        if (startMs !in 0..900000 || durationMs !in 2000..90000) return null
        if (photo.extension.lowercase() !in setOf("jpg", "jpeg", "png")
            || audio.extension.lowercase() != "mp4") return null
        val folder = try { directory.canonicalFile } catch (_: Exception) { return null }
        if (!folder.isDirectory) return null
        for (file in listOf(photo, audio)) {
            if (!file.isFile || file.absoluteFile != file.canonicalFile
                || file.parentFile != folder || file.length() !in 1..MAX_OUTPUT_BYTES) {
                return null
            }
        }
        if (photo.length() + audio.length() > MAX_OUTPUT_BYTES) return null
        val pixels = try { frame(photo) } catch (_: Exception) { null } ?: return null
        val extractor = MediaExtractor()
        var encoder: MediaCodec? = null
        var muxer: MediaMuxer? = null
        var startedCodec = false
        var startedMuxer = false
        var success = false
        val output = File.createTempFile("original-music-", ".mp4", folder)
        try {
            extractor.setDataSource(audio.absolutePath)
            var sourceAudio = -1
            for (index in 0 until extractor.trackCount) {
                if (extractor.getTrackFormat(index)
                        .getString(MediaFormat.KEY_MIME) == MediaFormat.MIMETYPE_AUDIO_AAC) {
                    sourceAudio = index
                    break
                }
            }
            if (sourceAudio < 0) return null
            val audioFormat = extractor.getTrackFormat(sourceAudio)
            val offsetUs = startMs * 1000L
            val available = if (audioFormat.containsKey(MediaFormat.KEY_DURATION)) {
                audioFormat.getLong(MediaFormat.KEY_DURATION) - offsetUs
            } else durationMs * 1000L
            val lengthUs = minOf(durationMs * 1000L, available)
            if (lengthUs < 2_000_000L) return null
            extractor.selectTrack(sourceAudio)

            encoder = MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_VIDEO_AVC)
            val colors = encoder.codecInfo.getCapabilitiesForType(
                MediaFormat.MIMETYPE_VIDEO_AVC).colorFormats
            val supported = intArrayOf(
                MediaCodecInfo.CodecCapabilities.COLOR_FormatYUV420Flexible,
                MediaCodecInfo.CodecCapabilities.COLOR_FormatYUV420SemiPlanar,
                MediaCodecInfo.CodecCapabilities.COLOR_FormatYUV420Planar)
            val color = supported.firstOrNull { it in colors } ?: return null
            val format = MediaFormat.createVideoFormat(
                MediaFormat.MIMETYPE_VIDEO_AVC, pixels.width, pixels.height)
            format.setInteger(MediaFormat.KEY_COLOR_FORMAT, color)
            format.setInteger(MediaFormat.KEY_BIT_RATE, 800_000)
            format.setInteger(MediaFormat.KEY_FRAME_RATE, 1)
            format.setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 1)
            encoder.configure(format, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
            encoder.start()
            startedCodec = true

            muxer = MediaMuxer(output.absolutePath, MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4)
            val audioTrack = muxer.addTrack(audioFormat)
            val info = MediaCodec.BufferInfo()
            val frameCount = maxOf(2, ((lengthUs + 999999L) / 1_000_000L).toInt())
            var submitted = 0
            var eosQueued = false
            var eosOutput = false
            var videoTrack = -1
            val deadline = SystemClock.elapsedRealtime() + 65000L
            while (!eosOutput && SystemClock.elapsedRealtime() < deadline) {
                if (!eosQueued) {
                    val input = encoder.dequeueInputBuffer(TIMEOUT_US)
                    if (input >= 0) {
                        val timeUs = submitted * 1_000_000L
                        if (submitted < frameCount) {
                            if (color == MediaCodecInfo.CodecCapabilities.COLOR_FormatYUV420Flexible) {
                                val image = encoder.getInputImage(input) ?: return null
                                try { pixels.fill(image) } finally { image.close() }
                            } else {
                                val buffer = encoder.getInputBuffer(input) ?: return null
                                pixels.fill(buffer, color)
                            }
                            encoder.queueInputBuffer(input, 0,
                                pixels.width * pixels.height * 3 / 2, timeUs, 0)
                            submitted++
                        } else {
                            encoder.queueInputBuffer(input, 0, 0, lengthUs,
                                MediaCodec.BUFFER_FLAG_END_OF_STREAM)
                            eosQueued = true
                        }
                    }
                }
                val index = encoder.dequeueOutputBuffer(info, TIMEOUT_US)
                when {
                    index == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED -> {
                        videoTrack = muxer.addTrack(encoder.outputFormat)
                        muxer.start()
                        startedMuxer = true
                    }
                    index >= 0 -> {
                        if (info.size > 0
                            && info.flags and MediaCodec.BUFFER_FLAG_CODEC_CONFIG == 0) {
                            if (!startedMuxer || videoTrack < 0) return null
                            val buffer = encoder.getOutputBuffer(index) ?: return null
                            buffer.position(info.offset)
                            buffer.limit(info.offset + info.size)
                            muxer.writeSampleData(videoTrack, buffer, info)
                        }
                        if (info.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM != 0) {
                            eosOutput = true
                        }
                        encoder.releaseOutputBuffer(index, false)
                    }
                }
            }
            if (!eosOutput || !startedMuxer) return null

            extractor.seekTo(offsetUs, MediaExtractor.SEEK_TO_PREVIOUS_SYNC)
            val sample = ByteBuffer.allocateDirect(262144)
            var copied = 0
            val sampleInfo = MediaCodec.BufferInfo()
            while (true) {
                sample.clear()
                val size = extractor.readSampleData(sample, 0)
                val sourceTime = extractor.sampleTime
                if (size < 0 || sourceTime < 0 || sourceTime >= offsetUs + lengthUs) break
                if (sourceTime >= offsetUs) {
                    if (extractor.sampleFlags and MediaExtractor.SAMPLE_FLAG_ENCRYPTED != 0) {
                        return null
                    }
                    sample.position(0)
                    sample.limit(size)
                    sampleInfo.set(0, size, sourceTime - offsetUs, 0)
                    muxer.writeSampleData(audioTrack, sample, sampleInfo)
                    copied++
                }
                if (!extractor.advance()) break
            }
            if (copied < 10) return null
            muxer.stop()
            startedMuxer = false
            if (output.length() !in 1024..MAX_OUTPUT_BYTES) return null
            val check = MediaExtractor()
            try {
                check.setDataSource(output.absolutePath)
                val formats = (0 until check.trackCount).map {
                    check.getTrackFormat(it).getString(MediaFormat.KEY_MIME)
                }
                if (!formats.contains(MediaFormat.MIMETYPE_VIDEO_AVC)
                    || !formats.contains(MediaFormat.MIMETYPE_AUDIO_AAC)) return null
            } finally {
                check.release()
            }
            success = true
            return output
        } catch (_: Exception) {
            return null
        } finally {
            if (startedMuxer) runCatching { muxer?.stop() }
            runCatching { muxer?.release() }
            if (startedCodec) runCatching { encoder?.stop() }
            runCatching { encoder?.release() }
            extractor.release()
            if (!success) output.delete()
        }
    }
}
