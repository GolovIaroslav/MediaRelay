package dev.mediarelay

import android.app.job.JobScheduler
import android.content.Context
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import org.json.JSONObject
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Commands are checked only for one minute after a user Share or during an
 * explicit in-app manual check. No system-managed periodic polling.
 * https://core.telegram.org/bots/api#getupdates
 */
internal object TranslateLegacyJobs {
    const val OLD_JOB_ID = 170609
    fun cancel(context: Context) {
        context.getSystemService(JobScheduler::class.java).cancel(OLD_JOB_ID)
    }
}

internal object TranslateCommandProcessor {
    private val busy = AtomicBoolean(false)

    fun poll(context: Context, waitSeconds: Int = 0): String {
        if (!busy.compareAndSet(false, true)) return "busy"
        try {
            return perform(context.applicationContext, waitSeconds)
        } catch (_: Exception) {
            // Do not log token, raw Telegram updates, messages or ML Kit errors.
            return "network_failure"
        } finally {
            busy.set(false)
        }
    }

    private fun perform(context: Context, waitSeconds: Int): String {
        val store = SecureBotStore(context)
        if (!store.isTranslateEnabled()) return "disabled"
        val pinned = store.load() ?: return "disabled"
        synchronized(Python::class.java) {
            if (!Python.isStarted()) Python.start(AndroidPlatform(context))
        }
        val python = Python.getInstance()
        val receiver = python.getModule("mediarelay_commands")
        // Three bounded batches drain any earlier unacknowledged commands.
        repeat(3) {
            if (!store.isTranslateEnabled() || Thread.currentThread().isInterrupted) {
                return "disabled"
            }
            val response = JSONObject(receiver.callAttr(
                "poll_commands", pinned.token, store.translateCursor(),
                pinned.chatId, pinned.username, store.translateEnabledAt(),
                waitSeconds
            ).toString())
            if (response.optString("status") != "ok") return "network_failure"
            val updates = response.optJSONArray("updates") ?: return "network_failure"
            if (updates.length() == 0) {
                return "no_commands"
            }
            for (index in 0 until updates.length()) {
                val update = updates.getJSONObject(index)
                val id = update.getLong("id")
                if (id < store.translateCursor()) continue
                // At-most-once semantics: acknowledge before sending, as
                // the Telegram delivery outcome can otherwise be uncertain.
                store.acknowledgeUpdate(id)
                if (!update.optBoolean("translate", false)) continue

                // Revalidate the recipient, stored text and consent right
                // before any outbound response.
                val current = store.load() ?: return "disabled"
                if (current != pinned || !store.isTranslateEnabled()) return "disabled"
                val original = store.loadLastPostText()
                val reply: String
                val status: String
                if (original == null) {
                    reply = "Нет сохранённого текста. Сначала отправь новый пост через MediaRelay."
                    status = "no_text"
                } else {
                    val translated = OfflineRussianTranslator.translate(context, original)
                    reply = when (translated.status) {
                        "translated" ->
                            // Source credit is placed after the translation,
                            // rather than interrupting the start of the text.
                            // ML Kit requires attribution near translations.
                            translated.text!! + "\n\n· Google Translate"
                        "already_russian" -> "Последний текст уже на русском языке."
                        "language_unknown" -> "Не удалось распознать язык последнего текста."
                        "model_unavailable" ->
                            "Модель перевода недоступна. Подключись к Wi-Fi, затем повтори /translate."
                        else -> "Перевод не завершён. Повтори /translate позже."
                    }
                    status = translated.status
                }
                if (!store.isTranslateEnabled() || store.load() != pinned
                    || Thread.currentThread().isInterrupted) return "disabled"
                val delivery = JSONObject(python.getModule("mediarelay_transfer").callAttr(
                    "send_verified_text", pinned.token, pinned.chatId, reply
                ).toString()).optString("status")
                val final = when (delivery) {
                    "sent" -> status
                    "delivery_uncertain", "partial_send" -> "send_uncertain"
                    else -> "send_rejected"
                }
                store.setTranslateStatus(final)
                return final
            }
        }
        return "no_commands"
    }
}
