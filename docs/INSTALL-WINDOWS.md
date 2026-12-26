[← Great Spotify](../README.en.md) · [Português](INSTALACAO-WINDOWS.md)

# Install on Windows x64

Use the [Taurilanzi for Ulanzi](https://github.com/fstechlabs/taurilanzi/releases/tag/v2026.1223.2019) with built-in Python and Spotify Desktop. The lab reference is Taurilanzi 2026.1223.2019. The ZIP includes the plugin runtime. You do not need to install Python, GTK, MSYS2 or Node.js separately.

**Already using a Preview?** Follow the [manager migration steps](UPDATE.md) before importing. Keep your account connected and preserve your profile. Importing over a running Preview can leave the installation incomplete.

**Using the 1.1.0 candidate with `launch.py`?** Use the [direct update](UPDATE.md) even though the version number is lower.

## 1 · Download and verify the ZIP

Open the [Windows 1.0.1 release](https://github.com/pedrinhofps/great-spotify/releases/tag/windows-v1.0.1). Review [access and privacy](SPOTIFY.en.md) and the [release notes](RELEASE-Windows-1.0.1.md).

Save [Great-Spotify-1.0.1-Windows-x64.zip](https://github.com/pedrinhofps/great-spotify/releases/download/windows-v1.0.1/Great-Spotify-1.0.1-Windows-x64.zip) and its [SHA-256 checksum](https://github.com/pedrinhofps/great-spotify/releases/download/windows-v1.0.1/Great-Spotify-1.0.1-Windows-x64.zip.sha256) together. Open PowerShell in the download folder and run

```powershell
$zip = 'Great-Spotify-1.0.1-Windows-x64.zip'
$expected = ((Get-Content -LiteralPath "$zip.sha256" -Raw).Trim() -split '\s+')[0]
if ((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash -ne $expected) {
    throw 'SHA-256 mismatch. Stop the installation.'
}
```

Check the source before installing. The Windows executable is unsigned. A checksum helps detect changes when obtained from a trusted source. Stop if you encounter an error or a security warning. Keep Windows protections enabled.

## 2 · Import the ZIP without extracting it

1. Back up your profile and previous installer. Select your D200X or D200.
2. Under **Plugins → Install plugin → Install by hand → Install from a file…**, select the whole ZIP and confirm. The automatic source archives are for development.
3. Wait for **Great Spotify 1.0.1 → Running**. First launch prepares a verified local copy of the runtime. Allow space for the installed package and up to two local runtime copies during updates. Let the host launch the executable.
4. Open Spotify on this computer. Select the second square key and choose **Great Spotify → Reproduzir / pausar**. Open the settings, check the preview and wait for autosave. Position (0,0) receives no dynamic image as a precaution.
5. For the horizontal display, choose **Mídia na Wide Key**. Its media source is independent of the controls. Artwork, thumbnails, timing, shuffle and repeat depend on the player’s media session.

## 3 · Set up a D200X encoder

Select a dial. Under **Press → Add action → Great Spotify**, pick any of the ten square actions. This opens **Movimentos do encoder**. Review all four fields. The name under Press identifies the assignment and each field determines its command.

| Movement | Volume example | Navigation example |
| --- | --- | --- |
| Girar à esquerda · turn left | Down 2 points to a minimum of 10% | Previous track or restart after 4 s |
| Girar à direita · turn right | Up 5 points to a maximum of 80% | Next track |
| Apertar · press | Mute and restore the previous level | Play / pause |
| Soltar · release | No action | No action |

<img src="assets/encoder-volume.png" width="48%" alt="Volume steps and limits"> <img src="assets/encoder-transport.png" width="48%" alt="Track navigation settings">

Leave the native rotation slots empty to prevent duplicate commands. The host accepts one plugin per dial and tests press and release together. **Completar volume e mudo** only fills free movements. Older **Encoder do Spotify** bindings remain editable. Dials receive no images. The D200 has no dials.

## 4 · Check the audio output

**Internal volume is experimental.** The plugin uses only Spotify Desktop’s slider through local accessibility. Check that Spotify is playing on this computer. The slider can control a remote Connect device and the plugin cannot tell the difference. Keep the window restored and the slider visible. If a reading or change fails, check the notice in the inspector. Example values in the editor do not indicate the actual level.

## 5 · Connect your account for likes or playlists

Follow [Dashboard, Client ID and OAuth PKCE](SPOTIFY.en.md). After browser authorization, confirm this computer and the local track. Enable consent for likes to change your library. Actions share a login and Windows protects saved credentials with per-user DPAPI.

## Troubleshooting

- **Error 5 or incomplete update** — see [recovery](UPDATE.md). Avoid repeated imports over an active Preview.
- **Blank image** — try a key away from the origin. If the title appears twice, disable the host’s key text.
- **No response** — check that Spotify Desktop has one identifiable media session. The player must support the command. For connection, permissions, port or device issues, see [account troubleshooting](SPOTIFY.en.md#troubleshooting).
- **Startup fails** — verify available space, ZIP integrity and host version. Report the model, versions and error without private data. Keep callback URLs, IDs and tokens private.
