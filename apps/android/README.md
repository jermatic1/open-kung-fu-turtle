# Android app

"Turtle" finds the robot on the network and shows its web app. It sends the firmware's discovery query (`kung-fu` to UDP port 47220) as a broadcast and to the hotspot address 192.168.4.1. If nothing answers, it asks for an address. It works on the same Wi-Fi as the robot or on the robot's own `kung-fu-XXXX` hotspot.

## Install

Download `kung-fu-turtle.apk` from the `latest` release and open it on the phone.

## Build

It needs the Android SDK at `ANDROID_HOME` and JDK 21.

```sh
cd apps/android
./gradlew assembleRelease    # app/build/outputs/apk/release/app-release.apk
./gradlew lint
```

Without a keystore, the build is signed with the local debug key. Installing it over a build signed with a different key fails until the old app is uninstalled.

## Releases

`.github/workflows/android.yml` builds the app on each push to `main` that changes `apps/android/`. It attaches the APK to the `latest` release, signed with the keystore in the repository secrets. Make the keystore once, from the repo root (`*.jks` is ignored by git), and keep a copy safe; updates only install over builds signed with the same key:

```sh
keytool -genkeypair -keystore kung-fu-turtle.jks -alias kung-fu-turtle -keyalg RSA -keysize 4096 -validity 10000 -dname "CN=Open Kung Fu Turtle"
```

The key uses the keystore's password. Print the keystore as base64:

```sh
base64 -w0 kung-fu-turtle.jks
```

Then add three secrets on GitHub under Settings → Secrets and variables → Actions → New repository secret:

- `ANDROID_KEYSTORE_BASE64`: the base64 output
- `ANDROID_KEYSTORE_PASSWORD`: the keystore password
- `ANDROID_KEY_ALIAS`: `kung-fu-turtle`

To sign a local release build with the same key, set `ANDROID_KEYSTORE` (path to the `.jks`), `ANDROID_KEYSTORE_PASSWORD` and `ANDROID_KEY_ALIAS` before running `./gradlew assembleRelease`.
