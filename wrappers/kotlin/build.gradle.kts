plugins {
    kotlin("jvm") version "1.9.24"
}

group = "com.kylin"
version = "0.1.0"

repositories {
    mavenCentral()
}

dependencies {
    // JNA binds the prebuilt cdylib at runtime — the wrapper contains no
    // recognition logic (kylin-sdk-architecture.md §4). The binary comes from
    // app-owned bundle / the staged build tree / vendor/ (§8).
    implementation("net.java.dev.jna:jna:5.14.0")
    testImplementation(kotlin("test"))
}
