package kr.seatmate.app.radio

import android.content.Context
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.media.MediaPlayer
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import kr.seatmate.app.vehicle.VehicleEvent
import kr.seatmate.app.vehicle.VehicleState
import java.io.File
import java.util.ArrayDeque
import java.util.Locale
import java.util.UUID

/**
 * Playback runs on the vehicle. The server only plans and supplies audio; local RadioPolicyState
 * decides whether it is safe to play. All MediaPlayer and policy state is mutated on the main thread.
 */
class VehicleRadioController(
    context: Context,
    private val onStatus: (String) -> Unit,
) {
    private val app = context.applicationContext
    private val main = Handler(Looper.getMainLooper())
    private val audioManager = app.getSystemService(Context.AUDIO_SERVICE) as AudioManager
    private val queue = ArrayDeque<RadioClip>()
    private val relevantEvents = setOf(
        "ROUTE_STARTED", "ROUTE_ENDED", "ARRIVING_SOON", "TRAFFIC_AHEAD", "RAIN_STARTED",
        "RAIN_STOPPED", "PASSENGER_BOARDED", "PASSENGER_LEFT", "BRANCH_AHEAD",
        "LOW_ENERGY", "LONG_DRIVE"
    )
    private val focusListener = AudioManager.OnAudioFocusChangeListener { change ->
        main.post {
            when (change) {
                AudioManager.AUDIOFOCUS_GAIN -> { hasFocus = true; applyPolicy() }
                AudioManager.AUDIOFOCUS_LOSS, AudioManager.AUDIOFOCUS_LOSS_TRANSIENT,
                AudioManager.AUDIOFOCUS_LOSS_TRANSIENT_CAN_DUCK -> {
                    hasFocus = false
                    pauseAudio()
                }
            }
        }
    }
    private val focusRequest = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN)
        .setAudioAttributes(
            AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA)
                .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build()
        )
        .setOnAudioFocusChangeListener(focusListener)
        .build()

    private var policy = RadioPolicyState()
    private var state = VehicleState()
    @Volatile private var active = false
    @Volatile private var positionSnapshot = 0.0
    private var generation = 0
    private var api: RadioApi? = null
    private var tripId: String? = null
    private var current: RadioClip? = null
    private var player: MediaPlayer? = null
    private var prepared = false
    private var mediaFile: File? = null
    private var tts: TextToSpeech? = null
    private var ttsReady = false
    private var ttsSpeaking = false
    private var ttsUtteranceKey: String? = null
    private var ttsStartedAt = 0L
    private var hasFocus = false
    private var completedSec = 0.0
    private var serverDone = false
    private var lastTrafficSentAt = 0L
    private var heldSince: Long? = null
    private var speechMuted = false
    private var reportedRule: RadioRule? = null

    private val ticker = object : Runnable {
        override fun run() {
            if (!active) return
            updatePosition()
            val hold = heldSince
            if (hold != null && current?.kind == RadioKind.SPEECH &&
                SystemClock.elapsedRealtime() - hold >= 60_000) {
                finishClip("멘트 대기 60초 초과: 건너뜀")
            } else {
                applyPolicy()
            }
            main.postDelayed(this, 500L)
        }
    }

    fun onVehicle(next: VehicleState) {
        state = next
        policy = policy.onVehicle(next, SystemClock.elapsedRealtime())
        applyPolicy()
    }

    fun onEvent(event: VehicleEvent) {
        policy = policy.onEvent(event)
        applyPolicy()
        if (!active || event.type.name !in relevantEvents) return
        if (event.type.name == "TRAFFIC_AHEAD") {
            val now = SystemClock.elapsedRealtime()
            if (now - lastTrafficSentAt < 60_000L) return
            lastTrafficSentAt = now
        }
        val client = api ?: return
        val trip = tripId ?: return
        val position = positionSnapshot
        Thread {
            try {
                client.event(trip, event.type.name, event.state, position)
            } catch (_: Exception) {
                main.post { if (active) status("차량 이벤트 전송 지연 · 재생은 유지") }
            }
        }.start()
    }

    fun start(baseUrl: String, token: String, topics: List<String>, dj: String) {
        stop()
        val client = try { RadioApi(baseUrl, token) } catch (error: Exception) {
            status(error.message ?: "서버 URL이 올바르지 않습니다")
            return
        }
        val id = UUID.randomUUID().toString()
        generation++
        val expected = generation
        api = client
        tripId = id
        active = true
        completedSec = 0.0
        positionSnapshot = 0.0
        serverDone = false
        policy = policy.onCommand(RadioCommand.ON)
        status("서버에 방송 요청 중")
        main.post(ticker)
        Thread {
            try {
                client.start(id, topics, dj, state)
                main.post { if (active && generation == expected) status("방송 준비 완료 · 음성 수신 중") }
                var after: String? = null
                while (active && generation == expected) {
                    try {
                        val response = client.segments(id, after, positionSnapshot)
                        after = response.after
                        main.post {
                            if (active && generation == expected) {
                                response.clips.forEach { queue.addLast(it) }
                                serverDone = response.done
                                nextClip()
                            }
                        }
                        if (response.done) break
                        Thread.sleep(response.retrySec * 1000L)
                    } catch (interrupted: InterruptedException) {
                        break
                    } catch (error: Exception) {
                        main.post { if (active && generation == expected) status("재연결 중: " + (error.message ?: "네트워크 오류")) }
                        Thread.sleep(3_000)
                    }
                }
            } catch (error: Exception) {
                main.post {
                    if (active && generation == expected) {
                        status("방송 시작 실패: " + (error.message ?: "연결 오류"))
                        stop()
                    }
                }
            }
        }.start()
    }

    fun skip() {
        if (!active) return
        finishClip("건너뜀")
    }

    fun stop() {
        val oldApi = api
        val oldId = tripId
        active = false
        generation++
        main.removeCallbacks(ticker)
        policy = policy.onCommand(RadioCommand.OFF)
        queue.clear()
        clearAudio()
        current = null
        serverDone = false
        completedSec = 0.0
        positionSnapshot = 0.0
        reportedRule = null
        audioManager.abandonAudioFocusRequest(focusRequest)
        hasFocus = false
        api = null
        tripId = null
        if (oldApi != null && oldId != null) {
            Thread { try { oldApi.end(oldId) } catch (_: Exception) {} }.start()
        }
        status("라디오 중단")
    }

    fun release() {
        stop()
        tts?.shutdown()
        tts = null
    }

    private fun nextClip() {
        if (!active || current != null) return
        if (queue.isEmpty()) {
            if (serverDone) {
                status("방송 종료")
                stop()
            }
            return
        }
        val clip = queue.removeFirst()
        current = clip
        heldSince = null
        speechMuted = false
        reportedRule = null
        status(clip.label + " 재생 준비")
        if (clip.url == null) {
            speakFallback(clip)
            return
        }
        val client = api ?: return
        val expected = generation
        Thread {
            try {
                val file = client.download(clip.url, app.cacheDir)
                main.post {
                    if (!active || generation != expected || current !== clip) {
                        file.delete()
                    } else {
                        playFile(file)
                    }
                }
            } catch (error: Exception) {
                main.post {
                    if (active && generation == expected && current === clip) {
                        status("음성 파일 오류 · 온디바이스 음성 대체")
                        if (clip.text.isNotBlank()) speakFallback(clip) else finishClip("파일 재생 건너뜀")
                    }
                }
            }
        }.start()
    }

    private fun playFile(file: File) {
        mediaFile = file
        try {
            player = MediaPlayer().apply {
                setAudioAttributes(
                    AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA)
                        .setContentType(if (current?.kind == RadioKind.SONG) AudioAttributes.CONTENT_TYPE_MUSIC else AudioAttributes.CONTENT_TYPE_SPEECH)
                        .build()
                )
                setDataSource(file.absolutePath)
                setOnPreparedListener {
                    prepared = true
                    applyPolicy()
                }
                setOnCompletionListener { finishClip("재생 완료") }
                setOnErrorListener { _, _, _ ->
                    finishClip("미디어 오류: 다음 조각으로 이동")
                    true
                }
                prepareAsync()
            }
        } catch (_: Exception) {
            finishClip("오디오 준비 실패")
        }
    }

    private fun speakFallback(clip: RadioClip) {
        if (clip.text.isBlank()) {
            finishClip("음성 없는 조각 제외")
            return
        }
        if (tts == null) {
            tts = TextToSpeech(app) { result ->
                main.post {
                    ttsReady = result == TextToSpeech.SUCCESS
                    if (ttsReady) {
                        tts?.language = Locale.KOREAN
                        tts?.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                            override fun onStart(utteranceId: String?) {}
                            override fun onDone(utteranceId: String?) {
                                main.post { if (utteranceId == ttsUtteranceKey && ttsSpeaking) finishClip("음성 완료") }
                            }
                            @Deprecated("Deprecated in Java")
                            override fun onError(utteranceId: String?) {
                                main.post { if (utteranceId == ttsUtteranceKey && ttsSpeaking) finishClip("TTS 오류") }
                            }
                        })
                        applyPolicy()
                    } else if (active) finishClip("기기 한국어 TTS 미지원")
                }
            }
        }
        applyPolicy()
    }

    private fun applyPolicy() {
        if (!active) return
        val clip = current ?: return
        val decision = policy.decide(clip.kind, SystemClock.elapsedRealtime())
        if (reportedRule != decision.rule) {
            reportedRule = decision.rule
            if (!decision.playable) status("차량 안전 정책: " + decision.rule.name)
        }
        when (decision.action) {
            RadioAction.PLAY -> {
                if (!hasFocus) {
                    hasFocus = audioManager.requestAudioFocus(focusRequest) == AudioManager.AUDIOFOCUS_REQUEST_GRANTED
                    if (!hasFocus) return
                }
                heldSince = null
                if (speechMuted && clip.kind == RadioKind.SPEECH) {
                    finishClip("안전 중단 이후 멘트 건너뜀")
                    return
                }
                if (prepared) {
                    try { if (player?.isPlaying == false) player?.start() } catch (_: Exception) { finishClip("재생 실패") }
                } else if (clip.url == null && ttsReady && !ttsSpeaking) {
                    ttsSpeaking = true
                    ttsStartedAt = SystemClock.elapsedRealtime()
                    ttsUtteranceKey = UUID.randomUUID().toString()
                    tts?.speak(clip.text, TextToSpeech.QUEUE_FLUSH, null, ttsUtteranceKey)
                }
            }
            RadioAction.HOLD -> {
                if (heldSince == null) heldSince = SystemClock.elapsedRealtime()
                pauseAudio()
            }
            RadioAction.MUTE -> {
                if (clip.kind == RadioKind.SPEECH) speechMuted = true
                pauseAudio()
            }
            RadioAction.SKIP -> finishClip("건너뜀")
            RadioAction.OFF_AIR -> stop()
        }
    }

    private fun pauseAudio() {
        updatePosition()
        try { if (player?.isPlaying == true) player?.pause() } catch (_: Exception) {}
        if (ttsSpeaking) {
            completedSec += (SystemClock.elapsedRealtime() - ttsStartedAt).coerceAtLeast(0) / 1000.0
            ttsSpeaking = false
            tts?.stop()
        }
    }

    private fun updatePosition() {
        val mediaSec = try { (player?.currentPosition ?: 0).coerceAtLeast(0) / 1000.0 } catch (_: Exception) { 0.0 }
        val speechSec = if (ttsSpeaking) (SystemClock.elapsedRealtime() - ttsStartedAt).coerceAtLeast(0) / 1000.0 else 0.0
        positionSnapshot = (completedSec + mediaSec + speechSec).coerceIn(0.0, 86_400.0)
    }

    private fun finishClip(message: String) {
        if (current == null) return
        updatePosition()
        completedSec = positionSnapshot
        clearAudio()
        current = null
        heldSince = null
        reportedRule = null
        status(message)
        nextClip()
    }

    private fun clearAudio() {
        ttsSpeaking = false
        ttsUtteranceKey = null
        tts?.stop()
        player?.run {
            try { stop() } catch (_: Exception) {}
            release()
        }
        player = null
        prepared = false
        mediaFile?.delete()
        mediaFile = null
    }

    private fun status(message: String) {
        if (Looper.myLooper() == Looper.getMainLooper()) onStatus(message)
        else main.post { onStatus(message) }
    }
}
