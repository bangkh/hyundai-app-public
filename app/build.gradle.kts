plugins { id("com.android.application"); id("org.jetbrains.kotlin.android") }
android {
    namespace = "kr.firstdrive"
    compileSdk = 35
    useLibrary("android.car")
    defaultConfig { applicationId = "kr.firstdrive"; minSdk = 28; targetSdk = 34; versionCode = 1; versionName = "0.1.0" }
    buildFeatures { buildConfig = true }
    flavorDimensions += "vehicle"
    productFlavors {
        create("demo") { dimension = "vehicle"; applicationIdSuffix = ".demo"; buildConfigField("boolean", "SIMULATION", "true") }
        create("pleos") { dimension = "vehicle"; buildConfigField("boolean", "SIMULATION", "false") }
    }
    compileOptions { sourceCompatibility = JavaVersion.VERSION_17; targetCompatibility = JavaVersion.VERSION_17 }
    kotlinOptions { jvmTarget = "17" }
}
dependencies { "pleosImplementation"("ai.pleos.playground:Vehicle:2.3.2") }
