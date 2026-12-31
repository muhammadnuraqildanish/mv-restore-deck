import java.io.File

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("com.chaquo.python")
}

val repoRoot = rootProject.projectDir.parentFile
val pySrcDir = layout.projectDirectory.dir("src/main/python")

val syncPipelinePackage = tasks.register<Sync>("syncPipelinePackage") {
    from(File(repoRoot, "pipeline")) {
        include("*.py")
    }
    into(pySrcDir.dir("pipeline"))
}

val syncWebGuiAssets = tasks.register<Sync>("syncWebGuiAssets") {
    from(File(repoRoot, "web_gui")) {
        exclude(".*")
        exclude("**/.*")
    }
    into(pySrcDir.dir("web_gui"))
}

val syncRepoSources = tasks.register("syncRepoSources") {
    dependsOn(syncPipelinePackage, syncWebGuiAssets)
}

android {
    namespace = "io.mvrestore.deck"
    compileSdk = 35

    defaultConfig {
        applicationId = "io.mvrestore.deck"
        minSdk = 24
        targetSdk = 35
        versionCode = 221
        versionName = "2.2.1"

        ndk {
            // 64-bit ABIs required for Python 3.13 & Android 15/16 16 KB page-size compliance
            abiFilters += listOf("arm64-v8a", "x86_64")
        }
    }

    val releaseKeystorePath = System.getenv("ANDROID_KEYSTORE_PATH")
    signingConfigs {
        if (!releaseKeystorePath.isNullOrBlank() && File(releaseKeystorePath).isFile) {
            create("release") {
                storeFile = File(releaseKeystorePath)
                storePassword = System.getenv("ANDROID_KEYSTORE_PASSWORD") ?: ""
                keyAlias = System.getenv("ANDROID_KEY_ALIAS") ?: ""
                keyPassword = System.getenv("ANDROID_KEY_PASSWORD") ?: ""
            }
        }
    }

    buildTypes {
        debug {
            isMinifyEnabled = false
        }
        release {
            isMinifyEnabled = false
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
            signingConfig = signingConfigs.findByName("release") ?: signingConfigs.getByName("debug")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
    }

    packaging {
        resources {
            excludes += setOf("META-INF/AL2.0", "META-INF/LGPL2.1")
        }
    }
}

chaquopy {
    defaultConfig {
        version = "3.13"
        // Keep real pipeline/*.py source files on Android filesystem so
        // pipeline.colab_api.build_pipeline_tarball() bundles all 12 modules for Colab.
        extractPackages("pipeline")
        pyc {
            src = false
        }
    }
}

tasks.named("preBuild").configure {
    dependsOn(syncRepoSources)
}

tasks.matching { task ->
    task.name.contains("Python", ignoreCase = true) ||
        task.name.startsWith("merge") ||
        task.name.startsWith("generate")
}.configureEach {
    dependsOn(syncRepoSources)
}

dependencies {
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.core:core-splashscreen:1.2.0")
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("androidx.activity:activity-ktx:1.9.3")
    implementation("androidx.coordinatorlayout:coordinatorlayout:1.3.0")
    implementation("androidx.dynamicanimation:dynamicanimation:1.1.0")
    implementation("androidx.browser:browser:1.8.0")
    implementation("com.google.android.material:material:1.13.0")
}
