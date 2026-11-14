package kr.seatmate.app

import android.os.Bundle
import android.os.SystemClock
import android.util.Log
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Button
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import kr.seatmate.app.radio.VehicleRadioController
import kr.seatmate.app.vehicle.Gear
import kr.seatmate.app.vehicle.Jam
import kr.seatmate.app.vehicle.Maneuver
import kr.seatmate.app.vehicle.RouteAhead
import kr.seatmate.app.vehicle.MockVehicleSource
import kr.seatmate.app.vehicle.PleosVehicleSource
import kr.seatmate.app.vehicle.VehicleEventAdapter
import kr.seatmate.app.vehicle.VehicleSource
import kr.seatmate.app.vehicle.VehicleState

/**
 * A's vehicle-event debug screen: live [VehicleState], standard events, and a Mock switch.
 * C replaces the UI; keep the [VehicleSource] → [VehicleEventAdapter] wiring.
 * Events are also logged: `adb logcat -s SeatmateVehicle`.
 */
class MainActivity : ComponentActivity() {
    private val state = mutableStateOf(VehicleState())
    private val radioStatus = mutableStateOf("라디오 중단")
    private val radioServer = mutableStateOf("http://10.0.2.2:8000")
    private val radioToken = mutableStateOf("")
    private val radioTopic = mutableStateOf("일상")
    private val radioDuo = mutableStateOf(false)
    private val radio by lazy { VehicleRadioController(this) { msg -> radioStatus.value = msg } }
    private val log = mutableStateListOf<String>()
    private val useMock = mutableStateOf(false)
    private val mock = MockVehicleSource()
    private var source: VehicleSource? = null
    private val adapter = VehicleEventAdapter { event ->
        Log.i(TAG, "EVENT ${event.type} ${event.state}")
        log.add(0, "★ ${event.type}")
        radio.onEvent(event)
    }

    private val mockActions: List<Pair<String, (VehicleState) -> VehicleState>> = listOf(
        "조수석 착석" to { it.copy(passengerSeated = true) },
        "조수석 하차" to { it.copy(passengerSeated = false) },
        "문 열기" to { it.copy(passengerDoorOpen = true) },
        "문 닫기" to { it.copy(passengerDoorOpen = false) },
        "D · 60km/h" to { it.copy(gear = Gear.DRIVE, speedKmh = 60.0) },
        "정차" to { it.copy(speedKmh = 0.0) },
        "P" to { it.copy(gear = Gear.PARK, speedKmh = 0.0) },
        "방향지시등" to { it.copy(turnSignalOn = it.turnSignalOn != true) },
        "경고등" to { it.copy(warningActive = it.warningActive != true) },
        "회전 200m 앞" to { it.copy(nextTurnMeters = 200.0, remainingMin = 24, destination = "회사") },
        "회전 지남" to { it.copy(nextTurnMeters = 1_500.0) },
        "성수동 진입" to { it.copy(region = "서울특별시 성동구 성수동1가") },
        "경로 시작" to { it.copy(destination = "판교역", remainingMin = 30, remainingKm = 22.0, route = RouteAhead()) },
        "정체 발생" to { it.copy(route = (it.route ?: RouteAhead()).copy(jams = listOf(Jam("HEAVY", "경부고속도로", "양재IC", "판교IC", 1_200.0, 3_000.0, 12.0)), delayMin = 9)) },
        "휴게소 2km" to { it.copy(route = (it.route ?: RouteAhead()).copy(maneuvers = listOf(Maneuver("RESTAREA", "만남의광장휴게소", 2_000.0, true)))) },
        "도착 5분 전" to { it.copy(remainingMin = 5) },
        "도착" to { it.copy(destination = null, remainingMin = null, remainingKm = null, route = null, nextTurnMeters = null) },
        "연료 10%" to { it.copy(fuelPercent = 10) },
        "2시간 운전" to { it.copy(tripMin = 120) },
        "와이퍼" to { it.copy(wiperOn = it.wiperOn != true) },
    )

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        requestPermissions(arrayOf("android.car.permission.CAR_SPEED"), 0)
        switchSource(mock = false)
        setContent { MaterialTheme { Surface(Modifier.fillMaxSize()) { Screen() } } }
    }

    private fun switchSource(mock: Boolean) {
        source?.stop()
        useMock.value = mock
        source = (if (mock) this.mock else PleosVehicleSource(this)).also {
            it.start(
                onState = { s -> state.value = s; radio.onVehicle(s); adapter.update(s, SystemClock.elapsedRealtime()) },
                onStatus = { msg -> Log.i(TAG, msg); log.add(0, msg) },
            )
        }
    }

    @OptIn(ExperimentalLayoutApi::class)
    @Composable
    private fun Screen() {
        val s = state.value
        val canConfigure = s.gear == Gear.PARK || (s.speedKmh != null && s.speedKmh < 1.0)
        Column(
            Modifier.padding(24.dp).verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(12.dp)
        ) {
            Text("맞춤형 라디오", style = MaterialTheme.typography.headlineSmall)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                OutlinedTextField(
                    value = radioServer.value, onValueChange = { radioServer.value = it },
                    label = { Text("AI 서버 주소") }, singleLine = true, enabled = canConfigure, modifier = Modifier.weight(2f)
                )
                OutlinedTextField(
                    value = radioToken.value, onValueChange = { radioToken.value = it },
                    label = { Text("토큰") }, singleLine = true, enabled = canConfigure, modifier = Modifier.weight(1f),
                    visualTransformation = PasswordVisualTransformation()
                )
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                Text("주제 " + radioTopic.value)
                Button(onClick = {
                    val topics = listOf("일상", "직장", "연애", "자동차", "게임", "IT", "미스터리", "반려동물", "군대", "역사소설", "잡학")
                    val index = topics.indexOf(radioTopic.value)
                    radioTopic.value = topics[(index + 1).coerceAtLeast(0) % topics.size]
                }, enabled = canConfigure) { Text("주제 변경") }
                Text("2인 DJ")
                Switch(checked = radioDuo.value, onCheckedChange = { radioDuo.value = it }, enabled = canConfigure)
                Button(onClick = {
                    radio.start(
                        radioServer.value, radioToken.value, listOf(radioTopic.value),
                        if (radioDuo.value) "cheerful_duo" else "warm_counsel"
                    )
                }, enabled = canConfigure) { Text("라디오 시작") }
                Button(onClick = { radio.skip() }) { Text("건너뛰기") }
                Button(onClick = { radio.stop() }) { Text("종료") }
            }
            Text("재생 상태: " + radioStatus.value)
            if (!canConfigure) Text("주행 중에는 서버 설정·DJ·주제 변경을 제한합니다.")

            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Text("차량 상태 · Mock 시뮬레이션", style = MaterialTheme.typography.headlineSmall)
                Text("Mock")
                Switch(useMock.value, onCheckedChange = { switchSource(it) })
                if (!useMock.value) Button(onClick = { (source as? PleosVehicleSource)?.requestRoute("판교역", 37.3947, 127.1112) }) { Text("판교역 안내") }
            }
            Text(
                "조수석 착석 ${s.passengerSeated.mark()} · 조수석 문 열림 ${s.passengerDoorOpen.mark()} · " +
                    "속도 ${s.speedKmh?.let { "%.0f km/h".format(it) } ?: "?"} · 기어 ${s.gear} · " +
                    "방향지시등 ${s.turnSignalOn.mark()} · 경고등 ${s.warningActive.mark()} · 출처 ${s.source}\n" +
                    "다음 안내 ${s.nextTurnMeters?.let { "%.0f m".format(it) } ?: "-"} · 남은 시간 ${s.remainingMin ?: "-"}분 · " +
                    "목적지 ${s.destination ?: "-"} · 지역 ${s.region ?: "?"}\n" +
                    "탑승 ${s.occupants ?: "?"}명 · 연료 ${s.fuelPercent ?: "?"}% · 배터리 ${s.batteryPercent ?: "?"}% · " +
                    "주행가능 ${s.rangeKm?.let { "%.0f km".format(it) } ?: "?"} · 운전 ${s.tripMin ?: "?"}분 · " +
                    "와이퍼 ${s.wiperOn.mark()} · 실내 ${s.cabinTempC ?: "?"}℃ · 외기 ${s.outsideTempC ?: "?"}℃ · 모드 ${s.drivingMode ?: "?"} · 제한 ${s.speedLimitKmh ?: "-"}\n" +
                    "앞길 ${s.route?.maneuvers?.take(3)?.joinToString { "${it.description}(${it.distanceM.toInt()}m)" } ?: "-"} · " +
                    "정체 ${s.route?.jams?.size ?: "-"} · 사고·공사 ${s.route?.incidents?.size ?: "-"} · 주의 ${s.route?.cautions?.firstOrNull()?.kind ?: "-"}\n" +
                    "갈 수도 있는 곳 ${s.places.joinToString { "${it.name}${it.etaMin?.let { m -> " ${m}분" } ?: ""}" }.ifBlank { "-" }}",
            )
            if (useMock.value) FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                mockActions.forEach { (label, change) -> Button(onClick = { mock.update(change) }) { Text(label) } }
                // Two samples back to back = a fast speed drop.
                Button(onClick = { mock.update { it.copy(gear = Gear.DRIVE, speedKmh = 61.0) }; mock.update { it.copy(speedKmh = 20.0) } }) { Text("급제동") }
            }
            log.take(15).forEach { Text(it) }
        }
    }

    override fun onDestroy() {
        source?.stop()
        radio.release()
        super.onDestroy()
    }

    private fun Boolean?.mark() = when (this) { true -> "○"; false -> "✕"; null -> "?" }

    companion object { const val TAG = "SeatmateVehicle" }
}
