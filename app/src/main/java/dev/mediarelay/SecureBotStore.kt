package dev.mediarelay

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import org.json.JSONObject
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

data class PairedBot(val token: String, val chatId: Long, val username: String)
data class PendingBot(val token: String, val username: String, val nonce: String, val createdAt: Long)

/**
 * Encrypts verified Telegram destination data using an Android Keystore AES-GCM key.
 * The key never leaves AndroidKeystore; preferences contain ciphertext only.
 * https://developer.android.com/reference/android/security/keystore/KeyGenParameterSpec
 */
class SecureBotStore(
    context: Context,
    private val keyAlias: String = "mediarelay_bot_v1",
    private val prefsName: String = "mediarelay_secrets"
) {
    private val prefs = context.applicationContext.getSharedPreferences(prefsName, Context.MODE_PRIVATE)

    private fun key(): SecretKey {
        val store = KeyStore.getInstance("AndroidKeyStore")
        store.load(null)
        val existing = store.getKey(keyAlias, null) as? SecretKey
        if (existing != null) return existing
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore").run {
            init(
                KeyGenParameterSpec.Builder(
                    keyAlias, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT
                ).setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                    .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                    .setKeySize(256)
                    .build()
            )
            generateKey()
        }
    }

    private fun encrypt(value: String): String {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, key())
        val iv = cipher.iv
        check(iv.size == 12) { "invalid_iv" }
        return Base64.encodeToString(
            iv + cipher.doFinal(value.toByteArray(Charsets.UTF_8)),
            Base64.NO_WRAP
        )
    }

    private fun decrypt(encoded: String): String? = try {
        val bytes = Base64.decode(encoded, Base64.NO_WRAP)
        if (bytes.size < 29) null
        else {
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, bytes.copyOfRange(0, 12)))
            String(cipher.doFinal(bytes.copyOfRange(12, bytes.size)), Charsets.UTF_8)
        }
    } catch (_: Exception) { null }

    @Synchronized
    fun savePending(bot: PendingBot) {
        require(Regex("[0-9]{5,20}:[A-Za-z0-9_-]{20,100}").matches(bot.token))
        require(Regex("[A-Za-z0-9_]{5,32}").matches(bot.username))
        require(Regex("[A-Za-z0-9_-]{16,64}").matches(bot.nonce))
        require(bot.createdAt > 0)
        val encoded = encrypt(
            JSONObject().put("token", bot.token).put("username", bot.username)
                .put("nonce", bot.nonce).put("created_at", bot.createdAt).toString()
        )
        check(prefs.edit().putString("pending", encoded).commit()) { "store_failed" }
    }

    @Synchronized
    fun loadPending(): PendingBot? {
        val raw = prefs.getString("pending", null) ?: return null
        return try {
            val data = JSONObject(decrypt(raw) ?: return null)
            val bot = PendingBot(data.getString("token"), data.getString("username"),
                data.getString("nonce"), data.getLong("created_at"))
            if (!Regex("[0-9]{5,20}:[A-Za-z0-9_-]{20,100}").matches(bot.token)
                || !Regex("[A-Za-z0-9_]{5,32}").matches(bot.username)
                || !Regex("[A-Za-z0-9_-]{16,64}").matches(bot.nonce)
                || bot.createdAt <= 0) null else bot
        } catch (_: Exception) { null }
    }

    @Synchronized
    fun clearPending() {
        check(prefs.edit().remove("pending").commit()) { "clear_failed" }
    }

    @Synchronized
    fun save(bot: PairedBot) {
        require(Regex("[0-9]{5,20}:[A-Za-z0-9_-]{20,100}").matches(bot.token)) { "invalid_token" }
        require(bot.chatId > 0) { "invalid_chat" }
        require(Regex("[A-Za-z0-9_]{5,32}").matches(bot.username)) { "invalid_username" }
        val payload = JSONObject().put("token", bot.token)
            .put("chat_id", bot.chatId).put("username", bot.username).toString()
        check(prefs.edit().putBoolean("auto_send", false)
            .putString("sealed", encrypt(payload))
            // A new pairing must not inherit text or command consent from
            // a different previous Telegram recipient.
            .remove("last_post_v1").remove("translate_enabled")
            .remove("translate_enabled_at").remove("translate_cursor")
            .remove("translate_status").commit()) { "store_failed" }
    }

    @Synchronized
    fun load(): PairedBot? {
        val encoded = prefs.getString("sealed", null) ?: return null
        return try {
            val data = JSONObject(decrypt(encoded) ?: return null)
            val bot = PairedBot(
                data.getString("token"), data.getLong("chat_id"), data.getString("username")
            )
            if (!Regex("[0-9]{5,20}:[A-Za-z0-9_-]{20,100}").matches(bot.token) ||
                bot.chatId <= 0 || !Regex("[A-Za-z0-9_]{5,32}").matches(bot.username)) null
            else bot
        } catch (_: Exception) {
            // Corrupted ciphertext or an unavailable Keystore key must never enable sending.
            null
        }
    }

    @Synchronized
    fun isAutoSendEnabled(): Boolean =
        prefs.getBoolean("auto_send", false) && load() != null

    @Synchronized
    fun setAutoSendEnabled(enabled: Boolean) {
        if (enabled) check(load() != null) { "not_paired" }
        check(prefs.edit().putBoolean("auto_send", enabled).commit()) { "store_failed" }
    }

    /**
     * Retain only the last completely delivered original post text.
     * Never store it in plaintext preferences or Android system logs.
     */
    @Synchronized
    fun saveLastPostText(text: String) {
        require(text.isNotBlank() && text.length <= 20480) { "invalid_last_text" }
        check(load() != null) { "not_paired" }
        check(prefs.edit().putString("last_post_v1", encrypt(text)).commit()) {
            "last_text_store_failed"
        }
    }

    @Synchronized
    fun loadLastPostText(): String? {
        if (load() == null) return null
        val sealed = prefs.getString("last_post_v1", null) ?: return null
        val text = decrypt(sealed) ?: return null
        return text.takeIf { it.isNotBlank() && it.length <= 20480 }
    }

    @Synchronized
    fun isTranslateEnabled(): Boolean =
        prefs.getBoolean("translate_enabled", false) && load() != null

    @Synchronized
    fun setTranslateEnabled(enabled: Boolean) {
        if (enabled) check(load() != null) { "not_paired" }
        val edit = prefs.edit().putBoolean("translate_enabled", enabled)
        if (enabled) {
            // Historical /start messages and old commands cannot trigger
            // responses when the feature is first enabled.
            edit.putLong("translate_enabled_at", System.currentTimeMillis() / 1000L)
                .putLong("translate_cursor", 0L)
        }
        check(edit.commit()) { "translate_settings_failed" }
    }

    @Synchronized
    fun translateEnabledAt(): Long = prefs.getLong("translate_enabled_at", Long.MAX_VALUE)

    @Synchronized
    fun translateCursor(): Long = prefs.getLong("translate_cursor", 0L).coerceAtLeast(0L)

    @Synchronized
    fun acknowledgeUpdate(updateId: Long) {
        require(updateId >= 0L && updateId < Long.MAX_VALUE)
        val next = updateId + 1L
        if (next > translateCursor()) {
            check(prefs.edit().putLong("translate_cursor", next).commit()) {
                "translate_cursor_failed"
            }
        }
    }

    @Synchronized
    fun translateStatus(): String = prefs.getString("translate_status", "not_checked")
        ?: "not_checked"

    @Synchronized
    fun setTranslateStatus(status: String) {
        require(Regex("[a-z_]{2,32}").matches(status))
        check(prefs.edit().putString("translate_status", status).commit())
    }

    @Synchronized
    fun clear() {
        check(prefs.edit()
            .remove("sealed").remove("pending").remove("auto_send")
            .remove("last_post_v1").remove("translate_enabled")
            .remove("translate_enabled_at").remove("translate_cursor")
            .remove("translate_status").commit()) { "clear_failed" }
        val store = KeyStore.getInstance("AndroidKeyStore")
        store.load(null)
        if (store.containsAlias(keyAlias)) store.deleteEntry(keyAlias)
    }
}
