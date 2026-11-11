package kr.seatmate.app.radio

import kr.seatmate.app.vehicle.Gear
import kr.seatmate.app.vehicle.VehicleEvent
import kr.seatmate.app.vehicle.VehicleEventAdapter
import kr.seatmate.app.vehicle.VehicleEventType
import kr.seatmate.app.vehicle.VehicleState
import kotlin.math.abs

/** What is about to be played. Songs are exempt from the speech-only holds. */
enum class RadioKind { SPEECH, SONG }

/** HOLD waits for speech, MUTE silences all audio, SKIP discards this segment, OFF_AIR ends playback. */
enum class RadioAction { PLAY, HOLD, SKIP, MUTE, OFF_AIR }

/** Declared in priority order: the first blocking rule is the one returned. */
enum class RadioRule {
    HARD_BRAKE, WARNING, REVERSE, PASSENGER_DOOR_OPEN,
    USER_OFF, USER_SKIP,
    TURN_SIGNAL, GUIDANCE_NEAR, CAUTION_AHEAD, DRIVING_STARTED, SIGNAL_UNKNOWN,
    DEFAULT_PERMIT,
}

/** Persistent user input. A segment-scoped skip is supplied to [RadioPolicyState.decide]. */
enum class RadioCommand { OFF, ON }

/**
 * [reevaluateAtMillis] = earliest pending cooldown deadline among the rules that apply to the asked
 * kind (the decision may stay blocked if another reason remains).
 * null = nothing is timed: only a new sample, event or command can change the decision.
 */
data class RadioDecision(val action: RadioAction, val rule: RadioRule, val reevaluateAtMillis: Long?) {
    val playable: Boolean get() = action == RadioAction.PLAY
}

/**
 * A blocker that is on while [active] and keeps blocking until [untilMillis] after it was released.
 * The deadline itself is already clear: `now >= untilMillis` permits playback.
 */
data class Latch(val active: Boolean = false, val untilMillis: Long? = null) {
    fun blocks(now: Long) = active || (untilMillis != null && now < untilMillis)
    fun engage() = if (active) this else Latch(active = true)
    /** Releasing an inactive latch is a no-op, so repeated "safe" samples never restart the cooldown. */
    fun release(now: Long, cooldownMs: Long) = if (active) Latch(untilMillis = now + cooldownMs) else this
    /** A known sample moves the latch; `null` (signal lost) never counts as recovery. */
    fun follow(signal: Boolean?, now: Long, cooldownMs: Long) = when (signal) {
        true -> engage()
        false -> release(now, cooldownMs)
        null -> this
    }
}

private class Reason(val rule: RadioRule, val blocked: Boolean, val pendingUntil: Long?)

/**
 * Pure radio policy: an immutable state advanced by vehicle samples, adapter events and user commands,
 * all with a caller-supplied monotonic millisecond clock. Nothing here reads a clock or schedules work.
 *
 * Feed every [VehicleState] to [onVehicle] and every [VehicleEvent] to [onEvent] (the two are
 * independent, so order and same-timestamp batches do not matter), then ask [decide].
 * A newly created state knows no signals: speech is held (unknown speed/gear), songs play.
 *
 * Out of scope (owned elsewhere, not placeholders here): server events and rate limits, API clients,
 * the queue, resume seek offsets, the 60 s segment discard (controller), audio focus, player actions
 * and seeking, and airbag/steering data that A does not provide.
 */
data class RadioPolicyState(
    val vehicle: VehicleState = VehicleState(),
    val userOff: Boolean = false,
    val hardBrakeUntil: Long? = null,
    val drivingStartedUntil: Long? = null,
    val warning: Latch = Latch(),
    val reverse: Latch = Latch(),
    val passengerDoor: Latch = Latch(),
    val turnSignal: Latch = Latch(),
    val guidance: Latch = Latch(),
) {
    /**
     * Updates every reason from one sample. A signal that was never observed true imposes nothing;
     * one that goes missing after being active stays active until an explicit known-safe sample.
     * Guidance is the exception: A has no route-validity marker, so `nextTurnMeters == null` means the
     * route is gone and releases it (with its cooldown).
     */
    fun onVehicle(next: VehicleState, atMillis: Long): RadioPolicyState {
        val moving = next.speedKmh.let { it != null && it > 0.0 }
        return copy(
            vehicle = next,
            warning = warning.follow(next.warningActive, atMillis, WARNING_COOLDOWN_MS),
            reverse = when (next.gear) {
                Gear.REVERSE -> reverse.engage()
                Gear.UNKNOWN -> reverse
                Gear.PARK, Gear.NEUTRAL, Gear.DRIVE -> reverse.release(atMillis, REVERSE_COOLDOWN_MS)
            },
            passengerDoor = when (next.passengerDoorOpen) {
                true -> if (moving) passengerDoor.engage() else passengerDoor
                false -> passengerDoor.release(atMillis, DOOR_COOLDOWN_MS)
                null -> passengerDoor
            },
            turnSignal = turnSignal.follow(next.turnSignalOn, atMillis, TURN_COOLDOWN_MS),
            guidance = if (guidanceNear(next)) guidance.engage() else guidance.release(atMillis, GUIDANCE_COOLDOWN_MS),
        )
    }

    /**
     * Only A's HARD_BRAKE and DRIVING_STARTED carry policy meaning, both timed from `event.atMillis`.
     * The *_CLEARED events are ignored on purpose: A also emits them on true->null, which is not recovery.
     */
    fun onEvent(event: VehicleEvent): RadioPolicyState = when (event.type) {
        VehicleEventType.HARD_BRAKE ->
            copy(hardBrakeUntil = maxOf(hardBrakeUntil ?: Long.MIN_VALUE, event.atMillis + HARD_BRAKE_MUTE_MS))
        VehicleEventType.DRIVING_STARTED ->
            copy(drivingStartedUntil = maxOf(drivingStartedUntil ?: Long.MIN_VALUE, event.atMillis + DRIVING_STARTED_HOLD_MS))
        else -> this
    }

    fun onCommand(command: RadioCommand): RadioPolicyState = when (command) {
        RadioCommand.OFF -> copy(userOff = true)
        RadioCommand.ON -> copy(userOff = false)
    }

    /**
     * [skipRequested] applies to the current segment only; the controller consumes it when SKIP is
     * returned. It does not change policy state and cannot bypass a vehicle mute or user OFF.
     */
    fun decide(kind: RadioKind, nowMillis: Long, skipRequested: Boolean = false): RadioDecision {
        val reasons = buildList {
            add(timed(RadioRule.HARD_BRAKE, hardBrakeUntil, nowMillis))
            add(latched(RadioRule.WARNING, warning, nowMillis))
            add(latched(RadioRule.REVERSE, reverse, nowMillis))
            add(latched(RadioRule.PASSENGER_DOOR_OPEN, passengerDoor, nowMillis))
            add(Reason(RadioRule.USER_OFF, userOff, null))
            add(Reason(RadioRule.USER_SKIP, skipRequested, null))
            if (kind == RadioKind.SPEECH) {
                add(latched(RadioRule.TURN_SIGNAL, turnSignal, nowMillis))
                add(latched(RadioRule.GUIDANCE_NEAR, guidance, nowMillis))
                add(Reason(RadioRule.CAUTION_AHEAD, cautionAhead(vehicle), null))
                add(timed(RadioRule.DRIVING_STARTED, drivingStartedUntil, nowMillis))
                add(Reason(RadioRule.SIGNAL_UNKNOWN, vehicle.speedKmh == null || vehicle.gear == Gear.UNKNOWN, null))
            }
        }
        val top = reasons.firstOrNull { it.blocked } ?: return RadioDecision(RadioAction.PLAY, RadioRule.DEFAULT_PERMIT, null)
        val action = when (top.rule) {
            RadioRule.HARD_BRAKE, RadioRule.WARNING, RadioRule.REVERSE, RadioRule.PASSENGER_DOOR_OPEN -> RadioAction.MUTE
            RadioRule.USER_OFF -> RadioAction.OFF_AIR
            RadioRule.USER_SKIP -> RadioAction.SKIP
            else -> RadioAction.HOLD
        }
        return RadioDecision(action, top.rule, reasons.filter { it.blocked }.mapNotNull { it.pendingUntil }.minOrNull())
    }

    private fun timed(rule: RadioRule, until: Long?, now: Long) =
        Reason(rule, until != null && now < until, until?.takeIf { now < it })

    private fun latched(rule: RadioRule, latch: Latch, now: Long) =
        Reason(rule, latch.blocks(now), if (latch.active) null else latch.untilMillis?.takeIf { now < it })

    private fun guidanceNear(v: VehicleState): Boolean {
        val meters = v.nextTurnMeters ?: return false
        if (meters > VehicleEventAdapter.GUIDANCE_METERS) return false
        // Only the nearest maneuver can be trusted to describe nextTurnMeters, and only when it agrees with it.
        val nearest = v.route?.maneuvers?.firstOrNull()
        val notATurn = nearest != null && abs(nearest.distanceM - meters) <= MANEUVER_MATCH_M && nearest.kind in NON_TURN_KINDS
        return !notATurn
    }

    private fun cautionAhead(v: VehicleState) =
        v.route?.cautions.orEmpty().any { it.kind in CAUTION_KINDS && it.distanceM in 0..CAUTION_METERS }

    private companion object {
        const val HARD_BRAKE_MUTE_MS = 10_000L
        const val WARNING_COOLDOWN_MS = 10_000L
        const val REVERSE_COOLDOWN_MS = 5_000L
        const val DOOR_COOLDOWN_MS = 10_000L
        const val TURN_COOLDOWN_MS = 3_000L
        const val GUIDANCE_COOLDOWN_MS = 3_000L
        const val DRIVING_STARTED_HOLD_MS = 10_000L
        const val CAUTION_METERS = 300
        /** nextTurnMeters and the nearest maneuver come from separate callbacks, so allow a little drift. */
        const val MANEUVER_MATCH_M = 10.0
        val NON_TURN_KINDS = setOf("STRAIGHT", "TUNNEL")
        val CAUTION_KINDS = setOf(
            "SCHOOL_ZONE", "FOG_AREA", "ACCIDENT_PRONE_AREA", "RAILROAD_CROSSING", "WRONG_WAY_DRIVING_ALERT",
            "SLIPPERY_ROAD_ALERT", "DOWNHILL_CAUTION_AREA", "NARROW_ROAD", "SPEED_BUMP", "FALLING_ROCK_AREA",
            "WILDLIFE_CROSSING", "ROAD_DAMAGE_ALERT", "HIGHWAY_CONSTRUCTION",
        )
    }
}
