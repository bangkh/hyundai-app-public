package kr.seatmate.app

import ai.pleos.playground.vehicle.Vehicle
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.wrapContentSize
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.ui.Modifier

/** Skeleton screen: shows whether the Pleos Vehicle SDK initializes (not yet a live vehicle read). Replace as features land. */
class MainActivity : ComponentActivity() {
    private var vehicle: Vehicle? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val status = try {
            vehicle = Vehicle(this).also { it.initialize() }
            "Pleos Vehicle SDK 초기화됨"
        } catch (e: Exception) {
            "Pleos Vehicle SDK 초기화 실패: ${e.message}"
        }
        setContent {
            MaterialTheme {
                Surface(Modifier.fillMaxSize()) {
                    Text("옆자리 · $status", Modifier.wrapContentSize(), style = MaterialTheme.typography.headlineMedium)
                }
            }
        }
    }

    override fun onDestroy() {
        runCatching { vehicle?.release() }
        super.onDestroy()
    }
}
