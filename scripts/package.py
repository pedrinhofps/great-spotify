#!/usr/bin/env python3
"""Gera o ZIP reproduzível. Não instala o plugin."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from stat import S_IFREG
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_DIRECTORY = ROOT / "plugin" / "io.github.pedrinhofps.greatspotify.sdPlugin"
PACKAGE_FILES = (
    "LICENSE",
    "THIRD_PARTY_NOTICES.md",
    "great_spotify/__init__.py",
    "great_spotify/async_transport.py",
    "great_spotify/encoders.py",
    "great_spotify/scheduling.py",
    "great_spotify/storage.py",
    "great_spotify/services.py",
    "great_spotify/spotify_models.py",
    "great_spotify/__main__.py",
    "great_spotify/appearance.py",
    "great_spotify/artwork.py",
    "great_spotify/controls.py",
    "great_spotify/control_visual.py",
    "great_spotify/diagnostics.py",
    "great_spotify/lcd.py",
    "great_spotify/mpris.py",
    "great_spotify/mpris_bus.py",
    "great_spotify/mpris_state.py",
    "great_spotify/now_playing.py",
    "great_spotify/protocol.py",
    "great_spotify/personalization.py",
    "great_spotify/personal_store.py",
    "great_spotify/personal_commands.py",
    "great_spotify/render.py",
    "great_spotify/runtime.py",
    "great_spotify/settings.py",
    "great_spotify/like_visual.py",
    "great_spotify/playlist_visual.py",
    "great_spotify/playlist_options.py",
    "great_spotify/playlist_memory.py",
    "great_spotify/spotify_catalog.py",
    "great_spotify/spotify_playlists.py",
    "great_spotify/spotify_api.py",
    "great_spotify/spotify_library.py",
    "great_spotify/spotify_credentials.py",
    "great_spotify/spotify_http.py",
    "great_spotify/spotify_response.py",
    "great_spotify/spotify_pkce.py",
    "great_spotify/spotify_oauth.py",
    "great_spotify/spotify_session.py",
    "great_spotify/transport.py",
    "great_spotify/visual_assets.py",
    "great_spotify/volume_memory.py",
    "great_spotify/wide.py",
    "icon.png",
    "inspector.css",
    "inspector.html",
    "encoder_editor.js", "inspector.js",
    "playlist_editor.js",
    "visual_editor.js",
    "personal_editor.js",
    "manifest.json",
    "run-plugin",
) + tuple(f"assets/{name}.svg" for name in (
    "play", "pause", "next", "previous", "volumeup", "volumedown",
    "mute", "shuffle", "shuffle-off", "repeat", "like", "playlist", "sound", "repeat-off", "repeat-one",
    "like-add", "like-saved", "like-plus", "like-check", "like-outline", "like-error",
)) + tuple(f"catalog/{name}.svg" for name in (
    "playpause", "next", "previous", "volumeup", "volumedown", "mute",
    "shuffle", "repeat", "like", "playlist", "widekey",
))


def build(output_directory: Path) -> tuple[Path, Path]:
    manifest = json.loads((PLUGIN_DIRECTORY / "manifest.json").read_text(encoding="utf-8"))
    output_directory.mkdir(parents=True, exist_ok=True)
    archive = output_directory / f"Great-Spotify-{manifest['Version']}-Linux.zip"

    checksum = archive.with_suffix(".zip.sha256")
    with TemporaryDirectory(dir=output_directory) as directory:
        staged_archive = Path(directory) / archive.name
        staged_checksum = staged_archive.with_suffix(".zip.sha256")
        with ZipFile(staged_archive, "w", compression=ZIP_DEFLATED) as package:
            for name in sorted(PACKAGE_FILES):
                entry = ZipInfo(f"{PLUGIN_DIRECTORY.name}/{name}")
                entry.create_system = 3
                mode = 0o755 if name == "run-plugin" else 0o644
                entry.external_attr = (S_IFREG | mode) << 16
                package.writestr(entry, (PLUGIN_DIRECTORY / name).read_bytes(), ZIP_DEFLATED, compresslevel=9)

        digest = sha256(staged_archive.read_bytes()).hexdigest()
        staged_checksum.write_text(f"{digest}  {archive.name}\n", encoding="ascii", newline="\n")
        staged_archive.replace(archive)
        staged_checksum.replace(checksum)
    return archive, checksum


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    options = parser.parse_args()
    for artifact in build(options.output):
        print(artifact)
