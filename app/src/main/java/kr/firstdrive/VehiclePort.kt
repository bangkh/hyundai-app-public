package kr.firstdrive

import org.json.JSONObject

interface VehiclePort {
    fun start()
    fun snapshot(): JSONObject
    fun canInteract(): Boolean
    fun execute(action: String, done: (String) -> Unit)
    fun stop()
    fun close() { stop() }
}
