[← Great Spotify](../README.en.md)　·　[Português](INSTALACAO.md)

# Install on Linux

**Linux 1.0.1 remains the public release.** The 1.1.0 ZIP is a candidate pending validation in a native Linux session. Review the [release notes](RELEASE-1.1.0.md) and [safe update guide](UPDATE.md).

## Before you begin

Use the [Ulanzi-compatible Taurilanzi fork](https://github.com/pedrinhofps/taurilanzi) and the desktop Spotify client in the same graphical D-Bus session. The plugin uses system Python 3.10 or newer. Read [access and privacy](SPOTIFY.en.md) before installing.

On CachyOS and Arch Linux, the command below checks installed packages. If one is missing, look it up by name in your distribution’s package manager.

```sh
pacman -Q python python-gobject python-cairo glib2 cairo pango gtk3 gdk-pixbuf2 librsvg libsoup3 libjpeg-turbo dbus
```

GTK 3 provides GDK. Pango includes PangoCairo. JPEG uses `djpeg` and WebP requires a compatible GdkPixbuf decoder. To save authorization, use `libsecret` with an unlocked Secret Service provider such as KWallet with that interface enabled. Only the tests use Node.js.

## 1 · Download and verify

Open **Assets** on the [release page](https://github.com/pedrinhofps/great-spotify/releases/tag/v1.0.1). For version 1.0.1, save **Great-Spotify-1.0.1.zip** and **Great-Spotify-1.0.1.zip.sha256** together. The automatic **Source code** archives are for development. In your download folder, run

```sh
sha256sum -c Great-Spotify-1.0.1.zip.sha256
unzip -tq Great-Spotify-1.0.1.zip
```

Continue only if the checksum matches and the archive passes the integrity check. The importer only needs the ZIP.

If you are testing the candidate, use `Great-Spotify-1.1.0-Linux.zip` and its matching checksum in both commands. Expect 1.1.0 in the manager.

## 2 · Import one file

1. Launch **Taurilanzi** from your Linux application menu. Select the D200 or D200X.
2. Select **Install plugin** in the sidebar. At the bottom left of the store, choose **Install manually → Install from file…**.
3. Check the source before confirming **Install**. Plugins run local code. Select the ZIP without extracting it and choose **Open**. Check for **Great Spotify 1.0.1** in the plugin manager.

## 3 · Set up your first key

Open Spotify. On the device page select an empty square key such as the second one, open the key type selector and pick **Great Spotify → Reproduzir / pausar**. Open settings, check the preview and wait for autosave before closing. For the horizontal display choose **Mídia na Wide Key**. On the D200X, assign dial directions and press in the host. The four-movement editor shown in the README is specific to Windows.

## Update or roll back

Keep the previous ZIP and checksum. Export important settings as JSON and back up your profile first. A key export does not include the whole profile or authorization. Import the new ZIP through the same menu and confirm replacement. Wait for the plugin manager to show the new version before opening the catalog. The previous icons may still appear during import. Check an existing assignment.

To roll back, import your previous ZIP with a different version. Older releases may ignore newer settings. If the host rejects the change, keep the installation and record the message. If the version is correct but the action is idle, try **Restart** on Great Spotify alone. Avoid deleting the plugin or editing its manifest.

To check libraries from a source checkout, run `plugin/io.github.pedrinhofps.greatspotify.sdPlugin/run-plugin --diagnostico`. The diagnostic does not start playback.

## Troubleshooting

- **No response** — confirm that Spotify runs in the same desktop session and exposes MPRIS. Volume requires the player to support changing its internal volume.
- **Missing image** — keep the standard device name `Ulanzi D200` or `Ulanzi D200X` and avoid the first position. A browser may appear on the Wide Key independently.
- **Sign-in lost** — unlock Secret Service and check [authorization and privacy](SPOTIFY.en.md).
