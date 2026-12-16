# Loci on a phone or tablet

Two ways. Both show your own Loci and nothing else, and neither needs a store or an account.

## Android: the app

A thin shell around the pages of your own server: 40 kB, no libraries, one permission (internet).

1. Make sure Loci opens in the browser of the phone. If you use a VPN to get home, it has to be on.
2. Put `loci-<version>.apk` on the phone: by mail, a cable, or a download from your own Loci.
3. Tap the file. Android asks once whether this app (your browser or mail) may install apps: allow it, and go back.
4. Tap Install. Android may say that it does not know the maker; that is right, because it does not come from a store.
5. Open Loci, fill in the address you also use in the browser, and log in.

A newer version goes over the old one in the same way, and you stay logged in.

## iPad and iPhone: the home screen

Apple lets nobody install an app outside its store without a paid developer account, or for longer than seven days. It is not needed either: open Loci in
Safari, tap Share, and choose "Add to Home Screen". It gets its own icon, opens without the browser around it, and stays logged in. On Android the browser can
do the same, for who does not want an app.

## What the app does that a browser does not

- Back closes what lies on top first (a menu, a window, what you had chosen), then goes one folder back, then out.
- Downloads keep their full name and go to Downloads.
- An address other than your own Loci opens in the browser. A certificate that is not right is refused, without a way around it.

## Building it

With JDK 21, Gradle 8.13 and the Android SDK (platform 36):

```sh
gradle testReleaseUnitTest lintRelease assembleRelease -Pkeystore=/path/to/keystore.properties
```

`keystore.properties` holds `storeFile`, `storePassword`, `keyAlias` and `keyPassword`. Android replaces an app only by one with the same signature, so keep that
key. `-Paddress=https://loci.example` makes an app that already knows where to go. `-Punsigned` builds a trial with a debug key.
