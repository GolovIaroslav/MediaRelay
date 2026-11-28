package dev.mediarelay

import android.content.Context

/**
 * Formats a shared post before its single Telegram text delivery.
 * Translation stays on-device; a failed translation never hides the source.
 * https://developers.google.com/ml-kit/language/translation/android
 */
internal object AutoRussianDelivery {
    private const val MAX_MESSAGE = 20480
    private const val CREDIT = "\n\n· Google Translate"
    private const val FALLBACK = "\n\n[Автоперевод недоступен — отправлен исходный текст]"

    data class Prepared(val text: String, val status: String)

    internal fun format(original: String, result: OfflineRussianTranslator.Result): String {
        if (result.status == "translated" && !result.text.isNullOrBlank()) {
            val text = result.text.trimEnd()
            if (text != original && text.length + CREDIT.length <= MAX_MESSAGE) {
                return text + CREDIT
            }
        }
        // Russian and opt-out cases stay completely unchanged.
        if (result.status == "already_russian" || result.status == "disabled") {
            return original
        }
        return if (original.length + FALLBACK.length <= MAX_MESSAGE) {
            original + FALLBACK
        } else original
    }

    fun prepare(context: Context, original: String, enabled: Boolean): Prepared {
        if (!enabled) return Prepared(original, "disabled")
        val outcome = try {
            OfflineRussianTranslator.translate(context, original)
        } catch (_: Exception) {
            OfflineRussianTranslator.Result("translation_failed")
        }
        return Prepared(format(original, outcome), outcome.status)
    }
}
