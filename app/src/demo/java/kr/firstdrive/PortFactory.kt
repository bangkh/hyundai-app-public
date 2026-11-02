package kr.firstdrive
import android.content.Context
import org.json.JSONObject
object PortFactory {
    fun create(context: Context): VehiclePort = object : VehiclePort {
        override fun start() {}
        override fun snapshot() = JSONObject().put("source", "demo")
        override fun canInteract() = true
        override fun execute(action: String, done: (String) -> Unit) { done("시뮬레이션 전용") }
        override fun stop() {}
    }
}
