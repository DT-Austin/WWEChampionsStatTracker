[app]

# (str) Title of your application
title = WWE Champions Faction Tracker

# (str) Package name
package.name = wwechampionsfactiontracker

# (str) Package domain (needed for android/ios packaging)
package.domain = org.dtaustin

# (str) Source code where the main.py live
source.dir = .

# (list) Source files to include (let empty to include all the files)
source.include_exts = py

# (list) List of directories to exclude (let empty to not exclude anything)
source.exclude_dirs = tests, docs, sample_data, .github, __pycache__, .buildozer, bin

# (list) List of exclusions using pattern matching
source.exclude_patterns = *.db, *.sqlite3

# (str) Application versioning (method 1)
version = 1.9.1

# (list) Application requirements
# Kivy is the touch UI. PyJNIus lets Python call ML Kit on Android.
requirements = python3,kivy,pyjnius,charset-normalizer==3.4.3

# (str) Supported orientation (one of landscape, sensorLandscape, portrait or all)
orientation = portrait

# (list) Permissions
android.permissions = READ_MEDIA_IMAGES,READ_EXTERNAL_STORAGE

# (int) Target Android API, should be as high as possible.
android.api = 34

# (int) Minimum API your APK / AAB will support.
android.minapi = 24

# (str) Android NDK version to use
android.ndk = 26b

# (bool) Enable AndroidX support
android.enable_androidx = True

# (bool) Accept Android SDK licenses during CI builds
android.accept_sdk_license = True

# (list) Android architectures to build for
android.archs = arm64-v8a

# (str) python-for-android branch to use
p4a.branch = develop

# Gradle dependencies for on-device ML Kit text recognition.
android.gradle_dependencies = com.google.mlkit:text-recognition:16.0.1

# (bool) Copy library instead of making a libpymodules.so
android.copy_libs = 1

# (list) Android entry point, default is ok for Kivy-based app
# android.entrypoint = org.kivy.android.PythonActivity

# (bool) Indicate whether the application should be fullscreen or not
fullscreen = 0

[buildozer]

# (int) Log level (0 = error only, 1 = info, 2 = debug (with command output))
log_level = 2

# (int) Display warning if buildozer is run as root (0 = False, 1 = True)
warn_on_root = 1
