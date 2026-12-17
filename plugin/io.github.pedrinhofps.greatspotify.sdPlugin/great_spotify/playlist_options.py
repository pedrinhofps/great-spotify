"""Configuração portátil da ação Playlists."""

from dataclasses import dataclass

from .spotify_catalog import typed_uri


@dataclass(frozen=True)
class PlaylistOptions:
    uri: str = ""
    again: str = "restart"
    memory: str = "off"
    shuffle: str = "keep"
    repeat: str = "keep"
    volume_mode: str = "keep"
    volume: int = 50
    device_mode: str = "auto"

    @classmethod
    def read(cls, raw):
        # As preferências antigas ficam no perfil; cada acionamento agora começa do início.
        return cls(uri=typed_uri(raw.get("playlistUri")))

    def to_host(self):
        return {"playlistUri": self.uri}

    @property
    def remembers(self):
        return self.memory == "on"
