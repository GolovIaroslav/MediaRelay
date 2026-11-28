package dev.mediarelay

import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.os.Build
import android.os.StatFs
import android.text.InputType
import android.util.TypedValue
import android.view.Gravity
import android.view.WindowManager
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import java.io.File
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import org.json.JSONObject

class MainActivity : Activity() {
    private lateinit var store: SecureBotStore
    private lateinit var content: LinearLayout
    private var sharedText: String? = null
    private var pendingShare: String? = null
    private var rejectedShare = false

    companion object {
        internal const val MAX_SHARED_TEXT = 4096

        internal fun transferStatusMessage(status: String): String = when {
            status.endsWith("_music_unavailable") && status.startsWith("sent_") ->
                "Фото отправлено, но оригинальную музыку Instagram получить не удалось."
            status.startsWith("sent_") -> "Последняя передача подтверждена."
            status == "delivery_uncertain" ->
                "Отправка не подтверждена. Проверь Telegram перед повтором."
            status == "partial_send" ->
                "Часть сообщений могла быть отправлена. Проверь Telegram перед повтором."
            status == "download_text_limit" ->
                "Текст слишком длинный: отправка остановлена без обрезания."
            status == "download_size_limit" ->
                "Не удалось получить медиа в пределах 48 МиБ. Доступна отдельная ручная передача."
            status == "download_unsupported" -> "Эта ссылка не поддерживается."
            status == "download_unavailable" ->
                "Материал недоступен. Причина не установлена: возможны ограничения или вход в аккаунт."
            status == "send_size_limit" ->
                "Файл превышает допустимый размер для отправки в Telegram."
            status == "send_rejected" -> "Передача отклонена; файл не подтверждён."
            status == "invalid_download" -> "Файлы не прошли проверку безопасности."
            status == "service_unavailable" -> "Не удалось запустить фоновую передачу."
            status == "in_progress" ->
                "Передача запрошена, но результат ещё не подтверждён. Если она прервалась, проверь Telegram перед повтором."
            status == "blocked" -> "Отправка заблокирована настройками."
            status.startsWith("download_") -> "Не удалось скачать исходный материал."
            else -> "Последняя передача не завершена."
        }

        internal fun extractSharedText(intent: Intent?): String? {
            if (intent?.action != Intent.ACTION_SEND || intent.type != "text/plain") return null
            return try {
                intent.getCharSequenceExtra(Intent.EXTRA_TEXT)
                    ?.takeIf { it.length in 1..MAX_SHARED_TEXT && it.isNotBlank() }
                    ?.toString()
            } catch (_: RuntimeException) {
                // Invalid extras from other apps must not trigger transfers.
                null
            }
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        store = SecureBotStore(this)
        content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_VERTICAL
            val pad = (24 * resources.displayMetrics.density).toInt()
            setPadding(pad, pad, pad, pad)
        }
        setContentView(ScrollView(this).apply {
            isFillViewport = true
            addView(content)
        })
        acceptIntent(intent)
        if (savedInstanceState != null) pendingShare = null
        render()
    }

    override fun onResume() {
        super.onResume()
        dispatchShare()
        // Cancel persisted periodic checks from the previous version.
        TranslateLegacyJobs.cancel(this)
        // Returning from another app must show the latest worker result, not a stale success.
        // The unpaired screen may contain an unfinished token form: leave it intact.
        if (store.load() != null) {
            render()
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        acceptIntent(intent)
        dispatchShare()
        render()
    }

    private fun dispatchShare() {
        val shared = pendingShare ?: return
        pendingShare = null
        val paired = store.load() ?: return
        if (!store.isAutoSendEnabled()) return
        val intent = Intent(this, TransferService::class.java).apply {
            action = TransferService.ACTION_TRANSFER
            putExtra(TransferService.EXTRA_SHARED_TEXT, shared)
        }
        // Invalidate any previous successful status before the new transfer starts.
        // No automatic retry after a process kill: the outcome may be uncertain.
        getSharedPreferences(TransferService.STATUS_PREFS, MODE_PRIVATE)
            .edit().putString(TransferService.STATUS_KEY, "in_progress").apply()
        try {
            if (Build.VERSION.SDK_INT >= 26) startForegroundService(intent)
            else startService(intent)
        } catch (_: Exception) {
            getSharedPreferences(TransferService.STATUS_PREFS, MODE_PRIVATE)
                .edit().putString(TransferService.STATUS_KEY, "service_unavailable").apply()
        }
    }

    private fun acceptIntent(intent: Intent?) {
        sharedText = extractSharedText(intent)
        rejectedShare = intent?.action == Intent.ACTION_SEND && sharedText == null
        pendingShare = sharedText
    }

    private fun addText(value: String, sp: Float = 16f): TextView = TextView(this).also {
        it.text = value
        it.setTextSize(TypedValue.COMPLEX_UNIT_SP, sp)
        it.setPadding(0, 0, 0, (12 * resources.displayMetrics.density).toInt())
        content.addView(it)
    }

    private fun addButton(label: String, action: () -> Unit): Button = Button(this).also {
        it.text = label
        it.setOnClickListener { _ -> action() }
        content.addView(it)
    }

    private fun python(module: String, method: String, vararg args: Any): JSONObject {
        synchronized(Python::class.java) {
            if (!Python.isStarted()) Python.start(AndroidPlatform(applicationContext))
        }
        return JSONObject(Python.getInstance().getModule(module).callAttr(method, *args).toString())
    }

    private fun prepareManualVideo() {
        val source = sharedText ?: return
        if (store.isAutoSendEnabled()) {
            render("Сначала отключи автоотправку, чтобы не запускать две передачи.")
            return
        }
        val storage = File(filesDir, "manual-share")
        if ((!storage.isDirectory && !storage.mkdirs())
            || StatFs(filesDir.absolutePath).availableBytes < 256L * 1024L * 1024L) {
            render("Для подготовки требуется не менее 256 МиБ свободного места.")
            return
        }
        runNetwork("Подготовка видео для ручной отправки (до 192 МиБ)…") {
            val quickjs = File(applicationInfo.nativeLibraryDir, "libqjs.so")
            val runtime = if (quickjs.isFile && quickjs.canExecute()) {
                quickjs.absolutePath
            } else ""
            val reply = python(
                "mediarelay_download", "download_manual_video",
                source, storage.canonicalPath, runtime
            )
            when (reply.optString("status")) {
                "ready" -> "Файл подготовлен. Выбери приложение и получателя вручную."
                "already_prepared" ->
                    "Сначала заверши отправку или удали ранее подготовленный файл."
                "size_limit" -> "Нет доступной версии видео в пределах 192 МиБ."
                "unsupported" -> "Этот источник видео не поддерживается."
                else -> "Не удалось подготовить видео для ручной отправки."
            }
        }
    }

    private fun renderManualShareControls() {
        val prepared = ManualShare.preparedVideo(filesDir)
        if (prepared != null) {
            addText("Подготовлено видео: ${(prepared.length() + 1048575L) / 1048576L} МиБ.")
            addText("Файл сохранится до ручного удаления. Удали его после завершения передачи получателю.")
            addButton("Выбрать приложение для ручной отправки") {
                val current = ManualShare.preparedVideo(filesDir)
                if (current == null) {
                    render("Подготовленный файл больше недоступен.")
                    return@addButton
                }
                try {
                    val send = ManualShare.shareIntent(this, current)
                    val chooser = Intent.createChooser(send, "Передать файл вручную")
                    chooser.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                    startActivity(chooser)
                } catch (_: Exception) {
                    render("Не удалось открыть системное меню «Поделиться».")
                }
            }
            addButton("Удалить подготовленный файл") {
                AlertDialog.Builder(this)
                    .setTitle("Удалить подготовленное видео?")
                    .setMessage("Убедись, что получатель уже сохранил файл. Удаление может прервать передачу.")
                    .setNegativeButton("Отмена", null)
                    .setPositiveButton("Удалить") { _, _ ->
                        val removed = ManualShare.deletePrepared(filesDir)
                        render(if (removed) "Файл удалён." else "Не удалось удалить файл.")
                    }.show()
            }
        } else if (ManualShare.hasStoredData(filesDir)) {
            addText("Предыдущая подготовка прервана или файл повреждён.")
            addButton("Удалить остатки незавершённой подготовки") {
                AlertDialog.Builder(this)
                    .setTitle("Очистить незавершённую подготовку?")
                    .setMessage("Будут удалены только файлы ручной подготовки MediaRelay.")
                    .setNegativeButton("Отмена", null)
                    .setPositiveButton("Удалить") { _, _ ->
                        val removed = ManualShare.deleteStored(filesDir)
                        render(if (removed) "Остатки удалены." else "Не удалось очистить остатки.")
                    }.show()
            }
        } else if (!sharedText.isNullOrBlank()) {
            addButton("Подготовить видео для ручной отправки (до 192 МиБ)") {
                prepareManualVideo()
            }
        }
    }

    private fun renderTranslateControls() {
        addText("Автоматический перевод текста постов на русский с помощью Google Translate (ML Kit). " +
            "Перевод выполняется на телефоне, без платного API, и может быть неточным.")
        addText(if (store.isTranslateEnabled()) {
            "Автоперевод включён: нерусский текст отправляется сразу переведённым. " +
                "При ошибке отправляется оригинал с пометкой. " +
                "Для первой загрузки языковой модели нужен Wi-Fi. " +
                "Команда /translate остаётся доступной для повторной попытки в течение 60 секунд."
        } else {
            "Автоперевод выключен: отправляется оригинальный текст."
        })
        if (store.isTranslateEnabled()) {
            if (store.loadLastPostText() == null) {
                addText("Текста пока нет. Отправь через MediaRelay новый пост с текстом: " +
                    "уже отправленные ботом старые сообщения Telegram прочитать нельзя.")
            }
            val explanation = when (store.translateStatus()) {
                "translated" -> "последний перевод отправлен."
                "no_commands" -> "новых команд нет."
                "already_russian" -> "последний текст уже на русском."
                "no_text" -> "последнего текста нет."
                "language_unknown" -> "язык не определён."
                "model_unavailable" -> "модель перевода пока недоступна; требуется Wi-Fi."
                "send_uncertain" -> "доставка ответа не подтверждена; проверь Telegram."
                "send_rejected" -> "Telegram отклонил сообщение."
                "network_failure" -> "ошибка проверки Telegram."
                else -> "ещё не проверялось."
            }
            addText("Результат последнего перевода: $explanation")
            addButton("Проверить /translate сейчас") {
                runNetwork("Проверка новых команд…") {
                    when (val status = TranslateCommandProcessor.poll(applicationContext)) {
                        "translated" -> "Перевод отправлен в Telegram."
                        "no_commands" -> "Новых команд /translate нет."
                        "already_russian" -> "Последний текст уже на русском."
                        "no_text" -> "Нет сохранённого текста. Поделись новым постом."
                        "model_unavailable" -> "Нужен Wi-Fi для первой загрузки модели."
                        "language_unknown" -> "Не удалось определить язык текста."
                        "send_uncertain" -> "Отправка не подтверждена — проверь Telegram."
                        "busy" -> "Проверка уже выполняется."
                        else -> "Результат проверки: $status"
                    }
                }
            }
            addButton("Добавить /t и /translate в меню Telegram") {
                runNetwork("Регистрация и проверка команд Telegram…") {
                    // Only an owner action can alter bot command metadata.
                    // The bot token stays in Android Keystore-backed storage.
                    val paired = store.load()
                    if (paired == null || !store.isTranslateEnabled()) {
                        "Сначала подключи своего бота и включи /translate."
                    } else {
                        val reply = python("mediarelay_telegram",
                            "setup_private_translate_menu", paired.token, paired.chatId)
                        if (reply.optString("status") == "configured"
                            && reply.optBoolean("verified")) {
                            "Telegram подтвердил /t и /translate в меню. Если кнопки не видно, открой чат бота заново и введи /."
                        } else {
                            "Не удалось обновить меню. Повтори попытку."
                        }
                    }
                }
            }
            addButton("Выключить автоперевод") {
                TranslateLegacyJobs.cancel(this)
                store.setTranslateEnabled(false)
                render("Автоперевод выключен.")
            }
        } else {
            addButton("Включить автоперевод на русский") {
                AlertDialog.Builder(this)
                    .setTitle("Включить автоматический перевод?")
                    .setMessage(
                        "При отправке поста MediaRelay сразу переведёт нерусский текст на русский " +
                        "и отправит перевод вместо оригинала. При ошибке отправит исходный текст с пометкой. " +
                        "Языковые модели Google ML Kit впервые загружаются по Wi-Fi. " +
                        "Сам перевод выполняется локально на телефоне."
                    )
                    .setNegativeButton("Отмена", null)
                    .setPositiveButton("Включить") { _, _ ->
                        store.setTranslateEnabled(true)
                        TranslateLegacyJobs.cancel(this)
                        render("Автоперевод включён. Следующий пост с нерусским текстом будет переведён перед отправкой.")
                    }.show()
            }
        }
    }

    private fun render(message: String? = null) {
        if (isFinishing || isDestroyed) return
        content.removeAllViews()
        addText("MediaRelay", 28f)
        message?.let { addText(it) }
        if (rejectedShare) {
            addText("Ссылка не принята: используй «Поделиться» с текстом до 4096 символов.")
        }
        renderManualShareControls()
        val paired = store.load()
        if (paired != null) {
            addText("Подключён бот @${paired.username}. Получатель — подтверждённый личный чат.")
            if (!sharedText.isNullOrBlank()) {
                addText(
                    if (store.isAutoSendEnabled()) {
                        "Ссылка получена. Результат фоновой отправки указан ниже."
                    } else {
                        "Ссылка получена, но автоотправка выключена."
                    }
                )
            } else {
                addText("Для отправки выбери MediaRelay в меню «Поделиться».")
            }
            val lastResult = getSharedPreferences(TransferService.STATUS_PREFS, MODE_PRIVATE)
                .getString(TransferService.STATUS_KEY, null)
            if (lastResult != null) {
                addText(transferStatusMessage(lastResult))
            }
            if (store.isAutoSendEnabled()) {
                addText("Автоотправка разрешена только в подтверждённый личный чат.")
                addButton("Отключить автоотправку") {
                    store.setAutoSendEnabled(false)
                    render("Автоотправка отключена.")
                }
            } else {
                addText("Автоотправка выключена. Никакие ссылки не будут отправлены.")
                addButton("Разрешить автоотправку") {
                    AlertDialog.Builder(this)
                        .setTitle("Разрешить отправку?")
                        .setMessage("Файлы будут отправляться только в личный чат бота @${paired.username} после того, как ты сам выберешь MediaRelay в меню «Поделиться».")
                        .setNegativeButton("Отмена", null)
                        .setPositiveButton("Разрешить") { _, _ ->
                            store.setAutoSendEnabled(true)
                            render("Автоотправка разрешена.")
                        }.show()
                }
            }
            renderTranslateControls()
            addText(if (InstagramSession.hasSession()) {
                "Instagram: сессия входа обнаружена. Доступность Reels зависит от Instagram."
            } else {
                "Instagram: для большинства Reels требуется отдельный вход в MediaRelay."
            })
            addButton("Войти в Instagram") {
                startActivity(Intent(this, InstagramLoginActivity::class.java))
            }
            if (InstagramSession.hasSession()) {
                addButton("Выйти из Instagram в MediaRelay") {
                    AlertDialog.Builder(this)
                        .setTitle("Удалить сессию Instagram?")
                        .setMessage("Будут удалены только cookies встроенного браузера MediaRelay. Приложение Instagram останется нетронутым.")
                        .setNegativeButton("Отмена", null)
                        .setPositiveButton("Выйти") { _, _ ->
                            InstagramSession.clear { runOnUiThread { render("Сессия удалена.") } }
                        }.show()
                }
            }
            addButton("Отключить бота") {
                AlertDialog.Builder(this)
                    .setTitle("Отключить Telegram-бота?")
                    .setMessage("Удалить сохранённый токен и подтверждённый получатель?")
                    .setNegativeButton("Отмена", null)
                    .setPositiveButton("Отключить") { _, _ ->
                        TranslateLegacyJobs.cancel(this)
                        store.clear()
                        render("Настройки удалены.")
                    }.show()
            }
            return
        }

        if (!sharedText.isNullOrBlank()) {
            addText("Ссылка получена, но получатель Telegram ещё не подтверждён. Отправка отключена.")
        }

        val pending = store.loadPending()
        if (pending != null) {
            addText("Бот @${pending.username} проверен. Подтверди личный чат командой /start в Telegram.")
            addText("Сопряжение действительно 15 минут.")
            addButton("Открыть бота в Telegram") {
                val url = Uri.parse("https://t.me/${pending.username}?start=${pending.nonce}")
                startActivity(Intent(Intent.ACTION_VIEW, url))
            }
            addButton("Проверить подтверждение") {
                val latest = store.loadPending() ?: return@addButton
                runNetwork("Проверка подтверждения…") {
                    val reply = python(
                        "mediarelay_pairing", "finish_pairing",
                        latest.token, latest.nonce, latest.createdAt
                    )
                    when (reply.optString("status")) {
                        "verified" -> {
                            store.save(PairedBot(latest.token, reply.getLong("chat_id"), latest.username))
                            store.clearPending()
                            "Личный чат подтверждён. Никаких сообщений не отправлено."
                        }
                        "not_found" -> "Команда /start ещё не найдена. Открой бот и нажми Start."
                        "expired" -> {
                            store.clearPending()
                            "Время сопряжения истекло. Введи токен заново."
                        }
                        "webhook_conflict" -> "У бота уже настроен webhook. Нужен отдельный бот."
                        else -> "Не удалось проверить чат. Попробуй позже."
                    }
                }
            }
            addButton("Отменить сопряжение") {
                store.clearPending()
                render()
            }
            return
        }

        addText("Для начала создай личного бота в Telegram через BotFather и вставь его токен здесь. Токен будет сохранён только в зашифрованном виде.")
        val tokenInput = EditText(this).apply {
            hint = "Токен BotFather"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
            isSingleLine = true
        }
        content.addView(tokenInput)
        addButton("Проверить бота") {
            val token = tokenInput.text.toString().trim()
            tokenInput.text.clear()
            runNetwork("Проверка бота…") {
                val reply = python("mediarelay_pairing", "begin_pairing", token)
                when (reply.optString("status")) {
                    "await_start" -> {
                        store.savePending(
                            PendingBot(token, reply.getString("username"),
                                reply.getString("nonce"), reply.getLong("created_at"))
                        )
                        "Бот проверен. Теперь подтвердите личный чат."
                    }
                    "webhook_conflict" -> "У бота уже настроен webhook. Нужен отдельный бот."
                    "invalid_token", "invalid_bot", "telegram_rejected" ->
                        "Неверный или недействительный токен."
                    else -> "Не удалось связаться с Telegram. Попробуй ещё раз."
                }
            }
        }
    }

    private fun runNetwork(workingMessage: String, operation: () -> String) {
        content.removeAllViews()
        addText("MediaRelay", 28f)
        addText(workingMessage)
        Thread {
            val answer = try {
                operation()
            } catch (_: Exception) {
                "Операция не завершена. Проверь подключение и повтори попытку."
            }
            runOnUiThread { render(answer) }
        }.start()
    }
}
