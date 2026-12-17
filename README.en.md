<p align="center"><a href="README.md">🇧🇷 Português</a>　·　<strong>🇺🇸 English</strong></p>

<p align="center"><img src="docs/assets/banner.png" width="100%" alt="Great Spotify for Taurilanzi on Linux, with media display and controls for D200 and D200X"></p>

<p align="center">
<a href="CHANGELOG.md"><img src="docs/assets/version.svg" alt="Plugin 1.0.1"></a>
<img src="docs/assets/platform.svg" alt="Linux · D200 / D200X">
<img src="docs/assets/runtime.svg" alt="Python 3.10+">
<a href="LICENSE"><img src="docs/assets/license.svg" alt="MIT"></a>
</p>

<p align="center"><strong>Control Spotify without switching windows.</strong><br>Eleven actions for Taurilanzi. See what’s playing on the Wide Key, turn the dial to adjust volume and keep a favorite playlist one key away.</p>

<p align="center"><strong><a href="https://github.com/pedrinhofps/great-spotify/releases/download/v1.0.1/Great-Spotify-1.0.1.zip">↓ Download Great Spotify 1.0.1 for Linux</a></strong>　·　<a href="https://github.com/pedrinhofps/great-spotify/releases/latest">Latest release and SHA-256</a></p>

[Install](docs/INSTALL.md) · [Features](#features) · [Gallery](#gallery) · [Wide Key](#wide-key) · [Settings](#settings) · [Spotify Web API](docs/SPOTIFY.en.md) · [FAQ](#faq) · [Report an issue](https://github.com/pedrinhofps/great-spotify/issues/new)

## Features

**Start without linking an account to the plugin.** Open Spotify on your computer and add Play/Pause. Eight actions control the local client through MPRIS, the Linux media interface. The Wide Key can also follow other players.

**Connect the Web API for Like Track or Playlists.** Review the [access requirements and privacy information](docs/SPOTIFY.en.md) before installing. Audio stays in the player.

### Action icons

Each action has its own symbol in the Taurilanzi catalog. Use them to identify an action before assigning it to a key or dial. LCD visuals remain customizable.

<p align="center">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/playpause.svg" width="48" alt="Play/Pause" title="Play/Pause">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/next.svg" width="48" alt="Next track" title="Next track">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/previous.svg" width="48" alt="Previous track" title="Previous track">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/volumeup.svg" width="48" alt="Volume up" title="Volume up">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/volumedown.svg" width="48" alt="Volume down" title="Volume down">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/mute.svg" width="48" alt="Mute" title="Mute">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/shuffle.svg" width="48" alt="Shuffle" title="Shuffle">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/repeat.svg" width="48" alt="Repeat" title="Repeat">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/like.svg" width="48" alt="Like track" title="Like track">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/playlist.svg" width="48" alt="Playlists" title="Playlists">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/widekey.svg" width="48" alt="Wide Key media" title="Wide Key media">
</p>

[All 11 actions in the plugin manager](docs/assets/catalog-manager.png) · [Key type picker](docs/assets/catalog-chooser.png) · [End of the list with the Wide Key](docs/assets/catalog-list.png)

## Gallery

*Plugin renderer output using fictional tracks and original artwork. These are software previews. The interface is in Brazilian Portuguese.*

### 01–03　Playback

![Previous, pause while playing, resume while paused and next](docs/assets/transport.png)

The cover changes with the track. Set **Previous** to go back, restart or choose based on elapsed time.

### 04–06　Volume and mute

![Raise by three points, lower by eight, sound on and muted](docs/assets/levels.png)

Choose a separate step and limit for each dial direction. Keep the level visible or show it during adjustments. Unmute to the previous level or a fixed value.

### 07–08　Shuffle and repeat

![Shuffle off and on, repeat off, repeat all and repeat one](docs/assets/modes.png)

See the mode confirmed by the player. If you use only two repeat modes, select a sequence that skips the third.

### 09–10　Library and playlists

![Save or remove a track, playlist cover and track count](docs/assets/library.png)

After authorization, toggle whether the current track is saved. Pick a playlist from the list or paste a link, then check the playback device. Each press requests the first track. Playback depends on account access and Spotify Connect.

## Wide Key

**11　Wide Key media display** fits artwork, title, artist, progress and timing into 452 × 196 pixels. Lock it to a player, set a priority list such as `spotify, firefox` or follow active playback. This choice only affects the display.

<img src="docs/assets/classic.png" width="49%" alt="Classic with artwork on the left"> <img src="docs/assets/reverse.png" width="49%" alt="Right-aligned cover and serif type">
<img src="docs/assets/center.png" width="49%" alt="Centered text"> <img src="docs/assets/compact.png" width="49%" alt="Volume, modes and remaining time">

## Settings

Select a key and open **Configurar**. The Property Inspector saves valid changes per assignment. Try dynamic cover art, a solid color, a gradient or a custom image for Play/Pause.

<img src="docs/assets/play-pause-basico.png" width="49%" alt="Basic · live cover preview"> <img src="docs/assets/play-pause-avancado.png" width="49%" alt="Advanced · paused preview">

<details>
<summary>See volume, player, layout, font and color controls</summary>

<img src="docs/assets/volume.png" width="49%" alt="Volume step and limit"> <img src="docs/assets/wide.png" width="49%" alt="MPRIS priority">
<img src="docs/assets/type.png" width="49%" alt="Wide Key layout"> <img src="docs/assets/typography.png" width="49%" alt="Font, size and color pickers">

</details>

*Captured in the real editor with a virtual D200X.* Use **Personalização compartilhada** to copy and paste settings, preview JSON transfers or reuse images from the library. Apply cover effects only to artwork you have permission to modify.

## Installation and compatibility

1. Check the [dependencies and installation guide](docs/INSTALL.md). Download the plugin ZIP from [Releases](https://github.com/pedrinhofps/great-spotify/releases/latest).
2. In [Taurilanzi](https://github.com/pedrinhofps/taurilanzi), open **Install plugin → Install manually → Install from file…** and select the unopened ZIP.
3. Choose a key, open the action catalog and select **Great Spotify → Reproduzir / pausar**.

| Environment | Coverage |
|---|---|
| Linux · CachyOS | Python 3.10+, D-Bus, GTK 3 and system libraries. Local Python and JavaScript tests. |
| D200X | Real Taurilanzi host with a virtual device. No physical validation for this release. |
| D200 | Play/Pause and Wide Key tested on a virtual device with the standard name. No physical test of this version. |

## FAQ

**No response?** Check that the local client is running in the same session and exposes MPRIS. A browser may appear on the Wide Key while Spotify controls still target the desktop client.

**Preview works but the key stays blank?** Square LCDs depend on the exact name `Ulanzi D200` or `Ulanzi D200X`. Suffixes, custom names and the first grid position can prevent image output. Try another position. The Wide Key uses its horizontal position.

**Missing cover or duplicate text?** Check whether the player provides artwork. Turn off **Mostrar texto** on the key to hide the extra host label. Physical dial actions receive no images.

**Need to reconnect?** See [authorization, secure storage and API errors](docs/SPOTIFY.en.md). To switch versions, follow [updates and recovery](docs/INSTALL.md).

## Development

With the guide’s dependencies, Node.js and AT-SPI installed, run these commands from the project root. Tests use synthetic data and private D-Bus sessions.

```sh
bash scripts/test.sh
python3 scripts/package.py
```

[Changelog](CHANGELOG.md) · [Report an issue](https://github.com/pedrinhofps/great-spotify/issues/new) — include the model, versions and steps to reproduce. Remove credentials, identifiers, paths and personal data.

## License and credits

[MIT](LICENSE) · Thanks to the **MPRIS Now Playing** contributors for the transport, MPRIS support and display foundations. [Full acknowledgements](plugin/io.github.pedrinhofps.greatspotify.sdPlugin/THIRD_PARTY_NOTICES.md) · [MPRIS](https://specifications.freedesktop.org/mpris/latest/) · [Taurilanzi](https://github.com/pedrinhofps/taurilanzi)

An independent project by pedrinhofps. It is neither affiliated with nor officially endorsed by Spotify, Ulanzi or Taurilanzi.
