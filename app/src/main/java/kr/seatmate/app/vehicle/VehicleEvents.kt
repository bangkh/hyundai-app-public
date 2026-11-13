package kr.seatmate.app.vehicle

enum class Gear { PARK, REVERSE, NEUTRAL, DRIVE, UNKNOWN }

/**
 * Latest vehicle signals. `null` = not readable right now (unsupported, no permission, SDK failure,
 * no route). Consumers must treat `null` as "unknown", never as a safe value.
 * Korea is left-hand drive, so "passenger" = front right seat/door (Pleos ROW_1_RIGHT).
 */
data class VehicleState(
    val passengerSeated: Boolean? = null,
    val passengerDoorOpen: Boolean? = null,
    val speedKmh: Double? = null,
    val gear: Gear = Gear.UNKNOWN,
    val turnSignalOn: Boolean? = null,
    /** A safety-relevant warning lamp (telltale) is on or blinking. */
    val warningActive: Boolean? = null,
    /** Distance to the next turn-by-turn instruction. null = no active route. */
    val nextTurnMeters: Double? = null,
    val remainingMin: Int? = null,
    val destination: String? = null,
    /** Coarse current area from the navigation address, e.g. "서울특별시 성동구 성수동1가". */
    val region: String? = null,
    // --- Personalized radio (2026-11-05) ---
    val remainingKm: Double? = null,
    val tollWon: Int? = null,
    val latitude: Double? = null,
    val longitude: Double? = null,
    /** Speed limit of the current road from navigation, km/h. */
    val speedLimitKmh: Int? = null,
    /** The road ahead on the active route. null = no route. */
    val route: RouteAhead? = null,
    /** Saved and recent destinations with trip estimates. */
    val places: List<Place> = emptyList(),
    /** Occupied seats including the driver. */
    val occupants: Int? = null,
    val fuelPercent: Int? = null,
    val batteryPercent: Int? = null,
    val rangeKm: Double? = null,
    /** Driving time / distance of the current trip (vehicle trip computer). */
    val tripMin: Int? = null,
    val tripKm: Double? = null,
    /** Front wiper running = probably raining. */
    val wiperOn: Boolean? = null,
    val cabinTempC: Float? = null,
    val outsideTempC: Float? = null,
    /** NORMAL / ECO / SPORT */
    val drivingMode: String? = null,
    /** "pleos" or "mock" */
    val source: String = "pleos",
)

enum class VehicleEventType {
    PASSENGER_BOARDED, PASSENGER_LEFT, PASSENGER_DOOR_CYCLED,
    DRIVING_STARTED, STOPPED, PARKED, HARD_BRAKE,
    QUIET_REQUIRED, QUIET_CLEARED,
    WARNING_ACTIVE, WARNING_CLEARED,
    GUIDANCE_IMMINENT, GUIDANCE_CLEARED,
    REGION_CHANGED,
    // radio
    ROUTE_STARTED, ROUTE_ENDED, ARRIVING_SOON, TRAFFIC_AHEAD, BRANCH_AHEAD,
    LOW_ENERGY, LONG_DRIVE, RAIN_STARTED, RAIN_STOPPED,
}

/** A standard event plus the full state right after it happened. */
data class VehicleEvent(val type: VehicleEventType, val state: VehicleState, val atMillis: Long)

/** Source of [VehicleState]. Callbacks arrive on the main thread with the full latest state. */
interface VehicleSource {
    fun start(onState: (VehicleState) -> Unit, onStatus: (String) -> Unit)
    fun stop()
}

/** Turns state changes into standard events. Pure Kotlin: feed it every new state. */
class VehicleEventAdapter(private val emit: (VehicleEvent) -> Unit) {
    var state = VehicleState()
        private set
    private var moving = false
    private var lastSpeed: Double? = null
    private var lastSpeedAt = 0L

    fun update(next: VehicleState, atMillis: Long) {
        val prev = state
        state = next
        fun fire(type: VehicleEventType) = emit(VehicleEvent(type, next, atMillis))
        fun rose(a: Boolean?, b: Boolean?) = a != true && b == true

        // ponytail: no debounce on seat/door; add a hold time if the real sensor flickers.
        if (rose(prev.passengerSeated, next.passengerSeated)) fire(VehicleEventType.PASSENGER_BOARDED)
        if (prev.passengerSeated == true && next.passengerSeated == false) fire(VehicleEventType.PASSENGER_LEFT)
        if (prev.passengerDoorOpen == true && next.passengerDoorOpen == false) fire(VehicleEventType.PASSENGER_DOOR_CYCLED)

        if (prev.gear != Gear.PARK && next.gear == Gear.PARK) {
            moving = false
            fire(VehicleEventType.PARKED)
        }
        val speed = next.speedKmh
        if (speed != null) {
            // Compare with the previous *speed change*: other signals re-send the same speed and
            // must not shrink the time window. A change after a long gap says nothing about braking.
            val before = lastSpeed
            if (speed != before) {
                val dt = atMillis - lastSpeedAt
                if (before != null && speed < before && dt <= MAX_SAMPLE_GAP_MS &&
                    (before - speed) * 1000.0 / dt.coerceAtLeast(MIN_SAMPLE_GAP_MS) >= HARD_BRAKE_KMH_PER_S
                ) fire(VehicleEventType.HARD_BRAKE)
                lastSpeed = speed
                lastSpeedAt = atMillis
            }
            if (!moving && speed >= START_KMH && next.gear != Gear.PARK) {
                moving = true
                fire(VehicleEventType.DRIVING_STARTED)
            } else if (moving && speed < STOP_KMH) {
                moving = false
                fire(VehicleEventType.STOPPED)
            }
        } else lastSpeed = null

        if (rose(prev.turnSignalOn, next.turnSignalOn)) fire(VehicleEventType.QUIET_REQUIRED)
        if (prev.turnSignalOn == true && next.turnSignalOn != true) fire(VehicleEventType.QUIET_CLEARED)

        if (rose(prev.warningActive, next.warningActive)) fire(VehicleEventType.WARNING_ACTIVE)
        if (prev.warningActive == true && next.warningActive != true) fire(VehicleEventType.WARNING_CLEARED)

        val wasNear = prev.nextTurnMeters.let { it != null && it <= GUIDANCE_METERS }
        val isNear = next.nextTurnMeters.let { it != null && it <= GUIDANCE_METERS }
        if (!wasNear && isNear) fire(VehicleEventType.GUIDANCE_IMMINENT)
        if (wasNear && !isNear) fire(VehicleEventType.GUIDANCE_CLEARED)

        if (next.region != null && next.region != prev.region) fire(VehicleEventType.REGION_CHANGED)

        if (prev.destination == null && next.destination != null) fire(VehicleEventType.ROUTE_STARTED)
        if (prev.destination != null && next.destination == null) fire(VehicleEventType.ROUTE_ENDED)
        if (crossedDown(prev.remainingMin, next.remainingMin, ARRIVING_MIN)) fire(VehicleEventType.ARRIVING_SOON)
        if ((trouble(next.route) - trouble(prev.route)).isNotEmpty()) fire(VehicleEventType.TRAFFIC_AHEAD)
        if ((branches(next.route) - branches(prev.route)).isNotEmpty()) fire(VehicleEventType.BRANCH_AHEAD)
        if (lowEnergy(next) && !lowEnergy(prev)) fire(VehicleEventType.LOW_ENERGY)
        if (prev.tripMin.let { it != null && it < LONG_DRIVE_MIN } && next.tripMin.let { it != null && it >= LONG_DRIVE_MIN })
            fire(VehicleEventType.LONG_DRIVE)
        if (rose(prev.wiperOn, next.wiperOn)) fire(VehicleEventType.RAIN_STARTED)
        if (prev.wiperOn == true && next.wiperOn == false) fire(VehicleEventType.RAIN_STOPPED)
    }

    private fun crossedDown(a: Int?, b: Int?, limit: Int) = b != null && b <= limit && (a == null || a > limit)

    /** Heavy/slow jams and incidents, by identity, so a moving distance doesn't refire. */
    private fun trouble(r: RouteAhead?): Set<String> = r?.let {
        it.jams.filter { j -> j.level == "HEAVY" || j.level == "SLOW" }.map { j -> "${j.roadName}|${j.fromName}|${j.toName}" } +
            it.incidents.map { i -> "${i.kind}|${i.description}" }
    }.orEmpty().toSet()

    /** Exits and rest areas within [BRANCH_METERS]. */
    private fun branches(r: RouteAhead?): Set<String> =
        r?.maneuvers.orEmpty().filter { it.branch && it.distanceM <= BRANCH_METERS }.map { it.kind + it.description }.toSet()

    private fun lowEnergy(s: VehicleState) =
        s.fuelPercent.let { it != null && it <= LOW_ENERGY_PERCENT } ||
            s.batteryPercent.let { it != null && it <= LOW_ENERGY_PERCENT } ||
            s.rangeKm.let { it != null && it <= LOW_RANGE_KM }

    companion object {
        // Hysteresis so creeping in traffic doesn't flap between started/stopped.
        const val START_KMH = 5.0
        const val STOP_KMH = 1.0
        /** ≈ 0.35 g. Calibration knob: raise it if normal braking triggers it on a real car. */
        const val HARD_BRAKE_KMH_PER_S = 12.0
        const val MAX_SAMPLE_GAP_MS = 2_000L
        const val MIN_SAMPLE_GAP_MS = 100L
        /** Stay quiet from this distance before a turn until the instruction moves on. */
        const val GUIDANCE_METERS = 300.0
        /** Wrap the show up this many minutes before arrival. */
        const val ARRIVING_MIN = 5
        /** Announce an exit / rest area once it is this close. */
        const val BRANCH_METERS = 3_000.0
        const val LOW_ENERGY_PERCENT = 15
        const val LOW_RANGE_KM = 50.0
        /** Suggest a break after this long behind the wheel. */
        const val LONG_DRIVE_MIN = 120
    }
}

/** Manual vehicle for demos and for when the Pleos SDK is unavailable. */
class MockVehicleSource : VehicleSource {
    var state = VehicleState(false, false, 0.0, Gear.PARK, false, false, source = "mock")
        private set
    private var onState: ((VehicleState) -> Unit)? = null

    override fun start(onState: (VehicleState) -> Unit, onStatus: (String) -> Unit) {
        this.onState = onState
        onStatus("Mock 차량")
        onState(state)
    }

    override fun stop() { onState = null }

    fun update(change: (VehicleState) -> VehicleState) {
        state = change(state)
        onState?.invoke(state)
    }
}
