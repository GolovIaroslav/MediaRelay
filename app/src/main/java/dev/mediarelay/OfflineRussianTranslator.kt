package dev.mediarelay

import android.content.Context
import android.os.Build
import android.view.textclassifier.TextClassificationManager
import android.view.textclassifier.TextLanguage
import com.google.android.gms.tasks.Tasks
import com.google.mlkit.common.model.DownloadConditions
import com.google.mlkit.nl.translate.TranslateLanguage
import com.google.mlkit.nl.translate.Translation
import com.google.mlkit.nl.translate.TranslatorOptions
import java.util.concurrent.TimeUnit

/**
 * No server, proxy, external API key, or source-text upload.
 * Language packs are fetched on Wi-Fi only after the owner enables translation.
 * https://developers.google.com/ml-kit/language/translation/android
 * https://developer.android.com/reference/android/view/textclassifier/TextClassifier#detectLanguage(android.view.textclassifier.TextLanguage.Request)
 */
internal object OfflineRussianTranslator {
    private const val CHUNK_SIZE = 900
    private const val MAX_ORIGINAL = 20480

    data class Result(val status: String, val text: String? = null)

    // The translation model is most reliable on short, intact segments.
    // This splitter preserves content, newline order, and UTF-16 surrogates.
    internal fun chunks(original: String, limit: Int = CHUNK_SIZE): List<String> {
        require(limit >= 4)
        val parts = mutableListOf<String>()
        var start = 0
        while (start < original.length) {
            var end = (start + limit).coerceAtMost(original.length)
            if (end < original.length && Character.isHighSurrogate(original[end - 1])
                && Character.isLowSurrogate(original[end])) end--
            if (end < original.length) {
                val searchLimit = start + limit / 2
                val boundary = (end - 1 downTo searchLimit).firstOrNull {
                    original[it].isWhitespace() && it > start
                }
                if (boundary != null) end = boundary + 1
            }
            if (end <= start) end = (start + 1).coerceAtMost(original.length)
            // When splitting at a whitespace code point, ensure the preceding
            // surrogate pair was not separated.
            if (end < original.length && Character.isHighSurrogate(original[end - 1])
                && Character.isLowSurrogate(original[end])) end--
            parts.add(original.substring(start, end))
            start = end
        }
        return parts
    }

    internal fun guessScript(text: String): String? = when {
        text.any { it in '\u3040'..'\u30ff' } -> "ja"
        text.any { it in '\uac00'..'\ud7af' } -> "ko"
        text.any { it in '\u0400'..'\u04ff' } ->
            if (text.any { it in "іїєґІЇЄҐ" }) "uk" else "ru"
        text.any { it in '\u4e00'..'\u9fff' } -> "zh"
        text.any { it in '\u0600'..'\u06ff' } -> "ar"
        else -> null
    }

    internal fun identify(context: Context, text: String): String? {
        // A Japanese post that mixes kana, kanji and Latin hashtags should
        // not be misclassified as Chinese because the kanji dominate.
        val script = guessScript(text)
        if (script == "ja" || script == "ko" || script == "uk") return script
        // TextClassifier is on-device and doesn't require an extra bundled
        // language-identification library or network call (Android 10+).
        if (Build.VERSION.SDK_INT >= 29) {
            try {
                val manager = context.getSystemService(TextClassificationManager::class.java)
                val request = TextLanguage.Request.Builder(text.take(1800)).build()
                val result = manager.textClassifier.detectLanguage(request)
                if (result.localeHypothesisCount > 0
                    && result.getConfidenceScore(result.getLocale(0)) >= 0.5f) {
                    val lang = result.getLocale(0).language
                    if (lang.isNotBlank() && TranslateLanguage.fromLanguageTag(lang) != null) {
                        return lang
                    }
                }
            } catch (_: Exception) {
                // Classifier availability depends on Android's text engine.
            }
        }
        return script
    }

    fun translate(context: Context, original: String): Result {
        if (original.isBlank() || original.length > MAX_ORIGINAL) return Result("no_text")
        // Call only from a worker thread. Never block the Android main looper.
        val source = identify(context, original) ?: return Result("language_unknown")
        if (source == TranslateLanguage.RUSSIAN) return Result("already_russian")
        val normalized = TranslateLanguage.fromLanguageTag(source)
            ?: return Result("language_unknown")
        val translator = try {
            Translation.getClient(
                TranslatorOptions.Builder()
                    .setSourceLanguage(normalized)
                    .setTargetLanguage(TranslateLanguage.RUSSIAN)
                    .build()
            )
        } catch (_: Exception) {
            return Result("model_unavailable")
        }
        try {
            val wifiOnly = DownloadConditions.Builder().requireWifi().build()
            try {
                Tasks.await(translator.downloadModelIfNeeded(wifiOnly),
                    150, TimeUnit.SECONDS)
            } catch (_: Exception) {
                return Result("model_unavailable")
            }
            val translated = StringBuilder()
            for (part in chunks(original)) {
                if (Thread.currentThread().isInterrupted) return Result("interrupted")
                val output = try {
                    Tasks.await(translator.translate(part), 30, TimeUnit.SECONDS)
                } catch (_: Exception) {
                    return Result("translation_failed")
                }
                if (output.isBlank() || translated.length + output.length > MAX_ORIGINAL - 100) {
                    return Result("translation_failed")
                }
                translated.append(output)
            }
            return Result("translated", translated.toString())
        } finally {
            translator.close()
        }
    }
}
