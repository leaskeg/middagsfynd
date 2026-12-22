import java.util.Properties

plugins {
    id("com.android.application")
}

// Signering: läses från android/keystore.properties (lokalt) eller miljövariabler (GitHub Actions).
// Filen och nyckeln ska ALDRIG checkas in i git.
val keyProps = Properties().apply {
    val f = rootProject.file("keystore.properties")
    if (f.exists()) f.inputStream().use { load(it) }
}
fun signingValue(prop: String, env: String): String? =
    keyProps.getProperty(prop) ?: System.getenv(env)

val siteUrl: String = (project.findProperty("middagsfynd.siteUrl") as String?)?.trim().orEmpty()

android {
    namespace = "se.middagsfynd.app"
    compileSdk = 36

    defaultConfig {
        applicationId = "se.middagsfynd.app"
        minSdk = 24
        targetSdk = 36
        versionCode = (System.getenv("VERSION_CODE") ?: "7").toInt()
        versionName = System.getenv("VERSION_NAME") ?: "1.0.4"
        buildConfigField("String", "SITE_URL", "\"$siteUrl\"")
    }

    signingConfigs {
        create("release") {
            val store = signingValue("storeFile", "MF_KEYSTORE_PATH")
            if (store != null) {
                storeFile = file(store)
                storePassword = signingValue("storePassword", "MF_KEYSTORE_PASSWORD")
                keyAlias = signingValue("keyAlias", "MF_KEY_ALIAS")
                keyPassword = signingValue("keyPassword", "MF_KEY_PASSWORD")
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            val rel = signingConfigs.getByName("release")
            if (rel.storeFile != null) signingConfig = rel
        }
    }

    buildFeatures {
        buildConfig = true
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

dependencies {
    implementation("androidx.webkit:webkit:1.14.0")
    // "Det finns en uppdatering" från Google Play
    implementation("com.google.android.play:app-update:2.1.0")
    // app-update drar in fragment 1.0.0, som Play Console flaggar som föråldrad
    implementation("androidx.fragment:fragment:1.9.2")
}
