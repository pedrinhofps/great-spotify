<p align="center"><a href="README.md">Português brasileiro</a>　·　<strong>English</strong></p>

<p align="center"><img src="docs/assets/banner.png" width="100%" alt="Great Spotify · Taurilanzi · Windows + Linux · Ulanzi D200X &amp; D200"></p>

<p align="center">
<a href="docs/RELEASE-Windows-1.0.1.md"><img src="docs/assets/version.svg" alt="Great Spotify 1.0.1"></a>
<img src="docs/assets/platform.svg" alt="Ulanzi D200X + D200">
<a href="docs/SPOTIFY.en.md"><img src="docs/assets/runtime.svg" alt="OAuth PKCE"></a>
<a href="LICENSE"><img src="docs/assets/license.svg" alt="MIT"></a>
</p>

<p align="center"><strong>See the track on the Wide Key, turn a dial for volume and save a song with one tap.</strong><br>Eleven Taurilanzi actions with lilac icons and individual settings for each key.</p>

<p align="center">
<a href="https://github.com/pedrinhofps/great-spotify/releases/download/v1.0.1/Great-Spotify-1.0.1-Windows-x64.zip"><img src="docs/assets/download-windows.svg" alt="Download · Windows x64 1.0.1"></a>
<a href="https://github.com/pedrinhofps/great-spotify/releases/download/v1.0.1/Great-Spotify-1.0.1.zip"><img src="docs/assets/download-linux.svg" alt="Download · Linux 1.0.1"></a>
</p>

<p align="center"><a href="https://github.com/pedrinhofps/great-spotify/releases/download/v1.0.1/Great-Spotify-1.0.1-Windows-x64.zip.sha256">SHA-256 · Windows</a>　·　<a href="https://github.com/pedrinhofps/great-spotify/releases/download/v1.0.1/Great-Spotify-1.0.1.zip.sha256">SHA-256 · Linux</a>　·　<a href="https://github.com/pedrinhofps/great-spotify/releases/download/v1.0.1/Great-Spotify-1.0.1-Windows-sources.zip">Windows dependency sources</a></p>

<p align="center"><a href="docs/INSTALL-WINDOWS.md">Windows setup</a>　·　<a href="docs/INSTALL.md">Linux setup</a>　·　<a href="docs/UPDATE.md">Safe updates</a>　·　<a href="docs/SPOTIFY.en.md">Spotify &amp; Client ID</a>　·　<a href="docs/RELEASE-Windows-1.0.1.md">Release notes</a></p>

**Installation** — verify the SHA-256 and import the whole ZIP into Taurilanzi. If you use a Windows Preview, [remove the plugin in the manager](docs/UPDATE.md) before importing.

## Your first key

Open Spotify on your computer. In [Taurilanzi](https://github.com/fstechlabs/taurilanzi), import the whole ZIP and select the second square key. Choose **Great Spotify → Reproduzir / pausar**. The cover follows the track. The symbol on top shows what the next press will do.

**Without linking an account to the plugin**, use the eight local controls and the Wide Key. Audio stays in the player. **For likes and playlists**, [connect through your browser](docs/SPOTIFY.en.md). Account permissions apply. Starting a playlist through the Web API requires Premium.

## All 11 actions

<p align="center">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/playpause.svg" width="46" alt="Play / pause" title="Play / pause">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/next.svg" width="46" alt="Next track" title="Next track">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/previous.svg" width="46" alt="Previous track" title="Previous track">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/volumeup.svg" width="46" alt="Volume up" title="Volume up">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/volumedown.svg" width="46" alt="Volume down" title="Volume down">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/mute.svg" width="46" alt="Mute" title="Mute">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/shuffle.svg" width="46" alt="Shuffle" title="Shuffle">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/repeat.svg" width="46" alt="Repeat" title="Repeat">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/like.svg" width="46" alt="Like track" title="Like track">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/playlist.svg" width="46" alt="Playlists" title="Playlists">
<img src="plugin/io.github.pedrinhofps.greatspotify.sdPlugin/catalog/widekey.svg" width="46" alt="Media on the Wide Key" title="Media on the Wide Key">
</p>

*Plugin output and Property Inspector screenshots use original artwork and fictional data. The plugin interface is in Brazilian Portuguese.*

<table>
<thead><tr><th width="43%">Actions</th><th width="57%">On the key</th></tr></thead>
<tbody>
<tr>
<td><strong>01–03 · Playback</strong><br>Play, pause or skip ahead. Set Previous to restart the track or go back based on elapsed time.</td>
<td><img src="docs/assets/transport.png" width="100%" alt="Previous, pause over artwork, resume and next"></td>
</tr>
<tr>
<td><strong>04–06 · Volume</strong><br>Give volume up and down separate steps and limits. Mute and restore the previous level or a fixed value.</td>
<td><img src="docs/assets/levels.png" width="100%" alt="Volume up, down, sound on and muted"></td>
</tr>
<tr>
<td><strong>07–08 · Modes</strong><br>Toggle shuffle and select which repeat modes to cycle through, subject to player support.</td>
<td><img src="docs/assets/modes.png" width="100%" alt="Shuffle on and off, repeat off, all or one track"></td>
</tr>
<tr>
<td><strong>09–10 · Spotify account</strong><br>Like or unlike with consent. Pick a playlist from the list or paste a link or URI. Each press requests the first track.</td>
<td><img src="docs/assets/library.png" width="100%" alt="Save, remove, playlist cover and track count"></td>
</tr>
</tbody>
</table>

### 11 · Media on the Wide Key

Follow the active player or pin a source such as your browser. This changes only the 452 × 196 display. Other keys still control Spotify. Artwork, timing and progress depend on the source.

<p align="center">
<img src="docs/assets/classic.png" width="48%" alt="Cover on the left and elapsed time">　<img src="docs/assets/reverse.png" width="48%" alt="Cover on the right with serif text">
</p>

## Property Inspector

Open the key settings. For **Reproduzir / pausar**, adjust cover dimming and the symbol. Try a solid color, gradient or your own image. Choose a font and preview different playback states. Wait for the save confirmation before closing.

<p align="center">
<img src="docs/assets/play-pause-basico.png" width="48%" alt="Dynamic cover in basic mode">　<img src="docs/assets/play-pause-avancado.png" width="48%" alt="Advanced settings while paused">
</p>

### D200X encoders

On Windows, select a dial and open **Press → Add action → Great Spotify**. Choose a square action, then map **Girar à esquerda** (left), **Girar à direita** (right), **Apertar** (press) and **Soltar** (release). Leave native rotation slots empty. On Linux, use the host’s own bindings. The D200 has no dials.

<p align="center">
<img src="docs/assets/encoder-volume.png" width="48%" alt="Volume steps of 2 and 5 points with limits of 10% and 80%">　<img src="docs/assets/encoder-transport.png" width="48%" alt="Previous, next, play or pause, and no action on release">
</p>

## Windows × Linux

| Feature | Windows x64 | Linux |
| --- | --- | --- |
| Requirements | Taurilanzi with built-in Python. Plugin runtime included. | Python 3.10+, D-Bus and [system libraries](docs/INSTALL.md) |
| Controls and media | Windows media session (GSMTC) | MPRIS |
| Internal volume | Local Spotify Desktop slider, experimental | Spotify’s MPRIS volume property |
| Optional sign-in | OAuth PKCE with a dynamic port and per-user DPAPI | OAuth PKCE on port 8765 and Secret Service, including compatible KWallet setups |
| Likes and playlists | Confirm this computer and a verifiable local track | Check the playlist playback device |

**Windows volume.** Check in Spotify that audio is playing on this computer. The slider can also control a remote Connect device. The plugin cannot tell the difference. If minimizing hides the slider, volume control becomes unavailable.

**Coverage.** The owner confirmed Preview 5 on a physical D200X, including likes. D200 coverage is virtual. Direct updates between new-format packages preserved all 16 test assignments in Taurilanzi for Windows 2026.1223.2019. Physical testing of Windows 1.0.1 is pending on both models.

## FAQ

**Preview visible but the LCD is blank?** Try the second key. Position (0,0) can be ambiguous and dials receive no images. On Linux keep the default dock name. For a double title, turn off the host’s key text.

**The Wide Key shows a browser but the controls do nothing?** Check that Spotify Desktop is open and exposes a media session. The display can follow the browser independently.

**Likes blocked?** Check [Client ID, account and consent](docs/SPOTIFY.en.md). On Windows also verify the computer and track. If updating fails with error 5, see [recovery](docs/UPDATE.md).

## Development and credits

The [`windows-v1.0.1`](https://github.com/pedrinhofps/great-spotify/tree/windows-v1.0.1) tag identifies the Windows source. To rebuild the published Linux package, use the original [`v1.0.1`](https://github.com/pedrinhofps/great-spotify/tree/v1.0.1) tag.

On Linux, with the dependencies in the guide, Node.js and AT-SPI, run `bash scripts/test.sh` and `python3 scripts/package.py`. [Windows lab](docs/WINDOWS.md) · [Changelog](CHANGELOG.md) · [Report an issue](https://github.com/pedrinhofps/great-spotify/issues/new). Remove personal data, identifiers and credentials from examples.

[Plugin source · MIT](LICENSE) · [Linux licenses and acknowledgements](plugin/io.github.pedrinhofps.greatspotify.sdPlugin/THIRD_PARTY_NOTICES.md). See `THIRD_PARTY_NOTICES.md` and `licenses/` in the Windows ZIP for component licenses. Thanks to the **MPRIS Now Playing** contributors for the transport, MPRIS support and display foundation. Independent project by pedrinhofps, unaffiliated with Spotify, Ulanzi or Taurilanzi. The code license grants no rights to trademarks or music.
