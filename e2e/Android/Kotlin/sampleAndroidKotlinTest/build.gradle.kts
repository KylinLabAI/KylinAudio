plugins {
    id("com.android.application") version "8.9.1"
    id("org.jetbrains.kotlin.android") version "2.1.10"
}

// Keep every Gradle-generated file out of the repo tree, exactly like the
// desktop Kotlin sample: the runner points this at a $TEMP directory.
System.getenv("KYLIN_SAMPLE_BUILD_DIR")?.let { layout.buildDirectory.set(file(it)) }

android {
    namespace = "com.kylin.e2e.android"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.kylin.e2e.android"
        minSdk = 24
        targetSdk = 35
        versionCode = 1
        versionName = "0.1.0"
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
    }

    // The core .so is built by scripts/build.py for the target ABI and staged
    // into a $TEMP jniLibs directory by the runner; nothing binary is committed.
    sourceSets.getByName("main").jniLibs.srcDir(
        (project.findProperty("kylinJniLibs") as String?)
            ?: layout.buildDirectory.dir("jniLibs").get().asFile
    )
}

dependencies {
    // The AAR (not the desktop jar) carries the Android natives JNA needs.
    implementation("net.java.dev.jna:jna:5.14.0@aar")
}
