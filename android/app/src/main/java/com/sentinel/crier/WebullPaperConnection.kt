package com.sentinel.crier

import java.net.URI
import javax.net.ssl.HttpsURLConnection
import org.json.JSONObject

internal object WebullPaperConnection {
    fun verify(base: String, token: String): String {
        val url = runCatching { URI(base) }.getOrNull()
        require(url != null && url.scheme == "https" && url.host != null &&
            url.userInfo == null && url.rawQuery == null && url.rawFragment == null &&
            url.normalize() == url && !url.rawPath.contains('%')) {
            "Enter the trusted HTTPS address for your Webull gateway."
        }
        require(token.length >= 32 && token.all { it.code in 33..126 }) {
            "Enter the access token issued by your Crier gateway."
        }
        val endpoint = URI(url.toString().trimEnd('/') + "/v1/connection?environment=sandbox")
        val connection = endpoint.toURL().openConnection() as HttpsURLConnection
        try {
            connection.instanceFollowRedirects = false
            connection.connectTimeout = 10_000
            connection.readTimeout = 20_000
            connection.setRequestProperty("Authorization", "Bearer $token")
            connection.setRequestProperty("Accept", "application/json")
            when (connection.responseCode) {
                200 -> Unit
                401, 403 -> error("Webull gateway rejected the Crier access token.")
                else -> error("Webull PaperTrade account verification is unavailable.")
            }
            val buffer = ByteArray(4097)
            val count = connection.inputStream.use { input ->
                var size = 0
                while (size < buffer.size) {
                    val read = input.read(buffer, size, buffer.size - size)
                    if (read < 0) break
                    size += read
                }
                size
            }
            require(count <= 4096) { "Invalid Webull gateway response." }
            val status = JSONObject(String(buffer, 0, count, Charsets.UTF_8))
            require(status.optString("state") == "connected" && status.optString("environment") == "sandbox") {
                "The gateway did not verify a PaperTrade account."
            }
            return when (status.optString("account_class")) {
                "INDIVIDUAL_CASH" -> "Webull PaperTrade connected · Individual Cash · Read-only"
                "INDIVIDUAL_MARGIN" -> "Webull PaperTrade connected · Individual Margin · Read-only"
                else -> error("The gateway did not verify an eligible Webull account.")
            }
        } finally {
            connection.disconnect()
        }
    }
}
