#!/bin/sh
set -eu
cd "$(dirname "$0")"
sdk=${ANDROID_HOME:-"$HOME/Library/Android/sdk"}
tools="$sdk/build-tools/35.0.0"
"$tools/apksigner" verify check.apk
permissions=$("$tools/aapt" dump permissions check.apk)
test "$permissions" = "package: org.placekeeper.everandcheck"
manifest=$("$tools/aapt" dump xmltree check.apk AndroidManifest.xml)
if printf '%s\n' "$manifest" | grep -Eq 'E: (service|provider|receiver|uses-permission)'; then
    echo 'Unexpected background component or permission' >&2
    exit 1
fi
dex=$(unzip -p check.apk classes.dex | strings)
for name in getPlaybackState getMetadata disconnect com.scribd.app.reader0; do
    printf '%s\n' "$dex" | grep -Fq "$name"
done
if printf '%s\n' "$dex" | grep -Eq 'getTransportControls|seekTo|sendCommand|dispatchMediaButtonEvent|sendCustomAction'; then
    echo 'Unexpected media control API' >&2
    exit 1
fi
echo 'APK signature, manifest and read-only API checks passed.'
