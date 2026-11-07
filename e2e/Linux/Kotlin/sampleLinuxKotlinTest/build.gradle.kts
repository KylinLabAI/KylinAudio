plugins {
    kotlin("jvm") version "1.9.24"
    application
}

// The conformance harness points Gradle at a temp dir so no build artifacts
// land inside the repository (AGENTS.md runtime-artifact rule).
System.getenv("KYLIN_SAMPLE_BUILD_DIR")?.let { layout.buildDirectory.set(file(it)) }

repositories {
    mavenCentral()
}

dependencies {
    implementation("net.java.dev.jna:jna:5.14.0")
}

application {
    mainClass.set("com.kylin.e2e.SampleLinuxKotlinTestKt")
}
