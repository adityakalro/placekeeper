# Everand audio feasibility check

An optional Android experiment. No Termux dependencies or changes to Placekeeper. The [official Everand app](https://play.google.com/store/apps/details?id=com.scribd.app.reader0) handles Google login. This activity asks only that package for a public Android MediaBrowser connection under its own identity. The app can decline. It reads a paused session once on request and disconnects, without browsing items, controlling playback, requesting notification access or collecting credentials. Android Auto support alone does not imply other clients can connect.

## Build and verify

Use JDK 17, Android SDK platform 35 and build tools 35.0.0. Set ANDROID_HOME if the SDK is outside the default macOS location. Run `sh build.sh` and `sh test.sh` here. The local check.apk uses a temporary test signing key. Rebuilding requires uninstalling a previous test build before installing the new one. The APK is excluded from Git.

## Test on the Android host

1. Use a test title and note its original position. Sign in through Everand on both devices. Install the locally built check.apk on Android. No additional privileges are required.
2. Pause the same audiobook on Android. Run Placekeeper audio check. If the service declines or has no paused state, stop. Do not assume that the session contains the last cloud checkpoint.
3. Compare title, album, position and duration with the player. Repeat at two known locations across a chapter boundary. Establish whether the timeline covers a track, chapter or whole book. An unknown or ambiguous timeline cannot be mapped safely.
4. With Android paused, advance on iPhone and pause. Check Android before resuming playback, then reopen Everand and compare again. Do not resume a stale position. Record whether updates require a foreground refresh.
5. Use the official Android player manually to set a different test position. Check the iPhone after reopening. Restore the original position in Everand. This tests first-party behavior only. It does not establish that a controller seek would persist or that background automation is authorized.

No programmatic writes, sync jobs, account pairing, ebook access or integration with the live sync planner. A seek capability flag is only a hint. Require explicit integration authorization and separate end-to-end tests of controller writes and persistence before considering automatic sync.
