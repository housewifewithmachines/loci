import java.net.URI
import java.util.Properties

plugins {
    id("com.android.application")
}

// Signing: -Pkeystore=<path to keystore.properties>; storeFile inside it is looked up next to that file. An app is only ever
// replaced by one with the same signature, so keep the key. Without it a release build refuses, unless -Punsigned (a debug key).
val keyFile = (project.findProperty("keystore") as String?)?.let { file(it) }
val signing = Properties().apply { if (keyFile != null && keyFile.exists()) keyFile.inputStream().use { load(it) } }
val unsigned = project.hasProperty("unsigned")

android {
    namespace = "org.loci.app"
    compileSdk = 36
    buildToolsVersion = "36.0.0"

    defaultConfig {
        applicationId = "org.loci.app"
        minSdk = 33
        targetSdk = 36
        versionCode = 7
        versionName = "0.5"
        // -Paddress=https://loci.example builds an app that knows where to go; without it, it asks once.
        resValue("string", "preset", (project.findProperty("address") as String?) ?: "")
        // -Pplaces="Name|https://address|a line;Name|https://address" builds an app that asks which Loci to open.
        // Logins are kept by host, not by port: two places on one host would get each other's.
        val places = (project.findProperty("places") as String?) ?: ""
        val hosts = places.split(";").filter { it.isNotBlank() }.map { place ->
            val (name, address) = (place.split("|") + "").take(2).map(String::trim)
            val url = runCatching { URI(if ("://" in address) address else "https://$address") }.getOrNull()
            require(name.isNotEmpty() && url?.host != null && url.scheme.equals("https", true) && url.userInfo == null) { "-Pplaces: \"$place\" is not \"Name|https://address\"." }
            url!!.host.lowercase().trimEnd('.')
        }
        require(hosts.size == hosts.toSet().size) { "-Pplaces: every place needs a host name of its own; logins are kept by host, not by port." }
        resValue("string", "places", places)
    }

    signingConfigs {
        if (signing.isNotEmpty()) {
            create("release") {
                storeFile = File(keyFile!!.parentFile, signing.getProperty("storeFile"))
                storePassword = signing.getProperty("storePassword")
                keyAlias = signing.getProperty("keyAlias")
                keyPassword = signing.getProperty("keyPassword")
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            signingConfig = when {
                signing.isNotEmpty() -> signingConfigs.getByName("release")
                unsigned -> signingConfigs.getByName("debug")
                else -> null
            }
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

dependencies {
    testImplementation("junit:junit:4.13.2")
}

gradle.taskGraph.whenReady {
    val packs = allTasks.any { it.project == project && Regex("(package|sign).*Release").matches(it.name) }
    if (packs && signing.isEmpty() && !unsigned) throw GradleException("Release build without -Pkeystore=<keystore.properties>: refusing to sign with another key.")
}
