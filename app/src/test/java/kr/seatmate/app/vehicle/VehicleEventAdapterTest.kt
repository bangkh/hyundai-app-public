package kr.seatmate.app.vehicle

import kr.seatmate.app.vehicle.VehicleEventType.*
import org.junit.Assert.assertEquals
import org.junit.Test

class VehicleEventAdapterTest {
    private val events = mutableListOf<VehicleEventType>()
    private val adapter = VehicleEventAdapter { events += it.type }
    private var s = VehicleState(false, false, 0.0, Gear.PARK, false, false, source = "mock")
    private var now = 0L

    private fun step(afterMs: Long = 1_000, change: (VehicleState) -> VehicleState): List<VehicleEventType> {
        events.clear()
        s = change(s)
        now += afterMs
        adapter.update(s, now)
        return events.toList()
    }

    @Test fun carpoolTrip() {
        step { it }
        assertEquals(emptyList<VehicleEventType>(), step { it.copy(passengerDoorOpen = true) })
        assertEquals(listOf(PASSENGER_DOOR_CYCLED), step { it.copy(passengerDoorOpen = false) })
        assertEquals(listOf(PASSENGER_BOARDED), step { it.copy(passengerSeated = true) })
        assertEquals(emptyList<VehicleEventType>(), step { it.copy(gear = Gear.DRIVE, speedKmh = 3.0) })
        assertEquals(listOf(DRIVING_STARTED), step { it.copy(speedKmh = 40.0) })
        assertEquals(listOf(QUIET_REQUIRED), step { it.copy(turnSignalOn = true) })
        assertEquals(listOf(QUIET_CLEARED), step { it.copy(turnSignalOn = false) })
        assertEquals(emptyList<VehicleEventType>(), step(5_000) { it.copy(speedKmh = 3.0) }) // hysteresis
        assertEquals(listOf(STOPPED), step { it.copy(speedKmh = 0.0) })
        assertEquals(listOf(PARKED), step { it.copy(gear = Gear.PARK) })
        assertEquals(listOf(PASSENGER_LEFT), step { it.copy(passengerSeated = false) })
    }

    @Test fun unknownSignalsFireNothing() {
        assertEquals(emptyList<VehicleEventType>(), step { VehicleState() })
        assertEquals(emptyList<VehicleEventType>(), step { it.copy(passengerSeated = false) })
        assertEquals(listOf(PASSENGER_BOARDED), step { it.copy(passengerSeated = true) })
        assertEquals(emptyList<VehicleEventType>(), step { it.copy(passengerSeated = null) }) // lost signal != left
    }

    @Test fun parkWhileMovingResetsDriving() {
        step { it.copy(gear = Gear.DRIVE, speedKmh = 30.0) }
        assertEquals(listOf(PARKED), step(5_000) { it.copy(gear = Gear.PARK, speedKmh = 0.0) })
        assertEquals(listOf(DRIVING_STARTED), step { it.copy(gear = Gear.DRIVE, speedKmh = 30.0) })
    }

    @Test fun hardBrakeOnlyOnFastDropBetweenCloseSamples() {
        step { it.copy(gear = Gear.DRIVE, speedKmh = 60.0) }
        assertEquals(emptyList<VehicleEventType>(), step(1_000) { it.copy(speedKmh = 52.0) })     // 8 km/h/s
        assertEquals(listOf(HARD_BRAKE), step(1_000) { it.copy(speedKmh = 30.0) })                // 22 km/h/s
        assertEquals(emptyList<VehicleEventType>(), step(10_000) { it.copy(speedKmh = 20.0) })    // stale sample
        assertEquals(emptyList<VehicleEventType>(), step(900) { it.copy(passengerSeated = false) }) // same speed, other signal
        assertEquals(emptyList<VehicleEventType>(), step(100) { it.copy(speedKmh = 15.0) })       // 5 km/h over 1 s, not 0.1 s
        assertEquals(listOf(HARD_BRAKE, STOPPED), step(500) { it.copy(speedKmh = 0.0) })
    }

    @Test fun warningGuidanceRegion() {
        step { it }
        assertEquals(listOf(WARNING_ACTIVE), step { it.copy(warningActive = true) })
        assertEquals(listOf(WARNING_CLEARED), step { it.copy(warningActive = false) })
        assertEquals(emptyList<VehicleEventType>(), step { it.copy(nextTurnMeters = 900.0) })
        assertEquals(listOf(GUIDANCE_IMMINENT), step { it.copy(nextTurnMeters = 280.0) })
        assertEquals(emptyList<VehicleEventType>(), step { it.copy(nextTurnMeters = 40.0) })
        assertEquals(listOf(GUIDANCE_CLEARED), step { it.copy(nextTurnMeters = 1_500.0) }) // turn passed
        assertEquals(listOf(GUIDANCE_IMMINENT), step { it.copy(nextTurnMeters = 200.0) })
        assertEquals(listOf(GUIDANCE_CLEARED), step { it.copy(nextTurnMeters = null) }) // route ended
        assertEquals(listOf(REGION_CHANGED), step { it.copy(region = "서울특별시 성동구 성수동1가") })
        assertEquals(emptyList<VehicleEventType>(), step { it.copy(region = "서울특별시 성동구 성수동1가") })
        assertEquals(emptyList<VehicleEventType>(), step { it.copy(region = null) })
    }

    @Test fun regionFromAddress() {
        assertEquals("서울특별시 성동구 성수동1가", PleosVehicleSource.region("서울특별시 성동구 성수동1가 685-1"))
        assertEquals("경상남도 산청군 산청읍", PleosVehicleSource.region("경상남도 산청군 산청읍 산12-3"))
        assertEquals(null, PleosVehicleSource.region(" "))
        assertEquals(null, PleosVehicleSource.region(null))
    }

    @Test fun aaosGearMapping() {
        assertEquals(Gear.PARK, PleosVehicleSource.aaosGear(4))
        assertEquals(Gear.DRIVE, PleosVehicleSource.aaosGear(8))
        assertEquals(Gear.DRIVE, PleosVehicleSource.aaosGear(16))
        assertEquals(Gear.UNKNOWN, PleosVehicleSource.aaosGear(null))
    }
}
