package kr.seatmate.app.vehicle

import kr.seatmate.app.vehicle.VehicleEventType.*
import org.junit.Assert.assertEquals
import org.junit.Test

class VehicleEventAdapterTest {
    private val events = mutableListOf<VehicleEventType>()
    private val adapter = VehicleEventAdapter { events += it.type }
    private var s = VehicleState(false, false, 0.0, Gear.PARK, false, "mock")

    private fun step(change: (VehicleState) -> VehicleState): List<VehicleEventType> {
        events.clear()
        s = change(s)
        adapter.update(s, 0)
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
        assertEquals(emptyList<VehicleEventType>(), step { it.copy(speedKmh = 3.0) }) // hysteresis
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
        assertEquals(listOf(PARKED), step { it.copy(gear = Gear.PARK, speedKmh = 0.0) })
        assertEquals(listOf(DRIVING_STARTED), step { it.copy(gear = Gear.DRIVE, speedKmh = 30.0) })
    }

    @Test fun aaosGearMapping() {
        assertEquals(Gear.PARK, PleosVehicleSource.aaosGear(4))
        assertEquals(Gear.DRIVE, PleosVehicleSource.aaosGear(8))
        assertEquals(Gear.DRIVE, PleosVehicleSource.aaosGear(16))
        assertEquals(Gear.UNKNOWN, PleosVehicleSource.aaosGear(null))
    }
}
