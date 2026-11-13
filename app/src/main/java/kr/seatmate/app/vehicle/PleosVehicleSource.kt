package kr.seatmate.app.vehicle

import ai.pleos.playground.navi.data.BookmarkInfo
import ai.pleos.playground.navi.data.CautionPoint
import ai.pleos.playground.navi.data.CurrentLocationInfo
import ai.pleos.playground.navi.data.DestinationArrivedInfo
import ai.pleos.playground.navi.data.DestinationInfo
import ai.pleos.playground.navi.data.RecentDestinationInfo
import ai.pleos.playground.navi.data.RouteInfo
import ai.pleos.playground.navi.data.RouteStateInfo
import ai.pleos.playground.navi.data.TBTInfo
import ai.pleos.playground.navi.data.TripInfo
import ai.pleos.playground.navi.data.TripRequest
import ai.pleos.playground.navi.data.WaypointInfo
import ai.pleos.playground.navi.helper.NaviHelper
import ai.pleos.playground.navi.helper.listener.NaviHelperEventListener
import ai.pleos.playground.vehicle.Vehicle
import ai.pleos.playground.vehicle.api.model.area.SeatArea
import ai.pleos.playground.vehicle.api.model.capability.CapabilityConfig
import ai.pleos.playground.vehicle.api.model.telltale.Telltales
import ai.pleos.playground.vehicle.constant.area.DoorValue
import ai.pleos.playground.vehicle.constant.area.SeatValue
import ai.pleos.playground.vehicle.constant.area.TurnSignalValue
import ai.pleos.playground.vehicle.constant.area.WindowValue
import ai.pleos.playground.vehicle.constant.control.DrivingModeType
import ai.pleos.playground.vehicle.constant.control.WiperState
import ai.pleos.playground.vehicle.constant.telltale.TelltaleState
import ai.pleos.playground.vehicle.constant.telltale.TelltaleType
import ai.pleos.playground.vehicle.listener.DistanceDrivenListener
import ai.pleos.playground.vehicle.listener.DoorPositionListener
import ai.pleos.playground.vehicle.listener.DrivingModeStateListener
import ai.pleos.playground.vehicle.listener.DrivingTimeListener
import ai.pleos.playground.vehicle.listener.EvBatteryStateOfChargeListener
import ai.pleos.playground.vehicle.listener.FuelPercentListener
import ai.pleos.playground.vehicle.listener.HvacTemperatureListener
import ai.pleos.playground.vehicle.listener.RangeRemainingListener
import ai.pleos.playground.vehicle.listener.SeatOccupancyListener
import ai.pleos.playground.vehicle.listener.TelltaleInfoListener
import ai.pleos.playground.vehicle.listener.TurnSignalStateListener
import ai.pleos.playground.vehicle.listener.WiperStateListener
import android.car.Car
import android.car.VehiclePropertyIds
import android.car.hardware.CarPropertyValue
import android.car.hardware.property.CarPropertyManager
import android.content.Context
import android.os.Handler
import android.os.Looper

/**
 * Real vehicle: Pleos Vehicle SDK (seats, doors, turn signal, warning lamps, fuel/battery, range,
 * trip computer, wiper, cabin temperature, driving mode); AAOS CarPropertyManager (speed, gear,
 * outside temperature); NaviHelper (route, turn-by-turn, traffic, cautions, waypoints, saved/recent
 * places with trip estimates). Signals are capability-checked where the SDK allows;
 * unsupported or failed signals stay `null`.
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
    /** Undo for every successful register; run on stop. */
    private val cleanups = mutableListOf<() -> Unit>()
    private val seats = mutableMapOf<SeatArea, Boolean?>()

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

    private fun failed(what: String, e: Exception, clear: VehicleState.() -> VehicleState) {
        set(clear)
        status("$what 수신 실패: ${e.message}")
    }

    /** Capability check, then register. [register] registers and returns its unregister. */
    private fun watch(
        what: String,
        check: ((CapabilityConfig) -> Unit, (Exception) -> Unit) -> Unit,
        register: () -> (() -> Unit),
    ) {
        runCatching {
            check({ config ->
                status("$what 지원: $config")
                runCatching { cleanups += register() }.onFailure { status("$what 등록 실패: ${it.message}") }
            }, { e -> status("$what 지원 확인 실패: ${e.message}") })
        }.onFailure { status("$what 사용 불가: ${it.message}") }
    }

    // ---------- Vehicle SDK listeners ----------

    private fun seatListener(area: SeatArea) = object : SeatOccupancyListener {
        override fun onSeatOccupancyUpdated(occupied: Boolean?) = seatChanged(area, seated(occupied))
        override fun onFailed(e: Exception) { seatChanged(area, null); status("좌석 점유 수신 실패: ${e.message}") }
    }

    private fun seatChanged(area: SeatArea, seated: Boolean?) = main.post {
        seats[area] = seated
        set {
            copy(
                passengerSeated = seats.entries.firstOrNull { SeatValue.ROW_1_RIGHT in it.key.values }?.value,
                occupants = if (seats.values.all { it == null }) null else seats.values.count { it == true },
            )
        }
    }.let {}

    private val doorListener = object : DoorPositionListener {
        override fun onPositionUpdated(position: Int?) = set { copy(passengerDoorOpen = position?.let { it > 0 }) }
        override fun onFailed(e: Exception) = failed("도어", e) { copy(passengerDoorOpen = null) }
    }
    private val turnListener = object : TurnSignalStateListener {
        override fun onTurnSignalStateUpdated(value: TurnSignalValue?) = set { copy(turnSignalOn = value?.let { it != TurnSignalValue.OFF }) }
        override fun onFailed(e: Exception) = failed("방향지시등", e) { copy(turnSignalOn = null) }
    }
    private val telltaleListener = object : TelltaleInfoListener {
        override fun onTelltaleInfoUpdated(telltales: Telltales?) = set { copy(warningActive = telltales?.let(::warningActive)) }
        override fun onFailed(e: Exception) = failed("경고등", e) { copy(warningActive = null) }
    }
    private val fuelListener = object : FuelPercentListener {
        override fun onFuelPercentUpdated(percent: Int?) = set { copy(fuelPercent = percent) }
        override fun onFailed(e: Exception) = failed("연료량", e) { copy(fuelPercent = null) }
    }
    private val socListener = object : EvBatteryStateOfChargeListener {
        override fun onEvBatteryStateOfChargeUpdated(percent: Int?) = set { copy(batteryPercent = percent) }
        override fun onFailed(e: Exception) = failed("배터리 잔량", e) { copy(batteryPercent = null) }
    }
    private val rangeListener = object : RangeRemainingListener {
        override fun onRangeRemainingChanged(value: Float?) = set { copy(rangeKm = value?.toDouble()?.times(RANGE_TO_KM)) }
        override fun onFailed(e: Exception) = failed("주행 가능 거리", e) { copy(rangeKm = null) }
    }
    private val tripTimeListener = object : DrivingTimeListener {
        override fun onDrivingTimeUpdated(value: Int?) = set { copy(tripMin = value?.let { it / TRIP_TIME_PER_MIN }) }
        override fun onFailed(e: Exception) = failed("주행 시간", e) { copy(tripMin = null) }
    }
    private val tripDistanceListener = object : DistanceDrivenListener {
        override fun onDistanceDrivenUpdated(value: Float?) = set { copy(tripKm = value?.toDouble()) }
        override fun onFailed(e: Exception) = failed("주행 거리", e) { copy(tripKm = null) }
    }
    private val wiperListener = object : WiperStateListener {
        // ponytail: OTHER (intermittent/auto?) counts as off; check on a real car.
        override fun onWiperStateUpdated(value: WiperState?) = set { copy(wiperOn = value?.let { it == WiperState.ON }) }
        override fun onFailed(e: Exception) = failed("와이퍼", e) { copy(wiperOn = null) }
    }
    private val cabinTempListener = object : HvacTemperatureListener {
        override fun onHvacTemperatureUpdated(value: Float?) = set { copy(cabinTempC = value) }
        override fun onFailed(e: Exception) = failed("실내 온도", e) { copy(cabinTempC = null) }
    }
    private val driveModeListener = object : DrivingModeStateListener {
        override fun onDrivingModeStateUpdated(value: DrivingModeType?) = set { copy(drivingMode = value?.name) }
        override fun onFailed(e: Exception) = failed("주행 모드", e) { copy(drivingMode = null) }
    }

    // ---------- Navigation ----------

    private var bookmarks = emptyList<Pair<Place, TripRequest>>()
    private var recents = emptyList<Pair<Place, TripRequest>>()
    private var tripRequests = emptyList<TripRequest>()
    private var tripQueue = ArrayDeque<Int>()
    private var pendingTrip: Int? = null

    private val naviListener = object : NaviHelperEventListener {
        override fun onCurrentLocationInfo(info: CurrentLocationInfo) = set {
            val here = copy(region = region(info.address) ?: region, latitude = info.latitude, longitude = info.longitude)
            if (info.routeId.isBlank()) here.noRoute() else here
        }
        override fun onDestinationInfo(info: DestinationInfo) = set {
            if (info.remainTime <= 0 || info.name.isBlank()) this
            else copy(
                destination = info.name, remainingMin = (info.remainTime + 59) / 60,
                remainingKm = info.remainDistance / 1000.0, tollWon = info.tollFare,
                route = route ?: RouteAhead(),
            )
        }
        // TBT distance is per segment: the first is from the current position, each next one from the
        // previous instruction (emulator 2026-11-05: 80, 380, 730, 1200, 530 m). Sum them for "distance ahead".
        override fun onTBTInfo(tbtInfo: List<TBTInfo>) = set {
            var ahead = 0.0
            val ms = tbtInfo.filter { it.distance.isFinite() && it.distance >= 0 }.map {
                val kind = it.type.name.removePrefix("TURN_")
                ahead += it.distance
                Maneuver(kind, it.description, ahead, isBranch(kind))
            }
            copy(nextTurnMeters = ms.firstOrNull()?.distanceM, route = route?.copy(maneuvers = ms))
        }
        override fun onRouteStateInfo(info: RouteStateInfo) = set {
            val t = info.trafficStatus ?: return@set this
            copy(route = route?.copy(
                jams = t.congestionItemList.map {
                    Jam(it.trafficCongestionType.name, it.roadName, it.startCrossName, it.endCrossName, it.offset, it.distance, it.avrSpeed)
                },
                incidents = t.trafficEventList.map { Incident(it.eventType.name, it.description, it.latitude, it.longitude) },
                delayMin = (t.summary.totalCongestionTime / CONGESTION_TIME_PER_MIN).toInt(),
            ))
        }
        override fun onCautionPointInfo(cautionPointInfo: List<CautionPoint>) = set {
            copy(route = route?.copy(cautions = cautionPointInfo.map { Caution(it.type.name, it.remainDistance) }.sortedBy { it.distanceM }))
        }
        override fun onWayPointInfo(wayPointInfo: List<WaypointInfo>) = set {
            copy(route = route?.copy(waypoints = wayPointInfo.map { Stop(it.name, it.remainDistance, (it.remainTime + 59) / 60) }))
        }
        override fun onCurrentRoadSpeedLimit(speedLimit: Int) = set { copy(speedLimitKmh = speedLimit.takeIf { it > 0 }) }
        override fun onBookmarkInfo(bookmarkInfo: List<BookmarkInfo>) {
            main.post {
                bookmarks = bookmarkInfo.map { Place(it.name, it.category.name, it.latitude, it.longitude) to TripRequest(it.latitude, it.longitude, it.poiId, it.name, it.poiSubId) }
                placesChanged()
            }
        }
        override fun onRecentDestinationInfo(recentDestinationInfo: List<RecentDestinationInfo>) {
            main.post {
                recents = recentDestinationInfo.map { Place(it.name, "RECENT", it.latitude, it.longitude) to TripRequest(it.latitude, it.longitude, it.poiId, it.name, it.poiSubId) }
                placesChanged()
            }
        }
        override fun onTripInfo(tripInfo: TripInfo) {
            main.post {
                val i = pendingTrip ?: return@post
                set { copy(places = places.mapIndexed { j, p -> if (j == i) p.copy(distanceM = tripInfo.distance, etaMin = (tripInfo.eta + 59) / 60) else p }) }
                requestNextTrip()
            }
        }
        override fun onReRouteEnded() { runCatching { navi?.run { getTBTInfo(); getRouteStateInfo() } } }
        override fun onDestinationArrived(destinationArrivedInfo: DestinationArrivedInfo) = set { noRoute() }
        override fun onRouteEnded() = set { noRoute() }
        override fun onRouteCancelled() = set { noRoute() }
    }

    /**
     * Merge saved + recent places (keeping old estimates by name) and re-estimate a trip to each,
     * one request at a time, because TripInfo doesn't say which request it answers.
     */
    private fun placesChanged() {
        // Unset bookmarks come back as blank name at 0,0 (emulator HOME).
        val merged = (bookmarks + recents).filter { it.first.name.isNotBlank() && it.first.latitude != 0.0 }
            .distinctBy { it.first.name }.take(MAX_PLACES)
        tripRequests = merged.map { it.second }
        val old = state.places.associateBy { it.name }
        set { copy(places = merged.map { (p, _) -> old[p.name]?.let { o -> p.copy(distanceM = o.distanceM, etaMin = o.etaMin) } ?: p }) }
        tripQueue = ArrayDeque(merged.indices.toList())
        if (pendingTrip == null) requestNextTrip()
    }

    // ponytail: a trip estimate that never answers stalls the queue until the next places refresh.
    private fun requestNextTrip() {
        val i = tripQueue.removeFirstOrNull()
        pendingTrip = i
        if (i != null) runCatching { navi?.requestTrip(tripRequests[i]) }
            .onFailure { status("경로 예상 실패: ${it.message}"); requestNextTrip() }
    }

    private val naviPoll = object : Runnable {
        private var ticks = 0L
        override fun run() {
            runCatching {
                navi?.run {
                    getCurrentLocationInfo(); getDestinationInfo(); getTBTInfo()
                    if (ticks % ROUTE_POLL_TICKS == 0L) { getRouteStateInfo(); getWaypointInfo() }
                    if (ticks % PLACES_POLL_TICKS == 0L) { pendingTrip = null; getBookmarkInfo(); getRecentDestinationInfo() }
                }
            }
            ticks++
            main.postDelayed(this, NAVI_POLL_MS)
        }
    }

    private fun VehicleState.noRoute() =
        copy(nextTurnMeters = null, remainingMin = null, destination = null, remainingKm = null, tollWon = null, route = null)

    // ---------- AAOS ----------

    private val propertyCallback = object : CarPropertyManager.CarPropertyEventCallback {
        override fun onChangeEvent(value: CarPropertyValue<*>) {
            if (value.status != CarPropertyValue.STATUS_AVAILABLE) return
            when (value.propertyId) {
                // m/s, can be negative in reverse
                VehiclePropertyIds.PERF_VEHICLE_SPEED ->
                    set { copy(speedKmh = (value.value as? Float)?.let { kotlin.math.abs(it) * 3.6 }) }
                VehiclePropertyIds.GEAR_SELECTION -> set { copy(gear = aaosGear(value.value as? Int)) }
                VehiclePropertyIds.ENV_OUTSIDE_TEMPERATURE -> set { copy(outsideTempC = value.value as? Float) }
            }
        }
        override fun onErrorEvent(propertyId: Int, zone: Int) = set {
            when (propertyId) {
                VehiclePropertyIds.PERF_VEHICLE_SPEED -> copy(speedKmh = null)
                VehiclePropertyIds.ENV_OUTSIDE_TEMPERATURE -> copy(outsideTempC = null)
                else -> copy(gear = Gear.UNKNOWN)
            }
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
        val checkFailed = { what: String -> { e: Exception -> status("$what 지원 확인 실패: ${e.message}") } }

        // Every seat: passenger for passengerSeated, all of them for occupants.
        v.getSeat().checkSeatOccupancyCapabilities({ areas ->
            status("좌석 점유 지원 좌석: ${areas.map { it.values.toList() }}")
            areas.forEach { area ->
                val l = seatListener(area)
                v.getSeat().registerSeatOccupancy(area, l)
                cleanups += { v.getSeat().unregisterSeatOccupancy(area, l) }
                v.getSeat().getCurrentSeatOccupancy(area, { seatChanged(area, seated(it)) }, {})
            }
        }, checkFailed("좌석 점유"))

        v.getDoor().checkDoorPositionCapabilities({ bounds ->
            status("도어 위치 지원 도어: ${bounds.keys.map { it.values.toList() }}")
            val area = bounds.keys.firstOrNull { DoorValue.ROW_1_RIGHT in it.values } ?: return@checkDoorPositionCapabilities
            v.getDoor().registerDoorPosition(area, doorListener)
            cleanups += { v.getDoor().unregisterDoorPosition(area, doorListener) }
            v.getDoor().getCurrentDoorPosition(area, { p -> set { copy(passengerDoorOpen = p?.let { it > 0 }) } }, {})
        }, checkFailed("도어 위치"))

        val turn = v.getTurnSignal()
        watch("방향지시등", turn::checkTurnSignalStateCapabilities) { turn.registerTurnSignalState(turnListener); { turn.unregisterTurnSignalState(turnListener) } }
        val safety = v.getSafety()
        watch("경고등", safety::checkTelltalesCapabilities) { safety.registerTelltales(telltaleListener); { safety.unregisterTelltales(telltaleListener) } }

        // Energy, trip computer and mood signals for the radio.
        val fuel = v.getFuel()
        watch("연료량", fuel::checkFuelPercentCapabilities) { fuel.registerFuelPercent(fuelListener); { fuel.unregisterFuelPercent(fuelListener) } }
        val ev = v.getEvBattery()
        watch("배터리 잔량", ev::checkEvBatteryStateOfChargeCapabilities) { ev.registerEvBatteryStateOfCharge(socListener); { ev.unregisterEvBatteryStateOfCharge(socListener) } }
        val odo = v.getOdometer()
        // Range has no capability check in SDK 2.3.2; onFailed reports unsupported.
        runCatching { odo.registerRangeRemainingListener(rangeListener); cleanups += { odo.unregisterRangeRemainingListener(rangeListener) } }
        watch("주행 시간", odo::checkTripCurrentDrivingTimeCapabilities) { odo.registerTripCurrentDrivingTime(tripTimeListener); { odo.unregisterTripCurrentDrivingTime(tripTimeListener) } }
        watch("주행 거리", odo::checkTripCurrentDrivingDistanceCapabilities) { odo.registerTripCurrentDrivingDistance(tripDistanceListener); { odo.unregisterTripCurrentDrivingDistance(tripDistanceListener) } }
        val mode = v.getDrivingMode()
        watch("주행 모드", mode::checkDrivingModeStateCapabilities) { mode.registerDrivingModeState(driveModeListener); { mode.unregisterDrivingModeState(driveModeListener) } }

        val wiper = v.getWiper()
        wiper.checkWiperStateCapabilities({ areas ->
            status("와이퍼 지원: ${areas.keys.map { it.values.toList() }}")
            val area = areas.keys.firstOrNull { WindowValue.FRONT_WINDSHIELD in it.values } ?: return@checkWiperStateCapabilities
            wiper.registerWiperState(area, wiperListener)
            cleanups += { wiper.unregisterWiperState(area, wiperListener) }
        }, checkFailed("와이퍼"))

        val hvac = v.getHVAC()
        hvac.checkHvacTemperatureCurrentCapabilities({ _, areas ->
            status("실내 온도 지원: ${areas.map { it.values.toList() }}")
            val area = areas.firstOrNull { SeatValue.ROW_1_LEFT in it.values } ?: areas.firstOrNull() ?: return@checkHvacTemperatureCurrentCapabilities
            hvac.registerHvacTemperatureCurrent(area, cabinTempListener)
            cleanups += { hvac.unregisterHvacTemperatureCurrent(area, cabinTempListener) }
        }, checkFailed("실내 온도"))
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
            runCatching { pm.registerCallback(propertyCallback, VehiclePropertyIds.ENV_OUTSIDE_TEMPERATURE, CarPropertyManager.SENSOR_RATE_NORMAL) }
                .onFailure { status("외기 온도 사용 불가: ${it.message}") }
        } catch (e: SecurityException) {
            status("속도·기어 권한 없음 (CAR_SPEED·CAR_POWERTRAIN): ${e.message}")
        } catch (e: Throwable) { // NoClassDefFoundError on non-AAOS devices
            status("AAOS 속도·기어 사용 불가: ${e.message}")
        }
    }

    /** Demo/debug: start guidance to a place. Needs NAVI_ROUTE_SEARCH; the navi app may need to be opened once. */
    fun requestRoute(name: String, latitude: Double, longitude: Double) {
        runCatching { navi?.requestRoute(RouteInfo(latitude = latitude, longitude = longitude, poiName = name, poiId = "", address = "", poiSubId = "")) }
            .onFailure { status("경로 요청 실패: ${it.message}") }
    }

    override fun stop() {
        onState = null
        main.removeCallbacksAndMessages(null)
        cleanups.forEach { runCatching(it) }
        cleanups.clear()
        seats.clear()
        vehicle?.let { runCatching { it.release() } }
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

        // Unit knobs: the SDK docs don't state these units. See docs/vehicle-events.md for what the
        // emulator showed; fix here if a real car disagrees.
        /** Emulator 2.1.0: RANGE_REMAINING arrives in metres (console 40000 m -> 40000). */
        const val RANGE_TO_KM = 0.001
        const val TRIP_TIME_PER_MIN = 60
        const val CONGESTION_TIME_PER_MIN = 60L

        const val NAVI_POLL_MS = 1_000L
        /** Traffic and waypoints every 10 s, saved/recent places every 5 min. */
        const val ROUTE_POLL_TICKS = 10L
        const val PLACES_POLL_TICKS = 300L
        const val MAX_PLACES = 8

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
