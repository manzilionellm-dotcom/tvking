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
        // Le harnais JVM partage la logique pure du lecteur. Les adaptateurs
        // Android, dont la capture DVR Media3, restent compilés par le plugin.
        kotlin.setSrcDirs(listOf("../android/src/main/kotlin"))
        kotlin.include("com/manzilionellm/native_video_player/logic/**/*.kt")
    }
}

tasks.test {
    testLogging {
        events("passed", "failed", "standardOut")
        showStandardStreams = true
    }
}
