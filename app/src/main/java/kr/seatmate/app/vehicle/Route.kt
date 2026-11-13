package kr.seatmate.app.vehicle

/**
 * The road ahead on the active route, for the radio to talk about ("갈 길").
 * All lists come from the Pleos navigation app; empty = nothing reported (or no route).
 */
data class RouteAhead(
    /** Upcoming turn-by-turn instructions, nearest first. */
    val maneuvers: List<Maneuver> = emptyList(),
    /** Congested sections on the route. */
    val jams: List<Jam> = emptyList(),
    /** Accidents, road works, events, disasters on the route. */
    val incidents: List<Incident> = emptyList(),
    /** School zones, fog areas, speed bumps, ... ahead. */
    val cautions: List<Caution> = emptyList(),
    val waypoints: List<Stop> = emptyList(),
    /** Total time lost in congestion on the route, minutes. */
    val delayMin: Int? = null,
)

/**
 * One instruction. [kind] is the Pleos TurnType without "TURN_" (e.g. "EXIT_IC_R", "RESTAREA", "TOLL").
 * [distanceM] = metres from the car to this instruction.
 * [branch] = a place where the driver could leave the route: IC exit, rest area, service area ("갈 수도 있는 길").
 */
data class Maneuver(val kind: String, val description: String, val distanceM: Double, val branch: Boolean)

/** [level] = FAST / MODERATE / SLOW / HEAVY. [startM] = offset of the section along the route (from the start or the car; not yet checked while moving). */
data class Jam(
    val level: String, val roadName: String, val fromName: String, val toName: String,
    val startM: Double, val lengthM: Double, val avgKmh: Double,
)

/** [kind] = ACCIDENT / ROAD_DAMAGE / REPAIRING / EVENT / DISASTER / ETC. */
data class Incident(val kind: String, val description: String, val latitude: Double, val longitude: Double)

data class Caution(val kind: String, val distanceM: Int)

data class Stop(val name: String, val remainingM: Int, val remainingMin: Int)

/**
 * A place the driver might go instead ("갈 수도 있는 곳"): saved home/office/favourites and recent
 * destinations. [distanceM]/[etaMin] come from a navigation trip estimate; null until it answers.
 */
data class Place(
    val name: String, val kind: String, val latitude: Double, val longitude: Double,
    val distanceM: Int? = null, val etaMin: Int? = null,
)

/** TurnTypes where the driver can leave the route. */
fun isBranch(kind: String) = kind.startsWith("EXIT_IC") || kind == "RESTAREA" || kind == "ENTER_SERVICEAREA"
