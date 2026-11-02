package kr.firstdrive

import android.car.Car
import android.car.VehicleGear
import android.car.VehiclePropertyIds
import android.car.drivingstate.CarUxRestrictionsManager
import android.car.hardware.CarPropertyValue
import android.car.hardware.property.CarPropertyManager
import android.content.Context
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import ai.pleos.playground.vehicle.Vehicle
import org.json.JSONObject
import java.util.concurrent.Executors
import java.util.concurrent.ScheduledFuture
import java.util.concurrent.TimeUnit

object PortFactory { fun create(context: Context): VehiclePort = PleosPort(context) }

/** AAOS property bridge. Pleos Vehicle service lifecycle is wired separately.
 * Unsupported properties or non-granted permissions are never replaced by simulated values.
 */
class PleosPort(private val context: Context) : VehiclePort {
    private val worker = Executors.newSingleThreadScheduledExecutor()
    private val main = Handler(Looper.getMainLooper())
    private var task: ScheduledFuture<*>? = null
    private var car: Car? = null
    private var vehicle: Vehicle? = null
    @Volatile private var manager: CarPropertyManager? = null
    @Volatile private var ux: CarUxRestrictionsManager? = null
    @Volatile private var state = JSONObject().put("source", "pleos-aaos")
    @Volatile private var sampleAt = 0L
    @Volatile private var running = false
    @Volatile private var generation = 0
    private fun value(id: Int, area: Int = 0): Any? = try {
        manager?.getProperty<Any>(id, area)?.takeIf { it.status == CarPropertyValue.STATUS_AVAILABLE }?.value
    } catch (_: Exception) { null }
    private fun climateArea(id: Int): Int? = try {
        manager?.getCarPropertyConfig(id)?.areaIds?.firstOrNull { it and 1 == 1 }
    } catch (_: Exception) { null }
    private fun writeAllowed(id: Int, area: Int?): Boolean = try {
        val config = manager?.getCarPropertyConfig(id)
        area != null && config != null && config.access == 3 && config.areaIds.contains(area)
    } catch (_: Exception) { false }
    override fun start() {
        if (running) return
        running = true
        val current = ++generation
        try { vehicle = Vehicle(context).also { it.initialize() } } catch (_: Exception) { vehicle = null }
        try {
            car = Car.createCar(context, main, Car.CAR_WAIT_TIMEOUT_DO_NOT_WAIT) { connected, available ->
                if (!running || generation != current) { connected.disconnect() }
                else if (available) {
                    manager = connected.getCarManager(Car.PROPERTY_SERVICE) as? CarPropertyManager
                    ux = connected.getCarManager(Car.CAR_UX_RESTRICTION_SERVICE) as? CarUxRestrictionsManager
                } else { manager = null; ux = null; sampleAt = 0 }
            }
        } catch (_: Exception) { manager = null; ux = null }
        task = worker.scheduleWithFixedDelay({ if (running && generation == current) refresh() }, 0, 500, TimeUnit.MILLISECONDS)
    }
    private fun refresh() {
        val expectedGeneration = generation
        val beganAt = SystemClock.elapsedRealtime()
        val speed = (value(VehiclePropertyIds.PERF_VEHICLE_SPEED) as? Float)?.takeIf { it.isFinite() }
        val gear = value(VehiclePropertyIds.GEAR_SELECTION) as? Int
        val parking = value(VehiclePropertyIds.PARKING_BRAKE_ON) as? Boolean
        val unrestricted = try { ux?.currentCarUxRestrictions?.isRequiresDistractionOptimization == false } catch (_: Exception) { false }
        val recircArea = climateArea(VehiclePropertyIds.HVAC_RECIRC_ON)
        val frontArea = climateArea(VehiclePropertyIds.HVAC_DEFROSTER)
        val recirc = recircArea?.let { value(VehiclePropertyIds.HVAC_RECIRC_ON, it) as? Boolean }
        val defrost = frontArea?.let { value(VehiclePropertyIds.HVAC_DEFROSTER, it) as? Boolean }
        val safe = speed == 0f && (gear == VehicleGear.GEAR_PARK || parking == true) && unrestricted
        if (!running || generation != expectedGeneration) return
        state = JSONObject().put("source", "pleos-aaos")
            .put("speed", speed?.toDouble() ?: JSONObject.NULL)
            .put("parked", safe).put("restricted", !unrestricted)
            .put("recirc", recirc ?: JSONObject.NULL).put("defrost", defrost ?: JSONObject.NULL)
            .put("control", writeAllowed(VehiclePropertyIds.HVAC_RECIRC_ON, recircArea) && writeAllowed(VehiclePropertyIds.HVAC_DEFROSTER, frontArea))
            .put("sdkInitialized", vehicle != null)
        sampleAt = beganAt
    }
    override fun canInteract(): Boolean = running && SystemClock.elapsedRealtime() - sampleAt < 1500L && state.optBoolean("parked", false)
    override fun snapshot(): JSONObject = JSONObject(state.toString()).put("fresh", running && SystemClock.elapsedRealtime() - sampleAt < 1500L)
    override fun execute(action: String, done: (String) -> Unit) {
        val current = generation
        worker.execute {
            if (action != "defog" || !running || current != generation) { done("실행 조건이 만료됐어요."); return@execute }
            refresh()
            if (!canInteract()) { done("정차 상태를 확인하지 못했어요."); return@execute }
            val recircArea = climateArea(VehiclePropertyIds.HVAC_RECIRC_ON)
            val frontArea = climateArea(VehiclePropertyIds.HVAC_DEFROSTER)
            if (!writeAllowed(VehiclePropertyIds.HVAC_RECIRC_ON, recircArea) || !writeAllowed(VehiclePropertyIds.HVAC_DEFROSTER, frontArea)) {
                done("이 차량에서는 공조 제어 권한 또는 기능을 사용할 수 없어요."); return@execute
            }
            try {
                // Only the two approved comfort actions exist in this adapter.
                manager!!.setBooleanProperty(VehiclePropertyIds.HVAC_RECIRC_ON, recircArea!!, false)
                refresh()
                if (!canInteract() || current != generation) { done("외기 요청 후 주차 조건이 바뀌어 후속 실행을 중단했어요."); return@execute }
                manager!!.setBooleanProperty(VehiclePropertyIds.HVAC_DEFROSTER, frontArea!!, true)
                verify(current, 0, done)
            } catch (_: Exception) { done("제어 결과를 확인하지 못했어요. 차량 공조 화면에서 확인해 주세요.") }
        }
    }
    private fun verify(current: Int, attempt: Int, done: (String) -> Unit) {
        if (!running || current != generation) { done("이용이 종료되어 결과 확인을 중단했어요."); return }
        refresh()
        val outside = !state.isNull("recirc") && !state.getBoolean("recirc")
        val front = !state.isNull("defrost") && state.getBoolean("defrost")
        if (outside && front) done("외기 전환과 앞유리 김서림 제거 켜짐을 확인했어요.")
        else if (attempt >= 10) done("외기 전환: ${if (outside) "확인" else "미확인"} / 김서림 제거: ${if (front) "확인" else "미확인"}. 공조 화면에서 확인해 주세요.")
        else worker.schedule({ verify(current, attempt + 1, done) }, 500, TimeUnit.MILLISECONDS)
    }
    override fun close() { stop(); worker.shutdown() }
    override fun stop() {
        running = false; generation++; sampleAt = 0; task?.cancel(false)
        manager = null; ux = null
        car?.disconnect(); car = null
        // Queue release after in-flight worker calls, avoiding IPC release during execution.
        val oldVehicle = vehicle; vehicle = null
        worker.execute { try { oldVehicle?.release() } catch (_: Exception) {} }
    }
}
