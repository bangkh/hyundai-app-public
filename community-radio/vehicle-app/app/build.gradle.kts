plugins { id("com.android.application"); id("org.jetbrains.kotlin.android") }
android {
    namespace = "com.communityradio.vehicle"
    compileSdk = 35
    defaultConfig { applicationId = "com.communityradio.vehicle"; minSdk = 28; targetSdk = 35; versionCode = 1; versionName = "0.1.0-scaffold" }
    compileOptions { sourceCompatibility = JavaVersion.VERSION_17; targetCompatibility = JavaVersion.VERSION_17 }
    kotlinOptions { jvmTarget = "17" }
}
dependencies {
    implementation("androidx.media3:media3-exoplayer:1.6.1")
    implementation("androidx.media3:media3-session:1.6.1")
}
