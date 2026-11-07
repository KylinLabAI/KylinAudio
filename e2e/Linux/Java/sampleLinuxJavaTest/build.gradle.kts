plugins {
    java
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

sourceSets {
    main {
        java.setSrcDirs(listOf("src/main/java", "../../../../wrappers/java/src/main/java"))
    }
}

application {
    mainClass.set("com.kylin.e2e.SampleLinuxJavaTest")
}
