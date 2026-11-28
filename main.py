"""Buildozer entry point for the Android APK.

The Windows EXE uses run.py -> faction_tracker.gui. The APK uses this file
-> faction_tracker.android_app. Both share the same parser/rules/database.
"""

from faction_tracker.android_app import main

if __name__ == "__main__":
    main()
