plugins {
    kotlin("jvm") version "2.0.21"
}

repositories {
    mavenCentral()
}

dependencies {
    testImplementation(kotlin("test"))
}

kotlin {
    jvmToolchain(21)
}

sourceSets {
    named("main") {
        // Racine = le dossier kotlin du plugin, pour respecter les packages.
        // On ne compile PAS les fichiers Android (ExoPlayer, Flutter) : ils
        // ne servent pas à ces tests, et ils exigent le SDK Android.
        kotlin.setSrcDirs(listOf("../android/src/main/kotlin"))
        kotlin.exclude("**/NativeVideoView.kt")
        kotlin.exclude("**/NativeVideoViewFactory.kt")
        kotlin.exclude("**/NativeVideoPlayerPlugin.kt")
        kotlin.exclude("**/ClearVoiceProcessor.kt")
        kotlin.exclude("**/AudioProbeProcessor.kt")
        kotlin.exclude("**/ZunoAudioChain.kt")
        kotlin.exclude("**/VideoContrastEffects.kt")
        // Le moteur neuronal Android/GLES est vérifié par instrumentation,
        // la politique pure AiFrameGate reste ici dans le package logic.
        kotlin.exclude("**/ai/**")
        // Le transport HTTP/Keystore dépend d'Android ; ses tests résident
        // dans android/src/test et android/src/androidTest du plugin.
        kotlin.exclude("**/network/**")
    }
}

tasks.test {
    testLogging {
        events("passed", "failed", "standardOut")
        showStandardStreams = true
    }
}
