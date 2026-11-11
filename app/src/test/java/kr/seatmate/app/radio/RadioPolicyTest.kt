package kr.seatmate.app.radio

import kr.seatmate.app.radio.RadioAction.HOLD
import kr.seatmate.app.radio.RadioAction.MUTE
import kr.seatmate.app.radio.RadioAction.PLAY
import kr.seatmate.app.radio.RadioAction.SKIP
import kr.seatmate.app.radio.RadioAction.OFF_AIR
import kr.seatmate.app.radio.RadioRule as Rule
import kr.seatmate.app.vehicle.Caution
import kr.seatmate.app.vehicle.Gear
import kr.seatmate.app.vehicle.Maneuver
import kr.seatmate.app.vehicle.RouteAhead
import kr.seatmate.app.vehicle.VehicleEvent
import kr.seatmate.app.vehicle.VehicleEventAdapter
import kr.seatmate.app.vehicle.VehicleEventType as Ev
import kr.seatmate.app.vehicle.VehicleState
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class RadioPolicyTest {
    private val permit = PLAY to Rule.DEFAULT_PERMIT
    private val kinds = listOf(RadioKind.SPEECH, RadioKind.SONG)

    private fun car(
        speed: Double? = 30.0, gear: Gear = Gear.DRIVE, door: Boolean? = false, turn: Boolean? = false,
        warning: Boolean? = false, nextTurnM: Double? = null, route: RouteAhead? = null,
    ) = VehicleState(
        passengerDoorOpen = door, speedKmh = speed, gear = gear, turnSignalOn = turn,
        warningActive = warning, nextTurnMeters = nextTurnM, route = route, source = "mock",
    )

    private fun fresh(v: VehicleState, at: Long = 0) = RadioPolicyState().onVehicle(v, at)
    private fun brake(p: RadioPolicyState, at: Long) = p.onEvent(VehicleEvent(Ev.HARD_BRAKE, car(), at))
    private fun RadioPolicyState.speech(t: Long) = decide(RadioKind.SPEECH, t)
    private fun RadioPolicyState.song(t: Long) = decide(RadioKind.SONG, t)
    private fun RadioDecision.verdict() = action to rule

    private fun assertBoth(expected: Pair<RadioAction, Rule>, p: RadioPolicyState, t: Long) =
        kinds.forEach { assertEquals("$it@$t", expected, p.decide(it, t).verdict()) }

    @Test fun knownCalmStatesPlaySpeechAndSongs() {
        listOf(car(), car(speed = 0.0), car(speed = 0.0, gear = Gear.PARK), car(speed = 80.0)).forEach { v ->
            assertBoth(permit, fresh(v), 0)
            assertNull(fresh(v).speech(0).reevaluateAtMillis)
        }
    }

    @Test fun unknownSpeedOrGearHoldsSpeechButSongsPlayUnlessStrongerMute() {
        val held = HOLD to Rule.SIGNAL_UNKNOWN
        listOf(RadioPolicyState(), fresh(car(speed = null)), fresh(car(gear = Gear.UNKNOWN))).forEach { p ->
            assertEquals(held, p.speech(0).verdict())
            assertEquals(permit, p.song(0).verdict())
        }
        assertBoth(MUTE to Rule.WARNING, fresh(car(speed = null, warning = true)), 0)
        assertEquals(permit, fresh(car(speed = null)).onVehicle(car(), 1).speech(1).verdict())
    }

    @Test fun drivingStartedHoldsSpeechTenSecondsFromEventTimeAndNotSongs() {
        val p = fresh(car(), 2_000).onEvent(VehicleEvent(Ev.DRIVING_STARTED, car(), 2_000))
        assertEquals(RadioDecision(HOLD, Rule.DRIVING_STARTED, 12_000), p.speech(2_000))
        assertEquals(HOLD to Rule.DRIVING_STARTED, p.speech(11_999).verdict())
        assertEquals(permit, p.speech(12_000).verdict())
        assertEquals(permit, p.song(2_000).verdict())
    }

    @Test fun hardBrakeMutesAllAudioTenSecondsFromEventTime() {
        val p = brake(fresh(car(), 5_000), 5_000)
        val muted = MUTE to Rule.HARD_BRAKE
        assertBoth(muted, p, 5_000)
        assertBoth(muted, p, 14_999)
        assertBoth(permit, p, 15_000)
        assertEquals(RadioDecision(MUTE, Rule.HARD_BRAKE, 15_000), p.song(5_000))
    }

    @Test fun repeatedDistinctHardBrakesExtendTheDeadlineButDuplicatesAndStaleOnesDoNot() {
        val base = fresh(car())
        val muted = MUTE to Rule.HARD_BRAKE
        val extended = brake(brake(base, 5_000), 9_000)
        assertBoth(muted, extended, 15_000)
        assertBoth(muted, extended, 18_999)
        assertBoth(permit, extended, 19_000)
        assertBoth(permit, brake(brake(base, 5_000), 5_000), 15_000)
        assertBoth(muted, brake(brake(base, 9_000), 5_000), 18_999)
    }

    @Test fun warningMutesUntilExplicitFalsePlusCooldownAndLostSignalIsNotRecovery() {
        val muted = MUTE to Rule.WARNING
        var p = fresh(car(warning = true))
        assertBoth(muted, p, 600_000)
        assertNull(p.song(600_000).reevaluateAtMillis)
        p = p.onVehicle(car(warning = null), 20_000)
        assertBoth(muted, p, 20_000)
        p = p.onVehicle(car(warning = false), 30_000)
        assertEquals(RadioDecision(MUTE, Rule.WARNING, 40_000), p.song(30_000))
        assertBoth(muted, p, 39_999)
        assertBoth(permit, p, 40_000)
        assertBoth(permit, p.onVehicle(car(warning = false), 35_000), 40_000)
        p = p.onVehicle(car(warning = true), 41_000).onVehicle(car(warning = false), 42_000)
        assertBoth(muted, p, 51_999)
        assertBoth(permit, p, 52_000)
        assertBoth(permit, fresh(car(warning = null)), 0)
    }

    @Test fun reverseMutesUntilKnownNonReverseGearPlusFiveSeconds() {
        val muted = MUTE to Rule.REVERSE
        listOf(Gear.PARK, Gear.NEUTRAL, Gear.DRIVE).forEach { safe ->
            var p = fresh(car(gear = Gear.REVERSE, speed = 2.0))
            assertBoth(muted, p, 60_000)
            p = p.onVehicle(car(gear = Gear.UNKNOWN, speed = 2.0), 70_000)
            assertBoth(muted, p, 70_000)
            p = p.onVehicle(car(gear = safe, speed = 0.0), 80_000)
            assertBoth(muted, p, 84_999)
            assertBoth(permit, p, 85_000)
        }
    }

    @Test fun passengerDoorOpenWhileMovingLatchesMuteUntilExplicitFalsePlusCooldown() {
        val muted = MUTE to Rule.PASSENGER_DOOR_OPEN
        var p = fresh(car(door = true, speed = 0.0, gear = Gear.PARK))
        assertBoth(permit, p, 0)
        p = p.onVehicle(car(door = true, speed = 5.0), 1_000)
        assertBoth(muted, p, 1_000)
        p = p.onVehicle(car(door = true, speed = 0.0), 2_000)
        assertBoth(muted, p, 2_000)
        p = p.onVehicle(car(door = null, speed = 0.0), 3_000)
        assertBoth(muted, p, 3_000)
        p = p.onVehicle(car(door = false, speed = 0.0), 4_000)
        assertEquals(RadioDecision(MUTE, Rule.PASSENGER_DOOR_OPEN, 14_000), p.song(4_000))
        assertBoth(muted, p, 13_999)
        assertBoth(permit, p, 14_000)
        val closedWhileParked = fresh(car(door = true, speed = 0.0)).onVehicle(car(door = false, speed = 0.0), 1_000)
        assertBoth(permit, closedWhileParked, 1_000)
    }

    @Test fun turnSignalHoldsSpeechUntilExplicitFalsePlusCooldownAndSongsPlay() {
        val held = HOLD to Rule.TURN_SIGNAL
        var p = fresh(car(turn = true))
        assertEquals(held, p.speech(600_000).verdict())
        assertEquals(permit, p.song(600_000).verdict())
        p = p.onVehicle(car(turn = null), 10_000)
        assertEquals(held, p.speech(10_000).verdict())
        p = p.onVehicle(car(turn = false), 20_000)
        assertEquals(RadioDecision(HOLD, Rule.TURN_SIGNAL, 23_000), p.speech(20_000))
        assertNull(p.song(20_000).reevaluateAtMillis)
        assertEquals(held, p.speech(22_999).verdict())
        assertEquals(permit, p.onVehicle(car(turn = false), 21_000).speech(23_000).verdict())
        assertEquals(permit, fresh(car(turn = null)).speech(0).verdict())
    }

    @Test fun guidanceHoldsSpeechWithinThreeHundredMetersAndReleasesWithCooldown() {
        val held = HOLD to Rule.GUIDANCE_NEAR
        assertEquals(held, fresh(car(nextTurnM = 300.0)).speech(0).verdict())
        assertEquals(permit, fresh(car(nextTurnM = 300.1)).speech(0).verdict())
        assertEquals(permit, fresh(car(nextTurnM = null)).speech(0).verdict())
        var p = fresh(car(nextTurnM = 250.0))
        assertEquals(permit, p.song(0).verdict())
        p = p.onVehicle(car(nextTurnM = 900.0), 10_000)
        assertEquals(RadioDecision(HOLD, Rule.GUIDANCE_NEAR, 13_000), p.speech(10_000))
        assertEquals(held, p.speech(12_999).verdict())
        assertEquals(permit, p.onVehicle(car(nextTurnM = 901.0), 11_000).speech(13_000).verdict())
        val routeRemoved = fresh(car(nextTurnM = 40.0)).onVehicle(car(nextTurnM = null), 20_000)
        assertEquals(held, routeRemoved.speech(22_999).verdict())
        assertEquals(permit, routeRemoved.speech(23_000).verdict())
    }

    @Test fun guidanceIgnoresStraightAndTunnelOnlyWhenTheNearestManeuverMatches() {
        fun route(vararg m: Maneuver) = RouteAhead(maneuvers = m.toList())
        fun man(kind: String, at: Double) = Maneuver(kind, "$kind@$at", at, branch = false)
        val held = HOLD to Rule.GUIDANCE_NEAR
        data class Row(val name: String, val nextTurnM: Double, val route: RouteAhead?, val speech: Pair<RadioAction, Rule>)
        listOf(
            Row("straight matches", 200.0, route(man("STRAIGHT", 200.0)), permit),
            Row("tunnel within drift", 205.0, route(man("TUNNEL", 200.0)), permit),
            Row("straight does not match", 200.0, route(man("STRAIGHT", 1_000.0)), held),
            Row("left matches", 200.0, route(man("LEFT", 200.0)), held),
            Row("exit matches", 200.0, route(man("EXIT_IC_R", 200.0)), held),
            Row("later straight must not describe the first", 200.0, route(man("LEFT", 200.0), man("STRAIGHT", 200.0)), held),
            Row("no maneuver metadata", 200.0, RouteAhead(), held),
            Row("no route object", 200.0, null, held),
        ).forEach { row ->
            val p = fresh(car(nextTurnM = row.nextTurnM, route = row.route))
            assertEquals(row.name, row.speech, p.speech(0).verdict())
            assertEquals(row.name, permit, p.song(0).verdict())
        }
        val turnThenStraight = fresh(car(nextTurnM = 200.0, route = route(man("LEFT", 200.0))))
            .onVehicle(car(nextTurnM = 150.0, route = route(man("STRAIGHT", 150.0))), 5_000)
        assertEquals(held, turnThenStraight.speech(7_999).verdict())
        assertEquals(permit, turnThenStraight.speech(8_000).verdict())
    }

    @Test fun listedCautionsWithinThreeHundredMetersHoldSpeechOnlyAndReleaseImmediately() {
        val held = HOLD to Rule.CAUTION_AHEAD
        fun withCaution(kind: String, at: Int) = fresh(car(route = RouteAhead(cautions = listOf(Caution(kind, at)))))
        listOf(
            "SCHOOL_ZONE", "FOG_AREA", "ACCIDENT_PRONE_AREA", "RAILROAD_CROSSING", "WRONG_WAY_DRIVING_ALERT",
            "SLIPPERY_ROAD_ALERT", "DOWNHILL_CAUTION_AREA", "NARROW_ROAD", "SPEED_BUMP", "FALLING_ROCK_AREA",
            "WILDLIFE_CROSSING", "ROAD_DAMAGE_ALERT", "HIGHWAY_CONSTRUCTION",
        ).forEach { kind ->
            assertEquals(kind, held, withCaution(kind, 300).speech(0).verdict())
            assertEquals(kind, permit, withCaution(kind, 300).song(0).verdict())
        }
        assertEquals(held, withCaution("SCHOOL_ZONE", 0).speech(0).verdict())
        assertEquals(permit, withCaution("SCHOOL_ZONE", 301).speech(0).verdict())
        assertEquals(permit, withCaution("SCHOOL_ZONE", -1).speech(0).verdict())
        assertEquals(permit, withCaution("BRIDGE_AHEAD", 100).speech(0).verdict())
        val mixed = RouteAhead(cautions = listOf(Caution("BRIDGE_AHEAD", 10), Caution("SPEED_BUMP", 900)))
        assertEquals(permit, fresh(car(route = mixed)).speech(0).verdict())
        val cleared = withCaution("SPEED_BUMP", 100).onVehicle(car(route = RouteAhead()), 0)
        assertEquals(permit, cleared.speech(0).verdict())
    }

    @Test fun userOffPersistsThroughVehicleMuteAndExplicitOnNeverOverridesActiveBlocks() {
        var p = fresh(car(warning = true)).onCommand(RadioCommand.OFF)
        assertBoth(MUTE to Rule.WARNING, p, 0)
        p = p.onVehicle(car(warning = false), 10_000)
        assertBoth(MUTE to Rule.WARNING, p, 19_999)
        assertBoth(OFF_AIR to Rule.USER_OFF, p, 20_000)
        assertBoth(OFF_AIR to Rule.USER_OFF, p.onVehicle(car(speed = 50.0), 90_000), 90_000)
        assertBoth(permit, p.onCommand(RadioCommand.ON), 20_000)
        assertBoth(MUTE to Rule.WARNING, fresh(car(warning = true)).onCommand(RadioCommand.OFF).onCommand(RadioCommand.ON), 0)
        val braked = brake(fresh(car()), 0).onCommand(RadioCommand.OFF).onCommand(RadioCommand.ON)
        assertBoth(MUTE to Rule.HARD_BRAKE, braked, 9_999)
        assertBoth(permit, braked, 10_000)
    }

    @Test fun skipDiscardsOnlyCurrentSegmentWithoutClearingOffOrReleasingAMute() {
        val clean = fresh(car())
        kinds.forEach { kind ->
            assertEquals(SKIP to Rule.USER_SKIP, clean.decide(kind, 0, skipRequested = true).verdict())
            assertEquals(permit, clean.decide(kind, 0).verdict())
            assertEquals(OFF_AIR to Rule.USER_OFF, clean.onCommand(RadioCommand.OFF).decide(kind, 0, true).verdict())
            assertEquals(MUTE to Rule.WARNING, fresh(car(warning = true)).decide(kind, 0, true).verdict())
            assertEquals(SKIP to Rule.USER_SKIP, fresh(car(turn = true)).decide(kind, 0, true).verdict())
        }
    }

    @Test fun overlappingReasonsStillApplyAfterEachHigherPriorityOneClears() {
        var v = car(
            speed = 2.0, gear = Gear.REVERSE, door = true, turn = true, warning = true, nextTurnM = 100.0,
            route = RouteAhead(cautions = listOf(Caution("SCHOOL_ZONE", 50))),
        )
        var p = fresh(v)
            .onEvent(VehicleEvent(Ev.HARD_BRAKE, v, 0))
            .onEvent(VehicleEvent(Ev.DRIVING_STARTED, v, 0))
        fun at(t: Long, rule: Rule, action: RadioAction = if (rule <= Rule.USER_OFF) MUTE else HOLD) =
            assertEquals("speech@$t", action to rule, p.speech(t).verdict())
        at(0, Rule.HARD_BRAKE)
        at(10_000, Rule.WARNING)
        v = v.copy(warningActive = false); p = p.onVehicle(v, 11_000)
        at(20_999, Rule.WARNING); at(21_000, Rule.REVERSE)
        v = v.copy(gear = Gear.DRIVE); p = p.onVehicle(v, 22_000)
        at(26_999, Rule.REVERSE); at(27_000, Rule.PASSENGER_DOOR_OPEN)
        v = v.copy(passengerDoorOpen = false); p = p.onVehicle(v, 28_000)
        at(37_999, Rule.PASSENGER_DOOR_OPEN); at(38_000, Rule.TURN_SIGNAL)
        assertEquals(permit, p.song(38_000).verdict())
        v = v.copy(turnSignalOn = false); p = p.onVehicle(v, 39_000)
        at(41_999, Rule.TURN_SIGNAL); at(42_000, Rule.GUIDANCE_NEAR)
        v = v.copy(nextTurnMeters = null); p = p.onVehicle(v, 43_000)
        at(45_999, Rule.GUIDANCE_NEAR); at(46_000, Rule.CAUTION_AHEAD)
        v = v.copy(route = null); p = p.onVehicle(v, 47_000)
        assertEquals(permit, p.speech(47_000).verdict())
    }

    @Test fun reevaluateAtIsTheEarliestPendingDeadlineAmongRulesForThatKind() {
        val p = brake(fresh(car(warning = true)), 0).onVehicle(car(warning = false), 8_000)
        assertEquals(RadioDecision(MUTE, Rule.HARD_BRAKE, 10_000), p.song(9_000))
        val withTurn = fresh(car(turn = true)).onVehicle(car(turn = false), 1_000)
        assertEquals(RadioDecision(HOLD, Rule.TURN_SIGNAL, 4_000), withTurn.speech(1_000))
        assertEquals(RadioDecision(PLAY, Rule.DEFAULT_PERMIT, null), withTurn.song(1_000))
    }

    private class Rig {
        var policy = RadioPolicyState()
        var now = 0L
        private val adapter = VehicleEventAdapter { policy = policy.onEvent(it) }

        fun feed(afterMs: Long, vehicle: VehicleState) {
            now += afterMs
            adapter.update(vehicle, now)
            policy = policy.onVehicle(vehicle, now)
        }
    }

    @Test fun adapterCarpoolTripHoldsSpeechOnlyAfterDrivingStarts() {
        val r = Rig()
        r.feed(1_000, car(speed = 0.0, gear = Gear.PARK))
        r.feed(1_000, car(speed = 0.0, gear = Gear.PARK, door = true))
        r.feed(1_000, car(speed = 0.0, gear = Gear.PARK, door = false))
        r.feed(1_000, car(3.0))
        assertBoth(permit, r.policy, r.now)
        r.feed(1_000, car(40.0))
        assertEquals(HOLD to Rule.DRIVING_STARTED, r.policy.speech(r.now).verdict())
        assertEquals(permit, r.policy.song(r.now).verdict())
        assertEquals(HOLD to Rule.DRIVING_STARTED, r.policy.speech(14_999).verdict())
        assertEquals(permit, r.policy.speech(15_000).verdict())
    }

    @Test fun adapterHardBrakeWithParkAndStopAtTheSameTimestampMutesAllAudio() {
        val r = Rig()
        r.feed(1_000, car(60.0))
        r.feed(10_000, car(61.0))
        r.feed(500, car(0.0, gear = Gear.PARK))
        assertEquals(11_500L, r.now)
        assertBoth(MUTE to Rule.HARD_BRAKE, r.policy, 21_499)
        assertBoth(permit, r.policy, 21_500)
    }

    @Test fun adapterDrivingStartedAndQuietRequiredInOneUpdateOverlapAndExpireIndependently() {
        val r = Rig()
        r.feed(1_000, car(speed = 0.0, gear = Gear.PARK))
        r.feed(1_000, car(40.0, turn = true))
        assertEquals(RadioDecision(HOLD, Rule.TURN_SIGNAL, 12_000), r.policy.speech(2_000))
        r.feed(1_000, car(40.0, turn = false))
        assertEquals(RadioDecision(HOLD, Rule.TURN_SIGNAL, 6_000), r.policy.speech(3_000))
        assertEquals(HOLD to Rule.DRIVING_STARTED, r.policy.speech(6_000).verdict())
        assertEquals(permit, r.policy.speech(12_000).verdict())
    }

    @Test fun adapterClearedEventsOnTrueToNullAreNotMistakenForRecovery() {
        val r = Rig()
        r.feed(1_000, car(30.0, warning = true, turn = true))
        r.feed(11_000, car(30.0, warning = null, turn = null))
        assertBoth(MUTE to Rule.WARNING, r.policy, 12_000)
        r.feed(1_000, car(30.0, warning = false, turn = null))
        assertBoth(MUTE to Rule.WARNING, r.policy, 22_999)
        assertEquals(HOLD to Rule.TURN_SIGNAL, r.policy.speech(23_000).verdict())
        assertEquals(permit, r.policy.song(23_000).verdict())
        r.feed(11_000, car(30.0, warning = false, turn = false))
        assertEquals(HOLD to Rule.TURN_SIGNAL, r.policy.speech(26_999).verdict())
        assertEquals(permit, r.policy.speech(27_000).verdict())
    }
}
