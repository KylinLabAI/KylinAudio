plugins {
    `java-library`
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
    api("net.java.dev.jna:jna:5.14.0")
    testImplementation("org.junit.jupiter:junit-jupiter:5.10.2")
    testRuntimeOnly("org.junit.platform:junit-platform-launcher")
}

java {
    sourceCompatibility = JavaVersion.VERSION_17
    targetCompatibility = JavaVersion.VERSION_17
}

tasks.withType<JavaCompile>().configureEach {
    options.encoding = "UTF-8"
}

tasks.test {
    useJUnitPlatform()
}
