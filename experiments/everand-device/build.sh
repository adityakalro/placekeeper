#!/bin/sh
set -eu
cd "$(dirname "$0")"
sdk=${ANDROID_HOME:-"$HOME/Library/Android/sdk"}
tools="$sdk/build-tools/35.0.0"
api="$sdk/platforms/android-35/android.jar"
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
mkdir "$out/classes"
javac --release 8 -classpath "$api" -d "$out/classes" Check.java
"$tools/d8" --lib "$api" --min-api 26 --output "$out" "$out"/classes/org/placekeeper/everandcheck/*.class
"$tools/aapt2" link -I "$api" --manifest AndroidManifest.xml -o "$out/base.apk"
(cd "$out" && zip -q base.apk classes.dex)
"$tools/zipalign" -f 4 "$out/base.apk" "$out/aligned.apk"
keytool -genkeypair -alias diagnostic -keystore "$out/debug.jks" -storepass android -keypass android -keyalg RSA -validity 30 -dname "CN=Temporary local test"
"$tools/apksigner" sign --ks "$out/debug.jks" --ks-pass pass:android --out "$out/check.apk" "$out/aligned.apk"
"$tools/apksigner" verify "$out/check.apk"
"$tools/aapt" dump permissions "$out/check.apk"
cp "$out/check.apk" check.apk
