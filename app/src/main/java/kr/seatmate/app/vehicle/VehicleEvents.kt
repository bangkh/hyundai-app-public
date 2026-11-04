package kr.seatmate.app.vehicle

enum class Gear { PARK, REVERSE, NEUTRAL, DRIVE, UNKNOWN }

/**
 * Latest vehicle signals. `null` = not readable right now (unsupported, no permission, SDK failure).
 * Consumers must treat `null` as "unknown", never as a safe value.
 * Korea is left-hand drive, so "passenger" = front right seat/door (Pleos ROW_1_RIGHT).
 */
data class VehicleState(
    val passengerSeated: Boolean? = null,
    val passengerDoorOpen: Boolean? = null,
    val speedKmh: Double? = null,
    val gear: Gear = Gear.UNKNOWN,
    val turnSignalOn: Boolean? = null,
    /** "pleos" or "mock" */
    val source: String = "pleos",
)

enum class VehicleEventType {
    PASSENGER_BOARDED, PASSENGER_LEFT, PASSENGER_DOOR_CYCLED,
    DRIVING_STARTED, STOPPED, PARKED,
    QUIET_REQUIRED, QUIET_CLEARED,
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

    fun update(next: VehicleState, atMillis: Long) {
        val prev = state
        state = next
        fun fire(type: VehicleEventType) = emit(VehicleEvent(type, next, atMillis))

        // ponytail: no debounce on seat/door; add a hold time if the real sensor flickers.
        if (prev.passengerSeated != true && next.passengerSeated == true) fire(VehicleEventType.PASSENGER_BOARDED)
        if (prev.passengerSeated == true && next.passengerSeated == false) fire(VehicleEventType.PASSENGER_LEFT)
        if (prev.passengerDoorOpen == true && next.passengerDoorOpen == false) fire(VehicleEventType.PASSENGER_DOOR_CYCLED)

        if (prev.gear != Gear.PARK && next.gear == Gear.PARK) {
            moving = false
            fire(VehicleEventType.PARKED)
        }
        val speed = next.speedKmh
        if (speed != null) {
            if (!moving && speed >= START_KMH && next.gear != Gear.PARK) {
                moving = true
                fire(VehicleEventType.DRIVING_STARTED)
            } else if (moving && speed < STOP_KMH) {
                moving = false
                fire(VehicleEventType.STOPPED)
            }
        }

        if (prev.turnSignalOn != true && next.turnSignalOn == true) fire(VehicleEventType.QUIET_REQUIRED)
        if (prev.turnSignalOn == true && next.turnSignalOn != true) fire(VehicleEventType.QUIET_CLEARED)
    }

    companion object {
        // Hysteresis so creeping in traffic doesn't flap between started/stopped.
        const val START_KMH = 5.0
        const val STOP_KMH = 1.0
    }
}

/** Manual vehicle for demos and for when the Pleos SDK is unavailable. */
class MockVehicleSource : VehicleSource {
    var state = VehicleState(false, false, 0.0, Gear.PARK, false, source = "mock")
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
