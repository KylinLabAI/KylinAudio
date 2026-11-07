// sampleAndroidKotlinTest — Android (Kotlin/JNA) consumer of the KylinAudio C ABI.
//
// Plugin/dependency resolution is pinned to the public repositories; the
// versions below are the ones the build hosts cache (AGP 8.9.1 needs the
// Gradle 8.11.1 distribution, Kotlin 2.1.10 is its tested pairing).
pluginManagement {
    repositories {
        google()
        mavenCentral()
        gradlePluginPortal()
    }
}

dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        google()
        mavenCentral()
    }
}

rootProject.name = "sampleAndroidKotlinTest"
