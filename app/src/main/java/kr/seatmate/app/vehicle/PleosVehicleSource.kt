package kr.seatmate.app.vehicle

import ai.pleos.playground.navi.data.CurrentLocationInfo
import ai.pleos.playground.navi.data.DestinationInfo
import ai.pleos.playground.navi.data.TBTInfo
import ai.pleos.playground.navi.helper.NaviHelper
import ai.pleos.playground.navi.helper.listener.NaviHelperEventListener
import ai.pleos.playground.vehicle.Vehicle
import ai.pleos.playground.vehicle.api.model.area.DoorArea
import ai.pleos.playground.vehicle.api.model.area.SeatArea
import ai.pleos.playground.vehicle.constant.area.DoorValue
import ai.pleos.playground.vehicle.constant.area.SeatValue
import ai.pleos.playground.vehicle.constant.area.TurnSignalValue
import ai.pleos.playground.vehicle.api.model.telltale.Telltales
import ai.pleos.playground.vehicle.constant.telltale.TelltaleState
import ai.pleos.playground.vehicle.constant.telltale.TelltaleType
import ai.pleos.playground.vehicle.listener.DoorPositionListener
import ai.pleos.playground.vehicle.listener.SeatOccupancyListener
import ai.pleos.playground.vehicle.listener.TelltaleInfoListener
import ai.pleos.playground.vehicle.listener.TurnSignalStateListener
import android.car.Car
import android.car.VehiclePropertyIds
import android.car.hardware.CarPropertyValue
import android.car.hardware.property.CarPropertyManager
import android.content.Context
import android.os.Handler
import android.os.Looper

/**
 * Real vehicle: Pleos Vehicle SDK for passenger seat, passenger door, turn signal and warning lamps;
 * AAOS CarPropertyManager for speed and gear (speed is not in the Pleos SDK);
 * NaviHelper for next turn, remaining time, destination and current address.
 * Every signal is capability-checked first; unsupported or failed signals stay `null`.
 */
class PleosVehicleSource(context: Context) : VehicleSource {
    private val context = context.applicationContext
    private val main = Handler(Looper.getMainLooper())
    private var vehicle: Vehicle? = null
    private var car: Car? = null
    private var navi: NaviHelper? = null
    private var state = VehicleState(source = "pleos")
    private var onState: ((VehicleState) -> Unit)? = null
    private var onStatus: (String) -> Unit = {}
    private var seatArea: SeatArea? = null
    private var doorArea: DoorArea? = null

    private fun set(change: VehicleState.() -> VehicleState) {
        main.post {
            val callback = onState ?: return@post
            state = state.change()
            callback(state)
        }
    }

    private fun status(message: String) {
        main.post { if (onState != null) onStatus(message) }
    }

    private val seatListener = object : SeatOccupancyListener {
        override fun onSeatOccupancyUpdated(occupied: Boolean?) = set { copy(passengerSeated = seated(occupied)) }
        override fun onFailed(e: Exception) { set { copy(passengerSeated = null) }; status("좌석 점유 수신 실패: ${e.message}") }
    }
    private val doorListener = object : DoorPositionListener {
        override fun onPositionUpdated(position: Int?) = set { copy(passengerDoorOpen = position?.let { it > 0 }) }
        override fun onFailed(e: Exception) { set { copy(passengerDoorOpen = null) }; status("도어 수신 실패: ${e.message}") }
    }
    private val turnListener = object : TurnSignalStateListener {
        override fun onTurnSignalStateUpdated(value: TurnSignalValue?) = set { copy(turnSignalOn = value?.let { it != TurnSignalValue.OFF }) }
        override fun onFailed(e: Exception) { set { copy(turnSignalOn = null) }; status("방향지시등 수신 실패: ${e.message}") }
    }
    private val telltaleListener = object : TelltaleInfoListener {
        override fun onTelltaleInfoUpdated(telltales: Telltales?) = set { copy(warningActive = telltales?.let(::warningActive)) }
        override fun onFailed(e: Exception) { set { copy(warningActive = null) }; status("경고등 수신 실패: ${e.message}") }
    }
    private val naviListener = object : NaviHelperEventListener {
        override fun onCurrentLocationInfo(info: CurrentLocationInfo) = set {
            val r = region(info.address) ?: region
            if (info.routeId.isBlank()) noRoute().copy(region = r) else copy(region = r)
        }
        override fun onDestinationInfo(info: DestinationInfo) = set {
            if (info.remainTime <= 0 || info.name.isBlank()) this else copy(destination = info.name, remainingMin = (info.remainTime + 59) / 60)
        }
        // TBT distance is metres from the current position to each instruction; the first is the next one.
        override fun onTBTInfo(tbtInfo: List<TBTInfo>) = set { copy(nextTurnMeters = tbtInfo.firstOrNull()?.distance?.takeIf { it.isFinite() && it >= 0 }) }
        override fun onRouteEnded() = set { noRoute() }
        override fun onRouteCancelled() = set { noRoute() }
    }
    private val naviPoll = object : Runnable {
        override fun run() {
            runCatching { navi?.run { getCurrentLocationInfo(); getDestinationInfo(); getTBTInfo() } }
            main.postDelayed(this, NAVI_POLL_MS)
        }
    }

    private fun VehicleState.noRoute() = copy(nextTurnMeters = null, remainingMin = null, destination = null)

    private val propertyCallback = object : CarPropertyManager.CarPropertyEventCallback {
        override fun onChangeEvent(value: CarPropertyValue<*>) {
            if (value.status != CarPropertyValue.STATUS_AVAILABLE) return
            when (value.propertyId) {
                // m/s, can be negative in reverse
                VehiclePropertyIds.PERF_VEHICLE_SPEED ->
                    set { copy(speedKmh = (value.value as? Float)?.let { kotlin.math.abs(it) * 3.6 }) }
                VehiclePropertyIds.GEAR_SELECTION -> set { copy(gear = aaosGear(value.value as? Int)) }
            }
        }
        override fun onErrorEvent(propertyId: Int, zone: Int) = set {
            if (propertyId == VehiclePropertyIds.PERF_VEHICLE_SPEED) copy(speedKmh = null) else copy(gear = Gear.UNKNOWN)
        }
    }

    override fun start(onState: (VehicleState) -> Unit, onStatus: (String) -> Unit) {
        this.onState = onState
        this.onStatus = onStatus
        onState(state)
        startPleos()
        startAaos()
        startNavi()
    }

    private fun startPleos() {
        val v = try {
            Vehicle(context).also { it.initialize() }
        } catch (e: Exception) {
            status("Pleos Vehicle SDK 초기화 실패: ${e.message}")
            return
        }
        vehicle = v
        val failed = { what: String -> { e: Exception -> status("$what 지원 확인 실패: ${e.message}") } }

        v.getSeat().checkSeatOccupancyCapabilities({ areas ->
            val area = areas.firstOrNull { SeatValue.ROW_1_RIGHT in it.values }
            status("좌석 점유 지원 좌석: ${areas.map { it.values.toList() }}")
            if (area == null) return@checkSeatOccupancyCapabilities
            seatArea = area
            v.getSeat().registerSeatOccupancy(area, seatListener)
            v.getSeat().getCurrentSeatOccupancy(area, { set { copy(passengerSeated = seated(it)) } }, {})
        }, failed("좌석 점유"))

        v.getDoor().checkDoorPositionCapabilities({ bounds ->
            val area = bounds.keys.firstOrNull { DoorValue.ROW_1_RIGHT in it.values }
            status("도어 위치 지원 도어: ${bounds.keys.map { it.values.toList() }}")
            if (area == null) return@checkDoorPositionCapabilities
            doorArea = area
            v.getDoor().registerDoorPosition(area, doorListener)
            v.getDoor().getCurrentDoorPosition(area, { p -> set { copy(passengerDoorOpen = p?.let { it > 0 }) } }, {})
        }, failed("도어 위치"))

        v.getTurnSignal().checkTurnSignalStateCapabilities({ config ->
            status("방향지시등 지원: $config")
            v.getTurnSignal().registerTurnSignalState(turnListener)
        }, failed("방향지시등"))

        v.getSafety().checkTelltalesCapabilities({ config ->
            status("경고등 지원: $config")
            v.getSafety().registerTelltales(telltaleListener)
        }, failed("경고등"))
    }

    private fun startNavi() {
        try {
            navi = NaviHelper(context).also { helper ->
                helper.initialize(
                    onConnected = { main.post {
                        if (onState == null) return@post
                        helper.addListener(naviListener)
                        status("내비게이션 연결됨")
                        naviPoll.run()
                    } },
                    onFailed = { e -> status("내비게이션 연결 실패: ${e.message}") },
                )
            }
        } catch (e: Exception) {
            status("내비게이션 사용 불가: ${e.message}")
        }
    }

    private fun startAaos() {
        try {
            val c = Car.createCar(context) ?: run { status("AAOS Car 연결 실패"); return }
            car = c
            val pm = c.getCarManager(Car.PROPERTY_SERVICE) as CarPropertyManager
            pm.registerCallback(propertyCallback, VehiclePropertyIds.GEAR_SELECTION, CarPropertyManager.SENSOR_RATE_ONCHANGE)
            pm.registerCallback(propertyCallback, VehiclePropertyIds.PERF_VEHICLE_SPEED, CarPropertyManager.SENSOR_RATE_NORMAL)
        } catch (e: SecurityException) {
            status("속도·기어 권한 없음 (CAR_SPEED·CAR_POWERTRAIN): ${e.message}")
        } catch (e: Throwable) { // NoClassDefFoundError on non-AAOS devices
            status("AAOS 속도·기어 사용 불가: ${e.message}")
        }
    }

    override fun stop() {
        onState = null
        main.removeCallbacksAndMessages(null)
        vehicle?.let { v ->
            runCatching { seatArea?.let { v.getSeat().unregisterSeatOccupancy(it, seatListener) } }
            runCatching { doorArea?.let { v.getDoor().unregisterDoorPosition(it, doorListener) } }
            runCatching { v.getTurnSignal().unregisterTurnSignalState(turnListener) }
            runCatching { v.getSafety().unregisterTelltales(telltaleListener) }
            runCatching { v.release() }
        }
        car?.let { c ->
            runCatching { (c.getCarManager(Car.PROPERTY_SERVICE) as CarPropertyManager).unregisterCallback(propertyCallback) }
            runCatching { c.disconnect() }
        }
        navi?.let { n -> runCatching { n.removeListener(naviListener) }; runCatching { n.release() } }
        vehicle = null
        car = null
        navi = null
    }

    companion object {
        /**
         * Calibration knob. Vehicle SDK 2.3.2 reports `occupied = (raw == 1)`, but raw AAOS
         * SEAT_OCCUPANCY is 1 = VACANT, 2 = OCCUPIED. Verified on the Pleos 2.1.0 emulator
         * (2026-11-04): Virtual Console "Occupied" -> SDK false. Flip to false if a real car
         * or a fixed SDK reports the right value.
         */
        const val SEAT_OCCUPANCY_INVERTED = true

        fun seated(sdkValue: Boolean?): Boolean? = sdkValue?.let { if (SEAT_OCCUPANCY_INVERTED) !it else it }

        const val NAVI_POLL_MS = 1_000L

        /** Lamps that mean "something is wrong right now". Feature indicators (LKA, ICC, lamps) are excluded. */
        val WARNING_TELLTALES = setOf(
            TelltaleType.MASTER_WARNING, TelltaleType.ABS, TelltaleType.ESC, TelltaleType.AIRBAG,
            TelltaleType.MDPS, TelltaleType.TPMS, TelltaleType.ENGINE_OIL_PRESSURE, TelltaleType.ENGINE_TEMPERATURE,
            TelltaleType.EV_SYSTEM, TelltaleType.POWER_DOWN, TelltaleType.LOW_VOLT_BATTERY, TelltaleType.H2_LEAK,
        )

        fun warningActive(telltales: Telltales): Boolean =
            telltales.telltales.any { it.type in WARNING_TELLTALES && it.state != TelltaleState.OFF }

        /** "서울특별시 성동구 성수동1가 685-1" -> "서울특별시 성동구 성수동1가": drop lot/road numbers, keep 3 levels. */
        fun region(address: String?): String? = address?.split(' ')
            ?.filter { it.isNotBlank() && !it.first().isDigit() && !(it.startsWith("산") && it.getOrNull(1)?.isDigit() == true) }
            ?.take(3)?.joinToString(" ")?.ifBlank { null }

        /** android.car.VehicleGear values. Manual gears 1..9 (16+) count as DRIVE. */
        fun aaosGear(value: Int?): Gear = when (value) {
            null, 0 -> Gear.UNKNOWN
            1 -> Gear.NEUTRAL
            2 -> Gear.REVERSE
            4 -> Gear.PARK
            else -> Gear.DRIVE
        }
    }
}
