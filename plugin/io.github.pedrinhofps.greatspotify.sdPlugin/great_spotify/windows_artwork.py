"""Capas GSMTC em memória. COM no laço proprietário, pixels no executor."""
import asyncio
from hashlib import sha256
import time
from weakref import WeakValueDictionary

import cairo
from gi.repository import GLib

from .spotify_models import spotify_artwork_url
from .artwork import CACHE_COUNT, CoverCache, decode_cover


class WindowsArtwork(CoverCache):
    RETRIES = (0, .35, 1.5, 5)

    def __init__(self, media, *, clear=None, http=None):
        self.http = http
        super().__init__()
        self.media = media
        self.clear = clear
        self._primary = ""
        self._jobs = {}
        self._decoder = asyncio.Lock()
        self._pixels = WeakValueDictionary()
        self.reused = 0
        self.on_change = None
        self.hits = self.misses = self.decoded = self.discarded = 0

    def current(self, url=None):
        key = self._primary if url is None else url
        if not key:
            return None
        item = self._cache.get(key)
        if item and item[1]:
            self.hits += 1
            return item[1]
        self.misses += 1
        return None

    def request(self, url="", additional=()):
        self._primary = url
        wanted = tuple(dict.fromkeys(key for key in (url, *additional)
                                     if key and (key.startswith("gsmtc://") or self.http and spotify_artwork_url(key) == key)))[:CACHE_COUNT]
        for key in self._jobs.keys() - set(wanted):
            self._jobs.pop(key).cancel()
            if key.startswith("gsmtc://"):
                self.media.release_cover(key)
        if not wanted:
            self._pixels.clear()
            if self._cache and self.clear:
                self.clear()
        for key in self._cache.keys() - set(wanted):
            self._cache.pop(key)
        for key in wanted:
            cached = self._cache.get(key)
            if key not in self._jobs and (not cached or cached[0] <= time.monotonic()):
                self._jobs[key] = asyncio.create_task(self._load(key))

    async def _decode(self, data):
        # Cancelar o consumidor não interrompe um codec nativo já iniciado.
        # Conservar a trava até o worker sair evita enfileirar faixas antigas.
        async with self._decoder:
            # A identidade GSMTC já foi conferida. Reusar pixels somente
            # depois de receber os bytes da nova referência em sua totalidade.
            digest = await asyncio.to_thread(lambda: sha256(data).digest())
            if (art := self._pixels.get(digest)) is not None:
                self.reused += 1
                return art
            worker = asyncio.create_task(asyncio.to_thread(decode_cover, data))
            try:
                art = await asyncio.shield(worker)
                self.decoded += 1
                self._pixels[digest] = art
                return art
            finally:
                await asyncio.gather(worker, return_exceptions=True)

    async def _load(self, key):
        job = asyncio.current_task()
        try:
            for delay in self.RETRIES:
                if delay:
                    await asyncio.sleep(delay)
                remote = key.startswith("https://")
                if remote and delay:
                    break
                data = await self.http.cover(key) if remote else await self.media.read_cover(key, refresh=bool(delay))
                if data:
                    try:
                        art = await self._decode(data)
                    except (ValueError, OSError, GLib.Error, cairo.Error):
                        continue
                    finally:
                        data = None
                    if (remote or self.media.current_cover(key)) and self._jobs.get(key) is job:
                        self._remember(key, art)
                        if self.on_change:
                            self.on_change()
                        return
            if self._jobs.get(key) is job:
                self._remember(key, None)
        except asyncio.CancelledError:
            self.discarded += 1
            raise
        finally:
            if self._jobs.get(key) is job:
                self._jobs.pop(key)
                if key.startswith("gsmtc://"):
                    self.media.release_cover(key)
