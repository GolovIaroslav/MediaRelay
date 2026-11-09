plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("com.chaquo.python")
}

android {
    namespace = "dev.mediarelay"
    compileSdk = 36

    defaultConfig {
        applicationId = "dev.mediarelay"
        minSdk = 24
        targetSdk = 36
        versionCode = 1
        versionName = "0.1.0-dev"
        testInstrumentationRunner = "dev.mediarelay.HeadlessBridgeInstrumentation"

        ndk { abiFilters += listOf("arm64-v8a") }
    }

    // Android 10+ forbids execve from writable app home. Bundle the qjs PIE
    // executable as a native .so entry and extract it into nativeLibraryDir.
    // Source: https://developer.android.com/about/versions/10/behavior-changes-10
    packaging {
        jniLibs {
            useLegacyPackaging = true
            keepDebugSymbols.add("**/libqjs.so")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

kotlin {
    compilerOptions {
        jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17)
    }
}

// FileProvider: https://developer.android.com/training/secure-file-sharing/setup-sharing
dependencies {
    implementation("androidx.core:core:1.17.0")
    // Runs inference on-device; language models are downloaded on Wi-Fi only
    // after the user explicitly enables and invokes /translate.
    implementation("com.google.mlkit:translate:17.0.3")
}

// https://chaquo.com/chaquopy/doc/current/android.html#requirements
chaquopy {
    sourceSets.getByName("main") {
        srcDir("../probes")
    }
    defaultConfig {
        version = "3.12"
        buildPython("python3.12")
        pip {
            install("yt-dlp==2026.10.26")
            install("gallery-dl==1.32.19")
            install("yt-dlp-ejs==0.8.0")
        }
    }
}
