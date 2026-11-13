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

    @Test fun radioTrip() {
        step { it }
        val jam = Jam("HEAVY", "경부고속도로", "양재IC", "판교IC", 1_200.0, 3_000.0, 12.0)
        val exit = Maneuver("EXIT_IC_R", "판교IC", 2_500.0, branch = true)
        assertEquals(listOf(ROUTE_STARTED), step { it.copy(destination = "판교역", remainingMin = 30, route = RouteAhead()) })
        assertEquals(listOf(TRAFFIC_AHEAD), step { it.copy(route = it.route!!.copy(jams = listOf(jam))) })
        // Same jam with a new offset is not news.
        assertEquals(emptyList<VehicleEventType>(), step { it.copy(route = it.route!!.copy(jams = listOf(jam.copy(startM = 800.0)))) })
        assertEquals(listOf(TRAFFIC_AHEAD), step { it.copy(route = it.route!!.copy(incidents = listOf(Incident("ACCIDENT", "2차로 사고", 37.4, 127.1)))) })
        assertEquals(emptyList<VehicleEventType>(), step { it.copy(route = it.route!!.copy(maneuvers = listOf(exit.copy(distanceM = 8_000.0)))) })
        assertEquals(listOf(BRANCH_AHEAD), step { it.copy(route = it.route!!.copy(maneuvers = listOf(exit))) })
        assertEquals(emptyList<VehicleEventType>(), step { it.copy(route = it.route!!.copy(maneuvers = listOf(exit.copy(distanceM = 900.0)))) })
        assertEquals(listOf(ARRIVING_SOON), step { it.copy(remainingMin = 5) })
        assertEquals(emptyList<VehicleEventType>(), step { it.copy(remainingMin = 3) })
        assertEquals(listOf(ROUTE_ENDED), step { it.copy(destination = null, remainingMin = null, route = null) })
    }

    @Test fun energyTimeWeather() {
        step { it.copy(fuelPercent = 40, tripMin = 100, wiperOn = false) }
        assertEquals(listOf(LOW_ENERGY), step { it.copy(fuelPercent = 15) })
        assertEquals(emptyList<VehicleEventType>(), step { it.copy(rangeKm = 30.0) }) // already low
        assertEquals(listOf(LONG_DRIVE), step { it.copy(tripMin = 120) })
        assertEquals(emptyList<VehicleEventType>(), step { it.copy(tripMin = 121) })
        assertEquals(listOf(RAIN_STARTED), step { it.copy(wiperOn = true) })
        assertEquals(emptyList<VehicleEventType>(), step { it.copy(wiperOn = null) }) // lost signal != rain stopped
        assertEquals(listOf(RAIN_STARTED), step { it.copy(wiperOn = true) })
        assertEquals(listOf(RAIN_STOPPED), step { it.copy(wiperOn = false) })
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
