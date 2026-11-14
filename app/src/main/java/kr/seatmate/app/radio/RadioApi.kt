package kr.seatmate.app.radio

import kr.seatmate.app.vehicle.VehicleState
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder

data class RadioClip(
    val segmentId: String,
    val kind: RadioKind,
    val label: String,
    val url: String?,
    val text: String = "",
)
data class RadioBatch(val clips: List<RadioClip>, val after: String?, val done: Boolean, val retrySec: Int)

fun vehicleForRadio(s: VehicleState): JSONObject = JSONObject().apply {
    put("gear", s.gear.name)
    put("source", s.source)
    s.speedKmh?.let { put("speedKmh", it) }
    s.remainingMin?.let { put("remainingMin", it) }
    s.remainingKm?.let { put("remainingKm", it) }
    s.destination?.let { put("destination", it.take(50)) }
    s.region?.let { put("region", it.take(50)) }
    s.occupants?.let { put("occupants", it) }
    s.wiperOn?.let { put("wiperOn", it) }
    s.batteryPercent?.let { put("batteryPercent", it) }
    s.fuelPercent?.let { put("fuelPercent", it) }
    s.tripMin?.let { put("tripMin", it) }
}

class RadioApi(base: String, private val token: String) {
    private val endpoint = base.trim().trimEnd('/')
    init {
        val url = URL(endpoint)
        require(url.protocol == "https" || (url.protocol == "http" && url.host in setOf("127.0.0.1", "localhost", "10.0.2.2"))) {
            "HTTPS 서버를 사용하세요. HTTP는 로컬 에뮬레이터에서만 허용합니다."
        }
        require(url.userInfo == null && url.query == null && url.ref == null)
    }

    fun start(tripId: String, topics: List<String>, dj: String, vehicle: VehicleState) {
        val body = JSONObject().put("tripId", tripId).put(
            "settings", JSONObject()
                .put("topics", JSONArray(topics))
                .put("dj", dj)
                .put("mix", "balanced")
        ).put("vehicle", vehicleForRadio(vehicle))
        json("POST", "/radio/start", body)
    }

    fun segments(tripId: String, after: String?, positionSec: Double): RadioBatch {
        val params = "?positionSec=" + positionSec.toString() +
            (if (after != null) "&after=" + URLEncoder.encode(after, "UTF-8") else "")
        val obj = json("GET", "/radio/" + tripId + "/segments" + params)
        val segments = obj.optJSONArray("segments") ?: JSONArray()
        val clips = mutableListOf<RadioClip>()
        var last = after
        for (i in 0 until segments.length()) {
            val segment = segments.getJSONObject(i)
            val id = segment.getString("id")
            last = id
            if (segment.optString("kind") == "song") {
                val song = segment.optJSONObject("song")
                if (song != null) {
                    clips.add(RadioClip(id, RadioKind.SONG, song.optString("title", "음악"), song.optString("audioUrl").takeIf { it.startsWith("/radio/audio/") }))
                }
            } else {
                val sentences = segment.optJSONArray("sentences") ?: JSONArray()
                for (j in 0 until sentences.length()) {
                    val line = sentences.getJSONObject(j)
                    val audio = line.optString("audioUrl").takeIf { it.startsWith("/radio/audio/") }
                    clips.add(RadioClip(id, RadioKind.SPEECH, segment.optString("kind", "DJ"), audio, line.optString("text")))
                }
            }
        }
        return RadioBatch(clips, last, obj.optBoolean("done"), obj.optInt("retryAfterSec", 2).coerceIn(1, 10))
    }

    fun event(tripId: String, eventType: String, vehicle: VehicleState, positionSec: Double) {
        json(
            "POST", "/radio/" + tripId + "/events?positionSec=" + positionSec,
            JSONObject().put("type", eventType).put("vehicle", vehicleForRadio(vehicle))
        )
    }

    fun end(tripId: String) {
        json("POST", "/radio/" + tripId + "/end", JSONObject())
    }

    fun download(relative: String, cacheDir: File): File {
        require(relative.matches(Regex("/radio/audio/[A-Za-z0-9_-]{1,64}\\.(wav|mp3)")))
        val file = File.createTempFile("radio-", ".audio", cacheDir)
        try {
            connection("GET", relative).useConnection { conn ->
                require(conn.responseCode in 200..299) { "오디오 HTTP " + conn.responseCode }
                var copied = 0L
                conn.inputStream.use { input ->
                    file.outputStream().use { output ->
                        val bytes = ByteArray(8192)
                        while (true) {
                            val count = input.read(bytes)
                            if (count < 0) break
                            copied += count
                            require(copied <= 30L * 1024 * 1024) { "오디오 파일 크기 초과" }
                            output.write(bytes, 0, count)
                        }
                    }
                }
            }
            return file
        } catch (error: Exception) {
            file.delete()
            throw error
        }
    }

    private fun json(method: String, path: String, body: JSONObject? = null): JSONObject =
        connection(method, path).useConnection { conn ->
            if (body != null) {
                conn.doOutput = true
                conn.setRequestProperty("Content-Type", "application/json; charset=utf-8")
                conn.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
            }
            val status = conn.responseCode
            require(status in 200..299) { "서버 응답 HTTP " + status }
            val result = conn.inputStream.bufferedReader().use { it.readText() }
            JSONObject(result)
        }

    private fun connection(method: String, path: String): HttpURLConnection {
        require(path.startsWith("/radio/") && !path.contains(".."))
        return (URL(endpoint + path).openConnection() as HttpURLConnection).apply {
            requestMethod = method
            connectTimeout = 8_000
            readTimeout = 15_000
            setRequestProperty("Accept", "application/json, audio/wav, audio/mpeg")
            if (token.isNotBlank()) setRequestProperty("Authorization", "Bearer " + token)
        }
    }

    private inline fun <T> HttpURLConnection.useConnection(block: (HttpURLConnection) -> T): T =
        try { block(this) } finally { disconnect() }
}
